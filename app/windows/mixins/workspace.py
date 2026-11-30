from __future__ import annotations

import csv
import io
from contextlib import contextmanager
from pathlib import Path
from stat import S_ISREG

from PySide6.QtCore import QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QDialog, QMessageBox, QStyle
from shiboken6 import isValid as shiboken_is_valid

from ... import animation_manager as am, icons, motion, project_history
from ...core import directory_snapshot
from ...diagnostics import log
from ...memory import trim_free_memory_soon
from ...dialogs import (
    CaptionStorageDialog, DatasetHealthDialog, DuplicatesDialog, MergeDirectoriesDialog, PreUploadCheckDialog,
)
from ...operation_history import UndoOperation
from ...persistence import atomic_write_text
from ...tag_manager import TagManagerDialog

class WorkspaceMixin:
    # ---- undo tree -------------------------------------------------------------------------
    # An operation's ``undo``/``redo`` callbacks only change files. They may return a dict of
    # hints - ``{"select": path, "renamed": {old: new}, "pixel_paths": [...]}`` - which the runner
    # uses to patch the open dataset in place (no rescan, selection kept).
    def _record_undo(self, description, callback, redo=None):
        node = self._operation_history.push(UndoOperation(description, callback, redo))
        self._refresh_undo_actions()
        return node

    def _refresh_undo_actions(self):
        tree = self._operation_history
        undo_text = f"Undo {tree.next_description}" if tree.can_undo else "Undo"
        redo_text = f"Redo {tree.redo_description}" if tree.can_redo else "Redo"
        for attr, enabled, text in (("undo_action", tree.can_undo, undo_text), ("redo_action", tree.can_redo, redo_text)):
            action = getattr(self, attr, None)
            if action is not None and shiboken_is_valid(action):
                action.setEnabled(enabled)
                action.setText(text)
        self._set_toolbar_flag("undo", tree.can_undo)
        self._set_toolbar_flag("redo", tree.can_redo)
        self.undoTreeChanged.emit()

    def _run_undo_steps(self, steps):
        """Run ``[(node, "undo"|"redo"), ...]`` in order; returns the number that completed.

        The dataset is patched once at the end. A failing step stops the run and is reported;
        everything before it stays applied and the tree reflects exactly that.
        """
        hints = {"renamed": {}, "pixel_paths": [], "select": None}
        done = 0
        try:
            for node, direction in steps:
                callback = node.undo if direction == "undo" else node.redo
                if callback is None:
                    raise OSError("this step cannot be redone")
                log.info("%s: %s", direction, node.description)
                result = callback() or {}
                if direction == "undo":
                    self._operation_history.mark_undone(node)
                else:
                    self._operation_history.mark_redone(node)
                done += 1
                hints["renamed"].update(result.get("renamed", {}))
                hints["pixel_paths"] += list(result.get("pixel_paths", ()))
                hints["select"] = result.get("select", hints["select"])
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, "Undo failed", f"Could not {direction} {node.description}.\n\n{exc}")
        finally:
            if done:
                with self._auto_reload_paused():
                    self._sync_pairs_with_disk(select=hints["select"], pixel_paths=hints["pixel_paths"], renamed=hints["renamed"])
                    self._update_directory_navigation_ui()
            self._refresh_undo_actions()
        return done

    def undo_last_operation(self):
        node = self._operation_history.peek()
        if node is not None and self._run_undo_steps([(node, "undo")]):
            self.status_label.setText(f"Undid {node.description}.")

    def redo_last_operation(self):
        node = self._operation_history.redo_target()
        if node is not None and self._run_undo_steps([(node, "redo")]):
            self.status_label.setText(f"Redid {node.description}.")

    def jump_to_undo_node(self, target):
        """Go to any state in the undo tree (undo up to the common ancestor, then redo down)."""
        undo_nodes, redo_nodes = self._operation_history.route_to(target)
        steps = [(n, "undo") for n in undo_nodes] + [(n, "redo") for n in redo_nodes]
        if steps and self._run_undo_steps(steps) == len(steps):
            self.status_label.setText(f"Went to: {target.description}.")

    def open_undo_history(self):
        from ...dialogs import UndoTreeDialog
        dialog = getattr(self, "_undo_tree_dialog", None)
        if dialog is None or not shiboken_is_valid(dialog):
            dialog = self._undo_tree_dialog = UndoTreeDialog(self)
        dialog.refresh()
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def _theme_icon(self, name, fallback):
        icon = QIcon.fromTheme(name)
        return icons.recolored(icon if not icon.isNull() else self.style().standardIcon(fallback))      # follows light/dark (app/icons.py)

    def _workspace_splitter_moved(self, pos, index):
        if getattr(self, "_restoring_workspace", False):
            return
        self._schedule_workspace_layout_save()

    def _schedule_workspace_layout_save(self):
        # A splitter drag emits splitterMoved continuously; QSettings writes the
        # file once per event-loop turn after every setValue, so persist only
        # once the drag has been idle for a moment (closeEvent saves directly).
        timer = getattr(self, "_workspace_save_timer", None)
        if timer is None:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(500)
            timer.timeout.connect(self._save_workspace_layout)
            self._workspace_save_timer = timer
        timer.start()

    def _save_workspace_layout(self):
        timer = getattr(self, "_workspace_save_timer", None)
        if timer is not None and timer.isActive():
            timer.stop()
        sizes = self.workspace.sizes()
        if len(sizes) != 2:
            return
        self.settings.setValue("ui/workspace_sizes", sizes)
        self._settings_changed()

    def _normalized_workspace_sizes(self, requested):
        """Clamp the two remaining workspace panes to usable minimum widths."""
        minimums = [520, 600]
        try:
            values = [max(1, int(v)) for v in requested]
        except (TypeError, ValueError):
            values = [700, 700]
        if len(values) != 2:
            values = [700, 700]
    
        total = max(1, self.workspace.width())
        if total < sum(minimums):
            return minimums
    
        left = max(minimums[0], values[0])
        right = max(minimums[1], values[1])
        if left + right <= total:
            return [left, right]
    
        # Preserve the right editor's minimum first, then give the remainder
        # to the image viewer.
        right = min(right, max(minimums[1], total - minimums[0]))
        left = total - right
        if left < minimums[0]:
            left = minimums[0]
            right = total - left
        return [max(minimums[0], left), max(minimums[1], right)]

    def _restore_workspace_layout(self):
        self._restoring_workspace = True
        try:
            sizes = self._workspace_sizes
            if not isinstance(sizes, (list, tuple)) or len(sizes) != 2:
                sizes = [700, 700]
            self.workspace.setSizes(self._normalized_workspace_sizes(sizes))
        finally:
            self._restoring_workspace = False

    # ---- hide / show the bottom strip (2.16.0) -----------------------------------------------------------------
    def _update_strip_toggle(self):
        """Arrow, tooltip and menu text of the one button that hides and shows the image / directory strip."""
        collapsed = bool(getattr(self, "strip_collapsed", False))
        text = "Show the image strip  (Ctrl+Shift+H)" if collapsed else "Hide the image strip  (Ctrl+Shift+H)"
        button = getattr(self, "strip_toggle_button", None)
        if button is not None and shiboken_is_valid(button):
            name, fallback = (("arrow-up", QStyle.SP_ArrowUp) if collapsed else ("arrow-down", QStyle.SP_ArrowDown))
            button.setIcon(self._theme_icon(name, fallback))
            button.setToolTip(text)
            button.setAccessibleName(text)
        action = getattr(self, "toggle_strip_action", None)
        if action is not None and shiboken_is_valid(action):
            action.setText("Show Image Strip" if collapsed else "Hide Image Strip")

    def _place_strip_toggle(self):
        """The hide/show button: in the strip's header row while the strip is open, in the bottom-right corner of the status bar while it is hidden."""
        button = getattr(self, "strip_toggle_button", None)
        header, footer = getattr(self, "_thumb_header_layout", None), getattr(self, "_footer_layout", None)
        if button is None or header is None or footer is None or not shiboken_is_valid(button):
            return
        collapsed = bool(getattr(self, "strip_collapsed", False))
        target, other = (footer, header) if collapsed else (header, footer)
        other.removeWidget(button)
        if target.indexOf(button) < 0:
            target.addWidget(button)
        side = 24 if collapsed else 30                     # a smaller button keeps the status bar slim
        button.setFixedSize(side, side)

    def toggle_thumbnail_strip(self, collapsed=None):
        """Hide the strip of pictures and folders together with its header row (Images, tabs, search, filter). The button moves to the status bar."""
        want = (not getattr(self, "strip_collapsed", False)) if collapsed is None else bool(collapsed)
        if want == bool(getattr(self, "strip_collapsed", False)):
            return
        self._apply_strip_collapsed(want, animate=True)

    def _strip_full_height(self):
        return max(1, int(getattr(self, "_strip_height", 0) or 138))

    def _apply_strip_collapsed(self, collapsed, animate=True):
        stack = getattr(self, "thumbnail_view_stack", None)
        if stack is None or not shiboken_is_valid(stack):
            return
        self.strip_collapsed = bool(collapsed)
        self.settings.setValue("ui/strip_collapsed", self.strip_collapsed)
        self._settings_changed()
        self._update_strip_toggle()
        self._place_strip_toggle()
        header = getattr(self, "thumbnail_header", None)
        if not collapsed and header is not None and shiboken_is_valid(header):
            header.show()                                  # opening: the header is back at once, the strip slides open
        full = self._strip_full_height()
        duration = am.get().duration("strip.slide", 200, self.settings) if animate and stack.isVisible() else 0

        def set_height(value):
            if shiboken_is_valid(stack):
                stack.setFixedHeight(max(0, int(round(value))))

        def finish():
            if not shiboken_is_valid(stack):
                return
            if self.strip_collapsed:
                stack.setFixedHeight(0)
                stack.hide()
                if header is not None and shiboken_is_valid(header):
                    header.hide()                          # the header row goes with the strip
            else:
                stack.setFixedHeight(self._strip_full_height())
                if hasattr(self, "_schedule_visible_thumbnail_loads"):
                    self._schedule_visible_thumbnail_loads()          # thumbnails that scrolled out of view load again

        if collapsed:
            start = stack.height() if stack.height() > 0 else full
            if duration == 0:
                finish()
            else:
                motion.animate_value(stack, float(start), 0.0, duration, set_height, easing=am.get().easing("strip.slide"), done=finish)
        else:
            stack.show()
            if duration == 0:
                finish()
            else:
                stack.setFixedHeight(0)
                motion.animate_value(stack, 0.0, float(full), duration, set_height, easing=am.get().easing("strip.slide"), done=finish)

    def _save_last_session(self):
        pair = getattr(self, "current_pair", None)
        directory = getattr(self, "_current_directory_path", None)
        if directory:
            self.settings.setValue("session/directory", str(directory))
            root = getattr(self, "_dataset_root_directory", None)
            self.settings.setValue("session/root", str(root or directory))
        if pair is not None:
            self.settings.setValue("session/image", str(pair.image_path))
        self._settings_changed()

    def _restore_last_session(self):
        directory = self.settings.value("session/directory", "")
        image = self.settings.value("session/image", "")
        target = project_history.session_target(self.settings.value("session/root", ""), directory)
        if target is None:
            return
        root, directory = Path(target[0]), Path(target[1])
        if not directory.is_dir():
            return
        if not root.is_dir():
            root = directory
        # The same project again: the root stays the root, the saved folder is where we were, and Back leads up to the root.
        self._dataset_root_directory = root.resolve()
        history = [str(root.resolve())]
        if directory.resolve() != root.resolve():
            history.append(str(directory.resolve()))
        self._directory_navigation_history = history
        self._directory_navigation_index = len(history) - 1
        self._pending_directory_navigation = (directory.resolve(), False)
        self._directory_navigation_pending_index = None
        self._load_directory(directory, preserve_current=(Path(image) if image else None, None))

    def open_dataset_health(self):
        if not self.pairs:
            QMessageBox.information(self, "Dataset Health", "Load a dataset first.")
            return
        caption_map = {}
        try:
            if self._effective_caption_mode() == "csv":
                mapping, _ = self._load_csv_mapping()
                caption_map = {str((pair.image_path).resolve()): pair.image_path.name in mapping for pair in self.pairs}
            else:
                caption_map = {str(pair.image_path.resolve()): pair.text_path.is_file() for pair in self.pairs}
        except (OSError, ValueError, UnicodeDecodeError) as exc:
            QMessageBox.critical(self, "Dataset Health", f"Could not read caption sources.\n\n{exc}")
            return
        dialog = DatasetHealthDialog(self, list(self.pairs), caption_map, self)
        dialog.exec()
        trim_free_memory_soon("health closed")

    def open_pre_upload_check(self):
        if not self.pairs:
            QMessageBox.information(self, "Pre-Upload Check", "Load a dataset first.")
            return
        dialog = PreUploadCheckDialog(self)
        dialog.exec()
        trim_free_memory_soon("pre-upload check closed")

    def open_tag_manager(self, start_tab=None):
        if not self.pairs:
            QMessageBox.information(self, "Tag Manager", "Load a dataset first.")
            return
        dialog = TagManagerDialog(self)
        if start_tab == "stats":
            dialog.show_statistics_tab()
        dialog.exec()
        trim_free_memory_soon("tag manager closed")

    def open_tag_stats(self):
        # Tag analysis now lives inside Tag Manager (Statistics tab) rather
        # than a separate window, so editing tags and reviewing their
        # frequency/combinations happens in one place.
        self.open_tag_manager(start_tab="stats")

    def open_duplicates_finder(self):
        if not self.pairs:
            QMessageBox.information(self, "Find Duplicate Images", "Load a dataset first.")
            return
        dialog = DuplicatesDialog(self)
        dialog.exec()
        trim_free_memory_soon("duplicates closed")

    def open_merge_directories(self):
        if not self.pairs:
            QMessageBox.information(self, "Merge Directories", "Load a dataset first.")
            return
        dialog = MergeDirectoriesDialog(self)
        dialog.exec()
        trim_free_memory_soon("merge closed")
    def _show_history_if_needed(self):
        # History is exposed from the Open Directory drop-down; there is no
        # permanent History pane anymore.
        self._refresh_previous_directories_menu()

    def _load_history(self):
        raw = self.settings.value("history/directories", [])
        if raw is None:
            raw = []
        elif isinstance(raw, str):
            raw = [raw] if raw else []
        self._history = project_history.collapse(raw)      # older versions listed every sub-folder as its own project
        if self._history != [str(Path(x)) for x in raw if x]:
            self.settings.setValue("history/directories", self._history)
            self._settings_changed()
        self._refresh_previous_directories_menu()

    def _clear_history(self):
        self._history = []
        self.settings.setValue("history/directories", [])
        self._settings_changed()
        self._refresh_previous_directories_menu()

    def _remember_directory(self, directory: Path):
        """Remember the PROJECT (its root folder). Sub-folders of a known project never get an entry of their own."""
        new_history = project_history.remember(self._history, directory.resolve())
        if new_history == self._history:
            return                                          # nothing changed: no settings write
        self._history = new_history
        self.settings.setValue("history/directories", self._history)
        self._settings_changed()
        self._refresh_previous_directories_menu()

    def remove_history(self, directory):
        # Kept as a compatibility helper for older saved UI state/code paths.
        self._history = [d for d in self._history if d != directory]
        self.settings.setValue("history/directories", self._history)
        self._settings_changed()
        self._refresh_previous_directories_menu()

    def _directory_changed(self, path):
        log.info("watcher: directory changed %s", path)
        if self._current_directory_path and Path(self._current_directory_path) == Path(path):
            self._auto_reload_timer.start()

    def _file_changed(self, path):
        log.info("watcher: file changed %s", path)
        if self._current_directory_path and Path(path).parent == Path(self._current_directory_path):
            self._auto_reload_timer.start()

    def _auto_reload_directory(self):
        if getattr(self, "_auto_reload_suspended", 0):
            return          # the app is changing files itself; it patches its own state in place
        directory = self._current_directory_path
        if directory is None:
            return
        directory = Path(directory)
        try:
            snapshot = self._make_directory_snapshot(directory)
        except OSError:
            return
        if self._directory_snapshot == snapshot:
            log.info("auto-reload: no change detected")
            return
        log.info("auto-reload: change detected in %s, reloading", directory)
        current_path = self.current_pair.image_path if self.current_pair else None
        current_index = self.pairs.index(self.current_pair) if self.current_pair in self.pairs else None
        unsaved = self.text_edit.toPlainText() if self.current_pair else ""
        self._load_directory(directory, preserve_current=(current_path, unsaved, current_index))

    @staticmethod
    def _make_directory_snapshot(directory):
        return directory_snapshot(Path(directory))

    def _patch_directory_snapshot(self, pair):
        """Refresh one caption's entry in the change-detection snapshot.

        After the app's own save only that caption can have changed, so re-stat
        it instead of rescanning the whole directory. Image fields of the entry
        are kept as recorded, so a genuine external change to anything else is
        still detected by the next auto-reload check. Falls back to a full scan
        when there is no snapshot or the image is not in it.
        """
        snapshot = getattr(self, "_directory_snapshot", None)
        directory = pair.image_path.parent
        name = pair.image_path.name
        if snapshot:
            for index, entry in enumerate(snapshot):
                if entry[0] == name:
                    try:
                        text_mtime = pair.text_path.stat().st_mtime_ns
                        text_exists = True
                    except OSError:
                        text_mtime, text_exists = 0, False
                    patched = (entry[0], entry[1], entry[2], text_exists, text_mtime)
                    self._directory_snapshot = snapshot[:index] + (patched,) + snapshot[index + 1:]
                    return
        self._directory_snapshot = self._make_directory_snapshot(directory) if self.pairs else None

    def choose_caption_storage(self):
        dialog = CaptionStorageDialog(self, self.caption_source_mode, self.csv_path)
        if dialog.exec() != QDialog.Accepted:
            return
        self.caption_source_mode = str(dialog.mode_combo.currentData())
        self.csv_path = dialog.csv_edit.text().strip()
        if self.caption_source_mode == "csv" and not self.csv_path:
            QMessageBox.warning(self, "Caption Storage", "Select a CSV file.")
            return
        self.settings.setValue("captions/mode", self.caption_source_mode)
        self.settings.setValue("captions/csv_path", self.csv_path)
        self._settings_changed()
        self._invalidate_caption_source()
        self._update_caption_source_label()
        if self.pairs:
            self.reload_directory()

    _caption_mode_cache = None   # ((directory, csv_path), "txt"|"csv") for Auto mode
    _csv_cache = None            # ((path, mtime_ns, size), mapping, fields) for the active CSV
    _csv_batch_depth = 0
    _csv_batch_dirty = False

    def _invalidate_caption_source(self):
        """Forget the cached Auto-mode decision and the parsed CSV (call after any change to either)."""
        self._caption_mode_cache = None
        self._csv_cache = None

    def _effective_caption_mode(self):
        if self.caption_source_mode == "txt": return "txt"
        if self.caption_source_mode == "csv": return "csv"
        directory = self.pairs[0].image_path.parent if self.pairs else None
        key = (str(directory) if directory else None, self.csv_path)
        cached = self._caption_mode_cache
        if cached is not None and cached[0] == key:
            return cached[1]
        result = "txt"
        if directory:
            candidate = directory / "captions.csv"
            if candidate.is_file():
                self.csv_path = str(candidate)
                result = "csv"
        self._caption_mode_cache = ((str(directory) if directory else None, self.csv_path), result)
        log.info("captions: source is %s (%s mode)", result, self.caption_source_mode)
        return result

    def _caption_source_text(self):
        """Short human-readable description of where captions are read from."""
        mode = self._effective_caption_mode() if self.pairs else ("csv" if self.caption_source_mode == "csv" else "txt")
        origin = "" if self.caption_source_mode in ("txt", "csv") else " (auto)"
        if mode == "csv":
            name = Path(self.csv_path).name if self.csv_path else "CSV"
            return f"Captions: {name}{origin}"
        return f"Captions: .txt files{origin}"

    def _update_caption_source_label(self):
        label = getattr(self, "footer_captions", None)
        if label is None or not shiboken_is_valid(label):
            return
        label.setText("●  " + self._caption_source_text())
        label.setToolTip(self.csv_path if self._effective_caption_mode() == "csv" and self.pairs else "One .txt file next to each image")

    @staticmethod
    def _csv_key(path):
        try:
            stat = path.stat()
        except OSError:
            return None
        return (str(path), stat.st_mtime_ns, stat.st_size) if S_ISREG(stat.st_mode) else None

    @staticmethod
    def _parse_csv(path):
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            fields = {f.strip().lower(): f for f in (reader.fieldnames or []) if f}
            filename_field = next((fields[k] for k in ("filename", "image", "file", "name") if k in fields), None)
            caption_field = next((fields[k] for k in ("caption", "text", "prompt") if k in fields), None)
            if not filename_field or not caption_field:
                raise ValueError("CSV must contain a filename/image column and a caption/text column.")
            mapping = {}
            for row in reader:
                name = (row.get(filename_field) or "").strip()
                if name: mapping[name] = row.get(caption_field) or ""
            return mapping, (filename_field, caption_field)

    def _csv_cached(self):
        """Parsed ``(mapping, fields)`` of the active CSV, shared: callers must not mutate it.

        Re-parsed only when the file's path, mtime or size changes, so a loop over every pair
        costs one parse instead of one per pair.
        """
        path = Path(self.csv_path)
        key = self._csv_key(path)
        if key is None:
            self._csv_cache = None
            return {}, None
        cache = self._csv_cache
        if cache is not None and cache[0] == key:
            return cache[1], cache[2]
        mapping, fields = self._parse_csv(path)
        self._csv_cache = (key, mapping, fields)
        log.info("captions: parsed %s (%d rows)", path.name, len(mapping))
        return mapping, fields

    def _load_csv_mapping(self):
        """A private, mutable copy of the CSV mapping (safe for callers that edit it)."""
        mapping, fields = self._csv_cached()
        return dict(mapping), fields

    def _caption_for_pair(self, pair):
        if self._effective_caption_mode() == "txt":
            if not pair.text_path.is_file(): return "", False
            return pair.text_path.read_text(encoding="utf-8"), True
        mapping, _ = self._csv_cached()
        return mapping.get(pair.image_path.name, ""), pair.image_path.name in mapping

    @contextmanager
    def _csv_write_batch(self):
        """Coalesce CSV caption saves: many ``_save_caption`` calls, one file write at the end."""
        self._csv_batch_depth += 1
        try:
            yield
        finally:
            self._csv_batch_depth -= 1
            if self._csv_batch_depth == 0 and self._csv_batch_dirty:
                self._csv_batch_dirty = False
                path = Path(self.csv_path).expanduser()
                mapping, fields = self._csv_cached()
                self._write_csv(path, mapping, fields or ("filename", "caption"))

    def _write_csv(self, path, mapping, fields):
        rows = [{fields[0]: name, fields[1]: caption} for name, caption in sorted(mapping.items())]
        buffer = io.StringIO(newline="")
        writer = csv.DictWriter(buffer, fieldnames=list(fields))
        writer.writeheader()
        writer.writerows(rows)
        atomic_write_text(path, buffer.getvalue(), skip_if_unchanged=True)
        self._csv_cache = (self._csv_key(Path(self.csv_path)), mapping, fields)

    def _save_caption(self, pair, content):
        content = content.strip()
        self._thumbnail_tag_cache.pop(str(pair.image_path), None)
        if self._effective_caption_mode() == "txt":
            atomic_write_text(pair.text_path, content, skip_if_unchanged=True); return
        path = Path(self.csv_path).expanduser()
        # Never attempt to open a directory as the caption database. Older
        # settings or an invalid CSV selection can leave a directory such as
        # "." here; in Auto mode, recover to the dataset's captions.csv.
        if path.is_dir() or str(path).strip() in ("", "."):
            if self.pairs:
                path = self.pairs[0].image_path.parent / "captions.csv"
                self.csv_path = str(path)
            else:
                raise ValueError("The configured caption CSV path is a directory, not a CSV file.")
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
            self._invalidate_caption_source()
        if self._csv_batch_depth:
            mapping, fields = self._csv_cached()   # the editor's own cache: edit in place, flush once at the end
            mapping[pair.image_path.name] = content
            self._csv_batch_dirty = True
            return
        mapping, fields = self._load_csv_mapping()
        if fields is None: fields = ("filename", "caption")
        mapping[pair.image_path.name] = content
        self._write_csv(path, mapping, fields)
