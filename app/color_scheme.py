"""Colour scheme: pick the colours of the main parts of the window, and where else the app uses them.

A scheme is a handful of *roles*. Each role colours one kind of surface through the Qt palette, so
every widget (including dialogs) follows it, and two roles are also read by the app's own drawing:

``window``    window background and panels
``surface``   text boxes, lists and the thumbnail strip (alternating rows are derived)
``text``      normal text
``button``    buttons
``link``      links and tag suggestions
``warning``   caption box at 76 tokens (one over the SD1.5 limit warning)
``danger``    caption box over the token limit, rejected images in the strip

Anything a scheme does not set keeps the colour of the chosen Qt theme (Settings > Appearance > Theme).
Text colour is always checked against its background and replaced by black or white when it would be
hard to read, so no combination of colours can make the window unreadable.
"""
from __future__ import annotations

from PySide6.QtGui import QColor, QPalette

ROLES = (
    ("window", "Window and panels"),
    ("surface", "Text boxes and lists"),
    ("text", "Text"),
    ("button", "Buttons"),
    ("link", "Links and tag suggestions"),
    ("warning", "Token warning"),
    ("danger", "Over limit and rejected"),
)
ROLE_KEYS = tuple(key for key, _label in ROLES)
APP_ROLES = ("warning", "danger")           # read by the app's own painting, not the Qt palette
DEFAULT_APP_COLORS = {"warning": "#ffd746", "danger": "#eb4646"}
MIN_CONTRAST = 4.0

# name -> (label, {role: colour}); "system" changes nothing, "custom" uses the saved per-role colours.
PRESETS = {
    "system": ("Follow the theme", {}),
    "midnight": ("Midnight", {"window": "#1b1f2a", "surface": "#141821", "text": "#e6e9f2", "button": "#262c3b",
                              "link": "#7aa2ff", "warning": "#e8c14a", "danger": "#ff6b6b", "accent": "#4c78e0"}),
    "slate": ("Slate", {"window": "#2b2f33", "surface": "#202327", "text": "#e8eaed", "button": "#34383d",
                        "link": "#3daee9", "warning": "#f0c040", "danger": "#e5534b", "accent": "#3daee9"}),
    "forest": ("Forest", {"window": "#1f2b24", "surface": "#18221c", "text": "#e3efe6", "button": "#2b3c32",
                          "link": "#7fd6a0", "warning": "#e3c65a", "danger": "#e87461", "accent": "#3f9b66"}),
    "plum": ("Plum", {"window": "#2a1f2e", "surface": "#201726", "text": "#f0e6f4", "button": "#3a2b40",
                      "link": "#d79bf0", "warning": "#f0c75e", "danger": "#ff7a8a", "accent": "#a64dc4"}),
    "sand": ("Sand (light)", {"window": "#efe8da", "surface": "#fbf7ee", "text": "#2f2a22", "button": "#e2d8c3",
                              "link": "#a35a00", "warning": "#d99a00", "danger": "#c0392b", "accent": "#b8742a"}),
    "paper": ("Paper (light)", {"window": "#eceff3", "surface": "#ffffff", "text": "#1d2229", "button": "#dde2e9",
                                "link": "#1f6fd1", "warning": "#d99a00", "danger": "#c62828", "accent": "#1f6fd1"}),
    "custom": ("Custom colours", {}),
}


def luminance(color):
    """Relative luminance (WCAG) of a QColor."""
    def channel(value):
        value /= 255.0
        return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4
    return 0.2126 * channel(color.red()) + 0.7152 * channel(color.green()) + 0.0722 * channel(color.blue())


def contrast_ratio(a, b):
    la, lb = luminance(a), luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def readable_on(background, preferred):
    """``preferred`` if it contrasts enough with ``background``, else black or white (whichever is clearer)."""
    if contrast_ratio(background, preferred) >= MIN_CONTRAST:
        return QColor(preferred)
    white, black = QColor("#ffffff"), QColor("#000000")
    return white if contrast_ratio(background, white) >= contrast_ratio(background, black) else black


def is_dark(color):
    return luminance(QColor(color)) < 0.18


def valid_color(value):
    color = QColor(str(value)) if value else QColor()
    return color if color.isValid() else None


def scheme_colors(preset, custom=None):
    """The ``{role: hex}`` a preset (or the saved custom colours) stands for; invalid entries are dropped."""
    source = dict(custom or {}) if preset == "custom" else dict(PRESETS.get(preset, PRESETS["system"])[1])
    return {key: valid_color(value).name() for key, value in source.items() if valid_color(value) is not None}


def build_palette(base, colors):
    """A copy of ``base`` with the Qt-palette roles from ``colors`` applied and the shades derived."""
    palette = QPalette(base)
    window = valid_color(colors.get("window")) or palette.color(QPalette.Window)
    surface = valid_color(colors.get("surface")) or palette.color(QPalette.Base)
    button = valid_color(colors.get("button")) or palette.color(QPalette.Button)
    if colors.get("window"):
        dark = is_dark(window)
        palette.setColor(QPalette.Window, window)
        palette.setColor(QPalette.ToolTipBase, window.lighter(120) if dark else window.darker(103))
        palette.setColor(QPalette.Light, window.lighter(150) if dark else window.lighter(110))
        palette.setColor(QPalette.Midlight, window.lighter(125) if dark else window.darker(105))
        palette.setColor(QPalette.Mid, window.darker(140) if dark else window.darker(125))
        palette.setColor(QPalette.Dark, window.darker(170) if dark else window.darker(150))
        palette.setColor(QPalette.Shadow, window.darker(220) if dark else window.darker(180))
    if colors.get("surface"):
        palette.setColor(QPalette.Base, surface)
        palette.setColor(QPalette.AlternateBase, surface.lighter(112) if is_dark(surface) else surface.darker(105))
    if colors.get("button"):
        palette.setColor(QPalette.Button, button)
    if colors.get("link"):
        palette.setColor(QPalette.Link, readable_on(surface, QColor(colors["link"])))
    text = valid_color(colors.get("text"))
    window_text = readable_on(palette.color(QPalette.Window), text or palette.color(QPalette.WindowText))
    base_text = readable_on(palette.color(QPalette.Base), text or palette.color(QPalette.Text))
    button_text = readable_on(palette.color(QPalette.Button), text or palette.color(QPalette.ButtonText))
    if text or colors.get("window") or colors.get("surface") or colors.get("button"):
        palette.setColor(QPalette.WindowText, window_text)
        palette.setColor(QPalette.Text, base_text)
        palette.setColor(QPalette.ButtonText, button_text)
        palette.setColor(QPalette.ToolTipText, readable_on(palette.color(QPalette.ToolTipBase), window_text))
        placeholder = QColor(base_text)
        placeholder.setAlpha(140)
        palette.setColor(QPalette.PlaceholderText, placeholder)
    return palette


def app_color(app, role, fallback=None):
    """The scheme colour the app's own painting should use for ``role`` ("warning"/"danger")."""
    value = valid_color(app.property(f"ds_color_{role}")) if app is not None else None
    return value or QColor(fallback or DEFAULT_APP_COLORS[role])


def publish_app_colors(app, colors):
    """Make the scheme's ``warning``/``danger`` colours visible to the app's own painting code."""
    for role in APP_ROLES:
        app.setProperty(f"ds_color_{role}", colors.get(role, ""))
