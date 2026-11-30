"""2.13.21: Settings moved from an editor tab into a dedicated, lazily built window."""
import sys
from pathlib import Path

import pytest

QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import QCoreApplication, QEvent  # noqa: E402
from PySide6.QtGui import QKeySequence  # noqa: E402
from shiboken6 import isValid  # noqa: E402

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))

# Widgets other code (menus, toggles, tests) has always reached by attribute name.
WIDGET_ATTRS = (
    "caption_storage_button", "settings_auto_number", "settings_auto_content_rating",
    "recheck_content_ratings_button", "tag_suggestion_limit_spin", "allow_duplicate_tags_check",
    "preview_font_spin", "edit_font_spin", "metadata_font_spin", "tag_card_font_spin",
    "scale_up_combo", "scale_down_combo", "settings_restore_session", "settings_splash_delay",
    "settings_motion_duration", "settings_theme_button", "settings_accent_button",
    "settings_system_accent", "settings_delete_model_button",
)


@pytest.fixture()
def win():
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from app import memory
    from app.main_window import ImageTextEditor
    editor = ImageTextEditor()
    editor.auto_content_rating = False
    editor.resize(1200, 800)
    yield editor
    dialog = getattr(editor, "_settings_dialog", None)
    if dialog is not None and isValid(dialog):
        dialog.close()
    editor.close()
    editor.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    if memory._timer is not None:
        memory._timer.stop()


def test_settings_tab_is_gone_and_nothing_is_built_at_startup(win):
    assert not hasattr(win, "editor_tabs")  # the editor panel is a single view since 2.13.24
    assert not hasattr(win, "settings_tab")
    assert not hasattr(win, "settings_auto_number")  # lazy: built on first open
    assert getattr(win, "_settings_dialog", None) is None


def test_open_settings_builds_every_widget_once_and_reuses_the_window(win):
    win.open_settings()
    first = win._settings_dialog
    assert first.isVisible() and not first.isModal()
    for name in WIDGET_ATTRS:
        assert isValid(getattr(win, name)), name
    win.open_settings()
    assert win._settings_dialog is first


def test_closing_hides_and_keeps_widgets_alive(win):
    win.open_settings()
    win._settings_dialog.close()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)  # a delete-on-close would land here
    assert isValid(win._settings_dialog) and not win._settings_dialog.isVisible()
    for name in WIDGET_ATTRS:
        assert isValid(getattr(win, name)), name
    win.toggle_auto_number_imports(False)  # must not touch a dead widget
    win.open_settings()
    assert win._settings_dialog.isVisible() and not win.settings_auto_number.isChecked()


def test_widgets_and_app_state_stay_in_sync_both_ways(win):
    win.open_settings()
    win.settings_auto_number.setChecked(False)
    assert win.auto_number_imports is False
    win.toggle_auto_content_rating(True)
    assert win.settings_auto_content_rating.isChecked()
    win.toggle_auto_content_rating(False)
    win.settings_system_accent.setChecked(not win.use_system_accent_color)
    assert win.settings_system_accent.isChecked() == win.use_system_accent_color
    win.edit_font_spin.setValue(13)
    assert win.edit_font_size == 13


def test_show_page_by_title_and_last_page_is_remembered(win):
    win.open_settings("Appearance")
    dialog = win._settings_dialog
    assert dialog.category_list.currentItem().text() == "Appearance"
    assert dialog.stack.currentIndex() == 2
    win.open_settings("images & ai")
    assert dialog.stack.currentIndex() == 3
    assert win.settings.value("ui/settings_page", type=int) == 3
    win.open_settings("no such page")  # unknown title falls back to the first page
    assert dialog.stack.currentIndex() == 0


def test_preferences_action_opens_the_window(win):
    action = win.preferences_action
    assert action.shortcut() == QKeySequence("Ctrl+,")
    action.trigger()
    assert win._settings_dialog.isVisible()


def test_label_height_workarounds_are_gone():
    src = (ROOT / "app/windows/mixins/settings.py").read_text()
    assert "_update_settings_wrapped_heights" not in src and "_settings_viewport" not in src
    assert "settings_tab" not in (ROOT / "app/windows/mixins/workspace.py").read_text()
