from __future__ import annotations

from PySide6.QtCore import QItemSelectionModel, Qt, QThread, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QDialogButtonBox, QHBoxLayout, QHeaderView, QLabel,
    QPushButton, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout,
)
from ..ui.themed_progress import ThemedProgressBar

from .tag_stats import NumericTableItem
from ..memory import trim_free_memory_soon
from ..ui.gallery import BrowseDialog
from ..workers import ImageEmbeddingWorker
from ..workers.stoppable import quit_on, stop_thread


class SimilaritySearchDialog(QDialog):
    """Rank every other image in the dataset by CLIP-embedding similarity to one reference image.

    Embeddings are cached per directory, keyed by content hash (see
    EmbeddingsMixin), so re-running this for a different reference image on
    a dataset that's already been searched once is effectively instant.
    Missing embeddings are computed in one isolated subprocess (see
    ImageEmbeddingWorker / image_embedding_process.py) - the same
    one-subprocess-for-the-whole-batch pattern used for batch AI captioning
    and content rating, so the model loads once (not once per image) and a
    native PyTorch/Transformers crash can't take down the main app.
    """

    TOP_N_DEFAULT = 30

    def __init__(self, parent, reference_pair):
        super().__init__(parent)
        self.owner = parent
        self.reference_pair = reference_pair
        self.pairs = list(parent.pairs)
        self._directory = self.pairs[0].image_path.parent if self.pairs else None
        self._embeddings = {}
        self._disk_embeddings = None
        self._missing_digest_by_path = {}
        self._ranked = []
        self._thread = None
        self._worker = None
        self._stopped = False

        self.setWindowTitle(f"Find Similar Images — {reference_pair.image_path.name}")
        self.resize(560, 620)

        root = QVBoxLayout(self)
        self.status_label = QLabel("Loading cached embeddings…")
        self.status_label.setWordWrap(True)
        root.addWidget(self.status_label)

        self.progress_bar = ThemedProgressBar()
        root.addWidget(self.progress_bar)

        self.result_table = QTableWidget(0, 2)
        self.result_table.setHorizontalHeaderLabels(["Image", "Similarity"])
        self.result_table.setSortingEnabled(True)
        self.result_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.result_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        root.addWidget(self.result_table, 1)

        select_row = QHBoxLayout()
        select_row.addWidget(QLabel("Select top:"))
        self.top_n_spin = QSpinBox()
        self.top_n_spin.setRange(1, 500)
        self.top_n_spin.setValue(self.TOP_N_DEFAULT)
        select_row.addWidget(self.top_n_spin)
        self.select_button = QPushButton("Select in Browse")
        self.select_button.clicked.connect(self._select_top_in_browse)
        self.select_button.setEnabled(False)
        select_row.addWidget(self.select_button)
        select_row.addStretch(1)
        root.addLayout(select_row)

        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        root.addWidget(buttons)

        QTimer.singleShot(0, self._start)

    def reject(self):
        self._stop_worker()
        super().reject()

    def closeEvent(self, event):
        self._stop_worker()
        super().closeEvent(event)

    def _stop_worker(self):
        # Cancel and block until the background thread actually exits before
        # letting the dialog (and its parented QThread) be torn down -
        # destroying a still-running QThread aborts the whole process, which
        # is exactly the crash this app's other background workers were
        # already fixed to avoid. ``_stopped`` also keeps the deferred ``_start`` (queued
        # with singleShot(0)) from starting a worker for a dialog that was closed first.
        self._stopped = True
        if self._worker is not None:
            self._worker.request_cancel()
        if self._thread is not None:
            stop_thread(self._thread, None, 15000)

    def _digest_for(self, pair):
        return self.owner._cached_sha256(pair.image_path)

    def _start(self):
        if self._stopped:
            return
        if self._directory is None:
            self.status_label.setText("No images to compare.")
            self.progress_bar.setVisible(False)
            return

        cached = self.owner._load_embeddings(self._directory)
        self._disk_embeddings = cached          # kept: saving new vectors later merges into this instead of parsing the file again
        missing = []
        for pair in self.pairs:
            try:
                digest = self._digest_for(pair)
            except OSError:
                continue
            if digest in cached:
                self._embeddings[digest] = cached[digest]
            else:
                missing.append((digest, pair.image_path))

        if not missing:
            self.progress_bar.setVisible(False)
            self._rank_and_show()
            return

        self.status_label.setText(f"Computing embeddings for {len(missing)} new image(s)…")
        self.progress_bar.setMaximum(len(missing))
        self.progress_bar.setValue(0)
        self._missing_digest_by_path = {str(path): digest for digest, path in missing}

        self._thread = QThread(self)
        self._worker = ImageEmbeddingWorker([path for _, path in missing])
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.progress.connect(self._on_progress)
        self._worker.phase.connect(self._on_phase)
        self._worker.finished.connect(self._on_finished)
        self._worker.failed.connect(self._on_failed)
        quit_on(self._thread, self._worker.finished, self._worker.failed)
        self._thread.finished.connect(self._on_thread_finished)
        self._thread.start()

    def _on_phase(self, text, fraction):
        """Model download / loading before the first embedding."""
        self.status_label.setText(str(text))
        if fraction is None or fraction < 0:
            self.progress_bar.setRange(0, 0)
        else:
            self.progress_bar.setRange(0, 1000)
            self.progress_bar.setValue(int(fraction * 1000))

    def _on_progress(self, completed, total, name):
        if self.progress_bar.maximum() != total:
            self.progress_bar.setRange(0, total)         # back from a model phase to counting images
        self.progress_bar.setValue(completed)
        self.status_label.setText(f"Computing embeddings… {completed}/{total} ({name})")

    def _on_finished(self, report):
        for path_text, vector in report["results"].items():
            digest = self._missing_digest_by_path.get(path_text)
            if digest:
                self._embeddings[digest] = vector
        if report["results"]:
            # The file was parsed once, when the dialog started. Parsing it a second time (tens of MB for a big dataset) froze
            # the window for no reason: nothing else writes this file while the dialog is open.
            merged = dict(getattr(self, "_disk_embeddings", None) or self.owner._load_embeddings(self._directory))
            merged.update(self._embeddings)
            self.owner._save_embeddings(self._directory, merged)
        self.progress_bar.setVisible(False)

        # If the reference image specifically failed, show that reason
        # rather than letting _rank_and_show()'s generic fallback message
        # (triggered by the same missing embedding) silently replace it -
        # that fallback used to run unconditionally and discard the actual
        # cause of the failure.
        reference_name = self.reference_pair.image_path.name
        reference_failure = next(
            (f for f in report["failures"] if f.startswith(f"{reference_name}: ")), None
        )
        if reference_failure is not None:
            reason = reference_failure.split(": ", 1)[1] if ": " in reference_failure else reference_failure
            self.status_label.setText(f"Could not compute an embedding for the reference image: {reason}")
            return

        if report["failures"]:
            self.status_label.setText(f"{len(report['failures'])} image(s) could not be embedded and were skipped.")
        self._rank_and_show()

    def _on_failed(self, message):
        self.progress_bar.setVisible(False)
        self.status_label.setText(f"Could not compute embeddings: {message}")

    def _on_thread_finished(self):
        worker, thread = self._worker, self._thread
        self._worker = None
        self._thread = None
        if worker is not None:
            worker.deleteLater()
        if thread is not None:
            thread.deleteLater()

    def _rank_and_show(self):
        try:
            reference_digest = self._digest_for(self.reference_pair)
        except OSError:
            self.status_label.setText("Could not read the reference image.")
            return
        reference_vector = self._embeddings.get(reference_digest)
        if reference_vector is None:
            self.status_label.setText("Could not compute an embedding for the reference image.")
            return

        ranked = []
        for index, pair in enumerate(self.pairs):
            if pair is self.reference_pair:
                continue
            try:
                digest = self._digest_for(pair)
            except OSError:
                continue
            vector = self._embeddings.get(digest)
            if vector is None or len(vector) != len(reference_vector):
                continue
            # Embeddings are unit-normalized (see AIWorker.generate_embedding),
            # so cosine similarity is just the dot product.
            similarity = sum(a * b for a, b in zip(reference_vector, vector))
            ranked.append((similarity, index))
        ranked.sort(key=lambda item: -item[0])
        self._ranked = ranked

        self.result_table.setSortingEnabled(False)
        self.result_table.setRowCount(len(ranked))
        for row, (similarity, index) in enumerate(ranked):
            pair = self.pairs[index]
            self.result_table.setItem(row, 0, QTableWidgetItem(pair.image_path.name))
            self.result_table.setItem(row, 1, NumericTableItem(f"{similarity * 100:.1f}%", similarity))
        self.result_table.setSortingEnabled(True)
        self.result_table.sortByColumn(1, Qt.DescendingOrder)

        self.status_label.setText(
            f"{len(ranked)} other image(s) ranked by similarity to {self.reference_pair.image_path.name}."
        )
        self.select_button.setEnabled(bool(ranked))

    def _select_top_in_browse(self):
        if not self._ranked:
            return
        top_n = self.top_n_spin.value()
        indices = [index for _, index in self._ranked[:top_n]]
        self.accept()
        current_index = 0
        if self.owner.current_pair in self.owner.pairs:
            current_index = self.owner.pairs.index(self.owner.current_pair)
        dialog = BrowseDialog(self.owner, self.owner.pairs, current_index)

        def preselect():
            rows = {r for r in (dialog.model.row_for_pair_index(i) for i in indices) if r >= 0}
            if rows:
                dialog.gallery._select_rows(rows, QItemSelectionModel.ClearAndSelect)
                dialog.gallery._sync_selection_model()
                dialog.gallery.pairSelectionChanged.emit(dialog.gallery.selected_pair_indices())

        QTimer.singleShot(300, preselect)
        dialog.exec()
        trim_free_memory_soon("browse (similarity) closed")
