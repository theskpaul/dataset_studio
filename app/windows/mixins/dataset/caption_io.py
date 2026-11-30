from __future__ import annotations

import csv
import io
import re
from pathlib import Path

from PySide6.QtCore import QThreadPool
from PySide6.QtWidgets import QDialog, QFileDialog, QMessageBox
from shiboken6 import isValid as shiboken_is_valid

from ....dialogs import FindReplaceDialog
from ....persistence import atomic_write_text
from ....workers import DatasetZipExportTask


class CaptionIOMixin:
    # ---- caption helpers shared by undo/redo -------------------------------------------------
    def _restore_caption_text(self, pair, text):
        """Write ``text`` back exactly as it was (the .txt file byte for byte; a CSV row as saved)."""
        if self._effective_caption_mode() == "txt":
            self._thumbnail_tag_cache.pop(str(pair.image_path), None)
            atomic_write_text(pair.text_path, text, skip_if_unchanged=True)
        else:
            self._save_caption(pair, text)

    def _take_csv_rows(self, names):
        """Remove the CSV rows of ``names`` and return them (``{name: caption}``); ``{}`` outside CSV mode."""
        if not self.pairs or self._effective_caption_mode() != "csv":
            return {}
        path = Path(self.csv_path).expanduser()
        if not path.is_file():
            return {}
        mapping, fields = self._load_csv_mapping()
        taken = {name: mapping.pop(name) for name in names if name in mapping}
        if taken:
            self._write_csv(path, mapping, fields or ("filename", "caption"))
            self._thumbnail_tag_cache.clear()
        return taken

    def _put_csv_rows(self, rows):
        if not rows or self._effective_caption_mode() != "csv":
            return
        path = Path(self.csv_path).expanduser()
        mapping, fields = self._load_csv_mapping()
        mapping.update(rows)
        self._write_csv(path, mapping, fields or ("filename", "caption"))
        self._thumbnail_tag_cache.clear()

    def find_replace_captions(self):
        if not self.pairs: return
        dialog = FindReplaceDialog(self)
        if dialog.exec() != QDialog.Accepted: return
        find_text, replace_text = dialog.find_edit.text(), dialog.replace_edit.text()
        if not find_text:
            QMessageBox.warning(self, "Find and Replace", "Find text cannot be empty."); return
        targets = [self.current_pair] if dialog.current_only.isChecked() and self.current_pair else self.pairs
        flags = 0 if dialog.case_check.isChecked() else re.IGNORECASE
        pattern = re.compile(re.escape(find_text), flags); changed = 0
        before, after = {}, {}               # image path -> caption text, for undo / redo
        try:
            with self._csv_write_batch():
                for pair in targets:
                    content, exists = self._caption_for_pair(pair)
                    if not exists: continue
                    updated, count = pattern.subn(replace_text, content)
                    if count:
                        before[pair.image_path] = content
                        self._save_caption(pair, updated); changed += count
                        after[pair.image_path] = self._caption_for_pair(pair)[0]
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            QMessageBox.critical(self, "Find and Replace Failed", str(exc)); return
        if before:
            self._record_caption_edit(f"find and replace in {len(before)} caption(s)", before, after)
        if self.current_pair:
            self.select_pair(self.pairs.index(self.current_pair))
        self.status_label.setText(f"Replaced {changed} occurrence(s).")

    def _record_caption_edit(self, description, before, after):
        """Undo/redo for caption text changes: ``before`` / ``after`` map image path -> caption text."""
        def apply(texts):
            by_path = {pair.image_path: pair for pair in self.pairs}
            with self._csv_write_batch():
                for path, text in texts.items():
                    pair = by_path.get(path)
                    if pair is not None:
                        self._restore_caption_text(pair, text)
            self._invalidate_caption_source()
            current = self.current_pair.image_path if self.current_pair else None
            return {"select": current}
        return self._record_undo(description, lambda: apply(before), lambda: apply(after))

    def export_captions_csv(self):
        if not self.pairs: return
        directory = self.pairs[0].image_path.parent
        path, _ = QFileDialog.getSaveFileName(self, "Export Captions as CSV", str(directory / "captions.csv"), "CSV files (*.csv)")
        if not path: return
        try:
            # Build the text first, then replace the file in one step: a failure can no longer leave a half-written CSV.
            handle = io.StringIO(newline="")
            writer = csv.DictWriter(handle, fieldnames=["filename", "caption"]); writer.writeheader()
            for pair in self.pairs:
                if self._is_rejected(pair):
                    continue
                caption, _ = self._caption_for_pair(pair); writer.writerow({"filename": pair.image_path.name, "caption": caption})
            atomic_write_text(Path(path), handle.getvalue())
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            QMessageBox.critical(self, "CSV Export Failed", str(exc)); return
        self._invalidate_caption_source()
        self.status_label.setText(f"Exported captions to {Path(path).name}")

    def import_captions_csv(self):
        if not self.pairs: return
        path, _ = QFileDialog.getOpenFileName(self, "Replace Captions from CSV", str(self.pairs[0].image_path.parent), "CSV files (*.csv)")
        if not path: return
        try:
            with open(path, "r", encoding="utf-8-sig", newline="") as handle:
                reader = csv.DictReader(handle); fields = {f.strip().lower(): f for f in (reader.fieldnames or []) if f}
                ff = next((fields[k] for k in ("filename", "image", "file", "name") if k in fields), None)
                cf = next((fields[k] for k in ("caption", "text", "prompt") if k in fields), None)
                if not ff or not cf: raise ValueError("CSV must contain a filename/image column and a caption/text column.")
                by_name = {p.image_path.name: p for p in self.pairs}; updates = [(by_name[(row.get(ff) or "").strip()], row.get(cf) or "") for row in reader if (row.get(ff) or "").strip() in by_name]
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            QMessageBox.critical(self, "CSV Import Failed", str(exc)); return
        if not updates:
            QMessageBox.warning(self, "CSV Import", "No matching images were found in the CSV."); return
        if QMessageBox.question(self, "Replace Captions", f"Replace captions for {len(updates)} images?", QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes: return
        try:
            with self._csv_write_batch():
                for pair, caption in updates: self._save_caption(pair, caption)
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, "CSV Import Failed", str(exc)); return
        if self.current_pair: self.select_pair(self.pairs.index(self.current_pair))
        self.status_label.setText(f"Replaced {len(updates)} captions from CSV.")

    def export_dataset_zip(self):
        if not self.pairs or getattr(self, "_zip_export_task", None) is not None:
            return
        directory = self.pairs[0].image_path.parent
        path, _ = QFileDialog.getSaveFileName(self, "Export Dataset as ZIP", str(directory / f"{directory.name}.zip"), "ZIP archives (*.zip)")
        if not path:
            return
        output = Path(path).resolve()
        export_pairs = [pair for pair in self.pairs if not self._is_rejected(pair) and not pair.image_path.is_symlink()]
        rejected = {
            item.name
            for pair in self.pairs
            if self._is_rejected(pair)
            for item in (pair.image_path, pair.text_path)
        }
        csv_text = None
        try:
            if self._effective_caption_mode() == "csv":
                csv_buffer = io.StringIO(newline="")
                writer = csv.DictWriter(csv_buffer, fieldnames=["filename", "caption"])
                writer.writeheader()
                for pair in export_pairs:
                    caption, exists = self._caption_for_pair(pair)
                    if exists:
                        writer.writerow({"filename": pair.image_path.name, "caption": caption})
                csv_text = csv_buffer.getvalue()
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            QMessageBox.critical(self, "ZIP Export Failed", str(exc))
            return
        task = DatasetZipExportTask(directory, output, rejected, csv_text, sorted(getattr(self, "_rejected_dirs", ())))
        self._zip_export_task = task
        if hasattr(self, "export_zip_action") and shiboken_is_valid(self.export_zip_action):
            self.export_zip_action.setEnabled(False)
        self._zip_task = self.notifications.start_task(f"Exporting {output.name}")
        task.signals.finished.connect(self._dataset_zip_export_finished)
        task.signals.failed.connect(self._dataset_zip_export_failed)
        QThreadPool.globalInstance().start(task)

    def _dataset_zip_export_finished(self, output):
        task = getattr(self, "_zip_export_task", None)
        left_out = ""
        if task is not None and (task.skipped_dirs or task.skipped_files):
            left_out = f"; left out {task.skipped_dirs} rejected folder(s) and {task.skipped_files} rejected file(s)"
        self.notifications.finish_task(getattr(self, "_zip_task", None), "")
        self._zip_task = None
        self._zip_export_task = None
        if hasattr(self, "export_zip_action") and shiboken_is_valid(self.export_zip_action):
            self.export_zip_action.setEnabled(bool(self.pairs))
        self.status_label.setText(f"Exported dataset ZIP: {Path(output).name} ({len(self.pairs)} images here; rejected images excluded{left_out})")

    def _dataset_zip_export_failed(self, message):
        self.notifications.fail_task(getattr(self, "_zip_task", None), f"ZIP export failed: {message}")
        self._zip_task = None
        self._zip_export_task = None
        if hasattr(self, "export_zip_action") and shiboken_is_valid(self.export_zip_action):
            self.export_zip_action.setEnabled(bool(self.pairs))
        QMessageBox.critical(self, "ZIP Export Failed", message)
