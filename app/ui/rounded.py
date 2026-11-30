"""Optional rounded corners for pictures (2.17.1): the strip thumbnails, the Browse tiles and the main workspace image.

One rule for all three: the corner radius is the Appearance > "Rounded corners" value (the ``ds_corner_radius`` application
property) plus a small ``extra`` (bigger pictures get a slightly bigger curve), and it is used only while Appearance >
"Round pictures too" is on (``ds_round_images``). Rounded corners at 0 px mean square pictures, as before.
"""
from __future__ import annotations

from PySide6.QtCore import QRect, QRectF, Qt
from PySide6.QtGui import QPainter, QPainterPath
from PySide6.QtWidgets import QApplication, QLabel


def image_radius(extra: int = 0) -> float:
    """Corner radius (px) for a picture right now; ``0.0`` = square (option off, or the theme has no rounding)."""
    app = QApplication.instance()
    if app is None or not bool(app.property("ds_round_images") if app.property("ds_round_images") is not None else True):
        return 0.0
    try:
        base = int(app.property("ds_corner_radius") or 0)
    except (TypeError, ValueError):
        return 0.0
    return float(base + extra) if base > 0 else 0.0


def rounded_path(rect, radius: float) -> QPainterPath:
    path = QPainterPath()
    box = QRectF(rect)
    radius = max(0.0, min(float(radius), box.width() / 2, box.height() / 2))
    path.addRoundedRect(box, radius, radius)
    return path


class RoundedImageLabel(QLabel):
    """A QLabel whose picture has rounded corners (when the option is on). Everything else is a normal QLabel."""

    RADIUS_EXTRA = 2

    def paintEvent(self, event):                       # noqa: N802 (Qt name)
        pixmap = self.pixmap()
        radius = image_radius(self.RADIUS_EXTRA)
        if radius <= 0 or pixmap is None or pixmap.isNull():
            super().paintEvent(event)
            return
        ratio = pixmap.devicePixelRatio() or 1.0
        w, h = round(pixmap.width() / ratio), round(pixmap.height() / ratio)
        box = self.contentsRect()
        target = QRect(box.x() + (box.width() - w) // 2, box.y() + (box.height() - h) // 2, w, h)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
        painter.setClipPath(rounded_path(target, radius))
        painter.drawPixmap(target, pixmap)
        painter.end()
