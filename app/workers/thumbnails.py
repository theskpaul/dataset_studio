from __future__ import annotations

from PySide6.QtCore import QObject, QRunnable, QSize, Signal
from PySide6.QtGui import QImage, QImageReader


class ThumbnailLoadTaskSignals(QObject):
    loaded = Signal(int, int, str, QImage)


class ThumbnailLoadTask(QRunnable):
    """Decode one thumbnail off the GUI thread."""
    def __init__(self, index, generation, path, max_size=110, signals=None, state=None):
        super().__init__()
        self.index = int(index)
        self.generation = int(generation)
        self.path = str(path)
        self.max_size = int(max_size)
        # ``signals`` and ``state`` are owned by the model and shared by every task.
        # A task must not own its own signals QObject: its lifetime is tied to a
        # Python wrapper, which raced with shutdown ("Signal source has been deleted").
        self.signals = signals if signals is not None else ThumbnailLoadTaskSignals()
        self.state = state

    def run(self):
        state = self.state
        if state is not None and (state.get("closed") or state.get("generation") != self.generation):
            return  # stale (directory reloaded) or shutting down: skip the decode entirely
        image = QImage()
        try:
            reader = QImageReader(self.path)
            reader.setAutoTransform(True)
            source_size = reader.size()
            if source_size.isValid():
                scale = min(1.0, self.max_size / source_size.width(), self.max_size / source_size.height())
                reader.setScaledSize(QSize(
                    max(1, round(source_size.width() * scale)),
                    max(1, round(source_size.height() * scale)),
                ))
            image = reader.read()
        except Exception:
            image = QImage()
        if state is not None and state.get("closed"):
            return
        try:
            self.signals.loaded.emit(self.index, self.generation, self.path, image)
        except RuntimeError:
            pass  # the receiving model was destroyed while this task was running
