from __future__ import annotations

import os
import shutil
import uuid
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QLabel, QListWidget,
    QMessageBox, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
)
from ..ui.themed_progress import ThemedProgressBar

from ..core import IMAGE_EXTENSIONS
from .duplicates import compute_dhash


class MergeDirectoriesDialog(QDialog):
    """Merge images (+ matching captions) from other directories into the
    current dataset, with duplicate detection so the same image already in
    the dataset - or duplicated across the chosen source directories
    themselves - isn't blindly copied in more than once.

    Reuses the same exact-hash (SHA256) and near-duplicate (perceptual
    difference-hash) detection as Find Duplicate Images, and the same
    atomic copy pattern (temp file + fsync + os.replace) as the existing
    single-file Import Images action, so a failure partway through a merge
    can't leave a half-written file in the dataset directory.
    """

    BATCH_SIZE = 20
    HASH_SIZE = 8
    HAMMING_THRESHOLD = 4
    MAX_PAIRWISE_N = 4000  # bound worst-case near-duplicate comparison cost

    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.target_directory = owner.pairs[0].image_path.parent if owner.pairs else None
        self.sources = []
        self.candidates = []  # each: {"image": Path, "text": Path|None, "status": "new"|"duplicate"}
        self._cancelled = False
        self._known_exact = set()
        self._known_near = []  # list of dhash ints already accounted for (existing dataset + accepted candidates so far)
        self._scan_index = 0
        self._merge_index = 0

        self.setWindowTitle("Merge Directories")
        self.resize(680, 640)
        root = QVBoxLayout(self)

        target_label = QLabel(f"Merging into: {self.target_directory or '(no dataset loaded)'}")
        target_label.setWordWrap(True)
        root.addWidget(target_label)

        source_row = QHBoxLayout()
        self.source_list = QListWidget()
        source_row.addWidget(self.source_list, 1)
        source_buttons = QVBoxLayout()
        self.add_source_button = QPushButton("Add Directory…")
        self.add_source_button.clicked.connect(self._add_source)
        source_buttons.addWidget(self.add_source_button)
        self.remove_source_button = QPushButton("Remove Selected")
        self.remove_source_button.clicked.connect(self._remove_selected_source)
        source_buttons.addWidget(self.remove_source_button)
        source_buttons.addStretch(1)
        source_row.addLayout(source_buttons)
        root.addLayout(source_row)

        scan_row = QHBoxLayout()
        self.scan_button = QPushButton("Scan for Duplicates && Preview")
        self.scan_button.clicked.connect(self._start_scan)
        scan_row.addWidget(self.scan_button)
        self.move_checkbox = QCheckBox("Move source files (instead of copying)")
        self.move_checkbox.setToolTip(
            "Copy leaves the original files in place. Move removes them from "
            "the source directory once merged in."
        )
        scan_row.addWidget(self.move_checkbox)
        scan_row.addStretch(1)
        root.addLayout(scan_row)

        self.progress_bar = ThemedProgressBar()
        self.progress_bar.setVisible(False)
        root.addWidget(self.progress_bar)

        self.status_label = QLabel("Add one or more source directories, then scan.")
        self.status_label.setWordWrap(True)
        root.addWidget(self.status_label)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Image", "Source"])
        root.addWidget(self.tree, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        self.merge_button = QPushButton("Merge Checked")
        self.merge_button.setEnabled(False)
        self.merge_button.clicked.connect(self._start_merge)
        buttons.addButton(self.merge_button, QDialogButtonBox.ActionRole)
        root.addWidget(buttons)

    def reject(self):
        self._cancelled = True
        super().reject()

    def closeEvent(self, event):
        self._cancelled = True
        super().closeEvent(event)

    # -- source directory management ------------------------------------
    def _add_source(self):
        directory = QFileDialog.getExistingDirectory(self, "Add Source Directory", str(Path.home()))
        if not directory:
            return
        path = Path(directory)
        if self.target_directory is not None and path == self.target_directory:
            QMessageBox.information(self, "Merge Directories", "That is already the target dataset directory.")
            return
        if path in self.sources:
            return
        self.sources.append(path)
        self.source_list.addItem(str(path))

    def _remove_selected_source(self):
        for item in self.source_list.selectedItems():
            row = self.source_list.row(item)
            self.source_list.takeItem(row)
            del self.sources[row]

    # -- scan: collect candidates, seed known hashes from the existing dataset --
    def _start_scan(self):
        if self.target_directory is None:
            QMessageBox.information(self, "Merge Directories", "Load a dataset first.")
            return
        if not self.sources:
            QMessageBox.information(self, "Merge Directories", "Add at least one source directory first.")
            return

        self.tree.clear()
        self.candidates = []
        self._known_exact = set()
        self._known_near = []
        self.merge_button.setEnabled(False)

        raw_candidates = []
        seen_source_paths = set()
        for source in self.sources:
            try:
                entries = sorted(source.iterdir())
            except OSError as exc:
                QMessageBox.warning(self, "Merge Directories", f"Could not read {source}:\n{exc}")
                continue
            for entry in entries:
                if entry.is_symlink() or not entry.is_file() or entry.suffix.lower() not in IMAGE_EXTENSIONS:
                    continue
                if entry.resolve() in seen_source_paths:
                    continue
                seen_source_paths.add(entry.resolve())
                text_path = entry.with_suffix(".txt")
                raw_candidates.append({
                    "image": entry,
                    "text": text_path if text_path.is_file() else None,
                    "source": source,
                })

        if not raw_candidates:
            self.status_label.setText("No images found in the selected source directories.")
            return

        self._raw_candidates = raw_candidates
        self._scan_index = 0
        self.progress_bar.setVisible(True)
        self.progress_bar.setMaximum(len(self.owner.pairs) + len(raw_candidates))
        self.progress_bar.setValue(0)
        self.status_label.setText("Indexing the current dataset…")
        self._existing_index = 0
        QTimer.singleShot(0, self._seed_existing_batch)

    def _seed_existing_batch(self):
        if self._cancelled:
            return
        batch_end = min(self._existing_index + self.BATCH_SIZE, len(self.owner.pairs))
        for index in range(self._existing_index, batch_end):
            pair = self.owner.pairs[index]
            try:
                digest = self.owner._cached_sha256(pair.image_path)
            except OSError:
                continue
            self._known_exact.add(digest)
            dhash = compute_dhash(pair.image_path, self.HASH_SIZE)
            if dhash is not None:
                self._known_near.append(dhash)
        self._existing_index = batch_end
        self.progress_bar.setValue(self._existing_index)
        if self._existing_index < len(self.owner.pairs):
            QTimer.singleShot(0, self._seed_existing_batch)
        else:
            self.status_label.setText(f"Scanning {len(self._raw_candidates)} candidate image(s)…")
            QTimer.singleShot(0, self._scan_batch)

    def _scan_batch(self):
        if self._cancelled:
            return
        skip_near = len(self._raw_candidates) > self.MAX_PAIRWISE_N
        batch_end = min(self._scan_index + self.BATCH_SIZE, len(self._raw_candidates))
        for index in range(self._scan_index, batch_end):
            item = self._raw_candidates[index]
            try:
                digest = self.owner._cached_sha256(item["image"])
            except OSError:
                continue
            dhash = None if skip_near else compute_dhash(item["image"], self.HASH_SIZE)
            is_duplicate = digest in self._known_exact
            if not is_duplicate and dhash is not None:
                is_duplicate = any(
                    bin(dhash ^ known).count("1") <= self.HAMMING_THRESHOLD for known in self._known_near
                )
            status = "duplicate" if is_duplicate else "new"
            if not is_duplicate:
                self._known_exact.add(digest)
                if dhash is not None:
                    self._known_near.append(dhash)
            self.candidates.append({
                "image": item["image"],
                "text": item["text"],
                "source": item["source"],
                "status": status,
            })
        self._scan_index = batch_end
        self.progress_bar.setValue(len(self.owner.pairs) + self._scan_index)
        if self._scan_index < len(self._raw_candidates):
            QTimer.singleShot(0, self._scan_batch)
        else:
            self.progress_bar.setVisible(False)
            self._populate_tree()

    def _populate_tree(self):
        self.tree.clear()
        new_items = [c for c in self.candidates if c["status"] == "new"]
        dup_items = [c for c in self.candidates if c["status"] == "duplicate"]

        if new_items:
            new_root = QTreeWidgetItem(self.tree, [f"New images ({len(new_items)})", ""])
            for candidate in new_items:
                child = QTreeWidgetItem(new_root, [candidate["image"].name, str(candidate["source"])])
                child.setFlags(child.flags() | Qt.ItemIsUserCheckable)
                child.setCheckState(0, Qt.Checked)
                child.setData(0, Qt.UserRole, candidate)
        if dup_items:
            dup_root = QTreeWidgetItem(self.tree, [f"Duplicates - already present or repeated across sources ({len(dup_items)})", ""])
            for candidate in dup_items:
                child = QTreeWidgetItem(dup_root, [candidate["image"].name, str(candidate["source"])])
                child.setFlags(child.flags() | Qt.ItemIsUserCheckable)
                child.setCheckState(0, Qt.Unchecked)
                child.setData(0, Qt.UserRole, candidate)
        self.tree.expandAll()

        summary = f"{len(new_items)} new image(s), {len(dup_items)} duplicate(s) skipped by default."
        if len(self._raw_candidates) > self.MAX_PAIRWISE_N:
            summary += f" Near-duplicate search was skipped ({len(self._raw_candidates)} candidates exceeds the {self.MAX_PAIRWISE_N} limit) - exact duplicates only."
        self.status_label.setText(summary)
        self.merge_button.setEnabled(bool(self.candidates))

    # -- merge: copy/move checked candidates into the target directory ----
    def _checked_candidates(self):
        checked = []

        def walk(item):
            for i in range(item.childCount()):
                child = item.child(i)
                if child.childCount() == 0 and child.checkState(0) == Qt.Checked:
                    checked.append(child.data(0, Qt.UserRole))
                walk(child)

        for i in range(self.tree.topLevelItemCount()):
            walk(self.tree.topLevelItem(i))
        return checked

    def _start_merge(self):
        checked = self._checked_candidates()
        if not checked:
            QMessageBox.information(self, "Merge Directories", "No images are checked.")
            return
        self._merge_list = checked
        self._merge_index = 0
        self._merged_count = 0
        self._merge_errors = []
        self.merge_button.setEnabled(False)
        self.scan_button.setEnabled(False)
        self.progress_bar.setVisible(True)
        self.progress_bar.setMaximum(len(checked))
        self.progress_bar.setValue(0)
        QTimer.singleShot(0, self._merge_batch)

    def _unique_destination(self, name):
        destination = self.target_directory / name
        if not destination.exists():
            return destination
        stem, suffix = Path(name).stem, Path(name).suffix
        counter = 1
        while True:
            candidate = self.target_directory / f"{stem}_{counter}{suffix}"
            if not candidate.exists():
                return candidate
            counter += 1

    def _copy_one(self, source_path, destination_path):
        temp_destination = destination_path.parent / f".{destination_path.name}.{uuid.uuid4().hex}.tmp"
        try:
            with source_path.open("rb") as src, temp_destination.open("wb") as dst:
                shutil.copyfileobj(src, dst, length=1024 * 1024)
                dst.flush()
                os.fsync(dst.fileno())
            os.replace(temp_destination, destination_path)
        except BaseException:
            try:
                temp_destination.unlink(missing_ok=True)
            except OSError:
                pass
            raise

    def _merge_batch(self):
        if self._cancelled:
            return
        move = self.move_checkbox.isChecked()
        batch_end = min(self._merge_index + self.BATCH_SIZE, len(self._merge_list))
        for index in range(self._merge_index, batch_end):
            candidate = self._merge_list[index]
            try:
                destination = self._unique_destination(candidate["image"].name)
                if move:
                    shutil.move(str(candidate["image"]), str(destination))
                else:
                    self._copy_one(candidate["image"], destination)
                if candidate["text"] is not None:
                    text_destination = destination.with_suffix(".txt")
                    if move:
                        shutil.move(str(candidate["text"]), str(text_destination))
                    else:
                        self._copy_one(candidate["text"], text_destination)
                self._merged_count += 1
            except OSError as exc:
                self._merge_errors.append(f"{candidate['image'].name}: {exc}")
        self._merge_index = batch_end
        self.progress_bar.setValue(self._merge_index)
        if self._merge_index < len(self._merge_list):
            QTimer.singleShot(0, self._merge_batch)
        else:
            self.progress_bar.setVisible(False)
            self.scan_button.setEnabled(True)
            report = [f"Merged {self._merged_count} image(s)."]
            if self._merge_errors:
                report.append(f"{len(self._merge_errors)} failed - see details.")
            self.status_label.setText(" ".join(report))
            if self._merge_errors:
                QMessageBox.warning(
                    self, "Merge Directories",
                    "Some files could not be merged:\n\n" + "\n".join(self._merge_errors[:20])
                )
            self.owner.load_directory(self.target_directory)
