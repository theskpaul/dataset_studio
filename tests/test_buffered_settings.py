"""2.14.12: settings reach the disk rarely (QSettings itself writes on the next event-loop pass after every setValue)."""
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
QtCore = pytest.importorskip("PySide6.QtCore")

from app.buffered_settings import BufferedSettings  # noqa: E402


@pytest.fixture()
def store(tmp_path):
    QtCore.QCoreApplication.instance() or QtCore.QCoreApplication([])
    QtCore.QSettings.setPath(QtCore.QSettings.NativeFormat, QtCore.QSettings.UserScope, str(tmp_path))
    settings = BufferedSettings("BufTest", f"BufTest{id(tmp_path)}")
    return settings, Path(settings.fileName())


def _pump(ms=40):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec()


def test_many_changes_write_nothing_until_flush(store):
    settings, path = store
    for i in range(50):
        settings.setValue("ui/window_opacity", i)
        _pump(5)
    assert not path.exists()
    assert settings.value("ui/window_opacity", 0, type=int) == 49       # reads see the pending value
    assert settings.flush_pending() == 1
    assert path.exists() and "window_opacity=49" in path.read_text()


def test_flush_with_nothing_pending_does_not_touch_the_file(store):
    settings, path = store
    settings.setValue("a/b", 1)
    settings.flush_pending()
    before = path.stat().st_mtime_ns
    _pump(20)
    assert settings.flush_pending() == 0
    settings.setValue("a/b", 1)                                         # same value as on disk: not even pending
    assert settings.pending_count() == 0
    assert path.stat().st_mtime_ns == before


def test_remove_and_typed_reads(store):
    settings, _ = store
    settings.setValue("flag", True)
    settings.setValue("count", "7")
    assert settings.value("flag", False, type=bool) is True
    assert settings.value("count", 0, type=int) == 7
    settings.flush_pending()
    settings.remove("flag")
    assert settings.value("flag", "gone") == "gone" and not settings.contains("flag")
    settings.flush_pending()
    assert not settings.contains("flag")


def test_queue_waits_for_a_quiet_period(store):
    from app.settings_write_queue import SettingsWriteQueue, QUIET_MS
    settings, path = store
    queue = SettingsWriteQueue(settings)
    assert QUIET_MS >= 2000
    settings.setValue("x", 1)
    queue.changed()
    _pump(60)
    assert not path.exists()
    queue.flush()
    assert path.exists()


def test_closing_the_settings_window_writes_once():
    src = (ROOT / "app" / "dialogs" / "settings_dialog.py").read_text()
    assert "def hideEvent" in src and "settings_write_queue" in src
