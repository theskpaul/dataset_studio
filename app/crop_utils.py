from __future__ import annotations

from pathlib import Path


def _ratio_dimensions(width, height, ratio):
    """Return integer dimensions closest to ``width x height`` at ``ratio``."""
    ratio = float(ratio)
    if ratio <= 0:
        return max(1, int(round(width))), max(1, int(round(height)))
    width = max(1.0, float(width))
    height = max(1.0, float(height))
    if width / height >= ratio:
        height = width / ratio
    else:
        width = height * ratio
    return max(1, int(round(width))), max(1, int(round(height)))


def fit_crop_to_ratio(box, image_size, ratio, padding=0.15, min_width=1, min_height=1):
    """Fit a crop around ``box`` while preserving ratio/minimums and image bounds."""
    x, y, bw, bh = [float(v) for v in box]
    iw, ih = [max(1.0, float(v)) for v in image_size]
    pad = max(0.0, float(padding))
    min_width = max(1.0, float(min_width))
    min_height = max(1.0, float(min_height))
    cx, cy = x + bw / 2.0, y + bh / 2.0

    requested_w = max(1.0, bw * (1.0 + 2.0 * pad))
    requested_h = max(1.0, bh * (1.0 + 2.0 * pad))

    if ratio and ratio > 0:
        ratio = float(ratio)
        # A locked ratio makes the two minimums one compatible rectangle.
        min_w = max(min_width, min_height * ratio)
        min_h = min_w / ratio
        w = max(requested_w, min_w)
        h = max(requested_h, min_h)
        if w / h < ratio:
            w = h * ratio
        else:
            h = w / ratio

        # If the requested/minimum rectangle is too large for the image,
        # scale the whole ratio-preserving rectangle down once. This avoids
        # the old bug where independent clamping produced e.g. 560x390 for 1:1.
        scale = min(1.0, iw / w, ih / h)
        w *= scale
        h *= scale
        w, h = _ratio_dimensions(w, h, ratio)
        if w > iw or h > ih:
            scale = min(iw / w, ih / h)
            w, h = _ratio_dimensions(w * scale, h * scale, ratio)
    else:
        w = max(requested_w, min_width)
        h = max(requested_h, min_height)
        w = min(iw, w)
        h = min(ih, h)
        w = max(1.0, w)
        h = max(1.0, h)

    left = min(max(0.0, cx - w / 2.0), max(0.0, iw - w))
    top = min(max(0.0, cy - h / 2.0), max(0.0, ih - h))
    right = min(iw, left + w)
    bottom = min(ih, top + h)
    return (int(round(left)), int(round(top)), int(round(right)), int(round(bottom)))


def apply_size_constraint(rect, target_width, target_height, image_size, ratio=None, mode="minimum"):
    """Apply a minimum or fixed crop size around the crop's own center."""
    iw, ih = [max(1, int(v)) for v in image_size]
    left, top, width, height = [int(v) for v in rect]
    if mode not in ("minimum", "fixed"):
        return (left, top, width, height)
    target_w = min(max(2, int(target_width)), iw)
    target_h = min(max(2, int(target_height)), ih)
    if ratio and ratio > 0:
        ratio = float(ratio)
        target_w = min(iw, max(target_w, int(round(target_h * ratio))))
        target_h = min(ih, max(target_h, int(round(target_w / ratio))))
    if mode == "minimum" and width >= target_w and height >= target_h:
        return (left, top, width, height)
    cx, cy = left + width / 2.0, top + height / 2.0
    new_w = target_w if mode == "fixed" else max(width, target_w)
    new_h = target_h if mode == "fixed" else max(height, target_h)
    if ratio and ratio > 0:
        if new_w / new_h > ratio:
            new_h = max(1, round(new_w / ratio))
        else:
            new_w = max(1, round(new_h * ratio))
    new_w, new_h = min(iw, int(new_w)), min(ih, int(new_h))
    new_left = max(0.0, min(float(iw - new_w), cx - new_w / 2.0))
    new_top = max(0.0, min(float(ih - new_h), cy - new_h / 2.0))
    return (int(round(new_left)), int(round(new_top)), new_w, new_h)


def resize_crop_with_ratio(origin, current, mode, image_size, ratio, min_width=64, min_height=64, drag_start=None):
    """Resize an interactive crop rectangle while preserving ratio and image bounds.

    ``origin`` is the rectangle before the drag and ``current`` is the cursor in
    image coordinates. The handle opposite the dragged handle remains anchored.
    Once the cursor crosses that anchor, the crop stays at its minimum size rather
    than reversing direction and jumping to the opposite side.
    """
    iw, ih = [max(1, int(v)) for v in image_size]
    left0, top0, width0, height0 = [int(v) for v in origin]
    right0 = left0 + width0
    bottom0 = top0 + height0
    cx0 = left0 + width0 / 2.0
    cy0 = top0 + height0 / 2.0
    x, y = int(current[0]), int(current[1])

    if mode == 'move':
        if drag_start is None:
            dx, dy = x - int(round(cx0)), y - int(round(cy0))
        else:
            dx, dy = x - int(drag_start[0]), y - int(drag_start[1])
        return (max(0, min(iw - width0, left0 + dx)), max(0, min(ih - height0, top0 + dy)), width0, height0)

    if not ratio or ratio <= 0:
        anchors = {
            'tl': (right0, bottom0), 'tr': (left0, bottom0),
            'bl': (right0, top0), 'br': (left0, top0),
            't': (cx0, bottom0), 'b': (cx0, top0),
            'l': (right0, cy0), 'r': (left0, cy0),
        }
        ax, ay = anchors.get(mode, (left0, top0))
        left = min(ax, x); right = max(ax, x)
        top = min(ay, y); bottom = max(ay, y)
        left = max(0, min(iw - 1, int(round(left))))
        top = max(0, min(ih - 1, int(round(top))))
        right = max(left + 1, min(iw, int(round(right))))
        bottom = max(top + 1, min(ih, int(round(bottom))))
        width = right - left
        height = bottom - top
        min_w = min(max(2, int(min_width)), iw)
        min_h = min(max(2, int(min_height)), ih)
        if width < min_w:
            if mode == 'l':
                left = max(0, right - min_w)
            elif mode == 'r':
                right = min(iw, left + min_w)
            else:
                left = max(0, min(iw - min_w, int(round((left + right - min_w) / 2))))
                right = left + min_w
        if height < min_h:
            if mode == 't':
                top = max(0, bottom - min_h)
            elif mode == 'b':
                bottom = min(ih, top + min_h)
            else:
                top = max(0, min(ih - min_h, int(round((top + bottom - min_h) / 2))))
                bottom = top + min_h
        return (left, top, right - left, bottom - top)

    ratio = float(ratio)
    min_w = max(2, int(min_width))
    min_h = max(2, int(min_height))
    # A locked ratio makes width and height interdependent. Use the larger
    # compatible minimum so the crop can never violate either requested floor.
    min_w = max(min_w, int(round(min_h * ratio)))
    min_h = max(min_h, int(round(min_w / ratio)))
    min_w = min(min_w, iw)
    min_h = min(min_h, ih)

    corner_modes = {'tl', 'tr', 'bl', 'br'}
    if mode in corner_modes:
        anchors = {
            'tl': (right0, bottom0), 'tr': (left0, bottom0),
            'bl': (right0, top0), 'br': (left0, top0),
        }
        ax, ay = anchors[mode]
        sx = -1 if mode in {'tl', 'bl'} else 1
        sy = -1 if mode in {'tl', 'tr'} else 1
        dx = sx * (x - ax)
        dy = sy * (y - ay)
        # The cursor may cross the anchor during a fast drag. Clamp to the
        # minimum instead of using abs(), which would make the crop flip sides.
        requested_width = max(0.0, float(dx), float(dy) * ratio)
        max_w_x = float(ax) if sx < 0 else float(iw - ax)
        max_h_y = float(ay) if sy < 0 else float(ih - ay)
        max_width = min(max_w_x, max_h_y * ratio)
        if max_width <= 0:
            return (left0, top0, max(1, min(width0, iw)), max(1, min(height0, ih)))
        floor_width = min(float(min_w), max_width)
        width = min(max(requested_width, floor_width), max_width)
        height = width / ratio
        left = ax - width if sx < 0 else ax
        right = ax if sx < 0 else ax + width
        top = ay - height if sy < 0 else ay
        bottom = ay if sy < 0 else ay + height

    elif mode in {'l', 'r'}:
        sx = -1 if mode == 'l' else 1
        ax = float(right0 if mode == 'l' else left0)
        dx = sx * (x - ax)
        max_width = ax if sx < 0 else float(iw - ax)
        max_width = min(max_width, float(ih) * ratio)
        width = min(max(float(dx), float(min_w)), max_width)
        width = max(1.0, width)
        height = width / ratio
        cy = cy0
        if cy - height / 2 < 0:
            cy = height / 2
        elif cy + height / 2 > ih:
            cy = ih - height / 2
        left, right = (ax - width, ax) if sx < 0 else (ax, ax + width)
        top, bottom = cy - height / 2, cy + height / 2

    elif mode in {'t', 'b'}:
        sy = -1 if mode == 't' else 1
        ay = float(bottom0 if mode == 't' else top0)
        dy = sy * (y - ay)
        max_height = ay if sy < 0 else float(ih - ay)
        max_height = min(max_height, float(iw) / ratio)
        height = min(max(float(dy), float(min_h)), max_height)
        height = max(1.0, height)
        width = height * ratio
        cx = cx0
        if cx - width / 2 < 0:
            cx = width / 2
        elif cx + width / 2 > iw:
            cx = iw - width / 2
        left, right = cx - width / 2, cx + width / 2
        top, bottom = (ay - height, ay) if sy < 0 else (ay, ay + height)
    else:
        return (left0, top0, width0, height0)

    # Convert to integer pixels and perform a final ratio-safe fit. This is
    # deliberately one-directional: never infer a new drag direction from the
    # rounded/clamped cursor position.
    left = int(round(left)); top = int(round(top))
    right = int(round(right)); bottom = int(round(bottom))
    left = max(0, min(iw - 1, left))
    top = max(0, min(ih - 1, top))
    right = max(left + 1, min(iw, right))
    bottom = max(top + 1, min(ih, bottom))

    width = right - left
    height = bottom - top
    if width / height > ratio:
        width = min(width, max(1, int(round(height * ratio))))
        if mode in {'tl', 'bl', 'l'}:
            left = right - width
        else:
            right = left + width
    else:
        height = min(height, max(1, int(round(width / ratio))))
        if mode in {'tl', 'tr', 't'}:
            top = bottom - height
        else:
            bottom = top + height

    left = max(0, min(iw - 1, left))
    top = max(0, min(ih - 1, top))
    right = max(left + 1, min(iw, right))
    bottom = max(top + 1, min(ih, bottom))
    return (left, top, right - left, bottom - top)


def unique_output_path(destination: Path, source: Path, suffix: str) -> Path:
    candidate = destination / f"{source.stem}{suffix}{source.suffix}"
    counter = 2
    while candidate.exists():
        candidate = destination / f"{source.stem}{suffix}_{counter}{source.suffix}"
        counter += 1
    return candidate
