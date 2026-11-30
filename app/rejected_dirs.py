"""Rejected directories (2.14.21): a whole folder can be left out of the exported dataset.

A rejected directory is stored in the ``rejected_dirs`` list of the ``.dataset_studio/fix_marks.json`` of the folder that is
open, as a path RELATIVE to that folder (posix style, ``"extras/old"``). The ZIP export skips the whole sub-tree. The worker also
honours the Reject marks of single images inside sub-folders (their own ``fix_marks.json``), which the export used to ignore.
No Qt here, so it is cheap and easy to test.
"""
from __future__ import annotations

import json
from pathlib import Path


def key_for(base, path):
    """Relative posix key of ``path`` under ``base``, or ``None`` (outside ``base``, or ``base`` itself)."""
    try:
        rel = Path(path).resolve().relative_to(Path(base).resolve())
    except (ValueError, OSError):
        return None
    text = rel.as_posix()
    return None if text in ("", ".") else text


def covered(keys, rel) -> bool:
    """True when ``rel`` is one of ``keys`` or lies below one of them."""
    return any(rel == k or rel.startswith(k + "/") for k in keys)


def clean(keys) -> set:
    """Valid, tidy keys only (no empty, absolute or ``..`` entries)."""
    result = set()
    for key in keys or ():
        text = str(key).strip().replace("\\", "/").strip("/")
        if text and not text.startswith("..") and "/../" not in f"/{text}/" and not Path(text).is_absolute():
            result.add(text)
    return result


def add(keys, new_keys) -> set:
    """``keys`` plus ``new_keys``; entries below a newly rejected folder are dropped (the parent covers them)."""
    result = set(keys) | set(new_keys)
    return {k for k in result if not any(k != other and k.startswith(other + "/") for other in result)}


def remove(keys, old_keys) -> set:
    return set(keys) - set(old_keys)


def rejected_names_in(directory) -> set:
    """File names (image and its caption .txt) that a folder's own fix_marks.json rejects. Unreadable file: nothing rejected."""
    path = Path(directory) / ".dataset_studio" / "fix_marks.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return set()
    images = data.get("images", {}) if isinstance(data, dict) else {}
    names = set()
    if isinstance(images, dict):
        for name, entry in images.items():
            if isinstance(entry, dict) and entry.get("rejected"):
                names.add(str(name))
                names.add(Path(str(name)).with_suffix(".txt").name)
    return names
