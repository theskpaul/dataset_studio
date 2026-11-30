"""Animations (app/motion.py), the Tag Manager / Browse polish and the launch screen."""
import os

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QEventLoop, QSettings, QTimer
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QSplitter, QTabWidget, QVBoxLayout, QWidget

from app import motion


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def moving(monkeypatch):
    monkeypatch.delenv("DATASET_STUDIO_NO_MOTION", raising=False)
    settings = QSettings("DatasetStudioTest", "motion")
    settings.setValue("ui/motion_duration_ms", 60)
    # The offscreen platform reports "no hover effects", which the app reads as reduced motion.
    monkeypatch.setattr(motion, "motion_duration", lambda _settings, default=180: 60)
    return settings


def pump(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def test_env_switch_and_zero_duration_turn_motion_off(app, monkeypatch):
    settings = QSettings("DatasetStudioTest", "motion")
    settings.setValue("ui/motion_duration_ms", 100)
    monkeypatch.setenv("DATASET_STUDIO_NO_MOTION", "1")
    assert motion.motion_duration(settings) == 0
    monkeypatch.delenv("DATASET_STUDIO_NO_MOTION")
    settings.setValue("ui/motion_duration_ms", 0)
    assert motion.fade_in(QWidget(), settings) is None
    settings.setValue("ui/motion_duration_ms", 9999)
    assert motion.motion_duration(settings) <= 600


def test_fade_in_removes_its_effect_when_done(app, moving):
    widget = QLabel("x")
    widget.show()
    assert motion.fade_in(widget, moving) is not None
    assert widget.graphicsEffect() is not None
    pump(200)
    assert widget.graphicsEffect() is None


def test_dialog_does_not_fade_and_tab_page_fades_on_switch(app, moving):
    class Host:
        settings = moving
    dialog = QDialog()
    tabs = QTabWidget()
    tabs.addTab(QLabel("a"), "a"); tabs.addTab(QLabel("b"), "b")
    QVBoxLayout(dialog).addWidget(tabs)
    dialog.show()
    motion.handle_show(dialog, moving)
    assert dialog.graphicsEffect() is None             # a dialog window never fades (black flash + lag)
    motion.handle_show(tabs, moving)
    tabs.setCurrentIndex(1)
    assert tabs.currentWidget().graphicsEffect() is not None
    pump(250)
    assert dialog.graphicsEffect() is None and tabs.currentWidget().graphicsEffect() is None
    dialog.close()


def test_splitter_slides_to_target_and_bar_height_restores(app, moving):
    window = QWidget(); layout = QVBoxLayout(window)
    splitter = QSplitter(); splitter.addWidget(QLabel("a")); splitter.addWidget(QLabel("b"))
    bar = QLabel("bar"); layout.addWidget(splitter); layout.addWidget(bar)
    window.resize(400, 300); window.show(); pump(30)
    motion.animate_splitter(splitter, [300, 0], moving)
    pump(200)
    assert splitter.sizes()[1] == 0
    bar.hide()
    motion.animate_height(bar, moving, True)
    pump(200)
    assert bar.isVisible() and bar.maximumHeight() == 16777215
    window.close()


def test_splash_draws_both_schemes_and_honours_skip(app, monkeypatch):
    from app.splash import StartupSplash
    monkeypatch.setenv("DATASET_STUDIO_NO_MOTION", "1")
    for dark in (True, False):
        splash = StartupSplash(version="9.9.9", accent=QColor("#3daee9"))
        splash.dark = dark
        splash.show()
        splash.advance("Building…", 0.5)
        image = splash.grab().toImage()
        assert image.width() > 600
        assert image.pixelColor(2, 2).alpha() < 255          # the corner outside the rounded card is see-through
        centre = image.pixelColor(image.width() // 2, image.height() // 2)
        assert centre.alpha() == 255
        fired = []
        splash.skip_requested.connect(lambda: fired.append(1))
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QKeyEvent
        from PySide6.QtCore import QEvent
        splash.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier))
        assert fired
        splash.close()


def test_text_colour_choice_forces_light_or_dark(app):
    from PySide6.QtGui import QPalette
    from app import window_effects
    base = QApplication.palette()
    light, _ = window_effects.readable_translucent_palette(base, 60, None, 0, "light")
    dark, _ = window_effects.readable_translucent_palette(base, 60, None, 0, "dark")
    assert light.color(QPalette.WindowText).lightness() > 200
    assert dark.color(QPalette.WindowText).lightness() < 60


def test_startup_progress_hook_is_safe_without_a_splash():
    from app import startup_progress
    startup_progress.set_hook(None)
    startup_progress.step("nothing listens", 0.5)          # must not raise
    seen = []
    startup_progress.set_hook(lambda m, f: seen.append((m, f)))
    startup_progress.step("a", 0.1)
    startup_progress.set_hook(lambda m, f: 1 / 0)
    startup_progress.step("boom", 0.2)                      # a failing hook never stops start-up
    startup_progress.set_hook(None)
    assert seen == [("a", 0.1)]
