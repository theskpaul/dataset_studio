from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QThread, QTimer
from PySide6.QtWidgets import QMessageBox
from shiboken6 import isValid as shiboken_is_valid

from ....core import find_pairs
from ....diagnostics import log
from ....memory import trim_free_memory_soon
from ....workers import DirectoryScanWorker


class DirectoryLoadingMixin:
    def _cancel_directory_scan(self, wait=False):
        """Cancel the active directory scan and optionally wait for its thread."""
        thread = self._directory_load_thread
        worker = self._directory_load_worker
        if thread is None:
            return True
        if worker is not None:
            worker.request_cancel()
        thread.quit()
        if not wait:
            return True
        if thread.isRunning() and not thread.wait(10000):
            return False
        return True

    def load_directory(self, directory: Path, preserve_current=None):
        """Start loading a dataset without blocking the GUI thread."""
        try:
            directory = Path(directory).expanduser().resolve(strict=True)
            if not directory.is_dir():
                raise NotADirectoryError(f"Not a directory: {directory}")
        except (OSError, RuntimeError) as exc:
            QMessageBox.critical(self, "Could not read directory", str(exc))
            return

        log.info("dataset: load requested %s", directory)
        self._directory_load_generation += 1
        generation = self._directory_load_generation
        self._pending_reload_selection = preserve_current
        old_thread = self._directory_load_thread
        if old_thread is not None and old_thread.isRunning():
            # Only one scan may exist at a time. Cancellation is cooperative;
            # the old thread's finished handler starts the newest pending scan.
            self._pending_directory_load = directory
            self._cancel_directory_scan(wait=False)
            self.status_label.setText(f"Stopping previous scan; waiting to scan {directory.name or directory}…")
            return

        self._start_directory_scan(directory, generation)

    def _start_directory_scan(self, directory: Path, generation: int):
        self.status_label.clear()
        self._scan_task = self.notifications.start_task(
            f"Scanning {directory.name or directory}", cancel=lambda: self._cancel_directory_scan(wait=False))
        self._directory_load_thread = QThread(self)
        self._directory_load_worker = DirectoryScanWorker(directory, generation)
        self._directory_load_worker.moveToThread(self._directory_load_thread)
        self._directory_load_thread.started.connect(self._directory_load_worker.run)
        self._directory_load_worker.finished.connect(self._directory_scan_finished)
        self._directory_load_worker.failed.connect(self._directory_scan_failed)
        self._directory_load_worker.finished.connect(self._directory_load_thread.quit)
        self._directory_load_worker.failed.connect(self._directory_load_thread.quit)
        self._directory_load_thread.finished.connect(self._directory_load_thread_finished)
        self._directory_load_thread.start()

    def _directory_load_thread_finished(self):
        self.notifications.finish_task(getattr(self, "_scan_task", None), "", "done")
        self._scan_task = None
        thread = self._directory_load_thread
        worker = self._directory_load_worker
        self._directory_load_thread = None
        self._directory_load_worker = None
        if worker is not None:
            worker.deleteLater()
        if thread is not None:
            thread.deleteLater()

        pending = self._pending_directory_load
        self._pending_directory_load = None
        if pending is not None:
            self._start_directory_scan(pending, self._directory_load_generation)

    def _directory_scan_failed(self, message, directory, generation):
        if generation != self._directory_load_generation:
            return
        QMessageBox.critical(self, "Could not read directory", message)
        self.status_label.setText("Directory load failed")

    def _directory_scan_finished(self, pairs, snapshot, directory, generation):
        if generation != self._directory_load_generation:
            return
        preserve_current = getattr(self, "_pending_reload_selection", None)
        self._pending_reload_selection = None
        self._load_directory(Path(directory), preserve_current=preserve_current, scanned_pairs=pairs, snapshot=snapshot)

    _WATCH_BATCH_SIZE = 250

    def _reset_directory_watcher(self, directory: Path, file_paths):
        """Watch ``directory`` now and the individual files in small batches.

        One inotify watch per image and caption used to be registered in a single
        ``addPaths`` call on the GUI thread (over a second at 10,000 images), and
        ``removePaths`` of the old set cost about the same. A fresh watcher drops
        the old one's watches at once, and file watches are added a few hundred
        per event-loop turn, so loading a large dataset never freezes the window.
        """
        old = self._directory_watcher
        old.blockSignals(True)
        old.deleteLater()
        watcher = QFileSystemWatcher(self)
        watcher.directoryChanged.connect(self._directory_changed)
        watcher.fileChanged.connect(self._file_changed)
        self._directory_watcher = watcher
        self._watch_generation = getattr(self, "_watch_generation", 0) + 1
        if directory.is_dir():
            watcher.addPath(str(directory))
        self._pending_watch_paths = list(file_paths)
        if self._pending_watch_paths:
            generation = self._watch_generation
            QTimer.singleShot(0, lambda: self._add_watch_batch(generation))

    def _add_watch_batch(self, generation: int):
        if generation != getattr(self, "_watch_generation", 0):
            return
        size = self._WATCH_BATCH_SIZE
        batch, self._pending_watch_paths = self._pending_watch_paths[:size], self._pending_watch_paths[size:]
        if batch:
            self._directory_watcher.addPaths(batch)
        if self._pending_watch_paths:
            QTimer.singleShot(0, lambda: self._add_watch_batch(generation))

    def _load_directory(self, directory: Path, preserve_current=None, scanned_pairs=None, snapshot=None):
        try:
            directory = Path(directory).expanduser().resolve(strict=True)
            if not directory.is_dir():
                raise NotADirectoryError(f"Not a directory: {directory}")
            self.pairs = list(scanned_pairs) if scanned_pairs is not None else find_pairs(directory)
            self._current_directory_path = directory
            self._invalidate_caption_source()
            log.info("dataset: loaded %s (%d images, caption mode %s)", directory, len(self.pairs), self.caption_source_mode)
            self._apply_pending_directory_navigation(directory)
            self.directory_label.setText(str(directory))
            self.directory_label.setToolTip(str(directory))
            if self.caption_source_mode == "auto" and (directory / "captions.csv").is_file():
                self.csv_path = str(directory / "captions.csv")
        except (OSError, RuntimeError) as exc:
            QMessageBox.critical(self, "Could not read directory", str(exc))
            return
    
        try:
            self._remember_directory(getattr(self, "_dataset_root_directory", None) or directory)   # the project, never each sub-folder
            self._load_fix_marks(directory)
            self._load_content_ratings(directory)
            self._rebuild_mark_filters()
            self._directory_snapshot = snapshot if snapshot is not None else self._make_directory_snapshot(directory)
        except OSError as exc:
            QMessageBox.critical(self, "Could not read directory", str(exc))
            return
        # Captions known to exist come from the scan snapshot (no extra stat per file).
        image_paths = [str(pair.image_path) for pair in self.pairs]
        if self._directory_snapshot:
            caption_paths = [str(directory / (os.path.splitext(item[0])[0] + ".txt")) for item in self._directory_snapshot if item[3]]
        else:
            caption_paths = [str(pair.text_path) for pair in self.pairs if pair.text_path.is_file()]
        self._reset_directory_watcher(directory, image_paths + caption_paths)

        if preserve_current:
            restore_path, restore_text = preserve_current[:2]
            restore_index = preserve_current[2] if len(preserve_current) > 2 else None
        else:
            restore_path, restore_text, restore_index = None, None, None
        self.current_pair = None
        self._thumbnail_tag_cache.clear()
        self._thumbnail_generation += 1; self._thumbnail_index = 0
        self.thumbnails.clearSelection()
        # Rating/task-state prefixes require hashing each image's full file
        # contents (see FixMarksMixin._cached_sha256), which is the single most
        # expensive per-image step in a directory load. Loading now starts
        # with empty prefixes so the dataset appears immediately, then fills
        # prefixes in in small batches via _schedule_prefix_refresh - the
        # same chunking pattern already used for tag-suggestion building -
        # instead of computing every prefix synchronously up front, which
        # visibly froze the UI on anything but small datasets.
        self.display_cache.clear()
        self.thumbnail_model.set_pairs(self.pairs, self._thumbnail_generation, {})
        trim_free_memory_soon("directory reloaded")
        self._update_caption_source_label()
        self._update_directory_navigation_ui()
        self._schedule_prefix_refresh(self._thumbnail_generation)
        self.image_label.clear(); self.image_label.setText("No image files found")
        self.image_metadata_label.clear(); self.saved_text.clear(); self.text_edit.clear()
        enabled = bool(self.pairs)
        if shiboken_is_valid(self.import_image_action):
            self.import_image_action.setEnabled(True)
        self._set_dataset_action_states(enabled, current=False)
        self._reflow_thumbnail_strip()
        self._rebuild_tag_suggestions()
        self._start_dataset_stats_refresh()
        self._apply_thumbnail_filters()
        if self.pairs:
            index = next((i for i,p in enumerate(self.pairs) if restore_path and p.image_path == restore_path), None)
            if index is None:
                index = min(max(0, restore_index if restore_index is not None else 0), len(self.pairs) - 1)
            self.select_pair(index)
            if restore_path and self.current_pair and self.current_pair.image_path == restore_path and restore_text is not None:
                self.text_edit.setPlainText(restore_text)
            self.status_label.setText(f"Loaded {len(self.pairs)} images — thumbnails load as needed…")
            self._notify_legacy_originals(self._current_directory())
            QTimer.singleShot(0, self._schedule_visible_thumbnail_loads)
            self.image_label.show()
            if self.auto_content_rating:
                QTimer.singleShot(50, self._start_content_rating)
        else:
            self._show_history_if_needed(); self.status_label.setText(f"No image files found in {directory}")
        if hasattr(self, "datasetChanged"):
            self.datasetChanged.emit(directory)
