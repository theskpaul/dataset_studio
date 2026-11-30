"""Animation manager (2.17.0): one list of every animation in the app, and the one place that decides how each one runs.

Before this, each animation took its length from the single "Animation duration" setting and its curve from a hard-coded
``OutCubic``. Now every animation has a **key** (``"browse.tile_load"``, ``"page.fade"`` ...) and a small **spec**:

* ``label`` / ``group``  what the Animation Manager dialog shows,
* ``duration_ms``        the default length (a *loop* animation: the length of one cycle),
* ``easing``             the default curve (one of ``EASINGS``),
* ``loop``               True for a repeating effect (the grey "loading" shimmer on a tile).

The user can switch any one animation off, change its length or its curve (Settings > General > Animation Manager...). The
choices are stored under ``anim/<key>/enabled | ms | easing`` and only written when changed.

Rules (they keep old behaviour):

* The master setting (Settings > Animation duration, ``ui/motion_duration_ms``) and ``DATASET_STUDIO_NO_MOTION=1`` still win:
  0 / the variable switches *every* animation off.
* A transition with no own length set is never longer than the master setting (this was the old rule).
  A length the user set in the manager is used as typed (up to ``MAX_MS``).
* An animation that is switched off, or whose length is 0, reports ``0`` ms. Callers treat 0 as "jump to the end state".

To add an animation: ``register(AnimationSpec(...))`` once (at import time, next to the code that uses it), then ask
``get().duration(key)`` / ``get().easing(key)`` or use ``motion.fade_in(widget, settings, key=key)`` and friends. It shows up
in the dialog by itself.
"""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QEasingCurve, QObject, Signal

MAX_MS = 600
LOOP_MAX_MS = 5000
PREFIX = "anim/"

# id -> (label shown to the user, Qt curve)
EASINGS = {
    "OutCubic": ("Smooth (slows down at the end)", QEasingCurve.OutCubic),
    "OutQuad": ("Gentle (slows down softly)", QEasingCurve.OutQuad),
    "InOutCubic": ("Ease in and out", QEasingCurve.InOutCubic),
    "InOutSine": ("Sine (very soft)", QEasingCurve.InOutSine),
    "OutExpo": ("Quick start", QEasingCurve.OutExpo),
    "OutBack": ("Small overshoot", QEasingCurve.OutBack),
    "Linear": ("Even speed", QEasingCurve.Linear),
}
DEFAULT_EASING = "OutCubic"


@dataclass(frozen=True)
class AnimationSpec:
    key: str
    label: str
    group: str
    duration_ms: int
    easing: str = DEFAULT_EASING
    loop: bool = False
    description: str = ""


_SPECS: dict[str, AnimationSpec] = {}


def register(spec: AnimationSpec) -> AnimationSpec:
    """Add (or replace) one animation. Safe to call again with the same key."""
    if spec.easing not in EASINGS:
        raise ValueError(f"unknown easing {spec.easing!r} for animation {spec.key!r}")
    _SPECS[spec.key] = spec
    return spec


def specs() -> list[AnimationSpec]:
    """All registered animations, grouped, in the order they were registered."""
    return list(_SPECS.values())


# ---- the animations the app ships with ------------------------------------------------------------
for _spec in (
    AnimationSpec("page.fade", "Tab and page change", "Windows and pages", 160,
                  description="A tab or page fades in when you switch to it."),
    AnimationSpec("image.fade", "Picture change", "Windows and pages", 120,
                  description="The main picture fades in softly when you move to another image."),
    AnimationSpec("viewer.fade", "Compare window picture", "Windows and pages", 180,
                  description="The picture in a Compare pane fades in."),
    AnimationSpec("overlay.fade", "AI progress card", "Windows and pages", 160,
                  description="The card with the Stop button fades in while an AI job runs."),
    AnimationSpec("strip.slide", "Bottom strip hide / show", "Panels", 200,
                  description="The picture strip slides closed and open."),
    AnimationSpec("selection_bar.slide", "Browse selection bar", "Panels", 180,
                  description="The bar with the selection buttons slides in when you select images."),
    AnimationSpec("tagmanager.slide", "Tag Manager token list", "Panels", 180,
                  description="The global token list slides open and closed."),
    AnimationSpec("strip.hover", "Strip tile hover glow", "Strip and Browse", 140,
                  description="The glow on a strip cell fades in and out under the mouse."),
    AnimationSpec("strip.wheel", "Strip wheel glide", "Strip and Browse", 170,
                  description="The mouse wheel glides along the strip instead of jumping."),
    AnimationSpec("browse.tile_load", "Browse tile loading", "Strip and Browse", 340, easing="OutCubic",
                  description="A Browse tile fades in and rises a little when its picture has loaded."),
    AnimationSpec("browse.placeholder", "Browse tile placeholder shimmer", "Strip and Browse", 1500, easing="InOutSine", loop=True,
                  description="A soft light sweeps over a tile while its picture is still loading (length = one sweep)."),
    AnimationSpec("browse.select", "Browse selection fade", "Strip and Browse", 150,
                  description="The tint and check box of a Browse tile fade when it is selected or cleared."),
    AnimationSpec("splash.motion", "Launch screen motion", "Windows and pages", 1000, easing="InOutSine", loop=True,
                  description="The moving background and progress bar of the launch screen. Takes effect at the next start."),
    AnimationSpec("splash.fade_out", "Launch screen fade-out", "Windows and pages", 120,
                  description="The launch screen fades away when the window is ready. Takes effect at the next start."),
):
    register(_spec)
del _spec


class AnimationManager(QObject):
    """Reads and stores the per-animation choices. One instance per app (``install`` / ``get``)."""

    changed = Signal(str)                      # key, or "" when many changed at once (reset all)

    def __init__(self, settings=None, parent=None):
        super().__init__(parent)
        self._settings = settings
        self._overrides: dict[str, dict] = {}
        self._load()

    # ---- reading ------------------------------------------------------------------------------
    def _load(self):
        self._overrides = {}
        settings = self._settings
        if settings is None or not hasattr(settings, "allKeys"):
            return
        for full in settings.allKeys():
            if not full.startswith(PREFIX):
                continue
            parts = full[len(PREFIX):].rsplit("/", 1)
            if len(parts) != 2 or parts[1] not in ("enabled", "ms", "easing"):
                continue
            key, field = parts
            raw = settings.value(full)
            if field == "enabled":
                value = str(raw).lower() not in ("false", "0", "no")
            elif field == "ms":
                try:
                    value = max(0, int(raw))
                except (TypeError, ValueError):
                    continue
            else:
                value = str(raw) if str(raw) in EASINGS else None
                if value is None:
                    continue
            self._overrides.setdefault(key, {})[field] = value

    def spec(self, key: str) -> AnimationSpec | None:
        return _SPECS.get(key)

    def override(self, key: str) -> dict:
        return dict(self._overrides.get(key, {}))

    def is_enabled(self, key: str) -> bool:
        return self._overrides.get(key, {}).get("enabled", True)

    def _master(self, settings=None) -> int:
        from . import motion                      # imported late: motion imports this module
        return motion.motion_duration(settings if settings is not None else self._settings)

    def duration(self, key: str, wanted: int | None = None, settings=None) -> int:
        """Milliseconds this animation should run now; ``0`` = do not animate (jump to the end).

        ``wanted`` is a caller's own length (older call sites); the spec's default is used when it is ``None``.
        """
        master = self._master(settings)
        if master == 0:
            return 0
        own = self._overrides.get(key, {})
        if not own.get("enabled", True):
            return 0
        spec = _SPECS.get(key)
        loop = bool(spec and spec.loop)
        if "ms" in own:
            return max(0, min(LOOP_MAX_MS if loop else MAX_MS, int(own["ms"])))
        base = int(wanted) if wanted is not None else (spec.duration_ms if spec else master)
        if loop:
            return max(0, min(LOOP_MAX_MS, base))
        return max(0, min(master, MAX_MS, base))   # a transition is never longer than the master setting

    def easing(self, key: str):
        """The ``QEasingCurve.Type`` for ``key``."""
        spec = _SPECS.get(key)
        name = self._overrides.get(key, {}).get("easing") or (spec.easing if spec else DEFAULT_EASING)
        return EASINGS.get(name, EASINGS[DEFAULT_EASING])[1]

    def easing_id(self, key: str) -> str:
        spec = _SPECS.get(key)
        return self._overrides.get(key, {}).get("easing") or (spec.easing if spec else DEFAULT_EASING)

    def effective_ms(self, key: str) -> int:
        """The length the dialog shows: the user's value, else the default (not capped by the master setting)."""
        spec = _SPECS.get(key)
        own = self._overrides.get(key, {})
        return int(own["ms"]) if "ms" in own else (spec.duration_ms if spec else 0)

    # ---- changing (each writes only when the value really changes) ------------------------------
    def _store(self, key: str, field: str, value, default):
        own = self._overrides.setdefault(key, {})
        full = f"{PREFIX}{key}/{field}"
        if value == default:
            if field in own:
                del own[field]
                if self._settings is not None:
                    self._settings.remove(full)
                self.changed.emit(key)
            return
        if own.get(field) == value:
            return
        own[field] = value
        if self._settings is not None:
            self._settings.setValue(full, value)
        self.changed.emit(key)

    def set_enabled(self, key: str, enabled: bool):
        self._store(key, "enabled", bool(enabled), True)

    def set_duration(self, key: str, ms: int):
        spec = _SPECS.get(key)
        self._store(key, "ms", max(0, int(ms)), spec.duration_ms if spec else None)

    def set_easing(self, key: str, easing_id: str):
        if easing_id not in EASINGS:
            raise ValueError(f"unknown easing {easing_id!r}")
        spec = _SPECS.get(key)
        self._store(key, "easing", easing_id, spec.easing if spec else DEFAULT_EASING)

    def reset(self, key: str):
        own = self._overrides.pop(key, None)
        if own and self._settings is not None:
            for field in own:
                self._settings.remove(f"{PREFIX}{key}/{field}")
        self.changed.emit(key)

    def reset_all(self):
        keys = list(self._overrides)
        self._overrides.clear()
        if self._settings is not None:
            for key in keys:
                for field in ("enabled", "ms", "easing"):
                    self._settings.remove(f"{PREFIX}{key}/{field}")
        self.changed.emit("")

    # ---- running --------------------------------------------------------------------------------
    def play(self, key: str, parent, start, end, apply, done=None):
        """Run ``apply(value)`` from ``start`` to ``end`` with this animation's length and curve.

        With the animation off (0 ms) ``apply(end)`` and ``done()`` run at once. Returns the animation or ``None``.
        """
        from . import motion
        duration = self.duration(key)
        if duration == 0:
            apply(end)
            if done is not None:
                done()
            return None
        return motion.animate_value(parent, start, end, duration, apply, easing=self.easing(key), done=done)


_MANAGER: AnimationManager | None = None


def install(settings) -> AnimationManager:
    """Create the app's manager (called once by the main window). Replaces an older one."""
    global _MANAGER
    _MANAGER = AnimationManager(settings)
    return _MANAGER


def get() -> AnimationManager:
    """The app's manager. Without ``install`` (tests, tools) a settings-less one with the defaults is used."""
    global _MANAGER
    if _MANAGER is None:
        _MANAGER = AnimationManager(None)
    return _MANAGER
