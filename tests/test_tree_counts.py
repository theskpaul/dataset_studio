"""2.13.29: sub-folders count as part of a folder's tree (cards and summary), counted off the GUI thread."""
import sys
from pathlib import Path

import pytest

QtWidgets = pytest.importorskip("PySide6.QtWidgets")

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from test_scale_ratio_and_upscale import _pump, win  # noqa: E402,F401
from app.tree_counts import tree_counts  # noqa: E402


def _tree(root):
    for rel, text in (("a.png", "x"), ("a.txt", "cap"), ("b.png", "x"), ("sub/c.jpg", "x"), ("sub/c.txt", "cap"),
                      ("sub/deep/e.png", "x"), ("sub/deep/e.txt", ""), (".hidden/z.png", "x"), ("sub/.dataset_studio/y.png", "x")):
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text) if rel.endswith(".txt") else path.write_bytes(b"x")


def test_counts_include_subfolders_and_skip_hidden_and_reserved(tmp_path):
    _tree(tmp_path)
    counts = tree_counts(tmp_path)
    assert (counts.images, counts.direct_images, counts.folders) == (4, 2, 2)
    assert counts.captions == 3          # a, c and e have a .txt file (an empty one still counts as present here)


def test_a_local_captions_csv_wins_and_symlink_loops_are_not_followed(tmp_path):
    (tmp_path / "one.png").write_bytes(b"x"); (tmp_path / "two.png").write_bytes(b"x")
    (tmp_path / "captions.csv").write_text("filename,caption\none.png,hello\ntwo.png,\nghost.png,boo\n")
    (tmp_path / "loop").symlink_to(tmp_path)
    counts = tree_counts(tmp_path)
    assert (counts.images, counts.captions, counts.folders) == (2, 1, 0)


def test_cancel_stops_the_walk(tmp_path):
    import threading
    _tree(tmp_path)
    event = threading.Event(); event.set()
    assert tree_counts(tmp_path, event) is None


def test_cards_show_tree_totals_after_the_background_count(win):
    data = win._test_data
    _tree(data)
    win._invalidate_tree_counts()
    win._update_directory_navigation_ui()
    for _ in range(60):
        _pump(30)
        card = next((win.directory_cards_layout.itemAt(i).widget() for i in range(win.directory_cards_layout.count())
                     if win.directory_cards_layout.itemAt(i).widget() is not None), None)
        if card is not None and "…" not in card.stat_labels["captions"].text() and "(1 here)" in card.stat_labels["images"].text():
            break
    assert card is not None
    assert card.stat_labels["images"].text() == "🖼 2 images (1 here)"
    assert card.stat_labels["folders"].text() == "📁 1 directories"
    assert "This folder and everything under it: 7 images, 6 captions, 2 directories" in win.directory_tree_label.text()   # 3 fixture + 2 top + 2 below
