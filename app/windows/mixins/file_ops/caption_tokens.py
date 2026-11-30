from __future__ import annotations

from PySide6.QtCore import QThread
from PySide6.QtWidgets import QApplication

from ....color_scheme import app_color

from ....workers import TokenizerLoadWorker
from ....workers.stoppable import quit_on, stop_thread


class CaptionTokensMixin:
    """SD1.5 CLIP token counting. The tokenizer loads in a background thread (see below)."""

    def _get_clip_tokenizer(self):
        """The loaded tokenizer, or ``None`` while it is still loading or if it failed."""
        return self._clip_tokenizer

    def _start_tokenizer_load(self):
        """Load the tokenizer off the GUI thread; the count label says "loading" until it is ready."""
        if self._clip_tokenizer is not None or self._clip_tokenizer_failed or self._tokenizer_thread is not None:
            return
        thread = QThread(self)
        worker = TokenizerLoadWorker()
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.phase.connect(self._tokenizer_phase)
        worker.finished.connect(self._tokenizer_loaded)
        quit_on(thread, worker.finished)
        thread.finished.connect(self._tokenizer_thread_finished)
        self._tokenizer_thread, self._tokenizer_worker = thread, worker
        self._tokenizer_task = self.notifications.start_task("Loading the token counter", cancel=worker.request_cancel)
        thread.start()

    def _tokenizer_phase(self, text, fraction):
        """The tokenizer files are being downloaded: show it (with progress, or a busy bar when the size is unknown)."""
        self.notifications.set_task_phase(getattr(self, "_tokenizer_task", None), text, fraction)

    def _tokenizer_loaded(self, tokenizer):
        if tokenizer is None:
            self._clip_tokenizer_failed = True
        else:
            self._clip_tokenizer = tokenizer
        self.update_token_count()

    def _tokenizer_thread_finished(self):
        failed = self._clip_tokenizer_failed
        stopped = bool(getattr(self._tokenizer_worker, "cancel_requested", False)) and failed
        if stopped:
            self.notifications.finish_task(getattr(self, "_tokenizer_task", None),
                                           "Token counter stopped; token counts are unavailable until the next start.", "cancelled")
        else:
            self.notifications.finish_task(getattr(self, "_tokenizer_task", None),
                                           "Token counter could not be loaded; token counts are unavailable." if failed else "",
                                           "failed" if failed else "done")
        self._tokenizer_task = None
        worker, thread = self._tokenizer_worker, self._tokenizer_thread
        self._tokenizer_worker = self._tokenizer_thread = None
        if worker is not None:
            worker.deleteLater()
        if thread is not None:
            thread.deleteLater()

    def _stop_tokenizer_load(self, timeout_ms=15000):
        """Wait for the loader at shutdown. A thread must never outlive its owner."""
        # A download in progress is aborted (request_cancel), so closing never has to wait for the whole download.
        return stop_thread(self._tokenizer_thread, self._tokenizer_worker, timeout_ms)

    def _apply_token_state_style(self, state):
        self._token_state = state
        role, alpha = {"warning": ("warning", 95), "over": ("danger", 100)}.get(state, (None, 0))
        if role is None:
            sheet = ""
        else:
            color = app_color(QApplication.instance(), role)
            sheet = f"QTextEdit {{ background: rgba({color.red()}, {color.green()}, {color.blue()}, {alpha}); }}"
        # This runs on every keystroke. Setting a style sheet re-polishes the whole text box, so only do it
        # when the sheet really changed (it used to be set again on every single key press).
        if sheet != getattr(self, "_token_sheet", None):
            self._token_sheet = sheet
            self.text_edit.setStyleSheet(sheet)

    def update_token_count(self):
        text = self.text_edit.toPlainText()
        tokenizer = self._get_clip_tokenizer()
        if tokenizer is None:
            loading = not self._clip_tokenizer_failed
            self.token_count_label.setText("SD1.5 CLIP tokens: loading…" if loading else "SD1.5 CLIP tokens: unavailable")
            self._apply_token_state_style("normal")
            return
    
        counter = getattr(tokenizer, "count_content_tokens", None)
        if counter is not None:
            content_tokens = counter(text)
        else:                                         # the old transformers tokenizer
            encoded = tokenizer(text, add_special_tokens=True, truncation=False, return_attention_mask=False)
            content_tokens = max(0, len(encoded["input_ids"]) - 2)  # BOS + EOS

        if content_tokens <= 75:
            self.token_count_label.setText(
                f"SD1.5 CLIP tokens: {content_tokens} / 75"
            )
            self._apply_token_state_style("normal")
        elif content_tokens == 76:
            self.token_count_label.setText(
                f"SD1.5 CLIP tokens: {content_tokens} / 75  ⚠"
            )
            self._apply_token_state_style("warning")
        else:
            self.token_count_label.setText(
                f"SD1.5 CLIP tokens: {content_tokens} / 75  ⚠ Over limit"
            )
            self._apply_token_state_style("over")
