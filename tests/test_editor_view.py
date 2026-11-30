"""2.13.24: the editor panel is one view (no Edit/Metadata/Tools tabs); Tools became the Image menu."""
import sys
from pathlib import Path

import pytest

QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QPoint, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QAction, QColor, QImage  # noqa: E402

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))

MENU_TEXTS = ["Copy Caption", "Open in File Manager", "Mirror Image", "Scale Image…", "Rename Image…",
              "Delete Image", "Mark Current Image for Update"]
ACTION_ATTRS = ("quick_copy_button", "quick_explorer_button", "tool_mirror_button", "tool_scale_button",
                "tool_rename_button", "tool_delete_button", "mark_fix_button", "quick_batch_ai_button",
                "batch_scale_images_button")


def _pump(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


@pytest.fixture()
def win(tmp_path):
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from app import memory
    from app.main_window import ImageTextEditor
    data = tmp_path / "ds"
    data.mkdir()
    image = QImage(8, 8, QImage.Format_RGB32)
    for i in range(3):
        image.fill(QColor(i * 50, 5, 5))
        image.save(str(data / f"i{i}.png"))
        (data / f"i{i}.txt").write_text(f"cap{i}")
    editor = ImageTextEditor()
    editor.auto_content_rating = False
    editor.resize(1200, 800)
    editor.show()
    editor._test_data = data
    yield editor
    if hasattr(editor, "_cancel_directory_scan"):
        editor._cancel_directory_scan(wait=True)
    editor.close()
    editor.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    if memory._timer is not None:
        memory._timer.stop()


def _load(win):
    win.load_directory(str(win._test_data))
    for _ in range(100):
        _pump()
        if len(win.pairs) == 3 and win._directory_snapshot:
            break
    win.select_pair(0)


def test_single_view_without_tabs(win):
    assert not hasattr(win, "editor_tabs")
    card = win.text_edit.parentWidget()
    while card is not None and card.objectName() != "editorCard":
        card = card.parentWidget()
    assert card is not None
    assert not card.findChildren(QtWidgets.QTabWidget)
    for widget in (win.saved_text, win.text_edit, win.save_button, win.metadata_text):   # status_label is not a widget since 2.14 (notification bar)
        assert card.isAncestorOf(widget)


def test_image_menu_replaces_the_tools_buttons(win):
    menu = win.current_image_menu
    assert not hasattr(win, "image_menu_button")          # no third copy of the menu beside the caption box
    top = [a.text() for a in menu.actions() if a.text()]
    assert top == MENU_TEXTS            # 2.14: whole-dataset actions (Batch) moved to the toolbar's Dataset Tools menu
    assert not [a for a in menu.actions() if a.menu() is not None]
    for attr in ACTION_ATTRS:
        assert isinstance(getattr(win, attr), QAction), attr


def test_actions_follow_dataset_and_selection_state(win):
    for attr in ACTION_ATTRS:
        assert not getattr(win, attr).isEnabled(), attr
    _load(win)
    for attr in ACTION_ATTRS:
        assert getattr(win, attr).isEnabled(), attr
    win.text_edit.setPlainText("")
    win._set_dataset_action_states(True, current=True, caption_exists=True, has_content=False)
    assert not win.quick_copy_button.isEnabled()      # nothing to copy


def test_menu_actions_call_the_same_operations_as_before(win, monkeypatch):
    _load(win)
    calls = []
    for name in ("mirror_current_image", "scale_current_image", "rename_current_image", "delete_current_image",
                 "toggle_fix_mark", "generate_ai_for_untagged", "batch_scale_images", "_open_current_folder"):
        monkeypatch.setattr(win, name, lambda n=name: calls.append(n))
    for attr in ("tool_mirror_button", "tool_scale_button", "tool_rename_button", "tool_delete_button",
                 "mark_fix_button", "quick_batch_ai_button", "batch_scale_images_button", "quick_explorer_button"):
        getattr(win, attr).trigger()
    assert calls == ["mirror_current_image", "scale_current_image", "rename_current_image", "delete_current_image",
                     "toggle_fix_mark", "generate_ai_for_untagged", "batch_scale_images", "_open_current_folder"]
    win.text_edit.setPlainText("to clipboard")
    win.quick_copy_button.trigger()
    assert QtWidgets.QApplication.clipboard().text() == "to clipboard"


def test_mark_action_text_tracks_task_state(win):
    _load(win)
    assert win.mark_fix_button.text() == "Mark Current Image for Update"
    win.toggle_fix_mark()
    assert win.mark_fix_button.text() == "Clear All Tasks"
    win.toggle_fix_mark()
    assert win.mark_fix_button.text() == "Mark Current Image for Update"


def test_metadata_is_a_collapsible_section_that_remembers_its_state(win):
    assert not win.metadata_toggle.isChecked() and not win.metadata_text.isVisibleTo(win)
    win.metadata_toggle.setChecked(True)
    assert win.metadata_text.isVisibleTo(win)
    assert win.settings.value("ui/metadata_expanded", type=bool) is True
    _load(win)
    assert "Filename: i0.png" in win.metadata_text.toPlainText()    # still filled while collapsed or open
    win.metadata_toggle.setChecked(False)
    assert not win.metadata_text.isVisibleTo(win)
    assert win.settings.value("ui/metadata_expanded", type=bool) is False


def test_right_click_on_the_image_opens_the_image_menu_only_with_an_image(win, monkeypatch):
    opened = []
    monkeypatch.setattr(win.current_image_menu, "exec", lambda pos=None: opened.append(pos), raising=False)
    win._show_image_context_menu(QPoint(5, 5))
    assert opened == []
    _load(win)
    win._show_image_context_menu(QPoint(5, 5))
    assert len(opened) == 1
    assert win.image_label.contextMenuPolicy() == Qt.CustomContextMenu
