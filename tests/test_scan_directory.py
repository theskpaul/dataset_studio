"""scan_directory must match the previous per-file implementation exactly."""
import os
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core import IMAGE_EXTENSIONS, Pair, directory_snapshot, find_pairs, natural_sort_key, scan_directory


def _reference_pairs(directory):
    pairs = []
    for entry in sorted(directory.iterdir(), key=lambda path: natural_sort_key(path.name)):
        if not entry.is_symlink() and entry.is_file() and entry.suffix.lower() in IMAGE_EXTENSIONS:
            pairs.append(Pair(entry, entry.with_suffix(".txt")))
    return pairs


def _reference_snapshot(pairs):
    values = []
    for p in pairs:
        txt = p.text_path
        values.append((p.image_path.name, p.image_path.stat().st_mtime_ns, p.image_path.stat().st_size,
                       txt.exists(), txt.stat().st_mtime_ns if txt.exists() else 0))
    return tuple(sorted(values, key=lambda item: item[0].casefold()))


def _build_tricky_directory(tmp: Path):
    for name in ["img10.png", "img2.png", "IMG3.JPG", "a.tar.png", "B.webp", ".png", "noext", "x.txt", "notes.md"]:
        (tmp / name).write_bytes(b"x" * (len(name) + 1))
    (tmp / "img2.txt").write_text("caption")
    (tmp / "a.tar.txt").write_text("tar caption")
    (tmp / "IMG3.TXT").write_text("wrong case caption")   # not the caption for IMG3.JPG
    (tmp / "sub").mkdir()
    (tmp / "sub" / "inner.png").write_bytes(b"x")
    (tmp / "dir.png").mkdir()                              # a directory named like an image
    os.symlink(tmp / "img2.png", tmp / "link.png")        # symlinked image is excluded
    os.symlink(tmp / "missing.png", tmp / "broken.png")   # broken symlink is excluded


def test_scan_matches_reference_implementation(tmp_path):
    _build_tricky_directory(tmp_path)
    pairs, snapshot = scan_directory(tmp_path)
    expected = _reference_pairs(tmp_path)
    assert pairs == expected
    assert snapshot == _reference_snapshot(expected)
    assert find_pairs(tmp_path) == expected
    assert directory_snapshot(tmp_path) == snapshot
    assert [p.image_path.name for p in pairs] == ["a.tar.png", "B.webp", "img2.png", "IMG3.JPG", "img10.png"]


def test_scan_detects_caption_changes(tmp_path):
    _build_tricky_directory(tmp_path)
    before = directory_snapshot(tmp_path)
    (tmp_path / "img10.txt").write_text("new caption")
    assert directory_snapshot(tmp_path) != before


def test_scan_honours_cancel(tmp_path):
    _build_tricky_directory(tmp_path)
    event = threading.Event()
    event.set()
    assert scan_directory(tmp_path, event) == ([], ())
