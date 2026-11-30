from __future__ import annotations

import hashlib
import re

from PySide6.QtCore import (
    QAbstractTableModel, QModelIndex, QObject, QPoint, QRect, QRunnable, QSize, Qt, Signal,
)
from PySide6.QtGui import (
    QColor, QFont, QFontMetrics, QIcon, QImage, QImageReader, QPainter, QPalette,
)
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QHBoxLayout, QHeaderView, QStyle, QStyledItemDelegate,
    QTableView,
)


def _token_color(token: str, dark: bool):
    digest = hashlib.sha1(token.casefold().encode("utf-8"), usedforsecurity=False).digest()
    hue = int.from_bytes(digest[:2], "big") % 360
    if dark:
        return QColor.fromHsl(hue, 100, 70), QColor.fromHsl(hue, 110, 105)
    return QColor.fromHsl(hue, 72, 226), QColor.fromHsl(hue, 145, 168)

class FlowLayout(QHBoxLayout):
    """Wrapping layout used by the main editor's caption suggestions."""
    def heightForWidth(self, width):
        return self._do_layout(QRect(0, 0, max(1, width), 0), True)

    def hasHeightForWidth(self):
        return True

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do_layout(rect, False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize(0, 0)
        for i in range(self.count()):
            item = self.itemAt(i)
            if item is not None:
                size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        return size + QSize(margins.left() + margins.right(), margins.top() + margins.bottom())

    def _item_geometry(self, item, available_width):
        hint = item.sizeHint()
        width = min(hint.width(), max(1, available_width))
        widget = item.widget()
        if widget is not None and hasattr(widget, "heightForWidth") and widget.hasHeightForWidth():
            height = widget.heightForWidth(width)
        else:
            height = hint.height()
        return width, height

    def _do_layout(self, rect, test_only):
        margins = self.contentsMargins()
        effective = rect.adjusted(margins.left(), margins.top(), -margins.right(), -margins.bottom())
        if effective.width() <= 0:
            return margins.top() + margins.bottom()
        x, y = effective.x(), effective.y()
        line_height = 0
        spacing = self.spacing()
        for i in range(self.count()):
            item = self.itemAt(i)
            if item is None:
                continue
            width, height = self._item_geometry(item, effective.width())
            if x > effective.x() and x + width > effective.right() + 1:
                x = effective.x()
                y += line_height + spacing
                line_height = 0
            if not test_only:
                item.setGeometry(QRect(x, y, width, height))
            x += width + spacing
            line_height = max(line_height, height)
        return y + line_height - rect.y() + margins.bottom()

class _ThumbSignals(QObject):
    loaded = Signal(object, QImage)

class _ThumbTask(QRunnable):
    def __init__(self, path, size, key, signals):
        super().__init__()
        self.path = str(path)
        self.size = int(size)
        self.key = key
        self.signals = signals
        self.setAutoDelete(True)

    def run(self):
        image = QImage()
        try:
            reader = QImageReader(self.path)
            reader.setAutoTransform(True)
            original = reader.size()
            if original.isValid():
                side = max(1, self.size - 8)
                scale = min(1.0, side / original.width(), side / original.height())
                reader.setScaledSize(QSize(max(1, round(original.width() * scale)), max(1, round(original.height() * scale))))
            image = reader.read()
            if not image.isNull() and (image.width() > self.size - 4 or image.height() > self.size - 4):
                image = image.scaled(self.size - 4, self.size - 4, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        except (OSError, RuntimeError, ValueError):
            image = QImage()
        self.signals.loaded.emit(self.key, image)

class TagTableModel(QAbstractTableModel):
    def __init__(self, pairs, manager):
        super().__init__(manager)
        self.manager = manager
        self.all_pairs = list(pairs)
        self.visible_pairs = list(pairs)

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.visible_pairs)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else 2

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or index.row() >= len(self.visible_pairs):
            return None
        pair = self.visible_pairs[index.row()]
        if role == Qt.UserRole:
            return pair
        if role == Qt.UserRole + 1:
            return self.manager._tokens_for_pair(pair)
        if role == Qt.DisplayRole and index.column() == 0:
            return pair.image_path.name
        return None

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return ["Image", "Tokens"][section]
        return super().headerData(section, orientation, role)

    @staticmethod
    def _parse_filter(text):
        """Parse comma-separated positive tags and any number of exclusions.

        Examples::
            kurti, front view
            kurti, front view, -black, -white
            kurti, front view - black - white
            kurti, -black -white

        Positive terms are ANDed. Every negative term independently excludes a
        row. A minus is treated as an exclusion marker only when it starts a
        term or is preceded by whitespace, so ordinary hyphenated tags remain
        searchable (for example ``three-quarter view``).
        """
        positives = []
        negatives = []

        # First split on commas, then allow multiple ``-term`` expressions
        # inside each comma-delimited chunk.
        for chunk in text.split(','):
            chunk = chunk.strip()
            if not chunk:
                continue

            # Find every standalone-minus marker.  The marker must be at the
            # beginning or have whitespace before it; this deliberately avoids
            # treating the hyphen in names such as ``three-quarter`` as a
            # negative operator.
            matches = list(re.finditer(r'(?<!\S)-\s*', chunk))
            if not matches:
                positives.append(chunk.casefold())
                continue

            first = matches[0]
            positive = chunk[:first.start()].strip()
            if positive:
                positives.append(positive.casefold())

            for i, match in enumerate(matches):
                value_start = match.end()
                value_end = matches[i + 1].start() if i + 1 < len(matches) else len(chunk)
                negative = chunk[value_start:value_end].strip()
                if negative:
                    negatives.append(negative.casefold())

        return positives, negatives

    def set_filter(self, text):
        positives, negatives = self._parse_filter(text)
        if not positives and not negatives:
            new_pairs = list(self.all_pairs)
        else:
            new_pairs = []
            for pair in self.all_pairs:
                tokens = [t.casefold() for t in self.manager._tokens_for_pair(pair)]
                has_all_positive = all(
                    any(term in token for token in tokens)
                    for term in positives
                )
                has_no_negative = all(
                    not any(term in token for token in tokens)
                    for term in negatives
                )
                if has_all_positive and has_no_negative:
                    new_pairs.append(pair)
        self.beginResetModel()
        self.visible_pairs = new_pairs
        self.endResetModel()

    def refresh_pair(self, pair):
        # Data is read lazily; simply invalidate the affected row.
        try:
            row = self.visible_pairs.index(pair)
        except ValueError:
            return
        self.dataChanged.emit(self.index(row, 0), self.index(row, 1), [Qt.DisplayRole, Qt.UserRole + 1])

    def set_pairs(self, pairs):
        self.beginResetModel()
        self.all_pairs = list(pairs)
        self.visible_pairs = list(pairs)
        self.endResetModel()

class TagTableDelegate(QStyledItemDelegate):
    def __init__(self, manager, parent=None):
        super().__init__(parent)
        self.manager = manager
        self.pad = 7
        self.gap = 7
        self.card_h = 30
        self.button_padding = 26

    def _font(self, option):
        font = QFont(option.font)
        font.setPointSize(self.manager.editor.tag_card_font_size)
        return font

    def view_font(self):
        font = QFont(self.parent().font() if self.parent() is not None else QApplication.font())
        font.setPointSize(self.manager.editor.tag_card_font_size)
        return font

    def token_layout(self, tokens, rect, font, exclude=None, reserve_right=0):
        """Return [(token_index, rect)] with natural-width cards and wrapping."""
        fm = QFontMetrics(font)
        x = rect.left() + self.pad
        y = rect.top() + self.pad
        right = rect.right() - self.pad - max(0, int(reserve_right))
        results = []
        line_h = self.card_h
        for i, token in enumerate(tokens):
            if exclude is not None and i == exclude:
                continue
            natural = max(64, fm.horizontalAdvance(token) + 39)
            width = min(natural, max(64, right - x + 1))
            if x > rect.left() + self.pad and x + width > right:
                x = rect.left() + self.pad
                y += line_h + self.gap
                line_h = self.card_h
                width = min(natural, max(64, right - x + 1))
            # If the token itself is wider than the entire row, give it the full
            # available width. The text is wrapped rather than clipped.
            h = self.card_h
            if natural > right - rect.left() - 2 * self.pad:
                content_w = max(40, width - 32)
                bounds = fm.boundingRect(QRect(0, 0, content_w, 2000), Qt.TextWordWrap, token)
                h = max(self.card_h, bounds.height() + 12)
            results.append((i, QRect(x, y, width, h)))
            x += width + self.gap
            line_h = max(line_h, h)
        add_w = max(88, fm.horizontalAdvance("+ Add Tag") + self.button_padding)
        if x + add_w > right and x > rect.left() + self.pad:
            x = rect.left() + self.pad
            y += line_h + self.gap
            line_h = self.card_h
        results.append((-1, QRect(x, y, add_w, self.card_h)))
        return results

    def row_height(self, tokens, width, font):
        rect = QRect(0, 0, max(1, width), 10000)
        layout = self.token_layout(tokens, rect, font)
        if not layout:
            return 48
        bottom = max(r.bottom() for _, r in layout)
        return max(48, bottom + self.pad + 1)

    def action_rects(self, rect, pair):
        """Return compact undo/redo button rectangles at the far right of a row."""
        state = self.manager._order_history.get(self.manager._pair_key(pair), {})
        has_undo = bool(state.get("undo"))
        has_redo = bool(state.get("redo"))
        if not (has_undo or has_redo):
            return {}
        size = 28
        gap = 5
        right = rect.right() - self.pad
        y = rect.top() + max(2, (rect.height() - size) // 2)
        result = {}
        if has_redo:
            result["redo"] = QRect(right - size + 1, y, size, size)
            right -= size + gap
        if has_undo:
            result["undo"] = QRect(right - size + 1, y, size, size)
        return result

    _action_icons = {}

    @classmethod
    def _action_icon(cls, style, action):
        """The undo / redo arrow, wrapped once so it follows light/dark (app/icons.py) and keeps its cache."""
        icon = cls._action_icons.get(action)
        if icon is None:
            from ... import icons
            icon = cls._action_icons[action] = icons.recolored(
                style.standardIcon(QStyle.SP_ArrowBack if action == "undo" else QStyle.SP_ArrowForward))
        return icon

    def paint_action_buttons(self, painter, rects, palette):
        style = QApplication.style()
        for action, rect in rects.items():
            enabled = True
            painter.setPen(palette.color(QPalette.Mid))
            painter.setBrush(palette.color(QPalette.Button))
            painter.drawRoundedRect(rect.adjusted(0, 0, -1, -1), 5, 5)
            icon = self._action_icon(style, action)
            icon.paint(painter, rect.adjusted(5, 5, -5, -5), Qt.AlignCenter,
                       QIcon.Normal if enabled else QIcon.Disabled)

    def _drag_state(self, index):
        """Return the active table drag state for this cell, if any."""
        view = self.parent()
        if view is None or not hasattr(view, "_drag_row"):
            return None
        if getattr(view, "_drag_row", -1) != index.row() or getattr(view, "_drag_token", -1) < 0:
            return None
        slot = getattr(view, "_drop_slot", None)
        if slot is None:
            return None
        return view, int(view._drag_token), int(slot)

    def token_layout_with_placeholder(self, tokens, rect, font, source, slot, reserve_right=0):
        """Lay out a row with a real-sized dotted placeholder at the drop slot."""
        fm = QFontMetrics(font)
        x = rect.left() + self.pad
        y = rect.top() + self.pad
        right = rect.right() - self.pad - max(0, int(reserve_right))
        results = []
        line_h = self.card_h
        placeholder_done = False
        source_natural = max(64, fm.horizontalAdvance(tokens[source]) + 39)
        available = max(64, right - rect.left() - 2 * self.pad)

        def add_item(token_index, natural, h=None):
            nonlocal x, y, line_h
            width = min(natural, max(64, right - x + 1))
            if x > rect.left() + self.pad and x + width > right:
                x = rect.left() + self.pad
                y += line_h + self.gap
                line_h = self.card_h
                width = min(natural, max(64, right - x + 1))
            height = self.card_h if h is None else h
            results.append((token_index, QRect(x, y, width, height)))
            x += width + self.gap
            line_h = max(line_h, height)

        def add_placeholder():
            nonlocal placeholder_done
            natural = source_natural
            h = self.card_h
            if natural > available:
                content_w = max(40, min(natural, available) - 32)
                bounds = fm.boundingRect(QRect(0, 0, content_w, 2000), Qt.TextWordWrap, tokens[source])
                h = max(self.card_h, bounds.height() + 12)
            add_item(-99, natural, h)
            placeholder_done = True

        for i, token in enumerate(tokens):
            if i == source:
                continue
            if not placeholder_done and i >= slot:
                add_placeholder()
            natural = max(64, fm.horizontalAdvance(token) + 39)
            h = self.card_h
            if natural > available:
                content_w = max(40, min(natural, available) - 32)
                bounds = fm.boundingRect(QRect(0, 0, content_w, 2000), Qt.TextWordWrap, token)
                h = max(self.card_h, bounds.height() + 12)
            add_item(i, natural, h)
        if not placeholder_done:
            add_placeholder()

        add_w = max(88, fm.horizontalAdvance("+ Add Tag") + self.button_padding)
        if x + add_w > right and x > rect.left() + self.pad:
            x = rect.left() + self.pad
            y += line_h + self.gap
            line_h = self.card_h
        results.append((-1, QRect(x, y, add_w, self.card_h)))
        return results

    def _paint_token_card(self, painter, rect, token, font, dark):
        fill, border = _token_color(token, dark)
        painter.setPen(border)
        painter.setBrush(fill)
        painter.drawRoundedRect(rect.adjusted(0, 0, -1, -1), 7, 7)
        painter.setFont(font)
        painter.setPen(QApplication.palette().color(QPalette.Text))
        text_rect = rect.adjusted(10, 3, -29, -3)
        if rect.height() > self.card_h:
            painter.drawText(text_rect, Qt.AlignVCenter | Qt.TextWordWrap, token)
        else:
            painter.drawText(text_rect, Qt.AlignVCenter | Qt.TextSingleLine, token)
        painter.setPen(border.darker(120))
        painter.drawText(QRect(rect.right() - 21, rect.top(), 16, rect.height()), Qt.AlignCenter, "×")

    def paint(self, painter, option, index):
        painter.save()
        pal = option.palette
        base = pal.color(QPalette.Base)
        if option.state & QStyle.State_Selected:
            highlight = pal.color(QPalette.Highlight)
            bg = QColor(
                round(base.red() * 0.88 + highlight.red() * 0.12),
                round(base.green() * 0.88 + highlight.green() * 0.12),
                round(base.blue() * 0.88 + highlight.blue() * 0.12),
            )
        elif index.row() % 2:
            alt = pal.color(QPalette.AlternateBase)
            bg = alt
        else:
            bg = base
        painter.fillRect(option.rect, bg)
        painter.setPen(pal.color(QPalette.Mid))
        painter.drawLine(option.rect.bottomLeft(), option.rect.bottomRight())

        pair = index.data(Qt.UserRole)
        tokens = index.data(Qt.UserRole + 1) or []
        font = self._font(option)
        if index.column() == 0:
            size = self.manager._thumb_size
            image_rect = QRect(option.rect.left() + 10, option.rect.top() + 7, size, size)
            cache_key = self.manager._thumb_key(pair.image_path, size)
            pixmap = self.manager._thumbnail_cache.get(cache_key)
            if pixmap is not None and not pixmap.isNull():
                painter.drawPixmap(image_rect.center() - QPoint(pixmap.width() // 2, pixmap.height() // 2), pixmap)
            else:
                painter.fillRect(image_rect, pal.color(QPalette.Base))
                painter.setPen(pal.color(QPalette.PlaceholderText))
                painter.drawText(image_rect, Qt.AlignCenter, "Loading…")
                self.manager._request_thumbnail(pair.image_path, size)
            name_rect = QRect(image_rect.right() + 12, option.rect.top() + 7,
                              max(1, option.rect.right() - image_rect.right() - 22), max(20, size))
            painter.setPen(pal.color(QPalette.Text))
            painter.setFont(font)
            painter.drawText(name_rect, Qt.AlignVCenter | Qt.TextSingleLine,
                             QFontMetrics(font).elidedText(pair.image_path.name, Qt.ElideMiddle, name_rect.width()))
            # Keep a clear, theme-aware divider between the image and token columns.
            divider_x = option.rect.right()
            painter.setPen(pal.color(QPalette.Mid))
            painter.drawLine(divider_x, option.rect.top(), divider_x, option.rect.bottom())
        else:
            layout_rect = option.rect.adjusted(0, 0, 0, 0)
            dark = pal.color(QPalette.Window).lightness() < 128
            pair_actions = self.action_rects(option.rect, pair)
            reserve = 68 if len(pair_actions) > 1 else (33 if pair_actions else 0)
            drag = self._drag_state(index)
            if drag is not None:
                _, source, slot = drag
                layouts = self.token_layout_with_placeholder(tokens, layout_rect, font, source, slot, reserve_right=reserve)
            else:
                layouts = self.token_layout(tokens, layout_rect, font, reserve_right=reserve)
            for token_index, rect in layouts:
                if token_index == -99:
                    # The placeholder occupies real layout space, so cards after it
                    # move aside instead of the indicator being painted over them.
                    _, border = _token_color(tokens[getattr(self.parent(), "_drag_token", 0)], dark)
                    border.setAlpha(220)
                    pen = painter.pen(); pen.setColor(border); pen.setStyle(Qt.DotLine); pen.setWidth(2)
                    painter.setPen(pen); painter.setBrush(Qt.NoBrush)
                    painter.drawRoundedRect(rect.adjusted(1, 1, -2, -2), 7, 7)
                    continue
                if token_index == -1:
                    painter.setPen(pal.color(QPalette.Mid))
                    painter.setBrush(pal.color(QPalette.Button))
                    painter.drawRoundedRect(rect.adjusted(0, 0, -1, -1), 5, 5)
                    painter.setPen(pal.color(QPalette.ButtonText))
                    painter.setFont(font)
                    painter.drawText(rect.adjusted(9, 1, -9, -1), Qt.AlignCenter, "+ Add Tag")
                    continue
                self._paint_token_card(painter, rect, tokens[token_index], font, dark)
            if pair_actions:
                self.paint_action_buttons(painter, pair_actions, pal)
        painter.restore()

    def sizeHint(self, option, index):
        if index.column() == 0:
            return QSize(280, self.manager._thumb_size + 14)
        tokens = index.data(Qt.UserRole + 1) or []
        return QSize(500, self.row_height(tokens, max(100, option.rect.width()), self._font(option)))

class TagTableView(QTableView):
    def __init__(self, manager):
        super().__init__()
        self.manager = manager
        self._drag_row = -1
        self._drag_token = -1
        self._drop_slot = None
        self._drag_pos = QPoint()
        self._drag_cursor_pos = QPoint()
        self._drag_card_rect = QRect()
        self.setMouseTracking(True)
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self._sync_wheel_speed()
        self.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setAlternatingRowColors(False)
        self.setWordWrap(False)
        self.setShowGrid(False)
        self.setSortingEnabled(False)
        self.setFocusPolicy(Qt.StrongFocus)
        self.verticalHeader().setVisible(False)
        self.horizontalHeader().setStretchLastSection(True)
        self.horizontalHeader().setSectionResizeMode(0, QHeaderView.Interactive)
        self.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)

    def _delegate(self):
        return self.itemDelegate()

    def _sync_wheel_speed(self):
        # Let Qt use the desktop's configured wheel-scroll setting instead of
        # applying a second, slower animation layer.
        lines = max(1, int(QApplication.styleHints().wheelScrollLines()))
        line_height = max(1, QFontMetrics(self.font()).lineSpacing())
        self.verticalScrollBar().setSingleStep(lines * line_height)

    def wheelEvent(self, event):
        # Preserve both pixel-delta input (touchpads) and the system-configured
        # wheel speed for traditional mouse wheels.
        self._sync_wheel_speed()
        super().wheelEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        minimum = self.manager._image_column_min_width()
        if self.columnWidth(0) < minimum:
            self.setColumnWidth(0, minimum)
        self.manager._invalidate_row_height_cache()
        self.manager._row_resize_timer.start()

    def _hit_token(self, pos):
        index = self.indexAt(pos)
        if not index.isValid() or index.column() != 1:
            return index, -1, None
        pair = index.data(Qt.UserRole)
        tokens = index.data(Qt.UserRole + 1) or []
        rect = self.visualRect(index)
        actions = self._delegate().action_rects(rect, pair)
        for action, action_rect in actions.items():
            if action_rect.contains(pos):
                return index, -3 if action == "undo" else -4, action_rect
        layout = self._delegate().token_layout(tokens, rect, self._delegate().view_font(), reserve_right=(68 if len(actions) > 1 else (33 if actions else 0)))
        for token_index, r in layout:
            if r.contains(pos):
                if token_index >= 0:
                    return index, token_index, r
                if token_index == -1:
                    return index, -2, r
        return index, -1, None

    def mousePressEvent(self, event):
        if event.button() == Qt.RightButton:
            index, token_i, rect = self._hit_token(event.position().toPoint())
            if index.isValid():
                self.selectRow(index.row())
                if token_i >= 0:
                    self.manager._show_token_menu(index.data(Qt.UserRole), token_i, event.globalPosition().toPoint())
                else:
                    self.manager._show_blank_menu(index.data(Qt.UserRole), event.globalPosition().toPoint())
                event.accept(); return
        if event.button() == Qt.LeftButton:
            index, token_i, rect = self._hit_token(event.position().toPoint())
            if index.isValid():
                self.selectRow(index.row())
                if token_i == -2:
                    self.manager.add_tags_to_pair(index.data(Qt.UserRole))
                    event.accept(); return
                if token_i == -3:
                    self.manager._order_action(index.data(Qt.UserRole), "undo")
                    event.accept(); return
                if token_i == -4:
                    self.manager._order_action(index.data(Qt.UserRole), "redo")
                    event.accept(); return
                if token_i >= 0:
                    if rect is not None and event.position().x() >= rect.right() - 24:
                        self.manager._delete_token(index.data(Qt.UserRole), token_i)
                        event.accept(); return
                    self._drag_row = index.row()
                    self._drag_token = token_i
                    self._drag_pos = event.position().toPoint()
                    self._drag_cursor_pos = self._drag_pos
                    self._drag_card_rect = rect
                    self._drop_slot = None
                    event.accept(); return
        super().mousePressEvent(event)

    def _update_drop_slot(self, pos):
        if self._drag_row < 0 or self._drag_token < 0:
            return
        index = self.model().index(self._drag_row, 1)
        if not index.isValid():
            self._drop_slot = None
            return
        rect = self.visualRect(index)
        tokens = index.data(Qt.UserRole + 1) or []
        font = self._delegate().view_font()
        actions = self._delegate().action_rects(rect, index.data(Qt.UserRole))
        reserve = 68 if len(actions) > 1 else (33 if actions else 0)
        layout = self._delegate().token_layout(tokens, rect, font, exclude=self._drag_token, reserve_right=reserve)
        candidates = [(i, r) for i, r in layout if i >= 0]
        # Reordering is intentionally kept inside the source row. The cursor's
        # x-position determines the insertion slot; the y-position only keeps
        # the operation active while the cursor remains over that row.
        if not rect.contains(pos):
            self._drop_slot = None
            return
        slot = len(tokens)
        for i, r in candidates:
            if pos.x() < r.center().x():
                slot = i
                break
        self._drop_slot = slot

    def mouseMoveEvent(self, event):
        if self._drag_token >= 0:
            pos = event.position().toPoint()
            self._drag_cursor_pos = pos
            if (pos - self._drag_pos).manhattanLength() >= QApplication.startDragDistance():
                self._update_drop_slot(pos)
                self.viewport().update()
                event.accept(); return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self._drag_token >= 0:
            self._drag_cursor_pos = event.position().toPoint()
            if self._drop_slot is not None:
                self._update_drop_slot(self._drag_cursor_pos)
            source = self._drag_token
            slot = self._drop_slot
            row = self._drag_row
            self._drag_row = -1
            self._drag_token = -1
            self._drop_slot = None
            self._drag_card_rect = QRect()
            self.viewport().update()
            if slot is not None and slot != source and 0 <= row < self.model().rowCount():
                pair = self.model().index(row, 0).data(Qt.UserRole)
                tokens = list(self.model().index(row, 1).data(Qt.UserRole + 1) or [])
                token = tokens.pop(source)
                if slot > source:
                    slot -= 1
                tokens.insert(max(0, min(slot, len(tokens))), token)
                self.manager._tokens_reordered(pair, tokens)
            event.accept(); return
        super().mouseReleaseEvent(event)

    def _drop_indicator_rect(self, index, tokens, font, rect):
        if self._drop_slot is None:
            return None
        actions = self._delegate().action_rects(rect, index.data(Qt.UserRole))
        reserve = 68 if len(actions) > 1 else (33 if actions else 0)
        layout = self._delegate().token_layout(tokens, rect, font, exclude=self._drag_token, reserve_right=reserve)
        valid = [(i, r) for i, r in layout if i >= 0]
        if not valid and self._drop_slot != 0:
            return None
        fm = QFontMetrics(font)
        natural = max(64, fm.horizontalAdvance(tokens[self._drag_token]) + 39)
        if self._drop_slot <= 0:
            x = rect.left() + self._delegate().pad
            y = rect.top() + self._delegate().pad
            h = self._delegate().card_h
        elif self._drop_slot >= len(tokens):
            r = valid[-1][1]
            x = r.right() + self._delegate().gap
            y = r.top()
            h = r.height()
        else:
            r = next((r for i, r in valid if i >= self._drop_slot), None)
            if r is None:
                return None
            x, y, h = r.left(), r.top(), r.height()
        width = min(natural, max(64, rect.right() - x - self._delegate().pad))
        return QRect(x, y, max(64, width), max(self._delegate().card_h, h))

    def paintEvent(self, event):
        super().paintEvent(event)
        if self._drag_token < 0 or self._drag_row < 0:
            return
        index = self.model().index(self._drag_row, 1)
        if not index.isValid():
            return
        rect = self.visualRect(index)
        tokens = index.data(Qt.UserRole + 1) or []
        if not (0 <= self._drag_token < len(tokens)):
            return
        font = self._delegate().view_font()
        painter = QPainter(self.viewport())
        if not painter.isActive():
            return
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)

        # Draw a translucent copy of the dragged tag under the cursor. It follows
        # the cursor continuously rather than remaining at its original location.
        fm = QFontMetrics(font)
        natural = max(64, fm.horizontalAdvance(tokens[self._drag_token]) + 39)
        ghost_w = min(natural, max(64, rect.width() - 2 * self._delegate().pad))
        ghost_h = self._delegate().card_h
        ghost = QRect(0, 0, ghost_w, ghost_h)
        ghost.moveCenter(self._drag_cursor_pos)
        ghost = ghost.intersected(self.viewport().rect())
        dark = self.palette().color(QPalette.Window).lightness() < 128
        fill, border = _token_color(tokens[self._drag_token], dark)
        fill.setAlpha(155)
        border.setAlpha(220)
        painter.setOpacity(0.88)
        painter.setBrush(fill)
        painter.setPen(border)
        painter.drawRoundedRect(ghost.adjusted(0, 0, -1, -1), 7, 7)
        painter.setFont(font)
        painter.setPen(self.palette().color(QPalette.Text))
        painter.drawText(ghost.adjusted(10, 2, -29, -2), Qt.AlignVCenter | Qt.TextSingleLine, tokens[self._drag_token])
        painter.setPen(border.darker(120))
        painter.drawText(QRect(ghost.right() - 21, ghost.top(), 16, ghost.height()), Qt.AlignCenter, "×")
        painter.restore()
