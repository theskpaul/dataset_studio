from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, Qt, QThread, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QDialogButtonBox, QDoubleSpinBox, QHBoxLayout, QLabel,
    QPushButton, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout,
)
from ..ui.themed_progress import ThemedProgressBar

from shiboken6 import isValid as shiboken_is_valid

from ..dataset_health import analyze_image, summarize


class DatasetHealthWorker(QObject):
    progress = Signal(int, int)
    result = Signal(object)
    finished = Signal()
    error = Signal(str)

    def __init__(self, pairs, caption_map, min_dimension=512, blur_threshold=40.0):
        super().__init__()
        self.pairs = list(pairs)
        self.caption_map = dict(caption_map)
        self.min_dimension = int(min_dimension)
        self.blur_threshold = float(blur_threshold)
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        results = []
        try:
            total = len(self.pairs)
            for number, pair in enumerate(self.pairs, 1):
                if self._cancelled:
                    break
                result = analyze_image(
                    pair.image_path,
                    self.caption_map.get(str(pair.image_path.resolve()), False),
                    self.min_dimension, self.blur_threshold,
                )
                results.append(result)
                self.progress.emit(number, total)
            self.result.emit(results)
        except Exception as exc:
            self.error.emit(str(exc))
        finally:
            self.finished.emit()


class DatasetHealthDialog(QDialog):
    def __init__(self, owner, pairs, caption_map, parent=None):
        super().__init__(parent or owner)
        self.owner = owner
        self.setWindowTitle("Dataset Health")
        self.resize(900, 600)
        self._thread = None
        self._worker = None
        self._results = []

        layout = QVBoxLayout(self)
        intro = QLabel("Checks captions, readability, resolution, aspect ratio, and a lightweight blur metric. Analysis runs outside the GUI thread.")
        intro.setWordWrap(True)
        layout.addWidget(intro)

        controls = QHBoxLayout()
        controls.addWidget(QLabel("Minimum dimension:"))
        self.min_spin = QSpinBox(); self.min_spin.setRange(1, 20000); self.min_spin.setValue(512); self.min_spin.setSuffix(" px")
        controls.addWidget(self.min_spin)
        controls.addWidget(QLabel("Blur threshold:"))
        self.blur_spin = QDoubleSpinBox(); self.blur_spin.setRange(0.0, 10000.0); self.blur_spin.setValue(40.0); self.blur_spin.setDecimals(1)
        controls.addWidget(self.blur_spin)
        self.scan_button = QPushButton("Run Health Check")
        self.scan_button.clicked.connect(lambda: self._start_scan(pairs, caption_map))
        controls.addWidget(self.scan_button)
        controls.addStretch(1)
        layout.addLayout(controls)

        self.summary = QLabel("Not scanned")
        layout.addWidget(self.summary)
        self.progress = ThemedProgressBar(); self.progress.setRange(0, 1); self.progress.setValue(0)
        layout.addWidget(self.progress)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Issue", "Image", "Resolution", "MP", "Blur score"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.doubleClicked.connect(self._open_selected)
        layout.addWidget(self.table, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.close)
        layout.addWidget(buttons)
        self._start_scan(pairs, caption_map)

    def _start_scan(self, pairs, caption_map):
        if self._thread is not None:
            return
        self.scan_button.setEnabled(False)
        self.progress.setRange(0, max(1, len(pairs))); self.progress.setValue(0)
        self.table.setRowCount(0); self.summary.setText("Scanning…")
        self._thread = QThread(self)
        self._worker = DatasetHealthWorker(pairs, caption_map, self.min_spin.value(), self.blur_spin.value())
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.progress.connect(lambda done, total: self.progress.setValue(done))
        self._worker.result.connect(self._show_results)
        self._worker.error.connect(lambda text: self.summary.setText(f"Health check failed: {text}"))
        self._worker.finished.connect(self._thread.quit)
        self._worker.finished.connect(self._worker.deleteLater)
        self._thread.finished.connect(self._thread.deleteLater)
        self._thread.finished.connect(self._scan_finished)
        self._thread.start()

    def _scan_finished(self):
        self._thread = None; self._worker = None; self.scan_button.setEnabled(True)

    def _show_results(self, results):
        self._results = list(results)
        counts = summarize(self._results)
        self.summary.setText(
            f"{counts['images']} images • {counts['missing_captions']} missing captions • "
            f"{counts['low_resolution']} low resolution • {counts['blurry']} potentially blurry • "
            f"{counts['corrupt']} unreadable/corrupt"
        )
        self.table.setRowCount(0)
        for result in self._results:
            for issue in result.issues:
                row = self.table.rowCount(); self.table.insertRow(row)
                self.table.setItem(row, 0, QTableWidgetItem(issue))
                self.table.setItem(row, 1, QTableWidgetItem(result.path.name))
                self.table.setItem(row, 2, QTableWidgetItem(f"{result.width} × {result.height}" if result.readable else "—"))
                self.table.setItem(row, 3, QTableWidgetItem(f"{result.megapixels:.2f}" if result.readable else "—"))
                self.table.setItem(row, 4, QTableWidgetItem(f"{result.blur_score:.1f}" if result.blur_score is not None else "—"))
                self.table.item(row, 1).setData(Qt.UserRole, str(result.path))

    def _open_selected(self):
        item = self.table.currentItem()
        if item is None: return
        path = Path(item.data(Qt.UserRole))
        for index, pair in enumerate(self.owner.pairs):
            if pair.image_path.resolve() == path.resolve():
                self.owner.select_pair(index); self.accept(); return

    def closeEvent(self, event):
        # When a scan ends, the worker and thread are deleteLater()-ed, but _scan_finished
        # (which clears these references) runs one event later; closing in between must
        # not touch the already-deleted C++ objects.
        worker, thread = self._worker, self._thread
        if worker is not None and shiboken_is_valid(worker):
            worker.cancel()
        if thread is not None and shiboken_is_valid(thread):
            thread.quit()
            thread.wait(3000)
        super().closeEvent(event)
