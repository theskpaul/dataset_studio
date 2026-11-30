
from _source import read_source


def test_startup_splash_delay_is_configurable_and_runs_after_window_creation():
    main_source = read_source("main.py")
    splash_source = read_source("app/splash.py")
    window_source = read_source("app/main_window.py")
    settings_source = read_source("app/windows/mixins/settings.py")
    assert 'startup/splash_delay_ms' in main_source
    assert 'window = ImageTextEditor()' in main_source
    assert main_source.index('window = ImageTextEditor()') < main_source.index('QTimer.singleShot(delay_ms, delay_loop.quit)')
    assert 'splash.skip_requested.connect(delay_loop.quit)' in main_source
    assert 'Qt.Key_Escape' in splash_source          # the splash class owns the Esc key
    assert 'self.settings_splash_delay = QSpinBox()' in window_source
    assert 'def _set_startup_splash_delay(self, value):' in settings_source


def test_main_window_is_shown_only_after_the_splash_delay():
    """2.14.12: with a long delay the main window used to be visible while the splash was still up."""
    main_source = read_source("main.py")
    assert main_source.index("delay_loop.exec()") < main_source.index("window.show()")
    assert main_source.index("window.show()") < main_source.index("splash.finish(window)")
