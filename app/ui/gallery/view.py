from __future__ import annotations

import time
from collections import OrderedDict

from PySide6.QtCore import (
    QEasingCurve, QItemSelection, QItemSelectionModel, QModelIndex, QPoint, QRect, Qt, QTimer, Signal,
)
from PySide6.QtGui import QColor, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPalette, QRegion
from PySide6.QtWidgets import QAbstractItemView, QApplication

from ... import animation_manager as am
from ..rounded import image_radius, rounded_path
from ...color_scheme import app_color
from .selection import SelectionController

class JustifiedGalleryView(QAbstractItemView):
    """Lightweight uniform-grid image browser.

    Every cell in the grid is the same fixed size; each image is drawn
    letterboxed within its cell (see the paint code's use of
    Qt.KeepAspectRatio) so portrait/landscape images are never stretched.
    """
    pairSelectionChanged = Signal(object)
    contextMenuRequested = Signal(object, QPoint)
    activated = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.model_ = None
        self.target_height = 180
        self.gap = 8
        self.cell_geometries = []
        # SelectionController is the single authoritative selection state for
        # this view. Qt's QItemSelectionModel is kept in sync purely for
        # visual/accessibility purposes via _sync_selection_model(); no code
        # path should mutate selection except through self._selection.
        self._selection = SelectionController()
        self._hover = -1
        self._box_dragging = False
        self._box_button = Qt.NoButton
        self._drag_start = QPoint()
        self._drag_current = QPoint()
        self._drag_modifiers = Qt.NoModifier
        self._box_base_selection = set()
        self._selection_syncing = False
        # Every cell in the grid shares the same size (see _rebuild_geometry),
        # so the scaled preview pixmap for a given thumbnail is identical
        # across repaints until either the thumbnail itself changes (a new
        # QIcon from _thumbnail_loaded) or the grid geometry changes (resize,
        # zoom). Caching it avoids re-running QIcon.pixmap() + an expensive
        # Qt.SmoothTransformation scale for every visible cell on every
        # repaint - otherwise paid dozens of times a second during ordinary
        # scrolling/hovering for pixels that never actually changed.
        self._geometry_generation = 0
        self._grid_cols = 1
        self._grid_pitch = 0
        self._grid_gap = 0
        self._scaled_pixmap_cache = OrderedDict()
        self._MAX_SCALED_PIXMAP_CACHE = 300
        # Tile animations (2.17.0), all timed by animation_manager keys. ``_tile_started``: pair index -> time its thumbnail
        # appeared (fade-in and small rise). ``_select_started``: row -> time its selected state last changed. A cell that is
        # still loading shows a placeholder with a soft sweeping light. One timer drives them, and it runs only while paint
        # reports that something is moving, so an idle gallery costs nothing.
        self._tile_started = {}
        self._select_started = {}
        self._select_shadow = set()
        self._animating = False
        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(25)
        self._anim_timer.timeout.connect(self._anim_tick)

    def setModel(self, model):
        if self.model_ is not None:
            try:
                self.model_.dataChanged.disconnect(self._model_changed)
                self.model_.modelReset.disconnect(self._model_reset)
                self.model_.layoutChanged.disconnect(self._model_reset)
            except (RuntimeError, TypeError):
                pass
        self.model_ = model
        super().setModel(model)
        if model is not None:
            model.dataChanged.connect(self._model_changed)
            model.modelReset.connect(self._model_reset)
            model.layoutChanged.connect(self._model_reset)
        self._rebuild_geometry()

    def model(self):
        return self.model_

    @staticmethod
    def _checkbox_rect(cell_rect):
        """The little selection box in a cell's upper-right corner (cell coordinates in, same out)."""
        return QRect(cell_rect.right() - 27, cell_rect.top() + 6, 21, 21)

    def _on_checkbox(self, point, index):
        """True when ``point`` (viewport coordinates) is on the selection box of the cell at ``index``."""
        if not index.isValid() or not (0 <= index.row() < len(self.cell_geometries)):
            return False
        cell = self.cell_geometries[index.row()][1].translated(0, -self.verticalScrollBar().value())
        return self._checkbox_rect(cell).adjusted(-3, -3, 3, 3).contains(point)

    def visualRect(self, index):
        if not index.isValid():
            return QRect()
        row = index.row()
        if 0 <= row < len(self.cell_geometries):
            return self.cell_geometries[row][1]
        return QRect()

    def _row_span_for_y(self, top, bottom):
        """Half-open range of ``cell_geometries`` positions that can overlap y in [top, bottom].

        Cells sit on a regular grid, so this is pure arithmetic. Hit-testing and
        painting used to scan every cell on every mouse move and repaint.
        """
        total = len(self.cell_geometries)
        cols, pitch = self._grid_cols, self._grid_pitch
        if total == 0 or pitch <= 0:
            return 0, total
        if top > bottom:
            top, bottom = bottom, top
        first = max(0, (top - self._grid_gap) // pitch) * cols
        last = min(total, ((bottom - self._grid_gap) // pitch + 1) * cols)
        return min(first, total), max(min(first, total), last)

    def indexAt(self, point):
        if not self.model_ or not self.cell_geometries:
            return QModelIndex()
        target = point + QPoint(0, self.verticalScrollBar().value())
        first, last = self._row_span_for_y(target.y(), target.y())
        for row, rect, pair_index in self.cell_geometries[first:last]:
            if rect.contains(target):
                return self.model_.index(row, 0)
        return QModelIndex()

    def scrollTo(self, index, hint=QAbstractItemView.EnsureVisible):
        rect = self.visualRect(index)
        if rect.isNull():
            return
        top = rect.top()
        bottom = rect.bottom()
        value = self.verticalScrollBar().value()
        view_h = self.viewport().height()
        if hint == QAbstractItemView.PositionAtCenter:
            value = max(0, top - (view_h - rect.height()) // 2)
        elif top < value:
            value = top
        elif bottom > value + view_h:
            value = bottom - view_h
        self.verticalScrollBar().setValue(max(0, value))

    def horizontalOffset(self):
        return 0

    def verticalOffset(self):
        return self.verticalScrollBar().value()

    def isIndexHidden(self, index):
        return False

    def selectionCommand(self, index, event=None):
        """Prevent Qt from ever independently mutating selection state.

        QAbstractItemView normally decides its own ClearAndSelect/Toggle/etc.
        flags for things like setCurrentIndex(), keyboard navigation, and
        its built-in click handling, then applies them straight to the
        selection model. That is a second, competing selection authority:
        for example, calling setCurrentIndex() after a Shift-click range
        selection would otherwise make Qt immediately collapse the
        selection back down to the single current item via this mechanism,
        which is exactly the kind of bug this gallery previously suffered
        from during drag/release. SelectionController is the only thing
        allowed to change selection; Qt's command-based path is disabled
        entirely by always returning NoUpdate here.
        """
        return QItemSelectionModel.NoUpdate

    def moveCursor(self, cursorAction, modifiers):
        count = self.model_.rowCount() if self.model_ else 0
        current = self.currentIndex().row()
        if count == 0:
            return QModelIndex()
        if cursorAction in (QAbstractItemView.MoveNext, QAbstractItemView.MoveRight):
            current = min(count - 1, max(0, current) + 1)
        elif cursorAction in (QAbstractItemView.MovePrevious, QAbstractItemView.MoveLeft):
            current = max(0, current - 1)
        elif cursorAction == QAbstractItemView.MoveHome:
            current = 0
        elif cursorAction == QAbstractItemView.MoveEnd:
            current = count - 1
        return self.model_.index(current, 0)

    def visualRegionForSelection(self, selection):
        """Return the viewport region occupied by the selected model indexes."""
        region = QRegion()
        if selection is None:
            return region
        selected_rows = set()
        for index in selection.indexes():
            if index.isValid():
                selected_rows.add(index.row())
        offset = self.verticalScrollBar().value()
        for row, rect, _ in self.cell_geometries:
            if row in selected_rows:
                region = region.united(QRegion(rect.translated(0, -offset)))
        return region

    def selectionChanged(self, selected, deselected):
        """Synchronize externally-driven Qt selections into our deterministic state."""
        super().selectionChanged(selected, deselected)
        if self._selection_syncing:
            return
        if self.selectionModel() is not None:
            rows = {
                index.row()
                for index in self.selectionModel().selectedIndexes()
                if index.isValid()
            }
            self._selection.sync_from_qt(rows)
        self.pairSelectionChanged.emit(self.selected_pair_indices())
        self.viewport().update()

    def setSelection(self, rect, command):
        rows = []
        for row, cell, _ in self.cell_geometries:
            if rect.intersects(cell.translated(0, -self.verticalScrollBar().value())):
                rows.append(row)
        self._select_rows(rows, command)

    def _model_reset(self, *args):
        self._tile_started.clear()
        self._select_started.clear()
        self._select_shadow = set()
        self._selection.clear()
        self._rebuild_geometry()
        self.viewport().update()

    def _model_changed(self, top_left=None, bottom_right=None, roles=None, *args):
        if (top_left is not None and bottom_right is not None and roles and Qt.DecorationRole in roles
                and self.model_ is not None and am.get().duration("browse.tile_load") > 0):
            scroll = self.verticalScrollBar().value()
            view_h = self.viewport().height()
            now = time.monotonic()
            for row in range(top_left.row(), min(bottom_right.row(), len(self.cell_geometries) - 1) + 1):
                rect = self.cell_geometries[row][1]
                pair_index = self.cell_geometries[row][2]
                if rect.bottom() >= scroll and rect.top() <= scroll + view_h and pair_index in self.model_.icons:
                    self._tile_started[pair_index] = now              # only tiles on screen animate
        # dataChanged never changes the row count, and the grid depends only on
        # the count and viewport size, so there is nothing to re-layout: just
        # repaint. (The scaled-pixmap cache is keyed by icon identity, so a new
        # thumbnail is picked up.) Rebuilding here was O(n) per thumbnail.
        self.viewport().update()

    def set_target_height(self, height):
        self.target_height = max(90, min(420, int(height)))
        self._rebuild_geometry()
        self.viewport().update()

    def selected_rows(self):
        count = self.model_.rowCount() if self.model_ else 0
        self._selection.prune(count)
        return self._selection.sorted_rows()

    def clear_selection(self, reset_anchor=True):
        """Clear Browse selection without letting Qt's default selection logic interfere."""
        self._selection.clear(reset_anchor)
        self._sync_selection_model()
        self.pairSelectionChanged.emit([])
        self.viewport().update()

    def _note_selection_change(self):
        """Remember when each row's selected state changed, so paint can fade the tint and check box."""
        now_selected = self._selection.selected()
        if am.get().duration("browse.select") > 0:
            now = time.monotonic()
            for row in now_selected ^ self._select_shadow:
                self._select_started[row] = now
            self.viewport().update()
        self._select_shadow = now_selected

    def _sync_selection_model(self):
        """Mirror the authoritative Python selection set into Qt's selection model."""
        self._note_selection_change()
        if self.selectionModel() is None:
            return
        self._selection_syncing = True
        try:
            model = self.selectionModel()
            model.blockSignals(True)
            model.clearSelection()
            rows = self.selected_rows()
            if rows:
                first = previous = rows[0]
                for row in rows[1:] + [None]:
                    if row is not None and row == previous + 1:
                        previous = row
                        continue
                    top = self.model_.index(first, 0)
                    bottom = self.model_.index(previous, 0)
                    model.select(QItemSelection(top, bottom), QItemSelectionModel.Select)
                    if row is not None:
                        first = previous = row
            model.blockSignals(False)
        finally:
            self._selection_syncing = False

    def selected_pair_indices(self):
        if not self.model_:
            return []
        return [self.model_.pair_index_for_row(row) for row in self.selected_rows()]

    def _rebuild_geometry(self):
        """Build a uniform grid: every item gets the same cell dimensions.

        Image pixels are still rendered with their original aspect ratio inside
        the cell, so portrait/landscape images are never stretched.
        """
        self.cell_geometries = []
        self._geometry_generation += 1
        if not self.model_:
            self.verticalScrollBar().setRange(0, 0)
            return
        count = self.model_.rowCount()
        if count == 0:
            self.verticalScrollBar().setRange(0, 0)
            return

        cell = max(90, min(420, int(self.target_height)))
        gap = self.gap
        available = max(cell, self.viewport().width() - 2 * gap)
        columns = max(1, (available + gap) // (cell + gap))
        actual_cell_width = max(90, int((available - gap * (columns - 1)) // columns))
        # Keep cells square/uniform; center the complete grid when there is
        # residual width rather than changing individual item sizes.
        grid_width = columns * actual_cell_width + (columns - 1) * gap
        left = gap + max(0, (available - grid_width) // 2)

        rows = (count + columns - 1) // columns
        y = gap
        self._grid_cols = columns
        self._grid_pitch = cell + gap
        self._grid_gap = gap
        for row in range(count):
            r = row // columns
            c = row % columns
            x = left + c * (actual_cell_width + gap)
            rect = QRect(x, y + r * (cell + gap), actual_cell_width, cell)
            pair_index = self.model_.pair_index_for_row(row)
            self.cell_geometries.append((row, rect, pair_index))

        content_height = gap + rows * cell + max(0, rows - 1) * gap
        self.setMinimumHeight(0)
        self.verticalScrollBar().setRange(0, max(0, content_height - self.viewport().height()))
        self.verticalScrollBar().setPageStep(self.viewport().height())
        self.verticalScrollBar().setSingleStep(max(20, cell // 4))

    def _anim_tick(self):
        """Repaint while paint says something is moving; stop (and forget finished entries) when nothing is."""
        if self._animating:
            self._animating = False
            self.viewport().update()
            return
        self._anim_timer.stop()
        manager = am.get()
        now = time.monotonic()
        tile_s = max(manager.duration("browse.tile_load"), 1) / 1000.0
        select_s = max(manager.duration("browse.select"), 1) / 1000.0
        self._tile_started = {k: t for k, t in self._tile_started.items() if now - t < tile_s}
        self._select_started = {k: t for k, t in self._select_started.items() if now - t < select_s}

    def hideEvent(self, event):
        self._anim_timer.stop()
        super().hideEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._rebuild_geometry()

    def wheelEvent(self, event):
        if event.modifiers() & Qt.ControlModifier:
            delta = event.angleDelta().y()
            self.set_target_height(self.target_height + (18 if delta > 0 else -18))
            event.accept()
            return
        super().wheelEvent(event)

    def _select_rows(self, rows, command=QItemSelectionModel.Select):
        """Modify the authoritative selection set, then mirror it into Qt."""
        if not self.model_:
            return
        valid = {r for r in rows if 0 <= r < self.model_.rowCount()}
        if command == QItemSelectionModel.Toggle:
            self._selection.symmetric_difference(valid)
        elif command == QItemSelectionModel.ClearAndSelect:
            self._selection.replace(valid)
        elif command == QItemSelectionModel.Clear:
            self._selection.replace(set())
        else:
            self._selection.union(valid)
        self._sync_selection_model()

    def _rows_in_box(self, rect):
        if not self.model_:
            return []
        scroll = self.verticalScrollBar().value()
        first, last = self._row_span_for_y(rect.top() + scroll, rect.bottom() + scroll)
        return [
            row for row, cell, _ in self.cell_geometries[first:last]
            if rect.intersects(cell.translated(0, -scroll))
        ]

    def mousePressEvent(self, event):
        point = event.position().toPoint()
        index = self.indexAt(point)
        modifiers = event.modifiers()

        # Empty-canvas drag is handled entirely by Dataset Studio. Qt's
        # QAbstractItemView rubber-band/extended-selection machinery is not
        # used because it can consume the first item and then lose the rest of
        # the drag depending on the gallery geometry.
        if event.button() in (Qt.LeftButton, Qt.RightButton) and not index.isValid():
            self._box_dragging = True
            self._box_button = event.button()
            self._drag_start = point
            self._drag_current = point
            self._drag_modifiers = modifiers
            # Ctrl-drag and Shift-drag both add the box to the existing
            # selection rather than replacing it; a rubber-band rectangle
            # has no natural "range" semantic the way a click does, so both
            # modifiers are treated the same additive way here (documented
            # file-manager-like behavior - see SelectionController.begin_box).
            additive = bool(modifiers & (Qt.ControlModifier | Qt.ShiftModifier))
            self._box_base_selection = self._selection.begin_box(additive)
            self._sync_selection_model()
            self.viewport().update()
            event.accept()
            return

        if not index.isValid():
            event.accept()
            return

        row = index.row()
        self._hover = row                       # the box is drawn for the hovered cell; keep it in step with the press

        if event.button() in (Qt.LeftButton, Qt.RightButton):
            if event.button() == Qt.LeftButton and not (modifiers & Qt.ShiftModifier) and self._on_checkbox(point, index):
                # A click on the check box adds or removes THIS image only, like Ctrl-click. Before 2.16.2 it was a
                # plain click, so every other selected image was dropped.
                self._selection.toggle(row)
            elif modifiers & Qt.ShiftModifier:
                # Shift is a deterministic range operation computed from the
                # explicit anchor to the clicked row, in either direction.
                # Shift+Ctrl extends (unions) that range instead of
                # replacing the selection - Ctrl+click/right-click matches
                # the "add/remove" hint shown in the Browse dialog.
                self._selection.select_range(row, additive=bool(modifiers & Qt.ControlModifier))
            elif modifiers & Qt.ControlModifier:
                # Ctrl-click (or Ctrl+right-click): strictly a single-item
                # toggle. It never performs a range operation, even when an
                # anchor exists.
                self._selection.toggle(row)
            elif event.button() == Qt.RightButton:
                # Plain right-click operates on the existing selection: if
                # the clicked item is already selected, the whole selection
                # is left intact so the context menu applies to everything
                # selected. If it isn't, it becomes the sole selection.
                self._selection.context_click(row)
            else:
                # Plain left click selects exactly the clicked image and
                # becomes the new Shift-selection anchor.
                self._selection.select_single(row)

            self.setCurrentIndex(index)
            self._sync_selection_model()
            selected_pairs = self.selected_pair_indices()
            self.pairSelectionChanged.emit(selected_pairs)

            if event.button() == Qt.RightButton:
                self.contextMenuRequested.emit(selected_pairs, event.globalPosition().toPoint())
            else:
                self.viewport().update()
            event.accept()
            return

        event.accept()

    def mouseMoveEvent(self, event):
        point = event.position().toPoint()
        if self._box_dragging:
            self._drag_current = point
            drag_rect = QRect(self._drag_start, self._drag_current).normalized()
            hits = set(self._rows_in_box(drag_rect))
            self._selection.apply_box(self._box_base_selection, hits)
            if hits and self.model_ is not None:
                # The last hit is the deterministic anchor for a subsequent
                # Shift-click, but the box itself never changes its base set.
                self.setCurrentIndex(self.model_.index(self._selection.anchor, 0))
            self._sync_selection_model()
            self.pairSelectionChanged.emit(self.selected_pair_indices())
            self.viewport().update()
            event.accept()
            return

        index = self.indexAt(point)
        hover = index.row() if index.isValid() else -1
        if hover != self._hover:
            self._hover = hover
            self.viewport().update()
        event.accept()

    def mouseReleaseEvent(self, event):
        if self._box_dragging and event.button() == self._box_button:
            self._drag_current = event.position().toPoint()
            drag_rect = QRect(self._drag_start, self._drag_current).normalized()
            hits = set(self._rows_in_box(drag_rect))
            if drag_rect.width() >= 4 or drag_rect.height() >= 4:
                self._selection.apply_box(self._box_base_selection, hits)
                if hits and self.model_ is not None:
                    self.setCurrentIndex(self.model_.index(self._selection.anchor, 0))
                self._sync_selection_model()
                self.pairSelectionChanged.emit(self.selected_pair_indices())
            self._box_dragging = False
            self._box_button = Qt.NoButton
            self._box_base_selection = set()
            self.viewport().update()
            event.accept()
            return
        event.accept()

    def mouseDoubleClickEvent(self, event):
        point = event.position().toPoint()
        index = self.indexAt(point)
        if index.isValid() and event.button() == Qt.LeftButton and self._on_checkbox(point, index):
            # The first click of the pair already toggled; a quick second click on the box toggles again.
            self._selection.toggle(index.row())
            self.setCurrentIndex(index)
            self._sync_selection_model()
            self.pairSelectionChanged.emit(self.selected_pair_indices())
            self.viewport().update()
            event.accept()
            return
        if index.isValid():
            self.activated.emit(self.model_.pair_index_for_row(index.row()))
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self.viewport())
        animating = False
        try:
            painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
            offset = self.verticalScrollBar().value()
            palette = self.palette()
            base_color = palette.color(QPalette.ColorRole.Base)
            alternate_color = palette.color(QPalette.ColorRole.AlternateBase)
            highlight_color = palette.color(QPalette.ColorRole.Highlight)
            window_color = palette.color(QPalette.ColorRole.Window)
            text_color = palette.color(QPalette.ColorRole.Text)
            mid_color = palette.color(QPalette.ColorRole.Mid)
            painter.fillRect(self.viewport().rect(), base_color)
            # Draw the active right-button selection rectangle above the grid.
            if self._box_dragging:
                drag_rect = QRect(self._drag_start, self._drag_current).normalized()
                painter.save()
                drag_color = palette.color(QPalette.ColorRole.Highlight)
                drag_color.setAlpha(34)
                painter.fillRect(drag_rect, drag_color)
                painter.setPen(palette.color(QPalette.ColorRole.Highlight))
                painter.drawRect(drag_rect.adjusted(0, 0, -1, -1))
                painter.restore()
            visible_top = offset
            visible_bottom = offset + self.viewport().height()
            first_cell, last_cell = self._row_span_for_y(visible_top, visible_bottom)
            manager = am.get()
            tile_ms = manager.duration("browse.tile_load")
            select_ms = manager.duration("browse.select")
            shimmer_ms = manager.duration("browse.placeholder")
            tile_curve = QEasingCurve(manager.easing("browse.tile_load"))
            select_curve = QEasingCurve(manager.easing("browse.select"))
            now = time.monotonic()
            inflight = self.model_.inflight if self.model_ is not None else ()
            for row, rect, pair_index in self.cell_geometries[first_cell:last_cell]:
                if rect.bottom() < visible_top or rect.top() > visible_bottom:
                    continue
                draw_rect = rect.translated(0, -offset)
                selected = self._selection.is_selected(row)
                pair = self.model_.pairs[pair_index]
                painter.save()
                painter.setClipRect(draw_rect)
                # Give selection a subtle deep highlight while keeping rejected
                # images visibly distinct with a restrained red tint.
                bg = alternate_color
                rejected = bool(hasattr(self, 'owner_rejected') and self.owner_rejected(pair_index))
                if rejected:
                    red = app_color(QApplication.instance(), "danger", "#aa3737")
                    red.setAlpha(52)
                    painter.fillRect(draw_rect, red)
                    # Keep the underlying cell tone visible rather than making the
                    # rejection state overpower the thumbnail.
                    painter.fillRect(draw_rect, bg)
                    painter.fillRect(draw_rect, red)
                else:
                    painter.fillRect(draw_rect, bg)
                    sel_p = 1.0 if selected else 0.0                    # how selected the cell looks (fades with browse.select)
                    started = self._select_started.get(row)
                    if started is not None and select_ms > 0:
                        t = min(1.0, (now - started) * 1000.0 / select_ms)
                        if t < 1.0:
                            animating = True
                            eased = select_curve.valueForProgress(t)
                            sel_p = eased if selected else 1.0 - eased
                    if sel_p > 0.0:
                        deep = QColor(highlight_color)
                        deep.setAlpha(int(42 * max(0.0, min(1.0, sel_p))))
                        painter.fillRect(draw_rect, deep)
                icon = self.model_.icons.get(pair_index)
                if icon and not icon.isNull():
                    target_w = max(1, draw_rect.width() - 2)
                    target_h = max(1, draw_rect.height() - 30)
                    cache_key = (self._geometry_generation, id(icon), target_w, target_h)
                    cached = self._scaled_pixmap_cache.get(pair_index)
                    if cached is not None and cached[0] == cache_key:
                        scaled = cached[1]
                        self._scaled_pixmap_cache.move_to_end(pair_index)
                    else:
                        pix = icon.pixmap(target_w, target_h)
                        scaled = pix.scaled(target_w, target_h, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                        self._scaled_pixmap_cache[pair_index] = (cache_key, scaled)
                        self._scaled_pixmap_cache.move_to_end(pair_index)
                        while len(self._scaled_pixmap_cache) > self._MAX_SCALED_PIXMAP_CACHE:
                            self._scaled_pixmap_cache.popitem(last=False)
                    px = draw_rect.x() + (draw_rect.width() - scaled.width()) // 2
                    py = draw_rect.y() + 1 + (draw_rect.height() - 30 - scaled.height()) // 2
                    loaded = self._tile_started.get(pair_index)
                    if loaded is not None and tile_ms > 0:
                        t = min(1.0, (now - loaded) * 1000.0 / tile_ms)
                        if t < 1.0:
                            animating = True
                            eased = max(0.0, min(1.0, tile_curve.valueForProgress(t)))     # an overshoot curve may pass 1
                            painter.setOpacity(eased)
                            py += int(round((1.0 - eased) * 10))                          # rises 10 px into place
                    curve = image_radius(1)                      # Appearance > Round pictures too
                    if curve > 0:
                        ratio = scaled.devicePixelRatio() or 1.0
                        painter.save()
                        painter.setClipPath(rounded_path(QRect(px, py, round(scaled.width() / ratio), round(scaled.height() / ratio)), curve))
                        painter.drawPixmap(px, py, scaled)
                        painter.restore()
                    else:
                        painter.drawPixmap(px, py, scaled)
                    painter.setOpacity(1.0)
                elif pair_index in inflight:
                    # Still loading: a quiet box where the picture will be, with a soft light sweeping over it.
                    box = QRect(draw_rect.x() + 6, draw_rect.y() + 6, draw_rect.width() - 12, draw_rect.height() - 42)
                    base = QColor(mid_color)
                    base.setAlpha(46)
                    painter.setPen(Qt.NoPen)
                    painter.setBrush(base)
                    painter.drawRoundedRect(box, 6, 6)
                    if shimmer_ms > 0:
                        animating = True
                        phase = (now * 1000.0 % shimmer_ms) / shimmer_ms
                        sweep = QEasingCurve(manager.easing("browse.placeholder")).valueForProgress(phase)
                        centre = box.left() - box.width() * 0.3 + sweep * box.width() * 1.6
                        band = QLinearGradient(centre - box.width() * 0.3, 0, centre + box.width() * 0.3, 0)
                        light = QColor(palette.color(QPalette.ColorRole.Light))
                        clear = QColor(light)
                        clear.setAlpha(0)
                        light.setAlpha(90)
                        band.setColorAt(0.0, clear)
                        band.setColorAt(0.5, light)
                        band.setColorAt(1.0, clear)
                        painter.save()
                        painter.setClipRect(box.intersected(draw_rect))
                        painter.setBrush(band)
                        painter.drawRoundedRect(box, 6, 6)
                        painter.restore()
                    painter.setBrush(Qt.NoBrush)
                painter.fillRect(QRect(draw_rect.x(), draw_rect.bottom() - 29, draw_rect.width(), 29), window_color)
                painter.setPen(text_color)
                name = pair.image_path.name
                text_rect = QRect(draw_rect.x() + 6, draw_rect.bottom() - 27, draw_rect.width() - 12, 23)
                painter.drawText(text_rect, Qt.AlignLeft | Qt.AlignVCenter, QFontMetrics(painter.font()).elidedText(name, Qt.ElideMiddle, text_rect.width()))
                tasks = self.owner_tasks(pair_index) if hasattr(self, 'owner_tasks') else []
                badges = []
                if tasks:
                    badges.extend(t[:1] for t in tasks)
                if rejected:
                    badges.insert(0, 'R')
                if badges:
                    painter.setPen(highlight_color)
                    painter.drawText(QRect(draw_rect.x() + 5, draw_rect.y() + 4, draw_rect.width() - 10, 22), Qt.AlignLeft | Qt.AlignTop, ' • '.join(badges))
                if selected:
                    painter.setPen(highlight_color)
                elif rejected:
                    painter.setPen(app_color(QApplication.instance(), "danger", "#be4646"))
                else:
                    painter.setPen(mid_color)
                painter.drawRect(draw_rect.adjusted(0, 0, -1, -1))

                # Compact selection checkbox in the upper-right corner.  The
                # corner avoids the task/reject badges at upper-left and the
                # filename area at the bottom.  Show an empty checkbox on hover
                # to make the selection affordance discoverable.
                show_checkbox = selected or row == self._hover
                box_started = self._select_started.get(row)
                box_fading = box_started is not None and select_ms > 0 and (now - box_started) * 1000.0 < select_ms
                if show_checkbox or box_fading:
                    box = self._checkbox_rect(draw_rect)
                    painter.save()
                    if box_fading and not (selected and row == self._hover):
                        t = min(1.0, (now - box_started) * 1000.0 / select_ms)
                        eased = max(0.0, min(1.0, select_curve.valueForProgress(t)))
                        if selected:
                            painter.setOpacity(eased)                  # fades in with the selection
                        elif row != self._hover:
                            painter.setOpacity(1.0 - eased)            # fades out after being cleared
                    painter.setPen(QColor(70, 70, 70, 210))
                    painter.setBrush(QColor(245, 245, 245, 225))
                    painter.drawRoundedRect(box, 3, 3)
                    if selected:
                        check_fill = highlight_color
                        check_fill.setAlpha(225)
                        painter.setBrush(check_fill)
                        painter.setPen(highlight_color)
                        painter.drawRoundedRect(box.adjusted(1, 1, -1, -1), 2, 2)
                        painter.setPen(QColor(255, 255, 255))
                        painter.setBrush(Qt.NoBrush)
                        painter.setRenderHint(QPainter.Antialiasing, True)
                        check = QPainterPath()
                        check.moveTo(box.left() + 5, box.center().y())
                        check.lineTo(box.left() + 9, box.bottom() - 5)
                        check.lineTo(box.right() - 4, box.top() + 5)
                        painter.drawPath(check)
                    painter.restore()
                painter.restore()
        finally:
            if painter.isActive():
                painter.end()
        self._animating = animating
        if animating and not self._anim_timer.isActive():
            self._anim_timer.start()
