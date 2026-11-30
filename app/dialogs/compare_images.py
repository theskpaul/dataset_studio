"""Compare images side by side (2.14.20).

Opened from Browse (the Compare button beside Close) with the selected images in the ORDER THEY WERE SELECTED:

* exactly two images: the first opens in the left pane, the second in the right pane at once;
* more than two: both panes show the list of all the images; click one in a pane and it opens in that pane;
* zoom, fit, 100 %, drag and double-click are View Large's own (``ImageCanvas``), applied to the active pane (the one last clicked);
* the bar between the panes is dragged to resize them and double-clicked to bring them back to equal halves;
* Add puts more images of the dataset into the compare set, Images shows the list again in the active pane,
  Switch swaps the left and the right pane (with their zoom), Minimize minimises the window.

Only the two shown pictures are held in full size; the lists use small thumbnails, decoded a few at a time so the window opens at
once. Everything is painted from the palette, so it follows themes, colour schemes and light/dark like the rest of the app.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QImageReader, QPainter, QPalette, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QLabel, QListView, QListWidget, QListWidgetItem,
    QPushButton, QSizePolicy, QSplitter, QSplitterHandle, QStackedWidget, QVBoxLayout, QWidget,
)
from shiboken6 import isValid as shiboken_is_valid

from .. import motion, ui_style
from .image_preview import HINT, MAX_ZOOM, MIN_ZOOM, CONTROL_HEIGHT, ImageCanvas

THUMB = 120
THUMBS_PER_TICK = 4


def read_pixmap(path: Path):
    """``(QPixmap, error text)``; honours the EXIF turn like View Large."""
    reader = QImageReader(str(path))
    reader.setAutoTransform(True)
    image = reader.read()
    if image.isNull():
        return QPixmap(), reader.errorString()
    return QPixmap.fromImage(image), ""


def read_thumbnail(path: Path, size: int = THUMB) -> QIcon:
    reader = QImageReader(str(path))
    reader.setAutoTransform(True)
    full = reader.size()
    if full.isValid() and (full.width() > size * 2 or full.height() > size * 2):
        reader.setScaledSize(full.scaled(size * 2, size * 2, Qt.KeepAspectRatio))       # decode small: cheap for JPEG and friends
    image = reader.read()
    if image.isNull():
        return QIcon()
    pixmap = QPixmap.fromImage(image).scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    return QIcon(pixmap)


def initial_pane_images(paths) -> tuple:
    """What the two panes show first: with exactly two images both open (first left, second right), otherwise both list."""
    paths = list(paths)
    if len(paths) == 2:
        return paths[0], paths[1]
    return None, None


# ---- the bar between the panes ---------------------------------------------------------------------------------------
class _Handle(QSplitterHandle):
    def mouseDoubleClickEvent(self, event):                      # noqa: N802 (Qt name)
        if event.button() == Qt.LeftButton:
            self.splitter().reset_sizes()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def paintEvent(self, event):                                 # noqa: N802
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.Antialiasing, True)
            palette = self.palette()
            hot = self.underMouse() or bool(self.property("dragging"))
            color = palette.color(QPalette.Highlight if hot else QPalette.Mid)
            painter.setPen(Qt.NoPen)
            painter.setBrush(color)
            r = self.rect()
            painter.drawRoundedRect(r.center().x() - 1.5, r.top() + 10, 3, max(0, r.height() - 20), 1.5, 1.5)
        finally:
            painter.end()

    def mousePressEvent(self, event):                            # noqa: N802
        self.setProperty("dragging", True)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):                          # noqa: N802
        self.setProperty("dragging", False)
        super().mouseReleaseEvent(event)
        self.update()

    def enterEvent(self, event):                                 # noqa: N802
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event):                                 # noqa: N802
        super().leaveEvent(event)
        self.update()


class CompareSplitter(QSplitter):
    def __init__(self, parent=None):
        super().__init__(Qt.Horizontal, parent)
        self.setChildrenCollapsible(False)
        self.setHandleWidth(10)

    def createHandle(self):                                      # noqa: N802
        handle = _Handle(self.orientation(), self)
        handle.setToolTip("Drag to resize the panes. Double-click to make them equal again.")
        handle.setCursor(Qt.SplitHCursor)
        return handle

    def reset_sizes(self):
        total = sum(self.sizes()) or self.width()
        self.setSizes([total // 2, total - total // 2])


class _ActiveBar(QWidget):
    """A thin line in the accent colour over the active pane."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(3)
        self._on = False

    def set_active(self, on: bool):
        if on != self._on:
            self._on = on
            self.update()

    def paintEvent(self, event):                                 # noqa: N802
        if not self._on:
            return
        painter = QPainter(self)
        try:
            painter.fillRect(self.rect(), self.palette().color(QPalette.Highlight))
        finally:
            painter.end()


# ---- one pane --------------------------------------------------------------------------------------------------------
class ComparePane(QWidget):
    """Either the list of all images or one image (with zoom and pan)."""
    activated = Signal(object)          # this pane became the active one
    image_chosen = Signal(object, object)       # (pane, path)
    zoom_changed = Signal(object, float, bool)  # (pane, scale, is_fit)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.path: Path | None = None
        self.canvas: ImageCanvas | None = None
        self.setMinimumWidth(180)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.accent = _ActiveBar()
        root.addWidget(self.accent)
        self.title = QLabel("Pick an image")
        self.title.setObjectName("previewInfo")
        self.title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)      # a long name never widens the pane
        self.title.setContentsMargins(8, 6, 8, 6)
        root.addWidget(self.title)
        self.stack = QStackedWidget()
        root.addWidget(self.stack, 1)

        self.list = QListWidget()
        self.list.setViewMode(QListView.IconMode)
        self.list.setResizeMode(QListView.Adjust)
        self.list.setMovement(QListView.Static)
        self.list.setIconSize(QSize(THUMB, THUMB))
        self.list.setGridSize(QSize(THUMB + 24, THUMB + 38))
        self.list.setWordWrap(True)
        self.list.setUniformItemSizes(True)
        self.list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.list.setFrameShape(QFrame.NoFrame)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.itemClicked.connect(self._item_clicked)
        self.list.itemActivated.connect(self._item_clicked)
        self.stack.addWidget(self.list)

        self.viewer = QWidget()
        self.viewer_layout = QVBoxLayout(self.viewer)
        self.viewer_layout.setContentsMargins(0, 0, 0, 0)
        self.stack.addWidget(self.viewer)
        for widget in (self, self.list, self.list.viewport()):
            widget.installEventFilter(self)

    # -- list -------------------------------------------------------------------------------------------------------
    def set_items(self, paths, icons: dict):
        self.list.clear()
        for path in paths:
            item = QListWidgetItem(icons.get(path) or QIcon(), path.name)
            item.setData(Qt.UserRole, str(path))
            item.setToolTip(str(path))
            item.setSizeHint(QSize(THUMB + 20, THUMB + 34))
            self.list.addItem(item)

    def add_item(self, path: Path, icon):
        item = QListWidgetItem(icon or QIcon(), path.name)
        item.setData(Qt.UserRole, str(path))
        item.setToolTip(str(path))
        item.setSizeHint(QSize(THUMB + 20, THUMB + 34))
        self.list.addItem(item)

    def set_icon(self, path: Path, icon):
        for row in range(self.list.count()):
            item = self.list.item(row)
            if item.data(Qt.UserRole) == str(path):
                item.setIcon(icon)
                return

    def _item_clicked(self, item):
        self.activated.emit(self)
        self.image_chosen.emit(self, Path(item.data(Qt.UserRole)))

    # -- viewer -----------------------------------------------------------------------------------------------------
    def show_list(self):
        self._drop_canvas()
        self.path = None
        self.title.setText("Pick an image")
        self.stack.setCurrentWidget(self.list)

    def show_image(self, path: Path, settings=None):
        self._drop_canvas()
        pixmap, error = read_pixmap(Path(path))
        self.path = Path(path)
        canvas = ImageCanvas(pixmap, self.viewer)
        canvas.setObjectName("previewCanvas")
        canvas.zoom_changed.connect(lambda scale, fit, pane=self: pane.zoom_changed.emit(pane, scale, fit))
        canvas.installEventFilter(self)
        canvas.viewport().installEventFilter(self)
        self.canvas = canvas
        self.viewer_layout.addWidget(canvas)
        if pixmap.isNull():
            text = canvas.scene().addText(f"Could not load image: {self.path.name}" + (f" ({error})" if error else ""))
            text.setDefaultTextColor(self.palette().color(QPalette.Text))
            canvas.scene().setSceneRect(text.boundingRect())
            self.title.setText(self.path.name)
        else:
            self.title.setText(f"{self.path.name}   {pixmap.width()} × {pixmap.height()} px")
        self.title.setToolTip(str(self.path))
        self.stack.setCurrentWidget(self.viewer)
        canvas.show()
        motion.fade_in(self.viewer, settings, key="viewer.fade")
        QTimer.singleShot(0, self._fit_after_layout)
        self.zoom_changed.emit(self, canvas.scale_factor, True)

    def _fit_after_layout(self):
        if self.canvas is not None and shiboken_is_valid(self.canvas) and self.canvas.is_fit:
            self.canvas.fit_to_window()

    def _drop_canvas(self):
        if self.canvas is not None and shiboken_is_valid(self.canvas):
            self.viewer_layout.removeWidget(self.canvas)
            self.canvas.deleteLater()                         # the full-size picture is freed now, not when the window closes
        self.canvas = None

    def has_image(self) -> bool:
        return self.canvas is not None and self.path is not None

    def set_active(self, on: bool):
        self.accent.set_active(on)
        font = self.title.font()
        font.setBold(bool(on))
        self.title.setFont(font)

    def eventFilter(self, obj, event):                           # noqa: N802
        if event.type() in (QEvent.MouseButtonPress, QEvent.FocusIn):
            self.activated.emit(self)
        return False


# ---- choose images to add --------------------------------------------------------------------------------------------
class AddImagesDialog(QDialog):
    """Pick more images of the dataset for the comparison (the ones already in it are not listed)."""

    def __init__(self, paths, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Add Images to Compare")
        self.resize(560, 520)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Choose the images to add (Ctrl/Shift for several):"))
        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        for path in paths:
            item = QListWidgetItem(path.name)
            item.setData(Qt.UserRole, str(path))
            item.setToolTip(str(path))
            self.list.addItem(item)
        self.list.itemDoubleClicked.connect(lambda _item: self.accept())
        layout.addWidget(self.list, 1)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.add_button = self.buttons.addButton("Add", QDialogButtonBox.AcceptRole)
        self.add_button.setObjectName("primaryAction")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

    def chosen(self) -> list:
        return [Path(item.data(Qt.UserRole)) for item in self.list.selectedItems()]


# ---- the window ------------------------------------------------------------------------------------------------------
class CompareDialog(QDialog):
    def __init__(self, paths, all_paths=(), parent=None, settings=None):
        super().__init__(parent)
        self._settings = settings
        self.paths: list[Path] = []
        for path in paths:
            if Path(path) not in self.paths:
                self.paths.append(Path(path))
        self.all_paths = [Path(p) for p in all_paths]
        self._icons: dict = {}
        self._thumb_queue: list = []
        self.active: ComparePane | None = None
        self.setWindowTitle("Compare Images — Dataset Studio")
        self.setWindowFlag(Qt.WindowMinimizeButtonHint, True)
        self.setWindowFlag(Qt.WindowMaximizeButtonHint, True)
        self.setMinimumSize(720, 480)
        self.resize(self._start_size(parent))
        self.setFocusPolicy(Qt.StrongFocus)

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)
        self.splitter = CompareSplitter()
        self.left, self.right = ComparePane(), ComparePane()
        for pane in (self.left, self.right):
            ui_style.make_card(pane, "managerCard")
            pane.image_chosen.connect(self._pane_choice)
            pane.activated.connect(self._set_active)
            pane.zoom_changed.connect(self._pane_zoom)
            self.splitter.addWidget(pane)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 1)
        root.addWidget(self.splitter, 1)
        root.addWidget(self._build_bar())

        for pane in (self.left, self.right):
            pane.set_items(self.paths, self._icons)
        first, second = initial_pane_images(self.paths)
        if first is not None:
            self.left.show_image(first, settings)
            self.right.show_image(second, settings)
        self._set_active(self.left)
        self._queue_thumbnails(self.paths)
        QTimer.singleShot(0, self.splitter.reset_sizes)

    # -- build ------------------------------------------------------------------------------------------------------
    def _build_bar(self):
        bar = QWidget()
        bar.setObjectName("previewBar")
        row = QHBoxLayout(bar)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.count_label = QLabel()
        self.count_label.setObjectName("mutedLabel")
        self.count_label.setToolTip(HINT)
        row.addWidget(self.count_label, 1)

        def button(text, tip, handler):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.setMinimumHeight(CONTROL_HEIGHT)
            b.setFocusPolicy(Qt.NoFocus)             # keys always go to the picture
            b.clicked.connect(handler)
            return b
        self.add_button = button("Add", "Add more images of the dataset to the comparison", self.add_images)
        self.images_button = button("Images", "Show the list of images in the active pane", self.show_images_list)
        self.switch_button = button("Switch", "Swap the left and the right pane", self.switch_panes)
        self.minimize_button = button("Minimize", "Minimise this window", self.showMinimized)
        for b in (self.add_button, self.images_button, self.switch_button, self.minimize_button):
            row.addWidget(b)
        row.addSpacing(12)
        self.zoom_out_button = button("−", "Zoom out  (Ctrl + wheel down, −, Ctrl + Down)", lambda: self._zoom(-1))
        self.zoom_value_label = QLabel("—")
        self.zoom_value_label.setMinimumWidth(64)
        self.zoom_value_label.setAlignment(Qt.AlignCenter)
        self.zoom_value_label.setToolTip(HINT)
        self.zoom_in_button = button("+", "Zoom in  (Ctrl + wheel up, +, Ctrl + Up)", lambda: self._zoom(1))
        self.fit_button = button("Fit", "Fit the whole picture in its pane  (0, F, or double-click)", self._fit)
        self.fit_button.setCheckable(True)
        self.actual_button = button("100%", "Actual size  (1)", self._actual)
        for b in (self.zoom_out_button, self.zoom_in_button):
            b.setMinimumWidth(CONTROL_HEIGHT + 6)
        for w in (self.zoom_out_button, self.zoom_value_label, self.zoom_in_button, self.fit_button, self.actual_button):
            row.addWidget(w)
        row.addSpacing(12)
        close = button("Close", "Close  (Esc)", self.accept)
        row.addWidget(close)
        self._refresh_bar()
        return bar

    @staticmethod
    def _start_size(parent) -> QSize:
        from PySide6.QtGui import QGuiApplication
        screen = (parent.screen() if parent is not None else None) or QGuiApplication.primaryScreen()
        if screen is None:
            return QSize(1300, 800)
        area = screen.availableGeometry()
        return QSize(max(720, int(area.width() * 0.85)), max(480, int(area.height() * 0.85)))

    # -- thumbnails: a few per timer tick so the window opens at once ---------------------------------------------------
    def _queue_thumbnails(self, paths):
        self._thumb_queue.extend(p for p in paths if p not in self._icons and p not in self._thumb_queue)
        if self._thumb_queue:
            QTimer.singleShot(0, self._thumbnail_tick)

    def _thumbnail_tick(self):
        if not shiboken_is_valid(self):
            return
        for _ in range(THUMBS_PER_TICK):
            if not self._thumb_queue:
                return
            path = self._thumb_queue.pop(0)
            icon = read_thumbnail(path)
            self._icons[path] = icon
            self.left.set_icon(path, icon)
            self.right.set_icon(path, icon)
        if self._thumb_queue:
            QTimer.singleShot(5, self._thumbnail_tick)

    # -- actions ----------------------------------------------------------------------------------------------------
    def _pane_choice(self, pane, path):
        pane.show_image(path, self._settings)
        self._set_active(pane)

    def _set_active(self, pane):
        if pane is self.active or not shiboken_is_valid(pane):
            return
        self.active = pane
        for other in (self.left, self.right):
            other.set_active(other is pane)
        self._refresh_bar()

    def show_images_list(self):
        pane = self.active or self.left
        pane.show_list()
        self._refresh_bar()

    def switch_panes(self):
        """Swap the two panes: each picture keeps its zoom and its place in the picture, only the side changes."""
        sizes = self.splitter.sizes()
        self.splitter.insertWidget(0, self.splitter.widget(1))
        self.left, self.right = self.right, self.left
        self.splitter.setSizes(list(reversed(sizes)))
        self._refresh_bar()

    def add_images(self):
        pool = [p for p in self.all_paths if p not in self.paths]
        if not pool:
            return
        dialog = AddImagesDialog(pool, self)
        if dialog.exec() != QDialog.Accepted:
            return
        added = [p for p in dialog.chosen() if p not in self.paths]
        if not added:
            return
        for path in added:
            self.paths.append(path)
            self.left.add_item(path, None)
            self.right.add_item(path, None)
        self._queue_thumbnails(added)
        for pane in (self.left, self.right):          # a pane with no picture yet takes the next added one
            if not pane.has_image() and added:
                pane.show_image(added.pop(0), self._settings)
        self._refresh_bar()

    # -- zoom (the same keys and buttons as View Large, on the active pane) ----------------------------------------------
    def _canvas(self):
        pane = self.active
        return pane.canvas if pane is not None and pane.has_image() and shiboken_is_valid(pane.canvas) else None

    def _zoom(self, steps):
        canvas = self._canvas()
        if canvas is not None:
            canvas.zoom_by(steps)

    def _fit(self):
        canvas = self._canvas()
        if canvas is not None:
            canvas.fit_to_window()

    def _actual(self):
        canvas = self._canvas()
        if canvas is not None:
            canvas.actual_size()

    def _pane_zoom(self, pane, scale, is_fit):
        if pane is self.active:
            self._refresh_bar()

    def _refresh_bar(self):
        if not hasattr(self, "zoom_value_label"):
            return
        canvas = self._canvas()
        has = canvas is not None
        self.zoom_value_label.setText(f"{round(canvas.scale_factor * 100)}%" if has else "—")
        self.fit_button.setChecked(bool(has and canvas.is_fit))
        self.zoom_out_button.setEnabled(has and canvas.scale_factor > MIN_ZOOM + 1e-9)
        self.zoom_in_button.setEnabled(has and canvas.scale_factor < MAX_ZOOM - 1e-9)
        self.fit_button.setEnabled(has)
        self.actual_button.setEnabled(has)
        self.images_button.setEnabled(self.active is not None and self.active.has_image())
        self.add_button.setEnabled(any(p not in self.paths for p in self.all_paths))
        self.count_label.setText(f"{len(self.paths)} images to compare")

    def keyPressEvent(self, event):                              # noqa: N802
        canvas = self._canvas()
        if canvas is not None and canvas.handle_zoom_key(event):
            return
        super().keyPressEvent(event)
