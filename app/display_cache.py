"""Decoded-image cache with background neighbour prefetch for the main viewer.

Selecting an image used to decode it from disk on the GUI thread every time
(about 130 ms for an ordinary 7 MB photo), including when the user stepped back
to an image they had just seen. ``DisplayImageCache`` keeps recently displayed
images already scaled to the viewer size and decodes the neighbours the user is
likely to open next on a small background pool.

Design notes
- One entry per path. An entry is only valid for the file's current
  ``(mtime_ns, size)`` and the viewer target size, so mirroring, cropping,
  scaling or an external edit can never show a stale image.
- Only the GUI thread touches the cache; background tasks decode with their own
  ``QImageReader`` and hand the result back through a queued signal.
- ``clear()`` bumps a generation counter, so results that were in flight when
  the directory changed are discarded on arrival.
"""
from __future__ import annotations

import os
import sys
import time
from collections import OrderedDict
from typing import NamedTuple

from PySide6.QtCore import QObject, QRunnable, QSize, QThread, QThreadPool, Signal
from PySide6.QtGui import QImage, QImageReader

DEFAULT_MAX_BYTES = 96 * 1024 * 1024
DEBUG_ENV = "DATASET_STUDIO_DEBUG_DISPLAY_CACHE"
THREADS_ENV = "DATASET_STUDIO_PREFETCH_THREADS"


def default_prefetch_threads() -> int:
    """One background decoder, none on a single-core machine.

    A second decoder would compete with the GUI thread on small CPUs, and on one
    core even a single background decode slows down the selection the user is
    waiting for. ``DATASET_STUDIO_PREFETCH_THREADS`` overrides (0 disables).
    """
    override = os.environ.get(THREADS_ENV)
    if override is not None:
        try:
            return max(0, int(override))
        except ValueError:
            pass
    return 1 if QThread.idealThreadCount() >= 2 else 0


class DisplayImage(NamedTuple):
    """A viewer-sized image plus the source file's real pixel dimensions."""

    image: QImage
    width: int
    height: int


def read_scaled_image(path, target: QSize) -> DisplayImage:
    """Decode ``path`` scaled down to fit ``target`` (never upscaled)."""
    reader = QImageReader(str(path))
    source_size = reader.size()
    if not source_size.isValid():
        image = reader.read()
        return DisplayImage(image, image.width(), image.height())
    scale = min(1.0, target.width() / source_size.width(), target.height() / source_size.height())
    reader.setScaledSize(QSize(
        max(1, round(source_size.width() * scale)),
        max(1, round(source_size.height() * scale)),
    ))
    return DisplayImage(reader.read(), source_size.width(), source_size.height())


def _file_key(path):
    try:
        stat = os.stat(path)
    except OSError:
        return None
    return (stat.st_mtime_ns, stat.st_size)


class _Signals(QObject):
    loaded = Signal(str, object, object, object, int)  # path, file key, target, DisplayImage, generation


class _PrefetchTask(QRunnable):
    def __init__(self, path, file_key, target, generation, state, signals):
        super().__init__()
        self.path = path
        self.file_key = file_key
        self.target = target
        self.generation = generation
        self.state = state
        self.signals = signals

    def run(self):
        if self.state["generation"] != self.generation:
            return  # superseded before it started
        try:
            result = read_scaled_image(self.path, self.target)
        except Exception:
            return
        if result.image.isNull():
            return
        self.signals.loaded.emit(self.path, self.file_key, self.target, result, self.generation)


class DisplayImageCache(QObject):
    def __init__(self, parent=None, max_bytes: int = DEFAULT_MAX_BYTES, threads: int | None = None):
        super().__init__(parent)
        self.max_bytes = int(max_bytes)
        self.threads = default_prefetch_threads() if threads is None else max(0, int(threads))
        self.stats = {"hits": 0, "misses": 0, "prefetched": 0, "sync_decode_ms": 0.0}
        self._debug = bool(os.environ.get(DEBUG_ENV))
        self._entries: OrderedDict[str, tuple] = OrderedDict()  # path -> (file_key, (w, h), DisplayImage)
        self._bytes = 0
        self._inflight: set[tuple] = set()
        self._state = {"generation": 0}
        self._signals = _Signals(self)
        self._signals.loaded.connect(self._on_loaded)
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(max(1, self.threads))
        if hasattr(self._pool, "setThreadPriority"):
            self._pool.setThreadPriority(QThread.LowPriority)

    # ---- lookup -------------------------------------------------------
    @staticmethod
    def _target_key(target: QSize):
        return (target.width(), target.height())

    def get(self, path, target: QSize):
        """Return the cached ``DisplayImage`` if it is still valid, else ``None``."""
        path = str(path)
        entry = self._entries.get(path)
        if entry is None:
            return None
        file_key, target_key, value = entry
        if target_key != self._target_key(target) or file_key != _file_key(path):
            self._drop(path)
            return None
        self._entries.move_to_end(path)
        return value

    def read(self, path, target: QSize) -> DisplayImage:
        """Cached image, decoding on the calling thread on a miss."""
        cached = self.get(path, target)
        if cached is not None:
            self.stats["hits"] += 1
            self._log("hit ", path)
            return cached
        file_key = _file_key(path)
        started = time.perf_counter()
        result = read_scaled_image(path, target)
        elapsed = (time.perf_counter() - started) * 1000
        self.stats["misses"] += 1
        self.stats["sync_decode_ms"] += elapsed
        self._log(f"MISS {elapsed:6.1f} ms", path)
        if file_key is not None and not result.image.isNull():
            self._store(str(path), file_key, target, result)
        return result

    # ---- prefetch -----------------------------------------------------
    def prefetch(self, paths, target: QSize):
        """Queue background decodes, first path highest priority.

        Anything queued by an earlier call that has not started yet is dropped,
        so holding an arrow key keeps the workers on the images that matter now.
        """
        if self.threads <= 0:
            return
        self._pool.clear()
        paths = [str(p) for p in paths]
        for rank, path in enumerate(paths):
            file_key = _file_key(path)
            if file_key is None:
                continue
            entry = self._entries.get(path)
            if entry is not None and entry[0] == file_key and entry[1] == self._target_key(target):
                continue
            marker = (path, file_key, self._target_key(target))
            if marker in self._inflight:
                continue
            self._inflight.add(marker)
            task = _PrefetchTask(path, file_key, QSize(target), self._state["generation"], self._state, self._signals)
            self._pool.start(task, len(paths) - rank)

    def _on_loaded(self, path, file_key, target, result, generation):
        self._inflight.discard((path, file_key, self._target_key(target)))
        if generation != self._state["generation"]:
            return
        if _file_key(path) != file_key:
            return  # the file changed while it was decoding
        self.stats["prefetched"] += 1
        self._store(path, file_key, target, result)

    def _log(self, message, path):
        if self._debug:
            print(f"[display-cache] {message} {os.path.basename(str(path))} "
                  f"(entries={len(self._entries)}, {self._bytes // 1048576} MB, threads={self.threads})",
                  file=sys.stderr, flush=True)

    # ---- bookkeeping --------------------------------------------------
    def _store(self, path, file_key, target, result: DisplayImage):
        self._drop(path)
        self._entries[path] = (file_key, self._target_key(target), result)
        self._bytes += result.image.sizeInBytes()
        while self._bytes > self.max_bytes and len(self._entries) > 1:
            oldest = next(iter(self._entries))
            if oldest == path:
                break
            self._drop(oldest)

    def _drop(self, path):
        entry = self._entries.pop(path, None)
        if entry is not None:
            self._bytes -= entry[2].image.sizeInBytes()

    def discard(self, path):
        self._drop(str(path))

    def clear(self):
        """Forget everything, including work that is queued or in flight."""
        self._state["generation"] += 1
        self._pool.clear()
        self._entries.clear()
        self._inflight.clear()
        self._bytes = 0

    # ---- introspection (tests / diagnostics) --------------------------
    def __len__(self):
        return len(self._entries)

    def __contains__(self, path):
        return str(path) in self._entries

    @property
    def size_bytes(self):
        return self._bytes

    def wait_for_idle(self, timeout_ms: int = 5000) -> bool:
        return self._pool.waitForDone(timeout_ms)
