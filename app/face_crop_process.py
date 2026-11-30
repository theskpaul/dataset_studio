from __future__ import annotations

import hashlib
import multiprocessing as mp
import os
import urllib.request
from pathlib import Path

MODEL_DIR_NAME = "face-detector"
PROTO_URL = "https://raw.githubusercontent.com/opencv/opencv/4.x/samples/dnn/face_detector/deploy.prototxt"
MODEL_URL = "https://github.com/opencv/opencv_3rdparty/raw/dnn_samples_face_detector_20170830/res10_300x300_ssd_iter_140000.caffemodel"
PROTO_NAME = "deploy.prototxt"
MODEL_NAME = "res10_300x300_ssd_iter_140000.caffemodel"
MODEL_SHA1 = "15aa726b4d46d9f023526d85537db81cbc8dd566"


def _download(url: str, destination: Path, report=None) -> None:
    """Download ``url`` to ``destination``. ``report(text, fraction)`` (optional) gets "Downloading face model 40% (...)"."""
    from .download_progress import format_progress
    destination.parent.mkdir(parents=True, exist_ok=True)
    temp = destination.with_name(f".{destination.name}.tmp")
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "DatasetStudio/2.7.5"})
        with urllib.request.urlopen(request, timeout=45) as response, temp.open("wb") as handle:
            total = int(response.headers.get("Content-Length") or 0)
            done = 0
            if report is not None:
                report(*format_progress("face detector", 0, total))
            while True:
                chunk = response.read(256 * 1024)
                if not chunk:
                    break
                handle.write(chunk)
                done += len(chunk)
                if report is not None:
                    report(*format_progress("face detector", done, total))
        if temp.stat().st_size < 1024:
            raise RuntimeError(f"Downloaded face-detector file is unexpectedly small: {destination.name}")
        if destination.name == MODEL_NAME:
            digest = hashlib.sha1(temp.read_bytes(), usedforsecurity=False).hexdigest()
            if digest != MODEL_SHA1:
                raise RuntimeError(
                    f"Downloaded face-detector model failed SHA-1 verification: {digest}"
                )
        os.replace(temp, destination)
    finally:
        temp.unlink(missing_ok=True)


def ensure_model(model_root: Path, report=None) -> tuple[Path, Path]:
    directory = Path(model_root) / MODEL_DIR_NAME
    proto = directory / PROTO_NAME
    model = directory / MODEL_NAME
    if not proto.is_file():
        _download(PROTO_URL, proto, report)
    if not model.is_file():
        _download(MODEL_URL, model, report)
    return proto, model


def detect_faces(paths: list[str], model_root: str, confidence: float, report=None) -> dict[str, list[tuple[int, int, int, int, float]]]:
    try:
        import cv2
    except ImportError as exc:
        raise RuntimeError("Face detection requires OpenCV. Install opencv-python-headless or use the Nix package.") from exc

    proto, model = ensure_model(Path(model_root), report)
    if report is not None:
        report("Loading the face detector…", -1.0)
    detector = cv2.dnn.readNetFromCaffe(str(proto), str(model))
    results: dict[str, list[tuple[int, int, int, int, float]]] = {}
    for raw_path in paths:
        path = str(raw_path)
        image = cv2.imread(path)
        if image is None:
            results[path] = []
            continue
        height, width = image.shape[:2]
        blob = cv2.dnn.blobFromImage(cv2.resize(image, (300, 300)), 1.0, (300, 300), (104.0, 177.0, 123.0), swapRB=False, crop=False)
        detector.setInput(blob)
        detections = detector.forward()
        found = []
        for i in range(detections.shape[2]):
            score = float(detections[0, 0, i, 2])
            if score < confidence:
                continue
            box = detections[0, 0, i, 3:7] * [width, height, width, height]
            x1, y1, x2, y2 = [int(round(v)) for v in box]
            x1 = max(0, min(width - 1, x1)); y1 = max(0, min(height - 1, y1))
            x2 = max(x1 + 1, min(width, x2)); y2 = max(y1 + 1, min(height, y2))
            found.append((x1, y1, x2 - x1, y2 - y1, score))
        found.sort(key=lambda item: item[2] * item[3], reverse=True)
        results[path] = found
    return results


def _worker(connection, paths: list[str], model_root: str, confidence: float) -> None:
    try:
        from .download_progress import throttled
        report = throttled(lambda text, fraction: connection.send(("status", (text, fraction))))
        connection.send(("result", detect_faces(paths, model_root, confidence, report)))
    except Exception as exc:
        connection.send(("error", f"Face detection failed: {exc}"))
    finally:
        connection.close()


def start_face_detection_process(paths: list[Path], model_root: Path, confidence: float):
    context = mp.get_context("spawn")
    parent, child = context.Pipe(duplex=False)
    process = context.Process(target=_worker, args=(child, [str(p) for p in paths], str(model_root), float(confidence)))
    process.start()
    child.close()
    return process, parent
