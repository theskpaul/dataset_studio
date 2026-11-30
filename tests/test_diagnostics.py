"""2.13.22: opt-in diagnostic logging (app/diagnostics.py)."""
import logging
import sys
import threading
from pathlib import Path

import pytest

QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import QCoreApplication, QEvent, Qt, qWarning  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from shiboken6 import isValid  # noqa: E402

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))

from app import diagnostics  # noqa: E402


@pytest.fixture(autouse=True)
def _always_off():
    yield
    diagnostics.disable()


@pytest.fixture()
def logdir(tmp_path):
    return tmp_path / "logs"


def _read(path=None):
    diagnostics._flush()
    return (path or diagnostics.log_path()).read_text(encoding="utf-8")


@pytest.fixture()
def win(logdir, monkeypatch):
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    monkeypatch.delenv(diagnostics.ENV_VAR, raising=False)
    from app import memory
    from app.main_window import ImageTextEditor
    editor = ImageTextEditor()
    editor.auto_content_rating = False
    editor.resize(1100, 800)
    editor.show()
    yield editor
    diagnostics.disable()
    dialog = getattr(editor, "_settings_dialog", None)
    if dialog is not None and isValid(dialog):
        dialog.close()
    editor.close()
    editor.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    if memory._timer is not None:
        memory._timer.stop()


# ---- off by default ---------------------------------------------------------

def test_off_by_default_costs_nothing(logdir):
    assert not diagnostics.is_enabled()
    assert diagnostics.LOGGER.level > logging.CRITICAL
    assert not logdir.exists()
    assert sys.getprofile() is None
    before = sys.excepthook
    diagnostics.log.error("never written")  # must not raise or create anything
    assert sys.excepthook is before and not logdir.exists()


def test_env_request_parsing(monkeypatch):
    for value, expected in (("", None), ("0", None), ("off", None), ("1", "events"), ("true", "events"),
                            ("events", "events"), ("trace", "trace"), ("TRACE", "trace")):
        monkeypatch.setenv(diagnostics.ENV_VAR, value)
        assert diagnostics.env_request() == expected, value
    monkeypatch.delenv(diagnostics.ENV_VAR)
    assert diagnostics.env_request() is None


# ---- enable / disable -------------------------------------------------------

def test_enable_writes_header_and_disable_restores_everything(logdir):
    hook, thread_hook = sys.excepthook, threading.excepthook
    path = diagnostics.enable("events", directory=logdir)
    assert path.parent == logdir and diagnostics.is_enabled()
    text = _read()
    assert "session start" in text and "runtime: Python" in text and "level=events" in text
    assert sys.excepthook is not hook
    diagnostics.disable()
    assert not diagnostics.is_enabled()
    assert sys.excepthook is hook and threading.excepthook is thread_hook
    assert sys.getprofile() is None
    size = path.stat().st_size
    diagnostics.log.error("after disable")
    assert path.stat().st_size == size


def test_writes_are_buffered_but_errors_flush_immediately(logdir):
    path = diagnostics.enable("events", directory=logdir)
    diagnostics._flush()
    size = path.stat().st_size
    diagnostics.log.info("buffered line")
    assert path.stat().st_size == size            # still in the 64 KiB buffer
    diagnostics.log.error("urgent line")
    assert "buffered line" in path.read_text() and "urgent line" in path.read_text()


def test_rotation_keeps_a_bounded_number_of_files(logdir):
    diagnostics.enable("events", directory=logdir, max_bytes=4096)
    for i in range(400):
        diagnostics.log.info("filler line %d %s", i, "x" * 60)
    diagnostics._flush()
    files = sorted(p.name for p in logdir.iterdir())
    assert diagnostics.LOG_NAME in files and len(files) <= diagnostics.BACKUPS + 1
    assert any(name.endswith(".1") for name in files)


def test_clear_logs_empties_live_file_and_removes_backups(logdir):
    diagnostics.enable("events", directory=logdir, max_bytes=4096)
    for i in range(300):
        diagnostics.log.info("filler %d %s", i, "y" * 60)
    diagnostics._flush()
    assert diagnostics.clear_logs() >= 2
    assert [p.name for p in logdir.iterdir()] == [diagnostics.LOG_NAME]
    assert diagnostics.log_path().stat().st_size == 0
    diagnostics.log.info("still writable")
    assert "still writable" in _read()


# ---- hooks ------------------------------------------------------------------

@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_uncaught_exceptions_and_qt_warnings_are_logged(logdir, monkeypatch):
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    diagnostics.enable("events", directory=logdir)
    seen = []
    monkeypatch.setattr(diagnostics.S, "prev_excepthook", lambda *a: seen.append(a))
    try:
        raise ValueError("boom-main")
    except ValueError:
        sys.excepthook(*sys.exc_info())
    thread = threading.Thread(target=lambda: 1 / 0, name="worker-x")
    thread.start(); thread.join()
    qWarning("qt-says-hello")
    text = _read()
    assert "ValueError: boom-main" in text and seen
    assert "uncaught exception in thread worker-x" in text and "ZeroDivisionError" in text
    assert "qt[" in text and "qt-says-hello" in text


def test_ui_activity_is_logged_but_typed_text_never_is(win, logdir):
    bar = QtWidgets.QTabBar(win)       # the editor panel no longer has tabs; use a stand-in tab bar
    bar.addTab("First"); bar.addTab("Second")
    diagnostics.enable("events", directory=logdir)
    diagnostics.attach_editor(win)
    win.status_label.setText("hello status")
    win.settings.setValue("test/key", "some-value")
    probe = QtWidgets.QPushButton("Probe Button", win)
    probe.show()
    QTest.mouseClick(probe, Qt.LeftButton)
    win.preferences_action.trigger()
    bar.setCurrentIndex(1)
    win.text_edit.setFocus()
    QTest.keyClicks(win.text_edit, "supersecretcaption")
    QTest.keyClick(win.text_edit, Qt.Key_S, Qt.ControlModifier)
    text = _read()
    assert "status: hello status" in text
    assert "settings: test/key = 'some-value'" in text
    assert "click QPushButton 'Probe Button'" in text
    assert "action 'Preferences…'" in text
    assert "tab -> 'Second'" in text
    keys = [line.split("ui: key ", 1)[1].split(" in ")[0] for line in text.splitlines() if "ui: key " in line]
    assert keys and set(keys) == {"Ctrl+S"}      # plain letters typed into the editor leave no trace


def test_detach_removes_every_patch_and_connection(win, logdir):
    diagnostics.enable("events", directory=logdir)
    diagnostics.attach_editor(win)
    assert "setText" in win.status_label.__dict__
    diagnostics.disable()
    assert "setText" not in win.status_label.__dict__ and "setValue" not in win.settings.__dict__
    assert win.preferences_action.property("dsLogHooked") in (None, False)
    size = diagnostics.log_path().stat().st_size
    win.status_label.setText("not logged")
    win.preferences_action.trigger()
    assert diagnostics.log_path().stat().st_size == size


# ---- app instrumentation ----------------------------------------------------

def test_file_writes_and_skips_are_logged(logdir, tmp_path):
    from app.persistence import atomic_write_text
    diagnostics.enable("events", directory=logdir)
    target = tmp_path / "c.txt"
    atomic_write_text(target, "abc")
    atomic_write_text(target, "abc", skip_if_unchanged=True)
    text = _read()
    assert f"file: wrote {target}" in text and f"file: unchanged, write skipped {target}" in text


def test_dataset_load_select_and_save_are_logged(win, logdir, tmp_path):
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtGui import QImage
    data = tmp_path / "ds"
    data.mkdir()
    for i in range(3):
        img = QImage(8, 8, QImage.Format_RGB32); img.fill(i * 40); img.save(str(data / f"i{i}.png"))
        (data / f"i{i}.txt").write_text(f"t{i}")
    diagnostics.enable("events", directory=logdir)
    diagnostics.attach_editor(win)
    win.load_directory(str(data))
    for _ in range(60):
        loop = QEventLoop(); QTimer.singleShot(50, loop.quit); loop.exec()
        if len(win.pairs) == 3:
            break
    win.select_pair(1)
    win.text_edit.setPlainText("brand new caption")
    win.save_current_text()
    text = _read()
    assert "dataset: load requested" in text and "dataset: loaded" in text and "3 images" in text
    assert "select: i1.png (2/3)" in text and "caption: saved i1.png" in text
    assert "brand new caption" not in text
    win._cancel_directory_scan(wait=True)


# ---- trace level ------------------------------------------------------------

def test_trace_level_logs_app_calls_and_events_level_does_not(win, logdir):
    diagnostics.enable("events", directory=logdir)
    assert sys.getprofile() is None
    win._settings_changed()
    assert "trace:" not in _read()
    diagnostics.set_level("trace")
    assert sys.getprofile() is not None
    win._settings_changed()
    text = _read()
    assert "trace: app.windows.mixins.settings.SettingsMixin._settings_changed" in text
    diagnostics.set_level("events")
    assert sys.getprofile() is None


def test_trace_is_rate_limited_per_function(win, logdir):
    diagnostics.enable("trace", directory=logdir)
    for _ in range(300):
        win._settings_changed()
    text = _read()
    assert text.count("SettingsMixin._settings_changed") <= diagnostics._RATE_LIMIT + 1


# ---- settings window / startup ----------------------------------------------

def test_settings_window_toggle_enables_logging_persists_and_shows_indicator(win, monkeypatch, logdir):
    monkeypatch.setattr(diagnostics, "log_dir", lambda: logdir)
    win.open_settings("Advanced")
    assert win._settings_dialog.stack.currentIndex() == 4
    assert not win.settings_log_enabled.isChecked() and not win.footer_log.isVisibleTo(win)
    win.settings_log_enabled.setChecked(True)
    assert diagnostics.is_enabled() and win.footer_log.isVisibleTo(win)
    assert win.settings.value("diagnostics/log_enabled", type=bool) is True
    win.settings_log_level.setCurrentIndex(win.settings_log_level.findData("trace"))
    assert diagnostics.current_level() == "trace" and "trace" in win.footer_log.text()
    assert win.settings.value("diagnostics/log_level") == "trace"
    assert "Log file:" in win.settings_log_path.text()
    win.settings_log_enabled.setChecked(False)
    assert not diagnostics.is_enabled() and not win.footer_log.isVisibleTo(win)
    assert win.settings.value("diagnostics/log_enabled", type=bool) is False


def test_env_var_turns_logging_on_at_startup(logdir, monkeypatch):
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from app import memory
    from app.main_window import ImageTextEditor
    monkeypatch.setenv(diagnostics.ENV_VAR, "events")
    monkeypatch.setattr(diagnostics, "log_dir", lambda: logdir)
    editor = ImageTextEditor()
    editor.auto_content_rating = False
    try:
        assert diagnostics.is_enabled() and diagnostics.current_level() == "events"
        assert editor.settings_write_queue is not None
        assert "ui: hooks attached" in _read()
    finally:
        diagnostics.disable()
        editor.close(); editor.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        if memory._timer is not None:
            memory._timer.stop()
