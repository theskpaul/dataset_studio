"""Regression tests for the 2.13.14 performance work.

These pin the *algorithmic* behaviour (how many times Qt calls back into Python,
whether a selection rescans the dataset) rather than wall-clock time, so they
are stable on any machine.
"""
import random
import sys
from pathlib import Path

import pytest

QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))

from app.core import Pair  # noqa: E402
from app.ui.gallery import JustifiedGalleryView, ThumbnailModel  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def _pairs(count):
    return [Pair(Path(f"/data/img_{i:05d}.png"), Path(f"/data/img_{i:05d}.txt")) for i in range(count)]


def _pump(ms=300):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def test_model_row_lookup_is_constant_time_and_follows_filters(app):
    model = ThumbnailModel()
    model.set_pairs(_pairs(50), 1)
    assert model.row_for_pair_index(17) == 17
    model.set_visible_indices([40, 10, 30])
    assert model.row_for_pair_index(10) == 1
    assert model.row_for_pair_index(11) == -1
    model.set_visible_indices(list(range(50)))
    assert model.row_for_pair_index(49) == 49


def test_model_longest_labels_track_prefix_changes(app):
    model = ThumbnailModel()
    pairs = _pairs(20)
    pairs[3] = Pair(Path("/data/a_much_longer_file_name.png"), Path("/data/a_much_longer_file_name.txt"))
    model.set_pairs(pairs, 1)
    assert model.longest_display_names()[0] == "a_much_longer_file_name.png"
    model.update_display_prefix(0, "★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ")
    assert model.longest_display_names()[0].startswith("★")


def test_unchanged_prefix_does_not_emit_data_changed(app):
    model = ThumbnailModel()
    model.set_pairs(_pairs(5), 1, {2: "x "})
    emitted = []
    model.dataChanged.connect(lambda *a: emitted.append(a))
    model.update_display_prefix(2, "x ")
    model.update_display_prefix(1, "")
    assert emitted == []
    model.update_display_prefix(2, "y ")
    assert len(emitted) == 1


@pytest.mark.parametrize("count", [1, 7, 137])
@pytest.mark.parametrize("width", [300, 640, 1100])
def test_gallery_row_span_covers_every_overlapping_cell(app, count, width):
    model = ThumbnailModel()
    model.set_pairs(_pairs(count), 1)
    view = JustifiedGalleryView()
    view.resize(width, 500)
    view.setModel(model)
    view.set_target_height(150)
    rng = random.Random(count * width)
    for _ in range(60):
        top = rng.randint(-50, 3000)
        bottom = top + rng.randint(0, 700)
        first, last = view._row_span_for_y(top, bottom)
        brute = {row for row, rect, _ in view.cell_geometries if rect.bottom() >= top and rect.top() <= bottom}
        covered = {row for row, _, _ in view.cell_geometries[first:last]}
        assert brute <= covered, (count, width, top, bottom)


def test_gallery_index_at_matches_bruteforce(app):
    model = ThumbnailModel()
    model.set_pairs(_pairs(90), 1)
    view = JustifiedGalleryView()
    view.resize(700, 400)
    view.setModel(model)
    view.set_target_height(140)
    rng = random.Random(7)
    for _ in range(200):
        point = view.viewport().rect().center()
        point.setX(rng.randint(0, 699))
        point.setY(rng.randint(0, 399))
        expected = next(
            (row for row, rect, _ in view.cell_geometries if rect.contains(point + view.viewport().rect().topLeft())),
            None,
        )
        index = view.indexAt(point)
        assert (index.row() if index.isValid() else None) == expected


def _make_image(path):
    image = QImage(16, 16, QImage.Format_RGB32)
    image.fill(0xFFFFFF)
    image.save(str(path))


def test_selection_does_not_rescan_captions_and_strip_sizes_once(app, tmp_path):
    from app.main_window import ImageTextEditor

    for i in range(25):
        _make_image(tmp_path / f"img_{i:03d}.png")
        (tmp_path / f"img_{i:03d}.txt").write_text(f"caption {i}")
    window = ImageTextEditor()
    try:
        window.load_directory(tmp_path)
        _pump(1200)
        assert len(window.pairs) == 25
        assert window.thumbnails.uniformItemSizes()

        calls = []
        original = window._start_dataset_stats_refresh
        window._start_dataset_stats_refresh = lambda *a, **k: (calls.append(1), original(*a, **k))[1]
        for index in (3, 9, 14, 20):
            window.select_pair(index)
        assert calls == [], "selecting an image must not restart the dataset-wide caption scan"

        counts = []
        delegate = window.thumbnail_delegate
        original_hint = type(delegate).sizeHint
        delegate.sizeHint = lambda option, index: (counts.append(1), original_hint(delegate, option, index))[1]
        window.thumbnail_model.dataChanged.emit(window.thumbnail_model.index(4, 0), window.thumbnail_model.index(4, 0), [])
        _pump(300)
        assert len(counts) <= 3, f"strip relayout asked Python for {len(counts)} item sizes"
    finally:
        window.close()


def test_stats_read_each_caption_state_without_reading_contents(app, tmp_path, monkeypatch):
    from app.main_window import ImageTextEditor

    for i in range(12):
        _make_image(tmp_path / f"img_{i:03d}.png")
        if i % 2 == 0:
            (tmp_path / f"img_{i:03d}.txt").write_text(f"caption {i}")
    window = ImageTextEditor()
    try:
        window.load_directory(tmp_path)
        _pump(1200)
        reads = []
        original_read = Path.read_text
        monkeypatch.setattr(Path, "read_text", lambda self, *a, **k: (reads.append(self), original_read(self, *a, **k))[1])
        window._start_dataset_stats_refresh()
        _pump(600)
        assert window.footer_stats.text().count("6 tagged") == 1, window.footer_stats.text()
        assert "6 untagged" in window.footer_stats.text()
        assert not [p for p in reads if p.suffix == ".txt"], "stats must not read caption contents"
    finally:
        window.close()


def test_directory_watcher_is_populated_in_batches_and_detects_edits(app, tmp_path):
    from app.main_window import ImageTextEditor

    count = 40
    for i in range(count):
        _make_image(tmp_path / f"img_{i:03d}.png")
        (tmp_path / f"img_{i:03d}.txt").write_text(f"caption {i}")
    window = ImageTextEditor()
    try:
        window._WATCH_BATCH_SIZE = 16
        window.load_directory(tmp_path)
        _pump(1500)
        assert len(window.pairs) == count
        watched = set(window._directory_watcher.files())
        assert len(watched) == count * 2, "every image and existing caption should be watched"
        assert str(tmp_path) in window._directory_watcher.directories()

        # A newer load supersedes a half-finished registration.
        first = window._directory_watcher
        window.reload_directory()
        _pump(1500)
        assert window._directory_watcher is not first
        assert len(window._directory_watcher.files()) == count * 2
    finally:
        window.close()


def _run_task(task, monkeypatch, decoded):
    import app.workers.thumbnails as thumbnails

    real = thumbnails.QImageReader
    monkeypatch.setattr(thumbnails, "QImageReader", lambda *a, **k: (decoded.append(a), real(*a, **k))[1])
    delivered = []
    task.signals.loaded.connect(lambda *a: delivered.append(a))
    task.run()
    return delivered


def _thumb_task(tmp_path, generation=1, state=None, signals=None):
    from app.workers.thumbnails import ThumbnailLoadTask

    path = tmp_path / "t.png"
    _make_image(path)
    return ThumbnailLoadTask(0, generation, path, 32, signals=signals, state=state)


def test_stale_generation_thumbnail_task_skips_decoding(app, tmp_path, monkeypatch):
    decoded = []
    task = _thumb_task(tmp_path, generation=1, state={"generation": 2, "closed": False})
    assert _run_task(task, monkeypatch, decoded) == []
    assert decoded == [], "a task from a reloaded directory must not decode its image"


def test_closed_state_skips_decoding_and_delivery(app, tmp_path, monkeypatch):
    decoded = []
    task = _thumb_task(tmp_path, state={"generation": 1, "closed": True})
    assert _run_task(task, monkeypatch, decoded) == []
    assert decoded == []


def test_current_generation_thumbnail_task_still_delivers(app, tmp_path, monkeypatch):
    decoded = []
    task = _thumb_task(tmp_path, state={"generation": 1, "closed": False})
    delivered = _run_task(task, monkeypatch, decoded)
    assert len(decoded) == 1 and len(delivered) == 1
    assert not delivered[0][3].isNull()


def test_task_survives_its_signals_object_being_deleted(app, tmp_path):
    import shiboken6
    from app.workers.thumbnails import ThumbnailLoadTaskSignals

    signals = ThumbnailLoadTaskSignals()
    task = _thumb_task(tmp_path, state={"generation": 1, "closed": False}, signals=signals)
    shiboken6.delete(signals)
    task.run()  # used to raise "Signal source has been deleted" at shutdown


def test_model_shares_one_signals_object_and_tracks_generation(app):
    model = ThumbnailModel()
    model.set_pairs(_pairs(3), 5)
    assert model._task_state["generation"] == 5
    model.set_pairs(_pairs(3), 6)
    assert model._task_state["generation"] == 6
    assert not model._task_state["closed"]
    model.shutdown()
    assert model._task_state["closed"]
