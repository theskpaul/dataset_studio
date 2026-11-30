"""window_effects.ensure_alpha_surface: re-create a not-yet-shown window that has no alpha channel."""
from PySide6.QtGui import QSurfaceFormat

from app import window_effects


class _Handle:
    def __init__(self, alpha):
        self.alpha, self.calls = alpha, []

    def format(self):
        fmt = QSurfaceFormat(); fmt.setAlphaBufferSize(self.alpha); return fmt

    def requestedFormat(self):
        return QSurfaceFormat()

    def destroy(self): self.calls.append("destroy")
    def setFormat(self, fmt): self.calls.append("setFormat"); self._next = fmt.alphaBufferSize()
    def create(self): self.calls.append("create"); self.alpha = self._next


class _Widget:
    def __init__(self, handle, visible=False):
        self._handle, self._visible = handle, visible

    def windowHandle(self): return self._handle
    def isVisible(self): return self._visible


def test_no_native_window_yet_is_left_alone():
    assert window_effects.ensure_alpha_surface(_Widget(None)).startswith("pending")


def test_window_with_alpha_is_not_touched():
    handle = _Handle(8)
    assert window_effects.ensure_alpha_surface(_Widget(handle)) == "ok"
    assert handle.calls == []


def test_hidden_window_without_alpha_is_recreated_with_alpha():
    handle = _Handle(0)
    assert window_effects.ensure_alpha_surface(_Widget(handle)) == "re-created with alpha"
    assert handle.calls == ["destroy", "setFormat", "create"] and handle.alpha == 8


def test_shown_window_is_never_destroyed():
    handle = _Handle(0)
    assert "cannot fix" in window_effects.ensure_alpha_surface(_Widget(handle, visible=True))
    assert handle.calls == []
