from PySide6.QtCore import QObject, QTimer

from .diagnostics import log

QUIET_MS = 4000          # write after this long without another change (also on Settings close and app close)


class SettingsWriteQueue(QObject):
    """Write the buffered settings (``BufferedSettings``) to disk after a quiet period, not on every change."""

    def __init__(self, settings, parent=None, interval_ms=QUIET_MS):
        super().__init__(parent)
        self.settings = settings
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(int(interval_ms))
        self._timer.timeout.connect(self.flush)

    def changed(self):
        self._timer.start()              # restarts the quiet period

    def flush(self):
        if self._timer.isActive():
            self._timer.stop()
        flush = getattr(self.settings, "flush_pending", None)
        if flush is None:                # a plain QSettings (tests)
            log.info("settings: sync to disk")
            self.settings.sync()
            return
        written = flush()
        if written:
            log.info("settings: sync to disk (%d keys)", written)
