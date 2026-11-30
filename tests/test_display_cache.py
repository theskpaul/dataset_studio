"""Displayed-image cache: correctness first (never show a stale image), then reuse and prefetch."""
import os
import sys
from pathlib import Path

import pytest

QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import QEventLoop, QSize, QTimer  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import app.display_cache as display_cache  # noqa: E402
from app.display_cache import DisplayImageCache, read_scaled_image  # noqa: E402

TARGET = QSize(100, 100)


@pytest.fixture(scope="module")
def qapp():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def _write(path, width=400, height=200, color=0xFF3366FF):
    image = QImage(width, height, QImage.Format_RGB32)
    image.fill(QColor.fromRgba(color))
    assert image.save(str(path))
    return path


def _pump(cache, ms=1500):
    """Wait for background decodes and deliver their queued signals."""
    cache.wait_for_idle(ms)
    loop = QEventLoop()
    QTimer.singleShot(50, loop.quit)
    loop.exec()


def test_read_scaled_image_fits_target_and_reports_source_size(qapp, tmp_path):
    path = _write(tmp_path / "a.png", 400, 200)
    result = read_scaled_image(path, TARGET)
    assert (result.width, result.height) == (400, 200)
    assert (result.image.width(), result.image.height()) == (100, 50)


def test_small_images_are_not_upscaled(qapp, tmp_path):
    path = _write(tmp_path / "small.png", 40, 30)
    result = read_scaled_image(path, TARGET)
    assert (result.image.width(), result.image.height()) == (40, 30)


def test_unreadable_file_returns_null_image_and_is_not_cached(qapp, tmp_path):
    bad = tmp_path / "bad.png"
    bad.write_bytes(b"not an image")
    cache = DisplayImageCache(threads=0)
    result = cache.read(bad, TARGET)
    assert result.image.isNull()
    assert bad not in cache


def test_second_read_is_a_hit_and_skips_decoding(qapp, tmp_path, monkeypatch):
    path = _write(tmp_path / "a.png")
    cache = DisplayImageCache(threads=0)
    calls = []
    real = display_cache.read_scaled_image
    monkeypatch.setattr(display_cache, "read_scaled_image", lambda *a: (calls.append(a), real(*a))[1])
    first = cache.read(path, TARGET)
    second = cache.read(path, TARGET)
    assert len(calls) == 1
    assert second is first
    assert cache.stats["hits"] == 1 and cache.stats["misses"] == 1


def test_modified_file_is_never_served_stale(qapp, tmp_path):
    path = _write(tmp_path / "a.png", 400, 200, 0xFFFF0000)
    cache = DisplayImageCache(threads=0)
    before = cache.read(path, TARGET)
    assert before.image.pixelColor(1, 1).red() == 255
    _write(path, 300, 300, 0xFF0000FF)  # different size on disk
    after = cache.read(path, TARGET)
    assert (after.width, after.height) == (300, 300)
    assert after.image.pixelColor(1, 1).blue() == 255


def test_same_size_rewrite_with_new_mtime_is_detected(qapp, tmp_path):
    path = _write(tmp_path / "a.png", 64, 64, 0xFFFF0000)
    cache = DisplayImageCache(threads=0)
    cache.read(path, TARGET)
    size = path.stat().st_size
    _write(path, 64, 64, 0xFF00FF00)
    if path.stat().st_size != size:
        pytest.skip("rewrite changed the size; covered by the previous test")
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000))
    assert cache.read(path, TARGET).image.pixelColor(1, 1).green() == 255


def test_target_change_replaces_the_single_entry_for_a_path(qapp, tmp_path):
    path = _write(tmp_path / "a.png", 800, 800)
    cache = DisplayImageCache(threads=0)
    small = cache.read(path, QSize(100, 100))
    large = cache.read(path, QSize(400, 400))
    assert small.image.width() == 100 and large.image.width() == 400
    assert len(cache) == 1


def test_byte_budget_evicts_least_recently_used(qapp, tmp_path):
    paths = [_write(tmp_path / f"{i}.png", 200, 200) for i in range(4)]
    one = 200 * 200 * 4
    cache = DisplayImageCache(max_bytes=one * 2 + 10, threads=0)
    target = QSize(200, 200)
    cache.read(paths[0], target)
    cache.read(paths[1], target)
    cache.read(paths[0], target)          # touch 0 so 1 is the oldest
    cache.read(paths[2], target)
    assert paths[0] in cache and paths[2] in cache and paths[1] not in cache
    assert cache.size_bytes <= one * 2 + 10


def test_prefetch_populates_cache_in_background(qapp, tmp_path):
    paths = [_write(tmp_path / f"{i}.png") for i in range(3)]
    cache = DisplayImageCache(threads=1)
    cache.prefetch(paths, TARGET)
    _pump(cache)
    assert all(p in cache for p in paths)
    assert cache.stats["prefetched"] == 3
    before = cache.stats["misses"]
    cache.read(paths[1], TARGET)
    assert cache.stats["misses"] == before and cache.stats["hits"] == 1


def test_prefetch_is_a_noop_without_worker_threads(qapp, tmp_path):
    path = _write(tmp_path / "a.png")
    cache = DisplayImageCache(threads=0)
    cache.prefetch([path], TARGET)
    _pump(cache)
    assert path not in cache


def test_clear_discards_results_that_were_in_flight(qapp, tmp_path):
    path = _write(tmp_path / "a.png")
    cache = DisplayImageCache(threads=1)
    generation = cache._state["generation"]
    result = read_scaled_image(path, TARGET)
    cache.clear()
    cache._on_loaded(str(path), display_cache._file_key(path), TARGET, result, generation)
    assert path not in cache


def test_late_result_for_a_file_that_changed_is_dropped(qapp, tmp_path):
    path = _write(tmp_path / "a.png", 400, 200)
    cache = DisplayImageCache(threads=1)
    stale_key = display_cache._file_key(path)
    result = read_scaled_image(path, TARGET)
    _write(path, 300, 300)
    cache._on_loaded(str(path), stale_key, TARGET, result, cache._state["generation"])
    assert path not in cache


def test_threads_env_override(qapp, monkeypatch):
    monkeypatch.setenv(display_cache.THREADS_ENV, "0")
    assert display_cache.default_prefetch_threads() == 0
    monkeypatch.setenv(display_cache.THREADS_ENV, "3")
    assert display_cache.default_prefetch_threads() == 3
    monkeypatch.setenv(display_cache.THREADS_ENV, "junk")
    assert display_cache.default_prefetch_threads() in (0, 1)


# ---- integration with the main window -----------------------------------------------------
def _pump_ms(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


@pytest.fixture
def window(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv(display_cache.THREADS_ENV, "1")
    from app.main_window import ImageTextEditor

    for i in range(10):
        _write(tmp_path / f"img_{i:02d}.png", 300 + i, 200)
        (tmp_path / f"img_{i:02d}.txt").write_text(f"caption {i}")
    win = ImageTextEditor()
    win.load_directory(tmp_path)
    _pump_ms(1200)
    assert len(win.pairs) == 10
    yield win
    win.close()


def test_selection_prefetches_ahead_and_behind_then_hits(window):
    cache = window.display_cache
    window.select_pair(3)
    _pump(cache)
    for index in (4, 5, 6, 2):
        assert window.pairs[index].image_path in cache, index
    hits = cache.stats["hits"]
    window.select_pair(4)
    assert cache.stats["hits"] == hits + 1
    assert window.image_label.pixmap() is not None and not window.image_label.pixmap().isNull()


def test_prefetch_follows_direction_of_travel(window):
    cache = window.display_cache
    window.select_pair(7)
    _pump(cache)
    cache.clear()
    window.select_pair(6)      # moving backwards
    _pump(cache)
    assert window.pairs[5].image_path in cache and window.pairs[4].image_path in cache and window.pairs[3].image_path in cache


def test_prefetch_respects_the_strip_filter_order(window):
    window.thumbnail_model.set_visible_indices([0, 2, 4, 6, 8])
    cache = window.display_cache
    window.select_pair(2)
    _pump(cache)
    assert window.pairs[4].image_path in cache and window.pairs[6].image_path in cache
    assert window.pairs[3].image_path not in cache


def test_reloading_the_directory_clears_the_cache(window):
    cache = window.display_cache
    window.select_pair(2)
    _pump(cache)
    assert len(cache) > 0
    generation = cache._state["generation"]
    window.reload_directory()
    _pump_ms(1200)
    # clear() bumps the generation; anything in flight before the reload is discarded on arrival
    assert cache._state["generation"] > generation


def test_scaling_an_image_shows_the_new_pixels_not_the_cached_ones(window):
    """An in-place edit followed by a reload must display the new file."""
    path = window.pairs[2].image_path
    window.select_pair(2)
    _pump(window.display_cache)
    _write(path, 128, 128, 0xFF00FF00)
    window.load_directory(path.parent)
    _pump_ms(1200)
    window._select_image_path(path)
    assert "128 × 128" in window.image_metadata_label.text()
