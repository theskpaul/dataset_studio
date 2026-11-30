from __future__ import annotations

from shiboken6 import isValid as shiboken_is_valid


class ActionStatesMixin:
    def _set_dataset_action_states(self, dataset_loaded: bool, current: bool | None = None, caption_exists: bool = False, has_content: bool = False):
        """Enable/disable controls whose actions require a loaded dataset.
    
        ``dataset_loaded`` means the current directory contains at least one
        image. ``current`` controls actions that require a selected image.
        Importing images is intentionally excluded because it can operate by
        first asking for a destination directory.
        """
        if current is None:
            current = bool(self.current_pair)
    
        dataset_controls = (
            self.reload_action, self.mirror_action, self.scale_action,
            self.generate_ai_action, self.tag_manager_action, self.batch_rename_action,
            getattr(self, "quick_batch_ai_button", None), getattr(self, "batch_scale_images_button", None), self.mark_fix_button,
            getattr(self, "recheck_content_ratings_button", None),
            self.filter_combo, self.image_search_edit,
        )
        for control in dataset_controls:
            if control is None or not shiboken_is_valid(control):
                continue
            control.setEnabled(dataset_loaded)
    
        current_controls = (
            self.save_button, self.reset_button, self.quick_copy_button,
            self.quick_explorer_button, self.prev_button, self.next_button,
            self.view_large_button, self.crop_action, self.previous_image_action, self.next_image_action,
            self.first_image_action, self.last_image_action, self.focus_caption_action, self.focus_images_action, self.tool_mirror_button, self.tool_scale_button,
            self.tool_rename_button, self.tool_delete_button,
        )
        for control in current_controls:
            if control is None or not shiboken_is_valid(control):
                continue
            control.setEnabled(current)
    
        for action in getattr(self, "_caption_menu_actions", ()):
            if shiboken_is_valid(action):
                action.setEnabled(current)
        if hasattr(self, "caption_menu_button") and shiboken_is_valid(self.caption_menu_button):
            self.caption_menu_button.setEnabled(current)
        if current:
            if shiboken_is_valid(self.reset_button):
                self.reset_button.setEnabled(caption_exists)
            if shiboken_is_valid(self.quick_copy_button):
                self.quick_copy_button.setEnabled(has_content)
            if shiboken_is_valid(self.prev_button):
                self.prev_button.setEnabled(len(self.pairs) > 1)
            if shiboken_is_valid(self.next_button):
                self.next_button.setEnabled(len(self.pairs) > 1)
        else:
            if shiboken_is_valid(self.save_button):
                self.save_button.setEnabled(False)
            if shiboken_is_valid(self.reset_button):
                self.reset_button.setEnabled(False)
            if shiboken_is_valid(self.quick_copy_button):
                self.quick_copy_button.setEnabled(False)
    
        # Keep menu actions in sync with the visible controls so there is no
        # hidden enabled command that can be triggered without a dataset.
        dataset_menu_actions = (
            getattr(self, "reload_action", None), getattr(self, "browse_action", None), getattr(self, "export_zip_action", None), getattr(self, "export_project_action", None),
            getattr(self, "export_csv_action", None), getattr(self, "import_csv_action", None), getattr(self, "dataset_history_action", None),
            getattr(self, "find_replace_action", None), getattr(self, "batch_rename_action", None),
            getattr(self, "batch_ai_action", None), getattr(self, "tag_manager_action", None),
            getattr(self, "batch_scale_action", None), getattr(self, "recheck_content_ratings_action", None),
        )
        current_menu_actions = (
            getattr(self, "save_action", None), getattr(self, "revert_action", None),
            getattr(self, "delete_action", None), getattr(self, "mirror_action", None),
            getattr(self, "scale_action", None), getattr(self, "view_large_action", None),
            getattr(self, "rename_action", None),
            getattr(self, "open_folder_action", None), getattr(self, "mark_task_action", None),
            getattr(self, "clear_task_action", None), getattr(self, "manage_marks_action", None), getattr(self, "rename_action", None), getattr(self, "check_content_rating_action", None),
        )
        for action in dataset_menu_actions:
            if action is not None and shiboken_is_valid(action):
                action.setEnabled(dataset_loaded)
        for action in current_menu_actions:
            if action is not None and shiboken_is_valid(action):
                action.setEnabled(current)

        # Re-sync the toolbar directly rather than relying solely on the
        # action.changed signals fired by the setEnabled() calls above - see
        # _sync_toolbar_buttons() for why that signal alone isn't enough.
        if hasattr(self, "_toolbar_enabled"):
            self._toolbar_enabled.update({
                "save": current, "mark": current, "crop": current,
                "mirror": current, "scale": current, "delete": current,
                "generate": dataset_loaded, "browse": dataset_loaded,
                "tag_manager": dataset_loaded, "reload": dataset_loaded,
                "batch_rename": dataset_loaded, "find_replace": dataset_loaded,
                "rename": current, "history": current, "batch_scale": dataset_loaded,
                "batch_ai": dataset_loaded, "dataset_health": dataset_loaded,
            })
        self._sync_toolbar_buttons()
