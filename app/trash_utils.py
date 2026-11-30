from __future__ import annotations

import os
import shutil
import stat
import uuid
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class TrashEntry:
    trash_files_dir: Path
    trash_info_dir: Path
    trashed_name: str
    original_path: Path

    @property
    def trashed_path(self) -> Path:
        return self.trash_files_dir / self.trashed_name

    @property
    def info_path(self) -> Path:
        return self.trash_info_dir / f"{self.trashed_name}.trashinfo"


def _mount_point(path: Path) -> Path:
    path = path.resolve()
    current = path if path.is_dir() else path.parent
    while current.parent != current:
        try:
            if os.path.ismount(current):
                return current
        except OSError:
            pass
        current = current.parent
    return current


def _trash_root_for(path: Path) -> Path:
    path = path.resolve()
    home = Path.home().resolve()
    home_trash = Path(os.environ.get("XDG_DATA_HOME", home / ".local" / "share")) / "Trash"
    try:
        same_device_as_home = path.stat().st_dev == home.stat().st_dev
    except OSError:
        same_device_as_home = True
    if same_device_as_home:
        return home_trash

    mount = _mount_point(path)
    uid = os.getuid()
    candidate = mount / f".Trash-{uid}"
    try:
        candidate.mkdir(mode=0o700, exist_ok=True)
        if stat.S_ISDIR(candidate.stat().st_mode) and os.access(candidate, os.W_OK | os.X_OK):
            return candidate
    except OSError:
        pass

    shared = mount / ".Trash" / str(uid)
    shared.mkdir(mode=0o700, exist_ok=True)
    return shared


def _quote_trash_path(path: Path) -> str:
    # FreeDesktop trashinfo uses a URL-escaped original path.
    from urllib.parse import quote
    return quote(str(path), safe="/")


def trash_path(path: Path) -> TrashEntry:
    """Move *path* to the FreeDesktop Trash and return enough metadata to undo it.

    The operation is intentionally implemented with the FreeDesktop trash layout
    rather than a destructive delete or a best-effort lookup after `gio trash`.
    This gives Dataset Studio the exact trashed item needed for Ctrl+Z restore.
    """
    path = Path(path).expanduser().resolve()
    if not path.exists() and not path.is_symlink():
        raise FileNotFoundError(path)

    root = _trash_root_for(path)
    files_dir = root / "files"
    info_dir = root / "info"
    files_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    info_dir.mkdir(mode=0o700, parents=True, exist_ok=True)

    name = path.name
    target = files_dir / name
    if target.exists():
        name = f"{path.stem}-{uuid.uuid4().hex[:10]}{path.suffix}"
        target = files_dir / name
    info = info_dir / f"{name}.trashinfo"

    entry = TrashEntry(files_dir, info_dir, name, path)
    tmp_info = info_dir / f".{name}.{uuid.uuid4().hex}.tmp"
    content = "[Trash Info]\n" f"Path={_quote_trash_path(path)}\n" f"DeletionDate={__import__('datetime').datetime.now().astimezone().strftime('%Y-%m-%dT%H:%M:%S')}\n"
    try:
        tmp_info.write_text(content, encoding="utf-8")
        os.replace(tmp_info, info)
        shutil.move(str(path), str(target))
    except Exception:
        try:
            tmp_info.unlink(missing_ok=True)
            info.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return entry


def restore_from_trash(entry: TrashEntry) -> None:
    """Restore an exact Dataset Studio trash entry to its original path."""
    target = entry.trashed_path
    original = entry.original_path
    if not target.exists() and not target.is_symlink():
        raise FileNotFoundError(f"The Trash item is no longer available: {target.name}")
    if original.exists() or original.is_symlink():
        raise FileExistsError(f"The original path is already occupied: {original}")
    if not original.parent.is_dir():
        raise FileNotFoundError(f"The original parent directory is unavailable: {original.parent}")

    try:
        os.replace(target, original)
    except OSError:
        shutil.move(str(target), str(original))
    try:
        entry.info_path.unlink(missing_ok=True)
    except OSError:
        pass


@dataclass(frozen=True)
class TrashedFiles:
    """Several files moved to the Trash together (as one staged folder), restorable as a set."""
    entry: TrashEntry
    items: tuple          # ((original_path, staged_name), ...)


def unique_restored_path(path: Path) -> Path:
    """A free path next to ``path`` for a restored file whose old name is now taken."""
    counter = 1
    while True:
        candidate = path.parent / f"{path.stem}_restored_{counter}{path.suffix}"
        if not candidate.exists():
            return candidate
        counter += 1


def trash_files(paths, staging_parent: Path) -> TrashedFiles:
    """Move every existing path in ``paths`` to the Trash as one item; roll back if anything fails.

    The files are first renamed into a staging folder inside ``staging_parent`` (same filesystem,
    so nothing is copied), and that folder is trashed. Missing paths are skipped.
    """
    import tempfile
    staging = Path(tempfile.mkdtemp(prefix=".dataset-studio-trash-", dir=str(staging_parent)))
    moved = []
    try:
        for number, path in enumerate(Path(p) for p in paths):
            if not path.exists():
                continue
            staged_name = f"{number}_{path.name}"
            os.rename(path, staging / staged_name)
            moved.append((path, staged_name))
        entry = trash_path(staging)
    except BaseException:
        for original, staged_name in reversed(moved):
            try:
                os.rename(staging / staged_name, original)
            except OSError:
                pass
        try:
            staging.rmdir()
        except OSError:
            pass
        raise
    return TrashedFiles(entry, tuple(moved))


def restore_files(trashed: TrashedFiles):
    """Put a :func:`trash_files` set back. Returns ``[(original, restored_as)]`` for name clashes.

    A file whose original name is now occupied is kept under a ``_restored_N`` name; nothing that
    exists is ever overwritten.
    """
    restore_from_trash(trashed.entry)
    staging = trashed.entry.original_path
    conflicts = []
    for original, staged_name in trashed.items:
        staged = staging / staged_name
        if not staged.exists():
            continue
        target = original
        if original.exists():
            target = unique_restored_path(original)
            conflicts.append((original, target))
        os.rename(staged, target)
    try:
        staging.rmdir()
    except OSError:
        pass
    return conflicts
