"""Shared pieces for showing what a download is doing (2.14.18).

No Qt and no heavy imports, so the worker subprocesses can use it. Every place that downloads something (WD14, Florence-2 and CLIP
models, the SD1.5 tokenizer, the face detector) reports ``(text, fraction)``: ``text`` is what to show ("Downloading WD14 model 25% (939 MB of
3.78 GB)") and ``fraction`` is 0.0 to 1.0, or a negative number when the size is not known yet (the caller then shows the endless busy bar).
"""
from __future__ import annotations

import threading
import time


def human_bytes(value: float) -> str:
    value = float(value)
    if value < 1024 ** 2:
        return f"{value / 1024:.0f} KB"
    if value < 1024 ** 3:
        return f"{value / 1024 ** 2:.0f} MB"
    return f"{value / 1024 ** 3:.2f} GB"


def format_progress(label: str, done: float, total: float) -> tuple[str, float]:
    """``(text, fraction)`` for ``done`` of ``total`` bytes; fraction -1.0 and a plain text when ``total`` is not known."""
    if total and total > 0:
        fraction = max(0.0, min(1.0, float(done) / float(total)))
        return f"Downloading {label} {fraction:.0%} ({human_bytes(done)} of {human_bytes(total)})", fraction
    return f"Downloading {label}…", -1.0


class DownloadCancelled(RuntimeError):
    """Raised inside a download when ``DownloadProgress.should_stop`` says so (2.15.0)."""


class DownloadProgress:
    """Adds up the progress bars ``huggingface_hub`` creates (one per file, plus one for the file count) into one figure.

    ``should_stop`` (optional): called on every tick; when it returns true the download is aborted with
    :class:`DownloadCancelled`. This is how a download that runs in a thread of this process (the token counter files)
    can be stopped; the other downloads run in a subprocess that is simply terminated.
    """

    def __init__(self, report, label: str = "model", should_stop=None):
        self.report = report
        self.label = label
        self.bars = {}
        self.should_stop = should_stop
        self._lock = threading.Lock()      # huggingface_hub downloads several files in threads at once (2.16.1)

    @staticmethod
    def _is_transfer_bar(desc: str) -> bool:
        """huggingface_hub 2.x keeps a second byte bar, "Downloading bytes", for network traffic. Its total is a made-up
        estimate (it grows with the count), so it must not be added to the real one (that doubled every size)."""
        return str(desc or "").lower().startswith("downloading bytes")

    def update(self, bar_id, done, total, unit, desc=""):
        with self._lock:
            self.bars[bar_id] = (float(done or 0), float(total or 0), str(unit or ""), self._is_transfer_bar(desc))
            bars = list(self.bars.values())
        sized = [(d, t) for d, t, u, transfer in bars if u in ("B", "iB") and t > 0 and not transfer]
        if sized:
            done_sum = sum(min(d, t) for d, t in sized)
            text, fraction = format_progress(self.label, done_sum, sum(t for _, t in sized))
        else:
            moved = max((d for d, _, u, transfer in bars if transfer and u in ("B", "iB")), default=0.0)
            if moved > 0:                                      # the real total is not known yet, but bytes are coming in
                text, fraction = f"Downloading {self.label}… ({human_bytes(moved)} so far)", -1.0
            else:
                text, fraction = f"Downloading {self.label}…", -1.0
        self.report(text, fraction)


def progress_bar_class(progress: DownloadProgress):
    """A ``tqdm`` class for ``huggingface_hub.snapshot_download(tqdm_class=...)`` that feeds ``progress``."""
    from huggingface_hub.utils import tqdm as hf_tqdm

    class Reporter(hf_tqdm):
        # A bar that huggingface_hub switched off (HF_HUB_DISABLE_PROGRESS_BARS) keeps no unit and does not count, so this class
        # keeps its own copy of both (2.16.1): the figures in the app do not depend on that setting.
        def __init__(self, *args, **kwargs):
            self._own_unit = str(kwargs.get("unit", "") or "")
            self._own_n = float(kwargs.get("initial", 0) or 0)
            super().__init__(*args, **kwargs)
            self._notify()

        def update(self, n=1):
            self._own_n += float(n or 0)
            result = super().update(n)
            self._notify()
            stop = progress.should_stop
            if stop is not None and stop():
                raise DownloadCancelled("The download was stopped.")
            return result

        def refresh(self, *args, **kwargs):
            # huggingface_hub 2.x sets ``total`` directly and then calls refresh(): without this the size stayed unknown.
            result = super().refresh(*args, **kwargs)
            self._notify()
            return result

        def _notify(self):
            try:
                done = max(float(getattr(self, "n", 0) or 0), self._own_n)
                desc = getattr(self, "desc", "") or ""
                progress.update(id(self), done, getattr(self, "total", 0), getattr(self, "unit", "") or self._own_unit, desc)
            except Exception:            # a progress report must never break the download
                pass

    return Reporter


def throttled(send, interval: float = 0.25):
    """``report(text, fraction)`` that calls ``send(text, fraction)`` at most every ``interval`` seconds while a download ticks.

    Other messages (loading a model, starting) always go through, and so does the last tick (fraction 1.0). Errors from ``send``
    (a closed pipe) are swallowed: a progress report must never stop the real work.
    """
    state = {"time": 0.0}

    def report(text, fraction):
        now = time.monotonic()
        ticking = str(text).startswith("Downloading") and fraction < 1.0
        if ticking and now - state["time"] < interval:
            return
        state["time"] = now
        try:
            send(str(text), float(fraction))
        except Exception:
            pass

    return report
