from __future__ import annotations

import threading
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from ..core import scan_directory


class DirectoryScanWorker(QObject):
    """Scan one dataset directory off the GUI thread."""
    # Include the directory and generation in the signal so the receiver can
    # be a real QObject slot on the GUI thread.  Connecting a bare Python
    # lambda to a worker signal can execute that lambda in the worker thread,
    # which is unsafe when it touches Qt widgets or opens message boxes.
    finished = Signal(object, object, str, int)
    failed = Signal(str, str, int)

    def __init__(self, directory, generation=0):
        super().__init__()
        self.directory = Path(directory)
        self.generation = int(generation)
        self.cancel_event = threading.Event()

    def request_cancel(self):
        self.cancel_event.set()

    def run(self):
        try:
            pairs, snapshot = scan_directory(self.directory, self.cancel_event)
            if self.cancel_event.is_set():
                return
            self.finished.emit(pairs, snapshot, str(self.directory), self.generation)
        except Exception as exc:
            if not self.cancel_event.is_set():
                self.failed.emit(str(exc), str(self.directory), self.generation)
