from __future__ import annotations

import hashlib
import json
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox

from .... import rejected_dirs as rejected_dirs_lib
from ....persistence import atomic_write_text
from ....ui.gallery import BrowseDialog


class FixMarksMixin:
    def _fix_config_file(self, directory: Path) -> Path:
        return directory / ".dataset_studio" / "fix_marks.json"

    def _sha256(self, path: Path) -> str:
        return self._cached_sha256(path)

    # Content hashing (for both fix-mark change detection and the content-
    # rating lookup below) reads and hashes the *entire file*, which is the
    # single most expensive per-image operation in the app. Both call sites
    # previously re-hashed unconditionally, including once per image on
    # every directory load/reload just to look up a rating icon - a real,
    # user-visible freeze on datasets of any size. This cache, keyed by
    # (path, mtime, size), means a file is only ever re-hashed after it has
    # actually changed on disk. Bounded with simple LRU eviction so a long
    # session browsing many different directories doesn't grow it forever.
    _MAX_DIGEST_CACHE = 20000

    def _cached_sha256(self, path: Path) -> str:
        path = Path(path)
        key = str(path)
        stat = path.stat()
        stamp = (stat.st_mtime_ns, stat.st_size)
        cached = self._file_digest_cache.get(key)
        if cached is not None and cached[0] == stamp:
            self._file_digest_cache.move_to_end(key)
            return cached[1]
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        value = digest.hexdigest()
        self._file_digest_cache[key] = (stamp, value)
        self._file_digest_cache.move_to_end(key)
        while len(self._file_digest_cache) > self._MAX_DIGEST_CACHE:
            self._file_digest_cache.popitem(last=False)
        return value

    def _all_mark_types(self):
        """Return built-in plus user-defined mark types in stable order."""
        return list(self.TASK_TYPES) + [m for m in self._custom_mark_types if m not in self.TASK_TYPES and m != self.REJECT_MARK]

    def _is_rejected(self, pair):
        entry = self._fix_marks.get(pair.image_path.name, {})
        return bool(entry.get("rejected", False)) if isinstance(entry, dict) else False

    def _tasks_from_entry(self, entry):
        if not isinstance(entry, dict):
            return []
        tasks = entry.get("tasks")
        if isinstance(tasks, list):
            allowed = set(self._all_mark_types())
            return [t for t in tasks if t in allowed]
        if entry.get("marked", False):
            return ["Needs Changes"]
        return []

    def _tasks_for_pair(self, pair):
        return self._tasks_from_entry(self._fix_marks.get(pair.image_path.name))

    def _load_fix_marks(self, directory: Path):
        self._fix_config_path = self._fix_config_file(directory)
        self._fix_marks = {}
        self._custom_mark_types = []
        self._rejected_dirs = set()
        try:
            if self._fix_config_path.is_file():
                data = json.loads(self._fix_config_path.read_text(encoding="utf-8"))
                raw = data.get("images", {}) if isinstance(data, dict) else {}
                custom = data.get("custom_marks", []) if isinstance(data, dict) else []
                dirs = data.get("rejected_dirs", []) if isinstance(data, dict) else []
                if isinstance(dirs, list):
                    self._rejected_dirs = rejected_dirs_lib.clean(dirs)
                if isinstance(custom, list):
                    self._custom_mark_types = [str(x).strip() for x in custom if str(x).strip()]
                if isinstance(raw, dict):
                    self._fix_marks = raw
                    changed = False
                    for name, entry in list(self._fix_marks.items()):
                        if isinstance(entry, dict) and "tasks" not in entry:
                            entry["tasks"] = ["Needs Changes"] if entry.get("marked", False) else []
                            changed = True
                    if changed:
                        self._save_fix_marks()
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            self._fix_marks = {}
            self._custom_mark_types = []
            self._rejected_dirs = set()

    def _save_fix_marks(self):
        if self._fix_config_path is None:
            return
        self._fix_config_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"version": 3, "custom_marks": self._custom_mark_types, "images": self._fix_marks,
                   "rejected_dirs": sorted(getattr(self, "_rejected_dirs", ()))}
        atomic_write_text(self._fix_config_path, json.dumps(payload, indent=2, sort_keys=True))

    def _fix_state(self, pair):
        tasks = self._tasks_for_pair(pair)
        if not tasks:
            return "unmarked", None
        entry = self._fix_marks.get(pair.image_path.name, {})
        stored = str(entry.get("sha256", "")) if isinstance(entry, dict) else ""
        try:
            current = self._sha256(pair.image_path)
        except OSError:
            return "needs_update", stored
        if stored and current != stored:
            return "updated", current
        return "needs_update", current

    def _update_mark_entry(self, pair, mutate):
        entry = self._fix_marks.get(pair.image_path.name)
        if not isinstance(entry, dict):
            entry = {}
        mutate(entry)
        tasks = self._tasks_from_entry(entry)
        entry["tasks"] = tasks
        entry["marked"] = bool(tasks)
        if tasks or entry.get("rejected", False):
            try:
                entry["sha256"] = self._sha256(pair.image_path)
            except OSError:
                pass
            self._fix_marks[pair.image_path.name] = entry
        else:
            self._fix_marks.pop(pair.image_path.name, None)

    def set_tasks_for_indices(self, indices, task, enabled=True):
        indices = [i for i in dict.fromkeys(indices) if 0 <= i < len(self.pairs)]
        if task not in self._all_mark_types() or not indices:
            return
        for index in indices:
            pair = self.pairs[index]
            def mutate(entry, t=task, on=enabled):
                tasks = self._tasks_from_entry(entry)
                if on and t not in tasks:
                    tasks.append(t)
                elif not on:
                    tasks = [x for x in tasks if x != t]
                entry["tasks"] = tasks
            self._update_mark_entry(pair, mutate)
            self._refresh_thumbnail_item(index)
        self._save_fix_marks()
        self._update_fix_ui()
        self._update_marked_filter_label()
        self._apply_thumbnail_filters()
        self._refresh_browse_views()

    def set_rejected_for_indices(self, indices, rejected=True):
        indices = [i for i in dict.fromkeys(indices) if 0 <= i < len(self.pairs)]
        for index in indices:
            pair = self.pairs[index]
            self._update_mark_entry(pair, lambda entry, value=bool(rejected): entry.__setitem__("rejected", value))
            self._refresh_thumbnail_item(index)
        self._save_fix_marks()
        self._update_fix_ui()
        self._update_marked_filter_label()
        self._apply_thumbnail_filters()
        self._refresh_browse_views()

    # ---- rejected directories: a whole folder left out of the export ------------------------------------------------------
    def _rejected_dir_base(self):
        path = getattr(self, "_fix_config_path", None)
        return None if path is None else Path(path).parent.parent

    def _is_directory_rejected(self, path) -> bool:
        base = self._rejected_dir_base()
        keys = getattr(self, "_rejected_dirs", None)
        if base is None or not keys:
            return False
        rel = rejected_dirs_lib.key_for(base, path)
        return rel is not None and rejected_dirs_lib.covered(keys, rel)

    def set_directories_rejected(self, paths, rejected=True) -> int:
        """Reject (or include again) whole folders for the export. Returns how many changed."""
        base = self._rejected_dir_base()
        if base is None:
            return 0
        keys = [k for k in (rejected_dirs_lib.key_for(base, p) for p in paths) if k]
        current = set(getattr(self, "_rejected_dirs", ()))
        updated = rejected_dirs_lib.add(current, keys) if rejected else rejected_dirs_lib.remove(current, keys)
        if updated == current:
            return 0
        self._rejected_dirs = updated
        self._save_fix_marks()
        if hasattr(self, "_refresh_directory_card_states"):
            self._refresh_directory_card_states()
        verb = "left out of" if rejected else "included in"
        self.status_label.setText(f"{len(keys)} folder(s) {verb} the exported dataset.")
        return len(keys)

    def _strip_selected_indices(self):
        """Pair indices selected in the image strip (empty when none)."""
        model = getattr(self, "thumbnails", None)
        selection = model.selectionModel() if model is not None else None
        if selection is None:
            return []
        return sorted({self.thumbnail_model.pair_index_for_row(i.row()) for i in selection.selectedIndexes()})

    def _reject_target_indices(self):
        """Marks > Reject acts on the images selected in the strip (when the current image is one of them), else on the current image."""
        current = self.pairs.index(self.current_pair) if self.current_pair in self.pairs else None
        selected = self._strip_selected_indices()
        if len(selected) > 1 and (current is None or current in selected):
            return selected
        return [current] if current is not None else []

    def manage_custom_marks(self):
        current = list(self._custom_mark_types)
        while True:
            text, ok = QInputDialog.getText(self, "Custom Marks", "Add a custom mark/filter name:\n(Leave blank to finish)")
            if not ok or not text.strip():
                break
            name = text.strip()
            if name in self.TASK_TYPES or name == self.REJECT_MARK or name in current:
                QMessageBox.information(self, "Custom Marks", f'"{name}" already exists.')
                continue
            if len(name) > 40:
                QMessageBox.warning(self, "Custom Marks", "Custom mark names must be 40 characters or fewer.")
                continue
            current.append(name)
        if current != self._custom_mark_types:
            self._custom_mark_types = current
            self._save_fix_marks()
            self._rebuild_mark_filters()
            self._refresh_browse_views()

    def _rebuild_mark_filters(self):
        for combo in (getattr(self, "filter_combo", None),):
            if combo is None:
                continue
            current = combo.currentData()
            combo.blockSignals(True)
            combo.clear()
            combo.addItem("All Images (0)", "all")
            combo.addItem("Untagged (0)", "untagged")
            combo.addItem("Tagged (0)", "tagged")
            combo.addItem("Marked (0)", "marked")
            combo.addItem("Rejected (0)", "rejected")
            for mark in self._all_mark_types():
                combo.addItem(mark, f"task:{mark}")
            if current is not None:
                idx = combo.findData(current)
                if idx >= 0:
                    combo.setCurrentIndex(idx)
            combo.blockSignals(False)
        for widget in QApplication.topLevelWidgets():
            if isinstance(widget, BrowseDialog):
                widget._rebuild_filter_combo()

    def clear_tasks_for_indices(self, indices):
        for index in [i for i in dict.fromkeys(indices) if 0 <= i < len(self.pairs)]:
            pair = self.pairs[index]
            self._update_mark_entry(pair, lambda entry: entry.__setitem__("tasks", []))
            self._refresh_thumbnail_item(index)
        self._save_fix_marks()
        self._update_fix_ui()
        self._update_marked_filter_label()
        self._apply_thumbnail_filters()
        self._refresh_browse_views()

    def mark_image_for_update(self, index=None):
        if index is None:
            if self.current_pair is None:
                return
            index = self.pairs.index(self.current_pair)
        self.set_tasks_for_indices([index], "Needs Changes", True)
        if 0 <= index < len(self.pairs):
            self.status_label.setText(f"Marked {self.pairs[index].image_path.name} as needing changes.")

    def clear_image_update_mark(self, index=None):
        if index is None:
            if self.current_pair is None:
                return
            index = self.pairs.index(self.current_pair)
        self.set_tasks_for_indices([index], "Needs Changes", False)
        if 0 <= index < len(self.pairs):
            self.status_label.setText(f"Cleared Needs Changes for {self.pairs[index].image_path.name}.")

    def toggle_fix_mark(self):
        if self.current_pair is None:
            return
        self.set_tasks_for_indices([self.pairs.index(self.current_pair)], "Needs Changes", "Needs Changes" not in self._tasks_for_pair(self.current_pair))

    def _update_fix_ui(self):
        if not self.current_pair:
            if hasattr(self, "fix_status_label"):
                self.fix_status_label.clear()
            if hasattr(self, "mark_fix_button"):
                self.mark_fix_button.setText("Mark Current Image for Update")
            if hasattr(self, "mark_toolbar_button"):
                self.mark_toolbar_button.setText("Mark")
            return
        tasks = self._tasks_for_pair(self.current_pair)
        if tasks:
            self.fix_status_label.setText("Tasks: " + ", ".join(tasks))
            self.mark_fix_button.setText("Clear All Tasks")
            if hasattr(self, "mark_toolbar_button"):
                self.mark_toolbar_button.setText("Mark")
        else:
            self.fix_status_label.setText("")
            self.mark_fix_button.setText("Mark Current Image for Update")
            if hasattr(self, "mark_toolbar_button"):
                self.mark_toolbar_button.setText("Mark")

    def _refresh_thumbnail_item(self, index):
        if not hasattr(self, "thumbnail_model") or not 0 <= index < len(self.pairs):
            return
        tasks = self._tasks_for_pair(self.pairs[index])
        prefix = self._rating_prefix(self.pairs[index]) + (("[" + ",".join(t[:1] for t in tasks) + "] ") if tasks else "")
        if self._is_rejected(self.pairs[index]):
            prefix = "[R] " + prefix
        self.thumbnail_model.update_display_prefix(index, prefix)
        self.thumbnail_model.clear_thumbnail(index)
        QTimer.singleShot(0, self._schedule_visible_thumbnail_loads)

    def _refresh_browse_views(self):
        for widget in QApplication.topLevelWidgets():
            if isinstance(widget, BrowseDialog):
                widget.gallery.viewport().update()
                widget._apply_filter()
