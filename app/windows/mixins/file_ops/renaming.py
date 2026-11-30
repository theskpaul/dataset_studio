from __future__ import annotations

import csv
import os
import shutil
import uuid
from pathlib import Path

from PySide6.QtWidgets import QDialog, QInputDialog, QMessageBox

from ....core import IMAGE_EXTENSIONS
from ....dialogs import BatchRenameDialog
from ....file_moves import filename_problem, rename_many
from ....persistence import atomic_write_bytes


class RenamingMixin:
    def batch_rename(self):
        if not self.pairs:
            return
        dialog = BatchRenameDialog(self)
        if dialog.exec() != QDialog.Accepted:
            return

        find_text = dialog.find_edit.text()
        replace_text = dialog.replace_edit.text()
        prefix = dialog.prefix_edit.text()
        suffix = dialog.suffix_edit.text()
        use_numbering = dialog.number_check.isChecked()
        number = dialog.start_spin.value()
        padding = dialog.padding_spin.value()

        operations = []
        for pair in self.pairs:
            stem = pair.image_path.stem
            if find_text:
                stem = stem.replace(find_text, replace_text)
            stem = f"{prefix}{stem}{suffix}"
            if use_numbering:
                stem = f"{stem}_{number:0{padding}d}"
                number += 1
            problem = filename_problem(stem + pair.image_path.suffix) or filename_problem(stem + ".txt")
            if problem:
                QMessageBox.warning(self, "Batch Rename", f"Nothing was renamed: the pattern gives \"{stem}\" for {pair.image_path.name}, and {problem}.")
                return
            new_image = pair.image_path.with_name(stem + pair.image_path.suffix)
            if new_image == pair.image_path:
                continue            # already has this name: nothing to do for this image
            operations.append((pair, new_image, new_image.with_suffix(".txt")))

        if not operations:
            QMessageBox.information(self, "Batch Rename", "Every image already has the requested name; nothing was changed.")
            return

        old_images = {pair.image_path.resolve() for pair, _, _ in operations}
        old_texts = {pair.text_path.resolve() for pair, _, _ in operations}
        for pair, new_image, new_text in operations:
            if new_image.resolve() not in old_images and new_image.exists():
                QMessageBox.warning(self, "Batch Rename", f"Target already exists:\n{new_image.name}")
                return
            if new_text.exists() and new_text.resolve() not in old_texts:
                QMessageBox.warning(self, "Batch Rename", f"Target caption already exists:\n{new_text.name}")
                return
        if len({path.resolve() for _, path, _ in operations}) != len(operations):
            QMessageBox.warning(self, "Batch Rename", "The rename pattern produces duplicate filenames.")
            return

        directory = self.pairs[0].image_path.parent
        skipped = len(self.pairs) - len(operations)
        reply = QMessageBox.question(
            self, "Batch Rename",
            f"Rename {len(operations)} images and matching captions"
            + (f" ({skipped} already match and are left alone)?" if skipped else "?")
            + "\n\nFiles are only renamed; no copies are made.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return

        csv_file = Path(self.csv_path).expanduser() if self.csv_path else None
        active_csv = (
            csv_file is not None
            and csv_file.is_file()
            and csv_file.parent.resolve() == directory.resolve()
            and self._effective_caption_mode() == "csv"
        )
        csv_mapping = {}
        csv_fields = ("filename", "caption")
        csv_backup = None
        csv_temp = None
        staging_dir = directory / f".dataset_studio_rename_{uuid.uuid4().hex}"
        staged = []
        committed = []
        history = self._image_history_for(directory)

        try:
            if active_csv:
                csv_mapping, fields = self._load_csv_mapping()
                if fields is not None:
                    csv_fields = fields
                csv_backup = history.preserve_copy(csv_file)     # stored once per distinct content

            staging_dir.mkdir()

            # Stage every source in the same filesystem before committing any
            # final names. This makes rename cycles (A→B, B→A) safe. Nothing is
            # copied: a rename only touches directory entries.
            for index, (pair, _, _) in enumerate(operations):
                stage_image = staging_dir / f"{index:08d}{pair.image_path.suffix}"
                pair.image_path.rename(stage_image)
                stage_text = None
                if pair.text_path.is_file():
                    stage_text = staging_dir / f"{index:08d}.txt"
                    pair.text_path.rename(stage_text)
                staged.append((pair, stage_image, stage_text))

            for (pair, new_image, new_text), (_, stage_image, stage_text) in zip(operations, staged):
                stage_image.rename(new_image)
                committed.append((pair.image_path, new_image))
                if stage_text is not None:
                    stage_text.rename(new_text)
                    committed.append((pair.text_path, new_text))

            if active_csv:
                old_to_new = {pair.image_path.name: new_image.name for pair, new_image, _ in operations}
                renamed_mapping = dict(csv_mapping)
                for old_name, new_name in old_to_new.items():
                    if old_name in csv_mapping:
                        renamed_mapping.pop(old_name, None)
                        renamed_mapping[new_name] = csv_mapping[old_name]
                csv_temp = csv_file.with_name(f".{csv_file.name}.{uuid.uuid4().hex}.tmp")
                with csv_temp.open("w", encoding="utf-8", newline="") as handle:
                    writer = csv.DictWriter(handle, fieldnames=list(csv_fields))
                    writer.writeheader()
                    for name, caption in sorted(renamed_mapping.items()):
                        writer.writerow({csv_fields[0]: name, csv_fields[1]: caption})
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(csv_temp, csv_file)
                csv_temp = None
                self._invalidate_caption_source()

        except (OSError, UnicodeDecodeError, ValueError) as exc:
            # Move committed destinations back to their original names first,
            # then restore any sources that were still in the staging area.
            # This preserves the transaction even when a rename cycle was only
            # partially committed.
            for original, destination in reversed(committed):
                try:
                    if destination.exists():
                        destination.rename(original)
                except OSError:
                    pass
            for pair, stage_image, stage_text in staged:
                try:
                    if stage_image.exists() and not pair.image_path.exists():
                        stage_image.rename(pair.image_path)
                except OSError:
                    pass
                if stage_text is not None:
                    try:
                        if stage_text.exists() and not pair.text_path.exists():
                            stage_text.rename(pair.text_path)
                    except OSError:
                        pass
            if active_csv and csv_backup is not None:
                try:
                    shutil.copy2(csv_backup, csv_file)
                except OSError:
                    pass
            if csv_temp is not None:
                try:
                    csv_temp.unlink(missing_ok=True)
                except OSError:
                    pass
            try:
                if staging_dir.exists():
                    shutil.rmtree(staging_dir)
            except OSError:
                pass
            QMessageBox.critical(self, "Batch Rename Failed", f"The rename was rolled back.\n\n{exc}")
            self.load_directory(directory)
            return

        try:
            if staging_dir.exists():
                shutil.rmtree(staging_dir)
        except OSError:
            pass

        # Follow existing update marks across the rename so the mark remains
        # attached to the logical image rather than the old filename.
        for pair, new_image, _ in operations:
            entry = self._fix_marks.pop(pair.image_path.name, None)
            if entry is not None:
                self._fix_marks[new_image.name] = entry
        self._save_fix_marks()
        # Content (and therefore every SHA-keyed rating) is unchanged by a rename, so the
        # rename is a history row only. Cached hashes follow the file to its new name.
        events = []
        for pair, new_image, _ in operations:
            sha = self._move_digest_cache(pair.image_path, new_image)
            events.append(("rename", pair.image_path.name, new_image.name, sha, sha, None))
        history.record(events)
        with self._auto_reload_paused():
            self._apply_inplace_changes(directory, rename_map={pair.image_path: new_image for pair, new_image, _ in operations})
        self.status_label.setText(f"Renamed {len(operations)} images (renamed only, no copies made).")
        csv_after = history.preserve_copy(csv_file) if active_csv else None   # stored once per content
        moves = list(committed)
        csv_before = csv_backup if active_csv else None

        def undo_batch_rename():
            hints = self._apply_rename_moves([(new, old) for old, new in moves], csv_restore=csv_before)
            return hints

        def redo_batch_rename():
            return self._apply_rename_moves(moves, csv_restore=csv_after)

        self._record_undo(f"batch rename ({len(operations)} images)", undo_batch_rename, redo_batch_rename)

    def _apply_rename_moves(self, moves, csv_restore=None):
        """Rename files by ``(source, destination)`` (cycle-safe, all-or-nothing); marks, hash cache
        and history follow. Used by single/batch rename undo and redo. Returns undo-runner hints."""
        rename_many(moves)
        image_moves = {src: dst for src, dst in moves if src.suffix.lower() != ".txt"}
        events, marks_changed = [], False
        entries = {src.name: self._fix_marks.pop(src.name, None) for src in image_moves}
        for src, dst in image_moves.items():
            if entries[src.name] is not None:
                self._fix_marks[dst.name] = entries[src.name]
                marks_changed = True
            sha = self._move_digest_cache(src, dst)
            events.append(("rename", src.name, dst.name, sha, sha, None))
        if marks_changed:
            self._save_fix_marks()
        if events:
            self._image_history_for(next(iter(image_moves)).parent).record(events)
        if csv_restore is not None and Path(csv_restore).exists() and self.csv_path:
            atomic_write_bytes(Path(self.csv_path).expanduser(), Path(csv_restore).read_bytes())
            self._invalidate_caption_source()
        return {"renamed": image_moves}

    def rename_current_image(self):
        if self.current_pair is None:
            return
        self.rename_image(self.pairs.index(self.current_pair))

    def rename_image(self, index: int):
        pair = self.pairs[index]
    
        new_name, accepted = QInputDialog.getText(
            self,
            "Rename Image",
            "New image name:",
            text=pair.image_path.name,
        )
        if not accepted:
            return
    
        new_name = new_name.strip()
        if not new_name:
            return
    
        problem = filename_problem(new_name)
        if problem:
            QMessageBox.warning(self, "Invalid image name", f"The name cannot be used: {problem}.")
            return

        new_path = pair.image_path.parent / new_name
    
        if new_path.suffix.lower() not in IMAGE_EXTENSIONS:
            QMessageBox.warning(
                self,
                "Invalid image name",
                "The new name must keep a supported image extension.",
            )
            return
    
        if new_path.exists() and new_path != pair.image_path:
            QMessageBox.warning(
                self,
                "Rename failed",
                f"An image named '{new_path.name}' already exists.",
            )
            return
    
        old_text_path = pair.text_path
        new_text_path = new_path.with_suffix(".txt")
        had_caption = old_text_path.is_file()

        image_renamed = False
        try:
            pair.image_path.rename(new_path)
            image_renamed = True
            if had_caption and old_text_path != new_text_path:
                if new_text_path.exists():
                    raise FileExistsError(f"The caption file '{new_text_path.name}' already exists.")
                old_text_path.rename(new_text_path)
        except OSError as exc:
            if image_renamed and new_path.exists() and not pair.image_path.exists():
                try:
                    new_path.rename(pair.image_path)
                except OSError:
                    pass
            QMessageBox.critical(self, "Rename failed", f"The rename was rolled back.\n\n{exc}")
            return
    
        if old_name := pair.image_path.name:
            entry = self._fix_marks.pop(old_name, None)
            if entry is not None:
                self._fix_marks[new_path.name] = entry
                self._save_fix_marks()
        old_image_path = pair.image_path
        # `had_caption` was checked before the caption was renamed away: its old location is empty
        # now whether or not a caption existed, so re-checking would orphan the caption on undo.
        caption_moves = [(old_text_path, new_text_path)] if had_caption and old_text_path != new_text_path else []
        forward = caption_moves + [(old_image_path, new_path)]
        backward = [(dst, src) for src, dst in forward]

        def undo_rename():
            return self._apply_rename_moves(backward)

        def redo_rename():
            return self._apply_rename_moves(forward)

        self._record_undo(f"rename {new_path.name}", undo_rename, redo_rename)
        sha = self._move_digest_cache(old_image_path, new_path)
        self._image_history_for(new_path.parent).record([("rename", old_image_path.name, new_path.name, sha, sha, None)])
        with self._auto_reload_paused():
            self._apply_inplace_changes(new_path.parent, rename_map={old_image_path: new_path})
