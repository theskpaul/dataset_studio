"""Functional regression tests for delete/rename Undo correctness.

Unlike the rest of this test suite, these tests instantiate the real
QApplication and ImageTextEditor and perform real filesystem operations,
rather than checking for the presence of expected source-code strings.
That distinction matters: three real bugs were found in this exact code
path (delete-then-undo losing the caption file, rename-then-undo orphaning
the caption file, and undo silently overwriting a file that has since
appeared at the original path) that the string-matching tests in
test_2_8_feature_regression.py could not have caught, since the buggy
lines were textually present and matched those assertions - only actually
running the code and inspecting the resulting files revealed the bugs.
"""
import sys
import tempfile
from pathlib import Path

import pytest

QApplication = pytest.importorskip("PySide6.QtWidgets").QApplication
from PySide6.QtWidgets import QMessageBox, QInputDialog
from PySide6.QtGui import QImage
from PySide6.QtCore import QEventLoop, QTimer

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))

from app.main_window import ImageTextEditor  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _pump(ms=800):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def _make_pair(directory, name, caption):
    img = QImage(16, 16, QImage.Format_RGB32)
    img.fill(0xFFFFFF)
    img.save(str(directory / f"{name}.png"))
    if caption is not None:
        (directory / f"{name}.txt").write_text(caption)


def test_delete_then_undo_restores_caption(app, monkeypatch):
    tmp = Path(tempfile.mkdtemp())
    _make_pair(tmp, "img1", "the original caption")

    win = ImageTextEditor()
    win.auto_content_rating = False
    win.load_directory(tmp)
    _pump()

    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.Yes))
    win.delete_image(0)
    _pump()

    assert not (tmp / "img1.png").exists()
    assert not (tmp / "img1.txt").exists()

    op = win._operation_history.pop()
    op.undo()

    assert (tmp / "img1.png").exists()
    assert (tmp / "img1.txt").is_file(), "caption must be restored alongside the image, not lost"
    assert (tmp / "img1.txt").read_text() == "the original caption"


def test_rename_then_undo_restores_caption_at_original_name(app, monkeypatch):
    tmp = Path(tempfile.mkdtemp())
    _make_pair(tmp, "before", "a caption that must follow the image")

    win = ImageTextEditor()
    win.auto_content_rating = False
    win.load_directory(tmp)
    _pump()

    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("after.png", True)))
    win.rename_image(0)
    _pump()

    assert (tmp / "after.png").exists()
    assert (tmp / "after.txt").exists()

    op = win._operation_history.pop()
    op.undo()

    assert (tmp / "before.png").exists()
    assert (tmp / "before.txt").is_file(), "caption must move back with the image, not be orphaned at the new name"
    assert not (tmp / "after.png").exists()
    assert not (tmp / "after.txt").exists(), "the caption must not be left behind under the renamed name"


def test_undo_delete_never_overwrites_a_file_created_since_the_delete(app, monkeypatch):
    tmp = Path(tempfile.mkdtemp())
    _make_pair(tmp, "img1", "original caption")

    win = ImageTextEditor()
    win.auto_content_rating = False
    win.load_directory(tmp)
    _pump()

    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.Yes))
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a, **k: None))
    win.delete_image(0)
    _pump()
    op = win._operation_history.pop()

    # Something new now occupies the original path.
    (tmp / "img1.png").write_bytes(b"UNRELATED NEW CONTENT")
    (tmp / "img1.txt").write_text("an unrelated new caption")

    op.undo()

    assert (tmp / "img1.png").read_bytes() == b"UNRELATED NEW CONTENT", (
        "a file that now occupies the original path must never be silently overwritten by Undo"
    )
    assert (tmp / "img1.txt").read_text() == "an unrelated new caption"

    restored = list(tmp.glob("img1_restored_*.png"))
    assert len(restored) == 1, "the restored (older) file must still be recovered, just under a safe alternate name"
