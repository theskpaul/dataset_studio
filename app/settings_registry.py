"""One table: which saved setting belongs to which Settings page, and its default.

Used by
* the per-page **Reset** button (Settings window): it writes the defaults of the open page only,
* the **Final flush** (it only needs the list of keys the app owns),
* the tests (every ``settings.value(...)`` key in the code must be in this table or in ``NOT_IN_SETTINGS``).

Page numbers are the rows of the Settings list (``ui/settings_page``): 0 General, 1 Editor,
2 Appearance, 3 Images & AI, 4 Advanced, 5 Experiments.
"""
from __future__ import annotations

PAGE_GENERAL, PAGE_EDITOR, PAGE_APPEARANCE, PAGE_IMAGES_AI, PAGE_ADVANCED, PAGE_EXPERIMENTS = range(6)

# (key -> default). Colour presets for "ui/color_scheme" are reset to "system"; custom colours live under
# "ui/colors/<role>" and are listed in CUSTOM_COLOR_PREFIX.
PAGE_DEFAULTS: dict[int, dict] = {
    PAGE_GENERAL: {
        "captions/mode": "auto", "captions/csv_path": "", "import/auto_number": True,
        "session/restore_last": True, "startup/splash_delay_ms": 0, "ui/motion_duration_ms": 180,
    },
    PAGE_EDITOR: {
        "caption/suggestion_limit": 8, "caption/allow_duplicate_tags": False,
        "font/preview": 10, "font/edit": 10, "font/metadata": 10, "font/tag_cards": 9,
    },
    PAGE_APPEARANCE: {
        "ui/theme": "", "ui/use_system_accent_color": True, "ui/manual_accent_color": "#780000",
        "ui/corner_radius": 4, "ui/round_images": True, "ui/color_scheme": "system", "ui/blur_background": False, "ui/blur_frost": True,
        "ui/font_sync": True, "ui/font_preset": "modern", "ui/font_family": "", "ui/font_size": 0,
        "ui/window_opacity": 100, "ui/widget_opacity": 100, "ui/text_contrast": "auto", "ui/keep_text_solid": False,
        "ui/frost_tint_mode": "theme", "ui/frost_tint_intensity": None, "ui/frost_tint_color": "#6a8caf",
    },
    PAGE_IMAGES_AI: {
        "scale/up_method": "BICUBIC", "scale/down_method": "LANCZOS", "scale/use_model": False,
        "ai/auto_content_rating": True, "rating/count_suggestive": True, "duplicates/near_distance": 4,
    },
    PAGE_ADVANCED: {
        "diagnostics/log_enabled": False, "diagnostics/log_level": "events",
    },
    PAGE_EXPERIMENTS: {
        "experiments/breeze_style": True, "experiments/union_style": False, "experiments/hard_exit_on_close": True,
        "experiments/light_token_counter": True, "experiments/alpha_surface_check": True,
        "experiments/buffered_settings": True,
    },
}
CUSTOM_COLOR_PREFIX = "ui/colors/"

# Saved on purpose but not a user option: window layout, history, remembered choices of dialogs.
NOT_IN_SETTINGS = {
    "ui/settings_page", "ui/workspace_sizes", "ui/strip_collapsed", "ui/metadata_expanded", "ui/blur_opacity",
    "history/directories", "session/directory", "session/root", "session/image", "scale/model_path",
    "tag_manager/dialog_size", "tag_manager/global_collapsed", "tag_manager/global_splitter",
    "tag_manager/image_column_width", "tag_manager/thumb_size",
    "ai/last_model", "ai/florence_mode", "ai/trigger_token", "ai/general_threshold", "ai/character_threshold",
}


def defaults_for(page: int) -> dict:
    return dict(PAGE_DEFAULTS.get(int(page), {}))


def all_keys() -> set:
    keys = {key for table in PAGE_DEFAULTS.values() for key in table}
    return keys | NOT_IN_SETTINGS


def reset_page(settings, page: int) -> list:
    """Write the defaults of one page. ``None`` defaults are resolved by the caller. Returns the keys written."""
    written = []
    for key, value in defaults_for(page).items():
        if value is None:
            settings.remove(key)
        else:
            settings.setValue(key, value)
        written.append(key)
    if int(page) == PAGE_APPEARANCE:
        for key in list(settings.allKeys()) if hasattr(settings, "allKeys") else []:
            if key.startswith(CUSTOM_COLOR_PREFIX):
                settings.remove(key)
    return written


# ---- Experiments page (Settings > Experiments) ----------------------------------------------------
# (key, title, what it does / what can go wrong). Every one is a real setting, read at startup; a change
# takes effect the next time the app starts. The default is the behaviour that was shipping before the
# page existed, so nothing that works changes until you switch it.
EXPERIMENTS = (
    ("experiments/breeze_style", "Use the Plasma (Breeze) widget style",
     "Menus, drop-downs and buttons are drawn like the rest of KDE. Off: the plain Fusion style. "
     "Can go wrong: a dialog may look different from before; on a non-KDE desktop it does nothing."),
    ("experiments/union_style", "Use KDE's Union style (when installed)",
     "Union is KDE's new CSS-based style engine; its Qt Widgets support is new (first release August 2026). Needs the union package "
     "(Plasma 6.8 or later); if it is not found Breeze is used. Off by default. Can go wrong: styling bugs, odd spacing, missing icons."),
    ("experiments/hard_exit_on_close", "Leave the process at once when the app closes",
     "Skips Qt's C++ exit handlers, which crashed in the KDE window-system library on some sessions (core dump). "
     "Off: a normal exit. Can go wrong when off: a crash dump after closing."),
    ("experiments/light_token_counter", "Light token counter (no PyTorch)",
     "Counts SD1.5 tokens with the small tokenizers library. Off: the older transformers tokenizer, "
     "which loads PyTorch (about +300 MB of memory). Can go wrong: a token count that differs on odd text."),
    ("experiments/alpha_surface_check", "Re-create the window with an alpha channel before it is shown",
     "Needed on some Wayland sessions so the window can be see-through. Off: the window is left as Qt made it. "
     "Can go wrong when off: the transparency slider does nothing until the next start."),
    ("experiments/buffered_settings", "Write settings after a pause, not at every change",
     "Collects changes and writes the settings file once (after 4 s, or when Settings or the app closes). "
     "Off: every change is written at once. Can go wrong when on: a crash loses the last 4 seconds of changes."),
)


def experiment_enabled(key: str) -> bool:
    """Read one Experiments switch straight from the settings file (works before the main window exists)."""
    from PySide6.QtCore import QSettings
    default = PAGE_DEFAULTS[PAGE_EXPERIMENTS].get(key, True)
    return QSettings("DatasetStudio", "DatasetStudio").value(key, default, type=bool)
