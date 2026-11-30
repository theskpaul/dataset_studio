"""2.14.13: icon theme setup, folder icon from the theme, gap between menu icons and text."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
pytest.importorskip("PySide6")

from PySide6.QtGui import QIcon, QPixmap, QColor  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu  # noqa: E402

from app import icons, menu_style  # noqa: E402


def _app():
    return QApplication.instance() or QApplication([])


def test_kde_icon_theme_is_read_from_kdeglobals(tmp_path, monkeypatch):
    (tmp_path / "kdeglobals").write_text("[Icons]\nTheme=breeze-dark\n")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert icons.kde_icon_theme() == "breeze-dark"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "none"))
    assert icons.kde_icon_theme() == ""


def test_launcher_icon_folder_comes_first_and_missing_ones_are_dropped(tmp_path, monkeypatch):
    _app()
    monkeypatch.setenv("DATASET_STUDIO_ICON_PATH", f"{tmp_path}:/does/not/exist")
    paths = icons.search_paths()
    assert paths[0] == str(tmp_path) and "/does/not/exist" not in paths


def test_a_theme_folder_gives_a_real_folder_icon(tmp_path, monkeypatch):
    _app()
    theme = tmp_path / "mytheme"
    (theme / "places" / "22").mkdir(parents=True)
    pm = QPixmap(22, 22)
    pm.fill(QColor("#e8a317"))
    pm.save(str(theme / "places" / "22" / "folder.png"))
    (theme / "index.theme").write_text("[Icon Theme]\nName=mytheme\nDirectories=places/22\n[places/22]\nSize=22\nType=Fixed\n")
    (tmp_path / "kdeglobals").write_text("[Icons]\nTheme=mytheme\n")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("DATASET_STUDIO_ICON_PATH", str(tmp_path))
    try:
        assert icons.setup_icon_theme() == "mytheme"
        icon = icons.themed_icon("folder")
        assert not icon.isNull() and icon.pixmap(22, 22).toImage().pixelColor(5, 5).name() == "#e8a317"   # untinted
    finally:
        QIcon.setThemeName("")


def test_directory_cards_and_open_button_ask_the_theme_not_the_style():
    for rel, needle in (("app/windows/mixins/file_ops/directory_cards.py", '_theme_icon("folder"'),
                        ("app/main_window/header_viewer.py", '_theme_icon("folder-open"')):
        assert needle in (ROOT / rel).read_text(encoding="utf-8")


def _menu(with_icons, styled):
    menu = QMenu()
    if styled:
        assert menu_style.apply(menu) is True and menu_style.apply(menu) is False      # only once
    for text in ("A rather long menu item name", "Another quite long entry here"):
        menu.addAction(QIcon(QPixmap(16, 16)), text) if with_icons else menu.addAction(text)
    return menu


def test_menu_with_icons_gets_a_wider_icon_column_and_menus_without_icons_do_not():
    _app()
    assert _menu(True, True).sizeHint().width() >= _menu(True, False).sizeHint().width() + menu_style.GAP - 1
    assert _menu(False, True).sizeHint().width() == _menu(False, False).sizeHint().width()


def test_the_filter_applies_the_gap_when_a_menu_is_shown():
    assert "menu_style.apply(obj," in (ROOT / "app/windows/mixins/settings.py").read_text(encoding="utf-8")


def test_polish_dialog_gives_the_common_frame_once_and_skips_qt_dialogs():
    from PySide6.QtWidgets import QDialog, QDialogButtonBox, QMessageBox, QPushButton, QVBoxLayout
    from app import ui_style
    _app()
    dialog = QDialog()
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(30, 30, 30, 30)
    button = QPushButton("Go")
    box = QDialogButtonBox()
    box.setCenterButtons(True)
    layout.addWidget(button); layout.addWidget(box)
    assert ui_style.polish_dialog(dialog) is True and ui_style.polish_dialog(dialog) is False
    assert layout.contentsMargins().left() == ui_style.DIALOG_MARGIN and layout.spacing() == ui_style.DIALOG_SPACING
    assert button.minimumHeight() >= ui_style.DIALOG_BUTTON_HEIGHT and not box.centerButtons()
    assert ui_style.polish_dialog(QMessageBox()) is False


def test_the_event_filter_polishes_dialogs_when_shown():
    assert "ui_style.polish_dialog(obj)" in (ROOT / "app/windows/mixins/settings.py").read_text(encoding="utf-8")
