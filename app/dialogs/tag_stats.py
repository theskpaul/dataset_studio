from __future__ import annotations

import csv

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox,
    QPushButton, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)
from ..ui.themed_progress import ThemedProgressBar


class TagStatsPanel(QWidget):
    """Dataset-wide tag frequency and co-occurrence analysis.

    Reads every caption in the dataset (chunked across the event loop, the
    same pattern used for tag-suggestion building and directory-load prefix
    refresh - see _rebuild_tag_suggestions_batch / _prefix_refresh_batch -
    so this never blocks the GUI thread regardless of dataset size), then
    shows sortable, filterable tables: per-tag share of the dataset, common
    tag combinations, and rare/unusual combinations.

    Reusable: TagStatsDialog below wraps this in a standalone dialog for
    the Tools menu, and Tag Manager embeds it directly as a "Statistics"
    tab, so tag editing and tag analysis live in the same window instead of
    requiring a separate one.
    """

    BATCH_SIZE = 20
    MAX_PAIR_TAGS_PER_IMAGE = 80  # bound worst-case combination cost per image
    RARE_MAX_TOGETHER = 2   # co-occurrence count at/below this counts as "rare together"
    RARE_MIN_ALONE = 5      # each tag must appear at least this often on its own to qualify

    def __init__(self, owner, parent=None):
        super().__init__(parent)
        self.owner = owner
        self.pairs = list(owner.pairs)
        self._cancelled = False
        self._started = False
        self._index = 0
        self._tag_counts = {}
        self._tag_display = {}
        self._pair_counts = {}
        self._images_with_captions = 0

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        self.summary_label = QLabel("Not yet analyzed.")
        root.addWidget(self.summary_label)

        self.progress_bar = ThemedProgressBar()
        self.progress_bar.setMaximum(max(1, len(self.pairs)))
        self.progress_bar.setVisible(False)
        root.addWidget(self.progress_bar)

        tabs = QTabWidget()
        root.addWidget(tabs, 1)
        self._build_tag_page(tabs)
        self._build_pair_page(tabs)
        self._build_rare_page(tabs)

    def _build_tag_page(self, tabs):
        tag_page = QWidget()
        tag_layout = QVBoxLayout(tag_page)
        search_row = QHBoxLayout()
        self.tag_search = QLineEdit()
        self.tag_search.setPlaceholderText("Filter tags…")
        self.tag_search.textChanged.connect(self._filter_tag_table)
        search_row.addWidget(self.tag_search, 1)
        self.export_tags_button = QPushButton("Export CSV…")
        self.export_tags_button.clicked.connect(self._export_tag_table)
        search_row.addWidget(self.export_tags_button)
        tag_layout.addLayout(search_row)
        self.tag_table = QTableWidget(0, 3)
        self.tag_table.setHorizontalHeaderLabels(["Tag", "Count", "% of dataset"])
        self.tag_table.setSortingEnabled(True)
        self.tag_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tag_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        tag_layout.addWidget(self.tag_table, 1)
        tabs.addTab(tag_page, "Tags")

    def _build_pair_page(self, tabs):
        pair_page = QWidget()
        pair_layout = QVBoxLayout(pair_page)
        pair_search_row = QHBoxLayout()
        self.pair_search = QLineEdit()
        self.pair_search.setPlaceholderText("Filter combinations…")
        self.pair_search.textChanged.connect(self._filter_pair_table)
        pair_search_row.addWidget(self.pair_search, 1)
        self.export_pairs_button = QPushButton("Export CSV…")
        self.export_pairs_button.clicked.connect(self._export_pair_table)
        pair_search_row.addWidget(self.export_pairs_button)
        pair_layout.addLayout(pair_search_row)
        self.pair_table = QTableWidget(0, 4)
        self.pair_table.setHorizontalHeaderLabels(["Tag A", "Tag B", "Count together", "% of dataset"])
        self.pair_table.setSortingEnabled(True)
        self.pair_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.pair_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.pair_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        pair_layout.addWidget(self.pair_table, 1)
        tabs.addTab(pair_page, "Tag combinations")

    def _build_rare_page(self, tabs):
        rare_page = QWidget()
        rare_layout = QVBoxLayout(rare_page)
        rare_note = QLabel(
            "Pairs of tags that are each individually common in this dataset, "
            "but rarely appear together - worth a quick look in case one is a "
            "captioning mistake."
        )
        rare_note.setWordWrap(True)
        rare_layout.addWidget(rare_note)
        rare_search_row = QHBoxLayout()
        self.rare_search = QLineEdit()
        self.rare_search.setPlaceholderText("Filter combinations…")
        self.rare_search.textChanged.connect(self._filter_rare_table)
        rare_search_row.addWidget(self.rare_search, 1)
        self.export_rare_button = QPushButton("Export CSV…")
        self.export_rare_button.clicked.connect(self._export_rare_table)
        rare_search_row.addWidget(self.export_rare_button)
        rare_layout.addLayout(rare_search_row)
        self.rare_table = QTableWidget(0, 5)
        self.rare_table.setHorizontalHeaderLabels(["Tag A", "Tag B", "Together", "A alone", "B alone"])
        self.rare_table.setSortingEnabled(True)
        self.rare_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.rare_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.rare_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        rare_layout.addWidget(self.rare_table, 1)
        tabs.addTab(rare_page, "Rare combinations")

    def start(self):
        """Begin (or resume) the chunked analysis. Safe to call more than once."""
        if self._started:
            return
        self._started = True
        self.summary_label.setText("Analyzing captions…")
        self.progress_bar.setVisible(True)
        QTimer.singleShot(0, self._process_batch)

    def stop(self):
        """Stop any in-progress chunked analysis, e.g. when the host window closes."""
        self._cancelled = True

    def _process_batch(self):
        if self._cancelled:
            return
        batch_end = min(self._index + self.BATCH_SIZE, len(self.pairs))
        for index in range(self._index, batch_end):
            pair = self.pairs[index]
            try:
                caption, exists = self.owner._caption_for_pair(pair)
            except (OSError, UnicodeError):
                exists = False
            if not exists:
                continue
            self._images_with_captions += 1
            seen = {}
            for token in self.owner._caption_tokens_for_search(caption):
                key = token.casefold()
                if key not in seen:
                    seen[key] = token
            for key, display in seen.items():
                self._tag_counts[key] = self._tag_counts.get(key, 0) + 1
                self._tag_display.setdefault(key, display)
            keys = sorted(seen.keys())[: self.MAX_PAIR_TAGS_PER_IMAGE]
            for i in range(len(keys)):
                for j in range(i + 1, len(keys)):
                    pair_key = (keys[i], keys[j])
                    self._pair_counts[pair_key] = self._pair_counts.get(pair_key, 0) + 1
        self._index = batch_end
        self.progress_bar.setValue(self._index)
        if self._index < len(self.pairs):
            QTimer.singleShot(0, self._process_batch)
        else:
            self.progress_bar.setVisible(False)
            self._populate_tables()

    def _populate_tables(self):
        total = len(self.pairs)
        self.summary_label.setText(
            f"{total} images, {self._images_with_captions} with captions, "
            f"{len(self._tag_counts)} unique tags"
        )

        self.tag_table.setSortingEnabled(False)
        self.tag_table.setRowCount(len(self._tag_counts))
        for row, (key, count) in enumerate(sorted(self._tag_counts.items(), key=lambda item: -item[1])):
            display = self._tag_display[key]
            pct = 100.0 * count / total if total else 0.0
            self.tag_table.setItem(row, 0, QTableWidgetItem(display))
            self.tag_table.setItem(row, 1, NumericTableItem(str(count), count))
            self.tag_table.setItem(row, 2, NumericTableItem(f"{pct:.1f}%", pct))
        self.tag_table.setSortingEnabled(True)
        self.tag_table.sortByColumn(1, Qt.DescendingOrder)

        top_pairs = sorted(self._pair_counts.items(), key=lambda item: -item[1])[:500]
        self.pair_table.setSortingEnabled(False)
        self.pair_table.setRowCount(len(top_pairs))
        for row, ((key_a, key_b), count) in enumerate(top_pairs):
            pct = 100.0 * count / total if total else 0.0
            self.pair_table.setItem(row, 0, QTableWidgetItem(self._tag_display[key_a]))
            self.pair_table.setItem(row, 1, QTableWidgetItem(self._tag_display[key_b]))
            self.pair_table.setItem(row, 2, NumericTableItem(str(count), count))
            self.pair_table.setItem(row, 3, NumericTableItem(f"{pct:.1f}%", pct))
        self.pair_table.setSortingEnabled(True)
        self.pair_table.sortByColumn(2, Qt.DescendingOrder)

        # Rare combinations: pairs where BOTH tags are individually common
        # (so a reader would expect to see them together sometimes) but the
        # pair itself almost never occurs - a useful signal for possible
        # captioning mistakes, unlike raw rarity (which is mostly just the
        # long tail of any large tag vocabulary).
        rare_pairs = [
            (key_a, key_b, count)
            for (key_a, key_b), count in self._pair_counts.items()
            if count <= self.RARE_MAX_TOGETHER
            and self._tag_counts[key_a] >= self.RARE_MIN_ALONE
            and self._tag_counts[key_b] >= self.RARE_MIN_ALONE
        ]
        rare_pairs.sort(key=lambda item: item[2])
        self.rare_table.setSortingEnabled(False)
        self.rare_table.setRowCount(len(rare_pairs))
        for row, (key_a, key_b, count) in enumerate(rare_pairs):
            self.rare_table.setItem(row, 0, QTableWidgetItem(self._tag_display[key_a]))
            self.rare_table.setItem(row, 1, QTableWidgetItem(self._tag_display[key_b]))
            self.rare_table.setItem(row, 2, NumericTableItem(str(count), count))
            self.rare_table.setItem(row, 3, NumericTableItem(str(self._tag_counts[key_a]), self._tag_counts[key_a]))
            self.rare_table.setItem(row, 4, NumericTableItem(str(self._tag_counts[key_b]), self._tag_counts[key_b]))
        self.rare_table.setSortingEnabled(True)
        self.rare_table.sortByColumn(2, Qt.AscendingOrder)

    def _filter_tag_table(self, text):
        needle = text.strip().casefold()
        for row in range(self.tag_table.rowCount()):
            item = self.tag_table.item(row, 0)
            self.tag_table.setRowHidden(row, bool(needle) and needle not in item.text().casefold())

    def _filter_pair_table(self, text):
        needle = text.strip().casefold()
        for row in range(self.pair_table.rowCount()):
            a = self.pair_table.item(row, 0).text().casefold()
            b = self.pair_table.item(row, 1).text().casefold()
            self.pair_table.setRowHidden(row, bool(needle) and needle not in a and needle not in b)

    def _filter_rare_table(self, text):
        needle = text.strip().casefold()
        for row in range(self.rare_table.rowCount()):
            a = self.rare_table.item(row, 0).text().casefold()
            b = self.rare_table.item(row, 1).text().casefold()
            self.rare_table.setRowHidden(row, bool(needle) and needle not in a and needle not in b)

    def _export_tag_table(self):
        self._export_table(self.tag_table, ["Tag", "Count", "% of dataset"], "tag_statistics.csv")

    def _export_pair_table(self):
        self._export_table(self.pair_table, ["Tag A", "Tag B", "Count together", "% of dataset"], "tag_combinations.csv")

    def _export_rare_table(self):
        self._export_table(self.rare_table, ["Tag A", "Tag B", "Together", "A alone", "B alone"], "rare_tag_combinations.csv")

    def _export_table(self, table, headers, default_name):
        path, _ = QFileDialog.getSaveFileName(self, "Export CSV", default_name, "CSV Files (*.csv)")
        if not path:
            return
        try:
            with open(path, "w", newline="", encoding="utf-8") as handle:
                writer = csv.writer(handle)
                writer.writerow(headers)
                for row in range(table.rowCount()):
                    if table.isRowHidden(row):
                        continue
                    writer.writerow([table.item(row, col).text() for col in range(table.columnCount())])
        except OSError as exc:
            QMessageBox.warning(self, "Export CSV", f"Could not write file:\n{exc}")


class NumericTableItem(QTableWidgetItem):
    """Table cell that displays formatted text but sorts by a raw numeric value."""

    def __init__(self, text, value):
        super().__init__(text)
        self._value = value

    def __lt__(self, other):
        if isinstance(other, NumericTableItem):
            return self._value < other._value
        return super().__lt__(other)
