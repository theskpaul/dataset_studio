"""2.13.29: the CLIP tokenizer loads in a background thread, never on the GUI thread."""
import sys
import threading
from pathlib import Path

import pytest

QtWidgets = pytest.importorskip("PySide6.QtWidgets")

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from test_scale_ratio_and_upscale import _pump, win  # noqa: E402,F401


def _settle(win):
    """Let the load the window starts by itself finish, then reset to "not loaded"."""
    for _ in range(100):
        _pump()
        if win._tokenizer_thread is None:
            break
    win._clip_tokenizer = None
    win._clip_tokenizer_failed = False


class _FakeTokenizer:
    def __call__(self, text, **kwargs):
        return {"input_ids": [0] + [1] * len(text.split()) + [2]}


def test_loader_runs_off_the_gui_thread_and_updates_the_label(win, monkeypatch):
    seen = {}
    gate = threading.Event()

    def fake_load():
        seen["thread"] = threading.current_thread()
        gate.wait(5)
        return _FakeTokenizer()

    import app.workers.tokenizer_loader as loader
    monkeypatch.setattr(loader, "load_clip_tokenizer", fake_load)
    _settle(win)
    win.text_edit.setPlainText("a b c")
    win._start_tokenizer_load()
    assert "loading" in win.token_count_label.text()        # GUI is free while the load is pending
    gate.set()
    for _ in range(100):
        _pump()
        if win._clip_tokenizer is not None:
            break
    assert seen["thread"] is not threading.main_thread()
    assert win.token_count_label.text().startswith("SD1.5 CLIP tokens: 3 / 75")


def test_failed_load_says_unavailable_and_close_waits_for_the_thread(win, monkeypatch):
    import app.workers.tokenizer_loader as loader
    monkeypatch.setattr(loader, "load_clip_tokenizer", lambda: None)
    _settle(win)
    win._start_tokenizer_load()
    assert win._stop_tokenizer_load()                       # shutdown never leaves the thread running
    for _ in range(50):
        _pump()
        if win._clip_tokenizer_failed:
            break
    assert win._clip_tokenizer_failed
    assert win.token_count_label.text().endswith("unavailable")
