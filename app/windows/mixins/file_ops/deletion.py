from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QLabel, QMessageBox, QVBoxLayout

from ....core import IMAGE_EXTENSIONS, MODEL_ROOT
from ....trash_utils import restore_files, restore_from_trash, trash_files, trash_path
from ....workers import AIWorker


class DeletionMixin:
    @staticmethod
    def _move_path_to_trash(path: Path):
        """Move a path to FreeDesktop Trash and return an exact restore record."""
        try:
            return trash_path(Path(path))
        except OSError as exc:
            raise OSError(f"Could not move the item to Trash: {exc}") from exc

    @staticmethod
    def _unique_sibling_path(path: Path) -> Path:
        """A free path next to `path`, used when something now occupies the
        exact name an undo/restore operation wants to write to - never
        silently overwrite in that situation."""
        stem, suffix = path.stem, path.suffix
        counter = 1
        while True:
            candidate = path.parent / f"{stem}_restored_{counter}{suffix}"
            if not candidate.exists():
                return candidate
            counter += 1

    @staticmethod
    def _directory_contents_summary(directory: Path):
        """Return recursive counts for a deletion warning. Symlinks are never followed."""
        files = 0
        directories = 0
        images = 0
        for current, dirnames, filenames in os.walk(directory, topdown=True, followlinks=False):
            current_path = Path(current)
            # os.walk can report symlinked directories in dirnames; do not descend into them.
            real_dirs = []
            for name in dirnames:
                candidate = current_path / name
                if candidate.is_symlink():
                    continue
                real_dirs.append(name)
                directories += 1
            dirnames[:] = real_dirs
            for name in filenames:
                candidate = current_path / name
                if candidate.is_symlink():
                    continue
                files += 1
                if candidate.suffix.lower() in IMAGE_EXTENSIONS:
                    images += 1
        return files, directories, images

    def delete_directory(self, directory: Path):
        directory = Path(directory).expanduser().resolve()
        if not directory.is_dir():
            return
        try:
            files, subdirs, images = self._directory_contents_summary(directory)
        except OSError as exc:
            QMessageBox.critical(self, "Delete Folder", f"Could not inspect the folder.\n\n{exc}")
            return
        if files or subdirs:
            detail = f"{files} file(s) in {subdirs} subfolder(s)"
            if images:
                detail += f", including {images} image(s)"
            text = (
                f"'{directory.name}' contains content ({detail}).\n\n"
                "The entire folder and everything inside it will be moved to the desktop Trash.\n\n"
                "Continue?"
            )
        else:
            text = f"Move empty folder '{directory.name}' to the desktop Trash?"
        reply = QMessageBox.question(self, "Move Folder to Trash", text, QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if reply != QMessageBox.Yes:
            return
        try:
            trash_entry = self._move_path_to_trash(directory)
        except OSError as exc:
            QMessageBox.critical(self, "Move Folder to Trash Failed", f"The folder was not moved.\n\n{exc}")
            return

        state = {"entry": trash_entry}

        def undo_delete():
            restore_from_trash(state["entry"])

        def redo_delete():
            state["entry"] = self._move_path_to_trash(directory)

        self._record_undo(f"delete folder {directory.name}", undo_delete, redo_delete)

        current = self._current_directory()
        try:
            current_is_deleted = current is not None and Path(current).resolve() == directory
        except (OSError, RuntimeError):
            current_is_deleted = False

        # The delete action is normally invoked from DirectoryCard.contextMenuEvent
        # while QMenu.exec() is still dispatching the menu event. Rebuilding the
        # card layout synchronously here can destroy the card that owns the active
        # context-menu event. Defer all widget/layout mutation until the event
        # returns to Qt's event loop. This also ensures a successful Trash move is
        # never followed by re-entrant UI teardown.
        def refresh_after_delete():
            try:
                if current_is_deleted:
                    self._open_directory_as_root(directory.parent)
                else:
                    self._update_directory_navigation_ui()      # only the folder cards changed
            except Exception as exc:
                # The filesystem operation has already succeeded. Never turn a
                # successful trash move into an application crash because a UI
                # refresh cannot complete.
                try:
                    self.status_label.setText(
                        f"Moved folder '{directory.name}' to Trash, but the view could not refresh: {exc}"
                    )
                except Exception:
                    pass

        self.status_label.setText(f"Moved folder '{directory.name}' to Trash.")
        QTimer.singleShot(0, refresh_after_delete)

    def delete_current_image(self):
        if self.current_pair is None:
            return
        try:
            index = self.pairs.index(self.current_pair)
        except ValueError:
            return
        self.delete_image(index)

    def delete_model_dialog(self):
        model_dirs = []
        if MODEL_ROOT.is_dir():
            for path in sorted(MODEL_ROOT.iterdir()):
                if path.is_dir() and path.name != "sd15-clip-tokenizer":
                    model_dirs.append(path)
    
        if not model_dirs:
            QMessageBox.information(self, "Delete Model", "No locally stored AI models found.")
            return
    
        dialog = QDialog(self)
        dialog.setWindowTitle("Delete Model")
        dialog.resize(520, 150)
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel("Select a locally stored AI model to delete:"))
        combo = QComboBox()
        for path in model_dirs:
            combo.addItem(path.name, str(path))
        layout.addWidget(combo)
    
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Delete")
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
    
        if dialog.exec() != QDialog.Accepted:
            return
    
        model_dir = Path(combo.currentData())
        reply = QMessageBox.question(
            self,
            "Delete Model",
            f"Delete the local model folder?\n\n{model_dir.name}",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return
    
        if model_dir.name == "florence-community--Florence-2-base":
            AIWorker._florence_model = None
            AIWorker._florence_processor = None
            AIWorker._florence_device = None
        else:
            for model_id in list(AIWorker._wd14_cache):
                if model_id.replace("/", "--") == model_dir.name:
                    del AIWorker._wd14_cache[model_id]
    
        try:
            import shutil
            shutil.rmtree(model_dir)
        except OSError as exc:
            QMessageBox.critical(self, "Delete Model failed", str(exc))
            return
    
        self.status_label.setText(f"Deleted model: {model_dir.name}")

    def delete_image(self, index: int):
        pair = self.pairs[index]
        reply = QMessageBox.question(
            self, "Delete Image",
            f"Move '{pair.image_path.name}' to the desktop Trash?\n\n"
            "A matching caption will be included in the same trash item.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return
        directory = pair.image_path.parent
        # The caption is part of the trash item only if it existed *before* the move.
        files = [pair.image_path] + ([pair.text_path] if pair.text_path.is_file() else [])
        try:
            state = {"trashed": trash_files(files, directory), "paths": files}
        except OSError as exc:
            QMessageBox.critical(self, "Delete failed", f"The image was not deleted.\n\n{exc}")
            return
        image_path = pair.image_path

        def undo_delete():
            conflicts = dict(restore_files(state["trashed"]))
            if conflicts:
                QMessageBox.warning(
                    self, "Undo Delete",
                    "The original location now has different file(s) with the same name, so the "
                    "restored file(s) were kept without overwriting them:\n\n"
                    + "\n".join(f"{old.name} (restored as {new.name})" for old, new in conflicts.items()),
                )
            state["paths"] = [conflicts.get(path, path) for path in state["paths"]]
            return {"select": state["paths"][0]}

        def redo_delete():
            state["trashed"] = trash_files(state["paths"], directory)

        self._record_undo(f"delete {image_path.name}", undo_delete, redo_delete)
        with self._auto_reload_paused():
            self._sync_pairs_with_disk()
        self.status_label.setText(f"Moved '{image_path.name}' to Trash.")
