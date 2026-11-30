from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QStandardPaths

APP_DIR = Path(__file__).resolve().parent.parent
APP_VERSION = "@DATASET_STUDIO_VERSION@"
APP_ICON_PATH = "@DATASET_STUDIO_ICON@"
if APP_VERSION.startswith("@"):
    APP_VERSION = "Development"

_data_dir_override = os.environ.get("DATASET_STUDIO_DATA_DIR", "").strip()
if _data_dir_override:
    APP_DATA_DIR = Path(_data_dir_override).expanduser()
else:
    _xdg_data_dir = QStandardPaths.writableLocation(QStandardPaths.GenericDataLocation)
    APP_DATA_DIR = Path(_xdg_data_dir) / "dataset-studio" if _xdg_data_dir else (Path.home() / ".local" / "share" / "dataset-studio")
MODEL_ROOT = APP_DATA_DIR / "models"
MODEL_ROOT.mkdir(parents=True, exist_ok=True)
SD15_TOKENIZER_ROOT = MODEL_ROOT / "sd15-clip-tokenizer"
# Always listed. ".tif" (the usual short spelling) and the JPEG variants were missing before 2.17.2, so such files never showed up.
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".jpe", ".jfif", ".gif", ".bmp", ".webp", ".tif", ".tiff"}
# Listed when this Qt can read them (they come from Qt image plugins, e.g. KDE's kimageformats). A picture the app cannot decode
# would only show as a broken tile, so these are added only when ``QImageReader`` reports support.
JPEG_EXTENSIONS = {".jpg", ".jpeg", ".jpe", ".jfif"}      # saved as JPEG: no alpha channel allowed
OPTIONAL_IMAGE_FORMATS = {"tga": ".tga", "ppm": ".ppm", "pgm": ".pgm", "pbm": ".pbm", "ico": ".ico", "pcx": ".pcx", "qoi": ".qoi",
                          "avif": ".avif", "heic": ".heic", "heif": ".heif", "jxl": ".jxl", "jp2": ".jp2", "dds": ".dds"}


def refresh_image_extensions() -> set:
    """Add the optional formats this Qt can read. Changes ``IMAGE_EXTENSIONS`` in place (modules hold a reference to it)."""
    try:
        from PySide6.QtGui import QImageReader
        supported = {bytes(name).decode("ascii", "ignore").lower() for name in QImageReader.supportedImageFormats()}
    except Exception:                                 # no image plugins at all: keep the always-listed set
        return IMAGE_EXTENSIONS
    for name, suffix in OPTIONAL_IMAGE_FORMATS.items():
        if name in supported:
            IMAGE_EXTENSIONS.add(suffix)
    return IMAGE_EXTENSIONS


def image_dialog_filter() -> str:
    """The file-dialog filter for ``IMAGE_EXTENSIONS`` (Import Image(s)...)."""
    return "Images (" + " ".join(f"*{ext}" for ext in sorted(IMAGE_EXTENSIONS)) + ")"


refresh_image_extensions()

# CLIP model used for visual-similarity embeddings (see AIWorker.generate_embedding
# and windows/mixins/embeddings.py). Kept as one shared constant so the cache
# schema's stored model id always matches what actually produced the vectors.
CLIP_MODEL_ID = "openai/clip-vit-base-patch32"
THUMB_SIZE = 96
THUMBNAIL_BATCH_SIZE = 8

@dataclass(frozen=True)
class Pair:
    image_path: Path
    text_path: Path


def natural_sort_key(value):
    """Sort names numerically when a name contains digit runs."""
    text = str(value).casefold()
    # re.split with one group alternates text, digits, text, ... so the odd places are the digit runs.
    # (str.isdigit() is also True for "²" or "①", which int() cannot parse, so it must not decide.)
    return tuple(int(part) if index % 2 else part for index, part in enumerate(re.split(r"(\d+)", text)))

def scan_directory(directory: Path, cancel_event=None):
    """Scan one directory in a single ``os.scandir`` pass.

    Returns ``(pairs, snapshot)``. ``pairs`` is naturally sorted; ``snapshot`` is
    a tuple of ``(name, mtime_ns, size, caption_exists, caption_mtime_ns)`` sorted
    case-insensitively, used to detect external changes. Building both from one
    pass (instead of ``iterdir`` + several ``stat`` calls per file, twice) keeps
    large directories fast on both the scan worker and the auto-reload check.
    Returns ``([], ())`` if ``cancel_event`` is set.
    """
    directory = Path(directory)
    images = []
    captions = {}
    with os.scandir(directory) as entries:
        for count, entry in enumerate(entries):
            if cancel_event is not None and count % 256 == 0 and cancel_event.is_set():
                return [], ()
            name = entry.name
            suffix = os.path.splitext(name)[1]
            if suffix.lower() in IMAGE_EXTENSIONS:
                try:
                    if entry.is_symlink() or not entry.is_file():
                        continue
                    images.append((name, entry.stat()))
                except OSError:
                    continue
            elif suffix == ".txt":
                captions[name] = entry
    if cancel_event is not None and cancel_event.is_set():
        return [], ()

    pairs = []
    snapshot = []
    for name, stat in sorted(images, key=lambda item: natural_sort_key(item[0])):
        text_name = os.path.splitext(name)[0] + ".txt"
        pairs.append(Pair(directory / name, directory / text_name))
        text_entry = captions.get(text_name)
        text_mtime = 0
        text_exists = False
        if text_entry is not None:
            try:
                text_mtime = text_entry.stat().st_mtime_ns
                text_exists = True
            except OSError:
                pass
        snapshot.append((name, stat.st_mtime_ns, stat.st_size, text_exists, text_mtime))
    snapshot.sort(key=lambda item: item[0].casefold())
    return pairs, tuple(snapshot)


def find_pairs(directory: Path, cancel_event=None) -> list[Pair]:
    """Return all top-level image files, optionally stopping when cancelled."""
    return scan_directory(directory, cancel_event)[0]


def directory_snapshot(directory: Path) -> tuple:
    """Cheap change-detection fingerprint of a dataset directory."""
    return scan_directory(directory)[1]
