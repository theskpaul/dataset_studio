"""One place for every notification and every running job.

Before 2.14.0 status text went to a label under the caption box, content rating wrote to the
footer, batch AI had its own dialog, and a scan or an export showed nothing at all. Now they all
land here:

* ``post(text)``            a short message ("Saved 01.png").  Kept in a bounded list.
* ``start_task(title)``     a job that is running.  It can show progress and can be stopped.

The window shows this in one spot (bottom left, ``app/ui/notification_widgets.py``).  This module
has no widgets, so it is cheap to test and nothing here can crash the GUI.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Callable

from PySide6.QtCore import QObject, QTimer, Signal

MAX_NOTES = 200
_ERROR = re.compile(r"\b(fail(ed|ure)?|error|could not|couldn't|cannot|can't|unable|crash)\b", re.I)
_WARNING = re.compile(r"\b(warning|skipp?ed|ignored|cancel(l)?ed|stopped|nothing to)\b", re.I)
_DUPLICATE_WINDOW = 2.0       # the same text twice within this many seconds is shown once


def classify(text: str) -> str:
    """``"error"``, ``"warning"`` or ``"info"`` from the wording of a message."""
    if _ERROR.search(text):
        return "error"
    if _WARNING.search(text):
        return "warning"
    return "info"


@dataclass(eq=False)
class Note:
    id: int
    text: str
    kind: str = "info"                    # info | success | warning | error
    time: float = field(default_factory=time.time)


@dataclass(eq=False)
class Task:
    id: int
    title: str
    detail: str = ""
    done: int = 0
    total: int = 0                        # 0 = unknown (shows a busy bar)
    state: str = "running"                # running | done | failed | cancelled
    cancel: Callable[[], None] | None = None
    cancel_requested: bool = False
    started: float = field(default_factory=time.time)
    counting: bool = True                 # False while a phase without item counts runs (a model download): no "n/m", own fraction
    phase_fraction: float | None = None   # used while counting is False; None = unknown (busy bar)

    @property
    def running(self) -> bool:
        return self.state == "running"

    @property
    def can_stop(self) -> bool:
        return self.running and self.cancel is not None and not self.cancel_requested

    @property
    def fraction(self) -> float | None:
        if not self.counting:
            return None if self.phase_fraction is None else max(0.0, min(1.0, self.phase_fraction))
        return None if self.total <= 0 else max(0.0, min(1.0, self.done / self.total))

    def summary(self) -> str:
        text = self.title
        if self.total > 0 and self.counting:
            text += f" {self.done}/{self.total}"
        if self.cancel_requested:
            text += " — stopping…"
        elif self.detail:
            text += f" — {self.detail}"
        return text


_DOWNLOAD_FIGURES = re.compile(r"^Downloading\b.*?\s(\d+%(?:\s\(.*\))?)$")


def _short_detail(task) -> str:
    """The detail for the one-line bar. A long "Downloading Florence-2 model 25% (939 MB of 3.78 GB)" was cut at the right end,
    which is exactly where the sizes are; here the model name is dropped (the title and the pop-up have it) so the figures stay."""
    detail = task.detail
    if not task.counting:
        match = _DOWNLOAD_FIGURES.match(detail)
        if match:
            return "Downloading " + match.group(1)
    return detail


class NotificationCenter(QObject):
    """Holds the running tasks and the recent messages. Emits ``changed`` (coalesced) on any edit."""

    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.notes: list[Note] = []
        self.tasks: list[Task] = []
        self.unread_problems = 0
        self._next_id = 1
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(80)           # progress can tick far faster than the eye reads it
        self._timer.timeout.connect(self.changed.emit)

    # -- messages ------------------------------------------------------------------------------
    def post(self, text, kind=None) -> Note | None:
        text = str(text or "").strip()
        if not text:
            return None
        kind = kind or classify(text)
        now = time.time()
        last = self.notes[-1] if self.notes else None
        if last is not None and last.text == text and now - last.time < _DUPLICATE_WINDOW:
            return last
        note = Note(self._take_id(), text, kind)
        self.notes.append(note)
        if len(self.notes) > MAX_NOTES:
            del self.notes[: len(self.notes) - MAX_NOTES]
        if kind in ("warning", "error"):
            self.unread_problems += 1
        self._changed()
        return note

    def clear_notes(self):
        self.notes.clear()
        self.unread_problems = 0
        self._changed()

    def mark_read(self):
        if self.unread_problems:
            self.unread_problems = 0
            self._changed()

    # -- tasks ---------------------------------------------------------------------------------
    def start_task(self, title, cancel=None, total=0, detail="") -> Task:
        task = Task(self._take_id(), str(title), str(detail), 0, max(0, int(total or 0)), cancel=cancel)
        self.tasks.append(task)
        self._changed()
        return task

    def update_task(self, task, done=None, total=None, detail=None):
        if task is None or not task.running:
            return
        if done is not None:
            task.done = max(0, int(done))
            task.counting = True              # item progress is back: the phase (download, loading ...) is over
        if total is not None:
            task.total = max(0, int(total))
        if detail is not None:
            task.detail = str(detail)
        self._changed()

    def set_task_phase(self, task, detail, fraction=None):
        """Show a phase that has no item count (downloading or loading a model). ``fraction`` None or < 0 = unknown: busy bar."""
        if task is None or not task.running:
            return
        task.counting = False
        task.phase_fraction = None if fraction is None or fraction < 0 else float(fraction)
        task.detail = str(detail)
        self._changed()

    def finish_task(self, task, text=None, state="done", kind=None):
        """End ``task`` and leave one message behind. Safe to call twice."""
        if task is None or not task.running:
            return
        task.state = state
        if task in self.tasks:
            self.tasks.remove(task)
        if text is None:
            text = {"done": f"{task.title}: finished.", "failed": f"{task.title}: failed.",
                    "cancelled": f"{task.title}: stopped."}.get(state, task.title)
        if text:
            self.post(text, kind or {"done": "success", "failed": "error", "cancelled": "warning"}.get(state, "info"))
        else:
            self._changed()

    def fail_task(self, task, text=None):
        self.finish_task(task, text, "failed")

    def stop_task(self, task):
        """Ask a running task to stop (the Stop button). The owner finishes it when it really ends."""
        if task is None or not task.can_stop:
            return False
        task.cancel_requested = True
        self._changed()
        try:
            task.cancel()
        except Exception as exc:                 # a stop request must never break the window
            self.post(f"Could not stop {task.title}: {exc}", "error")
            task.cancel_requested = False
            return False
        return True

    # -- what the bar shows --------------------------------------------------------------------
    @property
    def running_count(self) -> int:
        return len(self.tasks)

    def headline(self, short: bool = False) -> str:
        """``short=True``: the download figures are kept and the model name dropped (for a bar that has to elide)."""
        if self.tasks:
            task = self.tasks[0]
            text = task.summary()
            if short and not task.cancel_requested and task.detail:
                text = text.replace(task.detail, _short_detail(task))
            return text + (f"   (+{len(self.tasks) - 1} more)" if len(self.tasks) > 1 else "")
        return self.notes[-1].text if self.notes else "Ready"

    def headline_kind(self) -> str:
        if self.tasks:
            return "running"
        return self.notes[-1].kind if self.notes else "info"

    def headline_progress(self):
        """``None`` = nothing running, ``-1`` = running but unknown length, else 0.0 .. 1.0."""
        if not self.tasks:
            return None
        task = self.tasks[0]
        return -1 if task.fraction is None else task.fraction

    # -- internals -----------------------------------------------------------------------------
    def _take_id(self):
        self._next_id += 1
        return self._next_id

    def _changed(self):
        if not self._timer.isActive():
            self._timer.start()


class StatusLine:
    """Drop-in for the old caption-pane status ``QLabel``: ``setText``/``text``/``clear``.

    About fifty call sites write ``self.status_label.setText(...)``. Pointing that name at this
    object sends them all to the notification center without touching each one.
    """

    def __init__(self, center: NotificationCenter):
        self._center = center
        self._text = ""

    def setText(self, text, *args):
        self._text = str(text or "")
        if self._text:
            self._center.post(self._text)

    def text(self):
        return self._text

    def clear(self):
        self._text = ""

    # QLabel calls that older code may still make; none of them has a visible effect now.
    def setObjectName(self, *_a): pass
    def setWordWrap(self, *_a): pass
    def setToolTip(self, *_a): pass
    def setVisible(self, *_a): pass
    def show(self): pass
    def hide(self): pass
