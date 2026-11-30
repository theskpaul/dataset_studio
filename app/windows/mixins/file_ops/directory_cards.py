from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QCursor, QFont
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMenu, QSizePolicy, QStyle, QVBoxLayout, QWidget

from .directory_card import DirectoryCard


class DirectoryCardsMixin:
    # ---- selecting and rejecting folders (2.14.21) ------------------------------------------------------------------
    def _directory_card_widgets(self):
        layout = getattr(self, "directory_cards_layout", None)
        if layout is None:
            return []
        return [layout.itemAt(i).widget() for i in range(layout.count()) if isinstance(layout.itemAt(i).widget(), DirectoryCard)]

    def _selected_directory_paths(self):
        return [card.path for card in self._directory_card_widgets() if card.selected]

    def _refresh_directory_card_states(self):
        """Selection and Reject look of every card (after a click, a reject, a reload)."""
        chosen = self.__dict__.get("_selected_directory_keys", set())
        for card in self._directory_card_widgets():
            card.set_selected(str(card.path) in chosen)
            card.set_rejected(self._is_directory_rejected(card.path))

    def _directory_card_modifier_click(self, path, modifiers):
        """Ctrl-click toggles one folder, Shift-click selects the range from the last one clicked; a plain click opens."""
        cards = self._directory_card_widgets()
        keys = [str(card.path) for card in cards]
        key = str(path)
        chosen = set(self.__dict__.get("_selected_directory_keys", set()))
        if modifiers & Qt.ShiftModifier and self.__dict__.get("_directory_anchor") in keys and key in keys:
            lo, hi = sorted((keys.index(self._directory_anchor), keys.index(key)))
            chosen = set(keys[lo:hi + 1])
        else:
            chosen ^= {key}
            self._directory_anchor = key
        self._selected_directory_keys = chosen
        self._refresh_directory_card_states()

    def _clear_directory_selection(self):
        self._selected_directory_keys = set()
        self._directory_anchor = None

    def _clear_directory_cards(self):
        if not hasattr(self, "directory_cards_layout"):
            return
        self._clear_directory_selection()
        while self.directory_cards_layout.count() > 1:
            item = self.directory_cards_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        if self.directory_cards_layout.count() == 0:
            self.directory_cards_layout.addStretch(1)

    def _directory_subdirectory_count(self, directory: Path) -> int:
        try:
            return sum(1 for entry in directory.iterdir() if entry.is_dir() and not entry.name.startswith(".") and entry.name not in self._GROUP_RESERVED_NAMES)
        except OSError:
            return 0

    def _make_directory_card(self, name: str, path: Path, image_count: int) -> QWidget:
        card = DirectoryCard(path)
        card.clicked.connect(self._navigate_to_directory)
        card.modifier_clicked.connect(self._directory_card_modifier_click)
        card.context_requested.connect(self._directory_context_menu)
        card.set_rejected(self._is_directory_rejected(path))

        layout = QHBoxLayout(card)
        layout.setContentsMargins(10, 7, 10, 7)
        layout.setSpacing(10)

        # The icon occupies a fixed column on every card, matching the image
        # strip's left-thumbnail/right-metadata visual hierarchy.
        icon_label = QLabel()
        icon_label.setAlignment(Qt.AlignCenter)
        icon_label.setFixedSize(72, 72)
        icon_label.setPixmap(self._theme_icon("folder", QStyle.StandardPixmap.SP_DirIcon).pixmap(64, 64))     # the desktop's own folder icon, untinted
        icon_label.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        layout.addWidget(icon_label, 0, Qt.AlignVCenter)

        info = QVBoxLayout()
        info.setContentsMargins(0, 0, 0, 0)
        info.setSpacing(1)

        name_label = QLabel(name)
        name_label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        name_label.setWordWrap(True)
        name_label.setToolTip(name)
        name_label.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        name_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        name_label.setFixedHeight(32)
        name_font = QFont(name_label.font())
        name_font.setBold(True)
        name_label.setFont(name_font)
        info.addWidget(name_label)

        card.stat_labels = {}
        for key, icon in (("images", "🖼"), ("captions", "📝"), ("folders", "📁")):
            stat = QLabel()
            stat.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            stat.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            stat.setFixedHeight(18)
            info.addWidget(stat)
            card.stat_labels[key] = stat
        self._fill_card_stats(card, image_count, None, self._directory_subdirectory_count(path), None)

        layout.addLayout(info, 1)
        return card

    def _directory_context_menu(self, path):
        chosen_keys = self.__dict__.get("_selected_directory_keys", set())
        if str(path) not in chosen_keys:                     # right-click on a card outside the selection selects just that card
            self._selected_directory_keys = {str(path)}
            self._directory_anchor = str(path)
            self._refresh_directory_card_states()
        paths = self._selected_directory_paths() or [path]
        many = len(paths) > 1
        menu = QMenu(self)
        open_action = None
        if not many:
            open_action = menu.addAction(self._theme_icon("folder-open", QStyle.StandardPixmap.SP_DirOpenIcon), "Open")
        all_rejected = all(self._is_directory_rejected(p) for p in paths)
        if all_rejected:
            reject_action = menu.addAction("Include in Export Again" if not many else f"Include {len(paths)} Folders in Export Again")
        else:
            reject_action = menu.addAction("Reject Folder (leave out of export)" if not many else f"Reject {len(paths)} Folders (leave out of export)")
        delete_action = None
        if not many:
            menu.addSeparator()
            delete_action = menu.addAction(self._theme_icon("edit-delete", QStyle.StandardPixmap.SP_TrashIcon), "Move to Trash…")
        chosen = menu.exec(QCursor.pos())
        if chosen is None:
            return
        if chosen is open_action:
            self._navigate_to_directory(path)
        elif chosen is reject_action:
            self.set_directories_rejected(paths, not all_rejected)
        elif chosen is delete_action:
            self.delete_directory(path)

    def _populate_directories_list(self, directories=None):
        """Populate a compact horizontal directory-card browser."""
        if not hasattr(self, "directory_cards_layout"):
            return
        if directories is None:
            directories = self._dataset_groups()
        self._clear_directory_cards()
        # Remove the trailing stretch temporarily so cards can be appended before it.
        if self.directory_cards_layout.count() and self.directory_cards_layout.itemAt(self.directory_cards_layout.count() - 1).spacerItem() is not None:
            self.directory_cards_layout.takeAt(self.directory_cards_layout.count() - 1)
        for name, path, count in directories:
            self.directory_cards_layout.addWidget(self._make_directory_card(name, path, count))
        self.directory_cards_layout.addStretch(1)
        self._refresh_directory_card_states()
        current = self._current_directory()
        self._request_tree_counts([path for _name, path, _count in directories] + ([current] if current is not None else []))

    def _directory_view_tab_changed(self, index):
        if not hasattr(self, "thumbnail_view_stack"):
            return
        tab_kind = self.directory_view_tabs.tabData(index) if index >= 0 else None
        if tab_kind == "directories" and self.directory_view_tabs.isVisible():
            self._directory_view_mode = "directories"
            self._populate_directories_list()
            self.thumbnail_view_stack.setCurrentWidget(self.directories_page)
        else:
            self._directory_view_mode = "images"
            self.thumbnail_view_stack.setCurrentWidget(self.thumbnails)
        self._sync_thumbnail_stack_height()

    def _sync_thumbnail_stack_height(self):
        """One height for the strip, in the Images view and in the Directories view (2.14.20).

        The Directories view needs room for the cards and the whole-tree summary row; the picture strip used to be shorter, so
        the strip grew and shrank on every tab change. Both views now live in a stack of the same fixed height (the taller of
        the two), computed from the layout, and the picture strip fills it.
        """
        stack = getattr(self, "thumbnail_view_stack", None)
        if stack is None:
            return
        height = 138
        layout = getattr(getattr(self, "directories_page", None), "layout", lambda: None)()
        label = getattr(self, "directory_tree_label", None)
        if layout is not None and label is not None:
            margins = layout.contentsMargins()
            # page = margins + the 138 px card strip + spacing + the summary row
            height = max(height, margins.top() + self.directory_cards_scroll.height() + layout.spacing()
                         + label.height() + margins.bottom())
        self._strip_height = height                      # what the hide/show button slides back to (2.16.0)
        if getattr(self, "strip_collapsed", False):
            return                                       # hidden: stays hidden until the button is pressed
        if stack.height() != height or stack.minimumHeight() != height or stack.maximumHeight() != height:
            stack.setFixedHeight(height)

    # ---- whole-tree counts (sub-folders count as part of the folder's tree) ----------------
    def _fill_card_stats(self, card, direct_images, captions, folders, tree_images):
        """Show a card's numbers. ``None`` means "still counting" (direct numbers are shown meanwhile)."""
        images = direct_images if tree_images is None else tree_images
        text = f"🖼 {images} images" + (f" ({direct_images} here)" if images != direct_images else "")
        card.stat_labels["images"].setText(text)
        card.stat_labels["captions"].setText(f"📝 {'…' if captions is None else captions} captions")
        card.stat_labels["folders"].setText(f"📁 {folders} directories")
        tip = "Counts include everything in sub-folders" + ("" if tree_images is not None else " (still counting…)")
        for label in card.stat_labels.values():
            label.setToolTip(tip)

    def _request_tree_counts(self, paths):
        """Count each folder's whole tree in the background; cached until the dataset changes."""
        from ....workers import TreeCountSignals, TreeCountTask
        from PySide6.QtCore import QThreadPool
        signals = self.__dict__.get("_tree_count_signals")
        if signals is None:
            signals = self._tree_count_signals = TreeCountSignals(self)
            signals.done.connect(self._tree_counts_ready)
        cache = self.__dict__.setdefault("_tree_count_cache", {})
        generation = self.__dict__.setdefault("_tree_count_generation", 0)
        for path in paths:
            key = str(path)
            if key in cache:
                self._tree_counts_ready(key, cache[key], generation)
            else:
                QThreadPool.globalInstance().start(TreeCountTask(path, generation, signals))

    def _tree_counts_ready(self, path, counts, generation):
        if generation != self.__dict__.get("_tree_count_generation", 0):
            return                                        # the dataset changed while counting
        self.__dict__.setdefault("_tree_count_cache", {})[str(path)] = counts
        current = self._current_directory()
        if current is not None and str(current) == str(path):
            label = getattr(self, "directory_tree_label", None)
            if label is not None:
                label.setText(
                    f"This folder and everything under it: {counts.images} images, {counts.captions} captions, "
                    f"{counts.folders} directories")
            return
        layout = getattr(self, "directory_cards_layout", None)
        for index in range(layout.count() if layout is not None else 0):
            card = layout.itemAt(index).widget()
            if card is not None and str(getattr(card, "path", "")) == str(path):
                self._fill_card_stats(card, counts.direct_images, counts.captions, counts.folders, counts.images)

    def _invalidate_tree_counts(self):
        self._tree_count_generation = self.__dict__.get("_tree_count_generation", 0) + 1
        self._tree_count_cache = {}
