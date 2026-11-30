"""2.14.12: menus and combo popups follow the active style; nothing in the app style-sheets them."""
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
pytest.importorskip("PySide6")

from app import ui_style  # noqa: E402

FORBIDDEN = re.compile(r"\b(QListView|QAbstractItemView|QAbstractScrollArea|QMenu|QComboBox|QCompleter|QFrame)\b")


@pytest.mark.parametrize("native", [True, False])
@pytest.mark.parametrize("radius", [2, 4, 10])
def test_app_style_sheet_has_no_selector_that_reaches_popups(native, radius):
    for line in ui_style.stylesheet(radius, native).splitlines():
        selectors = line.split("{")[0]
        assert not FORBIDDEN.search(selectors.replace("QFrame#floatingTools", "")), line


def test_no_combo_popup_or_menu_has_its_own_style_sheet(tmp_path):
    from PySide6.QtWidgets import QApplication, QComboBox, QMenu
    import _dialog_factories as F
    QApplication.instance() or QApplication([])
    ctx = F.make_context(str(tmp_path))
    win = ctx.editor
    try:
        bad = []
        for combo in win.findChildren(QComboBox):
            view = combo.view()
            for widget in (view, view.window()):
                if widget.styleSheet():
                    bad.append((combo.objectName() or "combo", widget.styleSheet()))
        for menu in win.findChildren(QMenu):
            if menu.styleSheet():
                bad.append((menu.title(), menu.styleSheet()))
        assert not bad, bad
    finally:
        F.close_and_drain(win)
