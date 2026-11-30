from __future__ import annotations

import os
import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QKeySequence
from PySide6.QtWidgets import QApplication, QMenu, QMenuBar, QMessageBox, QStyle
from shiboken6 import isValid as shiboken_is_valid

from ....core import APP_VERSION
from ....shortcut_mapper import CLEARED_SHORTCUT, action_key, ShortcutMapperDialog


class MenuBarMixin:
    def _setup_menu_bar(self):
        # Build the entire menu bar - every QMenu/QAction, their icons, and
        # their shortcuts - on a QMenuBar instance that is NOT yet attached to
        # this QMainWindow, and only call self.setMenuBar(...) once
        # construction is completely finished (see the end of this method).
        #
        # On Linux desktops with a "global menu" widget (KDE Plasma's
        # Application Menu / appmenu-qt6, or similar Unity/GNOME
        # integrations), Qt hands a window's menu bar to an out-of-process
        # DBus menu exporter as soon as that menu bar becomes part of a shown
        # top-level window. That exporter then walks and mutates the very
        # same QAction/QMenu objects we are building below (icons, shortcuts,
        # per-item enabled state), from outside our control flow. Racing
        # dozens of addAction()/addMenu() calls plus icon/shortcut passes
        # against that external exporter is what produces the
        # "libshiboken: Internal C++ object (QAction) already deleted" crash
        # family (2.13.3-2.13.5) - no Python code here ever deletes them.
        #
        # Earlier releases (2.13.3-2.13.6) fought this by permanently forcing
        # the menu bar to stay in-window (AA_DontUseNativeMenuBar +
        # setNativeMenuBar(False)), which sidesteps the race but also
        # disables the global menu entirely, even on desktops that provide
        # one. Keeping the menu bar detached until it is fully populated
        # removes the race at its source instead: Qt cannot export a menu bar
        # that isn't attached to a window yet, so by the time it can be
        # exported the structure is complete and stable. This restores the
        # original design intent - global menu when the session supports it,
        # in-app menu bar otherwise - via Qt's normal auto-detection.
        menu_bar = QMenuBar()
        self._global_menus = []
        # Order matters: menus, then icons/shortcuts, then the toolbar snapshot, then attach.
        self._build_file_menu(menu_bar)
        self._build_edit_menu(menu_bar)
        self._build_view_menu(menu_bar)
        self._build_dataset_menu(menu_bar)
        self._build_image_menu(menu_bar)
        self._build_ai_menu(menu_bar)
        self._build_marks_menu(menu_bar)
        self._build_tools_menu(menu_bar)
        self._build_settings_menu(menu_bar)
        self._build_help_menu(menu_bar)
        self._decorate_menu_bar(menu_bar)
        toolbar_sources = self._snapshot_toolbar_sources()
        self._adopt_menu_bar(menu_bar, toolbar_sources)

    def _build_file_menu(self, menu_bar):
        """File menu: open, previous directories, import, reload, quit."""
        # File: dataset navigation and project-level file operations.
        file_menu = menu_bar.addMenu("File")
        self._global_menus.append(file_menu)
        self.open_directory_action = file_menu.addAction(self._theme_icon("folder-open", QStyle.StandardPixmap.SP_DirOpenIcon), "Open Directory…")
        self.open_directory_action.triggered.connect(self.load_directory_dialog)
        self.previous_directories_menu = file_menu.addMenu("Previous Directories")
        # Submenus created via addMenu() need the same persistent Python
        # reference as top-level menus (see _global_menus above) or their
        # wrapper can be reclaimed and leave the C++ QMenu dangling.
        self._global_menus.append(self.previous_directories_menu)
        self.import_image_action = file_menu.addAction("Import Images…")
        self.import_image_action.triggered.connect(self.import_images)
        self.reload_action = file_menu.addAction("Reload")
        self.reload_action.setShortcut(QKeySequence("Ctrl+R"))
        self.reload_action.setShortcutContext(Qt.WindowShortcut)
        self.reload_action.triggered.connect(self.reload_directory)
        file_menu.addSeparator()
        quit_action = file_menu.addAction("Quit")
        quit_action.setShortcut(QKeySequence("Ctrl+Q"))
        quit_action.setShortcutContext(Qt.WindowShortcut)
        quit_action.triggered.connect(self.close)

    def _build_edit_menu(self, menu_bar):
        """Edit menu: save, revert, copy caption, find and replace."""
        # Edit: commands that operate on the current caption/editor.
        edit_menu = menu_bar.addMenu("Edit")
        self._global_menus.append(edit_menu)
        self.save_action = edit_menu.addAction(self._theme_icon("document-save", QStyle.StandardPixmap.SP_DialogSaveButton), "Save Caption")
        self.save_action.setShortcut(QKeySequence("Ctrl+S"))
        self.save_action.setShortcutContext(Qt.WindowShortcut)
        self.save_action.triggered.connect(self.save_current_text)
        self.revert_action = edit_menu.addAction("Revert Caption")
        self.revert_action.triggered.connect(self.reset_edit_text)
        self.copy_caption_action = edit_menu.addAction("Copy Caption")
        self.copy_caption_action.triggered.connect(lambda: QApplication.clipboard().setText(self.text_edit.toPlainText()))
        edit_menu.addSeparator()
        self.find_replace_action = edit_menu.addAction("Find and Replace Captions…")
        self.find_replace_action.triggered.connect(self.find_replace_captions)

    def _build_view_menu(self, menu_bar):
        """View menu: large view and browse mode."""
        # View: current-image presentation controls.
        view_menu = menu_bar.addMenu("View")
        self._global_menus.append(view_menu)
        self.view_large_action = view_menu.addAction("View Large")
        self.view_large_action.triggered.connect(self.show_large_image)
        self.browse_action = view_menu.addAction(self._theme_icon("view-grid", QStyle.StandardPixmap.SP_FileDialogDetailedView), "Browse Dataset…")
        self.browse_action.setShortcut(QKeySequence("Ctrl+B"))
        self.browse_action.setShortcutContext(Qt.WindowShortcut)
        self.browse_action.triggered.connect(self.open_browse_mode)
        self.toggle_strip_action = view_menu.addAction("Hide Image Strip")
        self.toggle_strip_action.setShortcut(QKeySequence("Ctrl+Shift+H"))
        self.toggle_strip_action.setShortcutContext(Qt.WindowShortcut)
        self.toggle_strip_action.triggered.connect(lambda checked=False: self.toggle_thumbnail_strip())
        view_menu.addSeparator()
        # Keyboard navigation. The plain arrow / Home / End / Page keys also work (see keyboard_nav.py),
        # but only when focus is not in a text box, list or slider; the Alt versions work everywhere.
        self.previous_image_action = view_menu.addAction("Previous Image")
        self.previous_image_action.setShortcut(QKeySequence("Alt+Left"))
        self.previous_image_action.triggered.connect(lambda: self._select_relative(-1))
        self.next_image_action = view_menu.addAction("Next Image")
        self.next_image_action.setShortcut(QKeySequence("Alt+Right"))
        self.next_image_action.triggered.connect(lambda: self._select_relative(1))
        self.first_image_action = view_menu.addAction("First Image")
        self.first_image_action.setShortcut(QKeySequence("Alt+Home"))
        self.first_image_action.triggered.connect(lambda: self._select_edge(False))
        self.last_image_action = view_menu.addAction("Last Image")
        self.last_image_action.setShortcut(QKeySequence("Alt+End"))
        self.last_image_action.triggered.connect(lambda: self._select_edge(True))
        view_menu.addSeparator()
        self.focus_caption_action = view_menu.addAction("Edit Caption (focus the caption box)")
        self.focus_caption_action.setShortcut(QKeySequence("Ctrl+E"))
        self.focus_caption_action.triggered.connect(self._focus_caption_box)
        self.focus_images_action = view_menu.addAction("Focus the Image Strip")
        self.focus_images_action.setShortcut(QKeySequence("Ctrl+Shift+E"))
        self.focus_images_action.triggered.connect(self._focus_image_strip)

    def _build_dataset_menu(self, menu_bar):
        """Dataset menu: caption storage, CSV and ZIP/project export."""
        # Dataset: storage and export/import operations.
        dataset_menu = menu_bar.addMenu("Dataset")
        self._global_menus.append(dataset_menu)
        self.storage_action = dataset_menu.addAction("Caption Storage…")
        self.storage_action.triggered.connect(self.choose_caption_storage)
        self.pending_captions_action = dataset_menu.addAction("Captions Waiting for Images…")
        self.pending_captions_action.triggered.connect(self.open_pending_captions)
        self.export_csv_action = dataset_menu.addAction("Export Captions as CSV…")
        self.export_csv_action.triggered.connect(self.export_captions_csv)
        self.import_csv_action = dataset_menu.addAction("Replace Captions from CSV…")
        self.import_csv_action.triggered.connect(self.import_captions_csv)
        dataset_menu.addSeparator()
        self.export_zip_action = dataset_menu.addAction("Export Dataset as ZIP…")
        self.export_zip_action.triggered.connect(self.export_dataset_zip)
        self.export_project_action = dataset_menu.addAction("Export Project…")
        self.export_project_action.triggered.connect(self.export_project)

    def _build_image_menu(self, menu_bar):
        """Image menu: mirror, crop, scale, rename, delete, undo, open folder."""
        # Image: destructive/transformative operations on the selected image.
        image_menu = menu_bar.addMenu("Image")
        self._global_menus.append(image_menu)
        self.mirror_action = image_menu.addAction("Mirror")
        self.mirror_action.triggered.connect(self.mirror_current_image)
        self.crop_action = image_menu.addAction(self._theme_icon("transform-crop", QStyle.StandardPixmap.SP_DialogOpenButton), "Crop…")
        self.crop_action.triggered.connect(self.open_crop_dialog)
        self.scale_action = image_menu.addAction("Scale Images…")
        self.scale_action.triggered.connect(self.scale_current_image)
        self.rename_action = image_menu.addAction("Rename")
        self.rename_action.triggered.connect(self.rename_current_image)
        self.delete_action = image_menu.addAction("Delete")
        self.delete_action.triggered.connect(self.delete_current_image)
        image_menu.addSeparator()
        self.undo_action = image_menu.addAction("Undo")
        self.undo_action.setShortcut(QKeySequence.Undo)
        self.undo_action.setEnabled(False)
        self.undo_action.triggered.connect(self.undo_last_operation)
        self.redo_action = image_menu.addAction("Redo")
        self.redo_action.setShortcuts([QKeySequence("Ctrl+Shift+Z"), QKeySequence("Ctrl+Y")])
        self.redo_action.setEnabled(False)
        self.redo_action.triggered.connect(self.redo_last_operation)
        self.undo_history_action = image_menu.addAction("Undo History…")
        self.undo_history_action.triggered.connect(self.open_undo_history)
        self.image_history_action = image_menu.addAction("Image History…")
        self.image_history_action.triggered.connect(self.show_image_history)
        self.dataset_history_action = image_menu.addAction("Dataset History…")
        self.dataset_history_action.triggered.connect(self.show_dataset_history)
        image_menu.addSeparator()
        self.open_folder_action = image_menu.addAction("Open in File Manager")
        self.open_folder_action.triggered.connect(self._open_current_folder)

    def _build_ai_menu(self, menu_bar):
        """AI menu: single and batch caption generation."""
        # AI: frequent generation commands. Model management remains Settings.
        ai_menu = menu_bar.addMenu("AI")
        self._global_menus.append(ai_menu)
        self.generate_ai_action = ai_menu.addAction(self._theme_icon("computer", QStyle.StandardPixmap.SP_ComputerIcon), "Generate Caption")
        self.generate_ai_action.triggered.connect(self.generate_ai_text)
        self.batch_ai_action = ai_menu.addAction("Generate for Untagged Images…")
        self.batch_ai_action.triggered.connect(self.generate_ai_for_untagged)

    def _build_marks_menu(self, menu_bar):
        """Marks menu: task marks, reject, custom marks."""
        # Marks: built-in, custom, and the special Reject mark.
        tasks_menu = menu_bar.addMenu("Marks")
        self._global_menus.append(tasks_menu)
        self.mark_task_action = tasks_menu.addAction(self._theme_icon("dialog-warning", QStyle.StandardPixmap.SP_MessageBoxWarning), "Needs Changes")
        self.mark_task_action.triggered.connect(self.toggle_fix_mark)
        for task in self._all_mark_types()[1:]:
            action = tasks_menu.addAction(task)
            action.triggered.connect(lambda checked=False, t=task: self.set_tasks_for_indices([self.pairs.index(self.current_pair)] if self.current_pair in self.pairs else [], t, t not in self._tasks_for_pair(self.current_pair) if self.current_pair else True))
        tasks_menu.addSeparator()
        reject_action = tasks_menu.addAction("Reject")
        reject_action.setCheckable(True)
        reject_action.triggered.connect(lambda checked=False: self.set_rejected_for_indices(self._reject_target_indices(), checked))
        self.manage_marks_action = tasks_menu.addAction("Manage Custom Marks…")
        self.manage_marks_action.triggered.connect(self.manage_custom_marks)
        self.clear_task_action = tasks_menu.addAction("Clear All Tasks")
        self.clear_task_action.triggered.connect(lambda: self.clear_tasks_for_indices([self.pairs.index(self.current_pair)] if self.current_pair in self.pairs else []))

    def _build_tools_menu(self, menu_bar):
        """Tools menu: tag manager/stats, duplicates, similarity, merge, groups, batch ops, ratings, health."""
        # Tools: less-frequent dataset operations.
        tools_menu = menu_bar.addMenu("Tools")
        self._global_menus.append(tools_menu)
        self.tag_manager_action = tools_menu.addAction(self._theme_icon("tag", QStyle.StandardPixmap.SP_FileDialogContentsView), "Tag Manager…")
        self.tag_manager_action.triggered.connect(self.open_tag_manager)
        self.tag_stats_action = tools_menu.addAction(self._theme_icon("view-statistics", QStyle.StandardPixmap.SP_FileDialogInfoView), "Tag Statistics…")
        self.tag_stats_action.triggered.connect(self.open_tag_stats)
        self.duplicates_action = tools_menu.addAction(self._theme_icon("edit-duplicate", QStyle.StandardPixmap.SP_FileLinkIcon), "Find Duplicate Images…")
        self.duplicates_action.triggered.connect(self.open_duplicates_finder)
        self.similarity_action = tools_menu.addAction(self._theme_icon("edit-find", QStyle.StandardPixmap.SP_FileDialogListView), "Find Similar to Current Image…")
        self.similarity_action.triggered.connect(lambda: self.open_similarity_search())
        self.merge_directories_action = tools_menu.addAction(self._theme_icon("folder-sync", QStyle.StandardPixmap.SP_DriveNetIcon), "Merge Directories…")
        self.merge_directories_action.triggered.connect(self.open_merge_directories)
        tools_menu.addSeparator()
        self.create_group_action = tools_menu.addAction(self._theme_icon("folder-new", QStyle.StandardPixmap.SP_FileDialogNewFolder), "Create Group…")
        self.create_group_action.triggered.connect(self.create_group)
        self.groups_menu = tools_menu.addMenu(self._theme_icon("folder", QStyle.StandardPixmap.SP_DirIcon), "Open Group")
        self._global_menus.append(self.groups_menu)
        self.groups_menu.aboutToShow.connect(self._rebuild_groups_menu)
        self.batch_rename_action = tools_menu.addAction("Batch Rename…")
        self.batch_rename_action.triggered.connect(self.batch_rename)
        self.cleanup_originals_action = tools_menu.addAction("Clean Up Duplicate Originals…")
        self.cleanup_originals_action.triggered.connect(self.cleanup_duplicate_originals)
        self.batch_scale_action = tools_menu.addAction("Batch Scale Images…")
        self.batch_scale_action.triggered.connect(self.batch_scale_images)
        self.check_content_rating_action = tools_menu.addAction("Check Current Image Content Rating")
        self.check_content_rating_action.triggered.connect(self.check_current_content_rating)
        self.recheck_content_ratings_action = tools_menu.addAction("Recheck All Content Ratings…")
        self.recheck_content_ratings_action.triggered.connect(self.recheck_all_content_ratings)
        self.dataset_health_action = tools_menu.addAction(self._theme_icon("view-statistics", QStyle.StandardPixmap.SP_FileDialogInfoView), "Dataset Health…")
        self.dataset_health_action.triggered.connect(self.open_dataset_health)
        self.pre_upload_check_action = tools_menu.addAction(self._theme_icon("dialog-ok-apply", QStyle.StandardPixmap.SP_DialogApplyButton), "Pre-Upload Check…")
        self.pre_upload_check_action.triggered.connect(self.open_pre_upload_check)

    def _build_settings_menu(self, menu_bar):
        """Settings menu: Preferences… (the Settings window) and Keyboard Shortcuts…"""
        # Settings: configuration only.
        settings_menu = menu_bar.addMenu("Settings")
        self._global_menus.append(settings_menu)
        self.preferences_action = settings_menu.addAction(self._theme_icon("preferences-system", QStyle.StandardPixmap.SP_FileDialogDetailedView), "Preferences…")
        self.preferences_action.setShortcut(QKeySequence("Ctrl+,"))
        self.preferences_action.triggered.connect(lambda: self.open_settings())
        self.shortcuts_action = settings_menu.addAction(self._theme_icon("preferences-desktop-keyboard-shortcuts", QStyle.StandardPixmap.SP_FileDialogDetailedView), "Keyboard Shortcuts…")
        self.shortcuts_action.triggered.connect(self.open_shortcut_mapper)

    def _build_help_menu(self, menu_bar):
        """Help menu."""
        help_menu = menu_bar.addMenu("Help")
        self._global_menus.append(help_menu)
        about_action = help_menu.addAction("About Dataset Studio")
        about_action.triggered.connect(self.show_about)

    def _decorate_menu_bar(self, menu_bar):
        """Icons and saved shortcuts, applied while the bar is still detached."""
        self._apply_menu_icons(menu_bar)
        self._apply_saved_shortcuts(menu_bar)

    def _snapshot_toolbar_sources(self):
        """Capture handler/icon/label for every toolbar entry while all QActions are alive.

        Returns the ``{key: (action_attr, handler)}`` table; fills ``self._toolbar_specs``
        and ``self._toolbar_enabled``. Must run before the toolbar is built and before
        ``setMenuBar`` (see the comment below for why).
        """
        # Capture everything the toolbar/More menu needs (handler, icon,
        # label) NOW, while every QAction is known to be alive. On a real
        # KDE Plasma/Wayland session (confirmed with the
        # DATASET_STUDIO_DEBUG_TOOLBAR diagnostic) these QActions were
        # already dead by the time the toolbar was built, which left every
        # toolbar button as an inert, permanently disabled placeholder. The
        # toolbar therefore never reads from, or triggers, a QAction again:
        # it only uses this table and self._toolbar_enabled.
        toolbar_sources = {
            "reload": ("reload_action", self.reload_directory),
            "save": ("save_action", self.save_current_text),
            "browse": ("browse_action", self.open_browse_mode),
            "mirror": ("mirror_action", self.mirror_current_image),
            "crop": ("crop_action", self.open_crop_dialog),
            "scale": ("scale_action", self.scale_current_image),
            "delete": ("delete_action", self.delete_current_image),
            "undo": ("undo_action", self.undo_last_operation),
            "generate": ("generate_ai_action", self.generate_ai_text),
            "mark": ("mark_task_action", self.toggle_fix_mark),
            "tag_manager": ("tag_manager_action", self.open_tag_manager),
            "tag_stats": ("tag_stats_action", self.open_tag_stats),
            "duplicates": ("duplicates_action", self.open_duplicates_finder),
            "similarity": ("similarity_action", self.open_similarity_search),
            "merge": ("merge_directories_action", self.open_merge_directories),
            "create_group": ("create_group_action", self.create_group),
            "batch_rename": ("batch_rename_action", self.batch_rename),
            "redo": ("redo_action", self.redo_last_operation),
            "find_replace": ("find_replace_action", self.find_replace_captions),
            "rename": ("rename_action", self.rename_current_image),
            "history": ("image_history_action", self.show_image_history),
            "batch_scale": ("batch_scale_action", self.batch_scale_images),
            "batch_ai": ("batch_ai_action", self.generate_ai_for_untagged),
            "dataset_health": ("dataset_health_action", self.open_dataset_health),
        }
        self._toolbar_specs = {}
        for key, (attr, handler) in toolbar_sources.items():
            action = getattr(self, attr, None)
            if action is not None and shiboken_is_valid(action):
                self._toolbar_specs[key] = {"handler": handler, "icon": action.icon(), "text": action.text()}
            else:
                self._toolbar_specs[key] = {"handler": handler, "icon": QIcon(), "text": key.replace("_", " ").title()}
        # Enabled state for the toolbar lives here, driven by
        # _set_dataset_action_states() / the undo stack, never by QActions.
        self._toolbar_enabled = {key: False for key in toolbar_sources}
        for key in ("tag_stats", "duplicates", "similarity", "create_group", "merge"):
            self._toolbar_enabled[key] = True
        self._toolbar_enabled["redo"] = False
        return toolbar_sources

    def _adopt_menu_bar(self, menu_bar, toolbar_sources):
        """Re-own every action to the window, then attach the finished menu bar - last."""
        self._debug_action_validity("before setMenuBar")
        # Give every action an owner that outlives the menu bar (the main
        # window) instead of leaving them owned by menus that a platform
        # global-menu integration may tear down.
        owned = list(self.global_actions(menu_bar))
        for attr, _handler in toolbar_sources.values():
            action = getattr(self, attr, None)
            if action is not None and shiboken_is_valid(action) and action not in owned:
                owned.append(action)
        for action in owned:
            if shiboken_is_valid(action):
                action.setParent(self)
        self._owned_actions = owned
        # Attach now that the menu bar is fully populated and stable. This is
        # the first moment Qt can hand it to a global-menu exporter (if this
        # session has one running) - against a complete structure, not one
        # still under construction, which is what eliminates the race.
        self.setMenuBar(menu_bar)
        self._debug_action_validity("after setMenuBar")
        self._refresh_previous_directories_menu()
        # Keep Python references to every QAction as well as its owning menu;
        # this prevents PySide from prematurely invalidating wrappers reused by
        # the toolbar and shortcut mapper during window construction.
        self._global_action_refs = self.global_actions(menu_bar)
        self._debug_action_validity("end of _setup_menu_bar")

    def _debug_action_validity(self, stage):
        if not os.environ.get("DATASET_STUDIO_DEBUG_TOOLBAR"):
            return
        names = ("save_action", "generate_ai_action", "mark_task_action", "browse_action",
                 "tag_manager_action", "crop_action", "undo_action", "mirror_action")
        state = ", ".join(f"{n}={'ok' if getattr(self, n, None) is not None and shiboken_is_valid(getattr(self, n)) else 'DEAD'}" for n in names)
        print(f"[toolbar-debug] {stage}: {state}", file=sys.stderr)

    def global_actions(self, menu_bar=None):
        menu_bar = menu_bar if menu_bar is not None else self.menuBar()
        actions = []
        def visit(menu):
            if not shiboken_is_valid(menu):
                return
            for action in menu.actions():
                if not shiboken_is_valid(action):
                    continue
                if action.menu() is not None:
                    visit(action.menu())
                elif not action.isSeparator() and action.text():
                    actions.append(action)
        for top in menu_bar.actions():
            if not shiboken_is_valid(top):
                continue
            if top.menu() is not None:
                visit(top.menu())
        return actions

    def shortcut_entries(self, menu_bar=None):
        """``[(menu title, action)]`` for the Keyboard Shortcuts window, in menu order.

        Leaves out the menus that are rebuilt on the fly (Previous Directories, Open Group): their
        entries are folder paths and group names, not commands, and they change between visits.
        """
        menu_bar = menu_bar if menu_bar is not None else self.menuBar()
        dynamic = [getattr(self, name, None) for name in ("previous_directories_menu", "groups_menu")]
        dynamic = [menu for menu in dynamic if menu is not None and shiboken_is_valid(menu)]
        entries = []

        def visit(menu, title):
            if not shiboken_is_valid(menu) or any(menu is other for other in dynamic):
                return
            for action in menu.actions():
                if not shiboken_is_valid(action):
                    continue
                if action.menu() is not None:
                    visit(action.menu(), title)
                elif not action.isSeparator() and action.text():
                    entries.append((title, action))

        for top in menu_bar.actions():
            if shiboken_is_valid(top) and top.menu() is not None:
                visit(top.menu(), top.text().replace("&", ""))
        return entries

    def _apply_saved_shortcuts(self, menu_bar=None):
        for action in self.global_actions(menu_bar):
            if not shiboken_is_valid(action):
                continue
            if action.property("defaultShortcut") is None:
                action.setProperty("defaultShortcut", action.shortcut())
            saved = self.settings.value("shortcuts/" + action_key(action), "")
            if saved == CLEARED_SHORTCUT:
                action.setShortcut(QKeySequence())        # the user removed this shortcut on purpose
            elif saved:
                action.setShortcut(QKeySequence(str(saved)))

    def open_shortcut_mapper(self):
        dialog = ShortcutMapperDialog(self, self)
        dialog.exec()
        dialog.deleteLater()

    def _apply_menu_icons(self, menu_bar=None):
        """Give every actionable global-menu item a theme-aware icon."""
        menu_bar = menu_bar if menu_bar is not None else self.menuBar()
        icon_names = {
            "open": ("folder-open", QStyle.StandardPixmap.SP_DirOpenIcon),
            "import": ("document-import", QStyle.StandardPixmap.SP_FileDialogStart),
            "export": ("document-export", QStyle.StandardPixmap.SP_DialogSaveButton),
            "save": ("document-save", QStyle.StandardPixmap.SP_DialogSaveButton),
            "reload": ("view-refresh", QStyle.StandardPixmap.SP_BrowserReload),
            "delete": ("edit-delete", QStyle.StandardPixmap.SP_TrashIcon),
            "rename": ("edit-rename", QStyle.StandardPixmap.SP_FileDialogDetailedView),
            "settings": ("configure", QStyle.StandardPixmap.SP_FileDialogDetailedView),
            "theme": ("preferences-desktop-theme", QStyle.StandardPixmap.SP_DesktopIcon),
            "about": ("help-about", QStyle.StandardPixmap.SP_MessageBoxInformation),
            "quit": ("application-exit", QStyle.StandardPixmap.SP_DialogCloseButton),
            "undo": ("edit-undo", QStyle.StandardPixmap.SP_ArrowBack),
            "copy": ("edit-copy", QStyle.StandardPixmap.SP_FileLinkIcon),
            "find": ("edit-find", QStyle.StandardPixmap.SP_FileDialogListView),
            "crop": ("transform-crop", QStyle.StandardPixmap.SP_DialogOpenButton),
            "scale": ("transform-scale", QStyle.StandardPixmap.SP_ArrowUp),
            "tag": ("tag", QStyle.StandardPixmap.SP_FileDialogContentsView),
            "folder": ("folder", QStyle.StandardPixmap.SP_DirIcon),
        }
        def visit(menu):
            if not shiboken_is_valid(menu):
                return
            for action in menu.actions():
                if not shiboken_is_valid(action):
                    continue
                if action.menu() is not None:
                    visit(action.menu())
                    continue
                if action.isSeparator() or not action.text() or not action.icon().isNull():
                    continue
                text = action.text().replace("&", "").casefold()
                key = next((key for key in icon_names if key in text), "settings" if "setting" in text else "folder")
                theme_name, fallback = icon_names[key]
                action.setIcon(self._theme_icon(theme_name, fallback))
        for action in menu_bar.actions():
            if shiboken_is_valid(action) and action.menu() is not None:
                visit(action.menu())

    def _refresh_previous_directories_menu(self):
        # Refresh both the Open Directory toolbar menu and the complete File >
        # Previous Directories menu.
        #
        # Both menus can, on some Qt/platform combinations, have their
        # underlying C++ object torn down between window construction and
        # this call (observed as "libshiboken: Internal C++ object (QMenu)
        # already deleted" the first time _load_history() ran this after
        # startup). Rather than let that hard-crash the whole application,
        # detect it and transparently rebuild+reattach the menu in place.
        if hasattr(self, "open_directory_menu") and not shiboken_is_valid(self.open_directory_menu):
            self.open_directory_menu = QMenu(self)
            if hasattr(self, "load_dir_button") and shiboken_is_valid(self.load_dir_button):
                self.load_dir_button.setMenu(self.open_directory_menu)
        if hasattr(self, "previous_directories_menu") and not shiboken_is_valid(self.previous_directories_menu):
            file_menu = next((m for m in getattr(self, "_global_menus", []) if shiboken_is_valid(m) and m.title() == "File"), None)
            if file_menu is not None:
                # The stale "Previous Directories" entry left behind in File
                # (its .menu() now points at the QMenu we just found invalid)
                # would otherwise sit alongside the replacement as a dead
                # duplicate - drop it before adding the fresh one.
                for stale_action in list(file_menu.actions()):
                    if shiboken_is_valid(stale_action) and stale_action.menu() is not None and not shiboken_is_valid(stale_action.menu()):
                        file_menu.removeAction(stale_action)
                self.previous_directories_menu = file_menu.addMenu("Previous Directories")
                self._global_menus.append(self.previous_directories_menu)
            else:
                del self.previous_directories_menu

        if hasattr(self, "open_directory_menu"):
            menu = self.open_directory_menu
            menu.clear()
            open_action = menu.addAction(self._theme_icon("folder-open", QStyle.StandardPixmap.SP_DirOpenIcon), "Open a Directory…")
            open_action.triggered.connect(self.load_directory_dialog)
            import_action = menu.addAction("Import Images…")
            import_action.triggered.connect(self.import_images)
            menu.addSeparator()
            valid = [d for d in self._history if Path(d).is_dir()]
            if valid:
                for directory in valid:
                    action = menu.addAction(directory)
                    action.setToolTip(directory)
                    action.triggered.connect(lambda checked=False, d=directory: self._open_directory_as_root(Path(d)))
            else:
                empty = menu.addAction("No previous directories")
                empty.setEnabled(False)
            menu.addSeparator()
            clear_action = menu.addAction("Clear List")
            clear_action.setEnabled(bool(self._history))
            clear_action.triggered.connect(self._clear_history)
    
        if hasattr(self, "previous_directories_menu"):
            self.previous_directories_menu.clear()
            valid = [d for d in self._history if Path(d).is_dir()]
            if valid:
                for directory in valid:
                    action = self.previous_directories_menu.addAction(directory)
                    action.triggered.connect(lambda checked=False, d=directory: self._open_directory_as_root(Path(d)))
            else:
                empty = self.previous_directories_menu.addAction("No previous directories")
                empty.setEnabled(False)
            self.previous_directories_menu.addSeparator()
            clear_action = self.previous_directories_menu.addAction("Clear List")
            clear_action.setEnabled(bool(self._history))
            clear_action.triggered.connect(self._clear_history)

    def show_about(self):
        QMessageBox.about(
            self,
            "About Dataset Studio",
            f"<h2>Dataset Studio</h2>"
            f"<p><b>Version {APP_VERSION}</b></p>"
            "<p>Image + Caption Editor for AI datasets.</p>"
        )
