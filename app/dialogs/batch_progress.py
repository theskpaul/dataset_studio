from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QLabel, QPushButton, QTextEdit, QVBoxLayout
from ..ui.themed_progress import ThemedProgressBar


class BatchProgressDialog(QDialog):
    def __init__(self, total, parent=None):
        super().__init__(parent)
        self.setWindowTitle("AI Caption Generation")
        self.resize(720, 430)
        layout = QVBoxLayout(self)
        self.label = QLabel("Starting AI caption generation…")
        self.label.setWordWrap(True)
        self.label.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        layout.addWidget(self.label)
        self.preview = QTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setLineWrapMode(QTextEdit.WidgetWidth)
        self.preview.setMinimumHeight(230)
        layout.addWidget(self.preview, 1)
        self.progress = ThemedProgressBar()
        self.progress.setRange(0, total)
        self.progress.setValue(0)
        layout.addWidget(self.progress)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.clicked.connect(self.reject)
        layout.addWidget(self.cancel_button)

    def set_phase(self, text, fraction):
        """Downloading or loading the model: the text, and a bar that shows the download (or just keeps moving if the size is unknown)."""
        self.label.setText(str(text))
        if fraction is None or fraction < 0:
            self.progress.setRange(0, 0)
        else:
            self.progress.setRange(0, 1000)
            self.progress.setValue(int(fraction * 1000))

    def set_progress(self, index, total, filename, caption):
        if self.progress.maximum() != total or self.progress.minimum() != 0:
            self.progress.setRange(0, total)         # back from a model phase to counting images
        self.label.setText(f"Generating caption {index}/{total}: {filename}")
        self.preview.setPlainText(caption or "")
        self.progress.setValue(index)
