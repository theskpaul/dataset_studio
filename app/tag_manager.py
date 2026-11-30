from __future__ import annotations

import re
from pathlib import Path

from .ui.themed_slider import ThemedSlider
from PySide6.QtCore import Qt, QThreadPool, QTimer
from PySide6.QtGui import QColor, QFontMetrics, QPalette, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QDialog, QFrame, QHBoxLayout, QInputDialog, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox, QPushButton,
    QSplitter, QTabWidget, QToolButton, QVBoxLayout, QWidget,
)

from . import motion, ui_style
from .ui.tagging.components import (
    _ThumbSignals, _ThumbTask, TagTableDelegate, TagTableModel, TagTableView,
)













class TagManagerDialog(QDialog):
    """Virtualized, delegate-painted dataset-wide token manager."""
    PAGE_MARGINS = (8, 8, 8, 8)     # air between the window edge and the content
    PAGE_SPACING = 6
    CARD_MARGINS = (8, 6, 8, 6)     # air between a card's border and what is inside it

    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor
        if hasattr(self.editor, "datasetChanged"):
            self.editor.datasetChanged.connect(self._dataset_changed)
        self.setWindowTitle("Tag Manager")
        self._restore_dialog_size()
        self.setMinimumSize(960, 620)
        self._init_state()
        self._layout_ready = False

        root = QVBoxLayout(self); root.setContentsMargins(*self.PAGE_MARGINS); root.setSpacing(self.PAGE_SPACING)
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_manage_tab(), "Manage Tags")
        self._build_statistics_tab()
        root.addWidget(self.tabs, 1)
        root.addLayout(self._build_close_row())
        self._apply_theme_appearance(); self._rebuild_global_counts(); self._refresh_global_tokens()
        QTimer.singleShot(0, self._resize_rows)
        if self._pairs:
            self.table.selectRow(0)

    def showEvent(self, event):
        """Size the rows before the first paint.

        The table only knows its real width once the window is laid out. Sizing the rows later
        (a zero-delay timer) let the first frame show every row at the default height with the
        thumbnails jammed together. Here the layout is already done and nothing is drawn yet.
        """
        super().showEvent(event)
        if not self._layout_ready:
            self._layout_ready = True
            layout = self.layout()
            if layout is not None:
                layout.activate()
            self._invalidate_row_height_cache()
            self._resize_rows()

    def _restore_dialog_size(self):
        saved = self.editor.settings.value("tag_manager/dialog_size", [], type=list)
        if isinstance(saved, (list, tuple)) and len(saved) == 2:
            self.resize(max(960, int(saved[0])), max(620, int(saved[1])))
        else:
            self.resize(1240, 780)

    def _init_state(self):
        editor = self.editor
        self._pairs = list(editor.pairs)
        self._current_pair = None
        self._caption_cache = {}
        self._global_counts = {}
        self._thumb_size = max(80, min(256, int(editor.settings.value("tag_manager/thumb_size", 135, type=int))))
        self._thumbnail_cache = {}
        self._thumbnail_pending = set()
        self._thumb_signals = _ThumbSignals()
        self._thumb_signals.loaded.connect(self._thumbnail_loaded)
        self._thumb_pool = QThreadPool(self)
        self._thumb_pool.setMaxThreadCount(2)
        self._row_resize_timer = QTimer(self); self._row_resize_timer.setSingleShot(True); self._row_resize_timer.setInterval(50)
        self._row_resize_timer.timeout.connect(self._resize_rows)
        self._row_height_cache = {}
        # Per-image token-order history.  Entries are created only after a reorder,
        # so the row stays visually clean until the user actually changes it.
        self._order_history = {}

    def _build_manage_tab(self):
        manage_tab = QWidget()
        manage_layout = QVBoxLayout(manage_tab); manage_layout.setContentsMargins(4, 4, 4, 2); manage_layout.setSpacing(6)
        manage_layout.addLayout(self._build_manage_header())
        self.splitter = QSplitter(Qt.Vertical); manage_layout.addWidget(self.splitter, 1)
        self.splitter.addWidget(self._build_image_panel())
        self.splitter.addWidget(self._build_global_panel())
        self._connect_manage_signals()
        self._restore_global_splitter()
        manage_bottom_row = QHBoxLayout(); manage_bottom_row.addStretch(1); manage_bottom_row.addWidget(self.global_expand_button); manage_layout.addLayout(manage_bottom_row)
        return manage_tab

    def _build_manage_header(self):
        header = QHBoxLayout()
        header.setSpacing(10)
        title = QLabel("Tag Manager"); title.setObjectName("dialogTitle"); header.addWidget(title); header.addStretch(1)
        header.addWidget(QLabel("Thumbnails:"))
        self.thumb_slider = ThemedSlider(Qt.Horizontal); self.thumb_slider.setRange(80, 256); self.thumb_slider.setFixedWidth(220); header.addWidget(self.thumb_slider)
        self.thumb_size_label = QLabel(f"{self._thumb_size}px"); self.thumb_size_label.setMinimumWidth(42); header.addWidget(self.thumb_size_label)
        self.global_count_label = QLabel("0 tokens"); self.global_count_label.setObjectName("mutedLabel"); header.addWidget(self.global_count_label)
        return header

    def _build_image_panel(self):
        settings = self.editor.settings
        image_panel = ui_style.make_card(QWidget())
        image_layout = QVBoxLayout(image_panel); image_layout.setContentsMargins(*self.CARD_MARGINS); image_layout.setSpacing(6)
        controls = QHBoxLayout(); controls.setSpacing(10); controls.addWidget(QLabel("Search tags:"))
        self.tag_search_edit = QLineEdit(); self.tag_search_edit.setMinimumHeight(32); self.tag_search_edit.setPlaceholderText("Filter images by tag… (use -tag to exclude)"); self.tag_search_edit.setClearButtonEnabled(True); self.tag_search_edit.setToolTip("Comma-separated terms are required together. Prefix a term with - to exclude it, e.g. kurti, front view - black."); controls.addWidget(self.tag_search_edit, 1)
        image_layout.addLayout(controls)

        self.model = TagTableModel(self._pairs, self)
        self.table = TagTableView(self); self.table.setFrameShape(QFrame.NoFrame)
        self.delegate = TagTableDelegate(self, self.table); self.table.setItemDelegate(self.delegate); self.table.setModel(self.model)
        self.table.horizontalHeader().setMinimumSectionSize(self._image_column_min_width())
        self.table.verticalHeader().setDefaultSectionSize(self._thumb_size + 14)
        saved_col = int(settings.value("tag_manager/image_column_width", 0, type=int) or 0)
        self.table.setColumnWidth(0, max(self._image_column_min_width(), saved_col or self._image_column_default_width()))
        self.table.selectionModel().selectionChanged.connect(self._on_table_selection)
        self.table.horizontalHeader().sectionResized.connect(self._table_section_resized)
        image_layout.addWidget(self.table, 1)
        return image_panel

    def _build_global_panel(self):
        global_panel = ui_style.make_card(QWidget())
        global_layout = QVBoxLayout(global_panel); global_layout.setContentsMargins(*self.CARD_MARGINS); global_layout.setSpacing(6)
        grow = QHBoxLayout(); grow.setSpacing(10); heading = QLabel("Global Token List"); heading.setObjectName("sectionHeading"); grow.addWidget(heading); grow.addSpacing(10)
        grow.addWidget(QLabel("Order:"))
        self.sort_combo = QComboBox(); self.sort_combo.addItem("Alphabetical", "alpha"); self.sort_combo.addItem("Popularity", "popularity"); self.sort_combo.setSizeAdjustPolicy(QComboBox.AdjustToContents); grow.addWidget(self.sort_combo)
        grow.addStretch(1)
        self.global_collapse_button = QToolButton(); self.global_collapse_button.setText("▼"); self.global_collapse_button.setToolTip("Collapse Global Token List"); self.global_collapse_button.clicked.connect(self.toggle_global_list); grow.addWidget(self.global_collapse_button); global_layout.addLayout(grow)
        srow = QHBoxLayout(); srow.setSpacing(10); srow.addWidget(QLabel("Search:")); self.global_search_edit = QLineEdit(); self.global_search_edit.setMinimumHeight(32); self.global_search_edit.setPlaceholderText("Search global tags…"); srow.addWidget(self.global_search_edit,1); global_layout.addLayout(srow)
        self.global_list = QListWidget(); self.global_list.setFrameShape(QFrame.NoFrame); self.global_list.setSelectionMode(QAbstractItemView.NoSelection); global_layout.addWidget(self.global_list,1)
        self.global_panel = global_panel
        self.global_expand_button = QToolButton(); self.global_expand_button.setText("▲"); self.global_expand_button.clicked.connect(self.toggle_global_list); self.global_expand_button.hide()
        return global_panel

    def _connect_manage_signals(self):
        self.thumb_slider.valueChanged.connect(self._set_thumb_size); self.thumb_slider.setValue(self._thumb_size)
        self.tag_search_edit.textChanged.connect(self._apply_tag_manager_filter); self.tag_search_edit.returnPressed.connect(self._apply_tag_manager_filter)
        self.global_search_edit.textChanged.connect(self._refresh_global_tokens); self.global_search_edit.returnPressed.connect(self._refresh_global_tokens)
        self.sort_combo.currentIndexChanged.connect(self._refresh_global_tokens)

    def _restore_global_splitter(self):
        settings = self.editor.settings
        saved_splitter = settings.value("tag_manager/global_splitter", [520,180])
        try:
            saved_splitter = [int(v) for v in saved_splitter]
        except (TypeError, ValueError):
            saved_splitter = [520, 180]
        if len(saved_splitter) != 2: saved_splitter = [520,180]
        self.splitter.setSizes(saved_splitter); self.splitter.setCollapsible(0,False); self.splitter.setCollapsible(1,False)
        self._global_list_collapsed = bool(settings.value("tag_manager/global_collapsed", False, type=bool))
        self._global_expanded_height = max(120, saved_splitter[1])
        self._update_global_button()
        if self._global_list_collapsed: self.global_panel.hide(); self.splitter.setSizes([sum(saved_splitter),0])

    def _build_statistics_tab(self):
        # Statistics tab: the same tag-frequency/co-occurrence analysis
        # previously only reachable via Tools -> Tag Statistics-, now built
        # lazily (only once the tab is actually opened, since it scans every
        # caption) so opening Tag Manager to edit tags doesn't pay that cost
        # up front. See TagStatsPanel in dialogs.py, shared with the
        # standalone Tools-menu entry point so there's one implementation.
        self.stats_panel = None
        self._stats_tab_index = self.tabs.addTab(QWidget(), "Statistics")
        self.tabs.currentChanged.connect(self._on_tab_changed)

    def _build_close_row(self):
        close_row = QHBoxLayout(); close_row.setContentsMargins(0, 2, 0, 0); close_row.addStretch(1); close_btn = QPushButton("Close"); close_btn.setObjectName("primaryAction"); close_btn.setMinimumHeight(32); close_btn.clicked.connect(self.accept); close_row.addWidget(close_btn)
        return close_row

    def _dataset_changed(self, _directory):
        if self.stats_panel is not None:
            self.stats_panel.stop()
            self.stats_panel = None
            self.tabs.removeTab(self._stats_tab_index)
            self._stats_tab_index = self.tabs.addTab(QWidget(), "Statistics")
        current_path = self._current_pair.image_path if self._current_pair else None
        self._pairs = list(self.editor.pairs)
        self._caption_cache.clear()
        self._thumbnail_cache.clear()
        self._thumbnail_pending.clear()
        self.model.set_pairs(self._pairs)
        self.table.horizontalHeader().setMinimumSectionSize(self._image_column_min_width())     # new names, new minimum
        self.table.setColumnWidth(0, max(self._image_column_min_width(), self.table.columnWidth(0)))
        self._refresh_global_data()
        if current_path is not None:
            for row, pair in enumerate(self._pairs):
                if pair.image_path == current_path:
                    self.table.selectRow(row)
                    break
        elif self._pairs:
            self.table.selectRow(0)

    def _refresh_global_data(self):
        self._rebuild_global_counts()
        self._refresh_global_tokens()
        self._invalidate_row_height_cache()
        self._row_resize_timer.start()          # restarts the 50 ms timer: several changes -> one resize

    def _on_tab_changed(self, index):
        if index != self._stats_tab_index or self.stats_panel is not None:
            return
        from .dialogs import TagStatsPanel

        self.stats_panel = TagStatsPanel(self.editor)
        layout = QVBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.stats_panel)
        self.tabs.widget(self._stats_tab_index).setLayout(layout)
        self.stats_panel.start()

    def show_statistics_tab(self):
        self.tabs.setCurrentIndex(self._stats_tab_index)

    def reject(self):
        if self.stats_panel is not None:
            self.stats_panel.stop()
        super().reject()

    @staticmethod
    def _tokens_from_caption(caption):
        return [p.strip() for p in re.split(r",", caption.replace("\r\n", "\n")) if p.strip()]

    def _tokens_for_pair(self, pair):
        key = str(pair.image_path)
        mode = self.editor._effective_caption_mode()
        try:
            stamp = pair.text_path.stat().st_mtime_ns if mode == "txt" and pair.text_path.is_file() else Path(self.editor.csv_path).stat().st_mtime_ns if self.editor.csv_path else 0
        except OSError: stamp = 0
        cached = self._caption_cache.get(key)
        if cached and cached[0] == stamp and cached[1] == mode: return list(cached[2])
        try:
            caption, exists = self.editor._caption_for_pair(pair)
        except (OSError, UnicodeError):
            caption, exists = "", False
        tokens = self._tokens_from_caption(caption) if exists else []
        # Entry: (stamp, mode, tokens, caption, exists). Tokens are a tuple,
        # and the caption string is dropped (None) when it is exactly the
        # joined tokens, which is the usual case, so a large dataset does not
        # keep every caption twice. _caption_text_for_pair rebuilds it.
        stored_caption = None if caption == ", ".join(tokens) else caption
        self._caption_cache[key] = (stamp, mode, tuple(tokens), stored_caption, exists)
        return list(tokens)

    def _caption_text_for_pair(self, pair):
        tokens = self._tokens_for_pair(pair); cached = self._caption_cache.get(str(pair.image_path))
        if not cached: return ", ".join(tokens), bool(tokens)
        return (cached[3] if cached[3] is not None else ", ".join(cached[2])), bool(cached[4])

    NAME_COLUMN_CAP = 420          # a very long name is shortened with "..." beyond this, so the token column keeps its room

    def _longest_name_width(self):
        """Pixel width of the longest image name in the font the cell uses. Cached until the pairs or the font change."""
        font = self.table.font() if hasattr(self, "table") else self.font()
        key = (len(self._pairs), id(self._pairs[0]) if self._pairs else 0, font.key())
        cached = getattr(self, "_name_width_cache", None)
        if cached and cached[0] == key:
            return cached[1]
        metrics = QFontMetrics(font)
        width = max((metrics.horizontalAdvance(p.image_path.name) for p in self._pairs), default=72)
        self._name_width_cache = (key, width)
        return width

    def _image_column_min_width(self):
        # picture + its paddings (10 left, 12 gap, 10 right) + the longest name (capped) + a little air
        return self._thumb_size + 10 + 12 + 10 + max(72, min(self.NAME_COLUMN_CAP, self._longest_name_width() + 6))
    def _image_column_default_width(self): return self._thumb_size + 220

    def _thumb_key(self, path, size):
        try: stamp = path.stat().st_mtime_ns
        except OSError: stamp = 0
        return (str(path), stamp, int(size))

    def _request_thumbnail(self, path, size):
        key = self._thumb_key(path,size)
        if key in self._thumbnail_cache or key in self._thumbnail_pending: return
        self._thumbnail_pending.add(key)
        self._thumb_pool.start(_ThumbTask(path,size,key,self._thumb_signals))

    def _thumbnail_loaded(self, key, image):
        self._thumbnail_pending.discard(key)
        if not image.isNull(): self._thumbnail_cache[key] = QPixmap.fromImage(image)
        if len(self._thumbnail_cache) > 300: self._thumbnail_cache.pop(next(iter(self._thumbnail_cache)))
        self.table.viewport().update()

    def _set_thumb_size(self, value):
        self._thumb_size = max(80,min(256,int(value))); self.thumb_size_label.setText(f"{self._thumb_size}px"); self.editor.settings.setValue("tag_manager/thumb_size",self._thumb_size)
        self._invalidate_row_height_cache()
        self.table.horizontalHeader().setMinimumSectionSize(self._image_column_min_width())
        self.table.setColumnWidth(0, max(self._image_column_min_width(), self.table.columnWidth(0)))
        self._row_resize_timer.start()
        self.table.viewport().update()

    def _table_section_resized(self, section, old_size, new_size):
        if section == 0:
            minimum = self._image_column_min_width()
            if new_size < minimum:
                QTimer.singleShot(0, lambda: self.table.setColumnWidth(0, minimum))
            else:
                self.editor.settings.setValue("tag_manager/image_column_width", int(new_size))
        if section == 1 and old_size != new_size:
            self._invalidate_row_height_cache()
            self._row_resize_timer.start()

    def _invalidate_row_height_cache(self):
        self._row_height_cache.clear()

    def _row_height(self, row, width, font):
        index = self.model.index(row, 1)
        tokens = tuple(index.data(Qt.UserRole + 1) or [])
        # Key on a hash of the tokens (the row index is in the key too), not
        # the tuple itself, so the cache does not retain a token tuple per row.
        key = (row, hash(tokens), int(width), int(font.pointSize()), int(self._thumb_size))
        cached = self._row_height_cache.get(key)
        if cached is not None:
            return cached
        height = max(self._thumb_size + 14, self.delegate.row_height(list(tokens), width, font))
        self._row_height_cache[key] = height
        return height

    def _resize_rows(self):
        if not self.table.model(): return
        font = self.delegate.view_font()
        width = max(100, self.table.columnWidth(1))
        self.table.setUpdatesEnabled(False)
        try:
            for row in range(self.model.rowCount()):
                self.table.setRowHeight(row, self._row_height(row, width, font))
        finally:
            self.table.setUpdatesEnabled(True)

    def _on_table_selection(self, selected, deselected):
        indexes = self.table.selectionModel().selectedRows()
        self._current_pair = indexes[0].data(Qt.UserRole) if indexes else None

    def _apply_theme_appearance(self):
        app = QApplication.instance()
        if app is None: return
        pal = QPalette(app.palette())
        base = pal.color(QPalette.Base); window = pal.color(QPalette.Window)
        alternate = QColor(round(base.red()*.92+window.red()*.08),round(base.green()*.92+window.green()*.08),round(base.blue()*.92+window.blue()*.08))
        pal.setColor(QPalette.AlternateBase,alternate)
        self.setPalette(pal); self.table.setPalette(pal); self.table.viewport().setAutoFillBackground(True)

    def _apply_tag_manager_filter(self):
        self.model.set_filter(self.tag_search_edit.text())
        self._invalidate_row_height_cache()
        self._row_resize_timer.start()
        self._refresh_global_tokens()

    def _save_order(self,pair,tokens,refresh_stats=True):
        updated=", ".join(t.strip() for t in tokens if t.strip())
        try: self.editor._save_caption(pair,updated)
        except (OSError,UnicodeDecodeError,ValueError) as exc: QMessageBox.critical(self,"Tag Manager",str(exc)); return
        if self.editor.current_pair is not None and self.editor.current_pair.image_path == pair.image_path:
            self.editor.saved_text.setPlainText(updated); self.editor.text_edit.setPlainText(updated); self.editor.update_token_count()
        self.editor._patch_directory_snapshot(pair)
        if refresh_stats: self.editor._start_dataset_stats_refresh()
        self.editor.status_label.setText(f"Updated tags for {pair.image_path.name}.")

    def _pair_key(self, pair):
        return str(pair.image_path)

    def _record_order_change(self, pair, previous_tokens, new_tokens):
        key = self._pair_key(pair)
        state = self._order_history.setdefault(key, {"undo": [], "redo": []})
        state["undo"].append(list(previous_tokens))
        # A new edit creates a new branch; redo states from the old branch are no
        # longer valid. Keep a modest history so accidental reorder operations do
        # not consume unbounded memory.
        state["redo"].clear()
        if len(state["undo"]) > 50:
            del state["undo"][:-50]

    def _order_action(self, pair, action):
        key = self._pair_key(pair)
        state = self._order_history.get(key)
        if not state:
            return
        current = self._tokens_for_pair(pair)
        if action == "undo":
            if not state["undo"]:
                return
            target = list(state["undo"].pop())
            state["redo"].append(current)
        elif action == "redo":
            if not state["redo"]:
                return
            target = list(state["redo"].pop())
            state["undo"].append(current)
        else:
            return
        self._save_order(pair, target, False)
        self._caption_cache.pop(key, None)
        self._invalidate_row_height_cache()
        self.model.refresh_pair(pair)
        self._rebuild_global_counts()
        self._refresh_global_tokens()
        self.table.viewport().update()

    def _tokens_reordered(self,pair,tokens):
        previous = self._tokens_for_pair(pair)
        if previous == list(tokens):
            return
        self._record_order_change(pair, previous, tokens)
        self._save_order(pair,tokens,False)
        self._caption_cache.pop(self._pair_key(pair),None)
        self._invalidate_row_height_cache()
        self.model.refresh_pair(pair)
        self._rebuild_global_counts()
        self._refresh_global_tokens()
        self.table.viewport().update()

    def _delete_token(self,pair,index):
        tokens=self._tokens_for_pair(pair)
        if 0<=index<len(tokens): tokens.pop(index); self._save_order(pair,tokens); self._caption_cache.pop(str(pair.image_path),None); self._invalidate_row_height_cache(); self.model.refresh_pair(pair); self._rebuild_global_counts(); self._refresh_global_tokens()

    def _show_token_menu(self,pair,index,pos):
        tokens=self._tokens_for_pair(pair)
        if not (0<=index<len(tokens)): return
        menu=QMenu(self); copy=menu.addAction("Copy"); delete=menu.addAction("Delete"); chosen=menu.exec(pos)
        if chosen is copy: QApplication.clipboard().setText(tokens[index])
        elif chosen is delete: self._delete_token(pair,index)

    def _show_blank_menu(self,pair,pos):
        menu=QMenu(self); paste=menu.addAction("Paste"); text=QApplication.clipboard().text().strip(); paste.setEnabled(bool(text)); chosen=menu.exec(pos)
        if chosen is paste:
            tokens=self._tokens_for_pair(pair); seen={x.casefold() for x in tokens}; additions=self._tokens_from_caption(text)
            for token in additions:
                if token.casefold() not in seen: tokens.append(token); seen.add(token.casefold())
            self._save_order(pair,tokens); self._caption_cache.pop(str(pair.image_path),None); self._invalidate_row_height_cache(); self.model.refresh_pair(pair); self._rebuild_global_counts(); self._refresh_global_tokens()

    def add_tags_to_pair(self,pair):
        existing=self._tokens_for_pair(pair); text,ok=QInputDialog.getText(self,"Add Tags",f"Tags for {pair.image_path.name} (comma-separated):")
        if not ok:return
        additions=self._tokens_from_caption(text); seen={x.casefold() for x in existing}; merged=list(existing)
        for t in additions:
            if t.casefold() not in seen: merged.append(t); seen.add(t.casefold())
        if merged!=existing: self._save_order(pair,merged); self._caption_cache.pop(str(pair.image_path),None); self._invalidate_row_height_cache(); self.model.refresh_pair(pair); self._rebuild_global_counts(); self._refresh_global_tokens()

    def _rebuild_global_counts(self):
        counts={}
        for pair in self._pairs:
            for token in self._tokens_for_pair(pair):
                k=token.casefold(); counts.setdefault(k,[token,0])[1]+=1
        self._global_counts=counts

    def _refresh_global_tokens(self):
        items=list(self._global_counts.values()); query=self.global_search_edit.text().strip().casefold() if hasattr(self,'global_search_edit') else ''
        if query: items=[v for v in items if query in v[0].casefold()]
        if self.sort_combo.currentData()=='popularity': items.sort(key=lambda v:(-v[1],v[0].casefold()))
        else: items.sort(key=lambda v:v[0].casefold())
        self.global_list.setUpdatesEnabled(False); self.global_list.clear()
        for token,count in items:
            item=QListWidgetItem(f"{token}    ({count})"); item.setToolTip(f"{count} image{'s' if count!=1 else ''}"); self.global_list.addItem(item)
        self.global_list.setUpdatesEnabled(True); self.global_count_label.setText(f"{len(items)} tokens")

    def _update_global_button(self, panel=True):
        collapsed=self._global_list_collapsed
        if panel: self.global_panel.setVisible(not collapsed)
        self.global_collapse_button.setVisible(not collapsed); self.global_expand_button.setVisible(collapsed)

    def toggle_global_list(self):
        sizes=self.splitter.sizes(); total=max(1,sum(sizes))
        settings=self.editor.settings
        if self._global_list_collapsed:
            self._global_list_collapsed=False; self.global_panel.show(); h=min(max(120,self._global_expanded_height),max(120,total-180))
            self.splitter.setSizes([total,0])
            motion.animate_splitter(self.splitter,[total-h,h],settings,key="tagmanager.slide")
        else:
            if len(sizes)==2 and sizes[1]>=100:self._global_expanded_height=sizes[1]
            self._global_list_collapsed=True
            def finish():
                if self._global_list_collapsed: self.global_panel.hide(); self.splitter.setSizes([total,0])
                self._resize_rows()
            motion.animate_splitter(self.splitter,[total,0],settings,done=finish,key="tagmanager.slide")
            self._update_global_button(panel=False)      # the panel hides itself once it has slid shut
            return
        self._update_global_button()

    def closeEvent(self,event):
        if self.stats_panel is not None:
            self.stats_panel.stop()
        self.editor.settings.setValue("tag_manager/dialog_size",[self.width(),self.height()]); self.editor.settings.setValue("tag_manager/image_column_width",self.table.columnWidth(0)); self.editor.settings.setValue("tag_manager/global_splitter",self.splitter.sizes()); self.editor.settings.setValue("tag_manager/global_collapsed",self._global_list_collapsed); self.editor._settings_changed(); super().closeEvent(event)
