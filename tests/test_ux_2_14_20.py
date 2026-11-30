"""2.14.20: slider groove, fixed strip height, splash countdown, combo boxes open as menus, sub-menu arrow room,
one project per folder tree, Compare images."""
import sys
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QMouseEvent, QPalette  # noqa: E402
from PySide6.QtWidgets import QApplication, QComboBox, QMenu  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _png(tmp_path, name, color=(90, 120, 160), size=(64, 48)):
    image = QImage(size[0], size[1], QImage.Format_RGB32)
    image.fill(QColor(*color))
    path = tmp_path / name
    image.save(str(path))
    return path


# ---- 1. slider ------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("window,text", [("#eff0f1", "#232627"), ("#2a2e32", "#fcfcfc"), ("#ffffff", "#000000"), ("#000000", "#ffffff")])
def test_slider_groove_and_handle_are_visible_in_light_and_dark(qapp, window, text):
    from app.color_scheme import contrast_ratio
    from app.ui.themed_slider import GROOVE_MIN_CONTRAST, slider_colors
    palette = QPalette()
    palette.setColor(QPalette.Window, QColor(window))
    palette.setColor(QPalette.WindowText, QColor(text))
    palette.setColor(QPalette.Highlight, QColor("#8b1a1a"))      # a dark accent that is weak on a dark window
    colors = slider_colors(palette)
    assert contrast_ratio(colors["groove"], colors["window"]) >= GROOVE_MIN_CONTRAST - 0.01
    assert contrast_ratio(colors["handle"], colors["window"]) >= 3
    assert contrast_ratio(colors["fill"], colors["window"]) >= 2.2 - 0.01
    assert colors["groove"].name() not in (window, "#ffffff", "#000000") or window in ("#ffffff", "#000000")


def test_sliders_in_the_app_are_themed_and_keep_their_behaviour(qapp):
    from app.ui.themed_slider import ThemedSlider
    slider = ThemedSlider(Qt.Horizontal)
    slider.setRange(0, 10)
    seen = []
    slider.valueChanged.connect(seen.append)
    slider.setValue(4)
    assert seen == [4] and slider.value() == 4
    slider.resize(200, 30)
    slider.grab()                          # paints without error
    for name in ("app/main_window/settings_page.py", "app/main_window/color_settings.py", "app/tag_manager.py"):
        source = (ROOT / name).read_text()
        assert "QSlider(" not in source and "ThemedSlider(" in source


# ---- 2. strip height -------------------------------------------------------------------------------------------------
def test_strip_has_one_height_in_both_views(qapp, tmp_path):
    import _dialog_factories as F
    ctx = F.make_context(str(tmp_path))
    win = ctx.editor
    try:
        win.show()
        qapp.processEvents()
        (tmp_path / "sub").mkdir(exist_ok=True)
        win._update_directory_navigation_ui()
        stack = win.thumbnail_view_stack
        heights = set()
        for widget in (win.thumbnails, win.directories_page, win.thumbnails, win.directories_page):
            stack.setCurrentWidget(widget)
            win._sync_thumbnail_stack_height()
            qapp.processEvents()
            heights.add((stack.height(), stack.minimumHeight(), stack.maximumHeight()))
        assert len(heights) == 1
        assert win.thumbnails.height() == stack.height()            # the picture strip fills the whole stack
    finally:
        F.close_and_drain(win)


# ---- 3. splash countdown ---------------------------------------------------------------------------------------------
def test_countdown_text_counts_down_and_ends_on_one():
    from app.splash import countdown_text
    texts = [countdown_text(ms) for ms in (3000, 2999, 2000, 1500, 1000, 999, 1, 0)]
    assert texts[0] == "Ready — opening workspace in 3 seconds…"
    assert texts[2] == "Ready — opening workspace in 2 seconds…"
    assert texts[4] == "Ready — opening workspace in 1 second…"
    assert texts[-1] == texts[4]
    assert len(set(texts)) == 3                                      # 3, 2, 1: it changes
    assert "countdown" in (ROOT / "main.py").read_text() and "tick_countdown" in (ROOT / "main.py").read_text()


# ---- 4. combo boxes open the common menu -----------------------------------------------------------------------------
def _combo():
    combo = QComboBox()
    for text in ("One", "Two", "Three"):
        combo.addItem(text, text.lower())
    combo.setItemData(1, "second", Qt.ToolTipRole)
    combo.model().item(2).setEnabled(False)
    combo.resize(160, 28)
    return combo


def test_combo_menu_lists_every_entry_marks_the_current_one_and_honours_disabled(qapp):
    from app.ui import combo_menu
    combo = _combo()
    combo.setCurrentIndex(1)
    menu = combo_menu.build_menu(combo)
    actions = menu.actions()
    assert [a.text() for a in actions] == ["One", "Two", "Three"]
    assert [a.isChecked() for a in actions] == [False, True, False]
    assert [a.isEnabled() for a in actions] == [True, True, False]
    assert actions[1].toolTip() == "second" and [a.data() for a in actions] == [0, 1, 2]
    assert menu.minimumWidth() >= combo.width()


def test_combo_menu_applies_the_choice_with_the_normal_signals(qapp, monkeypatch):
    from app.ui import combo_menu
    combo = _combo()
    changed, activated = [], []
    combo.currentIndexChanged.connect(changed.append)
    combo.activated.connect(activated.append)

    monkeypatch.setattr(combo_menu, "_run", lambda menu, pos: menu.actions()[1])
    assert combo_menu.open_menu(combo) is True
    assert combo.currentIndex() == 1 and changed == [1] and activated == [1]
    monkeypatch.setattr(combo_menu, "REOPEN_GUARD_S", 0.0)
    assert combo_menu.open_menu(combo) is True                     # the same entry again: activated again, no change
    assert activated == [1, 1] and changed == [1]


def test_combo_menu_cancel_changes_nothing_and_blocks_instant_reopen(qapp, monkeypatch):
    from app.ui import combo_menu
    combo = _combo()
    monkeypatch.setattr(combo_menu, "_run", lambda menu, pos: None)
    assert combo_menu.open_menu(combo) is False and combo.currentIndex() == 0
    assert combo_menu.open_menu(combo) is False                    # inside the guard time: not opened again
    assert not combo.property("_dsComboMenuOpen")


def test_which_combo_boxes_and_events_open_the_menu(qapp):
    from PySide6.QtGui import QKeyEvent
    from app.ui import combo_menu
    combo = _combo()
    press = QMouseEvent(QEvent.MouseButtonPress, QPointF(5, 5), QPointF(5, 5), Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
    right = QMouseEvent(QEvent.MouseButtonPress, QPointF(5, 5), QPointF(5, 5), Qt.RightButton, Qt.RightButton, Qt.NoModifier)
    assert combo_menu.wants_to_open(combo, press) and not combo_menu.wants_to_open(combo, right)
    assert combo_menu.wants_to_open(combo, QKeyEvent(QEvent.KeyPress, Qt.Key_Space, Qt.NoModifier))
    assert combo_menu.wants_to_open(combo, QKeyEvent(QEvent.KeyPress, Qt.Key_Down, Qt.AltModifier))
    assert not combo_menu.wants_to_open(combo, QKeyEvent(QEvent.KeyPress, Qt.Key_Down, Qt.NoModifier))   # plain arrows change the value
    combo.setEnabled(False)
    assert not combo_menu.wants_to_open(combo, press)
    combo.setEnabled(True)
    combo.setEditable(True)
    assert not combo_menu.wants_to_open(combo, press)
    combo.setEditable(False)
    combo.setProperty("dsNativePopup", True)
    assert not combo_menu.wants_to_open(combo, press)
    assert not combo_menu.wants_to_open(QComboBox(), press)          # empty


def test_the_main_window_filter_routes_combo_presses_to_the_menu(qapp, tmp_path):
    source = (ROOT / "app/windows/mixins/settings.py").read_text()
    assert "combo_menu.handle_event(obj, event)" in source and "QEvent.MouseButtonPress" in source


# ---- 5. sub-menu arrow room -------------------------------------------------------------------------------------------
def test_submenu_rows_are_wider_than_plain_rows(qapp):
    from app import menu_style
    app = QApplication.instance()
    menu = QMenu()
    icon = app.style().standardIcon(app.style().StandardPixmap.SP_DialogOkButton)
    menu.addAction(icon, "Reload")
    menu.addMenu("Captions and Export").addAction("x")
    menu_style.apply(menu, (app.style().objectName() or "fusion"))
    menu.show()
    plain_menu = QMenu()
    plain_menu.addAction(icon, "Reload")
    plain_menu.addMenu("Captions and Export").addAction("x")
    plain_menu.show()
    assert menu.sizeHint().width() >= plain_menu.sizeHint().width() + menu_style.ARROW_ROOM - 2
    menu.close()
    plain_menu.close()


# ---- 7. one project per folder tree ------------------------------------------------------------------------------------
def test_sub_folders_do_not_become_projects(tmp_path):
    from app import project_history as ph
    root, other = str(tmp_path / "proj"), str(tmp_path / "other")
    history = ph.remember([], root)
    history = ph.remember(history, other)
    history = ph.remember(history, root + "/a")                      # walking into a sub-folder
    history = ph.remember(history, root + "/a/b")
    assert history == [root, other]                                  # the project moved up, nothing was added
    assert ph.remember(history, other + "/x/y") == [other, root]


def test_a_parent_replaces_its_sub_folder_entries_and_old_lists_collapse(tmp_path):
    from app import project_history as ph
    p = lambda *a: str(tmp_path.joinpath(*a))
    assert ph.remember([p("proj", "a"), p("z")], p("proj")) == [p("proj"), p("z")]
    legacy = [p("proj", "a", "b"), p("z"), p("proj"), p("proj", "a"), p("z")]
    assert ph.collapse(legacy) == [p("proj"), p("z")]
    assert ph.collapse([]) == [] and ph.collapse(["", None]) == []
    assert not ph.is_inside(p("projx"), p("proj"))                   # a name that only starts the same is not inside


def test_session_target(tmp_path):
    from app import project_history as ph
    root, sub = str(tmp_path / "proj"), str(tmp_path / "proj" / "a")
    assert ph.session_target(root, sub) == (root, sub)
    assert ph.session_target("", sub) == (sub, sub)                  # an old session without a root
    assert ph.session_target(str(tmp_path / "x"), sub) == (sub, sub)   # the root no longer contains it
    assert ph.session_target(root, "") is None


def _wait_loaded(win, directory, seconds=8.0):
    from PySide6.QtTest import QTest
    waited = 0.0
    while waited < seconds:
        QTest.qWait(25)
        waited += 0.025
        if win._current_directory() == directory and win.pairs and win._directory_load_thread is None:
            return True
    return False


def test_session_restores_the_same_project_and_sub_folder(qapp, tmp_path):
    import _dialog_factories as F
    ctx = F.make_context(str(tmp_path))
    win = ctx.editor
    try:
        root = Path(ctx.directory).resolve()
        sub = root / "sub"
        sub.mkdir(exist_ok=True)
        _png(sub, "s1.png")
        win.auto_content_rating = False                              # no rating run that would ask before closing
        win._history = []
        win._open_directory_as_root(root)
        assert _wait_loaded(win, root)
        win._navigate_to_directory(sub)
        assert _wait_loaded(win, sub)
        assert win._current_directory() == sub
        assert win._history == [str(root)]                          # no entry for the sub-folder
        win._save_last_session()
        assert str(win.settings.value("session/root")) == str(root)
        assert str(win.settings.value("session/directory")) == str(sub)
        win._dataset_root_directory = None
        win._directory_navigation_history = []
        win._restore_last_session()
        assert _wait_loaded(win, sub)
        assert win._current_directory() == sub
        assert Path(win._dataset_root_directory) == root
        assert win._directory_navigation_history == [str(root), str(sub)] and win._directory_navigation_index == 1
        assert win._history == [str(root)]
    finally:
        F.close_and_drain(win)


# ---- 8. Compare ------------------------------------------------------------------------------------------------------
def _compare(qapp, tmp_path, count, all_count=None):
    from app.dialogs.compare_images import CompareDialog
    paths = [_png(tmp_path, f"c{i}.png", color=(20 * i % 255, 80, 140), size=(80 + i * 10, 60)) for i in range(max(count, all_count or 0))]
    dialog = CompareDialog(paths[:count], paths, None, None)
    dialog.resize(1000, 600)
    dialog.show()
    for _ in range(8):
        qapp.processEvents()
    return dialog, paths


def test_two_images_open_at_once_first_left_second_right(qapp, tmp_path):
    dialog, paths = _compare(qapp, tmp_path, 2)
    try:
        assert dialog.left.path == paths[0] and dialog.right.path == paths[1]
        assert dialog.left.has_image() and dialog.right.has_image()
    finally:
        dialog.close()


def test_more_than_two_list_everything_in_both_panes_and_a_click_opens_one(qapp, tmp_path):
    dialog, paths = _compare(qapp, tmp_path, 4)
    try:
        assert not dialog.left.has_image() and not dialog.right.has_image()
        assert dialog.left.list.count() == 4 and dialog.right.list.count() == 4
        dialog.left.list.itemClicked.emit(dialog.left.list.item(2))
        assert dialog.left.path == paths[2] and dialog.left.has_image()
        assert not dialog.right.has_image() and dialog.active is dialog.left
        dialog.right.list.itemClicked.emit(dialog.right.list.item(0))
        assert dialog.right.path == paths[0]
        dialog.show_images_list()                                    # the active pane (right) goes back to the list
        assert dialog.right.path is None and dialog.left.path == paths[2]
    finally:
        dialog.close()


def test_switch_swaps_the_panes_and_keeps_their_zoom(qapp, tmp_path):
    dialog, paths = _compare(qapp, tmp_path, 2)
    try:
        dialog.left.canvas.zoom_to(2.0)
        zoom = dialog.left.canvas.scale_factor
        dialog.switch_panes()
        assert dialog.right.path == paths[0] and dialog.left.path == paths[1]
        assert dialog.splitter.widget(0) is dialog.left and dialog.splitter.widget(1) is dialog.right
        assert dialog.right.canvas.scale_factor == pytest.approx(zoom)
    finally:
        dialog.close()


def test_zoom_uses_view_larges_controls_on_the_active_pane_only(qapp, tmp_path):
    from PySide6.QtTest import QTest
    dialog, _paths = _compare(qapp, tmp_path, 2)
    try:
        dialog._set_active(dialog.right)
        before_left = dialog.left.canvas.scale_factor
        dialog.zoom_in_button.click()
        assert dialog.right.canvas.scale_factor > dialog.right.canvas.scale_factor / 1.25 and not dialog.right.canvas.is_fit
        assert dialog.left.canvas.scale_factor == pytest.approx(before_left) and dialog.left.canvas.is_fit
        assert dialog.zoom_value_label.text() == f"{round(dialog.right.canvas.scale_factor * 100)}%"
        dialog.actual_button.click()
        assert dialog.right.canvas.scale_factor == pytest.approx(1.0)
        dialog.fit_button.click()
        assert dialog.right.canvas.is_fit
        QTest.keyClick(dialog, Qt.Key_Plus)                          # keyboard zoom as in View Large
        assert not dialog.right.canvas.is_fit
    finally:
        dialog.close()


def test_resize_bar_double_click_resets_to_equal_halves(qapp, tmp_path):
    dialog, _paths = _compare(qapp, tmp_path, 2)
    try:
        total = sum(dialog.splitter.sizes())
        dialog.splitter.setSizes([total // 4, total - total // 4])
        assert dialog.splitter.sizes()[0] != dialog.splitter.sizes()[1]
        handle = dialog.splitter.handle(1)
        event = QMouseEvent(QEvent.MouseButtonDblClick, QPointF(3, 20), QPointF(3, 20), Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(handle, event)
        sizes = dialog.splitter.sizes()
        assert abs(sizes[0] - sizes[1]) <= 1
    finally:
        dialog.close()


def test_add_puts_more_images_in_and_fills_an_empty_pane(qapp, tmp_path, monkeypatch):
    from app.dialogs import compare_images as ci
    dialog, paths = _compare(qapp, tmp_path, 2, all_count=5)
    try:
        assert dialog.add_button.isEnabled()
        dialog.left.show_list()
        monkeypatch.setattr(ci.AddImagesDialog, "exec", lambda self: ci.QDialog.Accepted)
        monkeypatch.setattr(ci.AddImagesDialog, "chosen", lambda self: [paths[3], paths[4], paths[0]])
        dialog.add_images()
        assert dialog.paths == paths[:2] + [paths[3], paths[4]]      # the one already in is not added twice
        assert dialog.left.list.count() == 4 and dialog.right.list.count() == 4
        assert dialog.left.path == paths[3]                          # the empty pane took the first added one
        for _ in range(40):
            qapp.processEvents()
        assert all(p in dialog._icons for p in dialog.paths)         # thumbnails arrive
    finally:
        dialog.close()


def test_replaced_picture_is_released_and_a_broken_file_does_not_crash(qapp, tmp_path):
    dialog, paths = _compare(qapp, tmp_path, 3)
    try:
        dialog.left.list.itemClicked.emit(dialog.left.list.item(0))
        first = dialog.left.canvas
        dialog.left.show_image(paths[1])
        assert dialog.left.canvas is not first
        bad = tmp_path / "broken.png"
        bad.write_bytes(b"not an image")
        dialog.left.show_image(bad)
        assert dialog.left.has_image() and "broken.png" in dialog.left.title.text()
    finally:
        dialog.close()


def test_browse_compare_button_follows_the_selection_order(qapp, tmp_path):
    import _dialog_factories as F
    from app.ui.gallery import BrowseDialog
    ctx = F.make_context(str(tmp_path))
    win = ctx.editor
    try:
        browse = BrowseDialog(win, win.pairs, 0)
        assert not browse.compare_button.isEnabled()
        assert len(win.pairs) >= 3
        browse._selection_changed([2])
        assert not browse.compare_button.isEnabled()
        browse._selection_changed([0, 2])                            # 2 was selected first; 0 added later
        assert browse._selection_order == [2, 0] and browse.compare_button.isEnabled()
        browse._selection_changed([0, 1, 2])
        assert browse._selection_order == [2, 0, 1]
        browse._selection_changed([0, 2])
        assert browse._selection_order == [2, 0]
        opened = {}

        class Fake:
            def __init__(self, paths, all_paths, parent, settings):
                opened["paths"] = paths
                opened["all"] = all_paths
            def exec(self):
                opened["ran"] = True
        import app.dialogs.compare_images as ci
        original = ci.CompareDialog
        ci.CompareDialog = Fake
        try:
            browse.compare_selected()
        finally:
            ci.CompareDialog = original
        assert opened["paths"] == [win.pairs[2].image_path, win.pairs[0].image_path] and opened["ran"]
        assert len(opened["all"]) == len(win.pairs)
        browse.gallery.clear_selection()
        assert browse._selection_order == [] and not browse.compare_button.isEnabled()
        browse.close()
    finally:
        F.close_and_drain(win)
