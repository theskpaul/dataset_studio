from __future__ import annotations

import os
import tempfile
import time
from pathlib import Path

from .diagnostics import log


# The process umask, read once at import (the only way to read it is to set it, which is not thread-safe later).
_UMASK = os.umask(0)
os.umask(_UMASK)


def _apply_target_mode(temp_path, target) -> None:
    """Give the temporary file the mode the final file should have.

    ``tempfile.mkstemp`` creates files with mode 0600. Without this every saved caption / CSV / JSON file
    turned private (unreadable for another user, a container or a training job running as someone else)
    after its first save. An existing file keeps its permission bits; a new file gets the normal 0666 & ~umask.
    """
    try:
        mode = os.stat(target).st_mode & 0o7777
    except OSError:
        mode = 0o666 & ~_UMASK
    try:
        os.chmod(temp_path, mode)
    except OSError:
        pass


def _already_has_content(path: Path, content: str, encoding: str) -> bool:
    try:
        encoded = content.encode(encoding)
        if path.stat().st_size != len(encoded):
            return False
        return path.read_bytes() == encoded
    except (OSError, UnicodeError):
        return False


def atomic_write_text(path: Path, content: str, *, encoding: str = "utf-8", skip_if_unchanged: bool = False) -> None:
    """Replace a text file atomically and durably when the platform permits it.

    With ``skip_if_unchanged`` the write (temp file, two fsyncs, rename) is
    skipped when the file already holds exactly ``content``.
    """
    path = Path(path)
    if skip_if_unchanged and _already_has_content(path, content, encoding):
        log.info("file: unchanged, write skipped %s", path)
        return
    started = time.perf_counter()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent), text=True)
    temp_path = Path(temp_name)
    try:
        with os.fdopen(fd, "w", encoding=encoding, newline="") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        _apply_target_mode(temp_path, path)
        os.replace(temp_path, path)
        log.info("file: wrote %s (%d chars, %.1f ms)", path, len(content), (time.perf_counter() - started) * 1000.0)
        try:
            dir_fd = os.open(path.parent, os.O_RDONLY)
        except OSError:
            dir_fd = None
        if dir_fd is not None:
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
    except BaseException:
        try:
            temp_path.unlink()
        except OSError:
            pass
        raise


def atomic_write_bytes(path: Path, data: bytes) -> None:
    """Replace a binary file atomically (temp file in the same folder, fsync, rename)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    temp_path = Path(temp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        _apply_target_mode(temp_path, path)
        os.replace(temp_path, path)
    except BaseException:
        try:
            temp_path.unlink()
        except OSError:
            pass
        raise
