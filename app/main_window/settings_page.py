from __future__ import annotations

from ..ui.themed_slider import ThemedSlider
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QPalette

from ..ui.switch import ToggleSwitch
from .. import fonts
from PySide6.QtWidgets import (
    QComboBox, QFontComboBox, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSizePolicy,
    QSpinBox, QVBoxLayout,
)


class SettingsPageBuilderMixin:
    """Builds the individual settings groups into whatever layout it is given.

    ``SettingsDialog`` (app/dialogs/settings_dialog.py) owns the pages and calls these
    lazily the first time the window is opened. Widget attribute names
    (``settings_auto_number``, ``scale_up_combo`` ...) are unchanged, but they only exist
    after the first open, so code outside this module must use ``hasattr``/``getattr``.
    """

    def _build_storage_settings(self, settings_layout):
        storage_group = QGroupBox("Caption Storage")
        storage_group.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        storage_layout = QVBoxLayout(storage_group)
        storage_layout.setContentsMargins(8, 8, 8, 8)
        self.caption_storage_button = QPushButton("Caption Storage…")
        self.caption_storage_button.clicked.connect(self.choose_caption_storage)
        storage_layout.addWidget(self.caption_storage_button)
        storage_note = QLabel("Choose whether captions are stored in paired .txt files or a dataset CSV file.")
        storage_note.setWordWrap(True)
        storage_note.setObjectName("mutedLabel")
        storage_layout.addWidget(storage_note)
        settings_layout.addWidget(storage_group)

    def _build_behavior_settings(self, settings_layout):
        behavior_group = QGroupBox("Behavior")
        behavior_group.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        behavior_layout = QVBoxLayout(behavior_group)
        behavior_layout.setContentsMargins(8, 8, 8, 8)
        self.settings_auto_number = ToggleSwitch("Auto-number imported files")
        self.settings_auto_number.setChecked(self.auto_number_imports)
        self.settings_auto_number.toggled.connect(self.toggle_auto_number_imports)
        behavior_layout.addWidget(self.settings_auto_number)
        behavior_note = QLabel("Automatically assign sequential names when importing images into a dataset.")
        behavior_note.setWordWrap(True)
        behavior_note.setObjectName("mutedLabel")
        behavior_layout.addWidget(behavior_note)
        settings_layout.addWidget(behavior_group)

    def _build_rating_settings(self, settings_layout):
        rating_group = QGroupBox("Content Rating")
        rating_group.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        rating_layout = QVBoxLayout(rating_group)
        rating_layout.setContentsMargins(8, 8, 8, 8)
        self.settings_auto_content_rating = ToggleSwitch("Automatically rate new and unrated images with WD14")
        self.settings_auto_content_rating.setChecked(self.auto_content_rating)
        self.settings_auto_content_rating.toggled.connect(self.toggle_auto_content_rating)
        rating_layout.addWidget(self.settings_auto_content_rating)
        note = QLabel("Ratings are stored by SHA-256 in the hidden .dataset_studio/content_rating.json file. Known SHA values are skipped.")
        note.setWordWrap(True); note.setObjectName("mutedLabel")
        rating_layout.addWidget(note)
        self.settings_count_suggestive = ToggleSwitch("Pre-Upload Check: count \"suggestive\" images as a problem")
        self.settings_count_suggestive.setChecked(self.settings.value("rating/count_suggestive", True, type=bool))
        self.settings_count_suggestive.toggled.connect(lambda on: (self.settings.setValue("rating/count_suggestive", bool(on)), self._settings_changed()))
        rating_layout.addWidget(self.settings_count_suggestive)
        near_row = QHBoxLayout()
        near_label = QLabel("Near-duplicate distance (0-16 bits of 64):")
        near_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.settings_near_distance = QSpinBox()
        self.settings_near_distance.setRange(0, 16)
        self.settings_near_distance.setValue(max(0, min(16, self.settings.value("duplicates/near_distance", 4, type=int))))
        self.settings_near_distance.setToolTip("How different two pictures may be and still count as near-duplicates. 0 = only identical hashes. Higher finds more, and more false matches.")
        self.settings_near_distance.valueChanged.connect(lambda v: (self.settings.setValue("duplicates/near_distance", int(v)), self._settings_changed()))
        near_row.addWidget(near_label, 1); near_row.addWidget(self.settings_near_distance)
        rating_layout.addLayout(near_row)
        self.recheck_content_ratings_button = QPushButton("Recheck All Content Ratings…")
        self.recheck_content_ratings_button.clicked.connect(self.recheck_all_content_ratings)
        rating_layout.addWidget(self.recheck_content_ratings_button)
        settings_layout.addWidget(rating_group)

    def _build_suggestion_settings(self, settings_layout):
        caption_suggestions_group = QGroupBox("Caption Tag Suggestions")
        caption_suggestions_group.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        caption_suggestions_layout = QVBoxLayout(caption_suggestions_group)
        caption_suggestions_layout.setContentsMargins(8, 8, 8, 8)
        caption_suggestions_layout.setSpacing(6)
        suggestion_row = QHBoxLayout()
        suggestion_label = QLabel("Maximum visible suggestions:")
        suggestion_label.setWordWrap(True)
        suggestion_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.tag_suggestion_limit_spin = QSpinBox()
        self.tag_suggestion_limit_spin.setRange(1, 50)
        self.tag_suggestion_limit_spin.setValue(self.tag_suggestion_limit)
        self.tag_suggestion_limit_spin.setSuffix(" tags")
        self.tag_suggestion_limit_spin.valueChanged.connect(self._set_tag_suggestion_limit)
        suggestion_row.addWidget(suggestion_label, 1)
        suggestion_row.addWidget(self.tag_suggestion_limit_spin, 0)
        caption_suggestions_layout.addLayout(suggestion_row)
        self.allow_duplicate_tags_check = ToggleSwitch("Allow the same tag more than once in a caption")
        self.allow_duplicate_tags_check.setChecked(self.allow_duplicate_tags)
        self.allow_duplicate_tags_check.toggled.connect(self._set_allow_duplicate_tags)
        caption_suggestions_layout.addWidget(self.allow_duplicate_tags_check)
        duplicate_note = QLabel("When disabled, duplicate comma-separated tags are removed\nwhen a caption is saved.")
        duplicate_note.setWordWrap(True)
        duplicate_note.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        caption_suggestions_layout.addWidget(duplicate_note)
        settings_layout.addWidget(caption_suggestions_group)

    def _build_font_settings(self, settings_layout):
        font_group = QGroupBox("Font Size")
        font_group.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        font_layout = QVBoxLayout(font_group)
        font_layout.setContentsMargins(8, 8, 8, 8)
        font_layout.setSpacing(6)
        font_heading = QLabel("Font Size")
        font_heading.setObjectName("sectionHeading")
        font_heading.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        font_layout.addWidget(font_heading)
        # Keep this explanatory copy independent of the long natural-line size
        # hint.  It is explicitly allowed to shrink and wrap inside the
        # settings viewport rather than forcing the settings page wider.
        font_note = QLabel(
            "Permanent sizes for the text areas.\n"
            "Temporary Ctrl+Scroll, Ctrl+Plus, and Ctrl+Minus changes affect "
            "the focused text area only."
        )
        font_note.setWordWrap(True)
        font_note.setMinimumWidth(0)
        font_note.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        font_layout.addWidget(font_note)

        def font_row(label_text, spin):
            row = QHBoxLayout()
            label = QLabel(label_text)
            label.setWordWrap(True)
            label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            row.addWidget(label, 1)
            row.addWidget(spin, 0)
            font_layout.addLayout(row)

        self.preview_font_spin = QSpinBox(); self.preview_font_spin.setRange(6, 32); self.preview_font_spin.setValue(self.preview_font_size); self.preview_font_spin.setSuffix(" pt")
        self.edit_font_spin = QSpinBox(); self.edit_font_spin.setRange(6, 32); self.edit_font_spin.setValue(self.edit_font_size); self.edit_font_spin.setSuffix(" pt")
        self.metadata_font_spin = QSpinBox(); self.metadata_font_spin.setRange(6, 32); self.metadata_font_spin.setValue(self.metadata_font_size); self.metadata_font_spin.setSuffix(" pt")
        self.tag_card_font_spin = QSpinBox(); self.tag_card_font_spin.setRange(6, 24); self.tag_card_font_spin.setValue(self.tag_card_font_size); self.tag_card_font_spin.setSuffix(" pt")
        self.preview_font_spin.valueChanged.connect(lambda v: self.set_permanent_font_size("preview", v))
        self.edit_font_spin.valueChanged.connect(lambda v: self.set_permanent_font_size("edit", v))
        self.metadata_font_spin.valueChanged.connect(lambda v: self.set_permanent_font_size("metadata", v))
        self.tag_card_font_spin.valueChanged.connect(lambda v: self.set_permanent_font_size("tag_cards", v))
        font_row("Saved Caption / Preview:", self.preview_font_spin)
        font_row("Edit Caption:", self.edit_font_spin)
        font_row("Metadata:", self.metadata_font_spin)
        font_row("Tag Manager cards:", self.tag_card_font_spin)
        settings_layout.addWidget(font_group)

    def _build_scaling_settings(self, settings_layout):
        scaling_group = QGroupBox("Image Scaling")
        scaling_layout = QVBoxLayout(scaling_group)
        scaling_layout.setContentsMargins(12, 12, 12, 12)
        scaling_layout.setSpacing(8)
        scaling_note = QLabel("Choose the Pillow resampling filter independently for upscaling and downscaling.")
        scaling_note.setWordWrap(True); scaling_note.setObjectName("mutedLabel")
        scaling_layout.addWidget(scaling_note)
        def scaling_row(label_text, current, items, slot):
            row = QHBoxLayout(); row.setSpacing(10)
            label = QLabel(label_text); label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            combo = QComboBox(); combo.addItems(items); combo.setCurrentText(current)
            combo.currentTextChanged.connect(slot)
            row.addWidget(label, 1); row.addWidget(combo, 0)
            scaling_layout.addLayout(row)
            return combo
        methods = ["Nearest Neighbor", "Box", "Bilinear", "Hamming", "Bicubic (Recommended)", "Lanczos"]
        self.scale_up_combo = scaling_row("Upscaling:", self._scale_method_label(self.scale_up_method), methods, self._set_scale_up_method)
        self.scale_down_combo = scaling_row("Downscaling:", self._scale_method_label(self.scale_down_method), methods, self._set_scale_down_method)
        recommendation = QLabel("Recommended: Bicubic for upscaling; Lanczos for downscaling.")
        recommendation.setWordWrap(True); recommendation.setObjectName("mutedLabel")
        scaling_layout.addWidget(recommendation)
        model_row = QHBoxLayout(); model_row.setSpacing(8)
        model_label = QLabel("AI upscaler model:")
        self.settings_upscale_model = QLineEdit(str(self.settings.value("scale/model_path", "") or ""))
        self.settings_upscale_model.setReadOnly(True)
        self.settings_upscale_model.setPlaceholderText("None (use the filters above)")
        browse_model = QPushButton("Browse…"); clear_model = QPushButton("Clear")
        get_model = QPushButton("Get a Model…")
        get_model.clicked.connect(self._get_upscale_model)
        browse_model.clicked.connect(self._browse_upscale_model)
        clear_model.clicked.connect(lambda: self._set_upscale_model_path(""))
        model_row.addWidget(model_label); model_row.addWidget(self.settings_upscale_model, 1)
        model_row.addWidget(get_model); model_row.addWidget(browse_model); model_row.addWidget(clear_model)
        scaling_layout.addLayout(model_row)
        model_note = QLabel("An ONNX super-resolution model (e.g. a Real-ESRGAN export) can replace the upscaling filter "
                            "in the Scale window. It runs in a separate process in tiles, so its memory is freed afterwards; "
                            "downscaling always uses the filter.")
        model_note.setWordWrap(True); model_note.setObjectName("mutedLabel")
        scaling_layout.addWidget(model_note)
        settings_layout.addWidget(scaling_group)

    def _build_session_settings(self, settings_layout):
        session_group = QGroupBox("Session")
        session_layout = QVBoxLayout(session_group)
        session_layout.setContentsMargins(12, 12, 12, 12); session_layout.setSpacing(8)
        self.settings_restore_session = ToggleSwitch("Restore the last session on startup")
        self.settings_restore_session.setChecked(self.restore_last_session)
        self.settings_restore_session.toggled.connect(self._set_restore_last_session)
        session_layout.addWidget(self.settings_restore_session)
        session_note = QLabel("Reopens the last directory and image when they are still available.")
        session_note.setWordWrap(True); session_note.setObjectName("mutedLabel")
        session_layout.addWidget(session_note)
        settings_layout.addWidget(session_group)

    def _build_misc_settings(self, settings_layout):
        miscellaneous_group = QGroupBox("Miscellaneous")
        miscellaneous_layout = QVBoxLayout(miscellaneous_group)
        miscellaneous_layout.setContentsMargins(12, 12, 12, 12)
        miscellaneous_layout.setSpacing(8)
        splash_row = QHBoxLayout()
        splash_label = QLabel("Startup splash delay:")
        splash_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.settings_splash_delay = QSpinBox()
        self.settings_splash_delay.setRange(0, 10000)
        self.settings_splash_delay.setValue(self.startup_splash_delay_ms)
        self.settings_splash_delay.setSuffix(" ms")
        self.settings_splash_delay.setToolTip("Keep the launch screen visible for this additional time. Changes apply on the next launch.")
        self.settings_splash_delay.valueChanged.connect(self._set_startup_splash_delay)
        splash_row.addWidget(splash_label, 1)
        splash_row.addWidget(self.settings_splash_delay)
        miscellaneous_layout.addLayout(splash_row)
        splash_note = QLabel("Changes apply the next time Dataset Studio starts.")
        splash_note.setWordWrap(True)
        splash_note.setObjectName("mutedLabel")
        miscellaneous_layout.addWidget(splash_note)
        motion_row = QHBoxLayout()
        motion_label = QLabel("Animation duration:")
        motion_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.settings_motion_duration = QSpinBox()
        self.settings_motion_duration.setRange(0, 600)
        self.settings_motion_duration.setValue(self.settings.value("ui/motion_duration_ms", 180, type=int))
        self.settings_motion_duration.setSuffix(" ms")
        self.settings_motion_duration.valueChanged.connect(lambda value: (self.settings.setValue("ui/motion_duration_ms", int(value)), self.settings_write_queue.changed()))
        motion_row.addWidget(motion_label, 1)
        motion_row.addWidget(self.settings_motion_duration)
        miscellaneous_layout.addLayout(motion_row)
        self.settings_animation_manager = QPushButton("Animation Manager…")
        self.settings_animation_manager.setToolTip("Switch each animation on or off, and change its length and movement.")
        self.settings_animation_manager.clicked.connect(self.open_animation_manager)
        miscellaneous_layout.addWidget(self.settings_animation_manager)
        settings_layout.addWidget(miscellaneous_group)

    def _build_appearance_settings(self, settings_layout):
        appearance_group = QGroupBox("Appearance")
        appearance_group.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        appearance_layout = QVBoxLayout(appearance_group)
        appearance_layout.setContentsMargins(8, 8, 8, 8)
        self.settings_theme_button = QPushButton("Application Theme…")
        self.settings_theme_button.clicked.connect(self.choose_theme)
        appearance_layout.addWidget(self.settings_theme_button)
        self.settings_accent_button = QPushButton("Accent Color…")
        self.settings_accent_button.clicked.connect(self.choose_accent_color)
        appearance_layout.addWidget(self.settings_accent_button)
        self.settings_system_accent = ToggleSwitch("Use System Accent Color")
        self.settings_system_accent.setChecked(self.use_system_accent_color)
        self.settings_system_accent.toggled.connect(self.toggle_system_accent_color)
        appearance_layout.addWidget(self.settings_system_accent)
        self._build_corner_settings(appearance_layout)
        settings_layout.addWidget(appearance_group)
        self._build_font_family_settings(settings_layout)
        self._build_color_settings(settings_layout)
        self._build_widget_opacity_settings(settings_layout)
        self._build_blur_settings(settings_layout)

    def _build_widget_opacity_settings(self, settings_layout):
        group = QGroupBox("Widget Background")
        group.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        layout = QVBoxLayout(group)
        layout.setContentsMargins(8, 8, 8, 8)
        row = QHBoxLayout(); row.setSpacing(10)
        row.addWidget(QLabel("Widget background opacity:"))
        self.settings_widget_opacity = ThemedSlider(Qt.Horizontal)
        self.settings_widget_opacity.setRange(0, 100)
        self.settings_widget_opacity.setValue(self.widget_opacity)
        self.settings_widget_opacity.setToolTip("100% is solid. Lower lets what is behind show through the caption box, lists, buttons, floating buttons and tab pages. Text stays solid.")
        self.settings_widget_opacity_value = QLabel(f"{self.widget_opacity}%")
        self.settings_widget_opacity.valueChanged.connect(lambda v: self.settings_widget_opacity_value.setText(f"{v}%"))
        self.settings_widget_opacity.valueChanged.connect(self.set_widget_opacity)
        row.addWidget(self.settings_widget_opacity, 1); row.addWidget(self.settings_widget_opacity_value)
        layout.addLayout(row)
        note = QLabel("Applies to the background of the caption box, lists, buttons, floating image buttons and tab pages. "
                      "Text, borders and the window background are not changed (the window has its own transparency below). "
                      "Low values only look right when the window itself is see-through.")
        note.setWordWrap(True); note.setObjectName("mutedLabel")
        layout.addWidget(note)
        settings_layout.addWidget(group)

    def _build_blur_settings(self, settings_layout):
        from .. import window_effects
        group = QGroupBox("Window Background")
        group.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        layout = QVBoxLayout(group)
        layout.setContentsMargins(8, 8, 8, 8)
        # Transparency works on any desktop that composites windows; the blur behind it is KDE only.
        # Since 2.17.2 this is a switch (it was a slider, 2.14.13-2.17.1): on = see-through window background, off = solid.
        # The caption box, lists, buttons and so on have their own slider: "Widget background opacity" (Appearance).
        self.settings_blur_opacity = ToggleSwitch("See-through window background")
        self.settings_blur_opacity.setChecked(self.blur_opacity < 100)
        self.settings_blur_opacity.setToolTip("On lets the desktop show through the window background. Off is a solid window. Widgets have their own slider.")
        self.settings_blur_opacity.toggled.connect(self.set_window_see_through)
        layout.addWidget(self.settings_blur_opacity)
        self.settings_blur_check = ToggleSwitch("Blur what is behind the window (KDE Plasma)")
        self.settings_blur_check.setChecked(bool(self.blur_background))
        self.settings_blur_check.toggled.connect(self.set_blur_background)
        layout.addWidget(self.settings_blur_check)
        self.settings_frost_check = ToggleSwitch("Frosted glass look (fine grain and soft sheen)")
        self.settings_frost_check.setChecked(bool(self.blur_frost))
        self.settings_frost_check.toggled.connect(self.set_blur_frost)
        layout.addWidget(self.settings_frost_check)
        self._build_tint_controls(layout)
        contrast_row = QHBoxLayout(); contrast_row.setSpacing(10)
        contrast_row.addWidget(QLabel("Text colour on the see-through window:"))
        self.settings_text_contrast = QComboBox()
        for key, label in window_effects.TEXT_MODES:
            self.settings_text_contrast.addItem(label, key)
        self.settings_text_contrast.setCurrentIndex(max(0, self.settings_text_contrast.findData(self.text_contrast)))
        self.settings_text_contrast.setToolTip("Automatic picks light or dark text from the tint. Choose one if it guesses wrong over your wallpaper.")
        self.settings_text_contrast.currentIndexChanged.connect(lambda _i: self.set_text_contrast(self.settings_text_contrast.currentData()))
        contrast_row.addWidget(self.settings_text_contrast, 1)
        layout.addLayout(contrast_row)
        self.settings_keep_solid = ToggleSwitch("Make the window more solid when needed to keep text readable")
        self.settings_keep_solid.setChecked(bool(self.keep_text_solid))
        self.settings_keep_solid.setToolTip("Over a very bright or very dark wallpaper the transparency is limited (about 55-65 % solid), which hides most of the blur. Off = the see-through level is exact.")
        self.settings_keep_solid.toggled.connect(self.set_keep_text_solid)
        layout.addWidget(self.settings_keep_solid)
        reason = window_effects.blur_unavailable_reason()
        note = QLabel(
            "Switch on to see through the window; the tint and frost below show on a see-through window. "
            "The blur is done by KWin, so it adds no memory to Dataset Studio; it needs KDE Plasma with the Blur desktop effect on."
            + (f"\n\nBlur is unavailable here: {reason}." if reason else "")
        )
        note.setWordWrap(True); note.setObjectName("mutedLabel")
        layout.addWidget(note)
        if reason:
            self.settings_blur_check.setEnabled(False)
        self._sync_tint_controls()
        settings_layout.addWidget(group)

    def _build_font_family_settings(self, settings_layout):
        """Settings > Appearance > Font: follow the system, pick a curated style, or any installed family (app/fonts.py)."""
        group = QGroupBox("Font")
        group.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        layout = QVBoxLayout(group)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)
        self.settings_font_sync = ToggleSwitch("Match the system font")
        self.settings_font_sync.setToolTip("Use the font set in your desktop (System Settings > Fonts). A change there shows here at once.")
        self.settings_font_sync.toggled.connect(lambda on: self.set_ui_font_option("ui/font_sync", bool(on)))
        layout.addWidget(self.settings_font_sync)

        def row(text, widget):
            line = QHBoxLayout(); line.setSpacing(10)
            label = QLabel(text); label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            line.addWidget(label, 1); line.addWidget(widget, 0)
            layout.addLayout(line)

        self.settings_font_preset = QComboBox()
        available = fonts.installed_families()
        for key, (label, _families, hint) in fonts.PRESETS.items():
            found = fonts.preset_family(key, available)
            self.settings_font_preset.addItem(f"{label}  ({found or 'not installed'})", key)
            self.settings_font_preset.setItemData(self.settings_font_preset.count() - 1, hint, Qt.ToolTipRole)
        self.settings_font_preset.addItem("Custom family…", "custom")
        self.settings_font_preset.setMinimumWidth(260)
        self.settings_font_preset.currentIndexChanged.connect(self._font_preset_chosen)
        row("Style:", self.settings_font_preset)

        self.settings_font_family = QFontComboBox()
        self.settings_font_family.setMinimumWidth(260)
        self.settings_font_family.currentFontChanged.connect(lambda font: self.set_ui_font_option("ui/font_family", font.family()))
        row("Family:", self.settings_font_family)

        self.settings_font_size = QSpinBox()
        self.settings_font_size.setRange(0, fonts.SIZE_MAX)
        self.settings_font_size.setSpecialValueText("System size")
        self.settings_font_size.setSuffix(" pt")
        self.settings_font_size.valueChanged.connect(lambda v: self.set_ui_font_option("ui/font_size", int(v)))
        row("Interface size:", self.settings_font_size)

        self.settings_font_sample = QLabel()
        self.settings_font_sample.setWordWrap(True)
        self.settings_font_sample.setObjectName("mutedLabel")
        layout.addWidget(self.settings_font_sample)
        note = QLabel("Styles list several families; the first one installed on this computer is used. "
                      "The caption boxes follow the family but keep the sizes set on the Editor page.")
        note.setWordWrap(True); note.setObjectName("mutedLabel")
        layout.addWidget(note)
        settings_layout.addWidget(group)
        self._sync_font_controls()

    def _font_preset_chosen(self, _index):
        key = self.settings_font_preset.currentData()
        if key == "custom":
            family = self.settings_font_family.currentFont().family()
            self.settings.setValue("ui/font_family", family)
            self.set_ui_font_option("ui/font_family", family)
        else:
            self.settings.setValue("ui/font_family", "")
            self.settings.setValue("ui/font_preset", key)
            self.set_ui_font_option("ui/font_preset", key)

    def _build_corner_settings(self, layout):
        row = QHBoxLayout(); row.setSpacing(10)
        row.addWidget(QLabel("Rounded corners:"))
        self.settings_corner_radius = ThemedSlider(Qt.Horizontal)
        self.settings_corner_radius.setRange(0, 10)
        self.settings_corner_radius.setValue(self.corner_radius)
        self.settings_corner_value = QLabel("off" if not self.corner_radius else f"{self.corner_radius} px")
        self.settings_corner_radius.valueChanged.connect(lambda v: self.settings_corner_value.setText("off" if not v else f"{v} px"))
        self.settings_corner_radius.valueChanged.connect(self.set_corner_radius)
        row.addWidget(self.settings_corner_radius, 1); row.addWidget(self.settings_corner_value)
        layout.addLayout(row)
        note = QLabel("A slight rounding like the Breeze theme. 0 keeps the plain native look.")
        note.setWordWrap(True); note.setObjectName("mutedLabel")
        layout.addWidget(note)
        self.settings_round_images = ToggleSwitch("Round pictures too")
        self.settings_round_images.setToolTip("Give the strip thumbnails, the Browse tiles and the main image the same rounded corners. Needs Rounded corners above 0.")
        self.settings_round_images.setChecked(self.round_images)
        self.settings_round_images.toggled.connect(self.set_round_images)
        layout.addWidget(self.settings_round_images)

    def _build_model_settings(self, settings_layout):
        models_group = QGroupBox("AI Models")
        models_group.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        models_layout = QVBoxLayout(models_group)
        models_layout.setContentsMargins(8, 8, 8, 8)
        self.settings_delete_model_button = QPushButton("Delete Local AI Model…")
        self.settings_delete_model_button.clicked.connect(self.delete_model_dialog)
        models_layout.addWidget(self.settings_delete_model_button)
        model_note = QLabel("AI caption generation settings are presented when you start a generation task.")
        model_note.setWordWrap(True)
        model_note.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        models_layout.addWidget(model_note)
        settings_layout.addWidget(models_group)

    def _finish_workspace(self, right, workspace):
        right.setMinimumWidth(600)
        right.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        workspace.addWidget(right)
        workspace.setStretchFactor(0, 0)
        workspace.setStretchFactor(1, 1)
        workspace.splitterMoved.connect(self._workspace_splitter_moved)
        QTimer.singleShot(0, self._restore_workspace_layout)

    def _build_diagnostics_settings(self, settings_layout):
        group = QGroupBox("Diagnostic Logging")
        group.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        layout = QVBoxLayout(group)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)
        self.settings_log_enabled = ToggleSwitch("Log application activity to a file")
        self.settings_log_enabled.setChecked(self.diagnostics_log_enabled)
        self.settings_log_enabled.toggled.connect(self.set_diagnostics_logging)
        layout.addWidget(self.settings_log_enabled)
        row = QHBoxLayout()
        row_label = QLabel("Detail:")
        row_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.settings_log_level = QComboBox()
        self.settings_log_level.addItem("Events (recommended)", "events")
        self.settings_log_level.addItem("Trace: every function call (very verbose)", "trace")
        self.settings_log_level.setCurrentIndex(max(0, self.settings_log_level.findData(self.diagnostics_log_level)))
        self.settings_log_level.currentIndexChanged.connect(lambda _i: self.set_diagnostics_level(self.settings_log_level.currentData()))
        row.addWidget(row_label, 1)
        row.addWidget(self.settings_log_level, 0)
        layout.addLayout(row)
        self.settings_log_path = QLabel()
        self.settings_log_path.setWordWrap(True)
        self.settings_log_path.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.settings_log_path.setObjectName("mutedLabel")
        layout.addWidget(self.settings_log_path)
        buttons = QHBoxLayout()
        self.settings_log_open = QPushButton("Open Log Folder")
        self.settings_log_open.clicked.connect(self.open_log_folder)
        self.settings_log_clear = QPushButton("Clear Logs")
        self.settings_log_clear.clicked.connect(self.clear_diagnostic_logs)
        buttons.addWidget(self.settings_log_open)
        buttons.addWidget(self.settings_log_clear)
        layout.addLayout(buttons)
        note = QLabel("Off by default. Records UI actions, window events, status messages, settings changes, file writes, "
                      "directory scans, memory trims, Qt warnings and errors. Trace adds every application function call. "
                      "Text you type and caption contents are never logged; file names and paths are. "
                      "Also available at startup with DATASET_STUDIO_LOG=1 or DATASET_STUDIO_LOG=trace.")
        note.setWordWrap(True)
        note.setObjectName("mutedLabel")
        layout.addWidget(note)
        settings_layout.addWidget(group)
        self._update_diagnostics_ui()

    def _build_experiments_settings(self, settings_layout):
        """Things that are not proven on every desktop. Each one is a real setting, read when the app starts."""
        from .. import settings_registry as registry
        group = QGroupBox("Experiments")
        group.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        layout = QVBoxLayout(group)
        layout.setContentsMargins(8, 8, 8, 8)
        intro = QLabel("Each switch below changes how something works at the lowest level. The default is what worked before this page existed. "
                       "A change takes effect the next time Dataset Studio starts.")
        intro.setWordWrap(True); intro.setObjectName("mutedLabel")
        layout.addWidget(intro)
        self.settings_experiment_boxes = {}
        for key, title, what in registry.EXPERIMENTS:
            box = ToggleSwitch(title)
            box.setChecked(self.settings.value(key, registry.PAGE_DEFAULTS[registry.PAGE_EXPERIMENTS][key], type=bool))
            box.toggled.connect(lambda on, k=key: (self.settings.setValue(k, bool(on)), self._settings_changed()))
            note = QLabel(what)
            note.setWordWrap(True); note.setObjectName("mutedLabel")
            layout.addWidget(box)
            layout.addWidget(note)
            self.settings_experiment_boxes[key] = box
        settings_layout.addWidget(group)

    def _build_flush_settings(self, settings_layout):
        group = QGroupBox("Final Flush")
        group.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        layout = QVBoxLayout(group)
        layout.setContentsMargins(8, 8, 8, 8)
        note = QLabel("Removes everything Dataset Studio saved about itself: settings, recent folders, last session, shortcuts, appearance, "
                      "logs and caches. Optionally the hidden .dataset_studio folders inside your datasets. Images, captions and the AI "
                      "models are never touched. It asks three times, then the app closes without saving again.")
        note.setWordWrap(True); note.setObjectName("mutedLabel")
        layout.addWidget(note)
        self.settings_flush_button = QPushButton("Final Flush…")
        palette = self.settings_flush_button.palette()
        palette.setColor(QPalette.Button, QColor("#b3261e"))
        palette.setColor(QPalette.ButtonText, QColor("#ffffff"))
        self.settings_flush_button.setPalette(palette)
        self.settings_flush_button.setAutoFillBackground(True)
        self.settings_flush_button.setToolTip("Remove every trace the app made except your dataset. Asks three times first.")
        self.settings_flush_button.clicked.connect(self._start_final_flush)
        layout.addWidget(self.settings_flush_button)
        settings_layout.addWidget(group)

    def _start_final_flush(self):
        from ..dialogs.flush_dialog import run_flush_flow
        run_flush_flow(self)
