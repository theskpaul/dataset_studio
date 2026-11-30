"""One project = one folder tree (2.14.20).

The "Open Directory" list holds PROJECT ROOTS only. Walking into a sub-folder of a project never adds an entry; opening a folder that
lies inside a project already in the list brings that project to the top instead of adding a second entry. No Qt, no disk access
besides the path normalising, so it is cheap and easy to test.
"""
from __future__ import annotations

from pathlib import Path

LIMIT = 15


def _norm(path) -> str:
    return str(Path(str(path)).expanduser())


def is_inside(child, parent) -> bool:
    """True when ``child`` is ``parent`` or lies under it (pure path maths, no disk access)."""
    try:
        Path(_norm(child)).relative_to(_norm(parent))
        return True
    except ValueError:
        return False


def collapse(entries) -> list[str]:
    """Drop duplicates and every entry that lies inside another entry. The first (most recent) one of a group keeps its place,
    but the group is shown under the project root, not the sub-folder."""
    items = [_norm(e) for e in entries if e]
    roots: list[str] = []
    for item in items:
        top = next((r for r in roots if is_inside(item, r)), None)
        if top is not None:
            continue
        roots = [r for r in roots if not is_inside(r, item)]      # item is a parent of earlier entries: it replaces them
        roots.append(item)
    # keep the order of first appearance of the group
    order = []
    for item in items:
        for root in roots:
            if is_inside(item, root) and root not in order:
                order.append(root)
    return order


def remember(history, root, limit: int = LIMIT) -> list[str]:
    """History after opening a project. ``root`` inside a known project moves that project to the front."""
    root = _norm(root)
    owner = next((h for h in map(_norm, history) if is_inside(root, h)), None)
    target = owner or root
    rest = [h for h in map(_norm, history) if h != target and not is_inside(h, target)]
    return ([target] + rest)[:limit]


def session_target(root, directory):
    """``(root, directory)`` to restore, or ``None``. The saved directory must still lie inside the saved root;
    otherwise the directory itself is the project."""
    directory = _norm(directory) if directory else ""
    root = _norm(root) if root else ""
    if not directory:
        return None
    if not root or not is_inside(directory, root):
        return directory, directory
    return root, directory
