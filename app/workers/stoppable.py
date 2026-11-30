"""Helpers that make background jobs stop quickly and safely (2.15.0).

Why this file exists
--------------------
Every long job (AI caption, batch captions, content rating, similarity, token counter) runs in a ``QThread``.
Until 2.14.21 the jobs were wired like this::

    worker.finished.connect(thread.quit)          # a *queued* call: it runs in the window's thread

and the window's close path did::

    worker.request_cancel(); thread.wait(10000)   # the window's thread now sleeps

The queued ``thread.quit`` can only run when the window's thread is free, but that thread was asleep inside
``wait()``. So the job ended, ``quit`` stayed in the queue, ``wait`` ran into its 10 s limit and the app said
"could not stop the worker cleanly". ``quit_on`` connects the signal *directly*: ``QThread.quit`` is thread-safe, so it
runs in the worker's own thread right when the job ends, and ``wait`` returns at once.
"""
from __future__ import annotations

from PySide6.QtCore import Qt


def quit_on(thread, *signals):
    """Quit ``thread``'s event loop the moment any of ``signals`` fires (direct call, safe while the window waits)."""
    for signal in signals:
        signal.connect(thread.quit, Qt.DirectConnection)


def terminate(process) -> bool:
    """Ask a worker subprocess to stop. Never raises: another thread may be closing the same process right now."""
    if process is None:
        return False
    try:
        if process.is_alive():
            process.terminate()
            return True
    except (AttributeError, ValueError, OSError):      # already closed / gone
        pass
    return False


def stop_thread(thread, worker=None, timeout_ms=10000) -> bool:
    """Cancel ``worker``, quit ``thread`` and wait for it. ``True`` when the thread has really ended.

    Only for shutdown paths that must not leave a thread behind. A Stop button must NOT call this: it only
    asks (``worker.request_cancel()``) and lets the job end by itself, so the window never freezes.
    """
    if thread is None:
        return True
    try:
        if worker is not None and hasattr(worker, "request_cancel"):
            worker.request_cancel()
        if not thread.isRunning():
            return True
        thread.quit()
        return bool(thread.wait(int(timeout_ms)))
    except RuntimeError:                               # the C++ object is already gone: nothing left to wait for
        return True
