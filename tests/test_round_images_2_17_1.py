"""2.17.1: optional rounded corners for the strip thumbnails, Browse tiles and the main image."""
import sys
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPixmap  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.ui.rounded import RoundedImageLabel, image_radius  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def props(app):
    old = (app.property("ds_corner_radius"), app.property("ds_round_images"))
    yield app
    app.setProperty("ds_corner_radius", old[0])
    app.setProperty("ds_round_images", old[1])


def test_radius_follows_theme_and_the_option(props):
    props.setProperty("ds_corner_radius", 4)
    props.setProperty("ds_round_images", True)
    assert image_radius() == 4 and image_radius(2) == 6
    props.setProperty("ds_round_images", False)
    assert image_radius(2) == 0.0                         # option off: square
    props.setProperty("ds_round_images", True)
    props.setProperty("ds_corner_radius", 0)
    assert image_radius(2) == 0.0                         # theme without rounding: square


def _corner_alpha(label):
    image = label.grab().toImage()
    return image.pixelColor(0, 0), image


def test_main_image_label_rounds_its_corners_only_when_on(props):
    props.setProperty("ds_corner_radius", 10)
    label = RoundedImageLabel()
    label.setAlignment(Qt.AlignCenter)
    label.resize(60, 60)
    pix = QPixmap(60, 60)
    pix.fill(QColor("#ff0000"))
    label.setPixmap(pix)
    label.setStyleSheet("background: #0000ff;")
    props.setProperty("ds_round_images", True)
    on = label.grab().toImage()
    props.setProperty("ds_round_images", False)
    off = label.grab().toImage()
    assert on.pixelColor(0, 0) != QColor("#ff0000")        # corner is background, the picture was clipped
    assert on.pixelColor(30, 30) == QColor("#ff0000")      # middle still the picture
    assert off.pixelColor(0, 0) == QColor("#ff0000")       # off: square as before


def test_strip_and_browse_draw_with_rounding_without_errors(props, tmp_path):
    import _dialog_factories as F
    props.setProperty("ds_corner_radius", 6)
    props.setProperty("ds_round_images", True)
    ctx = F.make_context(str(tmp_path))
    try:
        win = ctx.editor
        win.show()
        win.thumbnails.viewport().grab()
        win.image_label.grab()
        assert isinstance(win.image_label, RoundedImageLabel)
        from test_animation_manager_2_17_0 import _gallery, _icon
        view, model = _gallery()
        model.icons[0] = _icon()
        view.grab()
        props.setProperty("ds_round_images", False)
        view.grab()
    finally:
        F.close_and_drain(ctx.editor)


def test_setting_is_saved_applied_reset_and_in_settings(props, tmp_path):
    import _dialog_factories as F
    from app import settings_registry as reg
    from app.dialogs.settings_dialog import SettingsDialog
    ctx = F.make_context(str(tmp_path))
    try:
        win = ctx.editor
        win.set_round_images(False)
        assert win.settings.value("ui/round_images", True, type=bool) is False
        assert QApplication.instance().property("ds_round_images") is False
        dialog = SettingsDialog(win)
        try:
            assert win.settings_round_images.text() == "Round pictures too" and not win.settings_round_images.isChecked()
            win.reset_appearance_to_defaults()
            assert win.round_images and win.settings_round_images.isChecked()
        finally:
            dialog.close()
            dialog.deleteLater()
        assert reg.PAGE_DEFAULTS[reg.PAGE_APPEARANCE]["ui/round_images"] is True
    finally:
        F.close_and_drain(ctx.editor)
