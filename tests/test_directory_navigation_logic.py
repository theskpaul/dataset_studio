"""Pure-Python regression tests for Dataset Studio directory navigation state.

The production mixin depends on PySide6, so these tests extract and exercise the
navigation methods themselves without requiring a GUI runtime.
"""
from pathlib import Path

from _source import read_source, source_paths
import ast
import tempfile


SOURCE = Path(__file__).parents[1] / "app/windows/mixins/file_ops/directory_navigation.py"
assert SOURCE in source_paths("app/windows/mixins/file_ops.py")
TREE = ast.parse(SOURCE.read_text(encoding="utf-8"))
METHODS = {}
for node in TREE.body:
    if isinstance(node, ast.ClassDef) and node.name == "DirectoryNavigationMixin":
        for child in node.body:
            if isinstance(child, ast.FunctionDef) and child.name in {
                "_navigate_to_directory",
                "_navigate_directory_back",
                "_apply_pending_directory_navigation",
            }:
                module = ast.Module(body=[child], type_ignores=[])
                namespace = {"Path": Path}
                class _MessageBox:
                    @staticmethod
                    def critical(*args):
                        raise AssertionError("unexpected directory navigation error")
                    @staticmethod
                    def warning(*args):
                        raise AssertionError("unexpected directory navigation warning")
                namespace["QMessageBox"] = _MessageBox
                exec(compile(module, str(SOURCE), "exec"), namespace)
                METHODS[child.name] = namespace[child.name]


class FakeWindow:
    def __init__(self):
        self._dataset_root_directory = Path("/dataset")
        self._directory_navigation_history = [
            "/dataset",
            "/dataset/child",
            "/dataset/child/grandchild",
        ]
        self._directory_navigation_index = 2
        self._pending_directory_navigation = None
        self._directory_navigation_pending_index = None
        self.loaded = []

    def load_directory(self, directory):
        self.loaded.append(Path(directory))

    def _current_directory(self):
        if getattr(self, "_current_directory_path", None) is not None:
            return Path(self._current_directory_path)
        return Path(self._directory_navigation_history[self._directory_navigation_index])


for name, function in METHODS.items():
    setattr(FakeWindow, name, function)


def test_back_moves_cursor_without_appending_duplicate_history():
    window = FakeWindow()
    window._navigate_directory_back()
    assert window.loaded == [Path("/dataset/child")]
    assert window._directory_navigation_pending_index == 1

    window._apply_pending_directory_navigation(Path("/dataset/child"))
    assert window._directory_navigation_history == [
        "/dataset",
        "/dataset/child",
        "/dataset/child/grandchild",
    ]
    assert window._directory_navigation_index == 1


def test_child_navigation_after_back_discards_forward_branch():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        child = root / "child"
        sibling = root / "sibling"
        grandchild = child / "grandchild"
        child.mkdir()
        sibling.mkdir()
        grandchild.mkdir()

        window = FakeWindow()
        window._dataset_root_directory = root
        window._directory_navigation_history = [str(root), str(child), str(grandchild)]
        window._directory_navigation_index = 2
        window._navigate_directory_back()
        window._apply_pending_directory_navigation(child.resolve())

        window._navigate_to_directory(sibling)
        window._apply_pending_directory_navigation(sibling.resolve())
        assert window._directory_navigation_history == [
            str(root),
            str(child),
            str(sibling),
        ]
        assert window._directory_navigation_index == 2


def test_back_is_noop_at_dataset_root():
    window = FakeWindow()
    window._directory_navigation_index = 0
    window._navigate_directory_back()
    assert window.loaded == []


def test_successful_root_open_resets_history():
    with tempfile.TemporaryDirectory() as tmp:
        new_root = Path(tmp).resolve()
        window = FakeWindow()
        window._pending_directory_navigation = (new_root, True)
        window._apply_pending_directory_navigation(new_root)
        assert window._dataset_root_directory == new_root
        assert window._directory_navigation_history == [str(new_root)]
        assert window._directory_navigation_index == 0


if __name__ == "__main__":
    tests = sorted(name for name in globals() if name.startswith("test_"))
    for name in tests:
        globals()[name]()
        print(f"{name}: PASS")


def test_thumbnail_browser_is_vertically_constrained():
    source = read_source("app/main_window.py")
    assert 'thumb_card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)' in source
    assert 'self.thumbnail_view_stack.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)' in source
    assert 'self.thumbnail_view_stack.setFixedHeight(138)' in source


def test_directory_browser_does_not_take_extra_vertical_layout_space():
    source = read_source("app/main_window.py")
    assert 'self.directory_cards_scroll.setFixedHeight(138)' in source
    assert 'directories_layout.addWidget(self.directory_cards_scroll, 0)' in source


def test_directory_card_geometry_is_consistent():
    source = read_source("app/windows/mixins/file_ops.py")
    assert 'icon_label.setFixedSize(72, 72)' in source
    assert 'name_label.setFixedHeight(32)' in source
    assert 'stat.setFixedHeight(18)' in source


def test_directory_card_uses_horizontal_information_hierarchy_and_hover_feedback():
    source = read_source("app/windows/mixins/file_ops.py")
    assert 'self.setFixedSize(250, 118)' in source
    assert 'self.setAttribute(Qt.WA_Hover, True)' in source
    assert 'self._hovered = True' in source
    assert 'self._pressed = True' in source
    assert 'icon_label.setFixedSize(72, 72)' in source
    assert 'pixmap(64, 64)' in source
    assert 'layout = QHBoxLayout(card)' in source
    assert 'name_label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)' in source
    assert 'card.stat_labels = {}' in source and 'for key, icon in (("images", "🖼"), ("captions", "📝"), ("folders", "📁")):' in source


def test_directory_card_keeps_all_statistics_visible_including_zero():
    source = read_source("app/windows/mixins/file_ops.py")
    # all three lines are always created and always filled (zero shows as 0); the numbers include sub-folders
    assert 'card.stat_labels[key] = stat' in source
    assert 'card.stat_labels["images"].setText(text)' in source
    assert "{'…' if captions is None else captions} captions" in source
    assert 'f"📁 {folders} directories"' in source
    assert 'if image_count else None' not in source
    assert 'if captions else None' not in source
    assert 'if subdirs else None' not in source
