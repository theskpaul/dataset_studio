from __future__ import annotations

import os

from PySide6.QtCore import QFileSystemWatcher, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPalette
from PySide6.QtWidgets import QApplication, QColorDialog, QDialog, QMessageBox, QStyleFactory
from shiboken6 import isValid as shiboken_is_valid

from .... import fonts, plasma, ui_style, widget_opacity, window_effects
from ....dialogs import ThemeDialog
from ....diagnostics import log


class ThemeMixin:
    def _available_themes(self):
        themes = [("System Default", "")]
        keys = sorted(QStyleFactory.keys(), key=str.lower)
        lower_to_key = {key.lower(): key for key in keys}
        if "breeze" in lower_to_key:
            themes.append(("Breeze", lower_to_key["breeze"]))
            themes.append(("Breeze Dark", "__breeze_dark__"))
        for key in keys:
            if key.lower() != "breeze":
                themes.append((key, key))
        return themes

    def choose_theme(self):
        themes = self._available_themes()
        dialog = ThemeDialog(self, self.theme_name, themes)
        if dialog.exec() != QDialog.Accepted:
            return
        self.theme_name = str(dialog.combo.currentData() or "")
        self.settings.setValue("ui/theme", self.theme_name)
        self._settings_changed()
        self._reapply_appearance()

    # ---- blurred translucent window background (KDE Plasma) ---------------------------------
    def _apply_window_effects(self):
        """Window transparency (any desktop) and, on KDE, a blur behind it.

        The window is see-through whenever its opacity is below 100 %; the blur request is separate
        and only matters where KWin can do it.

        The window is ALWAYS created with an alpha channel and simply paints fully opaque at 100 %.
        Whether a surface has an alpha channel is decided when the platform window is first created
        and cannot be changed afterwards (hide/show does not do it; tested on a real Wayland
        compositor). Making it depend on the opacity meant that moving the slider off 100 % - or
        turning the blur on, which also does that - while the app was running gave a window that
        could never become see-through until the next start. That was the "blur is broken" report.
        """
        active = int(getattr(self, "blur_opacity", 100)) < 100
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        if not self.isVisible():
            log.info("window: alpha surface check before show -> %s", window_effects.ensure_alpha_surface(self))
        self._window_effects_active = active
        self._contrast_key = None
        if active:
            self._update_image_tint()
            self._refresh_text_contrast()
        else:
            self.setPalette(QPalette())          # drop the override; the application palette applies
            self._effective_opacity = 100
        if self.isVisible():
            wanted = active and bool(getattr(self, "blur_background", False)) and window_effects.blur_available()
            ok = window_effects.set_blur(self, wanted)
            log.info("window: blur wanted=%s request_ok=%s opacity=%d%%", wanted, ok, self.blur_opacity)
        self.update()

    def _current_tint(self):
        """The glass tint colour right now (``None`` = none); cached until a setting changes."""
        window_color = QApplication.palette().color(QPalette.Window)
        image_tint = self._image_tint
        key = (self.frost_tint_mode, window_color.rgba(), self.frost_tint_color,
               image_tint.rgba() if image_tint is not None and image_tint.isValid() else None)
        cached = getattr(self, "_tint_cache", None)
        if cached is None or cached[0] != key:       # the colour only changes with settings, not on every repaint
            cached = self._tint_cache = (key, window_effects.tint_color(self.frost_tint_mode, window_color, self.frost_tint_color, image_tint))
        return cached[1]

    def _refresh_text_contrast(self):
        """Glass colours + text colours for the see-through window (see ``readable_translucent_palette``).

        Re-run whenever the tint, the opacity or the theme changes; the palette is only set when
        something it depends on changed.
        """
        if not getattr(self, "_window_effects_active", False):
            return
        app_palette = QApplication.palette()
        tint = self._current_tint()
        intensity = self.frost_tint_intensity if tint is not None else 0
        mode = getattr(self, "text_contrast", "auto")
        solid = bool(getattr(self, "keep_text_solid", False))
        key = (app_palette.cacheKey(), self.blur_opacity, tint.rgba() if tint is not None else None, intensity, mode, solid)
        if key == getattr(self, "_contrast_key", None):
            return
        palette, self._effective_opacity = window_effects.readable_translucent_palette(app_palette, self.blur_opacity, tint, intensity, mode, solid)
        log.info("window: opacity requested=%d%% effective=%d%% text=%s keep_solid=%s tint=%s", self.blur_opacity, self._effective_opacity, mode, solid, intensity)
        self._contrast_key = key
        self.setPalette(palette)

    def set_blur_background(self, enabled):
        self.blur_background = bool(enabled)
        self.settings.setValue("ui/blur_background", self.blur_background)
        if self.blur_background and self.blur_opacity >= 100 and window_effects.blur_available():
            # A blur behind a fully opaque window cannot be seen: start at a sensible transparency.
            self.set_blur_opacity(window_effects.SEE_THROUGH_OPACITY)
            self._sync_opacity_slider()
        self._settings_changed()
        self._apply_window_effects()

    def reset_appearance_to_defaults(self):
        """Everything under Settings > Appearance, Colours and Window Background back to the defaults.

        Theme: system default; accent: the system one; rounded corners: the default; colour scheme:
        the system's own; window: solid, no blur, frost on, automatic tint and text colour. Nothing
        outside appearance (captions, models, shortcuts, animation speed) is touched.
        """
        values = {
            "ui/theme": "", "ui/use_system_accent_color": True, "ui/manual_accent_color": "#780000",
            "ui/corner_radius": ui_style.RADIUS_DEFAULT, "ui/round_images": True, "ui/color_scheme": "system",
            "ui/blur_background": False, "ui/blur_frost": True, "ui/window_opacity": 100,
            "ui/text_contrast": "auto", "ui/keep_text_solid": False,
            "ui/frost_tint_mode": "theme", "ui/frost_tint_intensity": window_effects.TINT_INTENSITY_DEFAULT,
            "ui/frost_tint_color": "#6a8caf", "ui/widget_opacity": 100,
            "ui/font_sync": True, "ui/font_preset": "modern", "ui/font_family": "", "ui/font_size": 0,
        }
        for key, value in values.items():
            self.settings.setValue(key, value)
        self.theme_name = ""
        self.use_system_accent_color, self.manual_accent_color = True, "#780000"
        self.corner_radius = ui_style.RADIUS_DEFAULT
        self.round_images = True
        self.color_scheme, self.custom_colors = "system", {}
        self._save_custom_colors()
        self.blur_background, self.blur_frost, self.blur_opacity = False, True, 100
        self.widget_opacity = 100
        self.text_contrast, self.keep_text_solid = "auto", False
        self.frost_tint_mode, self.frost_tint_intensity, self.frost_tint_color = "theme", window_effects.TINT_INTENSITY_DEFAULT, "#6a8caf"
        self._base_palette = self._system_palette()
        self._system_palette_signature = plasma.palette_signature(self._base_palette)
        self._settings_changed()
        self._reapply_appearance()
        self._sync_appearance_controls()
        log.info("appearance: reset to defaults")

    def _confirm_reset_appearance(self):
        answer = QMessageBox.question(self, "Reset Appearance", "Put the theme, accent, rounded corners, colours and window background back to the defaults?\n\nCaptions, shortcuts and other settings are not touched.")
        if answer == QMessageBox.Yes:
            self.reset_appearance_to_defaults()

    def _sync_appearance_controls(self):
        """Show the current appearance values in the Settings window (if it is open) without sending their signals."""
        def put(name, apply):
            widget = getattr(self, name, None)
            if widget is not None and shiboken_is_valid(widget):
                widget.blockSignals(True)
                apply(widget)
                widget.blockSignals(False)
        put("settings_system_accent", lambda w: w.setChecked(self.use_system_accent_color))
        put("settings_corner_radius", lambda w: w.setValue(self.corner_radius))
        put("settings_round_images", lambda w: w.setChecked(self.round_images))
        put("settings_blur_check", lambda w: w.setChecked(self.blur_background))
        put("settings_frost_check", lambda w: w.setChecked(self.blur_frost))
        put("settings_blur_opacity", lambda w: w.setChecked(self.blur_opacity < 100))
        put("settings_widget_opacity", lambda w: w.setValue(self.widget_opacity))
        label = getattr(self, "settings_widget_opacity_value", None)
        if label is not None and shiboken_is_valid(label):
            label.setText(f"{self.widget_opacity}%")
        put("settings_keep_solid", lambda w: w.setChecked(self.keep_text_solid))
        put("settings_text_contrast", lambda w: w.setCurrentIndex(max(0, w.findData(self.text_contrast))))
        put("settings_tint_intensity", lambda w: w.setValue(self.frost_tint_intensity))
        label = getattr(self, "settings_corner_value", None)
        if label is not None and shiboken_is_valid(label):
            label.setText("off" if not self.corner_radius else f"{self.corner_radius} px")
        self._sync_color_buttons()
        self._sync_tint_controls()
        self._sync_font_controls()

    def _sync_opacity_slider(self):
        """Show the current see-through state on the Settings switch without sending its signal."""
        switch = getattr(self, "settings_blur_opacity", None)
        if switch is not None and shiboken_is_valid(switch):
            switch.blockSignals(True); switch.setChecked(self.blur_opacity < 100); switch.blockSignals(False)

    def set_text_contrast(self, mode):
        """``auto`` / ``light`` / ``dark``: which text colour the see-through window uses."""
        self.text_contrast = mode if mode in ("auto", "light", "dark") else "auto"
        self.settings.setValue("ui/text_contrast", self.text_contrast)
        self._settings_changed()
        self._contrast_key = None
        self._refresh_text_contrast()
        self._apply_ui_style()

    def set_keep_text_solid(self, enabled):
        """On: raise the real opacity when needed to keep text readable (hides the blur). Off: slider is exact."""
        self.keep_text_solid = bool(enabled)
        self.settings.setValue("ui/keep_text_solid", self.keep_text_solid)
        self._settings_changed()
        self._contrast_key = None
        self._refresh_text_contrast()

    def set_blur_frost(self, enabled):
        self.blur_frost = bool(enabled)
        self.settings.setValue("ui/blur_frost", self.blur_frost)
        self._settings_changed()
        self.update()

    def paintEvent(self, event):
        # The surface always has an alpha channel (see _apply_window_effects). At 100 % the window must look
        # like a normal solid one, so the base colour is painted here. Below 100 % nothing extra is painted:
        # the glass looks exactly as it did in 2.14.3.
        if not getattr(self, "_window_effects_active", False):
            painter = QPainter(self)
            try:
                painter.setCompositionMode(QPainter.CompositionMode_Source)
                painter.fillRect(event.rect(), self.palette().color(QPalette.Window))
            finally:
                painter.end()
        super().paintEvent(event)
        if not getattr(self, "_window_effects_active", False):
            return
        tint = self._current_tint()
        window_effects.paint_tint(self, tint, self.frost_tint_intensity)
        if getattr(self, "blur_frost", False):
            window_effects.paint_frost(self)

    def set_window_see_through(self, enabled):
        """Settings > Window Background > "See-through window background": on / off.

        On uses the level kept from an older slider setting when there is one (below 100 %), else ``SEE_THROUGH_OPACITY``.
        Off is a solid window (100 %).
        """
        if enabled:
            level = self.blur_opacity if self.blur_opacity < 100 else window_effects.SEE_THROUGH_OPACITY
            self.set_blur_opacity(level)
        else:
            self.set_blur_opacity(100)
        self._sync_opacity_slider()

    def set_blur_opacity(self, value):
        """``value`` is the window OPACITY in percent (100 = solid). Settings shows it as transparency."""
        previous = getattr(self, "blur_opacity", None)
        self.blur_opacity = window_effects.clamp_opacity(value)
        handle = self.windowHandle()
        log.info("window: slider opacity %s%% -> %d%% (surface alpha_buffer=%s)", previous, self.blur_opacity,
                 handle.format().alphaBufferSize() if handle else None)
        self.settings.setValue("ui/window_opacity", self.blur_opacity)
        self._settings_changed()
        self._apply_window_effects()

    def showEvent(self, event):
        super().showEvent(event)
        if getattr(self, "_window_effects_active", False) and getattr(self, "blur_background", False) and window_effects.blur_available():
            # The native window exists once shown; (re)declare the blur on it. Deferred so the
            # platform surface is fully set up first.
            QTimer.singleShot(0, self._request_blur_after_show)

    def _request_blur_after_show(self):
        """Declare the blur once the native window exists, and say in the log whether KWin was asked."""
        if not shiboken_is_valid(self):
            return
        ok = window_effects.set_blur(self, True)
        log.info("window: blur wanted=True request_ok=%s (after show) opacity=%d%%", ok, self.blur_opacity)

    def _watch_system_color_scheme(self):
        """Follow the desktop's light/dark switch while the app runs (Qt 6.5+ reports it)."""
        if plasma.is_kde_session():
            # Plasma rewrites ~/.config/kdeglobals when the colour scheme or light/dark mode changes.
            self._kde_watcher = plasma.KdeColorWatcher(self)
            self._kde_watcher.changed.connect(self._system_color_scheme_changed)
        hints = QGuiApplication.styleHints()
        signal = getattr(hints, "colorSchemeChanged", None)
        if signal is None:
            return
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.setInterval(400)               # let the desktop finish writing its colours first
        timer.timeout.connect(self._system_color_scheme_changed)
        self._color_scheme_timer = timer
        signal.connect(lambda *_: shiboken_is_valid(timer) and timer.start())

    def _system_color_scheme_changed(self):
        """The desktop went light <-> dark: take its new palette as the base and repaint everything.

        The app sets its own palette, which hides later system changes from Qt, so the base palette
        saved at start-up has to be refreshed from the platform by hand.
        """
        if not shiboken_is_valid(self):
            return
        palette = self._system_palette()
        if plasma.palette_signature(palette) == getattr(self, "_system_palette_signature", None):
            return                           # the desktop said "changed" but the colours are the same: nothing to redo
        self._system_palette_signature = plasma.palette_signature(palette)
        log.info("appearance: the desktop colours changed (window %s)", palette.color(QPalette.Window).name())
        self._base_palette = palette
        self._reapply_appearance()           # opacity, blur and tint settings are read again, never changed here

    def _system_palette(self):
        """The palette the desktop reports right now (Plasma's own colours when on KDE)."""
        kde = plasma.read_kde_palette()
        if kde is not None:
            return kde
        style = QStyleFactory.create(self._default_style_name)
        return QPalette(style.standardPalette()) if style is not None else QPalette(self._base_palette)

    def _apply_theme(self):
        """Apply the Qt style/palette, then the colour scheme on top of it (see ``app/color_scheme.py``)."""
        self._apply_theme_base()
        self._apply_color_scheme()
        self._apply_widget_opacity()

    def _apply_widget_opacity(self):
        """Lay the widget background opacity over the application palette (idempotent)."""
        app = QApplication.instance()
        if app is None:
            return
        palette = widget_opacity.apply(QPalette(app.palette()), getattr(self, "widget_opacity", 100))
        if palette.cacheKey() != app.palette().cacheKey():
            app.setPalette(palette)

    def set_widget_opacity(self, value):
        """``value`` = opacity of widget backgrounds in percent (100 = solid). Applied after a short pause, so a drag is one update."""
        self.widget_opacity = widget_opacity.clamp(value)
        self.settings.setValue("ui/widget_opacity", self.widget_opacity)
        self._settings_changed()
        timer = getattr(self, "_widget_opacity_timer", None)
        if timer is None:
            timer = self._widget_opacity_timer = QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(60)
            timer.timeout.connect(self._widget_opacity_now)
        timer.start()

    def _widget_opacity_now(self):
        log.info("appearance: widget background opacity %d%%", self.widget_opacity)
        self._apply_widget_opacity()
        self._contrast_key = None
        self._refresh_text_contrast()
        self._apply_ui_style()

    def _set_app_style(self, key):
        """``app.setStyle`` that also remembers the style's real name.

        Once an application style sheet is set, ``app.style()`` is Qt's style-sheet wrapper and its ``objectName()`` is empty,
        so the name can only be read reliably before the first sheet. Remembering it here keeps "is this Breeze?" true after
        the first colour or theme change (2.14.17; before, every change after the first switched to the full non-Breeze rules).
        """
        style = QStyleFactory.create(key)
        if style is None:
            return                         # keep the style in use rather than setting none
        self._ui_style_name_cache = (style.objectName() or str(key)).lower()
        QApplication.setStyle(style)

    def _real_style_name(self):
        name = (QApplication.style().objectName() or "").lower()
        if name:
            self._ui_style_name_cache = name
            return name
        return getattr(self, "_ui_style_name_cache", "") or (getattr(self, "_default_style_name", "") or "").lower()

    def _apply_theme_base(self):
        """Apply a Qt style and a restrained KDE-like dark palette when requested."""
        app = QApplication.instance()
        if app is None:
            return
    
        if not self.theme_name:
            self._set_app_style(self._default_style_name)
            app.setPalette(QPalette(self._base_palette))
            self._reflow_thumbnail_strip()
            return
    
        if self.theme_name == "__breeze_dark__":
            breeze = next((key for key in QStyleFactory.keys() if key.lower() == "breeze"), None)
            if breeze is None:
                self.theme_name = ""
                self._set_app_style(self._default_style_name)
                app.setPalette(QPalette(self._base_palette))
                self.settings.setValue("ui/theme", "")
                self._settings_changed()
                return
    
            self._set_app_style(breeze)
            palette = QPalette(app.style().standardPalette())
            # KDE/Breeze-like hierarchy: toolbar/window lighter than the
            # central editing surfaces, with readable controls and fields.
            palette.setColor(QPalette.Window, QColor("#2b2f33"))
            palette.setColor(QPalette.WindowText, QColor("#e8eaed"))
            palette.setColor(QPalette.Base, QColor("#202327"))
            palette.setColor(QPalette.AlternateBase, QColor("#292d31"))
            palette.setColor(QPalette.ToolTipBase, QColor("#363a40"))
            palette.setColor(QPalette.ToolTipText, QColor("#f0f1f2"))
            palette.setColor(QPalette.Text, QColor("#e8eaed"))
            palette.setColor(QPalette.Button, QColor("#34383d"))
            palette.setColor(QPalette.ButtonText, QColor("#e8eaed"))
            palette.setColor(QPalette.BrightText, QColor("#ffffff"))
            palette.setColor(QPalette.Highlight, QColor("#3daee9"))
            palette.setColor(QPalette.HighlightedText, QColor("#ffffff"))
            palette.setColor(QPalette.Link, QColor("#3daee9"))
            palette.setColor(QPalette.PlaceholderText, QColor("#9da3aa"))
            palette.setColor(QPalette.Light, QColor("#454a50"))
            palette.setColor(QPalette.Midlight, QColor("#3d4248"))
            palette.setColor(QPalette.Mid, QColor("#202327"))
            palette.setColor(QPalette.Dark, QColor("#1b1e21"))
            palette.setColor(QPalette.Shadow, QColor("#151719"))
            app.setPalette(palette)
            self._reflow_thumbnail_strip()
            return
    
        style_key = next((key for key in QStyleFactory.keys() if key.lower() == self.theme_name.lower()), None)
        if style_key is None:
            self.theme_name = ""
            self._set_app_style(self._default_style_name)
            app.setPalette(QPalette(self._base_palette))
            self.settings.setValue("ui/theme", "")
            self._settings_changed()
            return
    
        self._set_app_style(style_key)
        try:
            app.setPalette(app.style().standardPalette())
        except RuntimeError:
            app.setPalette(QPalette(self._base_palette))
        self._reflow_thumbnail_strip()

    def _apply_ui_style(self):
        """Rounded corners (``app/ui_style.py``). Radius 0 clears the stylesheet: plain native look."""
        app = QApplication.instance()
        if app is None:
            return
        style_name = self._real_style_name()
        sheet = ui_style.stylesheet(getattr(self, "corner_radius", 0), native_rounded=style_name in ("breeze", "union"),   # these draw their own rounded controls
                                    disabled_color=ui_style.disabled_text_color(app.palette()))
        if app.styleSheet() != sheet:
            app.setStyleSheet(sheet)
        elif sheet and app.palette().cacheKey() != getattr(self, "_style_palette_key", None):
            # With a style sheet active, Qt styles each widget with the palette it had when it was
            # last polished and does not refresh it when the application palette changes later. So
            # an already built window (Settings!) kept the old colours after a theme, colour scheme
            # or light/dark change. Setting the same sheet again polishes every widget afresh.
            app.setStyleSheet("")
            app.setStyleSheet(sheet)
        self._style_palette_key = app.palette().cacheKey()
        app.setProperty("ds_corner_radius", ui_style.clamp_radius(getattr(self, "corner_radius", 0)))   # read by small custom widgets
        app.setProperty("ds_round_images", bool(getattr(self, "round_images", True)))               # pictures follow it (app/ui/rounded.py)
        for name in ("image_label", "thumbnails"):
            widget = getattr(self, name, None)
            if widget is not None and shiboken_is_valid(widget):
                (widget.viewport() if hasattr(widget, "viewport") else widget).update()
        ui_style.prepare_widgets(self)
        popup = getattr(getattr(self, "notification_bar", None), "popup", None)
        if popup is not None and shiboken_is_valid(popup):
            popup.radius = ui_style.clamp_radius(getattr(self, "corner_radius", 0)) + 2

    # ---- interface font (2.15.0, see app/fonts.py) --------------------------------------------------------------
    def apply_ui_font(self):
        """Apply Settings > Appearance > Font. Reads the settings every time, so Reset and live sync need no extra state."""
        app = QApplication.instance()
        if app is None:
            return
        font = fonts.apply(app, self.settings)
        self._watch_system_font()
        for name in ("saved_text", "text_edit", "metadata_text"):          # the text areas keep their size, follow the family
            widget = getattr(self, name, None)
            if widget is not None and shiboken_is_valid(widget) and widget.font().family() != font.family():
                own = QFont(widget.font())
                own.setFamily(font.family())
                widget.setFont(own)
        self._sync_font_controls()

    def _watch_system_font(self):
        """Follow the desktop's font while 'Match the system font' is on: re-read kdeglobals when it changes."""
        watcher = getattr(self, "_font_watcher", None)
        if watcher is None:
            watcher = self._font_watcher = QFileSystemWatcher(self)
            timer = self._font_watch_timer = QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(400)
            timer.timeout.connect(self._system_font_changed)
            watcher.fileChanged.connect(lambda _path: self._font_watch_timer.start())
        path = fonts.kdeglobals_path()
        if os.path.exists(path) and path not in watcher.files():
            watcher.addPath(path)

    def _system_font_changed(self):
        # KDE replaces the file on every save, which drops the watch: add it again, then re-apply.
        self._watch_system_font()
        if self.settings.value("ui/font_sync", True, type=bool):
            self.apply_ui_font()
            self._apply_ui_style()

    def set_ui_font_option(self, key, value):
        self.settings.setValue(key, value)
        self._settings_changed()
        self.apply_ui_font()
        self._apply_ui_style()

    def _sync_font_controls(self):
        sync = self.settings.value("ui/font_sync", True, type=bool)
        preset = str(self.settings.value("ui/font_preset", fonts.DEFAULT_PRESET) or fonts.DEFAULT_PRESET)
        family = str(self.settings.value("ui/font_family", "") or "")
        size = int(self.settings.value("ui/font_size", 0, type=int) or 0)

        def put(name, apply):
            widget = getattr(self, name, None)
            if widget is not None and shiboken_is_valid(widget):
                widget.blockSignals(True)
                apply(widget)
                widget.blockSignals(False)
        put("settings_font_sync", lambda w: w.setChecked(sync))
        put("settings_font_preset", lambda w: (w.setCurrentIndex(max(0, w.findData("custom" if family else preset))), w.setEnabled(not sync)))
        put("settings_font_family", lambda w: (w.setCurrentFont(QFont(family or QApplication.font().family())), w.setEnabled(not sync and bool(family))))
        put("settings_font_size", lambda w: w.setValue(size))
        sample = getattr(self, "settings_font_sample", None)
        if sample is not None and shiboken_is_valid(sample):
            used = QApplication.font()
            sample.setText(f"Using {fonts.describe(used)}\nThe quick brown fox jumps over the lazy dog 0123456789")
            sample.setFont(used)

    def set_corner_radius(self, value):
        self.corner_radius = ui_style.clamp_radius(value)
        self.settings.setValue("ui/corner_radius", self.corner_radius)
        self._settings_changed()
        self._apply_ui_style()

    def set_round_images(self, enabled):
        """Appearance > Round pictures too: the strip thumbnails, Browse tiles and the main image use the corner radius."""
        self.round_images = bool(enabled)
        self.settings.setValue("ui/round_images", self.round_images)
        self._settings_changed()
        self._apply_ui_style()

    def toggle_system_accent_color(self, enabled):
        self.use_system_accent_color = bool(enabled)
        self.settings.setValue(
            "ui/use_system_accent_color", self.use_system_accent_color
        )
        self._settings_changed()
        self._apply_accent_color()
        if hasattr(self, "settings_system_accent"):
            self.settings_system_accent.setChecked(self.use_system_accent_color)
        self._apply_ui_style()

    def choose_accent_color(self):
        current = QColor(self.manual_accent_color)
        color = QColorDialog.getColor(
            current,
            self,
            "Choose Accent Color",
        )
        if not color.isValid():
            return
    
        self.manual_accent_color = color.name()
        self.settings.setValue("ui/manual_accent_color", self.manual_accent_color)
        self.use_system_accent_color = False
        self.settings.setValue("ui/use_system_accent_color", False)
        self._settings_changed()
    
        action = getattr(self, "system_accent_action", None)
        if action is not None and shiboken_is_valid(action):
            action.setChecked(False)
        if hasattr(self, "settings_system_accent"):
            self.settings_system_accent.setChecked(False)
        self._apply_accent_color()
        self._apply_ui_style()

    def _apply_accent_color(self):
        app = QApplication.instance()
        if app is None:
            return
    
        scheme_accent = self._scheme_accent()
        app.setProperty("use_system_accent_color", self.use_system_accent_color and not scheme_accent)
        app.setProperty("manual_accent_color", self.manual_accent_color if not self.use_system_accent_color else (scheme_accent or self.manual_accent_color))
    
        if self.use_system_accent_color and not scheme_accent:
            # Keep the palette selected by the active Qt style/theme.
            # The system style owns the native accent/highlight colors.
            return
    
        color = QColor(self.manual_accent_color if not self.use_system_accent_color else scheme_accent)
        if not color.isValid():
            color = QColor(120, 0, 0)
            self.manual_accent_color = color.name()
    
        palette = QPalette(app.palette())
        palette.setColor(QPalette.Highlight, color)
    
        # Choose readable text for highlighted controls.
        luminance = (
            0.2126 * color.red()
            + 0.7152 * color.green()
            + 0.0722 * color.blue()
        )
        highlighted_text = QColor("black" if luminance > 160 else "white")
        palette.setColor(QPalette.HighlightedText, highlighted_text)
        app.setPalette(palette)
        self._reflow_thumbnail_strip()
