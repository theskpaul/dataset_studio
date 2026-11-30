"""Plain-key navigation for the main window: Left / Right / Up / Down / Home / End / Page keys change the image.

These keys already mean something inside a text box, a list, a slider, a spin box or a combo box, so they
only navigate when the focus is on something that does not use them (a button, the picture, the empty
window). The Alt+Left / Alt+Right / Alt+Home / Alt+End menu shortcuts work everywhere. Escape in the
caption box hands the focus to the image strip, so the arrow keys work straight after typing.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QAbstractItemView, QAbstractScrollArea, QAbstractSlider, QAbstractSpinBox, QComboBox, QLineEdit, QTabBar, QTextEdit

# key -> (delta, edge) ; delta moves relative, edge jumps to first (False) / last (True)
_KEYS = {
    Qt.Key_Left: (-1, None), Qt.Key_Up: (-1, None), Qt.Key_PageUp: (-1, None),
    Qt.Key_Right: (1, None), Qt.Key_Down: (1, None), Qt.Key_PageDown: (1, None),
    Qt.Key_Home: (0, False), Qt.Key_End: (0, True),
}
_OWN_KEYS = (QTextEdit, QLineEdit, QAbstractSpinBox, QComboBox, QAbstractSlider, QAbstractItemView, QTabBar)


def uses_arrow_keys(widget) -> bool:
    """True when ``widget`` handles the navigation keys itself."""
    return isinstance(widget, _OWN_KEYS) or (isinstance(widget, QAbstractScrollArea) and widget.isVisible() and widget.hasFocus())


def navigation_for(event, focus_widget):
    """``(delta, edge)`` for a plain navigation key press, or ``None`` when it is not ours."""
    if event.modifiers() not in (Qt.NoModifier, Qt.KeypadModifier):
        return None
    step = _KEYS.get(event.key())
    if step is None or uses_arrow_keys(focus_widget):
        return None
    return step
