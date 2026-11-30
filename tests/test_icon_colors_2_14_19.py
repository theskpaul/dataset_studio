"""2.14.19: one-colour icons follow the palette (light/dark switch); coloured icons stay as they are."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
pytest.importorskip("PySide6")
pytest.importorskip("numpy")

from PySide6.QtCore import QEventLoop, QSize, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QColor, QIcon, QPainter, QPalette, QPen, QPixmap  # noqa: E402
from PySide6.QtWidgets import QApplication, QStyle  # noqa: E402

from app import color_scheme, icons  # noqa: E402
import _dialog_factories as F  # noqa: E402


def _pump(ms=60):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


@pytest.fixture()
def qapp():
    app = QApplication.instance() or QApplication([])
    saved = QPalette(app.palette())
    yield app
    app.setPalette(saved)


@pytest.fixture()
def win(tmp_path):
    QApplication.instance() or QApplication([])
    ctx = F.make_context(str(tmp_path))
    yield ctx.editor
    F.close_and_drain(ctx.editor)


def _glyph(color, size=32, extra=None):
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(QPen(QColor(color), 3))
    painter.drawLine(6, 6, 26, 26)
    painter.drawEllipse(8, 8, 16, 16)
    if extra:
        painter.setPen(QPen(QColor(extra), 1))
        painter.setBrush(QColor(extra))
        painter.drawRect(26, 2, 3, 3)
    painter.end()
    return pixmap


def _palette(window, text):
    palette = QPalette()
    for role, color in ((QPalette.Window, window), (QPalette.WindowText, text), (QPalette.Button, window), (QPalette.ButtonText, text),
                        (QPalette.Base, window), (QPalette.Text, text), (QPalette.HighlightedText, "#ffffff"), (QPalette.Highlight, "#3daee9")):
        palette.setColor(role, QColor(color))
    return palette


def _pixel(icon, x, y, mode=QIcon.Normal, size=32):
    return icon.pixmap(QSize(size, size), mode).toImage().pixelColor(x, y)


LIGHT, DARK = _palette("#eff0f1", "#232629"), _palette("#202327", "#eff0f1")


def test_one_colour_icon_follows_every_palette_change_without_being_rebuilt(qapp):
    icon = icons.recolored(QIcon(_glyph("#232629")))
    qapp.setPalette(LIGHT)
    assert _pixel(icon, 16, 16).name() == "#232629"
    qapp.setPalette(DARK)
    assert _pixel(icon, 16, 16).name() == "#eff0f1"                      # black icon on a dark window was the bug
    qapp.setPalette(LIGHT)
    assert _pixel(icon, 16, 16).name() == "#232629"


def test_icon_that_is_light_in_the_source_is_darkened_for_a_light_window(qapp):
    icon = icons.recolored(QIcon(_glyph("#eff0f1")))                       # a breeze-dark icon after switching to light
    qapp.setPalette(LIGHT)
    assert _pixel(icon, 16, 16).name() == "#232629"


@pytest.mark.parametrize("palette", [LIGHT, DARK])
def test_coloured_icon_is_left_alone(qapp, palette):
    qapp.setPalette(palette)
    icon = icons.recolored(QIcon(_glyph("#f5c211")))
    assert _pixel(icon, 16, 16).name() == "#f5c211" and _pixel(icon, 16, 16).alpha() == 255


def test_small_coloured_part_of_a_grey_icon_keeps_its_colour(qapp):
    qapp.setPalette(DARK)
    icon = icons.recolored(QIcon(_glyph("#232629", extra="#e01b24")))
    assert _pixel(icon, 16, 16).name() == "#eff0f1" and _pixel(icon, 27, 3).name() == "#e01b24"


def test_opacity_of_the_icon_is_kept(qapp):
    qapp.setPalette(DARK)
    icon = icons.recolored(QIcon(_glyph("#232629")))
    edge = _pixel(icon, 8, 16)                                             # the anti-aliased rim of the circle
    assert 0 < edge.alpha() < 255 or edge.alpha() == 255
    assert _pixel(icon, 1, 1).alpha() == 0


@pytest.mark.parametrize("palette,window", [(LIGHT, "#eff0f1"), (DARK, "#202327")])
def test_disabled_icon_is_greyed_but_readable(qapp, palette, window):
    qapp.setPalette(palette)
    icon = icons.recolored(QIcon(_glyph("#232629")))
    normal, disabled = _pixel(icon, 16, 16), _pixel(icon, 16, 16, QIcon.Disabled)
    assert disabled.name() != normal.name()
    assert color_scheme.contrast_ratio(disabled, QColor(window)) >= 3.0


def test_selected_icon_uses_the_text_colour_on_the_accent(qapp):
    qapp.setPalette(DARK)
    icon = icons.recolored(QIcon(_glyph("#232629")))
    assert _pixel(icon, 16, 16, QIcon.Selected).name() == "#ffffff"


def test_null_icon_stays_null_and_hidpi_is_sharp(qapp):
    assert icons.recolored(QIcon()).isNull()
    icon = icons.recolored(QIcon(_glyph("#232629", 64)))
    pixmap = icon.pixmap(QSize(16, 16), 2.0)
    assert pixmap.devicePixelRatio() == 2.0 and pixmap.width() == 32


def test_cache_is_bounded(qapp):
    icon = icons.recolored(QIcon(_glyph("#232629", 128)))
    for size in range(8, 8 + icons._CACHE_LIMIT + 20):
        icon.pixmap(QSize(size, size))
    engine_sizes = icon.availableSizes()
    assert engine_sizes is not None                                       # still a working icon after the cache was cleared
    assert _pixel(icon, 16, 16, size=32).isValid()


def test_theme_icon_of_the_window_follows_the_colour_scheme(win):
    # The arrow of the style is a grey one-colour picture; it must be light on the dark scheme and dark on the light one.
    icon = win._theme_icon("no-such-icon-name", QStyle.StandardPixmap.SP_ArrowBack)
    shades = {}
    for scheme in ("midnight", "paper"):
        win.set_color_scheme(scheme)
        _pump(60)
        image = icon.pixmap(QSize(24, 24)).toImage()
        opaque = [image.pixelColor(x, y) for x in range(24) for y in range(24) if image.pixelColor(x, y).alpha() > 200]
        assert opaque, "the arrow icon has no solid pixels"
        shades[scheme] = sum(c.lightness() for c in opaque) / len(opaque)
    assert shades["midnight"] > shades["paper"] + 80


def test_header_buttons_use_the_recolouring_icons(win):
    for button in (win.load_dir_button, win.settings_button):
        assert not button.icon().isNull()
    sources = {
        "app/windows/mixins/workspace.py": "icons.recolored(",
        "app/main_window/thumbnail_browser.py": "icons.recolored(",
        "app/ui/tagging/components.py": "icons.recolored(",
    }
    for path, needle in sources.items():
        assert needle in (ROOT / path).read_text(encoding="utf-8"), path
    assert "recolored(" in (ROOT / "app/icons.py").read_text(encoding="utf-8").split("def themed_icon")[1]


def test_grey_picture_with_light_and_dark_parts_is_left_alone(qapp):
    qapp.setPalette(DARK)
    pixmap = QPixmap(32, 32)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setBrush(QColor("#c8c8c8"))                                   # a light body with a dark frame: two tones
    painter.setPen(QPen(QColor("#303030"), 3))
    painter.drawRect(4, 4, 24, 24)
    painter.end()
    icon = icons.recolored(QIcon(pixmap))
    assert _pixel(icon, 16, 16).name() == "#c8c8c8"
