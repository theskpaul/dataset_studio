"""A little more room between a menu item's icon and its text.

Menus keep the look of the active style (no style sheet). A thin ``QProxyStyle`` on each menu only makes the icon column a few
pixels wider (``maxIconWidth``), both when the item is measured and when it is drawn, so the text moves right and the icon never
touches it. Works the same on Breeze and Fusion. Menus without icons are not changed.
"""
from __future__ import annotations

from PySide6.QtWidgets import QMenu, QProxyStyle, QStyle, QStyleOptionMenuItem
from shiboken6 import isValid as shiboken_is_valid

ARROW_ROOM = 18                  # extra width for an item with a sub-menu: the arrow never touches the text (2.14.20)
GAP = 8                          # extra pixels in the icon column (about 4 px more between icon and text)
_PROPERTY = "_dsMenuGap"


class MenuGapStyle(QProxyStyle):
    def __init__(self, base_name: str = ""):
        super().__init__(base_name or None)

    @staticmethod
    def _widened(option):
        if isinstance(option, QStyleOptionMenuItem) and option.maxIconWidth > 0 and option.menuItemType != QStyleOptionMenuItem.Separator:
            copy = QStyleOptionMenuItem(option)
            copy.maxIconWidth = option.maxIconWidth + GAP
            return copy
        return option

    def sizeFromContents(self, contents_type, option, size, widget=None):
        if contents_type == QStyle.CT_MenuItem:
            plain = super().sizeFromContents(contents_type, option, size, widget)
            widened = super().sizeFromContents(contents_type, self._widened(option), size, widget)
            result = widened
            # Breeze reserved the arrow's room from the unwidened row but drew the text further right, so the arrow of the
            # widest sub-menu item ("Captions and Export") was drawn over the end of its text. Make every row at least as wide
            # as the plain row plus the extra icon gap, and sub-menu rows a little more.
            if isinstance(option, QStyleOptionMenuItem) and option.menuItemType == QStyleOptionMenuItem.SubMenu:
                result.setWidth(max(widened.width(), plain.width() + GAP) + ARROW_ROOM)
            return result
        return super().sizeFromContents(contents_type, option, size, widget)

    def drawControl(self, element, option, painter, widget=None):
        if element == QStyle.CE_MenuItem:
            option = self._widened(option)
        super().drawControl(element, option, painter, widget)


_styles = {}                     # one proxy per base style name; kept alive here (Qt does not own a widget's style)


def apply(widget, base_name: str = "") -> bool:
    """Give ``widget`` the gap style if it is a menu that does not have it yet. Cheap to call on every Show.

    ``base_name``: the application style's real name (with an application style sheet set, ``widget.style().objectName()`` is empty).
    """
    if not isinstance(widget, QMenu) or not shiboken_is_valid(widget) or widget.property(_PROPERTY):
        return False
    base = (widget.style().objectName() or base_name or "").lower()
    style = _styles.get(base)
    if style is None:
        style = _styles[base] = MenuGapStyle(base if base else "")
    widget.setStyle(style)
    widget.setProperty(_PROPERTY, True)
    return True
