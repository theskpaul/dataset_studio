"""Blurred translucent window background for KDE Plasma (KWin), the way Alacritty's ``blur`` works.

The blur itself is done by the compositor (KWin's blur effect): the app only declares the
window translucent and asks KWin to blur what is behind it. Dataset Studio therefore pays no
extra memory or per-frame cost beyond blending a few palette colours with alpha.

The request goes through KDE's own ``KWindowEffects::enableBlurBehind`` (KF6 KWindowSystem),
which speaks ``org_kde_kwin_blur`` on Wayland and the ``_KDE_NET_WM_BLUR_BEHIND_REGION``
property on X11. Qt/PySide has no API for it, so the function is called through ctypes; the
Nix launcher sets ``DATASET_STUDIO_KWINDOWSYSTEM_LIB`` to the library. Every failure path
returns False and leaves the window opaque - nothing here may crash the app.
"""
from __future__ import annotations

import ctypes
import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QLinearGradient, QPainter, QPalette, QPixmap, QRegion
from shiboken6 import getCppPointer, isValid

# Mangled name of KWindowEffects::enableBlurBehind(QWindow*, bool, const QRegion&); identical
# whether KWindowEffects is a class (KF5) or a namespace (KF6).
_SYMBOL = "_ZN14KWindowEffects16enableBlurBehindEP7QWindowbRK7QRegion"
_LIB_NAME = "libKF6WindowSystem.so.6"
_UNSET = object()
_function = _UNSET            # cached ctypes function, or None once loading failed

OPACITY_MIN, OPACITY_MAX, OPACITY_DEFAULT = 30, 100, 85
SEE_THROUGH_OPACITY = 60          # the "See-through window background" switch: 100 = solid (off), this = on (2.17.2)
_ROLES = (QPalette.ColorRole.Window,)     # 2.14.13: only the window; widget backgrounds have their own slider (app/widget_opacity.py)


def clamp_opacity(value):
    try:
        return max(OPACITY_MIN, min(OPACITY_MAX, int(value)))
    except (TypeError, ValueError):
        return OPACITY_DEFAULT


def _load_function():
    global _function
    if _function is not _UNSET:
        return _function
    _function = None
    for candidate in (os.environ.get("DATASET_STUDIO_KWINDOWSYSTEM_LIB", ""), _LIB_NAME):
        if not candidate:
            continue
        try:
            fn = getattr(ctypes.CDLL(candidate), _SYMBOL)
        except (OSError, AttributeError):
            continue
        fn.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_void_p]
        fn.restype = None
        _function = fn
        break
    return _function


def blur_unavailable_reason():
    """Empty string when blur can work, otherwise a short human-readable reason."""
    platform = QGuiApplication.platformName().lower()
    if not (platform.startswith("wayland") or platform == "xcb"):
        return f"not supported on the '{platform}' Qt platform"
    if "KDE" not in os.environ.get("XDG_CURRENT_DESKTOP", "").upper():
        return "needs a KDE Plasma session (KWin)"
    if _load_function() is None:
        return "the KDE KWindowSystem library (libKF6WindowSystem) was not found"
    return ""


def blur_available():
    return not blur_unavailable_reason()


def set_blur(widget, enable):
    """Ask KWin to blur behind ``widget`` (whole window). Returns True when the request was made."""
    from .settings_registry import experiment_enabled
    if not experiment_enabled("experiments/alpha_surface_check"):
        return "skipped (Settings > Experiments)"
    try:
        handle = widget.windowHandle()
        function = _load_function()
        if handle is None or function is None or not isValid(handle):
            return False
        region = QRegion()                      # empty region = the whole window
        function(getCppPointer(handle)[0], bool(enable), getCppPointer(region)[0])
        return True
    except Exception:                           # never let a visual effect break the window
        return False


def translucent_palette(base, opacity_percent):
    """A sparse palette overriding only the background roles with the given opacity.

    Only Window is set (so the caption box, lists, buttons, text and highlights keep the theme's
    own colours; their opacity is the separate widget-opacity setting), and being sparse it merges with whatever application palette is active.
    """
    alpha = clamp_opacity(opacity_percent) / 100.0
    palette = QPalette()
    for role in _ROLES:
        color = QColor(base.color(role))
        color.setAlphaF(alpha)
        palette.setColor(role, color)
    return palette


READABLE_MIN = 3.5       # text must keep at least this contrast (WCAG ratio) against what is behind it


def _over(top, alpha, bottom):
    """Opaque colour of ``top`` laid over the opaque ``bottom`` at ``alpha`` (0-1)."""
    return QColor(*(round(t * alpha + b * (1.0 - alpha)) for t, b in
                    ((top.red(), bottom.red()), (top.green(), bottom.green()), (top.blue(), bottom.blue()))))


TEXT_MODES = (("auto", "Automatic"), ("light", "Always light text"), ("dark", "Always dark text"))


def readable_translucent_palette(base, opacity_percent, tint=None, tint_intensity=0, text_mode="auto", keep_solid=False):
    """Like ``translucent_palette`` but keeps the text readable. Returns ``(palette, effective_opacity)``.

    Text colours come from the theme, the glass colours from the tint and the wallpaper behind the
    window, and the two can disagree: white text on a whitish tint, or dark text on dark glass. Two
    guards, both automatic:

    1. Text is checked against the window colour *with the tint over it* (colours we know). If it
       would be hard to read, it switches to black or white, whichever is clearer.
    2. Only when ``keep_solid`` is on (Settings, off by default): the wallpaper behind is unknown
       (Wayland gives an app no way to look), so the window is made just solid enough that the text
       stays readable even over the worst wallpaper for it (pure white behind white text, pure
       black behind dark text). That worst case needs 55-65 % opacity, which hides the blur, so
       since 2.14.5 the slider is honoured exactly unless the user asks for this guard.
       ``effective_opacity`` is the opacity really used.
    """
    from .color_scheme import contrast_ratio, luminance, readable_on
    requested = clamp_opacity(opacity_percent)
    window, base_color = QColor(base.color(QPalette.Window)), QColor(base.color(QPalette.Base))
    tint_alpha_f = tint_alpha(tint_intensity) / 255.0 if tint is not None else 0.0
    known_window = _over(tint, tint_alpha_f, window) if tint is not None else window
    known_base = _over(base_color, requested / 100.0, known_window)
    window_text = readable_on(known_window, base.color(QPalette.WindowText))
    text = readable_on(known_base, base.color(QPalette.Text))
    if text_mode in ("light", "dark"):       # the user's choice wins over the automatic pick
        forced = QColor("#f4f5f7") if text_mode == "light" else QColor("#1b1e22")
        window_text = text = forced

    def readable_at(percent):
        alpha = percent / 100.0
        for foreground, on_base in ((window_text, False), (text, True)):
            worst = QColor("white") if luminance(foreground) > 0.5 else QColor("black")
            behind = _over(window, alpha, worst)
            if tint is not None:
                behind = _over(tint, tint_alpha_f, behind)
            if on_base:
                behind = _over(base_color, alpha, behind)
            if contrast_ratio(foreground, behind) < READABLE_MIN:
                return False
        return True

    effective = next((p for p in range(requested, 101) if readable_at(p)), 100) if keep_solid else requested
    palette = translucent_palette(base, effective)
    palette.setColor(QPalette.WindowText, window_text)
    palette.setColor(QPalette.Text, text)
    placeholder = QColor(text)
    placeholder.setAlpha(140)
    palette.setColor(QPalette.PlaceholderText, placeholder)
    return palette, effective


# ---- frosted-glass look -------------------------------------------------------------------
# KWin's blur is a plain gaussian and its strength is a desktop setting an app cannot change.
# What makes glass look "frosted" is a faint grain plus a soft light sheen on top of the blur.
# Both are drawn from one tiny cached tile (64x64 = 16 KB), so the cost stays negligible.
FROST_TILE = 64
_frost_tile = None


def frost_tile():
    """A small tileable grain pixmap (cached). Deterministic, so it never shimmers between runs."""
    global _frost_tile
    if _frost_tile is None:
        image = QImage(FROST_TILE, FROST_TILE, QImage.Format.Format_ARGB32_Premultiplied)
        state = 2463534242
        for y in range(FROST_TILE):
            for x in range(FROST_TILE):
                state ^= (state << 13) & 0xFFFFFFFF
                state ^= state >> 17
                state ^= (state << 5) & 0xFFFFFFFF
                shade = 255 if state & 1 else 0
                alpha = 6 + (state >> 8) % 10          # 6..15 of 255: barely there
                image.setPixelColor(x, y, QColor(shade, shade, shade, alpha))
        _frost_tile = QPixmap.fromImage(image)
    return _frost_tile


def paint_frost(widget, painter_target=None):
    """Draw grain + a soft top sheen over the translucent window background."""
    painter = QPainter(painter_target or widget)
    try:
        rect = widget.rect()
        painter.drawTiledPixmap(rect, frost_tile())
        sheen = QLinearGradient(0, 0, 0, max(1, rect.height()))
        sheen.setColorAt(0.0, QColor(255, 255, 255, 22))
        sheen.setColorAt(0.35, QColor(255, 255, 255, 6))
        sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.fillRect(rect, sheen)
    finally:
        painter.end()


# ---- colour tint on the glass -------------------------------------------------------------
# A flat colour laid over the blurred background. "Automatic" is whitish glass in a light theme and
# dark glass in a dark theme; or no tint; or a colour chosen by hand; or the colour of the image on
# screen. The slider scales how strongly the colour covers the blur (never fully opaque).
TINT_MODES = (
    ("theme", "Automatic (whitish in light, dark in dark)"),
    ("none", "No tint"),
    ("manual", "A colour I choose"),
    ("image", "Colour picked from the current image"),
)
TINT_INTENSITY_DEFAULT = 35
TINT_MAX_ALPHA = 0.62            # at 100 % the tint covers 62 % - the blur is always still visible
_TINT_LIGHT, _TINT_DARK = QColor(252, 252, 253), QColor(22, 24, 28)


def clamp_intensity(value):
    try:
        return max(0, min(100, int(value)))
    except (TypeError, ValueError):
        return TINT_INTENSITY_DEFAULT


def tint_color(mode, window_color, manual="", image_color=None):
    """The opaque tint colour for ``mode`` (``None`` = no tint). ``window_color`` decides light/dark."""
    from .color_scheme import is_dark, valid_color
    if mode == "none":
        return None
    automatic = QColor(_TINT_DARK if is_dark(window_color) else _TINT_LIGHT)
    if mode == "manual":
        return valid_color(manual) or automatic
    if mode == "image":
        return QColor(image_color) if image_color is not None and image_color.isValid() else automatic
    return automatic


def tint_alpha(intensity):
    return int(round(clamp_intensity(intensity) / 100.0 * TINT_MAX_ALPHA * 255))


def dominant_color(image):
    """Average colour of an image, from a 16x16 smooth downscale (cheap; ignores fully transparent pixels)."""
    if image is None or image.isNull():
        return None
    small = image.scaled(16, 16, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    red = green = blue = count = 0
    for y in range(small.height()):
        for x in range(small.width()):
            pixel = small.pixelColor(x, y)
            if pixel.alpha() < 16:
                continue
            red, green, blue, count = red + pixel.red(), green + pixel.green(), blue + pixel.blue(), count + 1
    return QColor(red // count, green // count, blue // count) if count else None


def paint_tint(widget, color, intensity):
    """Fill the widget with ``color`` at the strength set by ``intensity`` (0-100)."""
    alpha = tint_alpha(intensity)
    if color is None or alpha <= 0:
        return
    painter = QPainter(widget)
    try:
        tinted = QColor(color)
        tinted.setAlpha(alpha)
        painter.fillRect(widget.rect(), tinted)
    finally:
        painter.end()


def ensure_alpha_surface(widget):
    """Make sure a not-yet-shown top-level window will get a surface with an alpha channel.

    ``WA_TranslucentBackground`` only gives a window an alpha channel if it is set before the
    platform window is created. On a KDE Wayland session the native window of the main window was
    created earlier (2.14.7 log: ``translucent=True alpha_buffer=0``), and then the see-through
    look and the transparency slider can never work. The platform window of a window that is not
    shown yet can safely be destroyed and created again with an alpha format (checked on a
    headless Wayland compositor; toggling window flags does not do it). A window that is already
    on screen is never touched. Returns a short word for the log.
    """
    try:
        handle = widget.windowHandle()
        if handle is None or not isValid(handle):
            return "pending (created at first show, with alpha)"
        if handle.format().alphaBufferSize() > 0:
            return "ok"
        if widget.isVisible():
            return "no alpha, window already shown (cannot fix)"
        wanted = handle.requestedFormat()
        wanted.setAlphaBufferSize(8)
        handle.destroy()
        handle.setFormat(wanted)
        handle.create()
        return "re-created with alpha" if handle.format().alphaBufferSize() > 0 else "re-created, still no alpha"
    except Exception as error:                  # never let a visual effect break the window
        return f"failed: {error}"

