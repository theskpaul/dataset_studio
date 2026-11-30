"""Per-dataset image history: what was done to each image, and a deduplicated originals store.

One SQLite file (``<dataset>/.dataset_studio/history.db``, WAL mode) holds two things:

* ``events`` - an append-only log of renames and pixel-changing edits (scale, crop, ...), with
  the old/new file name and the SHA-256 of the image before and after. A rename never changes
  the content hash, so it is a metadata row only: no file is copied.
* ``originals`` - one row per distinct original that was preserved in ``.originals/``, keyed by
  SHA-256. An image whose content is already preserved is never stored a second time, however
  many times it is scaled or re-scaled.

Disk-write policy: connections use ``synchronous=NORMAL`` (WAL appends, one fsync per
checkpoint), a batch of events is one transaction, and the database is opened lazily so a
dataset that is only browsed never gets a history file.
"""
from __future__ import annotations

import os
import shutil
import sqlite3
import time
import uuid
from pathlib import Path

from .content_rating import sha256_file

HISTORY_DIR_NAME = ".dataset_studio"
HISTORY_DB_NAME = "history.db"
ORIGINALS_DIR_NAME = ".originals"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    kind TEXT NOT NULL,
    old_name TEXT,
    new_name TEXT,
    parent_sha TEXT,
    child_sha TEXT,
    detail TEXT
);
CREATE INDEX IF NOT EXISTS events_child ON events(child_sha);
CREATE INDEX IF NOT EXISTS events_parent ON events(parent_sha);
CREATE TABLE IF NOT EXISTS originals (
    sha TEXT PRIMARY KEY,
    stored_name TEXT NOT NULL,
    first_name TEXT,
    size INTEGER,
    ts REAL NOT NULL
);
"""


def unique_name_in(directory: Path, name: str) -> Path:
    candidate = directory / name
    if not candidate.exists():
        return candidate
    stem, suffix = candidate.stem, candidate.suffix
    counter = 2
    while True:
        candidate = directory / f"{stem}_backup_{counter}{suffix}"
        if not candidate.exists():
            return candidate
        counter += 1


class ImageHistory:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.originals_dir = self.directory / ORIGINALS_DIR_NAME
        self.db_path = self.directory / HISTORY_DIR_NAME / HISTORY_DB_NAME
        self._conn = None

    # -- connection ------------------------------------------------------------------------
    def _connect(self):
        if self._conn is None:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(self.db_path, timeout=5.0, isolation_level=None)
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.executescript(_SCHEMA)
            self._conn = conn
        return self._conn

    def close(self):
        if self._conn is not None:
            try:
                self._conn.close()
            finally:
                self._conn = None

    # -- events ----------------------------------------------------------------------------
    def record(self, events):
        """Append ``events`` in one transaction.

        Each event is ``(kind, old_name, new_name, parent_sha, child_sha, detail)``.
        History is best-effort: a database problem must never fail an edit that already
        succeeded on disk, so errors are swallowed and reported as ``False``.
        """
        events = list(events)
        if not events:
            return True
        now = time.time()
        try:
            conn = self._connect()
            conn.execute("BEGIN")
            try:
                conn.executemany(
                    "INSERT INTO events(ts, kind, old_name, new_name, parent_sha, child_sha, detail) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    [(now, *event) for event in events],
                )
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            return True
        except (sqlite3.Error, OSError):
            return False

    def events(self, limit=None):
        try:
            conn = self._connect()
            sql = "SELECT kind, old_name, new_name, parent_sha, child_sha, detail FROM events ORDER BY id"
            if limit:
                sql += f" LIMIT {int(limit)}"
            return conn.execute(sql).fetchall()
        except (sqlite3.Error, OSError):
            return []

    def recent_events(self, limit=500):
        """Newest first: ``(ts, kind, old_name, new_name, detail)`` for the whole dataset."""
        try:
            conn = self._connect() if self.db_path.is_file() else None
            if conn is None:
                return []
            return conn.execute(
                "SELECT ts, kind, old_name, new_name, detail FROM events ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()
        except (sqlite3.Error, OSError):
            return []

    def lineage(self, sha):
        """Every logged event connected to ``sha`` through shared hashes, plus the hashes involved.

        Returns ``(events, shas)``; each event is ``(id, ts, kind, old_name, new_name, parent_sha,
        child_sha, detail)``, oldest first. A scaled copy, a mirror and their rename events all end
        up in the lineage of the image they came from.
        """
        if not sha:
            return [], set()
        try:
            conn = self._connect()
            seen, frontier, rows = {sha}, [sha], {}
            while frontier:
                current = frontier.pop()
                for row in conn.execute(
                    "SELECT id, ts, kind, old_name, new_name, parent_sha, child_sha, detail "
                    "FROM events WHERE parent_sha=? OR child_sha=?", (current, current)):
                    rows[row[0]] = row
                    for other in (row[5], row[6]):
                        if other and other not in seen:
                            seen.add(other)
                            frontier.append(other)
            return [rows[key] for key in sorted(rows)], seen
        except (sqlite3.Error, OSError):
            return [], {sha}

    # -- originals ---------------------------------------------------------------------------
    def stored_original(self, sha):
        """Path of the preserved original with this content hash, or ``None``."""
        try:
            row = self._connect().execute("SELECT stored_name FROM originals WHERE sha=?", (sha,)).fetchone()
        except (sqlite3.Error, OSError):
            return None
        if row is None:
            return None
        path = self.originals_dir / row[0]
        return path if path.is_file() else None

    def _register(self, sha, stored: Path, first_name, size):
        try:
            conn = self._connect()
            conn.execute(
                "INSERT OR REPLACE INTO originals(sha, stored_name, first_name, size, ts) VALUES (?, ?, ?, ?, ?)",
                (sha, stored.name, first_name, size, time.time()),
            )
        except (sqlite3.Error, OSError):
            pass

    def preserve_by_move(self, path: Path, sha: str | None = None):
        """Make sure the content of ``path`` is preserved, and report how it was done.

        Returns ``(sha, stored_path, moved)``. If the content is not stored yet, ``path`` is
        *renamed* into ``.originals/`` (no data is written) and ``moved`` is true - the caller
        is about to put new content at ``path``. If the content is already stored, nothing is
        touched and ``moved`` is false: overwriting ``path`` loses nothing.
        """
        path = Path(path)
        sha = sha or sha256_file(path)
        existing = self.stored_original(sha)
        if existing is not None:
            return sha, existing, False
        self.originals_dir.mkdir(parents=True, exist_ok=True)
        target = unique_name_in(self.originals_dir, path.name)
        size = path.stat().st_size
        os.rename(path, target)
        self._register(sha, target, path.name, size)
        return sha, target, True

    def preserve_copy(self, path: Path):
        """Preserve a file that must stay where it is (e.g. ``captions.csv``) - copied once per content."""
        path = Path(path)
        sha = sha256_file(path)
        existing = self.stored_original(sha)
        if existing is not None:
            return existing
        self.originals_dir.mkdir(parents=True, exist_ok=True)
        target = unique_name_in(self.originals_dir, path.name)
        shutil.copy2(path, target)
        self._register(sha, target, path.name, target.stat().st_size)
        return target

    def restore_version(self, path: Path, sha: str):
        """Make ``path`` hold the content with hash ``sha`` again (from ``.originals/``).

        The content being replaced is preserved first (renamed into ``.originals/`` unless it is
        already stored there), so a restore never loses anything and can itself be undone. The
        replacement is written beside the file and swapped in, so the file is never half-written.
        Returns False when the file already has that content; raises ``FileNotFoundError`` when
        that content is not stored.
        """
        path = Path(path)
        stored = self.stored_original(sha)
        if stored is None:
            raise FileNotFoundError("that version is not stored in .originals/")
        current_sha = sha256_file(path) if path.exists() else None
        if current_sha == sha:
            return False
        temp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
        try:
            shutil.copyfile(stored, temp)
            moved_to = None
            if current_sha is not None:
                _sha, moved_to, moved = self.preserve_by_move(path, current_sha)
                moved_to = moved_to if moved else None
            try:
                os.replace(temp, path)
            except OSError:
                if moved_to is not None and moved_to.exists() and not path.exists():
                    moved_to.rename(path)
                raise
        finally:
            temp.unlink(missing_ok=True)
        self.record([("restore", path.name, path.name, current_sha, sha, None)])
        return True

    # -- one-time cleanup of piles created by older versions ---------------------------------
    def deduplicate_originals(self, apply=False):
        """Find byte-identical files in ``.originals/``; keep the first of each, optionally delete the rest.

        Returns ``(groups, removable_files, removable_bytes)``. Without ``apply`` nothing is
        changed (dry run). Kept files are registered so later edits reuse them.
        """
        removable, saved, kept = 0, 0, {}
        if not self.originals_dir.is_dir():
            return 0, 0, 0
        files = sorted(p for p in self.originals_dir.iterdir() if p.is_file())
        groups = {}
        for path in files:
            try:
                groups.setdefault((path.stat().st_size, sha256_file(path)), []).append(path)
            except OSError:
                continue
        for (size, sha), paths in groups.items():
            kept[sha] = paths[0]
            for extra in paths[1:]:
                removable += 1
                saved += size
                if apply:
                    try:
                        extra.unlink()
                    except OSError:
                        removable -= 1
                        saved -= size
        if apply:
            for (size, sha), paths in groups.items():
                self._register(sha, kept[sha], kept[sha].name, size)
        return len(groups), removable, saved
