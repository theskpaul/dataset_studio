from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QListView,
    QPushButton, QScrollArea, QSizePolicy, QStackedWidget, QStyle, QTabBar, QToolButton, QVBoxLayout,
    QWidget,
)

from .. import icons
from .. import animation_manager as am
from ..motion import SmoothWheel
from ..ui.gallery import ThumbnailDelegate, ThumbnailModel


class ThumbnailBrowserBuilderMixin:
    def _build_thumbnail_browser(self, root):
        thumb_card, thumb_layout = self._build_thumbnail_card(root)
        self._build_thumbnail_filter_bar(thumb_layout)
        self._build_thumbnail_strip()
        self._build_thumbnail_view_stack()
        self._build_directory_cards_page(thumb_layout)
        root.addWidget(thumb_card)

    def _build_thumbnail_card(self, root):
        workspace_separator = QFrame()
        workspace_separator.setFrameShape(QFrame.HLine)
        workspace_separator.setFrameShadow(QFrame.Plain)
        root.addWidget(workspace_separator)

        # Thumbnail browser / filters
        thumb_card = QWidget(); thumb_card.setObjectName("thumbnailCard")
        # The thumbnail browser is a compact navigation strip, not an
        # expandable workspace pane.  Keep the card constrained to the actual
        # content height so the main window cannot allocate a large empty
        # vertical region beneath the thumbnails.
        thumb_card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        thumb_layout = QVBoxLayout(thumb_card); thumb_layout.setContentsMargins(10, 8, 10, 8); thumb_layout.setSpacing(6)
        return thumb_card, thumb_layout

    def _build_thumbnail_filter_bar(self, thumb_layout):
        # The header row (Images, folder tabs, search, filter) lives in one widget so it can hide together with the strip (2.17.2).
        self.thumbnail_header = QWidget()
        self.thumbnail_header.setObjectName("thumbnailHeader")
        thumb_top = QHBoxLayout(self.thumbnail_header)
        thumb_top.setContentsMargins(0, 0, 0, 0)
        self._thumb_header_layout = thumb_top
        self.images_count_label = QLabel("Images (0)"); self.images_count_label.setObjectName("thumbnailHeading")
        self.directory_view_tabs = QTabBar()
        self.directory_view_tabs.setObjectName("directoryViewTabs")
        self.directory_view_tabs.setExpanding(False)
        self.directory_view_tabs.setDrawBase(False)
        self.directory_view_tabs.addTab("Images (0)")
        self.directory_view_tabs.currentChanged.connect(self._directory_view_tab_changed)
        self.directory_view_tabs.hide()
        self.directory_back_button = QPushButton("Back")
        self.directory_back_button.setObjectName("navButton")
        self.directory_back_button.setIcon(icons.recolored(self.style().standardIcon(QStyle.StandardPixmap.SP_ArrowBack)))
        self.directory_back_button.setMinimumHeight(30)
        self.directory_back_button.setToolTip("Go back to the previous directory")
        self.directory_back_button.clicked.connect(self._navigate_directory_back)
        self.directory_back_button.hide()
        thumb_top.addWidget(self.directory_back_button)
        thumb_top.addWidget(self.images_count_label)
        thumb_top.addWidget(self.directory_view_tabs)
        thumb_top.addStretch(1)
        self.image_search_edit = QLineEdit()
        self.image_search_edit.setPlaceholderText("Search images or tags…")
        self.image_search_edit.setClearButtonEnabled(True)
        self.image_search_edit.setToolTip("Search by filename or tag. Use tag:term for tag-only search; multiple tag: terms are combined.")
        self.image_search_edit.setFixedWidth(320)
        self.image_search_edit.setFixedHeight(30)
        self.image_search_edit.textChanged.connect(self._apply_thumbnail_filters)
        thumb_top.addWidget(self.image_search_edit)
        thumb_top.addWidget(QLabel("Filter:"))
        self.filter_combo = QComboBox()
        self.filter_combo.setObjectName("filterCombo")
        self.filter_combo.addItem("All Images (0)", "all")
        self.filter_combo.addItem("Untagged (0)", "untagged")
        self.filter_combo.addItem("Tagged (0)", "tagged")
        self.filter_combo.addItem("Marked (0)", "marked")
        self.filter_combo.addItem("Rejected (0)", "rejected")
        for task in self._all_mark_types():
            self.filter_combo.addItem(task, f"task:{task}")
        self.filter_combo.currentIndexChanged.connect(self._apply_thumbnail_filters)
        self.filter_combo.setMinimumWidth(165)
        self.filter_combo.setFixedWidth(165)
        self.filter_combo.setFixedHeight(30)
        thumb_top.addWidget(self.filter_combo)
        # The one button that hides and shows the strip (2.16.0). Shown here while the strip is open; while it is hidden the whole header
        # row is hidden too and the button sits in the bottom-right corner of the status bar (2.17.2, ``_place_strip_toggle``).
        self.strip_toggle_button = QToolButton()
        self.strip_toggle_button.setObjectName("stripToggle")
        self.strip_toggle_button.setAutoRaise(True)
        self.strip_toggle_button.setFixedSize(30, 30)
        self.strip_toggle_button.setCursor(Qt.PointingHandCursor)
        self.strip_toggle_button.clicked.connect(lambda checked=False: self.toggle_thumbnail_strip())
        thumb_top.addWidget(self.strip_toggle_button)
        self._update_strip_toggle()
        thumb_layout.addWidget(self.thumbnail_header)

    def _build_thumbnail_strip(self):
        self.thumbnails = QListView()
        self.thumbnails.setObjectName("thumbnailStrip")
        self.thumbnails.setFlow(QListView.LeftToRight)
        self.thumbnails.setWrapping(False)
        self.thumbnails.setViewMode(QListView.ListMode)
        self.thumbnails.setResizeMode(QListView.Fixed)
        self.thumbnails.setLayoutMode(QListView.SinglePass)
        self.thumbnails.setSpacing(3)
        self.thumbnails.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.thumbnails.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)       # pixels, not items: the wheel can glide
        self.thumbnails.horizontalScrollBar().setSingleStep(40)
        self.thumbnails.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.thumbnails.setMinimumHeight(138)       # the stack around it has one fixed height for both views (see _sync_thumbnail_stack_height)
        self.thumbnails.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.thumbnails.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.thumbnails.setSelectionBehavior(QAbstractItemView.SelectItems)
        self.thumbnails.setFocusPolicy(Qt.StrongFocus)
        self.thumbnails.setUniformItemSizes(True)
        self.thumbnails.setWordWrap(True)
        self.thumbnails.setTextElideMode(Qt.ElideNone)
        self.thumbnails.setIconSize(QSize(102, 92))
        self.thumbnail_model = ThumbnailModel(self)
        self.thumbnail_delegate = ThumbnailDelegate(self.thumbnails, duration=lambda: am.get().duration("strip.hover", 140, self.settings))
        self.thumbnails.setModel(self.thumbnail_model)
        self.thumbnails.setItemDelegate(self.thumbnail_delegate)
        self.thumbnail_delegate.attach(self.thumbnails)
        self._strip_wheel = SmoothWheel(self.thumbnails, self.settings)       # the wheel glides along the strip
        self.thumbnails.clicked.connect(self.select_thumbnail)
        self.thumbnails.activated.connect(self.select_thumbnail)
        self.thumbnails.setContextMenuPolicy(Qt.CustomContextMenu)
        self.thumbnails.customContextMenuRequested.connect(self.show_thumbnail_context_menu)
        self.thumbnails.horizontalScrollBar().valueChanged.connect(self._schedule_visible_thumbnail_loads)

    def _build_thumbnail_view_stack(self):
        self.thumbnail_view_stack = QStackedWidget()
        self.thumbnail_view_stack.setObjectName("thumbnailViewStack")
        self.thumbnail_view_stack.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.thumbnail_view_stack.setFixedHeight(138)
        self.thumbnail_view_stack.addWidget(self.thumbnails)

    def _build_directory_cards_page(self, thumb_layout):
        self.directories_page = QWidget()
        directories_layout = QVBoxLayout(self.directories_page)
        directories_layout.setContentsMargins(4, 4, 4, 4)
        directories_layout.setSpacing(4)
        self.directory_cards_scroll = QScrollArea()
        self.directory_cards_scroll.setObjectName("directoryCardsScroll")
        self.directory_cards_scroll.setWidgetResizable(True)
        self.directory_cards_scroll.setFixedHeight(138)
        self.directory_cards_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.directory_cards_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.directory_cards_scroll.setToolTip("Scroll horizontally to browse directories")
        self.directory_cards_scroll.setFrameShape(QFrame.NoFrame)
        self.directory_cards_container = QWidget()
        self.directory_cards_layout = QHBoxLayout(self.directory_cards_container)
        self.directory_cards_layout.setContentsMargins(4, 6, 4, 6)
        self.directory_cards_layout.setSpacing(10)
        self.directory_cards_layout.addStretch(1)
        self.directory_cards_scroll.setWidget(self.directory_cards_container)
        directories_layout.addWidget(self.directory_cards_scroll, 0)
        self.directory_tree_label = QLabel("")
        self.directory_tree_label.setToolTip("Sub-folders count as part of this folder's tree")
        # Own row under the cards: a fixed height so it can never be drawn over a card, and an
        # ignored width so a long line cannot push the window wider.
        self.directory_tree_label.setFixedHeight(self.directory_tree_label.fontMetrics().height() + 6)
        self.directory_tree_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        directories_layout.addWidget(self.directory_tree_label, 0)
        self.thumbnail_view_stack.addWidget(self.directories_page)
        # Whichever code switches the view, the stack takes the height that view needs.
        self.thumbnail_view_stack.currentChanged.connect(lambda _index: self._sync_thumbnail_stack_height())
        thumb_layout.addWidget(self.thumbnail_view_stack)
        self._sync_thumbnail_stack_height()

    def _build_footer(self, root):
        from ..ui.notification_widgets import NotificationBar
        footer = QHBoxLayout(); footer.setContentsMargins(6, 0, 6, 0)
        self._footer_layout = footer
        # Bottom left: every notification and running job (click it for the list and Stop buttons).
        self.notification_bar = NotificationBar(self.notifications)
        footer.addWidget(self.notification_bar)
        footer.addStretch(1)
        self.footer_stats = QLabel("Dataset: 0 images  |  0 tagged  |  0 untagged"); self.footer_stats.setObjectName("footerLabel"); footer.addWidget(self.footer_stats)
        footer.addStretch(1)
        self.footer_left = QLabel("Content Rating: Off"); self.footer_left.setObjectName("footerLabel")
        footer.addWidget(self.footer_left); footer.addSpacing(14)
        self.footer_captions = QLabel("●  Captions: .txt files"); self.footer_captions.setObjectName("footerLabel"); footer.addWidget(self.footer_captions)
        footer.addSpacing(14)
        self.footer_log = QLabel("●  Logging"); self.footer_log.setObjectName("footerGood"); self.footer_log.setVisible(False); footer.addWidget(self.footer_log)
        footer.addSpacing(14)
        self.footer_auto = QLabel("●  Auto-reload: On"); self.footer_auto.setObjectName("footerGood"); footer.addWidget(self.footer_auto)
        footer.addSpacing(14)
        root.addLayout(footer)
