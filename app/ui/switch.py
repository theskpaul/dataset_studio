"""A toggle switch (pill with a round knob) that behaves exactly like a check box.

``ToggleSwitch`` is a ``QCheckBox``: ``toggled``, ``isChecked``, ``setChecked``, ``setText``, ``setEnabled`` and the keyboard
(Space) work as before, so code that used a check box needs no change. Only the painting differs. Colours come from the palette
(on = Highlight; off = an outline, a faint fill and a knob blended from the text colour, so it stands out on any background), so themes, colour schemes and the dark switch keep working. No animation and no timers.
"""
from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPalette, QPen
from PySide6.QtWidgets import QApplication, QCheckBox, QSizePolicy

TRACK_W, TRACK_H, GAP, KNOB_PAD = 38, 20, 10, 3


def _blend(bottom: QColor, top: QColor, amount: float) -> QColor:
    return QColor.fromRgbF(*(bottom.getRgbF()[i] + (top.getRgbF()[i] - bottom.getRgbF()[i]) * amount for i in range(3)))


def off_colors(palette, group=QPalette.Active):
    """``(outline, fill, knob)`` of a switch that is off. The outline is at least 3:1 against the window colour."""
    from ..color_scheme import contrast_ratio
    window, text = QColor(palette.color(group, QPalette.Window)), QColor(palette.color(group, QPalette.WindowText))
    window.setAlpha(255)
    text.setAlpha(255)
    outline = text
    for amount in (0.55, 0.65, 0.75, 0.85, 1.0):
        outline = _blend(window, text, amount)
        if contrast_ratio(outline, window) >= 3.0:
            break
    return outline, _blend(window, text, 0.14), outline


class ToggleSwitch(QCheckBox):
    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)

    def sizeHint(self) -> QSize:
        metrics = self.fontMetrics()
        text_w = metrics.horizontalAdvance(self.text()) if self.text() else 0
        return QSize(TRACK_W + (GAP + text_w if text_w else 0) + 4, max(TRACK_H + 6, metrics.height() + 6))

    def minimumSizeHint(self) -> QSize:
        return QSize(TRACK_W + 4, TRACK_H + 6)

    def hitButton(self, pos) -> bool:                  # the whole row is clickable, not only the pill
        return self.rect().contains(pos)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        palette, enabled, on = QApplication.palette(), self.isEnabled(), self.isChecked()
        group = QPalette.Active if enabled else QPalette.Disabled
        top = (self.height() - TRACK_H) / 2
        track = QRectF(2, top, TRACK_W, TRACK_H)
        knob_d = TRACK_H - 2 * KNOB_PAD
        if on:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(palette.color(group, QPalette.Highlight)))
            painter.drawRoundedRect(track, TRACK_H / 2, TRACK_H / 2)
            knob_x = track.right() - KNOB_PAD - knob_d
            knob = QColor(palette.color(group, QPalette.HighlightedText))
        else:
            outline, fill, knob = off_colors(palette, group)
            if not enabled:
                for color in (outline, fill, knob):
                    color.setAlphaF(0.55)
            painter.setPen(QPen(outline, 1.5))
            painter.setBrush(fill)
            painter.drawRoundedRect(track.adjusted(0.75, 0.75, -0.75, -0.75), TRACK_H / 2, TRACK_H / 2)
            painter.setPen(Qt.NoPen)
            knob_x = track.left() + KNOB_PAD
        painter.setBrush(knob)
        painter.drawEllipse(QRectF(knob_x, top + KNOB_PAD, knob_d, knob_d))
        if self.hasFocus():
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(palette.color(QPalette.Highlight), 1.5))
            painter.drawRoundedRect(track.adjusted(-2, -2, 2, 2), TRACK_H / 2 + 2, TRACK_H / 2 + 2)
        if self.text():
            painter.setPen(palette.color(group, QPalette.WindowText))
            text_rect = QRectF(TRACK_W + GAP + 2, 0, self.width() - TRACK_W - GAP - 4, self.height())
            painter.drawText(text_rect, int(Qt.AlignVCenter | Qt.AlignLeft | Qt.TextShowMnemonic), self.text())
