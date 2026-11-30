"""Getting an ONNX upscaler model: suggestions, a safe download, and a check that it really works.

Nothing here runs at start-up and nothing is downloaded without the user pressing a button.
Models go to ``<model folder>/upscalers/`` (see ``app/core.py``), never into the app itself.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import threading
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .core import MODEL_ROOT

UPSCALER_DIR = MODEL_ROOT / "upscalers"
MAX_MODEL_BYTES = 800 * 1024 * 1024
CHUNK = 1024 * 1024
_SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]")


@dataclass(frozen=True)
class SuggestedModel:
    key: str
    label: str
    filename: str
    url: str
    size_mb: float
    note: str


_REPO = "https://huggingface.co/jonathanst29/tinier-upscale-models/resolve/main/"
# ONNX exports of the official Real-ESRGAN weights (BSD-3-Clause), in exactly the form the app expects:
# float32 [1,3,h,w] RGB 0..1 in, [1,3,4h,4w] out, dynamic height/width. The model card lists both files.
SUGGESTED_MODELS = (
    SuggestedModel("general-x4v3", "Real-ESRGAN general x4 v3 — small and fast", "realesr-general-x4v3.onnx",
                   _REPO + "realesr-general-x4v3.onnx", 4.6, "Good first choice: tiny download, quick on a CPU."),
    SuggestedModel("x4plus", "Real-ESRGAN x4plus — larger, more detail", "realesrgan-x4plus.onnx",
                   _REPO + "realesrgan-x4plus.onnx", 64.0, "Sharper results, slower and uses more memory per tile."),
)
SOURCE_PAGE = "https://huggingface.co/jonathanst29/tinier-upscale-models"


class DownloadCancelled(Exception):
    pass


@dataclass(frozen=True)
class DownloadResult:
    path: Path
    sha256: str
    size: int
    scale: int | None          # None when onnxruntime is missing so the model could not be test-loaded


def safe_filename(name: str) -> str:
    """A plain ``*.onnx`` file name from a URL tail or user input."""
    base = _SAFE_NAME.sub("_", os.path.basename(urllib.parse.unquote(str(name or "")).split("?")[0])).strip("._")
    if not base:
        base = "upscaler"
    return base if base.lower().endswith(".onnx") else base + ".onnx"


def _free_name(directory: Path, name: str, digest: str) -> Path:
    """``name`` in ``directory``; if it exists with different content, ``name_2``, ``name_3``…"""
    candidate = directory / name
    counter = 2
    while candidate.exists():
        if sha256_of(candidate) == digest:
            return candidate
        candidate = directory / f"{Path(name).stem}_{counter}{Path(name).suffix}"
        counter += 1
    return candidate


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(CHUNK), b""):
            digest.update(block)
    return digest.hexdigest()


def validate_model(path: Path):
    """Load the model and return its upscale factor; ``None`` if onnxruntime is not installed.

    Raises ``RuntimeError`` with a plain reason when the file is not a usable upscaler.
    """
    try:
        from .upscale import OnnxUpscaler
    except ImportError:
        return None
    try:
        return OnnxUpscaler(str(path), threads=1).scale
    except ImportError:
        return None
    except RuntimeError:
        raise
    except Exception as exc:                      # onnxruntime raises its own exception types for bad files
        raise RuntimeError(f"This file is not a usable upscaler model: {str(exc).splitlines()[0][:200]}") from exc


def install_local_model(source: Path, directory: Path = UPSCALER_DIR) -> DownloadResult:
    """Copy a model file the user already has into the models folder (checked first)."""
    source = Path(source)
    scale = validate_model(source)
    directory.mkdir(parents=True, exist_ok=True)
    digest = sha256_of(source)
    target = _free_name(directory, safe_filename(source.name), digest)
    if not target.exists():
        temp = target.with_name(target.name + ".part")
        try:
            shutil.copyfile(source, temp)
            os.replace(temp, target)
        finally:
            temp.unlink(missing_ok=True)
    return DownloadResult(target, digest, target.stat().st_size, scale)


def download_model(url: str, directory: Path = UPSCALER_DIR, filename: str | None = None,
                   expected_sha256: str | None = None, progress: Callable[[int, int], None] | None = None,
                   cancel: threading.Event | None = None, max_bytes: int = MAX_MODEL_BYTES,
                   allow_http: bool = False, opener=urllib.request.urlopen, timeout: float = 30.0) -> DownloadResult:
    """Download an ONNX model over HTTPS into ``directory`` and check it before keeping it.

    Written to ``name.part`` first and renamed only once the size limit, the optional SHA-256 and a
    real load of the model all pass; on any failure or cancel the partial file is removed. An
    existing file with the same name and different content is never overwritten.
    """
    parsed = urllib.parse.urlparse(str(url).strip())
    if parsed.scheme != "https" and not (allow_http and parsed.scheme == "http"):
        raise ValueError("The link must start with https://")
    if not parsed.netloc:
        raise ValueError("That does not look like a web link.")
    expected = (expected_sha256 or "").strip().lower() or None
    if expected and not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise ValueError("The SHA-256 must be 64 hex characters (or left empty).")
    directory.mkdir(parents=True, exist_ok=True)
    name = safe_filename(filename or parsed.path)
    temp = directory / f".{name}.{os.getpid()}.part"
    digest = hashlib.sha256()
    done = 0
    try:
        with opener(urllib.request.Request(url, headers={"User-Agent": "DatasetStudio"}), timeout=timeout) as response, open(temp, "wb") as out:
            total = int(response.headers.get("Content-Length") or 0)
            if total > max_bytes:
                raise ValueError(f"The file is {total // (1024 * 1024)} MB, over the {max_bytes // (1024 * 1024)} MB limit.")
            while True:
                if cancel is not None and cancel.is_set():
                    raise DownloadCancelled()
                block = response.read(CHUNK)
                if not block:
                    break
                done += len(block)
                if done > max_bytes:
                    raise ValueError(f"The download is over the {max_bytes // (1024 * 1024)} MB limit; stopped.")
                digest.update(block)
                out.write(block)
                if progress is not None:
                    progress(done, total)
            out.flush()
            os.fsync(out.fileno())
        if done == 0:
            raise ValueError("The download was empty.")
        actual = digest.hexdigest()
        if expected and actual != expected:
            raise ValueError("The downloaded file does not match the SHA-256 you gave, so it was thrown away.")
        scale = validate_model(temp)
        target = _free_name(directory, name, actual)
        if not target.exists():
            os.replace(temp, target)
        return DownloadResult(target, actual, done, scale)
    finally:
        temp.unlink(missing_ok=True)
