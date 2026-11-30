"""A one-line hook so the window build can tell the launch screen where it is.

``main.py`` installs the splash's ``advance`` function here before it builds the window and removes
it afterwards. Outside start-up nothing is installed, so ``step`` does nothing.

The hook only repaints the splash. It never runs the event loop, so no timer or queued call of the
half-built window can fire early.
"""
from __future__ import annotations

_hook = None


def set_hook(hook) -> None:
    global _hook
    _hook = hook


def step(message: str | None = None, fraction: float | None = None) -> None:
    hook = _hook
    if hook is None:
        return
    try:
        hook(message, fraction)
    except Exception:          # a launch screen must never stop the app from starting
        pass
