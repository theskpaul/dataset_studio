"""2.13.25: bounded thumbnail loading at every strip width; debounced, cached Browse search."""
import os
import sys
from pathlib import Path

import pytest

QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QModelIndex, QTimer  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))

N = 120


def _pump(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


@pytest.fixture()
def win(tmp_path):
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from app import memory
    from app.main_window import ImageTextEditor
    data = tmp_path / "ds"
    data.mkdir()
    image = QImage(8, 8, QImage.Format_RGB32)
    for i in range(N):
        image.fill(QColor(i * 2 % 255, 5, 5))
        image.save(str(data / f"img{i:03d}.png"))
        if i % 3:                                   # every third image stays untagged
            (data / f"img{i:03d}.txt").write_text(f"Cat{i}, Dog" if i % 2 else f"bird{i}")
    editor = ImageTextEditor()
    editor.auto_content_rating = False
    editor.resize(1400, 900)
    editor.show()
    editor.load_directory(str(data))
    for _ in range(100):
        _pump()
        if len(editor.pairs) == N and editor._directory_snapshot:
            break
    editor._test_data = data
    yield editor
    editor._cancel_directory_scan(wait=True)
    editor.close()
    editor.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    if memory._timer is not None:
        memory._timer.stop()


# ---- item 3: thumbnail strip ------------------------------------------------

def _requests(win):
    calls = []
    win.thumbnail_model.request_thumbnail = lambda index: calls.append(index)
    win._schedule_visible_thumbnail_loads()
    return calls


def test_strip_requests_stay_small_at_every_width(win):
    for width in list(range(700, 2101, 13)) + [1402, 1636, 1857, 2091]:
        win.resize(width, 900)
        _pump(10)
        assert len(_requests(win)) < 60, width


def test_failed_right_edge_probe_never_loads_to_the_end(win, monkeypatch):
    real = win.thumbnails.indexAt
    right_edge = win.thumbnails.viewport().width() // 2
    monkeypatch.setattr(win.thumbnails, "indexAt", lambda p: real(p) if p.x() < right_edge else QModelIndex())
    calls = _requests(win)
    assert 0 < len(calls) < 60 and len(calls) < N


def test_every_probe_failing_still_loads_a_bounded_window_from_the_start(win, monkeypatch):
    monkeypatch.setattr(win.thumbnails, "indexAt", lambda p: QModelIndex())
    calls = _requests(win)
    assert 0 < len(calls) < 60 and 0 in calls


def test_hard_cap_per_call(win, monkeypatch):
    monkeypatch.setattr(type(win), "THUMBNAIL_MAX_REQUESTS", 7)
    monkeypatch.setattr(win.thumbnails, "indexAt", lambda p: QModelIndex())
    assert len(_requests(win)) <= 7


def test_visible_items_are_still_requested(win):
    win.resize(1400, 900)
    _pump(30)
    calls = _requests(win)
    assert {0, 1, 2, 3} <= set(calls)


# ---- item 4: Browse search --------------------------------------------------

@pytest.fixture()
def browse(win):
    from app.ui.gallery.browse import BrowseDialog
    dialog = BrowseDialog(win, win.pairs, 0)
    dialog.show()
    _pump(100)
    yield dialog
    dialog.close()
    dialog.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


def _visible(dialog):
    return [dialog.model.pair_index_for_row(r) for r in range(dialog.model.rowCount())]


def _wait_for_debounce(dialog):
    _pump(dialog.SEARCH_DEBOUNCE_MS + 150)


def test_rapid_typing_causes_one_filter_pass(browse, monkeypatch):
    passes = []
    real = browse._apply_filter
    monkeypatch.setattr(browse, "_apply_filter", lambda: passes.append(1) or real())
    browse._search_timer.timeout.disconnect()
    browse._search_timer.timeout.connect(browse._apply_filter)
    for text in ("c", "ca", "cat", "cat1"):
        browse.search_edit.setText(text)
    assert passes == []                              # nothing runs while typing
    _wait_for_debounce(browse)
    assert len(passes) == 1


def test_filter_combo_is_not_debounced(browse, monkeypatch):
    passes = []
    real = browse._apply_filter
    monkeypatch.setattr(browse, "_apply_filter", lambda: passes.append(1) or real())
    browse.filter_combo.currentIndexChanged.disconnect()
    browse.filter_combo.currentIndexChanged.connect(browse._apply_filter)
    browse.filter_combo.setCurrentIndex(browse.filter_combo.findData("untagged"))
    assert passes == [1]


def test_results_match_the_previous_behaviour(browse, win):
    def expected(query, mode):
        out = []
        for i, pair in enumerate(win.pairs):
            caption, exists = win._caption_for_pair(pair)
            if query and not (query in pair.image_path.name.casefold() or query in caption.casefold()):
                continue
            if mode == "tagged" and not exists or mode == "untagged" and exists:
                continue
            out.append(i)
        return out

    for query, mode in (("", "all"), ("img01", "all"), ("cat", "all"), ("BIRD", "all"), ("dog", "tagged"),
                        ("", "tagged"), ("", "untagged"), ("img0", "untagged"), ("nomatch", "all")):
        browse.search_edit.setText(query)
        browse.filter_combo.setCurrentIndex(browse.filter_combo.findData(mode))
        browse._apply_filter()
        assert _visible(browse) == expected(query.casefold(), mode), (query, mode)


def test_captions_are_read_once_and_only_re_read_when_they_change(browse, win, monkeypatch):
    browse._apply_filter()
    reads = []
    real = win._caption_for_pair
    monkeypatch.setattr(win, "_caption_for_pair", lambda pair: reads.append(pair.image_path.name) or real(pair))
    browse.search_edit.setText("cat")
    browse._apply_filter()
    first_pass = len(reads)
    reads.clear()
    for text in ("cat1", "cat13", "dog"):
        browse.search_edit.setText(text)
        browse._apply_filter()
    assert reads == [] and first_pass <= N
    changed = win.pairs[5]                                 # edit one caption behind the dialog's back
    stat = changed.text_path.stat()
    changed.text_path.write_text("brand new caption text")
    os.utime(changed.text_path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 7_000_000))
    browse.search_edit.setText("brand")
    browse._apply_filter()
    assert reads == [changed.image_path.name]
    assert 5 in _visible(browse)


def test_dataset_change_drops_the_caption_index(browse, win):
    browse.search_edit.setText("cat")
    browse._apply_filter()
    old_zero = browse._caption_index[0]
    win.pairs = list(reversed(win.pairs))                  # a reload that reorders the pairs
    browse._dataset_changed(win._test_data)
    new_zero_caption, _ = win._caption_for_pair(win.pairs[0])
    assert browse._caption_index[0][1] == new_zero_caption.casefold() != old_zero[1]
