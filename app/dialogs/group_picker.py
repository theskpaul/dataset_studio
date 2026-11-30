from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMessageBox, QPushButton, QVBoxLayout,
)


class GroupPickerDialog(QDialog):
    """Pick an existing group (subfolder of the dataset directory) or create a new one."""

    def __init__(self, parent, directory: Path):
        super().__init__(parent)
        self.directory = directory
        self.chosen_path = None
        self.setWindowTitle("Move To Group")
        self.resize(360, 420)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Choose an existing group, or create a new one:"))

        self.list_widget = QListWidget()
        for name, path, count in parent._dataset_groups():
            item = QListWidgetItem(f"{name}  ({count} image{'s' if count != 1 else ''})")
            item.setData(Qt.UserRole, str(path))
            self.list_widget.addItem(item)
        self.list_widget.itemDoubleClicked.connect(self._select_existing)
        layout.addWidget(self.list_widget, 1)

        new_row = QHBoxLayout()
        self.new_name_edit = QLineEdit()
        self.new_name_edit.setPlaceholderText("New group name…")
        new_row.addWidget(self.new_name_edit, 1)
        create_button = QPushButton("Create && Choose")
        create_button.clicked.connect(self._create_and_choose)
        new_row.addWidget(create_button)
        layout.addLayout(new_row)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._accept_selected)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _select_existing(self, item):
        self.chosen_path = Path(item.data(Qt.UserRole))
        self.accept()

    def _accept_selected(self):
        item = self.list_widget.currentItem()
        if item is None:
            QMessageBox.information(self, "Move To Group", "Select a group, or create a new one.")
            return
        self._select_existing(item)

    def _create_and_choose(self):
        name = self.new_name_edit.text().strip()
        if not name:
            return
        if any(sep in name for sep in ("/", "\\")) or name in (".", ".."):
            QMessageBox.warning(self, "Create Group", "Group name cannot contain path separators.")
            return
        target = self.directory / name
        try:
            target.mkdir(exist_ok=True)
        except OSError as exc:
            QMessageBox.critical(self, "Create Group", f"Could not create group:\n{exc}")
            return
        self.chosen_path = target
        self.accept()
