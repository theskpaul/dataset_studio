"""2.14.14: toggle switches in Settings, and the opt-in Union style."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtGui import QPalette  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QCheckBox  # noqa: E402

from app import plasma, settings_registry as reg  # noqa: E402
from app.ui.switch import ToggleSwitch  # noqa: E402
import _dialog_factories as F  # noqa: E402


def _app():
    return QApplication.instance() or QApplication([])


def test_switch_is_a_check_box_that_toggles_by_click_and_space():
    _app()
    switch = ToggleSwitch("Label")
    seen = []
    switch.toggled.connect(seen.append)
    switch.show()
    QTest.mouseClick(switch, Qt.LeftButton, Qt.NoModifier, QPoint(switch.width() - 5, switch.height() // 2))   # on the text, not the pill
    assert switch.isChecked() and seen == [True]
    switch.setFocus()
    QTest.keyClick(switch, Qt.Key_Space)
    assert not switch.isChecked() and seen == [True, False]
    assert isinstance(switch, QCheckBox) and switch.text() == "Label"
    switch.close()


def test_switch_paints_both_states_and_disabled_without_error():
    _app()
    for checked in (True, False):
        for enabled in (True, False):
            switch = ToggleSwitch("Dark")
            switch.setChecked(checked)
            switch.setEnabled(enabled)
            image = switch.grab().toImage()
            assert image.width() >= 38 and not image.isNull()
    on, off = ToggleSwitch(), ToggleSwitch()
    on.setChecked(True)
    assert on.grab().toImage() != off.grab().toImage()                          # the two states look different


def test_every_check_box_in_settings_is_now_a_switch(tmp_path):
    _app()
    from app.dialogs.settings_dialog import PAGES, SettingsDialog
    ctx = F.make_context(str(tmp_path))
    dialog = SettingsDialog(ctx.editor)
    try:
        for row in range(len(PAGES)):
            dialog.show_page(row)
        boxes = dialog.findChildren(QCheckBox)
        assert boxes and all(type(box) is ToggleSwitch for box in boxes), [type(b).__name__ for b in boxes if type(b) is not ToggleSwitch]
    finally:
        dialog.close()
        F.close_and_drain(ctx.editor)


def test_union_switch_exists_and_is_off_by_default():
    assert reg.PAGE_DEFAULTS[reg.PAGE_EXPERIMENTS]["experiments/union_style"] is False
    assert "experiments/union_style" in {key for key, *_ in reg.EXPERIMENTS}


def test_union_is_used_only_when_asked_and_installed(monkeypatch):
    app = _app()
    monkeypatch.setattr(plasma, "is_kde_session", lambda: True)
    real_keys = plasma.QStyleFactory.keys
    monkeypatch.setattr(plasma.QStyleFactory, "keys", staticmethod(lambda: list(real_keys())))   # no "union" plugin here
    before = app.style().objectName()
    assert plasma.prefer_plasma_style(app, union=True).lower() in (before.lower(), "breeze")      # falls back, no crash
    monkeypatch.setattr(plasma.QStyleFactory, "keys", staticmethod(lambda: list(real_keys()) + ["union"]))
    created = []
    monkeypatch.setattr(plasma.QStyleFactory, "create", staticmethod(lambda name: created.append(name) or None))
    plasma.prefer_plasma_style(app, union=True)
    assert created == ["union"]
    created.clear()
    plasma.prefer_plasma_style(app, union=False)
    assert "union" not in created
