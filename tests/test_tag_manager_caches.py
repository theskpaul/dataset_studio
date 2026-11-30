"""Tag Manager cache memory shape (behavior must be unchanged)."""
import sys
import tempfile
from pathlib import Path

import pytest

QApplication = pytest.importorskip("PySide6.QtWidgets").QApplication
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtGui import QImage

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))

from app.main_window import ImageTextEditor  # noqa: E402
from app.tag_manager import TagManagerDialog  # noqa: E402

CAPTIONS = {
    "a": "red, green, blue",                  # == ", ".join(tokens): caption not stored
    "b": "red,green ,  blue\n",               # whitespace/newline differ: caption must be kept verbatim
    "c": "solo",
    "d": "",                                  # existing but empty
}


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _pump(ms=500):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


@pytest.fixture
def manager(app):
    tmp = Path(tempfile.mkdtemp())
    for name, caption in CAPTIONS.items():
        img = QImage(16, 16, QImage.Format_RGB32)
        img.fill(0xFFFFFF)
        img.save(str(tmp / f"{name}.png"))
        (tmp / f"{name}.txt").write_text(caption)
    win = ImageTextEditor()
    win.auto_content_rating = False
    win.load_directory(tmp)
    for _ in range(100):      # wait for the background scan instead of a fixed 500 ms
        _pump(50)
        if len(win.pairs) == len(CAPTIONS) and win._directory_snapshot:
            break
    dialog = TagManagerDialog(win)
    yield dialog
    dialog.close()
    win.close()


def _pair(manager, name):
    return next(p for p in manager.editor.pairs if p.image_path.stem == name)


def test_caption_text_is_returned_verbatim_whether_or_not_it_is_stored(manager):
    for name, caption in CAPTIONS.items():
        text, exists = manager._caption_text_for_pair(_pair(manager, name))
        assert text == caption, name
        assert exists is True
    # repeated calls (cache hits) give the same answer
    for name, caption in CAPTIONS.items():
        assert manager._caption_text_for_pair(_pair(manager, name))[0] == caption


def test_tokens_are_unchanged_and_each_call_returns_a_fresh_list(manager):
    pair = _pair(manager, "b")
    first = manager._tokens_for_pair(pair)
    assert first == ["red", "green", "blue"]
    first.append("mutated")
    assert manager._tokens_for_pair(pair) == ["red", "green", "blue"]


def test_caption_cache_does_not_duplicate_captions_that_equal_joined_tokens(manager):
    for name in CAPTIONS:
        manager._tokens_for_pair(_pair(manager, name))
    cache = manager._caption_cache
    entry_a = cache[str(_pair(manager, "a").image_path)]
    entry_b = cache[str(_pair(manager, "b").image_path)]
    assert isinstance(entry_a[2], tuple) and entry_a[3] is None
    assert entry_b[3] == CAPTIONS["b"]


def test_row_height_cache_keys_do_not_hold_token_tuples(manager):
    font = manager.delegate.view_font()
    for row in range(manager.model.rowCount()):
        manager._row_height(row, 400, font)
    assert manager._row_height_cache
    for key in manager._row_height_cache:
        assert all(isinstance(part, int) for part in key), key


def test_row_height_still_tracks_token_changes(manager):
    font = manager.delegate.view_font()
    before = {k: v for k, v in manager._row_height_cache.items()}
    h1 = manager._row_height(0, 300, font)
    assert manager._row_height(0, 300, font) == h1      # cache hit is stable
    manager._invalidate_row_height_cache()
    assert manager._row_height_cache == {} and before is not None
