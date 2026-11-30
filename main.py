#!/usr/bin/env python3
from __future__ import annotations

import logging
import os
import sys
import time
from pathlib import Path

from PySide6.QtWidgets import QApplication, QStyleFactory
from PySide6.QtGui import QIcon
from PySide6.QtCore import QEventLoop, QSettings, QTimer, Qt

from app import diagnostics, icons, memory, plasma, startup_progress, window_effects
from app.splash import StartupSplash, countdown_text
from app.core import APP_VERSION, APP_ICON_PATH
from app.main_window import ImageTextEditor
from app.settings_registry import experiment_enabled


def _startup_splash(app):
    """Create and show the launch screen while the main window builds.

    It is a ``QSplashScreen`` subclass (``app/splash.py``): rounded corners, a slowly moving
    gradient in the accent colour, a status line and a progress bar.
    """
    splash = StartupSplash(version=APP_VERSION, icon_path=APP_ICON_PATH)
    splash.start()
    return splash


def _ensure_portal_desktop_entry():
    """Make the dataset-studio desktop ID visible to KDE/portal services."""
    if APP_VERSION == "Development" or APP_ICON_PATH.startswith("@"):
        return
    xdg_data_home = os.environ.get("XDG_DATA_HOME", "").strip()
    data_home = Path(xdg_data_home).expanduser() if xdg_data_home else (Path.home() / ".local" / "share")
    applications_dir = data_home / "applications"
    desktop_path = applications_dir / "dataset-studio.desktop"
    executable = os.environ.get("DATASET_STUDIO_EXECUTABLE", "").strip() or (sys.argv[0] if sys.argv and sys.argv[0] else "dataset-studio")
    desktop_text = (
        "[Desktop Entry]\nType=Application\nName=Dataset Studio\n"
        "GenericName=Image and Caption Editor\nComment=Image and caption editor for AI datasets\n"
        f"Exec={executable}\nIcon={APP_ICON_PATH}\nTerminal=false\nStartupNotify=true\n"
        "Categories=Graphics;Utility;\nKeywords=dataset;images;captions;AI;machine learning;training;\nDBusActivatable=false\n"
    )
    try:
        applications_dir.mkdir(parents=True, exist_ok=True)
        if not desktop_path.exists() or desktop_path.read_text(encoding="utf-8") != desktop_text:
            desktop_path.write_text(desktop_text, encoding="utf-8")
    except OSError:
        pass


def main():
    _ensure_portal_desktop_entry()
    # NOTE: we deliberately do NOT set AA_DontUseNativeMenuBar here. Doing so
    # used to be how the KDE global-menu construction race (see
    # ImageTextEditor._setup_menu_bar) was worked around, but it had two
    # problems: it permanently disabled the global/native menu bar even on
    # desktops that provide one (undesired - global menu should be used
    # automatically when the session supports it, in-app menu otherwise),
    # and it did not reliably eliminate the race on every real KDE/Wayland
    # session anyway. The actual fix now lives in _setup_menu_bar: the menu
    # bar is fully built while detached from this window and only attached
    # once construction is complete, so Qt's default native/global-menu
    # auto-detection is safe to leave enabled.
    app = QApplication(sys.argv)
    app.setApplicationName("dataset-studio")
    app.setApplicationDisplayName("Dataset Studio")
    app.setApplicationVersion(APP_VERSION)
    app.setDesktopFileName("dataset-studio")
    app.setWindowIcon(QIcon(APP_ICON_PATH))
    diagnostics.bootstrap()
    if experiment_enabled("experiments/breeze_style"):
        diagnostics.log.info("style: %s (Breeze preferred on KDE; styles available: %s)", plasma.prefer_plasma_style(app, experiment_enabled("experiments/union_style")), ", ".join(QStyleFactory.keys()))
    else:
        diagnostics.log.info("style: %s (Breeze switched off in Settings > Experiments)", app.style().objectName())
    diagnostics.log.info("icons: theme %r (KDE says %r), %d search folder(s), folder icon found=%s", icons.setup_icon_theme(),
                         icons.kde_icon_theme(), len(QIcon.themeSearchPaths()), not QIcon.fromTheme("folder").isNull())
    if not experiment_enabled("experiments/light_token_counter"):
        os.environ["DATASET_STUDIO_TOKENIZER"] = "transformers"
    splash = _startup_splash(app)
    splash.advance("Loading workspace…", 0.04)
    startup_progress.set_hook(splash.advance)      # the window build reports its steps to the splash
    built_at = time.monotonic()
    try:
        window = ImageTextEditor()
    finally:
        startup_progress.set_hook(None)
    diagnostics.log.info("startup: window built in %d ms", (time.monotonic() - built_at) * 1000)
    splash.advance("Opening window…", 0.97)
    diagnostics.log.info("startup: alpha surface check just before show -> %s", window_effects.ensure_alpha_surface(window))
    delay_ms = max(0, min(10000, QSettings("DatasetStudio", "DatasetStudio").value("startup/splash_delay_ms", 0, type=int)))
    if delay_ms:
        # The window stays hidden until the delay is over: the splash is the only thing on screen.
        delay_loop = QEventLoop()
        splash.skip_requested.connect(delay_loop.quit)
        QTimer.singleShot(delay_ms, delay_loop.quit)
        # The line counts down (3, 2, 1). It was a fixed "in N seconds" before; now it repaints only when the shown number changes.
        delay_end = time.monotonic() + delay_ms / 1000.0
        shown = {"text": countdown_text(delay_ms)}
        splash.advance(shown["text"], 1.0)

        def tick_countdown():
            text = countdown_text(max(0, (delay_end - time.monotonic()) * 1000))
            if text != shown["text"]:
                shown["text"] = text
                splash.advance(text)
        countdown = QTimer()
        countdown.setInterval(200)
        countdown.timeout.connect(tick_countdown)
        countdown.start()
        splash.set_skip_hint(True)                  # "Esc to skip", drawn on the splash
        splash.activateWindow()
        splash.setFocus()
        delay_loop.exec()
        countdown.stop()
    shown_at = time.monotonic()
    window.show()                                   # shown under the splash, which closes right away
    app.processEvents()
    splash.finish(window)                           # short fade, then closes once the window is up
    splash.close()
    splash.hide()
    handle = window.windowHandle()
    diagnostics.log.info("startup: splash closed %d ms after the window was shown; translucent=%s alpha_buffer=%s requested_alpha=%s platform=%s",
                         (time.monotonic() - shown_at) * 1000, window.testAttribute(Qt.WA_TranslucentBackground),
                         handle.format().alphaBufferSize() if handle else None,
                         handle.requestedFormat().alphaBufferSize() if handle else None, app.platformName())
    app.processEvents()
    memory.log_snapshot("window ready")
    QTimer.singleShot(0, lambda: diagnostics.log.info("startup: first idle %d ms after the window was shown", (time.monotonic() - shown_at) * 1000))
    code = app.exec()
    _run_pending_flush(window)
    return code


def _run_pending_flush(window):
    """Settings > Experiments > Final Flush: the window is closed and everything is saved or discarded, so remove the traces now."""
    pending = getattr(window, "_pending_flush", None)
    if not pending:
        return
    from app import flush
    results = flush.execute(pending["entries"], pending["selected"], pending["settings_file"], pending["app_data_dir"], pending["log_dir"])
    failed = [item for item in results if not item[1].startswith("removed")]
    for path, outcome in failed:
        print(f"final flush: {path}: {outcome}", file=sys.stderr)


def _exit_now(code):
    """Leave the process without running C++ static destructors.

    On the KDE session, closing the app crashed (SEGV, core dump) AFTER everything had been
    closed cleanly: the crash was in ``libKF6WindowSystem`` (the blur request library), in the
    destructor of a global object that runs from ``exit()`` once Qt is already gone. The window
    has already stopped every worker and thread and saved its settings in ``closeEvent``, so the
    only things left to do are flushing the log and the settings, then leaving.
    """
    try:
        QSettings("DatasetStudio", "DatasetStudio").sync()
        diagnostics._flush()
        logging.shutdown()
        sys.stdout.flush()
        sys.stderr.flush()
    except Exception:
        pass
    os._exit(int(code or 0))


if __name__ == "__main__":
    _code = main()
    if experiment_enabled("experiments/hard_exit_on_close"):
        _exit_now(_code)
    sys.exit(_code)
