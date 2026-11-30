"""2.13.26: aspect-locked scale dialog, Browse 'Scale Selected', and the ONNX upscaler path."""
import sys
from pathlib import Path

import pytest

QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QTimer  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from app.scale_utils import linked_dimension, matches_source_ratio, target_size  # noqa: E402

# (width, height) of the fixture images: landscape, portrait, square.
SIZES = {"land": (40, 20), "port": (20, 40), "sq": (30, 30)}


def _pump(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


# ---- pure geometry ---------------------------------------------------------------------
@pytest.mark.parametrize("sw,sh", [(1000, 500), (500, 1000), (768, 768), (1023, 677), (333, 1000)])
def test_linked_box_round_trips_through_target_size(sw, sh):
    """What the linked spin boxes show is exactly what is produced (no 1 px shave)."""
    for width in range(1, 3000, 7):
        height = linked_dimension(sw, sh, "width", width)
        assert target_size(sw, sh, width, height, True) == (width, height)
    for height in range(1, 3000, 7):
        width = linked_dimension(sw, sh, "height", height)
        assert target_size(sw, sh, width, height, True) == (width, height)


def test_preserve_keeps_every_images_own_shape():
    box = (512, 256)
    assert target_size(1000, 500, *box, True) == (512, 256)       # same ratio as the box
    assert target_size(800, 800, *box, True) == (256, 256)        # square stays square
    assert target_size(500, 1000, *box, True) == (128, 256)       # portrait stays portrait
    assert target_size(800, 800, 768, 768, False) == (768, 768)   # unchecked: forced size


def test_half_up_rounding_and_ratio_match():
    assert linked_dimension(2, 1, "width", 513) == 257
    assert matches_source_ratio(2, 1, 513, 257)
    assert not matches_source_ratio(2, 1, 600, 100)


# ---- dialog ----------------------------------------------------------------------------
def test_dialog_links_width_and_height_both_ways():
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from app.dialogs import ScaleImagesDialog
    dialog = ScaleImagesDialog(None, count=1, sample_size=(1000, 500))
    assert dialog.keep_ratio.isChecked()
    dialog.width_spin.setValue(513)
    assert dialog.height_spin.value() == 257
    dialog.height_spin.setValue(100)
    assert dialog.width_spin.value() == 200
    assert dialog.target_size(1000, 500) == (200, 100)
    dialog.keep_ratio.setChecked(False)
    dialog.width_spin.setValue(300)
    assert dialog.height_spin.value() == 100                       # no longer linked
    assert dialog.target_size(800, 800) == (300, 100)
    square = ScaleImagesDialog(None, count=1, sample_size=(640, 640))
    square.width_spin.setValue(1024)
    assert square.height_spin.value() == 1024


# ---- editor integration ----------------------------------------------------------------
@pytest.fixture()
def win(tmp_path):
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from app import memory
    from app.main_window import ImageTextEditor
    data = tmp_path / "ds"
    data.mkdir()
    for name, (w, h) in SIZES.items():
        image = QImage(w, h, QImage.Format_RGB32)
        image.fill(QColor(200, 30, 30))
        image.save(str(data / f"{name}.png"))
        (data / f"{name}.txt").write_text(f"cap {name}")
    editor = ImageTextEditor()
    editor.auto_content_rating = False
    editor.restore_last_session = False      # an earlier test's folder (same file names) must not be reopened
    editor.resize(1200, 800)
    editor.show()
    editor.load_directory(str(data))
    for _ in range(100):
        _pump()
        if len(editor.pairs) == 3 and editor._directory_snapshot and editor.pairs[0].image_path.parent == data:
            break
    assert editor.pairs[0].image_path.parent == data
    editor._test_data = data
    yield editor
    editor._cancel_directory_scan(wait=True)
    editor.close()
    editor.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    if memory._timer is not None:
        memory._timer.stop()


def _drive_dialog(monkeypatch, width, height, ratio=True, model=""):
    from app.dialogs import ScaleImagesDialog
    from PySide6.QtWidgets import QDialog, QMessageBox

    def fake_exec(self):
        self.keep_ratio.setChecked(ratio)
        self.width_spin.setValue(width)
        if not ratio:
            self.height_spin.setValue(height)
        if model:
            self._model_path = model
            self.method_combo.setCurrentIndex(1)
        return QDialog.Accepted

    monkeypatch.setattr(ScaleImagesDialog, "exec", fake_exec)
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.Yes))
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a, **k: QMessageBox.Ok))
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda *a, **k: QMessageBox.Ok))


def _sizes(data):
    from PIL import Image
    out = {}
    for name in SIZES:
        with Image.open(data / f"{name}.png") as im:
            out[name] = im.size
    return out


def test_batch_scale_keeps_square_square_and_rectangle_rectangle(win, monkeypatch):
    _drive_dialog(monkeypatch, 80, 0)          # sample is the first image: 40x20 landscape -> 80x40 box
    order = [p.image_path.stem for p in win.pairs]
    assert order[0] == "land"
    win.scale_images()
    sizes = _sizes(win._test_data)
    assert sizes["land"] == (80, 40)
    assert sizes["port"] == (20, 40)           # already fits the 80x40 box at its own ratio: scaled to 20x40
    assert sizes["sq"] == (40, 40)             # square stays square, fitted inside the box
    assert (win._test_data / ".originals").is_dir()


def test_single_image_scale_up_preserves_ratio(win, monkeypatch):
    _drive_dialog(monkeypatch, 100, 0)
    win.select_pair([p.image_path.stem for p in win.pairs].index("port"))
    win.scale_current_image()
    assert _sizes(win._test_data)["port"] == (100, 200)
    assert _sizes(win._test_data)["sq"] == SIZES["sq"]


def test_browse_scale_selected_opens_the_scale_window(win, monkeypatch):
    """Regression: the menu lambda swallowed Qt's ``checked`` bool as the index list."""
    from PySide6.QtWidgets import QMenu
    from app.ui.gallery.browse import BrowseDialog
    seen = []
    monkeypatch.setattr(type(win), "scale_images", lambda self, indices=None, single=False: seen.append(indices), raising=True)

    class AutoClickMenu(QMenu):
        def exec(self, *args):                      # triggers the entry instead of blocking
            for action in self.actions():
                if action.text().startswith("Scale Selected"):
                    action.trigger()

    monkeypatch.setattr("app.ui.gallery.browse.QMenu", AutoClickMenu)
    dialog = BrowseDialog(win, win.pairs, 0)
    dialog._show_context_menu([0, 2], dialog.mapToGlobal(dialog.rect().center()))
    assert seen == [[0, 2]]


def test_scale_images_ignores_a_bare_checked_flag(win, monkeypatch):
    _drive_dialog(monkeypatch, 40, 0)
    win.scale_images(False)                    # what a direct triggered(bool) connection would pass
    assert _sizes(win._test_data)["land"] == (40, 20)


# ---- AI model path -----------------------------------------------------------------------
def test_model_upscale_in_child_process_preserves_ratio(win, monkeypatch, tmp_path):
    pytest.importorskip("onnx")
    pytest.importorskip("onnxruntime")
    from _fake_onnx import make_nearest_model
    model = make_nearest_model(tmp_path / "x2.onnx", 2)
    _drive_dialog(monkeypatch, 80, 0, model=str(model))
    win.scale_images()
    sizes = _sizes(win._test_data)
    assert sizes["land"] == (80, 40)
    assert sizes["sq"] == (40, 40)
    assert sizes["port"] == (20, 40)
    assert not list(win._test_data.glob(".*.tmp"))
    # the model's own pixels, not a smoothed filter: nearest-neighbour doubling of a flat colour
    from PIL import Image
    with Image.open(win._test_data / "land.png") as im:
        assert im.convert("RGB").getpixel((5, 5)) == (200, 30, 30)


def test_bad_model_changes_nothing(win, monkeypatch, tmp_path):
    pytest.importorskip("onnxruntime")
    bad = tmp_path / "bad.onnx"
    bad.write_bytes(b"not a model")
    before = _sizes(win._test_data)
    _drive_dialog(monkeypatch, 80, 0, model=str(bad))
    win.scale_images()
    assert _sizes(win._test_data) == before        # model failed to load: no image was touched
    assert not list(win._test_data.glob(".*.tmp"))
