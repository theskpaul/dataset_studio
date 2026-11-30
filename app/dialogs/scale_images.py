from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QMessageBox,
    QPushButton, QSpinBox, QVBoxLayout,
)

from ..scale_utils import linked_dimension, target_size


class ScaleImagesDialog(QDialog):
    """Choose a target size for image scaling; automatic mode handles up/down scaling.

    With *Preserve aspect ratio* checked (the default) the width and height boxes are linked
    through the first image's ratio, and every image is scaled to its own ratio: squares stay
    square, rectangles stay rectangles. Upscaling can use an AI model (ONNX) instead of a
    resampling filter; downscaling always uses the filter.
    """
    METHOD_FILTER = "filter"
    METHOD_MODEL = "model"

    def __init__(self, parent=None, count=1, sample_size=None, owner=None):
        super().__init__(parent)
        # ``owner`` is the main window when the dialog is parented to another dialog (e.g. Browse).
        self._owner = owner if owner is not None else parent
        self.setWindowTitle("Scale Images")
        self.resize(460, 380)
        self._count = max(1, int(count))
        self._sample = (max(1, int(sample_size[0])), max(1, int(sample_size[1]))) if sample_size else (768, 768)
        self._settings = getattr(self._owner, "settings", None)
        self._model_path = str(self._read_setting("scale/model_path", "") or "")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        intro = QLabel(f"Choose the target dimensions for {count} image(s).")
        intro.setWordWrap(True)
        layout.addWidget(intro)

        form = QFormLayout()
        self.width_spin = QSpinBox(); self.width_spin.setRange(1, 65536); self.width_spin.setValue(self._sample[0]); self.width_spin.setSuffix(" px")
        self.height_spin = QSpinBox(); self.height_spin.setRange(1, 65536); self.height_spin.setValue(self._sample[1]); self.height_spin.setSuffix(" px")
        form.addRow("Target width:", self.width_spin)
        form.addRow("Target height:", self.height_spin)
        layout.addLayout(form)

        self.keep_ratio = QCheckBox("Preserve aspect ratio")
        self.keep_ratio.setChecked(bool(self._read_setting("scale/preserve_ratio", True, bool)))
        self.keep_ratio.setToolTip(
            "Width and height stay linked by the first image's ratio, and every image keeps its own ratio "
            "(square stays square, rectangle stays rectangle). Uncheck to force the exact size."
        )
        layout.addWidget(self.keep_ratio)
        self.ratio_note = QLabel("")
        self.ratio_note.setWordWrap(True)
        self.ratio_note.setObjectName("mutedLabel")
        layout.addWidget(self.ratio_note)

        self._build_method_rows(layout)

        self.method_label = QLabel("")
        self.method_label.setWordWrap(True)
        layout.addWidget(self.method_label)
        note = QLabel("Images smaller than the target are upscaled; images larger than the target are downscaled. Each original is kept once in .originals/; renaming never copies.")
        note.setWordWrap(True)
        layout.addWidget(note)
        layout.addStretch(1)

        buttons = QDialogButtonBox(QDialogButtonBox.Cancel | QDialogButtonBox.Ok)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        use_model = bool(self._read_setting("scale/use_model", False, bool)) and bool(self._model_path)
        self.method_combo.setCurrentIndex(1 if use_model else 0)

        self.width_spin.valueChanged.connect(lambda v: self._on_edited("width", v))
        self.height_spin.valueChanged.connect(lambda v: self._on_edited("height", v))
        self.keep_ratio.toggled.connect(self._on_ratio_toggled)
        self.method_combo.currentIndexChanged.connect(self._refresh_method)
        self._refresh_method()
        self._refresh_ratio_note()

    def _build_method_rows(self, layout):
        method_form = QFormLayout()
        self.method_combo = QComboBox()
        self.method_combo.addItem("Filter (Pillow resampling)", self.METHOD_FILTER)
        self.method_combo.addItem("AI upscaler model (ONNX)", self.METHOD_MODEL)
        method_form.addRow("Upscaling:", self.method_combo)
        layout.addLayout(method_form)
        model_row = QHBoxLayout()
        self.model_label = QLabel("")
        self.model_label.setWordWrap(True)
        self.model_button = QPushButton("Choose model…")
        self.model_button.clicked.connect(self._choose_model)
        model_row.addWidget(self.model_label, 1)
        model_row.addWidget(self.model_button)
        layout.addLayout(model_row)

    # -- settings helpers ------------------------------------------------------------
    def _read_setting(self, key, default, type_=None):
        if self._settings is None:
            return default
        try:
            return self._settings.value(key, default, type=type_) if type_ else self._settings.value(key, default)
        except (TypeError, ValueError):
            return default

    def _write_setting(self, key, value):
        if self._settings is None:
            return
        self._settings.setValue(key, value)
        queue = getattr(self._owner, "settings_write_queue", None)
        if queue is not None:
            queue.changed()

    # -- linked width/height ---------------------------------------------------------
    def _on_edited(self, changed, value):
        if self.keep_ratio.isChecked():
            other = self.height_spin if changed == "width" else self.width_spin
            linked = linked_dimension(self._sample[0], self._sample[1], changed, value)
            other.blockSignals(True)
            other.setValue(linked)
            other.blockSignals(False)
        self._refresh_ratio_note()

    def _on_ratio_toggled(self, checked):
        if checked:
            # Re-link from the width the user sees.
            self._on_edited("width", self.width_spin.value())
        else:
            self._refresh_ratio_note()

    def _refresh_ratio_note(self):
        sw, sh = self._sample
        tw, th = self.target_size(sw, sh)
        if self.keep_ratio.isChecked():
            suffix = " Other images keep their own ratio and fit inside this box." if self._count > 1 else ""
            self.ratio_note.setText(f"{sw} × {sh}  →  {tw} × {th}.{suffix}")
        else:
            self.ratio_note.setText(f"Every image is forced to exactly {tw} × {th} (shape may change).")

    # -- model selection -------------------------------------------------------------
    def _choose_model(self):
        if not self._model_path:
            box = QMessageBox(self)
            box.setWindowTitle("AI upscaler model")
            box.setText("No upscaler model is set yet.")
            get = box.addButton("Get a Model…", QMessageBox.AcceptRole)
            box.addButton("Choose a File…", QMessageBox.ActionRole)
            box.addButton(QMessageBox.Cancel)
            box.exec()
            if box.clickedButton() is get:
                from .upscaler_model_dialog import UpscalerModelDialog
                dialog = UpscalerModelDialog(self.parent())
                dialog.exec()
                if dialog.result_path:
                    self._model_path = str(dialog.result_path)
                    self.method_combo.setCurrentIndex(1)
                    self._refresh_method()
                return
            if box.clickedButton() is None or box.standardButton(box.clickedButton()) == QMessageBox.Cancel:
                return
        start = str(Path(self._model_path).parent) if self._model_path else ""
        path, _ = QFileDialog.getOpenFileName(self, "Choose upscaler model", start, "ONNX models (*.onnx);;All files (*)")
        if path:
            self._model_path = path
            self._write_setting("scale/model_path", path)
            self.method_combo.setCurrentIndex(1)
            self._refresh_method()

    def _refresh_method(self):
        use_model = self.method_combo.currentData() == self.METHOD_MODEL
        self.model_label.setVisible(use_model)
        self.model_button.setVisible(use_model)
        self.model_label.setText(Path(self._model_path).name if self._model_path else "No model chosen")
        if use_model:
            self.method_label.setText(
                "Upscaling: AI model, then resized to the exact target with Lanczos. Downscaling: Lanczos. "
                "The model runs in a separate process in tiles to keep memory low."
            )
        else:
            self.method_label.setText("Scaling method: the filters chosen in Settings (automatic up/down).")

    # -- results ---------------------------------------------------------------------
    def use_model(self):
        return self.method_combo.currentData() == self.METHOD_MODEL and bool(self._model_path)

    def model_path(self):
        return self._model_path if self.use_model() else ""

    def done(self, result):
        if result == QDialog.Accepted:
            self._write_setting("scale/preserve_ratio", self.keep_ratio.isChecked())
            self._write_setting("scale/use_model", self.method_combo.currentData() == self.METHOD_MODEL)
        super().done(result)

    def target_size(self, source_width, source_height):
        return target_size(
            source_width, source_height,
            self.width_spin.value(), self.height_spin.value(),
            self.keep_ratio.isChecked(),
        )
