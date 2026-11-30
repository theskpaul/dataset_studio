"""2.14.11: Plasma colours are read from kdeglobals and a light/dark switch is followed."""
import sys
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtGui import QPalette  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app import plasma  # noqa: E402

DARK = """[Colors:Window]
BackgroundNormal=35,38,41
ForegroundNormal=252,252,252
ForegroundInactive=161,169,177
[Colors:View]
BackgroundNormal=27,30,32
BackgroundAlternate=35,38,41
ForegroundNormal=252,252,252
[Colors:Button]
BackgroundNormal=49,54,59
ForegroundNormal=252,252,252
[Colors:Selection]
BackgroundNormal=61,174,233
ForegroundNormal=255,255,255
"""
LIGHT = DARK.replace("35,38,41", "239,240,241").replace("27,30,32", "255,255,255").replace("252,252,252", "35,38,41").replace("49,54,59", "252,252,252")


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def pump(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def test_dark_and_light_files_give_dark_and_light_palettes(tmp_path):
    dark_file, light_file = tmp_path / "dark", tmp_path / "light"
    dark_file.write_text(DARK)
    light_file.write_text(LIGHT)
    dark, light = plasma.read_kde_palette(dark_file), plasma.read_kde_palette(light_file)
    assert dark.color(QPalette.Window).lightness() < 80 and light.color(QPalette.Window).lightness() > 200
    assert dark.color(QPalette.Text).lightness() > 200 and light.color(QPalette.Text).lightness() < 80
    assert dark.color(QPalette.Highlight).name() == "#3daee9"
    assert plasma.palette_signature(dark) != plasma.palette_signature(light)


def test_missing_or_broken_files_give_none_not_errors(tmp_path):
    assert plasma.read_kde_palette(tmp_path / "nope") is None
    broken = tmp_path / "broken"
    broken.write_text("[Colors:Window]\nBackgroundNormal=banana\n")
    assert plasma.read_kde_palette(broken) is None
    odd = tmp_path / "odd"
    odd.write_bytes(b"\xff\xfe not an ini file")
    assert plasma.read_kde_palette(odd) is None


def test_not_a_kde_session_reads_nothing(monkeypatch):
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "GNOME")
    assert plasma.read_kde_palette() is None


def test_watcher_fires_once_after_the_file_is_rewritten_even_when_replaced(app, tmp_path):
    path = tmp_path / "kdeglobals"
    path.write_text(DARK)
    watcher = plasma.KdeColorWatcher(path=path)
    hits = []
    watcher.changed.connect(lambda: hits.append(1))
    for _ in range(3):                                  # Plasma writes in several steps and replaces the file
        tmp = tmp_path / "kdeglobals.new"
        tmp.write_text(LIGHT)
        tmp.replace(path)
        pump(40)
    pump(plasma.KdeColorWatcher.DELAY_MS + 300)
    assert hits == [1]
    path.write_text(DARK)                               # still watching after the replace
    pump(plasma.KdeColorWatcher.DELAY_MS + 300)
    assert hits == [1, 1]


def test_main_window_follows_a_colour_switch_and_keeps_the_solid_setting(app, tmp_path, monkeypatch):
    import _dialog_factories as F
    ctx = F.make_context(str(tmp_path))
    win = ctx.editor
    kde = tmp_path / "kdeglobals"
    kde.write_text(DARK)
    monkeypatch.setattr(plasma, "kdeglobals_path", lambda: kde)
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "KDE")
    win.set_blur_opacity(100)                           # transparency off
    win._system_color_scheme_changed()
    assert win._base_palette.color(QPalette.Window).lightness() < 80
    assert QApplication.palette().color(QPalette.Window).lightness() < 80
    kde.write_text(LIGHT)
    win._system_color_scheme_changed()
    assert QApplication.palette().color(QPalette.Window).lightness() > 200      # followed the switch
    assert win.blur_opacity == 100 and not win._window_effects_active           # still solid
    assert win.palette().color(QPalette.Window).alpha() == 255
    F.close_and_drain(win) if hasattr(F, "close_and_drain") else None
