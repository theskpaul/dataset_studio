"""Run the AI upscaler in a separate process so the model's memory never lives in the GUI.

Jobs are ``(source_path, temp_output_path, target_w, target_h)``; the child writes each
result to ``temp_output_path`` (same format as the source) and reports progress over a Pipe.
The parent then moves the temp file over the original, exactly as the filter path does.
"""
from __future__ import annotations

import multiprocessing as mp
import traceback


def run_jobs(model_path, jobs, send, tile=256):
    from PIL import Image
    from .upscale import OnnxUpscaler, upscale_image
    upscaler = OnnxUpscaler(model_path)
    send(("ready", upscaler.scale, None))
    for number, (source, output, tw, th) in enumerate(jobs):
        try:
            with Image.open(source) as image:
                fmt = image.format or "PNG"
                mode = image.mode
                if fmt == "JPEG" and mode not in ("RGB", "L"):
                    image = image.convert("RGB")
                result = upscale_image(image, (tw, th), upscaler, tile)
                result.save(output, format=fmt)
            send(("done", number, None))
        except Exception as exc:      # one bad image must not stop the batch
            send(("done", number, f"{type(exc).__name__}: {exc}"))
    send(("finished", len(jobs), None))


def _worker(connection, model_path, jobs, tile):
    try:
        run_jobs(model_path, jobs, connection.send, tile)
    except Exception as exc:
        connection.send(("error", 0, f"{exc}\n{traceback.format_exc(limit=2)}"))
    finally:
        connection.close()


def start_upscale_process(model_path, jobs, tile=256):
    context = mp.get_context("spawn")
    parent, child = context.Pipe(duplex=False)
    process = context.Process(target=_worker, args=(child, str(model_path), list(jobs), int(tile)), daemon=True)
    process.start()
    child.close()
    return process, parent
