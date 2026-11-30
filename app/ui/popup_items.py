"""One hover look for drop-down lists (2.14.17).

Menus highlight the item under the mouse (accent tint and a thin accent outline); the drop-down list of a combo box did not, or
only with a faint grey. ``PopupItemDelegate`` paints the same highlight in a combo box's list, for the hovered item and for the
keyboard-selected one. It is put on a combo box's list view the first time that view is shown (``apply``, called from the
application event filter), so every combo box in the app and in every dialog gets it without any change to the dialog code.

Colours come from the palette (``Highlight``), so themes, colour schemes, accent settings and the light/dark switch work.
"""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPalette, QPen
from PySide6.QtWidgets import QApplication, QListView, QStyle, QStyledItemDelegate, QStyleOptionViewItem
from shiboken6 import isValid as shiboken_is_valid

_PROPERTY = "_dsPopupItems"
HOVER_FILL, SELECTED_FILL, OUTLINE = 0.22, 0.32, 0.85


class PopupItemDelegate(QStyledItemDelegate):
    def __init__(self, radius=lambda: 4, parent=None):
        super().__init__(parent)
        self._radius = radius

    def radius(self) -> float:
        try:
            return float(max(0, min(10, int(self._radius()))))
        except (TypeError, ValueError):
            return 4.0

    def paint(self, painter, option, index):
        state = option.state
        highlighted = bool(state & (QStyle.State_MouseOver | QStyle.State_Selected)) and bool(state & QStyle.State_Enabled)
        if highlighted:
            accent = QApplication.palette().color(QPalette.Active, QPalette.Highlight)
            fill = QColor(accent)
            fill.setAlphaF(SELECTED_FILL if state & QStyle.State_Selected else HOVER_FILL)
            edge = QColor(accent)
            edge.setAlphaF(OUTLINE)
            painter.save()
            painter.setRenderHint(QPainter.Antialiasing, True)
            painter.setBrush(fill)
            painter.setPen(QPen(edge, 1))
            radius = self.radius()
            painter.drawRoundedRect(QRectF(option.rect).adjusted(2.5, 1.5, -2.5, -1.5), radius, radius)
            painter.restore()
        plain = QStyleOptionViewItem(option)
        self.initStyleOption(plain, index)
        plain.state &= ~(QStyle.State_MouseOver | QStyle.State_Selected)      # the style must not draw its own highlight too
        plain.backgroundBrush = Qt.NoBrush
        super().paint(painter, plain, index)


def apply(widget, radius=lambda: 4) -> bool:
    """Give a combo box's drop-down list the hover highlight (once). Cheap to call on every Show."""
    if not isinstance(widget, QListView) or not shiboken_is_valid(widget) or widget.property(_PROPERTY):
        return False
    if widget.metaObject().className() != "QComboBoxListView":
        return False
    if not type(widget.itemDelegate()).__module__.startswith("PySide6"):      # a delegate written in this app is left alone
        return False
    widget.setItemDelegate(PopupItemDelegate(radius, widget))
    widget.setMouseTracking(True)
    widget.viewport().setAttribute(Qt.WA_Hover, True)
    widget.setProperty(_PROPERTY, True)
    return True
