from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import numpy as np
from PIL import Image, ImageFilter


@dataclass(frozen=True)
class ImageHealth:
    path: Path
    width: int
    height: int
    megapixels: float
    aspect_ratio: float
    caption_exists: bool
    readable: bool
    blur_score: float | None
    issues: tuple[str, ...]


def analyze_image(path: Path, caption_exists: bool, min_dimension: int = 512,
                  blur_threshold: float = 40.0) -> ImageHealth:
    issues: list[str] = []
    width = height = 0
    blur_score = None
    readable = False
    try:
        with Image.open(path) as image:
            image.verify()
        with Image.open(path) as image:
            width, height = image.size
            # Keep the quality metric cheap: a small grayscale representation is enough
            # to flag obviously soft images without retaining full-resolution pixels.
            sample = image.convert("L")
            sample.thumbnail((512, 512))
            if sample.width > 1 and sample.height > 1:
                edges = sample.filter(ImageFilter.FIND_EDGES)
                values = np.asarray(edges, dtype=np.float32)
                mean = float(values.mean())
                blur_score = float(((values - mean) ** 2).mean())
            readable = True
    except Exception:
        issues.append("Unreadable/corrupt image")

    if readable:
        if min(width, height) < min_dimension:
            issues.append(f"Low resolution (< {min_dimension}px)")
        if not caption_exists:
            issues.append("Missing caption")
        if blur_score is not None and blur_score < blur_threshold:
            issues.append("Potentially blurry")

    return ImageHealth(
        path=Path(path), width=width, height=height,
        megapixels=(width * height) / 1_000_000 if width and height else 0.0,
        aspect_ratio=(width / height) if width and height else 0.0,
        caption_exists=caption_exists, readable=readable,
        blur_score=blur_score, issues=tuple(issues),
    )


def summarize(results: Iterable[ImageHealth]) -> dict[str, int]:
    results = list(results)
    return {
        "images": len(results),
        "readable": sum(r.readable for r in results),
        "corrupt": sum(not r.readable for r in results),
        "missing_captions": sum("Missing caption" in r.issues for r in results),
        "low_resolution": sum(any(i.startswith("Low resolution") for i in r.issues) for r in results),
        "blurry": sum("Potentially blurry" in r.issues for r in results),
    }
