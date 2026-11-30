from __future__ import annotations

from ..ui.themed_slider import ThemedSlider
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout

from .. import color_scheme, window_effects


class ColorSettingsBuilderMixin:
    """Settings > Appearance: the Colours group and the glass-tint controls."""

    def _build_color_settings(self, settings_layout):
        group = QGroupBox("Colours")
        group.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        layout = QVBoxLayout(group)
        layout.setContentsMargins(8, 8, 8, 8)
        row = QHBoxLayout()
        row.addWidget(QLabel("Colour scheme:"))
        self.settings_scheme_combo = QComboBox()
        for key, (label, _colors) in color_scheme.PRESETS.items():
            self.settings_scheme_combo.addItem(label, key)
        self.settings_scheme_combo.setCurrentIndex(max(0, self.settings_scheme_combo.findData(self.color_scheme)))
        self.settings_scheme_combo.currentIndexChanged.connect(lambda _i: self.set_color_scheme(self.settings_scheme_combo.currentData()))
        row.addWidget(self.settings_scheme_combo, 1)
        layout.addLayout(row)
        grid = QGridLayout()
        grid.setColumnStretch(1, 1)
        self.settings_color_buttons = {}
        for line, (role, label) in enumerate(color_scheme.ROLES):
            grid.addWidget(QLabel(label + ":"), line, 0)
            button = QPushButton("Change…")
            button.clicked.connect(lambda _checked=False, r=role: self.choose_custom_color(r))
            grid.addWidget(button, line, 1)
            self.settings_color_buttons[role] = button
        layout.addLayout(grid)
        reset = QPushButton("Back to the Theme's Colours")
        reset.clicked.connect(self.reset_colors)
        layout.addWidget(reset)
        note = QLabel(
            "Each colour is used in its own place: window and panels, text boxes and lists, text, buttons and links; "
            "the token warning colours the caption box at 76 tokens and the red one when over the limit or on rejected images. "
            "Text that would be hard to read on its background is switched to black or white automatically. "
            "Presets also set the accent colour unless you pick your own under Appearance."
        )
        note.setWordWrap(True)
        note.setObjectName("mutedLabel")
        layout.addWidget(note)
        settings_layout.addWidget(group)
        self._sync_color_buttons()

    def _build_tint_controls(self, layout):
        """Glass tint: mode, colour and strength (part of the Window Background group)."""
        row = QHBoxLayout()
        row.addWidget(QLabel("Glass tint:"))
        self.settings_tint_mode = QComboBox()
        for key, label in window_effects.TINT_MODES:
            self.settings_tint_mode.addItem(label, key)
        self.settings_tint_mode.currentIndexChanged.connect(lambda _i: self.set_frost_tint_mode(self.settings_tint_mode.currentData()))
        row.addWidget(self.settings_tint_mode, 1)
        self.settings_tint_color_button = QPushButton("Tint colour…")
        self.settings_tint_color_button.clicked.connect(self.choose_frost_tint_color)
        row.addWidget(self.settings_tint_color_button)
        layout.addLayout(row)
        strength = QHBoxLayout()
        strength.setSpacing(10)
        strength.addWidget(QLabel("Tint strength:"))
        self.settings_tint_intensity = ThemedSlider(Qt.Horizontal)
        self.settings_tint_intensity.setRange(0, 100)
        self.settings_tint_intensity.setValue(self.frost_tint_intensity)
        value = QLabel(f"{self.frost_tint_intensity}%")
        self.settings_tint_intensity.valueChanged.connect(lambda v: value.setText(f"{v}%"))
        self.settings_tint_intensity.valueChanged.connect(self.set_frost_tint_intensity)
        strength.addWidget(self.settings_tint_intensity, 1)
        strength.addWidget(value)
        layout.addLayout(strength)
        self._sync_tint_controls()
