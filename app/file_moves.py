"""All-or-nothing renames of many files at once (cycle-safe), used by rename, undo and redo."""
from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path


def rename_many(moves):
    """Rename every ``(source, destination)`` pair, or none of them.

    Sources are first moved to a staging folder next to them, then to their final names, so
    cycles (A to B while B to A) work. A destination that exists and is not itself being moved
    is refused; nothing is ever overwritten. On any failure everything is put back.
    """
    moves = [(Path(a), Path(b)) for a, b in moves if Path(a) != Path(b)]
    if not moves:
        return
    sources = {a for a, _ in moves}
    for source, destination in moves:
        if not source.exists():
            raise FileNotFoundError(f"{source.name} is no longer there")
        if destination.exists() and destination not in sources:
            raise FileExistsError(f"{destination.name} already exists")
    staging = Path(tempfile.mkdtemp(prefix=".dataset_studio_rename_", dir=str(moves[0][0].parent)))
    staged, committed = [], []
    try:
        for number, (source, destination) in enumerate(moves):
            temp = staging / f"{number}{source.suffix}"
            os.rename(source, temp)
            staged.append((source, temp))
        for (source, destination), (_s, temp) in zip(moves, staged):
            os.rename(temp, destination)
            committed.append((source, destination))
    except BaseException:
        for source, destination in reversed(committed):
            try:
                os.rename(destination, source)
            except OSError:
                pass
        for source, temp in staged:
            try:
                if temp.exists() and not source.exists():
                    os.rename(temp, source)
            except OSError:
                pass
        raise
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def filename_problem(name: str):
    """Why ``name`` cannot be used as a plain file name inside a folder, or ``None`` when it can.

    A name with a path separator or ``..`` would move the file out of its folder (rename) or make ``Path.with_name`` raise
    (batch rename); a name longer than the file system allows would fail half-way through a batch.
    """
    if not name or not name.strip():
        return "the name is empty"
    if name in (".", ".."):
        return f'"{name}" is not a file name'
    if "/" in name or "\\" in name:
        return "a file name cannot contain / or \\"
    if "\x00" in name:
        return "a file name cannot contain a null character"
    if len(name.encode("utf-8", "surrogateescape")) > 255:
        return "the name is longer than 255 bytes"
    return None
