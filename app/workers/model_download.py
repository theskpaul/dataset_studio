from __future__ import annotations

import threading

from PySide6.QtCore import QObject, Signal

from .. import upscaler_models


class ModelDownloadWorker(QObject):
    """Download (or copy) an upscaler model in a QThread, with progress and cancel."""
    progress = Signal(int, int)       # bytes done, bytes total (0 = unknown)
    finished = Signal(object, str)    # DownloadResult or None, error text ("" on success / cancel)

    def __init__(self, url="", filename=None, sha256=None, local_file=None, allow_http=False):
        super().__init__()
        self.url, self.filename, self.sha256, self.local_file, self.allow_http = url, filename, sha256, local_file, allow_http
        self.cancel_event = threading.Event()

    def cancel(self):
        self.cancel_event.set()

    def run(self):
        try:
            if self.local_file:
                result = upscaler_models.install_local_model(self.local_file)
            else:
                result = upscaler_models.download_model(
                    self.url, filename=self.filename, expected_sha256=self.sha256, cancel=self.cancel_event,
                    progress=lambda done, total: self.progress.emit(done, total), allow_http=self.allow_http)
        except upscaler_models.DownloadCancelled:
            self.finished.emit(None, "")
        except (OSError, ValueError, RuntimeError) as exc:
            self.finished.emit(None, str(exc) or exc.__class__.__name__)
        else:
            self.finished.emit(result, "")
