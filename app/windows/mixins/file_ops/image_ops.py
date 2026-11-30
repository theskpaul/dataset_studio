from __future__ import annotations

import os
import uuid
from contextlib import contextmanager
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QProgressDialog

from ....core import JPEG_EXTENSIONS, Pair, natural_sort_key
from ....dialogs import CropDialog, ScaleImagesDialog
from ....image_history import ImageHistory
from ....memory import trim_free_memory_soon


class ImageOpsMixin:
    def open_crop_dialog(self):
        if not self.current_pair or not self.pairs:
            QMessageBox.information(self, "Crop", "Select an image first.")
            return
        indices = []
        if hasattr(self, "thumbnails") and hasattr(self.thumbnails, "selected_pair_indices"):
            indices = [
                index for index in self.thumbnails.selected_pair_indices()
                if 0 <= index < len(self.pairs)
            ]
        if not indices:
            selection_model = self.thumbnails.selectionModel() if hasattr(self, "thumbnails") else None
            selected_rows = selection_model.selectedIndexes() if selection_model else []
            for model_index in selected_rows:
                pair_index = self.thumbnail_model.pair_index_for_row(model_index.row())
                if 0 <= pair_index < len(self.pairs) and pair_index not in indices:
                    indices.append(pair_index)
        if not indices:
            indices = [self.pairs.index(self.current_pair)]
        dialog = CropDialog(self, self.pairs, indices)
        dialog.exec()
        trim_free_memory_soon("crop closed")

    def _crops_written(self, outputs, destination):
        """Called by the crop dialog after it wrote files: history, undo, and an in-place refresh.

        ``outputs`` is ``[(source_pair, new_image_path, crop_rect)]``. The open dataset gains the
        new images without a reload, so the selection stays where it was.
        """
        if not outputs:
            return
        destination = Path(destination)
        events = [("crop", pair.image_path.name, out.name, self._cached_sha256(pair.image_path),
                   self._cached_sha256(out), f"{r.left()},{r.top()} {r.width()}x{r.height()}") for pair, out, r in outputs]
        with self._auto_reload_paused():
            self._image_history_for(destination).record(events)
            label = f"crop {outputs[0][1].name}" if len(outputs) == 1 else f"crop {len(outputs)} images"
            self._record_created_files(label, [out for _p, out, _r in outputs])
            try:
                in_dataset = self._current_directory() is not None and destination.resolve() == Path(self._current_directory()).resolve()
            except OSError:
                in_dataset = False
            if in_dataset:
                self._sync_pairs_with_disk()

    def mirror_current_image(self):
        if self.current_pair is None:
            return
    
        source_pair = self.current_pair
        source = source_pair.image_path
        image = QImage(str(source))
        if image.isNull():
            QMessageBox.warning(self, "Mirror failed", f"Could not load '{source.name}'.")
            return
    
        mirrored = image.flipped(Qt.Orientation.Horizontal) if hasattr(image, "flipped") else image.mirrored(True, False)
        destination = self._unique_image_path(source, "_mirrored")
    
        if not mirrored.save(str(destination)):
            QMessageBox.critical(
                self,
                "Mirror failed",
                f"Could not save '{destination.name}'.",
            )
            return
    
        with self._auto_reload_paused():
            self._inherit_content_rating_from_pair(source_pair, destination)
            self._image_history_for(source.parent).record([
                ("mirror", source.name, destination.name, self._cached_sha256(source), self._cached_sha256(destination), None)])
            self._record_created_files(f"mirror {source.name}", [destination])
            self._sync_pairs_with_disk(select=destination)
        self.status_label.setText(f"Created {destination.name}")

    # ---- scaling -------------------------------------------------------------------------
    def _scale_parent(self):
        """Parent for scale dialogs: the open modal dialog (e.g. Browse) if any, else the window.

        A message box or progress dialog parented to the main window while Browse is modal can
        end up blocked behind it, so those must hang off the dialog that is actually in front.
        """
        modal = QApplication.activeModalWidget()
        return modal if modal is not None else self

    @staticmethod
    def _plan_is_upscale(plan):
        _i, width, height, tw, th = plan
        return tw > width or th > height

    def _filter_resize_to_temp(self, source, width, height, tw, th):
        """Resize ``source`` with the configured Pillow filter into a temp file beside it."""
        from PIL import Image
        temp = source.with_name(f".{source.name}.{uuid.uuid4().hex}.tmp")
        try:
            with Image.open(source) as pil_image:
                output_mode = pil_image.mode
                if source.suffix.lower() in JPEG_EXTENSIONS and output_mode not in {"RGB", "L"}:
                    output_mode = "RGB"
                name = self.scale_up_method if tw > width or th > height else self.scale_down_method
                method = getattr(Image.Resampling, name, Image.Resampling.LANCZOS)
                scaled = pil_image.convert(output_mode).resize((tw, th), method)
                scaled.save(temp, format=pil_image.format or "PNG")
        except BaseException:
            temp.unlink(missing_ok=True)
            raise
        return temp

    def _image_history_for(self, directory):
        """The (lazily opened) image-history database of a dataset directory."""
        cache = self.__dict__.setdefault("_image_histories", {})
        key = Path(directory).resolve()
        history = cache.get(key)
        if history is None:
            history = cache[key] = ImageHistory(key)
        return history

    @contextmanager
    def _auto_reload_paused(self):
        """Keep the directory watcher from reloading while the app is changing files itself."""
        self._auto_reload_suspended = getattr(self, "_auto_reload_suspended", 0) + 1
        try:
            yield
        finally:
            self._auto_reload_suspended -= 1

    def _commit_scaled_file(self, pair, temp):
        """Preserve the original (once per distinct content), then move ``temp`` into its place.

        The original is *renamed* into ``.originals/`` - no data is copied - and only when that
        exact content is not already stored there; re-scaling an image whose original is
        already preserved just overwrites it. The caption is never touched. If the final move
        fails the original is put back. Returns the SHA-256 of the replaced content.
        """
        source = pair.image_path
        history = self._image_history_for(source.parent)
        old_sha = self._cached_sha256(source)
        _sha, stored, moved = history.preserve_by_move(source, old_sha)
        try:
            os.replace(temp, source)
        except OSError:
            if moved and stored.exists() and not source.exists():
                stored.rename(source)
            raise
        finally:
            temp.unlink(missing_ok=True)
        return old_sha

    def _commit_scale_and_record(self, pair, temp, plan, batch):
        """Commit one scaled file; the result inherits the content rating of the image it replaced."""
        _i, width, height, tw, th = plan
        rating, confidence = self._content_rating_for_pair(pair)      # must be read before the swap
        old_sha = self._commit_scaled_file(pair, temp)
        new_sha = self._cached_sha256(pair.image_path)
        if rating != "unknown":
            self._content_ratings[new_sha] = {"rating": rating, "confidence": round(float(confidence), 6)}
            batch["ratings_dirty"] = True
        name = pair.image_path.name
        batch["events"].append(("scale", name, name, old_sha, new_sha, f"{width}x{height}->{tw}x{th}"))
        batch["changes"].append((pair.image_path, old_sha, new_sha))

    def _run_model_plans(self, model_path, model_plans, progress, offset, total, completed, failed, batch=None):
        """Upscale ``model_plans`` in a child process. Returns a fatal error message or ''."""
        from ....upscale_process import start_upscale_process
        jobs, temps = [], []
        for i, _w, _h, tw, th in model_plans:
            source = self.pairs[i].image_path
            temp = source.with_name(f".{source.name}.{uuid.uuid4().hex}.tmp")
            temps.append(temp)
            jobs.append((str(source), str(temp), tw, th))
        process, connection = start_upscale_process(model_path, jobs)
        fatal, finished, count = "", False, 0
        progress.setLabelText("Loading upscaler model…")
        try:
            while not finished and not progress.wasCanceled():
                if connection.poll(0.05):
                    try:
                        kind, number, info = connection.recv()
                    except (EOFError, OSError):
                        fatal = "The upscaler process ended unexpectedly."
                        break
                    if kind == "error":
                        fatal = info or "The upscaler failed."
                        break
                    if kind == "finished":
                        finished = True
                    elif kind == "done":
                        pair = self.pairs[model_plans[number][0]]
                        if info:
                            failed.append(f"{pair.image_path.name}: {info}")
                        else:
                            try:
                                self._commit_scale_and_record(pair, temps[number], model_plans[number], batch)
                                completed.append(pair.image_path)
                            except OSError as exc:
                                failed.append(f"{pair.image_path.name}: {exc}")
                        count += 1
                        progress.setLabelText(f"Upscaling {count}/{len(model_plans)}: {pair.image_path.name}")
                        progress.setValue(offset + count)
                elif not process.is_alive() and not connection.poll(0):
                    fatal = "The upscaler process ended unexpectedly (out of memory or an unsupported model)."
                    break
                QApplication.processEvents()
        finally:
            if process.is_alive():
                process.terminate()
            process.join(2)
            try:
                connection.close()
            except OSError:
                pass
            for temp in temps:
                temp.unlink(missing_ok=True)
        return fatal

    def _run_scale_plans(self, plans, model_path=""):
        """Scale ``plans`` ((pair index, w, h, target w, target h)); returns (completed, failed, fatal)."""
        parent = self._scale_parent()
        progress = QProgressDialog("Scaling images…", "Cancel", 0, len(plans), parent)
        progress.setWindowTitle("Scale Images")
        progress.setWindowModality(Qt.WindowModal)
        progress.setMinimumDuration(0)
        task = self.notifications.start_task("Scaling images", cancel=progress.cancel, total=len(plans))
        completed, failed, fatal = [], [], ""
        batch = {"events": [], "changes": [], "ratings_dirty": False}
        model_plans = [p for p in plans if model_path and self._plan_is_upscale(p)]
        filter_plans = [p for p in plans if p not in model_plans]
        done = 0
        try:
            import PIL  # noqa: F401,F811
            for i, width, height, tw, th in filter_plans:
                if progress.wasCanceled():
                    break
                pair = self.pairs[i]
                try:
                    temp = self._filter_resize_to_temp(pair.image_path, width, height, tw, th)
                    self._commit_scale_and_record(pair, temp, (i, width, height, tw, th), batch)
                    completed.append(pair.image_path)
                except (OSError, ValueError) as exc:
                    failed.append(f"{pair.image_path.name}: {exc}")
                done += 1
                progress.setLabelText(f"Scaling {done}/{len(plans)}: {pair.image_path.name}")
                progress.setValue(done)
                self.notifications.update_task(task, done, None, pair.image_path.name)
                QApplication.processEvents()
            if model_plans and not progress.wasCanceled():
                fatal = self._run_model_plans(model_path, model_plans, progress, done, len(plans), completed, failed, batch)
        except ImportError:
            fatal = "Scaling requires Pillow (PIL)."
        finally:
            progress.close()
            self.notifications.finish_task(task, "", "cancelled" if progress.wasCanceled() else "done")
            # One transaction for the whole batch's history and one rating-file write.
            if batch["events"]:
                self._image_history_for(self.pairs[plans[0][0]].image_path.parent).record(batch["events"])
            if batch["ratings_dirty"]:
                self._save_content_ratings()
            if batch["changes"]:
                self._record_scale_undo(batch["changes"])
        return completed, failed, fatal

    def show_image_history(self):
        """Tools > Image History…: what was done to the current image, with restore."""
        if self.current_pair is None:
            return
        from ....dialogs import ImageHistoryDialog
        dialog = ImageHistoryDialog(self, self.current_pair.image_path)
        dialog.exec()

    def show_dataset_history(self):
        """Image > Dataset History…: every recorded rename / scale / mirror / crop in this dataset."""
        directory = self._current_directory()
        if directory is None:
            return
        from ....dialogs import DatasetHistoryDialog
        DatasetHistoryDialog(self, directory).exec()

    def _notify_legacy_originals(self, directory):
        """Once per dataset and session: say so when ``.originals/`` holds piles from older versions.

        Looks at file names only (no hashing). Nothing is deleted; the cleanup stays an explicit menu item.
        """
        seen = self.__dict__.setdefault("_legacy_originals_seen", set())
        if str(directory) in seen:
            return
        seen.add(str(directory))
        folder = Path(directory) / ".originals"
        try:
            count = sum(1 for entry in os.scandir(folder) if "_backup_" in entry.name)
        except OSError:
            return
        if count:
            self.notifications.post(
                f"{count} old backup copy file(s) from earlier versions are in .originals/. "
                "Tools > Clean Up Duplicate Originals… can remove the exact duplicates.", "warning")

    def _restore_image_version(self, path, sha):
        """Put an older stored version of ``path`` back (undoable); the replaced one is kept."""
        path = Path(path)
        history = self._image_history_for(path.parent)
        before = self._cached_sha256(path)
        with self._auto_reload_paused():
            if not history.restore_version(path, sha):
                return
            self._record_undo(
                f"restore an older version of {path.name}",
                lambda: self._swap_version(history, path, before),
                lambda: self._swap_version(history, path, sha),
            )
            self._sync_pairs_with_disk(pixel_paths=[path], select=path)
        self.status_label.setText(f"Restored an older version of {path.name}.")

    @staticmethod
    def _swap_version(history, path, sha):
        history.restore_version(path, sha)
        return {"pixel_paths": [path], "select": path}

    def _record_scale_undo(self, changes):
        """Undo/redo of a scale batch: swap each file between its old and new content.

        Both contents live in ``.originals/`` (keyed by SHA-256) once one has been swapped out, so
        either direction is a restore of stored content and nothing is lost.
        """
        directory = changes[0][0].parent
        history = self._image_history_for(directory)

        def switch(index):
            paths = []
            for path, *shas in changes:
                history.restore_version(path, shas[index])
                paths.append(path)
            return {"pixel_paths": paths, "select": paths[0]}

        label = f"scale {changes[0][0].name}" if len(changes) == 1 else f"scale {len(changes)} images"
        self._record_undo(label, lambda: switch(0), lambda: switch(1))

    def _scale_confirm_text(self, count, directory, model_path):
        up = f"AI model ({os.path.basename(model_path)})" if model_path else self._scale_method_label(self.scale_up_method)
        return (
            f"Scale {count} image(s) to the requested target size?\n\n"
            f"Smaller images use {up}; larger images use {self._scale_method_label(self.scale_down_method)}.\n"
            f"Each original is kept once in:\n{directory / '.originals'}"
        )

    def cleanup_duplicate_originals(self, *_checked):
        """One-time tidy-up of ``.originals/`` piles made by older versions (dry run first)."""
        if not self.pairs:
            return
        directory = self.pairs[0].image_path.parent
        history = self._image_history_for(directory)
        with self._auto_reload_paused():
            groups, removable, saved = history.deduplicate_originals(apply=False)
        if not removable:
            QMessageBox.information(self, "Clean Up Duplicate Originals",
                                    f"No duplicate files in {directory / '.originals'}.")
            return
        megabytes = saved / (1024 * 1024)
        if QMessageBox.question(
            self, "Clean Up Duplicate Originals",
            f"{removable} byte-identical duplicate file(s) found in .originals/ ({megabytes:.1f} MB).\n\n"
            f"One copy of each of the {groups} distinct files is kept. Delete the {removable} extra copies?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        ) != QMessageBox.Yes:
            return
        with self._auto_reload_paused():
            history.deduplicate_originals(apply=True)
        self.status_label.setText(f"Removed {removable} duplicate originals ({megabytes:.1f} MB).")

    # ---- in-place updates (no directory rescan) -------------------------------------------
    def _move_digest_cache(self, old_path, new_path):
        """Carry a file's cached SHA-256 across a rename (content and mtime are unchanged)."""
        cache = getattr(self, "_file_digest_cache", None)
        if cache is None:
            return None
        entry = cache.pop(str(old_path), None)
        if entry is not None:
            cache[str(new_path)] = entry
            return entry[1]
        return None

    def _refresh_prefix_for_index(self, index):
        pair = self.pairs[index]
        state, _ = self._fix_state(pair)
        task = "⚠ " if state == "needs_update" else ("✓ " if state == "updated" else "")
        self.thumbnail_model.update_display_prefix(index, self._rating_prefix(pair) + task)

    def _apply_inplace_changes(self, directory, rename_map=None, pixel_paths=()):
        """Bring the open dataset up to date after the app renamed/rescaled files, without rescanning.

        ``rename_map`` maps old image paths to new ones; ``pixel_paths`` are images whose pixels
        changed. The pair list, thumbnail strip, change-detection snapshot and file watches are
        patched for just those images, the selection stays on the same image, and unsaved
        caption text survives. The directory is never reloaded.
        """
        directory = Path(directory)
        rename_map = dict(rename_map or {})
        pixel_paths = {Path(p) for p in pixel_paths}
        if not rename_map and not pixel_paths:
            return
        current = self.current_pair.image_path if self.current_pair else None
        unsaved = self.text_edit.toPlainText() if self.current_pair else ""
        current_after = rename_map.get(current, current)

        updated = [
            Pair(rename_map[p.image_path], rename_map[p.image_path].with_suffix(".txt")) if p.image_path in rename_map else p
            for p in self.pairs
        ]
        ordered = sorted(updated, key=lambda p: natural_sort_key(p.image_path.name))
        reordered = [p.image_path for p in ordered] != [p.image_path for p in updated]
        self.pairs = ordered if reordered else updated
        for path in list(pixel_paths) + list(rename_map):
            self.display_cache.discard(path)
        self._thumbnail_tag_cache.clear()

        changed_idx = [i for i, p in enumerate(self.pairs) if p.image_path in pixel_paths]
        if reordered:
            self._thumbnail_generation += 1
            self._thumbnail_index = 0
            self.thumbnail_model.set_pairs(self.pairs, self._thumbnail_generation, {})
            self._schedule_prefix_refresh(self._thumbnail_generation)
            self._apply_thumbnail_filters()
            QTimer.singleShot(0, self._schedule_visible_thumbnail_loads)
        else:
            self.thumbnail_model.replace_pairs_in_place(self.pairs, drop_icons=changed_idx)
            for index in changed_idx:
                self._refresh_prefix_for_index(index)
            if changed_idx:
                QTimer.singleShot(0, self._schedule_visible_thumbnail_loads)

        # Our own writes are now the baseline: the watcher must not see them as outside changes.
        self._directory_snapshot = self._make_directory_snapshot(directory)
        if rename_map:
            files = [str(p.image_path) for p in self.pairs] + [str(p.text_path) for p in self.pairs if p.text_path.is_file()]
            self._reset_directory_watcher(directory, files)
        else:
            existing = [str(p) for p in pixel_paths if p.exists()]
            if existing:
                self._directory_watcher.addPaths(existing)

        index = next((i for i, p in enumerate(self.pairs) if p.image_path == current_after), None)
        if index is not None and (reordered or current_after in pixel_paths or current_after != current):
            self.select_pair(index)
            if unsaved != self.text_edit.toPlainText():
                self.text_edit.setPlainText(unsaved)
        elif index is not None:
            self.current_pair = self.pairs[index]

    def scale_current_image(self):
        if self.current_pair is None:
            return
        try:
            index = self.pairs.index(self.current_pair)
        except ValueError:
            return
        self.scale_images([index], single=True)

    # Backward-compatible command name retained for callers/plugins.
    def scale_down_current_image(self):
        self.scale_current_image()

    def scale_images(self, indices=None, single=False):
        # Qt passes ``checked`` (a bool) to a slot connected straight to triggered(); never
        # treat that as an index list.
        if isinstance(indices, bool):
            indices = None
        indices = list(dict.fromkeys(indices if indices is not None else range(len(self.pairs))))
        indices = [i for i in indices if 0 <= i < len(self.pairs)]
        if not indices:
            return
        parent = self._scale_parent()
        dimensions = []
        for i in indices:
            try:
                dimensions.append((i, *self._image_dimensions(self.pairs[i].image_path)))
            except (OSError, ValueError):
                continue
        if not dimensions:
            QMessageBox.warning(parent, "Scale Images", "No readable images were found.")
            return
        sample = dimensions[0][1:]
        dialog = ScaleImagesDialog(parent, count=len(dimensions), sample_size=sample, owner=self)
        if dialog.exec() != QDialog.Accepted:
            return
        model_path = dialog.model_path()
        plans = []
        for i, width, height in dimensions:
            tw, th = dialog.target_size(width, height)
            if (tw, th) != (width, height):
                plans.append((i, width, height, tw, th))
        if not plans:
            QMessageBox.information(parent, "Scale Images", "All selected images already match the target size; nothing was changed.")
            return
        directory = self.pairs[plans[0][0]].image_path.parent
        if single:
            _i, width, height, tw, th = plans[0]
            name = self.pairs[plans[0][0]].image_path.name
            text = (f"Scale '{name}' from {width} × {height} to {tw} × {th} px?\n\n"
                    f"The original is kept once in:\n{directory / '.originals'}")
        else:
            text = self._scale_confirm_text(len(plans), directory, model_path)
        if QMessageBox.question(parent, "Scale Images", text, QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes) != QMessageBox.Yes:
            return
        with self._auto_reload_paused():
            completed, failed, fatal = self._run_scale_plans(plans, model_path)
            self._apply_inplace_changes(directory, pixel_paths=completed)
        message = f"Scaled {len(completed)} image(s); each original is kept once in .originals/."
        if failed:
            message += f" Failed: {len(failed)}."
        if fatal:
            message += f" Stopped: {fatal.splitlines()[0]}"
        self.status_label.setText(message)
        if failed or fatal:
            details = ([fatal] if fatal else []) + failed[:12]
            QMessageBox.warning(self._scale_parent(), "Scale Images", message + "\n\n" + "\n".join(details))

    def batch_scale_images(self):
        self.scale_images()

    # Backward-compatible batch command name retained for callers/plugins.
    def scale_down_images(self, indices):
        self.scale_images(indices)
