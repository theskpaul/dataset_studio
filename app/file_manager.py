"""Show a folder (or select a file) in the desktop's file manager, and say why when that fails.

2.14.1 and earlier started ``xdg-open`` straight from the app. The Nix launcher gives the app the *program's*
PATH, not the desktop's, so on NixOS ``xdg-open`` is often simply not found and nothing opened.
The order here avoids depending on PATH where it can:

1. the ``org.freedesktop.FileManager1`` D-Bus service (Dolphin, Nautilus, Thunar ... all offer it;
   it can also *select* the file),
2. a command found on PATH or in the usual NixOS / system folders: ``gio open``, ``xdg-open``,
   ``kde-open``, then the file managers themselves,
3. Qt's own opener (``QDesktopServices``) as the last resort: on KDE it can show an "Open with"
   chooser (and then fail with "'org.kde.dolphin' was not found" on NixOS), so it must not come first.

2.14.11: the D-Bus call used a ``Block`` constant that QDBusMessage does not have (the call mode is
``QDBus.CallMode.Block``). The AttributeError was caught, so the service step silently failed on every
call and the app fell through to ``QDesktopServices``: the "Open with" chooser and the
"'org.kde.dolphin' was not found" error.

Every step reports back, so a failure is shown with the reason instead of doing nothing.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from PySide6.QtCore import QProcess, QUrl
from PySide6.QtGui import QDesktopServices

from . import diagnostics

_FALLBACK_BIN_DIRS = (
    "/run/current-system/sw/bin", "/run/wrappers/bin", "/usr/local/bin", "/usr/bin", "/bin",
)
# (program, arguments before the folder)
_COMMANDS = (
    ("gio", ["open"]), ("xdg-open", []), ("kde-open", []), ("kde-open6", []), ("kioclient", ["exec"]),
    ("dolphin", []), ("nautilus", []), ("thunar", []), ("pcmanfm", []), ("nemo", []), ("caja", []),
)


def _find_program(name: str) -> str | None:
    found = shutil.which(name)
    if found:
        return found
    extra = [os.path.join(os.environ.get("HOME", ""), ".nix-profile", "bin"),
             os.path.join("/etc/profiles/per-user", os.environ.get("USER", ""), "bin"), *_FALLBACK_BIN_DIRS]
    for folder in extra:
        candidate = os.path.join(folder, name)
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def _call_file_manager_service(method: str, uri: str) -> tuple[bool, str]:
    """``ShowItems`` (select a file) / ``ShowFolders`` (open a folder) on the FileManager1 D-Bus service."""
    try:
        from PySide6.QtDBus import QDBus, QDBusConnection, QDBusMessage
    except ImportError:
        return False, "Qt D-Bus is not available"
    try:
        bus = QDBusConnection.sessionBus()
        if not bus.isConnected():
            return False, "no D-Bus session bus"
        message = QDBusMessage.createMethodCall(
            "org.freedesktop.FileManager1", "/org/freedesktop/FileManager1", "org.freedesktop.FileManager1", method)
        message.setArguments([[uri], "dataset-studio"])
        reply = bus.call(message, QDBus.CallMode.Block, 3000)
        if reply.type() == QDBusMessage.MessageType.ErrorMessage:
            return False, f"file manager service: {reply.errorMessage() or reply.errorName()}"
        return True, ""
    except Exception as exc:                 # never let a desktop quirk crash the app
        return False, f"file manager service: {exc}"


def _start_command(path: str, folder: Path) -> tuple[bool, str]:
    reasons = []
    for program, args in _COMMANDS:
        exe = _find_program(program)
        if exe is None:
            continue
        if QProcess.startDetached(exe, [*args, str(folder)]):
            return True, ""
        reasons.append(f"{program} did not start")
    return False, "; ".join(reasons) or "no file manager command was found (looked for gio, xdg-open, kde-open, dolphin, nautilus ...)"


def show_in_file_manager(path, select: bool = False) -> tuple[bool, str]:
    """Open ``path`` (a folder) or, with ``select=True`` and a file, its folder with the file selected.

    Returns ``(ok, reason)``; ``reason`` is empty on success.
    """
    target = Path(path)
    is_file = target.is_file()
    folder = target.parent if is_file else target
    if not folder.is_dir():
        return False, f"The folder does not exist: {folder}"
    failures = []
    if select and is_file:
        ok, why = _call_file_manager_service("ShowItems", QUrl.fromLocalFile(str(target)).toString())
    else:
        ok, why = _call_file_manager_service("ShowFolders", QUrl.fromLocalFile(str(folder)).toString())
    if ok:
        return True, ""
    failures.append(why)
    ok, why = _start_command(str(target), folder)
    if ok:
        return True, ""
    failures.append(why)
    if QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))):
        return True, ""
    failures.append("Qt could not open it")
    reason = "; ".join(f for f in failures if f)
    diagnostics.log.warning("file manager: could not open %s (%s)", folder, reason)
    return False, reason
