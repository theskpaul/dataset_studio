from __future__ import annotations

import re

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QMessageBox
from shiboken6 import isValid as shiboken_is_valid

from ...ui.gallery import BrowseDialog
from ...memory import trim_free_memory_soon

class NavigationMixin:
    def toggle_auto_number_imports(self, checked):
        self.auto_number_imports = bool(checked)
        if hasattr(self, "auto_number_action") and shiboken_is_valid(self.auto_number_action) and self.auto_number_action.isChecked() != self.auto_number_imports:
            self.auto_number_action.setChecked(self.auto_number_imports)
        if hasattr(self, "settings_auto_number") and self.settings_auto_number.isChecked() != self.auto_number_imports:
            self.settings_auto_number.setChecked(self.auto_number_imports)
        self.settings.setValue("import/auto_number", self.auto_number_imports)
        self._settings_changed()
        if hasattr(self, "auto_number_action") and shiboken_is_valid(self.auto_number_action):
            self.auto_number_action.setChecked(self.auto_number_imports)
        if hasattr(self, "settings_auto_number"):
            try:
                if self.settings_auto_number.isChecked() != self.auto_number_imports:
                    self.settings_auto_number.blockSignals(True)
                    self.settings_auto_number.setChecked(self.auto_number_imports)
                    self.settings_auto_number.blockSignals(False)
            except RuntimeError:
                pass

    def open_browse_mode(self):
        if not self.pairs:
            return
        try:
            selected = self.pairs.index(self.current_pair) if self.current_pair else 0
        except ValueError:
            selected = 0
        dialog = BrowseDialog(self, self.pairs, selected)
        dialog.exec()
        trim_free_memory_soon("browse closed")

    def _select_relative(self, delta):
        if not self.current_pair or not self.pairs:
            return
        try:
            idx = self.pairs.index(self.current_pair)
        except ValueError:
            return
        self.select_pair((idx + delta) % len(self.pairs))

    def _select_edge(self, last):
        """First or last image of the list."""
        if self.pairs:
            self.select_pair(len(self.pairs) - 1 if last else 0)

    def _focus_caption_box(self):
        if self.current_pair is not None:
            self.text_edit.setFocus(Qt.ShortcutFocusReason)

    def _focus_image_strip(self):
        if self.pairs:
            if getattr(self, "strip_collapsed", False):
                self.toggle_thumbnail_strip(False)           # a hidden strip cannot take focus
            self.thumbnails.setFocus(Qt.ShortcutFocusReason)

    def _open_current_folder(self):
        """Show the current image in the file manager (the file is selected where the manager allows it)."""
        if not self.current_pair:
            return
        self._show_path_in_file_manager(self.current_pair.image_path, select=True)

    def _show_current_caption_file(self):
        """Show the current caption file; when captions live in a CSV or the file is missing, show the image."""
        if not self.current_pair:
            return
        text_path = self.current_pair.text_path
        self._show_path_in_file_manager(text_path if text_path.is_file() else self.current_pair.image_path, select=True)

    def _show_path_in_file_manager(self, path, select=False):
        from ...file_manager import show_in_file_manager
        ok, reason = show_in_file_manager(path, select=select)
        if ok:
            self.status_label.setText(f"Opened in the file manager: {path}")
            return True
        self.status_label.setText(f"Could not open the file manager: {reason}")
        QMessageBox.warning(self, "Open in File Manager", f"Could not open the file manager for:\n{path}\n\nReason: {reason}")
        return False

    def _set_thumbnail_filter(self, mode):
        self._thumbnail_filter = mode
        if hasattr(self, "filter_combo"):
            index = self.filter_combo.findData(mode)
            if index >= 0 and self.filter_combo.currentIndex() != index:
                self.filter_combo.blockSignals(True)
                self.filter_combo.setCurrentIndex(index)
                self.filter_combo.blockSignals(False)
        self._apply_thumbnail_filters()

    def _marked_count(self):
        names = {pair.image_path.name for pair in self.pairs}
        return sum(1 for name, entry in self._fix_marks.items() if name in names and isinstance(entry, dict) and self._tasks_from_entry(entry))

    def _update_marked_filter_label(self):
        if not hasattr(self, "filter_combo"):
            return
        index = self.filter_combo.findData("marked")
        if index >= 0:
            self.filter_combo.setItemText(index, f"Marked ({self._marked_count()})")
        index = self.filter_combo.findData("rejected")
        if index >= 0:
            self.filter_combo.setItemText(index, f"Rejected ({sum(1 for p in self.pairs if self._is_rejected(p))})")

    def _set_filter_combo_labels(self, total, tagged=None, untagged=None, marked=None):
        if not hasattr(self, "filter_combo"):
            return
        values = {
            "all": f"All Images ({total})",
            "untagged": f"Untagged ({untagged if untagged is not None else '…'})",
            "tagged": f"Tagged ({tagged if tagged is not None else '…'})",
            "marked": f"Marked ({marked if marked is not None else '…'})",
            "rejected": f"Rejected ({sum(1 for p in self.pairs if self._is_rejected(p))})",
        }
        current = self.filter_combo.currentData() or self._thumbnail_filter
        self.filter_combo.blockSignals(True)
        for index in range(self.filter_combo.count()):
            mode = self.filter_combo.itemData(index)
            if mode in values:
                self.filter_combo.setItemText(index, values[mode])
        index = self.filter_combo.findData(current)
        if index >= 0:
            self.filter_combo.setCurrentIndex(index)
        self.filter_combo.blockSignals(False)

    def _apply_thumbnail_filters(self):
        if not hasattr(self, "thumbnail_model"):
            return
        mode = self.filter_combo.currentData() if hasattr(self, "filter_combo") else self._thumbnail_filter
        mode = mode or "all"
        self._thumbnail_filter = mode
        query = self.image_search_edit.text().strip().casefold() if hasattr(self, "image_search_edit") else ""
        tag_terms = []
        filename_query = query
        explicit_tag_search = "tag:" in query
        if explicit_tag_search:
            parts = re.split(r"\s+tag:", query)
            filename_query = parts[0].strip()
            if filename_query.startswith("tag:"):
                filename_query = ""
            tag_terms = [part.strip() for part in parts[1:] if part.strip()]
            if query.startswith("tag:"):
                first = query[4:]
                pieces = re.split(r"\s+tag:", first)
                tag_terms = [piece.strip() for piece in pieces if piece.strip()]
                filename_query = ""
        visible = []
        for i, pair in enumerate(self.pairs):
            filename_match = bool(filename_query and filename_query in pair.image_path.name.casefold())
            tag_match = False if query else True
            if query:
                key = str(pair.image_path)
                cached = self._thumbnail_tag_cache.get(key)
                if cached is None:
                    try:
                        caption, exists = self._caption_for_pair(pair)
                    except (OSError, UnicodeError):
                        caption, exists = "", False
                    tokens = [part.strip().casefold() for part in self._caption_tokens_for_search(caption)] if exists else []
                    cached = (bool(exists), tokens)
                    self._thumbnail_tag_cache[key] = cached
                exists, tokens = cached
                terms = tag_terms or [query]
                tag_match = bool(exists) and all(any(term in token for token in tokens) for term in terms)
                text_match = (filename_match and tag_match if filename_query else tag_match) if explicit_tag_search else (filename_match or tag_match)
            else:
                text_match = True
            if mode in ("tagged", "untagged"):
                key = str(pair.image_path)
                cached = self._thumbnail_tag_cache.get(key)
                if cached is None:
                    try:
                        _, exists = self._caption_for_pair(pair)
                    except (OSError, UnicodeError):
                        exists = False
                    cached = (bool(exists), [])
                    self._thumbnail_tag_cache[key] = cached
                exists = cached[0]
                filter_match = exists if mode == "tagged" else not exists
            elif mode == "marked":
                filter_match = bool(self._tasks_for_pair(pair))
            elif mode == "rejected":
                filter_match = self._is_rejected(pair)
            else:
                filter_match = True
            if text_match and filter_match:
                visible.append(i)
        self.thumbnail_model.set_visible_indices(visible)
        QTimer.singleShot(0, self._schedule_visible_thumbnail_loads)

    @staticmethod
    def _caption_tokens_for_search(caption):
        return [part.strip() for part in re.split(r",", caption.replace("\r\n", "\n")) if part.strip()]

