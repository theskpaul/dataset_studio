from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPalette, QPen
from PySide6.QtWidgets import QApplication, QFrame

from ....color_scheme import app_color


class DirectoryCard(QFrame):
    """Clickable horizontal directory card with native-feeling hover/press feedback."""
    clicked = Signal(object)                      # plain click: open the folder
    modifier_clicked = Signal(object, object)     # Ctrl/Shift click: (path, modifiers) - select, do not open
    context_requested = Signal(object)

    def __init__(self, path: Path, parent=None):
        super().__init__(parent)
        self.path = Path(path)
        self._hovered = False
        self._pressed = False
        self._selected = False
        self._rejected = False
        self.setObjectName("directoryCard")
        self.setFrameShape(QFrame.StyledPanel)
        self.setFixedSize(250, 118)
        self.setToolTip(str(self.path))
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover, True)
        self.setMouseTracking(True)

    @property
    def selected(self) -> bool:
        return self._selected

    @property
    def rejected(self) -> bool:
        return self._rejected

    def set_selected(self, value: bool):
        if bool(value) != self._selected:
            self._selected = bool(value)
            self.update()

    def set_rejected(self, value: bool):
        if bool(value) != self._rejected:
            self._rejected = bool(value)
            self.setToolTip(str(self.path) + ("\nRejected: left out of the exported dataset" if self._rejected else ""))
            self.update()

    def enterEvent(self, event):
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hovered = False
        self._pressed = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._pressed = True
            self.update()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        was_pressed = self._pressed
        self._pressed = False
        self.update()
        if was_pressed and event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()):
            modifiers = event.modifiers()
            if modifiers & (Qt.ControlModifier | Qt.ShiftModifier):
                self.modifier_clicked.emit(self.path, modifiers)
            else:
                self.clicked.emit(self.path)
        super().mouseReleaseEvent(event)

    def contextMenuEvent(self, event):
        self.context_requested.emit(self.path)
        event.accept()

    def paintEvent(self, event):
        # Use the active palette rather than hard-coded colors so hover/pressed
        # feedback follows the user's current Qt/KDE theme.
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = self.rect().adjusted(0, 0, -1, -1)
        palette = self.palette()
        if self._pressed:
            fill = palette.color(QPalette.Active, QPalette.Highlight)
            fill.setAlpha(48)
            border = palette.color(QPalette.Active, QPalette.Highlight)
        elif self._hovered:
            fill = palette.color(QPalette.Active, QPalette.Highlight)
            fill.setAlpha(24)
            border = palette.color(QPalette.Active, QPalette.Highlight)
        else:
            fill = palette.color(QPalette.Active, QPalette.Base)
            border = palette.color(QPalette.Active, QPalette.Mid)
        danger = app_color(QApplication.instance(), "danger", "#eb4646")
        width = 1
        if self._rejected:
            tint = QColor(danger)
            tint.setAlpha(46)
            fill = self._over(fill, tint)
            border = danger
        if self._selected:
            tint = QColor(palette.color(QPalette.Active, QPalette.Highlight))
            tint.setAlpha(60)
            fill = self._over(fill, tint)
            border = palette.color(QPalette.Active, QPalette.Highlight)
            width = 2
        painter.setPen(QPen(border, width))
        painter.setBrush(fill)
        painter.drawRoundedRect(rect.adjusted(width // 2, width // 2, -(width // 2), -(width // 2)), 6, 6)
        if self._rejected:
            font = QFont(self.font())
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(danger)
            painter.drawText(rect.adjusted(8, 4, -10, -6), Qt.AlignRight | Qt.AlignBottom, "Rejected")

    @staticmethod
    def _over(base, tint):
        """``tint`` painted over ``base`` (both with their alpha) as one opaque colour."""
        a = tint.alphaF()
        return QColor.fromRgbF(base.redF() * (1 - a) + tint.redF() * a, base.greenF() * (1 - a) + tint.greenF() * a,
                               base.blueF() * (1 - a) + tint.blueF() * a)
