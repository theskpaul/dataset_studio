from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPalette, QPen
from PySide6.QtWidgets import QWidget

from ..crop_utils import apply_size_constraint, resize_crop_with_ratio


class CropPreviewWidget(QWidget):
    """Interactive image crop preview with optional aspect-ratio enforcement."""
    cropChanged = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.image = QImage()
        self.crop = QRect()
        self.ratio = None
        self.enforce_ratio = True
        self._drag_mode = None
        self._drag_start = QPoint()
        self._drag_start_image = QPoint()
        self._drag_origin = QRect()
        self._set_cursor_for_mode(None)
        self.setMinimumSize(440, 300)
        self.MIN_CROP_WIDTH = 64
        self.MIN_CROP_HEIGHT = 64
        self.size_mode = "minimum"
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)

    def set_image(self, image: QImage):
        self.image = image
        # The splitter minimum is established after the first layout from the
        # actual on-screen image width. This keeps a useful image visible while
        # still allowing the preview pane to be resized substantially.
        self.setMinimumWidth(440)
        self._reset_crop()
        self.update()

    def lock_minimum_width_to_displayed_image(self, extra=64):
        display = self.image_display_rect()
        if display.isNull():
            return
        self.setMinimumWidth(max(self.minimumWidth(), 440, display.width() + int(extra)))

    def set_ratio(self, ratio):
        self.ratio = ratio
        self._reset_crop()
        self.update()

    def set_enforce_ratio(self, enabled: bool):
        self.enforce_ratio = bool(enabled)
        self._reset_crop()
        self.update()

    def set_min_crop_size(self, width, height):
        self.MIN_CROP_WIDTH = max(2, int(width))
        self.MIN_CROP_HEIGHT = max(2, int(height))
        self._apply_size_mode()
        self.update()

    def set_size_mode(self, mode):
        self.size_mode = mode
        self._apply_size_mode()
        self.update()

    def _apply_size_mode(self):
        if self.image.isNull() or self.crop.isNull():
            return
        rect = (self.crop.left(), self.crop.top(), self.crop.width(), self.crop.height())
        left, top, width, height = apply_size_constraint(
            rect, self.MIN_CROP_WIDTH, self.MIN_CROP_HEIGHT,
            (self.image.width(), self.image.height()),
            self.ratio if self.enforce_ratio else None, self.size_mode,
        )
        self.crop = QRect(left, top, width, height)
        self.cropChanged.emit(self.crop)

    def _reset_crop(self):
        if self.image.isNull():
            self.crop = QRect()
            return
        iw, ih = self.image.width(), self.image.height()
        if self.ratio and self.enforce_ratio:
            if iw / ih >= self.ratio:
                h = int(ih * 0.82)
                w = max(1, round(h * self.ratio))
            else:
                w = int(iw * 0.82)
                h = max(1, round(w / self.ratio))
        else:
            w, h = int(iw * 0.82), int(ih * 0.82)
        if self.ratio and self.enforce_ratio:
            min_w = max(2, self.MIN_CROP_WIDTH)
            min_h = max(2, self.MIN_CROP_HEIGHT)
            min_w = max(min_w, round(min_h * self.ratio))
            min_h = max(min_h, round(min_w / self.ratio))
            if w < min_w:
                w = min_w
                h = max(h, round(w / self.ratio))
            if h < min_h:
                h = min_h
                w = max(w, round(h * self.ratio))
        else:
            w = max(w, self.MIN_CROP_WIDTH)
            h = max(h, self.MIN_CROP_HEIGHT)
        w, h = min(iw, max(1, w)), min(ih, max(1, h))
        if self.ratio and self.enforce_ratio:
            if w / h > self.ratio:
                w = max(1, round(h * self.ratio))
            else:
                h = max(1, round(w / self.ratio))
        self.crop = QRect((iw - w) // 2, (ih - h) // 2, w, h)
        self.cropChanged.emit(self.crop)

    def image_display_rect(self):
        if self.image.isNull():
            return QRect()
        margin = 14
        avail_w = max(1, self.width() - margin * 2)
        avail_h = max(1, self.height() - margin * 2)
        scale = min(avail_w / self.image.width(), avail_h / self.image.height())
        w = max(1, round(self.image.width() * scale))
        h = max(1, round(self.image.height() * scale))
        return QRect((self.width() - w) // 2, (self.height() - h) // 2, w, h)

    def _image_to_widget(self, point: QPoint):
        rect = self.image_display_rect()
        if rect.isNull():
            return QPoint()
        x = rect.left() + point.x() * rect.width() / max(1, self.image.width())
        y = rect.top() + point.y() * rect.height() / max(1, self.image.height())
        return QPoint(round(x), round(y))

    def _widget_to_image(self, point: QPoint):
        rect = self.image_display_rect()
        if rect.isNull():
            return QPoint()
        x = round((point.x() - rect.left()) * self.image.width() / max(1, rect.width()))
        y = round((point.y() - rect.top()) * self.image.height() / max(1, rect.height()))
        return QPoint(max(0, min(self.image.width(), x)), max(0, min(self.image.height(), y)))

    def _handle_at(self, pos: QPoint):
        display_crop = self._image_to_widget(QPoint(self.crop.x(), self.crop.y()))
        display_right = self._image_to_widget(QPoint(self.crop.right(), self.crop.bottom()))
        rect = QRect(display_crop, display_right).normalized()
        radius = 9
        points = {
            "tl": rect.topLeft(), "tr": rect.topRight(), "bl": rect.bottomLeft(), "br": rect.bottomRight(),
            "t": QPoint(rect.center().x(), rect.top()), "b": QPoint(rect.center().x(), rect.bottom()),
            "l": QPoint(rect.left(), rect.center().y()), "r": QPoint(rect.right(), rect.center().y()),
        }
        for name, point in points.items():
            if self.size_mode == "fixed":
                break
            if (pos - point).manhattanLength() <= radius:
                return name
        if rect.contains(pos):
            return "move"
        return None

    def _set_cursor_for_mode(self, mode):
        cursors = {
            "tl": Qt.SizeFDiagCursor, "br": Qt.SizeFDiagCursor,
            "tr": Qt.SizeBDiagCursor, "bl": Qt.SizeBDiagCursor,
            "t": Qt.SizeVerCursor, "b": Qt.SizeVerCursor,
            "l": Qt.SizeHorCursor, "r": Qt.SizeHorCursor,
            "move": Qt.SizeAllCursor,
        }
        self.setCursor(cursors.get(mode, Qt.ArrowCursor))

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton or self.image.isNull():
            return super().mousePressEvent(event)
        mode = self._handle_at(event.position().toPoint())
        if mode is None:
            # Clicking outside the current selection is intentionally inert.
            # A crop is created/repositioned only by dragging the existing
            # selection or one of its resize handles.
            event.accept()
            return
        self._drag_mode = mode
        self._drag_start = event.position().toPoint()
        self._drag_start_image = self._widget_to_image(self._drag_start)
        self._drag_origin = QRect(self.crop)
        self._set_cursor_for_mode(mode)
        event.accept()

    def mouseMoveEvent(self, event):
        pos = event.position().toPoint()
        if self._drag_mode:
            self._update_crop(pos)
        else:
            self._set_cursor_for_mode(self._handle_at(pos))
        event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._drag_mode = None
            self._set_cursor_for_mode(self._handle_at(event.position().toPoint()))
            self.cropChanged.emit(self.crop)
            self.update()
        event.accept()

    def _update_crop(self, pos: QPoint):
        current = self._widget_to_image(pos)
        iw, ih = self.image.width(), self.image.height()
        if iw <= 0 or ih <= 0:
            return
        origin = (self._drag_origin.left(), self._drag_origin.top(), self._drag_origin.width(), self._drag_origin.height())
        rect = resize_crop_with_ratio(
            origin,
            (current.x(), current.y()),
            self._drag_mode,
            (iw, ih),
            self.ratio if self.enforce_ratio else None,
            self.MIN_CROP_WIDTH,
            self.MIN_CROP_HEIGHT,
            drag_start=(self._drag_start_image.x(), self._drag_start_image.y()) if self._drag_mode == "move" else None,
        )
        self.crop = QRect(*rect)
        self.cropChanged.emit(self.crop)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), self.palette().color(QPalette.Base))
        if self.image.isNull():
            painter.setPen(self.palette().color(QPalette.Text))
            painter.drawText(self.rect(), Qt.AlignCenter, "No image selected")
            return
        display = self.image_display_rect()
        painter.drawImage(display, self.image)
        crop_display = QRect(
            self._image_to_widget(QPoint(self.crop.left(), self.crop.top())),
            self._image_to_widget(QPoint(self.crop.right(), self.crop.bottom())),
        ).normalized()
        overlay = QColor(0, 0, 0, 145)
        painter.fillRect(display, overlay)
        source_crop = self.image.copy(self.crop)
        painter.drawImage(crop_display, source_crop)
        painter.setPen(QPen(self.palette().color(QPalette.Highlight), 2))
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(crop_display)
        handle_brush = self.palette().color(QPalette.Highlight)
        painter.setBrush(handle_brush)
        painter.setPen(Qt.NoPen)
        for point in (crop_display.topLeft(), crop_display.topRight(), crop_display.bottomLeft(), crop_display.bottomRight()):
            painter.drawEllipse(point, 4, 4)
