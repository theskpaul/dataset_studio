"""2.14.15 audit fixes: delayed rating writes, file modes, natural sort, empty model folders, settings compare."""
import os
import sys
from pathlib import Path

import pytest

QtWidgets = pytest.importorskip("PySide6.QtWidgets")

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from test_scale_ratio_and_upscale import _pump, win  # noqa: E402,F401
from app import persistence  # noqa: E402
from app.core import natural_sort_key  # noqa: E402


# ---- content rating: one delayed write instead of one per image -------------------------------
def _count_saves(win, monkeypatch):
    saves = []
    real = type(win)._save_content_ratings
    monkeypatch.setattr(type(win), "_save_content_ratings", lambda self: (saves.append(1), real(self))[1])
    return saves


def test_rating_run_writes_the_registry_once_not_per_image(win, monkeypatch):
    saves = _count_saves(win, monkeypatch)
    for pair in win.pairs:
        win._content_rating_rated(str(pair.image_path), "safe", 0.9)
    assert saves == []                                  # nothing written while the run goes on
    assert len(win._content_ratings) == len({win._cached_sha256(p.image_path) for p in win.pairs})
    win._content_rating_finished({"processed": len(win.pairs), "total": len(win.pairs), "failures": []})
    assert len(saves) == 1                              # one write when the run ends
    assert win._content_ratings_path.is_file()
    win._flush_content_ratings()
    assert len(saves) == 1                              # nothing left to write


def test_waiting_ratings_are_written_before_another_folder_replaces_them(win, monkeypatch, tmp_path):
    first = win._content_ratings_path
    win._content_rating_rated(str(win.pairs[0].image_path), "explicit", 0.8)
    assert not first.is_file()
    other = tmp_path / "other"
    other.mkdir()
    win._load_content_ratings(other)                    # what loading another dataset does first
    assert first.is_file() and "explicit" in first.read_text()
    assert win._content_ratings == {}


def test_waiting_ratings_are_written_on_close(win, monkeypatch):
    win._content_rating_rated(str(win.pairs[0].image_path), "suggestive", 0.7)
    assert not win._content_ratings_path.is_file()
    win._flush_content_ratings()                        # closeEvent calls exactly this before the settings flush
    assert "suggestive" in win._content_ratings_path.read_text()


def test_rated_thumbnails_are_refreshed_in_one_pass(win, monkeypatch):
    refreshed = []
    monkeypatch.setattr(type(win), "_refresh_thumbnail_item", lambda self, index: refreshed.append(index))
    for pair in win.pairs:
        win._content_rating_rated(str(pair.image_path), "safe", 0.9)
    assert refreshed == []
    _pump(win.CONTENT_RATING_REFRESH_DELAY_MS + 200)
    assert sorted(refreshed) == list(range(len(win.pairs)))


# ---- file modes ------------------------------------------------------------------------------
def test_saved_files_keep_their_permissions(tmp_path):
    target = tmp_path / "a.txt"
    persistence.atomic_write_text(target, "one")
    assert (target.stat().st_mode & 0o777) == (0o666 & ~persistence._UMASK)      # not the private 0600
    os.chmod(target, 0o664)
    persistence.atomic_write_text(target, "two")
    assert (target.stat().st_mode & 0o777) == 0o664                              # an existing mode is kept
    blob = tmp_path / "b.bin"
    persistence.atomic_write_bytes(blob, b"x")
    assert (blob.stat().st_mode & 0o777) == (0o666 & ~persistence._UMASK)


# ---- natural sort ----------------------------------------------------------------------------
def test_natural_sort_survives_digit_like_characters():
    names = ["img10", "img2", "img²", "1²", "a1²", "img1", "①"]
    ordered = sorted(names, key=natural_sort_key)                 # used to raise ValueError (int("²"))
    assert ordered.index("img1") < ordered.index("img2") < ordered.index("img10")


# ---- model folders ---------------------------------------------------------------------------
def test_failed_download_leaves_no_empty_model_folder(tmp_path):
    from app.workers.ai_worker import _guarded_download
    empty = tmp_path / "empty-model"
    empty.mkdir()

    def fail(*a, **k):
        raise OSError("no network")

    with pytest.raises(OSError):
        _guarded_download(empty, fail)
    assert not empty.exists()
    partial = tmp_path / "partial-model"
    partial.mkdir()
    (partial / "half.bin").write_bytes(b"1")
    with pytest.raises(OSError):
        _guarded_download(partial, fail)
    assert (partial / "half.bin").exists()                         # a partial download is kept so it can resume
    assert _guarded_download(partial, lambda x: x + 1, 1) == 2


# ---- settings --------------------------------------------------------------------------------
def test_unchanged_numbers_switches_and_lists_are_not_written_again(tmp_path):
    from PySide6.QtCore import QCoreApplication, QSettings
    from app.buffered_settings import BufferedSettings
    QCoreApplication.instance() or QCoreApplication([])
    QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, str(tmp_path))
    first = BufferedSettings("AuditTest", f"A{id(tmp_path)}")
    first.setValue("n", 100)
    first.setValue("b", True)
    first.setValue("l", [1, 2, 3])
    first.setValue("s", "text")
    assert first.flush_pending() == 4
    second = BufferedSettings("AuditTest", f"A{id(tmp_path)}")      # a new session: values come back as text
    second.setValue("n", 100)
    second.setValue("b", True)
    second.setValue("l", [1, 2, 3])
    second.setValue("s", "text")
    assert second.pending_count() == 0
    second.setValue("n", 101)
    second.setValue("n", 100)                                      # changed and changed back: nothing to write
    assert second.pending_count() == 0
    second.setValue("n", 7)
    assert second.pending_count() == 1


# ---- the app-wide event filter and the launcher ----------------------------------------------
def test_event_filter_ignores_event_types_it_does_not_use(win):
    from PySide6.QtCore import QEvent, QObject
    assert QEvent.Paint not in win._FILTERED_EVENT_TYPES
    assert QEvent.MouseMove not in win._FILTERED_EVENT_TYPES
    assert QEvent.Show in win._FILTERED_EVENT_TYPES and QEvent.KeyPress in win._FILTERED_EVENT_TYPES
    assert win.eventFilter(QObject(), QEvent(QEvent.Paint)) is False


def test_launcher_reads_xdg_data_dirs_when_it_runs_not_when_it_is_built():
    text = (ROOT / "package.nix").read_text()
    line = next(l for l in text.splitlines() if l.startswith("export XDG_DATA_DIRS="))
    # inside the here-document an unescaped ${...} is expanded at BUILD time and the build's value is baked in
    assert "\\$XDG_DATA_DIRS" in line and "\\''${XDG_DATA_DIRS" in line
