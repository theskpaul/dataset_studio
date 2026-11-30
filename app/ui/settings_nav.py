"""The category list on the left of the Settings window (2.14.16).

``CategoryList`` is still a ``QListWidget`` (keyboard, ``currentRow``, ``currentItem().text()`` work as before). Only the painting
is new:

* a rounded panel behind the list, the same look as the app's cards (``palette(base)`` fill, ``palette(mid)`` outline, the
  corner radius from Settings > Appearance),
* one icon for each category, drawn here with ``QPainter`` (no icon files, so it looks the same on every desktop and theme),
  inside a small rounded badge,
* a title and a short grey line under it,
* the selected row is filled with the accent colour (``palette(highlight)``), so it follows the accent setting, the colour
  schemes and the light/dark switch; the other icons use the accent colour too, nudged lighter or darker when it would be hard
  to read on the panel (the default dark red on a dark theme, for instance),
* hover and keyboard-focus states.

Nothing here has a hard-coded colour except the contrast nudge, and nothing reads a setting: the corner radius comes from a
callable given by the Settings window, so a change in Appearance shows up on the next paint.
"""
from __future__ import annotations

import math

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPalette, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QApplication, QFrame, QListWidget, QListWidgetItem, QStyle, QStyledItemDelegate

SUBTITLE_ROLE = Qt.UserRole + 1
ICON_ROLE = Qt.UserRole + 2

LIST_WIDTH = 196
ROW_HEIGHT = 46
PANEL_PAD = 6           # between the panel edge and the rows
BADGE = 30              # the rounded square behind the icon
ICON = 18               # the drawn icon inside the badge
MIN_CONTRAST = 3.0      # WCAG ratio for graphics; the accent icon is nudged until it reaches this on the panel


# ---- colour helpers -------------------------------------------------------------------------------
def _channel(value: float) -> float:
    return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4


def luminance(color: QColor) -> float:
    return 0.2126 * _channel(color.redF()) + 0.7152 * _channel(color.greenF()) + 0.0722 * _channel(color.blueF())


def contrast(a: QColor, b: QColor) -> float:
    la, lb = luminance(a), luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def readable_accent(accent: QColor, background: QColor, minimum: float = MIN_CONTRAST) -> QColor:
    """``accent`` itself when it is easy to see on ``background``; otherwise the same hue made lighter (dark panel) or darker
    (light panel) in small steps until the contrast ratio reaches ``minimum``. The background is taken as opaque."""
    color, bg = QColor(accent), QColor(background)
    color.setAlpha(255)
    bg.setAlpha(255)
    if contrast(color, bg) >= minimum:
        return color
    lighter = luminance(bg) < 0.4
    for step in range(1, 21):
        trial = color.lighter(100 + step * 12) if lighter else color.darker(100 + step * 12)
        if contrast(trial, bg) >= minimum:
            return trial
    return QColor("white") if lighter else QColor("black")


def mix(a: QColor, b: QColor, amount: float) -> QColor:
    """``amount`` of ``b`` over ``a`` (0 = a, 1 = b), alpha taken from ``a``."""
    amount = max(0.0, min(1.0, amount))
    out = QColor()
    out.setRgbF(a.redF() + (b.redF() - a.redF()) * amount, a.greenF() + (b.greenF() - a.greenF()) * amount,
                a.blueF() + (b.blueF() - a.blueF()) * amount, a.alphaF())
    return out


# ---- the icons, drawn on a 24 x 24 grid ------------------------------------------------------------
def _gear(p: QPainter) -> None:
    path = QPainterPath()
    teeth, outer, inner = 8, 10.0, 7.6
    first = True
    for i in range(teeth * 2):
        angle = math.pi * i / teeth - math.pi / 2
        half = math.pi / (teeth * 2) * 0.62
        radius = outer if i % 2 == 0 else inner
        for sign in (-1, 1):
            point = QPointF(12 + radius * math.cos(angle + sign * half), 12 + radius * math.sin(angle + sign * half))
            if first:
                path.moveTo(point)
                first = False
            else:
                path.lineTo(point)
    path.closeSubpath()
    hole = QPainterPath()
    hole.addEllipse(QPointF(12, 12), 3.4, 3.4)
    p.drawPath(path.subtracted(hole))


def _pencil(p: QPainter) -> None:
    body = QPolygonF([QPointF(4, 20), QPointF(5, 15), QPointF(16, 4), QPointF(20, 8), QPointF(9, 19)])
    p.drawPolygon(body)
    p.drawLine(QPointF(13.5, 6.5), QPointF(17.5, 10.5))
    p.drawLine(QPointF(4, 20), QPointF(9, 19))
    p.drawLine(QPointF(5, 15), QPointF(9, 19))


def _palette(p: QPainter) -> None:
    path = QPainterPath()
    path.moveTo(12, 3)
    path.cubicTo(5.5, 3, 2.5, 8, 3.5, 13)
    path.cubicTo(4.5, 18.5, 9, 21, 12.5, 21)
    path.cubicTo(14.6, 21, 14.6, 18.6, 13.4, 17.4)
    path.cubicTo(12.2, 16.2, 13, 14.6, 15, 14.6)
    path.lineTo(17.5, 14.6)
    path.cubicTo(20, 14.6, 21.5, 12.8, 21, 10.2)
    path.cubicTo(20.2, 5.8, 16.6, 3, 12, 3)
    p.drawPath(path)
    brush, pen = p.brush(), p.pen()
    p.setBrush(pen.color())
    p.setPen(Qt.NoPen)
    for x, y in ((7.6, 11.4), (9.4, 7.4), (14.2, 7.0)):
        p.drawEllipse(QPointF(x, y), 1.35, 1.35)
    p.setBrush(brush)
    p.setPen(pen)


def _image_ai(p: QPainter) -> None:
    p.drawRoundedRect(QRectF(3, 5, 16, 14), 2.2, 2.2)
    p.drawPolyline(QPolygonF([QPointF(3.6, 16.6), QPointF(8.2, 11.4), QPointF(11.6, 15), QPointF(14, 12.6), QPointF(18.4, 17.4)]))
    brush, pen = p.brush(), p.pen()
    p.setBrush(pen.color())
    p.setPen(Qt.NoPen)
    p.drawEllipse(QPointF(7.4, 9.2), 1.35, 1.35)
    star = QPolygonF()
    for i in range(8):                                  # four-point sparkle in the top right corner
        angle = math.pi * i / 4 - math.pi / 2
        radius = 4.1 if i % 2 == 0 else 1.2
        star.append(QPointF(19.2 + radius * math.cos(angle), 5.2 + radius * math.sin(angle)))
    p.drawPolygon(star)
    p.setBrush(brush)
    p.setPen(pen)


def _sliders(p: QPainter) -> None:
    brush, pen = p.brush(), p.pen()
    for y, x in ((6.5, 15), (12, 8), (17.5, 13)):
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawLine(QPointF(3.5, y), QPointF(20.5, y))
        p.setBrush(brush if brush.style() != Qt.NoBrush else pen.color())
        p.setPen(QPen(pen.color(), pen.widthF()))
        p.drawEllipse(QPointF(x, y), 2.4, 2.4)
    p.setBrush(brush)
    p.setPen(pen)


def _flask(p: QPainter) -> None:
    path = QPainterPath()
    path.moveTo(9.5, 3.5)
    path.lineTo(9.5, 10)
    path.lineTo(4.2, 18.4)
    path.cubicTo(3.4, 19.8, 4.2, 21, 5.8, 21)
    path.lineTo(18.2, 21)
    path.cubicTo(19.8, 21, 20.6, 19.8, 19.8, 18.4)
    path.lineTo(14.5, 10)
    path.lineTo(14.5, 3.5)
    p.drawPath(path)
    p.drawLine(QPointF(8, 3.5), QPointF(16, 3.5))
    p.drawLine(QPointF(7.4, 15), QPointF(16.6, 15))


ICON_PAINTERS = {"general": _gear, "editor": _pencil, "appearance": _palette, "images": _image_ai,
                 "advanced": _sliders, "experiments": _flask}


def draw_icon(name: str, color: QColor, size: int = ICON, ratio: float = 1.0) -> QPixmap:
    """A ``size`` x ``size`` pixmap (``ratio`` = device pixel ratio) with the named icon drawn as an outline in ``color``."""
    pix = QPixmap(int(size * ratio), int(size * ratio))
    pix.setDevicePixelRatio(ratio)
    pix.fill(Qt.transparent)
    painter = QPainter(pix)
    try:
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.scale(size / 24.0, size / 24.0)
        pen = QPen(color, 1.9)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter_fn = ICON_PAINTERS.get(name)
        if painter_fn is not None:
            painter_fn(painter)
    finally:
        painter.end()
    return pix


# ---- the delegate ---------------------------------------------------------------------------------
class CategoryDelegate(QStyledItemDelegate):
    def __init__(self, radius=lambda: 4, parent=None):
        super().__init__(parent)
        self._radius = radius

    def radius(self) -> float:
        try:
            return float(max(0, int(self._radius())))
        except (TypeError, ValueError):
            return 4.0

    @staticmethod
    def _extra(index):
        """Room above the first row and below the last one: the panel padding (no viewport margin, so the panel can be painted on the viewport)."""
        count = index.model().rowCount() if index.model() is not None else 0
        return (PANEL_PAD if index.row() == 0 else 0), (PANEL_PAD if index.row() == count - 1 else 0)

    def sizeHint(self, option, index):
        top, bottom = self._extra(index)
        height = max(ROW_HEIGHT, option.fontMetrics.height() * 2 + 12)
        return QSize(option.rect.width() if option.rect.width() > 0 else LIST_WIDTH, height + top + bottom)

    def paint(self, painter, option, index):
        painter.save()
        try:
            self._paint(painter, option, index)
        finally:
            painter.restore()

    def _paint(self, painter, option, index):
        painter.setRenderHint(QPainter.Antialiasing, True)
        palette = QApplication.palette()                      # the application's colours, never a copy kept by a style sheet
        enabled = bool(option.state & QStyle.State_Enabled)
        selected = bool(option.state & QStyle.State_Selected)
        hover = bool(option.state & QStyle.State_MouseOver) and enabled
        focus = bool(option.state & QStyle.State_HasFocus)
        group = QPalette.Active if enabled else QPalette.Disabled
        accent = palette.color(group, QPalette.Highlight)
        base = palette.color(QPalette.Base)
        text_color = palette.color(group, QPalette.WindowText)
        radius = self.radius()
        top_pad, bottom_pad = self._extra(index)
        row = QRectF(option.rect).adjusted(PANEL_PAD, top_pad + 1, -PANEL_PAD, -(bottom_pad + 1))

        if selected:
            painter.setPen(Qt.NoPen)
            painter.setBrush(accent)
            painter.drawRoundedRect(row, radius + 1, radius + 1)
            title_color = palette.color(group, QPalette.HighlightedText)
            sub_color = mix(title_color, accent, 0.28)
            badge_fill = QColor(title_color)
            badge_fill.setAlphaF(0.20)
            icon_color = title_color
        else:
            if hover:
                tint = QColor(accent)
                tint.setAlphaF(0.14)
                painter.setPen(Qt.NoPen)
                painter.setBrush(tint)
                painter.drawRoundedRect(row, radius + 1, radius + 1)
            title_color = text_color
            sub_color = mix(text_color, base, 0.42)
            icon_color = readable_accent(accent, base)
            badge_fill = QColor(icon_color)
            badge_fill.setAlphaF(0.16 if not hover else 0.24)
        if not enabled:
            icon_color = mix(icon_color, base, 0.5)

        if focus and selected:                               # a thin inner ring: the selected row is the keyboard focus
            ring = QColor(palette.color(group, QPalette.HighlightedText))
            ring.setAlphaF(0.65)
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(ring, 1.5))
            painter.drawRoundedRect(row.adjusted(1.5, 1.5, -1.5, -1.5), max(0.0, radius), max(0.0, radius))

        badge = QRectF(row.left() + 8, row.center().y() - BADGE / 2, BADGE, BADGE)
        painter.setPen(Qt.NoPen)
        painter.setBrush(badge_fill)
        painter.drawRoundedRect(badge, radius + 1, radius + 1)
        ratio = painter.device().devicePixelRatioF() if painter.device() is not None else 1.0
        pix = draw_icon(str(index.data(ICON_ROLE) or ""), icon_color, ICON, ratio)
        painter.drawPixmap(QPointF(badge.center().x() - ICON / 2, badge.center().y() - ICON / 2), pix)

        text_left = badge.right() + 10
        text_width = max(0.0, row.right() - 8 - text_left)
        title = str(index.data(Qt.DisplayRole) or "")
        sub = str(index.data(SUBTITLE_ROLE) or "")
        title_font = QFont(option.font)
        title_font.setWeight(QFont.DemiBold if selected else QFont.Medium)
        sub_font = QFont(option.font)
        sub_font.setPointSizeF(max(7.0, option.font.pointSizeF() * 0.84) if option.font.pointSizeF() > 0 else 8.0)
        title_metrics = QFontMetrics(title_font)
        sub_metrics = QFontMetrics(sub_font)
        gap = 1
        block = title_metrics.height() + (sub_metrics.height() + gap if sub else 0)
        top = row.center().y() - block / 2
        painter.setFont(title_font)
        painter.setPen(title_color)
        painter.drawText(QRectF(text_left, top, text_width, title_metrics.height()), int(Qt.AlignVCenter | Qt.AlignLeft),
                         title_metrics.elidedText(title, Qt.ElideRight, int(text_width)))
        if sub:
            painter.setFont(sub_font)
            painter.setPen(sub_color)
            painter.drawText(QRectF(text_left, top + title_metrics.height() + gap, text_width, sub_metrics.height()),
                             int(Qt.AlignVCenter | Qt.AlignLeft), sub_metrics.elidedText(sub, Qt.ElideRight, int(text_width)))


# ---- the list ---------------------------------------------------------------------------------------
class CategoryList(QListWidget):
    """The Settings category list: a rounded panel with icon rows. ``radius`` is a callable returning the corner radius in px."""

    def __init__(self, radius=lambda: 4, parent=None):
        super().__init__(parent)
        self._radius = radius
        self.setObjectName("settingsCategories")
        self.setFrameShape(QFrame.NoFrame)
        self.setFixedWidth(LIST_WIDTH)
        self.setItemDelegate(CategoryDelegate(radius, self))
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.setMouseTracking(True)
        self.setSpacing(0)
        self.viewport().setAutoFillBackground(False)         # the panel is painted below, so its corners stay round
        # No widget style sheet here: with a ``background`` rule Qt replaces the widget's palette. The app-wide ``QListWidget`` rule
        # (non-Breeze styles) is switched off for this list by ``QListWidget#settingsCategories`` in app/ui_style.py.

    def changeEvent(self, event):
        if event.type() in (QEvent.PaletteChange, QEvent.StyleChange, QEvent.ApplicationPaletteChange, QEvent.EnabledChange):
            self.viewport().update()
        super().changeEvent(event)

    def event(self, event):
        if event.type() == QEvent.ApplicationPaletteChange:
            self.viewport().update()
        return super().event(event)

    def add_category(self, title: str, subtitle: str, icon: str, tooltip: str = ""):
        item = QListWidgetItem(title)
        item.setData(SUBTITLE_ROLE, subtitle)
        item.setData(ICON_ROLE, icon)
        item.setToolTip(tooltip or f"{title}: {subtitle}")
        self.addItem(item)
        return item

    def panel_radius(self) -> float:
        try:
            return float(max(0, int(self._radius()))) + 2.0
        except (TypeError, ValueError):
            return 6.0

    def paintEvent(self, event):
        painter = QPainter(self.viewport())
        try:
            painter.setRenderHint(QPainter.Antialiasing, True)
            palette = QApplication.palette()
            fill, edge = palette.color(QPalette.Base), palette.color(QPalette.Mid)
            full = QRectF(self.viewport().rect()).adjusted(0.5, 0.5, -0.5, -0.5)
            painter.setBrush(fill)
            painter.setPen(QPen(edge, 1))
            radius = self.panel_radius()
            painter.drawRoundedRect(full, radius, radius)
        finally:
            painter.end()
        super().paintEvent(event)
