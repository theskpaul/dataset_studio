from __future__ import annotations

from ..ui.rounded import RoundedImageLabel
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QMenu, QPushButton, QSizePolicy, QSplitter, QStyle,
    QVBoxLayout, QWidget,
)

from ..workers import ProcessingOverlay


class HeaderViewerBuilderMixin:
    def _build_header(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(14, 10, 14, 10)
        root.setSpacing(10)

        self.processing_overlay = ProcessingOverlay(central)
        self.ai_thread = None
        self.ai_worker = None

        # Single compact KDE-style header: branding and primary actions share one row.
        header = QHBoxLayout()
        header.setContentsMargins(6, 2, 6, 2)
        header.setSpacing(8)
        # No app name here since 2.15.0: the window title already says it, and the toolbar gets the room.

        header_toolbar = QHBoxLayout()
        self.header_toolbar_layout = header_toolbar
        header_toolbar.setContentsMargins(6, 0, 0, 0)
        header_toolbar.setSpacing(3)
        # The toolbar is deliberately small: it is the shortcut layer for the
        # main editing loop. Every command also exists in the global menu.
        self.open_directory_menu = QMenu(self)
        self.load_dir_button = QPushButton("Open Directory")
        self.load_dir_button.setObjectName("toolbarPrimary")
        self.load_dir_button.setIcon(self._theme_icon("folder-open", QStyle.StandardPixmap.SP_DirOpenIcon))
        self.load_dir_button.setMinimumHeight(30)
        self.load_dir_button.setMenu(self.open_directory_menu)
        header_toolbar.addWidget(self.load_dir_button)

        self.save_button_toolbar_placeholder = None
        self.save_action = None
        self.generate_ai_action = None
        self.tag_manager_action = None
        self.mark_action = None
        self._toolbar_action_buttons = []
        header.addLayout(header_toolbar)
        header.addStretch(1)
        self.directory_label = QLabel("No dataset loaded")
        self.directory_label.setObjectName("directoryPill")
        self.directory_label.setToolTip("Current dataset directory")
        self.directory_label.setMaximumWidth(520)
        header.addWidget(self.directory_label)
        # Always reachable: opens the Settings window (also Settings > Preferences…, Ctrl+,).
        self.settings_button = QPushButton("Settings")
        self.settings_button.setObjectName("toolbarButton")
        self.settings_button.setIcon(self._theme_icon("preferences-system", QStyle.StandardPixmap.SP_FileDialogDetailedView))
        self.settings_button.setMinimumHeight(30)
        self.settings_button.setToolTip("Open the Settings window  (Ctrl+,)")
        self.settings_button.clicked.connect(lambda checked=False: self.open_settings())
        header.addWidget(self.settings_button)
        root.addLayout(header)

        toolbar_separator = QFrame()
        toolbar_separator.setFrameShape(QFrame.HLine)
        toolbar_separator.setFrameShadow(QFrame.Plain)
        root.addWidget(toolbar_separator)
        return central, root

    def _build_workspace_viewer(self, root):
        # Two-pane workspace: image viewer / caption workspace.
        workspace = QSplitter(Qt.Horizontal)
        self.workspace = workspace
        workspace.setChildrenCollapsible(False)
        workspace.setHandleWidth(2)
        root.addWidget(workspace, 1)

        # Center image viewer
        image_area = QWidget()
        image_area.setObjectName("imageCard")
        image_layout = QVBoxLayout(image_area)
        image_layout.setContentsMargins(8, 8, 8, 8)
        image_layout.setSpacing(8)
        viewer_header = QHBoxLayout()
        self.image_counter_label = QLabel("0 / 0")
        self.image_counter_label.setObjectName("viewerCounter")
        viewer_header.addWidget(self.image_counter_label)
        viewer_header.addStretch(1)
        self.zoom_label = QLabel("100%")
        self.zoom_label.setObjectName("viewerPill")
        viewer_header.addWidget(self.zoom_label)
        image_layout.addLayout(viewer_header)
        self.image_label = RoundedImageLabel("Open a dataset folder to begin")
        self.image_label.setAlignment(Qt.AlignCenter)
        self.image_label.setMinimumSize(420, 420)
        self.image_label.setObjectName("mainImage")
        image_row = QHBoxLayout()
        image_row.setSpacing(8)
        image_row.addWidget(self.image_label, 1)
        # Floating per-image buttons are added here by ToolbarMixin (they need the toolbar specs).
        self.image_tools_slot = QVBoxLayout()
        image_row.addLayout(self.image_tools_slot, 0)
        image_layout.addLayout(image_row, 1)
        self.image_label.setContextMenuPolicy(Qt.CustomContextMenu)
        self.image_label.customContextMenuRequested.connect(lambda pos: self._show_image_context_menu(pos))
        # Navigation and metadata are deliberately separated into two compact
        # rows.  The metadata label owns the full image-panel width, so it stays
        # on one line when there is room and wraps cleanly when the panel narrows.
        metadata_row = QHBoxLayout()
        metadata_row.setContentsMargins(0, 0, 0, 0)
        self.image_metadata_label = QLabel("")
        self.image_metadata_label.setAlignment(Qt.AlignCenter)
        self.image_metadata_label.setWordWrap(True)
        self.image_metadata_label.setMinimumWidth(0)
        self.image_metadata_label.setMinimumHeight(30)
        self.image_metadata_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.image_metadata_label.setObjectName("imageMeta")
        metadata_row.addWidget(self.image_metadata_label, 1)
        image_layout.addLayout(metadata_row)

        nav = QHBoxLayout()
        nav.setContentsMargins(0, 0, 0, 0)
        nav.setSpacing(8)
        self.prev_button = QPushButton("Previous")
        self.next_button = QPushButton("Next")
        self.view_large_button = QPushButton("View Large")
        self.prev_button.setObjectName("navButton")
        self.next_button.setObjectName("navButton")
        self.view_large_button.setObjectName("navButton")
        self.prev_button.setMinimumHeight(34)
        self.next_button.setMinimumHeight(34)
        self.view_large_button.setMinimumHeight(34)
        self.prev_button.clicked.connect(lambda: self._select_relative(-1))
        self.next_button.clicked.connect(lambda: self._select_relative(1))
        self.view_large_button.clicked.connect(self.show_large_image)
        for button in (self.prev_button, self.view_large_button, self.next_button):
            button.setMinimumWidth(100)
            button.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        nav.addStretch(1)
        nav.addWidget(self.prev_button)
        nav.addWidget(self.view_large_button)
        nav.addWidget(self.next_button)
        nav.addStretch(1)
        image_layout.addLayout(nav)
        image_area.setMinimumWidth(520)
        image_area.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        workspace.addWidget(image_area)
        return workspace
