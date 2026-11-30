"""2.14.13: per-page Reset, the settings table, widget opacity, Experiments, Final flush."""
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication  # noqa: E402

from app import flush, settings_registry as reg, widget_opacity  # noqa: E402
import _dialog_factories as F  # noqa: E402


@pytest.fixture()
def win(tmp_path):
    QApplication.instance() or QApplication([])
    ctx = F.make_context(str(tmp_path))
    yield ctx.editor
    F.close_and_drain(ctx.editor)


# ---- the table ---------------------------------------------------------------------------------
def test_every_settings_key_in_the_code_is_in_the_table():
    used = set()
    for path in list((ROOT / "app").rglob("*.py")) + [ROOT / "main.py"]:
        used |= set(re.findall(r"settings\.(?:value|setValue)\(\s*\"([a-z_]+/[a-z_0-9]+)\"", path.read_text(encoding="utf-8")))
    missing = sorted(k for k in used if k not in reg.all_keys())
    assert not missing, missing


def test_defaults_are_the_same_as_the_defaults_in_the_code():
    src = (ROOT / "app" / "main_window" / "startup.py").read_text(encoding="utf-8")
    for key, default in {**reg.PAGE_DEFAULTS[reg.PAGE_GENERAL], **reg.PAGE_DEFAULTS[reg.PAGE_EDITOR]}.items():
        m = re.search(r'value\("%s",\s*([^,)]+)' % re.escape(key), src)
        if m and not m.group(1).strip().startswith(("[", "self")):
            assert m.group(1).strip().strip('"') == (str(default) if not isinstance(default, str) else default), key


# ---- per-page reset ----------------------------------------------------------------------------
def test_reset_touches_only_the_open_page(win):
    win.settings.setValue("caption/suggestion_limit", 20)
    win.settings.setValue("captions/mode", "csv")
    win.settings.setValue("diagnostics/log_level", "trace")
    win.reset_settings_page(reg.PAGE_EDITOR)
    assert win.settings.value("caption/suggestion_limit", type=int) == 8
    assert win.tag_suggestion_limit == 8
    assert win.settings.value("captions/mode") == "csv"                     # General page: untouched
    assert win.settings.value("diagnostics/log_level") == "trace"           # Advanced page: untouched


def test_reset_button_rebuilds_the_page_with_defaults(win):
    from app.dialogs.settings_dialog import SettingsDialog
    win.settings.setValue("startup/splash_delay_ms", 900)
    win._load_settings_values()
    dialog = SettingsDialog(win)
    try:
        dialog.show_page(reg.PAGE_GENERAL)
        assert win.settings_splash_delay.value() == 900
        assert dialog.reset_current_page(confirm=False)
        assert win.settings_splash_delay.value() == 0
        assert win.settings.value("startup/splash_delay_ms", type=int) == 0
        assert dialog.stack.currentIndex() == reg.PAGE_GENERAL
    finally:
        dialog.close()
        dialog.deleteLater()


def test_six_pages_and_experiments_are_real_settings(win):
    from app.dialogs.settings_dialog import PAGES, SettingsDialog
    assert [t for t, _ in PAGES][-1] == "Experiments" and len(PAGES) == 6
    dialog = SettingsDialog(win)
    try:
        assert set(win.settings_experiment_boxes) == {key for key, *_ in reg.EXPERIMENTS}
        assert all(len(what) > 40 for *_, what in reg.EXPERIMENTS)
    finally:
        dialog.close()
        dialog.deleteLater()
    box_key = "experiments/light_token_counter"
    win.settings.setValue(box_key, False)
    assert reg.experiment_enabled.__doc__
    win.settings.flush_pending()
    assert reg.experiment_enabled(box_key) is False
    win.reset_settings_page(reg.PAGE_EXPERIMENTS)
    win.settings.flush_pending()
    assert reg.experiment_enabled(box_key) is True


# ---- widget opacity ----------------------------------------------------------------------------
def test_widget_opacity_changes_only_background_roles():
    from PySide6.QtGui import QPalette
    pal = QPalette()
    before_text, before_window = pal.color(QPalette.Text).alpha(), pal.color(QPalette.Window).alpha()
    widget_opacity.apply(pal, 40)
    for role in widget_opacity.ROLES:
        assert pal.color(QPalette.Active, role).alpha() == round(255 * 0.4)
    assert pal.color(QPalette.Text).alpha() == before_text and pal.color(QPalette.Window).alpha() == before_window
    widget_opacity.apply(pal, 40)                                              # idempotent
    assert pal.color(QPalette.Base).alpha() == round(255 * 0.4)


def test_slider_sets_the_app_palette_and_reset_goes_back(win):
    from PySide6.QtGui import QPalette
    win.set_widget_opacity(30)
    win._widget_opacity_now()
    assert QApplication.palette().color(QPalette.Base).alpha() == round(255 * 0.3)
    assert QApplication.palette().color(QPalette.Window).alpha() == 255          # window role is not touched
    win.reset_settings_page(reg.PAGE_APPEARANCE)
    assert win.widget_opacity == 100 and QApplication.palette().color(QPalette.Base).alpha() == 255


# ---- final flush -------------------------------------------------------------------------------
def _fake_world(tmp_path):
    data, logs = tmp_path / "data", tmp_path / "data" / "logs"
    logs.mkdir(parents=True)
    (logs / "a.log").write_text("x")
    (data / "models").mkdir()
    (data / "models" / "w.onnx").write_text("keep")
    (data / "cache_x").mkdir()
    (data / "cache_x" / "f").write_text("y")
    sfile = tmp_path / "cfg" / "App.conf"
    sfile.parent.mkdir()
    sfile.write_text("[General]\n")
    ds = tmp_path / "ds"
    (ds / ".dataset_studio").mkdir(parents=True)
    (ds / ".dataset_studio" / "content_rating.json").write_text("{}")
    (ds / "a.png").write_text("img")
    (ds / "a.txt").write_text("cap")
    return data, logs, sfile, ds


class _S:
    def __init__(self, ds): self.ds = ds
    def allKeys(self): return ["history/directories", "shortcuts/x"]
    def value(self, key, default=None, type=None):
        return [self.ds] if key == "history/directories" else (self.ds if key == "session/directory" else default)


def test_flush_dry_run_changes_nothing_and_lists_everything(tmp_path):
    data, logs, sfile, ds = _fake_world(tmp_path)
    entries = flush.plan(_S(str(ds)), str(sfile), data, logs)
    assert [e.key for e in entries] == ["settings", "logs", "app_data", "dataset_meta"]
    assert entries[3].default_on is False and entries[0].default_on
    out = flush.execute(entries, {"settings", "logs", "app_data", "dataset_meta"}, str(sfile), data, logs, dry_run=True)
    assert {o for _, o in out} == {"would remove"} and len(out) == 4
    assert sfile.exists() and (logs / "a.log").exists() and (ds / ".dataset_studio").exists()


def test_flush_removes_only_the_selected_traces_and_never_the_dataset_or_models(tmp_path):
    data, logs, sfile, ds = _fake_world(tmp_path)
    entries = flush.plan(_S(str(ds)), str(sfile), data, logs)
    flush.execute(entries, {"settings", "logs", "app_data"}, str(sfile), data, logs)
    assert not sfile.exists() and not (logs / "a.log").exists() and not (data / "cache_x").exists()
    assert (data / "models" / "w.onnx").exists()                       # models kept
    assert (ds / ".dataset_studio").exists()                           # off by default: dataset folders kept
    flush.execute(entries, {"dataset_meta"}, str(sfile), data, logs)
    assert not (ds / ".dataset_studio").exists()
    assert (ds / "a.png").read_text() == "img" and (ds / "a.txt").read_text() == "cap"


def test_flush_refuses_paths_outside_the_allowed_list(tmp_path):
    data, logs, sfile, ds = _fake_world(tmp_path)
    evil = flush.Entry("logs", "x", [ds / "a.png", data / "models"])
    out = flush.execute([evil], {"logs"}, str(sfile), data, logs)
    assert all(o.startswith("skipped") for _, o in out) and (ds / "a.png").exists() and (data / "models").exists()


def test_flush_flow_needs_all_three_confirmations_and_writes_nothing_back(win):
    calls = []
    from app.dialogs import flush_dialog as fd
    assert fd.run_flush_flow(win, summary=lambda *_: None, word=lambda *_: calls.append("w") or True, final=lambda *_: True) is False
    assert fd.run_flush_flow(win, summary=lambda *_: {"settings"}, word=lambda *_: False, final=lambda *_: True) is False
    assert fd.run_flush_flow(win, summary=lambda *_: {"settings"}, word=lambda *_: True, final=lambda *_: False) is False
    assert not hasattr(win, "_pending_flush")
    win.settings.setValue("x/y", 1)
    assert fd.run_flush_flow(win, summary=lambda *_: {"settings"}, word=lambda *_: True, final=lambda *_: True) is True
    assert win._pending_flush["selected"] == {"settings"}
    win.settings.setValue("x/z", 2)
    assert win.settings.flush_pending() == 0                           # discarded: nothing written after the flush


def test_confirm_word_is_exact():
    from app.dialogs import flush_dialog as fd
    assert fd.CONFIRM_WORD == "FLUSH"
