"""Settings that are written to disk rarely.

``QSettings`` writes its file on the next pass of the event loop after EVERY ``setValue`` (the old
coalescing queue only delayed an extra ``sync()``; the real write still happened at once). A slider
that sets a value on every tick therefore wrote the file about eight times a second.

``BufferedSettings`` keeps changes in memory and hands them to ``QSettings`` only when ``flush`` is
called: after a quiet period, when the Settings window closes, and when the app closes. Reads see the
pending values at once, so the rest of the app cannot tell the difference.
"""
from __future__ import annotations

from PySide6.QtCore import QSettings

_REMOVED = object()


def _coerce(value, kind):
    if kind is None or value is None:
        return value
    try:
        if kind is bool:
            if isinstance(value, str):
                return value.strip().lower() in ("1", "true", "yes", "on")
            return bool(value)
        if kind is int:
            return int(float(value)) if isinstance(value, str) else int(value)
        if kind is float:
            return float(value)
        if kind is str:
            return str(value)
    except (TypeError, ValueError):
        return value
    return value


def _canonical(value):
    """A form in which a value read back from the settings file equals the Python value that was written.

    The file holds text: ``True`` comes back as ``"true"``, ``100`` as ``"100"``, a list of numbers as a
    list of strings. A plain ``==`` therefore never matched for those, and the "unchanged, do not write"
    shortcut did nothing for numbers, switches and lists. When in doubt the forms differ, which only
    means one harmless extra write, never a lost change.
    """
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, tuple)):
        return [_canonical(item) for item in value]
    if isinstance(value, (int, float, str)):
        return str(value)
    return value


class BufferedSettings(QSettings):
    def __init__(self, *args):
        super().__init__(*args)
        self._pending: dict = {}
        self._discarded = False         # after discard(): nothing is ever written again (Final flush)
        self.immediate = False          # True (Settings > Experiments): write every change at once

    # -- reading ---------------------------------------------------------------------------
    def value(self, key, defaultValue=None, type=None):          # noqa: A002 (Qt keyword name)
        if key in self._pending:
            pending = self._pending[key]
            if pending is _REMOVED:
                return _coerce(defaultValue, type)
            return _coerce(pending, type)
        if type is None:
            return super().value(key, defaultValue)
        return super().value(key, defaultValue, type=type)

    def contains(self, key):
        if key in self._pending:
            return self._pending[key] is not _REMOVED
        return super().contains(key)

    # -- writing (in memory only) ----------------------------------------------------------
    def discard(self):
        """Forget pending changes and refuse all later writes (used by the Final flush)."""
        self._pending.clear()
        self._discarded = True

    def setValue(self, key, value):
        if self._discarded:
            return
        if super().contains(key) and _canonical(super().value(key)) == _canonical(value):
            self._pending.pop(key, None)       # same as what is on disk (also after a change that was undone): nothing to write
            return
        self._pending[key] = value
        if self.immediate:
            self.flush_pending()

    def remove(self, key):
        if self._discarded:
            return
        self._pending[key] = _REMOVED
        if self.immediate:
            self.flush_pending()

    # -- disk ------------------------------------------------------------------------------
    def pending_count(self) -> int:
        return len(self._pending)

    def flush_pending(self) -> int:
        """Write every pending change in one go. Returns how many keys were written."""
        if self._discarded:
            return 0
        pending, self._pending = self._pending, {}
        for key, value in pending.items():
            if value is _REMOVED:
                super().remove(key)
            else:
                super().setValue(key, value)
        if pending:
            super().sync()
        return len(pending)

    def sync(self):
        if self._discarded:
            return
        self.flush_pending()
        super().sync()
