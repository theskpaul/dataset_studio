"""Thumbnail cache byte budget and the glibc free-memory trim helper."""
from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest
from PySide6 import QtCore, QtGui, QtWidgets

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import memory  # noqa: E402
from app.core import Pair  # noqa: E402
from app.ui.gallery import ThumbnailModel  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def _pairs(count):
    return [Pair(Path(f"/data/img_{i:05d}.png"), Path(f"/data/img_{i:05d}.txt")) for i in range(count)]


def _model(count, generation=1):
    model = ThumbnailModel()
    model.set_pairs(_pairs(count), generation)
    return model


def _feed(model, index, width, height, generation=1):
    """Deliver a fake decoded thumbnail the way ThumbnailLoadTask would."""
    image = QtGui.QImage(width, height, QtGui.QImage.Format_ARGB32)
    image.fill(0xFF336699)
    model._thumbnail_loaded(index, generation, str(model.pairs[index].image_path), image)
    return image.sizeInBytes()


def _assert_consistent(model):
    assert set(model.icons) == set(model._icon_bytes)
    assert model.cached_icon_bytes == sum(model._icon_bytes.values())


# --- byte-budget eviction ---------------------------------------------------

def test_cache_stays_within_byte_budget_and_keeps_newest(app):
    model = _model(40)
    model.MAX_CACHED_BYTES = 1_000_000      # instance override, class stays intact
    model.MAX_CACHED_THUMBNAILS = 10_000    # count cap must not be what limits us
    per_image = _feed(model, 0, 200, 150)   # 120_000 bytes each
    for index in range(1, 40):
        _feed(model, index, 200, 150)
        assert model.cached_icon_bytes <= model.MAX_CACHED_BYTES
        assert index in model.icons          # newest entry always survives
    assert len(model.icons) == model.MAX_CACHED_BYTES // per_image
    assert 0 not in model.icons              # oldest went first
    _assert_consistent(model)


def test_single_entry_larger_than_budget_is_still_kept(app):
    model = _model(3)
    model.MAX_CACHED_BYTES = 10_000
    _feed(model, 0, 200, 150)
    _feed(model, 1, 200, 150)
    assert list(model.icons) == [1]
    assert model.cached_icon_bytes > model.MAX_CACHED_BYTES
    _assert_consistent(model)


def test_count_cap_still_applies_as_backstop(app):
    model = _model(10)
    model.MAX_CACHED_THUMBNAILS = 4
    for index in range(10):
        _feed(model, index, 8, 8)
    assert list(model.icons) == [6, 7, 8, 9]
    _assert_consistent(model)


def test_recently_viewed_thumbnail_is_evicted_last(app):
    model = _model(10)
    model.MAX_CACHED_BYTES = 3 * 120_000
    for index in range(3):
        _feed(model, index, 200, 150)
    model.data(model.index(0, 0), QtCore.Qt.DecorationRole)   # touch the oldest
    _feed(model, 3, 200, 150)
    assert 0 in model.icons and 1 not in model.icons
    _assert_consistent(model)


def test_reloading_same_index_does_not_double_count(app):
    model = _model(3)
    first = _feed(model, 1, 100, 100)
    _feed(model, 1, 100, 100)
    assert model.cached_icon_bytes == first
    _assert_consistent(model)


def test_clear_thumbnail_and_set_pairs_keep_total_consistent(app):
    model = _model(5)
    for index in range(5):
        _feed(model, index, 50, 50)
    before = model.cached_icon_bytes
    model.clear_thumbnail(2)
    assert model.cached_icon_bytes == before - 50 * 50 * 4
    model.clear_thumbnail(2)                  # idempotent
    model.clear_thumbnail(99)                 # unknown index is harmless
    _assert_consistent(model)
    model.set_pairs(_pairs(5), 2)
    assert model.cached_icon_bytes == 0 and not model.icons and not model._icon_bytes


def test_stale_generation_results_are_not_cached(app):
    model = _model(3, generation=2)
    _feed(model, 0, 50, 50, generation=1)
    assert model.cached_icon_bytes == 0 and not model.icons


def test_default_budget_bounds_browse_sized_thumbnails(app):
    # 2000 landscape thumbnails at Browse's 220px decode size was ~290 MB.
    assert ThumbnailModel.MAX_CACHED_BYTES == 96 * 1024 * 1024
    model = _model(1500)
    for index in range(1500):
        _feed(model, index, 220, 165)         # ~145 KB each
    assert model.cached_icon_bytes <= ThumbnailModel.MAX_CACHED_BYTES
    assert len(model.icons) > 600             # still a generous scrollback
    _assert_consistent(model)


# --- app.memory -------------------------------------------------------------

@pytest.fixture
def fresh_memory(monkeypatch):
    # Earlier tests (any directory load) arm the real module timer; stop it so
    # it cannot fire into this test's fake malloc_trim.
    from shiboken6 import isValid
    if memory._timer is not None and isValid(memory._timer):
        memory._timer.stop()
    monkeypatch.setattr(memory, "_malloc_trim_resolved", False)
    monkeypatch.setattr(memory, "_malloc_trim", None)
    monkeypatch.setattr(memory, "_timer", None)
    monkeypatch.delenv("DATASET_STUDIO_NO_MALLOC_TRIM", raising=False)
    monkeypatch.delenv("DATASET_STUDIO_DEBUG_MEMORY", raising=False)
    return memory


def _install(monkeypatch, func):
    monkeypatch.setattr(memory, "_malloc_trim_resolved", True)
    monkeypatch.setattr(memory, "_malloc_trim", func)


def test_trim_is_a_noop_without_malloc_trim(fresh_memory, monkeypatch):
    _install(monkeypatch, None)
    assert memory.trim_free_memory("x") is False
    memory.trim_free_memory_soon("x")        # must not raise or create a timer
    assert memory._timer is None


def test_trim_never_raises_even_if_malloc_trim_does(fresh_memory, monkeypatch):
    def boom(_arg):
        raise OSError("simulated")
    _install(monkeypatch, boom)
    assert memory.trim_free_memory("x") is False


def test_trim_calls_malloc_trim_with_zero(fresh_memory, monkeypatch):
    calls = []
    _install(monkeypatch, lambda arg: calls.append(arg) or 1)
    assert memory.trim_free_memory() is True
    assert calls == [0]


def test_env_var_disables_trimming(fresh_memory, monkeypatch):
    calls = []
    _install(monkeypatch, lambda arg: calls.append(arg) or 1)
    monkeypatch.setenv("DATASET_STUDIO_NO_MALLOC_TRIM", "1")
    assert memory.trim_free_memory() is False
    memory.trim_free_memory_soon("x")
    assert calls == [] and memory._timer is None


def test_debug_env_logs_rss_to_stderr(fresh_memory, monkeypatch, capsys):
    _install(monkeypatch, lambda arg: 1)
    monkeypatch.setenv("DATASET_STUDIO_DEBUG_MEMORY", "1")
    memory.trim_free_memory("unit test")
    err = capsys.readouterr().err
    if memory.current_rss_mb() is not None:
        assert "unit test" in err and "RSS" in err
    else:
        assert err == ""


def test_trim_soon_is_debounced_and_fires_once(app, fresh_memory, monkeypatch):
    calls = []
    _install(monkeypatch, lambda arg: calls.append(arg) or 1)
    monkeypatch.setattr(memory, "_TRIM_DELAY_MS", 60)
    for _ in range(5):
        memory.trim_free_memory_soon("burst")
    assert calls == []                        # nothing synchronous
    deadline = time.monotonic() + 3
    while not calls and time.monotonic() < deadline:
        QtWidgets.QApplication.processEvents()
        time.sleep(0.01)
    time.sleep(0.15)
    QtWidgets.QApplication.processEvents()
    assert calls == [0]                       # five requests, one trim


def test_trim_soon_without_application_is_a_noop(fresh_memory, monkeypatch):
    _install(monkeypatch, lambda arg: 1)
    monkeypatch.setattr(QtCore.QCoreApplication, "instance", staticmethod(lambda: None))
    memory.trim_free_memory_soon("x")
    assert memory._timer is None


# --- hook sites (source-level, like the other regression tests) -------------

_HOOKS = {
    "app/windows/mixins/navigation.py": 1,
    "app/windows/mixins/embeddings.py": 1,
    "app/windows/mixins/workspace.py": 5,        # health, pre-upload check, tag manager, duplicates, merge
    "app/windows/mixins/dataset/selection.py": 1,
    "app/windows/mixins/file_ops/image_ops.py": 1,
    "app/windows/mixins/file_ops/directory_loading.py": 1,
    "app/dialogs/duplicates.py": 1,
    "app/dialogs/similarity_search.py": 1,
}


@pytest.mark.parametrize("relpath,expected", sorted(_HOOKS.items()))
def test_trim_hook_sites_are_present(relpath, expected):
    source = (ROOT / relpath).read_text(encoding="utf-8")
    assert "import trim_free_memory_soon" in source
    assert source.count("trim_free_memory_soon(\"") == expected
    # every trim call that follows a dialog sits right after its exec()
    lines = source.splitlines()
    for i, line in enumerate(lines):
        if line.strip().startswith("trim_free_memory_soon(\"") and "directory_loading" not in relpath:
            assert "dialog.exec()" in lines[i - 1], f"{relpath}:{i + 1} not directly after dialog.exec()"


# --- debug detail line ------------------------------------------------------

def test_breakdown_is_a_string_and_survives_a_broken_reporter(monkeypatch):
    def boom():
        raise RuntimeError("simulated")
    monkeypatch.setattr(memory, "_reporters", {"bad": boom, "ok": lambda: "x=1"})
    line = memory.memory_breakdown()
    assert isinstance(line, str) and "loaded=" in line
    assert "ok: x=1" in line and "bad" not in line


def test_log_snapshot_prints_only_in_debug_mode(fresh_memory, monkeypatch, capsys):
    memory.log_snapshot("quiet")
    assert capsys.readouterr().err == ""
    monkeypatch.setenv("DATASET_STUDIO_DEBUG_MEMORY", "1")
    memory.log_snapshot("loud")
    err = capsys.readouterr().err
    assert "memory detail" in err and "(loud)" in err


def test_trim_prints_detail_line_in_debug_mode(fresh_memory, monkeypatch, capsys):
    _install(monkeypatch, lambda arg: 1)
    monkeypatch.setenv("DATASET_STUDIO_DEBUG_MEMORY", "1")
    monkeypatch.setattr(memory, "_reporters", {"app": lambda: "pairs=7"})
    memory.trim_free_memory("detail test")
    err = capsys.readouterr().err
    if memory.current_rss_mb() is not None:
        assert "memory detail" in err and "app: pairs=7" in err


def test_editor_reporter_reports_caches_and_holds_only_a_weak_reference(app, monkeypatch):
    import weakref
    from app.main_window import ImageTextEditor
    monkeypatch.setattr(memory, "_reporters", {})
    win = ImageTextEditor()
    report = memory._reporters["app"]
    text = report()
    assert "pairs=0" in text and "display=" in text and "strip=" in text
    # the closure must not keep the editor alive: it holds a weakref, never the window
    cells = [cell.cell_contents for cell in report.__closure__]
    assert any(isinstance(c, weakref.ref) for c in cells)
    assert not any(c is win for c in cells)
    win.close()
