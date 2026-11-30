"""Slightly rounded corners, like the KDE Breeze theme.

* Breeze already rounds its own buttons and fields, so with Breeze active only the app's own
  panels, pills, the floating image buttons and the notification list get a radius.
* With any other Qt style (Fusion, Windows ...) buttons, tool buttons, fields, lists and group
  boxes are drawn here as well, with a full rule each. A rule that only sets ``border-radius``
  would strip the native button look completely, so every rule below is complete.
* ``radius == 0`` returns an empty stylesheet: the plain native look.

Colours come from the palette (``palette(...)``) so themes, colour schemes and the translucent
window background keep working; nothing here hard-codes a colour.
"""
from __future__ import annotations

from PySide6.QtWidgets import QWidget

RADIUS_MIN, RADIUS_MAX, RADIUS_DEFAULT = 0, 10, 4
_PANEL_NAMES = ("editorCard", "imageCard", "thumbnailCard", "floatingTools", "managerCard", "selectionBar", "browseBar")


def clamp_radius(value) -> int:
    try:
        return max(RADIUS_MIN, min(RADIUS_MAX, int(value)))
    except (TypeError, ValueError):
        return RADIUS_DEFAULT


def disabled_text_color(palette) -> str:
    """Hex colour for the text of disabled buttons: the button text half way to the button colour (at least 3:1 on it).

    ``palette(mid)`` was used before; on a dark theme ``mid`` is darker than the button, so greyed-out buttons vanished.
    """
    from PySide6.QtGui import QColor, QPalette
    text, button = QColor(palette.color(QPalette.ButtonText)), QColor(palette.color(QPalette.Window))   # shown on the window colour
    text.setAlpha(255)
    button.setAlpha(255)
    from .color_scheme import contrast_ratio
    for amount in (0.55, 0.45, 0.35, 0.25, 0.15, 0.0):
        mixed = QColor.fromRgbF(*(text.getRgbF()[i] + (button.getRgbF()[i] - text.getRgbF()[i]) * amount for i in range(3)))
        if contrast_ratio(mixed, button) >= 3.0:
            return mixed.name()
    return text.name()


def stylesheet(radius, native_rounded: bool, disabled_color: str = "") -> str:
    """The application stylesheet. ``native_rounded``: the active Qt style (Breeze) already rounds controls.

    ``disabled_color``: text colour of disabled buttons (see ``disabled_text_color``); ``palette(mid)`` when empty.
    """
    r = clamp_radius(radius)
    if r == 0:
        return ""
    off = disabled_color or "palette(mid)"
    rules = [
        # The app's own panels: a thin outline so the rounding is visible.
        f"QWidget#editorCard, QWidget#imageCard, QWidget#thumbnailCard, QWidget#managerCard {{ border: 1px solid palette(mid); border-radius: {r + 2}px; }}",
        # Dialog furniture shared by Browse and Tag Manager, so both look like the main window.
        f"QWidget#selectionBar {{ background: palette(alternate-base); border: 1px solid palette(highlight); border-radius: {r + 2}px; }}",
        "QLabel#dialogTitle { font-size: 15pt; font-weight: 600; }",
        "QLabel#sectionHeading { font-weight: 600; }",
        f"QFrame#floatingTools {{ background: palette(base); border: 1px solid palette(mid); border-radius: {r + 4}px; }}",
        f"QToolButton#imageToolButton {{ border: 1px solid transparent; border-radius: {r}px; background: transparent; padding: 2px; }}",
        "QToolButton#imageToolButton:hover { border-color: palette(highlight); background: palette(alternate-base); }",
        "QToolButton#imageToolButton:pressed { background: palette(midlight); }",
        f"QToolButton#imageToolButton:disabled {{ color: {off}; }}",
        f"QLabel#directoryPill, QLabel#viewerPill {{ border: 1px solid palette(mid); border-radius: {r}px; padding: 2px 8px; }}",
        f"QToolButton#notificationButton {{ border: 1px solid transparent; background: transparent; padding: 2px 6px; border-radius: {r}px; }}",
        "QToolButton#notificationButton:hover { border-color: palette(highlight); background: palette(alternate-base); }",
        f"QLabel#mainImage {{ border-radius: {r}px; }}",
    ]
    if not native_rounded:
        field = f"border: 1px solid palette(mid); border-radius: {r}px;"
        rules += [
            # Only drawn here when the style is not Breeze: Breeze draws progress bars, menus and
            # drop-down arrows itself, exactly like the rest of the Plasma desktop.
            f"QProgressBar {{ border: 1px solid palette(mid); border-radius: {max(1, r // 2)}px; background: palette(base); }}",
            f"QProgressBar::chunk {{ background: palette(highlight); border-radius: {max(1, r // 2)}px; }}",
            f"QPushButton, QToolButton {{ background: palette(button); color: palette(button-text); border: 1px solid palette(mid); border-radius: {r}px; padding: 4px 12px; }}",
            "QPushButton:hover, QToolButton:hover { background: palette(midlight); border-color: palette(highlight); }",
            "QPushButton:pressed, QToolButton:pressed, QToolButton:checked { background: palette(mid); }",
            "QPushButton:default, QPushButton#primaryAction, QPushButton#toolbarPrimary { border-color: palette(highlight); }",
            f"QPushButton:disabled, QToolButton:disabled {{ background: palette(window); color: {off}; border-color: palette(midlight); }}",
            "QPushButton:focus { border-color: palette(highlight); }",
            # Drop-down arrow: centred vertically on the right edge, with room reserved for it so it never
            # touches the text (buttons with a menu carry the hasMenu property, see mark_menu_button).
            "QPushButton::menu-indicator, QToolButton::menu-indicator { subcontrol-origin: padding; subcontrol-position: center right; right: 7px; width: 10px; height: 10px; }",
            "QPushButton[hasMenu=\"true\"] { padding-right: 24px; }",
            "QToolButton[popupMode=\"1\"], QToolButton[popupMode=\"2\"] { padding-right: 22px; }",
            "QToolButton::menu-button { border: none; width: 18px; subcontrol-origin: padding; subcontrol-position: center right; }",
            # Combo boxes and spin boxes stay native: styling their border loses the arrow glyphs.
            f"QLineEdit {{ {field} padding: 3px 6px; background: palette(base); }}",
            "QLineEdit:focus, QTextEdit:focus { border-color: palette(highlight); }",
            # The editing part inside a spin box is a QLineEdit too: no frame or padding of its own,
            # or the number sits low in the box.
            "QAbstractSpinBox QLineEdit { border: none; padding: 0px; background: transparent; }",
            f"QTextEdit, QPlainTextEdit, QListWidget {{ {field} padding: 3px; background: palette(base); }}",
            # The Settings category list paints its own panel (app/ui/settings_nav.py): no border or padding from the rule above.
            "QListWidget#settingsCategories { border: none; padding: 0px; }",
            # Menus and drop-down popups are not styled here on purpose (a combo box popup IS a QListView, so no QListView rule either): they keep the look of the active style.
            f"QGroupBox {{ {field} margin-top: 1.4em; padding-top: 6px; }}",
            "QGroupBox::title { subcontrol-origin: margin; subcontrol-position: top left; left: 10px; padding: 0 4px; }",
        ]
    return "\n".join(rules)


def prepare_widgets(window: QWidget) -> None:
    """Plain ``QWidget`` panels only paint a style-sheet border when asked to."""
    from PySide6.QtCore import Qt
    for name in _PANEL_NAMES:
        for widget in window.findChildren(QWidget, name):
            widget.setAttribute(Qt.WA_StyledBackground, True)


def mark_menu_button(widget) -> None:
    """Give a push button that has a drop-down menu the ``hasMenu`` property (once), so the style sheet can reserve room for the arrow."""
    from PySide6.QtWidgets import QPushButton
    if isinstance(widget, QPushButton) and widget.property("hasMenu") is None and widget.menu() is not None:
        widget.setProperty("hasMenu", True)
        style = widget.style()
        style.unpolish(widget)
        style.polish(widget)


def make_card(widget: QWidget, name: str = "managerCard") -> QWidget:
    """Turn a plain ``QWidget`` into a rounded panel that paints its style-sheet border.

    Dialogs are not children of the main window, so ``prepare_widgets`` never reaches them; the
    dialog builders call this instead.
    """
    from PySide6.QtCore import Qt
    widget.setObjectName(name)
    widget.setAttribute(Qt.WA_StyledBackground, True)
    return widget


# ---- one look for every dialog window (2.14.13) -----------------------------------------------
DIALOG_MARGIN = 8            # the slim frame of 2.14.10 (Browse and Tag Manager use it as well)
DIALOG_SPACING = 6
DIALOG_BUTTON_HEIGHT = 30    # the same minimum height as the buttons in Settings
_DIALOG_SKIP = ("QMessageBox", "QInputDialog", "QColorDialog", "QFileDialog", "QFontDialog", "QProgressDialog", "QErrorMessage")


def polish_dialog(dialog) -> bool:
    """Give a dialog window the common frame: margins, spacing, left-aligned button row, button height.

    Called once for each dialog, from the application event filter when it is first shown (Qt's own message, input,
    colour and file dialogs keep the desktop look). Returns True when something was applied. Never touches the main window.
    """
    from PySide6.QtWidgets import QDialog, QDialogButtonBox, QPushButton
    if not isinstance(dialog, QDialog) or dialog.property("dsDialogPolished"):
        return False
    if any(base.__name__ in _DIALOG_SKIP for base in type(dialog).__mro__):
        return False
    layout = dialog.layout()
    if layout is not None:
        layout.setContentsMargins(DIALOG_MARGIN, DIALOG_MARGIN, DIALOG_MARGIN, DIALOG_MARGIN)
        layout.setSpacing(DIALOG_SPACING)
    for box in dialog.findChildren(QDialogButtonBox):
        box.setCenterButtons(False)
    for button in dialog.findChildren(QPushButton):
        if button.minimumHeight() < DIALOG_BUTTON_HEIGHT:
            button.setMinimumHeight(DIALOG_BUTTON_HEIGHT)
    dialog.setProperty("dsDialogPolished", True)
    return True
