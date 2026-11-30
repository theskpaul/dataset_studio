"""One opacity for the background of the app's widgets (Settings > Appearance > Widget background opacity).

Only background roles get an alpha: the caption box and lists (``Base``), alternate rows
(``AlternateBase``), push buttons and tool buttons (``Button``). Text, highlights and borders stay
opaque. ``Window`` is NOT touched: the main window's own transparency has its own setting, and a
dialog (a top-level window with no alpha channel) must keep a solid background.

``apply`` sets the alpha as an absolute value, so calling it twice gives the same palette.
"""
from __future__ import annotations

from PySide6.QtGui import QColor, QPalette

ROLES = (QPalette.Base, QPalette.AlternateBase, QPalette.Button)
GROUPS = (QPalette.Active, QPalette.Inactive, QPalette.Disabled)
OPACITY_MIN, OPACITY_DEFAULT = 0, 100


def clamp(value) -> int:
    try:
        return max(OPACITY_MIN, min(100, int(value)))
    except (TypeError, ValueError):
        return OPACITY_DEFAULT


def apply(palette: QPalette, percent) -> QPalette:
    """Return ``palette`` (changed in place) with the widget background roles at ``percent`` % opacity."""
    alpha = round(255 * clamp(percent) / 100)
    for group in GROUPS:
        for role in ROLES:
            color = QColor(palette.color(group, role))
            color.setAlpha(alpha)
            palette.setColor(group, role, color)
    return palette
