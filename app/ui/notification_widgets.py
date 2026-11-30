"""The notification bar (bottom left of the window) and the list that opens from it.

The bar always shows the newest message, or the first running job with a small progress bar.
Clicking it opens a popup with every running job (each with a Stop button) and the recent messages.
All state lives in ``app/notifications.py``; these widgets only draw it.
"""
from __future__ import annotations

import time

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QPainter, QPalette
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton,
    QSizePolicy, QToolButton, QVBoxLayout, QWidget,
)
from .themed_progress import ThemedProgressBar
from shiboken6 import isValid as shiboken_is_valid

from ..notifications import NotificationCenter

# Breeze's own state colours, so the dot reads the same as in the rest of a KDE session.
KIND_COLORS = {"error": "#da4453", "warning": "#f67400", "success": "#27ae60", "info": "#7f8c8d", "running": "#3daee9"}
KIND_SYMBOLS = {"error": "✕", "warning": "!", "success": "✓", "info": "•"}
BAR_TEXT_WIDTH = 460


def kind_color(kind):
    """Error and warning follow the colour scheme's danger / warning colours, like the rest of the app."""
    from PySide6.QtWidgets import QApplication
    from ..color_scheme import app_color
    fallback = KIND_COLORS.get(kind, KIND_COLORS["info"])
    if kind == "error":
        return app_color(QApplication.instance(), "danger", fallback).name()
    if kind == "warning":
        return app_color(QApplication.instance(), "warning", fallback).name()
    return fallback


def _dot_style(kind):
    return f"color: {kind_color(kind)}; font-size: 14px;"


class NotificationBar(QWidget):
    """Flat one-line button: coloured dot, newest message, tiny progress bar, count of running jobs."""

    def __init__(self, center: NotificationCenter, parent=None):
        super().__init__(parent)
        self.center = center
        self.popup = None
        self.setObjectName("notificationBar")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(2, 0, 2, 0)
        layout.setSpacing(6)
        self.dot = QLabel("●")
        self.dot.setStyleSheet(_dot_style("info"))
        self.button = QToolButton()
        self.button.setObjectName("notificationButton")
        self.button.setAutoRaise(True)
        self.button.setCursor(Qt.PointingHandCursor)
        self.button.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.button.setMinimumHeight(24)
        self.button.setMaximumWidth(BAR_TEXT_WIDTH + 24)
        self.button.setToolTip("Notifications and running jobs — click to open")
        self.button.clicked.connect(self.toggle_popup)
        self.progress = ThemedProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedSize(96, 8)
        self.progress.hide()
        self.badge = QLabel("")
        self.badge.setObjectName("notificationBadge")
        self.badge.hide()
        for widget in (self.dot, self.button, self.progress, self.badge):
            layout.addWidget(widget)
        self.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Preferred)
        center.changed.connect(self.refresh)
        self.refresh()

    def refresh(self):
        center = self.center
        text = center.headline().replace("\n", " ")
        metrics = self.button.fontMetrics()
        if metrics.horizontalAdvance(text) > BAR_TEXT_WIDTH:         # it would be cut at the right end, where the sizes are
            text = center.headline(short=True).replace("\n", " ")
        self.button.setText(metrics.elidedText(text, Qt.ElideRight, BAR_TEXT_WIDTH))
        self.button.setToolTip(text + "\n\nClick to see all notifications and running jobs.")
        self.dot.setStyleSheet(_dot_style(center.headline_kind()))
        fraction = center.headline_progress()
        if fraction is None:
            self.progress.hide()
        else:
            self.progress.show()
            if fraction < 0:
                self.progress.setRange(0, 0)               # busy bar
            else:
                self.progress.setRange(0, 1000)
                self.progress.setValue(int(fraction * 1000))
        running, problems = center.running_count, center.unread_problems
        if running or problems:
            self.badge.setText(f"{running} running" if running else f"{problems} to read")
            self.badge.show()
        else:
            self.badge.hide()
        popup = self.popup
        if popup is not None and shiboken_is_valid(popup) and popup.isVisible():
            popup.refresh()

    def toggle_popup(self):
        if self.popup is None or not shiboken_is_valid(self.popup):
            self.popup = NotificationPopup(self.center, self.window())
        if self.popup.isVisible():
            self.popup.close()
            return
        self.center.mark_read()
        self.popup.refresh()
        self.popup.show_above(self)


class NotificationPopup(QFrame):
    """Running jobs (with Stop) on top, recent messages below. Closes when you click elsewhere."""

    WIDTH = 500
    MAX_HEIGHT = 560

    def __init__(self, center: NotificationCenter, parent=None):
        super().__init__(parent, Qt.Popup | Qt.FramelessWindowHint)
        self.center = center
        self.radius = 6
        self.setObjectName("notificationPopup")
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setFixedWidth(self.WIDTH)
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 12)
        root.setSpacing(8)

        header = QHBoxLayout()
        title = QLabel("Notifications")
        title.setObjectName("sectionHeading")
        font = title.font()
        font.setBold(True)
        title.setFont(font)
        header.addWidget(title)
        header.addStretch(1)
        self.clear_button = QPushButton("Clear messages")
        self.clear_button.setMinimumHeight(28)
        self.clear_button.clicked.connect(center.clear_notes)
        header.addWidget(self.clear_button)
        root.addLayout(header)

        self.jobs_heading = QLabel("Running")
        self.jobs_heading.setObjectName("mutedLabel")
        root.addWidget(self.jobs_heading)
        self.jobs_layout = QVBoxLayout()
        self.jobs_layout.setSpacing(8)
        root.addLayout(self.jobs_layout)

        self.recent_heading = QLabel("Recent")
        self.recent_heading.setObjectName("mutedLabel")
        root.addWidget(self.recent_heading)
        self.list = QListWidget()
        self.list.setFrameShape(QFrame.NoFrame)
        self.list.setWordWrap(True)
        self.list.setSelectionMode(QListWidget.NoSelection)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setMinimumHeight(120)
        root.addWidget(self.list, 1)
        self._job_rows = {}

    # -- drawing -------------------------------------------------------------------------------
    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        palette = self.palette()
        fill = QColor(palette.color(QPalette.Window))
        fill.setAlpha(255)                                    # a popup must stay readable over anything
        painter.setBrush(fill)
        painter.setPen(palette.color(QPalette.Mid))
        painter.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), self.radius, self.radius)
        painter.end()

    # -- content -------------------------------------------------------------------------------
    def refresh(self):
        self._refresh_jobs()
        self._refresh_notes()
        self.layout().activate()
        old_height = self.height()
        self.setFixedHeight(min(self.MAX_HEIGHT, max(220, self.sizeHint().height())))
        if self.isVisible() and self.height() != old_height:
            self._place()          # a Qt popup keeps its top edge when the height changes: put the bottom edge back

    def _refresh_jobs(self):
        tasks = list(self.center.tasks)
        wanted = {task.id for task in tasks}
        for task_id in [i for i in self._job_rows if i not in wanted]:
            row = self._job_rows.pop(task_id)
            self.jobs_layout.removeWidget(row["frame"])
            row["frame"].deleteLater()
        for task in tasks:
            row = self._job_rows.get(task.id) or self._make_job_row(task)
            row["title"].setText(task.title)
            row["detail"].setText(f"{task.done}/{task.total}  " + task.detail if task.total and task.counting else task.detail)
            row["detail"].setVisible(bool(row["detail"].text()))
            bar = row["bar"]
            if task.fraction is None:
                bar.setRange(0, 0)
            else:
                bar.setRange(0, 1000)
                bar.setValue(int(task.fraction * 1000))
            button = row["stop"]
            button.setVisible(task.cancel is not None)
            button.setEnabled(task.can_stop)
            button.setText("Stopping…" if task.cancel_requested else "Stop")
        self.jobs_heading.setVisible(bool(tasks))

    def _make_job_row(self, task):
        frame = QFrame()
        frame.setObjectName("notificationJob")
        layout = QHBoxLayout(frame)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        text_box = QVBoxLayout()
        text_box.setSpacing(2)
        title = QLabel()
        font = title.font()
        font.setBold(True)
        title.setFont(font)
        detail = QLabel()
        detail.setWordWrap(True)
        detail.setObjectName("mutedLabel")
        bar = ThemedProgressBar()
        bar.setTextVisible(False)
        bar.setFixedHeight(8)
        for widget in (title, detail, bar):
            text_box.addWidget(widget)
        stop = QPushButton("Stop")
        stop.setMinimumHeight(28)
        stop.clicked.connect(lambda _checked=False, t=task: self.center.stop_task(t))
        layout.addLayout(text_box, 1)
        layout.addWidget(stop, 0, Qt.AlignVCenter)
        self.jobs_layout.addWidget(frame)
        row = {"frame": frame, "title": title, "detail": detail, "bar": bar, "stop": stop}
        self._job_rows[task.id] = row
        return row

    def _refresh_notes(self):
        notes = self.center.notes[-80:]
        self.list.setUpdatesEnabled(False)
        self.list.clear()
        for note in reversed(notes):
            stamp = time.strftime("%H:%M:%S", time.localtime(note.time))
            item = QListWidgetItem(f"{KIND_SYMBOLS.get(note.kind, '•')}  {stamp}   {note.text}")
            item.setForeground(QColor(KIND_COLORS.get(note.kind, KIND_COLORS["info"])) if note.kind in ("error", "warning") else self.palette().color(QPalette.Text))
            item.setToolTip(note.text)
            self.list.addItem(item)
        if not notes:
            empty = QListWidgetItem("Nothing yet.")
            empty.setFlags(Qt.NoItemFlags)
            self.list.addItem(empty)
        self.list.setUpdatesEnabled(True)
        self.clear_button.setEnabled(bool(notes))
        self.recent_heading.setVisible(True)

    # -- placement -----------------------------------------------------------------------------
    def show_above(self, anchor: QWidget):
        self._anchor = anchor
        self.adjustSize()
        self._place()
        self.show()
        self.raise_()

    def _place(self):
        """Put the popup just above its anchor. Its BOTTOM edge is what stays fixed, so a shorter or taller
        popup grows and shrinks upward from the bar instead of drifting away from it."""
        anchor = getattr(self, "_anchor", None)
        if anchor is None or not shiboken_is_valid(anchor):
            return
        origin = anchor.mapToGlobal(QPoint(0, 0))
        x, y = origin.x(), origin.y() - self.height() - 6
        screen = anchor.screen()
        if screen is not None:
            area = screen.availableGeometry()
            x = max(area.left() + 4, min(x, area.right() - self.width() - 4))
            y = max(area.top() + 4, y)
        self.move(x, y)
