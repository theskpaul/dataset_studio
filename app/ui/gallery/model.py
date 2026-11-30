from __future__ import annotations

import heapq
from collections import OrderedDict

from PySide6.QtCore import QAbstractListModel, QModelIndex, Qt, QThreadPool
from PySide6.QtGui import QIcon, QPixmap

from ...workers import ThumbnailLoadTask
from ...workers.thumbnails import ThumbnailLoadTaskSignals

class ThumbnailModel(QAbstractListModel):
    """Lightweight model for the horizontal thumbnail strip.

    Also reused by the Browse dialog's full gallery grid, so the decoded
    thumbnail cache below is bounded with LRU eviction: for very large
    datasets, holding every thumbnail ever scrolled past in memory for the
    life of the session (rather than just the working set near the current
    viewport) can grow into hundreds of megabytes to multiple gigabytes for
    no benefit, since only a couple of screens' worth is ever visible.
    """

    # The cache is bounded by decoded BYTES first, with a count cap as a
    # backstop. A count alone was not a real bound: the strip decodes at
    # 110px (~48 KB each) but the Browse grid decodes at 220px, and landscape
    # photos at that size are ~145 KB each, so 2000 entries measured ~290 MB.
    # The newest entry is always kept, even if it alone exceeds the budget.
    MAX_CACHED_BYTES = 96 * 1024 * 1024
    MAX_CACHED_THUMBNAILS = 2000

    def __init__(self, parent=None):
        super().__init__(parent)
        self.pairs = []
        self.visible_indices = []
        self.generation = 0
        self.icons = OrderedDict()
        self._icon_bytes = {}
        self._icon_total_bytes = 0
        self.inflight = set()
        self.pool = QThreadPool.globalInstance()
        self._task_state = {"generation": 0, "closed": False}
        self._task_signals = ThumbnailLoadTaskSignals(self)
        self._task_signals.loaded.connect(self._thumbnail_loaded)
        self.max_thumb_size = 110
        self.display_prefixes = {}
        self._row_map = None
        self._longest_cache = None

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.visible_indices)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self.visible_indices):
            return None
        pair_index = self.visible_indices[index.row()]
        if not 0 <= pair_index < len(self.pairs):
            return None
        pair = self.pairs[pair_index]
        if role == Qt.DisplayRole:
            return self.display_prefixes.get(pair_index, '') + pair.image_path.name
        if role == Qt.DecorationRole:
            icon = self.icons.get(pair_index)
            if icon is not None:
                # Touch on access so the current viewport's thumbnails stay
                # "hot" and are the last things evicted under memory pressure.
                self.icons.move_to_end(pair_index)
            return icon
        if role == Qt.ToolTipRole:
            return str(pair.image_path)
        if role == Qt.UserRole:
            return pair_index
        return None

    def set_pairs(self, pairs, generation, prefixes=None, keep_icons_for=None):
        """Replace the pair list. ``keep_icons_for``: image paths whose cached thumbnail survives the reset."""
        kept = {}
        if keep_icons_for is not None:
            for index, icon in self.icons.items():
                if 0 <= index < len(self.pairs):
                    path = str(self.pairs[index].image_path)
                    if path in keep_icons_for:
                        kept[path] = (icon, self._icon_bytes.get(index, 0))
        self.beginResetModel()
        self.pairs = list(pairs)
        self.visible_indices = list(range(len(self.pairs)))
        self._row_map = None
        self._longest_cache = None
        self.generation = int(generation)
        self._task_state["generation"] = self.generation
        self.icons.clear()
        self._icon_bytes.clear()
        self._icon_total_bytes = 0
        self.inflight.clear()
        self.display_prefixes = {
            int(pair_index): str(prefix)
            for pair_index, prefix in (prefixes or {}).items()
            if 0 <= int(pair_index) < len(self.pairs)
        }
        if kept:
            for index, pair in enumerate(self.pairs):
                entry = kept.get(str(pair.image_path))
                if entry is not None:
                    self._remember_icon(index, entry[0], entry[1])
        self.endResetModel()

    def replace_pairs_in_place(self, pairs, drop_icons=()):
        """Swap in an equally ordered pair list without resetting the model.

        Used after a rename or rescale: thumbnails stay cached except those in ``drop_icons``
        (their pixels changed), so nothing is re-decoded and the view does not jump.
        """
        pairs = list(pairs)
        if len(pairs) != len(self.pairs):
            raise ValueError("replace_pairs_in_place needs the same number of pairs")
        changed = {i for i, (old, new) in enumerate(zip(self.pairs, pairs)) if old != new}
        self.pairs = pairs
        self._longest_cache = None
        for index in drop_icons:
            self._forget_icon(index)
            self.inflight.discard(index)
        for index in sorted(changed | set(drop_icons)):
            row = self.row_for_pair_index(index)
            if row >= 0:
                idx = self.index(row, 0)
                self.dataChanged.emit(idx, idx)

    def set_visible_indices(self, indices):
        indices = list(indices)
        if indices == self.visible_indices:
            return
        self.beginResetModel()
        self.visible_indices = indices
        self._row_map = None
        self._longest_cache = None
        self.endResetModel()

    def pair_index_for_row(self, row):
        return self.visible_indices[row] if 0 <= row < len(self.visible_indices) else -1

    def row_for_pair_index(self, pair_index):
        # O(1) lookup: list.index() here was O(n) and ran per thumbnail arrival,
        # per selection and per prefix update (quadratic over a dataset load).
        if self._row_map is None:
            self._row_map = {value: row for row, value in enumerate(self.visible_indices)}
        return self._row_map.get(pair_index, -1)

    def longest_display_names(self, count=3):
        """The few longest display labels; the strip sizes every cell from these.

        Cached until the pairs, filter or a prefix changes, so the delegate's
        ``sizeHint`` is O(1) per relayout instead of O(n) Python callbacks.
        """
        if self._longest_cache is None:
            prefixes = self.display_prefixes
            total = len(self.pairs)
            labels = (
                prefixes.get(index, "") + self.pairs[index].image_path.name
                for index in self.visible_indices if 0 <= index < total
            )
            self._longest_cache = heapq.nlargest(count, labels, key=len)
        return self._longest_cache

    def request_thumbnail(self, pair_index):
        if not 0 <= pair_index < len(self.pairs):
            return
        if pair_index in self.icons or pair_index in self.inflight:
            return
        pair = self.pairs[pair_index]
        self.inflight.add(pair_index)
        task = ThumbnailLoadTask(
            pair_index, self.generation, pair.image_path, self.max_thumb_size,
            signals=self._task_signals, state=self._task_state,
        )
        self.pool.start(task)

    def _thumbnail_loaded(self, pair_index, generation, path, image):
        self.inflight.discard(pair_index)
        if generation != self.generation or not 0 <= pair_index < len(self.pairs):
            return
        if str(self.pairs[pair_index].image_path) != path:
            return
        if not image.isNull():
            self._remember_icon(pair_index, QIcon(QPixmap.fromImage(image)), image.sizeInBytes())
            self._evict_overflow()
        row = self.row_for_pair_index(pair_index)
        if row >= 0:
            idx = self.index(row, 0)
            self.dataChanged.emit(idx, idx, [Qt.DecorationRole])

    @property
    def cached_icon_bytes(self):
        """Decoded size of every cached thumbnail, in bytes."""
        return self._icon_total_bytes

    def _remember_icon(self, pair_index, icon, nbytes):
        self._forget_icon(pair_index)
        nbytes = max(0, int(nbytes))
        self.icons[pair_index] = icon
        self._icon_bytes[pair_index] = nbytes
        self._icon_total_bytes += nbytes
        self.icons.move_to_end(pair_index)

    def _forget_icon(self, pair_index):
        self.icons.pop(pair_index, None)
        self._icon_total_bytes -= self._icon_bytes.pop(pair_index, 0)

    def _evict_overflow(self):
        # Oldest first; always keep at least the newest entry.
        while len(self.icons) > 1 and (
            len(self.icons) > self.MAX_CACHED_THUMBNAILS
            or self._icon_total_bytes > self.MAX_CACHED_BYTES
        ):
            oldest = next(iter(self.icons))
            self._forget_icon(oldest)

    def update_display_prefix(self, pair_index, prefix):
        if not 0 <= pair_index < len(self.pairs):
            return
        prefix = str(prefix)
        if self.display_prefixes.get(pair_index, "") == prefix:
            return
        self.display_prefixes[pair_index] = prefix
        self._longest_cache = None
        row = self.row_for_pair_index(pair_index)
        if row >= 0:
            idx = self.index(row, 0)
            self.dataChanged.emit(idx, idx, [Qt.DisplayRole])

    def shutdown(self):
        """Stop decoding: queued tasks return at once and late results are dropped."""
        self._task_state["closed"] = True

    def clear_thumbnail(self, pair_index):
        self._forget_icon(pair_index)
        self.inflight.discard(pair_index)
