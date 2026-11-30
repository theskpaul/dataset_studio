"""2.14.17: style name kept after the first style sheet, spin box text position, stale sidebar palette, off switches,
disabled buttons, drop-down hover, and the model download / loading phases of the content rating."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
pytest.importorskip("PySide6")

from PySide6.QtCore import QEventLoop, QRect, QTimer  # noqa: E402
from PySide6.QtGui import QColor, QPainter, QPalette, QPixmap  # noqa: E402
from PySide6.QtWidgets import QApplication, QComboBox, QSpinBox, QStyle, QStyleOptionViewItem  # noqa: E402

from app import color_scheme, content_rating_process, notifications, ui_style  # noqa: E402
from app.ui import popup_items, switch  # noqa: E402
from app.workers import wd14  # noqa: E402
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


def _palette(window, text, button=None):
    palette = QPalette()
    for role, color in ((QPalette.Window, window), (QPalette.WindowText, text), (QPalette.Button, button or window),
                        (QPalette.ButtonText, text), (QPalette.Base, window), (QPalette.Text, text)):
        palette.setColor(role, QColor(color))
    return palette


# ---- the style name survives the first style sheet --------------------------------------------------
def test_style_name_is_remembered_once_a_style_sheet_is_set(win):
    win._apply_ui_style()
    app = QApplication.instance()
    assert app.styleSheet() and (app.style().objectName() or "") == ""        # Qt's wrapper has no name
    assert win._real_style_name() not in ("", None)                          # ... but we still know the real one
    win._ui_style_name_cache = "breeze"
    win._apply_ui_style()
    assert "QPushButton, QToolButton {" not in app.styleSheet()              # Breeze keeps the short rule set
    win._reapply_appearance()                                                # a colour change used to flip to the long set
    assert win._real_style_name() != ""


def test_every_style_change_goes_through_the_remembering_helper():
    text = (ROOT / "app/windows/mixins/appearance/theme.py").read_text(encoding="utf-8")
    assert text.count("app.setStyle(") == 0 and "QApplication.setStyle(style)" in text


def test_menu_gap_style_uses_the_remembered_name(win):
    from app import menu_style
    assert "base_name" in menu_style.apply.__code__.co_varnames


# ---- spin boxes ---------------------------------------------------------------------------------------
def test_spin_box_text_is_centred_on_every_page(win):
    win.open_settings("General")
    dlg = win._settings_dialog
    dlg.resize(780, 560)
    for scheme in ("midnight", "paper"):
        win.set_color_scheme(scheme)
        for row in range(dlg.category_list.count()):
            dlg.category_list.setCurrentRow(row)
            _pump(30)
            for box in dlg.findChildren(QSpinBox):
                edit = box.lineEdit()
                assert edit.minimumHeight() < 30, "the inner line edit must not be forced to the control height"
                assert abs(box.rect().center().y() - edit.geometry().center().y()) <= 1


def test_app_rule_has_no_frame_for_the_part_inside_a_spin_box():
    sheet = ui_style.stylesheet(4, native_rounded=False)
    assert "QAbstractSpinBox QLineEdit { border: none; padding: 0px; background: transparent; }" in sheet


# ---- sidebar keeps the application's colours -----------------------------------------------------------
def test_sidebar_ignores_a_stale_widget_palette(win):
    win.open_settings("General")
    dlg = win._settings_dialog
    dlg.resize(780, 560)
    win.set_color_scheme("paper")
    _pump(80)
    lst = dlg.category_list
    stale = QPalette(lst.palette())
    for role in (QPalette.Base, QPalette.Window, QPalette.WindowText, QPalette.Highlight):
        stale.setColor(role, QColor("#000000"))
    lst.setPalette(stale)                           # what a style sheet's palette copy looked like after a colour change
    _pump(60)
    image = lst.grab().toImage()
    base = QApplication.instance().palette().color(QPalette.Base)
    assert image.pixelColor(lst.width() // 2, lst.height() - 12).name() == base.name()


# ---- switches ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("window,text", [("#202327", "#e8eaed"), ("#eff0f1", "#232629"), ("#141821", "#cfd6e4"), ("#ffffff", "#000000")])
def test_off_switch_stands_out_from_the_background(window, text):
    outline, fill, knob = switch.off_colors(_palette(window, text))
    background = QColor(window)
    assert color_scheme.contrast_ratio(outline, background) >= 3.0
    assert color_scheme.contrast_ratio(knob, background) >= 3.0
    assert fill.name() != background.name()


def test_off_switch_is_drawn_with_an_outline(win):
    win.set_color_scheme("midnight")
    sw = switch.ToggleSwitch("Off switch")
    sw.resize(260, 30)
    sw.setChecked(False)
    image = sw.grab().toImage()
    window = QApplication.instance().palette().color(QPalette.Window)
    distinct = {image.pixelColor(x, 15).name() for x in range(2, 40)}
    assert len(distinct) >= 3 and any(color_scheme.contrast_ratio(QColor(name), window) >= 2.5 for name in distinct)


# ---- disabled buttons ------------------------------------------------------------------------------------
@pytest.mark.parametrize("window,text", [("#202327", "#e8eaed"), ("#eff0f1", "#232629"), ("#101010", "#ffffff")])
def test_disabled_button_text_is_readable_on_dark_and_light(window, text):
    colour = ui_style.disabled_text_color(_palette(window, text))
    assert color_scheme.contrast_ratio(QColor(colour), QColor(window)) >= 3.0
    assert colour.lower() != text.lower()                                     # still looks greyed out
    sheet = ui_style.stylesheet(4, native_rounded=False, disabled_color=colour)
    assert f"color: {colour};" in sheet and "color: palette(mid)" not in sheet


# ---- drop-down hover -----------------------------------------------------------------------------------------
def _render(delegate, view, state):
    pix = QPixmap(160, 28)
    pix.fill(QColor("#202327"))
    painter = QPainter(pix)
    option = QStyleOptionViewItem()
    option.rect = QRect(0, 0, 160, 28)
    option.state = state | QStyle.State_Enabled
    option.font = QApplication.font()
    option.palette = QApplication.palette()
    delegate.paint(painter, option, view.model().index(1, 0))
    painter.end()
    return pix.toImage()


def test_combo_popup_highlights_the_hovered_item():
    QApplication.instance() or QApplication([])
    combo = QComboBox()
    combo.addItems(["One", "Two", "Three"])
    view = combo.view()
    assert popup_items.apply(view) and view.itemDelegate().__class__.__name__ == "PopupItemDelegate"
    assert popup_items.apply(view) is False                                   # only once
    delegate = view.itemDelegate()
    plain = _render(delegate, view, QStyle.State_None)
    hover = _render(delegate, view, QStyle.State_MouseOver)
    selected = _render(delegate, view, QStyle.State_Selected)
    assert plain != hover and plain != selected and hover != selected
    accent = QApplication.palette().color(QPalette.Highlight)
    assert hover.pixelColor(80, 14).name() != plain.pixelColor(80, 14).name()
    assert abs(hover.pixelColor(80, 14).hue() - accent.hue()) < 40 or accent.saturation() < 30


def test_every_combo_popup_gets_the_delegate_when_shown(win):
    combo = win.findChild(QComboBox, "filterCombo")
    combo.showPopup()
    _pump(80)
    assert combo.view().itemDelegate().__class__.__name__ == "PopupItemDelegate"
    combo.hidePopup()


def test_application_filter_calls_the_popup_helper():
    text = (ROOT / "app/windows/mixins/settings.py").read_text(encoding="utf-8")
    assert "popup_items.apply(obj" in text


# ---- content rating phases ---------------------------------------------------------------------------------------
def test_download_progress_adds_up_the_byte_bars():
    seen = []
    progress = wd14.DownloadProgress(lambda text, fraction: seen.append((text, fraction)))
    progress.update(1, 0, 2, "it")                                            # the "fetching 2 files" bar: no byte total yet
    assert seen[-1] == ("Downloading model…", -1.0)
    progress.update(2, 512 * 1024 ** 2, 1024 ** 3, "B")
    progress.update(3, 0, 1024 ** 3, "B")
    text, fraction = seen[-1]
    assert abs(fraction - 0.25) < 1e-6 and text.startswith("Downloading model 25%") and "of 2.00 GB" in text


def test_ensure_model_skips_the_download_when_the_files_are_complete(tmp_path, monkeypatch):
    from app import core
    monkeypatch.setattr(core, "MODEL_ROOT", tmp_path)
    folder = tmp_path / "org--tagger"
    folder.mkdir()
    (folder / "model.onnx").write_bytes(b"onnx")
    (folder / "selected_tags.csv").write_text("name,category\n")
    wd14._write_wd14_marker(folder / ".complete", "org/tagger", folder / "model.onnx", folder / "selected_tags.csv")
    calls = []
    assert wd14.ensure_wd14_model("org/tagger", lambda *a: calls.append(a)) is False and calls == []


def test_child_process_reports_phases_before_the_first_image(monkeypatch):
    sent = []

    class Pipe:
        def send(self, message):
            sent.append(message)

        def close(self):
            sent.append("closed")

    def fake_ensure(model_id, report):
        report("Downloading model 10% (1 MB of 10 MB)", 0.1)
        return True

    class FakeWorker:
        def __init__(self, *args):
            pass

        def generate_content_rating(self):
            return "safe", 0.9

    monkeypatch.setattr(wd14, "ensure_wd14_model", fake_ensure)
    import app.workers as workers
    monkeypatch.setattr(workers, "AIWorker", FakeWorker)
    content_rating_process.run_content_rating_process(Pipe(), ["a.png"], "org/tagger", 0.35, 0.85)
    kinds = [m[0] for m in sent if isinstance(m, tuple)]
    assert kinds[:4] == ["status", "status", "status", "result"] and kinds[-1] == "finished"
    texts = [m[2] for m in sent if isinstance(m, tuple) and m[0] == "status"]
    assert texts[0].startswith("Checking") and texts[1].startswith("Downloading model") and texts[2].startswith("Loading")


def test_task_phase_shows_its_own_progress_then_goes_back_to_counts(win):
    center = notifications.NotificationCenter()
    task = center.start_task("Content rating", total=4)
    center.update_task(task, 4, 4, "a.png — Hashing")
    assert task.fraction == 1.0 and "4/4" in task.summary()
    center.set_task_phase(task, "Downloading model 25%", 0.25)
    assert task.fraction == 0.25 and "4/4" not in task.summary() and "Downloading model 25%" in task.summary()
    center.set_task_phase(task, "Loading the rating model…", -1.0)
    assert task.fraction is None and center.headline_progress() == -1           # busy bar
    center.update_task(task, 1, 4, "a.png — safe (90.0%)")
    assert task.fraction == 0.25 and "1/4" in task.summary()


def test_rating_worker_forwards_status_messages():
    text = (ROOT / "app/content_rating.py").read_text(encoding="utf-8")
    assert 'kind == "status"' in text and "self.phase.emit" in text
    mixin = (ROOT / "app/windows/mixins/marks/content_rating.py").read_text(encoding="utf-8")
    assert "phase.connect(self._content_rating_phase)" in mixin and "set_task_phase" in mixin
