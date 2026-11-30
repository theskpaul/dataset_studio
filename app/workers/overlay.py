from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPalette
from .. import motion
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QPushButton, QWidget


class ProcessingOverlay(QWidget):
    """Visual feedback while an AI operation runs: an accent glow at the top and a small card with a Stop button.

    Since 2.15.0 it never blocks the window. The glow is transparent for the mouse (clicks go to whatever is below),
    and the card is a separate small widget, so toolbar, menus, strip and caption box all keep working while a job runs.
    Before, the whole window was covered by a widget that swallowed every click and had no way to stop the job.
    """

    stop_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        # The card is a sibling, not a child: a child of a mouse-transparent widget would not get clicks either.
        self.card = QFrame(parent)
        self.card.setObjectName("processingCard")
        self.card.setAutoFillBackground(True)
        row = QHBoxLayout(self.card)
        row.setContentsMargins(14, 8, 8, 8)
        row.setSpacing(12)
        self.label = QLabel("Generating AI text…", self.card)
        font = self.label.font()
        font.setPointSize(max(11, font.pointSize() + 2))
        font.setWeight(QFont.DemiBold)
        self.label.setFont(font)
        row.addWidget(self.label)
        self.stop_button = QPushButton("Stop", self.card)
        self.stop_button.setToolTip("Stop generating (nothing is saved)")
        self.stop_button.setCursor(Qt.PointingHandCursor)
        self.stop_button.clicked.connect(self._stop_clicked)
        row.addWidget(self.stop_button)
        self._update_label_appearance()
        super().hide()
        self.card.hide()

    # ---- stop -------------------------------------------------------------------------------------------------------
    def _stop_clicked(self):
        self.stop_button.setEnabled(False)
        self.stop_button.setText("Stopping…")
        self.stop_requested.emit()

    def set_stoppable(self, enabled=True):
        self.stop_button.setVisible(bool(enabled))
        self.stop_button.setEnabled(True)
        self.stop_button.setText("Stop")

    # ---- look -------------------------------------------------------------------------------------------------------
    def _update_label_appearance(self):
        app = QApplication.instance()
        if app is None:
            return
        palette = QPalette(app.palette())
        window = palette.color(QPalette.Window)
        text = palette.color(QPalette.WindowText)
        bg = QColor(window)
        bg.setAlpha(240)
        card_palette = QPalette(self.card.palette())
        card_palette.setColor(QPalette.Window, bg)
        card_palette.setColor(QPalette.WindowText, text)
        card_palette.setColor(QPalette.Text, text)
        self.card.setPalette(card_palette)
        radius = int(app.property("ds_corner_radius") or 4) + 4
        accent = self._accent_color().name()
        self.card.setStyleSheet(
            f"QFrame#processingCard {{ border: 1px solid {accent}; border-radius: {radius}px; }}"
            "QFrame#processingCard QLabel { background: transparent; }"
        )

    def _position_label(self):
        """Put the card at the top centre, over the glow (the work area stays free)."""
        self.card.adjustSize()
        self.card.move(max(0, (self.width() - self.card.width()) // 2), 14)

    # ---- show / hide the pair ---------------------------------------------------------------------------------------
    def show(self):
        self._update_label_appearance()
        super().show()
        self.card.show()
        self._position_label()
        self.raise_()
        motion.fade_in(self.card, None, duration=160, start=0.0, key="overlay.fade")       # appears softly (nothing when motion is off)

    def hide(self):
        super().hide()
        self.card.hide()

    def raise_(self):
        super().raise_()
        self.card.raise_()

    def setGeometry(self, *args):
        super().setGeometry(*args)
        self._position_label()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._position_label()

    @staticmethod
    def _accent_color():
        app = QApplication.instance()
        if app is not None:
            use_system = bool(app.property("use_system_accent_color"))
            if use_system:
                color = app.palette().color(QPalette.Highlight)
                if color.isValid() and color.alpha() > 0:
                    return color

            value = app.property("manual_accent_color")
            if value:
                color = QColor(str(value))
                if color.isValid():
                    return color

        return QColor(120, 0, 0)

    def paintEvent(self, event):
        painter = QPainter(self)
        accent = self._accent_color()
        # A soft glow from the top edge; it only shows that something is running.
        gradient = QLinearGradient(0, 0, 0, self.height() * 0.45)
        c0 = QColor(accent); c0.setAlpha(150)
        c1 = QColor(accent); c1.setAlpha(45)
        c2 = QColor(accent); c2.setAlpha(0)
        gradient.setColorAt(0.0, c0)
        gradient.setColorAt(0.35, c1)
        gradient.setColorAt(0.8, c2)
        painter.fillRect(self.rect(), gradient)
