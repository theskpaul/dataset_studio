from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QKeySequenceEdit, QLabel, QLineEdit,
    QMessageBox, QPushButton, QSizePolicy, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
)
from shiboken6 import isValid as shiboken_is_valid

CLEARED_SHORTCUT = "none"      # saved value meaning "the user removed this shortcut on purpose"
_PORTABLE = QKeySequence.PortableText
_NATIVE = QKeySequence.NativeText
CONTROL_HEIGHT = 30


def action_key(action):
    return "action/" + "".join(ch.lower() if ch.isalnum() else "_" for ch in action.text()).strip("_")


def _default_of(action) -> QKeySequence:
    value = action.property("defaultShortcut")
    return value if isinstance(value, QKeySequence) else QKeySequence()


class ShortcutMapperDialog(QDialog):
    """Every menu command with its shortcut. Pick one, press the keys, Assign - it applies at once.

    One shortcut is one key combination (``Ctrl+K``), not a chord (``Ctrl+K, Ctrl+S``).
    A shortcut that another command already uses is moved only after you say yes.
    """

    def __init__(self, editor, parent=None):
        super().__init__(parent or editor)
        self.editor = editor
        self.setWindowTitle("Keyboard Shortcuts")
        self.setMinimumSize(560, 420)
        self.resize(680, 560)
        self.entries = self._load_entries()
        self.actions = [action for _group, action in self.entries]
        self._items = {}            # id(action) -> tree item

        layout = QVBoxLayout(self)
        layout.setSpacing(8)

        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText("Search commands or shortcuts…")
        self.filter_edit.setClearButtonEnabled(True)
        self.filter_edit.setMinimumHeight(CONTROL_HEIGHT)
        self.filter_edit.textChanged.connect(self._apply_filter)
        layout.addWidget(self.filter_edit)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(3)
        self.tree.setHeaderLabels(["Command", "Shortcut", "Default"])
        self.tree.setRootIsDecorated(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setAlternatingRowColors(True)
        self.tree.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tree.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tree.setColumnWidth(0, 300)
        self.tree.setColumnWidth(1, 140)
        self.tree.currentItemChanged.connect(lambda *_: self._load_current())
        self.tree.itemDoubleClicked.connect(lambda *_: self.shortcut_edit.setFocus())
        layout.addWidget(self.tree, 1)

        self._build_edit_box(layout)

        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        reset = buttons.addButton("Reset All", QDialogButtonBox.ResetRole)
        reset.setMinimumHeight(CONTROL_HEIGHT)
        buttons.button(QDialogButtonBox.Close).setMinimumHeight(CONTROL_HEIGHT)
        reset.clicked.connect(self._reset_all)
        buttons.rejected.connect(self.accept)
        layout.addWidget(buttons)
        self._build_rows()                  # last: selecting the first row needs the editor widgets above
        self._load_current()

    def _build_edit_box(self, layout):
        """The key editor under the list: key field, Assign / Remove / Use Default, status line."""
        edit_box = QFrame()
        edit_box.setFrameShape(QFrame.StyledPanel)
        edit_layout = QVBoxLayout(edit_box)
        edit_layout.setContentsMargins(10, 8, 10, 8)
        edit_layout.setSpacing(6)
        self.target_label = QLabel("Pick a command above.")
        self.target_label.setWordWrap(True)
        edit_layout.addWidget(self.target_label)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.shortcut_edit = QKeySequenceEdit()
        self.shortcut_edit.setMinimumHeight(CONTROL_HEIGHT)
        self.shortcut_edit.setClearButtonEnabled(True)
        self.shortcut_edit.setMaximumSequenceLength(1)
        self.shortcut_edit.setToolTip("Click here, then press the keys you want.")
        self.shortcut_edit.keySequenceChanged.connect(self._edit_changed)
        row.addWidget(self.shortcut_edit, 1)
        self.assign_button = QPushButton("Assign")
        self.assign_button.setDefault(True)
        self.clear_button = QPushButton("Remove")
        self.clear_button.setToolTip("Take the shortcut away from this command.")
        self.default_button = QPushButton("Use Default")
        self.default_button.setToolTip("Go back to the shortcut this command shipped with.")
        for button in (self.assign_button, self.clear_button, self.default_button):
            button.setMinimumHeight(CONTROL_HEIGHT)
            row.addWidget(button)
        self.assign_button.clicked.connect(self._assign)
        self.clear_button.clicked.connect(self._remove)
        self.default_button.clicked.connect(self._use_default)
        edit_layout.addLayout(row)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.MinimumExpanding)
        self.status.setMinimumHeight(self.status.fontMetrics().height() + 4)
        edit_layout.addWidget(self.status)
        layout.addWidget(edit_box)

    # ---- list ------------------------------------------------------------------------------
    def _load_entries(self):
        provider = getattr(self.editor, "shortcut_entries", None)
        if provider is not None:
            return list(provider())
        return [("Commands", action) for action in self.editor.global_actions()]

    def _build_rows(self):
        self.tree.clear()
        self._items = {}
        groups = {}
        bold = QFont(self.tree.font())
        bold.setBold(True)
        for group, action in self.entries:
            parent = groups.get(group)
            if parent is None:
                parent = QTreeWidgetItem([group])
                parent.setFont(0, bold)
                parent.setFlags(Qt.ItemIsEnabled)
                self.tree.addTopLevelItem(parent)
                groups[group] = parent
            item = QTreeWidgetItem(parent)
            item.setData(0, Qt.UserRole, action)
            self._items[id(action)] = item
            self._refresh_row(action)
        self.tree.expandAll()
        first = next(iter(self._items.values()), None)
        if first is not None:
            self.tree.setCurrentItem(first)

    def _text_of(self, sequence: QKeySequence) -> str:
        return sequence.toString(_NATIVE) if not sequence.isEmpty() else ""

    def _refresh_row(self, action):
        item = self._items.get(id(action))
        if item is None or not shiboken_is_valid(action):
            return
        item.setText(0, action.text().replace("&", ""))
        item.setText(1, self._text_of(action.shortcut()))
        item.setText(2, self._text_of(_default_of(action)))
        changed = action.shortcut() != _default_of(action)
        font = QFont(self.tree.font())
        font.setItalic(changed)
        item.setFont(1, font)
        item.setToolTip(1, "Changed from the default" if changed else "")

    def _apply_filter(self, text):
        needle = text.strip().casefold()
        for index in range(self.tree.topLevelItemCount()):
            group = self.tree.topLevelItem(index)
            visible = 0
            for child_index in range(group.childCount()):
                child = group.child(child_index)
                hit = not needle or any(needle in child.text(col).casefold() for col in (0, 1, 2))
                child.setHidden(not hit)
                visible += hit
            group.setHidden(visible == 0)

    def _current_action(self):
        item = self.tree.currentItem()
        action = item.data(0, Qt.UserRole) if item is not None else None
        return action if action is not None and shiboken_is_valid(action) else None

    # ---- editing ---------------------------------------------------------------------------
    def _load_current(self):
        action = self._current_action()
        enabled = action is not None
        for widget in (self.shortcut_edit, self.assign_button, self.clear_button, self.default_button):
            widget.setEnabled(enabled)
        if action is None:
            self.target_label.setText("Pick a command above.")
            self.shortcut_edit.clear()
            return
        self.target_label.setText(f"Shortcut for <b>{action.text().replace('&', '')}</b>")
        self.shortcut_edit.blockSignals(True)
        self.shortcut_edit.setKeySequence(action.shortcut())
        self.shortcut_edit.blockSignals(False)
        self.default_button.setEnabled(action.shortcut() != _default_of(action))
        self.status.setText("")

    def _edit_changed(self, *_):
        action = self._current_action()
        if action is not None:
            self.status.setText("Press Assign to use this shortcut." if self.shortcut_edit.keySequence() != action.shortcut() else "")

    def _owner_of(self, sequence, except_action):
        for action in self.actions:
            if action is not except_action and shiboken_is_valid(action) and action.shortcut() == sequence:
                return action
        return None

    def _store(self, action, sequence):
        """Apply a shortcut to the live action and remember it (an empty one is saved as 'removed')."""
        action.setShortcut(sequence)
        key = "shortcuts/" + action_key(action)
        if sequence == _default_of(action):
            self.editor.settings.remove(key)
        else:
            self.editor.settings.setValue(key, sequence.toString(_PORTABLE) if not sequence.isEmpty() else CLEARED_SHORTCUT)
        self.editor.settings_write_queue.changed()
        self._refresh_row(action)

    def _assign(self):
        action = self._current_action()
        if action is None:
            return
        sequence = self.shortcut_edit.keySequence()
        if sequence.isEmpty():
            self.status.setText("Press the keys you want first, or use Remove to clear the shortcut.")
            return
        owner = self._owner_of(sequence, action)
        if owner is not None:
            answer = QMessageBox.question(
                self, "Shortcut already used",
                f"{sequence.toString(_NATIVE)} is used by “{owner.text().replace('&', '')}”.\n\n"
                f"Move it to “{action.text().replace('&', '')}”? The other command will have no shortcut.",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if answer != QMessageBox.Yes:
                self.status.setText("Nothing changed.")
                return
            self._store(owner, QKeySequence())
        self._store(action, sequence)
        self._load_current()
        self.status.setText(f"{sequence.toString(_NATIVE)} is now the shortcut for {action.text().replace('&', '')}.")

    def _remove(self):
        action = self._current_action()
        if action is None:
            return
        self._store(action, QKeySequence())
        self._load_current()
        self.status.setText(f"Removed the shortcut from {action.text().replace('&', '')}.")

    def _use_default(self):
        action = self._current_action()
        if action is None:
            return
        default = _default_of(action)
        owner = self._owner_of(default, action) if not default.isEmpty() else None
        if owner is not None:
            self._store(owner, QKeySequence())          # the default belongs to this command; the other one gives it up
        self._store(action, default)
        self._load_current()
        self.status.setText("Back to the default shortcut." + (f" {owner.text().replace('&', '')} lost it." if owner is not None else ""))

    def _reset_all(self):
        answer = QMessageBox.question(
            self, "Reset all shortcuts", "Put every command back to its default shortcut?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return
        for action in self.actions:
            if shiboken_is_valid(action):
                action.setShortcut(_default_of(action))
                self.editor.settings.remove("shortcuts/" + action_key(action))
                self._refresh_row(action)
        self.editor.settings_write_queue.changed()
        self._load_current()
        self.status.setText("All shortcuts are back to their defaults.")
