from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, Signal

from .stoppable import terminate


class BatchAICaptionWorker(QObject):
    progress = Signal(int, int, str, str)
    phase = Signal(str, float)           # (text, fraction): the model is downloaded or loaded; fraction < 0 = unknown
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, image_paths, model_name, mode, trigger, general, character):
        super().__init__()
        self.image_paths = list(image_paths)
        self.model_name = model_name
        self.mode = mode
        self.trigger = trigger
        self.general = general
        self.character = character
        self.cancel_requested = False
        self._process = None
        self._connection = None

    def request_cancel(self):
        self.cancel_requested = True
        # As with ContentRatingWorker, a native inference call cannot be
        # safely interrupted from Python, so cancellation terminates the
        # isolated subprocess directly.
        terminate(self._process)

    def _stop_process(self):
        process = self._process
        connection = self._connection
        self._process = None
        self._connection = None
        if connection is not None:
            try:
                connection.close()
            except (OSError, EOFError):
                pass
        if process is not None:
            if process.is_alive():
                process.terminate()
            process.join(timeout=5)
            if process.is_alive():
                process.kill()
                process.join(timeout=2)

    def run(self):
        results = {}
        failures = []
        cancelled = False
        total = len(self.image_paths)
        if total == 0:
            self.finished.emit({"results": results, "failures": failures, "cancelled": False, "total": 0})
            return
        try:
            # One subprocess captions the entire batch, in order, so the
            # Florence-2/WD14 model is loaded from disk exactly once and
            # reused for every image via AIWorker's process-local class
            # caches - not once per image, which is what a per-image
            # subprocess (as used for a single ad-hoc "Generate AI Text"
            # click) would cost across a batch of hundreds of images.
            from ..ai_caption_process import start_ai_caption_batch_process

            self._process, self._connection = start_ai_caption_batch_process(
                self.image_paths, self.model_name, self.mode, self.trigger,
                self.general, self.character,
            )

            completed = 0
            while completed < total:
                if self.cancel_requested:
                    cancelled = True
                    break

                connection = self._connection
                process = self._process
                if connection is None or process is None:
                    raise RuntimeError("AI caption batch worker was not started")

                if not connection.poll(0.2):
                    if not process.is_alive():
                        exit_code = process.exitcode
                        raise RuntimeError(
                            "AI caption batch worker terminated unexpectedly"
                            + (f" (exit code {exit_code})." if exit_code is not None else ".")
                        )
                    continue

                try:
                    message = connection.recv()
                except (EOFError, OSError) as exc:
                    exit_code = process.exitcode
                    raise RuntimeError(
                        "AI caption batch worker disconnected unexpectedly"
                        + (f" (exit code {exit_code})." if exit_code is not None else ".")
                    ) from exc

                kind = message[0]
                if kind == "status":
                    self.phase.emit(str(message[2]), float(message[4]))
                elif kind == "result":
                    _, _, path_text, caption, _ = message
                    completed += 1
                    results[path_text] = caption
                    self.progress.emit(completed, total, Path(path_text).name, caption)
                elif kind == "error":
                    _, _, path_text, _, error_text = message
                    completed += 1
                    failures.append(f"{Path(path_text).name}: {error_text}")
                    self.progress.emit(completed, total, Path(path_text).name, f"FAILED: {error_text}")
                elif kind == "fatal":
                    raise RuntimeError(message[4] or "AI caption batch worker failed during initialization")
                elif kind == "finished":
                    break

            self._stop_process()
            self.finished.emit({"results": results, "failures": failures, "cancelled": cancelled, "total": total})
        except Exception as exc:
            self._stop_process()
            if self.cancel_requested:
                self.finished.emit({"results": results, "failures": failures, "cancelled": True, "total": total})
            else:
                self.failed.emit(str(exc))
