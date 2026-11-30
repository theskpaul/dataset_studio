"""The interface font (2.15.0): follow the system, or pick a curated style, or any installed family.

Three settings (all on Settings > Appearance, all reset with that page):

* ``ui/font_sync``   (default on) use the desktop's own font. On KDE that is ``General/font`` in ``kdeglobals`` (read again
                     when the file changes, so a change in System Settings shows at once); elsewhere Qt's system font.
* ``ui/font_preset`` a curated style, used when sync is off: each style is a list of good families, the first one that is
                     installed is used (so a style still works on a machine that lacks the first choice).
* ``ui/font_family`` "" or a family name that wins over the style (Custom).
* ``ui/font_size``   0 = the size of the system font, else points.

The text areas have their own sizes (Settings > Editor); they follow the *family* chosen here.
"""
from __future__ import annotations

import configparser
import os

from PySide6.QtGui import QFont, QFontDatabase

# key -> (label, families in order of preference, short description)
PRESETS = {
    "modern": ("Modern sans", ("Inter", "Noto Sans", "Open Sans", "Roboto", "Cantarell", "DejaVu Sans"),
               "Clean and even. Good for long sessions."),
    "humanist": ("Humanist", ("Source Sans 3", "Source Sans Pro", "Fira Sans", "Ubuntu", "Noto Sans", "DejaVu Sans"),
                 "Warm and open letter shapes."),
    "compact": ("Compact", ("IBM Plex Sans", "Roboto Condensed", "Noto Sans", "Liberation Sans", "DejaVu Sans"),
                "Narrower letters: more fits on a line."),
    "serif": ("Serif", ("Source Serif 4", "Source Serif Pro", "Noto Serif", "Liberation Serif", "DejaVu Serif"),
              "Book-like. Easy on long captions."),
    "mono": ("Monospace", ("JetBrains Mono", "Fira Code", "IBM Plex Mono", "Noto Sans Mono", "DejaVu Sans Mono"),
             "Every letter the same width."),
}
DEFAULT_PRESET = "modern"
SIZE_MIN, SIZE_MAX = 7, 20


def installed_families() -> set:
    return set(QFontDatabase.families())


def first_installed(families, available=None):
    available = installed_families() if available is None else available
    lowered = {name.lower(): name for name in available}
    for family in families:
        if family.lower() in lowered:
            return lowered[family.lower()]
    return None


def preset_family(key, available=None):
    """The family a style resolves to on this machine (None when none of its families is installed)."""
    label_families = PRESETS.get(key) or PRESETS[DEFAULT_PRESET]
    return first_installed(label_families[1], available)


def kdeglobals_path():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "kdeglobals")


def parse_kde_font(text):
    """``"Noto Sans,10,-1,5,400,0,0,0,0,0,0,0,0,0,0,1"`` -> ``(family, points)``, or ``None``."""
    parts = [piece.strip() for piece in str(text or "").split(",")]
    if len(parts) < 2 or not parts[0]:
        return None
    try:
        points = float(parts[1])
    except ValueError:
        return None
    return (parts[0], points) if points > 0 else None


def read_kde_font(path=None):
    parser = configparser.RawConfigParser(strict=False)
    parser.optionxform = str
    try:
        parser.read(path or kdeglobals_path(), encoding="utf-8")
        return parse_kde_font(parser.get("General", "font"))
    except (configparser.Error, OSError, UnicodeError):
        return None


_BASE_FONT = None


def remember_base_font(app):
    """The font Qt started with: the fallback for 'system' on a desktop without kdeglobals. Call once, before any change."""
    global _BASE_FONT
    if _BASE_FONT is None:
        _BASE_FONT = QFont(app.font())


def system_font(path=None):
    kde = read_kde_font(path)
    if kde is not None and kde[0] in installed_families():
        font = QFont(kde[0])
        font.setPointSizeF(kde[1])
        return font
    return QFont(_BASE_FONT) if _BASE_FONT is not None else QFontDatabase.systemFont(QFontDatabase.GeneralFont)


def wanted_font(settings, path=None):
    """The QFont the settings ask for. Pure function of the settings and the installed fonts."""
    system = system_font(path)
    size = int(settings.value("ui/font_size", 0, type=int) or 0)
    if settings.value("ui/font_sync", True, type=bool):
        font = QFont(system)
    else:
        family = str(settings.value("ui/font_family", "") or "")
        if not family or family not in installed_families():
            family = preset_family(str(settings.value("ui/font_preset", DEFAULT_PRESET) or DEFAULT_PRESET)) or system.family()
        font = QFont(system)
        font.setFamily(family)
    if size:
        font.setPointSize(max(SIZE_MIN, min(SIZE_MAX, size)))
    return font


def apply(app, settings, path=None) -> QFont:
    """Set the application font from the settings (only when it really changes). Returns the font in use."""
    remember_base_font(app)
    font = wanted_font(settings, path)
    if app.font() != font:
        app.setFont(font)
    return font


def describe(font) -> str:
    size = font.pointSizeF()
    return f"{font.family()}, {size:g} pt"
