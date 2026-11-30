from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QItemSelectionModel, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QMenu, QPushButton, QStyle, QToolButton, QVBoxLayout, QWidget,
)

from ... import motion, ui_style
from .model import ThumbnailModel
from .view import JustifiedGalleryView

class BrowseDialog(QDialog):
    """Temporary expanded dataset browser with justified rows and multi-selection."""
    SEARCH_DEBOUNCE_MS = 200

    def __init__(self, parent, pairs, selected_index=0):
        super().__init__(parent)
        self.owner = parent
        if hasattr(self.owner, "datasetChanged"):
            self.owner.datasetChanged.connect(self._dataset_changed)
        self.pairs = list(pairs)
        self._selection_order = []   # pair indices in the order they were selected (Compare: first = left pane)
        self._caption_index = {}   # pair index -> (validity key, casefolded caption, exists)
        self.selected_pair_index = selected_index if 0 <= selected_index < len(self.pairs) else 0
        self.setWindowTitle("Browse Dataset")
        self.resize(1200, 760)
        self.setMinimumSize(760, 520)

        # Same frame as the Tag Manager: air around the edge, rounded cards, one footer row.
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)
        root.addWidget(self._build_header())
        root.addWidget(self._build_filter_card())
        self._build_gallery()
        root.addWidget(self._build_gallery_card(), 1)
        root.addWidget(self._build_selection_bar())
        root.addWidget(self._build_hint())
        root.addWidget(self._build_button_box())
        self.model.set_pairs(self.pairs, 1)
        # Browse is a discovery/selection surface. Opening it must not inherit
        # the main-workspace image as a selected item. The current workspace
        # image remains only as the fallback target if the user presses
        # "Open Selected" with no Browse selection.
        self.gallery.clear_selection()
        QTimer.singleShot(0, self._apply_filter)

    def _build_header(self):
        header = QWidget()
        row = QHBoxLayout(header)
        row.setContentsMargins(0, 0, 0, 0)
        title = QLabel("Browse Dataset")
        title.setObjectName("dialogTitle")
        row.addWidget(title)
        row.addStretch(1)
        self.view_label = QLabel()
        self.view_label.setObjectName("mutedLabel")
        row.addWidget(self.view_label)
        return header

    def _build_filter_card(self):
        card = ui_style.make_card(QWidget())
        card.setLayout(self._build_filter_bar())
        return card

    def _build_gallery_card(self):
        card = ui_style.make_card(QWidget())
        layout = QVBoxLayout(card)
        layout.setContentsMargins(3, 3, 3, 3)
        self.gallery.setFrameShape(QFrame.NoFrame)
        layout.addWidget(self.gallery)
        return card

    def _build_filter_bar(self):
        top = QHBoxLayout()
        top.setContentsMargins(8, 5, 8, 5)
        top.setSpacing(8)
        self.search_edit = QLineEdit()
        self.search_edit.setMinimumHeight(32)
        self.search_edit.setPlaceholderText("Search filenames or captions…")
        self.search_edit.setClearButtonEnabled(True)
        # Typing re-filters every image; wait for a short pause instead of filtering per keystroke.
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(self.SEARCH_DEBOUNCE_MS)
        self._search_timer.timeout.connect(self._apply_filter)
        self.search_edit.textChanged.connect(lambda _text: self._search_timer.start())
        top.addWidget(self.search_edit, 1)
        top.addWidget(QLabel("Filter:"))
        self.filter_combo = QComboBox()
        self.filter_combo.addItem("All Images", "all")
        self.filter_combo.addItem("Tagged", "tagged")
        self.filter_combo.addItem("Untagged", "untagged")
        self.filter_combo.addItem("Marked", "marked")
        self.filter_combo.addItem("Rejected", "rejected")
        for task in self.owner._all_mark_types():
            self.filter_combo.addItem(task, f"task:{task}")
        self.filter_combo.currentIndexChanged.connect(self._apply_filter)
        top.addWidget(self.filter_combo)
        self.duplicates_button = QPushButton("Find Duplicates…")
        self.duplicates_button.setIcon(self.owner._theme_icon("edit-duplicate", QStyle.StandardPixmap.SP_FileLinkIcon))
        self.duplicates_button.clicked.connect(self._find_duplicates)
        top.addWidget(self.duplicates_button)
        return top

    def _build_gallery(self):
        self.model = ThumbnailModel(self)
        self.model.max_thumb_size = 220
        self.gallery = JustifiedGalleryView(self)
        self.gallery.setModel(self.model)
        self.gallery.owner_tasks = lambda pair_index: self.owner._tasks_for_pair(self.pairs[pair_index]) if 0 <= pair_index < len(self.pairs) else []
        self.gallery.owner_rejected = lambda pair_index: self.owner._is_rejected(self.pairs[pair_index]) if 0 <= pair_index < len(self.pairs) else False
        self.gallery.pairSelectionChanged.connect(self._selection_changed)
        self.gallery.contextMenuRequested.connect(self._show_context_menu)
        self.gallery.activated.connect(self._accept_pair)
        self.gallery.verticalScrollBar().valueChanged.connect(self._load_visible)

    def _build_selection_bar(self):
        self.selection_bar = QWidget()
        selection_layout = QHBoxLayout(self.selection_bar)
        selection_layout.setContentsMargins(8, 4, 8, 4)
        selection_layout.setSpacing(6)
        ui_style.make_card(self.selection_bar, "selectionBar")
        self.selection_label = QLabel("")
        selection_layout.addWidget(self.selection_label, 1)
        self.tag_button = QToolButton()
        self.tag_button.setText("Tag")
        self.tag_button.setIcon(self.owner._theme_icon("tag", QStyle.StandardPixmap.SP_FileDialogContentsView))
        self.tag_button.setPopupMode(QToolButton.InstantPopup)
        self.tag_menu = QMenu(self.tag_button)
        self.tag_button.setMenu(self.tag_menu)
        selection_layout.addWidget(self.tag_button)
        self.reject_button = QPushButton("Reject")
        self.reject_button.setIcon(self.owner._theme_icon("dialog-cancel", QStyle.StandardPixmap.SP_DialogCancelButton))
        self.reject_button.clicked.connect(self._toggle_reject_selected)
        selection_layout.addWidget(self.reject_button)
        self.clear_selection_button = QPushButton("Clear")
        self.clear_selection_button.setIcon(self.owner._theme_icon("edit-clear", QStyle.StandardPixmap.SP_LineEditClearButton))
        self.clear_selection_button.clicked.connect(self.gallery.clear_selection)
        selection_layout.addWidget(self.clear_selection_button)
        self.move_to_group_button = QPushButton("Move to Group…")
        self.move_to_group_button.setIcon(self.owner._theme_icon("folder", QStyle.StandardPixmap.SP_DirIcon))
        self.move_to_group_button.clicked.connect(self._move_selected_to_group)
        selection_layout.addWidget(self.move_to_group_button)
        self.selection_bar.setVisible(False)
        return self.selection_bar

    @staticmethod
    def _build_hint():
        hint = QLabel("Ctrl+wheel: resize images  •  Ctrl+click/right-click: add/remove  •  Shift+click/right-click: select range  •  Right-drag empty space: box select")
        hint.setObjectName("mutedLabel")
        return hint

    def _build_button_box(self):
        buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        # Compare sits beside Close: it needs two or more selected images and opens them side by side.
        self.compare_button = buttons.addButton("Compare", QDialogButtonBox.ActionRole)
        self.compare_button.setToolTip("Compare the selected images side by side (select two or more; the first selected opens on the left)")
        self.compare_button.setEnabled(False)
        self.compare_button.clicked.connect(self.compare_selected)
        self.open_button = buttons.addButton("Open Selected", QDialogButtonBox.AcceptRole)
        self.open_button.setObjectName("primaryAction")
        self.open_button.clicked.connect(self.accept)
        buttons.rejected.connect(self.reject)
        return buttons

    def _dataset_changed(self, _directory):
        selected_path = None
        if 0 <= self.selected_pair_index < len(self.pairs):
            selected_path = self.pairs[self.selected_pair_index].image_path
        self.pairs = list(self.owner.pairs)
        self._caption_index.clear()
        self.model.set_pairs(self.pairs, self.model.generation + 1)
        if selected_path is not None:
            self.selected_pair_index = next((i for i, pair in enumerate(self.pairs) if pair.image_path == selected_path), 0)
        else:
            self.selected_pair_index = min(self.selected_pair_index, max(0, len(self.pairs) - 1))
        self._rebuild_filter_combo()

    def _rebuild_filter_combo(self):
        current = self.filter_combo.currentData()
        self.filter_combo.blockSignals(True)
        self.filter_combo.clear()
        self.filter_combo.addItem("All Images", "all")
        self.filter_combo.addItem("Tagged", "tagged")
        self.filter_combo.addItem("Untagged", "untagged")
        self.filter_combo.addItem("Marked", "marked")
        self.filter_combo.addItem("Rejected", "rejected")
        for mark in self.owner._all_mark_types():
            self.filter_combo.addItem(mark, f"task:{mark}")
        idx = self.filter_combo.findData(current)
        if idx >= 0:
            self.filter_combo.setCurrentIndex(idx)
        self.filter_combo.blockSignals(False)
        self._apply_filter()

    def _apply_filter(self):
        query = self.search_edit.text().strip().casefold()
        mode = self.filter_combo.currentData() or "all"
        # Marking/rejecting/tagging triggers _refresh_browse_views(), which
        # re-runs this same filter to reflect updated badges - not because
        # the user changed the search or filter. Unconditionally clearing
        # selection here meant any bulk action (via the context menu, or the
        # persistent selection bar below) wiped the selection after a single
        # action, so a sequence of actions on the same set required
        # reselecting every time. Preserving still-visible selected items
        # fixes that, while a genuine search/filter change still correctly
        # drops items that are no longer visible.
        previous_selection = set(self.gallery.selected_pair_indices())
        visible = []
        needs_caption = bool(query) or mode in ("tagged", "untagged")
        for i, pair in enumerate(self.pairs):
            caption, exists = self._caption_entry(i, pair) if needs_caption else ("", False)
            filename_match = not query or query in pair.image_path.name.casefold()
            caption_match = not query or query in caption
            if query and not (filename_match or caption_match):
                continue
            if mode == "tagged" and not exists:
                continue
            if mode == "untagged" and exists:
                continue
            if mode == "marked" and not self.owner._tasks_for_pair(pair):
                continue
            if mode == "rejected" and not self.owner._is_rejected(pair):
                continue
            if mode.startswith("task:") and mode[5:] not in self.owner._tasks_for_pair(pair):
                continue
            visible.append(i)
        self.model.set_visible_indices(visible)
        retained_rows = {
            row for row in (self.model.row_for_pair_index(i) for i in visible if i in previous_selection)
            if row >= 0
        }
        if retained_rows:
            self.gallery._select_rows(retained_rows, QItemSelectionModel.ClearAndSelect)
            self.gallery.pairSelectionChanged.emit(self.gallery.selected_pair_indices())
        else:
            self.gallery.clear_selection()
        self.view_label.setText(f"{len(visible)} / {len(self.pairs)}")
        QTimer.singleShot(0, self._load_visible)

    def _caption_validity_key(self, pair):
        """Cheap token that changes whenever this pair's caption source changes (one stat, no read)."""
        owner = self.owner
        try:
            if owner._effective_caption_mode() == "csv":
                return ("csv", owner._csv_key(Path(owner.csv_path)))
            stat = os.stat(pair.text_path)
            return ("txt", stat.st_mtime_ns, stat.st_size)
        except OSError:
            return ("txt", None)

    def _caption_entry(self, index, pair):
        """``(casefolded caption, exists)`` for a pair, re-read only when its caption source changed."""
        key = self._caption_validity_key(pair)
        cached = self._caption_index.get(index)
        if cached is not None and cached[0] == key:
            return cached[1], cached[2]
        try:
            caption, exists = self.owner._caption_for_pair(pair)
        except (OSError, UnicodeError, ValueError):
            caption, exists = "", False
        folded = caption.casefold()
        self._caption_index[index] = (key, folded, exists)
        return folded, exists

    def _load_visible(self):
        if not self.model.rowCount():
            return
        offset = self.gallery.verticalScrollBar().value()
        bottom = offset + self.gallery.viewport().height()
        for row, rect, pair_index in self.gallery.cell_geometries:
            if rect.bottom() >= offset - 300 and rect.top() <= bottom + 300:
                self.model.request_thumbnail(pair_index)
        self.gallery.viewport().update()

    def _update_selection_order(self, pair_indices):
        """Keep the order the images were selected in: still-selected ones keep their place, new ones go to the end."""
        current = set(pair_indices)
        order = [i for i in self._selection_order if i in current]
        known = set(order)
        order.extend(i for i in pair_indices if i not in known)
        self._selection_order = order

    def _selection_changed(self, pair_indices):
        self._update_selection_order(pair_indices)
        if hasattr(self, "compare_button"):
            self.compare_button.setEnabled(len(pair_indices) >= 2)
        if pair_indices:
            self.selected_pair_index = pair_indices[-1]
        count = len(pair_indices)
        # Slides open / closed instead of popping in and shoving the gallery around.
        motion.animate_height(self.selection_bar, getattr(self.owner, "settings", None), count > 0, key="selection_bar.slide")
        if count:
            self.selection_label.setText(f"{count} image{'s' if count != 1 else ''} selected")
            self._rebuild_tag_menu(pair_indices)
            all_rejected = all(self.owner._is_rejected(self.pairs[i]) for i in pair_indices)
            self.reject_button.setText("Unreject" if all_rejected else "Reject")

    def _rebuild_tag_menu(self, pair_indices):
        self.tag_menu.clear()
        for task in self.owner._all_mark_types():
            action = self.tag_menu.addAction(task)
            action.setCheckable(True)
            action.setChecked(all(task in self.owner._tasks_for_pair(self.pairs[i]) for i in pair_indices))
            action.triggered.connect(lambda checked, t=task, inds=list(pair_indices): self.owner.set_tasks_for_indices(inds, t, checked))
        self.tag_menu.addSeparator()
        clear_action = self.tag_menu.addAction("Clear All Tasks")
        clear_action.triggered.connect(lambda checked=False, inds=list(pair_indices): self.owner.clear_tasks_for_indices(inds))

    def _toggle_reject_selected(self):
        pair_indices = self.gallery.selected_pair_indices()
        if not pair_indices:
            return
        all_rejected = all(self.owner._is_rejected(self.pairs[i]) for i in pair_indices)
        self.owner.set_rejected_for_indices(pair_indices, not all_rejected)
        self.reject_button.setText("Reject" if all_rejected else "Unreject")

    def _move_selected_to_group(self):
        pair_indices = self.gallery.selected_pair_indices()
        if not pair_indices:
            return
        # Moving files out of the current directory makes this dialog's own
        # `self.pairs` stale (those images no longer live where it thinks),
        # so close it afterward - matching how "Open Selected in Main
        # Workspace" already closes the dialog on a context-changing action.
        # Re-opening Browse afterward reflects the move correctly.
        if self.owner.move_selected_to_group(pair_indices) is not None:
            self.accept()

    def compare_selected(self):
        """Open the Compare window with the selected images, in the order they were selected."""
        order = [i for i in self._selection_order if 0 <= i < len(self.pairs)]
        if len(order) < 2:
            return
        from ...dialogs.compare_images import CompareDialog
        dialog = CompareDialog([self.pairs[i].image_path for i in order], [pair.image_path for pair in self.pairs],
                               self, getattr(self.owner, "settings", None))
        dialog.exec()

    def _find_similar(self, pair_index):
        pair = self.pairs[pair_index] if 0 <= pair_index < len(self.pairs) else None
        if pair is None:
            return
        self.accept()
        self.owner.open_similarity_search(pair)

    def _find_duplicates(self):
        # Same reasoning as _move_selected_to_group/_find_similar: this
        # dialog's own `self.pairs` snapshot goes stale the moment
        # duplicate results get acted on (moved/rejected elsewhere), and
        # DuplicatesDialog's own "Select Checked in Browse" already reopens
        # a fresh Browse dialog when needed - so close this one first
        # rather than stacking a second Browse window behind it.
        self.accept()
        self.owner.open_duplicates_finder()

    def _select_pair(self, pair_index):
        row = self.model.row_for_pair_index(pair_index)
        if row >= 0:
            idx = self.model.index(row, 0)
            self.gallery._selection.select_single(row)
            self.gallery._sync_selection_model()
            self.gallery.setCurrentIndex(idx)
            self.gallery.scrollTo(idx, QAbstractItemView.PositionAtCenter)
            self.selected_pair_index = pair_index
            self.model.request_thumbnail(pair_index)

    def _accept_pair(self, pair_index):
        self.selected_pair_index = pair_index
        self.accept()

    def _show_context_menu(self, pair_indices, global_pos):
        if not pair_indices:
            return
        menu = QMenu(self)
        mark_menu = menu.addMenu("Tasks")
        for task in self.owner._all_mark_types():
            action = mark_menu.addAction(task)
            action.setCheckable(True)
            action.setChecked(all(task in self.owner._tasks_for_pair(self.pairs[i]) for i in pair_indices))
            action.triggered.connect(lambda checked, t=task, inds=list(pair_indices): self.owner.set_tasks_for_indices(inds, t, checked))
        clear_action = mark_menu.addAction("Clear All Tasks")
        clear_action.triggered.connect(lambda checked=False, inds=list(pair_indices): self.owner.clear_tasks_for_indices(inds))
        mark_menu.addSeparator()
        reject_action = mark_menu.addAction("Reject")
        reject_action.setCheckable(True)
        reject_action.setChecked(all(self.owner._is_rejected(self.pairs[i]) for i in pair_indices))
        reject_action.triggered.connect(lambda checked, inds=list(pair_indices): self.owner.set_rejected_for_indices(inds, checked))
        manage_action = mark_menu.addAction("Manage Custom Marks…")
        manage_action.triggered.connect(self.owner.manage_custom_marks)
        menu.addSeparator()
        scale_action = menu.addAction("Scale Selected…")
        scale_action.triggered.connect(lambda checked=False, inds=list(pair_indices): self.owner.scale_images(inds))
        move_action = menu.addAction("Move Selected Images…")
        move_action.triggered.connect(lambda checked=False, inds=list(pair_indices): self.owner.move_images(inds))
        move_group_action = menu.addAction("Move to Group…")
        move_group_action.triggered.connect(self._move_selected_to_group)
        if len(pair_indices) == 1:
            similar_action = menu.addAction("Find Similar Images…")
            similar_action.triggered.connect(lambda checked=False, i=pair_indices[0]: self._find_similar(i))
        if len(pair_indices) >= 2:
            compare_action = menu.addAction("Compare Selected…")
            compare_action.triggered.connect(self.compare_selected)
        menu.addSeparator()
        open_action = menu.addAction("Open Selected in Main Workspace")
        open_action.triggered.connect(self.accept)
        menu.exec(global_pos)

    def accept(self):
        selected = self.gallery.selected_pair_indices()
        index = selected[-1] if selected else self.selected_pair_index
        if 0 <= index < len(self.pairs):
            self.owner.select_pair(index)
        super().accept()
