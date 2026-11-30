"""2.14.21: reject whole folders for the export, select several folders / images in the strip and reject them."""
import json
import sys
import zipfile
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app import rejected_dirs as rd  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


# ---- the pure helpers ------------------------------------------------------------------------------------------------
def test_key_and_covered(tmp_path):
    (tmp_path / "a" / "b").mkdir(parents=True)
    assert rd.key_for(tmp_path, tmp_path / "a" / "b") == "a/b"
    assert rd.key_for(tmp_path, tmp_path) is None
    assert rd.key_for(tmp_path / "a", tmp_path / "x") is None                  # outside
    assert rd.covered({"a"}, "a") and rd.covered({"a"}, "a/b/c") and not rd.covered({"a"}, "ab")


def test_clean_add_remove():
    assert rd.clean(["a", "/b/", "", "..", "../x", "c/../d", "e\\f"]) == {"a", "b", "e/f"}
    assert rd.add({"a/b", "z"}, {"a"}) == {"a", "z"}                           # the parent covers the child
    assert rd.remove({"a", "z"}, {"a"}) == {"z"}


def test_nested_rejected_names(tmp_path):
    marks = tmp_path / ".dataset_studio"
    marks.mkdir()
    (marks / "fix_marks.json").write_text(json.dumps({"images": {"a.png": {"rejected": True}, "b.png": {"rejected": False}}}))
    assert rd.rejected_names_in(tmp_path) == {"a.png", "a.txt"}
    assert rd.rejected_names_in(tmp_path / "nothing") == set()
    (marks / "fix_marks.json").write_text("{broken")
    assert rd.rejected_names_in(tmp_path) == set()


# ---- the export ------------------------------------------------------------------------------------------------------
def _tree(tmp_path):
    root = tmp_path / "ds"
    for d in ("keep", "skip/inner", "keep/sub"):
        (root / d).mkdir(parents=True)
    for rel in ("one.png", "one.txt", "keep/k.png", "keep/k.txt", "keep/bad.png", "keep/bad.txt", "skip/s.png", "skip/inner/i.png", "keep/sub/x.png"):
        (root / rel).write_bytes(b"x")
    marks = root / "keep" / ".dataset_studio"
    marks.mkdir()
    (marks / "fix_marks.json").write_text(json.dumps({"images": {"bad.png": {"rejected": True}}}))
    return root


def _export(root, out, **kw):
    from app.workers.zip_export import DatasetZipExportTask
    task = DatasetZipExportTask(root, out, **kw)
    done = []
    task.signals.finished.connect(done.append)
    task.signals.failed.connect(lambda m: done.append("FAILED " + m))
    task.run()
    assert done and not str(done[0]).startswith("FAILED"), done
    return task, set(zipfile.ZipFile(out).namelist())


def test_export_leaves_out_rejected_folders_and_nested_rejected_images(qapp, tmp_path):
    root = _tree(tmp_path)
    task, names = _export(root, tmp_path / "o.zip", rejected_dirs=["skip"])
    assert names == {"one.png", "one.txt", "keep/k.png", "keep/k.txt", "keep/sub/x.png"}
    assert task.skipped_dirs == 1 and task.skipped_files == 2                       # skip/ (one tree), bad.png + bad.txt


def test_export_without_rejects_keeps_everything_except_nested_rejected(qapp, tmp_path):
    root = _tree(tmp_path)
    _task, names = _export(root, tmp_path / "o2.zip")
    assert "skip/inner/i.png" in names and "keep/bad.png" not in names and "keep/bad.txt" not in names


def test_export_rejected_inner_folder_only(qapp, tmp_path):
    root = _tree(tmp_path)
    _task, names = _export(root, tmp_path / "o3.zip", rejected_dirs=["skip/inner", "keep/sub"])
    assert "skip/s.png" in names and "skip/inner/i.png" not in names and "keep/sub/x.png" not in names


# ---- the window ------------------------------------------------------------------------------------------------------
def _window(tmp_path):
    import _dialog_factories as F
    ctx = F.make_context(str(tmp_path))
    win = ctx.editor
    base = Path(ctx.directory)
    for name in ("alpha", "beta", "gamma"):
        (base / name).mkdir(exist_ok=True)
    win._load_fix_marks(base)
    return F, win, base


def test_folder_reject_is_stored_relative_saved_and_reloaded(qapp, tmp_path):
    F, win, base = _window(tmp_path)
    try:
        assert not win._is_directory_rejected(base / "alpha")
        assert win.set_directories_rejected([base / "alpha", base / "beta"], True) == 2
        assert win._is_directory_rejected(base / "alpha") and win._is_directory_rejected(base / "alpha" / "deeper")
        assert not win._is_directory_rejected(base / "gamma")
        saved = json.loads((base / ".dataset_studio" / "fix_marks.json").read_text())
        assert saved["rejected_dirs"] == ["alpha", "beta"]
        win._load_fix_marks(base)                                                  # a reload keeps them
        assert win._is_directory_rejected(base / "beta")
        assert win.set_directories_rejected([base / "alpha"], True) == 0           # no change: nothing written again
        assert win.set_directories_rejected([base / "alpha"], False) == 1
        assert not win._is_directory_rejected(base / "alpha") and win._is_directory_rejected(base / "beta")
    finally:
        F.close_and_drain(win)


def test_cards_select_with_ctrl_and_shift_and_show_reject(qapp, tmp_path):
    F, win, base = _window(tmp_path)
    try:
        win._populate_directories_list([(p.name, p, 0) for p in (base / "alpha", base / "beta", base / "gamma")])
        cards = win._directory_card_widgets()
        assert [c.path.name for c in cards] == ["alpha", "beta", "gamma"]
        win._directory_card_modifier_click(base / "alpha", Qt.ControlModifier)
        win._directory_card_modifier_click(base / "gamma", Qt.ControlModifier)
        assert [c.selected for c in cards] == [True, False, True]
        win._directory_card_modifier_click(base / "gamma", Qt.ControlModifier)       # toggles off
        assert [c.selected for c in cards] == [True, False, False]
        win._directory_card_modifier_click(base / "gamma", Qt.ShiftModifier)         # range from the last Ctrl-clicked (gamma toggled: anchor gamma)
        assert sum(c.selected for c in cards) >= 1
        win._clear_directory_selection()
        win._directory_card_modifier_click(base / "alpha", Qt.ControlModifier)
        win._directory_card_modifier_click(base / "gamma", Qt.ShiftModifier)
        assert [c.selected for c in cards] == [True, True, True]
        win.set_directories_rejected(win._selected_directory_paths(), True)
        assert all(c.rejected for c in cards)
        card = cards[0]
        card.grab()                                                                   # paints selected + rejected without error
        assert "Rejected" in card.toolTip()
    finally:
        F.close_and_drain(win)


def test_card_click_kinds(qapp, tmp_path):
    from PySide6.QtCore import QEvent, QPointF
    from PySide6.QtGui import QMouseEvent
    from app.windows.mixins.file_ops.directory_card import DirectoryCard
    card = DirectoryCard(tmp_path)
    card.resize(250, 118)
    plain, mod = [], []
    card.clicked.connect(plain.append)
    card.modifier_clicked.connect(lambda p, m: mod.append(m))

    def click(modifiers):
        pos = QPointF(10, 10)
        QApplication.sendEvent(card, QMouseEvent(QEvent.MouseButtonPress, pos, pos, Qt.LeftButton, Qt.LeftButton, modifiers))
        QApplication.sendEvent(card, QMouseEvent(QEvent.MouseButtonRelease, pos, pos, Qt.LeftButton, Qt.NoButton, modifiers))
    click(Qt.NoModifier)
    click(Qt.ControlModifier)
    click(Qt.ShiftModifier)
    assert len(plain) == 1 and len(mod) == 2


def test_rejecting_selected_images_from_the_strip_and_marks_menu(qapp, tmp_path):
    F, win, base = _window(tmp_path)
    try:
        win.show()
        qapp.processEvents()
        assert len(win.pairs) >= 3
        win.set_rejected_for_indices([0, 2], True)
        assert win._is_rejected(win.pairs[0]) and win._is_rejected(win.pairs[2]) and not win._is_rejected(win.pairs[1])
        win.set_rejected_for_indices([0, 2], False)
        assert not win._is_rejected(win.pairs[0])
        # strip selection -> Marks > Reject acts on all of them
        selection = win.thumbnails.selectionModel()
        selection.clearSelection()
        for row in (0, 1):
            selection.select(win.thumbnail_model.index(row, 0), selection.SelectionFlag.Select)
        win.current_pair = win.pairs[0]
        assert win._reject_target_indices() == [0, 1]
        win.current_pair = win.pairs[2]                                              # current image outside the selection: only it
        assert win._reject_target_indices() == [2]
        source = (ROOT / "app/windows/mixins/file_ops/groups.py").read_text()
        assert "leave out of export" in source
    finally:
        F.close_and_drain(win)


# ---- audit fixes -------------------------------------------------------------------------------------------------------
def test_file_name_problems():
    from app.file_moves import filename_problem as f
    assert f("a.png") is None and f("ok name (1).jpg") is None
    for bad in ("", "  ", ".", "..", "a/b.png", "a\\b.png", "x\x00y", "x" * 300):
        assert f(bad), bad


def test_rename_functions_use_the_name_check():
    source = (ROOT / "app/windows/mixins/file_ops/renaming.py").read_text()
    assert source.count("filename_problem(") >= 3          # batch rename (image and caption names) and single rename


def test_project_export_keeps_hidden_folders_and_rejected_items_and_not_its_own_temp_file(qapp, tmp_path):
    root = _tree(tmp_path)
    out = root / "inside.project.zip"                      # saved INSIDE the folder: must not include itself or its temp file
    _task, names = _export(root, out, rejected_dirs=["skip"], everything=True)
    assert "skip/s.png" in names and "keep/bad.png" in names                 # rejects do not apply to a backup
    assert "keep/.dataset_studio/fix_marks.json" in names                    # marks and ratings travel with the backup
    assert not any(n.endswith(".tmp") or n.endswith("inside.project.zip") for n in names)


def test_export_project_runs_on_a_worker():
    source = (ROOT / "app/windows/mixins/file_ops/import_export.py").read_text()
    assert "everything=True" in source and "QThreadPool" in source and "zipfile" not in source
