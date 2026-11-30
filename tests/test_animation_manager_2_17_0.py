"""2.17.0: the animation manager, the Browse tile animations, and the check-box selection fix."""
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")
ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QEasingCurve, QPoint, QSettings, Qt  # noqa: E402
from PySide6.QtGui import QColor, QIcon, QPixmap  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app import animation_manager as am  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def motion_on(monkeypatch):
    monkeypatch.delenv("DATASET_STUDIO_NO_MOTION", raising=False)
    monkeypatch.setattr("app.motion.QApplication.instance", lambda: None)       # no style-hints veto in the offscreen platform
    yield


def _settings(tmp_path, name="a.ini"):
    return QSettings(str(tmp_path / name), QSettings.IniFormat)


# ---- manager ----------------------------------------------------------------------------------------

def test_every_shipped_animation_is_registered_with_a_label_and_group(app):
    keys = {s.key for s in am.specs()}
    assert {"page.fade", "image.fade", "strip.slide", "strip.wheel", "strip.hover", "browse.tile_load",
            "browse.placeholder", "browse.select", "overlay.fade", "viewer.fade", "tagmanager.slide",
            "selection_bar.slide"} <= keys
    assert all(s.label and s.group and s.easing in am.EASINGS for s in am.specs())


def test_default_duration_is_the_spec_but_never_longer_than_the_master_setting(app, tmp_path, motion_on):
    st = _settings(tmp_path)
    st.setValue("ui/motion_duration_ms", 100)
    m = am.AnimationManager(st)
    assert m.duration("page.fade") == 100                  # spec 160, master 100: the old rule
    assert m.duration("browse.placeholder") == 1500        # a loop is one cycle: the master does not cap it
    st.setValue("ui/motion_duration_ms", 0)
    assert m.duration("page.fade") == 0 and m.duration("browse.placeholder") == 0   # master 0 = everything off


def test_env_switch_turns_everything_off(app, tmp_path, monkeypatch):
    monkeypatch.setenv("DATASET_STUDIO_NO_MOTION", "1")
    m = am.AnimationManager(_settings(tmp_path))
    assert all(m.duration(s.key) == 0 for s in am.specs())


def test_user_choices_are_stored_reloaded_and_only_written_when_changed(app, tmp_path, motion_on):
    st = _settings(tmp_path)
    m = am.AnimationManager(st)
    seen = []
    m.changed.connect(seen.append)
    m.set_duration("browse.tile_load", 500)
    m.set_easing("browse.tile_load", "OutBack")
    m.set_enabled("page.fade", False)
    assert m.duration("browse.tile_load") == 500 and m.easing("browse.tile_load") == QEasingCurve.OutBack
    assert m.duration("page.fade") == 0
    m.set_duration("browse.tile_load", 500)               # same value: no signal
    assert seen == ["browse.tile_load", "browse.tile_load", "page.fade"]
    st.sync()
    again = am.AnimationManager(_settings(tmp_path))
    assert again.duration("browse.tile_load") == 500 and again.duration("page.fade") == 0
    assert again.easing_id("browse.tile_load") == "OutBack"


def test_setting_a_value_back_to_the_default_removes_the_stored_key(app, tmp_path, motion_on):
    st = _settings(tmp_path)
    m = am.AnimationManager(st)
    default = am.get().spec("browse.tile_load").duration_ms
    m.set_duration("browse.tile_load", 500)
    assert st.contains("anim/browse.tile_load/ms")
    m.set_duration("browse.tile_load", default)
    assert not st.contains("anim/browse.tile_load/ms")


def test_reset_and_reset_all(app, tmp_path, motion_on):
    st = _settings(tmp_path)
    m = am.AnimationManager(st)
    m.set_duration("browse.tile_load", 500)
    m.set_enabled("page.fade", False)
    m.reset("page.fade")
    assert m.is_enabled("page.fade") and m.duration("browse.tile_load") == 500
    m.reset_all()
    assert m.override("browse.tile_load") == {} and not [k for k in st.allKeys() if k.startswith("anim/")]


def test_a_new_animation_can_be_added_and_played(app, tmp_path, motion_on):
    am.register(am.AnimationSpec("test.demo", "Demo", "Tests", 90, easing="Linear"))
    m = am.AnimationManager(None)
    assert m.duration("test.demo") == 90 and m.easing("test.demo") == QEasingCurve.Linear
    m.set_enabled("test.demo", False)
    got = []
    m.play("test.demo", None, 0.0, 1.0, got.append, done=lambda: got.append("done"))
    assert got == [1.0, "done"]                           # off: jumps to the end at once


def test_motion_helpers_use_the_manager_key(app, tmp_path, motion_on):
    from app import motion
    m = am.install(_settings(tmp_path))
    try:
        m.set_enabled("page.fade", False)
        assert motion._bounded(None, 160, "page.fade") == 0
        m.set_duration("strip.slide", 400)
        assert motion._bounded(None, 200, "strip.slide") == 400
        assert motion._curve("strip.slide") == QEasingCurve.OutCubic
    finally:
        am.install(None)


# ---- gallery ----------------------------------------------------------------------------------------

def _gallery(count=12, size=(700, 500)):
    from app.ui.gallery.model import ThumbnailModel
    from app.ui.gallery.view import JustifiedGalleryView
    model = ThumbnailModel()
    pairs = [SimpleNamespace(image_path=Path(f"/x/img{i:03d}.png")) for i in range(count)]
    model.set_pairs(pairs, 1)
    view = JustifiedGalleryView()
    view.setModel(model)
    view.resize(*size)
    view.show()
    QApplication.processEvents()
    return view, model


def _icon():
    pix = QPixmap(60, 40)
    pix.fill(QColor("#3a7"))
    return QIcon(pix)


def _cell_point(view, row, checkbox=False):
    rect = view.cell_geometries[row][1].translated(0, -view.verticalScrollBar().value())
    if checkbox:
        return view._checkbox_rect(rect).center()
    return rect.center()


def _click(view, point, mods=Qt.NoModifier):
    view._hover = view.indexAt(point).row()
    QTest.mouseClick(view.viewport(), Qt.LeftButton, mods, point)


def test_clicking_a_check_box_adds_to_the_selection_instead_of_replacing_it(app):
    view, _ = _gallery()
    _click(view, _cell_point(view, 1))                                   # plain click on the picture: just image 1
    assert view.selected_rows() == [1]
    _click(view, _cell_point(view, 3, checkbox=True))                    # click on another image's check box
    assert view.selected_rows() == [1, 3]                                # the first one stays selected
    _click(view, _cell_point(view, 5, checkbox=True))
    assert view.selected_rows() == [1, 3, 5]
    _click(view, _cell_point(view, 3, checkbox=True))                    # a ticked box un-ticks only that image
    assert view.selected_rows() == [1, 5]


def test_a_plain_click_on_the_picture_still_replaces_the_selection_and_shift_still_makes_a_range(app):
    view, _ = _gallery()
    _click(view, _cell_point(view, 1))
    _click(view, _cell_point(view, 3, checkbox=True))
    _click(view, _cell_point(view, 6))                                   # picture, not box: replaces
    assert view.selected_rows() == [6]
    _click(view, _cell_point(view, 2), Qt.ShiftModifier)                 # shift: range from the anchor
    assert view.selected_rows() == [2, 3, 4, 5, 6]
    _click(view, _cell_point(view, 9, checkbox=True), Qt.ShiftModifier)  # shift on a box is still a range
    assert view.selected_rows() == [2, 3, 4, 5, 6, 7, 8, 9]            # the anchor moved to 2 with the last shift-click


def test_a_double_click_on_the_check_box_toggles_and_does_not_open_the_image(app):
    view, _ = _gallery()
    opened = []
    view.activated.connect(opened.append)
    point = _cell_point(view, 2, checkbox=True)
    view._hover = 2
    QTest.mouseClick(view.viewport(), Qt.LeftButton, Qt.NoModifier, point)           # first click: ticks
    QTest.mouseDClick(view.viewport(), Qt.LeftButton, Qt.NoModifier, point)          # quick second click: unticks
    assert opened == [] and view.selected_rows() == []
    QTest.mouseDClick(view.viewport(), Qt.LeftButton, Qt.NoModifier, _cell_point(view, 2))
    assert opened == [2]                                                  # double-click on the picture still opens


def test_the_check_box_rect_used_for_clicks_is_the_one_that_is_drawn(app):
    view, _ = _gallery()
    rect = view.cell_geometries[0][1]
    box = view._checkbox_rect(rect)
    assert rect.contains(box)
    assert view._on_checkbox(box.center(), view.model_.index(0, 0))
    assert not view._on_checkbox(rect.center(), view.model_.index(0, 0))


def test_a_tile_fades_in_when_its_picture_arrives_and_the_timer_stops_when_done(app, motion_on):
    view, model = _gallery()
    model.icons[0] = _icon()
    idx = model.index(0, 0)
    model.dataChanged.emit(idx, idx, [Qt.DecorationRole])
    assert 0 in view._tile_started                                       # started for the visible tile
    view.grab()                                                          # paints a frame
    assert view._animating and view._anim_timer.isActive()
    view._tile_started[0] -= 5.0                                         # pretend 5 s passed
    view.grab()
    assert not view._animating
    view._anim_tick()
    assert not view._anim_timer.isActive() and 0 not in view._tile_started


def test_a_tile_does_not_animate_when_the_animation_is_off_or_off_screen(app, motion_on):
    view, model = _gallery(count=200)
    am.get().set_enabled("browse.tile_load", False)
    try:
        model.icons[0] = _icon()
        model.dataChanged.emit(model.index(0, 0), model.index(0, 0), [Qt.DecorationRole])
        assert view._tile_started == {}
    finally:
        am.get().reset("browse.tile_load")
    far = len(view.cell_geometries) - 1                                  # far below the viewport
    model.icons[far] = _icon()
    model.dataChanged.emit(model.index(far, 0), model.index(far, 0), [Qt.DecorationRole])
    assert view._tile_started == {}


def test_a_loading_tile_shows_a_shimmer_that_stops_when_nothing_is_loading(app, motion_on):
    view, model = _gallery()
    model.inflight.add(0)
    view.grab()
    assert view._animating and view._anim_timer.isActive()
    model.inflight.clear()                                               # failed or finished: no endless animation
    view.grab()
    assert not view._animating
    view._anim_tick()
    assert not view._anim_timer.isActive()


def test_selection_fades_and_then_settles(app, motion_on):
    view, _ = _gallery()
    _click(view, _cell_point(view, 1))
    assert 1 in view._select_started
    view.grab()
    assert view._animating
    view._select_started[1] -= 5.0
    view.grab()
    assert not view._animating


def test_no_animation_timer_runs_with_motion_off(app):
    view, model = _gallery()
    model.inflight.add(0)
    model.icons[1] = _icon()
    model.dataChanged.emit(model.index(1, 0), model.index(1, 0), [Qt.DecorationRole])
    _click(view, _cell_point(view, 2))
    view.grab()
    assert not view._animating and not view._anim_timer.isActive() and view._tile_started == {}


def test_hiding_the_gallery_stops_the_timer(app, motion_on):
    view, model = _gallery()
    model.inflight.add(0)
    view.grab()
    assert view._anim_timer.isActive()
    view.hide()
    assert not view._anim_timer.isActive()


# ---- dialog and main window -------------------------------------------------------------------------

def test_dialog_lists_every_animation_and_edits_go_to_the_manager(app, tmp_path):
    from app.dialogs import AnimationManagerDialog
    m = am.AnimationManager(_settings(tmp_path))
    dialog = AnimationManagerDialog(None, m)
    try:
        assert set(dialog._rows) == {s.key for s in am.specs()}
        row = dialog._rows["browse.tile_load"]
        row["spin"].setValue(420)
        row["combo"].setCurrentIndex(row["combo"].findData("OutBack"))
        row["switch"].setChecked(False)
        assert m.override("browse.tile_load") == {"ms": 420, "easing": "OutBack", "enabled": False}
        assert not row["spin"].isEnabled()                              # greyed while the animation is off
        dialog._reset("browse.tile_load")
        assert m.override("browse.tile_load") == {} and row["switch"].isChecked()
        m.set_duration("page.fade", 99)
        dialog._reset_all()
        assert dialog._rows["page.fade"]["spin"].value() == m.spec("page.fade").duration_ms
    finally:
        dialog.deleteLater()


def test_dialog_play_with_the_animation_off_jumps_and_with_it_on_runs(app, tmp_path, motion_on):
    from app.dialogs import AnimationManagerDialog
    m = am.AnimationManager(_settings(tmp_path))
    dialog = AnimationManagerDialog(None, m)
    dialog.show()
    try:
        assert dialog.play("page.fade") is not None
        m.set_enabled("page.fade", False)
        assert dialog.play("page.fade") is None
    finally:
        dialog.close()
        dialog.deleteLater()


def test_main_window_installs_the_manager_and_general_reset_clears_it(app, tmp_path):
    import _dialog_factories as F
    ctx = F.make_context(str(tmp_path))
    try:
        win = ctx.editor
        assert win.animations is am.get()
        win.animations.set_duration("browse.tile_load", 500)
        assert win.settings.value("anim/browse.tile_load/ms", type=int) == 500
        from app.dialogs.settings_dialog import SettingsDialog
        settings_window = SettingsDialog(win)
        try:
            assert win.settings_animation_manager.text().startswith("Animation Manager")      # the Settings > General button
        finally:
            settings_window.close()
            settings_window.deleteLater()
        from app import settings_registry as reg
        win.reset_settings_page(reg.PAGE_GENERAL)
        assert win.animations.override("browse.tile_load") == {}
        assert not win.settings.contains("anim/browse.tile_load/ms")
    finally:
        F.close_and_drain(ctx.editor)


def test_splash_follows_the_manager_switches(app, tmp_path, monkeypatch):
    from app import splash
    monkeypatch.delenv("DATASET_STUDIO_NO_MOTION", raising=False)
    monkeypatch.setattr(splash, "QSettings", lambda *a: _settings(tmp_path, "splash.ini"))
    assert splash.motion_enabled() and splash.motion_enabled("splash.fade_out")
    st = _settings(tmp_path, "splash.ini")
    st.setValue("anim/splash.motion/enabled", False)
    st.setValue("anim/splash.fade_out/ms", 300)
    st.sync()
    assert not splash.motion_enabled() and splash.motion_enabled("splash.fade_out")
    assert splash.fade_out_seconds() == 0.3
    st.setValue("ui/motion_duration_ms", 0)
    st.sync()
    assert not splash.motion_enabled("splash.fade_out")
