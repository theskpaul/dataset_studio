"""2.13.29: undo tree (branches, redo, jump), in-place updates after delete/mirror/crop/import, history restore."""
import os
import sys
from pathlib import Path

import pytest

QtWidgets = pytest.importorskip("PySide6.QtWidgets")

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from test_scale_ratio_and_upscale import _drive_dialog, _pump, win  # noqa: E402,F401
from app.content_rating import sha256_file  # noqa: E402
from app.operation_history import UndoOperation, UndoTree  # noqa: E402


@pytest.fixture(autouse=True)
def _own_trash(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))


def _forbid_reload(win, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("directory was reloaded")
    monkeypatch.setattr(type(win), "_load_directory", boom)
    monkeypatch.setattr(type(win), "load_directory", boom)


def _yes(monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.Yes))
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a, **k: QMessageBox.Ok))
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda *a, **k: QMessageBox.Ok))


def _names(win):
    return [p.image_path.name for p in win.pairs]


# ---- the tree itself ------------------------------------------------------------------------
def _op(log, name):
    return UndoOperation(name, lambda: log.append(f"-{name}"), lambda: log.append(f"+{name}"))


def test_undo_then_new_step_keeps_the_old_branch_and_jump_reaches_it():
    log, tree = [], UndoTree(limit=50)
    a = tree.push(_op(log, "a"))
    b = tree.push(_op(log, "b"))
    tree.mark_undone(b)                         # back at a
    c = tree.push(_op(log, "c"))                # a branch next to b
    assert tree.current is c and [n.description for n in a.children] == ["b", "c"]
    undo_nodes, redo_nodes = tree.route_to(b)
    assert [n.description for n in undo_nodes] == ["c"] and [n.description for n in redo_nodes] == ["b"]
    assert tree.route_to(tree.root) == ([c, a], [])
    assert tree.redo_target() is None and not tree.can_redo
    tree.mark_undone(c)
    assert tree.redo_target() is c              # redo follows the branch used last


def test_tree_is_bounded_and_keeps_the_active_path():
    tree, log = UndoTree(limit=3), []
    for name in "abcde":
        tree.push(_op(log, name))
    assert len(tree) == 3 and [n.description for n in tree.nodes()] == ["c", "d", "e"]
    assert tree.next_description == "e"
    tree.pop(); tree.pop(); tree.pop()
    assert tree.peek() is None


# ---- delete / undo / redo, in place -----------------------------------------------------------
def test_delete_undo_redo_never_reloads_and_keeps_selection(win, monkeypatch):
    _yes(monkeypatch)
    data = win._test_data
    win.select_pair(_names(win).index("port.png"))
    _forbid_reload(win, monkeypatch)
    win.delete_current_image()
    assert _names(win) == ["land.png", "sq.png"] and not (data / "port.png").exists()
    assert win.current_pair.image_path.name in {"land.png", "sq.png"}
    win.undo_last_operation()
    assert _names(win) == ["land.png", "port.png", "sq.png"]
    assert (data / "port.txt").read_text() == "cap port"
    assert win.current_pair.image_path.name == "port.png"
    win.redo_last_operation()
    assert _names(win) == ["land.png", "sq.png"] and not (data / "port.png").exists()
    win.undo_last_operation()
    assert (data / "port.png").exists() and win.undo_action.isEnabled() is False and win.redo_action.isEnabled()


def test_mirror_adds_in_place_and_undo_redo_use_the_trash(win, monkeypatch):
    _yes(monkeypatch)
    data = win._test_data
    win.select_pair(_names(win).index("land.png"))
    _forbid_reload(win, monkeypatch)
    win.mirror_current_image()
    assert "land_mirrored.png" in _names(win) and win.current_pair.image_path.name == "land_mirrored.png"
    events = win._image_history_for(data).events()
    assert [e[0] for e in events] == ["mirror"] and events[0][1:3] == ("land.png", "land_mirrored.png")
    win.undo_last_operation()
    assert "land_mirrored.png" not in _names(win) and not (data / "land_mirrored.png").exists()
    win.redo_last_operation()
    assert (data / "land_mirrored.png").exists() and "land_mirrored.png" in _names(win)


# ---- scale undo / redo and the history viewer -------------------------------------------------
def test_scale_undo_and_redo_restore_the_exact_pixels(win, monkeypatch):
    from PIL import Image
    _yes(monkeypatch)
    data = win._test_data
    original = sha256_file(data / "land.png")
    win.select_pair(_names(win).index("land.png"))
    _forbid_reload(win, monkeypatch)
    _drive_dialog(monkeypatch, 80, 0)
    win.scale_images()
    scaled = sha256_file(data / "land.png")
    assert scaled != original
    win.undo_last_operation()
    assert sha256_file(data / "land.png") == original
    with Image.open(data / "land.png") as im:
        assert im.size == (40, 20)
    win.redo_last_operation()
    assert sha256_file(data / "land.png") == scaled


def test_history_lineage_and_restore_version(win, monkeypatch):
    _yes(monkeypatch)
    data = win._test_data
    original = sha256_file(data / "land.png")
    win.select_pair(_names(win).index("land.png"))
    _drive_dialog(monkeypatch, 80, 0)
    win.scale_images()
    scaled = sha256_file(data / "land.png")
    history = win._image_history_for(data)
    events, shas = history.lineage(scaled)
    assert shas == {original, scaled} and [e[2] for e in events] == ["scale"]
    win._restore_image_version(data / "land.png", original)
    assert sha256_file(data / "land.png") == original
    assert history.stored_original(scaled) is not None          # the replaced version was kept
    win.undo_last_operation()
    assert sha256_file(data / "land.png") == scaled
    from app.dialogs import ImageHistoryDialog
    dialog = ImageHistoryDialog(win, data / "land.png")
    assert dialog.versions.count() == 2 and dialog.table.rowCount() >= 2


def test_jump_through_a_branch(win, monkeypatch):
    _yes(monkeypatch)
    data = win._test_data
    win.select_pair(_names(win).index("land.png"))
    win.mirror_current_image()                   # step 1
    win.undo_last_operation()
    win.select_pair(_names(win).index("sq.png"))
    win.mirror_current_image()                   # step 2, a new branch off the start
    tree = win._operation_history
    assert len(tree.root.children) == 2
    first = tree.root.children[0]
    win.jump_to_undo_node(first)
    assert (data / "land_mirrored.png").exists() and not (data / "sq_mirrored.png").exists()
    win.jump_to_undo_node(tree.root)
    assert not (data / "land_mirrored.png").exists() and not (data / "sq_mirrored.png").exists()


def test_undo_tree_dialog_lists_steps_and_jumps(win, monkeypatch):
    _yes(monkeypatch)
    win.select_pair(_names(win).index("land.png"))
    win.mirror_current_image()
    win.open_undo_history()
    dialog = win._undo_tree_dialog
    root = dialog.tree.topLevelItem(0)
    assert root.childCount() == 1 and "mirror" in root.child(0).text(0)
    dialog.go_to_item(root)
    assert "land_mirrored.png" not in _names(win)
    dialog.close()


# ---- rename undo / redo ------------------------------------------------------------------------
def test_rename_undo_redo_round_trip_with_cycle_safe_batch(win, monkeypatch):
    from PySide6.QtWidgets import QInputDialog
    _yes(monkeypatch)
    data = win._test_data
    win.select_pair(_names(win).index("sq.png"))
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("square.png", True)))
    win.rename_current_image()
    assert (data / "square.png").exists() and (data / "square.txt").read_text() == "cap sq"
    win.undo_last_operation()
    assert (data / "sq.png").exists() and (data / "sq.txt").exists() and not (data / "square.png").exists()
    assert win.current_pair.image_path.name == "sq.png"
    win.redo_last_operation()
    assert (data / "square.png").exists() and win.current_pair.image_path.name == "square.png"
    from app.file_moves import rename_many
    (data / "x.bin").write_bytes(b"x"); (data / "y.bin").write_bytes(b"y")
    rename_many([(data / "x.bin", data / "y.bin"), (data / "y.bin", data / "x.bin")])      # a swap
    assert (data / "x.bin").read_bytes() == b"y" and (data / "y.bin").read_bytes() == b"x"
    with pytest.raises(FileExistsError):
        rename_many([(data / "x.bin", data / "square.png")])
    assert (data / "x.bin").read_bytes() == b"y"                                           # refused: nothing changed


def test_a_failing_undo_changes_nothing_in_the_tree(win, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    shown = []
    monkeypatch.setattr(QMessageBox, "critical", staticmethod(lambda *a, **k: shown.append(a[2])))
    def boom():
        raise OSError("disk says no")
    win._record_undo("broken step", boom, boom)
    win.undo_last_operation()
    assert shown and "disk says no" in shown[0]
    assert win._operation_history.next_description == "broken step"
