"""Every drop-down list opens as the same menu as "Dataset Tools" (2.14.20).

Reported: the drop-down lists of the combo boxes (Filter, Upscaling, Colour scheme, the AI model list ...) looked nothing like the
"Dataset Tools" menu: plain lists, no padding, no rounded panel. A combo box popup is a list view; a menu is a menu, and no amount of
styling makes the first look like the second on every style. So the combo box simply opens a real ``QMenu`` instead: the same
frame, shadow, padding, hover highlight, icon gap (``menu_style``) and rounded corners as every other menu, on every style and
theme, with a radio mark on the current choice.

Hooked into the application event filter (``handle_event``), so every combo box in the main window and in every dialog is covered
without touching the dialog code. Left alone: editable combo boxes, font combo boxes and combo boxes with the ``dsNativePopup``
property (their popup needs a list view). The combo box itself is unchanged: same value, same signals (``currentIndexChanged``,
``activated``, ``textActivated``), same keyboard (Space, F4, Alt+Down open it; arrows and the wheel change it as before).
"""
from __future__ import annotations

import time

from PySide6.QtCore import QEvent, QPoint, Qt, QTimer
from PySide6.QtGui import QActionGroup
from PySide6.QtWidgets import QApplication, QComboBox, QFontComboBox, QMenu
from shiboken6 import isValid as shiboken_is_valid

_CLOSED_AT = "_dsComboMenuClosedAt"
_OPEN = "_dsComboMenuOpen"
REOPEN_GUARD_S = 0.25          # the click that closes the menu must not open it again
KEYS_THAT_OPEN = (Qt.Key_F4, Qt.Key_Space)


def eligible(combo) -> bool:
    return (isinstance(combo, QComboBox) and shiboken_is_valid(combo) and not isinstance(combo, QFontComboBox)
            and not combo.isEditable() and combo.isEnabled() and combo.count() > 0
            and not combo.property("dsNativePopup"))


def wants_to_open(obj, event) -> bool:
    """True for the events that open a combo box's popup on every style: left press, Space, F4, Alt+Down/Up."""
    if not eligible(obj):
        return False
    kind = event.type()
    if kind == QEvent.MouseButtonPress:
        return event.button() == Qt.LeftButton
    if kind == QEvent.KeyPress:
        key, mods = event.key(), event.modifiers()
        if key in KEYS_THAT_OPEN and not (mods & (Qt.ControlModifier | Qt.MetaModifier)):
            return True
        return key in (Qt.Key_Down, Qt.Key_Up) and bool(mods & Qt.AltModifier)
    return False


def build_menu(combo, parent=None) -> QMenu:
    """One action per item (text, icon, tooltip, enabled state), the current one marked. ``action.data()`` is the item's row."""
    menu = QMenu(parent or combo)
    group = QActionGroup(menu)
    group.setExclusive(True)
    model, root = combo.model(), combo.rootModelIndex()
    current = combo.currentIndex()
    for row in range(combo.count()):
        index = model.index(row, combo.modelColumn(), root)
        flags = model.flags(index)
        text = combo.itemText(row)
        if text == "" and not combo.itemIcon(row).isNull():
            text = " "
        action = menu.addAction(combo.itemIcon(row), text)
        action.setData(row)
        action.setCheckable(True)
        action.setChecked(row == current)
        action.setEnabled(bool(flags & Qt.ItemIsEnabled))
        tip = combo.itemData(row, Qt.ToolTipRole)
        if tip:
            action.setToolTip(str(tip))
        group.addAction(action)
    menu.setMinimumWidth(combo.width())
    return menu


def _position(combo, menu) -> QPoint:
    """Under the combo box, left edges together; above it when there is no room below."""
    below = combo.mapToGlobal(QPoint(0, combo.height()))
    screen = combo.screen() or QApplication.primaryScreen()
    height = menu.sizeHint().height()
    if screen is not None:
        area = screen.availableGeometry()
        if below.y() + height > area.bottom() and combo.mapToGlobal(QPoint(0, 0)).y() - height >= area.top():
            return QPoint(below.x(), combo.mapToGlobal(QPoint(0, 0)).y() - height)
        below.setX(max(area.left(), min(below.x(), area.right() - menu.sizeHint().width())))
    return below


def _run(menu, pos):
    """Show the menu and wait for the choice (a seam the tests replace)."""
    return menu.exec(pos)


def open_menu(combo) -> bool:
    """Show the menu for ``combo`` and apply the choice. Returns True when the user chose an entry."""
    if not eligible(combo) or combo.property(_OPEN):
        return False
    if time.monotonic() - float(combo.property(_CLOSED_AT) or 0.0) < REOPEN_GUARD_S:
        return False
    menu = build_menu(combo)
    combo.setProperty(_OPEN, True)
    try:
        chosen = _run(menu, _position(combo, menu))
    finally:
        if shiboken_is_valid(combo):
            combo.setProperty(_OPEN, False)
            combo.setProperty(_CLOSED_AT, time.monotonic())
    if chosen is None or not shiboken_is_valid(combo):
        menu.deleteLater()
        return False
    row = chosen.data()
    menu.deleteLater()
    if not isinstance(row, int) or not 0 <= row < combo.count():
        return False
    combo.setCurrentIndex(row)
    combo.activated.emit(row)                       # the same signals a native popup sends
    combo.textActivated.emit(combo.itemText(row))
    combo.setFocus(Qt.PopupFocusReason)
    return True


def handle_event(obj, event) -> bool:
    """Application event filter hook: True = the event opened the menu and must not reach the combo box."""
    if not wants_to_open(obj, event):
        return False
    QTimer.singleShot(0, lambda c=obj: open_menu(c) if shiboken_is_valid(c) else None)       # never block inside the event filter
    return True
