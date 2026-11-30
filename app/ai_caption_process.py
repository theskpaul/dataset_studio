"""Isolated AI caption subprocess.

Native ML runtimes used by caption generation (PyTorch/Transformers and
ONNX Runtime) are loaded only in this child process. A native crash therefore
cannot take down the Qt GUI process.
"""
from __future__ import annotations

import multiprocessing as mp
from pathlib import Path


def run_ai_caption_process(
    send_conn,
    image_path,
    model_name,
    mode,
    trigger,
    general_threshold,
    character_threshold,
):
    try:
        # Import the worker only inside the child. Calling the private inference
        # method avoids recursively starting another caption subprocess.
        from .download_progress import throttled
        from .workers import AIWorker

        # Downloading or loading a model takes a while: tell the app what is going on ("status", text, fraction).
        AIWorker.status_report = throttled(lambda text, fraction: send_conn.send(("status", text, fraction)))
        worker = AIWorker(
            str(image_path),
            str(model_name),
            str(mode),
            str(trigger),
            float(general_threshold),
            float(character_threshold),
        )
        if worker.model_name == "Florence-2":
            result = worker._generate_florence()
        else:
            result = worker._generate_wd14()
        if worker.trigger:
            result = f"{worker.trigger}, {result}" if result else worker.trigger
        send_conn.send(("result", result))
    except Exception as exc:
        try:
            send_conn.send(("error", f"{type(exc).__name__}: {exc}"))
        except Exception:
            pass
    finally:
        send_conn.close()


def start_ai_caption_process(
    image_path,
    model_name,
    mode,
    trigger,
    general_threshold,
    character_threshold,
):
    context = mp.get_context("spawn")
    parent_conn, child_conn = context.Pipe(duplex=False)
    process = context.Process(
        target=run_ai_caption_process,
        args=(
            child_conn,
            str(Path(image_path)),
            str(model_name),
            str(mode),
            str(trigger),
            float(general_threshold),
            float(character_threshold),
        ),
        name="dataset-studio-ai-caption",
        daemon=True,
    )
    process.start()
    child_conn.close()
    return process, parent_conn


def run_ai_caption_batch_process(
    send_conn,
    image_paths,
    model_name,
    mode,
    trigger,
    general_threshold,
    character_threshold,
):
    """Caption every path in *image_paths* from within this one subprocess.

    Unlike run_ai_caption_process (one-shot, used for a single user-triggered
    generation), this process stays alive for the whole batch. AIWorker's
    Florence-2/WD14 model caches are process-local class attributes, so
    loading the model once here and reusing it for every subsequent image
    avoids re-loading a multi-gigabyte model from disk once per image, which
    is what happens if a fresh subprocess is spawned per image instead.
    """
    try:
        from .download_progress import throttled
        from .workers import AIWorker

        # ("status", 0, text, "", fraction): the model is downloaded / loaded once, on the first image.
        send_status = throttled(lambda text, fraction: send_conn.send(("status", 0, text, "", fraction)))
        model_ready = [False]

        def report(text, fraction):
            if str(text).startswith("Generating"):          # said once the model is loaded
                model_ready[0] = True
            send_status(text, fraction)

        AIWorker.status_report = report
        total = len(image_paths)
        for index, image_path in enumerate(image_paths, 1):
            try:
                worker = AIWorker(
                    str(image_path),
                    str(model_name),
                    str(mode),
                    str(trigger),
                    float(general_threshold),
                    float(character_threshold),
                )
                if worker.model_name == "Florence-2":
                    result = worker._generate_florence()
                else:
                    result = worker._generate_wd14()
                if worker.trigger:
                    result = f"{worker.trigger}, {result}" if result else worker.trigger
                send_conn.send(("result", index, str(image_path), result, ""))
                model_ready[0] = True
            except Exception as exc:
                if not model_ready[0]:
                    # The model could not be downloaded or loaded (no network, no disk space ...). Every other image would
                    # fail the same way, each after its own wait, so stop the batch with that one reason.
                    raise
                send_conn.send(("error", index, str(image_path), "", str(exc)))
        send_conn.send(("finished", total, "", "", ""))
    except BaseException as exc:
        # BaseException is intentional here: if initialization fails with an
        # unusual exception, make the parent aware when the interpreter can
        # still communicate. Native crashes (SIGSEGV etc.) cannot send this
        # message; the parent detects that the process died unexpectedly.
        try:
            send_conn.send(("fatal", 0, "", "", f"{type(exc).__name__}: {exc}"))
        except Exception:
            pass
    finally:
        send_conn.close()


def start_ai_caption_batch_process(
    image_paths,
    model_name,
    mode,
    trigger,
    general_threshold,
    character_threshold,
):
    """Create an isolated subprocess that captions the whole batch in order."""
    context = mp.get_context("spawn")
    parent_conn, child_conn = context.Pipe(duplex=False)
    process = context.Process(
        target=run_ai_caption_batch_process,
        args=(
            child_conn,
            [str(Path(path)) for path in image_paths],
            str(model_name),
            str(mode),
            str(trigger),
            float(general_threshold),
            float(character_threshold),
        ),
        name="dataset-studio-ai-caption-batch",
        daemon=True,
    )
    process.start()
    child_conn.close()
    return process, parent_conn
