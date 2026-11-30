from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QItemSelectionModel, QModelIndex, QSize, QTimer
from PySide6.QtGui import QImage, QImageReader, QPixmap
from PySide6.QtWidgets import QMessageBox

from .... import motion
from ....dialogs import ImagePreviewDialog
from ....diagnostics import log
from ....memory import trim_free_memory_soon


class PairSelectionMixin:
    def select_thumbnail(self, index: QModelIndex):
        if not index.isValid():
            return
        self.select_pair(self.thumbnail_model.pair_index_for_row(index.row()))

    def select_pair(self, index: int):
        if not 0 <= index < len(self.pairs): return
        self.current_pair = self.pairs[index]
        log.info("select: %s (%d/%d)", self.current_pair.image_path.name, index + 1, len(self.pairs))
        row = self.thumbnail_model.row_for_pair_index(index)
        if row >= 0:
            selection_model = self.thumbnails.selectionModel()
            model_index = self.thumbnail_model.index(row, 0)
            self.thumbnails.setCurrentIndex(model_index)
            if selection_model is not None:
                selection_model.select(model_index, QItemSelectionModel.ClearAndSelect)
        self.thumbnail_model.request_thumbnail(index)
        image, width, height = self._read_display_image(self.current_pair.image_path)
        if image.isNull():
            self.image_label.setPixmap(QPixmap()); self.image_label.setText(f"Could not load image:\n{self.current_pair.image_path.name}"); self.image_metadata_label.clear()
        else:
            self.image_label.setText("")
            self.image_label.setPixmap(QPixmap.fromImage(image))
            motion.fade_in(self.image_label, self.settings, duration=120, start=0.4, key="image.fade")   # soft change, never a flash
            rating, confidence = self._content_rating_for_pair(self.current_pair) if hasattr(self, "_content_rating_for_pair") else ("unknown", 0.0)
            rating_text = f"   |   Content rating: {self._content_rating_symbol(rating)} {rating} ({confidence:.1%})" if rating != "unknown" else "   |   Content rating: not rated"
            self.image_metadata_label.setText(f"Resolution: {width} × {height} px   |   Aspect ratio: {self._format_aspect_ratio(width, height)}{rating_text}")
        try:
            content, exists = self._caption_for_pair(self.current_pair)
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            content, exists = "", False; self.status_label.setText(f"Could not read caption source: {exc}")
        else:
            source = self.csv_path if self._effective_caption_mode() == "csv" else self.current_pair.text_path.name
            # Context, not news: shown as a tooltip so browsing images does not fill the notification list.
            self.saved_state_label.setToolTip(str(source) if exists else f"No caption exists for {self.current_pair.image_path.name}")
        self.saved_text.setPlainText(content); self.text_edit.setPlainText(content); self.ai_metadata_label.clear()
        self.saved_state_label.setText("Saved" if exists else "Not tagged")
        self._update_fix_ui()
        self._set_dataset_action_states(bool(self.pairs), current=True, caption_exists=exists, has_content=bool(content))
        self.image_counter_label.setText(f"{index + 1} / {len(self.pairs)}")
        resolution_text = f"Resolution: {width} × {height} px\nAspect ratio: {self._format_aspect_ratio(width, height)}" if not image.isNull() else "Could not load image"
        self.metadata_text.setPlainText(f"Filename: {self.current_pair.image_path.name}\nPath: {self.current_pair.image_path}\n{resolution_text}\nCaption source: {source if exists else 'None'}")
        self._prefetch_neighbor_images(row)
        self._update_image_tint()

    @staticmethod
    def _format_aspect_ratio(width: int, height: int) -> str:
        from math import gcd

        if width <= 0 or height <= 0:
            return "—"
        divisor = gcd(width, height)
        return f"{width // divisor}:{height // divisor}"

    _PREFETCH_AHEAD = 3
    _PREFETCH_BEHIND = 1

    def _display_target_size(self) -> QSize:
        target = self.image_label.size() - QSize(16, 16)
        if target.width() <= 0 or target.height() <= 0:
            target = QSize(800, 600)
        return target

    def _read_display_image(self, path: Path):
        """Viewer-sized image for ``path`` as ``(image, source_width, source_height)``.

        Served from ``display_cache`` when the image was shown or prefetched
        recently and the file is unchanged; decoded on this thread otherwise.
        """
        result = self.display_cache.read(path, self._display_target_size())
        return result.image, result.width, result.height

    def _prefetch_neighbor_images(self, row: int, remember_direction: bool = True):
        """Warm the cache with the images the user is most likely to open next.

        Looks a few images ahead in the direction of travel and one behind, in
        the order currently shown in the thumbnail strip (so filters apply).
        """
        if row < 0:
            return
        visible = self.thumbnail_model.visible_indices
        last = getattr(self, "_last_display_row", None)
        if remember_direction:
            self._last_display_row = row
        step = -1 if last is not None and row < last else 1
        order = [row + step * n for n in range(1, self._PREFETCH_AHEAD + 1)]
        order += [row - step * n for n in range(1, self._PREFETCH_BEHIND + 1)]
        paths = [
            self.pairs[visible[r]].image_path
            for r in order
            if 0 <= r < len(visible) and 0 <= visible[r] < len(self.pairs)
        ]
        self.display_cache.prefetch(paths, self._display_target_size())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.processing_overlay.setGeometry(self.centralWidget().rect())
        if self.current_pair is not None:
            self._schedule_display_image_refresh()

    def _schedule_display_image_refresh(self):
        """Re-decode the displayed image once a resize settles.

        Every resizeEvent used to decode the image from disk on the GUI thread,
        so dragging the window edge decoded it dozens of times.
        """
        timer = getattr(self, "_display_refresh_timer", None)
        if timer is None:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(80)
            timer.timeout.connect(self._refresh_display_image)
            self._display_refresh_timer = timer
        timer.start()

    def _refresh_display_image(self):
        if self.current_pair is None:
            return
        image, _, _ = self._read_display_image(self.current_pair.image_path)
        if not image.isNull():
            self.image_label.setText("")
            self.image_label.setPixmap(QPixmap.fromImage(image))
        self._prefetch_neighbor_images(getattr(self, "_last_display_row", -1), remember_direction=False)

    def show_large_image(self):
        if self.current_pair is None:
            return
        dialog = ImagePreviewDialog(self.current_pair.image_path, self)
        dialog.exec()
        trim_free_memory_soon("large image closed")

    def batch_scale_down(self):
        """Backward-compatible alias for the unified batch scaler."""
        self.batch_scale_images()

    @staticmethod
    def _image_dimensions(path: Path):
        reader = QImageReader(str(path))
        size = reader.size()
        if size.isValid():
            return size.width(), size.height()
        image = QImage(str(path))
        if image.isNull():
            raise OSError(f"Could not read image: {path.name}")
        return image.width(), image.height()

    def save_current_text(self):
        if self.current_pair is None: return
        content = self._normalize_caption_tags(self.text_edit.toPlainText().strip())
        try:
            self._save_caption(self.current_pair, content)
            saved_content, _ = self._caption_for_pair(self.current_pair)
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            QMessageBox.critical(self, "Save failed", str(exc)); self.status_label.setText(f"Save failed: {exc}"); return
        self.saved_text.setPlainText(saved_content); self.text_edit.setPlainText(saved_content); self.reset_button.setEnabled(True)
        log.info("caption: saved %s (%d chars)", self.current_pair.image_path.name, len(saved_content))
        self._patch_directory_snapshot(self.current_pair)
        self.status_label.setText("Saved caption.")
        self._start_dataset_stats_refresh()
        self._rebuild_tag_suggestions()
        self._update_fix_ui()

    def reset_edit_text(self):
        self.text_edit.setPlainText(self.saved_text.toPlainText())
