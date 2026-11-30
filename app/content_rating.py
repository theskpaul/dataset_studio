from __future__ import annotations

import hashlib
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from .content_rating_process import start_content_rating_process
from .workers.stoppable import terminate

VALID_RATINGS = {"safe", "suggestive", "explicit"}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class ContentRatingWorker(QObject):
    progress = Signal(int, int, str, str)
    phase = Signal(str, float)           # (text, fraction) while the model is checked, downloaded or loaded; fraction < 0 = unknown
    rated = Signal(str, str, float)
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, pairs, known_ratings, model_name, general_threshold, character_threshold, force_all=False):
        super().__init__()
        self.pairs = list(pairs)
        self.known_ratings = dict(known_ratings)
        self.model_name = model_name
        self.general_threshold = general_threshold
        self.character_threshold = character_threshold
        self.force_all = force_all
        self.cancel_requested = False
        self._process = None
        self._connection = None

    def request_cancel(self):
        self.cancel_requested = True
        # A native inference call cannot be safely interrupted from Python.
        # Terminating the isolated subprocess is safe for the Qt process and
        # guarantees that cancellation cannot leave ONNX Runtime behind.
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
        try:
            unique = {}
            total = len(self.pairs)
            for index, pair in enumerate(self.pairs, 1):
                if self.cancel_requested:
                    self.finished.emit({"cancelled": True, "processed": index - 1, "total": total})
                    return
                digest = sha256_file(pair.image_path)
                unique.setdefault(digest, []).append(pair)
                self.progress.emit(index, total, pair.image_path.name, "Hashing")

            processed = 0
            newly_rated = 0
            failures = []
            pending = []

            for digest, pairs in unique.items():
                if self.cancel_requested:
                    self.finished.emit({"cancelled": True, "processed": processed, "total": total, "newly_rated": newly_rated, "failures": failures})
                    return
                stored = self.known_ratings.get(digest)
                if stored and not self.force_all:
                    try:
                        rating = str(stored.get("rating", "unknown"))
                        confidence = float(stored.get("confidence", 0.0))
                        if rating not in VALID_RATINGS:
                            raise ValueError("invalid stored rating")
                    except (TypeError, ValueError):
                        rating = "unknown"
                        confidence = 0.0
                    if rating != "unknown":
                        for pair in pairs:
                            processed += 1
                            self.rated.emit(str(pair.image_path), rating, confidence)
                            self.progress.emit(processed, total, pair.image_path.name, f"{rating} ({confidence:.1%})")
                        continue
                pending.append((digest, pairs))

            if not pending:
                self.finished.emit({"cancelled": False, "processed": processed, "total": total, "newly_rated": newly_rated, "failures": failures})
                return

            self.phase.emit("Starting the rating worker…", -1.0)
            inference_paths = [pairs[0].image_path for _, pairs in pending]
            digest_by_path = {str(pairs[0].image_path): (digest, pairs) for digest, pairs in pending}
            self._process, self._connection = start_content_rating_process(
                inference_paths,
                self.model_name,
                self.general_threshold,
                self.character_threshold,
            )

            completed_inference = 0
            expected = len(inference_paths)
            while completed_inference < expected:
                if self.cancel_requested:
                    self._stop_process()
                    self.finished.emit({"cancelled": True, "processed": processed, "total": total, "newly_rated": newly_rated, "failures": failures})
                    return

                connection = self._connection
                process = self._process
                if connection is None or process is None:
                    raise RuntimeError("WD14 worker process was not started")

                if not connection.poll(0.2):
                    if not process.is_alive():
                        exit_code = process.exitcode
                        raise RuntimeError(
                            "WD14 worker process terminated unexpectedly"
                            + (f" (exit code {exit_code})." if exit_code is not None else ".")
                        )
                    continue

                try:
                    message = connection.recv()
                except (EOFError, OSError) as exc:
                    exit_code = process.exitcode
                    raise RuntimeError(
                        "WD14 worker process disconnected unexpectedly"
                        + (f" (exit code {exit_code})." if exit_code is not None else ".")
                    ) from exc

                kind = message[0]
                if kind == "status":
                    self.phase.emit(str(message[2]), float(message[4]))
                elif kind == "result":
                    _, _, path_text, rating, confidence, _ = message
                    if rating not in VALID_RATINGS:
                        failures.append(f"{Path(path_text).name}: Invalid rating returned: {rating}")
                        completed_inference += 1
                        digest, pairs = digest_by_path[path_text]
                        for pair in pairs:
                            processed += 1
                            self.progress.emit(processed, total, pair.image_path.name, "FAILED: invalid rating")
                        continue
                    completed_inference += 1
                    newly_rated += 1
                    digest, pairs = digest_by_path[path_text]
                    for pair in pairs:
                        processed += 1
                        self.rated.emit(str(pair.image_path), rating, float(confidence))
                        self.progress.emit(processed, total, pair.image_path.name, f"{rating} ({float(confidence):.1%})")
                elif kind == "error":
                    _, _, path_text, _, _, message_text = message
                    completed_inference += 1
                    failures.append(f"{Path(path_text).name}: {message_text}")
                    _, pairs = digest_by_path[path_text]
                    for pair in pairs:
                        processed += 1
                        self.progress.emit(processed, total, pair.image_path.name, f"FAILED: {message_text}")
                elif kind == "fatal":
                    raise RuntimeError(message[5] or "WD14 worker failed during initialization")
                elif kind == "finished":
                    break

            self._stop_process()
            self.finished.emit({"cancelled": False, "processed": processed, "total": total, "newly_rated": newly_rated, "failures": failures})
        except Exception as exc:
            self._stop_process()
            if self.cancel_requested:
                self.finished.emit({"cancelled": True, "processed": 0, "total": len(self.pairs), "failures": []})
            else:
                self.failed.emit(str(exc))
