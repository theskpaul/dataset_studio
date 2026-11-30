from __future__ import annotations

from PySide6.QtCore import QItemSelectionModel, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QDialog, QDialogButtonBox, QHBoxLayout, QHeaderView, QLabel,
    QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)
from ..ui.themed_progress import ThemedProgressBar

from .. import pre_upload_check as check
from ..memory import trim_free_memory_soon
from ..ui.gallery import BrowseDialog

NOTE = ("This uses the app's own content rating (the WD14 tagger), not Kaggle's checker; Kaggle does not say how it "
        "checks. \"Safe\" means the tagger found nothing risky. It is not a promise. Look through anything close to "
        "the line yourself before you upload.")


class PreUploadCheckDialog(QDialog):
    """List the images that are explicit, suggestive or not rated yet, so they can be dealt with before an upload.

    Ratings are read from the stored content-rating registry in small batches, so a big dataset keeps the
    window responsive. Nothing here changes the dataset; "Select problems in Browse" only selects.
    """

    BATCH = 40

    def __init__(self, parent):
        super().__init__(parent)
        self.owner = parent
        self.pairs = list(parent.pairs)
        self._rows, self._next, self._stopped = [], 0, False
        self.setWindowTitle("Pre-Upload Check")
        self.resize(640, 640)
        root = QVBoxLayout(self)
        self.verdict_label = QLabel("Reading ratings…")
        self.verdict_label.setWordWrap(True)
        root.addWidget(self.verdict_label)
        self.progress_bar = ThemedProgressBar()
        self.progress_bar.setRange(0, max(1, len(self.pairs)))
        root.addWidget(self.progress_bar)
        self.suggestive_check = QCheckBox("Count \"suggestive\" images as a problem")
        owner_settings = getattr(parent, "settings", None)      # the same option is in Settings > Images & AI
        self.suggestive_check.setChecked(owner_settings.value("rating/count_suggestive", True, type=bool) if owner_settings is not None else True)
        self.suggestive_check.toggled.connect(self._remember_suggestive)
        self.suggestive_check.toggled.connect(self._refresh)
        root.addWidget(self.suggestive_check)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Image", "Rating", "Confidence"])
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        root.addWidget(self.table, 1)
        note = QLabel(NOTE)
        note.setWordWrap(True)
        note.setObjectName("mutedLabel")
        root.addWidget(note)
        root.addLayout(self._build_buttons())
        QTimer.singleShot(0, self._read_batch)

    def _remember_suggestive(self, checked):
        owner = self.parent()
        settings = getattr(owner, "settings", None)
        if settings is not None:
            settings.setValue("rating/count_suggestive", bool(checked))
            owner._settings_changed()

    def _build_buttons(self):
        row = QHBoxLayout()
        self.rate_button = QPushButton("Rate unrated images")
        self.rate_button.clicked.connect(self._rate_unrated)
        self.select_button = QPushButton("Select problems in Browse")
        self.select_button.clicked.connect(self._select_problems_in_browse)
        for button in (self.rate_button, self.select_button):
            button.setEnabled(False)
            row.addWidget(button)
        row.addStretch(1)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.reject)
        row.addWidget(buttons)
        return row

    def reject(self):
        self._stopped = True            # stops the batch reader if the dialog closes first
        super().reject()

    def _read_batch(self):
        if self._stopped:
            return
        for index in range(self._next, min(self._next + self.BATCH, len(self.pairs))):
            pair = self.pairs[index]
            rating, confidence = self.owner._content_rating_for_pair(pair)
            self._rows.append((index, pair.image_path.name, rating, confidence))
        self._next = min(self._next + self.BATCH, len(self.pairs))
        self.progress_bar.setValue(self._next)
        if self._next < len(self.pairs):
            QTimer.singleShot(0, self._read_batch)
            return
        self.progress_bar.hide()
        self._refresh()

    def _summary(self):
        return check.summarize(self._rows, self.suggestive_check.isChecked())

    def _refresh(self, *_):
        if self._next < len(self.pairs):
            return
        summary = self._summary()
        counts = summary["counts"]
        self.verdict_label.setText(self._verdict_text(summary, counts))
        self.table.setRowCount(0)
        for _, name, rating, confidence in summary["attention"]:
            row = self.table.rowCount()
            self.table.insertRow(row)
            self.table.setItem(row, 0, QTableWidgetItem(name))
            self.table.setItem(row, 1, QTableWidgetItem(rating if rating in ("suggestive", "explicit") else "not rated"))
            self.table.setItem(row, 2, QTableWidgetItem(f"{confidence:.1%}" if rating in ("suggestive", "explicit") else ""))
        self.rate_button.setEnabled(bool(summary["unrated"]) and getattr(self.owner, "content_rating_worker", None) is None)
        self.select_button.setEnabled(bool(summary["problems"]))

    @staticmethod
    def _verdict_text(summary, counts):
        total = sum(counts.values())
        tally = (f"{total} images: {counts['safe']} safe, {counts['suggestive']} suggestive, "
                 f"{counts['explicit']} explicit, {counts['unrated']} not rated yet.")
        if summary["ready"]:
            return f"Nothing flagged by this check. {tally}"
        todo = []
        if summary["problems"]:
            todo.append(f"{len(summary['problems'])} to review or remove")
        if summary["unrated"]:
            todo.append(f"{len(summary['unrated'])} still to rate")
        return f"Not ready: {', '.join(todo)}. {tally}"

    def _rate_unrated(self):
        pairs = [self.pairs[row[0]] for row in self._summary()["unrated"]]
        self.accept()
        self.owner._start_content_rating(pairs=pairs)

    def _select_problems_in_browse(self):
        indices = [row[0] for row in self._summary()["problems"]]
        if not indices:
            return
        self.accept()
        current_index = self.owner.pairs.index(self.owner.current_pair) if self.owner.current_pair in self.owner.pairs else 0
        dialog = BrowseDialog(self.owner, self.owner.pairs, current_index)

        def preselect():
            rows = {r for r in (dialog.model.row_for_pair_index(i) for i in indices) if r >= 0}
            if rows:
                dialog.gallery._select_rows(rows, QItemSelectionModel.ClearAndSelect)
                dialog.gallery._sync_selection_model()
                dialog.gallery.pairSelectionChanged.emit(dialog.gallery.selected_pair_indices())

        QTimer.singleShot(300, preselect)
        dialog.exec()
        trim_free_memory_soon("browse (pre-upload check) closed")
