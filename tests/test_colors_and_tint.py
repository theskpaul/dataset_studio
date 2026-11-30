"""2.13.29: colour schemes (roles used in different places) and the colour tint on the frosted glass."""
import sys
from pathlib import Path

import pytest

QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import QPoint  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPalette, QRegion  # noqa: E402

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from test_scale_ratio_and_upscale import _pump, win  # noqa: E402,F401
from app import color_scheme, window_effects  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


# ---- scheme logic -----------------------------------------------------------------------------
def test_every_preset_is_readable_and_complete(qapp):
    for key, (_label, colors) in color_scheme.PRESETS.items():
        if key in ("system", "custom"):
            continue
        assert set(color_scheme.ROLE_KEYS) <= set(colors), key
        palette = color_scheme.build_palette(QPalette(), color_scheme.scheme_colors(key))
        for fg, bg in ((QPalette.WindowText, QPalette.Window), (QPalette.Text, QPalette.Base), (QPalette.ButtonText, QPalette.Button)):
            assert color_scheme.contrast_ratio(palette.color(fg), palette.color(bg)) >= color_scheme.MIN_CONTRAST, (key, fg)


def test_unreadable_text_is_replaced_and_bad_values_are_ignored(qapp):
    palette = color_scheme.build_palette(QPalette(), {"window": "#101010", "surface": "#101010", "text": "#141414"})
    assert palette.color(QPalette.WindowText) == QColor("#ffffff") and palette.color(QPalette.Text) == QColor("#ffffff")
    assert color_scheme.scheme_colors("custom", {"window": "nonsense", "text": "#abc", "bogus": "#fff"}) == {"text": "#aabbcc", "bogus": "#ffffff"}
    untouched = QPalette()
    assert color_scheme.build_palette(untouched, {}).color(QPalette.Window) == untouched.color(QPalette.Window)


def test_roles_map_to_different_places(qapp):
    palette = color_scheme.build_palette(QPalette(), {"window": "#202428", "surface": "#101214", "button": "#3a4048", "link": "#66aaff"})
    assert palette.color(QPalette.Window) == QColor("#202428") and palette.color(QPalette.Base) == QColor("#101214")
    assert palette.color(QPalette.Button) == QColor("#3a4048") and palette.color(QPalette.Link).blue() > 200
    assert palette.color(QPalette.AlternateBase) != palette.color(QPalette.Base)       # derived stripe colour


# ---- in the window ----------------------------------------------------------------------------
def test_scheme_changes_the_app_palette_and_the_app_drawn_colours(win):
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    win.set_color_scheme("sand")
    assert QApplication.palette().color(QPalette.Window) == QColor("#efe8da")
    assert QApplication.palette().color(QPalette.Highlight) == QColor("#b8742a")        # the preset's accent
    assert color_scheme.app_color(app, "danger") == QColor("#c0392b")
    win._apply_token_state_style("over")
    assert "rgba(192, 57, 43, 100)" in win.text_edit.styleSheet()
    win._apply_token_state_style("warning")
    assert "rgba(217, 154, 0, 95)" in win.text_edit.styleSheet()
    win.set_color_scheme("system")
    assert QApplication.palette().color(QPalette.Window) == win._base_palette.color(QPalette.Window)    # nothing stacks
    win._apply_token_state_style("over")
    assert "rgba(235, 70, 70, 100)" in win.text_edit.styleSheet()


def test_custom_colour_starts_from_the_preset_persists_and_resets(win):
    from PySide6.QtWidgets import QApplication
    win.set_color_scheme("slate")
    win.set_custom_color("window", "#334455")
    assert win.color_scheme == "custom"
    assert win.custom_colors["window"] == "#334455" and win.custom_colors["surface"] == "#202327"   # rest kept from slate
    assert QApplication.palette().color(QPalette.Window) == QColor("#334455")
    assert win.settings.value("ui/colors/window") == "#334455" and win.settings.value("ui/color_scheme") == "custom"
    assert win._load_custom_colors()["window"] == "#334455"
    win.set_custom_color("window", "not a colour")
    assert win.custom_colors["window"] == "#334455"
    win.reset_colors()
    assert win.color_scheme == "system" and win.custom_colors == {}


# ---- tint -------------------------------------------------------------------------------------
def test_tint_modes(qapp):
    light, dark = QColor("#efefef"), QColor("#202020")
    assert window_effects.tint_color("none", light) is None
    assert window_effects.tint_color("theme", light).lightness() > 240          # whitish glass in a light theme
    assert window_effects.tint_color("theme", dark).lightness() < 40            # dark glass in a dark theme
    assert window_effects.tint_color("manual", dark, "#336699") == QColor("#336699")
    assert window_effects.tint_color("manual", dark, "garbage").lightness() < 40   # bad colour: falls back to automatic
    assert window_effects.tint_color("image", dark, "", QColor("#aa2200")) == QColor("#aa2200")
    assert window_effects.tint_color("image", dark, "", None).lightness() < 40     # no image yet


def test_tint_strength_scales_and_never_becomes_opaque(qapp):
    assert window_effects.tint_alpha(0) == 0
    assert window_effects.tint_alpha(50) < window_effects.tint_alpha(100) < 255
    assert window_effects.tint_alpha(100) == round(window_effects.TINT_MAX_ALPHA * 255)
    assert window_effects.clamp_intensity(-5) == 0 and window_effects.clamp_intensity(900) == 100
    assert window_effects.clamp_intensity("x") == window_effects.TINT_INTENSITY_DEFAULT


def test_dominant_color_and_painting(qapp):
    image = QImage(40, 30, QImage.Format_RGB32)
    image.fill(QColor(200, 40, 20))
    color = window_effects.dominant_color(image)
    assert abs(color.red() - 200) <= 2 and abs(color.green() - 40) <= 2
    assert window_effects.dominant_color(QImage()) is None
    class Glass(QtWidgets.QWidget):
        strength = 60

        def paintEvent(self, _event):
            window_effects.paint_tint(self, QColor("#ff0000"), self.strength)

    def painted_pixel(strength):
        widget = Glass()
        widget.strength = strength
        widget.resize(20, 20)
        target = QImage(20, 20, QImage.Format_ARGB32)
        target.fill(0)
        widget.render(target, QPoint(0, 0), QRegion(), QtWidgets.QWidget.RenderFlag.DrawChildren)     # no window background: only our paint
        return target.pixelColor(5, 5)

    pixel = painted_pixel(60)
    assert pixel.red() == 255 and pixel.green() == 0 and pixel.alpha() == window_effects.tint_alpha(60)
    assert painted_pixel(0).alpha() == 0                                           # strength 0 paints nothing


def test_tint_follows_the_image_on_screen_in_image_mode(win):
    win._window_effects_active = True            # KWin is not available offscreen; the logic does not need it
    win.set_frost_tint_mode("image")
    win.select_pair(0)
    assert win._image_tint is not None and abs(win._image_tint.red() - 200) <= 3 and abs(win._image_tint.green() - 30) <= 3
    win.set_frost_tint_mode("theme")
    previous = win._image_tint
    win._update_image_tint()
    assert win._image_tint == previous            # not recomputed outside image mode


def test_tint_settings_persist_and_the_colour_choice_switches_to_manual(win):
    win.set_frost_tint_intensity(70)
    win.set_frost_tint_color("#112233")
    assert win.frost_tint_mode == "manual" and win.frost_tint_color == "#112233" and win.frost_tint_intensity == 70
    assert win.settings.value("ui/frost_tint_mode") == "manual" and int(win.settings.value("ui/frost_tint_intensity")) == 70
    win.set_frost_tint_color("garbage")
    assert win.frost_tint_color == "#112233"


def test_settings_window_has_the_new_controls_and_they_follow_the_state(win):
    from app.dialogs import SettingsDialog
    dialog = SettingsDialog(win)
    assert dialog is not None and hasattr(win, "settings_scheme_combo") and hasattr(win, "settings_tint_mode")
    win.set_color_scheme("forest")
    assert win.settings_scheme_combo.currentData() == "forest"
    win.set_frost_tint_mode("none")
    assert win.settings_tint_mode.currentData() == "none"
    assert not win.settings_tint_intensity.isEnabled()                             # nothing to scale with no tint
    assert set(win.settings_color_buttons) == set(color_scheme.ROLE_KEYS)
