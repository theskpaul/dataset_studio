"""The launch screen: a rounded window with a slowly moving gradient behind the app name.

* Drawn by hand on a translucent window, so the corners are really round (needs a compositing
  desktop; KDE Plasma on Wayland always has one).
* The background is a deep tone of the accent colour with three soft colour blobs drifting over it.
  The movement is driven by the clock, not by a frame counter, so it is as fast on a slow machine
  as on a fast one.
* While the window is being built the event loop is busy, so the screen is repainted at each
  start-up step (``advance``). While the loop runs (the optional start delay, the fade-out) a timer
  repaints it about 30 times a second.
* Animation is off (a still gradient, no fade) when Settings > Animation duration is 0 or
  ``DATASET_STUDIO_NO_MOTION=1``.
"""
from __future__ import annotations

import math
import os
import time

from PySide6.QtCore import QEventLoop, QPointF, QRectF, QSettings, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor, QFont, QGuiApplication, QIcon, QLinearGradient, QPainter, QPainterPath, QPalette, QPen,
    QPixmap, QRadialGradient,
)
from PySide6.QtWidgets import QApplication, QSplashScreen

SIZE = QSize(700, 420)
SHADOW = 24                 # transparent margin that holds the soft shadow
RADIUS = 22
FRAME_MS = 33
FADE_OUT_S = 0.12          # short: in 2.14.4 a longer fade kept the splash up ~0.9 s after the window was ready


def motion_enabled(key: str = "splash.motion") -> bool:
    """Motion on? The splash shows before the main window (and the Animation Manager) exist, so the saved values are read directly:
    the master setting, then this animation's own switch ``anim/<key>/enabled`` (Animation Manager)."""
    if os.environ.get("DATASET_STUDIO_NO_MOTION", "").strip() not in ("", "0"):
        return False
    settings = QSettings("DatasetStudio", "DatasetStudio")
    if settings.value("ui/motion_duration_ms", 180, type=int) <= 0:
        return False
    return settings.value(f"anim/{key}/enabled", True, type=bool)


def fade_out_seconds() -> float:
    """Fade-out length: the manager's own value for ``splash.fade_out`` when set, else the default."""
    ms = QSettings("DatasetStudio", "DatasetStudio").value("anim/splash.fade_out/ms", int(FADE_OUT_S * 1000), type=int)
    return max(0.0, min(0.6, int(ms) / 1000.0))


def countdown_text(remaining_ms: int) -> str:
    """\"Ready - opening workspace in N seconds...\" with N counting down (rounded up, so it ends on 1, never on 0)."""
    seconds = max(1, -(-int(remaining_ms) // 1000))
    return f"Ready — opening workspace in {seconds} second{'' if seconds == 1 else 's'}…"


def _shifted(color: QColor, hue_degrees: float, saturation: float, lightness: float, alpha: float = 1.0) -> QColor:
    hue = (color.hslHueF() if color.hslHueF() >= 0 else 0.6) * 360.0
    return QColor.fromHslF(((hue + hue_degrees) % 360.0) / 360.0, saturation, lightness, alpha)


def is_dark_scheme() -> bool:
    hints = QGuiApplication.styleHints()
    scheme = getattr(hints, "colorScheme", None)
    if scheme is not None:
        value = scheme()
        if value == Qt.ColorScheme.Dark:
            return True
        if value == Qt.ColorScheme.Light:
            return False
    return QApplication.palette().color(QPalette.Window).lightness() < 128


def saved_accent() -> QColor:
    """The accent the user chose (or the desktop's), so the launch screen matches the app."""
    settings = QSettings("DatasetStudio", "DatasetStudio")
    if not settings.value("ui/use_system_accent_color", True, type=bool):
        color = QColor(str(settings.value("ui/manual_accent_color", "#3daee9")))
        if color.isValid():
            return color
    color = QApplication.palette().color(QPalette.Highlight)
    return color if color.isValid() else QColor("#3daee9")


class StartupSplash(QSplashScreen):
    skip_requested = Signal()

    def __init__(self, version: str = "", icon_path: str = "", accent: QColor | None = None):
        canvas = QPixmap(SIZE)
        canvas.fill(Qt.transparent)
        super().__init__(canvas, Qt.WindowStaysOnTopHint | Qt.FramelessWindowHint | Qt.SplashScreen)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.version = version
        self.icon = QIcon(icon_path) if icon_path and not icon_path.startswith("@") else QIcon()
        self.accent = accent if accent is not None and accent.isValid() else saved_accent()
        self.dark = is_dark_scheme()
        self._message = ""
        self._progress = 0.0           # what is drawn (eases toward the target)
        self._target = 0.0
        self._opacity = 1.0
        self._animated = motion_enabled()
        self._t0 = time.monotonic()
        self._skip_hint = False
        self._timer = QTimer(self)
        self._timer.setInterval(FRAME_MS)
        self._timer.timeout.connect(self._tick)

    # -- public ----------------------------------------------------------------------------
    def start(self):
        self.show()
        if self._animated:
            self._timer.start()
        self.repaint()
        QApplication.instance().processEvents()

    def showMessage(self, message, alignment=Qt.AlignBottom | Qt.AlignLeft, color=None):   # noqa: N802 (Qt name)
        self.advance(message)

    def advance(self, message=None, fraction=None):
        """Show a new status line / progress and repaint at once (no event loop)."""
        if message is not None:
            self._message = str(message)
        if fraction is not None:
            self._target = max(self._target, min(1.0, float(fraction)))
        if not self._animated:
            self._progress = self._target
        self.repaint()
        QGuiApplication.sync()          # push the frame to the compositor now

    def set_skip_hint(self, enabled: bool):
        self._skip_hint = bool(enabled)
        self.update()

    def finish(self, widget):
        """Fade out (when motion is on), then close like ``QSplashScreen.finish``."""
        self._target = 1.0
        self._timer.stop()
        fade = fade_out_seconds()
        if self._animated and fade > 0 and motion_enabled("splash.fade_out") and self.isVisible():
            loop = QEventLoop()
            started = time.monotonic()
            clock = QTimer()
            clock.setInterval(FRAME_MS // 2)

            def frame():
                fraction = (time.monotonic() - started) / fade
                self._progress = self._target
                self._opacity = max(0.0, 1.0 - fraction)
                self.update()
                if fraction >= 1.0:
                    loop.quit()

            clock.timeout.connect(frame)
            clock.start()
            QTimer.singleShot(int(fade * 1000) + 60, loop.quit)       # never wait longer than this
            loop.exec()
            clock.stop()
        if widget is not None and widget.isVisible():
            super().finish(widget)               # wait until that window is up, then close
        else:
            self.close()                         # the window is not shown yet (main() shows it after this)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.skip_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    # -- drawing ---------------------------------------------------------------------------
    def _tick(self):
        if self._progress < self._target:
            self._progress = min(self._target, self._progress + max(0.004, (self._target - self._progress) * 0.12))
        self.update()

    def _clock(self) -> float:
        return (time.monotonic() - self._t0) if self._animated else 0.0

    def _palette(self):
        accent = self.accent
        if self.dark:
            return {
                "bg0": _shifted(accent, 0, 0.38, 0.085), "bg1": _shifted(accent, 25, 0.42, 0.17),
                "blobs": [_shifted(accent, 0, 0.80, 0.52, 0.58), _shifted(accent, 55, 0.75, 0.50, 0.46),
                          _shifted(accent, -50, 0.70, 0.46, 0.42)],
                "text": QColor("#f4f6fb"), "muted": QColor(244, 246, 251, 170), "glass": QColor(255, 255, 255, 30),
                "edge": QColor(255, 255, 255, 46),
            }
        return {
            "bg0": _shifted(accent, 0, 0.45, 0.95), "bg1": _shifted(accent, 25, 0.55, 0.88),
            "blobs": [_shifted(accent, 0, 0.85, 0.66, 0.50), _shifted(accent, 55, 0.80, 0.70, 0.40),
                      _shifted(accent, -50, 0.75, 0.72, 0.38)],
            "text": QColor("#1c2028"), "muted": QColor(28, 32, 40, 150), "glass": QColor(255, 255, 255, 120),
            "edge": QColor(0, 0, 0, 40),
        }

    def paintEvent(self, event):   # noqa: N802 (Qt name)
        painter = QPainter(self)
        painter.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)
        painter.setOpacity(self._opacity)
        colors = self._palette()
        outer = QRectF(self.rect())
        card = outer.adjusted(SHADOW, SHADOW - 6, -SHADOW, -SHADOW - 6)
        self._paint_shadow(painter, card)
        path = QPainterPath()
        path.addRoundedRect(card, RADIUS, RADIUS)
        painter.save()
        painter.setClipPath(path)
        self._paint_background(painter, card, colors)
        painter.restore()
        painter.setPen(QPen(colors["edge"], 1))
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(card.adjusted(0.5, 0.5, -0.5, -0.5), RADIUS, RADIUS)
        self._paint_content(painter, card, colors)
        painter.end()

    @staticmethod
    def _paint_shadow(painter, card):
        painter.setPen(Qt.NoPen)
        for i in range(10):
            grow = i * 2.2
            painter.setBrush(QColor(0, 0, 0, 7))
            painter.drawRoundedRect(card.adjusted(-grow + 4, -grow + 8, grow - 4, grow + 8), RADIUS + grow, RADIUS + grow)

    def _paint_background(self, painter, card, colors):
        t = self._clock()
        # The base slowly turns: the gradient axis sweeps around the card centre.
        angle = t * 0.12
        centre = card.center()
        reach = max(card.width(), card.height()) * 0.7
        axis = QPointF(math.cos(angle) * reach, math.sin(angle) * reach)
        base = QLinearGradient(centre - axis, centre + axis)
        base.setColorAt(0.0, colors["bg0"])
        base.setColorAt(1.0, colors["bg1"])
        painter.fillRect(card, base)
        # Three soft blobs drifting on slow, different loops.
        for n, color in enumerate(colors["blobs"]):
            speed = 0.21 + n * 0.07
            x = centre.x() + math.sin(t * speed + n * 2.1) * card.width() * 0.34
            y = centre.y() + math.cos(t * speed * 0.83 + n * 1.3) * card.height() * 0.30
            radius = card.height() * (0.78 + 0.10 * math.sin(t * 0.4 + n))
            glow = QRadialGradient(QPointF(x, y), radius)
            glow.setColorAt(0.0, color)
            clear = QColor(color)
            clear.setAlpha(0)
            glow.setColorAt(1.0, clear)
            painter.fillRect(card, glow)
        # A little darkness at the bottom keeps the status text readable over any blob.
        shade = QLinearGradient(card.topLeft(), card.bottomLeft())
        shade.setColorAt(0.55, QColor(0, 0, 0, 0))
        shade.setColorAt(1.0, QColor(0, 0, 0, 70 if self.dark else 28))
        painter.fillRect(card, shade)

    def _paint_content(self, painter, card, colors):
        pad = 38
        left = card.left() + pad
        # Icon tile.
        tile = QRectF(left, card.top() + 44, 84, 84)
        painter.setPen(QPen(colors["edge"], 1))
        painter.setBrush(colors["glass"])
        painter.drawRoundedRect(tile, 22, 22)
        if not self.icon.isNull():
            painter.drawPixmap(tile.adjusted(14, 14, -14, -14).toRect(), self.icon.pixmap(56, 56))
        else:
            painter.setPen(colors["text"])
            mono = QFont(QApplication.font())
            mono.setPointSize(24)
            mono.setBold(True)
            painter.setFont(mono)
            painter.drawText(tile, Qt.AlignCenter, "DS")
        # Title block.
        title = QFont(QApplication.font())
        title.setPointSizeF(30)
        title.setWeight(QFont.DemiBold)
        painter.setFont(title)
        painter.setPen(colors["text"])
        text_left = tile.right() + 24
        painter.drawText(QRectF(text_left, tile.top() - 2, card.right() - text_left - pad, 46), Qt.AlignLeft | Qt.AlignVCenter, "Dataset Studio")
        sub = QFont(QApplication.font())
        sub.setPointSizeF(11.5)
        painter.setFont(sub)
        painter.setPen(colors["muted"])
        painter.drawText(QRectF(text_left, tile.top() + 46, card.right() - text_left - pad, 30), Qt.AlignLeft | Qt.AlignVCenter,
                         "Image + caption editor for AI datasets")
        # Version pill, top right.
        if self.version:
            pill_font = QFont(QApplication.font())
            pill_font.setPointSizeF(9.5)
            painter.setFont(pill_font)
            label = f"v{self.version}" if self.version[:1].isdigit() else self.version
            width = painter.fontMetrics().horizontalAdvance(label) + 22
            pill = QRectF(card.right() - pad - width, card.top() + 28, width, 26)
            painter.setPen(QPen(colors["edge"], 1))
            painter.setBrush(colors["glass"])
            painter.drawRoundedRect(pill, 13, 13)
            painter.setPen(colors["text"])
            painter.drawText(pill, Qt.AlignCenter, label)
        # Status line + progress.
        status = QFont(QApplication.font())
        status.setPointSizeF(10.5)
        painter.setFont(status)
        painter.setPen(colors["muted"])
        text = self._message or "Starting…"
        painter.drawText(QRectF(left, card.bottom() - 82, card.width() - 2 * pad, 24), Qt.AlignLeft | Qt.AlignVCenter, text)
        if self._skip_hint:
            painter.drawText(QRectF(left, card.bottom() - 82, card.width() - 2 * pad, 24), Qt.AlignRight | Qt.AlignVCenter, "Esc to skip")
        self._paint_progress(painter, QRectF(left, card.bottom() - 48, card.width() - 2 * pad, 5), colors)

    def _paint_progress(self, painter, track, colors):
        painter.setPen(Qt.NoPen)
        track_color = QColor(colors["text"])
        track_color.setAlpha(36)
        painter.setBrush(track_color)
        painter.drawRoundedRect(track, 2.5, 2.5)
        width = max(track.height(), track.width() * max(0.04, self._progress))
        fill = QRectF(track.left(), track.top(), width, track.height())
        bar = QLinearGradient(fill.topLeft(), fill.topRight())
        bar.setColorAt(0.0, _shifted(self.accent, -25, 0.85, 0.62))
        bar.setColorAt(1.0, _shifted(self.accent, 40, 0.90, 0.68))
        painter.setBrush(bar)
        painter.drawRoundedRect(fill, 2.5, 2.5)
        if self._animated:         # a soft glint travelling along the filled part
            glint_x = fill.left() + ((self._clock() * 0.9) % 1.0) * fill.width()
            glint = QLinearGradient(glint_x - 40, 0, glint_x + 40, 0)
            clear = QColor(255, 255, 255, 0)
            glint.setColorAt(0.0, clear)
            glint.setColorAt(0.5, QColor(255, 255, 255, 120))
            glint.setColorAt(1.0, clear)
            painter.save()
            clip = QPainterPath()
            clip.addRoundedRect(fill, 2.5, 2.5)
            painter.setClipPath(clip)
            painter.setBrush(glint)
            painter.drawRect(fill)
            painter.restore()
