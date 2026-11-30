from __future__ import annotations

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QLabel, QLineEdit,
    QTabWidget, QVBoxLayout, QWidget,
)


class AICaptionDialog(QDialog):
    WD14_MODELS = (
        ("WD14 — SwinV2 Tagger v3 (recommended)", "SmilingWolf/wd-swinv2-tagger-v3"),
        ("WD14 — ConvNext Tagger v3", "SmilingWolf/wd-convnext-tagger-v3"),
        ("WD14 — ViT Tagger v3", "SmilingWolf/wd-vit-tagger-v3"),
        ("WD14 — ViT Large Tagger v3", "SmilingWolf/wd-vit-large-tagger-v3"),
        ("WD14 — EVA02 Large Tagger v3", "SmilingWolf/wd-eva02-large-tagger-v3"),
        ("WD14 — MOAT Tagger v2", "SmilingWolf/wd-v1-4-moat-tagger-v2"),
        ("WD14 — SwinV2 Tagger v2", "SmilingWolf/wd-v1-4-swinv2-tagger-v2"),
        ("WD14 — ConvNext Tagger v2", "SmilingWolf/wd-v1-4-convnext-tagger-v2"),
        ("WD14 — ConvNextV2 Tagger v2", "SmilingWolf/wd-v1-4-convnextv2-tagger-v2"),
        ("WD14 — ViT Tagger v2", "SmilingWolf/wd-v1-4-vit-tagger-v2"),
        ("WD14 — SwinV2 Tagger v1", "SmilingWolf/wd-v1-4-swinv2-tagger"),
        ("WD14 — EVA02 Large Tagger v1", "SmilingWolf/wd-eva02-large-tagger"),
    )

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("AI Caption / Tag Generation")
        self.resize(470, 330)
        self._load_saved_settings()

        layout = QVBoxLayout(self)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)
        self._build_florence_tab()
        self._build_wd14_tab()
        self._select_last_used_tab()
        layout.addWidget(self._build_note())
        layout.addWidget(self._build_buttons())

    def _load_saved_settings(self):
        self.settings = QSettings("DatasetStudio", "DatasetStudio")
        self.last_model = self.settings.value("ai/last_model", "Florence-2")
        self.saved_trigger = self.settings.value("ai/trigger_token", "")
        self.last_mode = self.settings.value("ai/florence_mode", "Caption")
        self.last_general = float(self.settings.value("ai/general_threshold", 0.35))
        self.last_character = float(self.settings.value("ai/character_threshold", 0.85))

    def _build_florence_tab(self):
        florence_tab = QWidget()
        florence_layout = QVBoxLayout(florence_tab)
        florence_form = QFormLayout()

        self.florence_model_label = QLabel("Florence-2")
        florence_form.addRow("Model:", self.florence_model_label)

        self.mode_combo = QComboBox()
        self.mode_combo.addItems([
            "Caption",
            "Detailed Caption",
            "More Detailed Caption",
        ])
        mode_index = max(0, self.mode_combo.findText(self.last_mode))
        self.mode_combo.setCurrentIndex(mode_index)
        florence_form.addRow("Mode:", self.mode_combo)

        self.florence_trigger_edit = QLineEdit(self.saved_trigger)
        self.florence_trigger_edit.setPlaceholderText("Optional trigger token")
        florence_form.addRow("Trigger token:", self.florence_trigger_edit)
        self.florence_trigger_edit.setToolTip("Optional trigger token prepended to the Florence-2 caption.")
        florence_layout.addLayout(florence_form)
        florence_layout.addStretch()
        self.tabs.addTab(florence_tab, "Florence-2")

    def _build_wd14_tab(self):
        wd_tab = QWidget()
        wd_layout = QVBoxLayout(wd_tab)
        wd_form = QFormLayout()

        self.wd_model_combo = QComboBox()
        for label, model_id in self.WD14_MODELS:
            self.wd_model_combo.addItem(label, model_id)
        saved_index = self.wd_model_combo.findData(self.last_model)
        self.wd_model_combo.setCurrentIndex(saved_index if saved_index >= 0 else 0)
        wd_form.addRow("Model:", self.wd_model_combo)

        self.wd_trigger_edit = QLineEdit(self.saved_trigger)
        self.wd_trigger_edit.setPlaceholderText("Optional trigger token")
        wd_form.addRow("Trigger token:", self.wd_trigger_edit)

        self.general_spin = QDoubleSpinBox()
        self.general_spin.setRange(0.0, 1.0)
        self.general_spin.setSingleStep(0.05)
        self.general_spin.setValue(self.last_general)
        wd_form.addRow("General threshold:", self.general_spin)

        self.character_spin = QDoubleSpinBox()
        self.character_spin.setRange(0.0, 1.0)
        self.character_spin.setSingleStep(0.05)
        self.character_spin.setValue(self.last_character)
        wd_form.addRow("Character threshold:", self.character_spin)

        wd_layout.addLayout(wd_form)
        wd_layout.addStretch()
        self.tabs.addTab(wd_tab, "WD14")

    def _select_last_used_tab(self):
        """Return to whichever model family was used last time."""
        if self.last_model == "Florence-2":
            self.tabs.setCurrentIndex(0)
        elif self.wd_model_combo.findData(self.last_model) >= 0:
            self.tabs.setCurrentIndex(1)

    @staticmethod
    def _build_note():
        note = QLabel(
            "Models are stored locally in the application's models/ folder and reused on future launches. "
            "Generated text is placed in Edit Text only and is not saved until you press Save."
        )
        note.setWordWrap(True)
        return note

    def _build_buttons(self):
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        return buttons

    def accept(self):
        if self.tabs.currentIndex() == 0:
            self.selected_model = "Florence-2"
            self.selected_mode = self.mode_combo.currentText()
            self.selected_trigger = self.florence_trigger_edit.text().strip()
            self.selected_general = self.general_spin.value()
            self.selected_character = self.character_spin.value()
        else:
            self.selected_model = self.wd_model_combo.currentData()
            self.selected_mode = ""
            self.selected_trigger = self.wd_trigger_edit.text().strip()
            self.selected_general = self.general_spin.value()
            self.selected_character = self.character_spin.value()

        self.settings.setValue("ai/last_model", self.selected_model)
        self.settings.setValue("ai/trigger_token", self.selected_trigger)
        self.settings.setValue("ai/florence_mode", self.mode_combo.currentText())
        self.settings.setValue("ai/general_threshold", self.selected_general)
        self.settings.setValue("ai/character_threshold", self.selected_character)
        self.settings.sync()
        super().accept()


class BatchAICaptionDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Generate AI Captions for Untagged Images")
        self.resize(470, 330)
        self.settings = QSettings("DatasetStudio", "DatasetStudio")
        layout = QVBoxLayout(self)
        tabs = QTabWidget()
        layout.addWidget(tabs)
        florence = QWidget(); fl = QVBoxLayout(florence); ff = QFormLayout()
        self.florence_mode = QComboBox(); self.florence_mode.addItems(["Caption", "Detailed Caption", "More Detailed Caption"])
        self.florence_mode.setCurrentText(self.settings.value("ai/florence_mode", "Caption"))
        self.florence_trigger = QLineEdit(self.settings.value("ai/trigger_token", "")); self.florence_trigger.setPlaceholderText("Optional trigger token")
        ff.addRow("Mode:", self.florence_mode); ff.addRow("Trigger token:", self.florence_trigger); fl.addLayout(ff); fl.addStretch(); tabs.addTab(florence, "Florence-2")
        wd = QWidget(); wl = QVBoxLayout(wd); wf = QFormLayout()
        self.wd_model = QComboBox()
        models = AICaptionDialog.WD14_MODELS            # one list for both dialogs (the batch copy had drifted: two v1 labels differed)
        for label, repo in models: self.wd_model.addItem(label, repo)
        last = self.settings.value("ai/last_model", models[0][1])
        i = self.wd_model.findData(last); self.wd_model.setCurrentIndex(max(0, i))
        self.general = QDoubleSpinBox(); self.general.setRange(0.01, 0.99); self.general.setSingleStep(0.05); self.general.setValue(float(self.settings.value("ai/general_threshold", 0.35)))
        self.character = QDoubleSpinBox(); self.character.setRange(0.01, 0.99); self.character.setSingleStep(0.05); self.character.setValue(float(self.settings.value("ai/character_threshold", 0.85)))
        self.wd_trigger = QLineEdit(self.settings.value("ai/trigger_token", "")); self.wd_trigger.setPlaceholderText("Optional trigger token")
        wf.addRow("Model:", self.wd_model); wf.addRow("General threshold:", self.general); wf.addRow("Character threshold:", self.character); wf.addRow("Trigger token:", self.wd_trigger); wl.addLayout(wf); wl.addStretch(); tabs.addTab(wd, "WD14")
        self.tabs = tabs
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel); buttons.button(QDialogButtonBox.Ok).setText("Generate"); buttons.accepted.connect(self.accept); buttons.rejected.connect(self.reject); layout.addWidget(buttons)

    @property
    def selected_model(self): return "Florence-2" if self.tabs.currentIndex() == 0 else str(self.wd_model.currentData())
    @property
    def selected_mode(self): return self.florence_mode.currentText()
    @property
    def selected_trigger(self): return (self.florence_trigger if self.tabs.currentIndex() == 0 else self.wd_trigger).text().strip()
    @property
    def selected_general(self): return self.general.value()
    @property
    def selected_character(self): return self.character.value()
