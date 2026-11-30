"""Counts for a folder *and everything under it* (so sub-folders count as part of the tree)."""
from __future__ import annotations

import csv
import os
from dataclasses import dataclass

from .core import IMAGE_EXTENSIONS

RESERVED_NAMES = {".dataset_studio", "__pycache__"}
_FILENAME_FIELDS = ("filename", "image", "file", "name")
_CAPTION_FIELDS = ("caption", "text", "prompt")


@dataclass(frozen=True)
class TreeCounts:
    images: int            # images in this folder and all folders below it
    captions: int          # of those, how many have a caption
    folders: int           # folders below this one (not counting it)
    direct_images: int     # images directly in this folder only


def _csv_captioned_names(path, image_names):
    """Image names with a non-empty caption in a ``captions.csv`` (``None`` if unusable)."""
    try:
        with open(path, "r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            fields = {f.strip().lower(): f for f in (reader.fieldnames or []) if f}
            name_field = next((fields[k] for k in _FILENAME_FIELDS if k in fields), None)
            text_field = next((fields[k] for k in _CAPTION_FIELDS if k in fields), None)
            if not name_field or not text_field:
                return None
            return {(row.get(name_field) or "").strip() for row in reader if (row.get(text_field) or "").strip()} & image_names
    except (OSError, UnicodeError, csv.Error):
        return None


def folder_counts(directory):
    """``(images, captioned_images, subfolder_names)`` for one folder only. A local captions.csv wins."""
    images, texts, subfolders, has_csv = set(), set(), [], False
    with os.scandir(directory) as entries:
        for entry in entries:
            name = entry.name
            try:
                if entry.is_symlink():
                    continue
                if entry.is_dir():
                    if not name.startswith(".") and name not in RESERVED_NAMES:
                        subfolders.append(entry.path)
                elif entry.is_file():
                    stem, suffix = os.path.splitext(name)
                    if suffix.lower() in IMAGE_EXTENSIONS:
                        images.add(name)
                    elif suffix == ".txt":
                        texts.add(stem)
                    elif name == "captions.csv":
                        has_csv = True
            except OSError:
                continue
    captioned = None
    if has_csv:
        captioned = _csv_captioned_names(os.path.join(directory, "captions.csv"), images)
    if captioned is None:
        captioned = {name for name in images if os.path.splitext(name)[0] in texts}
    return len(images), len(captioned), subfolders


def tree_counts(directory, cancel_event=None):
    """Walk ``directory`` without following symlinks or entering hidden/reserved folders.

    Returns ``None`` if ``cancel_event`` was set. Unreadable folders count as empty.
    """
    try:
        direct, direct_captions, children = folder_counts(directory)
    except OSError:
        return TreeCounts(0, 0, 0, 0)
    images, captions, folders = direct, direct_captions, 0
    stack = list(children)
    while stack:
        if cancel_event is not None and cancel_event.is_set():
            return None
        current = stack.pop()
        folders += 1
        try:
            count, captioned, children = folder_counts(current)
        except OSError:
            continue
        images += count
        captions += captioned
        stack.extend(children)
    return TreeCounts(images, captions, folders, direct)
