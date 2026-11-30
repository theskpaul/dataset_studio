from __future__ import annotations

import json
import re
from pathlib import Path

from PySide6.QtWidgets import QMessageBox

from ...core import CLIP_MODEL_ID
from ...dialogs import SimilaritySearchDialog
from ...memory import trim_free_memory_soon
from ...persistence import atomic_write_text


class EmbeddingsMixin:
    """Persistence for CLIP embeddings used by visual similarity search.

    Mirrors MarksMixin's content-rating cache: keyed by content hash (so
    renamed/moved files still hit the cache) rather than by path, stored
    under .dataset_studio/ alongside the other per-directory caches. The
    stored model id is checked on load so embeddings from a different CLIP
    model are never silently mixed with current ones - different models'
    vector spaces are not comparable, and doing so would corrupt every
    similarity ranking without any visible error.
    """

    EMBEDDINGS_SCHEMA = "dataset-studio.embeddings"
    EMBEDDINGS_SCHEMA_VERSION = 1

    def _embeddings_config_file(self, directory: Path) -> Path:
        return directory / ".dataset_studio" / "embeddings.json"

    def _load_embeddings(self, directory: Path) -> dict:
        path = self._embeddings_config_file(directory)
        if not path.is_file():
            return {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return {}
        if not isinstance(data, dict):
            return {}
        if data.get("schema") != self.EMBEDDINGS_SCHEMA or data.get("version") != self.EMBEDDINGS_SCHEMA_VERSION:
            return {}
        if data.get("model") != CLIP_MODEL_ID:
            # Embeddings from a different model are not comparable - treat
            # the cache as empty rather than mixing vector spaces.
            return {}
        raw = data.get("images")
        if not isinstance(raw, dict):
            return {}
        cleaned = {}
        for digest, vector in raw.items():
            digest = str(digest).lower()
            if not re.fullmatch(r"[0-9a-f]{64}", digest):
                continue
            if not isinstance(vector, list) or not vector or not all(isinstance(v, (int, float)) for v in vector):
                continue
            cleaned[digest] = [float(v) for v in vector]
        return cleaned

    def _save_embeddings(self, directory: Path, embeddings: dict):
        path = self._embeddings_config_file(directory)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            return
        payload = {
            "schema": self.EMBEDDINGS_SCHEMA,
            "version": self.EMBEDDINGS_SCHEMA_VERSION,
            "model": CLIP_MODEL_ID,
            "images": embeddings,
        }
        try:
            atomic_write_text(path, json.dumps(payload))
        except OSError:
            pass

    def open_similarity_search(self, reference_pair=None):
        if not self.pairs:
            QMessageBox.information(self, "Find Similar Images", "Load a dataset first.")
            return
        reference_pair = reference_pair or self.current_pair
        if reference_pair is None:
            QMessageBox.information(self, "Find Similar Images", "Select an image first.")
            return
        dialog = SimilaritySearchDialog(self, reference_pair)
        dialog.exec()
        trim_free_memory_soon("similarity search closed")
