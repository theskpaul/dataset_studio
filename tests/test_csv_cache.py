"""2.13.23: CSV caption cache, Auto-mode decision cache, batched CSV saves, visible caption source."""
import csv
import os
import sys
from pathlib import Path

import pytest

QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QTimer  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))

N = 30


def _pump(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def _write_csv(path, rows, header=("filename", "caption")):
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)


def _load(win, data, count):
    win.load_directory(str(data))
    for _ in range(100):
        _pump()
        if len(win.pairs) == count and win._directory_snapshot:
            break
    assert len(win.pairs) == count


def _make_dataset(root, with_csv=True):
    data = root / "ds"
    data.mkdir()
    image = QImage(8, 8, QImage.Format_RGB32)
    for i in range(N):
        image.fill(QColor(i * 7 % 255, 5, 5))
        image.save(str(data / f"img{i:03d}.png"))
        (data / f"img{i:03d}.txt").write_text(f"txt{i}")
    if with_csv:
        _write_csv(data / "captions.csv", [(f"img{i:03d}.png", f"csv{i}") for i in range(N)])
    return data


@pytest.fixture()
def make_win(tmp_path):
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from app import memory
    from app.main_window import ImageTextEditor
    made = []

    def build(with_csv=True):
        data = _make_dataset(tmp_path, with_csv)
        win = ImageTextEditor()
        win.auto_content_rating = False
        win.resize(1100, 800)
        win.show()
        _load(win, data, N)
        made.append(win)
        return win, data

    yield build
    for win in made:
        if hasattr(win, "_cancel_directory_scan"):
            win._cancel_directory_scan(wait=True)
        win.close()
        win.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    if memory._timer is not None:
        memory._timer.stop()


@pytest.fixture()
def parses(monkeypatch):
    from app.main_window import ImageTextEditor
    real = ImageTextEditor._parse_csv
    counter = {"n": 0}

    def counting(path):
        counter["n"] += 1
        return real(path)

    monkeypatch.setattr(ImageTextEditor, "_parse_csv", staticmethod(counting))
    return counter


# ---- parse cache ------------------------------------------------------------

def test_many_lookups_parse_the_csv_once(make_win, parses):
    win, _ = make_win()
    assert win._effective_caption_mode() == "csv"
    parses["n"] = 0
    for _ in range(5):
        for pair in win.pairs:
            win._caption_for_pair(pair)
    assert parses["n"] <= 1
    assert win._caption_for_pair(win.pairs[3]) == ("csv3", True)
    assert win._caption_for_pair(type(win.pairs[0])(win.pairs[0].image_path.with_name("zzz.png"),
                                                    win.pairs[0].text_path)) == ("", False)


def test_own_save_updates_the_cache_without_reparsing(make_win, parses):
    win, data = make_win()
    win._caption_for_pair(win.pairs[0])
    parses["n"] = 0
    win._save_caption(win.pairs[2], "  saved by app  ")
    assert win._caption_for_pair(win.pairs[2]) == ("saved by app", True)
    assert parses["n"] == 0
    with open(data / "captions.csv", newline="", encoding="utf-8") as handle:
        assert {r["filename"]: r["caption"] for r in csv.DictReader(handle)}["img002.png"] == "saved by app"


def test_external_edit_is_seen_even_when_size_is_unchanged(make_win):
    win, data = make_win()
    assert win._caption_for_pair(win.pairs[0]) == ("csv0", True)
    path = data / "captions.csv"
    stat = path.stat()
    path.write_bytes(path.read_bytes().replace(b"csv0\r", b"xxx0\r", 1))  # same length
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000))
    assert path.stat().st_size == stat.st_size
    assert win._caption_for_pair(win.pairs[0]) == ("xxx0", True)
    _write_csv(path, [("img000.png", "a much longer replacement caption")])
    assert win._caption_for_pair(win.pairs[0]) == ("a much longer replacement caption", True)


def test_mutating_the_returned_mapping_never_corrupts_the_cache(make_win):
    win, _ = make_win()
    mapping, fields = win._load_csv_mapping()
    mapping["img000.png"] = "scribbled"
    mapping["extra.png"] = "extra"
    again, _ = win._load_csv_mapping()
    assert again["img000.png"] == "csv0" and "extra.png" not in again
    assert win._caption_for_pair(win.pairs[0]) == ("csv0", True) and fields == ("filename", "caption")


def test_missing_file_and_bad_header_behave_as_before(make_win):
    win, data = make_win()
    path = data / "captions.csv"
    _write_csv(path, [("img000.png", "x")], header=("foo", "bar"))
    with pytest.raises(ValueError):
        win._caption_for_pair(win.pairs[0])
    with pytest.raises(ValueError):
        win._caption_for_pair(win.pairs[0])      # a failed parse is not cached as success
    win.caption_source_mode = "csv"
    win.csv_path = str(data / "nope.csv")
    assert win._load_csv_mapping() == ({}, None)


# ---- Auto mode --------------------------------------------------------------

def test_auto_mode_stats_the_filesystem_once(make_win, monkeypatch):
    win, _ = make_win()
    win._effective_caption_mode()
    calls = []
    real = Path.is_file
    monkeypatch.setattr(Path, "is_file", lambda self: calls.append(self.name) or real(self))
    for _ in range(300):
        win._effective_caption_mode()
    assert calls == []


def test_auto_mode_flips_when_captions_csv_appears_after_reload(make_win):
    win, data = make_win(with_csv=False)
    assert win._effective_caption_mode() == "txt"
    assert win._caption_for_pair(win.pairs[1]) == ("txt1", True)
    assert "Captions: .txt files" in win.footer_captions.text()
    _write_csv(data / "captions.csv", [(f"img{i:03d}.png", f"csv{i}") for i in range(N)])
    win._load_directory(data)
    assert win._effective_caption_mode() == "csv"
    assert win._caption_for_pair(win.pairs[1]) == ("csv1", True)
    assert "captions.csv (auto)" in win.footer_captions.text()


def test_forced_modes_ignore_the_file_and_are_labelled(make_win):
    win, _ = make_win()
    win.caption_source_mode = "txt"
    assert win._effective_caption_mode() == "txt" and win._caption_for_pair(win.pairs[1]) == ("txt1", True)
    win._update_caption_source_label()
    assert win.footer_captions.text().endswith("Captions: .txt files")
    win.caption_source_mode = "csv"
    win._update_caption_source_label()
    assert win.footer_captions.text().endswith("Captions: captions.csv")
    assert "(auto)" not in win.footer_captions.text()


# ---- batched writes ---------------------------------------------------------

def test_batch_of_saves_writes_the_csv_once(make_win, monkeypatch):
    win, data = make_win()
    import app.windows.mixins.workspace as ws
    writes = []
    real = ws.atomic_write_text
    monkeypatch.setattr(ws, "atomic_write_text", lambda path, content, **kw: writes.append(str(path)) or real(path, content, **kw))
    with win._csv_write_batch():
        for index, pair in enumerate(win.pairs):
            win._save_caption(pair, f"batch {index}")
        assert writes == []
        assert win._caption_for_pair(win.pairs[4]) == ("batch 4", True)   # reads see pending edits
    assert len(writes) == 1
    with open(data / "captions.csv", newline="", encoding="utf-8") as handle:
        rows = {r["filename"]: r["caption"] for r in csv.DictReader(handle)}
    assert len(rows) == N and rows["img029.png"] == "batch 29"


def test_batch_flushes_what_was_applied_when_the_block_raises(make_win):
    win, data = make_win()
    with pytest.raises(RuntimeError):
        with win._csv_write_batch():
            win._save_caption(win.pairs[0], "kept")
            raise RuntimeError("boom")
    assert "kept" in (data / "captions.csv").read_text(encoding="utf-8")
    assert win._csv_batch_depth == 0 and not win._csv_batch_dirty


def test_nested_batches_flush_once_at_the_outermost_exit(make_win, monkeypatch):
    win, _ = make_win()
    import app.windows.mixins.workspace as ws
    writes = []
    real = ws.atomic_write_text
    monkeypatch.setattr(ws, "atomic_write_text", lambda p, c, **kw: writes.append(1) or real(p, c, **kw))
    with win._csv_write_batch():
        with win._csv_write_batch():
            win._save_caption(win.pairs[0], "inner")
        assert writes == []
    assert len(writes) == 1


def test_txt_mode_saves_are_unaffected_by_batching(make_win):
    win, data = make_win(with_csv=False)
    with win._csv_write_batch():
        win._save_caption(win.pairs[0], "plain text caption")
    assert (data / "img000.txt").read_text() == "plain text caption"
    assert not (data / "captions.csv").exists()
