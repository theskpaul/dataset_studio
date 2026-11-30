"""2.14.2: View Large opens fitted to the window (tighter side decides) and zooms with mouse or keyboard."""
import sys
from pathlib import Path

import pytest

QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QKeyEvent, QWheelEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))

from app.dialogs.image_preview import (  # noqa: E402
    MAX_ZOOM, MIN_ZOOM, ImagePreviewDialog, clamp_zoom, fit_zoom,
)


@pytest.fixture(scope="module")
def qapp():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def _png(tmp_path, width, height, name="x.png"):
    image = QImage(width, height, QImage.Format_RGB32)
    image.fill(QColor(90, 120, 160))
    path = tmp_path / name
    image.save(str(path))
    return path


def _open(qapp, path, size=(1000, 700)):
    dialog = ImagePreviewDialog(path)
    dialog.resize(*size)
    dialog.show()
    for _ in range(5):
        qapp.processEvents()
    return dialog


def _wheel(view, delta, modifiers):
    pos = QPointF(view.viewport().rect().center())
    event = QWheelEvent(pos, view.viewport().mapToGlobal(pos), QPoint(0, 0), QPoint(0, delta),
                        Qt.NoButton, modifiers, Qt.NoScrollPhase, False)
    QtWidgets.QApplication.sendEvent(view.viewport(), event)


def test_fit_maths_uses_the_tighter_side():
    assert fit_zoom(1000, 700, 500, 1000) == pytest.approx(0.7)       # tall picture: height decides
    assert fit_zoom(1000, 700, 2000, 500) == pytest.approx(0.5)       # wide picture: width decides
    assert fit_zoom(1000, 700, 100, 100) == pytest.approx(7.0)        # small picture grows to fit
    assert fit_zoom(0, 700, 100, 100) == 1.0                          # nothing laid out yet
    assert clamp_zoom(0.0001) == MIN_ZOOM and clamp_zoom(1e6) == MAX_ZOOM


@pytest.mark.parametrize("size", [(512, 768), (2400, 600), (40, 40), (6000, 4000)])
def test_opens_fitted_with_the_tighter_side_touching_the_edge(qapp, tmp_path, size):
    dialog = _open(qapp, _png(tmp_path, *size))
    view = dialog.canvas
    vp = view.viewport().size()
    expected = fit_zoom(vp.width(), vp.height(), *size)
    assert view.is_fit and view.scale_factor == pytest.approx(expected, rel=1e-6)
    shown_w, shown_h = size[0] * view.scale_factor, size[1] * view.scale_factor
    assert shown_w <= vp.width() + 1 and shown_h <= vp.height() + 1
    assert abs(shown_w - vp.width()) < 1.5 or abs(shown_h - vp.height()) < 1.5 or view.scale_factor == MAX_ZOOM
    assert not view.horizontalScrollBar().isVisible() and not view.verticalScrollBar().isVisible()
    assert dialog.zoom_value_label.text() == f"{round(view.scale_factor * 100)}%"
    assert dialog.fit_button.isChecked()
    dialog.close()


def test_fit_is_kept_on_resize_and_a_chosen_zoom_is_not(qapp, tmp_path):
    dialog = _open(qapp, _png(tmp_path, 512, 768))
    view = dialog.canvas
    dialog.resize(700, 500)
    qapp.processEvents()
    vp = view.viewport().size()
    assert view.is_fit and view.scale_factor == pytest.approx(fit_zoom(vp.width(), vp.height(), 512, 768), rel=1e-6)
    view.zoom_to(2.0)
    dialog.resize(1100, 800)
    qapp.processEvents()
    assert not view.is_fit and view.scale_factor == pytest.approx(2.0)
    dialog.close()


def test_keyboard_only_zoom_fit_and_actual_size(qapp, tmp_path):
    dialog = _open(qapp, _png(tmp_path, 512, 768))
    view = dialog.canvas
    fit = view.scale_factor
    QTest.keyClick(dialog, Qt.Key_Plus, Qt.ShiftModifier)
    assert not view.is_fit and view.scale_factor == pytest.approx(fit * 1.25)
    QTest.keyClick(dialog, Qt.Key_Equal)
    assert view.scale_factor == pytest.approx(fit * 1.25 ** 2)
    QTest.keyClick(dialog, Qt.Key_Minus)
    QTest.keyClick(dialog, Qt.Key_Minus)
    assert view.scale_factor == pytest.approx(fit)
    QTest.keyClick(dialog, Qt.Key_Up, Qt.ControlModifier)
    assert view.scale_factor == pytest.approx(fit * 1.25)
    QTest.keyClick(dialog, Qt.Key_Down, Qt.ControlModifier)
    assert view.scale_factor == pytest.approx(fit)
    QTest.keyClick(dialog, Qt.Key_1)
    assert view.scale_factor == pytest.approx(1.0) and not view.is_fit
    QTest.keyClick(dialog, Qt.Key_0)
    assert view.is_fit and view.scale_factor == pytest.approx(fit)
    QTest.keyClick(dialog, Qt.Key_1)
    QTest.keyClick(dialog, Qt.Key_F)
    assert view.is_fit
    dialog.close()


def test_ctrl_wheel_zooms_and_plain_wheel_does_not(qapp, tmp_path):
    dialog = _open(qapp, _png(tmp_path, 512, 768))
    view = dialog.canvas
    fit = view.scale_factor
    _wheel(view, 120, Qt.NoModifier)
    assert view.is_fit and view.scale_factor == pytest.approx(fit)
    _wheel(view, 120, Qt.ControlModifier)
    assert view.scale_factor == pytest.approx(fit * 1.25)
    _wheel(view, -120, Qt.ControlModifier)
    _wheel(view, -120, Qt.ControlModifier)
    assert view.scale_factor == pytest.approx(fit / 1.25)
    dialog.close()


def test_zoom_is_clamped_buttons_follow_and_buttons_work(qapp, tmp_path):
    dialog = _open(qapp, _png(tmp_path, 512, 768))
    view = dialog.canvas
    for _ in range(60):
        view.zoom_by(1)
    assert view.scale_factor == MAX_ZOOM and not dialog.zoom_in_button.isEnabled()
    for _ in range(120):
        view.zoom_by(-1)
    assert view.scale_factor == MIN_ZOOM and not dialog.zoom_out_button.isEnabled()
    dialog.fit_button.click()
    assert view.is_fit and dialog.zoom_in_button.isEnabled() and dialog.zoom_out_button.isEnabled()
    dialog.zoom_in_button.click()
    assert not view.is_fit and not dialog.fit_button.isChecked()
    dialog.actual_button.click()
    assert view.scale_factor == pytest.approx(1.0) and dialog.zoom_value_label.text() == "100%"
    view.toggle_fit_and_actual()          # at 100 % a double-click goes back to fit
    assert view.is_fit
    view.toggle_fit_and_actual()          # and from fit to 100 %
    assert view.scale_factor == pytest.approx(1.0)
    dialog.close()


def test_a_missing_file_shows_a_message_and_disables_zoom(qapp, tmp_path):
    dialog = _open(qapp, tmp_path / "gone.png")
    assert not dialog.zoom_in_button.isEnabled() and not dialog.fit_button.isEnabled()
    QTest.keyClick(dialog, Qt.Key_Plus, Qt.ShiftModifier)        # must not raise
    texts = [item.toPlainText() for item in dialog.canvas.scene().items() if hasattr(item, "toPlainText")]
    assert any("Could not load image" in t for t in texts)
    dialog.close()


def test_escape_closes_and_keys_reach_the_picture_from_anywhere(qapp, tmp_path):
    dialog = _open(qapp, _png(tmp_path, 512, 768))
    QTest.keyClick(dialog.zoom_in_button, Qt.Key_Plus, Qt.ShiftModifier)   # focus on a button: still zooms
    assert not dialog.canvas.is_fit
    QTest.keyClick(dialog, Qt.Key_Escape)
    assert not dialog.isVisible()
