from __future__ import annotations

import io
import json
import os
import uuid
from pathlib import Path

from PySide6.QtCore import QRect, Qt, QTimer
from PySide6.QtGui import QImage, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout,
    QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QSizePolicy, QSpinBox,
    QSplitter, QVBoxLayout, QWidget,
)

from ..core import JPEG_EXTENSIONS, MODEL_ROOT
from .crop_preview import CropPreviewWidget
from ..crop_utils import fit_crop_to_ratio, unique_output_path
from ..persistence import atomic_write_text


class CropDialog(QDialog):
    RATIOS = [
        ("Freeform", None),
        ("1:2", 1 / 2),
        ("1:1", 1.0),
        ("4:3", 4 / 3),
        ("3:4", 3 / 4),
        ("2:3", 2 / 3),
        ("3:2", 3 / 2),
        ("9:16", 9 / 16),
        ("16:9", 16 / 9),
    ]
    RATIO_GROUPS = {
        "Portrait": {"1:2", "3:4", "2:3", "9:16"},
        "Landscape": {"4:3", "3:2", "16:9"},
    }

    def __init__(self, parent, pairs, selected_indices=None):
        super().__init__(parent)
        self.owner = parent
        self._init_source_state(parent, pairs, selected_indices)
        self.face_results = {}
        self._detection_process = None
        self._detection_connection = None
        self._detection_timer = QTimer(self)
        self._detection_timer.timeout.connect(self._poll_detection)

        self.setWindowTitle("Crop Images")
        self.resize(1120, 760)
        layout = QVBoxLayout(self)
        layout.addLayout(self._build_header())

        body = QHBoxLayout()
        body.addWidget(self._build_crop_splitter())
        layout.addLayout(body, 1)
        layout.addWidget(self._build_button_box())

        self._load_current_source()
        self._mode_changed(0)
        QTimer.singleShot(0, lambda: self.preview.lock_minimum_width_to_displayed_image(64))
        self._update_crop_size_label(self.preview.crop)
        self._load_crop_settings()

    def _init_source_state(self, parent, pairs, selected_indices):
        self.pairs = list(pairs)
        indices = [i for i in (selected_indices or []) if 0 <= i < len(self.pairs)]
        self.source_indices = indices or ([self.pairs.index(parent.current_pair)] if parent.current_pair in self.pairs else [])
        # Batch operations stay scoped to the explicit selection. Navigation is
        # also useful with a single selection, so in that case allow browsing
        # the dataset without changing the batch target. With multiple selected
        # images, Previous/Next stays scoped to those selected images.
        if len(self.source_indices) > 1:
            self.navigation_indices = list(self.source_indices)
        else:
            self.navigation_indices = list(range(len(self.pairs)))
        current_index = self.source_indices[0] if self.source_indices else 0
        self.current_source_pos = (
            self.navigation_indices.index(current_index)
            if current_index in self.navigation_indices else 0
        )

    def _build_header(self):
        header = QHBoxLayout()
        self.source_label = QLabel()
        header.addWidget(self.source_label, 1)
        self.mode_combo = QComboBox()
        self.mode_combo.addItems(["Manual crop", "AI face crop"])
        self.mode_combo.currentIndexChanged.connect(self._mode_changed)
        header.addWidget(QLabel("Target:"))
        header.addWidget(self.mode_combo)
        return header

    def _build_crop_splitter(self):
        self.crop_splitter = QSplitter(Qt.Horizontal)
        self.crop_splitter.setChildrenCollapsible(False)
        self.preview = CropPreviewWidget()
        self.crop_splitter.addWidget(self.preview)
        self.crop_splitter.addWidget(self._build_controls_panel())
        self.crop_splitter.setCollapsible(0, False)
        self.crop_splitter.setCollapsible(1, False)
        self.crop_splitter.setStretchFactor(0, 1)
        self.crop_splitter.setStretchFactor(1, 0)
        self.crop_splitter.setSizes([max(600, self.width() - 420), 380])
        return self.crop_splitter

    def _build_controls_panel(self):
        controls_widget = QWidget()
        controls = QVBoxLayout(controls_widget)
        controls.setContentsMargins(16, 12, 16, 12)
        controls.setSpacing(12)
        controls_widget.setMinimumWidth(300)
        controls_widget.setMaximumWidth(620)
        controls_widget.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
        controls.addWidget(self._build_crop_group())
        controls.addWidget(self._build_face_group())
        controls.addWidget(self._build_selection_group())
        controls.addWidget(self._build_navigation_group())
        controls.addStretch(1)
        controls.addWidget(self._build_output_group())
        return controls_widget

    def _build_ratio_combo(self):
        self.ratio_combo = QComboBox()
        ratio_model = QStandardItemModel(self.ratio_combo)
        def add_ratio_item(label, ratio, ratio_index):
            item = QStandardItem(label)
            item.setData(ratio_index, Qt.UserRole)
            ratio_model.appendRow(item)
        add_ratio_item("Freeform", None, 0)
        add_ratio_item("1:1 — Square", 1.0, 2)
        for group_name, labels in (("Portrait", self.RATIO_GROUPS["Portrait"]), ("Landscape", self.RATIO_GROUPS["Landscape"])):
            heading = QStandardItem(group_name)
            heading.setEnabled(False)
            font = heading.font()
            font.setBold(True)
            heading.setFont(font)
            ratio_model.appendRow(heading)
            for ratio_index, (label, ratio) in enumerate(self.RATIOS):
                if label in labels:
                    add_ratio_item(label, ratio, ratio_index)
        self.ratio_combo.setModel(ratio_model)
        self.ratio_combo.setCurrentText("1:1 — Square")
        self.ratio_combo.currentIndexChanged.connect(self._ratio_changed)
        # setCurrentText() happens before the signal connection, so explicitly
        # initialize the preview to the displayed ratio. Otherwise the combo
        # says 1:1 while the crop geometry is still freeform.
        self.preview.set_ratio(1.0)

    def _build_crop_group(self):
        crop_group = QGroupBox("Crop")
        crop_form = QFormLayout(crop_group)
        crop_form.setContentsMargins(10, 12, 10, 10)
        crop_form.setVerticalSpacing(9)
        self._build_ratio_combo()
        crop_form.addRow("Aspect ratio:", self.ratio_combo)
        self.lock_check = QCheckBox("Enforce selected ratio")
        self.lock_check.setChecked(True)
        self.lock_check.toggled.connect(self._ratio_lock_changed)
        crop_form.addRow("Ratio:", self.lock_check)

        self.size_mode_combo = QComboBox()
        self.size_mode_combo.addItem("No size limit", "none")
        self.size_mode_combo.addItem("Minimum size", "minimum")
        self.size_mode_combo.addItem("Fixed size", "fixed")
        self.size_mode_combo.setCurrentIndex(1)
        self.size_mode_combo.currentIndexChanged.connect(self._size_mode_changed)
        crop_form.addRow("Size constraint:", self.size_mode_combo)

        self.min_width_spin = QSpinBox()
        self.min_width_spin.setRange(16, 65536)
        self.min_width_spin.setValue(256)
        self.min_width_spin.setSuffix(" px")
        self.min_height_spin = QSpinBox()
        self.min_height_spin.setRange(16, 65536)
        self.min_height_spin.setValue(256)
        self.min_height_spin.setSuffix(" px")
        self._syncing_minimum_size = False
        self.min_width_spin.valueChanged.connect(self._minimum_width_changed)
        self.min_height_spin.valueChanged.connect(self._minimum_height_changed)
        crop_form.addRow("Minimum crop width:", self.min_width_spin)
        crop_form.addRow("Minimum crop height:", self.min_height_spin)
        self.preview.set_min_crop_size(self.min_width_spin.value(), self.min_height_spin.value())
        return crop_group

    def _build_face_group(self):
        face_group = QGroupBox("Face detection")
        face_layout = QVBoxLayout(face_group)
        face_layout.setContentsMargins(10, 12, 10, 10)
        face_layout.setSpacing(9)
        face_form = QFormLayout()
        face_form.setVerticalSpacing(9)
        self.padding_spin = QSpinBox()
        self.padding_spin.setRange(0, 100)
        self.padding_spin.setValue(15)
        self.padding_spin.setSuffix(" %")
        face_form.addRow("Face padding:", self.padding_spin)
        self.confidence_spin = QDoubleSpinBox()
        self.confidence_spin.setRange(0.10, 0.99)
        self.confidence_spin.setSingleStep(0.05)
        self.confidence_spin.setValue(0.60)
        face_form.addRow("Detection confidence:", self.confidence_spin)
        face_layout.addLayout(face_form)
        self.selection_info = QLabel()
        self.selection_info.setWordWrap(True)
        face_layout.addWidget(self.selection_info)
        self.detect_button = QPushButton("Detect Faces")
        self.detect_button.clicked.connect(self._start_detection)
        face_layout.addWidget(self.detect_button)
        return face_group

    def _build_selection_group(self):
        status_group = QGroupBox("Selection")
        status_layout = QVBoxLayout(status_group)
        status_layout.setContentsMargins(10, 12, 10, 10)
        status_layout.setSpacing(8)
        self.crop_size_label = QLabel("Crop size: —")
        self.crop_size_label.setToolTip("Current crop rectangle in source-image pixels")
        status_layout.addWidget(self.crop_size_label)
        self.preview.cropChanged.connect(self._update_crop_size_label)
        status_layout.addWidget(QLabel("Size is shown in source-image pixels."))
        return status_group

    def _build_navigation_group(self):
        nav_group = QGroupBox("Source navigation")
        nav = QHBoxLayout(nav_group)
        nav.setContentsMargins(10, 12, 10, 10)
        nav.setSpacing(10)
        self.prev_source_button = QPushButton("Previous")
        self.prev_source_button.setToolTip("Show the previous source image")
        self.next_source_button = QPushButton("Next")
        self.next_source_button.setToolTip("Show the next source image")
        self.prev_source_button.clicked.connect(lambda: self._change_source(-1))
        self.next_source_button.clicked.connect(lambda: self._change_source(1))
        nav.addWidget(self.prev_source_button)
        nav.addWidget(self.next_source_button)
        return nav_group

    def _build_output_group(self):
        output_group = QGroupBox("Output")
        output_layout = QVBoxLayout(output_group)
        output_layout.setContentsMargins(10, 12, 10, 10)
        output_layout.setSpacing(9)
        dest_form = QFormLayout()
        self.destination_edit = QLineEdit()
        current_dir = self.pairs[self.source_indices[0]].image_path.parent if self.source_indices else Path.cwd()
        self.destination_edit.setText(str(current_dir / "crops" / "faces"))
        browse_dest = QPushButton("Browse…")
        browse_dest.clicked.connect(self._browse_destination)
        dest_row = QHBoxLayout()
        dest_row.setSpacing(8)
        dest_row.addWidget(self.destination_edit, 1)
        dest_row.addWidget(browse_dest)
        dest_form.addRow("Save to:", dest_row)
        output_layout.addLayout(dest_form)
        self.warning_label = QLabel("Original images are never modified. Crops are written to the selected destination.")
        self.warning_label.setWordWrap(True)
        output_layout.addWidget(self.warning_label)
        return output_group

    def _build_button_box(self):
        buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.save_button = buttons.addButton("Save Crop(s)", QDialogButtonBox.AcceptRole)
        self.save_button.clicked.connect(self._save_crops)
        buttons.rejected.connect(self.reject)
        return buttons

    def _update_crop_size_label(self, rect):
        if rect is None or rect.isNull():
            self.crop_size_label.setText("Crop size: —")
            return
        self.crop_size_label.setText(f"Crop size: {rect.width()} × {rect.height()} px")

    def _selected_ratio(self):
        index = self.ratio_combo.currentIndex()
        if index < 0:
            return 0, "Freeform", None
        item = self.ratio_combo.model().item(index)
        if item is None or not item.isEnabled():
            return 0, "Freeform", None
        ratio_index = item.data(Qt.UserRole)
        if ratio_index is None:
            return 0, "Freeform", None
        label, ratio = self.RATIOS[int(ratio_index)]
        return int(ratio_index), label, ratio

    def _crop_settings_path(self):
        directory = getattr(self.owner, "_dataset_root_directory", None)
        if directory is None and self.pairs:
            directory = self.pairs[0].image_path.parent
        return Path(directory) / ".dataset_studio" / "crop_settings.json" if directory else None

    def _load_crop_settings(self):
        path = self._crop_settings_path()
        if path is None or not path.is_file():
            return
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if data.get("ratio_text"):
            self.ratio_combo.setCurrentText(data["ratio_text"])
        if "enforce_ratio" in data:
            self.lock_check.setChecked(bool(data["enforce_ratio"]))
        mode = data.get("size_mode")
        if mode in ("none", "minimum", "fixed"):
            index = self.size_mode_combo.findData(mode)
            if index >= 0:
                self.size_mode_combo.setCurrentIndex(index)
        if "width" in data:
            self.min_width_spin.setValue(int(data["width"]))
        if "height" in data:
            self.min_height_spin.setValue(int(data["height"]))
        if data.get("destination"):
            self.destination_edit.setText(data["destination"])

    def _save_crop_settings(self):
        path = self._crop_settings_path()
        if path is None:
            return
        data = {
            "schema": "dataset-studio.crop-settings", "version": 1,
            "ratio_text": self.ratio_combo.currentText(),
            "enforce_ratio": self.lock_check.isChecked(),
            "size_mode": self.size_mode_combo.currentData(),
            "width": self.min_width_spin.value(), "height": self.min_height_spin.value(),
            "destination": self.destination_edit.text().strip(),
        }
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_text(path, json.dumps(data, indent=2, sort_keys=True))
        except OSError:
            pass

    def _size_mode_changed(self, _index=None):
        mode = self.size_mode_combo.currentData()
        enabled = mode in ("minimum", "fixed")
        if hasattr(self, "min_width_spin"):
            self.min_width_spin.setEnabled(enabled)
            self.min_height_spin.setEnabled(enabled)
        if getattr(self, "preview", None) is not None:
            self.preview.set_size_mode(None if mode == "none" else mode)

    def _minimum_width_changed(self, value):
        if self._syncing_minimum_size:
            return
        _, _, ratio = self._selected_ratio()
        if self.lock_check.isChecked() and ratio:
            self._syncing_minimum_size = True
            self.min_height_spin.setValue(max(16, round(value / ratio)))
            self._syncing_minimum_size = False
        self.preview.set_min_crop_size(self.min_width_spin.value(), self.min_height_spin.value())
        if self.mode_combo.currentIndex() == 1 and self.face_results:
            self._apply_current_detection()

    def _minimum_height_changed(self, value):
        if self._syncing_minimum_size:
            return
        _, _, ratio = self._selected_ratio()
        if self.lock_check.isChecked() and ratio:
            self._syncing_minimum_size = True
            self.min_width_spin.setValue(max(16, round(value * ratio)))
            self._syncing_minimum_size = False
        self.preview.set_min_crop_size(self.min_width_spin.value(), self.min_height_spin.value())
        if self.mode_combo.currentIndex() == 1 and self.face_results:
            self._apply_current_detection()

    def _sync_minimum_size_to_ratio(self):
        _, _, ratio = self._selected_ratio()
        if not self.lock_check.isChecked() or not ratio:
            self.preview.set_min_crop_size(self.min_width_spin.value(), self.min_height_spin.value())
            return
        self._syncing_minimum_size = True
        width = self.min_width_spin.value()
        self.min_height_spin.setValue(max(16, round(width / ratio)))
        self._syncing_minimum_size = False
        self.preview.set_min_crop_size(self.min_width_spin.value(), self.min_height_spin.value())

    def _ratio_lock_changed(self, enabled):
        self._sync_minimum_size_to_ratio() if enabled else self.preview.set_enforce_ratio(False)
        self.preview.set_enforce_ratio(bool(enabled))

    def _mode_changed(self, index):
        face_mode = index == 1
        self.padding_spin.setEnabled(face_mode)
        self.confidence_spin.setEnabled(face_mode)
        self.detect_button.setVisible(face_mode)
        self.detect_button.setEnabled(face_mode and bool(self.source_indices))
        self.selection_info.setText(
            f"{len(self.source_indices)} source image(s) selected. AI face crop uses the largest detected face in each image."
            if face_mode else
            "Manual crop applies to the currently displayed source image."
        )
        self._update_source_buttons()
        if not face_mode:
            self._load_current_source()

    def _ratio_changed(self, index):
        item = self.ratio_combo.model().item(index)
        if item is None or not item.isEnabled():
            return
        ratio_index = item.data(Qt.UserRole)
        if ratio_index is None:
            return
        _, ratio = self.RATIOS[int(ratio_index)]
        self._sync_minimum_size_to_ratio()
        self.preview.set_ratio(ratio)
        if self.mode_combo.currentIndex() == 1 and self.face_results:
            self._apply_current_detection()

    def _load_current_source(self):
        if not self.navigation_indices:
            self.source_label.setText("No source images selected")
            self.preview.set_image(QImage())
            return
        pair = self.pairs[self.navigation_indices[self.current_source_pos]]
        image = QImage(str(pair.image_path))
        self.preview.set_image(image)
        QTimer.singleShot(0, lambda: self.preview.lock_minimum_width_to_displayed_image(64))
        self.source_label.setText(f"Source {self.current_source_pos + 1} / {len(self.navigation_indices)}: {pair.image_path.name}")
        self._apply_current_detection()
        self._update_source_buttons()

    def _apply_current_detection(self):
        if not self.navigation_indices:
            return
        pair_index = self.navigation_indices[self.current_source_pos]
        pair = self.pairs[pair_index]
        faces = self.face_results.get(str(pair.image_path), [])
        if not faces:
            return
        x, y, w, h, _ = faces[0]
        pad = self.padding_spin.value() / 100.0
        _, _, ratio = self._selected_ratio()
        rect = self._fit_face_rect(
            (x, y, w, h), self.preview.image.size(), ratio, pad,
            self.min_width_spin.value(), self.min_height_spin.value(),
        )
        self._set_crop_rect(rect)

    def _set_crop_rect(self, rect):
        self.preview.crop = QRect(rect)
        self.preview.cropChanged.emit(self.preview.crop)
        self.preview.update()

    @staticmethod
    def _fit_face_rect(box, image_size, ratio, padding, min_width=1, min_height=1):
        left, top, right, bottom = fit_crop_to_ratio(
            box, (image_size.width(), image_size.height()), ratio, padding,
            min_width, min_height,
        )
        return QRect(left, top, max(1, right - left), max(1, bottom - top))

    def _change_source(self, delta):
        if not self.source_indices:
            return
        if not self.navigation_indices:
            return
        self.current_source_pos = max(0, min(len(self.navigation_indices) - 1, self.current_source_pos + delta))
        self._load_current_source()

    def _update_source_buttons(self):
        many = len(self.navigation_indices) > 1
        self.prev_source_button.setEnabled(many and self.current_source_pos > 0)
        self.next_source_button.setEnabled(many and self.current_source_pos < len(self.navigation_indices) - 1)

    def _browse_destination(self):
        current = self.destination_edit.text().strip() or str(Path.cwd())
        path = QFileDialog.getExistingDirectory(self, "Select crop destination", current)
        if path:
            self.destination_edit.setText(path)

    def _start_detection(self):
        if not self.source_indices:
            return
        # A dead worker can leave a stale process object behind if the pipe
        # disappears between timer ticks. Reap that stale state so Detect Faces
        # remains usable without reopening the dialog. A live worker is still
        # allowed to finish rather than spawning overlapping native inference.
        if self._detection_process is not None:
            if self._detection_process.is_alive():
                return
            try:
                self._detection_process.join(timeout=0.2)
            except Exception:
                pass
            if self._detection_connection is not None:
                try: self._detection_connection.close()
                except OSError: pass
            self._detection_process = None
            self._detection_connection = None
        # Detect every explicitly selected image for batch face-crop output,
        # but also include the image currently being browsed.  With a single
        # selected image, Previous/Next may browse the full dataset; the
        # previously selected image alone must not remain the only detection
        # target.  De-duplicate by pair index while preserving selection order.
        current_index = self.navigation_indices[self.current_source_pos] if self.navigation_indices else None
        detection_indices = list(self.source_indices)
        if current_index is not None and current_index not in detection_indices:
            detection_indices.append(current_index)
        paths = [self.pairs[i].image_path for i in detection_indices]
        try:
            from ..face_crop_process import start_face_detection_process
            process, connection = start_face_detection_process(paths, MODEL_ROOT, self.confidence_spin.value())
        except Exception as exc:
            QMessageBox.critical(self, "Face Detection", str(exc))
            return
        self._detection_process = process
        self._detection_connection = connection
        self.detect_button.setEnabled(False)
        self.detect_button.setText("Detecting…")
        self.save_button.setEnabled(False)
        self._detection_timer.start(100)

    def _show_detection_phase(self, text, fraction):
        """Downloading or loading the face detector: the button says so."""
        text = str(text)
        short = f"Downloading… {int(fraction * 100)}%" if text.startswith("Downloading") and fraction >= 0 else text
        self.detect_button.setText(short)

    def _poll_detection(self):
        process = self._detection_process
        connection = self._detection_connection
        if process is None or connection is None:
            self._detection_timer.stop(); return
        try:
            has_result = connection.poll()
        except (EOFError, OSError):
            has_result = False
            process_alive = process.is_alive()
            if not process_alive:
                self._detection_timer.stop()
                try: connection.close()
                except OSError: pass
                self._detection_process = None
                self._detection_connection = None
                self.detect_button.setText("Detect Faces")
                self.detect_button.setEnabled(True)
                self.save_button.setEnabled(True)
                QMessageBox.critical(self, "Face Detection", "The face-detection worker ended before returning a result.")
                return
        if has_result:
            try:
                kind, payload = connection.recv()
            except (EOFError, OSError) as exc:
                self._detection_timer.stop()
                try: connection.close()
                except OSError: pass
                process.join(timeout=1)
                self._detection_process = None; self._detection_connection = None
                self.detect_button.setText("Detect Faces")
                self.detect_button.setEnabled(True)
                self.save_button.setEnabled(True)
                QMessageBox.critical(self, "Face Detection", f"Face detection failed while reading the worker result: {exc}")
                return
            if kind == "status":                    # ("status", (text, fraction)): the face detector is downloaded / loaded
                self._show_detection_phase(*payload)
                return
            self._detection_timer.stop()
            try: connection.close()
            except OSError: pass
            process.join(timeout=1)
            self._detection_process = None; self._detection_connection = None
            self.detect_button.setText("Detect Faces")
            self.detect_button.setEnabled(True)
            self.save_button.setEnabled(True)
            if kind == "error":
                QMessageBox.critical(self, "Face Detection", str(payload))
                return
            self.face_results = payload
            detected = sum(1 for faces in payload.values() if faces)
            self.selection_info.setText(f"Detected a face in {detected} of {len(self.source_indices)} selected image(s). The largest face is used per image.")
            # Apply immediately to the currently displayed image. Do not rely
            # on a later dialog reopen or another UI event to refresh geometry.
            self._apply_current_detection()
        elif not process.is_alive():
            self._detection_timer.stop()
            self._detection_process = None; self._detection_connection = None
            self.detect_button.setText("Detect Faces")
            self.detect_button.setEnabled(True)
            self.save_button.setEnabled(True)
            QMessageBox.critical(self, "Face Detection", "The face-detection worker stopped without returning a result.")

    def _write_crop(self, pair, rect, destination: Path, suffix: str):
        from PIL import Image
        destination.mkdir(parents=True, exist_ok=True)
        output = unique_output_path(destination, pair.image_path, suffix)
        temp = output.with_name(f".{output.name}.{uuid.uuid4().hex}.tmp")
        try:
            with Image.open(pair.image_path) as source:
                left, top, right, bottom = rect.left(), rect.top(), rect.right() + 1, rect.bottom() + 1
                crop = source.crop((left, top, right, bottom))
                if output.suffix.lower() in JPEG_EXTENSIONS and crop.mode not in {"RGB", "L"}:
                    crop = crop.convert("RGB")
                format_name = source.format or Image.registered_extensions().get(output.suffix.lower(), "PNG")
            crop.save(temp, format=format_name)
            os.replace(temp, output)
            content, exists = self.owner._caption_for_pair(pair)
            if exists and content.strip():
                csv_path = destination / "captions.csv"
                if csv_path.is_file():
                    import csv as _csv
                    mapping = {}
                    fields = ("filename", "caption")
                    try:
                        with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
                            reader = _csv.DictReader(handle)
                            raw_fields = {f.strip().lower(): f for f in (reader.fieldnames or []) if f}
                            filename_field = next((raw_fields[k] for k in ("filename", "image", "file", "name") if k in raw_fields), None)
                            caption_field = next((raw_fields[k] for k in ("caption", "text", "prompt") if k in raw_fields), None)
                            if filename_field and caption_field:
                                fields = (filename_field, caption_field)
                                mapping = {(row.get(filename_field) or "").strip(): row.get(caption_field) or "" for row in reader if (row.get(filename_field) or "").strip()}
                    except (OSError, UnicodeError, _csv.Error):
                        mapping = {}
                    mapping[output.name] = content
                    buffer = io.StringIO(newline="")
                    writer = _csv.DictWriter(buffer, fieldnames=list(fields))
                    writer.writeheader()
                    writer.writerows({fields[0]: name, fields[1]: text} for name, text in sorted(mapping.items()))
                    atomic_write_text(csv_path, buffer.getvalue())
                else:
                    atomic_write_text(output.with_suffix(".txt"), content)
            return output
        finally:
            temp.unlink(missing_ok=True)

    def _write_provenance(self, destination: Path, entries):
        metadata_dir = destination / ".dataset_studio"
        metadata_dir.mkdir(parents=True, exist_ok=True)
        path = metadata_dir / "crop_metadata.json"
        existing = {}
        if path.is_file():
            try:
                existing = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                existing = {}
        if not isinstance(existing, dict):
            existing = {}
        existing.setdefault("schema", "dataset-studio.crop-metadata")
        existing["version"] = 1
        existing.setdefault("crops", {})
        existing["crops"].update(entries)
        atomic_write_text(path, json.dumps(existing, indent=2, sort_keys=True))

    def _save_crops(self):
        if not self.source_indices:
            return
        destination = Path(self.destination_edit.text().strip()).expanduser()
        if not destination:
            QMessageBox.warning(self, "Crop", "Choose a destination directory.")
            return
        try:
            destination.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            QMessageBox.critical(self, "Crop", f"Could not create destination directory:\n{exc}")
            return
        face_mode = self.mode_combo.currentIndex() == 1
        targets = []
        if face_mode:
            for index in self.source_indices:
                pair = self.pairs[index]
                faces = self.face_results.get(str(pair.image_path), [])
                if not faces:
                    continue
                x, y, w, h, confidence = faces[0]
                _, _, ratio = self._selected_ratio()
                rect = self._fit_face_rect(
                    (x, y, w, h), self._image_for_pair(pair).size(), ratio,
                    self.padding_spin.value() / 100.0,
                    self.min_width_spin.value(), self.min_height_spin.value(),
                )
                targets.append((pair, rect, confidence))
            if not targets:
                QMessageBox.warning(self, "Crop", "No detected faces are available. Run Detect Faces first.")
                return
        else:
            if not self.navigation_indices:
                return
            pair = self.pairs[self.navigation_indices[self.current_source_pos]]
            targets = [(pair, self.preview.crop, None)]

        # The folder watcher must not reload the dataset while we are writing into it.
        with self.owner._auto_reload_paused():
            written = 0; failed = []; metadata = {}; outputs = []
            for pair, rect, confidence in targets:
                try:
                    suffix = "_face" if face_mode else "_crop"
                    output = self._write_crop(pair, rect, destination, suffix)
                    outputs.append((pair, output, rect))
                    metadata[output.name] = {
                        "source": str(pair.image_path),
                        "operation": "face_crop" if face_mode else "manual_crop",
                        "crop": [rect.left(), rect.top(), rect.width(), rect.height()],
                        "aspect_ratio": self._selected_ratio()[1],
                        "padding_percent": self.padding_spin.value() if face_mode else 0,
                        "face_confidence": confidence,
                    }
                    written += 1
                except (OSError, ValueError) as exc:
                    failed.append(f"{pair.image_path.name}: {exc}")
            try:
                self._write_provenance(destination, metadata)
            except (OSError, ValueError) as exc:
                failed.append(f"Metadata: {exc}")
            self.owner._crops_written(outputs, destination)
        message = f"Created {written} crop(s) in {destination}."
        if failed:
            message += f" Failed: {len(failed)}."
        self.owner.status_label.setText(message)
        if failed:
            QMessageBox.warning(self, "Crop completed with errors", message + "\n\n" + "\n".join(failed[:12]))
        else:
            QMessageBox.information(self, "Crop", message)
        self._save_crop_settings()
        # Keep the dialog open. This allows manual crop → save → Next/Previous
        # workflows and lets the user inspect batch face-crop results before closing.

    @staticmethod
    def _image_for_pair(pair):
        return QImage(str(pair.image_path))

    def reject(self):
        self._save_crop_settings()
        if self._detection_process is not None:
            try:
                self._detection_process.terminate()
                self._detection_process.join(timeout=1)
            except Exception:
                pass
            self._detection_process = None
        if self._detection_connection is not None:
            try: self._detection_connection.close()
            except OSError: pass
            self._detection_connection = None
        self._detection_timer.stop()
        super().reject()
