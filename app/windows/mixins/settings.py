from __future__ import annotations

import os

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QFont, QTextCursor
from PySide6.QtWidgets import QApplication, QPushButton, QSizePolicy, QTextEdit
from shiboken6 import isValid as shiboken_is_valid

from ... import diagnostics, keyboard_nav, menu_style, motion, ui_style
from ...ui import combo_menu, popup_items


class SettingsMixin:
    def _start_diagnostics(self):
        """Honour DATASET_STUDIO_LOG / the saved setting, then hook this window."""
        if not diagnostics.is_enabled():
            level = diagnostics.env_request() or (self.diagnostics_log_level if self.diagnostics_log_enabled else None)
            if level:
                diagnostics.enable(level)
        if diagnostics.is_enabled():
            self.diagnostics_log_enabled = True
            self.diagnostics_log_level = diagnostics.current_level()
            diagnostics.attach_editor(self)
        self._update_diagnostics_ui()

    def set_diagnostics_logging(self, enabled):
        enabled = bool(enabled)
        self.diagnostics_log_enabled = enabled
        self.settings.setValue("diagnostics/log_enabled", enabled)
        self._settings_changed()
        if enabled:
            diagnostics.enable(self.diagnostics_log_level)
            diagnostics.attach_editor(self)
            diagnostics.log.info("log: enabled from Settings")
        else:
            diagnostics.disable()
        self._update_diagnostics_ui()

    def set_diagnostics_level(self, level):
        level = level if level in diagnostics.LEVELS else "events"
        self.diagnostics_log_level = level
        self.settings.setValue("diagnostics/log_level", level)
        self._settings_changed()
        diagnostics.set_level(level)
        self._update_diagnostics_ui()

    def open_log_folder(self):
        folder = diagnostics.log_path().parent
        folder.mkdir(parents=True, exist_ok=True)
        self._show_path_in_file_manager(folder)

    def clear_diagnostic_logs(self):
        count = diagnostics.clear_logs()
        self.status_label.setText(f"Cleared {count} log file(s)." if count else "No log files to clear.")

    def _update_diagnostics_ui(self):
        on = diagnostics.is_enabled()
        footer = getattr(self, "footer_log", None)
        if footer is not None and shiboken_is_valid(footer):
            footer.setVisible(on)
            footer.setText(f"●  Logging ({diagnostics.current_level()})")
            footer.setToolTip(str(diagnostics.log_path()))
        path_label = getattr(self, "settings_log_path", None)
        if path_label is not None and shiboken_is_valid(path_label):
            path_label.setText(f"Log file: {diagnostics.log_path()}" if on else f"Log folder: {diagnostics.log_dir()}")
        check = getattr(self, "settings_log_enabled", None)
        if check is not None and shiboken_is_valid(check) and check.isChecked() != on:
            check.blockSignals(True); check.setChecked(on); check.blockSignals(False)
        level_box = getattr(self, "settings_log_level", None)
        if level_box is not None and shiboken_is_valid(level_box):
            index = level_box.findData(diagnostics.current_level() if on else self.diagnostics_log_level)
            if index >= 0 and level_box.currentIndex() != index:
                level_box.blockSignals(True); level_box.setCurrentIndex(index); level_box.blockSignals(False)

    def open_settings(self, page=None):
        """Show the (lazily built, non-modal) Settings window, optionally on one page."""
        from ...dialogs.settings_dialog import SettingsDialog
        dialog = getattr(self, "_settings_dialog", None)
        if dialog is None or not shiboken_is_valid(dialog):
            dialog = SettingsDialog(self)
            self._settings_dialog = dialog
        if page:
            dialog.show_page(page)
        dialog.show()
        dialog.activateWindow()

    def _settings_changed(self):
        """Schedule a coalesced QSettings sync (falls back to an immediate one)."""
        queue = getattr(self, "settings_write_queue", None)
        if queue is not None:
            queue.changed()
        else:
            self.settings.sync()

    _SCALE_METHODS = {
        "Nearest Neighbor": "NEAREST",
        "Box": "BOX",
        "Bilinear": "BILINEAR",
        "Hamming": "HAMMING",
        "Bicubic": "BICUBIC",
        "Lanczos": "LANCZOS",
    }

    def _scale_method_label(self, value):
        name = str(value or "").upper()
        return {"NEAREST":"Nearest Neighbor", "BOX":"Box", "BILINEAR":"Bilinear", "HAMMING":"Hamming", "BICUBIC":"Bicubic (Recommended)", "LANCZOS":"Lanczos"}.get(name, "Bicubic (Recommended)" if name == "" else "Lanczos")

    def _set_scale_up_method(self, label):
        clean = str(label).replace(" (Recommended)", "")
        self.scale_up_method = self._SCALE_METHODS.get(clean, "BICUBIC")
        self.settings.setValue("scale/up_method", self.scale_up_method); self.settings_write_queue.changed()

    def _set_scale_down_method(self, label):
        clean = str(label).replace(" (Recommended)", "")
        self.scale_down_method = self._SCALE_METHODS.get(clean, "LANCZOS")
        self.settings.setValue("scale/down_method", self.scale_down_method); self.settings_write_queue.changed()

    def _set_upscale_model_path(self, path):
        path = str(path or "")
        self.settings.setValue("scale/model_path", path)
        if not path:
            self.settings.setValue("scale/use_model", False)
        self._settings_changed()
        field = getattr(self, "settings_upscale_model", None)
        if field is not None and shiboken_is_valid(field):
            field.setText(path)

    def _browse_upscale_model(self):
        from PySide6.QtWidgets import QFileDialog
        current = str(self.settings.value("scale/model_path", "") or "")
        start = os.path.dirname(current) if current else ""
        path, _ = QFileDialog.getOpenFileName(self, "Choose upscaler model", start, "ONNX models (*.onnx);;All files (*)")
        if path:
            self._set_upscale_model_path(path)

    def _get_upscale_model(self):
        from ...dialogs import UpscalerModelDialog
        UpscalerModelDialog(self).exec()

    def open_animation_manager(self):
        """Settings > General > Animation Manager...: switch each animation on or off, change its length and curve."""
        from ...dialogs import AnimationManagerDialog
        dialog = AnimationManagerDialog(self, self.animations)
        dialog.exec()
        dialog.deleteLater()

    def _set_restore_last_session(self, enabled):
        self.restore_last_session = bool(enabled)
        self.settings.setValue("session/restore_last", self.restore_last_session); self.settings_write_queue.changed()

    def reset_settings_page(self, page):
        """Defaults for one Settings page (table: ``app/settings_registry.py``), then re-read and re-apply them."""
        from ... import settings_registry as registry
        page = int(page)
        if page == registry.PAGE_APPEARANCE:
            self.reset_appearance_to_defaults()          # also resets the palette, colours and the window
        registry.reset_page(self.settings, page)
        if page == registry.PAGE_GENERAL:
            self.animations.reset_all()                  # per-animation choices (Animation Manager) are part of General
        self._load_settings_values()
        if page == registry.PAGE_APPEARANCE:
            self._init_appearance_values_after_reset()
        if page == registry.PAGE_ADVANCED:
            self.set_diagnostics_logging(False)
        if page == registry.PAGE_EXPERIMENTS:
            self.settings.immediate = False
        self._settings_changed()
        diagnostics.log.info("settings: page %d reset to defaults", page)

    def _init_appearance_values_after_reset(self):
        self._reapply_appearance()

    def _set_startup_splash_delay(self, value):
        self.startup_splash_delay_ms = max(0, min(10000, int(value)))
        self.settings.setValue("startup/splash_delay_ms", self.startup_splash_delay_ms)
        self.settings_write_queue.changed()

    def set_permanent_font_size(self, target, value):
        value = int(value)
        if target == "preview":
            self.preview_font_size = value
            self.settings.setValue("font/preview", value)
            self._set_widget_font_size(self.saved_text, value)
        elif target == "edit":
            self.edit_font_size = value
            self.settings.setValue("font/edit", value)
            self._set_widget_font_size(self.text_edit, value)
        elif target == "metadata":
            self.metadata_font_size = value
            self.settings.setValue("font/metadata", value)
            self._set_widget_font_size(self.metadata_text, value)
        elif target == "tag_cards":
            self.tag_card_font_size = value
            self.settings.setValue("font/tag_cards", value)
        self.settings_write_queue.changed()
        self._update_font_status()

    def _set_widget_font_size(self, widget, size):
        font = QFont(widget.font())
        font.setFamily(QApplication.font().family())          # follow Settings > Appearance > Font
        font.setPointSize(int(size))
        widget.setFont(font)

    def _apply_font_sizes(self):
        self._set_widget_font_size(self.saved_text, self.preview_font_size)
        self._set_widget_font_size(self.text_edit, self.edit_font_size)
        self._set_widget_font_size(self.metadata_text, self.metadata_font_size)
        self._update_font_status()

    def _update_font_status(self):
        if hasattr(self, "footer_left"):          # was: overwrote the content-rating label with font sizes
            self.footer_left.setToolTip(
                f"Fonts: Preview {self.preview_font_size} pt  |  Edit {self.edit_font_size} pt  |  Metadata {self.metadata_font_size} pt"
            )

    def _temporary_zoom_widget(self, widget, delta):
        if not isinstance(widget, QTextEdit):
            return
        font = QFont(widget.font())
        size = max(6, min(64, font.pointSize() + delta))
        font.setPointSize(size)
        widget.setFont(font)
        self._update_temporary_font_status(widget, size)

    def _update_temporary_font_status(self, widget, size):
        name = "Preview" if widget is self.saved_text else ("Edit" if widget is self.text_edit else "Metadata")
        if hasattr(self, "footer_left"):
            self.footer_left.setToolTip(
                f"Fonts: Preview {self.saved_text.font().pointSize()} pt  |  Edit {self.text_edit.font().pointSize()} pt  |  Metadata {self.metadata_text.font().pointSize()} pt  |  Temporary {name} {size} pt"
            )

    def _rebuild_tag_suggestions(self):
        """Build the tag vocabulary in small GUI-thread batches."""
        self._tag_suggestion_generation += 1
        generation = self._tag_suggestion_generation
        self._tag_suggestion_index = 0
        self._tag_suggestion_counts = {}
        self._tag_suggestions = []
        QTimer.singleShot(0, lambda: self._rebuild_tag_suggestions_batch(generation))

    def _rebuild_tag_suggestions_batch(self, generation):
        if generation != self._tag_suggestion_generation:
            return
        batch_end = min(self._tag_suggestion_index + 20, len(self.pairs))
        counts = self._tag_suggestion_counts
        for index in range(self._tag_suggestion_index, batch_end):
            pair = self.pairs[index]
            try:
                caption, exists = self._caption_for_pair(pair)
            except (OSError, UnicodeError):
                continue
            if not exists:
                continue
            for token in self._caption_tokens_for_search(caption):
                key = token.casefold()
                if key not in counts:
                    counts[key] = token
        self._tag_suggestion_index = batch_end
        self._tag_suggestions = sorted(counts.values(), key=lambda value: value.casefold())
        if self._tag_suggestion_index < len(self.pairs):
            QTimer.singleShot(0, lambda: self._rebuild_tag_suggestions_batch(generation))
        else:
            self._update_tag_suggestion_bar()

    def _caption_completion_prefix(self):
        cursor = self.text_edit.textCursor()
        text = self.text_edit.toPlainText()[:cursor.position()]
        return text.rsplit(",", 1)[-1].strip()

    def _position_tag_suggestion_bar(self):
        if not hasattr(self, "tag_suggestion_bar"):
            return
        margin = 4
        width = max(80, self.text_edit.viewport().width() - (margin * 2))
        height = min(128, max(42, self.tag_suggestion_bar.sizeHint().height()))
        # Keep the suggestion strip inside the editor's viewport so the editor
        # itself never changes height when suggestions appear/disappear.
        self.tag_suggestion_bar.setGeometry(margin, max(margin, self.text_edit.viewport().height() - height - margin), width, height)

    def _set_tag_suggestion_limit(self, value):
        self.tag_suggestion_limit = max(1, min(50, int(value)))
        self.settings.setValue("caption/suggestion_limit", self.tag_suggestion_limit)
        self.settings_write_queue.changed()
        self._update_tag_suggestion_bar()

    def _set_allow_duplicate_tags(self, enabled):
        self.allow_duplicate_tags = bool(enabled)
        self.settings.setValue("caption/allow_duplicate_tags", self.allow_duplicate_tags)
        self.settings_write_queue.changed()

    def _normalize_caption_tags(self, caption):
        parts = self._caption_tokens_for_search(caption)
        if self.allow_duplicate_tags:
            return ", ".join(parts)
        seen = set()
        unique = []
        for token in parts:
            key = token.casefold()
            if key in seen:
                continue
            seen.add(key)
            unique.append(token)
        return ", ".join(unique)

    def _update_tag_suggestion_bar(self):
        if not hasattr(self, "tag_suggestion_bar"):
            return
        prefix = self._caption_completion_prefix() if hasattr(self, "text_edit") else ""
        if not prefix:
            self.tag_suggestion_bar.hide()
            return
        needle = prefix.casefold()
        matches = [t for t in self._tag_suggestions if t.casefold().startswith(needle)]
        if not matches:
            self.tag_suggestion_bar.hide()
            return
    
        # Keep only a bounded number of suggestions.  The suggestion viewport
        # itself becomes vertically scrollable when those suggestions need
        # more room, while the editor keeps its normal geometry.
        matches = matches[:self.tag_suggestion_limit]
        while self._tag_suggestion_layout.count():
            item = self._tag_suggestion_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setVisible(False)
        for completion in matches:
            button = self._tag_suggestion_buttons.get(completion)
            if button is None:
                button = QPushButton(completion, self._tag_suggestion_container)
                button.setToolTip("Insert this existing dataset tag")
                button.setCursor(Qt.PointingHandCursor)
                button.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
                button.clicked.connect(lambda checked=False, value=completion: self._insert_tag_completion(value))
                self._tag_suggestion_buttons[completion] = button
            button.setVisible(True)
            button.setMinimumWidth(0)
            button.setMaximumWidth(16777215)
            self._tag_suggestion_layout.addWidget(button)
    
        self.tag_suggestion_bar.show()
        self._position_tag_suggestion_bar()
        self.tag_suggestion_bar.raise_()

    def _insert_tag_completion(self, completion):
        cursor = self.text_edit.textCursor()
        full_text = self.text_edit.toPlainText()
        before = full_text[:cursor.position()]
        comma = before.rfind(",")
        start = comma + 1
        while start < len(before) and before[start].isspace():
            start += 1
    
        # Unless explicitly enabled, never create a duplicate tag.
        existing = self._caption_tokens_for_search(full_text)
        if not self.allow_duplicate_tags and any(t.casefold() == completion.casefold() for t in existing):
            self.text_edit.setFocus()
            return
    
        end = cursor.position()
        cursor.setPosition(start, QTextCursor.MoveAnchor)
        cursor.setPosition(end, QTextCursor.KeepAnchor)
        cursor.insertText(completion)
        self.text_edit.setTextCursor(cursor)
        self.text_edit.setFocus()
        self._update_tag_suggestion_bar()

    _DRAG_EVENT_TYPES = frozenset((QEvent.DragEnter, QEvent.DragMove, QEvent.Drop))
    # Every event type this filter does something with. All other events (paint, mouse move, timers,
    # layout ... thousands per second while scrolling) leave after one set lookup.
    _FILTERED_EVENT_TYPES = frozenset((QEvent.DragEnter, QEvent.DragMove, QEvent.Drop, QEvent.KeyPress,
                                       QEvent.Show, QEvent.Resize, QEvent.Wheel, QEvent.MouseButtonPress))

    def eventFilter(self, obj, event):
        # This is an application-wide filter, so it sees every event of every object, including
        # ones for objects that are already being destroyed. Look at the type first (cheap, and
        # it no longer calls the traced drag handler thousands of times for nothing).
        try:
            kind = event.type()
        except RuntimeError:
            return False
        if kind not in self._FILTERED_EVENT_TYPES:
            return False
        if kind in self._DRAG_EVENT_TYPES and self._handle_drag_event(obj, event):
            return True
        if kind in (QEvent.MouseButtonPress, QEvent.KeyPress) and combo_menu.handle_event(obj, event):
            return True                                 # a combo box opens the common menu (app/ui/combo_menu.py)
        if kind == QEvent.KeyPress and self._handle_navigation_key(obj, event):
            return True
        if kind == QEvent.Show:
            motion.handle_show(obj, self.settings)      # tab pages fade in (app/motion.py)
            ui_style.mark_menu_button(obj)              # room for the drop-down arrow (app/ui_style.py)
            ui_style.polish_dialog(obj)                 # one frame for every dialog window (app/ui_style.py)
            menu_style.apply(obj, self._real_style_name())   # room between a menu item's icon and its text (app/menu_style.py)
            popup_items.apply(obj, lambda: getattr(self, "corner_radius", 4))   # hover highlight in drop-down lists (app/ui/popup_items.py)
        if obj is getattr(self, "text_edit", None):
            if event.type() == QEvent.Resize:
                QTimer.singleShot(0, self._position_tag_suggestion_bar)
            if event.type() == QEvent.Wheel and event.modifiers() & Qt.ControlModifier:
                delta = event.angleDelta().y()
                if delta:
                    self._temporary_zoom_widget(obj, 1 if delta > 0 else -1)
                    event.accept()
                    return True
        return super().eventFilter(obj, event)

    def _handle_navigation_key(self, obj, event):
        """Arrow / Home / End / Page keys change the image; Escape in the caption box goes to the image strip."""
        if QApplication.activeWindow() is not self:
            return False                                 # a dialog is in front: its own keys
        if event.key() == Qt.Key_Escape and obj is getattr(self, "text_edit", None) and not event.modifiers():
            self._focus_image_strip()
            return True
        focus = QApplication.focusWidget()
        if not self.pairs or obj is not (focus if focus is not None else self):
            return False
        step = keyboard_nav.navigation_for(event, obj)
        if step is None:
            return False
        delta, edge = step
        if edge is None:
            self._select_relative(delta)
        else:
            self._select_edge(edge)
        return True

    def keyPressEvent(self, event):
        if event.modifiers() & Qt.ControlModifier and event.key() in (Qt.Key_Plus, Qt.Key_Equal, Qt.Key_Minus):
            widget = self.focusWidget()
            if isinstance(widget, QTextEdit):
                self._temporary_zoom_widget(widget, 1 if event.key() in (Qt.Key_Plus, Qt.Key_Equal) else -1)
                event.accept()
                return
        super().keyPressEvent(event)
