"""2.14.11: the token counter's import of transformers must not pull in torch, and must restore the environment."""
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
pytest.importorskip("PySide6")

from app.workers import tokenizer_loader  # noqa: E402


def test_env_is_set_during_the_import_and_restored_after(monkeypatch):
    monkeypatch.delitem(sys.modules, "torch", raising=False)
    monkeypatch.setenv("USE_TF", "1")
    monkeypatch.delenv("USE_TORCH", raising=False)
    seen = {}
    with tokenizer_loader._without_torch():
        seen = {k: os.environ.get(k) for k in ("USE_TORCH", "USE_TF", "USE_FLAX")}
    assert seen == {"USE_TORCH": "0", "USE_TF": "0", "USE_FLAX": "0"}
    assert "USE_TORCH" not in os.environ and os.environ["USE_TF"] == "1" and "USE_FLAX" not in os.environ


def test_environment_is_restored_even_when_the_import_fails(monkeypatch):
    monkeypatch.delitem(sys.modules, "torch", raising=False)
    monkeypatch.delenv("USE_TORCH", raising=False)
    with pytest.raises(RuntimeError):
        with tokenizer_loader._without_torch():
            raise RuntimeError("boom")
    assert "USE_TORCH" not in os.environ


def test_nothing_changes_when_torch_is_already_loaded(monkeypatch):
    monkeypatch.setitem(sys.modules, "torch", object())
    monkeypatch.delenv("USE_TORCH", raising=False)
    with tokenizer_loader._without_torch():
        assert "USE_TORCH" not in os.environ


def test_typing_does_not_reset_the_style_sheet_when_the_token_state_is_unchanged(tmp_path):
    sys.path.insert(0, str(ROOT / "tests"))
    from PySide6.QtWidgets import QApplication
    import _dialog_factories as F
    QApplication.instance() or QApplication([])
    ctx = F.make_context(str(tmp_path))
    win = ctx.editor
    try:
        calls = []
        real = win.text_edit.setStyleSheet
        win.text_edit.setStyleSheet = lambda sheet: (calls.append(sheet), real(sheet))[1]
        for _ in range(5):
            win._apply_token_state_style("over")
        win._apply_token_state_style("normal")
        win._apply_token_state_style("normal")
        assert len(calls) <= 2            # one for "over", one for going back to normal
    finally:
        F.close_and_drain(win)
