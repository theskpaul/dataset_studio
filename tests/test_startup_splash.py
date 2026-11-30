
from _source import read_source


def test_startup_creates_and_finishes_splash_before_event_loop():
    source = read_source("main.py")
    assert "QSplashScreen" in source
    assert "def _startup_splash(app):" in source
    assert "splash = _startup_splash(app)" in source
    assert "splash.finish(window)" in source
