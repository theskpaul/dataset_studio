"""Captions written *before* their image exists ("pending captions").

They live in ``<dataset>/.dataset_studio/pending_captions.json`` (atomic writes) keyed by the file
stem the image will have. When an image with that stem is imported - or, with automatic numbering on,
when the next free number is handed out - the caption is moved onto it and removed from the list.
Keeping them out of the folder as loose ``.txt`` files means they work the same in ``.txt`` and CSV
caption mode and never show up as stray files.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from .core import natural_sort_key
from .persistence import atomic_write_text

PENDING_DIR = ".dataset_studio"
PENDING_FILE = "pending_captions.json"
SCHEMA = "dataset-studio.pending-captions"
_BAD_STEM = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def clean_stem(value):
    """A safe file stem from user input, or ``""`` when nothing usable is left."""
    stem = _BAD_STEM.sub("_", str(value).strip()).strip(". ")
    return stem


class PendingCaptions:
    def __init__(self, directory):
        self.path = Path(directory) / PENDING_DIR / PENDING_FILE
        self._data = None

    # -- storage -------------------------------------------------------------------------------
    def _load(self):
        if self._data is None:
            self._data = {}
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                captions = raw.get("captions") if isinstance(raw, dict) else None
                if isinstance(captions, dict):
                    self._data = {str(k): str(v) for k, v in captions.items() if clean_stem(k)}
            except (OSError, UnicodeError, ValueError):
                pass              # missing or malformed: start empty, never crash
        return self._data

    def _save(self):
        data = self._load()
        if not data:
            try:
                self.path.unlink(missing_ok=True)
            except OSError:
                pass
            return
        payload = {"schema": SCHEMA, "version": 1, "captions": dict(sorted(data.items()))}
        atomic_write_text(self.path, json.dumps(payload, indent=2, ensure_ascii=False))

    # -- queries -------------------------------------------------------------------------------
    def items(self):
        """``[(stem, text)]`` in natural order."""
        return sorted(self._load().items(), key=lambda item: natural_sort_key(item[0]))

    def get(self, stem):
        return self._load().get(stem)

    def __len__(self):
        return len(self._load())

    def numeric_stems(self):
        return sorted((int(stem) for stem in self._load() if stem.isdigit()))

    def next_free_number(self, highest_image_number):
        """The number a new pending caption should get: after every image and every pending number."""
        highest = max([int(highest_image_number)] + self.numeric_stems())
        return highest + 1

    # -- changes -------------------------------------------------------------------------------
    def set(self, stem, text):
        stem = clean_stem(stem)
        if not stem:
            raise ValueError("The name cannot be empty.")
        self._load()[stem] = str(text)
        self._save()
        return stem

    def remove(self, stem):
        removed = self._load().pop(stem, None)
        if removed is not None:
            self._save()
        return removed

    def rename(self, old, new):
        new = clean_stem(new)
        if not new:
            raise ValueError("The name cannot be empty.")
        data = self._load()
        if new != old and new in data:
            raise ValueError(f"A caption named '{new}' is already waiting.")
        if old in data:
            data[new] = data.pop(old)
            self._save()
        return new
