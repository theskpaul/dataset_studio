from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication, QImageReader, QPainter, QPalette, QPixmap
from PySide6.QtWidgets import (
    QDialog, QFrame, QGraphicsScene, QGraphicsView, QHBoxLayout, QLabel, QPushButton, QSizePolicy,
    QVBoxLayout, QWidget,
)

MIN_ZOOM = 0.05          # 5 %
MAX_ZOOM = 16.0          # 1600 %
ZOOM_STEP = 1.25         # one wheel notch / one key press
PIXEL_VIEW_ZOOM = 3.0    # from 300 % up, show real pixels instead of smoothing them
CONTROL_HEIGHT = 30

HINT = (
    "Zoom: Ctrl + mouse wheel, + / −, Ctrl + Up / Down, or the buttons\n"
    "Fit to window: 0 or F, or double-click\n"
    "Actual size (100 %): 1, or double-click again\n"
    "Move around: drag with the mouse, arrow keys, wheel (Shift + wheel = sideways)\n"
    "Close: Esc"
)


def clamp_zoom(value: float) -> float:
    return max(MIN_ZOOM, min(MAX_ZOOM, float(value)))


def fit_zoom(view_width: int, view_height: int, image_width: int, image_height: int) -> float:
    """Scale at which the whole image fits the viewer: the side that is tighter (relative to the viewer) decides."""
    if min(view_width, view_height, image_width, image_height) <= 0:
        return 1.0
    return clamp_zoom(min(view_width / image_width, view_height / image_height))


class ImageCanvas(QGraphicsView):
    """The picture, with fit / zoom / pan. ``zoom_changed(scale, is_fit)`` fires after every change."""

    zoom_changed = Signal(float, bool)

    def __init__(self, pixmap: QPixmap, parent=None):
        super().__init__(parent)
        self._pixmap = pixmap
        self._scale = 1.0
        self._fit_mode = True
        scene = QGraphicsScene(self)
        self._item = scene.addPixmap(pixmap)
        self._item.setTransformationMode(Qt.SmoothTransformation)
        scene.setSceneRect(self._item.boundingRect())
        self.setScene(scene)
        self.setFrameShape(QFrame.NoFrame)
        self.setAlignment(Qt.AlignCenter)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorViewCenter)
        self.setResizeAnchor(QGraphicsView.AnchorViewCenter)
        self.setRenderHint(QPainter.SmoothPixmapTransform, True)
        self.setFocusPolicy(Qt.StrongFocus)
        self._set_scrollbars(False)
        self._sync_background()

    # ---- state ---------------------------------------------------------------------------
    @property
    def scale_factor(self) -> float:
        return self._scale

    @property
    def is_fit(self) -> bool:
        return self._fit_mode

    def has_image(self) -> bool:
        return not self._pixmap.isNull()

    # ---- the three ways to size the picture -----------------------------------------------
    def fit_to_window(self):
        """Whole picture visible: its tighter side touches the edge of the window."""
        if not self.has_image():
            return
        self._fit_mode = True
        self._set_scrollbars(False)
        self._apply_fit()
        self.zoom_changed.emit(self._scale, True)

    def _apply_fit(self):
        size = self.viewport().size()
        if size.width() <= 1 or size.height() <= 1:
            return                                     # not laid out yet; resizeEvent fits again
        scale = fit_zoom(size.width(), size.height(), self._pixmap.width(), self._pixmap.height())
        self._set_transform(scale)
        self.centerOn(self._item)

    def actual_size(self, anchor_cursor: bool = False):
        self.zoom_to(1.0, anchor_cursor)

    def zoom_by(self, steps: float, anchor_cursor: bool = False):
        self.zoom_to(self._scale * (ZOOM_STEP ** steps), anchor_cursor)

    def zoom_to(self, scale: float, anchor_cursor: bool = False):
        if not self.has_image():
            return
        scale = clamp_zoom(scale)
        if not self._fit_mode and abs(scale - self._scale) < 1e-9:
            return
        if self._fit_mode:
            self._fit_mode = False
            self._set_scrollbars(True)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse if anchor_cursor else QGraphicsView.AnchorViewCenter)
        factor = scale / self._scale
        self.scale(factor, factor)
        self._scale = scale
        self._update_sampling()
        self.zoom_changed.emit(self._scale, False)

    def toggle_fit_and_actual(self, anchor_cursor: bool = False):
        """Double-click: fit -> 100 % -> fit."""
        if self._fit_mode or abs(self._scale - 1.0) > 1e-9:
            self.actual_size(anchor_cursor)
        else:
            self.fit_to_window()

    def _set_transform(self, scale: float):
        self.resetTransform()
        self.scale(scale, scale)
        self._scale = scale
        self._update_sampling()

    def _set_scrollbars(self, needed: bool):
        policy = Qt.ScrollBarAsNeeded if needed else Qt.ScrollBarAlwaysOff
        self.setHorizontalScrollBarPolicy(policy)
        self.setVerticalScrollBarPolicy(policy)

    def _update_sampling(self):
        mode = Qt.FastTransformation if self._scale >= PIXEL_VIEW_ZOOM else Qt.SmoothTransformation
        if self._item.transformationMode() != mode:
            self._item.setTransformationMode(mode)

    # ---- input ---------------------------------------------------------------------------
    def handle_zoom_key(self, event) -> bool:
        """Keyboard zoom, shared with the dialog so it works whichever widget has focus."""
        key, mods = event.key(), event.modifiers()
        ctrl = bool(mods & Qt.ControlModifier)
        if mods & (Qt.AltModifier | Qt.MetaModifier):
            return False
        if key in (Qt.Key_Plus, Qt.Key_Equal) or (ctrl and key == Qt.Key_Up):
            self.zoom_by(1)
        elif key in (Qt.Key_Minus, Qt.Key_Underscore) or (ctrl and key == Qt.Key_Down):
            self.zoom_by(-1)
        elif key in (Qt.Key_0, Qt.Key_F) and not (mods & Qt.ShiftModifier):
            self.fit_to_window()
        elif key == Qt.Key_1 and not (mods & Qt.ShiftModifier):
            self.actual_size()
        else:
            return False
        event.accept()
        return True

    def keyPressEvent(self, event):
        if self.handle_zoom_key(event):
            return
        super().keyPressEvent(event)

    def wheelEvent(self, event):
        delta = event.angleDelta().y() or event.angleDelta().x()
        if event.modifiers() & Qt.ControlModifier:
            if delta:
                self.zoom_by(delta / 120.0, anchor_cursor=True)
            event.accept()
            return
        if event.modifiers() & Qt.ShiftModifier and delta:
            bar = self.horizontalScrollBar()
            bar.setValue(bar.value() - delta)
            event.accept()
            return
        super().wheelEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.toggle_fit_and_actual(anchor_cursor=True)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def viewportEvent(self, event):
        if event.type() == QEvent.NativeGesture and event.gestureType() == Qt.ZoomNativeGesture:
            self.zoom_to(self._scale * (1.0 + event.value()), anchor_cursor=True)   # touchpad pinch
            return True
        return super().viewportEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._fit_mode and self.has_image():
            self._apply_fit()                      # stay fitted while the window is resized
            self.zoom_changed.emit(self._scale, True)

    # ---- look ----------------------------------------------------------------------------
    def _sync_background(self):
        base = self.palette().color(QPalette.Base)
        self.setBackgroundBrush(base.darker(115) if base.lightness() > 128 else base.darker(130))

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.PaletteChange, QEvent.ApplicationPaletteChange):
            self._sync_background()


class ImagePreviewDialog(QDialog):
    """Large image viewer: opens fitted to the window, zooms with the mouse or the keyboard."""

    def __init__(self, image_path: Path, parent=None):
        super().__init__(parent)
        self.image_path = Path(image_path)
        self.setWindowTitle(f"Image Preview — {self.image_path.name}")
        self.setMinimumSize(560, 420)
        self.resize(self._start_size(parent))
        self.setFocusPolicy(Qt.StrongFocus)

        reader = QImageReader(str(self.image_path))
        reader.setAutoTransform(True)                  # honour the EXIF turn, like the main viewer
        image = reader.read()
        self._error = "" if not image.isNull() else reader.errorString()
        self._pixmap = QPixmap.fromImage(image) if not image.isNull() else QPixmap()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.canvas = ImageCanvas(self._pixmap, self)
        self.canvas.setObjectName("previewCanvas")
        self.canvas.zoom_changed.connect(self._zoom_changed)
        layout.addWidget(self.canvas, 1)

        bar = QWidget()
        bar.setObjectName("previewBar")
        controls = QHBoxLayout(bar)
        controls.setContentsMargins(12, 8, 12, 8)
        controls.setSpacing(6)
        self.info_label = QLabel()
        self.info_label.setObjectName("previewInfo")
        self.info_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)   # a long name never widens the window
        self.info_label.setToolTip(HINT)
        controls.addWidget(self.info_label, 1)

        self.zoom_out_button = QPushButton("−")
        self.zoom_out_button.setToolTip("Zoom out  (Ctrl + wheel down, −, Ctrl + Down)")
        self.zoom_value_label = QLabel("100%")
        self.zoom_value_label.setMinimumWidth(64)
        self.zoom_value_label.setAlignment(Qt.AlignCenter)
        self.zoom_value_label.setToolTip(HINT)
        self.zoom_in_button = QPushButton("+")
        self.zoom_in_button.setToolTip("Zoom in  (Ctrl + wheel up, +, Ctrl + Up)")
        self.fit_button = QPushButton("Fit")
        self.fit_button.setCheckable(True)
        self.fit_button.setToolTip("Fit the whole picture in the window  (0, F, or double-click)")
        self.actual_button = QPushButton("100%")
        self.actual_button.setToolTip("Actual size, one image pixel per screen pixel  (1)")
        close_button = QPushButton("Close")
        close_button.setToolTip("Close  (Esc)")
        for button in (self.zoom_out_button, self.zoom_in_button, self.fit_button, self.actual_button, close_button):
            button.setMinimumHeight(CONTROL_HEIGHT)
            button.setFocusPolicy(Qt.NoFocus)          # keys always go to the picture, never to a button
        for button in (self.zoom_out_button, self.zoom_in_button):
            button.setMinimumWidth(CONTROL_HEIGHT + 6)
        self.zoom_out_button.clicked.connect(lambda: self.canvas.zoom_by(-1))
        self.zoom_in_button.clicked.connect(lambda: self.canvas.zoom_by(1))
        self.fit_button.clicked.connect(self.canvas.fit_to_window)
        self.actual_button.clicked.connect(lambda: self.canvas.actual_size())
        close_button.clicked.connect(self.accept)
        for widget in (self.zoom_out_button, self.zoom_value_label, self.zoom_in_button, self.fit_button,
                       self.actual_button, close_button):
            controls.addWidget(widget)
        layout.addWidget(bar)

        self._fill_info()
        if self._pixmap.isNull():
            self._show_load_error()
        else:
            self._zoom_changed(1.0, True)

    # ---- sizing --------------------------------------------------------------------------
    @staticmethod
    def _start_size(parent) -> QSize:
        """About 85 % of the screen, so a large picture starts large."""
        screen = parent.screen() if parent is not None else None
        screen = screen or QGuiApplication.primaryScreen()
        if screen is None:
            return QSize(1200, 800)
        area = screen.availableGeometry()
        return QSize(max(640, int(area.width() * 0.85)), max(480, int(area.height() * 0.85)))

    def showEvent(self, event):
        super().showEvent(event)
        self.canvas.setFocus()
        if self.canvas.is_fit:
            QTimer.singleShot(0, self._refit_after_layout)

    def _refit_after_layout(self):
        if self.canvas.is_fit:
            self.canvas.fit_to_window()

    # ---- text and button state ------------------------------------------------------------
    def _fill_info(self):
        if self._pixmap.isNull():
            self.info_label.setText(self.image_path.name)
            return
        self.info_label.setText(f"{self.image_path.name}   {self._pixmap.width()} × {self._pixmap.height()} px")

    def _show_load_error(self):
        reason = f" ({self._error})" if self._error else ""
        text = self.canvas.scene().addText(f"Could not load image: {self.image_path.name}{reason}")
        text.setDefaultTextColor(self.palette().color(QPalette.Text))
        self.canvas.scene().setSceneRect(text.boundingRect())
        for button in (self.zoom_out_button, self.zoom_in_button, self.fit_button, self.actual_button):
            button.setEnabled(False)
        self.zoom_value_label.setText("—")

    def _zoom_changed(self, scale: float, is_fit: bool):
        self.zoom_value_label.setText(f"{round(scale * 100)}%")
        self.fit_button.setChecked(is_fit)
        self.zoom_out_button.setEnabled(scale > MIN_ZOOM + 1e-9)
        self.zoom_in_button.setEnabled(scale < MAX_ZOOM - 1e-9)

    # ---- keyboard ------------------------------------------------------------------------
    def keyPressEvent(self, event):
        if self.canvas.handle_zoom_key(event):
            return
        super().keyPressEvent(event)
