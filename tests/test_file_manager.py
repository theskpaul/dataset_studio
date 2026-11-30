"""2.14.2: showing a folder in the file manager no longer depends on xdg-open being on PATH, and failures say why."""
import sys
from pathlib import Path

import pytest

QtWidgets = pytest.importorskip("PySide6.QtWidgets")
ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from app import file_manager  # noqa: E402


@pytest.fixture(autouse=True)
def _no_real_desktop(monkeypatch):
    """Nothing in these tests may open a real window or call a real service."""
    monkeypatch.setattr(file_manager, "_call_file_manager_service", lambda method, uri: (False, "no service"))
    monkeypatch.setattr(file_manager.QDesktopServices, "openUrl", staticmethod(lambda url: False))
    monkeypatch.setattr(file_manager.QProcess, "startDetached", staticmethod(lambda *a, **k: False))
    monkeypatch.setattr(file_manager, "_find_program", lambda name: None)


def test_the_service_is_tried_first_and_selects_a_file(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(file_manager, "_call_file_manager_service", lambda method, uri: calls.append((method, uri)) or (True, ""))
    image = tmp_path / "a.png"
    image.write_bytes(b"x")
    assert file_manager.show_in_file_manager(image, select=True) == (True, "")
    assert calls == [("ShowItems", image.as_uri())]
    calls.clear()
    assert file_manager.show_in_file_manager(tmp_path) == (True, "")
    assert calls == [("ShowFolders", tmp_path.as_uri())]


def test_the_dbus_call_mode_exists():
    """2.14.11: ``QDBusMessage.Block`` does not exist; the AttributeError was swallowed and the service never ran."""
    from PySide6.QtDBus import QDBus, QDBusMessage
    assert QDBus.CallMode.Block is not None and QDBusMessage.MessageType.ErrorMessage is not None
    source = (ROOT / "app" / "file_manager.py").read_text()
    assert "QDBusMessage.Block" not in source


def test_qt_opener_is_the_last_resort(tmp_path, monkeypatch):
    opened = []
    monkeypatch.setattr(file_manager.QDesktopServices, "openUrl", staticmethod(lambda url: opened.append(url.toLocalFile()) or True))
    assert file_manager.show_in_file_manager(tmp_path) == (True, "")
    assert opened == [str(tmp_path)]


def test_commands_are_the_last_resort_and_get_the_folder(tmp_path, monkeypatch):
    started = []
    monkeypatch.setattr(file_manager, "_find_program", lambda name: f"/bin/{name}" if name == "xdg-open" else None)
    monkeypatch.setattr(file_manager.QProcess, "startDetached", staticmethod(lambda exe, args: started.append((exe, args)) or True))
    image = tmp_path / "a.png"
    image.write_bytes(b"x")
    assert file_manager.show_in_file_manager(image, select=True) == (True, "")
    assert started == [("/bin/xdg-open", [str(tmp_path)])]          # the folder, not the file


def test_failure_says_why_and_a_missing_folder_is_reported(tmp_path):
    ok, reason = file_manager.show_in_file_manager(tmp_path)
    assert not ok and "no service" in reason and "Qt could not open it" in reason and "no file manager command" in reason
    assert reason.index("no file manager command") < reason.index("Qt could not open it")
    ok, reason = file_manager.show_in_file_manager(tmp_path / "gone")
    assert not ok and "does not exist" in reason


def test_find_program_looks_in_the_nixos_folders_too(tmp_path, monkeypatch):
    import stat
    monkeypatch.undo()                                            # use the real _find_program
    fake = tmp_path / "xdg-open"
    fake.write_text("#!/bin/sh\n")
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setattr(file_manager.shutil, "which", lambda name: None)
    monkeypatch.setattr(file_manager, "_FALLBACK_BIN_DIRS", (str(tmp_path),))
    assert file_manager._find_program("xdg-open") == str(fake)


def test_window_actions_use_the_helper_and_warn_on_failure(tmp_path, monkeypatch):
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from app import memory
    from app.core import Pair
    from app.main_window import ImageTextEditor
    editor = ImageTextEditor()
    editor.auto_content_rating = False
    image, caption = tmp_path / "a.png", tmp_path / "a.txt"
    image.write_bytes(b"x")
    editor.current_pair = Pair(image, caption)
    shown, warned = [], []
    monkeypatch.setattr(file_manager, "show_in_file_manager", lambda path, select=False: shown.append((Path(path).name, select)) or (True, ""))
    editor._open_current_folder()
    editor._show_current_caption_file()                         # no caption file yet: shows the image
    caption.write_text("x")
    editor._show_current_caption_file()
    assert shown == [("a.png", True), ("a.png", True), ("a.txt", True)]
    monkeypatch.setattr(file_manager, "show_in_file_manager", lambda path, select=False: (False, "nothing found"))
    monkeypatch.setattr(QtWidgets.QMessageBox, "warning", staticmethod(lambda *a, **k: warned.append(a[2])))
    editor._open_current_folder()
    assert warned and "nothing found" in warned[0] and "a.png" in warned[0]
    assert "nothing found" in editor.status_label.text()
    editor.close()
    if memory._timer is not None:
        memory._timer.stop()


def test_settings_button_is_in_the_header_and_opens_the_settings_window():
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from app import memory
    from app.main_window import ImageTextEditor
    editor = ImageTextEditor()
    editor.auto_content_rating = False
    editor.show()
    assert editor.settings_button.text() == "Settings" and editor.settings_button.isVisible()
    assert editor.settings_button.isEnabled()          # no dataset needed
    editor.settings_button.click()
    dialog = editor._settings_dialog
    assert dialog is not None and dialog.isVisible()
    dialog.close()
    editor.close()
    if memory._timer is not None:
        memory._timer.stop()
