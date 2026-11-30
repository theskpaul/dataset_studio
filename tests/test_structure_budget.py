"""Keep the functions that were split in 2.13.13 from quietly growing back.

Long constructor/builder functions were the hardest code in this app to reason
about (the KDE global-menu and toolbar bugs lived in them). These limits are
generous on purpose - they catch a 700-line ``__init__``, not a 5-line addition.
"""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

BUDGETS = {
    # (file, class, method): max lines
    ("app/main_window/__init__.py", "ImageTextEditor", "__init__"): 60,
    ("app/windows/mixins/appearance/menu_bar.py", "MenuBarMixin", "_setup_menu_bar"): 60,
}
HELPER_LIMIT = 90


def _methods(rel):
    tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
    for cls in (n for n in tree.body if isinstance(n, ast.ClassDef)):
        for method in (m for m in cls.body if isinstance(m, ast.FunctionDef)):
            yield cls.name, method.name, method.end_lineno - method.lineno + 1


def test_split_entry_points_stay_short():
    for (rel, cls_name, method_name), limit in BUDGETS.items():
        lengths = {(c, m): n for c, m, n in _methods(rel)}
        assert lengths[(cls_name, method_name)] <= limit, (rel, method_name, lengths[(cls_name, method_name)])


def test_menu_and_window_builders_stay_small():
    for rel in ("app/windows/mixins/appearance/menu_bar.py", "app/main_window/settings_page.py",
                "app/main_window/startup.py", "app/main_window/header_viewer.py",
                "app/main_window/editor_tabs.py", "app/main_window/thumbnail_browser.py"):
        for cls_name, name, lines in _methods(rel):
            if name.startswith(("_build", "_init_state", "_finish", "_snapshot", "_decorate", "_adopt", "_wire", "_setup_menu_bar")):
                assert lines <= HELPER_LIMIT, f"{rel}:{cls_name}.{name} is {lines} lines"


DIALOG_SOURCES = (
    "app/dialogs/ai_caption.py", "app/dialogs/crop_dialog.py", "app/dialogs/dataset_health.py",
    "app/dialogs/duplicates.py", "app/dialogs/group_picker.py", "app/dialogs/image_preview.py",
    "app/dialogs/merge_directories.py", "app/dialogs/scale_images.py",
    "app/dialogs/similarity_search.py", "app/dialogs/simple_dialogs.py", "app/dialogs/tag_stats.py",
    "app/tag_manager.py", "app/ui/gallery/browse.py", "app/shortcut_mapper.py",
)
DIALOG_LIMIT = 70


def test_dialog_constructors_and_builders_stay_small():
    """Dialog ``__init__`` functions were up to 204 lines (2.13.17 split them). Same rule as
    the window builders: construction code is where dialog bugs hide, so keep it readable."""
    too_long = [
        f"{rel}:{cls_name}.{name} is {lines} lines"
        for rel in DIALOG_SOURCES
        for cls_name, name, lines in _methods(rel)
        if (name == "__init__" or name.startswith("_build")) and lines > DIALOG_LIMIT
    ]
    assert not too_long, too_long
