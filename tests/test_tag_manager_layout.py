"""Tag Manager: no Add Tags button beside the search bar, padding, and rows sized before the first paint."""
import tempfile

import pytest

pytest.importorskip("PySide6")
import _dialog_factories as F
from PySide6.QtWidgets import QApplication, QPushButton


@pytest.fixture(scope="module")
def ctx():
    app = QApplication.instance() or QApplication([])
    app.setStyle("Fusion")
    tmp = tempfile.mkdtemp()
    yield F.make_context(tmp)


def test_no_add_tags_button_beside_search_and_in_row_chip_still_there(ctx):
    from app.tag_manager import TagManagerDialog
    dialog = TagManagerDialog(ctx.editor)
    try:
        assert not hasattr(dialog, "add_tags_button")
        assert not [b for b in dialog.findChildren(QPushButton) if b.text() == "Add Tags"]
        assert hasattr(dialog, "add_tags_to_pair")           # the "+ Add Tag" chip inside each row uses this
        left, top, right, bottom = dialog.layout().getContentsMargins()
        assert 4 <= min(left, top, right, bottom) and max(left, top, right, bottom) <= 10   # slim frame: the content gets the room
    finally:
        F.close_and_drain(dialog)


def test_rows_are_sized_before_the_first_paint(ctx):
    from app.tag_manager import TagManagerDialog
    dialog = TagManagerDialog(ctx.editor)
    try:
        assert dialog.table.verticalHeader().defaultSectionSize() >= dialog._thumb_size + 14
        dialog.show()                                          # showEvent sizes the rows synchronously
        assert dialog._layout_ready
        for row in range(dialog.model.rowCount()):
            assert dialog.table.rowHeight(row) >= dialog._thumb_size + 14
    finally:
        F.close_and_drain(dialog)


def test_global_list_collapse_and_expand_end_in_the_right_state(ctx):
    from app.tag_manager import TagManagerDialog
    dialog = TagManagerDialog(ctx.editor)
    try:
        dialog.show()
        dialog.toggle_global_list()
        F.pump(50)
        assert dialog._global_list_collapsed and not dialog.global_panel.isVisible()
        dialog.toggle_global_list()
        F.pump(50)
        assert not dialog._global_list_collapsed and dialog.global_panel.isVisible()
    finally:
        F.close_and_drain(dialog)
