"""Build every dialog in the app offscreen, from one real editor and a generated dataset.

Used by ``tests/test_dialog_construction.py`` and by the before/after refactor tool::

    QT_QPA_PLATFORM=offscreen python3 tests/_dialog_factories.py dump /tmp/before.json
    # ... refactor ...
    QT_QPA_PLATFORM=offscreen python3 tests/_dialog_factories.py dump /tmp/after.json
    QT_QPA_PLATFORM=offscreen python3 tests/_dialog_factories.py diff /tmp/before.json /tmp/after.json

Every entry in ``FACTORIES`` takes a ``Context`` and returns the constructed dialog.
Two dialogs are built inline inside app methods and run with ``exec()``; those are
captured by replacing ``QDialog.exec`` for the duration of the call (see ``capture_exec``).
"""
from __future__ import annotations

import contextlib
import json
import os
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog  # noqa: E402

IMAGE_COUNT = 3


@dataclass
class Context:
    editor: object
    directory: Path


def scrub_paths(tmp):
    """Machine-specific paths that must not leak into fingerprints."""
    return [(os.environ["DATASET_STUDIO_DATA_DIR"], "<DATA>"), (str(tmp), "<TMP>")]


def pump(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def close_and_drain(dialog):
    """Close a dialog, let its queued zero-delay callbacks run, then delete it.

    Draining while the dialog still exists mirrors the app (``exec()`` runs the event
    loop before the user can close anything) and checks that a dialog closed straight
    after construction survives its own deferred ``QTimer.singleShot`` work.
    """
    dialog.close()
    pump(100)
    dialog.deleteLater()
    pump(50)


def make_dataset(directory, count=IMAGE_COUNT):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    for i in range(count):
        image = QImage(64, 32, QImage.Format_RGB32)
        image.fill(0xFF000000 if i % 2 else 0xFFFFFFFF)
        assert image.save(str(directory / f"img_{i}.png"))
        (directory / f"img_{i}.txt").write_text(f"caption {i}, shared tag, tag {i}")
    return directory


@contextlib.contextmanager
def capture_exec():
    """Make ``QDialog.exec()`` record the dialog and return Rejected instead of blocking."""
    captured = []
    original = QDialog.exec

    def fake_exec(self):
        captured.append(self)
        return int(QDialog.Rejected)

    QDialog.exec = fake_exec
    try:
        yield captured
    finally:
        QDialog.exec = original


def _inline(ctx, call):
    with capture_exec() as captured:
        call()
    assert len(captured) == 1, captured
    return captured[0]


def _delete_model_dialog(ctx):
    from app.core import MODEL_ROOT
    model_dir = MODEL_ROOT / "dialog-safety-net-model"
    model_dir.mkdir(parents=True, exist_ok=True)
    try:
        return _inline(ctx, ctx.editor.delete_model_dialog)
    finally:
        with contextlib.suppress(OSError):
            model_dir.rmdir()


def _metadata_dialog(ctx):
    source = ctx.directory / "img_0.png"
    metadata = [("prompt", "a cat on a sofa"), ("negative_prompt", "blurry"), ("software", "unit test")]
    return _inline(ctx, lambda: ctx.editor._confirm_import_metadata(source, metadata))


def _factories():
    from app.dialogs import (
        AICaptionDialog, BatchAICaptionDialog, DatasetHistoryDialog, BatchProgressDialog, BatchRenameDialog,
        CaptionStorageDialog, CropDialog, CSVDialog, DatasetHealthDialog, DuplicatesDialog,
        AddImagesDialog, CompareDialog, FindReplaceDialog, GroupPickerDialog, ImageHistoryDialog, ImagePreviewDialog, MergeDirectoriesDialog,
        PendingCaptionsDialog, PreUploadCheckDialog, ScaleImagesDialog, SettingsDialog, SimilaritySearchDialog, TagStatsPanel, ThemeDialog,
        UndoTreeDialog, UpscalerModelDialog, AnimationManagerDialog,
    )
    from app.dialogs.flush_dialog import FlushSummaryDialog
    from app import flush
    from app.shortcut_mapper import ShortcutMapperDialog
    from app.tag_manager import TagManagerDialog
    from app.ui.gallery import BrowseDialog

    return {
        "AICaptionDialog": lambda c: AICaptionDialog(c.editor),
        "BatchAICaptionDialog": lambda c: BatchAICaptionDialog(c.editor),
        "BatchProgressDialog": lambda c: BatchProgressDialog(IMAGE_COUNT, c.editor),
        "BatchRenameDialog": lambda c: BatchRenameDialog(c.editor),
        "BrowseDialog": lambda c: BrowseDialog(c.editor, c.editor.pairs, 0),
        "CaptionStorageDialog": lambda c: CaptionStorageDialog(c.editor, "auto", ""),
        "CropDialog[single]": lambda c: CropDialog(c.editor, c.editor.pairs, [0]),
        "CropDialog[multi]": lambda c: CropDialog(c.editor, c.editor.pairs, [0, 1]),
        "CSVDialog[export]": lambda c: CSVDialog(c.editor, "export"),
        "CSVDialog[import]": lambda c: CSVDialog(c.editor, "import"),
        "DatasetHealthDialog": lambda c: DatasetHealthDialog(c.editor, list(c.editor.pairs), {}, c.editor),
        "DuplicatesDialog": lambda c: DuplicatesDialog(c.editor),
        "FindReplaceDialog": lambda c: FindReplaceDialog(c.editor),
        "GroupPickerDialog": lambda c: GroupPickerDialog(c.editor, c.directory),
        "DatasetHistoryDialog": lambda c: DatasetHistoryDialog(c.editor, c.directory),
        "ImageHistoryDialog": lambda c: ImageHistoryDialog(c.editor, c.directory / "img_0.png"),
        "ImagePreviewDialog": lambda c: ImagePreviewDialog(c.directory / "img_0.png", c.editor),
        "AddImagesDialog": lambda c: AddImagesDialog([p.image_path for p in c.editor.pairs], c.editor),
        "CompareDialog": lambda c: CompareDialog([p.image_path for p in c.editor.pairs[:2]], [p.image_path for p in c.editor.pairs], c.editor),
        "FlushSummaryDialog": lambda c: FlushSummaryDialog([flush.Entry("settings", "Settings file", [], 0, True, "detail")], c.editor),
        "MergeDirectoriesDialog": lambda c: MergeDirectoriesDialog(c.editor),
        "PendingCaptionsDialog": lambda c: PendingCaptionsDialog(c.editor, c.directory),
        "ScaleImagesDialog[batch]": lambda c: ScaleImagesDialog(c.editor, count=IMAGE_COUNT, sample_size=(64, 32)),
        "ScaleImagesDialog[single]": lambda c: ScaleImagesDialog(c.editor, count=1, sample_size=(64, 32)),
        "SettingsDialog": lambda c: SettingsDialog(c.editor),
        "ShortcutMapperDialog": lambda c: ShortcutMapperDialog(c.editor, c.editor),
        "PreUploadCheckDialog": lambda c: PreUploadCheckDialog(c.editor),
        "SimilaritySearchDialog": lambda c: SimilaritySearchDialog(c.editor, c.editor.pairs[0]),
        "TagManagerDialog": lambda c: TagManagerDialog(c.editor),
        "TagStatsPanel": lambda c: TagStatsPanel(c.editor),
        "ThemeDialog": lambda c: ThemeDialog(c.editor, "", c.editor._available_themes()),
        "UndoTreeDialog": lambda c: UndoTreeDialog(c.editor),
        "UpscalerModelDialog": lambda c: UpscalerModelDialog(c.editor),
        "AnimationManagerDialog": lambda c: AnimationManagerDialog(c.editor),
        # Built inline inside app methods; captured through QDialog.exec.
        "inline:DeleteModelDialog": _delete_model_dialog,
        "inline:ImportMetadataDialog": _metadata_dialog,
    }


FACTORIES = _factories


def make_context(tmp_dir):
    from app.main_window import ImageTextEditor

    directory = make_dataset(Path(tmp_dir) / "dataset")
    editor = ImageTextEditor()
    editor.load_directory(directory)
    pump(1200)
    assert len(editor.pairs) == IMAGE_COUNT, editor.pairs
    editor.select_pair(0)
    return Context(editor=editor, directory=directory)


def _cli(argv):
    from _widget_tree import fingerprint

    from PySide6.QtCore import QSettings

    cmd = argv[1] if len(argv) > 1 else ""
    if cmd == "dump":
        with tempfile.TemporaryDirectory(prefix="dialog-dump-") as tmp:
            os.environ["DATASET_STUDIO_DATA_DIR"] = os.path.join(tmp, "data")
            for fmt in (QSettings.NativeFormat, QSettings.IniFormat):
                for scope in (QSettings.UserScope, QSettings.SystemScope):
                    QSettings.setPath(fmt, scope, os.path.join(tmp, "config"))
            app = QApplication.instance() or QApplication([])
            app.setStyle("Fusion")
            ctx = make_context(tmp)
            result = {}
            for name, factory in FACTORIES().items():
                dialog = factory(ctx)
                result[name] = fingerprint(dialog, scrub=scrub_paths(tmp))
                close_and_drain(dialog)
            ctx.editor.close()
        Path(argv[2]).write_text(json.dumps(result, indent=1, sort_keys=True), encoding="utf-8")
        print(f"wrote {len(result)} fingerprints to {argv[2]}")
        return 0
    app = QApplication.instance() or QApplication([])
    if cmd == "diff":
        import difflib
        before = json.loads(Path(argv[2]).read_text(encoding="utf-8"))
        after = json.loads(Path(argv[3]).read_text(encoding="utf-8"))
        bad = 0
        for name in sorted(set(before) | set(after)):
            a = json.dumps(before.get(name), indent=1, sort_keys=True).splitlines()
            b = json.dumps(after.get(name), indent=1, sort_keys=True).splitlines()
            if a != b:
                bad += 1
                print(f"--- {name}: CHANGED")
                print("\n".join(list(difflib.unified_diff(a, b, "before", "after", lineterm="", n=2))[:60]))
        print(f"{len(set(before) | set(after)) - bad} identical, {bad} changed")
        return 1 if bad else 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(_cli(sys.argv))
