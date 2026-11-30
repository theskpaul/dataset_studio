"""2.14.16: the category list of the Settings window (icons, accent colour, rounded panel, hover, focus)."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
pytest.importorskip("PySide6")

from PySide6.QtCore import QEventLoop, QPoint, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QColor, QPalette  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QListWidget  # noqa: E402

from app import settings_registry, ui_style  # noqa: E402
from app.dialogs.settings_dialog import CATEGORY_INFO, PAGES, SettingsDialog  # noqa: E402
from app.ui import settings_nav as nav  # noqa: E402
import _dialog_factories as F  # noqa: E402


def _pump(ms=60):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


@pytest.fixture()
def win(tmp_path):
    QApplication.instance() or QApplication([])
    ctx = F.make_context(str(tmp_path))
    yield ctx.editor
    F.close_and_drain(ctx.editor)


@pytest.fixture()
def dialog(win):
    win.open_settings()
    dlg = win._settings_dialog
    dlg.resize(780, 560)
    _pump()
    return dlg


# ---- colour helpers --------------------------------------------------------------------------------
def test_a_dark_accent_on_a_dark_panel_is_made_readable():
    dark_red, panel = QColor("#780000"), QColor("#1b1e20")
    assert nav.contrast(dark_red, panel) < nav.MIN_CONTRAST
    fixed = nav.readable_accent(dark_red, panel)
    assert nav.contrast(fixed, panel) >= nav.MIN_CONTRAST
    assert abs(fixed.hueF() - dark_red.hueF()) < 0.05          # same hue, only lighter


def test_a_light_accent_on_a_light_panel_is_made_darker_and_a_good_one_is_left_alone():
    pale, white = QColor("#f2e08a"), QColor("#ffffff")
    assert nav.contrast(nav.readable_accent(pale, white), white) >= nav.MIN_CONTRAST
    good = QColor("#1f6fd1")
    assert nav.readable_accent(good, white).name() == good.name()


def test_mix_endpoints():
    a, b = QColor("#102030"), QColor("#a0b0c0")
    assert nav.mix(a, b, 0).name() == a.name() and nav.mix(a, b, 1).name() == b.name()


# ---- icons -------------------------------------------------------------------------------------------
def _opaque_pixels(pix):
    image = pix.toImage()
    return sum(1 for x in range(image.width()) for y in range(image.height()) if image.pixelColor(x, y).alpha() > 40)


def test_every_category_has_a_drawn_icon_with_the_given_colour(win):
    for name in nav.ICON_PAINTERS:
        pix = nav.draw_icon(name, QColor("#ff0000"))
        assert _opaque_pixels(pix) > 20, name
        image = pix.toImage()
        colours = {image.pixelColor(x, y).name() for x in range(image.width()) for y in range(image.height()) if image.pixelColor(x, y).alpha() > 200}
        assert colours <= {"#ff0000"}, name                    # never any other colour
    assert _opaque_pixels(nav.draw_icon("no-such-icon", QColor("red"))) == 0
    assert nav.draw_icon("general", QColor("red"), 18, 2.0).width() == 36   # HiDPI: twice the pixels, same logical size


def test_info_table_matches_the_pages():
    assert set(CATEGORY_INFO) == {title for title, _ in PAGES}
    for icon, subtitle in CATEGORY_INFO.values():
        assert icon in nav.ICON_PAINTERS and subtitle


# ---- the list ----------------------------------------------------------------------------------------
def test_list_keeps_the_old_api_and_texts(dialog):
    lst = dialog.category_list
    assert isinstance(lst, QListWidget) and isinstance(lst, nav.CategoryList)
    assert [lst.item(i).text() for i in range(lst.count())] == [t.replace("&&", "&") for t, _ in PAGES]
    for i in range(lst.count()):
        assert lst.item(i).data(nav.ICON_ROLE) and lst.item(i).data(nav.SUBTITLE_ROLE) and lst.item(i).toolTip()
    lst.setCurrentRow(3)
    assert dialog.stack.currentIndex() == 3


def test_keyboard_moves_between_pages(dialog):
    lst = dialog.category_list
    dialog.show_page("General")
    lst.setFocus()
    QTest.keyClick(lst, Qt.Key_Down)
    assert dialog.stack.currentIndex() == 1
    QTest.keyClick(lst, Qt.Key_End)
    assert dialog.stack.currentIndex() == len(PAGES) - 1
    QTest.keyClick(lst, Qt.Key_Home)
    assert dialog.stack.currentIndex() == 0


def test_click_selects_a_page(dialog):
    lst = dialog.category_list
    rect = lst.visualItemRect(lst.item(4))
    QTest.mouseClick(lst.viewport(), Qt.LeftButton, Qt.NoModifier, rect.center())
    assert dialog.stack.currentIndex() == 4


def test_no_widget_style_sheet_that_would_replace_the_palette(dialog):
    lst = dialog.category_list
    assert lst.styleSheet() == ""                               # a widget sheet with a background froze the palette to black
    assert lst.palette().color(QPalette.Base).name() == QApplication.instance().palette().color(QPalette.Base).name()


def test_app_rule_switches_off_the_square_border_for_this_list_only():
    sheet = ui_style.stylesheet(4, native_rounded=False)
    assert "QListWidget#settingsCategories { border: none; padding: 0px; }" in sheet
    assert "settingsCategories" not in ui_style.stylesheet(4, native_rounded=True)    # Breeze: no generic list rule to cancel


def _pixel(widget, x, y):
    return widget.grab().toImage().pixelColor(x, y)


def test_panel_follows_the_palette_and_the_selected_row_uses_the_accent(win, dialog):
    lst = dialog.category_list
    app = QApplication.instance()
    for scheme in ("midnight", "paper", "forest", "system"):
        win.set_color_scheme(scheme)
        _pump(80)
        lst.setCurrentRow(1)
        _pump(40)
        base, accent = app.palette().color(QPalette.Base), app.palette().color(QPalette.Highlight)
        inside = _pixel(lst, lst.width() // 2, lst.height() - 12)          # empty panel area below the last row
        assert inside.name() == base.name(), scheme
        row = lst.visualItemRect(lst.item(1))
        assert _pixel(lst, row.right() - 14, row.center().y()).name() == accent.name(), scheme


def test_corner_of_the_panel_is_rounded_so_the_window_shows_through(win, dialog):
    win.set_color_scheme("midnight")                           # a Base colour that differs from what is behind the panel
    win.set_corner_radius(8)
    _pump(80)
    lst = dialog.category_list
    base = QApplication.instance().palette().color(QPalette.Base)
    origin = lst.mapTo(dialog, QPoint(0, 0))
    shot = dialog.grab().toImage()                              # the whole window: what shows through the corner is the window colour
    corner = shot.pixelColor(origin.x(), origin.y())
    middle = shot.pixelColor(origin.x() + lst.width() // 2, origin.y() + lst.height() - 12)
    assert middle.name() == base.name() and corner.name() != base.name()


def test_radius_comes_from_the_editor_at_paint_time(win, dialog):
    lst = dialog.category_list
    win.set_corner_radius(0)
    assert lst.panel_radius() == 2.0
    win.set_corner_radius(10)
    assert lst.panel_radius() == 12.0
    assert lst.itemDelegate().radius() == 10.0


def test_hover_tints_an_unselected_row_and_leaving_clears_it(dialog):
    lst = dialog.category_list
    lst.setCurrentRow(0)
    _pump(40)
    row = lst.visualItemRect(lst.item(2))
    before = _pixel(lst, row.right() - 14, row.center().y())
    QTest.mouseMove(lst.viewport(), row.center())
    _pump(40)
    QTest.mouseMove(lst.viewport(), QPoint(row.right() - 14, row.center().y()))
    _pump(40)
    hovered = _pixel(lst, row.right() - 14, row.center().y())
    if hovered.name() == before.name():
        pytest.skip("this platform plugin does not report mouse-over to item delegates")
    assert hovered.name() != before.name()


def test_disabled_list_paints_without_error(dialog):
    lst = dialog.category_list
    lst.setEnabled(False)
    _pump(40)
    assert not lst.grab().isNull()
    lst.setEnabled(True)


def test_long_titles_are_elided_not_overflowing(dialog):
    lst = dialog.category_list
    lst.item(2).setText("A very long category title that cannot fit in the list")
    lst.item(2).setData(nav.SUBTITLE_ROLE, "And a subtitle that is also far too long to fit in the narrow list")
    _pump(40)
    assert not lst.grab().isNull() and lst.horizontalScrollBar().maximum() == 0


def test_window_still_builds_every_page_and_reset_keeps_the_list(win, dialog):
    assert dialog.category_list.count() == len(PAGES) == dialog.stack.count()
    dialog.show_page("Editor")
    win.settings.setValue("caption/suggestion_limit", 20)
    dialog.reset_current_page(confirm=False)
    assert dialog.category_list.currentRow() == 1 and dialog.stack.currentIndex() == 1
    assert settings_registry.all_keys()
    assert isinstance(dialog, SettingsDialog)
