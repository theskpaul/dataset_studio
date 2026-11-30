"""2.14.12: the tokenizers-only CLIP tokenizer must count exactly like transformers.CLIPTokenizer.

A real CLIP vocabulary is a download, so the test builds a small made-up one (same file format) and
compares the two tokenizers on many captions. For the real vocabulary run ``tools/compare_tokenizers.py``.
"""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
pytest.importorskip("PySide6")
pytest.importorskip("tokenizers")
transformers = pytest.importorskip("transformers")

from app.workers import tokenizer_loader  # noqa: E402

WORDS = ("a photo of woman standing in the garden beautiful sunlight portrait close-up detailed face "
         "red dress long hair smiling 1girl solo masterpiece best quality 8k café naïve it's don't "
         "you're we've i'm they'll he'd").split()
CAPTIONS = [
    "", " ", "a photo of a woman standing in the garden",
    "Portrait, close-up, detailed face, RED DRESS!!!", "1girl, solo, masterpiece, best quality, 8k",
    "it's don't you're we've i'm they'll he'd", "café   naïve\tword\nnext line", "日本語 のキャプション",
    "emoji 🙂 and symbols #$%&*()", "x" * 400, ", ".join(WORDS * 3), "A.B.C... d/e\\f", "numbers 12345 6789",
]


def _bytes_to_unicode():
    keep = list(range(ord("!"), ord("~") + 1)) + list(range(ord("¡"), ord("¬") + 1)) + list(range(ord("®"), ord("ÿ") + 1))
    chars, extra = keep[:], 0
    for byte in range(256):
        if byte not in keep:
            keep.append(byte)
            chars.append(256 + extra)
            extra += 1
    return dict(zip(keep, map(chr, chars)))


def _make_vocab(folder: Path):
    table = _bytes_to_unicode()
    base = list(table.values())
    vocab_tokens = base + [c + "</w>" for c in base]
    merges = []
    for word in WORDS:
        symbols = [table[b] for b in word.lower().encode("utf-8")]
        symbols[-1] += "</w>"
        while len(symbols) > 1:
            pair = (symbols[0], symbols[1])
            if pair not in merges:
                merges.append(pair)
            symbols = ["".join(pair)] + symbols[2:]
    for left, right in merges:
        if left + right not in vocab_tokens:
            vocab_tokens.append(left + right)
    vocab_tokens += ["<|startoftext|>", "<|endoftext|>"]
    (folder / "vocab.json").write_text(json.dumps({tok: i for i, tok in enumerate(vocab_tokens)}), encoding="utf-8")
    (folder / "merges.txt").write_text("#version: 0.2\n" + "\n".join(f"{a} {b}" for a, b in merges) + "\n", encoding="utf-8")


@pytest.fixture(scope="module")
def pair(tmp_path_factory):
    folder = tmp_path_factory.mktemp("clipvocab")
    _make_vocab(folder)
    light = tokenizer_loader.ClipBpeTokenizer(folder / "vocab.json", folder / "merges.txt")
    old = transformers.CLIPTokenizer(str(folder / "vocab.json"), str(folder / "merges.txt"))
    return light, old


@pytest.mark.parametrize("text", CAPTIONS)
def test_counts_match_the_transformers_tokenizer(pair, text):
    light, old = pair
    expected = max(0, len(old(text, add_special_tokens=True, truncation=False)["input_ids"]) - 2)
    assert light.count_content_tokens(text) == expected


def test_call_shape_matches_the_old_one(pair):
    light, _ = pair
    ids = light("a photo", add_special_tokens=True)["input_ids"]
    assert ids[0] == 49406 and ids[-1] == 49407 and len(ids) == light.count_content_tokens("a photo") + 2


def test_loading_the_light_tokenizer_does_not_import_transformers(tmp_path):
    """Run in a clean process: building the tokenizer must not bring in transformers or torch."""
    import subprocess
    _make_vocab(tmp_path)
    code = (
        "import sys, importlib.util\n"
        f"sys.path.insert(0, {str(ROOT)!r})\n"
        "spec = importlib.util.spec_from_file_location('tl', "
        f"{str(ROOT / 'app' / 'workers' / 'tokenizer_loader.py')!r}, submodule_search_locations=None)\n"
        "import app.workers.tokenizer_loader as tl\n"
        f"t = tl.ClipBpeTokenizer({str(tmp_path / 'vocab.json')!r}, {str(tmp_path / 'merges.txt')!r})\n"
        "t.count_content_tokens('a photo of woman')\n"
        "print(sorted(m for m in ('transformers', 'torch') if m in sys.modules))\n"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                            env={**__import__("os").environ, "QT_QPA_PLATFORM": "offscreen"})
    assert result.stdout.strip().endswith("[]"), result.stdout + result.stderr
