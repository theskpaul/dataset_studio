"""Final flush: three steps (summary window, typed word, last "Flush now"), then the app closes and removes its traces."""
from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QInputDialog, QLabel, QMessageBox, QVBoxLayout,
)

from .. import flush
from ..core import APP_DATA_DIR
from .. import diagnostics

CONFIRM_WORD = "FLUSH"


class FlushSummaryDialog(QDialog):
    """Step 1: what will go, how much, one tick box per group (the dataset folders are off by default)."""

    def __init__(self, entries, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Final flush — what will be removed")
        self.entries = entries
        self.boxes = {}
        root = QVBoxLayout(self)
        intro = QLabel("This removes what Dataset Studio saved about itself, then closes the app without saving anything again. "
                       "Your images and captions are never touched, and the downloaded AI models are kept.")
        intro.setWordWrap(True)
        root.addWidget(intro)
        for entry in entries:
            box = QCheckBox(f"{entry.label} — {len(entry.paths)} item(s), {flush.human(entry.size)}")
            box.setChecked(entry.default_on and bool(entry.paths))
            box.setEnabled(bool(entry.paths))
            box.setToolTip(entry.detail)
            root.addWidget(box)
            note = QLabel(entry.detail)
            note.setWordWrap(True)
            note.setObjectName("mutedLabel")
            root.addWidget(note)
            self.boxes[entry.key] = box
        buttons = QDialogButtonBox()
        self.continue_button = buttons.addButton("Continue…", QDialogButtonBox.AcceptRole)
        buttons.addButton(QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def selected(self) -> set:
        return {key for key, box in self.boxes.items() if box.isChecked()}


def ask_summary(parent, entries):
    dialog = FlushSummaryDialog(entries, parent)
    if dialog.exec() != QDialog.Accepted:
        return None
    return dialog.selected() or None


def ask_word(parent):
    text, ok = QInputDialog.getText(parent, "Final flush — type to confirm", f"Type {CONFIRM_WORD} (capitals) to go on:")
    return bool(ok) and text.strip() == CONFIRM_WORD


def ask_final(parent):
    box = QMessageBox(QMessageBox.Warning, "Final flush — last step",
                      "Dataset Studio will now close and remove what you selected. This cannot be undone.", QMessageBox.NoButton, parent)
    go = box.addButton("Flush now", QMessageBox.DestructiveRole)
    cancel = box.addButton(QMessageBox.Cancel)
    box.setDefaultButton(cancel)
    box.exec()
    return box.clickedButton() is go


def run_flush_flow(editor, summary=ask_summary, word=ask_word, final=ask_final) -> bool:
    """The three confirmations. Returns True when the app was told to close and flush. The steps can be replaced in tests."""
    settings_file = editor.settings.fileName()
    entries = flush.plan(editor.settings, settings_file, APP_DATA_DIR, diagnostics.log_dir(), getattr(editor, "directory", None))
    selected = summary(editor, entries)
    if not selected or not word(editor) or not final(editor):
        return False
    editor._pending_flush = {"entries": entries, "selected": set(selected), "settings_file": settings_file,
                             "app_data_dir": str(APP_DATA_DIR), "log_dir": str(diagnostics.log_dir())}
    editor.settings.discard()          # nothing is written back, not even by closeEvent
    diagnostics.disable()              # the log file is about to be removed: stop writing to it
    editor.close()
    return True
