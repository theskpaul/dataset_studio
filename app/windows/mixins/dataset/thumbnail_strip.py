from __future__ import annotations

from PySide6.QtCore import QPoint, QSize, QTimer


class ThumbnailStripMixin:
    def _thumbnail_item_size(self, filename: str) -> QSize:
        """Return a compact item width based on filename length.
    
        Short names use only the space they need; long names get a bounded
        text column and may wrap instead of making the entire strip enormous.
        """
        fm = self.thumbnails.fontMetrics() if hasattr(self, "thumbnails") else None
        if fm is None:
            text_width = 70
        else:
            text_width = fm.horizontalAdvance(filename)
        icon_width = 96
        horizontal_padding = 18
        text_gap = 8
        # Give normal filenames their natural width, but cap long names so a
        # single filename cannot consume the entire thumbnail strip.
        text_column = min(max(text_width, 42), 180)
        return QSize(icon_width + text_gap + text_column + horizontal_padding, 124)

    THUMBNAIL_LOAD_MARGIN = 8       # rows loaded beyond each visible edge
    THUMBNAIL_MAX_REQUESTS = 200    # hard cap per scheduling call, whatever the geometry does
    THUMBNAIL_MIN_ITEM_WIDTH = 100  # lower bound for estimating how many items fit when probing fails

    def _probe_thumbnail_row(self, xs):
        """Row of the first valid item found by probing the strip at the given x positions, else None."""
        height = max(1, self.thumbnails.viewport().height())
        for y in (height // 2, max(1, height // 4), max(1, height - height // 4)):
            for x in xs:
                index = self.thumbnails.indexAt(QPoint(x, y))
                if index.isValid():
                    return index.row()
        return None

    def _visible_thumbnail_rows(self):
        """``(start_row, end_row)`` to load, or None. Never extends to the end of the dataset.

        ``indexAt`` returns an invalid index when a probe lands in padding/spacing between items
        (this happened at some window widths); probe several positions instead, and when the right
        edge still finds nothing estimate it from the item width rather than assuming "everything".
        """
        model = self.thumbnail_model
        rows = model.rowCount()
        width = self.thumbnails.viewport().width()
        if rows <= 0 or width <= 0:
            return None
        first = self._probe_thumbnail_row(range(1, min(width, 160), 6))
        first = 0 if first is None else first
        last = self._probe_thumbnail_row(range(max(1, width - 2), max(1, width - 200), -6))
        if last is None or last < first:
            last = first + width // self.THUMBNAIL_MIN_ITEM_WIDTH + 1
        start = max(0, first - self.THUMBNAIL_LOAD_MARGIN)
        end = min(rows - 1, last + self.THUMBNAIL_LOAD_MARGIN, start + self.THUMBNAIL_MAX_REQUESTS - 1)
        return start, end

    def _schedule_visible_thumbnail_loads(self):
        if not hasattr(self, "thumbnail_model") or not self.pairs:
            return
        window = self._visible_thumbnail_rows()
        if window is None:
            return
        for row in range(window[0], window[1] + 1):
            self.thumbnail_model.request_thumbnail(self.thumbnail_model.pair_index_for_row(row))

    def _reflow_thumbnail_strip(self):
        """Force a deterministic thumbnail layout/repaint after startup/theme changes."""
        if not hasattr(self, "thumbnails"):
            return
        try:
            self.thumbnails.updateGeometry()
            self.thumbnails.viewport().update()
            QTimer.singleShot(0, self._schedule_visible_thumbnail_loads)
        except RuntimeError:
            pass
