"""Smooth transitions, in one place.

Every animation in the app goes through this module so they all share one speed, one easing and
one off switch. Since 2.17.0 each animation also has a key in ``app/animation_manager.py`` (on/off, length and curve per
animation, edited in Settings > General > Animation Manager); pass ``key=`` to use it:

* Settings > Animation duration (``ui/motion_duration_ms``, 0 = no animation at all).
* The environment variable ``DATASET_STUDIO_NO_MOTION=1`` (also off when Qt reports reduced effects).

What moves:

* ``handle_show``      every tab / stacked page fades in when it is switched to (hooked once,
                       the first time it is shown). Dialog windows do not fade (see below).
* ``fade_in``          a short fade for one widget (the main picture, a new panel ...).
* ``animate_height``   slide a bar open or closed (Browse selection bar).
* ``animate_splitter`` slide a splitter to new sizes (Tag Manager token list).
* ``animate_value``    a plain eased number, for anything else (progress bars, the splash).
* ``SmoothWheel``      a mouse wheel over the picture strip glides instead of jumping (2.15.0).

Animations are always short (at most 600 ms), never block, and clean up after themselves: the
opacity effect used for a fade is removed again when the fade ends, so a finished widget costs
nothing to paint.
"""
from __future__ import annotations

import os

from PySide6.QtCore import QAbstractAnimation, QEasingCurve, QEvent, QObject, QPropertyAnimation, QVariantAnimation
from PySide6.QtWidgets import (
    QApplication, QColorDialog, QDialog, QFileDialog, QFontDialog, QGraphicsOpacityEffect,
    QStackedWidget, QTabWidget,
)
from shiboken6 import isValid

from . import animation_manager as am

DEFAULT_MS = 180
MAX_MS = 600
_HOOKED = "_ds_motion_hooked"
_NATIVE_DIALOGS = (QFileDialog, QColorDialog, QFontDialog)   # the platform draws these itself


def motion_duration(settings, default=DEFAULT_MS):
    """Return a bounded duration, honoring Qt's reduced-effects hint."""
    if os.environ.get("DATASET_STUDIO_NO_MOTION", "").strip() not in ("", "0"):
        return 0
    app = QApplication.instance()
    hints = app.styleHints() if app is not None else None
    if hints is not None and hasattr(hints, "useHoverEffects") and not hints.useHoverEffects():
        return 0
    if settings is None:
        return default
    return max(0, min(600, int(settings.value("ui/motion_duration_ms", default, type=int))))


def _bounded(settings, duration=None, key=None):
    """The wanted duration, never longer than the user's setting (so 0 / the env switch always wins).

    With ``key`` (an animation of ``animation_manager``) the manager decides: its own on/off, length and master cap.
    """
    if key is not None:
        return am.get().duration(key, duration, settings)
    limit = motion_duration(settings)
    return limit if duration is None else max(0, min(limit, MAX_MS, int(duration)))


def _curve(key, default=QEasingCurve.OutCubic):
    return am.get().easing(key) if key is not None else default


def _live(obj):
    return obj is not None and isValid(obj)


def _keep(owner, name, animation):
    """Hold the newest animation of a kind on its widget and stop the one it replaces."""
    old = getattr(owner, name, None)
    if _live(old) and old.state() == QAbstractAnimation.Running:
        old.stop()
    setattr(owner, name, animation)


def fade_in(widget, settings, duration=None, start=0.0, key=None):
    """Fade ``widget`` in. Returns the animation, or ``None`` when motion is off."""
    if not _live(widget):
        return None
    duration = _bounded(settings, duration, key)
    if duration == 0:
        return None
    effect = QGraphicsOpacityEffect(widget)
    effect.setOpacity(start)
    widget.setGraphicsEffect(effect)
    animation = QPropertyAnimation(effect, b"opacity", widget)
    animation.setDuration(duration)
    animation.setStartValue(start)
    animation.setEndValue(1.0)
    animation.setEasingCurve(_curve(key))

    def finished():
        # Drop the effect so the finished widget paints normally (and is not cached as a pixmap).
        if _live(widget) and _live(effect) and widget.graphicsEffect() == effect:
            widget.setGraphicsEffect(None)

    animation.finished.connect(finished)
    _keep(widget, "_ds_fade", animation)
    animation.start(QAbstractAnimation.DeleteWhenStopped)
    return animation


def animate_value(parent, start, end, duration, apply, easing=QEasingCurve.OutCubic, done=None):
    """Run ``apply(value)`` for an eased number from ``start`` to ``end``. Returns the animation."""
    animation = QVariantAnimation(parent)
    animation.setStartValue(start)
    animation.setEndValue(end)
    animation.setDuration(max(0, int(duration)))
    animation.setEasingCurve(easing)
    animation.valueChanged.connect(lambda value: apply(value))
    if done is not None:
        animation.finished.connect(done)
    animation.start(QAbstractAnimation.DeleteWhenStopped)
    return animation


def animate_height(widget, settings, visible, full_height=None, duration=None, key=None):
    """Slide ``widget`` open (``visible``) or closed. With motion off it just shows or hides."""
    if not _live(widget):
        return None
    duration = _bounded(settings, duration, key)
    if duration == 0 or not widget.window().isVisible():
        widget.setMaximumHeight(16777215)
        widget.setVisible(visible)
        return None
    target = full_height or max(widget.sizeHint().height(), widget.minimumSizeHint().height())
    if visible:
        if widget.isVisible() and widget.maximumHeight() >= 16777215:
            return None                                     # already fully open
        widget.setMaximumHeight(0 if not widget.isVisible() else widget.height())
        widget.show()
        start, end = widget.maximumHeight(), target
    else:
        if not widget.isVisible():
            return None
        start, end = widget.height(), 0
    animation = QPropertyAnimation(widget, b"maximumHeight", widget)
    animation.setDuration(duration)
    animation.setStartValue(start)
    animation.setEndValue(end)
    animation.setEasingCurve(_curve(key))

    def finished():
        if not _live(widget):
            return
        widget.setMaximumHeight(16777215)
        if not visible:
            widget.hide()

    animation.finished.connect(finished)
    _keep(widget, "_ds_slide", animation)
    animation.start(QAbstractAnimation.DeleteWhenStopped)
    return animation


def animate_splitter(splitter, sizes, settings, done=None, duration=None, key=None):
    """Slide a splitter from its current sizes to ``sizes``. With motion off it jumps."""
    if not _live(splitter):
        return None
    sizes = [int(v) for v in sizes]
    duration = _bounded(settings, duration, key)
    current = splitter.sizes()
    if duration == 0 or len(current) != len(sizes) or not splitter.isVisible():
        splitter.setSizes(sizes)
        if done is not None:
            done()
        return None

    def apply(fraction):
        if _live(splitter):
            splitter.setSizes([round(a + (b - a) * fraction) for a, b in zip(current, sizes)])

    def finished():
        if _live(splitter):
            splitter.setSizes(sizes)
        if done is not None:
            done()

    animation = animate_value(splitter, 0.0, 1.0, duration, apply, easing=_curve(key), done=finished)
    _keep(splitter, "_ds_splitter_anim", animation)
    return animation


def _fade_current_page(widget, settings):
    if not _live(widget):
        return
    page = widget.currentWidget()
    if page is not None and _live(page) and page.isVisible():
        fade_in(page, settings, duration=160, key="page.fade")


def _hook_pages(widget, settings):
    if widget.property(_HOOKED):
        return
    widget.setProperty(_HOOKED, True)
    widget.currentChanged.connect(lambda _index, w=widget: _fade_current_page(w, settings))


def handle_show(obj, settings):
    """Called for every ``QEvent.Show`` the app filter sees. Cheap for everything that is not a dialog or a page set."""
    if isinstance(obj, QDialog):
        # Since 2.14.10 a dialog window is NOT faded. A fade puts an opacity effect on a top-level
        # window whose surface has no alpha channel: the first frames come out black (the black
        # flash on Browse, Tag Manager, Settings and Shortcuts) and every frame re-renders the
        # whole window into a pixmap (the lag). Pages inside a dialog still fade.
        return
    elif isinstance(obj, (QTabWidget, QStackedWidget)):
        if isinstance(obj, QStackedWidget) and isinstance(obj.parentWidget(), QTabWidget):
            return                                          # a tab widget's own page stack: the tab widget handles it
        _hook_pages(obj, settings)


class SmoothWheel(QObject):
    """Make the mouse wheel glide over a scrolling view (the picture strip).

    A wheel notch moves the target; the scroll bar eases to it (retargeting while it is still moving, so fast spinning
    stays smooth and ends exactly where the notches add up). Touch pads send pixel deltas, which are already smooth: those
    are left to Qt. With motion off (0 ms, the environment switch) every event is left to Qt too.

    ``vertical_wheel_scrolls_horizontally``: the strip is horizontal, so the usual wheel (vertical delta) moves it sideways.
    """

    STEP = 1.0                                   # pixels of scroll per 1/8 degree of wheel; 120 units = one notch

    def __init__(self, view, settings, horizontal=True, notch_pixels=120, key="strip.wheel"):
        super().__init__(view)
        self._view = view
        self._settings = settings
        self._horizontal = horizontal
        self._notch = notch_pixels
        self._key = key
        self._target = None
        self._animation = None
        view.viewport().installEventFilter(self)

    def _bar(self):
        return self._view.horizontalScrollBar() if self._horizontal else self._view.verticalScrollBar()

    def eventFilter(self, obj, event):
        if event.type() != QEvent.Wheel or not _live(self._view):
            return False
        if not event.pixelDelta().isNull() or event.modifiers():
            return False                                  # touch pad, or Ctrl/Shift combinations: Qt's own handling
        duration = _bounded(self._settings, 170, self._key)
        if duration == 0:
            return False
        delta = event.angleDelta().y() or event.angleDelta().x()
        if not delta:
            return False
        bar = self._bar()
        if bar.maximum() <= bar.minimum():
            return False
        base = self._target if self._target is not None and self._animation is not None and self._animation.state() == QAbstractAnimation.Running else bar.value()
        self._target = max(bar.minimum(), min(bar.maximum(), round(base - delta / 120.0 * self._notch)))
        if self._animation is not None and _live(self._animation) and self._animation.state() == QAbstractAnimation.Running:
            self._animation.stop()
        self._animation = animate_value(self._view, bar.value(), self._target, duration,
                                        lambda v: bar.setValue(int(v)) if _live(bar) else None, easing=_curve(self._key))
        event.accept()
        return True
