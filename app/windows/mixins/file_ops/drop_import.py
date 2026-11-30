from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QTimer, Qt
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget

from ....core import IMAGE_EXTENSIONS
from ....diagnostics import log


def classify_dropped(paths):
    """Split dropped paths into ``(images, captions, folders, other)`` lists of ``Path``."""
    images, captions, folders, other = [], [], [], []
    for path in (Path(p) for p in paths):
        if path.is_dir():
            folders.append(path)
        elif path.suffix.lower() in IMAGE_EXTENSIONS and path.is_file():
            images.append(path)
        elif path.suffix.lower() == ".txt" and path.is_file():
            captions.append(path)
        else:
            other.append(path)
    return images, captions, folders, other


def read_caption_file(path: Path):
    """Text of a dropped caption file (UTF-8, BOM tolerated), or ``None`` if unreadable."""
    try:
        return path.read_text(encoding="utf-8-sig").strip()
    except (OSError, UnicodeError):
        return None


class DropImportMixin:
    """Add images and captions by dropping files on the window.

    * Images are imported exactly like Import Image(s) (same numbering and caption rules).
    * A ``.txt`` dropped together with an image of the same name becomes that image's caption.
    * A ``.txt`` dropped alone is kept as a caption *waiting for an image* (or replaces the caption
      of a dataset image with that name, after asking when one already exists).
    * A single folder dropped when no dataset is open opens it as the dataset.
    """

    def _is_file_drag(self, event):
        mime = event.mimeData()
        return mime is not None and mime.hasUrls() and any(url.isLocalFile() for url in mime.urls())

    def _handle_drag_event(self, obj, event):
        """Application event filter hook. Returns True when the drag/drop was handled here."""
        kind = event.type()
        if kind not in (QEvent.DragEnter, QEvent.DragMove, QEvent.Drop):
            return False
        if not isinstance(obj, QWidget) or obj.window() is not self or QApplication.activeModalWidget() is not None:
            return False
        if not self._is_file_drag(event):
            return False                           # text drags inside the caption box stay as they were
        event.setDropAction(Qt.CopyAction)
        event.accept()
        if kind == QEvent.Drop:
            paths = [Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()]
            # Defer: message boxes inside the drop handler would block the application the files came from.
            QTimer.singleShot(0, lambda: self.handle_dropped_paths(paths))
        return True

    def handle_dropped_paths(self, paths):
        images, captions, folders, other = classify_dropped(paths)
        log.info("drop: %d image(s), %d caption(s), %d folder(s), %d other", len(images), len(captions), len(folders), len(other))
        directory = self._current_directory()
        if folders and not images and not captions and len(folders) == 1 and directory is None:
            self._open_directory_as_root(folders[0])
            return
        if not images and not captions:
            self.status_label.setText("Drop image files and .txt caption files here. To open a folder, use Dataset > Open Directory.")
            return
        if directory is None:
            QMessageBox.information(self, "Drop Files", "Open a dataset directory first, then drop images and captions onto the window.")
            return
        directory = Path(directory)
        texts, loose = {}, []
        by_stem = {image.stem: image for image in images}
        for caption_file in captions:
            text = read_caption_file(caption_file)
            if text is None:
                other.append(caption_file)
            elif caption_file.stem in by_stem:
                texts[by_stem[caption_file.stem]] = text
            else:
                loose.append((caption_file.stem, text))
        imported = self._import_files(images, directory, texts) if images else []
        stored = self._store_loose_captions(directory, loose) if loose else 0
        if stored or other:
            note = []
            if stored:
                note.append(f"{stored} caption(s) saved or kept for later.")
            if other:
                note.append(f"Ignored {len(other)} file(s) that are not images or readable .txt files.")
            self.status_label.setText(" ".join(([self.status_label.text()] if imported else []) + note))

    def _store_loose_captions(self, directory, loose):
        """Captions dropped without an image: update an existing image's caption, or wait for an image."""
        pending = self._pending_captions_for(directory)
        existing = {pair.image_path.stem: pair for pair in self.pairs}
        stored = 0
        for stem, text in loose:
            pair = existing.get(stem)
            if pair is not None:
                if not self._confirm_replace_caption(pair, text):
                    continue
                self._save_caption(pair, text)
                if self.current_pair == pair:
                    self.select_pair(self.pairs.index(pair))
                stored += 1
                continue
            if self.auto_number_imports and not stem.isdigit():
                stem = str(pending.next_free_number(self._next_import_number(directory) - 1))
            pending.set(stem, text)
            stored += 1
        return stored

    def _confirm_replace_caption(self, pair, text):
        try:
            old, exists = self._caption_for_pair(pair)
        except (OSError, UnicodeError, ValueError):
            old, exists = "", False
        if not exists or not old.strip() or old.strip() == text.strip():
            return True
        return QMessageBox.question(
            self, "Replace Caption?",
            f"'{pair.image_path.name}' already has a caption. Replace it with the dropped text?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        ) == QMessageBox.Yes

    def open_pending_captions(self):
        """Dataset > Captions Waiting for Images…"""
        directory = self._current_directory()
        if directory is None:
            QMessageBox.information(self, "Captions Waiting for Images", "Open a dataset directory first.")
            return
        from ....dialogs import PendingCaptionsDialog
        PendingCaptionsDialog(self, Path(directory)).exec()
