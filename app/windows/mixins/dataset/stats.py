from __future__ import annotations

from PySide6.QtCore import QTimer


class DatasetStatsMixin:
    def _start_dataset_stats_refresh(self):
        """Refresh caption statistics in bounded batches so directory loading stays responsive."""
        self._stats_generation += 1
        generation = self._stats_generation
        self._stats_index = 0
        self._stats_tagged = 0
    
        total = len(self.pairs)
        self.images_count_label.setText(f"Images ({total})")
        self._set_filter_combo_labels(total=total, tagged=None, untagged=None, marked=self._marked_count())
        if total:
            self.footer_stats.setText(f"Dataset: {total} images  |  calculating captions…")
            QTimer.singleShot(0, lambda: self._dataset_stats_batch(generation))
        else:
            self.footer_stats.setText("Dataset: 0 images  |  0 tagged  |  0 untagged  |  0 marked")

    def _stats_caption_lookup(self):
        """Decide once per stats run how caption existence is checked.

        Previously every pair went through ``_caption_for_pair``: that re-read the
        caption file's content just to learn it exists, and in CSV mode re-parsed
        the whole CSV once per image (quadratic in dataset size).
        """
        try:
            if self._effective_caption_mode() == "txt":
                return "txt", None
            mapping, _ = self._load_csv_mapping()
            return "csv", mapping
        except (OSError, ValueError):
            return "error", None

    def _dataset_stats_batch(self, generation: int):
        if generation != self._stats_generation:
            return

        if self._stats_index == 0 or getattr(self, "_stats_lookup_generation", None) != generation:
            self._stats_lookup = self._stats_caption_lookup()
            self._stats_lookup_generation = generation
        mode, mapping = self._stats_lookup

        end = min(self._stats_index + 100, len(self.pairs))
        for pair in self.pairs[self._stats_index:end]:
            if mode == "txt":
                try:
                    exists = pair.text_path.is_file()
                except OSError:
                    exists = False
            elif mode == "csv":
                exists = pair.image_path.name in mapping
            else:
                exists = False
            self._stats_tagged += int(exists)

        self._stats_index = end
        total = len(self.pairs)
        if self._stats_index < total:
            QTimer.singleShot(0, lambda: self._dataset_stats_batch(generation))
            return
    
        tagged = self._stats_tagged
        untagged = max(0, total - tagged)
        marked = self._marked_count()
        self._set_filter_combo_labels(total=total, tagged=tagged, untagged=untagged, marked=marked)
        self.footer_stats.setText(f"Dataset: {total} images  |  {tagged} tagged  |  {untagged} untagged  |  {marked} marked")
