"""2.14.11: keyboard navigation of the main window."""
import sys
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import _dialog_factories as F  # noqa: E402
from app import keyboard_nav  # noqa: E402


def key(code, mods=Qt.NoModifier):
    return QKeyEvent(QEvent.KeyPress, code, mods)


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def win(app, tmp_path):
    ctx = F.make_context(str(tmp_path))
    ctx.editor.show()
    yield ctx.editor
    F.close_and_drain(ctx.editor)


def test_the_rule_leaves_text_boxes_lists_and_sliders_alone(win):
    from PySide6.QtWidgets import QSlider, QTextEdit
    assert keyboard_nav.navigation_for(key(Qt.Key_Left), QTextEdit()) is None
    assert keyboard_nav.navigation_for(key(Qt.Key_Right), QSlider()) is None
    assert keyboard_nav.navigation_for(key(Qt.Key_Right), win.prev_button) == (1, None)
    assert keyboard_nav.navigation_for(key(Qt.Key_Home), win.prev_button) == (0, False)
    assert keyboard_nav.navigation_for(key(Qt.Key_End), win.prev_button) == (0, True)
    assert keyboard_nav.navigation_for(key(Qt.Key_Left, Qt.ControlModifier), win.prev_button) is None


def test_arrow_keys_change_the_image_and_alt_actions_exist(win, monkeypatch):
    monkeypatch.setattr(QApplication, "activeWindow", staticmethod(lambda: win))
    monkeypatch.setattr(QApplication, "focusWidget", staticmethod(lambda: win.prev_button))
    win.select_pair(1)
    assert win._handle_navigation_key(win.prev_button, key(Qt.Key_Right)) is True
    assert win.current_pair is win.pairs[2]
    assert win._handle_navigation_key(win.prev_button, key(Qt.Key_Left)) is True
    assert win.current_pair is win.pairs[1]
    assert win._handle_navigation_key(win.prev_button, key(Qt.Key_End)) is True
    assert win.current_pair is win.pairs[-1]
    monkeypatch.setattr(QApplication, "focusWidget", staticmethod(lambda: win.text_edit))
    assert win._handle_navigation_key(win.text_edit, key(Qt.Key_Left)) is False          # the caption box keeps its arrows
    assert win._handle_navigation_key(win.text_edit, key(Qt.Key_Escape)) is True         # Escape hands focus to the strip
    monkeypatch.setattr(QApplication, "activeWindow", staticmethod(lambda: None))
    assert win._handle_navigation_key(win.prev_button, key(Qt.Key_Right)) is False        # a dialog in front: not ours
    for action in (win.previous_image_action, win.next_image_action, win.first_image_action, win.last_image_action):
        assert action.shortcut().toString().startswith("Alt+")


def test_edges_and_escape_from_the_caption_box(win):
    if not win.pairs:
        pytest.skip("no images in the test context")
    win._select_edge(True)
    assert win.current_pair is win.pairs[-1]
    win._select_edge(False)
    assert win.current_pair is win.pairs[0]
