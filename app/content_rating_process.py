"""Isolated WD14 content-rating subprocess.

This module deliberately contains no Qt event loop. The parent Qt application
communicates with it through a multiprocessing pipe so an ONNX Runtime native
crash is confined to this process.
"""
from __future__ import annotations

import multiprocessing as mp
from pathlib import Path


def run_content_rating_process(
    send_conn,
    image_paths,
    model_name,
    general_threshold,
    character_threshold,
):
    """Run WD14 inference for *image_paths* and stream results to the parent."""
    try:
        # Import inside the child so ONNX Runtime is loaded only after the
        # subprocess has been created. The model/session cache then lives only
        # in this process and is reused for the whole batch.
        import time

        from .workers import AIWorker
        from .workers.wd14 import ensure_wd14_model

        # Phase messages ("status", 0, text, "", fraction, ""): the parent shows them instead of a stale "Hashing" while the
        # model is downloaded (can take minutes) and loaded. fraction -1.0 = not known (busy bar).
        last_sent = [0.0]

        def report(text, fraction):
            now = time.monotonic()
            if fraction >= 1.0 or now - last_sent[0] >= 0.25:
                last_sent[0] = now
                send_conn.send(("status", 0, text, "", float(fraction), ""))

        AIWorker.status_report = lambda text, fraction: report(text, fraction)
        send_conn.send(("status", 0, "Checking the rating model…", "", -1.0, ""))
        ensure_wd14_model(model_name, report)
        send_conn.send(("status", 0, "Loading the rating model…", "", -1.0, ""))

        total = len(image_paths)
        for index, image_path in enumerate(image_paths, 1):
            try:
                worker = AIWorker(
                    str(image_path),
                    model_name,
                    "Content Rating",
                    "",
                    general_threshold,
                    character_threshold,
                )
                rating, confidence = worker.generate_content_rating()
                send_conn.send(("result", index, str(image_path), rating, float(confidence), ""))
            except Exception as exc:
                send_conn.send(("error", index, str(image_path), "", 0.0, str(exc)))
        send_conn.send(("finished", total, "", "", 0.0, ""))
    except BaseException as exc:
        # BaseException is intentional here: if initialization fails with an
        # unusual exception, make the parent aware when the interpreter can
        # still communicate. Native crashes (SIGSEGV etc.) cannot send this
        # message; the parent detects that the process died unexpectedly.
        try:
            send_conn.send(("fatal", 0, "", "", 0.0, f"{type(exc).__name__}: {exc}"))
        except Exception:
            pass
    finally:
        send_conn.close()


def start_content_rating_process(image_paths, model_name, general_threshold, character_threshold):
    """Create an isolated WD14 process using the spawn start method."""
    context = mp.get_context("spawn")
    parent_conn, child_conn = context.Pipe(duplex=False)
    process = context.Process(
        target=run_content_rating_process,
        args=(
            child_conn,
            [str(Path(path)) for path in image_paths],
            str(model_name),
            float(general_threshold),
            float(character_threshold),
        ),
        name="dataset-studio-wd14",
        daemon=True,
    )
    process.start()
    child_conn.close()
    return process, parent_conn
