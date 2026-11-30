"""2.14.2: windows that already exist (Settings!) follow a colour scheme / theme / light-dark change."""
import sys
from pathlib import Path

import pytest

QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import QCoreApplication, QEvent  # noqa: E402
from PySide6.QtGui import QPalette  # noqa: E402

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))


@pytest.fixture()
def win():
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from app import memory
    from app.main_window import ImageTextEditor
    editor = ImageTextEditor()
    editor.auto_content_rating = False
    editor.show()
    yield editor
    dialog = getattr(editor, "_settings_dialog", None)
    if dialog is not None:
        dialog.close()
    editor.close()
    editor.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    if memory._timer is not None:
        memory._timer.stop()


def _colors(widget):
    palette = widget.palette()
    return palette.color(QPalette.Window).name(), palette.color(QPalette.Base).name()


def _settings_widgets(win):
    dialog = win._settings_dialog
    group = dialog.findChildren(QtWidgets.QGroupBox)[0]
    return [dialog, dialog.category_list, group, dialog.stack.widget(0).widget()]


@pytest.mark.parametrize("radius", [0, 4])
def test_open_settings_window_follows_every_colour_change(win, radius):
    win.set_corner_radius(radius)
    win.open_settings()
    app = QtWidgets.QApplication.instance()
    for scheme in ("midnight", "paper", "forest", "system", "sand", "system"):
        win.set_color_scheme(scheme)
        app.processEvents()
        want = _colors(app)
        for widget in _settings_widgets(win):
            # A style-sheet list paints its own background from palette(base), so compare that role.
            got = _colors(widget)[1] if isinstance(widget, QtWidgets.QListWidget) else _colors(widget)
            assert got == (want[1] if isinstance(widget, QtWidgets.QListWidget) else want), \
                f"{widget.__class__.__name__} is stale after {scheme} (radius {radius})"


def test_a_system_light_dark_switch_refreshes_the_base_palette_and_windows(win):
    win.set_color_scheme("system")
    win.open_settings()
    dark = QPalette(win._base_palette)
    dark.setColor(QPalette.Window, "#202326")
    dark.setColor(QPalette.Base, "#141618")
    win._system_palette = lambda: dark
    win._system_color_scheme_changed()
    QtWidgets.QApplication.instance().processEvents()
    assert win._base_palette.color(QPalette.Window).name() == "#202326"
    for widget in _settings_widgets(win):
        if not isinstance(widget, QtWidgets.QListWidget):
            assert _colors(widget) == ("#202326", "#141618")
        else:
            assert _colors(widget)[1] == "#141618"
