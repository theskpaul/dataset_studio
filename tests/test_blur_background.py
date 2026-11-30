"""2.13.26: optional KWin-blurred translucent window background (logic only; KWin is not available offscreen)."""
import sys
from pathlib import Path

import pytest

QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import QCoreApplication, QEvent, Qt  # noqa: E402
from PySide6.QtGui import QColor, QPalette  # noqa: E402

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))

from app import window_effects  # noqa: E402


def test_translucent_palette_only_touches_the_window_role():
    base = QPalette()
    base.setColor(QPalette.Window, QColor("#2b2f33"))
    palette = window_effects.translucent_palette(base, 60)
    assert abs(palette.color(QPalette.Window).alphaF() - 0.6) < 0.01
    for role in (QPalette.Base, QPalette.AlternateBase):      # 2.14.13: widget backgrounds have their own opacity setting
        assert not palette.resolveMask() & (1 << role.value)
    assert palette.color(QPalette.Window).rgb() == QColor("#2b2f33").rgb()      # colour kept, only alpha changes
    assert not palette.resolveMask() & (1 << QPalette.Button.value)               # sparse: buttons stay themed
    assert window_effects.clamp_opacity(5) == window_effects.OPACITY_MIN
    assert window_effects.clamp_opacity("garbage") == window_effects.OPACITY_DEFAULT


def test_unavailable_reasons(monkeypatch):
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    assert "offscreen" in window_effects.blur_unavailable_reason()               # wrong Qt platform
    monkeypatch.setattr(window_effects.QGuiApplication, "platformName", staticmethod(lambda: "wayland"))
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "GNOME")
    assert "KDE" in window_effects.blur_unavailable_reason()
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "KDE")
    monkeypatch.setattr(window_effects, "_function", None)
    assert "libKF6WindowSystem" in window_effects.blur_unavailable_reason()
    monkeypatch.setattr(window_effects, "_function", lambda *a: None)
    assert window_effects.blur_unavailable_reason() == ""


def test_set_blur_calls_kwindoweffects_with_the_window_and_swallows_failures(monkeypatch):
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    widget = QtWidgets.QWidget()
    widget.show()
    calls = []
    monkeypatch.setattr(window_effects, "_function", lambda ptr, enable, region: calls.append((ptr, enable, region)))
    assert window_effects.set_blur(widget, True)
    assert calls and calls[0][0] and calls[0][1] is True and calls[0][2]
    def boom(*a):
        raise OSError("symbol gone")
    monkeypatch.setattr(window_effects, "_function", boom)
    assert window_effects.set_blur(widget, True) is False                         # must not raise
    monkeypatch.setattr(window_effects, "_function", None)
    assert window_effects.set_blur(widget, True) is False
    widget.close()


@pytest.fixture()
def win():
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from app import memory
    from app.main_window import ImageTextEditor
    editor = ImageTextEditor()
    editor.auto_content_rating = False
    editor.resize(900, 600)
    editor.show()
    yield editor
    editor.close()
    editor.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    if memory._timer is not None:
        memory._timer.stop()


def test_window_turns_translucent_only_when_enabled_and_supported(win, monkeypatch):
    requests = []
    monkeypatch.setattr(window_effects, "set_blur", lambda widget, enable: requests.append(enable) or True)
    # supported but off -> opaque
    monkeypatch.setattr(window_effects, "blur_available", lambda: True)
    win._apply_window_effects()
    assert not win._window_effects_active and win.testAttribute(Qt.WA_TranslucentBackground)   # alpha-capable surface, painted opaque
    # on -> translucent, alpha follows the slider, blur requested
    win.set_blur_background(True)
    win.set_blur_opacity(70)
    assert win.testAttribute(Qt.WA_TranslucentBackground)
    assert abs(win.palette().color(QPalette.Window).alphaF() - 0.7) < 0.01
    assert requests and requests[-1] is True
    assert win.settings.value("ui/blur_background", False, type=bool) is True
    assert win.settings.value("ui/window_opacity", 0, type=int) == 70     # 2.14: transparency is its own setting
    # off again -> fully opaque palette, blur withdrawn
    win.set_blur_background(False)
    assert win.testAttribute(Qt.WA_TranslucentBackground)      # 2.14: transparency no longer needs the blur
    win.set_blur_opacity(100)
    assert not win._window_effects_active and win.testAttribute(Qt.WA_TranslucentBackground)
    assert win.palette().color(QPalette.Window).alpha() == 255
    assert requests[-1] is False


def test_unsupported_session_stays_opaque_even_when_the_setting_is_on(win, monkeypatch):
    monkeypatch.setattr(window_effects, "blur_available", lambda: False)
    win.set_blur_background(True)
    assert not win._window_effects_active
    assert win.palette().color(QPalette.Window).alpha() == 255


def test_settings_page_exposes_the_controls_disabled_when_unavailable(win):
    win.open_settings("Appearance")
    assert win.settings_blur_check.isChecked() == bool(win.blur_background)
    assert not win.settings_blur_check.isEnabled()                               # offscreen: reason shown, controls off
    assert win.settings_blur_opacity.text() == "See-through window background"      # a switch since 2.17.2 (was a slider)


def test_frost_tile_is_small_cached_and_faint():
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    tile = window_effects.frost_tile()
    assert tile.width() == tile.height() == window_effects.FROST_TILE
    assert window_effects.frost_tile() is tile                                    # cached, not rebuilt
    alphas = {tile.toImage().pixelColor(x, y).alpha() for x in range(0, 64, 7) for y in range(0, 64, 5)}
    assert max(alphas) <= 20                                                       # grain stays faint


def test_paint_frost_draws_over_a_transparent_widget():
    from PySide6.QtGui import QImage
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    widget = QtWidgets.QWidget(); widget.resize(120, 90)
    image = QImage(120, 90, QImage.Format.Format_ARGB32_Premultiplied); image.fill(0)
    window_effects.paint_frost(widget, image)
    assert any(image.pixelColor(x, 5).alpha() > 0 for x in range(120))            # sheen/grain landed
    assert image.pixelColor(60, 85).alpha() < image.pixelColor(60, 2).alpha() + 20  # sheen fades downward


# ---- 2.14.3: text stays readable on the glass -------------------------------------------
def test_text_flips_when_the_tint_would_hide_it():
    from PySide6.QtGui import QColor, QPalette
    from app import color_scheme, window_effects
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark = QPalette()
    dark.setColor(QPalette.Window, QColor("#202326")); dark.setColor(QPalette.Base, QColor("#141618"))
    dark.setColor(QPalette.WindowText, QColor("white")); dark.setColor(QPalette.Text, QColor("white"))
    # white text, strong whitish tint: the text must become dark
    palette, _ = window_effects.readable_translucent_palette(dark, 85, QColor("#fcfcfd"), 100)
    assert color_scheme.contrast_ratio(palette.color(QPalette.WindowText), QColor("#fcfcfd")) >= 3.5
    assert palette.color(QPalette.WindowText).lightness() < 128
    # no tint, dark window: white text stays white
    palette, _ = window_effects.readable_translucent_palette(dark, 100, None, 0)
    assert palette.color(QPalette.WindowText) == QColor("white")
    # light theme with a dark tint: dark text must become light
    light = QPalette()
    light.setColor(QPalette.Window, QColor("#efefef")); light.setColor(QPalette.Base, QColor("#ffffff"))
    light.setColor(QPalette.WindowText, QColor("black")); light.setColor(QPalette.Text, QColor("black"))
    palette, _ = window_effects.readable_translucent_palette(light, 85, QColor("#101010"), 100)
    assert palette.color(QPalette.WindowText).lightness() > 128


def test_slider_is_exact_unless_the_user_asks_for_the_solid_guard():
    """2.14.3 floored the opacity at 55-65 %, so the slider did nothing below that and the blur had nothing to show."""
    from PySide6.QtGui import QColor, QPalette
    from app import window_effects
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark = QPalette()
    dark.setColor(QPalette.Window, QColor("#202326")); dark.setColor(QPalette.Base, QColor("#141618"))
    dark.setColor(QPalette.WindowText, QColor("white")); dark.setColor(QPalette.Text, QColor("white"))
    for requested in (30, 35, 50, 64):
        palette, effective = window_effects.readable_translucent_palette(dark, requested, None, 0)
        assert effective == requested
        assert palette.color(QPalette.Window).alphaF() == pytest.approx(requested / 100.0, abs=0.01)


def test_a_very_see_through_window_is_made_solid_enough_for_the_text():
    from PySide6.QtGui import QColor, QPalette
    from app import color_scheme, window_effects
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark = QPalette()
    dark.setColor(QPalette.Window, QColor("#202326")); dark.setColor(QPalette.Base, QColor("#141618"))
    dark.setColor(QPalette.WindowText, QColor("white")); dark.setColor(QPalette.Text, QColor("white"))
    palette, effective = window_effects.readable_translucent_palette(dark, 30, None, 0, keep_solid=True)
    assert effective > 30                                        # 30 % over a white wallpaper would hide white text
    over_white = window_effects._over(QColor("#202326"), effective / 100.0, QColor("white"))
    assert color_scheme.contrast_ratio(QColor("white"), over_white) >= 3.5
    assert palette.color(QPalette.Window).alphaF() == pytest.approx(effective / 100.0, abs=0.01)
    # the user's own choice is kept when it is already readable
    assert window_effects.readable_translucent_palette(dark, 100, None, 0, keep_solid=True)[1] == 100


def test_window_applies_readable_text_and_follows_the_tint(win):
    from PySide6.QtGui import QPalette
    win.set_blur_opacity(70)
    win.set_frost_tint_mode("theme")
    win.set_frost_tint_intensity(0)
    base_text = win.palette().color(QPalette.WindowText)
    win.set_frost_tint_color("#fafafa")
    win.set_frost_tint_intensity(100)
    assert win._effective_opacity == 70                          # exact: the guard is off by default
    win.set_keep_text_solid(True)
    assert win._effective_opacity >= 70
    win.set_keep_text_solid(False)
    from app import color_scheme
    assert color_scheme.contrast_ratio(win.palette().color(QPalette.WindowText), win._tint_cache[1]) >= 3.5
    win.set_blur_opacity(100)                                    # opaque again: plain native palette
    assert win._effective_opacity == 100


def test_surface_always_has_an_alpha_channel_so_the_slider_can_never_get_stuck(win):
    """Real-compositor finding: a surface created without alpha can never become see-through (hide/show does not fix it).
    So the window is created see-through-capable and just paints opaque at 100 %; nothing is ever re-created."""
    from PySide6.QtCore import Qt
    assert win.testAttribute(Qt.WA_TranslucentBackground)          # at 100 %, from the first frame on
    assert not hasattr(win, "_recreate_native_window")
    for value in (100, 70, 60, 100, 35):
        win.set_blur_opacity(value)
        assert win.testAttribute(Qt.WA_TranslucentBackground) and win.isVisible()
        assert win._window_effects_active == (value < 100)
    win.set_blur_opacity(100)
    assert win.palette().color(QPalette.Window).alpha() == 255      # opaque again, painted solid


def test_solid_window_paints_an_opaque_base_and_glass_is_left_alone(win):
    """The alpha-capable surface is not filled by Qt: at 100 % the window paints its own opaque base."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage
    win.set_blur_opacity(100)
    image = QImage(win.size(), QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)
    win.render(image)
    for x, y in ((3, 3), (win.width() // 2, 2), (win.width() - 4, win.height() - 4)):
        assert image.pixelColor(x, y).alpha() == 255, (x, y)
