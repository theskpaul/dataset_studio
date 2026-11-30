from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from ..download_progress import DownloadProgress, progress_bar_class as _progress_bar_class
from ..persistence import atomic_write_text


def _safe_wd14_model_name(model_id: str) -> str:
    model_id = str(model_id).strip()
    if not model_id or model_id.startswith(("/", "\\")) or "\\" in model_id:
        raise ValueError("Invalid WD14 model ID.")
    parts = model_id.split("/")
    if any(not part or part in {".", ".."} for part in parts):
        raise ValueError("Invalid WD14 model ID path components.")
    if any(not re.fullmatch(r"[A-Za-z0-9_.-]+", part) for part in parts):
        raise ValueError("Invalid WD14 model ID characters.")
    return "--".join(parts)


def _wd14_file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _wd14_marker_valid(marker: Path, model_id: str, onnx_path: Path, csv_path: Path) -> bool:
    if not marker.is_file() or not onnx_path.is_file() or not csv_path.is_file():
        return False
    try:
        data = json.loads(marker.read_text(encoding="utf-8"))
        return (
            isinstance(data, dict)
            and data.get("schema") == "dataset-studio.wd14-complete"
            and data.get("version") == 1
            and data.get("model_id") == model_id
            and data.get("model_sha256") == _wd14_file_sha256(onnx_path)
            and data.get("tags_sha256") == _wd14_file_sha256(csv_path)
        )
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return False


def _write_wd14_marker(marker: Path, model_id: str, onnx_path: Path, csv_path: Path) -> None:
    payload = {
        "schema": "dataset-studio.wd14-complete",
        "version": 1,
        "model_id": model_id,
        "model_sha256": _wd14_file_sha256(onnx_path),
        "tags_sha256": _wd14_file_sha256(csv_path),
    }
    atomic_write_text(marker, json.dumps(payload, indent=2, sort_keys=True))


def ensure_wd14_model(model_id: str, report=None) -> bool:
    """Make sure the WD14 model files are on disk, downloading them if not. Returns True when a download was needed.

    ``report(text, fraction)`` is called while downloading (``fraction`` -1.0 = size not known yet). Runs in a worker process.
    """
    from ..core import MODEL_ROOT
    safe_name = _safe_wd14_model_name(model_id)
    model_dir = MODEL_ROOT / safe_name
    onnx_path, csv_path, marker = model_dir / "model.onnx", model_dir / "selected_tags.csv", model_dir / ".complete"
    if _wd14_marker_valid(marker, model_id, onnx_path, csv_path):
        return False
    from huggingface_hub import snapshot_download          # imported first: a missing library must not leave an empty folder
    from .ai_worker import _guarded_download
    # The folder is created only when a download is really about to start (not on every check of an installed model).
    model_dir.mkdir(parents=True, exist_ok=True)
    kwargs = {"local_dir": str(model_dir)}
    if report is not None:
        report("Downloading model…", -1.0)
        kwargs["tqdm_class"] = _progress_bar_class(DownloadProgress(report, "model"))
    _guarded_download(model_dir, snapshot_download, model_id, **kwargs)     # removes the empty folder when nothing arrived
    if not onnx_path.is_file() or not csv_path.is_file():
        raise RuntimeError(f"The WD14 model '{model_id}' does not contain model.onnx and selected_tags.csv.")
    _write_wd14_marker(marker, model_id, onnx_path, csv_path)
    return True
