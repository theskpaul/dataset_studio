"""Structural fingerprint of a Qt dialog/widget, for refactor safety nets.

``fingerprint(widget)`` returns a JSON-serialisable dict describing everything a
constructor split could silently change:

* the widget tree (class, object name, text, tooltip, size limits, size policy,
  check/enabled/hidden state, combo items, tab titles, table headers, ...),
* every layout (class, margins, spacing, item order, stretch, alignment),
* the instance attribute set (``self.xxx`` names with their types, plus the plain
  bool/int/float values), and non-widget children such as timers and thread pools,
* which user-facing signals have a receiver (a forgotten ``.connect(...)`` shows up
  here even though the widget tree looks identical).

Qt-internal widgets (object names starting with ``qt_``, scroll bars, header views,
combo popups, ...) are skipped so the fingerprint does not depend on the Qt patch
release. Layout margins and spacing are style defaults unless the app sets them, so
compare fingerprints only under one style (the tests force Fusion).

This module is test tooling; it is not imported by the application.
"""
from __future__ import annotations

import enum
import re

from shiboken6 import isValid as shiboken_is_valid

from PySide6.QtCore import QMetaMethod, QObject, Qt, QThreadPool, QTimer
from PySide6.QtWidgets import (
    QAbstractButton, QAbstractItemView, QAbstractScrollArea, QBoxLayout, QComboBox,
    QFormLayout, QGridLayout, QLayout, QProgressBar, QSplitter, QTableView, QTabWidget, QTableWidget,
    QWidget,
)

# Properties worth comparing. ``QObject.property(name)`` returns None when a widget
# class does not have the property, so one list serves every widget type.
_PROPS = (
    "text", "title", "windowTitle", "toolTip", "statusTip", "whatsThis", "placeholderText",
    "accessibleName", "checked", "checkable", "enabled", "flat", "default", "autoDefault",
    "wordWrap", "readOnly", "clearButtonEnabled", "minimum", "maximum", "value", "singleStep",
    "decimals", "suffix", "prefix", "currentIndex", "currentText", "orientation",
    "childrenCollapsible", "handleWidth", "sortingEnabled", "alternatingRowColors", "showGrid",
    "editTriggers", "selectionMode", "selectionBehavior", "textFormat", "openExternalLinks",
    "scaledContents", "alignment", "popupMode", "sizeAdjustPolicy", "editable", "frame",
    "tickPosition", "tracking", "sizeGripEnabled", "modal", "echoMode", "maxLength",
    "textVisible", "invertedAppearance", "documentMode", "movable", "tabsClosable",
    "verticalScrollBarPolicy", "horizontalScrollBarPolicy", "uniformItemSizes", "resizeMode",
    "viewMode", "spacing", "wrapping", "dragEnabled", "acceptDrops", "dragDropMode",
    "contextMenuPolicy", "focusPolicy", "windowModality", "mouseTracking", "autoRaise",
    "toolButtonStyle", "arrowType", "autoRepeat", "shortcut",
)

# Signals whose connection state matters. Qt wires many *other* signals internally
# (destroyed, geometry, ...) and those differ between Qt releases, so they are ignored.
_SIGNALS = frozenset({
    "clicked", "pressed", "released", "toggled", "triggered", "hovered", "activated",
    "textChanged", "textEdited", "returnPressed", "editingFinished", "currentIndexChanged",
    "currentChanged", "currentTextChanged", "valueChanged", "stateChanged", "sectionResized",
    "sectionClicked", "itemSelectionChanged", "itemChanged", "itemClicked", "itemDoubleClicked",
    "cellChanged", "cellClicked", "cellDoubleClicked", "doubleClicked", "selectionChanged",
    "splitterMoved", "accepted", "rejected", "finished", "timeout", "loaded", "aboutToShow",
    "customContextMenuRequested", "cropChanged", "pairSelectionChanged",
    "contextMenuRequested", "modelReset", "rowsInserted", "dataChanged",
})

_INTERNAL_CLASSES = frozenset({
    "QScrollBar", "QSplitterHandle", "QHeaderView", "QSizeGrip", "QTabBar",
    "QComboBoxPrivateContainer", "QComboBoxPrivateScroller", "QWidgetWindow", "QLineEditIconButton",
})


# Qt-owned containers that are not recorded themselves but whose children are (tab pages,
# the content widget of a QScrollArea).
_TRANSPARENT = frozenset({"qt_tabwidget_stackedwidget", "qt_scrollarea_viewport"})


def _class_name(obj):
    return obj.metaObject().className()


def _is_internal(widget):
    return widget.objectName().startswith("qt_") or _class_name(widget) in _INTERNAL_CLASSES


def _plain(value):
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, enum.Enum):
        return f"{type(value).__name__}.{value.name}" if value.name else int(value.value)
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, QObject):
        text = value.text() if hasattr(value, "text") else value.objectName()
        return f"{_class_name(value)}({text})"
    if hasattr(value, "toString"):
        return value.toString()
    return re.sub(r"0x[0-9a-fA-F]+", "0x?", str(value))


class _Normalizer:
    """Replace machine-specific temp paths so fingerprints are portable."""

    def __init__(self, scrub):
        # ``scrub`` items are a path (replaced by "<TMP>") or a (path, label) pair.
        pairs = [(item, "<TMP>") if isinstance(item, str) else tuple(item) for item in scrub]
        pairs = sorted({(p, label) for p, label in pairs if p}, key=lambda pl: len(pl[0]), reverse=True)
        self._patterns = [(re.compile(re.escape(p) + r"(?!\w)"), label) for p, label in pairs]

    def __call__(self, value):
        value = _plain(value)
        if isinstance(value, str):
            for pattern, label in self._patterns:
                value = pattern.sub(label, value)
        elif isinstance(value, list):
            value = [self(v) for v in value]
        return value


def _widgets_under(root):
    """Depth-first, child-order list of the app-created widgets below ``root``."""
    found = []

    def visit(widget):
        for child in widget.children():
            if not isinstance(child, QWidget):
                continue
            if child.objectName() in _TRANSPARENT:
                visit(child)  # Qt-owned container whose children are app-created pages
            elif not _is_internal(child):
                found.append(child)
                visit(child)

    visit(root)
    return found


def _size_policy(widget):
    policy = widget.sizePolicy()
    return [policy.horizontalPolicy().name, policy.verticalPolicy().name,
            policy.horizontalStretch(), policy.verticalStretch()]


def _widget_entry(widget, norm):
    entry = {"class": _class_name(widget), "object": widget.objectName()}
    for name in _PROPS:
        value = widget.property(name)
        if value is not None:
            entry[name] = norm(value)
    if isinstance(widget, QProgressBar):
        # Progress is runtime state of a possibly still-running background job, not structure.
        entry.pop("value", None)
        entry.pop("text", None)
    entry["min"] = [widget.minimumWidth(), widget.minimumHeight()]
    entry["max"] = [widget.maximumWidth(), widget.maximumHeight()]
    entry["policy"] = _size_policy(widget)
    entry["hidden"] = widget.isHidden()
    entry["style"] = norm(widget.styleSheet())
    font = widget.font()
    entry["font"] = [font.bold(), font.italic()]
    if isinstance(widget, QAbstractButton):
        entry["icon_null"] = widget.icon().isNull()
    if isinstance(widget, QComboBox):
        model = widget.model()
        entry["items"] = [
            [norm(widget.itemText(i)), norm(widget.itemData(i)),
             bool(model.flags(model.index(i, 0)) & Qt.ItemIsEnabled)]
            for i in range(widget.count())
        ]
    if isinstance(widget, QTabWidget):
        entry["tabs"] = [[norm(widget.tabText(i)), widget.isTabEnabled(i)] for i in range(widget.count())]
    if isinstance(widget, QTableWidget):
        entry["headers"] = [
            norm(widget.horizontalHeaderItem(c).text()) if widget.horizontalHeaderItem(c) else None
            for c in range(widget.columnCount())
        ]
    if isinstance(widget, QSplitter):
        entry["collapsible"] = [widget.isCollapsible(i) for i in range(widget.count())]
    if isinstance(widget, QAbstractItemView):
        entry["delegate"] = _class_name(widget.itemDelegate()) if widget.itemDelegate() else None
        entry["model"] = _class_name(widget.model()) if widget.model() else None
    return entry


def _connected_signals(obj):
    meta = obj.metaObject()
    names = set()
    for i in range(meta.methodCount()):
        method = meta.method(i)
        if method.methodType() != QMetaMethod.Signal:
            continue
        name = method.name().data().decode()
        if name in _SIGNALS and obj.isSignalConnected(method):
            names.add(name)
    return sorted(names)


def _connections(widget):
    """Connected user-facing signals on the widget and on its model/header/scroll bar."""
    result = {}
    own = _connected_signals(widget)
    if own:
        result["self"] = own
    if isinstance(widget, QAbstractItemView) and widget.selectionModel() is not None:
        found = _connected_signals(widget.selectionModel())
        if found:
            result["selectionModel"] = found
    if isinstance(widget, QTableView):
        found = _connected_signals(widget.horizontalHeader())
        if found:
            result["horizontalHeader"] = found
    if isinstance(widget, QAbstractScrollArea):
        found = _connected_signals(widget.verticalScrollBar())
        if found:
            result["verticalScrollBar"] = found
    return result


def _layout_entry(layout, ids, norm):
    entry = {"class": _class_name(layout)}
    margins = layout.contentsMargins()
    entry["margins"] = [margins.left(), margins.top(), margins.right(), margins.bottom()]
    if isinstance(layout, QFormLayout):
        entry["spacing"] = [layout.horizontalSpacing(), layout.verticalSpacing()]
    elif isinstance(layout, QGridLayout):
        entry["spacing"] = [layout.horizontalSpacing(), layout.verticalSpacing()]
    else:
        entry["spacing"] = layout.spacing()
    items = []
    for i in range(layout.count()):
        item = layout.itemAt(i)
        slot = {}
        if item.widget() is not None:
            slot["widget"] = ids.get(id(item.widget()), f"<internal {_class_name(item.widget())}>")
        elif item.layout() is not None:
            slot["layout"] = _layout_entry(item.layout(), ids, norm)
        else:
            policy = item.sizePolicy() if hasattr(item, "sizePolicy") else None
            slot["spacer"] = [item.sizeHint().width(), item.sizeHint().height(),
                              policy.horizontalPolicy().name if policy else None,
                              policy.verticalPolicy().name if policy else None]
        if isinstance(layout, QBoxLayout):
            slot["stretch"] = layout.stretch(i)
        if int(item.alignment().value):
            slot["align"] = int(item.alignment().value)
        if isinstance(layout, QGridLayout):
            slot["cell"] = list(layout.getItemPosition(i))
        items.append(slot)
    entry["items"] = items
    if isinstance(layout, QFormLayout):
        entry["labels"] = [
            norm(layout.itemAt(row, QFormLayout.LabelRole).widget().text())
            if layout.itemAt(row, QFormLayout.LabelRole) and layout.itemAt(row, QFormLayout.LabelRole).widget()
            and hasattr(layout.itemAt(row, QFormLayout.LabelRole).widget(), "text") else None
            for row in range(layout.rowCount())
        ]
    return entry


def _attribute_entry(value):
    if isinstance(value, bool) or value is None:
        return repr(value)
    if isinstance(value, (int, float)):
        return f"{type(value).__name__}={value!r}"
    # Background workers delete themselves from their own thread (deleteLater on a worker
    # thread's loop), so a QObject attribute may lose its C++ side at any moment. Only touch
    # C++ for objects the dialog itself owns and keeps; otherwise use the Python type name.
    if isinstance(value, QTimer) and shiboken_is_valid(value):
        return f"QTimer(interval={value.interval()},single={value.isSingleShot()})"
    if isinstance(value, QThreadPool) and shiboken_is_valid(value):
        return f"QThreadPool(max={value.maxThreadCount()})"
    if isinstance(value, QObject):
        return type(value).__name__
    if callable(value):
        return "callable"
    return type(value).__name__


def _attributes(obj):
    return {name: _attribute_entry(value) for name, value in sorted(vars(obj).items())
            if not name.startswith("__")}


def fingerprint(root, scrub=()):
    """Return the structural fingerprint of ``root`` (see the module docstring)."""
    norm = _Normalizer(scrub)
    widgets = _widgets_under(root)
    ids = {id(root): "<root>"}
    for index, widget in enumerate(widgets):
        ids[id(widget)] = f"w{index}:{_class_name(widget)}"
    tree = [{"id": ids[id(root)], **_widget_entry(root, norm), "size": [root.width(), root.height()]}]
    layouts = {}
    connections = {}
    for widget in [root, *widgets]:
        if widget is not root:
            tree.append({"id": ids[id(widget)], "parent": ids.get(id(widget.parent()), "<internal>"),
                         **_widget_entry(widget, norm)})
        if widget.layout() is not None:
            layouts[ids[id(widget)]] = _layout_entry(widget.layout(), ids, norm)
        found = _connections(widget)
        if found:
            connections[ids[id(widget)]] = found
    non_widget_children = sorted(
        _class_name(child) for child in root.children()
        if not isinstance(child, (QWidget, QLayout)) and not child.objectName().startswith("qt_")
    )
    return {
        "widgets": tree,
        "layouts": layouts,
        "connections": connections,
        "attributes": _attributes(root),
        "qobject_children": non_widget_children,
    }
