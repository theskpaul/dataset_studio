"""2.16.1: download figures stay right and visible, and the progress bar paints itself in the theme colours."""
import os
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from app.download_progress import DownloadProgress, progress_bar_class  # noqa: E402


def _collect():
    seen = []
    return seen, lambda text, fraction: seen.append((text, fraction))


def test_transfer_bar_is_not_added_to_the_real_one():
    seen, report = _collect()
    p = DownloadProgress(report, "model")
    p.update(1, 0, 1000, "B", "Reconstructing (incomplete total...)")
    p.update(2, 500, 625, "B", "Downloading bytes")          # made-up total, 1.25 x n
    p.update(1, 500, 1000, "B", "Reconstructing (incomplete total...)")
    text, fraction = seen[-1]
    assert fraction == 0.5 and "500 KB of 1000 KB" not in text or "of 1000" in text
    assert "1250" not in text and "of 1.2" not in text


def test_bytes_arriving_before_the_total_is_known_are_shown():
    seen, report = _collect()
    p = DownloadProgress(report, "model")
    p.update(2, 3 * 1024 ** 2, 0, "B", "Downloading bytes")
    text, fraction = seen[-1]
    assert fraction < 0 and "3 MB so far" in text


def test_threads_never_drop_reports():
    seen, report = _collect()
    p = DownloadProgress(report, "model")

    def work(i):
        for n in range(300):
            p.update(i * 1000 + n, n, 300, "B", "file")
    threads = [threading.Thread(target=work, args=(i,)) for i in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(seen) == 8 * 300


def test_hub_style_bars_report_sizes_through_total_assignment_and_refresh():
    pytest.importorskip("huggingface_hub")
    from huggingface_hub.utils import tqdm as hf_tqdm  # noqa: F401
    seen, report = _collect()
    cls = progress_bar_class(DownloadProgress(report, "model"))
    reconstruct = cls(total=0, initial=0, unit="B", unit_scale=True, desc="Reconstructing (incomplete total...)", file=__import__("io").StringIO())
    reconstruct.total = (reconstruct.total or 0) + 4 * 1024 ** 2    # what snapshot_download does for each file
    reconstruct.refresh()
    assert "0%" in seen[-1][0] and "4 MB" in seen[-1][0]
    reconstruct.update(1024 ** 2)
    assert seen[-1][1] == 0.25 and "(1 MB of 4 MB)" in seen[-1][0]


def test_bars_switched_off_by_the_hub_still_report():
    pytest.importorskip("huggingface_hub")
    seen, report = _collect()
    cls = progress_bar_class(DownloadProgress(report, "model"))
    bar = cls(total=2 * 1024 ** 2, unit="B", unit_scale=True, desc="x", disable=True)
    bar.update(1024 ** 2)
    assert seen[-1][1] == 0.5 and "1 MB of 2 MB" in seen[-1][0]


def test_headline_keeps_the_figures():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from app.notifications import NotificationCenter
    center = NotificationCenter()
    task = center.start_task("AI captions for untagged images", cancel=lambda: None, total=5)
    center.set_task_phase(task, "Downloading Florence-2 base model 25% (939 MB of 3.78 GB)", 0.25)
    assert center.headline(short=True).endswith("Downloading 25% (939 MB of 3.78 GB)")
    assert "Florence" in task.summary()                       # the full text is still in the pop-up


def test_progress_bar_follows_palette_and_animates_only_when_needed(monkeypatch):
    pytest.importorskip("PySide6")
    from PySide6.QtGui import QColor, QPalette
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    monkeypatch.delenv("DATASET_STUDIO_NO_MOTION", raising=False)
    from app.ui.themed_progress import ThemedProgressBar
    bar = ThemedProgressBar()
    bar.setTextVisible(False)
    bar.resize(120, 10)
    bar.setRange(0, 1000)
    bar.setValue(500)
    for window, text in ((QColor("#202124"), QColor("#eeeeee")), (QColor("#f4f4f4"), QColor("#202020"))):
        pal = QPalette()
        pal.setColor(QPalette.Window, window)
        pal.setColor(QPalette.WindowText, text)
        pal.setColor(QPalette.Highlight, QColor("#3daee9"))
        bar.setPalette(pal)
        image = bar.grab().toImage()
        left, right = QColor(image.pixel(10, 5)), QColor(image.pixel(110, 5))
        assert left != right                                   # done part and track are different colours
        assert right != window                                  # the track can be told from the window
    assert not bar._timer.isActive()
    bar.show()
    bar.setRange(0, 0)
    assert bar._timer.isActive()
    first = bar.grab().toImage()
    import time
    time.sleep(0.5)
    assert bar.grab().toImage() != first                       # the busy piece moved
    bar.hide()
    assert not bar._timer.isActive()
    bar.setRange(0, 100)
    bar.show()
    assert not bar._timer.isActive()
