"""Final flush: remove every trace the app made, except the dataset itself.

What it touches (and only this):
  * the settings file (recent folders, last session, shortcuts, appearance, every option),
  * the log files in ``<app data>/logs``,
  * other app data next to the models (anything in the app data folder except ``models`` and ``logs``),
  * OPTIONAL, off by default: the hidden ``.dataset_studio`` folders INSIDE your datasets (content-rating
    registry, undo / image history, embeddings cache, pending captions, marks, crop settings).

It never touches images, captions or the downloaded AI models. Every path is checked again right before it is
removed (``_is_removable``). ``execute(..., dry_run=True)`` lists what would go and changes nothing.

The real removal runs after the main window has closed (see ``main.py``), so nothing is written back afterwards.
"""
from __future__ import annotations

import shutil
from dataclasses import dataclass, field
from pathlib import Path

DATASET_META_DIR = ".dataset_studio"
KEEP_IN_APP_DATA = {"models", "logs"}


@dataclass
class Entry:
    key: str                       # "settings", "logs", "app_data", "dataset_meta"
    label: str
    paths: list = field(default_factory=list)
    size: int = 0
    default_on: bool = True
    detail: str = ""


def _size(path: Path) -> int:
    try:
        if path.is_symlink():
            return 0
        if path.is_file():
            return path.stat().st_size
        return sum(p.stat().st_size for p in path.rglob("*") if p.is_file() and not p.is_symlink())
    except OSError:
        return 0


def human(size: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size} B"


def known_dataset_folders(settings, current=None) -> list:
    """Dataset folders the app has seen: recent folders, the last session folder, the open one."""
    folders = []
    recent = settings.value("history/directories", [], type=list) or []
    for item in list(recent) + [settings.value("session/root", ""), settings.value("session/directory", ""), current or ""]:
        text = str(item or "").strip()
        if text and text not in folders and Path(text).is_dir():
            folders.append(text)
    return folders


def plan(settings, settings_file: str, app_data_dir, log_dir, current_dataset=None) -> list:
    """Build the list shown in the summary window."""
    entries = []
    keys = list(settings.allKeys()) if hasattr(settings, "allKeys") else []
    shortcuts = sum(1 for key in keys if key.startswith("shortcuts/"))
    recent = len(settings.value("history/directories", [], type=list) or [])
    sfile = Path(settings_file)
    entries.append(Entry("settings", "Settings file", [sfile] if sfile.exists() else [], _size(sfile) if sfile.exists() else 0, True,
                         f"{len(keys)} saved values, among them {recent} recent folders, the last session, {shortcuts} shortcut entries, appearance"))
    logs = Path(log_dir)
    log_files = [p for p in logs.glob("*") if p.is_file()] if logs.is_dir() else []
    entries.append(Entry("logs", "Log files", log_files, sum(_size(p) for p in log_files), True, f"{len(log_files)} file(s) in {logs}"))
    data = Path(app_data_dir)
    other = [p for p in data.glob("*") if p.name not in KEEP_IN_APP_DATA] if data.is_dir() else []
    entries.append(Entry("app_data", "Other app data (caches)", other, sum(_size(p) for p in other), True,
                         f"{len(other)} item(s) next to the models; the AI models themselves are kept"))
    metas = [Path(folder) / DATASET_META_DIR for folder in known_dataset_folders(settings, current_dataset)]
    metas = [p for p in metas if p.is_dir() and not p.is_symlink()]
    entries.append(Entry("dataset_meta", "Hidden .dataset_studio folders inside your datasets", metas, sum(_size(p) for p in metas), False,
                         f"{len(metas)} folder(s): content-rating registry, undo/image history, embeddings cache, pending captions, marks. "
                         "They sit inside your dataset, so this is off unless you tick it. Images and captions are never touched"))
    return entries


def _is_removable(entry_key: str, path: Path, settings_file, app_data_dir, log_dir) -> bool:
    try:
        path = Path(path)
        if entry_key == "settings":
            return path == Path(settings_file)
        if entry_key == "logs":
            return path.parent == Path(log_dir)
        if entry_key == "app_data":
            return path.parent == Path(app_data_dir) and path.name not in KEEP_IN_APP_DATA
        if entry_key == "dataset_meta":
            return path.name == DATASET_META_DIR and path.is_dir() and not path.is_symlink()
    except OSError:
        return False
    return False


def execute(entries, selected, settings_file, app_data_dir, log_dir, dry_run=False) -> list:
    """Remove (or, with ``dry_run``, only list) the paths of the selected entries. Returns ``[(path, outcome)]``."""
    results = []
    for entry in entries:
        if entry.key not in selected:
            continue
        for path in entry.paths:
            path = Path(path)
            if not _is_removable(entry.key, path, settings_file, app_data_dir, log_dir):
                results.append((str(path), "skipped: not on the allowed list"))
                continue
            if dry_run:
                results.append((str(path), "would remove"))
                continue
            try:
                if path.is_dir() and not path.is_symlink():
                    shutil.rmtree(path)
                elif path.exists() or path.is_symlink():
                    path.unlink()
                results.append((str(path), "removed"))
            except OSError as error:
                results.append((str(path), f"could not remove: {error.strerror or error}"))
    return results
