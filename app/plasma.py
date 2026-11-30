"""Follow the KDE Plasma desktop: its colours, its light/dark switch and its widget style.

Why this exists. Dataset Studio is started from the Nix store with a plain Qt, not through the KDE
platform theme (``plasma-integration``), so Qt does not know Plasma's colours and never hears that
they changed. Plasma keeps its colours in ``~/.config/kdeglobals`` (the ``[Colors:...]`` groups) and
rewrites that file when the colour scheme or the light/dark mode is switched. This module

* reads those groups into a ``QPalette`` the way the platform theme does (``read_kde_palette``),
* watches the file with one ``QFileSystemWatcher`` and a single-shot debounce timer (``KdeColorWatcher``;
  nothing runs between changes), and
* picks the Breeze widget style, when its plugin is installed, so menus, drop-downs and buttons are
  drawn like the rest of the desktop (``prefer_plasma_style``).

Every function returns ``None`` / ``False`` instead of raising when something is missing, so a
non-KDE desktop behaves exactly as before.
"""
from __future__ import annotations

import configparser
import os
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QObject, QTimer, Signal
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QStyleFactory


def is_kde_session() -> bool:
    return "KDE" in os.environ.get("XDG_CURRENT_DESKTOP", "").upper()


def kdeglobals_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME", "").strip()
    return (Path(base) if base else Path.home() / ".config") / "kdeglobals"


def _color(parser, section: str, key: str):
    """``r,g,b`` (or ``r,g,b,a``) from one key, or ``None``."""
    try:
        parts = [int(p) for p in parser.get(section, key).split(",")]
    except (configparser.Error, ValueError):
        return None
    if len(parts) < 3 or any(not 0 <= p <= 255 for p in parts[:4]):
        return None
    return QColor(*parts[:4])


def _parse(path: Path):
    parser = configparser.RawConfigParser(strict=False, interpolation=None)
    parser.optionxform = str                       # keys are case sensitive in KDE files
    try:
        parser.read(path, encoding="utf-8")
    except (OSError, configparser.Error, UnicodeDecodeError):
        return None
    return parser


def palette_from_parser(parser):
    """Build a palette from KDE colour groups; ``None`` when the groups that matter are missing."""
    window = _color(parser, "Colors:Window", "BackgroundNormal")
    view = _color(parser, "Colors:View", "BackgroundNormal")
    text = _color(parser, "Colors:View", "ForegroundNormal")
    if window is None or view is None or text is None:
        return None
    button = _color(parser, "Colors:Button", "BackgroundNormal") or window
    palette = QPalette(button, window)               # derives Light / Midlight / Mid / Dark / Shadow
    window_text = _color(parser, "Colors:Window", "ForegroundNormal") or text
    button_text = _color(parser, "Colors:Button", "ForegroundNormal") or window_text
    inactive = _color(parser, "Colors:Window", "ForegroundInactive") or QColor(window_text.red(), window_text.green(), window_text.blue(), 128)
    assignments = (
        (QPalette.Window, window), (QPalette.WindowText, window_text),
        (QPalette.Base, view), (QPalette.Text, text),
        (QPalette.AlternateBase, _color(parser, "Colors:View", "BackgroundAlternate") or view),
        (QPalette.Button, button), (QPalette.ButtonText, button_text),
        (QPalette.Highlight, _color(parser, "Colors:Selection", "BackgroundNormal") or QColor(61, 174, 233)),
        (QPalette.HighlightedText, _color(parser, "Colors:Selection", "ForegroundNormal") or QColor("white")),
        (QPalette.ToolTipBase, _color(parser, "Colors:Tooltip", "BackgroundNormal") or window),
        (QPalette.ToolTipText, _color(parser, "Colors:Tooltip", "ForegroundNormal") or window_text),
        (QPalette.Link, _color(parser, "Colors:View", "ForegroundLink") or QColor(41, 128, 185)),
        (QPalette.LinkVisited, _color(parser, "Colors:View", "ForegroundVisited") or QColor(127, 140, 141)),
        (QPalette.PlaceholderText, _color(parser, "Colors:View", "ForegroundInactive") or inactive),
    )
    for role, color in assignments:
        palette.setColor(role, color)
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        palette.setColor(QPalette.Disabled, role, inactive)
    return palette


def read_kde_palette(path: Path | None = None):
    """Plasma's current colours as a ``QPalette``, or ``None`` (not KDE, no file, or no colour groups)."""
    if path is None:
        if not is_kde_session():
            return None
        path = kdeglobals_path()
    parser = _parse(path)
    return palette_from_parser(parser) if parser is not None else None


def palette_signature(palette) -> tuple:
    """Cheap value to tell whether the colours really changed (a palette's cacheKey changes on every copy)."""
    return tuple(palette.color(role).rgba() for role in (
        QPalette.Window, QPalette.WindowText, QPalette.Base, QPalette.Text, QPalette.Button, QPalette.Highlight))


def prefer_plasma_style(app: QApplication | None = None, union: bool = False) -> str:
    """Use the Breeze widget style on a KDE session when its plugin can be loaded. Returns the style name in use.

    ``union=True`` (Settings > Experiments) uses KDE's new Union style instead, but only when its plugin is installed;
    otherwise Breeze is used as before.
    """
    app = app or QApplication.instance()
    if app is None or not is_kde_session():
        return ""
    keys = {key.lower(): key for key in QStyleFactory.keys()}
    if union and "union" in keys:
        if (app.style().objectName() or "").lower() != "union":
            style = QStyleFactory.create(keys["union"])
            if style is not None:
                app.setStyle(style)
        return app.style().objectName()
    if "breeze" in keys and (app.style().objectName() or "").lower() != "breeze":
        style = QStyleFactory.create(keys["breeze"])
        if style is not None:
            app.setStyle(style)
    return app.style().objectName()


class KdeColorWatcher(QObject):
    """Emits ``changed`` once, shortly after ``kdeglobals`` is rewritten (Plasma replaces the file, so it is re-armed)."""

    changed = Signal()
    DELAY_MS = 350            # Plasma writes the file in several steps; wait until it is quiet

    def __init__(self, parent=None, path: Path | None = None):
        super().__init__(parent)
        self._path = path or kdeglobals_path()
        self._watcher = QFileSystemWatcher(self)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(self.DELAY_MS)
        self._timer.timeout.connect(self._fire)
        self._watcher.fileChanged.connect(self._touched)
        self._watcher.directoryChanged.connect(self._touched)
        self._arm()

    def _arm(self):
        for target in (str(self._path), str(self._path.parent)):
            if target not in self._watcher.files() + self._watcher.directories() and os.path.exists(target):
                self._watcher.addPath(target)

    def _touched(self, _path=""):
        self._timer.start()

    def _fire(self):
        self._arm()
        self.changed.emit()
