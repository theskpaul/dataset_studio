"""A progress bar that always shows itself (2.16.1).

Reported: the download bar did not follow the colour theme and the endless (busy) animation often did not show. The native
styles draw the busy animation themselves, only while their own animation engine runs, and take their colours from palette roles
that, with the colours Dataset Studio sets, can end up equal to the window. ``ThemedProgressBar`` keeps QProgressBar's behaviour
(range, value, text, signals) and only paints itself: a visible track, the done part in the accent colour, and for an unknown
length a bar that slides back and forth. Colours are worked out at paint time from the current palette (same rules as
``ThemedSlider``), so a theme or light/dark switch shows at once. The animation timer runs only while the bar is visible, enabled
and endless, so an idle bar costs nothing.
"""
from __future__ import annotations

import math
import os
import time

from PySide6.QtCore import QEvent, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPalette
from PySide6.QtWidgets import QProgressBar

from .themed_slider import slider_colors

BUSY_PERIOD_S = 1.6          # one trip from left to right and back
BUSY_SHARE = 0.34            # the moving piece is this part of the track
FRAME_MS = 33


def _no_motion() -> bool:
    return os.environ.get("DATASET_STUDIO_NO_MOTION", "").strip() not in ("", "0")


def busy_span(width: float, now: float) -> tuple[float, float]:
    """Left and right edge (0..width) of the moving piece at time ``now`` seconds."""
    piece = width * BUSY_SHARE
    if _no_motion():
        return (width - piece) / 2, (width + piece) / 2
    phase = (now % BUSY_PERIOD_S) / BUSY_PERIOD_S                # 0..1
    eased = (1 - math.cos(phase * 2 * math.pi)) / 2               # 0 -> 1 -> 0, slow at both ends
    left = (width - piece) * eased
    return left, left + piece


def _readable_on(color: QColor) -> QColor:
    return QColor(0, 0, 0) if color.lightnessF() > 0.55 else QColor(255, 255, 255)


class ThemedProgressBar(QProgressBar):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._timer = QTimer(self)
        self._timer.setInterval(FRAME_MS)
        self._timer.timeout.connect(self.update)

    # -- animation only while it is needed ------------------------------------------------------
    def _endless(self) -> bool:
        return self.minimum() == 0 and self.maximum() == 0

    def _sync_timer(self):
        wanted = self._endless() and self.isVisible() and self.isEnabled() and not _no_motion()
        if wanted and not self._timer.isActive():
            self._timer.start()
        elif not wanted and self._timer.isActive():
            self._timer.stop()

    def setRange(self, minimum, maximum):                         # noqa: N802 (Qt name)
        super().setRange(minimum, maximum)
        self._sync_timer()

    def setMaximum(self, maximum):                                # noqa: N802
        super().setMaximum(maximum)
        self._sync_timer()

    def setMinimum(self, minimum):                                # noqa: N802
        super().setMinimum(minimum)
        self._sync_timer()

    def showEvent(self, event):                                   # noqa: N802
        super().showEvent(event)
        self._sync_timer()

    def hideEvent(self, event):                                   # noqa: N802
        super().hideEvent(event)
        self._sync_timer()

    def changeEvent(self, event):                                 # noqa: N802
        super().changeEvent(event)
        if event.type() in (QEvent.EnabledChange, QEvent.PaletteChange, QEvent.StyleChange, QEvent.ApplicationPaletteChange):
            self._sync_timer()
            self.update()

    def sizeHint(self):                                           # noqa: N802
        return QSize(160, 18 if self.isTextVisible() else 10)

    def minimumSizeHint(self):                                    # noqa: N802
        return QSize(24, 16 if self.isTextVisible() else 6)

    # -- painting ---------------------------------------------------------------------------------
    def paintEvent(self, event):                                  # noqa: N802
        colors = slider_colors(self.palette(), self.isEnabled())
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        if rect.width() <= 1 or rect.height() <= 1:
            return
        radius = min(rect.height() / 2, 7.0)
        track = QPainterPath()
        track.addRoundedRect(rect, radius, radius)
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.Antialiasing, True)
            painter.fillPath(track, colors["groove"])
            painter.setClipPath(track)
            fill_rect = None
            if self._endless():
                left, right = busy_span(rect.width(), time.monotonic())
                fill_rect = QRectF(rect.left() + left, rect.top(), right - left, rect.height())
            else:
                span = self.maximum() - self.minimum()
                fraction = 0.0 if span <= 0 else (self.value() - self.minimum()) / span
                fraction = max(0.0, min(1.0, fraction))
                if fraction > 0:
                    width = max(rect.height(), rect.width() * fraction) if fraction < 1.0 else rect.width()
                    fill_rect = QRectF(rect.left(), rect.top(), min(width, rect.width()), rect.height())
            if fill_rect is not None:
                piece = QPainterPath()
                piece.addRoundedRect(fill_rect, radius, radius)
                painter.fillPath(piece, colors["fill"])
            painter.setClipping(False)
            if self.isTextVisible() and not self._endless() and self.text():
                self._draw_text(painter, rect, fill_rect, colors)
        finally:
            painter.end()

    def _draw_text(self, painter, rect, fill_rect, colors):
        text = self.text()
        painter.setFont(self.font())
        flags = int(Qt.AlignCenter)
        painter.save()
        if fill_rect is not None:
            outside = QPainterPath()
            outside.addRect(rect)
            inside = QPainterPath()
            inside.addRect(fill_rect)
            painter.setClipPath(outside.subtracted(inside))
        painter.setPen(self.palette().color(QPalette.WindowText))
        painter.drawText(rect, flags, text)
        painter.restore()
        if fill_rect is not None:                        # the part over the accent colour gets a colour readable on it
            painter.save()
            painter.setClipRect(fill_rect)
            painter.setPen(_readable_on(colors["fill"]))
            painter.drawText(rect, flags, text)
            painter.restore()
