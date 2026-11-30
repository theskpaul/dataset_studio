from __future__ import annotations

from shiboken6 import isValid as shiboken_is_valid

import os
import shutil
from pathlib import Path

from PySide6.QtCore import QItemSelectionModel, QPoint, Qt
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QInputDialog, QMenu, QMessageBox

from ....core import IMAGE_EXTENSIONS
from ....dialogs import GroupPickerDialog


class GroupsMixin:
    def show_thumbnail_context_menu(self, position: QPoint):
        model_index = self.thumbnails.indexAt(position)
        if not model_index.isValid():
            return
        index = self.thumbnail_model.pair_index_for_row(model_index.row())
        if not 0 <= index < len(self.pairs):
            return
        selection_model = self.thumbnails.selectionModel()
        modifiers = QApplication.keyboardModifiers()
        if selection_model is not None:
            if modifiers & Qt.ShiftModifier:
                current_rows = [i.row() for i in selection_model.selectedIndexes()]
                anchor_rows = current_rows or [model_index.row()]
                anchor = min(anchor_rows)
                lo, hi = sorted((anchor, model_index.row()))
                selection_model.clearSelection()
                for row in range(lo, hi + 1):
                    selection_model.select(self.thumbnail_model.index(row, 0), QItemSelectionModel.Select)
            elif modifiers & Qt.ControlModifier:
                selection_model.select(model_index, QItemSelectionModel.Toggle)
            elif not selection_model.isSelected(model_index):
                selection_model.clearSelection()
                selection_model.select(model_index, QItemSelectionModel.Select)
        selected_rows = selection_model.selectedIndexes() if selection_model else []
        indices = [self.thumbnail_model.pair_index_for_row(i.row()) for i in selected_rows]
        if index not in indices:
            indices = [index]
        menu = QMenu(self)
        # One click for the common case: leave the selected images out of the export (or include them again).
        everyone_rejected = all(self._is_rejected(self.pairs[i]) for i in indices)
        noun = "Image" if len(indices) == 1 else f"{len(indices)} Images"
        quick_reject = menu.addAction(f"Include {noun} in Export Again" if everyone_rejected else f"Reject {noun} (leave out of export)")
        quick_reject.triggered.connect(lambda checked=False, inds=list(indices), value=not everyone_rejected: self.set_rejected_for_indices(inds, value))
        menu.addSeparator()
        task_menu = menu.addMenu(f"Tasks ({len(indices)} selected)")
        for task in self._all_mark_types():
            action = task_menu.addAction(task)
            action.setCheckable(True)
            action.setChecked(all(task in self._tasks_for_pair(self.pairs[i]) for i in indices))
            action.triggered.connect(lambda checked, t=task, inds=list(indices): self.set_tasks_for_indices(inds, t, checked))
        clear_tasks = task_menu.addAction("Clear All Tasks")
        clear_tasks.triggered.connect(lambda checked=False, inds=list(indices): self.clear_tasks_for_indices(inds))
        task_menu.addSeparator()
        reject_action = task_menu.addAction("Reject")
        reject_action.setCheckable(True)
        reject_action.setChecked(all(self._is_rejected(self.pairs[i]) for i in indices))
        reject_action.triggered.connect(lambda checked, inds=list(indices): self.set_rejected_for_indices(inds, checked))
        manage_action = task_menu.addAction("Manage Custom Marks…")
        manage_action.triggered.connect(self.manage_custom_marks)
        menu.addSeparator()
        rename_action = menu.addAction("Rename")
        delete_action = menu.addAction("Delete")
        action = menu.exec(self.thumbnails.viewport().mapToGlobal(position))
        if action == rename_action and len(indices) == 1:
            self.rename_image(indices[0])
        elif action == delete_action:
            if len(indices) == 1:
                self.delete_image(indices[0])

    def move_images(self, indices):
        indices = [i for i in dict.fromkeys(indices) if 0 <= i < len(self.pairs)]
        if not indices:
            return
        destination = QFileDialog.getExistingDirectory(self, "Move Selected Images To", str(self.pairs[indices[0]].image_path.parent))
        if not destination:
            return
        self._move_images_to(indices, Path(destination))

    def _move_images_to(self, indices, destination: Path):
        """Move image+caption files for `indices` to `destination`, with rollback on failure.

        Shared by the free-form "Move Selected Images…" picker and the
        group-based move actions below, so both get the same tested
        atomic-ish move/rollback behavior.
        """
        if not indices:
            return
        source_dir = self.pairs[indices[0]].image_path.parent
        if destination == source_dir:
            return
        moved_pairs = []
        try:
            for i in indices:
                pair = self.pairs[i]
                target = destination / pair.image_path.name
                target_text = destination / pair.text_path.name
                if target.exists() or (pair.text_path.is_file() and target_text.exists()):
                    continue
                shutil.move(str(pair.image_path), str(target))
                moved_text = False
                try:
                    if pair.text_path.is_file():
                        shutil.move(str(pair.text_path), str(target_text))
                        moved_text = True
                except OSError:
                    shutil.move(str(target), str(pair.image_path))
                    raise
                moved_pairs.append((pair, target, target_text if moved_text else None))
        except OSError as exc:
            for pair, target, target_text in reversed(moved_pairs):
                try:
                    if target_text is not None and target_text.exists():
                        shutil.move(str(target_text), str(pair.text_path))
                    if target.exists():
                        shutil.move(str(target), str(pair.image_path))
                except OSError:
                    pass
            QMessageBox.critical(self, "Move Images failed", f"The move was rolled back.\n\n{exc}")
            with self._auto_reload_paused():
                self._sync_pairs_with_disk()
            return
        moved = len(moved_pairs)
        if moved:
            items = list(moved_pairs)

            def undo_move():
                for pair, target, target_text in reversed(items):
                    if target_text is not None and target_text.exists():
                        target_text.rename(pair.text_path)
                    if target.exists():
                        target.rename(pair.image_path)
                return {"select": items[0][0].image_path}

            def redo_move():
                for pair, target, target_text in items:
                    if pair.text_path.is_file() and target_text is not None:
                        shutil.move(str(pair.text_path), str(target_text))
                    if pair.image_path.exists():
                        shutil.move(str(pair.image_path), str(target))

            self._record_undo(f"move {moved} image(s)", undo_move, redo_move)
        with self._auto_reload_paused():
            self._sync_pairs_with_disk()
            self._update_directory_navigation_ui()
        self.status_label.setText(f"Moved {moved} image(s).")

    # --- Groups: subfolders of the current dataset directory used for -----
    # sorting images into categories (e.g. "keep", "reject", "character-a")
    # without leaving the dataset. Deliberately simple: a group is just a
    # subdirectory; moving into/out of one is just a file move, and
    # "browsing" a group means opening it as the working directory. This
    # reuses all existing loading/editing/Browse infrastructure instead of
    # inventing a parallel multi-directory view.
    _GROUP_RESERVED_NAMES = {".dataset_studio", "__pycache__"}

    def _dataset_groups(self):
        """List (name, path, image_count) for subfolders of the current directory."""
        directory = self._current_directory()
        if directory is None:
            return []
        groups = []
        try:
            with os.scandir(directory) as scan:
                subdirs = sorted(
                    (entry.name for entry in scan
                     if not entry.name.startswith(".") and entry.name not in self._GROUP_RESERVED_NAMES
                     and entry.is_dir()),
                )
        except OSError:
            return []
        for name in subdirs:
            entry = directory / name
            try:
                with os.scandir(entry) as inner:
                    count = sum(
                        1 for f in inner
                        if os.path.splitext(f.name)[1].lower() in IMAGE_EXTENSIONS and f.is_file()
                    )
            except OSError:
                count = 0
            groups.append((name, entry, count))
        return groups

    def create_group(self):
        directory = self._current_directory()
        if directory is None:
            QMessageBox.information(self, "Create Group", "Load a dataset first.")
            return
        name, ok = QInputDialog.getText(self, "Create Group", "New group (subfolder) name:")
        name = name.strip()
        if not ok or not name:
            return
        if any(sep in name for sep in ("/", "\\")) or name in (".", ".."):
            QMessageBox.warning(self, "Create Group", "Group name cannot contain path separators.")
            return
        target = directory / name
        try:
            target.mkdir(exist_ok=False)
        except FileExistsError:
            QMessageBox.information(self, "Create Group", f'"{name}" already exists.')
            return
        except OSError as exc:
            QMessageBox.critical(self, "Create Group", f"Could not create group:\n{exc}")
            return
        def undo_group():
            try:
                target.rmdir()               # only an empty folder: images moved in since stay safe
            except OSError as exc:
                raise OSError(f'group "{name}" is not empty ({exc.strerror or exc})') from exc

        def redo_group():
            target.mkdir(exist_ok=True)

        self._record_undo(f'create group "{name}"', undo_group, redo_group)
        self.status_label.setText(f'Created group "{name}".')

    def move_selected_to_group(self, indices):
        indices = [i for i in dict.fromkeys(indices) if 0 <= i < len(self.pairs)]
        directory = self._current_directory()
        if not indices or directory is None:
            return None
        dialog = GroupPickerDialog(self, directory)
        if dialog.exec() != QDialog.Accepted or dialog.chosen_path is None:
            return None
        self._move_images_to(indices, dialog.chosen_path)
        return dialog.chosen_path

    def open_group(self, path: Path):
        self._navigate_to_directory(Path(path))

    def _ensure_groups_menu(self):
        """The Open Group submenu, recreated if its C++ object was deleted underneath us.

        A real KDE session logged ``RuntimeError: Internal C++ object (QMenu) already deleted`` four
        times from here (the global-menu exporter tears menus down). Same remedy as the Previous
        Directories menu: rebuild the entry in place instead of failing.
        """
        menu = getattr(self, "groups_menu", None)
        if menu is not None and shiboken_is_valid(menu):
            return menu
        tools = next((m for m in getattr(self, "_global_menus", []) if shiboken_is_valid(m) and m.title() == "Tools"), None)
        if tools is None:
            return None
        for stale in list(tools.actions()):
            if shiboken_is_valid(stale) and stale.menu() is not None and not shiboken_is_valid(stale.menu()):
                tools.removeAction(stale)
        self.groups_menu = tools.addMenu("Open Group")
        self._global_menus.append(self.groups_menu)
        self.groups_menu.aboutToShow.connect(self._rebuild_groups_menu)
        return self.groups_menu

    def _rebuild_groups_menu(self):
        if self._ensure_groups_menu() is None:
            return
        self.groups_menu.clear()
        directory = self._current_directory()
        if directory is not None and directory.parent != directory:
            parent_action = self.groups_menu.addAction(f"↑ Parent ({directory.parent.name or directory.parent})")
            parent_action.triggered.connect(self.open_parent_directory)
            self.groups_menu.addSeparator()
        groups = self._dataset_groups()
        if not groups:
            empty_action = self.groups_menu.addAction("(no groups yet)")
            empty_action.setEnabled(False)
            return
        for name, path, count in groups:
            action = self.groups_menu.addAction(f"{name}  ({count})")
            action.triggered.connect(lambda checked=False, p=path: self.open_group(p))
