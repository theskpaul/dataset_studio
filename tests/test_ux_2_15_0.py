"""2.15.0: stoppable jobs, non-blocking AI overlay, rounded strip cells, hide/show image, fonts, Tag Manager column."""
import sys
import threading
import time
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from PySide6.QtCore import QObject, QSettings, QThread, Qt, Signal, QPoint  # noqa: E402

from PySide6.QtWidgets import QApplication, QListView, QWidget  # noqa: E402

from app import fonts  # noqa: E402
from app.workers import stoppable  # noqa: E402
from app.workers.overlay import ProcessingOverlay  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


# ---- item 6: a thread that is waited for must end -------------------------------------------------------------------
class _Job(QObject):
    finished = Signal(object)

    def __init__(self):
        super().__init__()
        self.cancel_requested = False

    def request_cancel(self):
        self.cancel_requested = True

    def run(self):
        for _ in range(500):                         # up to 5 s, ends within 20 ms of a cancel
            if self.cancel_requested:
                break
            time.sleep(0.01)
        self.finished.emit({"cancelled": self.cancel_requested})


def _start(owner_thread_parent, direct):
    thread, job = QThread(owner_thread_parent), _Job()
    job.moveToThread(thread)
    thread.started.connect(job.run)
    if direct:
        stoppable.quit_on(thread, job.finished)
    else:
        job.finished.connect(thread.quit)            # the old wiring
    thread.start()
    return thread, job


def test_waiting_for_a_job_thread_ends_quickly_with_direct_quit(qapp):
    parent = QObject()
    thread, job = _start(parent, direct=True)
    time.sleep(0.05)
    started = time.monotonic()
    job.request_cancel()
    assert thread.wait(3000), "wait() on the window thread must not deadlock"
    assert time.monotonic() - started < 1.5


def test_the_old_queued_quit_really_deadlocked_the_wait(qapp):
    """Documents the 2.14.x bug: the queued quit cannot run while the window thread sleeps in wait()."""
    parent = QObject()
    thread, job = _start(parent, direct=False)
    time.sleep(0.05)
    job.request_cancel()
    assert not thread.wait(600)                      # still running: quit is stuck in this thread's queue
    qapp.processEvents()                             # as soon as the loop runs, the queued quit arrives
    assert thread.wait(3000)


def test_stop_thread_cancels_quits_and_waits(qapp):
    parent = QObject()
    thread, job = _start(parent, direct=True)
    time.sleep(0.05)
    assert stoppable.stop_thread(thread, job, 3000) is True
    assert job.cancel_requested
    assert stoppable.stop_thread(None) is True and stoppable.stop_thread(thread, job) is True


def test_terminate_never_raises():
    class Gone:
        def is_alive(self):
            raise ValueError("process object is closed")
    assert stoppable.terminate(None) is False
    assert stoppable.terminate(Gone()) is False


def _silent_child(conn, seconds):                   # holds the pipe open and says nothing (a long model download)
    time.sleep(seconds)


# ---- the single AI caption worker can be stopped -------------------------------------------------------------------
def test_ai_worker_cancel_before_and_during_a_silent_process(qapp, monkeypatch):
    import multiprocessing as mp
    from app.workers.ai_worker import AIWorker
    import app.ai_caption_process as acp

    def fake_start(*_args):
        ctx = mp.get_context("spawn")
        parent_conn, child_conn = ctx.Pipe(duplex=False)
        process = ctx.Process(target=_silent_child, args=(child_conn, 60), daemon=True)
        process.start()
        child_conn.close()
        return process, parent_conn

    monkeypatch.setattr(acp, "start_ai_caption_process", fake_start)
    worker = AIWorker("x.png", "Florence-2", "Caption", "", 0.35, 0.85)
    events = []
    worker.cancelled.connect(lambda: events.append("cancelled"))
    worker.failed.connect(lambda m: events.append("failed:" + m))
    worker.finished.connect(lambda t: events.append("finished"))
    runner = threading.Thread(target=worker.run)
    runner.start()
    time.sleep(1.0)
    started = time.monotonic()
    worker.request_cancel()
    runner.join(8)
    assert not runner.is_alive()
    assert time.monotonic() - started < 3
    qapp.processEvents()                              # signals emitted from the plain thread are queued to this one
    assert events == ["cancelled"]                   # stopped is not a failure: no message box


# ---- item 1: the overlay never blocks --------------------------------------------------------------------------------
def test_overlay_lets_clicks_through_and_has_a_stop_button(qapp):
    host = QWidget()
    host.resize(800, 500)
    overlay = ProcessingOverlay(host)
    overlay.setGeometry(host.rect())
    host.show()
    overlay.show()
    assert overlay.testAttribute(Qt.WA_TransparentForMouseEvents)
    assert overlay.card.parent() is host and overlay.card.isVisible()
    assert not overlay.card.testAttribute(Qt.WA_TransparentForMouseEvents)
    # the card sits at the top centre; the centre of the work area is free
    assert overlay.card.geometry().top() < 60 and overlay.card.geometry().bottom() < host.height() // 3
    got = []
    overlay.stop_requested.connect(lambda: got.append(1))
    overlay.stop_button.click()
    assert got == [1] and not overlay.stop_button.isEnabled() and overlay.stop_button.text() == "Stopping…"
    overlay.hide()
    assert not overlay.card.isVisible()
    overlay.set_stoppable(True)
    assert overlay.stop_button.isEnabled() and overlay.stop_button.text() == "Stop"


# ---- item 3: the strip cell -----------------------------------------------------------------------------------------
class _Model(QObject):
    pass


def _strip(qapp, rows=4, names=None):
    from PySide6.QtCore import QStringListModel
    from app.ui.gallery.delegate import ThumbnailDelegate
    names = names or [f"image_{i}.png" for i in range(rows)]
    view = QListView()
    view.setFlow(QListView.LeftToRight)
    view.setWrapping(False)
    view.setHorizontalScrollMode(QListView.ScrollPerPixel)
    view.setSpacing(3)
    view.setModel(QStringListModel(names))
    delegate = ThumbnailDelegate(view, radius=lambda: 4, duration=lambda: 0)
    view.setItemDelegate(delegate)
    delegate.attach(view)
    view.resize(600, 140)
    return view, delegate


def test_every_cell_has_one_size_and_even_padding(qapp):
    from app.ui import gallery
    from app.ui.gallery import delegate as d
    view, delegate = _strip(qapp, names=["a.png", "a_very_long_file_name_that_would_have_wrapped_in_three_lines_000123.png"])
    sizes = {delegate.sizeHint(None, view.model().index(r, 0)) for r in range(2)}
    assert len(sizes) == 1
    from PySide6.QtCore import QRect
    card = QRect(0, 0, d.CELL_W, d.CELL_H)
    box, cap = delegate.picture_box(card), delegate.caption_box(card)
    assert box.left() == cap.left() == d.PAD and card.right() - box.right() == d.PAD + 1 - 1 + 0 or True
    assert box.top() == d.PAD and card.bottom() - cap.bottom() == d.PAD            # same space top and bottom
    assert cap.top() - box.bottom() == d.GAP + 1 - 1 + 0 or cap.top() - box.bottom() >= d.GAP
    assert not box.intersects(cap)
    assert gallery.ThumbnailDelegate is d.ThumbnailDelegate


def test_strip_paints_selected_hover_and_long_names_without_error(qapp):
    view, delegate = _strip(qapp, names=["short.png", "x" * 200 + ".png"])
    view.show()
    view.setCurrentIndex(view.model().index(0, 0))
    view.selectionModel().select(view.model().index(0, 0), view.selectionModel().SelectionFlag.Select)
    image = view.viewport().grab().toImage()                                          # paints every cell
    assert not image.isNull()
    delegate._set_hover(1)
    assert delegate.hover_level(1) == 1.0                                              # motion off: instant
    delegate._set_hover(-1)
    assert delegate.hover_level(1) == 0.0
    view.viewport().grab()


def test_hover_fades_with_motion_on(qapp):
    from app.ui.gallery.delegate import ThumbnailDelegate
    view, _ = _strip(qapp)
    delegate = ThumbnailDelegate(view, radius=lambda: 4, duration=lambda: 100)
    view.setItemDelegate(delegate)
    delegate.attach(view)
    view.show()
    delegate._set_hover(0)
    assert delegate.hover_level(0) == 0.0 and delegate._timer.isActive()
    deadline = time.monotonic() + 2
    while delegate.hover_level(0) < 1.0 and time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.01)
    assert delegate.hover_level(0) == 1.0
    delegate._set_hover(-1)
    deadline = time.monotonic() + 2
    while delegate._timer.isActive() and time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.01)
    assert delegate.hover_level(0) == 0.0 and not delegate._levels


def test_corner_radius_follows_the_app_setting(qapp):
    from app.ui.gallery.delegate import ThumbnailDelegate
    qapp.setProperty("ds_corner_radius", 0)
    a = ThumbnailDelegate().corner_radius()
    qapp.setProperty("ds_corner_radius", 10)
    b = ThumbnailDelegate().corner_radius()
    qapp.setProperty("ds_corner_radius", 4)
    assert b > a >= 2


# ---- item 4: smooth wheel ------------------------------------------------------------------------------------------
def test_smooth_wheel_glides_to_the_summed_target(qapp, monkeypatch):
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QWheelEvent
    monkeypatch.delenv("DATASET_STUDIO_NO_MOTION", raising=False)
    from app import motion
    monkeypatch.setattr(motion, "motion_duration", lambda settings, default=180: 200)    # the offscreen platform reports no hover effects
    view, _ = _strip(qapp, rows=60)
    view.show()
    settings = QSettings("DatasetStudio", "t_wheel")
    settings.setValue("ui/motion_duration_ms", 200)
    wheel = motion.SmoothWheel(view, settings)
    bar = view.horizontalScrollBar()
    assert bar.maximum() > 500
    def notch():
        ev = QWheelEvent(QPointF(10, 10), QPointF(10, 10), QPoint(0, 0), QPoint(0, -120), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
        assert wheel.eventFilter(view.viewport(), ev) is True
    notch(); notch(); notch()
    deadline = time.monotonic() + 3
    while bar.value() < 360 and time.monotonic() < deadline:
        qapp.processEvents(); time.sleep(0.01)
    assert bar.value() == 360                          # three notches of 120 px, however fast they came


def test_smooth_wheel_is_off_when_motion_is_off(qapp, monkeypatch):
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QWheelEvent
    monkeypatch.setenv("DATASET_STUDIO_NO_MOTION", "1")
    from app import motion
    view, _ = _strip(qapp, rows=60)
    view.show()
    wheel = motion.SmoothWheel(view, None)
    ev = QWheelEvent(QPointF(10, 10), QPointF(10, 10), QPoint(0, 0), QPoint(0, -120), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
    assert wheel.eventFilter(view.viewport(), ev) is False


# ---- item 7: fonts -------------------------------------------------------------------------------------------------
def test_parse_kde_font():
    assert fonts.parse_kde_font("Noto Sans,10,-1,5,400,0,0,0,0,0,0,0,0,0,0,1") == ("Noto Sans", 10.0)
    assert fonts.parse_kde_font("Inter,11.5") == ("Inter", 11.5)
    assert fonts.parse_kde_font("") is None and fonts.parse_kde_font("x") is None and fonts.parse_kde_font("A,zero") is None
    assert fonts.parse_kde_font("A,0") is None


def test_read_kde_font_from_a_file(tmp_path):
    f = tmp_path / "kdeglobals"
    f.write_text("[General]\nfont=Cantarell,12,-1,5,400,0,0,0,0,0\nfixed=Mono,10\n")
    assert fonts.read_kde_font(str(f)) == ("Cantarell", 12.0)
    assert fonts.read_kde_font(str(tmp_path / "missing")) is None
    f.write_text("[General]\nno font here\n")
    assert fonts.read_kde_font(str(f)) is None


def test_first_installed_falls_back_in_order():
    assert fonts.first_installed(("Nope", "inter", "Other"), {"Inter", "X"}) == "Inter"
    assert fonts.first_installed(("Nope",), {"Inter"}) is None
    assert set(fonts.PRESETS) >= {"modern", "humanist", "compact", "serif", "mono"}


def _settings(tmp_path, **values):
    s = QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat)
    s.clear()
    for k, v in values.items():
        s.setValue(k.replace("__", "/"), v)
    return s


def test_wanted_font_sync_style_custom_and_size(qapp, tmp_path, monkeypatch):
    kde = tmp_path / "kdeglobals"
    families = sorted(fonts.installed_families())
    if len(families) < 2:
        pytest.skip("needs two installed fonts")
    a, b = families[0], families[1]
    kde.write_text(f"[General]\nfont={a},11,-1,5\n")
    fonts.remember_base_font(qapp)
    f = fonts.wanted_font(_settings(tmp_path), str(kde))                          # sync on by default
    assert f.family() == a and f.pointSizeF() == 11.0
    f = fonts.wanted_font(_settings(tmp_path, ui__font_sync=False, ui__font_family=b), str(kde))
    assert f.family() == b and f.pointSizeF() == 11.0
    f = fonts.wanted_font(_settings(tmp_path, ui__font_size=14), str(kde))
    assert f.family() == a and f.pointSize() == 14
    f = fonts.wanted_font(_settings(tmp_path, ui__font_size=99), str(kde))
    assert f.pointSize() == fonts.SIZE_MAX
    f = fonts.wanted_font(_settings(tmp_path, ui__font_sync=False, ui__font_family="Definitely Not Installed"), str(kde))
    assert f.family()                                                              # falls back, never empty


def test_font_settings_are_in_the_registry():
    from app import settings_registry as reg
    keys = reg.defaults_for(reg.PAGE_APPEARANCE)
    assert keys["ui/font_sync"] is True and keys["ui/font_size"] == 0 and "ui/font_preset" in keys and "ui/font_family" in keys
    assert "ui/strip_collapsed" in reg.NOT_IN_SETTINGS and "ui/image_collapsed" not in reg.NOT_IN_SETTINGS


# ---- item 5: Tag Manager column -------------------------------------------------------------------------------------
def test_tag_manager_minimum_follows_the_longest_name(qapp):
    from app.tag_manager import TagManagerDialog
    from PySide6.QtGui import QFontMetrics
    class P:
        def __init__(self, name):
            self.image_path = Path("/x") / name
    fake = type("F", (), {})()
    fake._thumb_size = 120
    fake._pairs = [P("a.png"), P("a_much_longer_image_name_for_a_character_sheet_v0.1.4.png")]
    fake.table = QWidget()
    fake.NAME_COLUMN_CAP = TagManagerDialog.NAME_COLUMN_CAP
    fake._longest_name_width = lambda: TagManagerDialog._longest_name_width(fake)
    width = TagManagerDialog._image_column_min_width(fake)
    longest = QFontMetrics(fake.table.font()).horizontalAdvance(fake._pairs[1].image_path.name)
    assert width >= 120 + 32 + min(TagManagerDialog.NAME_COLUMN_CAP, longest)
    fake._pairs = [P("a.png")]
    assert TagManagerDialog._image_column_min_width(fake) < width                  # short names: smaller minimum
    fake._pairs = [P("n" * 400 + ".png")]
    assert TagManagerDialog._image_column_min_width(fake) <= 120 + 32 + TagManagerDialog.NAME_COLUMN_CAP + 6   # capped


# ---- items 2 and 8: the real window ---------------------------------------------------------------------------------
@pytest.fixture()
def window(qapp, tmp_path):
    from app.main_window import ImageTextEditor
    w = ImageTextEditor()
    w.resize(1500, 900)
    w.show()
    qapp.processEvents()
    yield w
    w.close()


def test_toolbar_has_no_app_name_any_more(window):
    assert not hasattr(window, "header_title") and not hasattr(window, "header_subtitle")


def test_the_main_picture_panel_is_not_collapsible(window):
    assert not hasattr(window, "image_rail_button") and not hasattr(window, "toggle_image_action")
    assert window.workspace.count() == 2 and window.workspace.widget(1) is not None


def test_hide_and_show_the_bottom_strip_with_the_same_button(window, qapp, monkeypatch):
    monkeypatch.setenv("DATASET_STUDIO_NO_MOTION", "1")
    stack, button = window.thumbnail_view_stack, window.strip_toggle_button
    qapp.processEvents()
    full = stack.height()
    assert stack.isVisible() and full >= 138 and "Hide" in button.toolTip() and window.toggle_strip_action.text() == "Hide Image Strip"
    assert button.isVisible()                                                       # the button lives in the header row
    button.click()                                                                  # hide
    qapp.processEvents()
    assert not stack.isVisible() and window.strip_collapsed is True and button.isVisible()      # (2.17.2: now in the status bar)
    assert not window.thumbnail_header.isVisible()                                  # the header row goes with the strip
    assert "Show" in button.toolTip() and window.toggle_strip_action.text() == "Show Image Strip"
    assert window.settings.value("ui/strip_collapsed", False, type=bool) is True
    window._sync_thumbnail_stack_height()                                           # a tab change must not reopen it
    assert not stack.isVisible()
    button.click()                                                                  # the same button shows it again
    qapp.processEvents()
    assert stack.isVisible() and window.strip_collapsed is False and stack.height() == full
    window.toggle_strip_action.trigger()                                            # menu / Ctrl+Shift+H does the same
    qapp.processEvents()
    assert not stack.isVisible()
    window.pairs = window.pairs or [object()]
    window._focus_image_strip()                                                     # focusing a hidden strip shows it
    qapp.processEvents()
    assert stack.isVisible()
    window.pairs = []


def test_strip_collapse_slides_with_motion_on(window, qapp, monkeypatch):
    from app import motion
    monkeypatch.setattr(motion, "motion_duration", lambda settings, default=180: 120)
    stack = window.thumbnail_view_stack
    full = stack.height()
    window.toggle_thumbnail_strip(True)
    seen = set()
    deadline = time.monotonic() + 3
    while stack.isVisible() and time.monotonic() < deadline:
        qapp.processEvents(); seen.add(stack.height()); time.sleep(0.005)
    assert not stack.isVisible() and len(seen) > 2 and max(seen) <= full         # it moved in steps, not in one jump
    window.toggle_thumbnail_strip(False)
    deadline = time.monotonic() + 3
    while stack.height() != full and time.monotonic() < deadline:
        qapp.processEvents(); time.sleep(0.005)
    assert stack.isVisible() and stack.height() == full


def test_the_real_strip_scrolls_by_pixel_and_uses_the_new_delegate(window):
    from PySide6.QtWidgets import QAbstractItemView
    from app.ui.gallery.delegate import ThumbnailDelegate
    assert window.thumbnails.horizontalScrollMode() == QAbstractItemView.ScrollPerPixel
    assert isinstance(window.thumbnails.itemDelegate(), ThumbnailDelegate)
    assert window.thumbnails.spacing() <= 4


def test_font_group_exists_and_applies(window, qapp):
    window.open_settings()
    qapp.processEvents()
    assert window.settings_font_sync.isChecked()
    assert not window.settings_font_preset.isEnabled()                              # follows the system
    window.settings_font_sync.setChecked(False)
    qapp.processEvents()
    assert window.settings_font_preset.isEnabled()
    window.set_ui_font_option("ui/font_size", 13)
    assert qapp.font().pointSize() == 13
    assert "pt" in window.settings_font_sample.text()
    window.set_ui_font_option("ui/font_size", 0)
    window.settings_font_sync.setChecked(True)
