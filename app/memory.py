"""Give freed heap memory back to the OS (glibc only).

glibc's allocator keeps memory that Python/Qt have already freed, so after a
large dialog (Browse, Tag Manager, ...) closes the process RSS can stay
hundreds of MB above what is actually in use. ``malloc_trim(0)`` returns
those free pages. Everything here is best-effort: it is a no-op where
``malloc_trim`` does not exist (musl, macOS, Windows) and never raises.

Environment variables:
    DATASET_STUDIO_NO_MALLOC_TRIM=1   disable trimming entirely
    DATASET_STUDIO_DEBUG_MEMORY=1     log RSS before/after each trim to stderr,
                                      plus a "detail" line that splits RSS into
                                      anonymous / file-backed / shared memory,
                                      glibc heap in-use vs free vs mmapped,
                                      thread count, heavy libraries loaded, and
                                      app cache sizes
"""
from __future__ import annotations

import ctypes
import os
import sys

from . import diagnostics

_TRIM_DELAY_MS = 1500
_malloc_trim = None
_malloc_trim_resolved = False
_timer = None
_pending_reason = ""
_reporters = {}
_HEAVY_MODULES = ("torch", "transformers", "tokenizers", "huggingface_hub",
                  "onnxruntime", "cv2", "numpy", "PIL")


def _disabled() -> bool:
    return os.environ.get("DATASET_STUDIO_NO_MALLOC_TRIM") == "1"


def _stderr_debug() -> bool:
    return os.environ.get("DATASET_STUDIO_DEBUG_MEMORY") == "1"


def _debug() -> bool:
    """Measure when printing to stderr was asked for or diagnostic logging is on."""
    return _stderr_debug() or diagnostics.is_enabled()


def _emit(message: str) -> None:
    diagnostics.log.info("memory: %s", message)
    if _stderr_debug():
        print(message, file=sys.stderr, flush=True)


def _resolve_malloc_trim():
    global _malloc_trim, _malloc_trim_resolved
    if _malloc_trim_resolved:
        return _malloc_trim
    _malloc_trim_resolved = True
    if not sys.platform.startswith("linux"):
        return None
    try:
        func = ctypes.CDLL("libc.so.6").malloc_trim
        func.argtypes = [ctypes.c_size_t]
        func.restype = ctypes.c_int
        _malloc_trim = func
    except (OSError, AttributeError):
        _malloc_trim = None
    return _malloc_trim


def current_rss_mb():
    """Resident set size in MB from /proc, or None where unavailable."""
    try:
        with open("/proc/self/statm", "rb") as handle:
            resident_pages = int(handle.read().split()[1])
        return resident_pages * os.sysconf("SC_PAGE_SIZE") / (1024 * 1024)
    except (OSError, ValueError, IndexError):
        return None


def loaded_heavy_modules() -> str:
    """Names of the big libraries this process has imported (``-`` when none). Used by the heartbeat."""
    return ",".join(name for name in _HEAVY_MODULES if name in sys.modules) or "-"


def register_reporter(name: str, func) -> None:
    """Register ``func() -> str`` whose text is appended to the debug detail line."""
    _reporters[name] = func


class _MallInfo2(ctypes.Structure):
    _fields_ = [(n, ctypes.c_size_t) for n in (
        "arena", "ordblks", "smblks", "hblks", "hblkhd",
        "usmblks", "fsmblks", "uordblks", "fordblks", "keepcost")]


def _read_smaps_rollup_mb() -> dict:
    wanted = {"Rss": "rss", "Pss_Anon": "anon", "Pss_File": "file", "Pss_Shmem": "shmem"}
    out = {}
    try:
        with open("/proc/self/smaps_rollup", "r", encoding="ascii", errors="replace") as handle:
            for line in handle:
                key, _, rest = line.partition(":")
                if key in wanted:
                    out[wanted[key]] = int(rest.split()[0]) / 1024
    except (OSError, ValueError, IndexError):
        pass
    return out


def _heap_mb() -> dict:
    """glibc heap accounting (all arenas): in-use, free-but-retained, mmapped."""
    try:
        func = ctypes.CDLL("libc.so.6").mallinfo2
        func.restype = _MallInfo2
        info = func()
        mb = 1024 * 1024
        return {"heap_in_use": info.uordblks / mb, "heap_free": info.fordblks / mb,
                "heap_mmapped": info.hblkhd / mb}
    except (OSError, AttributeError, ValueError):
        return {}


def memory_breakdown() -> str:
    """One line describing where this process's memory is. Never raises."""
    try:
        parts = []
        rollup = _read_smaps_rollup_mb()
        if rollup:
            parts.append("rss=%.0f anon=%.0f file=%.0f shmem=%.0f MB" % (
                rollup.get("rss", 0), rollup.get("anon", 0),
                rollup.get("file", 0), rollup.get("shmem", 0)))
        heap = _heap_mb()
        if heap:
            parts.append("heap in-use=%.0f free=%.0f mmapped=%.0f MB" % (
                heap["heap_in_use"], heap["heap_free"], heap["heap_mmapped"]))
        try:
            with open("/proc/self/status", "r", encoding="ascii", errors="replace") as handle:
                for line in handle:
                    if line.startswith("Threads:"):
                        parts.append("threads=" + line.split()[1])
                        break
        except OSError:
            pass
        loaded = [name for name in _HEAVY_MODULES if name in sys.modules]
        parts.append("loaded=" + (",".join(loaded) or "-"))
        for name, func in list(_reporters.items()):
            try:
                text = func()
            except Exception:
                continue
            if text:
                parts.append(f"{name}: {text}")
        return " | ".join(parts)
    except Exception:
        return ""


def log_snapshot(reason: str = "") -> None:
    """Debug-only: print the detail line without trimming (e.g. a startup baseline)."""
    try:
        if not _debug():
            return
        label = f" ({reason})" if reason else ""
        _emit(f"[dataset-studio memory detail]{label} {memory_breakdown()}")
    except Exception:
        return


def trim_free_memory(reason: str = "") -> bool:
    """Call ``malloc_trim(0)``. Returns True if a trim was performed."""
    try:
        if _disabled():
            return False
        func = _resolve_malloc_trim()
        if func is None:
            return False
        before = current_rss_mb() if _debug() else None
        detail = memory_breakdown() if _debug() else ""
        func(0)
        if before is not None:
            after = current_rss_mb()
            label = f" ({reason})" if reason else ""
            _emit(
                f"[dataset-studio memory]{label} RSS {before:.0f} MB -> "
                f"{(after if after is not None else float('nan')):.0f} MB"
            )
            if detail:
                _emit(f"[dataset-studio memory detail]{label} {detail}")
        return True
    except Exception:  # best-effort: never let a trim break the app
        return False


def _fire_pending():
    trim_free_memory(_pending_reason)


def trim_free_memory_soon(reason: str = "") -> None:
    """Debounced trim, ~1.5 s later, so a closing dialog's teardown finishes first."""
    global _timer, _pending_reason
    try:
        if _disabled() or _resolve_malloc_trim() is None:
            return
        from PySide6.QtCore import QCoreApplication, QTimer
        from shiboken6 import isValid as shiboken_is_valid
        app = QCoreApplication.instance()
        if app is None:
            return
        _pending_reason = reason
        # Parented to the application so it dies with it; a timer left over
        # from a previous (destroyed) QApplication is rebuilt, not reused.
        if _timer is None or not shiboken_is_valid(_timer) or _timer.parent() is not app:
            _timer = QTimer(app)
            _timer.setSingleShot(True)
            _timer.timeout.connect(_fire_pending)
        _timer.start(_TRIM_DELAY_MS)
    except Exception:
        return
