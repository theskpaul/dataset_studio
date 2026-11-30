from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout,
    QLabel, QLineEdit, QPushButton, QSpinBox, QVBoxLayout,
)


class BatchRenameDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Batch Rename")
        self.resize(520, 260)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.find_edit = QLineEdit()
        self.replace_edit = QLineEdit()
        self.prefix_edit = QLineEdit()
        self.suffix_edit = QLineEdit()
        self.number_check = QCheckBox("Number files")
        self.number_check.setChecked(False)
        self.start_spin = QSpinBox()
        self.start_spin.setRange(0, 999999)
        self.start_spin.setValue(1)
        self.padding_spin = QSpinBox()
        self.padding_spin.setRange(1, 8)
        self.padding_spin.setValue(1)
        form.addRow("Find in filename:", self.find_edit)
        form.addRow("Replace with:", self.replace_edit)
        form.addRow("Prefix:", self.prefix_edit)
        form.addRow("Suffix:", self.suffix_edit)
        form.addRow(self.number_check)
        form.addRow("Start number:", self.start_spin)
        form.addRow("Zero padding:", self.padding_spin)
        layout.addLayout(form)
        layout.addWidget(QLabel(
            "The original image extension is preserved. Matching .txt files are renamed with the image."
        ))
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Rename")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


class FindReplaceDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Find and Replace Captions")
        self.resize(520, 220)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.find_edit = QLineEdit()
        self.replace_edit = QLineEdit()
        self.case_check = QCheckBox("Case sensitive")
        self.case_check.setChecked(False)
        self.current_only = QCheckBox("Current image only")
        self.current_only.setChecked(False)
        form.addRow("Find:", self.find_edit)
        form.addRow("Replace with:", self.replace_edit)
        form.addRow(self.case_check)
        form.addRow(self.current_only)
        layout.addLayout(form)
        layout.addWidget(QLabel("Find and replace works on any part of a caption, including trigger tokens."))
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Replace")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


class ThemeDialog(QDialog):
    def __init__(self, parent, current_theme, themes):
        super().__init__(parent)
        self.setWindowTitle("Application Theme")
        self.resize(430, 150)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Select the Qt/KDE-compatible style available on this system:"))
        self.combo = QComboBox()
        for label, style_name in themes:
            self.combo.addItem(label, style_name)
        idx = self.combo.findData(current_theme)
        if idx >= 0:
            self.combo.setCurrentIndex(idx)
        layout.addWidget(self.combo)
        layout.addWidget(QLabel("If a requested KDE style is unavailable, System Default remains available."))
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Apply")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


class CSVDialog(QDialog):
    def __init__(self, parent=None, mode="import"):
        super().__init__(parent)
        self.setWindowTitle("Import Captions CSV" if mode == "import" else "Export Captions CSV")
        layout = QVBoxLayout(self)
        if mode == "import":
            layout.addWidget(QLabel(
                "CSV must contain a filename/image column and a caption/text column.\n"
                "Existing .txt captions will be replaced for matching images."
            ))
        else:
            layout.addWidget(QLabel("Export all images and their current .txt captions to a CSV file."))
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Continue")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


class CaptionStorageDialog(QDialog):
    def __init__(self, parent, mode, csv_path):
        super().__init__(parent)
        self.setWindowTitle("Caption Storage")
        self.resize(560, 190)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("Auto — use captions.csv when present, otherwise .txt", "auto")
        self.mode_combo.addItem("Paired .txt files", "txt")
        self.mode_combo.addItem("CSV caption database", "csv")
        idx = self.mode_combo.findData(mode)
        self.mode_combo.setCurrentIndex(max(0, idx))
        form.addRow("Caption source:", self.mode_combo)
        row = QHBoxLayout()
        self.csv_edit = QLineEdit(csv_path or "")
        self.csv_edit.setPlaceholderText("CSV file path")
        browse = QPushButton("Browse…")
        browse.clicked.connect(self.browse_csv)
        row.addWidget(self.csv_edit, 1)
        row.addWidget(browse)
        form.addRow("CSV file:", row)
        layout.addLayout(form)
        layout.addWidget(QLabel("CSV columns supported: filename/image/file/name and caption/text/prompt."))
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.mode_combo.currentIndexChanged.connect(self.update_state)
        self.update_state()

    def update_state(self):
        self.csv_edit.setEnabled(self.mode_combo.currentData() == "csv")

    def browse_csv(self):
        path, _ = QFileDialog.getOpenFileName(self, "Select Caption CSV", str(Path.home()), "CSV files (*.csv)")
        if path:
            self.csv_edit.setText(path)
