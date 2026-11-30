"""2.14.2: the Keyboard Shortcuts window lists every command, applies at once, and removes/restores cleanly."""
import sys
from pathlib import Path

import pytest

QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import QEvent, QCoreApplication  # noqa: E402
from PySide6.QtGui import QKeySequence  # noqa: E402

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from app.shortcut_mapper import CLEARED_SHORTCUT, ShortcutMapperDialog, action_key  # noqa: E402


@pytest.fixture()
def win():
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from app import memory
    from app.main_window import ImageTextEditor
    editor = ImageTextEditor()
    editor.auto_content_rating = False
    for action in editor.global_actions():
        editor.settings.remove("shortcuts/" + action_key(action))
    yield editor
    editor.close()
    editor.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    if memory._timer is not None:
        memory._timer.stop()


def _select(dialog, text):
    action = next(a for a in dialog.actions if a.text() == text)
    dialog.tree.setCurrentItem(dialog._items[id(action)])
    return action


def _answer(monkeypatch, button):
    monkeypatch.setattr(QtWidgets.QMessageBox, "question", staticmethod(lambda *a, **k: button))


def test_lists_real_commands_only_grouped_by_menu(win):
    dialog = ShortcutMapperDialog(win, win)
    names = [a.text() for a in dialog.actions]
    assert "View Large" in names and "Save Caption" in names
    assert "No previous directories" not in names and "Clear List" not in names     # dynamic menu entries
    groups = [dialog.tree.topLevelItem(i).text(0) for i in range(dialog.tree.topLevelItemCount())]
    assert groups[:3] == ["File", "Edit", "View"]
    row = dialog._items[id(next(a for a in dialog.actions if a.text() == "Save Caption"))]
    assert row.text(1) == QKeySequence("Ctrl+S").toString(QKeySequence.NativeText) == row.text(2)


def test_assign_applies_at_once_and_is_remembered(win):
    dialog = ShortcutMapperDialog(win, win)
    action = _select(dialog, "View Large")
    dialog.shortcut_edit.setKeySequence(QKeySequence("Ctrl+L"))
    dialog._assign()
    assert action.shortcut() == QKeySequence("Ctrl+L")
    assert win.settings.value("shortcuts/" + action_key(action)) == "Ctrl+L"
    assert dialog._items[id(action)].text(1) == QKeySequence("Ctrl+L").toString(QKeySequence.NativeText)
    # a fresh start reads it back
    action.setShortcut(QKeySequence())
    win._apply_saved_shortcuts()
    assert action.shortcut() == QKeySequence("Ctrl+L")


def test_one_combination_not_a_chord(win):
    dialog = ShortcutMapperDialog(win, win)
    assert dialog.shortcut_edit.maximumSequenceLength() == 1


def test_conflict_moves_only_after_yes(win, monkeypatch):
    dialog = ShortcutMapperDialog(win, win)
    save = next(a for a in dialog.actions if a.text() == "Save Caption")
    action = _select(dialog, "View Large")
    dialog.shortcut_edit.setKeySequence(QKeySequence("Ctrl+S"))
    _answer(monkeypatch, QtWidgets.QMessageBox.No)
    dialog._assign()
    assert save.shortcut() == QKeySequence("Ctrl+S") and action.shortcut().isEmpty()
    _answer(monkeypatch, QtWidgets.QMessageBox.Yes)
    dialog._assign()
    assert action.shortcut() == QKeySequence("Ctrl+S") and save.shortcut().isEmpty()
    assert win.settings.value("shortcuts/" + action_key(save)) == CLEARED_SHORTCUT


def test_removing_a_default_shortcut_survives_a_restart(win):
    dialog = ShortcutMapperDialog(win, win)
    reload_action = _select(dialog, "Reload")
    assert reload_action.shortcut() == QKeySequence("Ctrl+R")
    dialog._remove()
    assert reload_action.shortcut().isEmpty()
    reload_action.setShortcut(QKeySequence("Ctrl+R"))          # what a restart gives before saved values apply
    win._apply_saved_shortcuts()
    assert reload_action.shortcut().isEmpty()                  # used to come back: empty saved values were ignored


def test_use_default_and_reset_all(win, monkeypatch):
    dialog = ShortcutMapperDialog(win, win)
    reload_action = _select(dialog, "Reload")
    dialog.shortcut_edit.setKeySequence(QKeySequence("Ctrl+Alt+R"))
    dialog._assign()
    assert dialog.default_button.isEnabled()
    dialog._use_default()
    assert reload_action.shortcut() == QKeySequence("Ctrl+R")
    assert win.settings.value("shortcuts/" + action_key(reload_action), None) is None
    other = _select(dialog, "Mirror")
    dialog.shortcut_edit.setKeySequence(QKeySequence("Ctrl+M"))
    dialog._assign()
    _select(dialog, "Reload")
    dialog._remove()
    _answer(monkeypatch, QtWidgets.QMessageBox.Yes)
    dialog._reset_all()
    assert other.shortcut().isEmpty() and reload_action.shortcut() == QKeySequence("Ctrl+R")
    assert dialog._items[id(reload_action)].text(1) == QKeySequence("Ctrl+R").toString(QKeySequence.NativeText)


def test_filter_hides_rows_and_empty_groups(win):
    dialog = ShortcutMapperDialog(win, win)
    dialog.show()
    dialog.filter_edit.setText("ctrl+q")
    shown = [dialog.tree.topLevelItem(i) for i in range(dialog.tree.topLevelItemCount()) if not dialog.tree.topLevelItem(i).isHidden()]
    assert [g.text(0) for g in shown] == ["File"]
    dialog.filter_edit.setText("zzzz")
    assert all(dialog.tree.topLevelItem(i).isHidden() for i in range(dialog.tree.topLevelItemCount()))
    dialog.filter_edit.setText("")
    assert not any(dialog.tree.topLevelItem(i).isHidden() for i in range(dialog.tree.topLevelItemCount()))
    dialog.close()
