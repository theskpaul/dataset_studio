from __future__ import annotations

import os
import sys

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication, QFrame, QMenu, QPushButton, QToolButton, QVBoxLayout
from shiboken6 import isValid as shiboken_is_valid


class ToolbarMixin:
    def _setup_primary_toolbar_actions(self):
        """Create the compact toolbar from the same QActions used by menus."""
        layout = getattr(self, "header_toolbar_layout", None)
        if layout is None:
            return
    
        def add_action_button(key, text, primary=False):
            spec = self._toolbar_specs[key]
            button = QPushButton(text or spec["text"])
            button.setObjectName("toolbarPrimary" if primary else "toolbarButton")
            button.setMinimumHeight(30)
            button.setIcon(spec["icon"])
            # Handler is called directly: no QAction is involved at click
            # time, so a dead/replaced QAction cannot break the button.
            button.clicked.connect(lambda checked=False, h=spec["handler"]: h())
            button.setEnabled(self._toolbar_enabled.get(key, False))
            layout.addWidget(button)
            self._toolbar_button_keys.append((button, key))
            return button

        def add_more_menu_proxy(key):
            spec = self._toolbar_specs[key]
            proxy = QAction(spec["icon"], spec["text"], self.toolbar_more_menu)
            proxy.setEnabled(self._toolbar_enabled.get(key, False))
            proxy.triggered.connect(lambda checked=False, h=spec["handler"]: h())
            self.toolbar_more_menu.addAction(proxy)
            self._more_menu_proxy_pairs.append((proxy, key))
            return proxy

        self._toolbar_button_keys = []
        # The toolbar holds only what acts on the WHOLE dataset (all images / all captions).
        # Per-image actions are the floating buttons beside the image, and per-caption actions
        # are the drop-down beside Save.
        self.browse_button = add_action_button("browse", "Browse", primary=True)
        self.tag_manager_button = add_action_button("tag_manager", "Tag Manager")
        self.find_replace_button = add_action_button("find_replace", "Find / Replace")
        self.undo_button_toolbar = add_action_button("undo", "Undo")
        self.redo_button_toolbar = add_action_button("redo", "Redo")

        self.toolbar_more_button = QToolButton()
        self.toolbar_more_button.setText("Dataset Tools")
        self.toolbar_more_button.setPopupMode(QToolButton.InstantPopup)
        self.toolbar_more_button.setObjectName("toolbarButton")
        self.toolbar_more_button.setMinimumHeight(30)
        self.toolbar_more_menu = QMenu(self.toolbar_more_button)
        self._more_menu_proxy_pairs = []
        for key in ("reload", "batch_rename", "batch_scale", "batch_ai"):
            add_more_menu_proxy(key)
        self.toolbar_more_menu.addSeparator()
        for key in ("tag_stats", "duplicates", "similarity", "dataset_health"):
            add_more_menu_proxy(key)
        self.toolbar_more_menu.addSeparator()
        for key in ("create_group", "merge"):
            add_more_menu_proxy(key)
        self._build_extra_tool_menus(self.toolbar_more_menu)
        self.toolbar_more_button.setMenu(self.toolbar_more_menu)
        layout.addWidget(self.toolbar_more_button)

        self._toolbar_action_buttons = [
            self.browse_button, self.tag_manager_button, self.find_replace_button,
            self.undo_button_toolbar, self.redo_button_toolbar, self.toolbar_more_button,
        ]
        self._build_image_tool_buttons()
        self._build_caption_menu()
        # Compatibility aliases for older code paths and state handling.
        self.reload_button = self.reload_action
        self.mirror_button = self.mirror_action
        self.scale_button = self.scale_action
        self.scale_down_button = self.scale_action
        self.batch_rename_button = self.batch_rename_action

    # ---- the rest of the menu bar, reachable from the window (Dataset Tools drop-down) --------
    # (submenu title, [(entry text, handler name, menu-bar action that holds its enabled state)])
    EXTRA_TOOL_ENTRIES = (
        ("Captions and Export", (
            ("Caption Storage…", "choose_caption_storage", "storage_action"),
            ("Captions Waiting for Images…", "open_pending_captions", "pending_captions_action"),
            ("Export Captions as CSV…", "export_captions_csv", "export_csv_action"),
            ("Replace Captions from CSV…", "import_captions_csv", "import_csv_action"),
            ("Export Dataset as ZIP…", "export_dataset_zip", "export_zip_action"),
            ("Export Project…", "export_project", "export_project_action"))),
        ("Content Rating", (
            ("Check Current Image Content Rating", "check_current_content_rating", "check_content_rating_action"),
            ("Recheck All Content Ratings…", "recheck_all_content_ratings", "recheck_content_ratings_action"),
            ("Pre-Upload Check…", "open_pre_upload_check", "pre_upload_check_action"))),
        ("History", (
            ("Undo History…", "open_undo_history", "undo_history_action"),
            ("Image History…", "show_image_history", "image_history_action"),
            ("Dataset History…", "show_dataset_history", "dataset_history_action"))),
        ("Files and Folders", (
            ("Clean Up Duplicate Originals…", "cleanup_duplicate_originals", "cleanup_originals_action"),
            ("Show Image in File Manager", "_open_current_folder", "open_folder_action"))),
        ("Settings and Help", (
            ("Keyboard Shortcuts…", "open_shortcut_mapper", "shortcuts_action"),
            ("About Dataset Studio", "show_about", None))),
    )

    def _build_extra_tool_menus(self, menu):
        """Every menu-bar command that has no button of its own, as sub-menus of Dataset Tools.

        Handlers are called directly (never through a QAction of the menu bar, see _setup_menu_bar); the
        enabled state is copied from the menu-bar action each time the drop-down opens.
        """
        self._extra_tool_entries = []
        self._extra_tool_menus = []
        menu.addSeparator()
        for title, entries in self.EXTRA_TOOL_ENTRIES:
            submenu = menu.addMenu(title)
            self._extra_tool_menus.append(submenu)
            if title == "Files and Folders":
                self._build_open_group_menu(submenu)
            for text, handler, source in entries:
                action = submenu.addAction(text)
                action.triggered.connect(lambda checked=False, name=handler: getattr(self, name)())
                self._extra_tool_entries.append((action, source))
        menu.aboutToShow.connect(self._sync_extra_tool_entries)

    def _build_open_group_menu(self, parent_menu):
        self.groups_gui_menu = parent_menu.addMenu("Open Group")
        self.groups_gui_menu.aboutToShow.connect(self._fill_groups_gui_menu)

    def _fill_groups_gui_menu(self):
        menu = self.groups_gui_menu
        menu.clear()
        directory = self._current_directory()
        if directory is not None and directory.parent != directory:
            menu.addAction(f"↑ Parent ({directory.parent.name or directory.parent})").triggered.connect(self.open_parent_directory)
            menu.addSeparator()
        groups = self._dataset_groups() if directory is not None else []
        if not groups:
            menu.addAction("(no groups yet)").setEnabled(False)
        for name, path, count in groups:
            menu.addAction(f"{name}  ({count})").triggered.connect(lambda checked=False, p=path: self.open_group(p))

    def _sync_extra_tool_entries(self):
        for action, source in getattr(self, "_extra_tool_entries", []):
            if not shiboken_is_valid(action):
                continue
            original = getattr(self, source, None) if source else None
            action.setEnabled(original is None or not shiboken_is_valid(original) or original.isEnabled())

    # ---- floating per-image buttons (beside the picture) ------------------------------------
    IMAGE_TOOLS = (
        ("mirror", "Mirror", "Make a mirrored copy of this image"),
        ("crop", "Crop", "Crop this image"),
        ("scale", "Scale", "Scale this image"),
        ("rename", "Rename", "Rename this image (its caption follows)"),
        ("mark", "Mark", "Mark this image for update, or clear its tasks"),
        ("history", "History", "What was done to this image, with restore"),
        ("delete", "Delete", "Move this image and its caption to the Trash"),
    )

    def _build_image_tool_buttons(self):
        slot = getattr(self, "image_tools_slot", None)
        if slot is None:
            return
        panel = QFrame()
        panel.setObjectName("floatingTools")
        panel.setAttribute(Qt.WA_StyledBackground, True)
        column = QVBoxLayout(panel)
        column.setContentsMargins(6, 8, 6, 8)
        column.setSpacing(4)
        self.image_tool_buttons = {}
        for key, label, tip in self.IMAGE_TOOLS:
            spec = self._toolbar_specs[key]
            button = QToolButton()
            button.setObjectName("imageToolButton")
            button.setText(label)
            button.setToolTip(tip)
            button.setIcon(spec["icon"])
            button.setIconSize(QSize(22, 22))
            button.setAutoRaise(True)
            button.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            button.setFixedSize(66, 54)
            button.setEnabled(self._toolbar_enabled.get(key, False))
            button.clicked.connect(lambda checked=False, h=spec["handler"]: h())
            column.addWidget(button)
            self._toolbar_button_keys.append((button, key))
            self.image_tool_buttons[key] = button
        column.addStretch(0)
        slot.addStretch(1)
        slot.addWidget(panel)
        slot.addStretch(1)
        self.image_tools_panel = panel
        self.mark_toolbar_button = self.image_tool_buttons["mark"]

    # ---- caption drop-down (beside Save): acts on this image's caption only -------------------
    def _build_caption_menu(self):
        button = getattr(self, "caption_menu_button", None)
        if button is None:
            return
        menu = QMenu(button)
        self._caption_menu_actions = []

        def add(text, handler, always=False):
            action = QAction(text, menu)
            action.triggered.connect(lambda checked=False, h=handler: h())
            menu.addAction(action)
            self._caption_menu_actions.append(action)
            return action

        self.caption_generate_action = add("Generate Caption with AI…", self.generate_ai_text)
        menu.addSeparator()
        self.caption_copy_action = add("Copy Caption", lambda: QApplication.clipboard().setText(self.text_edit.toPlainText()))
        self.caption_paste_action = add("Paste Over Caption (not saved yet)", lambda: self.text_edit.setPlainText(QApplication.clipboard().text()))
        self.caption_clear_action = add("Clear Caption (not saved yet)", lambda: self.text_edit.clear())
        menu.addSeparator()
        self.caption_revert_action = add("Revert to Saved Caption", self.reset_edit_text)
        self.caption_open_action = add("Show Caption File in File Manager", self._show_current_caption_file)
        button.setMenu(menu)
        self.caption_menu = menu

    def _set_toolbar_flag(self, key, value):
        """Set one toolbar entry's enabled flag and refresh the toolbar."""
        if not hasattr(self, "_toolbar_enabled"):
            return
        self._toolbar_enabled[key] = bool(value)
        self._sync_toolbar_buttons()

    def _sync_toolbar_buttons(self):
        """Apply self._toolbar_enabled to every toolbar button and More-menu
        entry. The table is the single source of truth: QActions are never
        consulted, because on a real KDE Plasma/Wayland session they were
        found to be dead objects (see _setup_menu_bar)."""
        flags = getattr(self, "_toolbar_enabled", None)
        if flags is None:
            return
        debug = bool(os.environ.get("DATASET_STUDIO_DEBUG_TOOLBAR"))
        for button, key in getattr(self, "_toolbar_button_keys", []):
            if shiboken_is_valid(button):
                button.setEnabled(bool(flags.get(key, False)))
                if debug:
                    print(f"[toolbar-debug] {key}: flag={flags.get(key)} button.isEnabled()={button.isEnabled()}", file=sys.stderr)
        for proxy, key in getattr(self, "_more_menu_proxy_pairs", []):
            if shiboken_is_valid(proxy):
                proxy.setEnabled(bool(flags.get(key, False)))
