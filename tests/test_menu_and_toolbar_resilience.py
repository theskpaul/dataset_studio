"""Menu structure and toolbar resilience (locks in the 2.13.10 KDE/Wayland fix).

Background: on the real KDE Plasma/Wayland session the menu bar's QActions were found
to be dead C++ objects by the time the toolbar was built, which left every toolbar
button inert. The fix was to snapshot handler/icon/label into ``_toolbar_specs``
while the actions are alive and to never read a QAction from the toolbar again.
These tests reproduce that failure mode deliberately (see ``_kill_action``) instead
of relying on the happy path, which passes offscreen even when the fix is broken.
"""
import os
import sys
from pathlib import Path

import pytest

QtWidgets = pytest.importorskip("PySide6.QtWidgets")
shiboken6 = pytest.importorskip("shiboken6")
from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QTimer  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from app.main_window import ImageTextEditor  # noqa: E402

GOLDEN_MENU_TREE = [['File',
  [['Open Directory…', '', False],
   {'submenu': 'Previous Directories', 'items': '<dynamic>'},
   ['Import Images…', '', False],
   ['Reload', 'Ctrl+R', False],
   '---',
   ['Quit', 'Ctrl+Q', False]]],
 ['Edit',
  [['Save Caption', 'Ctrl+S', False],
   ['Revert Caption', '', False],
   ['Copy Caption', '', False],
   '---',
   ['Find and Replace Captions…', '', False]]],
 ['View', [['View Large', '', False], ['Browse Dataset…', 'Ctrl+B', False], ['Hide Image Strip', 'Ctrl+Shift+H', False], '---',
          ['Previous Image', 'Alt+Left', False], ['Next Image', 'Alt+Right', False],
          ['First Image', 'Alt+Home', False], ['Last Image', 'Alt+End', False], '---',
          ['Edit Caption (focus the caption box)', 'Ctrl+E', False], ['Focus the Image Strip', 'Ctrl+Shift+E', False]]],
 ['Dataset',
  [['Caption Storage…', '', False],
   ['Captions Waiting for Images…', '', False],
   ['Export Captions as CSV…', '', False],
   ['Replace Captions from CSV…', '', False],
   '---',
   ['Export Dataset as ZIP…', '', False],
   ['Export Project…', '', False]]],
 ['Image',
  [['Mirror', '', False],
   ['Crop…', '', False],
   ['Scale Images…', '', False],
   ['Rename', '', False],
   ['Delete', '', False],
   '---',
   ['Undo', 'Ctrl+Z', False],
   ['Redo', 'Ctrl+Shift+Z', False],
   ['Undo History…', '', False],
   ['Image History…', '', False],
   ['Dataset History…', '', False],
   '---',
   ['Open in File Manager', '', False]]],
 ['AI', [['Generate Caption', '', False], ['Generate for Untagged Images…', '', False]]],
 ['Marks',
  [['Needs Changes', '', False],
   ['Prompt Update', '', False],
   ['Regenerate', '', False],
   ['Review Prompt', '', False],
   ['Review Image', '', False],
   '---',
   ['Reject', '', True],
   ['Manage Custom Marks…', '', False],
   ['Clear All Tasks', '', False]]],
 ['Tools',
  [['Tag Manager…', '', False],
   ['Tag Statistics…', '', False],
   ['Find Duplicate Images…', '', False],
   ['Find Similar to Current Image…', '', False],
   ['Merge Directories…', '', False],
   '---',
   ['Create Group…', '', False],
   {'submenu': 'Open Group', 'items': '<dynamic>'},
   ['Batch Rename…', '', False],
   ['Clean Up Duplicate Originals…', '', False],
   ['Batch Scale Images…', '', False],
   ['Check Current Image Content Rating', '', False],
   ['Recheck All Content Ratings…', '', False],
   ['Dataset Health…', '', False],
   ['Pre-Upload Check…', '', False]]],
 ['Settings',
  [['Preferences…', 'Ctrl+,', False],
   ['Keyboard Shortcuts…', '', False]]],
 ['Help', [['About Dataset Studio', '', False]]]]

# Actions that back toolbar buttons / More-menu entries.
TOOLBAR_ACTION_ATTRS = (
    "reload_action", "save_action", "browse_action", "mirror_action", "crop_action",
    "scale_action", "delete_action", "undo_action", "generate_ai_action", "mark_task_action",
    "tag_manager_action", "tag_stats_action", "duplicates_action", "similarity_action",
    "merge_directories_action", "create_group_action", "batch_rename_action",
)


@pytest.fixture(scope="module")
def qapp():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def _pump(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def _dump(menu):
    out = []
    for action in menu.actions():
        if action.isSeparator():
            out.append("---")
        elif action.menu() is not None:
            # These two are filled from persisted history / the filesystem, not by the menu code.
            dynamic = action.text() in ("Previous Directories", "Open Group")
            out.append({"submenu": action.text(), "items": "<dynamic>" if dynamic else _dump(action.menu())})
        else:
            out.append([action.text(), action.shortcut().toString(), action.isCheckable()])
    return out


def _kill_action(action):
    """Destroy a QAction the way Qt itself does, leaving a dead Python wrapper behind.

    ``shiboken6.delete()`` is deliberately NOT used: on a QAction that lives in a menu it
    crashes the interpreter at exit under PySide even in a ten-line program with no
    application code. ``deleteLater()`` flushed with ``sendPostedEvents`` reaches the same
    state (C++ object gone, wrapper invalid, removed from its menus) and exits cleanly.
    """
    action.deleteLater()
    QCoreApplication.sendPostedEvents(action, QEvent.DeferredDelete)
    assert not shiboken6.isValid(action)


def _delete_toolbar_actions(window):
    for attr in TOOLBAR_ACTION_ATTRS:
        action = getattr(window, attr, None)
        if action is not None and shiboken6.isValid(action):
            _kill_action(action)
    dead = [a for a in TOOLBAR_ACTION_ATTRS if not shiboken6.isValid(getattr(window, a))]
    assert len(dead) == len(TOOLBAR_ACTION_ATTRS), "the test must really kill the actions"


def _make_dataset(directory, count=3):
    for i in range(count):
        image = QImage(64, 32, QImage.Format_RGB32)
        image.fill(0xFF000000 if i % 2 else 0xFFFFFFFF)
        assert image.save(str(directory / f"img_{i}.png"))
        (directory / f"img_{i}.txt").write_text(f"caption {i}")


def _load(window, directory):
    window.load_directory(directory)
    _pump(1200)
    assert len(window.pairs) == 3
    window.select_pair(0)


def _proxy(window, key):
    return next(proxy for proxy, k in window._more_menu_proxy_pairs if k == key)


def _assert_toolbar_works(window, directory):
    """Real button clicks must reach the real handlers with no live QAction."""
    _load(window, directory)
    assert window.save_button.isEnabled(), "Save must be enabled once an image is selected"
    window.text_edit.setPlainText("edited caption")
    window.save_button.click()
    # 2.14: per-image buttons beside the picture reach real handlers too (no QAction involved)
    assert window.image_tool_buttons["mirror"].isEnabled() and window.image_tool_buttons["rename"].isEnabled()
    assert (directory / "img_0.txt").read_text() == "edited caption"

    # The More menu no longer repeats the Image-menu operations; its remaining entries must
    # still reach their real handlers. "Reload" is observable: it picks up a new file.
    proxy = _proxy(window, "reload")
    assert proxy.isEnabled()
    assert {k for _p, k in window._more_menu_proxy_pairs}.isdisjoint({"mirror", "crop", "scale", "delete"})
    window.auto_content_rating = False       # a pending rating check would block closing with a dialog
    (directory / "img_new.png").write_bytes((directory / "img_0.png").read_bytes())
    proxy.trigger()
    for _ in range(40):
        _pump(100)
        if len(window.pairs) == 4:
            break
    assert len(window.pairs) == 4

def test_menu_tree_matches_golden_snapshot(qapp):
    window = ImageTextEditor()
    try:
        tree = [[a.text(), _dump(a.menu())] for a in window.menuBar().actions() if a.menu()]
        assert tree == GOLDEN_MENU_TREE
    finally:
        window.close()


def test_toolbar_snapshot_covers_every_key_with_live_handlers(qapp):
    window = ImageTextEditor()
    try:
        assert set(window._toolbar_specs) == set(window._toolbar_enabled)
        assert len(window._toolbar_specs) == 24
        for key, spec in window._toolbar_specs.items():
            assert callable(spec["handler"]), key
            assert spec["text"], key
        assert window.menuBar() is not None and len(window._owned_actions) > 40
    finally:
        window.close()


def test_toolbar_works_when_actions_die_before_the_toolbar_is_built(qapp, tmp_path, monkeypatch):
    original = ImageTextEditor._setup_primary_toolbar_actions

    def kill_then_build(self):
        _delete_toolbar_actions(self)
        original(self)

    monkeypatch.setattr(ImageTextEditor, "_setup_primary_toolbar_actions", kill_then_build)
    _make_dataset(tmp_path)
    window = ImageTextEditor()
    try:
        _assert_toolbar_works(window, tmp_path)
    finally:
        window.close()


def test_toolbar_works_when_actions_die_before_the_snapshot_is_taken(qapp, tmp_path, monkeypatch):
    """Worst case: the snapshot itself sees dead actions and must fall back gracefully."""
    original = ImageTextEditor._apply_saved_shortcuts

    def apply_then_kill(self, menu_bar):
        original(self, menu_bar)
        _delete_toolbar_actions(self)

    monkeypatch.setattr(ImageTextEditor, "_apply_saved_shortcuts", apply_then_kill)
    _make_dataset(tmp_path)
    window = ImageTextEditor()
    try:
        assert window._toolbar_specs["save"]["text"] == "Save"        # fallback label from the key
        assert window._toolbar_specs["batch_rename"]["text"] == "Batch Rename"
        _assert_toolbar_works(window, tmp_path)
    finally:
        window.close()


def test_action_state_updates_survive_dead_actions(qapp, tmp_path, monkeypatch):
    """Dataset state changes write to QActions; that must never raise once they are dead."""
    original = ImageTextEditor._setup_primary_toolbar_actions
    monkeypatch.setattr(ImageTextEditor, "_setup_primary_toolbar_actions",
                        lambda self: (_delete_toolbar_actions(self), original(self))[1])
    _make_dataset(tmp_path)
    window = ImageTextEditor()
    try:
        window._set_dataset_action_states(False)
        assert not window.image_tool_buttons["mirror"].isEnabled()
        _load(window, tmp_path)
        assert window.image_tool_buttons["mirror"].isEnabled() and window.browse_button.isEnabled()
        window._set_dataset_action_states(False, current=False)
        assert not window.image_tool_buttons["mirror"].isEnabled()
    finally:
        window.close()
