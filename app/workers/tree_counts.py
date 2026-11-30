from __future__ import annotations

import threading

from PySide6.QtCore import QObject, QRunnable, Signal

from ..tree_counts import tree_counts


class TreeCountSignals(QObject):
    # path (str), TreeCounts, generation (int); owned by the window and shared by every task
    done = Signal(str, object, int)


class TreeCountTask(QRunnable):
    """Count one folder's whole tree off the GUI thread."""

    def __init__(self, path, generation, signals, cancel_event=None):
        super().__init__()
        self.path = str(path)
        self.generation = int(generation)
        self.signals = signals
        self.cancel_event = cancel_event or threading.Event()

    def run(self):
        counts = tree_counts(self.path, self.cancel_event)
        if counts is None or self.cancel_event.is_set():
            return
        try:
            self.signals.done.emit(self.path, counts, self.generation)
        except RuntimeError:
            pass          # the window was destroyed while counting
