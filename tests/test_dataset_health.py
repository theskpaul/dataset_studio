from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image

from app.dataset_health import analyze_image, summarize


def test_health_flags_missing_caption_and_low_resolution():
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "small.png"
        Image.new("RGB", (128, 96), "white").save(path)
        result = analyze_image(path, caption_exists=False, min_dimension=512)
        assert result.readable
        assert "Missing caption" in result.issues
        assert any(issue.startswith("Low resolution") for issue in result.issues)


def test_health_flags_corrupt_image_without_crashing():
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "bad.png"
        path.write_bytes(b"not an image")
        result = analyze_image(path, caption_exists=False)
        assert not result.readable
        assert "Unreadable/corrupt image" in result.issues


def test_health_summary_counts_categories():
    with TemporaryDirectory() as tmp:
        good = Path(tmp) / "good.png"
        bad = Path(tmp) / "bad.png"
        Image.new("RGB", (1024, 1024), "white").save(good)
        bad.write_bytes(b"bad")
        results = [analyze_image(good, True), analyze_image(bad, False)]
        summary = summarize(results)
        assert summary["images"] == 2
        assert summary["readable"] == 1
        assert summary["corrupt"] == 1
