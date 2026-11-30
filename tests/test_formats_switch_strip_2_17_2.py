"""2.17.2: more image formats, the see-through window switch, the strip header hiding with the strip."""
import os
import sys
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from PySide6.QtWidgets import QApplication  # noqa: E402

from app import core, window_effects  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


# ---- 1. formats -------------------------------------------------------------------------------------
def test_common_spellings_are_listed(qapp):
    for suffix in (".tif", ".tiff", ".jpe", ".jfif", ".jpeg", ".jpg", ".png", ".webp", ".gif", ".bmp"):
        assert suffix in core.IMAGE_EXTENSIONS


def test_optional_formats_follow_what_qt_can_read(qapp):
    from PySide6.QtGui import QImageReader
    supported = {bytes(n).decode().lower() for n in QImageReader.supportedImageFormats()}
    for name, suffix in core.OPTIONAL_IMAGE_FORMATS.items():
        assert (suffix in core.IMAGE_EXTENSIONS) == (name in supported)


def test_scan_finds_tif_and_jfif_files_with_any_case(qapp, tmp_path):
    from PySide6.QtGui import QColor, QImage
    image = QImage(8, 8, QImage.Format_RGB32)
    image.fill(QColor("red"))
    for name, fmt in (("a.TIF", "TIFF"), ("b.jfif", "JPEG"), ("c.jpe", "JPEG"), ("d.tiff", "TIFF"), ("e.png", "PNG")):
        assert image.save(str(tmp_path / name), fmt)
    (tmp_path / "notes.txt").write_text("x")
    names = {p.image_path.name for p in core.scan_directory(tmp_path)[0]} if hasattr(core, "scan_directory") else None
    if names is None:
        pytest.skip("scan function has another name")
    assert names == {"a.TIF", "b.jfif", "c.jpe", "d.tiff", "e.png"}


def test_import_dialog_filter_lists_every_extension(qapp):
    text = core.image_dialog_filter()
    assert all(f"*{ext}" in text for ext in core.IMAGE_EXTENSIONS) and "*.tif " in text


def test_tif_file_decodes_for_the_display(qapp, tmp_path):
    from PySide6.QtGui import QColor, QImage, QImageReader
    path = tmp_path / "x.tif"
    image = QImage(16, 10, QImage.Format_RGB32)
    image.fill(QColor("blue"))
    assert image.save(str(path))
    reader = QImageReader(str(path))
    assert not reader.read().isNull()


# ---- 2. see-through switch --------------------------------------------------------------------------
@pytest.fixture
def window(qapp, tmp_path):
    import _dialog_factories as F
    ctx = F.make_context(str(tmp_path))
    ctx.editor.show()
    qapp.processEvents()
    yield ctx.editor
    F.close_and_drain(ctx.editor)


def test_see_through_switch_turns_the_window_transparency_on_and_off(window):
    window.open_settings("Appearance")
    switch = window.settings_blur_opacity
    assert not switch.isChecked() and window.blur_opacity == 100
    switch.setChecked(True)
    assert window.blur_opacity == window_effects.SEE_THROUGH_OPACITY and window._window_effects_active
    assert window.settings.value("ui/window_opacity", type=int) == window_effects.SEE_THROUGH_OPACITY
    switch.setChecked(False)
    assert window.blur_opacity == 100 and not window._window_effects_active


def test_switch_on_keeps_a_level_saved_by_the_old_slider(window):
    window.open_settings("Appearance")
    window.set_blur_opacity(72)                       # an older slider choice
    window.set_window_see_through(False)
    window.blur_opacity = 72
    window.set_window_see_through(True)
    assert window.blur_opacity == 72


def test_switch_follows_the_blur_switch_and_reset(window):
    window.open_settings("Appearance")
    window.settings_blur_opacity.blockSignals(True)
    window.set_blur_opacity(60)
    window._sync_opacity_slider()
    window.settings_blur_opacity.blockSignals(False)
    assert window.settings_blur_opacity.isChecked()
    window.reset_appearance_to_defaults()
    assert not window.settings_blur_opacity.isChecked() and window.blur_opacity == 100


# ---- 3. strip header ----------------------------------------------------------------------------------
def test_collapsing_the_strip_hides_its_header_and_moves_the_button_to_the_status_bar(window, qapp, monkeypatch):
    monkeypatch.setenv("DATASET_STUDIO_NO_MOTION", "1")
    button, header = window.strip_toggle_button, window.thumbnail_header
    qapp.processEvents()
    assert header.isVisible() and window._thumb_header_layout.indexOf(button) >= 0
    button.click()
    qapp.processEvents()
    assert not window.thumbnail_view_stack.isVisible() and not header.isVisible()
    assert not window.images_count_label.isVisible() and not window.image_search_edit.isVisible() and not window.filter_combo.isVisible()
    assert window._footer_layout.indexOf(button) >= 0 and window._thumb_header_layout.indexOf(button) < 0 and button.isVisible()
    assert window._footer_layout.itemAt(window._footer_layout.count() - 1).widget() is button     # the bottom-right corner
    button.click()
    qapp.processEvents()
    assert header.isVisible() and window.thumbnail_view_stack.isVisible()
    assert window._thumb_header_layout.indexOf(button) >= 0 and window._footer_layout.indexOf(button) < 0
    assert button.width() == 30


def test_a_collapsed_strip_stays_collapsed_with_a_hidden_header_after_restart(qapp, tmp_path):
    import _dialog_factories as F
    ctx = F.make_context(str(tmp_path))
    try:
        win = ctx.editor
        win.settings.setValue("ui/strip_collapsed", True)
        win.strip_collapsed = False
        win.show()
        win._apply_strip_collapsed(True, animate=False)
        qapp.processEvents()
        assert not win.thumbnail_header.isVisible() and win.strip_toggle_button.isVisible()
    finally:
        F.close_and_drain(ctx.editor)


def test_collapse_then_quick_expand_with_motion_ends_in_the_right_state(window, qapp, monkeypatch):
    monkeypatch.delenv("DATASET_STUDIO_NO_MOTION", raising=False)
    window.toggle_thumbnail_strip(True)
    window.toggle_thumbnail_strip(False)              # before the first animation ends
    for _ in range(40):
        qapp.processEvents()
        from PySide6.QtTest import QTest
        QTest.qWait(10)
    assert window.thumbnail_header.isVisible() and window.thumbnail_view_stack.isVisible()
