from pathlib import Path

from _source import read_source


ROOT = Path(__file__).parents[1]


def test_crop_preview_uses_minimum_crop_and_resizable_splitter():
    source = read_source("app/dialogs.py")
    assert "self.MIN_CROP_WIDTH = 64" in source
    assert "self.MIN_CROP_HEIGHT = 64" in source
    assert "self.crop_splitter = QSplitter(Qt.Horizontal)" in source
    assert "self.crop_splitter.setStretchFactor(0, 1)" in source


def test_crop_dialog_navigation_uses_selected_source_state():
    source = read_source("app/windows/mixins/file_ops.py")
    assert 'self.thumbnails.selected_pair_indices()' in source
    dialog = read_source("app/dialogs.py")
    assert 'self.prev_source_button.clicked.connect(lambda: self._change_source(-1))' in dialog
    assert 'self.next_source_button.clicked.connect(lambda: self._change_source(1))' in dialog


def test_face_detector_uses_known_working_model_asset_names():
    source = read_source("app/face_crop_process.py")
    assert 'res10_300x300_ssd_iter_140000.caffemodel' in source
    assert 'res10_300x300_ssd_iter_140000_fp16.caffemodel' not in source
    assert 'MODEL_SHA1 = \"15aa726b4d46d9f023526d85537db81cbc8dd566\"' in source


def test_crop_preview_initializes_displayed_ratio_before_loading_image():
    source = read_source("app/dialogs.py")
    assert 'self.ratio_combo.setCurrentText("1:1 — Square")' in source
    assert 'self.preview.set_ratio(1.0)' in source


def test_crop_preview_splitter_leaves_useful_resize_range():
    source = read_source("app/dialogs.py")
    assert 'controls_widget.setMinimumWidth(300)' in source
    assert 'controls_widget.setMaximumWidth(620)' in source
    assert 'self.crop_splitter.setCollapsible(0, False)' in source
    assert 'self.crop_splitter.setCollapsible(1, False)' in source
    assert 'self.setMinimumWidth(max(self.minimumWidth(), 440, display.width() + int(extra)))' in source
    assert 'self.crop_splitter.setChildrenCollapsible(False)' in source


def test_crop_navigation_has_dataset_fallback_for_single_selection():
    source = read_source("app/dialogs.py")
    assert 'self.navigation_indices = list(range(len(self.pairs)))' in source
    assert 'self.navigation_indices = list(self.source_indices)' in source
    assert 'len(self.navigation_indices) - 1' in source


def test_crop_save_keeps_dialog_open():
    source = read_source("app/dialogs.py")
    crop_dialog = source[source.index('class CropDialog('):]
    save_start = crop_dialog.index('    def _save_crops(self):')
    save_end = crop_dialog.index("    @staticmethod\n    def _image_for_pair", save_start)
    save_block = crop_dialog[save_start:save_end]
    assert 'self.accept()' not in save_block
    assert 'Keep the dialog open' in save_block


def test_crop_clicking_outside_selection_is_inert():
    source = read_source("app/dialogs.py")
    block = source[source.index("    def mousePressEvent(self, event):"):source.index("    def mouseMoveEvent", source.index("    def mousePressEvent(self, event):"))]
    assert 'if mode is None:' in block
    assert 'self.crop = QRect(point, point)' not in block
    assert 'return' in block


def test_crop_dialog_exposes_configurable_minimum_dimensions():
    source = read_source("app/dialogs.py")
    assert 'self.min_width_spin = QSpinBox()' in source
    assert 'self.min_height_spin = QSpinBox()' in source
    assert 'self.min_width_spin.setValue(256)' in source
    assert 'self.min_height_spin.setValue(256)' in source
    assert 'self._sync_minimum_size_to_ratio()' in source
    assert 'self.preview.set_min_crop_size(self.min_width_spin.value(), self.min_height_spin.value())' in source


def test_ai_face_crop_passes_minimum_dimensions():
    source = read_source("app/dialogs.py")
    assert 'self.min_width_spin.value(), self.min_height_spin.value(),' in source
    assert 'min_width=1, min_height=1' in source


def test_images_tab_is_omitted_when_directory_has_no_images():
    source = read_source("app/windows/mixins/file_ops/directory_navigation.py")
    start = source.index('    def _update_directory_navigation_ui')
    end = source.find('\n    def ', start + 1)
    block = source[start:end if end != -1 else None]
    assert 'if self.pairs:' in block
    assert 'self.directory_view_tabs.addTab(f"Images ({len(self.pairs)})")' in block



def test_directory_tabs_use_explicit_tab_kind_when_images_are_absent():
    source = read_source("app/windows/mixins/file_ops.py")
    assert 'self.directory_view_tabs.setTabData(directory_tab, "directories")' in source
    assert 'tab_kind = self.directory_view_tabs.tabData(index)' in source
    assert 'tab_kind == "directories"' in source



def test_crop_preview_minimum_width_is_monotonic_after_layout():
    source = read_source("app/dialogs.py")
    assert 'self.setMinimumWidth(max(self.minimumWidth(), 440, display.width() + int(extra)))' in source
    assert 'QTimer.singleShot(0, lambda: self.preview.lock_minimum_width_to_displayed_image(64))' in source


def test_crop_size_status_is_displayed_separately_from_inputs():
    source = read_source("app/dialogs.py")
    assert 'self.crop_size_label = QLabel("Crop size: —")' in source
    assert 'self.preview.cropChanged.connect(self._update_crop_size_label)' in source
    assert 'f"Crop size: {rect.width()} × {rect.height()} px"' in source


def test_face_detection_applies_current_result_directly():
    source = read_source("app/dialogs.py")
    start = source.index('    def _apply_current_detection')
    end = source.index('    @staticmethod\n    def _fit_face_rect', start)
    block = source[start:end]
    assert 'self._set_crop_rect(rect)' in block
    assert 'if not self.navigation_indices:' in block
    assert 'if not self.source_indices:' not in block


def test_face_crop_ratio_stays_correct_with_minimum_size():
    from app.crop_utils import fit_crop_to_ratio
    rect = fit_crop_to_ratio((270, 80, 230, 270), (768, 1152), 1.0, 0.15, 256, 256)
    width = rect[2] - rect[0]
    height = rect[3] - rect[1]
    assert width >= 256 and height >= 256
    assert width == height


def test_face_crop_minimum_rectangle_remains_centered_on_face():
    from app.crop_utils import fit_crop_to_ratio
    rect = fit_crop_to_ratio((270, 80, 230, 270), (768, 1152), 1.0, 0.15, 256, 256)
    cx = (rect[0] + rect[2]) / 2
    cy = (rect[1] + rect[3]) / 2
    assert abs(cx - 385) < 1
    assert abs(cy - 215) < 1


def test_face_detection_includes_current_browsed_image():
    source = read_source("app/dialogs.py")
    start = source.index('    def _start_detection(self):')
    end = source.index('    def _poll_detection(self):', start)
    block = source[start:end]
    assert 'current_index = self.navigation_indices[self.current_source_pos]' in block
    assert 'if current_index is not None and current_index not in detection_indices:' in block
    assert 'detection_indices.append(current_index)' in block


def test_crop_dialog_uses_native_breeze_controls_without_stylesheet_overrides():
    source = read_source("app/dialogs.py")
    start = source.index('class CropDialog(')
    end = source.index('class ImagePreviewDialog(', start)
    block = source[start:end]
    assert 'controls_widget.setStyleSheet(' not in block
    assert 'crop_group = QGroupBox("Crop")' in block
    assert 'face_group = QGroupBox("Face detection")' in block
    assert 'nav_group = QGroupBox("Source navigation")' in block
    assert 'output_group = QGroupBox("Output")' in block


def test_face_detection_reaps_dead_worker_before_starting_again():
    source = read_source("app/dialogs.py")
    start = source.index('    def _start_detection(self):')
    end = source.index('    def _poll_detection(self):', start)
    block = source[start:end]
    assert 'if self._detection_process.is_alive():' in block
    assert 'self._detection_process.join(timeout=0.2)' in block
    assert 'self._detection_process = None' in block
    assert 'self._detection_connection = None' in block


def test_face_detector_user_agent_matches_release_version():
    source = read_source("app/face_crop_process.py")
    assert 'DatasetStudio/2.7.5' in source
    assert 'DatasetStudio/2.7.4' not in source


def test_crop_ratios_are_grouped_for_user_discovery():
    source = read_source("app/dialogs.py")
    assert 'RATIO_GROUPS = {' in source
    assert '"Portrait": {"1:2", "3:4", "2:3", "9:16"}' in source
    assert '"Landscape": {"4:3", "3:2", "16:9"}' in source
    assert 'add_ratio_item("1:1 — Square", 1.0, 2)' in source
    assert 'heading.setEnabled(False)' in source


def test_unified_scaling_supports_both_directions():
    source = read_source("app/windows/mixins/file_ops.py")
    assert 'def scale_current_image(self):' in source
    assert 'def scale_images(self, indices=None, single=False):' in source
    assert 'def batch_scale_images(self):' in source
    assert 'Image.Resampling.LANCZOS' in source


def test_scale_commands_use_unified_labels():
    appearance = read_source("app/windows/mixins/appearance.py")
    main_window = read_source("app/main_window.py")
    assert 'image_menu.addAction("Scale Images…")' in appearance
    assert 'tools_menu.addAction("Batch Scale Images…")' in appearance
    # 2.13.24: the Tools-tab buttons became the Image menu's actions (same unified labels).
    assert '"Scale Image…"' in main_window
    assert '"Batch Scale Images…"' in main_window
