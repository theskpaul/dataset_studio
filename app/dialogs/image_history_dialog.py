from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QImageReader
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QLabel, QListWidget, QListWidgetItem, QMessageBox, QPushButton,
    QTableWidget, QTableWidgetItem, QVBoxLayout,
)

KIND_TEXT = {"rename": "Renamed", "scale": "Scaled", "mirror": "Mirrored copy made", "crop": "Cropped copy made",
             "restore": "Restored an older version"}


class ImageHistoryDialog(QDialog):
    """What happened to one image, and a way to put an older version of it back.

    Reads the dataset's history database (see ``app/image_history.py``). A restore keeps the
    version it replaces in ``.originals/``, so it can always be undone.
    """

    def __init__(self, editor, image_path):
        super().__init__(editor)
        self.editor = editor
        self.image_path = Path(image_path)
        self.setWindowTitle(f"Image History — {self.image_path.name}")
        self.resize(720, 520)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Versions of this image (the bold one is on disk now):"))
        self.versions = QListWidget()
        self.versions.setMaximumHeight(150)
        layout.addWidget(self.versions)
        self.restore_button = QPushButton("Restore Selected Version")
        self.restore_button.clicked.connect(self._restore_selected)
        layout.addWidget(self.restore_button)
        layout.addWidget(QLabel("Everything that was done:"))
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["When", "What", "Name", "Detail"])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        layout.addWidget(self.table, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.close)
        layout.addWidget(buttons)
        self.refresh()

    # -- content -------------------------------------------------------------------------------
    def _history(self):
        return self.editor._image_history_for(self.image_path.parent)

    def refresh(self):
        history = self._history()
        current_sha = self.editor._cached_sha256(self.image_path) if self.image_path.exists() else None
        events, shas = history.lineage(current_sha)
        self.versions.clear()
        for sha in sorted(shas, key=lambda value: (value != current_sha, value)):
            stored = history.stored_original(sha)
            source = self.image_path if sha == current_sha else stored
            if source is None:
                continue                         # the content is gone from disk: nothing to restore
            size = QImageReader(str(source)).size()
            dims = f"{size.width()} × {size.height()} px" if size.isValid() else "unknown size"
            text = f"{dims}, {source.stat().st_size // 1024} KB" + ("   (on disk now)" if sha == current_sha else "")
            item = QListWidgetItem(text)
            item.setData(Qt.UserRole, sha)
            if sha == current_sha:
                font = item.font()
                font.setBold(True)
                item.setFont(font)
            self.versions.addItem(item)
        if self.versions.count():
            self.versions.setCurrentRow(0)
        self.table.setRowCount(len(events))
        for row, (_id, ts, kind, old, new, _parent, _child, detail) in enumerate(events):
            name = old if old == new else f"{old} → {new}"
            cells = (time.strftime("%Y-%m-%d %H:%M", time.localtime(ts)), KIND_TEXT.get(kind, kind), name, detail or "")
            for column, text in enumerate(cells):
                self.table.setItem(row, column, QTableWidgetItem(text))
        self.restore_button.setEnabled(self.versions.count() > 1)

    # -- restore -------------------------------------------------------------------------------
    def _restore_selected(self):
        item = self.versions.currentItem()
        if item is None:
            return
        sha = item.data(Qt.UserRole)
        if sha == self.editor._cached_sha256(self.image_path):
            QMessageBox.information(self, "Image History", "That version is already on disk.")
            return
        try:
            self.editor._restore_image_version(self.image_path, sha)
        except OSError as exc:
            QMessageBox.critical(self, "Restore failed", str(exc))
            return
        self.refresh()


class DatasetHistoryDialog(QDialog):
    """Everything that was done to any image in the open dataset, newest first (read only)."""

    LIMIT = 1000

    def __init__(self, editor, directory):
        super().__init__(editor)
        self.setWindowTitle(f"Dataset History — {Path(directory).name}")
        self.resize(820, 520)
        layout = QVBoxLayout(self)
        self.summary = QLabel()
        layout.addWidget(self.summary)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["When", "What", "Name", "Detail"])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        layout.addWidget(self.table, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.close)
        layout.addWidget(buttons)
        events = editor._image_history_for(Path(directory)).recent_events(self.LIMIT)
        self.summary.setText(f"{len(events)} event(s)" + (f" (newest {self.LIMIT} shown)" if len(events) >= self.LIMIT else "")
                             if events else "Nothing has been recorded for this dataset yet.")
        self.table.setRowCount(len(events))
        for row, (ts, kind, old, new, detail) in enumerate(events):
            name = old if old == new else f"{old} → {new}"
            cells = (time.strftime("%Y-%m-%d %H:%M", time.localtime(ts)), KIND_TEXT.get(kind, kind), name, detail or "")
            for column, text in enumerate(cells):
                self.table.setItem(row, column, QTableWidgetItem(text))
