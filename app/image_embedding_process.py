"""Isolated CLIP image-embedding subprocess.

Mirrors content_rating_process.py and ai_caption_process.py's batch mode:
no Qt event loop here, communicates over a multiprocessing pipe so a native
PyTorch/Transformers crash is confined to this process, and the embedding
model is loaded once and reused for the whole batch instead of once per
image.
"""
from __future__ import annotations

import multiprocessing as mp
from pathlib import Path


def run_image_embedding_process(send_conn, image_paths):
    """Compute a CLIP embedding for every path in *image_paths* and stream results."""
    try:
        from .download_progress import throttled
        from .workers import AIWorker

        send_status = throttled(lambda text, fraction: send_conn.send(("status", 0, text, None, fraction)))
        model_ready = [False]

        def report(text, fraction):
            if str(text).startswith("Computing"):           # said once the model is loaded
                model_ready[0] = True
            send_status(text, fraction)

        AIWorker.status_report = report
        total = len(image_paths)
        for index, image_path in enumerate(image_paths, 1):
            try:
                worker = AIWorker(str(image_path), "", "", "", 0.0, 0.0)
                vector = worker.generate_embedding()
                send_conn.send(("result", index, str(image_path), vector, ""))
                model_ready[0] = True
            except Exception as exc:
                if not model_ready[0]:
                    raise              # the model could not be downloaded or loaded: stop with that one reason (see ai_caption_process)
                send_conn.send(("error", index, str(image_path), None, str(exc)))
        send_conn.send(("finished", total, "", None, ""))
    except BaseException as exc:
        # BaseException is intentional here: if initialization fails with an
        # unusual exception, make the parent aware when the interpreter can
        # still communicate. Native crashes (SIGSEGV etc.) cannot send this
        # message; the parent detects that the process died unexpectedly.
        try:
            send_conn.send(("fatal", 0, "", None, f"{type(exc).__name__}: {exc}"))
        except Exception:
            pass
    finally:
        send_conn.close()


def start_image_embedding_process(image_paths):
    """Create an isolated subprocess that embeds the whole batch in order."""
    context = mp.get_context("spawn")
    parent_conn, child_conn = context.Pipe(duplex=False)
    process = context.Process(
        target=run_image_embedding_process,
        args=(child_conn, [str(Path(path)) for path in image_paths]),
        name="dataset-studio-embeddings",
        daemon=True,
    )
    process.start()
    child_conn.close()
    return process, parent_conn
