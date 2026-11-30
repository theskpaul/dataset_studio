"""2.13.27: image history database, deduplicated originals, no-copy rename, no reload after edits."""
import sys
from pathlib import Path

import pytest

QtWidgets = pytest.importorskip("PySide6.QtWidgets")

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from test_scale_ratio_and_upscale import SIZES, _drive_dialog, _pump, win  # noqa: E402,F401
from app.content_rating import sha256_file  # noqa: E402
from app.image_history import ImageHistory  # noqa: E402


def _originals(data):
    d = data / ".originals"
    return sorted(p.name for p in d.iterdir()) if d.is_dir() else []


def _forbid_reload(win, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("directory was reloaded")
    monkeypatch.setattr(type(win), "_load_directory", boom)
    monkeypatch.setattr(type(win), "load_directory", boom)


def _drive_rename(monkeypatch, find, replace):
    from app.dialogs import BatchRenameDialog
    from PySide6.QtWidgets import QDialog, QMessageBox

    def fake_exec(self):
        self.find_edit.setText(find)
        self.replace_edit.setText(replace)
        return QDialog.Accepted

    monkeypatch.setattr(BatchRenameDialog, "exec", fake_exec)
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.Yes))
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a, **k: QMessageBox.Ok))
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda *a, **k: QMessageBox.Ok))


# ---- the history module itself ---------------------------------------------------------------
def test_identical_content_is_preserved_once(tmp_path):
    history = ImageHistory(tmp_path)
    image = tmp_path / "a.png"
    image.write_bytes(b"pixels-A")
    sha, stored, moved = history.preserve_by_move(image)
    assert moved and stored.read_bytes() == b"pixels-A" and not image.exists()
    for _ in range(5):                                   # same content comes back and is "scaled" again
        image.write_bytes(b"pixels-A")
        _sha, again, moved = history.preserve_by_move(image)
        assert not moved and again == stored and image.exists()   # nothing moved, nothing copied
    assert [p.name for p in (tmp_path / ".originals").iterdir()] == ["a.png"]
    image.write_bytes(b"pixels-B")
    assert history.preserve_by_move(image)[2]            # different content is a new original
    assert len(list((tmp_path / ".originals").iterdir())) == 2


def test_events_are_batched_in_one_transaction_and_wal(tmp_path):
    history = ImageHistory(tmp_path)
    assert history.record([("rename", f"{i}.png", f"x{i}.png", "s", "s", None) for i in range(500)])
    assert len(history.events()) == 500
    mode = history._connect().execute("PRAGMA journal_mode").fetchone()[0]
    assert mode == "wal"
    assert not ImageHistory(tmp_path / "never").db_path.exists()    # lazy: browsing creates nothing


def test_dedupe_dry_run_then_apply(tmp_path):
    history = ImageHistory(tmp_path)
    originals = tmp_path / ".originals"
    originals.mkdir()
    for name in ("1.png", "1_backup_2.png", "1_backup_3.png"):
        (originals / name).write_bytes(b"same")
    (originals / "2.png").write_bytes(b"other")
    assert history.deduplicate_originals(apply=False) == (2, 2, 8)
    assert len(list(originals.iterdir())) == 4            # dry run changed nothing
    assert history.deduplicate_originals(apply=True) == (2, 2, 8)
    assert sorted(p.name for p in originals.iterdir()) == ["1.png", "2.png"]
    assert history.stored_original(sha256_file(originals / "1.png")) == originals / "1.png"


# ---- rename ----------------------------------------------------------------------------------
def test_batch_rename_copies_nothing_skips_matching_and_does_not_reload(win, monkeypatch):
    data = win._test_data
    current = win.pairs[1].image_path
    win.select_pair(1)
    shas = {p.image_path.stem: sha256_file(p.image_path) for p in win.pairs}
    _forbid_reload(win, monkeypatch)
    _drive_rename(monkeypatch, "land", "wide")            # only one image matches the pattern
    win.batch_rename()
    names = sorted(p.name for p in data.glob("*.png"))
    assert names == ["port.png", "sq.png", "wide.png"]
    assert sorted(p.name for p in data.glob("*.txt")) == ["port.txt", "sq.txt", "wide.txt"]
    assert (data / "wide.txt").read_text() == "cap land"
    assert _originals(data) == []                         # a rename never copies
    assert sha256_file(data / "wide.png") == shas["land"]
    events = ImageHistory(data).events()
    assert [(e[0], e[1], e[2]) for e in events] == [("rename", "land.png", "wide.png")]
    # still on the same image; the change-detection baseline is the new state: no reload
    assert win.current_pair.image_path == current
    assert win._directory_snapshot == win._make_directory_snapshot(data)
    win._auto_reload_directory()
    _pump(30)
    assert [p.image_path.name for p in win.pairs] == ["port.png", "sq.png", "wide.png"]   # list re-sorted in place


def test_rename_where_every_name_already_matches_changes_nothing(win, monkeypatch):
    _forbid_reload(win, monkeypatch)
    _drive_rename(monkeypatch, "zzz", "yyy")
    before = {p.name: p.stat().st_mtime_ns for p in win._test_data.iterdir() if p.is_file()}
    win.batch_rename()
    after = {p.name: p.stat().st_mtime_ns for p in win._test_data.iterdir() if p.is_file()}
    assert before == after and not (win._test_data / ".dataset_studio" / "history.db").exists()


def test_single_rename_keeps_rating_and_selection(win, monkeypatch):
    from PySide6.QtWidgets import QInputDialog
    data = win._test_data
    idx = [p.image_path.stem for p in win.pairs].index("sq")
    sha = sha256_file(data / "sq.png")
    win._content_ratings[sha] = {"rating": "suggestive", "confidence": 0.6}
    win.select_pair(idx)
    _forbid_reload(win, monkeypatch)
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("square.png", True)))
    win.rename_current_image()
    assert (data / "square.png").is_file() and (data / "square.txt").read_text() == "cap sq"
    assert win.current_pair.image_path.name == "square.png"
    assert win._content_rating_for_pair(win.current_pair) == ("suggestive", 0.6)
    assert _originals(data) == []


# ---- scale -----------------------------------------------------------------------------------
def test_scale_inherits_rating_stores_original_once_and_leaves_captions_alone(win, monkeypatch):
    data = win._test_data
    old_sha = sha256_file(data / "land.png")
    win._content_ratings[old_sha] = {"rating": "explicit", "confidence": 0.9}
    caption_stamp = (data / "land.txt").stat().st_mtime_ns
    saves = []
    real_save = type(win)._save_content_ratings
    monkeypatch.setattr(type(win), "_save_content_ratings", lambda self: (saves.append(1), real_save(self))[1])
    win.select_pair([p.image_path.stem for p in win.pairs].index("land"))
    _forbid_reload(win, monkeypatch)
    _drive_dialog(monkeypatch, 80, 0)
    win.scale_images()
    from PIL import Image
    with Image.open(data / "land.png") as im:
        assert im.size == (80, 40)
    new_sha = sha256_file(data / "land.png")
    assert new_sha != old_sha
    assert win._content_ratings[new_sha]["rating"] == "explicit"      # same rating as before the edit
    assert win._content_rating_for_pair(win.current_pair)[0] == "explicit"
    assert saves == [1]                                              # one rating write for the whole batch
    assert (data / "land.txt").stat().st_mtime_ns == caption_stamp   # captions are never touched
    assert sorted(p for p in _originals(data) if p.endswith(".txt")) == []
    assert _originals(data) == ["land.png", "sq.png"]                # one original per image that really changed (port already fit)
    kinds = [(e[0], e[3], e[4]) for e in ImageHistory(data).events() if e[1] == "land.png"]
    assert kinds == [("scale", old_sha, new_sha)]
    assert win.current_pair.image_path == data / "land.png"
    assert win._directory_snapshot == win._make_directory_snapshot(data)


def test_scale_skips_images_already_at_the_target_size(win, monkeypatch):
    data = win._test_data
    _forbid_reload(win, monkeypatch)
    _drive_dialog(monkeypatch, 80, 0)
    win.scale_images()
    first = {p.name: p.stat().st_mtime_ns for p in data.glob("*.png")}
    originals_before = _originals(data)
    events_before = len(ImageHistory(data).events())
    win.scale_images([[p.image_path for p in win.pairs].index(data / "land.png")])   # land is already 80x40
    assert {p.name: p.stat().st_mtime_ns for p in data.glob("*.png")} == first
    assert _originals(data) == originals_before
    assert len(ImageHistory(data).events()) == events_before


def test_same_original_scaled_repeatedly_is_not_stored_again(win, monkeypatch):
    data = win._test_data
    original = (data / "sq.png").read_bytes()
    idx = lambda: [p.image_path.stem for p in win.pairs].index("sq")      # noqa: E731
    for _ in range(4):
        (data / "sq.png").write_bytes(original)                            # back to the same 30x30 content
        win._file_digest_cache.clear()
        _drive_dialog(monkeypatch, 60, 0)
        win.scale_images([idx()])
    assert [n for n in _originals(data) if n.startswith("sq")] == ["sq.png"]
