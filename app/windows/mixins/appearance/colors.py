from __future__ import annotations

from PySide6.QtCore import QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication, QColorDialog
from shiboken6 import isValid as shiboken_is_valid

from .... import color_scheme, window_effects


class ColorsMixin:
    """Colour scheme (Settings > Appearance > Colours) and the colour tint on the blurred glass."""

    # ---- colour scheme ---------------------------------------------------------------------
    def _scheme_colors(self):
        return color_scheme.scheme_colors(self.color_scheme, self.custom_colors)

    def _scheme_accent(self):
        """The preset's accent colour (hex), or ``""`` when the scheme does not set one."""
        return self._scheme_colors().get("accent", "")

    def _apply_color_scheme(self):
        """Lay the scheme over the current theme palette. Called right after the theme is applied."""
        app = QApplication.instance()
        if app is None:
            return
        colors = self._scheme_colors()
        color_scheme.publish_app_colors(app, colors)
        if any(key in colors for key in ("window", "surface", "text", "button", "link")):
            app.setPalette(color_scheme.build_palette(app.palette(), colors))
        self._reflow_thumbnail_strip()

    def _reapply_appearance(self):
        self.apply_ui_font()              # first: widths and the style sheet below are computed with the final font
        self._apply_theme()
        self._apply_accent_color()
        self._apply_window_effects()      # before the style sheet: that pass re-polishes with the final palette
        self._apply_ui_style()
        self.update()

    def set_color_scheme(self, name):
        if name not in color_scheme.PRESETS:
            name = "system"
        if name == "custom" and not self.custom_colors:
            # Start "custom" from what is on screen, so choosing it changes nothing until a colour is edited.
            self.custom_colors = dict(self._scheme_colors())
            self._save_custom_colors()
        self.color_scheme = name
        self.settings.setValue("ui/color_scheme", name)
        self._settings_changed()
        self._reapply_appearance()
        self._sync_color_buttons()

    def choose_custom_color(self, role):
        current = QColor(self._scheme_colors().get(role) or color_scheme.DEFAULT_APP_COLORS.get(role, "#808080"))
        picked = QColorDialog.getColor(current, self, dict(color_scheme.ROLES).get(role, "Colour"))
        if picked.isValid():
            self.set_custom_color(role, picked.name())

    def set_custom_color(self, role, value):
        if role not in color_scheme.ROLE_KEYS or color_scheme.valid_color(value) is None:
            return
        if self.color_scheme != "custom":
            self.custom_colors = dict(self._scheme_colors())       # edit a copy of the current preset
        self.custom_colors[role] = color_scheme.valid_color(value).name()
        self._save_custom_colors()
        self.color_scheme = "custom"
        self.settings.setValue("ui/color_scheme", "custom")
        self._settings_changed()
        self._reapply_appearance()
        self._sync_color_buttons()

    def reset_colors(self):
        self.custom_colors = {}
        self._save_custom_colors()
        self.set_color_scheme("system")

    def _save_custom_colors(self):
        for role in color_scheme.ROLE_KEYS:
            self.settings.setValue(f"ui/colors/{role}", self.custom_colors.get(role, ""))

    def _load_custom_colors(self):
        loaded = {}
        for role in color_scheme.ROLE_KEYS:
            color = color_scheme.valid_color(self.settings.value(f"ui/colors/{role}", ""))
            if color is not None:
                loaded[role] = color.name()
        return loaded

    def _sync_color_buttons(self):
        """Keep the Settings window's preset box and colour swatches in step with the scheme."""
        combo = getattr(self, "settings_scheme_combo", None)
        if combo is not None and shiboken_is_valid(combo):
            combo.blockSignals(True)
            combo.setCurrentIndex(max(0, combo.findData(self.color_scheme)))
            combo.blockSignals(False)
        colors = self._scheme_colors()
        for role, button in getattr(self, "settings_color_buttons", {}).items():
            if shiboken_is_valid(button):
                shown = colors.get(role) or color_scheme.DEFAULT_APP_COLORS.get(role) or ""
                button.setStyleSheet(f"QPushButton {{ border-left: 14px solid {shown or 'transparent'}; text-align: left; padding-left: 8px; }}")

    # ---- tint on the blurred glass ------------------------------------------------------------
    def set_frost_tint_mode(self, mode):
        self.frost_tint_mode = mode if mode in dict(window_effects.TINT_MODES) else "theme"
        self.settings.setValue("ui/frost_tint_mode", self.frost_tint_mode)
        self._settings_changed()
        self._update_image_tint()
        self._refresh_text_contrast()
        self.update()
        self._sync_tint_controls()

    def set_frost_tint_intensity(self, value):
        self.frost_tint_intensity = window_effects.clamp_intensity(value)
        self.settings.setValue("ui/frost_tint_intensity", self.frost_tint_intensity)
        self._settings_changed()
        self._refresh_text_contrast()
        self.update()

    def choose_frost_tint_color(self):
        picked = QColorDialog.getColor(QColor(self.frost_tint_color), self, "Glass tint colour")
        if picked.isValid():
            self.set_frost_tint_color(picked.name())

    def set_frost_tint_color(self, value):
        color = color_scheme.valid_color(value)
        if color is None:
            return
        self.frost_tint_color = color.name()
        self.settings.setValue("ui/frost_tint_color", self.frost_tint_color)
        self._settings_changed()
        self.frost_tint_mode = "manual"
        self.settings.setValue("ui/frost_tint_mode", "manual")
        self._refresh_text_contrast()
        self.update()
        self._sync_tint_controls()

    def _sync_tint_controls(self):
        combo = getattr(self, "settings_tint_mode", None)
        if combo is not None and shiboken_is_valid(combo):
            combo.blockSignals(True)
            combo.setCurrentIndex(max(0, combo.findData(self.frost_tint_mode)))
            combo.blockSignals(False)
            self.settings_tint_color_button.setEnabled(combo.isEnabled())
            self.settings_tint_color_button.setStyleSheet(
                f"QPushButton {{ border-left: 14px solid {self.frost_tint_color}; text-align: left; padding-left: 8px; }}")
            self.settings_tint_intensity.setEnabled(combo.isEnabled() and self.frost_tint_mode != "none")

    def _update_image_tint(self):
        """In "from the image" mode, take the tint from the picture on screen (a 16x16 average; no extra decode)."""
        if self.frost_tint_mode != "image" or not getattr(self, "_window_effects_active", False):
            return
        label = getattr(self, "image_label", None)
        if label is None:          # called during start-up, before the picture widgets exist
            return
        pixmap = label.pixmap()
        color = window_effects.dominant_color(pixmap.toImage()) if pixmap is not None and not pixmap.isNull() else None
        if color != self._image_tint:
            self._image_tint = color
            self._refresh_text_contrast()
            QTimer.singleShot(0, self.update)
