#!/usr/bin/env python3
"""Compare the new light CLIP tokenizer with the old transformers one on YOUR captions.

    python3 tools/compare_tokenizers.py /path/to/dataset [--limit 5000]

Reads every ``*.txt`` caption under the folder (read only), counts tokens both ways with the real
CLIP files in the app's model folder, and lists every caption where the two numbers differ.
Needs transformers (the old tokenizer) installed. Writes nothing.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core import SD15_TOKENIZER_ROOT  # noqa: E402
from app.workers import tokenizer_loader  # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("folder")
    parser.add_argument("--limit", type=int, default=5000)
    args = parser.parse_args()
    tokenizer_loader._ensure_tokenizer_files()
    light = tokenizer_loader.ClipBpeTokenizer(SD15_TOKENIZER_ROOT / "vocab.json", SD15_TOKENIZER_ROOT / "merges.txt")
    old = tokenizer_loader.load_clip_tokenizer(use_transformers=True)
    if old is None:
        sys.exit("Could not load the old transformers tokenizer.")
    checked = bad = 0
    for path in sorted(Path(args.folder).rglob("*.txt"))[: args.limit]:
        text = path.read_text(encoding="utf-8", errors="replace")
        a = light.count_content_tokens(text)
        b = max(0, len(old(text, add_special_tokens=True, truncation=False)["input_ids"]) - 2)
        checked += 1
        if a != b:
            bad += 1
            print(f"DIFFERENT new={a} old={b}  {path}")
    print(f"checked {checked} captions, {bad} different")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
