"""Read application source for string-regression tests.

Code that used to live in one module may now be spread over a package (e.g.
``app/dialogs.py`` -> ``app/dialogs/*.py``). ``read_source`` accepts the old
file path or the package directory and returns the concatenated source, so the
tests keep asserting on behaviour-defining lines rather than on file layout.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def source_paths(rel):
    rel = str(rel)
    path = ROOT / rel
    if path.is_file():
        return [path]
    package = ROOT / rel[:-3] if rel.endswith(".py") else ROOT / rel
    if package.is_dir():
        return sorted(p for p in package.rglob("*.py") if "__pycache__" not in p.parts)
    raise FileNotFoundError(rel)


def read_source(rel):
    return "\n\n".join(p.read_text(encoding="utf-8") for p in source_paths(rel))
