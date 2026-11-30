from __future__ import annotations

import time

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout


class UndoTreeDialog(QDialog):
    """Non-modal window showing the undo tree. Pick any state and go there (undo up, redo down)."""

    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor
        self.setWindowTitle("Undo History")
        self.setModal(False)
        self.resize(480, 420)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            "Each step you did is listed under the step before it. If you undo and then do something new, "
            "the old steps stay here as another branch, so you can still go back to them."
        ))
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Step", "When"])
        self.tree.setColumnWidth(0, 300)
        self.tree.itemDoubleClicked.connect(lambda item, _col: self.go_to_item(item))
        layout.addWidget(self.tree, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        self.go_button = QPushButton("Go to This State")
        self.go_button.clicked.connect(lambda: self.go_to_item(self.tree.currentItem()))
        buttons.addButton(self.go_button, QDialogButtonBox.ActionRole)
        buttons.rejected.connect(self.close)
        layout.addWidget(buttons)
        editor.undoTreeChanged.connect(self.refresh)

    def refresh(self):
        tree = self.editor._operation_history
        self.tree.clear()
        current_item = None

        def add(parent_item, node):
            nonlocal current_item
            label = node.description + ("   ◀ you are here" if node is tree.current else "")
            when = "" if node is tree.root else time.strftime("%H:%M:%S", time.localtime(node.timestamp))
            item = QTreeWidgetItem(parent_item, [label if node is not tree.root else "Start (nothing applied)", when])
            item.setData(0, Qt.UserRole, node.id)
            item.setData(0, Qt.UserRole + 1, node)
            if node is tree.current:
                font = QFont(item.font(0))
                font.setBold(True)
                item.setFont(0, font)
                current_item = item
            for child in node.children:
                add(item, child)

        root_item = QTreeWidgetItem(self.tree, ["Start (nothing applied)", ""])
        root_item.setData(0, Qt.UserRole + 1, tree.root)
        if tree.root is tree.current:
            root_item.setText(0, "Start (nothing applied)   ◀ you are here")
            current_item = root_item
        for child in tree.root.children:
            add(root_item, child)
        self.tree.expandAll()
        if current_item is not None:
            self.tree.setCurrentItem(current_item)

    def go_to_item(self, item):
        if item is None:
            return
        node = item.data(0, Qt.UserRole + 1)
        if node is not None and node is not self.editor._operation_history.current:
            self.editor.jump_to_undo_node(node)
