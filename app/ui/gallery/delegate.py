"""The picture strip's cell (2.15.0): a rounded card with an even border, the picture, and one tidy caption line.

Before, the strip let the widget style draw each cell. That gave three problems: a wide empty margin around every cell, a
hover highlight with square (pointy) corners that did not follow the Rounded corners setting, and captions that wrapped
into one, two or three lines, so some cells had too much space and others too little.

Now every cell is the same size and drawn the same way:

* a card with the Rounded corners radius of the Appearance page (one source: the ``ds_corner_radius`` application property),
* a fixed inner padding, the picture centred in its own box, the name on exactly one line below it (middle-elided; the
  full name is in the tooltip),
* hover and selection in the accent colour, taken from the palette so light/dark, accents and colour schemes follow,
* the hover glow fades in and out (``app.motion`` duration; 0 in Settings means no fade).
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QModelIndex, QRectF, QRect, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPainterPath, QPalette, QPen
from PySide6.QtWidgets import QApplication, QStyle, QStyledItemDelegate
from shiboken6 import isValid as shiboken_is_valid

from ..rounded import image_radius, rounded_path

CELL_W, CELL_H = 112, 124          # one size for every cell
PAD = 5                            # the same space on all four sides inside the card
CAPTION_H = 18
GAP = 4                            # between the picture box and the caption
FADE_MS = 140                      # hover glow, full fade


def _app_radius() -> int:
    app = QApplication.instance()
    try:
        return int(app.property("ds_corner_radius") if app is not None else 4)
    except (TypeError, ValueError):
        return 4


class ThumbnailDelegate(QStyledItemDelegate):
    def __init__(self, parent=None, radius=None, duration=None):
        self._view = None                        # set before Qt can call eventFilter
        self._levels: dict[int, float] = {}
        self._hover_row = -1
        super().__init__(parent)
        self._radius = radius or _app_radius
        self._duration = duration or (lambda: FADE_MS)
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._step)

    # ---- geometry -----------------------------------------------------------------------------------------------
    def sizeHint(self, option, index):
        return QSize(CELL_W, CELL_H)

    @staticmethod
    def picture_box(card: QRect) -> QRect:
        return QRect(card.x() + PAD, card.y() + PAD, card.width() - 2 * PAD, card.height() - 2 * PAD - CAPTION_H - GAP)

    @staticmethod
    def caption_box(card: QRect) -> QRect:
        return QRect(card.x() + PAD, card.bottom() - PAD - CAPTION_H + 1, card.width() - 2 * PAD, CAPTION_H)

    def corner_radius(self) -> float:
        try:
            return float(max(2, min(14, int(self._radius()) + 3)))
        except (TypeError, ValueError):
            return 6.0

    # ---- hover fade ---------------------------------------------------------------------------------------------
    def attach(self, view):
        """Track the mouse over ``view`` so the hovered cell can glow. Call once, after ``setItemDelegate``."""
        self._view = view
        view.setMouseTracking(True)
        view.viewport().setAttribute(Qt.WA_Hover, True)
        view.viewport().installEventFilter(self)
        model = view.model()
        if model is not None:
            model.modelReset.connect(self._forget)
            model.layoutChanged.connect(self._forget)

    def _forget(self, *_args):
        self._levels.clear()
        self._hover_row = -1
        self._timer.stop()

    def eventFilter(self, obj, event):
        view = getattr(self, "_view", None)
        if view is not None and shiboken_is_valid(view) and obj is view.viewport():
            kind = event.type()
            if kind == QEvent.MouseMove:
                index = view.indexAt(event.position().toPoint())
                self._set_hover(index.row() if index.isValid() else -1)
            elif kind in (QEvent.Leave, QEvent.HoverLeave):
                self._set_hover(-1)
        return False

    def _set_hover(self, row: int):
        if row == self._hover_row:
            return
        previous, self._hover_row = self._hover_row, row
        if int(self._duration() or 0) <= 0:                       # motion off: no fade
            for r in (previous, row):
                if r >= 0:
                    self._levels[r] = 1.0 if r == row else 0.0
                    self._update_row(r)
            return
        for r in (previous, row):
            if r >= 0:
                self._levels.setdefault(r, 1.0 if r == previous else 0.0)
        if not self._timer.isActive():
            self._timer.start()

    def _step(self):
        duration = max(1, int(self._duration() or FADE_MS))
        delta = self._timer.interval() / duration
        busy = False
        for row in list(self._levels):
            level = self._levels[row]
            target = 1.0 if row == self._hover_row else 0.0
            if level < target:
                level = min(target, level + delta)
            elif level > target:
                level = max(target, level - delta)
            self._levels[row] = level
            self._update_row(row)
            if level == target:
                if target == 0.0:
                    del self._levels[row]
            else:
                busy = True
        if not busy:
            self._timer.stop()

    def _update_row(self, row: int):
        view = self._view
        model = view.model() if view is not None and shiboken_is_valid(view) else None
        if model is None or not 0 <= row < model.rowCount():
            return
        view.viewport().update(view.visualRect(model.index(row, 0)).adjusted(-2, -2, 2, 2))

    def hover_level(self, row: int) -> float:
        return self._levels.get(row, 1.0 if row == self._hover_row and int(self._duration() or 0) <= 0 else 0.0)

    # ---- painting -----------------------------------------------------------------------------------------------
    def paint(self, painter, option, index: QModelIndex):
        painter.save()
        try:
            self._paint(painter, option, index)
        finally:
            painter.restore()

    def _paint(self, painter, option, index):
        palette = option.palette
        selected = bool(option.state & QStyle.State_Selected)
        focused = bool(option.state & QStyle.State_HasFocus) and bool(option.state & QStyle.State_Active)
        level = self.hover_level(index.row())
        accent = palette.color(QPalette.Active, QPalette.Highlight)
        base = palette.color(QPalette.Base)
        text_color = palette.color(QPalette.Text)
        radius = self.corner_radius()

        card = option.rect
        shape = QRectF(card).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)

        # card: a faint raised tone, then the hover / selection glow in the accent
        tone = QColor(base)
        tone = QColor(*(round(tone.red() + (text_color.red() - tone.red()) * 0.05),
                        round(tone.green() + (text_color.green() - tone.green()) * 0.05),
                        round(tone.blue() + (text_color.blue() - tone.blue()) * 0.05)))
        painter.setPen(Qt.NoPen)
        painter.setBrush(tone)
        painter.drawRoundedRect(shape, radius, radius)
        glow = 0.30 if selected else 0.13 * level
        if glow > 0:
            fill = QColor(accent)
            fill.setAlphaF(min(1.0, glow))
            painter.setBrush(fill)
            painter.drawRoundedRect(shape, radius, radius)
        edge_strength = 1.0 if selected else 0.55 * level
        if edge_strength > 0 or focused:
            edge = QColor(accent)
            edge.setAlphaF(edge_strength if edge_strength > 0 else 0.6)
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(edge, 1.6 if selected else 1.0))
            painter.drawRoundedRect(shape, radius, radius)

        # picture, centred in its own box, with softly rounded corners
        box = self.picture_box(card)
        icon = index.data(Qt.DecorationRole)
        if icon is not None and hasattr(icon, "isNull") and not icon.isNull():
            pixmap = icon.pixmap(box.size())
            ratio = pixmap.devicePixelRatio() or 1.0
            w, h = round(pixmap.width() / ratio), round(pixmap.height() / ratio)
            if w > box.width() or h > box.height():
                scaled = pixmap.scaled(box.size() * ratio, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                scaled.setDevicePixelRatio(ratio)
                pixmap, w, h = scaled, round(scaled.width() / ratio), round(scaled.height() / ratio)
            target = QRect(box.x() + (box.width() - w) // 2, box.y() + (box.height() - h) // 2, w, h)
            curve = image_radius(1)                               # Appearance > Round pictures too (0 = square)
            if curve > 0:
                painter.save()
                painter.setClipPath(rounded_path(target, curve))
                painter.drawPixmap(target, pixmap)
                painter.restore()
            else:
                painter.drawPixmap(target, pixmap)

        # caption: exactly one line, middle-elided
        name = str(index.data(Qt.DisplayRole) or "")
        caption = self.caption_box(card)
        font = option.font
        metrics = QFontMetrics(font)
        painter.setFont(font)
        painter.setPen(text_color)
        painter.drawText(caption, Qt.AlignCenter | Qt.TextSingleLine, metrics.elidedText(name, Qt.ElideMiddle, caption.width()))
