"""Safety net for dialog code: every dialog is constructed offscreen and fingerprinted.

Why: the long dialog ``__init__`` functions are about to be split into builders. A
construction bug there (a dropped ``.connect``, a widget parented differently, a lost
attribute) would only show up when a user opens that dialog on the real session.

What is checked, per dialog (see ``tests/_dialog_factories.py`` for the list):

* it constructs, can be closed straight away, and its queued ``QTimer.singleShot(0)``
  callbacks then run without raising (a dead-object error in a deferred callback is
  reported through ``sys.excepthook`` and is turned into a failure here);
* its structural fingerprint (widget tree, layouts, attributes, signal wiring) equals the
  committed golden in ``tests/golden/dialog_fingerprints.json``.

If you change a dialog on purpose, review the printed diff and regenerate the golden::

    DATASET_STUDIO_UPDATE_GOLDEN=1 QT_QPA_PLATFORM=offscreen python3 -m pytest tests/test_dialog_construction.py

A registry test fails when a new ``QDialog`` subclass (or a new inline ``QDialog(...)``)
appears in ``app/`` without a factory, so new dialogs cannot skip this net.
"""
import difflib
import importlib
import json
import os
import pkgutil
import re
import sys
import tempfile
from pathlib import Path

import pytest

QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import QSettings  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import _dialog_factories as factories  # noqa: E402
from _widget_tree import fingerprint  # noqa: E402

GOLDEN = Path(__file__).resolve().parent / "golden" / "dialog_fingerprints.json"
UPDATE = os.environ.get("DATASET_STUDIO_UPDATE_GOLDEN") == "1"
# Dialogs built inline inside app methods (not subclasses); each has a factory above.
INLINE_DIALOG_SOURCES = {"deletion.py": 1, "prompt_metadata.py": 1}


@pytest.fixture(scope="module")
def ctx():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    old_style = app.style().objectName()
    # Layout margins/spacing are style defaults unless the app sets them; pin one style.
    app.setStyle("Fusion")
    with tempfile.TemporaryDirectory(prefix="dialog-net-") as tmp:
        # A fresh settings location keeps "Previous Directories" (which feeds the
        # shortcut dialog) independent of whatever other tests wrote earlier.
        formats = [(f, sc) for f in (QSettings.NativeFormat, QSettings.IniFormat)
                   for sc in (QSettings.UserScope, QSettings.SystemScope)]
        for fmt, scope in formats:
            QSettings.setPath(fmt, scope, os.path.join(tmp, "config"))
        context = factories.make_context(tmp)
        context.tmp = tmp
        try:
            yield context
        finally:
            context.editor.close()
            factories.pump(100)
            # Back to the session-wide isolated location that tests/conftest.py set up.
            session_config = Path(os.environ["DATASET_STUDIO_DATA_DIR"]).parent / "config"
            for fmt, scope in formats:
                QSettings.setPath(fmt, scope, str(session_config))
            app.setStyle(old_style)


@pytest.fixture
def no_callback_errors():
    """Exceptions raised inside Qt callbacks only reach sys.excepthook; collect them."""
    errors = []
    previous = sys.excepthook
    sys.excepthook = lambda kind, value, tb: errors.append(f"{kind.__name__}: {value}")
    try:
        yield errors
    finally:
        sys.excepthook = previous


NAMES = list(factories.FACTORIES().keys())


@pytest.fixture(scope="module")
def golden():
    if UPDATE or not GOLDEN.exists():
        return {}
    return json.loads(GOLDEN.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def fresh(ctx):
    """Fingerprints from this run; written back to the golden when UPDATE is set."""
    collected = {}
    yield collected
    if UPDATE and collected:
        GOLDEN.parent.mkdir(parents=True, exist_ok=True)
        GOLDEN.write_text(json.dumps(collected, indent=1, sort_keys=True), encoding="utf-8")


@pytest.mark.parametrize("name", NAMES)
def test_dialog_constructs_closes_and_matches_golden(name, ctx, golden, fresh, no_callback_errors):
    dialog = factories.FACTORIES()[name](ctx)
    try:
        current = json.loads(json.dumps(fingerprint(dialog, scrub=factories.scrub_paths(ctx.tmp)), sort_keys=True))
    finally:
        factories.close_and_drain(dialog)
    assert not no_callback_errors, no_callback_errors

    fresh[name] = current
    if UPDATE:
        return
    assert name in golden, f"no golden for {name}; run with DATASET_STUDIO_UPDATE_GOLDEN=1"
    if current != golden[name]:
        expected = json.dumps(golden[name], indent=1, sort_keys=True).splitlines()
        actual = json.dumps(current, indent=1, sort_keys=True).splitlines()
        diff = "\n".join(list(difflib.unified_diff(expected, actual, "golden", "current", lineterm="", n=2))[:80])
        pytest.fail(f"{name} no longer matches its golden fingerprint:\n{diff}")


def test_golden_has_no_stale_entries():
    if UPDATE:
        pytest.skip("regenerating")
    assert set(json.loads(GOLDEN.read_text(encoding="utf-8"))) == set(NAMES)


def _app_dialog_classes():
    from PySide6.QtWidgets import QDialog

    import app
    for module in pkgutil.walk_packages(app.__path__, "app."):
        try:
            importlib.import_module(module.name)
        except ImportError:
            pass  # optional heavy dependency in a worker-process module; it defines no dialogs

    found = set()
    pending = list(QDialog.__subclasses__())
    while pending:
        cls = pending.pop()
        pending.extend(cls.__subclasses__())
        if cls.__module__.startswith("app."):
            found.add(cls.__name__)
    from app.dialogs import TagStatsPanel  # a QWidget panel, but opened like a dialog
    found.add(TagStatsPanel.__name__)
    return found


def test_every_dialog_class_has_a_factory():
    covered = {re.sub(r"\[.*\]$", "", n) for n in NAMES if not n.startswith("inline:")}
    missing = _app_dialog_classes() - covered
    assert not missing, f"add a factory in tests/_dialog_factories.py for: {sorted(missing)}"


def test_inline_dialogs_are_all_covered():
    """A new ``QDialog(...)`` built inside an app method needs a factory (see ``inline:``)."""
    counts = {}
    for path in (ROOT / "app").rglob("*.py"):
        found = len(re.findall(r"\bQDialog\(", path.read_text(encoding="utf-8")))
        if found:
            counts[path.name] = found
    assert counts == INLINE_DIALOG_SOURCES, counts


def test_similarity_dialog_closed_before_first_event_loop_turn_starts_no_worker(ctx, no_callback_errors):
    """Regression: the deferred ``_start`` used to launch a worker thread for a closed dialog,
    and destroying that still-running QThread aborts the whole process."""
    from app.dialogs import SimilaritySearchDialog

    dialog = SimilaritySearchDialog(ctx.editor, ctx.editor.pairs[0])
    factories.close_and_drain(dialog)
    assert dialog._thread is None and dialog._worker is None
    assert not no_callback_errors, no_callback_errors


def _dead(factory):
    """A QObject whose C++ side is gone but whose Python wrapper is still referenced."""
    import shiboken6
    from PySide6.QtCore import QCoreApplication, QEvent

    obj = factory()
    obj.deleteLater()
    QCoreApplication.sendPostedEvents(obj, QEvent.DeferredDelete)
    assert not shiboken6.isValid(obj)
    return obj


def test_health_dialog_close_survives_a_finished_scan_whose_cleanup_is_still_queued(ctx, no_callback_errors):
    """Regression: when the scan finishes, the worker and thread are ``deleteLater``-ed but
    ``_scan_finished`` (which clears the references) runs one event later. Closing in that
    window used to raise ``RuntimeError: ... already deleted`` from ``closeEvent``."""
    from PySide6.QtCore import QThread

    from app.dialogs import DatasetHealthDialog, DatasetHealthWorker

    dialog = DatasetHealthDialog(ctx.editor, list(ctx.editor.pairs), {}, ctx.editor)
    for _ in range(100):  # let the real scan finish and clear its references
        factories.pump(50)
        if dialog._thread is None:
            break
    assert dialog._thread is None
    dialog._worker = _dead(lambda: DatasetHealthWorker([], {}))
    dialog._thread = _dead(QThread)
    dialog.close()
    factories.pump(50)
    dialog.deleteLater()
    factories.pump(50)
    assert not no_callback_errors, no_callback_errors


def test_tag_manager_restores_saved_window_and_global_list_state(ctx, no_callback_errors):
    """Branches of the split ``TagManagerDialog.__init__`` that the default-settings golden
    does not reach: saved dialog size, collapsed global list, and a corrupt saved splitter."""
    from app.tag_manager import TagManagerDialog

    settings = ctx.editor.settings
    keys = ("tag_manager/dialog_size", "tag_manager/global_collapsed", "tag_manager/global_splitter")
    try:
        settings.setValue("tag_manager/dialog_size", [1400, 900])
        settings.setValue("tag_manager/global_collapsed", True)
        settings.setValue("tag_manager/global_splitter", [500, 260])
        dialog = TagManagerDialog(ctx.editor)
        assert (dialog.width(), dialog.height()) == (1400, 900)
        assert dialog._global_list_collapsed is True
        assert dialog.global_panel.isHidden()
        assert dialog._global_expanded_height == 260
        factories.close_and_drain(dialog)

        settings.setValue("tag_manager/dialog_size", [100, 100])  # below the minimum: clamped
        settings.setValue("tag_manager/global_collapsed", False)
        settings.setValue("tag_manager/global_splitter", ["not", "numbers"])  # corrupt: defaults
        dialog = TagManagerDialog(ctx.editor)
        assert (dialog.width(), dialog.height()) == (960, 620)
        assert dialog._global_list_collapsed is False
        assert not dialog.global_panel.isHidden()
        assert dialog._global_expanded_height == 180
        factories.close_and_drain(dialog)
    finally:
        for key in keys:
            settings.remove(key)
    assert not no_callback_errors, no_callback_errors


def test_pre_upload_check_lists_flagged_and_unrated_and_follows_the_suggestive_switch(ctx, no_callback_errors):
    """The dialog reads ratings in batches, flags explicit/suggestive/unrated, and never touches the dataset."""
    from PySide6.QtWidgets import QApplication
    from app.dialogs import PreUploadCheckDialog

    editor = ctx.editor
    ratings = {0: ("explicit", 0.9), 1: ("suggestive", 0.6), 2: ("unknown", 0.0)}
    original = editor._content_rating_for_pair
    editor._content_rating_for_pair = lambda pair: ratings.get(editor.pairs.index(pair), ("safe", 0.99))
    names_before = [pair.image_path.name for pair in editor.pairs]
    dialog = PreUploadCheckDialog(editor)
    try:
        for _ in range(200):
            QApplication.processEvents()
            if dialog._next >= len(dialog.pairs):
                break
        QApplication.processEvents()
        assert dialog.table.rowCount() == 3 and dialog.verdict_label.text().startswith("Not ready")
        assert dialog.table.item(0, 1).text() == "explicit" and dialog.table.item(2, 1).text() == "not rated"
        assert dialog.select_button.isEnabled()
        dialog.suggestive_check.setChecked(False)
        assert dialog.table.rowCount() == 2                      # suggestive no longer counts
    finally:
        editor._content_rating_for_pair = original
        factories.close_and_drain(dialog)
    assert [pair.image_path.name for pair in editor.pairs] == names_before
    assert not no_callback_errors, no_callback_errors
