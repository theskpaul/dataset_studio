from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from ..core import CLIP_MODEL_ID, MODEL_ROOT
from ..download_progress import DownloadProgress, progress_bar_class
from .stoppable import terminate
from .wd14 import _safe_wd14_model_name, _wd14_marker_valid, _write_wd14_marker



def _guarded_download(model_dir, download, *args, **kwargs):
    """Run a model download. The folder is created before the download starts; if the download fails
    before anything arrived (no network, wrong name) the empty folder is removed again, so it is not
    listed as an installed model (Delete Model) or mistaken for one. A partly filled folder is kept: the
    next try resumes it."""
    try:
        return download(*args, **kwargs)
    except BaseException:
        try:
            model_dir.rmdir()          # only succeeds when the folder is empty
        except OSError:
            pass
        raise


def _say(text, fraction=-1.0):
    """Tell the process that started this worker what is happening (downloading, loading a model). The subprocess entry
    points set ``AIWorker.status_report``; in the GUI process it stays ``None`` and nothing happens. ``fraction`` < 0 = unknown."""
    report = AIWorker.status_report
    if report is not None:
        try:
            report(str(text), float(fraction))
        except Exception:                # a status line must never stop the real work
            pass


def _download_snapshot(model_dir, model_id, label, **kwargs):
    """``snapshot_download`` into ``model_dir`` that reports ``Downloading <label> 25% (...)`` through ``_say``."""
    from huggingface_hub import snapshot_download

    if AIWorker.status_report is not None:
        _say(f"Downloading {label}…", -1.0)
        kwargs["tqdm_class"] = progress_bar_class(DownloadProgress(_say, label))
    return _guarded_download(model_dir, snapshot_download, model_id, local_dir=str(model_dir), **kwargs)


class AIWorker(QObject):
    finished = Signal(str)
    failed = Signal(str)
    phase = Signal(str, float)           # (text, fraction) while a model is downloaded or loaded; fraction < 0 = unknown
    cancelled = Signal()                 # the user stopped it (2.15.0): not an error, no message box

    # Set by the subprocess entry points (ai_caption_process.py, image_embedding_process.py, content_rating_process.py): called as
    # ``status_report(text, fraction)``. Always read through the class (``AIWorker.status_report``), never an instance.
    status_report = None

    _florence_model = None
    _florence_processor = None
    _florence_device = None
    _wd14_cache = {}
    _clip_model = None
    _clip_processor = None
    _clip_device = None

    def __init__(self, image_path, model_name, mode, trigger, general_threshold, character_threshold):
        super().__init__()
        self.image_path = image_path
        self.model_name = model_name
        self.mode = mode
        self.trigger = trigger.strip()
        self.general_threshold = general_threshold
        self.character_threshold = character_threshold
        self.cancel_requested = False
        self._process = None

    def request_cancel(self):
        """Stop the caption job now (Stop button, closing the window). Safe from any thread, safe to call twice.

        Native inference cannot be interrupted from Python, so the isolated subprocess is terminated; ``run`` sees the flag
        within 0.2 s, cleans up and emits ``cancelled``. A model download in that process stops with it (the next try resumes).
        """
        self.cancel_requested = True
        terminate(self._process)

    def run(self):
        process = None
        connection = None
        try:
            from ..ai_caption_process import start_ai_caption_process

            process, connection = start_ai_caption_process(
                self.image_path,
                self.model_name,
                self.mode,
                self.trigger,
                self.general_threshold,
                self.character_threshold,
            )
            self._process = process
            if self.cancel_requested:                  # Stop was pressed while the process was starting
                terminate(process)
            while True:
                if self.cancel_requested:
                    self.cancelled.emit()
                    return
                # poll() instead of a blocking recv(): a Stop must be noticed even while the process is silent
                # (a long model download, a slow first inference).
                if not connection.poll(0.2):
                    if not process.is_alive():
                        if self.cancel_requested:
                            self.cancelled.emit()
                        else:
                            exit_code = process.exitcode
                            self.failed.emit("AI caption worker stopped unexpectedly"
                                             + (f" (exit code {exit_code})." if exit_code is not None else "."))
                        return
                    continue
                message = connection.recv()
                if not isinstance(message, tuple) or not message:
                    raise RuntimeError("AI caption worker returned an invalid result.")
                kind = message[0]
                if kind == "status":                       # ("status", text, fraction): downloading / loading a model
                    self.phase.emit(str(message[1]), float(message[2]))
                    continue
                if kind == "result":
                    self.finished.emit(str(message[1]))
                elif kind == "error":
                    self.failed.emit(str(message[1]))
                else:
                    self.failed.emit("AI caption worker terminated without a valid result.")
                break
            process.join(timeout=2)
            if process.is_alive():
                process.terminate()
                process.join(timeout=1)
        except (EOFError, OSError) as exc:
            if self.cancel_requested:
                self.cancelled.emit()
            else:
                self.failed.emit(f"AI caption worker stopped unexpectedly: {exc}")
        except Exception as exc:
            if self.cancel_requested:
                self.cancelled.emit()
            else:
                self.failed.emit(str(exc))
        finally:
            self._process = None
            if connection is not None:
                try:
                    connection.close()
                except OSError:
                    pass
            if process is not None:
                try:
                    if process.is_alive():
                        process.terminate()
                    process.join(timeout=2)
                    if process.is_alive():
                        process.kill()
                        process.join(timeout=1)
                except (AttributeError, ValueError, OSError):
                    pass

    def _generate_florence(self):
        try:
            import torch
            from PIL import Image
            from transformers import AutoProcessor, Florence2ForConditionalGeneration
        except ImportError as exc:
            raise RuntimeError(
                "Florence-2 requires torch, transformers, and Pillow. "
                f"Missing dependency: {exc.name}"
            ) from exc

        if AIWorker._florence_model is None:
            model_id = "florence-community/Florence-2-base"
            model_dir = MODEL_ROOT / "florence-community--Florence-2-base"
            model_dir.mkdir(parents=True, exist_ok=True)
            marker = model_dir / ".complete"
            if not marker.is_file():
                _download_snapshot(model_dir, model_id, "Florence-2 model")
                marker.touch()
            _say("Loading the Florence-2 model…")
            AIWorker._florence_processor = AutoProcessor.from_pretrained(str(model_dir), local_files_only=True)
            AIWorker._florence_model = Florence2ForConditionalGeneration.from_pretrained(
                str(model_dir), local_files_only=True
            )
            AIWorker._florence_device = "cuda" if torch.cuda.is_available() else "cpu"
            AIWorker._florence_model.to(AIWorker._florence_device)
            AIWorker._florence_model.eval()
            _say("Generating the caption…")

        image = Image.open(self.image_path).convert("RGB")

        task_prompt = "<CAPTION>"
        if self.mode == "Detailed Caption":
            task_prompt = "<DETAILED_CAPTION>"
        elif self.mode == "More Detailed Caption":
            task_prompt = "<MORE_DETAILED_CAPTION>"

        processor = AIWorker._florence_processor
        model = AIWorker._florence_model
        device = AIWorker._florence_device

        inputs = processor(
            text=task_prompt,
            images=image,
            return_tensors="pt",
        )
        inputs = {
            key: value.to(device) if hasattr(value, "to") else value
            for key, value in inputs.items()
        }

        with torch.inference_mode():
            generated_ids = model.generate(
                **inputs,
                max_new_tokens=256,
                num_beams=3,
                do_sample=False,
            )

        generated_text = processor.batch_decode(
            generated_ids,
            skip_special_tokens=True,
            clean_up_tokenization_spaces=False,
        )[0].strip()

        return generated_text

    def generate_content_rating(self):
        """Run the already configured WD14 model and return (rating, confidence).

        WD14 stores the four image-rating outputs in category 9. We deliberately
        read those outputs directly rather than trying to infer a rating from
        ordinary general tags.
        """
        try:
            import csv
            import numpy as np
            import onnxruntime as ort
            import huggingface_hub    # only checked here, so the message below names it if it is missing
            del huggingface_hub
            from PIL import Image
        except ImportError as exc:
            raise RuntimeError(
                "WD14 content rating requires numpy, onnxruntime, huggingface_hub, and Pillow. "
                f"Missing dependency: {exc.name}"
            ) from exc

        model_id = self.model_name
        safe_name = _safe_wd14_model_name(model_id)
        model_dir = MODEL_ROOT / safe_name
        model_dir.mkdir(parents=True, exist_ok=True)
        onnx_path = model_dir / "model.onnx"
        csv_path = model_dir / "selected_tags.csv"
        marker = model_dir / ".complete"
        if not _wd14_marker_valid(marker, model_id, onnx_path, csv_path):
            _download_snapshot(model_dir, model_id, "WD14 model")
            if not onnx_path.is_file() or not csv_path.is_file():
                raise RuntimeError(
                    f"The WD14 model '{model_id}' does not contain model.onnx and selected_tags.csv."
                )
            _write_wd14_marker(marker, model_id, onnx_path, csv_path)

        if model_id not in AIWorker._wd14_cache:
            providers = [p for p in ("CUDAExecutionProvider", "CPUExecutionProvider") if p in ort.get_available_providers()]
            if not providers:
                providers = ["CPUExecutionProvider"]
            session = ort.InferenceSession(str(onnx_path), providers=providers)
            input_meta = session.get_inputs()[0]
            shape = input_meta.shape
            size = 448
            if len(shape) >= 4:
                for dim in shape[1:3]:
                    if isinstance(dim, int) and dim > 0:
                        size = int(dim)
                        break
            tags = []
            with csv_path.open("r", encoding="utf-8", newline="") as handle:
                for row in csv.DictReader(handle):
                    tags.append((row["name"], int(row["category"])))
            AIWorker._wd14_cache[model_id] = (session, input_meta.name, tags, size)

        session, input_name, tags, size = AIWorker._wd14_cache[model_id]
        image = Image.open(self.image_path).convert("RGB")
        ratio = float(size) / max(image.size)
        new_size = (max(1, int(image.width * ratio)), max(1, int(image.height * ratio)))
        image = image.resize(new_size, Image.Resampling.LANCZOS)
        square = Image.new("RGB", (size, size), (255, 255, 255))
        square.paste(image, ((size - new_size[0]) // 2, (size - new_size[1]) // 2))
        array = np.asarray(square, dtype=np.float32)[:, :, ::-1]
        array = np.expand_dims(array, axis=0)
        prediction = session.run(None, {input_name: array})[0][0]

        ratings = [(name.strip().lower(), float(prob)) for (name, category), prob in zip(tags, prediction) if category == 9]
        if not ratings:
            raise RuntimeError("The selected WD14 model has no category-9 rating outputs.")
        scores = {name: score for name, score in ratings}
        aliases = {
            "general": "safe", "safe": "safe", "sensitive": "suggestive",
            "questionable": "suggestive", "explicit": "explicit",
        }
        mapped = [(aliases[name], score) for name, score in scores.items() if name in aliases]
        if not mapped:
            raise RuntimeError("WD14 returned no recognized rating labels.")
        rating, confidence = max(mapped, key=lambda item: item[1])
        if not np.isfinite(confidence) or not 0.0 <= confidence <= 1.0:
            raise RuntimeError("WD14 returned an invalid confidence score.")
        return rating, float(confidence)

    def generate_embedding(self):
        """Compute a unit-normalized CLIP image embedding for similarity search.

        Normalized so callers can compare vectors with a plain dot product
        instead of a full cosine-similarity computation.
        """
        try:
            import torch
            from PIL import Image
            from transformers import CLIPModel, CLIPProcessor
        except ImportError as exc:
            raise RuntimeError(
                "Visual similarity search requires torch, transformers, and Pillow. "
                f"Missing dependency: {exc.name}"
            ) from exc

        if AIWorker._clip_model is None:
            model_id = CLIP_MODEL_ID
            model_dir = MODEL_ROOT / _safe_wd14_model_name(model_id)
            model_dir.mkdir(parents=True, exist_ok=True)
            marker = model_dir / ".complete"
            if not marker.is_file():
                # The official CLIP repo bundles duplicate weights in several
                # formats (PyTorch .bin, TensorFlow .h5, Flax .msgpack, and
                # safetensors) - only safetensors plus the small config/
                # tokenizer files are needed here, so restricting patterns
                # avoids downloading roughly 3x more than necessary.
                _download_snapshot(model_dir, model_id, "similarity model (CLIP)",
                                   allow_patterns=["*.json", "*.txt", "model.safetensors"])
                marker.touch()
            _say("Loading the similarity model…")
            AIWorker._clip_processor = CLIPProcessor.from_pretrained(str(model_dir), local_files_only=True)
            AIWorker._clip_model = CLIPModel.from_pretrained(str(model_dir), local_files_only=True)
            AIWorker._clip_device = "cuda" if torch.cuda.is_available() else "cpu"
            AIWorker._clip_model.to(AIWorker._clip_device)
            AIWorker._clip_model.eval()
            _say("Computing embeddings…")

        image = Image.open(self.image_path).convert("RGB")
        processor = AIWorker._clip_processor
        model = AIWorker._clip_model
        device = AIWorker._clip_device

        inputs = processor(images=image, return_tensors="pt").to(device)
        with torch.no_grad():
            # CLIPModel.get_image_features() is documented to return a plain
            # tensor, but its exact return wrapping has been observed to
            # vary across transformers versions (some return the raw vision
            # sub-model output object instead). Calling the underlying,
            # long-stable vision_model + visual_projection sub-modules
            # directly sidesteps that ambiguity - this is exactly what
            # get_image_features() does internally, just without depending
            # on its wrapper's return type.
            vision_outputs = model.vision_model(pixel_values=inputs["pixel_values"])
            features = model.visual_projection(vision_outputs.pooler_output)
        norm = features.norm(p=2, dim=-1, keepdim=True)
        if float(norm) == 0.0:
            raise RuntimeError("CLIP returned a zero-norm embedding.")
        features = features / norm
        return features.squeeze(0).cpu().tolist()

    def _generate_wd14(self):
        try:
            import csv
            import numpy as np
            import onnxruntime as ort
            import huggingface_hub    # only checked here, so the message below names it if it is missing
            del huggingface_hub
            from PIL import Image
        except ImportError as exc:
            raise RuntimeError(
                "WD14 requires numpy, onnxruntime, huggingface_hub, and Pillow. "
                f"Missing dependency: {exc.name}"
            ) from exc

        model_id = self.model_name
        safe_name = _safe_wd14_model_name(model_id)
        model_dir = MODEL_ROOT / safe_name
        model_dir.mkdir(parents=True, exist_ok=True)

        # Keep a complete copy beside the application. Hugging Face is only
        # contacted when files are missing or the local model is incomplete.
        onnx_path = model_dir / "model.onnx"
        csv_path = model_dir / "selected_tags.csv"
        marker = model_dir / ".complete"
        if not _wd14_marker_valid(marker, model_id, onnx_path, csv_path):
            _download_snapshot(model_dir, model_id, "WD14 model")
            if not onnx_path.is_file() or not csv_path.is_file():
                raise RuntimeError(
                    f"The WD14 model '{model_id}' does not contain model.onnx and selected_tags.csv."
                )
            _write_wd14_marker(marker, model_id, onnx_path, csv_path)

        if model_id not in AIWorker._wd14_cache:
            _say("Loading the WD14 model…")
            if not onnx_path.is_file() or not csv_path.is_file():
                raise RuntimeError(
                    f"The WD14 model '{model_id}' does not contain "
                    "model.onnx and selected_tags.csv."
                )

            providers = ["CUDAExecutionProvider", "CPUExecutionProvider"]
            available = ort.get_available_providers()
            providers = [p for p in providers if p in available]
            if not providers:
                providers = ["CPUExecutionProvider"]

            session = ort.InferenceSession(str(onnx_path), providers=providers)
            input_meta = session.get_inputs()[0]
            input_name = input_meta.name
            shape = input_meta.shape

            # Current WD14 ONNX models use [batch, height, width, 3].
            # Read the actual model shape instead of assuming a fixed size.
            size = 448
            if len(shape) >= 4:
                for dim in shape[1:3]:
                    if isinstance(dim, int) and dim > 0:
                        size = int(dim)
                        break

            tags = []
            with csv_path.open("r", encoding="utf-8", newline="") as handle:
                for row in csv.DictReader(handle):
                    tags.append((
                        int(row["tag_id"]),
                        row["name"],
                        int(row["category"]),
                    ))

            AIWorker._wd14_cache[model_id] = (session, input_name, tags, size)
            _say("Generating the caption…")

        session, input_name, tags, size = AIWorker._wd14_cache[model_id]

        image = Image.open(self.image_path).convert("RGB")
        ratio = float(size) / max(image.size)
        new_size = (
            max(1, int(image.width * ratio)),
            max(1, int(image.height * ratio)),
        )
        image = image.resize(new_size, Image.Resampling.LANCZOS)

        square = Image.new("RGB", (size, size), (255, 255, 255))
        square.paste(
            image,
            ((size - new_size[0]) // 2, (size - new_size[1]) // 2),
        )

        # WD14 expects float32 BGR pixels in the 0..255 range. Do NOT divide
        # by 255 here; doing so badly corrupts inference probabilities.
        array = np.asarray(square, dtype=np.float32)
        array = array[:, :, ::-1]
        array = np.expand_dims(array, axis=0)

        prediction = session.run(None, {input_name: array})[0][0]
        result = list(zip(tags, prediction))

        # Category 0 = general, category 4 = character. Ratings and other
        # metadata categories are intentionally excluded from captions.
        general = [
            (tag_name.replace("_", " "), float(probability))
            for (_, tag_name, category), probability in result
            if category == 0 and float(probability) >= self.general_threshold
        ]
        character = [
            (tag_name.replace("_", " "), float(probability))
            for (_, tag_name, category), probability in result
            if category == 4 and float(probability) >= self.character_threshold
        ]

        # Highest-confidence tags first, matching common WD14 tooling.
        general.sort(key=lambda item: item[1], reverse=True)
        character.sort(key=lambda item: item[1], reverse=True)

        selected = [tag for tag, _ in character + general]
        return ", ".join(selected)
