"""AI image upscaling with an ONNX model (e.g. Real-ESRGAN exports).

Pure numpy/Pillow plus a lazily imported ``onnxruntime`` (already a dependency for WD14).
Memory is bounded by tiling: only one ``tile`` x ``tile`` patch (plus its overlap margin)
goes through the network at a time, whatever the image size.

Aspect ratio: a model scales both axes by the same integer factor, so the output has exactly
the source's ratio. The result is then resampled to the requested target, which the caller
computes with ``scale_utils.target_size`` - so a square stays square and a rectangle stays a
rectangle, same as the filter path.
"""
from __future__ import annotations

import math
from typing import Callable

import numpy as np
from PIL import Image

MAX_PASSES = 3
DEFAULT_TILE = 256
DEFAULT_OVERLAP = 16

RunFn = Callable[[np.ndarray], np.ndarray]   # float32 NCHW 0..1 -> float32 NCHW 0..1


def passes_needed(source_w, source_h, target_w, target_h, native_scale, max_passes=MAX_PASSES):
    """How many model passes reach the target; 0 when the target is not larger (use a filter)."""
    if target_w <= source_w and target_h <= source_h:
        return 0
    if native_scale < 2:
        return 0
    need = max(target_w / source_w, target_h / source_h)
    return min(max_passes, max(1, math.ceil(math.log(need, native_scale) - 1e-9)))


def upscale_tiled(run: RunFn, rgb: np.ndarray, scale: int, tile: int = DEFAULT_TILE,
                  overlap: int = DEFAULT_OVERLAP, progress: Callable[[float], None] | None = None) -> np.ndarray:
    """Upscale an HxWx3 uint8 array by ``scale`` using overlapping tiles.

    Each tile is cut with ``overlap`` pixels of context on every side (edge-reflected at the
    image border); only the interior is kept, so tile seams do not show.
    """
    height, width = rgb.shape[:2]
    out = np.empty((height * scale, width * scale, 3), dtype=np.uint8)
    pad = np.pad(rgb, ((overlap, overlap), (overlap, overlap), (0, 0)), mode="reflect") if min(height, width) > overlap \
        else np.pad(rgb, ((overlap, overlap), (overlap, overlap), (0, 0)), mode="edge")
    rows = list(range(0, height, tile))
    cols = list(range(0, width, tile))
    total = len(rows) * len(cols)
    done = 0
    for y in rows:
        for x in cols:
            h = min(tile, height - y)
            w = min(tile, width - x)
            patch = pad[y:y + h + 2 * overlap, x:x + w + 2 * overlap]
            tensor = np.ascontiguousarray(patch.transpose(2, 0, 1)[None].astype(np.float32) / 255.0)
            result = run(tensor)[0]
            result = np.clip(result * 255.0 + 0.5, 0, 255).astype(np.uint8).transpose(1, 2, 0)
            if result.shape[0] != (h + 2 * overlap) * scale or result.shape[1] != (w + 2 * overlap) * scale:
                raise RuntimeError("The upscaler model returned an unexpected output size.")
            o = overlap * scale
            out[y * scale:(y + h) * scale, x * scale:(x + w) * scale] = result[o:o + h * scale, o:o + w * scale]
            done += 1
            if progress:
                progress(done / total)
    return out


class OnnxUpscaler:
    """One loaded ONNX super-resolution model (NCHW float32, 0..1 RGB)."""

    def __init__(self, path: str, threads: int | None = None):
        import onnxruntime as ort
        options = ort.SessionOptions()
        options.enable_cpu_mem_arena = False      # return tile buffers to the OS instead of pooling them
        options.enable_mem_pattern = False
        options.intra_op_num_threads = int(threads or min(4, max(1, (__import__("os").cpu_count() or 2) - 1)))
        self.session = ort.InferenceSession(str(path), sess_options=options, providers=["CPUExecutionProvider"])
        spec = self.session.get_inputs()[0]
        self.input_name = spec.name
        shape = list(spec.shape)
        if len(shape) != 4:
            raise RuntimeError("Unsupported model: expected a 4-D image input (NCHW).")
        self._fixed_h = shape[2] if isinstance(shape[2], int) else None
        self._fixed_w = shape[3] if isinstance(shape[3], int) else None
        self.scale = self._detect_scale()

    def _run_raw(self, tensor: np.ndarray) -> np.ndarray:
        return self.session.run(None, {self.input_name: tensor})[0]

    def _detect_scale(self) -> int:
        h = self._fixed_h or 16
        w = self._fixed_w or 16
        out = self._run_raw(np.zeros((1, 3, h, w), dtype=np.float32))
        scale = out.shape[2] // h
        if scale < 1 or out.shape[2] != h * scale or out.shape[3] != w * scale or out.shape[1] != 3:
            raise RuntimeError("Unsupported model: output is not a whole-number RGB upscale of the input.")
        return int(scale)

    def run(self, tensor: np.ndarray) -> np.ndarray:
        if self._fixed_h and self._fixed_w and tensor.shape[2:] != (self._fixed_h, self._fixed_w):
            # Fixed-size model: pad the patch up to the size it needs and crop the result.
            _, _, h, w = tensor.shape
            padded = np.zeros((1, 3, self._fixed_h, self._fixed_w), dtype=np.float32)
            padded[:, :, :h, :w] = tensor
            return self._run_raw(padded)[:, :, :h * self.scale, :w * self.scale]
        return self._run_raw(tensor)

    def tile_size(self, requested: int) -> int:
        if self._fixed_h and self._fixed_w:
            return max(1, min(self._fixed_h, self._fixed_w) - 2 * DEFAULT_OVERLAP)
        return requested


def upscale_image(image: Image.Image, target: tuple[int, int], upscaler, tile: int = DEFAULT_TILE,
                  progress: Callable[[float], None] | None = None) -> Image.Image:
    """Upscale ``image`` with the model, landing on exactly ``target`` (width, height).

    Alpha is resized with Lanczos (models are RGB-only); palette/greyscale modes are
    converted to RGB and back where that is lossless enough (``L`` returns ``L``).
    """
    tw, th = target
    original_mode = image.mode
    alpha = None
    if original_mode in ("RGBA", "LA") or (original_mode == "P" and "transparency" in image.info):
        rgba = image.convert("RGBA")
        alpha = rgba.getchannel("A")
        rgb_image = rgba.convert("RGB")
    else:
        rgb_image = image.convert("RGB")
    sw, sh = rgb_image.size
    count = passes_needed(sw, sh, tw, th, upscaler.scale)
    array = np.asarray(rgb_image)
    for number in range(count):
        part = (lambda f, n=number: progress((n + f) / count)) if progress else None
        array = upscale_tiled(upscaler.run, array, upscaler.scale, upscaler.tile_size(tile), DEFAULT_OVERLAP, part)
    result = Image.fromarray(array)
    if result.size != (tw, th):
        result = result.resize((tw, th), Image.Resampling.LANCZOS)
    if alpha is not None:
        result.putalpha(alpha.resize((tw, th), Image.Resampling.LANCZOS))
        return result
    if original_mode == "L":
        return result.convert("L")
    return result
