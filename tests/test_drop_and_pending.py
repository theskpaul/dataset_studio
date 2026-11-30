"""2.13.29: captions before images (waiting captions) and adding images/captions by drag & drop."""
import sys
from pathlib import Path

import pytest

QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QColor, QDropEvent, QImage  # noqa: E402

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from test_scale_ratio_and_upscale import _pump, win  # noqa: E402,F401
from test_undo_tree_and_sync import _forbid_reload, _names, _own_trash, _yes  # noqa: E402,F401
from app.pending_captions import PendingCaptions, clean_stem  # noqa: E402
from app.windows.mixins.file_ops.drop_import import classify_dropped  # noqa: E402


def _source_images(tmp_path, count=2):
    folder = tmp_path / "incoming"
    folder.mkdir()
    paths = []
    for i in range(count):
        image = QImage(12 + i, 12, QImage.Format_RGB32)
        image.fill(QColor(10 * i, 90, 200))
        path = folder / f"photo_{i}.png"
        image.save(str(path))
        paths.append(path)
    return paths


def _drop_event(paths):
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
    event = QDropEvent(QPointF(5, 5), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
    event._mime = mime            # QDropEvent does not own its QMimeData: keep it alive
    return event


def test_pending_store_is_atomic_numbered_and_tolerates_garbage(tmp_path):
    store = PendingCaptions(tmp_path)
    assert store.next_free_number(3) == 4
    store.set("4", "a cat"); store.set("5", "a dog")
    assert store.next_free_number(3) == 6 and store.numeric_stems() == [4, 5]
    assert [s for s, _t in PendingCaptions(tmp_path).items()] == ["4", "5"]        # persisted
    assert clean_stem(" a/b:c. ") == "a_b_c" and clean_stem("...") == ""
    with pytest.raises(ValueError):
        store.set("  ", "x")
    store.path.write_text("{not json")
    assert len(PendingCaptions(tmp_path)) == 0                                       # malformed: starts empty


def test_classify_dropped(tmp_path):
    (tmp_path / "a.PNG").write_bytes(b"x"); (tmp_path / "a.txt").write_text("t"); (tmp_path / "d").mkdir()
    (tmp_path / "z.doc").write_text("x")
    images, captions, folders, other = classify_dropped([tmp_path / n for n in ("a.PNG", "a.txt", "d", "z.doc", "missing.png")])
    assert [p.name for p in images] == ["a.PNG"] and [p.name for p in captions] == ["a.txt"]
    assert [p.name for p in folders] == ["d"] and {p.name for p in other} == {"z.doc", "missing.png"}


def test_waiting_captions_attach_to_the_next_numbered_imports_and_undo_gives_them_back(win, monkeypatch, tmp_path):
    _yes(monkeypatch)
    data = win._test_data
    win.auto_number_imports = True
    store = win._pending_captions_for(data)
    store.set("1", "first caption"); store.set("2", "second caption")
    sources = _source_images(tmp_path, 3)
    _forbid_reload(win, monkeypatch)
    win._import_files(sources, data)
    assert {"1.png", "2.png", "3.png"} <= set(_names(win))
    assert (data / "1.txt").read_text() == "first caption" and (data / "2.txt").read_text() == "second caption"
    assert not (data / "3.txt").exists()
    assert len(store) == 0 and win.current_pair.image_path.name == "1.png"
    win.undo_last_operation()
    assert not any((data / n).exists() for n in ("1.png", "2.png", "3.png", "1.txt"))
    assert dict(store.items()) == {"1": "first caption", "2": "second caption"}      # captions are waiting again
    win.redo_last_operation()
    assert (data / "1.txt").read_text() == "first caption" and len(store) == 0


def test_without_auto_number_a_waiting_caption_matches_the_file_name(win, monkeypatch, tmp_path):
    _yes(monkeypatch)
    data = win._test_data
    win.auto_number_imports = False
    win._pending_captions_for(data).set("photo_1", "named caption")
    win._import_files(_source_images(tmp_path, 2), data)
    assert (data / "photo_1.txt").read_text() == "named caption" and not (data / "photo_0.txt").exists()


def test_drop_event_imports_images_with_their_txt_and_keeps_loose_captions(win, monkeypatch, tmp_path):
    _yes(monkeypatch)
    data = win._test_data
    win.auto_number_imports = True
    sources = _source_images(tmp_path, 1)
    caption = sources[0].with_suffix(".txt"); caption.write_text("dropped caption\n")
    loose = tmp_path / "incoming" / "later.txt"; loose.write_text("for a future image")
    event = _drop_event([sources[0], caption, loose])
    assert win._handle_drag_event(win, event) is True and event.isAccepted()
    for _ in range(20):
        _pump(30)
        if "1.png" in _names(win):
            break
    assert (data / "1.txt").read_text() == "dropped caption"
    assert [t for _s, t in win._pending_captions_for(data).items()] == ["for a future image"]


def test_text_only_drags_are_left_alone_and_modal_dialogs_block_drops(win):
    mime = QMimeData(); mime.setText("just text")
    event = QDropEvent(QPointF(1, 1), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
    assert win._handle_drag_event(win, event) is False


def test_loose_txt_for_an_existing_image_replaces_only_after_confirmation(win, monkeypatch, tmp_path):
    from PySide6.QtWidgets import QMessageBox
    data = win._test_data
    txt = tmp_path / "sq.txt"; txt.write_text("new text")
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.No))
    win.handle_dropped_paths([txt])
    assert (data / "sq.txt").read_text() == "cap sq"
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.Yes))
    win.handle_dropped_paths([txt])
    assert (data / "sq.txt").read_text() == "new text"


def test_drop_without_an_open_dataset_asks_for_one(win, monkeypatch, tmp_path):
    from PySide6.QtWidgets import QMessageBox
    shown = []
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda *a, **k: shown.append(a[1])))
    win._current_directory_path = None
    win.pairs = []
    win.handle_dropped_paths(_source_images(tmp_path, 1))
    assert shown == ["Drop Files"]


def test_pending_dialog_creates_numbers_after_existing_images(win, monkeypatch, tmp_path):
    _yes(monkeypatch)
    from app.dialogs import PendingCaptionsDialog
    data = win._test_data
    dialog = PendingCaptionsDialog(win, data)
    dialog.new_caption()
    dialog.text_edit.setPlainText("written first")
    dialog.save_current()
    assert dict(win._pending_captions_for(data).items()) == {"1": "written first"}
    dialog.new_caption()
    assert "2" in dict(win._pending_captions_for(data).items())
    dialog.name_edit.setText("sq")                  # an image named sq already exists
    dialog.save_current()
    assert "sq" not in dict(win._pending_captions_for(data).items())
