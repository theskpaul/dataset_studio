from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QMenu, QPushButton, QScrollArea, QTextEdit, QToolButton,
    QVBoxLayout, QWidget,
)

from ..ui.tagging import FlowLayout


class EditorTabsBuilderMixin:
    def _build_editor_tabs(self):
        # Right editor tabs
        right = self._build_editor_card()
        cap, caption_tab = self._build_caption_fields()
        self._build_tag_suggestion_bar()
        self._build_caption_actions(cap, caption_tab)
        self._build_metadata_section(cap)
        self._wire_editor_event_filters()
        return right

    def _build_editor_card(self):
        right = QWidget()
        right.setObjectName("editorCard")
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(10, 10, 10, 10)
        self.editor_card_layout = right_layout   # one view: caption, image menu and metadata (no tabs)
        return right

    def _build_caption_fields(self):
        caption_tab = QWidget(); cap = QVBoxLayout(caption_tab); cap.setContentsMargins(8, 8, 8, 8); cap.setSpacing(8)
        saved_row = QHBoxLayout()
        saved_heading = QLabel("Saved Caption")
        saved_heading.setObjectName("sectionHeading")
        self.saved_state_label = QLabel("From file")
        self.saved_state_label.setObjectName("statusPill")
        self.fix_status_label = QLabel("")
        self.fix_status_label.setObjectName("statusPill")
        saved_row.addWidget(saved_heading); saved_row.addStretch(1); saved_row.addWidget(self.fix_status_label); saved_row.addWidget(self.saved_state_label)
        cap.addLayout(saved_row)
        self.saved_text = QTextEdit(); self.saved_text.setObjectName("savedCaption"); self.saved_text.setReadOnly(True); self.saved_text.setMaximumHeight(105); cap.addWidget(self.saved_text)
        edit_row = QHBoxLayout()
        edit_heading = QLabel("Edit Caption"); edit_heading.setObjectName("sectionHeading")
        edit_row.addWidget(edit_heading); edit_row.addStretch(1)
        self.token_count_label = QLabel(""); self.token_count_label.setObjectName("tokenCounter"); edit_row.addWidget(self.token_count_label)
        cap.addLayout(edit_row)
        self.text_edit = QTextEdit(); self.text_edit.setObjectName("editCaption"); cap.addWidget(self.text_edit, 1)
        self._tag_suggestions = []
        self._tag_suggestion_buttons = {}
        self._tag_completer = None
        return cap, caption_tab

    def _build_tag_suggestion_bar(self):
        # Wayland-safe caption tag suggestions.  This is an overlay child of
        # the editor rather than a popup or a separate layout item, so showing
        # suggestions never changes the editor's geometry.  The suggestion
        # area wraps naturally and scrolls vertically when there are many
        # matches.
        self.tag_suggestion_bar = QScrollArea(self.text_edit)
        self.tag_suggestion_bar.setObjectName("tagSuggestionBar")
        self.tag_suggestion_bar.setFrameShape(QFrame.NoFrame)
        self.tag_suggestion_bar.setWidgetResizable(True)
        self.tag_suggestion_bar.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.tag_suggestion_bar.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.tag_suggestion_bar.setMaximumHeight(132)
        self.tag_suggestion_bar.setAutoFillBackground(False)
        self.tag_suggestion_bar.setStyleSheet("QScrollArea { border: none; background: transparent; } QScrollArea > QWidget > QWidget { background: transparent; }")
        self._tag_suggestion_container = QWidget()
        self._tag_suggestion_container.setAutoFillBackground(False)
        self._tag_suggestion_container.setStyleSheet("background: transparent;")
        self._tag_suggestion_layout = FlowLayout()
        self._tag_suggestion_layout.setContentsMargins(5, 4, 5, 4)
        self._tag_suggestion_layout.setSpacing(4)
        self._tag_suggestion_container.setLayout(self._tag_suggestion_layout)
        self.tag_suggestion_bar.setWidget(self._tag_suggestion_container)
        self.tag_suggestion_bar.hide()
        self.text_edit.installEventFilter(self)

    def _build_caption_actions(self, cap, caption_tab):
        action_row = QHBoxLayout()
        action_row.setSpacing(6)
        self.save_button = QPushButton("Save  (Ctrl+S)"); self.save_button.setObjectName("primaryAction")
        self.reset_button = QPushButton("Revert")
        self.save_button.clicked.connect(self.save_current_text); self.reset_button.clicked.connect(self.reset_edit_text)
        # Drop-down beside Save: things that act on THIS image's caption only (menu built in ToolbarMixin).
        self.caption_menu_button = QToolButton()
        self.caption_menu_button.setObjectName("captionMenuButton")
        self.caption_menu_button.setText("Caption")
        self.caption_menu_button.setToolTip("More things to do with this image's caption")
        self.caption_menu_button.setPopupMode(QToolButton.InstantPopup)
        self.caption_menu_button.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.caption_menu_button.setArrowType(Qt.NoArrow)
        self.caption_menu_button.setMinimumHeight(32)
        self.caption_menu_button.setMinimumWidth(96)
        self.caption_menu_button.setEnabled(False)
        action_row.addWidget(self.save_button, 1); action_row.addWidget(self.reset_button); action_row.addWidget(self.caption_menu_button)
        # Whole-dataset caption tools (Find / Replace ...) are on the toolbar; per-image tools are the
        # buttons beside the picture. The right-click menu on the picture stays as a shortcut.
        self._build_current_image_menu()
        cap.addLayout(action_row)
        self.ai_metadata_label = QLabel(""); self.ai_metadata_label.setWordWrap(True); self.ai_metadata_label.setObjectName("mutedLabel"); cap.addWidget(self.ai_metadata_label)
        self.editor_card_layout.addWidget(caption_tab, 1)

    def _build_metadata_section(self, cap):
        expanded = self.settings.value("ui/metadata_expanded", False, type=bool)
        self.metadata_toggle = QToolButton()
        self.metadata_toggle.setObjectName("sectionToggle")
        self.metadata_toggle.setText("Image Metadata")
        self.metadata_toggle.setCheckable(True)
        self.metadata_toggle.setAutoRaise(True)
        self.metadata_toggle.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.metadata_toggle.setSizePolicy(self.metadata_toggle.sizePolicy().horizontalPolicy(), self.metadata_toggle.sizePolicy().verticalPolicy())
        cap.addWidget(self.metadata_toggle, 0, Qt.AlignLeft)
        self.metadata_text = QTextEdit(); self.metadata_text.setReadOnly(True); self.metadata_text.setMaximumHeight(120)
        self.metadata_text.setToolTip("Read from image properties and EXIF/XMP when available.")
        cap.addWidget(self.metadata_text)
        self.metadata_toggle.toggled.connect(self._set_metadata_expanded)
        self.metadata_toggle.setChecked(expanded)
        self._set_metadata_expanded(expanded)

    def _set_metadata_expanded(self, expanded):
        self.metadata_toggle.setArrowType(Qt.DownArrow if expanded else Qt.RightArrow)
        self.metadata_text.setVisible(bool(expanded))
        self.settings.setValue("ui/metadata_expanded", bool(expanded))
        self._settings_changed()

    def _wire_editor_event_filters(self):
        self.saved_text.installEventFilter(self)
        self.text_edit.installEventFilter(self)
        self.metadata_text.installEventFilter(self)
        self._apply_font_sizes()

    def _build_current_image_menu(self):
        """The image right-click menu (the former Tools tab); there is no separate button for it.

        The attribute names (``tool_mirror_button`` ...) are kept from the buttons they replace so
        ``_set_dataset_action_states`` and ``_update_fix_ui`` drive them unchanged (QAction has the
        same ``setEnabled``/``setText`` API).
        """
        menu = QMenu(self)

        def add(attr, text, slot):
            action = QAction(text, self)
            action.triggered.connect(slot)
            setattr(self, attr, action)
            menu.addAction(action)
            return action

        add("quick_copy_button", "Copy Caption", lambda: QApplication.clipboard().setText(self.text_edit.toPlainText()))
        add("quick_explorer_button", "Open in File Manager", lambda: self._open_current_folder())
        menu.addSeparator()
        add("tool_mirror_button", "Mirror Image", lambda: self.mirror_current_image())
        add("tool_scale_button", "Scale Image…", lambda: self.scale_current_image())
        add("tool_rename_button", "Rename Image…", lambda: self.rename_current_image())
        add("tool_delete_button", "Delete Image", lambda: self.delete_current_image())
        menu.addSeparator()
        add("mark_fix_button", "Mark Current Image for Update", lambda: self.toggle_fix_mark())
        for attr, text, slot in (
            ("quick_batch_ai_button", "Generate Captions for Untagged Images…", lambda: self.generate_ai_for_untagged()),
            ("batch_scale_images_button", "Batch Scale Images…", lambda: self.batch_scale_images()),
        ):
            action = QAction(text, self)             # not in any menu: whole-dataset actions live on the toolbar
            action.triggered.connect(slot)
            setattr(self, attr, action)
        self.current_image_menu = menu
        return menu

    def _show_image_context_menu(self, position):
        if self.current_pair is None:
            return
        self.current_image_menu.exec(self.image_label.mapToGlobal(position))
