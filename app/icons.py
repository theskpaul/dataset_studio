"""Desktop icon theme for the Nix app (the folder icons in the directory strip, menu and button icons).

The app runs on plain Qt without the KDE platform theme, so Qt does not know which icon theme the
desktop uses and has no folder to look in; ``QIcon.fromTheme("folder")`` then returns nothing and the style's
black-or-white fallback drawing is used. This module

* reads ``[Icons] Theme`` from ``~/.config/kdeglobals`` (what Plasma writes),
* adds the Breeze icons folder given by the launcher (``DATASET_STUDIO_ICON_PATH``, from
  ``kdePackages.breeze-icons``) and the usual XDG icon folders to ``QIcon.themeSearchPaths``,
* sets the theme name, with ``breeze`` as the fallback theme,
* offers ``themed_icon(name, fallback)`` which never returns the style fallback when the theme has the icon.

Colours (2.14.19): the Breeze action icons are single-colour pictures (dark grey in the light theme), so they vanished on a
dark window after the light/dark switch. ``recolored(icon)`` wraps an icon in ``RecolorIconEngine``, which looks at the pixels each
time the icon is drawn: a grey, one-colour icon is painted in the current palette's text colour (so it follows every colour change
at once, no reload), while an icon with real colours (the yellow or blue folders) is left exactly as it is, so coloured icons are
still never tinted. On a non-KDE desktop without a theme the style's fallback icons get the same treatment.
"""
from __future__ import annotations

import configparser
import os
from pathlib import Path

from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QIcon, QIconEngine, QImage, QPalette, QPixmap
from PySide6.QtWidgets import QApplication

from . import plasma

DEFAULT_THEME = "breeze"


def kde_icon_theme() -> str:
    """The icon theme name Plasma uses, or ``""`` when it cannot be read."""
    parser = configparser.RawConfigParser(strict=False, interpolation=None)
    parser.optionxform = str
    try:
        parser.read(plasma.kdeglobals_path(), encoding="utf-8")
        return parser.get("Icons", "Theme").strip()
    except (OSError, configparser.Error, UnicodeDecodeError):
        return ""


def search_paths(extra=None) -> list:
    """Icon folders to search: the launcher's one first, then Qt's own, then the XDG ones that exist."""
    paths = []
    for item in [os.environ.get("DATASET_STUDIO_ICON_PATH", "")] + list(extra or []):
        for part in str(item).split(os.pathsep):
            if part.strip():
                paths.append(part.strip())
    paths += list(QIcon.themeSearchPaths())
    data_dirs = os.environ.get("XDG_DATA_DIRS", "/usr/local/share:/usr/share").split(os.pathsep)
    paths += [str(Path(d) / "icons") for d in data_dirs if d]
    paths.append(str(Path.home() / ".local" / "share" / "icons"))
    seen, result = set(), []
    for path in paths:
        if path not in seen and Path(path).is_dir():
            seen.add(path)
            result.append(path)
    return result


def setup_icon_theme() -> str:
    """Tell Qt where the icons are and which theme to use. Returns the theme name now in use."""
    QIcon.setThemeSearchPaths(search_paths())
    name = kde_icon_theme() or QIcon.themeName() or DEFAULT_THEME
    QIcon.setThemeName(name)
    QIcon.setFallbackThemeName(DEFAULT_THEME)
    return QIcon.themeName()


GREY_SPREAD = 28            # most a pixel's red, green and blue may differ and still count as grey
MONO_SHARE = 0.92           # share of the icon (by opacity) that must be grey for the icon to count as a one-colour icon
TONE_SPREAD = 22            # ... and its solid pixels may differ in brightness by this much (standard deviation, 0-255): one tone only
_CACHE_LIMIT = 96


def _grey_share(image: QImage) -> float:
    """Share of the icon's opacity that is grey (0.0 - 1.0), and the numpy view used by ``_recolor``. Needs numpy."""
    import numpy as np
    array = _view(image)
    alpha = array[..., 3].astype(np.float64)
    total = float(alpha.sum())
    if total <= 0:
        return 0.0
    rgb = array[..., :3].astype(np.int16)
    grey = (rgb.max(axis=2) - rgb.min(axis=2)) <= GREY_SPREAD
    return float(alpha[grey].sum() / total)


def _single_tone(image: QImage) -> bool:
    """True when the solid pixels of the icon all have (nearly) the same brightness: a symbolic, one-colour picture.
    A grey icon with light and dark parts (a monitor with a screen and a frame) is a real picture and is left alone."""
    import numpy as np
    array = _view(image)
    solid = array[..., 3] > 128
    if not solid.any():
        return False
    brightness = array[..., :3][solid].astype(np.float64).mean(axis=1)
    return float(brightness.std()) <= TONE_SPREAD


def _view(image: QImage):
    import numpy as np
    width, height = image.width(), image.height()
    raw = np.frombuffer(image.constBits(), dtype=np.uint8, count=image.bytesPerLine() * height)
    return raw.reshape(height, image.bytesPerLine())[:, : width * 4].reshape(height, width, 4)


def _recolor(pixmap: QPixmap, color: QColor) -> QPixmap | None:
    """``pixmap`` with its grey pixels painted in ``color`` (opacity kept), or ``None`` when it is not a one-colour icon."""
    try:
        image = pixmap.toImage().convertToFormat(QImage.Format_ARGB32)       # not premultiplied: the colour can be set directly
        if _grey_share(image) < MONO_SHARE or not _single_tone(image):
            return None
        import numpy as np
        array = _view(image).copy()
        grey = (array[..., :3].max(axis=2).astype(np.int16) - array[..., :3].min(axis=2).astype(np.int16)) <= GREY_SPREAD
        array[grey, 0], array[grey, 1], array[grey, 2] = color.blue(), color.green(), color.red()     # BGRA order
        out = QImage(array.data, image.width(), image.height(), image.bytesPerLine(), QImage.Format_ARGB32).copy()
    except Exception:                                  # no numpy, odd format: leave the icon alone
        return None
    result = QPixmap.fromImage(out)
    result.setDevicePixelRatio(pixmap.devicePixelRatio())
    return result


def icon_text_color(mode) -> QColor:
    """The colour a one-colour icon is painted in for ``mode``, from the application palette (so a colour change shows at once)."""
    palette = QApplication.palette()
    if mode == QIcon.Disabled:
        from .ui_style import disabled_text_color
        return QColor(disabled_text_color(palette))
    if mode == QIcon.Selected:
        return QColor(palette.color(QPalette.Active, QPalette.HighlightedText))
    return QColor(palette.color(QPalette.Active, QPalette.ButtonText))


class RecolorIconEngine(QIconEngine):
    """Draws ``source`` unchanged, except that a one-colour grey icon takes the palette's text colour."""

    def __init__(self, source: QIcon):
        super().__init__()
        self._source = source
        self._cache = {}

    def clone(self):
        return RecolorIconEngine(self._source)

    def key(self):
        return "dsRecolor"

    def actualSize(self, size, mode, state):
        return self._source.actualSize(size, mode, state)

    def availableSizes(self, mode=QIcon.Normal, state=QIcon.Off):
        return self._source.availableSizes(mode, state)

    def pixmap(self, size, mode, state):
        color = icon_text_color(mode)
        key = (size.width(), size.height(), mode, state, color.rgba())
        if key in self._cache:
            cached = self._cache[key]
            return cached if cached is not None else self._source.pixmap(size, mode, state)
        plain = self._source.pixmap(size, QIcon.Normal, state)         # Disabled / Selected are done with the colour, not by Qt
        recolored_pixmap = _recolor(plain, color) if not plain.isNull() else None
        if len(self._cache) >= _CACHE_LIMIT:
            self._cache.clear()
        self._cache[key] = recolored_pixmap
        return recolored_pixmap if recolored_pixmap is not None else self._source.pixmap(size, mode, state)

    def scaledPixmap(self, size, mode, state, scale):
        pixmap = self.pixmap(QSize(round(size.width() * scale), round(size.height() * scale)), mode, state)
        pixmap.setDevicePixelRatio(scale)
        return pixmap

    def paint(self, painter, rect, mode, state):
        ratio = painter.device().devicePixelRatioF() if painter.device() is not None else 1.0
        painter.drawPixmap(rect, self.scaledPixmap(rect.size(), mode, state, ratio))


def recolored(icon: QIcon) -> QIcon:
    """``icon`` wrapped so that a one-colour grey icon follows the text colour of the current palette. A null icon is returned as is."""
    if icon is None or icon.isNull():
        return icon if icon is not None else QIcon()
    return QIcon(RecolorIconEngine(icon))


def themed_icon(name: str, fallback=None) -> QIcon:
    """The desktop theme's icon, or ``fallback`` (a QIcon) when the theme does not have it. One-colour icons follow the palette."""
    icon = QIcon.fromTheme(name)
    return recolored(icon) if not icon.isNull() else recolored(fallback if fallback is not None else QIcon())
