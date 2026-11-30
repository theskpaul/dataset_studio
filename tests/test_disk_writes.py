"""2.13.20: fewer disk writes (settings coalescing, unchanged captions, snapshot patch)."""
import os
import sys
from pathlib import Path

import pytest

QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))

from app import persistence  # noqa: E402
from app.core import directory_snapshot  # noqa: E402


def _pump(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


# ---- atomic_write_text ------------------------------------------------------

def test_skip_if_unchanged_does_not_touch_file(tmp_path, monkeypatch):
    path = tmp_path / "a.txt"
    persistence.atomic_write_text(path, "hello")
    calls = []
    monkeypatch.setattr(os, "fsync", lambda fd: calls.append(fd))
    before = path.stat().st_ino
    persistence.atomic_write_text(path, "hello", skip_if_unchanged=True)
    assert calls == [] and path.stat().st_ino == before
    persistence.atomic_write_text(path, "hello!", skip_if_unchanged=True)
    assert path.read_text() == "hello!" and calls  # real change still written durably


def test_skip_if_unchanged_creates_missing_and_default_always_writes(tmp_path):
    path = tmp_path / "new.txt"
    persistence.atomic_write_text(path, "", skip_if_unchanged=True)
    assert path.exists() and path.read_text() == ""
    ino = path.stat().st_ino
    persistence.atomic_write_text(path, "")  # default: unconditional rewrite
    assert path.stat().st_ino != ino


# ---- editor-level behaviour -------------------------------------------------

@pytest.fixture()
def editor(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    data = tmp_path / "ds"
    data.mkdir()
    image = QImage(16, 16, QImage.Format_RGB32)
    for i in range(6):
        image.fill(QColor(i * 30, 20, 20))
        image.save(str(data / f"img{i}.png"))
        (data / f"img{i}.txt").write_text(f"tag{i}, a")
    from app.main_window import ImageTextEditor
    win = ImageTextEditor()
    win.auto_content_rating = False
    win.resize(1200, 800)
    win.show()
    win.load_directory(str(data)) if hasattr(win, "load_directory") else win._load_directory(str(data))
    for _ in range(80):
        _pump(50)
        if len(win.pairs) == 6 and win._directory_snapshot:
            break
    win.settings_write_queue.flush()
    yield win, data
    win._cancel_directory_scan(wait=True) if hasattr(win, "_cancel_directory_scan") else None
    win.close()
    from app import memory
    memory._timer.stop()


def test_save_patches_snapshot_without_rescanning(editor, monkeypatch):
    win, data = editor
    import app.core as core
    import app.windows.mixins.workspace as ws
    scans = []
    real = core.scan_directory
    monkeypatch.setattr(core, "scan_directory", lambda *a, **k: scans.append(1) or real(*a, **k))
    monkeypatch.setattr(ws, "directory_snapshot", lambda d: scans.append(1) or real(d)[1])
    win.text_edit.setPlainText("changed, tags")
    win.save_current_text()
    assert scans == []
    assert win._directory_snapshot == directory_snapshot(data)
    assert (data / Path(win.current_pair.image_path).with_suffix(".txt").name).read_text() == "changed, tags"


def test_external_change_after_own_save_is_still_detected(editor):
    win, data = editor
    win.text_edit.setPlainText("mine")
    win.save_current_text()
    other = next(p for p in win.pairs if p.image_path != win.current_pair.image_path)
    other.text_path.write_text("edited elsewhere, longer")
    os.utime(other.text_path, ns=(1, 2_000_000_000))
    assert win._directory_snapshot != directory_snapshot(data)  # nothing swallowed it


def test_patch_falls_back_to_full_scan_when_image_unknown(editor):
    win, data = editor
    win._directory_snapshot = None
    win._patch_directory_snapshot(win.current_pair)
    assert win._directory_snapshot == directory_snapshot(data)


def test_unchanged_caption_save_skips_the_write(editor, monkeypatch):
    win, _ = editor
    win.save_current_text()  # normalizes once
    calls = []
    monkeypatch.setattr(os, "fsync", lambda fd: calls.append(fd))
    win.save_current_text()
    assert calls == []


def test_splitter_drag_coalesces_into_one_settings_write(editor):
    win, _ = editor
    writes = []
    real_set = win.settings.setValue
    win.settings.setValue = lambda k, v: (writes.append(k) if k == "ui/workspace_sizes" else None, real_set(k, v))[1]
    for i in range(30):
        win._workspace_splitter_moved(500 + i, 1)
    assert writes == []  # nothing during the drag
    for _ in range(20):
        _pump(50)
    assert writes == ["ui/workspace_sizes"]


def test_no_direct_settings_sync_in_editor_mixins():
    root = ROOT / "app"
    offenders = []
    for path in list((root / "windows").rglob("*.py")) + [root / "tag_manager.py"]:
        if path.name == "settings.py":  # holds the _settings_changed fallback
            continue
        for n, line in enumerate(path.read_text().splitlines(), 1):
            if ".settings.sync()" in line:
                offenders.append(f"{path.name}:{n}")
    assert offenders == []
