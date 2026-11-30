"""Opt-in diagnostic logging.

Off by default and free when off: the ``dataset_studio`` logger is silenced, no file is
created and no hook is installed. Turn it on from Settings > Advanced, or start the app with
``DATASET_STUDIO_LOG=1`` (events) / ``DATASET_STUDIO_LOG=trace``.

Two levels:

* ``events``: session header, UI activity (window show/close, button clicks, menu actions,
  shortcuts, tab changes), status-bar messages, settings changes, file writes, directory
  scans / reloads, memory trims, Qt warnings, uncaught exceptions (main and worker threads),
  and a once-a-minute heartbeat.
* ``trace``: everything above plus one line per call of every ``app.*`` Python function with
  its duration (rate-limited per function). Very verbose; GUI thread and Python threads only.

Privacy: typed text is never recorded (plain printable keys are skipped, caption content is
never logged). File paths and names are.

Disk use: writes are buffered (64 KiB) and flushed once a second, immediately for errors and at
exit; the log rotates at 8 MiB with 3 backups.
"""
from __future__ import annotations

import atexit
import logging
import logging.handlers
import os
import platform
import sys
import threading
import time
import traceback
import weakref
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QSettings, Qt, QTimer, QtMsgType, Slot, qInstallMessageHandler
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QAbstractButton, QApplication, QMenu, QTabBar, QWidget

ENV_VAR = "DATASET_STUDIO_LOG"
LEVELS = ("events", "trace")
LOG_NAME = "dataset-studio.log"
MAX_BYTES = 8 * 1024 * 1024
BACKUPS = 3
_OFF = logging.CRITICAL + 1

LOGGER = logging.getLogger("dataset_studio")
LOGGER.propagate = False
LOGGER.setLevel(_OFF)
LOGGER.addHandler(logging.NullHandler())
log = LOGGER  # ``from .diagnostics import log``; ``log.info("file: wrote %s", name)``

_APP_PREFIX = str(Path(__file__).resolve().parent) + os.sep
_SKIPPED_TRACE_NAMES = {"eventFilter", "paint", "paintEvent", "sizeHint", "minimumSizeHint", "data", "rowCount",
                        "flags", "columnCount", "index", "parent", "headerData", "__hash__", "__eq__",
                        # tiny helpers that run on every repaint of the glass window: 1900 lines of nothing
                        "<genexpr>", "_over", "clamp_opacity", "clamp_intensity", "tint_alpha", "_current_tint",
                        "paint_tint", "paint_frost", "_dot_style", "kind_color"}


class _BufferedRotatingHandler(logging.handlers.RotatingFileHandler):
    """Rotating file handler that does not flush after every record."""

    def _open(self):
        return open(self.baseFilename, self.mode, encoding=self.encoding, errors=self.errors, buffering=64 * 1024)

    def flush(self):  # StreamHandler.emit calls this per record; the timer does the real flush
        pass

    def flush_now(self):
        self.acquire()
        try:
            if self.stream is not None and not self.stream.closed:
                self.stream.flush()
        except (OSError, ValueError):
            pass
        finally:
            self.release()

    def emit(self, record):
        super().emit(record)
        if record.levelno >= logging.ERROR:
            self.flush_now()


class _State:
    handler = None
    level = "events"
    path = None
    prev_excepthook = None
    prev_threading_hook = None
    prev_unraisable = None
    prev_qt_handler = None
    qt_handler_installed = False
    timer = None
    ticks = 0
    relay = None
    ui_filter = None
    editor_ref = None
    atexit_registered = False
    patched = []          # [(object, attribute_name)] instance-level patches to undo
    profiler_on = False


S = _State


# ---------------------------------------------------------------- public API

def is_enabled() -> bool:
    return S.handler is not None


def current_level() -> str:
    return S.level


def log_dir() -> Path:
    from .core import APP_DATA_DIR
    return Path(APP_DATA_DIR) / "logs"


def log_path() -> Path:
    return S.path or (log_dir() / LOG_NAME)


def env_request():
    """Level requested through ``DATASET_STUDIO_LOG`` (None when unset/off)."""
    value = os.environ.get(ENV_VAR, "").strip().casefold()
    if value in ("", "0", "off", "false", "no"):
        return None
    return "trace" if value in ("trace", "2", "all") else "events"


def bootstrap():
    """Enable logging at startup from the environment or the saved setting."""
    level = env_request()
    if level is None:
        try:
            settings = QSettings("DatasetStudio", "DatasetStudio")
            if settings.value("diagnostics/log_enabled", False, type=bool):
                level = str(settings.value("diagnostics/log_level", "events"))
        except Exception:
            level = None
    if level:
        enable(level)


def enable(level: str = "events", directory=None, max_bytes: int = MAX_BYTES) -> Path:
    """Start logging (or change the level if already on). Returns the log file path."""
    level = level if level in LEVELS else "events"
    if is_enabled():
        set_level(level)
        return log_path()
    directory = Path(directory) if directory is not None else log_dir()
    directory.mkdir(parents=True, exist_ok=True)
    S.path = directory / LOG_NAME
    handler = _BufferedRotatingHandler(S.path, maxBytes=max_bytes, backupCount=BACKUPS, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s.%(msecs)03d %(levelname)-7s [%(threadName)s] %(message)s",
                                           "%Y-%m-%d %H:%M:%S"))
    LOGGER.handlers = [handler]
    S.handler = handler
    LOGGER.setLevel(logging.DEBUG)
    S.level = level
    _write_header()
    _install_exception_hooks()
    _install_qt_handler()
    _start_timer()
    if not S.atexit_registered:
        atexit.register(_flush)
        S.atexit_registered = True
    set_level(level)
    return S.path


def disable() -> None:
    if not is_enabled():
        return
    LOGGER.info("diagnostic logging turned off")
    _stop_profiler()
    detach_editor()
    _stop_timer()
    _uninstall_qt_handler()
    _uninstall_exception_hooks()
    handler = S.handler
    S.handler = None
    LOGGER.setLevel(_OFF)
    LOGGER.handlers = [logging.NullHandler()]
    try:
        handler.close()
    except (OSError, ValueError):
        pass


def set_level(level: str) -> None:
    if not is_enabled():
        return
    level = level if level in LEVELS else "events"
    changed = level != S.level
    S.level = level
    if changed:
        LOGGER.info("log level: %s", level)
    if level == "trace":
        _start_profiler()
    else:
        _stop_profiler()


def clear_logs() -> int:
    """Delete rotated logs and empty the live one. Returns the number of files touched."""
    directory = S.path.parent if S.path else log_dir()
    touched = 0
    for path in sorted(directory.glob(LOG_NAME + "*")):
        try:
            if S.handler is not None and path == S.path:
                S.handler.acquire()
                try:
                    S.handler.stream.flush()
                    S.handler.stream.truncate(0)
                finally:
                    S.handler.release()
            else:
                path.unlink()
            touched += 1
        except OSError:
            pass
    return touched


def attach_editor(editor) -> None:
    """Hook the pieces that need the main window (status bar, settings, actions, UI events)."""
    if not is_enabled():
        return
    detach_editor()
    S.editor_ref = weakref.ref(editor)
    S.relay = _Relay()
    S.ui_filter = _UiFilter()
    app = QApplication.instance()
    if app is not None:
        app.installEventFilter(S.ui_filter)
        app.focusChanged.connect(S.relay.on_focus_changed)
    label = getattr(editor, "status_label", None)
    if label is not None:
        _patch(label, "setText", _wrap_status(label))
    settings = getattr(editor, "settings", None)
    if settings is not None:
        _patch(settings, "setValue", _wrap_setvalue(settings))
    _hook_actions(editor)
    _hook_tabs(editor)
    LOGGER.info("ui: hooks attached to main window (%s children)", len(editor.findChildren(QObject)))


def detach_editor() -> None:
    editor = S.editor_ref() if S.editor_ref else None
    app = QApplication.instance()
    if S.ui_filter is not None and app is not None:
        try:
            app.removeEventFilter(S.ui_filter)
        except RuntimeError:
            pass
    if app is not None and S.relay is not None:
        try:
            app.focusChanged.disconnect(S.relay.on_focus_changed)
        except (RuntimeError, TypeError):
            pass
    for obj, name in S.patched:
        try:
            obj.__dict__.pop(name, None)
        except (AttributeError, RuntimeError):
            pass
    S.patched = []
    if editor is not None and S.relay is not None:
        _unhook(editor)
    S.relay = None
    S.ui_filter = None
    S.editor_ref = None


# ---------------------------------------------------------------- internals

def _flush():
    if S.handler is not None:
        S.handler.flush_now()


def _write_header():
    from .core import APP_DATA_DIR, APP_VERSION
    try:
        import PySide6
        from PySide6.QtCore import qVersion
        qt = f"PySide6 {PySide6.__version__} / Qt {qVersion()}"
    except Exception:
        qt = "PySide6 ?"
    watches = ""
    try:
        watches = Path("/proc/sys/fs/inotify/max_user_watches").read_text().strip()
    except OSError:
        pass
    env = {k: os.environ[k] for k in ("QT_QPA_PLATFORM", "WAYLAND_DISPLAY", "XDG_SESSION_TYPE", "XDG_CURRENT_DESKTOP")
           if k in os.environ}
    env.update({k: v for k, v in os.environ.items() if k.startswith("DATASET_STUDIO_")})
    LOGGER.info("=" * 20 + " session start " + "=" * 20)
    LOGGER.info("app: Dataset Studio %s pid=%s argv=%s", APP_VERSION, os.getpid(), sys.argv)
    LOGGER.info("runtime: Python %s, %s, %s", platform.python_version(), qt, platform.platform())
    LOGGER.info("env: %s inotify.max_user_watches=%s data_dir=%s", env, watches or "?", APP_DATA_DIR)
    LOGGER.info("log: level=%s file=%s", S.level, S.path)


def _install_exception_hooks():
    S.prev_excepthook = sys.excepthook
    S.prev_threading_hook = threading.excepthook
    S.prev_unraisable = sys.unraisablehook

    def excepthook(exc_type, exc, tb):
        LOGGER.error("exc: uncaught exception\n%s", "".join(traceback.format_exception(exc_type, exc, tb)).rstrip())
        _flush()
        (S.prev_excepthook or sys.__excepthook__)(exc_type, exc, tb)

    def thread_hook(args):
        LOGGER.error("exc: uncaught exception in thread %s\n%s", getattr(args.thread, "name", "?"),
                     "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)).rstrip())
        _flush()
        if S.prev_threading_hook is not None:
            S.prev_threading_hook(args)

    def unraisable(args):
        LOGGER.error("exc: unraisable %r in %r", args.exc_value, args.object)
        if S.prev_unraisable is not None:
            S.prev_unraisable(args)

    sys.excepthook = excepthook
    threading.excepthook = thread_hook
    sys.unraisablehook = unraisable
    S._hooks = (excepthook, thread_hook, unraisable)


def _uninstall_exception_hooks():
    hooks = getattr(S, "_hooks", None)
    if hooks is None:
        return
    if sys.excepthook is hooks[0]:
        sys.excepthook = S.prev_excepthook or sys.__excepthook__
    if threading.excepthook is hooks[1]:
        threading.excepthook = S.prev_threading_hook or threading.__excepthook__
    if sys.unraisablehook is hooks[2]:
        sys.unraisablehook = S.prev_unraisable or sys.__unraisablehook__
    S._hooks = None


_QT_LEVELS = {QtMsgType.QtDebugMsg: logging.DEBUG, QtMsgType.QtInfoMsg: logging.INFO,
              QtMsgType.QtWarningMsg: logging.WARNING, QtMsgType.QtCriticalMsg: logging.ERROR,
              QtMsgType.QtFatalMsg: logging.CRITICAL}


def _install_qt_handler():
    def handler(mode, context, message):
        try:
            category = getattr(context, "category", "") or "default"
            LOGGER.log(_QT_LEVELS.get(mode, logging.INFO), "qt[%s]: %s", category, message)
        except Exception:
            pass
        previous = S.prev_qt_handler
        if previous is not None:
            previous(mode, context, message)
        else:
            sys.stderr.write(f"{message}\n")

    S.prev_qt_handler = qInstallMessageHandler(handler)
    S._qt_handler = handler
    S.qt_handler_installed = True


def _uninstall_qt_handler():
    if S.qt_handler_installed:
        qInstallMessageHandler(S.prev_qt_handler)
        S.qt_handler_installed = False
        S._qt_handler = None


def _start_timer():
    if QApplication.instance() is None or S.timer is not None:
        return
    S.ticks = 0
    timer = QTimer()
    timer.setInterval(1000)
    timer.timeout.connect(_tick)
    timer.start()
    S.timer = timer


def _stop_timer():
    if S.timer is not None:
        S.timer.stop()
        S.timer.deleteLater()
        S.timer = None


def _tick():
    _flush()
    S.ticks += 1
    if S.ticks % 60 == 0:
        _heartbeat()


def _heartbeat():
    try:
        from . import memory
        rss = memory.current_rss_mb()
        editor = S.editor_ref() if S.editor_ref else None
        pairs = len(getattr(editor, "pairs", ()) or ()) if editor is not None else "-"
        LOGGER.info("heartbeat: rss=%s MB threads=%s pairs=%s loaded=%s", f"{rss:.0f}" if rss is not None else "?",
                    threading.active_count(), pairs, memory.loaded_heavy_modules())
    except Exception:
        pass


def _patch(obj, name, replacement):
    try:
        setattr(obj, name, replacement)
        S.patched.append((obj, name))
    except (AttributeError, RuntimeError):
        pass


def _wrap_status(label):
    original = type(label).setText

    def set_text(text, *args):
        LOGGER.info("status: %s", str(text).replace("\n", " | "))
        return original(label, text, *args)
    return set_text


def _wrap_setvalue(settings):
    original = type(settings).setValue

    def set_value(key, value):
        text = repr(value)
        LOGGER.info("settings: %s = %s", key, text if len(text) <= 200 else text[:200] + "…")
        return original(settings, key, value)
    return set_value


def _describe(widget) -> str:
    text = ""
    for attr in ("text", "windowTitle", "objectName"):
        getter = getattr(widget, attr, None)
        if callable(getter):
            try:
                text = str(getter()).strip()
            except RuntimeError:
                text = ""
            if text:
                break
    text = text.replace("\n", " ")[:80]
    return f"{type(widget).__name__}" + (f" '{text}'" if text else "")


class _Relay(QObject):
    @Slot()
    def on_action(self):
        action = self.sender()
        if isinstance(action, QAction):
            checked = f" checked={action.isChecked()}" if action.isCheckable() else ""
            LOGGER.info("ui: action '%s'%s shortcut=%s", action.text().replace("&", ""), checked,
                        action.shortcut().toString() or "-")

    @Slot(int)
    def on_tab(self, index):
        bar = self.sender()
        if isinstance(bar, QTabBar):
            LOGGER.info("ui: tab -> '%s'", bar.tabText(index))

    @Slot("QWidget*", "QWidget*")
    def on_focus_changed(self, old, new):
        if new is not None:
            LOGGER.debug("ui: focus -> %s", _describe(new))


def _hook_actions(root):
    relay = S.relay
    if relay is None:
        return
    for action in root.findChildren(QAction):
        if action.property("dsLogHooked"):
            continue
        action.triggered.connect(relay.on_action)
        action.setProperty("dsLogHooked", True)


def _hook_tabs(root):
    relay = S.relay
    if relay is None:
        return
    for bar in root.findChildren(QTabBar):
        if not bar.property("dsLogHooked"):
            bar.currentChanged.connect(relay.on_tab)
            bar.setProperty("dsLogHooked", True)


def _unhook(root):
    relay = S.relay
    for action in root.findChildren(QAction):
        if action.property("dsLogHooked"):
            try:
                action.triggered.disconnect(relay.on_action)
            except (RuntimeError, TypeError):
                pass
            action.setProperty("dsLogHooked", None)
    for bar in root.findChildren(QTabBar):
        if bar.property("dsLogHooked"):
            try:
                bar.currentChanged.disconnect(relay.on_tab)
            except (RuntimeError, TypeError):
                pass
            bar.setProperty("dsLogHooked", None)


_WATCHED = {QEvent.Show, QEvent.Hide, QEvent.Close, QEvent.MouseButtonRelease, QEvent.KeyPress,
            QEvent.WindowStateChange, QEvent.Resize}
_PLAIN_MODIFIERS = Qt.NoModifier | Qt.ShiftModifier | Qt.KeypadModifier


class _UiFilter(QObject):
    def __init__(self):
        super().__init__()
        self._last_resize = {}

    def eventFilter(self, obj, event):
        try:
            kind = event.type()
            if kind in _WATCHED:
                self._handle(obj, event, kind)
        except Exception:
            pass
        return False

    def _handle(self, obj, event, kind):
        if kind == QEvent.MouseButtonRelease:
            if isinstance(obj, QAbstractButton) and obj.isEnabled():
                LOGGER.info("ui: click %s", _describe(obj))
            return
        if kind == QEvent.KeyPress:
            self._key(obj, event)
            return
        if not isinstance(obj, QWidget) or not obj.isWindow():
            if kind == QEvent.Show and isinstance(obj, QMenu):
                editor = S.editor_ref() if S.editor_ref else None
                if editor is not None:
                    _hook_actions(obj)
            return
        if kind == QEvent.Resize:
            now = time.monotonic()
            if now - self._last_resize.get(id(obj), 0.0) < 0.5:
                return
            self._last_resize[id(obj)] = now
            LOGGER.debug("ui: resize %s %sx%s", _describe(obj), obj.width(), obj.height())
            return
        names = {QEvent.Show: "shown", QEvent.Hide: "hidden", QEvent.Close: "close requested",
                 QEvent.WindowStateChange: "state changed"}
        LOGGER.info("ui: window %s: %s", names.get(kind, kind), _describe(obj))

    @staticmethod
    def _key(obj, event):
        modifiers = event.modifiers()
        text = event.text()
        if text.isprintable() and text and not (modifiers & ~_PLAIN_MODIFIERS):
            return  # ordinary typing: never recorded
        try:
            combo = QKeySequence(event.keyCombination()).toString()
        except Exception:
            combo = f"key={int(event.key())}"
        if event.key() in (Qt.Key_Shift, Qt.Key_Control, Qt.Key_Alt, Qt.Key_Meta):
            return
        LOGGER.debug("ui: key %s in %s", combo or "?", type(obj).__name__)


# ---------------------------------------------------------------- call tracing

_allowed = {}
_starts = threading.local()
_rate = {}
_RATE_LIMIT = 50


def _is_traced(code) -> bool:
    ok = _allowed.get(code)
    if ok is None:
        ok = (code.co_filename.startswith(_APP_PREFIX)
              and not code.co_filename.endswith(os.sep + "diagnostics.py")
              and code.co_name not in _SKIPPED_TRACE_NAMES)
        _allowed[code] = ok
    return ok


def _profile(frame, event, arg):
    try:
        if event != "call" and event != "return":
            return
        code = frame.f_code
        if not _is_traced(code):
            return
        stack = getattr(_starts, "stack", None)
        if stack is None:
            stack = _starts.stack = []
        if event == "call":
            stack.append(time.perf_counter())
            return
        if not stack:
            return
        elapsed = (time.perf_counter() - stack.pop()) * 1000.0
        now = time.monotonic()
        window = _rate.get(code)
        if window is None or now - window[0] >= 1.0:
            if window is not None and window[2]:
                LOGGER.debug("trace: %s suppressed %d calls", _qualname(frame), window[2])
            window = _rate[code] = [now, 0, 0]
        window[1] += 1
        if window[1] > _RATE_LIMIT:
            window[2] += 1
            return
        LOGGER.debug("trace: %s %.2f ms (depth %d)", _qualname(frame), elapsed, len(stack))
    except Exception:
        return


def _qualname(frame) -> str:
    module = frame.f_globals.get("__name__", "?")
    return f"{module}.{getattr(frame.f_code, 'co_qualname', frame.f_code.co_name)}"


def _start_profiler():
    if S.profiler_on:
        return
    _starts.stack = []
    sys.setprofile(_profile)
    threading.setprofile(_profile)
    S.profiler_on = True


def _stop_profiler():
    if not S.profiler_on:
        return
    sys.setprofile(None)
    threading.setprofile(None)
    _rate.clear()
    S.profiler_on = False
