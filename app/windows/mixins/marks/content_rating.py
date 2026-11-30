from __future__ import annotations

import json
import math
import os
import re
import tempfile
from pathlib import Path

from PySide6.QtCore import QThread, QTimer
from PySide6.QtWidgets import QMessageBox
from shiboken6 import isValid as shiboken_is_valid

from ....content_rating import ContentRatingWorker
from ....workers.stoppable import quit_on, stop_thread


class ContentRatingMixin:
    def _content_rating_config_file(self, directory: Path) -> Path:
        return directory / ".dataset_studio" / "content_rating.json"

    CONTENT_RATING_SCHEMA = "dataset-studio.content-ratings"

    CONTENT_RATING_SCHEMA_VERSION = 2

    _CONTENT_RATINGS = {"safe", "suggestive", "explicit"}

    def _load_content_ratings(self, directory: Path):
        # Ratings waiting for their delayed write belong to the folder being left: write them first.
        self._flush_content_ratings()
        self._content_ratings_path = self._content_rating_config_file(directory)
        self._content_ratings = {}
        path = self._content_ratings_path
        if not path.is_file():
            return
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return

        if not isinstance(data, dict):
            return
        version = data.get("version")
        # Version 1 was the original registry format. It is still accepted
        # so existing datasets migrate safely when the next save occurs.
        if version == self.CONTENT_RATING_SCHEMA_VERSION:
            if data.get("schema") != self.CONTENT_RATING_SCHEMA:
                return
        elif version != 1:
            return
        raw = data.get("images")
        if not isinstance(raw, dict):
            return

        cleaned = {}
        for digest, entry in raw.items():
            digest = str(digest).lower()
            if not re.fullmatch(r"[0-9a-f]{64}", digest) or not isinstance(entry, dict):
                continue
            rating = str(entry.get("rating", ""))
            try:
                confidence = float(entry.get("confidence", 0.0))
            except (TypeError, ValueError):
                continue
            if rating not in self._CONTENT_RATINGS or not math.isfinite(confidence) or not 0.0 <= confidence <= 1.0:
                continue
            cleaned[digest] = {"rating": rating, "confidence": round(confidence, 6)}
        self._content_ratings = cleaned

    # A rating run used to rewrite the whole registry (indent, two fsyncs) after EVERY image, on the GUI
    # thread: 6000 images meant 6000 rewrites of a growing file. Now the registry is written once after
    # a quiet period, and always when the run ends, the folder changes or the app closes.
    CONTENT_RATING_SAVE_DELAY_MS = 5000
    CONTENT_RATING_REFRESH_DELAY_MS = 250

    def _schedule_content_ratings_save(self):
        self._content_ratings_dirty = True
        timer = getattr(self, "_content_ratings_save_timer", None)
        if timer is None or not shiboken_is_valid(timer):
            timer = self._content_ratings_save_timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(self._flush_content_ratings)
        if not timer.isActive():
            timer.start(self.CONTENT_RATING_SAVE_DELAY_MS)     # not restarted: a long run still saves every 5 s

    def _flush_content_ratings(self):
        """Write the rating registry now if a change is waiting. Cheap no-op otherwise."""
        timer = getattr(self, "_content_ratings_save_timer", None)
        if timer is not None and shiboken_is_valid(timer) and timer.isActive():
            timer.stop()
        if getattr(self, "_content_ratings_dirty", False):
            self._content_ratings_dirty = False
            self._save_content_ratings()

    def _save_content_ratings(self):
        self._content_ratings_dirty = False
        path = getattr(self, "_content_ratings_path", None)
        if path is None:
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            return
        payload = {
            "schema": self.CONTENT_RATING_SCHEMA,
            "version": self.CONTENT_RATING_SCHEMA_VERSION,
            "images": self._content_ratings,
        }
        encoded = json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False).encode("utf-8")
        temp_path = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="wb", prefix=path.name + ".", suffix=".tmp", dir=path.parent, delete=False
            ) as handle:
                temp_path = Path(handle.name)
                handle.write(encoded)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_path, path)
            temp_path = None
            try:
                dir_fd = os.open(path.parent, os.O_RDONLY)
                try:
                    os.fsync(dir_fd)
                finally:
                    os.close(dir_fd)
            except OSError:
                pass
        except OSError:
            if temp_path is not None:
                try:
                    temp_path.unlink()
                except OSError:
                    pass

    @staticmethod
    def _content_rating_symbol(rating):
        return {"safe": "✓", "suggestive": "⚠", "explicit": "🔞"}.get(str(rating), "")

    def _content_rating_for_pair(self, pair):
        try:
            digest = self._cached_sha256(pair.image_path)
        except OSError:
            return "unknown", 0.0
        entry = self._content_ratings.get(digest, {})
        rating = str(entry.get("rating", "unknown")) if isinstance(entry, dict) else "unknown"
        return (rating, float(entry.get("confidence", 0.0))) if rating in {"safe", "suggestive", "explicit"} else ("unknown", 0.0)

    def _store_content_rating(self, digest, rating, confidence):
        self._content_ratings[str(digest)] = {"rating": str(rating), "confidence": round(float(confidence), 6)}
        self._save_content_ratings()

    def _rating_prefix(self, pair):
        rating, _ = self._content_rating_for_pair(pair)
        symbol = self._content_rating_symbol(rating)
        return (symbol + " ") if symbol else ""

    def _schedule_prefix_refresh(self, generation):
        """Fill in rating/task-state thumbnail prefixes in small batches.

        Computing every prefix requires hashing each image file (see
        _cached_sha256), so this is chunked across the event loop - the same
        pattern SettingsMixin uses for tag-suggestion building - instead of
        blocking the GUI thread for the whole dataset at once. `generation`
        is the thumbnail-model generation active when this was scheduled;
        if a newer directory load starts before this batch finishes, stale
        batches quietly stop instead of racing the new dataset.
        """
        self._prefix_refresh_index = 0
        QTimer.singleShot(0, lambda: self._prefix_refresh_batch(generation))

    def _prefix_refresh_batch(self, generation):
        if generation != self._thumbnail_generation:
            return
        batch_end = min(self._prefix_refresh_index + 50, len(self.pairs))
        for index in range(self._prefix_refresh_index, batch_end):
            pair = self.pairs[index]
            state, _ = self._fix_state(pair)
            task_prefix = "⚠ " if state == "needs_update" else ("✓ " if state == "updated" else "")
            prefix = self._rating_prefix(pair) + task_prefix
            if prefix:
                self.thumbnail_model.update_display_prefix(index, prefix)
        self._prefix_refresh_index = batch_end
        if self._prefix_refresh_index < len(self.pairs):
            QTimer.singleShot(0, lambda: self._prefix_refresh_batch(generation))

    def _start_content_rating(self, force_all=False, pairs=None):
        if getattr(self, "content_rating_worker", None) is not None:
            return
        target = list(self.pairs if pairs is None else pairs)
        if not target:
            return
        model = self.settings.value("ai/last_model", "SmilingWolf/wd-swinv2-tagger-v3")
        if model == "Florence-2" or not str(model):
            model = "SmilingWolf/wd-swinv2-tagger-v3"
        general = self.settings.value("ai/general_threshold", 0.35, type=float)
        character = self.settings.value("ai/character_threshold", 0.85, type=float)
        self._content_rating_total = len(target)
        self._content_rating_done = 0
        self._set_content_rating_status(f"Starting 0/{len(target)}")
        self.content_rating_thread = QThread(self)
        self.content_rating_worker = ContentRatingWorker(target, self._content_ratings, model, general, character, force_all)
        self.content_rating_worker.moveToThread(self.content_rating_thread)
        self.content_rating_thread.started.connect(self.content_rating_worker.run)
        self.content_rating_worker.progress.connect(self._content_rating_progress)
        self.content_rating_worker.phase.connect(self._content_rating_phase)
        self.content_rating_worker.rated.connect(self._content_rating_rated)
        self.content_rating_worker.finished.connect(self._content_rating_finished)
        self.content_rating_worker.failed.connect(self._content_rating_failed)
        quit_on(self.content_rating_thread, self.content_rating_worker.finished, self.content_rating_worker.failed)
        self.content_rating_thread.finished.connect(self._content_rating_thread_finished)
        self._content_rating_task = self.notifications.start_task(
            "Content rating", cancel=self.content_rating_worker.request_cancel, total=len(target))
        self.content_rating_thread.start()

    def _set_content_rating_status(self, text):
        self._content_rating_status = str(text)
        label = getattr(self, "footer_left", None)
        if label is not None:
            running = self._content_rating_running()
            label.setText("Content Rating: " + ("Running" if running else str(text).split(" — ")[0]))
            label.setToolTip(str(text))

    def _content_rating_phase(self, text, fraction):
        """Model check / download / load: say so, with a progress figure when it is known (else a busy bar)."""
        self._set_content_rating_status(text)
        self.notifications.set_task_phase(getattr(self, "_content_rating_task", None), text, fraction)

    def _content_rating_progress(self, done, total, filename, detail):
        self._content_rating_done = done
        self._content_rating_total = total
        self._set_content_rating_status(f"{done}/{total} — {filename} — {detail}")
        self.notifications.update_task(getattr(self, "_content_rating_task", None), done, total, f"{filename} — {detail}")

    def _content_rating_rated(self, path, rating, confidence):
        try:
            confidence = float(confidence)
            if not math.isfinite(confidence) or not 0.0 <= confidence <= 1.0:
                raise ValueError("Invalid content-rating confidence.")
            if rating not in {"safe", "suggestive", "explicit"}:
                raise ValueError("Invalid content-rating label.")
            digest = self._cached_sha256(Path(path))
            self._content_ratings[digest] = {"rating": rating, "confidence": round(confidence, 6)}
            self._schedule_content_ratings_save()
        except OSError:
            return
        self._schedule_rated_thumbnail_refresh(path)

    def _schedule_rated_thumbnail_refresh(self, path):
        """Refresh the thumbnails of rated images in one pass per 250 ms (a lookup per image was O(n) each)."""
        waiting = getattr(self, "_rated_paths_waiting", None)
        if waiting is None:
            waiting = self._rated_paths_waiting = set()
        waiting.add(str(path))
        timer = getattr(self, "_rated_refresh_timer", None)
        if timer is None or not shiboken_is_valid(timer):
            timer = self._rated_refresh_timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(self._refresh_rated_thumbnails)
        if not timer.isActive():
            timer.start(self.CONTENT_RATING_REFRESH_DELAY_MS)

    def _refresh_rated_thumbnails(self):
        waiting, self._rated_paths_waiting = getattr(self, "_rated_paths_waiting", set()), set()
        if not waiting:
            return
        for index, pair in enumerate(self.pairs):
            if str(pair.image_path) in waiting:
                self._refresh_thumbnail_item(index)

    def _content_rating_finished(self, report):
        self._flush_content_ratings()
        self._refresh_rated_thumbnails()
        report = report if isinstance(report, dict) else {}
        failures = report.get("failures", [])
        if not isinstance(failures, list):
            failures = []
        processed = report.get("processed", self._content_rating_total)
        total = report.get("total", self._content_rating_total)
        try:
            processed = max(0, int(processed))
        except (TypeError, ValueError):
            processed = self._content_rating_total
        try:
            total = max(0, int(total))
        except (TypeError, ValueError):
            total = self._content_rating_total
        if report.get("cancelled", False):
            text = f"Cancelled — {processed}/{total}"
        else:
            text = f"Complete — {processed}/{total}"
            if failures:
                text += f" — {len(failures)} failed"
        self._set_content_rating_status(text)
        task = getattr(self, "_content_rating_task", None)
        self._content_rating_task = None
        self.notifications.finish_task(task, f"Content rating: {text[0].lower() + text[1:]}",
                                       "cancelled" if report.get("cancelled", False) else "done",
                                       "error" if failures else None)
        if failures:
            self.status_label.setText("Content rating failed for " + str(len(failures)) + " image(s).")

    def _content_rating_failed(self, message):
        self._flush_content_ratings()
        self._refresh_rated_thumbnails()
        self._set_content_rating_status("FAILED — " + str(message))
        task = getattr(self, "_content_rating_task", None)
        self._content_rating_task = None
        self.notifications.fail_task(task, f"Content rating failed: {message}")

    def _content_rating_thread_finished(self):
        worker, thread = self.content_rating_worker, self.content_rating_thread
        self.content_rating_worker = None
        self.content_rating_thread = None
        if worker is not None:
            worker.deleteLater()
        if thread is not None:
            thread.deleteLater()

    def _content_rating_running(self):
        return getattr(self, "content_rating_worker", None) is not None

    def check_current_content_rating(self):
        if self.current_pair is not None:
            self._start_content_rating(True, [self.current_pair])

    def recheck_all_content_ratings(self):
        if not self.pairs or self._content_rating_running():
            return
        reply = QMessageBox.question(self, "Recheck All Content Ratings", f"Recheck all {len(self.pairs)} images with WD14?\n\nExisting ratings will be replaced.", QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if reply == QMessageBox.Yes:
            self._start_content_rating(True)

    def toggle_auto_content_rating(self, checked):
        self.auto_content_rating = bool(checked)
        self.settings.setValue("ai/auto_content_rating", self.auto_content_rating)
        self._settings_changed()
        if getattr(self, "settings_auto_content_rating", None):
            self.settings_auto_content_rating.blockSignals(True); self.settings_auto_content_rating.setChecked(self.auto_content_rating); self.settings_auto_content_rating.blockSignals(False)
        action = getattr(self, "auto_content_rating_action", None)
        if action is not None and shiboken_is_valid(action):
            action.blockSignals(True); action.setChecked(self.auto_content_rating); action.blockSignals(False)

    def _confirm_content_rating_close(self):
        if not self._content_rating_running():
            return True
        reply = QMessageBox.question(self, "Content Rating Still Running", f"Content rating is still running.\n\n{self._content_rating_status}\n\nExit anyway? Dataset Studio will stop the worker first and then close cleanly.", QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if reply != QMessageBox.Yes:
            return False
        # Cancellation terminates the isolated WD14 process (a model download in it stops with it). The thread is quit
        # directly, so wait() returns as soon as run() has ended; the queued quit of 2.14.x was stuck behind this wait.
        if not stop_thread(self.content_rating_thread, self.content_rating_worker, 10000):
            QMessageBox.warning(
                self,
                "Content Rating Still Running",
                "Dataset Studio could not stop the content-rating worker cleanly "
                "within 10 seconds. The application will remain open.",
            )
            return False
        return True
