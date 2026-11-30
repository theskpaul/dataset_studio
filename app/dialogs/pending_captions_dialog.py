from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMessageBox, QPlainTextEdit, QPushButton, QVBoxLayout,
)

from ..core import IMAGE_EXTENSIONS
from ..pending_captions import clean_stem


class PendingCaptionsDialog(QDialog):
    """Write captions before the images exist. They are attached when an image with that name is added."""

    def __init__(self, editor, directory):
        super().__init__(editor)
        self.editor = editor
        self.directory = directory
        self.pending = editor._pending_captions_for(directory)
        self._selected = None
        self.setWindowTitle("Captions Waiting for Images")
        self.resize(720, 460)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            "Write a caption now and add its image later (Import Image(s), or drag the image onto the window). "
            "With automatic numbering on, waiting captions go to the next images in number order. "
            "Otherwise a caption goes to the image with the same name."
        ))
        body = QHBoxLayout()
        left = QVBoxLayout()
        self.list = QListWidget()
        self.list.setFixedWidth(190)
        self.list.currentItemChanged.connect(self._item_changed)
        left.addWidget(self.list, 1)
        new_button = QPushButton("New Caption")
        new_button.clicked.connect(self.new_caption)
        left.addWidget(new_button)
        body.addLayout(left)
        right = QVBoxLayout()
        right.addWidget(QLabel("Image name (without the extension):"))
        self.name_edit = QLineEdit()
        right.addWidget(self.name_edit)
        self.text_edit = QPlainTextEdit()
        right.addWidget(self.text_edit, 1)
        row = QHBoxLayout()
        self.save_button = QPushButton("Save")
        self.save_button.clicked.connect(self.save_current)
        self.delete_button = QPushButton("Delete")
        self.delete_button.clicked.connect(self.delete_current)
        row.addWidget(self.save_button)
        row.addWidget(self.delete_button)
        row.addStretch(1)
        right.addLayout(row)
        body.addLayout(right, 1)
        layout.addLayout(body, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.accept)
        layout.addWidget(buttons)
        self.refresh()

    def refresh(self, select=None):
        self.list.blockSignals(True)
        self.list.clear()
        for stem, text in self.pending.items():
            item = QListWidgetItem(f"{stem}  —  {text[:40]}")
            item.setData(Qt.UserRole, stem)
            self.list.addItem(item)
        self.list.blockSignals(False)
        row = next((i for i in range(self.list.count()) if self.list.item(i).data(Qt.UserRole) == select), 0)
        if self.list.count():
            self.list.setCurrentRow(row)
        else:
            self._load(None)

    def _item_changed(self, item, _previous):
        self._load(item.data(Qt.UserRole) if item is not None else None)

    def _load(self, stem):
        self._selected = stem
        self.name_edit.setText(stem or "")
        self.text_edit.setPlainText(self.pending.get(stem) or "" if stem else "")
        self.save_button.setEnabled(True)
        self.delete_button.setEnabled(stem is not None)

    def _highest_image_number(self):
        return self.editor._next_import_number(self.directory) - 1

    def new_caption(self):
        stem = str(self.pending.next_free_number(self._highest_image_number()))
        self.pending.set(stem, "")
        self.refresh(select=stem)
        self.text_edit.setFocus()

    def save_current(self):
        name, text = clean_stem(self.name_edit.text()), self.text_edit.toPlainText()
        if not name:
            QMessageBox.warning(self, "Captions Waiting for Images", "The name cannot be empty.")
            return
        # Check first, change second: a refused name must leave the list exactly as it was.
        if any((self.directory / f"{name}{ext}").exists() for ext in IMAGE_EXTENSIONS):
            QMessageBox.information(
                self, "Captions Waiting for Images",
                f"An image named '{name}' already exists in this dataset. Edit its caption in the main window instead.")
            return
        try:
            if self._selected is not None and name != self._selected:
                self.pending.rename(self._selected, name)
            stem = self.pending.set(name, text)
        except ValueError as exc:
            QMessageBox.warning(self, "Captions Waiting for Images", str(exc))
            return
        self.refresh(select=stem)

    def delete_current(self):
        if self._selected is not None:
            self.pending.remove(self._selected)
            self.refresh()
