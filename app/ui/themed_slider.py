"""A slider that always shows its groove (2.14.20).

Reported: the track of the sliders was white in a light theme and black in a dark one, so it could not be told from the
background in either. The native styles take the track colours from palette roles that, with the colours Dataset Studio sets, end
up equal to the window or the text. ``ThemedSlider`` keeps QSlider's behaviour (mouse, keys, ranges, signals, hit testing by the
style) and only paints itself: a groove that is clearly visible on the window colour, the part up to the handle in the accent
colour, and a round handle with a ring. Every colour is worked out at paint time from the current palette and checked for
contrast, so a theme, colour scheme, accent or light/dark switch shows at once, with no style sheet and no re-polish.
"""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPalette, QPen
from PySide6.QtWidgets import QSlider, QStyle, QStyleOptionSlider

from ..color_scheme import contrast_ratio

GROOVE_MIN_CONTRAST = 2.2       # groove against the window
FILL_MIN_CONTRAST = 2.2         # accent part against the groove-free window


def _opaque(color: QColor) -> QColor:
    c = QColor(color)
    c.setAlpha(255)
    return c


def _mix(a: QColor, b: QColor, amount: float) -> QColor:
    """``amount`` of b over a."""
    return QColor.fromRgbF(*(a.getRgbF()[i] + (b.getRgbF()[i] - a.getRgbF()[i]) * amount for i in range(3)))


def slider_colors(palette: QPalette, enabled: bool = True) -> dict:
    """Groove, filled part, handle fill and handle ring for ``palette``; each one readable on the window colour."""
    window = _opaque(palette.color(QPalette.Window))
    text = _opaque(palette.color(QPalette.WindowText))
    accent = _opaque(palette.color(QPalette.Highlight))
    groove = text
    for amount in (0.22, 0.28, 0.34, 0.40, 0.48, 0.58, 0.70):
        groove = _mix(window, text, amount)
        if contrast_ratio(groove, window) >= GROOVE_MIN_CONTRAST:
            break
    fill = accent
    for amount in (0.0, 0.15, 0.3, 0.45, 0.6, 0.8, 1.0):      # pull a weak accent (dark red on dark, pale on light) toward the text colour
        fill = _mix(accent, text, amount)
        if contrast_ratio(fill, window) >= FILL_MIN_CONTRAST:
            break
    handle = _mix(window, text, 0.92)                          # near the text colour: light on dark themes, dark on light ones
    ring = fill
    colors = {"groove": groove, "fill": fill, "handle": handle, "ring": ring, "window": window}
    if not enabled:
        for key in ("fill", "handle", "ring"):
            colors[key] = _mix(window, colors[key], 0.45)
        colors["groove"] = _mix(window, groove, 0.7)
    return colors


class ThemedSlider(QSlider):
    GROOVE_HEIGHT = 5
    HANDLE = 16

    def __init__(self, orientation=Qt.Horizontal, parent=None):
        super().__init__(orientation, parent)
        self.setAttribute(Qt.WA_Hover, True)
        self.setMinimumHeight(self.HANDLE + 8) if orientation == Qt.Horizontal else self.setMinimumWidth(self.HANDLE + 8)

    def paintEvent(self, event):                                # noqa: N802 (Qt name)
        option = QStyleOptionSlider()
        self.initStyleOption(option)
        style = self.style()
        groove = style.subControlRect(QStyle.CC_Slider, option, QStyle.SC_SliderGroove, self)
        handle = style.subControlRect(QStyle.CC_Slider, option, QStyle.SC_SliderHandle, self)
        colors = slider_colors(self.palette(), self.isEnabled())
        horizontal = self.orientation() == Qt.Horizontal
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.Antialiasing, True)
            thick = float(self.GROOVE_HEIGHT)
            if horizontal:
                track = QRectF(groove.left(), handle.center().y() - thick / 2 + 0.5, groove.width(), thick)
                reach = QRectF(track.left(), track.top(), max(0.0, handle.center().x() - track.left()), thick)
                if self.invertedAppearance():
                    reach = QRectF(handle.center().x(), track.top(), max(0.0, track.right() - handle.center().x()), thick)
            else:
                track = QRectF(handle.center().x() - thick / 2 + 0.5, groove.top(), thick, groove.height())
                reach = QRectF(track.left(), handle.center().y(), thick, max(0.0, track.bottom() - handle.center().y()))
                if self.invertedAppearance():
                    reach = QRectF(track.left(), track.top(), thick, max(0.0, handle.center().y() - track.top()))
            painter.setPen(Qt.NoPen)
            painter.setBrush(colors["groove"])
            painter.drawRoundedRect(track, thick / 2, thick / 2)
            painter.setBrush(colors["fill"])
            painter.drawRoundedRect(reach, thick / 2, thick / 2)
            size = float(min(self.HANDLE, max(handle.width(), handle.height())))
            knob = QRectF(0, 0, size, size)
            knob.moveCenter(QRectF(handle).center())
            active = bool(option.state & (QStyle.State_MouseOver | QStyle.State_Sunken)) or self.hasFocus()
            ring = QPen(colors["ring"], 2.5 if active else 2.0)
            painter.setPen(ring)
            painter.setBrush(colors["handle"])
            painter.drawEllipse(knob.adjusted(1, 1, -1, -1))
        finally:
            painter.end()
