"""Menu bar, toolbar and theme handling, composed from focused mixins."""

from __future__ import annotations

from .menu_bar import MenuBarMixin
from .toolbar import ToolbarMixin
from .theme import ThemeMixin
from .colors import ColorsMixin


class AppearanceMixin(MenuBarMixin, ToolbarMixin, ThemeMixin, ColorsMixin):
    """Composite of the focused mixins in this package."""

