"""Settings > General > Animation Manager...: every animation in the app, one row each (2.17.0).

Each row: a switch (on/off), the length in ms (one cycle for a repeating effect), the curve, a **Play** button that shows the
animation on a small sample, and a **Reset** button for that row. "Reset all" puts every animation back to its default. All
changes are live and stored through ``app/animation_manager.py`` (only changed values are written).
"""
from __future__ import annotations

from PySide6.QtCore import QEasingCurve, Qt
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSpinBox, QVBoxLayout, QWidget,
)

from .. import animation_manager as am
from .. import motion
from ..ui.switch import ToggleSwitch


class AnimationManagerDialog(QDialog):
    def __init__(self, parent=None, manager=None):
        super().__init__(parent)
        self.manager = manager or am.get()
        self.setWindowTitle("Animation Manager")
        self.resize(820, 640)
        self._rows: dict[str, dict] = {}
        root = QVBoxLayout(self)
        intro = QLabel("Switch any animation off, or change how long it runs and how it moves. \"Animation duration\" in "
                       "Settings is the master: 0 there turns every animation off, and a transition with no length of its own "
                       "is never longer than it.")
        intro.setWordWrap(True)
        intro.setObjectName("mutedLabel")
        root.addWidget(intro)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        body = QWidget()
        self.grid = QGridLayout(body)
        self.grid.setContentsMargins(4, 4, 4, 4)
        self.grid.setHorizontalSpacing(10)
        self.grid.setVerticalSpacing(8)
        self.grid.setColumnStretch(0, 1)
        scroll.setWidget(body)
        root.addWidget(scroll, 1)
        self.sample = QFrame()
        self.sample.setFixedHeight(34)
        self.sample.setFrameShape(QFrame.StyledPanel)
        sample_layout = QHBoxLayout(self.sample)
        sample_layout.setContentsMargins(0, 0, 0, 0)
        self.sample_bar = QFrame(self.sample)
        self.sample_bar.setFixedSize(60, 24)
        self.sample_bar.setStyleSheet("background: palette(highlight); border-radius: 4px;")
        self.sample_bar.move(4, 4)
        root.addWidget(self.sample)
        buttons = QHBoxLayout()
        self.reset_all_button = QPushButton("Reset all")
        self.reset_all_button.clicked.connect(self._reset_all)
        self.close_button = QPushButton("Close")
        self.close_button.clicked.connect(self.accept)
        buttons.addWidget(self.reset_all_button)
        buttons.addStretch(1)
        buttons.addWidget(self.close_button)
        root.addLayout(buttons)
        self._build_rows()

    # ---- rows ---------------------------------------------------------------------------------
    def _build_rows(self):
        row = 0
        group = None
        for spec in am.specs():
            if spec.group != group:
                group = spec.group
                header = QLabel(f"<b>{group}</b>")
                self.grid.addWidget(header, row, 0, 1, 6)
                row += 1
            title = QLabel(spec.label)
            title.setToolTip(spec.description)
            switch = ToggleSwitch("")
            switch.setToolTip("On / off")
            spin = QSpinBox()
            spin.setRange(0, am.LOOP_MAX_MS if spec.loop else am.MAX_MS)
            spin.setSuffix(" ms" + (" per cycle" if spec.loop else ""))
            spin.setSingleStep(10)
            combo = QComboBox()
            for easing_id, (label, _curve) in am.EASINGS.items():
                combo.addItem(label, easing_id)
            play = QPushButton("Play")
            reset = QPushButton("Reset")
            for column, widget in enumerate((title, switch, spin, combo, play, reset)):
                self.grid.addWidget(widget, row, column)
            if spec.description:
                note = QLabel(spec.description)
                note.setObjectName("mutedLabel")
                note.setWordWrap(True)
                self.grid.addWidget(note, row + 1, 0, 1, 6)
            self._rows[spec.key] = {"switch": switch, "spin": spin, "combo": combo}
            switch.toggled.connect(lambda on, k=spec.key: self._enabled(k, on))
            spin.valueChanged.connect(lambda v, k=spec.key: self._length(k, v))
            combo.currentIndexChanged.connect(lambda _i, k=spec.key, c=combo: self._curve(k, c.currentData()))
            play.clicked.connect(lambda _c=False, k=spec.key: self.play(k))
            reset.clicked.connect(lambda _c=False, k=spec.key: self._reset(k))
            row += 2 if spec.description else 1
            self._refresh_row(spec.key)

    def _refresh_row(self, key):
        widgets = self._rows[key]
        for w in widgets.values():
            w.blockSignals(True)
        widgets["switch"].setChecked(self.manager.is_enabled(key))
        widgets["spin"].setValue(self.manager.effective_ms(key))
        widgets["combo"].setCurrentIndex(max(0, widgets["combo"].findData(self.manager.easing_id(key))))
        widgets["spin"].setEnabled(self.manager.is_enabled(key))
        widgets["combo"].setEnabled(self.manager.is_enabled(key))
        for w in widgets.values():
            w.blockSignals(False)

    # ---- edits --------------------------------------------------------------------------------
    def _enabled(self, key, on):
        self.manager.set_enabled(key, on)
        self._refresh_row(key)

    def _length(self, key, ms):
        self.manager.set_duration(key, ms)

    def _curve(self, key, easing_id):
        if easing_id:
            self.manager.set_easing(key, easing_id)

    def _reset(self, key):
        self.manager.reset(key)
        self._refresh_row(key)

    def _reset_all(self):
        self.manager.reset_all()
        for key in self._rows:
            self._refresh_row(key)

    # ---- preview ------------------------------------------------------------------------------
    def play(self, key):
        """Show the animation: a bar slides across the sample strip with this animation's length and curve."""
        spec = self.manager.spec(key)
        duration = self.manager.duration(key, settings=getattr(self.parent(), "settings", None))
        if spec is not None and spec.loop:
            duration = duration or 0
        bar, width = self.sample_bar, max(1, self.sample.width() - self.sample_bar.width() - 8)
        bar.move(4, 4)
        if duration == 0:
            bar.move(4 + width, 4)                      # off: it just jumps, which is what the app does too
            return None
        return motion.animate_value(self, 0.0, 1.0, duration, lambda f: bar.move(4 + int(width * f), 4),
                                    easing=self.manager.easing(key))
