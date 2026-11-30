from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt
from shiboken6 import isValid as shiboken_is_valid
from PySide6.QtWidgets import (
    QAbstractButton, QAbstractSpinBox, QComboBox, QDialog, QDialogButtonBox, QFrame, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QScrollArea, QSizePolicy, QSpinBox, QStackedWidget, QVBoxLayout, QWidget,
)

from ..ui.settings_nav import CategoryList

class WrapHeightFix(QObject):
    """Make a word-wrapped label ask for the height its text needs at its CURRENT width.

    Inside a scroll area a wrapped QLabel keeps the height it had at another width, so its first
    and last lines are cut off after a resize. Raising the minimum height to the real need makes
    the layout (and the scroll area) give it that room.
    """

    def eventFilter(self, label, event):
        if event.type() in (QEvent.Resize, QEvent.Show) and shiboken_is_valid(label):
            need = label.heightForWidth(label.width())
            if need > 0 and need != label.minimumHeight():
                label.setMinimumHeight(need)
        return False


CONTROL_HEIGHT = 30        # every button / combo box / field in Settings is at least this tall
GROUP_MARGINS = (12, 10, 12, 12)

# (page title, builder method names on the editor). Builders add one settings group each
# to the layout they are given (see app/main_window/settings_page.py).
PAGES = (
    ("General", ("_build_storage_settings", "_build_behavior_settings", "_build_session_settings", "_build_misc_settings")),
    ("Editor", ("_build_suggestion_settings", "_build_font_settings")),
    ("Appearance", ("_build_appearance_settings",)),
    ("Images && AI", ("_build_scaling_settings", "_build_rating_settings", "_build_model_settings")),
    ("Advanced", ("_build_diagnostics_settings",)),
    ("Experiments", ("_build_experiments_settings", "_build_flush_settings")),
)

# Icon name (drawn in app/ui/settings_nav.py) and the short grey line for each page of PAGES, by page title.
CATEGORY_INFO = {
    "General": ("general", "Storage, startup"),
    "Editor": ("editor", "Tags, fonts"),
    "Appearance": ("appearance", "Theme, colours"),
    "Images && AI": ("images", "Scaling, rating, models"),
    "Advanced": ("advanced", "Logging"),
    "Experiments": ("experiments", "Options, Final Flush"),
}


class SettingsDialog(QDialog):
    """Non-modal Settings window: category list on the left, one scrollable page per category.

    Built once, on first use, and then hidden/shown rather than destroyed, so the widgets the
    rest of the app keeps references to (``settings_auto_number`` ...) never dangle.
    """

    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor
        self.setWindowTitle("Settings")
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        self.setModal(False)
        self.resize(780, 560)
        self.setMinimumSize(560, 360)
        root = QVBoxLayout(self)
        body = QHBoxLayout()
        body.setSpacing(10)
        self.category_list = CategoryList(lambda: getattr(editor, "corner_radius", 4))
        self.stack = QStackedWidget()
        body.addWidget(self.category_list)
        body.addWidget(self.stack, 1)
        root.addLayout(body, 1)
        for title, builders in PAGES:
            icon, subtitle = CATEGORY_INFO.get(title, ("", ""))
            self.category_list.add_category(title.replace("&&", "&"), subtitle, icon)
            self.stack.addWidget(self._build_page(builders))
        self.category_list.currentRowChanged.connect(self._page_changed)
        buttons = QDialogButtonBox()
        self.reset_button = buttons.addButton("Reset", QDialogButtonBox.ResetRole)
        self.reset_button.setToolTip("Put the settings of the page that is open back to their defaults.")
        self.reset_button.clicked.connect(self.reset_current_page)
        buttons.addButton(QDialogButtonBox.Close)
        buttons.rejected.connect(self.close)
        root.addWidget(buttons)
        last = int(editor.settings.value("ui/settings_page", 0, type=int) or 0)
        self.category_list.setCurrentRow(min(max(last, 0), len(PAGES) - 1))

    def _build_page(self, builders):
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(4, 4, 8, 4)
        layout.setSpacing(10)
        for name in builders:
            getattr(self.editor, name)(layout)
        layout.addStretch(1)
        self._polish_page(content)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(content)
        return scroll

    @staticmethod
    def _polish_page(content):
        """Give every control room and let every group grow with its wrapped text.

        The groups were built with ``Maximum`` height and no minimum height on their buttons, so on
        the real session buttons came out 16-22 px tall (squashed) and wrapped notes were cut off
        at the top and bottom when the window was narrow.
        """
        for group in content.findChildren(QGroupBox):
            group.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
            layout = group.layout()
            if layout is not None:
                left, top, right, bottom = GROUP_MARGINS
                layout.setContentsMargins(left, top, right, bottom)
        for kind in (QAbstractButton, QComboBox, QLineEdit, QSpinBox):
            for widget in content.findChildren(kind):
                if kind is QAbstractButton and not hasattr(widget, "isCheckable"):
                    continue
                if kind is QLineEdit and isinstance(widget.parentWidget(), (QAbstractSpinBox, QComboBox)):
                    continue           # the editing part inside a spin or combo box: forcing its height pushed the number down
                if widget.__class__.__name__ in ("QCheckBox", "QRadioButton", "ToggleSwitch"):
                    widget.setMinimumHeight(24)
                else:
                    widget.setMinimumHeight(CONTROL_HEIGHT)
        for label in content.findChildren(QLabel):
            if label.wordWrap():
                label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.MinimumExpanding)
                label.setMinimumWidth(0)
                fixer = WrapHeightFix(label)
                label.installEventFilter(fixer)

    def show_page(self, page):
        """Select a page by index or by (case-insensitive) title."""
        if isinstance(page, str):
            titles = [t.replace("&&", "&").casefold() for t, _ in PAGES]
            page = titles.index(page.casefold()) if page.casefold() in titles else 0
        self.category_list.setCurrentRow(min(max(int(page), 0), len(PAGES) - 1))

    def reset_current_page(self, confirm=True):
        """Reset only the page that is open: its keys come from ``app/settings_registry.py``."""
        row = self.stack.currentIndex()
        title = PAGES[row][0].replace("&&", "&")
        if confirm and QMessageBox.question(self, f"Reset {title}", f"Put every setting on the \"{title}\" page back to its default?\n\nOther pages are not touched.") != QMessageBox.Yes:
            return False
        self.editor.reset_settings_page(row)
        old = self.stack.widget(row)
        self.stack.removeWidget(old)
        self.stack.insertWidget(row, self._build_page(PAGES[row][1]))     # rebuilt, so every control shows the new value
        self.stack.setCurrentIndex(row)
        old.deleteLater()
        return True

    def hideEvent(self, event):              # the window was closed: write what changed, once
        super().hideEvent(event)
        queue = getattr(self.editor, "settings_write_queue", None)
        if queue is not None:
            queue.flush()

    def _page_changed(self, row):
        if row < 0:
            return
        self.stack.setCurrentIndex(row)
        self.editor.settings.setValue("ui/settings_page", int(row))
        self.editor._settings_changed()
