from __future__ import annotations


from PySide6.QtCore import QThread
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QRadioButton, QVBoxLayout,
)
from ..ui.themed_progress import ThemedProgressBar

from .. import upscaler_models
from ..workers import ModelDownloadWorker


class UpscalerModelDialog(QDialog):
    """Get an AI upscaler model: a suggested one, any https link, or a file you already have.

    The file is checked by loading it (so a wrong file is refused with a reason) before it is kept
    in the models folder and set as the app's upscaler. Nothing downloads until you press a button.
    """

    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor
        self._thread = None
        self._worker = None
        self.result_path = None
        self.setWindowTitle("Get an Upscaler Model")
        self.resize(560, 420)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            "An AI upscaler makes small images larger with more detail than the normal filters. "
            "The model is one ONNX file, saved in Dataset Studio's model folder."))
        self.radios = []
        for model in upscaler_models.SUGGESTED_MODELS:
            radio = QRadioButton(f"{model.label}  (~{model.size_mb:g} MB)")
            radio.setToolTip(model.note)
            radio.setProperty("model_key", model.key)
            layout.addWidget(radio)
            self.radios.append(radio)
        if self.radios:
            self.radios[0].setChecked(True)
        self.source_note = QLabel(
            f"Suggested files are ONNX exports of the official Real-ESRGAN weights (BSD-3-Clause) from "
            f"<a href='{upscaler_models.SOURCE_PAGE}'>{upscaler_models.SOURCE_PAGE}</a>, a third-party page. "
            "They are not signed: the app checks that the file loads as an upscaler and shows its SHA-256.")
        self.source_note.setWordWrap(True)
        self.source_note.setOpenExternalLinks(True)
        self.source_note.setObjectName("mutedLabel")
        layout.addWidget(self.source_note)
        self.download_button = QPushButton("Download Selected Model")
        self.download_button.clicked.connect(self._download_suggested)
        layout.addWidget(self.download_button)
        layout.addWidget(QLabel("Or use another https link (a SHA-256 is optional but recommended):"))
        self.url_edit = QLineEdit()
        self.url_edit.setPlaceholderText("https://…/model.onnx")
        layout.addWidget(self.url_edit)
        row = QHBoxLayout()
        self.sha_edit = QLineEdit()
        self.sha_edit.setPlaceholderText("SHA-256 (optional)")
        row.addWidget(self.sha_edit, 1)
        self.link_button = QPushButton("Download From Link")
        self.link_button.clicked.connect(self._download_link)
        row.addWidget(self.link_button)
        layout.addLayout(row)
        self.file_button = QPushButton("Use a File I Already Have…")
        self.file_button.clicked.connect(self._choose_file)
        layout.addWidget(self.file_button)
        self.progress = ThemedProgressBar()
        self.progress.setVisible(False)
        layout.addWidget(self.progress)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        self.cancel_button = QPushButton("Cancel Download")
        self.cancel_button.setVisible(False)
        self.cancel_button.clicked.connect(self._cancel)
        buttons.addButton(self.cancel_button, QDialogButtonBox.ActionRole)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    # -- starting work -------------------------------------------------------------------------
    def _selected_model(self):
        key = next((r.property("model_key") for r in self.radios if r.isChecked()), None)
        return next((m for m in upscaler_models.SUGGESTED_MODELS if m.key == key), None)

    def _download_suggested(self):
        model = self._selected_model()
        if model is not None:
            self._start(ModelDownloadWorker(url=model.url, filename=model.filename), f"Downloading {model.filename}…")

    def _download_link(self):
        url = self.url_edit.text().strip()
        if not url:
            self.status.setText("Paste an https link first.")
            return
        self._start(ModelDownloadWorker(url=url, sha256=self.sha_edit.text()), "Downloading…")

    def _choose_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose upscaler model", "", "ONNX models (*.onnx);;All files (*)")
        if path:
            self._start(ModelDownloadWorker(local_file=path), "Checking the file…")

    def _start(self, worker, message):
        if self._thread is not None:
            return
        self._set_busy(True, message)
        thread = QThread(self)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(self._on_progress)
        worker.finished.connect(self._on_finished)
        worker.finished.connect(thread.quit)
        thread.finished.connect(self._thread_done)
        self._thread, self._worker = thread, worker
        thread.start()

    def _set_busy(self, busy, message=""):
        for widget in (self.download_button, self.link_button, self.file_button, self.url_edit, self.sha_edit, *self.radios):
            widget.setEnabled(not busy)
        self.cancel_button.setVisible(busy)
        self.progress.setVisible(busy)
        self.progress.setRange(0, 0)
        if message:
            self.status.setText(message)

    # -- results -------------------------------------------------------------------------------
    def _on_progress(self, done, total):
        if total > 0:
            self.progress.setRange(0, total)
            self.progress.setValue(min(done, total))
        self.status.setText(f"Downloaded {done // (1024 * 1024)} MB" + (f" of {total // (1024 * 1024)} MB" if total else ""))

    def _on_finished(self, result, error):
        self._set_busy(False)
        if error:
            self.status.setText(f"Could not get the model: {error}")
            return
        if result is None:
            self.status.setText("Cancelled. Nothing was kept.")
            return
        self.result_path = result.path
        self.editor._set_upscale_model_path(str(result.path))
        factor = f"×{result.scale} upscaler" if result.scale else "not test-loaded (onnxruntime is not available)"
        self.status.setText(f"Ready: {result.path.name} ({factor}). It is now your AI upscaler.\nSHA-256: {result.sha256}")

    def _cancel(self):
        if self._worker is not None:
            self._worker.cancel()
            self.status.setText("Cancelling…")

    def _thread_done(self):
        worker, thread = self._worker, self._thread
        self._worker = self._thread = None
        if worker is not None:
            worker.deleteLater()
        if thread is not None:
            thread.deleteLater()

    def reject(self):
        """Closing mid-download cancels it and waits, so no thread outlives the window."""
        if self._thread is not None:
            self._cancel()
            self._thread.quit()
            if not self._thread.wait(15000):
                QMessageBox.warning(self, "Upscaler Model", "The download is still stopping. Try closing again in a moment.")
                return
        super().reject()
