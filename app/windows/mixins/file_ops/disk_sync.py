from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QTimer

from ....core import IMAGE_EXTENSIONS, Pair, natural_sort_key
from ....diagnostics import log
from ....trash_utils import restore_files, trash_files


def list_image_names(directory: Path):
    """Names of the regular image files directly inside ``directory`` (one scandir, no stat of contents)."""
    names = set()
    with os.scandir(directory) as entries:
        for entry in entries:
            if os.path.splitext(entry.name)[1].lower() not in IMAGE_EXTENSIONS:
                continue
            try:
                if entry.is_file() and not entry.is_symlink():
                    names.add(entry.name)
            except OSError:
                continue
    return names


class DiskSyncMixin:
    """Bring the open dataset in line with the folder after the app added or removed files itself.

    Delete, mirror, crop, import, drag & drop, undo and redo all end in "some image files appeared
    or vanished". Rescanning and rebuilding the whole dataset for that moved the selection to the
    first image and threw away every thumbnail. This lists names only (no hashing, no stat of file
    contents), patches the pair list, and keeps the selection and unsaved caption text.
    """

    def _sync_pairs_with_disk(self, select=None, pixel_paths=(), renamed=None):
        """Patch the open dataset for files added/removed/changed on disk.

        ``select``: image path to select afterwards. ``pixel_paths``: images whose pixels changed.
        ``renamed``: ``{old_path: new_path}`` so the selection follows a renamed image.
        Returns ``(added_paths, removed_paths)``. Never rescans captions or hashes files.
        """
        directory = self._current_directory()
        if directory is None:
            return [], []
        directory = Path(directory)
        try:
            names = list_image_names(directory)
        except OSError as exc:
            log.warning("sync: could not list %s: %s", directory, exc)
            return [], []
        known = {pair.image_path.name: pair for pair in self.pairs}
        old_paths = {str(pair.image_path) for pair in self.pairs}
        added = sorted(names - set(known), key=natural_sort_key)
        removed = sorted(set(known) - names, key=natural_sort_key)
        pixel_paths = [Path(p) for p in pixel_paths if Path(p).parent == directory and Path(p).name in names]
        renamed = {Path(a): Path(b) for a, b in (renamed or {}).items()}
        if not added and not removed:
            if pixel_paths:
                self._apply_inplace_changes(directory, pixel_paths=pixel_paths)
            if select is not None:
                self._select_image_path(Path(select))
            return [], []

        current = self.current_pair
        current_path = current.image_path if current else None
        old_index = self.pairs.index(current) if current in self.pairs else 0
        unsaved = self.text_edit.toPlainText() if current else ""

        pairs = [known[name] for name in known if name in names]
        pairs += [Pair(directory / name, directory / (os.path.splitext(name)[0] + ".txt")) for name in added]
        pairs.sort(key=lambda p: natural_sort_key(p.image_path.name))
        self.pairs = pairs
        for name in removed:
            self.display_cache.discard(directory / name)
        for path in pixel_paths:
            self.display_cache.discard(path)
        self._thumbnail_tag_cache.clear()
        self._invalidate_caption_source()

        self._thumbnail_generation += 1
        self._thumbnail_index = 0
        # Thumbnails of images that are still there and unchanged stay cached: adding or removing a
        # file no longer re-decodes the whole strip.
        keep = old_paths - {str(p) for p in pixel_paths} - {str(directory / name) for name in removed}
        self.thumbnail_model.set_pairs(self.pairs, self._thumbnail_generation, {}, keep_icons_for=keep)
        self._schedule_prefix_refresh(self._thumbnail_generation)
        self._apply_thumbnail_filters()
        QTimer.singleShot(0, self._schedule_visible_thumbnail_loads)

        self._directory_snapshot = self._make_directory_snapshot(directory)
        caption_paths = [str(p.text_path) for p in self.pairs if p.text_path.is_file()]
        self._reset_directory_watcher(directory, [str(p.image_path) for p in self.pairs] + caption_paths)

        self._select_after_sync(select, current_path, renamed, old_index, unsaved)
        self._update_after_membership_change()
        if added and self.auto_content_rating:
            QTimer.singleShot(50, self._start_content_rating)
        return [directory / name for name in added], [directory / name for name in removed]

    def _select_after_sync(self, select, current_path, renamed, old_index, unsaved):
        by_path = {p.image_path: i for i, p in enumerate(self.pairs)}
        target = None
        for candidate in (Path(select) if select is not None else None, renamed.get(current_path), current_path):
            if candidate is not None and candidate in by_path:
                target = by_path[candidate]
                break
        if target is None and self.pairs:
            target = min(max(0, old_index), len(self.pairs) - 1)
        if target is None:
            self.current_pair = None
            self.image_label.clear()
            self.image_label.setText("No image files found")
            self.image_metadata_label.clear()
            self.saved_text.clear()
            self.text_edit.clear()
            self._set_dataset_action_states(False, current=False)
            return
        keep_text = current_path is not None and self.pairs[target].image_path == current_path
        self.select_pair(target)
        if keep_text and unsaved != self.text_edit.toPlainText():
            self.text_edit.setPlainText(unsaved)

    def _update_after_membership_change(self):
        """Counters, tag suggestions and the directory tab follow the new image count."""
        self._update_directory_navigation_ui()
        self._rebuild_tag_suggestions()
        self._start_dataset_stats_refresh()

    def _record_created_files(self, description, images, on_undo=None, on_redo=None):
        """Undo/redo for files the app just *created* (mirror, crop, import, drag & drop).

        Undo moves each created image - and its caption file, if one exists by then - to the Trash;
        redo brings them back. Nothing is deleted for good, so undo can never destroy work.
        """
        images = [Path(p) for p in images]
        directory = images[0].parent
        state = {"trashed": None, "images": images, "rows": {}}

        def undo():
            # Captions kept in a CSV file have no .txt to trash: take their rows out as well.
            state["rows"] = self._take_csv_rows([image.name for image in state["images"]])
            files = []
            for image in state["images"]:
                files += [image] + ([image.with_suffix(".txt")] if image.with_suffix(".txt").is_file() else [])
            state["trashed"] = trash_files(files, directory)
            if on_undo is not None:
                on_undo()

        def redo():
            conflicts = dict(restore_files(state["trashed"]))
            old_names = [image.name for image in state["images"]]
            state["images"] = [conflicts.get(p, p) for p in state["images"]]
            renamed_rows = {new.name: state["rows"][old] for old, new in zip(old_names, state["images"]) if old in state["rows"]}
            self._put_csv_rows(renamed_rows)
            if on_redo is not None:
                on_redo()
            return {"select": state["images"][0]}

        return self._record_undo(description, undo, redo)

    def _record_created_captions(self, description, paths):
        """Undo/redo for captions the app just wrote for images that had none (batch AI captions).

        Undo moves each new .txt to the Trash (or takes its CSV row out); redo puts it back.
        """
        by_path = {pair.image_path: pair for pair in self.pairs}
        pairs = [by_path[p] for p in map(Path, paths) if p in by_path]
        if not pairs:
            return None
        directory = pairs[0].image_path.parent
        state = {"trashed": None, "rows": {}}

        def undo():
            state["rows"] = self._take_csv_rows([pair.image_path.name for pair in pairs])
            files = [pair.text_path for pair in pairs if pair.text_path.is_file()]
            state["trashed"] = trash_files(files, directory) if files and self._effective_caption_mode() == "txt" else None
            current = self.current_pair.image_path if self.current_pair else None
            return {"select": current}

        def redo():
            if state["trashed"]:
                restore_files(state["trashed"])
            self._put_csv_rows(state["rows"])
            current = self.current_pair.image_path if self.current_pair else None
            return {"select": current}

        return self._record_undo(description, undo, redo)
