from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QThread, QThreadPool
from PySide6.QtWidgets import QDialog, QMessageBox
from shiboken6 import isValid as shiboken_is_valid

from ...diagnostics import log
from ...dialogs import AICaptionDialog, BatchAICaptionDialog, BatchProgressDialog
from ...workers import AIWorker, BatchAICaptionWorker
from ...workers.stoppable import quit_on, stop_thread

class AIMixin:
    def generate_ai_text(self):
        if self.current_pair is None:
            return
        if getattr(self, "ai_worker", None) is not None:
            self.status_label.setText("An AI caption is already being generated. Stop it first, or wait for it.")
            return

        dialog = AICaptionDialog(self)
        if dialog.exec() != QDialog.Accepted:
            log.info("ai: caption dialog cancelled")
            return
        log.info("ai: caption generation started for %s", self.current_pair.image_path.name)

        # Only the command that starts a second job is switched off. Everything else stays usable while the job
        # runs (2.15.0): the overlay no longer covers the window, and the result is applied only if you are still on the
        # same picture (see ai_generation_finished).
        # Guarded with shiboken_is_valid(): these controls can be invalidated by KDE's global-menu exporter
        # walking QAction/QMenu objects concurrently (see the 2.13.3/2.13.5 "already deleted" QAction crash family).
        for control in (self.generate_ai_action,):
            if shiboken_is_valid(control):
                control.setEnabled(False)

        self.ai_thread = QThread(self)
        self.ai_worker = AIWorker(
            str(self.current_pair.image_path),
            dialog.selected_model,
            dialog.selected_mode,
            dialog.selected_trigger,
            dialog.selected_general,
            dialog.selected_character,
        )
        self.ai_target_path = str(self.current_pair.image_path)

        overlay = self.processing_overlay
        overlay.setGeometry(self.centralWidget().rect())
        overlay.label.setText("Generating AI text…")
        overlay.set_stoppable(True)
        try:
            overlay.stop_requested.disconnect()
        except (RuntimeError, TypeError):
            pass
        overlay.stop_requested.connect(self.stop_ai_generation)
        overlay.show()

        self.ai_worker.moveToThread(self.ai_thread)
        self.ai_thread.started.connect(self.ai_worker.run)
        self.ai_worker.phase.connect(self._ai_phase)
        self.ai_worker.finished.connect(self.ai_generation_finished)
        self.ai_worker.failed.connect(self.ai_generation_failed)
        self.ai_worker.cancelled.connect(self._ai_generation_cancelled)
        quit_on(self.ai_thread, self.ai_worker.finished, self.ai_worker.failed, self.ai_worker.cancelled)
        self.ai_thread.finished.connect(self._ai_thread_finished)
        self._ai_task = self.notifications.start_task(
            "AI caption", cancel=self.ai_worker.request_cancel, detail=self.current_pair.image_path.name)
        self.ai_thread.start()

    def stop_ai_generation(self):
        """Stop the single-image caption job (overlay button, notification area). Asks only; never waits."""
        worker = getattr(self, "ai_worker", None)
        if worker is None:
            return
        log.info("ai: caption generation stop requested")
        worker.request_cancel()
        overlay = getattr(self, "processing_overlay", None)
        if overlay is not None and shiboken_is_valid(overlay):
            overlay.label.setText("Stopping…")
            overlay._position_label()

    def _ai_generation_cancelled(self):
        self.status_label.setText("AI caption stopped. Nothing was changed.")

    def _ai_phase(self, text, fraction):
        """Model download / loading: say so on the overlay and in the notification area (busy bar when the size is unknown)."""
        overlay = getattr(self, "processing_overlay", None)
        if overlay is not None and shiboken_is_valid(overlay):
            overlay.label.setText(str(text))
            overlay.label.adjustSize()
            overlay._position_label()
        self.notifications.set_task_phase(getattr(self, "_ai_task", None), text, fraction)

    def ai_generation_finished(self, generated_text):
        target = getattr(self, "ai_target_path", None)
        current = self.current_pair
        if target is not None and (current is None or str(current.image_path) != target):
            # You moved to another picture while it was generating. A proposal is never written into a caption it was not made for.
            self.status_label.setText(f"AI caption for {Path(target).name} was finished but discarded: you had moved to another image.")
            return
        self.text_edit.setPlainText(generated_text)

        worker = self.ai_worker
        if worker is not None:
            if worker.model_name == "Florence-2":
                self.ai_metadata_label.setText(
                    f"Model: Florence-2  |  Mode: {worker.mode}"
                )
            else:
                model_label = worker.model_name.rsplit("/", 1)[-1]
                self.ai_metadata_label.setText(
                    f"Model: {model_label}  |  General threshold: {worker.general_threshold:.2f}  |  Character threshold: {worker.character_threshold:.2f}"
                )
    
        self.status_label.setText("AI text generated. Review it, then press Save.")
        if shiboken_is_valid(self.save_button):
            self.save_button.setEnabled(True)

    def ai_generation_failed(self, message):
        QMessageBox.critical(
            self,
            "AI generation failed",
            message,
        )
        self.status_label.setText("AI generation failed.")

    def _ai_thread_finished(self):
        self.notifications.finish_task(getattr(self, "_ai_task", None), "")
        self._ai_task = None
        self.processing_overlay.hide()
        self.ai_target_path = None
        enabled = bool(self.pairs)
        if shiboken_is_valid(self.import_image_action):
            self.import_image_action.setEnabled(True)
        caption_exists = bool(self.current_pair and self.current_pair.text_path.is_file())
        has_content = bool(self.text_edit.toPlainText()) if self.current_pair is not None else False
        self._set_dataset_action_states(enabled, current=self.current_pair is not None, caption_exists=caption_exists, has_content=has_content)
    
        worker = self.ai_worker
        thread = self.ai_thread
        self.ai_worker = None
        self.ai_thread = None
        if worker is not None:
            worker.deleteLater()
        if thread is not None:
            thread.deleteLater()

    def generate_ai_for_untagged(self):
        if not self.pairs: return
        targets = []
        for pair in self.pairs:
            try: _, exists = self._caption_for_pair(pair)
            except (OSError, UnicodeError): exists = False
            if not exists: targets.append(str(pair.image_path))
        if not targets:
            QMessageBox.information(self, "AI Captions", "All images already have captions."); return
        dialog = BatchAICaptionDialog(self)
        if dialog.exec() != QDialog.Accepted: return
        self.batch_ai_dialog = BatchProgressDialog(len(targets), self)
        self.batch_ai_dialog.setWindowModality(Qt.WindowModal)
        self.batch_ai_dialog.show()
        self.batch_ai_thread = QThread(self)
        self.batch_ai_worker = BatchAICaptionWorker(targets, dialog.selected_model, dialog.selected_mode, dialog.selected_trigger, dialog.selected_general, dialog.selected_character)
        self.batch_ai_worker.moveToThread(self.batch_ai_thread)
        self.batch_ai_thread.started.connect(self.batch_ai_worker.run)
        self.batch_ai_worker.progress.connect(self._batch_ai_progress)
        self.batch_ai_worker.phase.connect(self._batch_ai_phase)
        self.batch_ai_dialog.rejected.connect(self.batch_ai_worker.request_cancel)
        self.batch_ai_worker.finished.connect(self.batch_ai_finished)
        self.batch_ai_worker.failed.connect(self.batch_ai_failed)
        quit_on(self.batch_ai_thread, self.batch_ai_worker.finished, self.batch_ai_worker.failed)
        self.batch_ai_thread.finished.connect(self._batch_ai_thread_finished)
        self._batch_ai_task = self.notifications.start_task(
            "AI captions for untagged images", cancel=self.batch_ai_worker.request_cancel, total=len(targets))
        self.batch_ai_thread.start()

    def _batch_ai_phase(self, text, fraction):
        """Model download / loading before the first image: show it in the dialog and the notification area."""
        if self.batch_ai_dialog is not None:
            self.batch_ai_dialog.set_phase(text, fraction)
        self.notifications.set_task_phase(getattr(self, "_batch_ai_task", None), text, fraction)

    def _batch_ai_progress(self, index, total, filename, caption):
        if self.batch_ai_dialog is None:
            return
        self.batch_ai_dialog.set_progress(index, total, filename, caption)
        self.notifications.update_task(getattr(self, "_batch_ai_task", None), index, total, filename)

    def batch_ai_finished(self, report):
        if not isinstance(report, dict):
            report = {"results": report, "failures": [], "cancelled": False, "total": len(report)}
        results = report.get("results", {})
        failures = list(report.get("failures", []))
        cancelled = bool(report.get("cancelled", False))
        total = int(report.get("total", len(results) + len(failures)))
    
        saved = 0
        saved_paths = []
        for path, caption in results.items():
            pair = next((p for p in self.pairs if str(p.image_path) == path), None)
            if pair is None:
                continue
            try:
                self._save_caption(pair, caption)
                saved += 1
                saved_paths.append(pair.image_path)
            except (OSError, UnicodeError, ValueError) as exc:
                failures.append(f"{pair.image_path.name}: {exc}")
    
        if saved_paths:
            self._record_created_captions(f"AI captions for {len(saved_paths)} image(s)", saved_paths)
        processed = len(results) + len(failures)
        not_processed = max(0, total - processed)
        if self.pairs:
            self._directory_snapshot = self._make_directory_snapshot(self.pairs[0].image_path.parent)
        if self.current_pair:
            self.select_pair(self.pairs.index(self.current_pair))
    
        lines = [
            "Batch AI caption generation complete.",
            f"Images without captions: {total}",
            f"Captions generated and saved: {saved}",
            f"Failed: {len(failures)}",
        ]
        if cancelled:
            lines.append(f"Not processed after cancellation: {not_processed}")
        if failures:
            lines += ["", "Failures:"] + failures[:20]
            if len(failures) > 20:
                lines.append(f"…and {len(failures) - 20} more.")
    
        self.status_label.setText(
            f"Batch caption generation complete: {saved}/{total} saved"
            + (f", {len(failures)} failed" if failures else "")
            + (", cancelled" if cancelled else "") + "."
        )
        QMessageBox.information(self, "Batch AI Caption Report", "\n".join(lines))

    def batch_ai_failed(self, message):
        QMessageBox.critical(self, "Batch AI generation failed", message); self.status_label.setText("Batch AI generation failed.")

    def _batch_ai_thread_finished(self):
        self.notifications.finish_task(getattr(self, "_batch_ai_task", None), "")
        self._batch_ai_task = None
        if self.batch_ai_dialog: self.batch_ai_dialog.close(); self.batch_ai_dialog.deleteLater(); self.batch_ai_dialog = None
        worker, thread = self.batch_ai_worker, self.batch_ai_thread
        self.batch_ai_worker = None; self.batch_ai_thread = None
        if worker: worker.deleteLater()
        if thread: thread.deleteLater()

    def _stop_single_ai_for_close(self):
        """Closing while one AI caption is generating: stop it and wait, so no thread outlives the window.

        (Before 2.15.0 nothing waited for this job: Qt destroyed a running QThread and aborted the whole process.)
        """
        if getattr(self, "ai_worker", None) is None:
            return True
        if stop_thread(getattr(self, "ai_thread", None), self.ai_worker, 10000):
            return True
        QMessageBox.warning(
            self, "AI Caption Still Running",
            "Dataset Studio could not stop the AI caption worker within 10 seconds. The application will remain open.")
        return False

    def _confirm_batch_ai_close(self):
        if getattr(self, "batch_ai_worker", None) is None:
            return True
        reply = QMessageBox.question(
            self,
            "AI Captioning Still Running",
            "Batch AI caption generation is still running.\n\n"
            "Exit anyway? Dataset Studio will stop the worker first and then close cleanly.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return False
        # request_cancel() terminates the isolated subprocess; the worker thread sees that within 0.2 s and ends. The
        # thread is quit directly (and also by the direct finished/failed connection), so wait() returns as soon as
        # run() has returned. Before 2.15.0 the quit was queued behind this very wait and always timed out.
        if not stop_thread(self.batch_ai_thread, self.batch_ai_worker, 10000):
            QMessageBox.warning(
                self,
                "AI Captioning Still Running",
                "Dataset Studio could not stop the AI captioning worker cleanly "
                "within 10 seconds. The application will remain open.",
            )
            return False
        return True

    def closeEvent(self, event):
        if not self._confirm_content_rating_close():
            event.ignore()
            return
        if not self._confirm_batch_ai_close():
            event.ignore()
            return
        if not self._stop_single_ai_for_close():
            event.ignore()
            return
        log.info("app: closing")
        self._save_workspace_layout()
        if getattr(self, "restore_last_session", False):
            self._save_last_session()
        # Directory scanning is cancellable but must be fully stopped before
        # the Qt application is allowed to close.
        if hasattr(self, "_cancel_directory_scan"):
            if not self._cancel_directory_scan(wait=True):
                QMessageBox.warning(
                    self,
                    "Directory scan still running",
                    "Dataset Studio could not stop the directory scan safely. The application will remain open.",
                )
                event.ignore()
                return
        if not self._stop_tokenizer_load():
            QMessageBox.warning(
                self,
                "Tokenizer still loading",
                "Dataset Studio could not stop the token-counter loader safely. The application will remain open.",
            )
            event.ignore()
            return
        if self._directory_watcher.directories(): self._directory_watcher.removePaths(self._directory_watcher.directories())
        if hasattr(self, "thumbnail_model"):
            self.thumbnail_model.shutdown()
        if hasattr(self, "display_cache"):
            self.display_cache.clear()
            self.display_cache.wait_for_idle(3000)
        # Let running decodes finish before Python tears the window down (queued ones return at once).
        QThreadPool.globalInstance().waitForDone(3000)
        if hasattr(self, "_flush_content_ratings"):
            self._flush_content_ratings()           # ratings still waiting for their delayed write
        if hasattr(self, "settings_write_queue"):
            self.settings_write_queue.flush()
        log.info("app: close accepted")
        event.accept()
