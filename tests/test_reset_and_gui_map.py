"""2.14.11: Reset Appearance to Defaults, and every menu-bar command reachable from the window."""
import sys
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from PySide6.QtWidgets import QApplication, QPushButton, QToolButton  # noqa: E402

import _dialog_factories as F  # noqa: E402
from app import ui_style  # noqa: E402


@pytest.fixture
def win(tmp_path):
    QApplication.instance() or QApplication([])
    ctx = F.make_context(str(tmp_path))
    yield ctx.editor
    F.close_and_drain(ctx.editor)


def test_reset_puts_every_appearance_value_back(win):
    win.set_corner_radius(9)
    win.set_blur_opacity(40)
    win.set_frost_tint_intensity(80)
    win.set_color_scheme("midnight") if hasattr(win, "set_color_scheme") else None
    win.reset_appearance_to_defaults()
    assert (win.corner_radius, win.blur_opacity, win.blur_background) == (ui_style.RADIUS_DEFAULT, 100, False)
    assert win.color_scheme == "system" and win.custom_colors == {} and win.use_system_accent_color
    assert win.settings.value("ui/window_opacity", type=int) == 100
    assert not win._window_effects_active
    assert win.settings.value("ui/corner_radius", type=int) == ui_style.RADIUS_DEFAULT


def test_reset_button_is_beside_close_and_the_old_appearance_button_is_gone(win):
    from app.dialogs.settings_dialog import SettingsDialog
    dialog = SettingsDialog(win)
    try:
        assert dialog.reset_button.text() == "Reset"
        assert not hasattr(win, "settings_reset_appearance")
        assert dialog.reset_button.receivers("2clicked(bool)") > 0
    finally:
        dialog.close()
        dialog.deleteLater()


def test_every_menu_command_has_a_button_or_drop_down_entry_in_the_window(win):
    reachable = set()
    for b in win.findChildren(QPushButton) + win.findChildren(QToolButton):
        reachable.add(b.text().replace("&", "").strip())
        if b.menu():
            stack = [b.menu()]
            while stack:
                for a in stack.pop().actions():
                    reachable.add(a.text().replace("&", "").strip())
                    if a.menu():
                        stack.append(a.menu())
    loose = {"Quit", "Preferences…"}                       # Quit is the window's close; Preferences is the Settings button
    aliases = {"Open Directory…": "Open Directory", "Save Caption": "Save  (Ctrl+S)", "Revert Caption": "Revert", "Browse Dataset…": "Browse",
               "Tag Manager…": "Tag Manager", "Find and Replace Captions…": "Find / Replace", "Crop…": "Crop", "Scale Images…": "Scale",
               "Generate Caption": "Generate Caption with AI…", "Open in File Manager": "Show Image in File Manager",
               "Undo History…": "Undo History…", "Image History…": "History", "Needs Changes": "Mark",
               "Previous Image": "Previous", "Next Image": "Next", "Open Directory…": "Open a Directory…"}
    skip = {"Previous Directories", "Open Group", "Prompt Update", "Regenerate", "Review Prompt", "Review Image", "Reject",
            "Manage Custom Marks…", "Clear All Tasks", "First Image", "Last Image", "Edit Caption (focus the caption box)",
            "Focus the Image Strip", "Hide Image Strip", "Copy Caption", "Redo", "Undo", "Delete", "Rename", "Mirror", "View Large"}   # buttons or key-only entries; Hide Image Strip = the icon-only arrow button in the strip's header row (tested in test_ux_2_15_0)
    missing = []
    for top in win.menuBar().actions():
        for a in top.menu().actions():
            text = a.text().replace("&", "").strip()
            if a.isSeparator() or text in loose or text in skip or a.menu():
                continue
            if text not in reachable and aliases.get(text) not in reachable:
                missing.append(text)
    assert missing == [], missing
