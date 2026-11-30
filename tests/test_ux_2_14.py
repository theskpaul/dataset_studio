"""2.14.0: notification center, toolbar/floating buttons/caption menu, settings layout, rounded corners,
transparency, and the undo/thumbnail items that were left from 2.13.29."""
import sys
from pathlib import Path

import pytest

QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QTimer  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))


def _pump(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


@pytest.fixture()
def qapp():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture()
def win(tmp_path):
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from app import memory
    from app.main_window import ImageTextEditor
    data = tmp_path / "ds"
    data.mkdir()
    image = QImage(8, 8, QImage.Format_RGB32)
    for i in range(3):
        image.fill(QColor(i * 50, 5, 5))
        image.save(str(data / f"i{i}.png"))
        (data / f"i{i}.txt").write_text(f"cap{i} red")
    editor = ImageTextEditor()
    editor.auto_content_rating = False
    editor.resize(1200, 800)
    editor.show()
    editor._test_data = data
    editor.load_directory(str(data))
    for _ in range(100):
        _pump()
        if len(editor.pairs) == 3 and editor._directory_snapshot:
            break
    editor.select_pair(0)
    yield editor
    editor._cancel_directory_scan(wait=True)
    editor.close()
    editor.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    if memory._timer is not None:
        memory._timer.stop()


# ---- notification center -------------------------------------------------------------------
def test_center_tasks_messages_and_stop(qapp):
    from app.notifications import NotificationCenter, StatusLine
    center = NotificationCenter()
    status = StatusLine(center)
    status.setText("Saved a.png")
    status.setText("Saved a.png")                                 # same text twice in a row: one note
    status.setText("Could not read caption: boom")
    assert [n.kind for n in center.notes] == ["info", "error"] and center.unread_problems == 1
    stopped = []
    task = center.start_task("Scan", cancel=lambda: stopped.append(1), total=10)
    center.update_task(task, 4, None, "x.png")
    assert center.headline() == "Scan 4/10 — x.png" and center.headline_progress() == pytest.approx(0.4)
    assert center.stop_task(task) and stopped == [1] and "stopping" in center.headline()
    assert not center.stop_task(task)                             # a second click does nothing
    center.finish_task(task, "", "cancelled")
    assert center.running_count == 0
    center.finish_task(task, "again")                             # finishing twice is harmless
    assert center.notes[-1].text == "Could not read caption: boom"


def test_a_failing_stop_callback_never_breaks_the_window(qapp):
    from app.notifications import NotificationCenter
    center = NotificationCenter()

    def broken():
        raise RuntimeError("nope")
    task = center.start_task("Job", cancel=broken)
    assert center.stop_task(task) is False and task.can_stop
    assert "Could not stop Job" in center.notes[-1].text


def test_window_status_goes_to_the_bottom_left_bar_and_popup_has_stop(win):
    win.status_label.setText("Saved i0.png")
    stopped = []
    task = win.notifications.start_task("Content rating", cancel=lambda: stopped.append(1), total=3)
    _pump(150)
    bar = win.notification_bar
    assert "Content rating" in bar.button.text() and bar.progress.isVisible()
    bar.toggle_popup()
    popup = bar.popup
    assert popup.isVisible() and any("Saved i0.png" in popup.list.item(i).text() for i in range(popup.list.count()))
    row = popup._job_rows[task.id]
    row["stop"].click()
    _pump(200)
    assert stopped == [1] and row["stop"].text() == "Stopping…" and not row["stop"].isEnabled()
    popup.close()
    win.notifications.finish_task(task, "", "cancelled")


def test_browsing_images_does_not_fill_the_notification_list(win):
    before = len(win.notifications.notes)
    for index in (1, 2, 0, 1):
        win.select_pair(index)
    assert len(win.notifications.notes) == before


# ---- toolbar / floating buttons / caption menu ---------------------------------------------
def test_toolbar_is_global_only_and_image_buttons_float_beside_the_picture(win):
    toolbar = {b.text() for b in win._toolbar_action_buttons}
    assert toolbar >= {"Browse", "Tag Manager", "Find / Replace", "Undo", "Redo", "Dataset Tools"}
    assert not toolbar & {"Save", "Mirror", "Crop", "Mark", "Tasks", "Generate Caption"}
    assert set(win.image_tool_buttons) == {"mirror", "crop", "scale", "rename", "mark", "history", "delete"}
    assert win.image_tools_panel.isAncestorOf(win.image_tool_buttons["crop"])
    assert all(b.isEnabled() for b in win.image_tool_buttons.values())
    win.image_tool_buttons["mirror"].click()
    _pump(200)
    assert any(p.name.startswith("i0") and p.name != "i0.png" for p in win._test_data.glob("i0*.png")), "Mirror made no copy"


def test_caption_menu_only_touches_this_images_caption(win):
    labels = [a.text() for a in win.caption_menu.actions() if a.text()]
    assert labels[0].startswith("Generate Caption with AI") and "Revert to Saved Caption" in labels
    win.text_edit.setPlainText("changed")
    win.caption_clear_action.trigger()
    assert win.text_edit.toPlainText() == "" and (win._test_data / "i0.txt").read_text() == "cap0 red"   # not saved
    win.caption_revert_action.trigger()
    assert win.text_edit.toPlainText() == "cap0 red"
    win.caption_copy_action.trigger()
    assert QtWidgets.QApplication.clipboard().text() == "cap0 red"
    assert win.caption_menu_button.isEnabled()


# ---- settings layout -------------------------------------------------------------------------
def test_settings_pages_have_no_squashed_controls_or_clipped_text(win):
    from PySide6.QtWidgets import QAbstractButton, QComboBox, QLabel, QLineEdit
    win.open_settings()
    _pump(150)
    dialog = next(w for w in QtWidgets.QApplication.topLevelWidgets() if type(w).__name__ == "SettingsDialog")
    problems = []
    for width in (560, 780):
        dialog.resize(width, 560)
        for index in range(dialog.stack.count()):
            dialog.category_list.setCurrentRow(index)
            _pump(250)
            page = dialog.stack.widget(index)
            for label in page.findChildren(QLabel):
                if label.wordWrap() and label.isVisible() and label.text():
                    if label.height() < label.heightForWidth(label.width()) - 1:
                        problems.append(("clipped", width, index, label.text()[:30]))
            for kind in (QAbstractButton, QComboBox, QLineEdit):
                for control in page.findChildren(kind):
                    if control.isVisible() and control.height() < 22:
                        problems.append(("squashed", width, index, type(control).__name__, control.height()))
    dialog.close()
    assert not problems, problems[:5]


# ---- rounded corners and transparency ------------------------------------------------------------
def test_corner_radius_stylesheet(qapp):
    from app import ui_style
    assert ui_style.stylesheet(0, False) == ""                                   # 0 = plain native look
    full, native = ui_style.stylesheet(4, False), ui_style.stylesheet(4, True)
    assert "border-radius: 4px" in full and "QPushButton" in full
    assert "QPushButton" not in native and "floatingTools" in native              # Breeze already rounds its buttons
    assert ui_style.clamp_radius(99) == ui_style.RADIUS_MAX and ui_style.clamp_radius("x") == ui_style.RADIUS_DEFAULT


def test_corner_radius_setting_applies_and_clears(win):
    win.set_corner_radius(6)
    assert "6px" in QtWidgets.QApplication.instance().styleSheet()
    win.set_corner_radius(0)
    assert QtWidgets.QApplication.instance().styleSheet() == ""


def test_transparency_works_without_the_blur(win):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QPalette
    assert win.blur_opacity == 100 and not win._window_effects_active
    win.set_blur_opacity(60)
    assert win.testAttribute(Qt.WA_TranslucentBackground)
    assert abs(win.palette().color(QPalette.Window).alphaF() - 0.6) < 0.01


# ---- undo items finished in 2.14 ---------------------------------------------------------------------
def test_find_replace_edit_is_undoable(win):
    pairs = {p.image_path.name: p for p in win.pairs}
    before = {p.image_path: p.text_path.read_text() for p in win.pairs}
    after = {}
    for p in win.pairs:
        p.text_path.write_text(p.text_path.read_text().replace("red", "blue"))
        after[p.image_path] = p.text_path.read_text()
    win._record_caption_edit("find and replace", before, after)
    win.undo_last_operation()
    assert all(p.text_path.read_text().endswith("red") for p in pairs.values())
    win.redo_last_operation()
    assert all(p.text_path.read_text().endswith("blue") for p in pairs.values())


def test_create_group_is_undoable(win, monkeypatch):
    monkeypatch.setattr(QtWidgets.QInputDialog, "getText", staticmethod(lambda *a, **k: ("night", True)))
    win.create_group()
    folder = win._test_data / "night"
    assert folder.is_dir()
    win.undo_last_operation()
    assert not folder.exists()
    win.redo_last_operation()
    assert folder.is_dir()


def test_batch_ai_captions_are_undoable(win):
    (win._test_data / "i1.txt").unlink()
    win._invalidate_caption_source()
    win._save_caption(win.pairs[1], "ai wrote this")
    win._record_created_captions("AI captions for 1 image", [win.pairs[1].image_path])
    win.undo_last_operation()
    assert not (win._test_data / "i1.txt").exists()
    win.redo_last_operation()
    assert (win._test_data / "i1.txt").read_text() == "ai wrote this"


def test_csv_rows_round_trip_for_undo(win, monkeypatch):
    csv_path = win._test_data / "captions.csv"
    csv_path.write_text("filename,caption\ni0.png,a\ni1.png,b\n")
    monkeypatch.setattr(type(win), "_effective_caption_mode", lambda self: "csv")
    win.csv_path = str(csv_path)
    taken = win._take_csv_rows(["i1.png", "missing.png"])
    assert taken == {"i1.png": "b"} and "i1.png" not in csv_path.read_text() and "i0.png" in csv_path.read_text()
    win._put_csv_rows(taken)
    assert "i1.png" in csv_path.read_text()


# ---- thumbnails, history, event filter -----------------------------------------------------------------------
def test_thumbnail_icons_survive_adding_a_file(win):
    from PySide6.QtGui import QIcon, QPixmap
    model = win.thumbnail_model
    model.icons.clear()
    model._icon_bytes.clear()
    pixmap = QPixmap(8, 8)
    pixmap.fill(QColor("red"))
    model._remember_icon(0, QIcon(pixmap), 64)
    old = [p for p in win.pairs]
    kept = {str(p.image_path) for p in old}
    model.set_pairs(old[1:] + old[:1], win._thumbnail_generation, {}, keep_icons_for=kept)   # order changed: icon follows its image
    assert list(model.icons) == [2]
    model.set_pairs(old, win._thumbnail_generation, {}, keep_icons_for=kept - {str(old[0].image_path)})
    assert not model.icons                                                                    # a changed image is reloaded


def test_dataset_history_lists_every_event(win):
    from app.dialogs import DatasetHistoryDialog
    history = win._image_history_for(win._test_data)
    history.record([("rename", "a.png", "b.png", "s1", "s1", ""), ("scale", "c.png", "c.png", "s2", "s3", "512x512")])
    assert [e[1] for e in history.recent_events()] == ["scale", "rename"]                     # newest first
    dialog = DatasetHistoryDialog(win, win._test_data)
    assert dialog.table.rowCount() == 2 and "a.png → b.png" in dialog.table.item(1, 2).text()
    dialog.close()


def test_event_filter_ignores_events_it_cannot_read(win):
    class Broken:
        def type(self):
            raise RuntimeError("Internal C++ object already deleted")
    assert win.eventFilter(win, Broken()) is False


def test_legacy_originals_notice_is_one_time_and_deletes_nothing(win):
    folder = win._test_data / ".originals"
    folder.mkdir()
    (folder / "i0_backup_2.png").write_bytes(b"x")
    win._legacy_originals_seen.clear()
    before = len(win.notifications.notes)
    win._notify_legacy_originals(win._test_data)
    win._notify_legacy_originals(win._test_data)
    assert len(win.notifications.notes) == before + 1 and (folder / "i0_backup_2.png").exists()


def test_startup_with_saved_transparency_and_image_tint(qapp):
    """Regression: 2.14.0 crashed at launch (``no attribute 'image_label'``) for anyone whose saved
    settings already had a see-through window and the tint taken from the image."""
    from PySide6.QtCore import QSettings
    from app.main_window import ImageTextEditor
    settings = QSettings("DatasetStudio", "DatasetStudio")
    keys = ("ui/window_opacity", "ui/frost_tint_mode", "ui/blur_background")
    saved = {k: settings.value(k) for k in keys}
    try:
        settings.setValue("ui/window_opacity", 70)
        settings.setValue("ui/frost_tint_mode", "image")
        settings.setValue("ui/blur_background", True)
        window = ImageTextEditor()
        assert window.blur_opacity == 70
        window.close()
        window.deleteLater()
    finally:
        for key, value in saved.items():
            settings.remove(key) if value is None else settings.setValue(key, value)


def test_popup_keeps_its_bottom_edge_when_it_gets_shorter(win):
    """2.14.12: after a job finished the popup shrank but its top stayed put, so it floated above the bar."""
    win.show()
    bar = win.notification_bar
    tasks = [win.notifications.start_task(f"Job {i}", total=3) for i in range(4)]
    for i in range(6):
        win.notifications.post(f"message {i}")
    bar.toggle_popup()
    popup = bar.popup
    popup.refresh()
    bottom_before = popup.y() + popup.height()
    height_before = popup.height()
    for task in tasks:
        win.notifications.finish_task(task, "", "done")
    popup.refresh()
    assert popup.height() < height_before                 # it really got shorter
    assert popup.y() + popup.height() == bottom_before    # and the bottom edge did not move
    popup.close()
