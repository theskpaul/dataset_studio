from __future__ import annotations

import os
import re
import shutil
import uuid
from pathlib import Path

from PySide6.QtWidgets import QFileDialog, QMessageBox

from ....content_rating import sha256_file
from ....core import IMAGE_EXTENSIONS, Pair, image_dialog_filter
from ....pending_captions import PendingCaptions


class ImportExportMixin:
    def export_project(self):
        """Backup of the whole folder (marks, ratings, rejected items included). Written by a worker, so a big dataset no
        longer freezes the window, and through a temp file that is checked before it replaces the archive."""
        if not self.pairs or getattr(self, "_zip_export_task", None) is not None:
            return
        directory = self.pairs[0].image_path.parent.resolve()
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Project", str(directory.parent / f"{directory.name}.project.zip"), "ZIP archives (*.zip)",
        )
        if not path:
            return
        from PySide6.QtCore import QThreadPool
        from ....workers.zip_export import DatasetZipExportTask
        output = Path(path).resolve()
        task = DatasetZipExportTask(directory, output, everything=True)
        self._zip_export_task = task
        self._zip_task = self.notifications.start_task(f"Exporting project {output.name}")
        task.signals.finished.connect(self._project_zip_export_finished)
        task.signals.failed.connect(self._dataset_zip_export_failed)
        QThreadPool.globalInstance().start(task)

    def _project_zip_export_finished(self, output):
        self.notifications.finish_task(getattr(self, "_zip_task", None), "")
        self._zip_task = None
        self._zip_export_task = None
        self.status_label.setText(f"Exported complete project: {Path(output).name}")

    @staticmethod
    def _unique_image_path(source: Path, suffix: str) -> Path:
        candidate = source.with_name(source.stem + suffix + source.suffix)
        counter = 2
        while candidate.exists():
            candidate = source.with_name(
                f"{source.stem}{suffix}_{counter}{source.suffix}"
            )
            counter += 1
        return candidate

    def _select_image_path(self, image_path: Path):
        for index, pair in enumerate(self.pairs):
            if pair.image_path == image_path:
                self.select_pair(index)
                return

    def _inherit_content_rating_from_pair(self, source_pair, destination):
        rating, confidence = self._content_rating_for_pair(source_pair)
        if rating == "unknown":
            return
        try:
            digest = sha256_file(Path(destination))
        except OSError:
            return
        self._content_ratings[digest] = {"rating": rating, "confidence": confidence}
        self._save_content_ratings()

    def _next_import_number(self, directory: Path):
        highest = 0
        try:
            for path in directory.iterdir():
                if not path.is_file() or path.suffix.lower() not in IMAGE_EXTENSIONS:
                    continue
                match = re.fullmatch(r"(\d+)", path.stem.strip())
                if match:
                    highest = max(highest, int(match.group(1)))
        except OSError:
            pass
        return highest + 1

    def _numbered_import_destination(self, directory: Path, source: Path, next_number: int):
        number = next_number
        while True:
            destination = directory / f"{number}{source.suffix.lower()}"
            if not destination.exists():
                return destination, number + 1
            number += 1

    def import_images(self):
        target_directory = self._current_directory()
        if target_directory is None:
            directory = QFileDialog.getExistingDirectory(self, "Choose dataset directory", str(Path.home()))
            if not directory:
                return
            target_directory = Path(directory)

        image_paths, _ = QFileDialog.getOpenFileNames(
            self, "Import Image(s)", str(Path.home()),
            image_dialog_filter(),
        )
        if image_paths:
            self._import_files([Path(p) for p in image_paths], Path(target_directory))

    def _pending_captions_for(self, directory):
        """The (lazily loaded) pending-caption list of a dataset folder - see ``app/pending_captions.py``."""
        cache = self.__dict__.setdefault("_pending_caption_lists", {})
        key = Path(directory).resolve()
        if key not in cache:
            cache[key] = PendingCaptions(key)
        return cache[key]

    @staticmethod
    def _stem_taken(directory: Path, stem: str) -> bool:
        """True when an image with this stem exists in any supported format (they would share a caption)."""
        return any((directory / f"{stem}{ext}").exists() for ext in IMAGE_EXTENSIONS)

    def _import_destination(self, directory, source, pending, state):
        """Where an imported image goes, and the pending caption it claims (``(path, stem or None)``).

        Automatic numbering hands out the lowest waiting number first, then the next free one.
        Without it the file keeps its name (a waiting caption with the same stem is claimed).
        """
        if not self.auto_number_imports:
            destination = directory / source.name
            return (None, None) if destination.exists() else (destination, source.stem if pending.get(source.stem) is not None else None)
        suffix = source.suffix.lower()
        for number in state["waiting"]:
            if not self._stem_taken(directory, str(number)):
                state["waiting"].remove(number)
                return directory / f"{number}{suffix}", str(number)
        destination, state["next_number"] = self._numbered_import_destination(directory, source, state["next_number"])
        return destination, None

    def _copy_into_dataset(self, source: Path, destination: Path):
        temp = destination.with_name(f".{destination.name}.{uuid.uuid4().hex}.tmp")
        try:
            with source.open("rb") as src, temp.open("wb") as dst:
                shutil.copyfileobj(src, dst, length=1024 * 1024)
                dst.flush()
                os.fsync(dst.fileno())
            os.replace(temp, destination)
        finally:
            temp.unlink(missing_ok=True)

    def _import_files(self, sources, target_directory: Path, texts=None):
        """Copy image files into ``target_directory`` and give them captions.

        A caption comes from ``texts`` (``{source image: text}``, e.g. a dropped ``.txt`` file), else
        from a waiting caption (see :meth:`_pending_captions_for`), else - as before - from the
        image's own prompt metadata when the user agrees. Used by the Import menu and by drag & drop.
        Returns the new image paths.
        """
        texts = texts or {}
        pending = self._pending_captions_for(target_directory)
        state = {
            "waiting": pending.numeric_stems() if self.auto_number_imports else [],
            "next_number": self._next_import_number(target_directory) if self.auto_number_imports else None,
        }
        imported, skipped, claimed = [], [], {}
        prompt_imported, prompt_unavailable, captioned = [], [], []
        try:
            for source in sources:
                destination, stem = self._import_destination(target_directory, source, pending, state)
                if destination is None:
                    skipped.append(source.name)
                    continue
                caption = texts.get(source)
                if caption is None and stem is not None:
                    caption = pending.get(stem)
                metadata = {} if caption is not None else self._extract_prompt_metadata(self._metadata_for_image(source))
                import_prompt = bool(metadata) and self._confirm_import_metadata(source, metadata)
                try:
                    self._copy_into_dataset(source, destination)
                    imported.append(destination)
                    if caption is not None:
                        self._save_caption(Pair(destination, destination.with_suffix(".txt")), caption)
                        captioned.append(destination.name)
                        if stem is not None:
                            claimed[stem] = pending.get(stem)
                    elif import_prompt:
                        prompt = self._metadata_display_sections(metadata)[0]
                        if prompt:
                            self._save_caption(Pair(destination, destination.with_suffix(".txt")), prompt)
                            prompt_imported.append(destination.name)
                        else:
                            prompt_unavailable.append(destination.name)
                except BaseException:
                    destination.unlink(missing_ok=True)
                    raise
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            QMessageBox.critical(self, "Import failed", str(exc))
        for stem in claimed:
            pending.remove(stem)
        if imported:
            self._finish_import(imported, target_directory, pending, claimed)
        report = [f"Imported: {len(imported)} image(s)."]
        if captioned:
            report.append(f"Captions added: {len(captioned)}.")
        if self.auto_number_imports and imported:
            report.append("Automatic numbering: enabled.")
        if prompt_imported:
            report.append(f"Prompts/captions imported: {len(prompt_imported)}.")
        if prompt_unavailable:
            report.append(f"Prompt selected but no usable prompt was found: {len(prompt_unavailable)}.")
        if skipped:
            report.append(f"Skipped existing files: {len(skipped)}.")
        self.status_label.setText(" ".join(report))
        return imported

    def _finish_import(self, imported, directory, pending, claimed):
        """Undo/redo for the import, then show the new images without reloading the dataset."""
        def give_back():
            for stem, text in claimed.items():
                pending.set(stem, text)

        def take_again():
            for stem in claimed:
                pending.remove(stem)

        label = f"import {imported[0].name}" if len(imported) == 1 else f"import {len(imported)} images"
        with self._auto_reload_paused():
            self._record_created_files(label, imported, on_undo=give_back, on_redo=take_again)
            current = self._current_directory()
            if current is not None and Path(current).resolve() == Path(directory).resolve():
                self._sync_pairs_with_disk(select=imported[0])
            else:
                self.load_directory(directory)
