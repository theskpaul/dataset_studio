from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QFileDialog, QMessageBox


class DirectoryNavigationMixin:
    def load_directory_dialog(self):
        directory = QFileDialog.getExistingDirectory(
            self, "Select a directory", str(Path.home())
        )
        if directory:
            self._open_directory_as_root(Path(directory))

    def reload_directory(self):
        directory = self._current_directory_path
        if directory is None and self.pairs:
            directory = self.pairs[0].image_path.parent
        if directory is None:
            return
        current_path = self.current_pair.image_path if self.current_pair else None
        current_index = self.pairs.index(self.current_pair) if self.current_pair in self.pairs else None
        unsaved = self.text_edit.toPlainText() if self.current_pair else ""
        self.load_directory(directory, preserve_current=(current_path, unsaved, current_index))

    def _current_directory(self):
        """Return the authoritative directory currently loaded in the workspace."""
        if getattr(self, "_current_directory_path", None) is not None:
            return Path(self._current_directory_path)
        return self.pairs[0].image_path.parent if self.pairs else None

    def _open_directory_as_root(self, directory: Path):
        """Open a directory as a new dataset root and reset in-app navigation."""
        try:
            directory = Path(directory).expanduser().resolve(strict=True)
            if not directory.is_dir():
                raise NotADirectoryError(f"Not a directory: {directory}")
        except (OSError, RuntimeError) as exc:
            QMessageBox.critical(self, "Could not read directory", str(exc))
            return
        self._pending_directory_navigation = (directory, True)
        self._directory_navigation_pending_index = None
        self.load_directory(directory)

    def _navigate_to_directory(self, directory: Path):
        """Navigate within the current dataset root, recording Back history."""
        try:
            directory = Path(directory).expanduser().resolve(strict=True)
            if not directory.is_dir():
                raise NotADirectoryError(f"Not a directory: {directory}")
        except (OSError, RuntimeError) as exc:
            QMessageBox.critical(self, "Could not read directory", str(exc))
            return
        root = getattr(self, "_dataset_root_directory", None)
        if root is not None:
            try:
                directory.relative_to(root)
            except ValueError:
                QMessageBox.warning(self, "Directory Navigation", "That directory is outside the current dataset root.")
                return
        current = self._current_directory()
        if current is not None and directory == current:
            return
        self._pending_directory_navigation = (directory, False)
        self._directory_navigation_pending_index = None
        self.load_directory(directory)

    def _navigate_directory_back(self):
        """Navigate to the previous in-app directory without creating a new history entry."""
        history = getattr(self, "_directory_navigation_history", [])
        index = getattr(self, "_directory_navigation_index", -1)
        if index <= 0 or index >= len(history):
            return
        target_index = index - 1
        target = Path(history[target_index])
        self._pending_directory_navigation = (target, False)
        self._directory_navigation_pending_index = target_index
        self.load_directory(target)

    def _apply_pending_directory_navigation(self, directory: Path):
        """Commit successful directory navigation to the in-app history."""
        pending_navigation = getattr(self, "_pending_directory_navigation", None)
        pending_index = getattr(self, "_directory_navigation_pending_index", None)
        if pending_navigation is None or Path(pending_navigation[0]).resolve() != directory:
            if self._dataset_root_directory is None:
                self._dataset_root_directory = directory
                self._directory_navigation_history = [str(directory)]
                self._directory_navigation_index = 0
            return

        target, reset = pending_navigation
        target = Path(target).resolve()
        if reset or not self._directory_navigation_history:
            self._directory_navigation_history = [str(target)]
            self._directory_navigation_index = 0
            self._dataset_root_directory = target
        elif pending_index is not None:
            # Back/explicit history navigation moves the cursor only; it must
            # never append a duplicate destination to the history.
            if 0 <= pending_index < len(self._directory_navigation_history):
                self._directory_navigation_index = pending_index
        else:
            # New child/sibling navigation discards the old forward branch.
            history = self._directory_navigation_history[: self._directory_navigation_index + 1]
            if not history or Path(history[-1]).resolve() != target:
                history.append(str(target))
            self._directory_navigation_history = history
            self._directory_navigation_index = len(history) - 1

        self._pending_directory_navigation = None
        self._directory_navigation_pending_index = None

    def _update_directory_navigation_ui(self):
        """Refresh the Images/Directories views for the current filesystem location."""
        directory = self._current_directory()
        if directory is None:
            self.directory_view_tabs.hide()
            self.directory_back_button.hide()
            self.images_count_label.show()
            self._clear_directory_cards()
            self.thumbnail_view_stack.setCurrentWidget(self.thumbnails)
            return

        self._invalidate_tree_counts()
        directories = self._dataset_groups()
        self.images_count_label.setText(f"Images ({len(self.pairs)})")
        has_back = getattr(self, "_directory_navigation_index", -1) > 0
        self.directory_back_button.setVisible(has_back)
        self.directory_back_button.setEnabled(has_back)

        if not directories:
            self.directory_view_tabs.hide()
            self.images_count_label.show()
            self.thumbnail_view_stack.setCurrentWidget(self.thumbnails)
            self._directory_view_mode = "images"
            self._clear_directory_cards()
            return

        self.images_count_label.hide()
        self.directory_view_tabs.blockSignals(True)
        while self.directory_view_tabs.count() > 0:
            self.directory_view_tabs.removeTab(0)
        if self.pairs:
            image_tab = self.directory_view_tabs.addTab(f"Images ({len(self.pairs)})")
            self.directory_view_tabs.setTabData(image_tab, "images")
        directory_tab = self.directory_view_tabs.addTab(f"Directories ({len(directories)})")
        self.directory_view_tabs.setTabData(directory_tab, "directories")
        if self._directory_view_mode == "directories" or not self.pairs:
            target_index = directory_tab
        else:
            target_index = image_tab
        self.directory_view_tabs.setCurrentIndex(target_index)
        self.directory_view_tabs.blockSignals(False)
        self.directory_view_tabs.show()
        self._populate_directories_list(directories)
        self._directory_view_tab_changed(self.directory_view_tabs.currentIndex())

    def open_parent_directory(self):
        self._navigate_directory_back()
