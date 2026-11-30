from __future__ import annotations

from PySide6.QtCore import QItemSelectionModel, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QImageReader
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QMessageBox, QPushButton,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout,
)
from ..ui.themed_progress import ThemedProgressBar

from ..ui.gallery import BrowseDialog
from ..memory import trim_free_memory_soon


def compute_dhash(path, hash_size=8):
    """Perceptual difference-hash of an image, for near-duplicate comparison.

    Shared by DuplicatesDialog and MergeDirectoriesDialog so there is one
    implementation. Uses only QImage - no extra ML dependency needed.
    """
    reader = QImageReader(str(path))
    reader.setScaledSize(QSize(hash_size + 1, hash_size))
    image = reader.read()
    if image.isNull():
        return None
    bits = 0
    for y in range(hash_size):
        for x in range(hash_size):
            left = QColor(image.pixel(x, y)).red()
            right = QColor(image.pixel(x + 1, y)).red()
            bits = (bits << 1) | (1 if left > right else 0)
    return bits


class DuplicatesDialog(QDialog):
    """Find exact and near-duplicate images in the dataset.

    Exact duplicates are grouped by SHA256 (reusing the same cached-hash
    helper the content-rating and fix-mark features already use). Near
    duplicates use a perceptual "difference hash" (dHash) - built from
    nothing but QImage, so no extra ML dependency is needed - compared by
    Hamming distance. Both the hashing pass and the near-duplicate pairwise
    comparison are chunked across the event loop (the same pattern used
    throughout this app for anything that touches every image), so this
    never blocks the GUI thread regardless of dataset size.

    This deliberately does not reimplement bulk-action UI: once you've
    checked the copies you want to review, "Select Checked in Browse" opens
    the existing Browse gallery with exactly those images pre-selected, so
    the already-built selection bar (Tag / Reject / Move to Group / Clear)
    does the actual work.
    """

    BATCH_SIZE = 20
    HASH_SIZE = 8  # dHash bit-grid; 8 -> 64-bit hash
    HAMMING_THRESHOLD = 4  # bits different (out of 64) still considered "near-duplicate"
    MAX_PAIRWISE_N = 4000  # bound worst-case O(n^2) Hamming comparison cost

    def __init__(self, parent):
        super().__init__(parent)
        self.owner = parent
        settings = getattr(parent, "settings", None)       # Settings > Images & AI > Near-duplicate distance
        self.hamming_threshold = max(0, min(16, int(settings.value("duplicates/near_distance", self.HAMMING_THRESHOLD, type=int)))) if settings is not None else self.HAMMING_THRESHOLD
        self.pairs = list(parent.pairs)
        self._cancelled = False
        self._index = 0
        self._hashes = {}
        self._failed = []
        self._exact_clusters = []
        self._near_clusters = []
        self.skipped_near_dup = False

        self.setWindowTitle("Find Duplicate Images")
        self.resize(560, 620)

        root = QVBoxLayout(self)
        self.summary_label = QLabel("Scanning images…")
        self.summary_label.setWordWrap(True)
        root.addWidget(self.summary_label)

        self.progress_bar = ThemedProgressBar()
        self.progress_bar.setMaximum(max(1, len(self.pairs)))
        root.addWidget(self.progress_bar)

        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        root.addWidget(self.tree, 1)

        button_row = QHBoxLayout()
        self.select_button = QPushButton("Select Checked in Browse")
        self.select_button.clicked.connect(self._select_checked_in_browse)
        button_row.addWidget(self.select_button)
        button_row.addStretch(1)
        root.addLayout(button_row)

        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        root.addWidget(buttons)

        QTimer.singleShot(0, self._process_batch)

    def reject(self):
        self._cancelled = True
        super().reject()

    def closeEvent(self, event):
        self._cancelled = True
        super().closeEvent(event)

    # -- pass 1: hash every image (dHash + cached SHA256) --------------------
    def _process_batch(self):
        if self._cancelled:
            return
        batch_end = min(self._index + self.BATCH_SIZE, len(self.pairs))
        for index in range(self._index, batch_end):
            pair = self.pairs[index]
            try:
                digest = self.owner._cached_sha256(pair.image_path)
                dhash = compute_dhash(pair.image_path, self.HASH_SIZE)
            except OSError:
                self._failed.append(index)
                continue
            if dhash is None:
                self._failed.append(index)
                continue
            self._hashes[index] = (dhash, digest)
        self._index = batch_end
        self.progress_bar.setValue(self._index)
        if self._index < len(self.pairs):
            QTimer.singleShot(0, self._process_batch)
        else:
            self._start_grouping()

    # -- pass 2: group by exact hash, then chunked near-duplicate search ----
    def _start_grouping(self):
        exact_groups = {}
        for index, (_, digest) in self._hashes.items():
            exact_groups.setdefault(digest, []).append(index)
        self._exact_clusters = [sorted(v) for v in exact_groups.values() if len(v) > 1]
        exact_members = {i for cluster in self._exact_clusters for i in cluster}

        self._remaining = sorted(i for i in self._hashes if i not in exact_members)
        self._near_visited = set()
        self._near_a_index = 0

        if len(self._remaining) > self.MAX_PAIRWISE_N:
            self.skipped_near_dup = True
            self.progress_bar.setVisible(False)
            self._populate_tree()
            return

        self.progress_bar.setMaximum(max(1, len(self._remaining)))
        self.progress_bar.setValue(0)
        QTimer.singleShot(0, self._near_dup_batch)

    def _near_dup_batch(self):
        if self._cancelled:
            return
        batch_end = min(self._near_a_index + self.BATCH_SIZE, len(self._remaining))
        for a_pos in range(self._near_a_index, batch_end):
            a = self._remaining[a_pos]
            if a in self._near_visited:
                continue
            cluster = [a]
            hash_a = self._hashes[a][0]
            for b in self._remaining[a_pos + 1:]:
                if b in self._near_visited:
                    continue
                distance = bin(hash_a ^ self._hashes[b][0]).count("1")
                if distance <= self.hamming_threshold:
                    cluster.append(b)
            if len(cluster) > 1:
                self._near_visited.update(cluster)
                self._near_clusters.append(cluster)
        self._near_a_index = batch_end
        self.progress_bar.setValue(self._near_a_index)
        if self._near_a_index < len(self._remaining):
            QTimer.singleShot(0, self._near_dup_batch)
        else:
            self.progress_bar.setVisible(False)
            self._populate_tree()

    # -- results --------------------------------------------------------
    def _populate_tree(self):
        self.tree.clear()
        total_flagged = 0

        def add_group(root_item, cluster):
            nonlocal total_flagged
            group_item = QTreeWidgetItem(root_item, [f"{len(cluster)} images"])
            for position, index in enumerate(cluster):
                pair = self.pairs[index]
                child = QTreeWidgetItem(group_item, [pair.image_path.name])
                child.setFlags(child.flags() | Qt.ItemIsUserCheckable)
                child.setCheckState(0, Qt.Unchecked if position == 0 else Qt.Checked)
                child.setData(0, Qt.UserRole, index)
                if position != 0:
                    total_flagged += 1

        if self._exact_clusters:
            exact_root = QTreeWidgetItem(self.tree, [f"Exact duplicates ({len(self._exact_clusters)} groups)"])
            for cluster in self._exact_clusters:
                add_group(exact_root, cluster)
        if self._near_clusters:
            near_root = QTreeWidgetItem(self.tree, [f"Near-duplicates ({len(self._near_clusters)} groups)"])
            for cluster in self._near_clusters:
                add_group(near_root, cluster)
        self.tree.expandAll()

        n_groups = len(self._exact_clusters) + len(self._near_clusters)
        summary = (
            f"{n_groups} duplicate group(s) found across {len(self.pairs)} images. "
            f"{total_flagged} image(s) checked for review (the first image in each group "
            "is left unchecked / kept)."
        )
        if self._failed:
            summary += f" {len(self._failed)} image(s) could not be read and were skipped."
        if self.skipped_near_dup:
            summary += (
                f" Near-duplicate search was skipped ({len(self._remaining)} images exceeds the "
                f"{self.MAX_PAIRWISE_N}-image limit for this comparison) - exact duplicates only."
            )
        self.summary_label.setText(summary)

    def _select_checked_in_browse(self):
        indices = []

        def walk(item):
            for i in range(item.childCount()):
                child = item.child(i)
                if child.childCount() == 0 and child.checkState(0) == Qt.Checked:
                    indices.append(child.data(0, Qt.UserRole))
                walk(child)

        for i in range(self.tree.topLevelItemCount()):
            walk(self.tree.topLevelItem(i))

        if not indices:
            QMessageBox.information(self, "Select in Browse", "No images are checked.")
            return

        self.accept()
        current_index = 0
        if self.owner.current_pair in self.owner.pairs:
            current_index = self.owner.pairs.index(self.owner.current_pair)
        dialog = BrowseDialog(self.owner, self.owner.pairs, current_index)

        def preselect():
            rows = {r for r in (dialog.model.row_for_pair_index(i) for i in indices) if r >= 0}
            if rows:
                dialog.gallery._select_rows(rows, QItemSelectionModel.ClearAndSelect)
                dialog.gallery._sync_selection_model()
                dialog.gallery.pairSelectionChanged.emit(dialog.gallery.selected_pair_indices())

        QTimer.singleShot(300, preselect)
        dialog.exec()
        trim_free_memory_soon("browse (duplicates) closed")
