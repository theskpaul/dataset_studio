from pathlib import Path

from _source import read_source

ROOT = Path(__file__).parents[1]


def read(rel):
    return read_source(rel)


def test_release_version_consistency():
    # Regression note: this test used to assert a frozen literal ("2.8.3")
    # instead of checking actual consistency, so it silently stopped
    # verifying anything the moment the project moved past that release -
    # it kept "passing" as dead weight or failing forever depending on
    # whether it was run, without ever catching real drift. Derive the
    # expected version from pyproject.toml (the source of truth) instead,
    # so this keeps checking real consistency on every future release.
    import re

    pyproject = read("pyproject.toml")
    match = re.search(r'^version = "([^"]+)"', pyproject, re.MULTILINE)
    assert match, "pyproject.toml must declare a version"
    version = match.group(1)

    assert f'version = "{version}";' in read("package.nix")
    assert read("README.md").startswith(f"# Dataset Studio {version}")
    assert read("CHANGELOG.md").startswith(f"## {version}")


def test_safe_trash_and_folder_warning_paths_exist():
    src = read("app/windows/mixins/file_ops.py")
    assert "_move_path_to_trash" in src
    assert 'QMessageBox.question(self, "Move Folder to Trash"' in src


def test_undo_is_exposed_and_records_core_filesystem_ops():
    appearance = read("app/windows/mixins/appearance.py")
    file_ops = read("app/windows/mixins/file_ops.py")
    workspace = read("app/windows/mixins/workspace.py")
    assert 'QKeySequence.Undo' in appearance
    assert 'self._record_undo(f"rename' in file_ops
    assert 'self._record_undo(f"batch rename' in file_ops
    assert 'self._record_undo(f"move' in file_ops
    assert 'def undo_last_operation' in workspace


def test_health_dashboard_is_worker_based_and_selectable():
    dialogs = read("app/dialogs.py")
    workspace = read("app/windows/mixins/workspace.py")
    assert 'class DatasetHealthWorker(QObject):' in dialogs
    assert 'class DatasetHealthDialog(QDialog):' in dialogs
    assert 'self.owner.select_pair(index)' in dialogs
    assert 'DatasetHealthDialog' in workspace


def test_directory_delete_counts_nested_content_and_hardens_trash():
    src = read("app/windows/mixins/file_ops.py")
    assert "def _directory_contents_summary" in src
    assert "os.walk(directory, topdown=True, followlinks=False)" in src
    assert 'detail += f", including {images} image(s)"' in src


def test_directory_delete_defers_ui_refresh_after_context_menu():
    src = read("app/windows/mixins/file_ops.py")
    assert "QTimer.singleShot(0, refresh_after_delete)" in src


def test_delete_operations_record_undo_and_toolbar_exposes_it():
    file_ops = read("app/windows/mixins/file_ops.py")
    appearance = read("app/windows/mixins/appearance.py")
    assert 'self._record_undo(f"delete folder' in file_ops
    assert 'self._record_undo(f"delete {image_path.name}"' in file_ops
    assert 'self.undo_button_toolbar = add_action_button("undo", "Undo")' in appearance


def test_undo_failure_does_not_consume_history():
    workspace = read("app/windows/mixins/workspace.py")
    history = read("app/operation_history.py")
    assert 'self._operation_history.peek()' in workspace
    # The tree only moves (mark_undone) after the callback returned; a failing undo moves nothing.
    assert 'self._operation_history.mark_undone(node)' in workspace
    assert workspace.index('result = callback()') < workspace.index('self._operation_history.mark_undone(node)')
    assert 'def peek(self)' in history


def test_trash_restore_is_exact_and_free_desktop_compatible():
    trash = read("app/trash_utils.py")
    assert 'class TrashEntry' in trash
    assert '[Trash Info]' in trash
    assert 'Path=' in trash
    assert 'def restore_from_trash' in trash


def test_dataset_health_uses_qt6_button_box_enum():
    src = read("app/dialogs.py")
    assert "QDialogButtonBox(QDialogButtonBox.StandardButton.Close)" in src
    assert "QDialogButtonBox(QDialog.Close)" not in src
