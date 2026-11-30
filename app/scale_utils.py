"""Pure image-scaling geometry helpers shared by UI and tests."""


def _half_up(value):
    return int(value + 0.5)


def linked_dimension(source_width, source_height, changed, value):
    """Return the other side of an aspect-locked size.

    ``changed`` is ``"width"`` or ``"height"``: the side the user just edited, set to
    ``value``. The result is the matching height / width for that source image's ratio,
    rounded half-up (so 256.5 -> 257, not banker's 256) and never below 1.
    """
    sw, sh = max(1, int(source_width)), max(1, int(source_height))
    value = max(1, int(value))
    if changed == "width":
        return max(1, _half_up(value * sh / sw))
    return max(1, _half_up(value * sw / sh))


def matches_source_ratio(source_width, source_height, target_width, target_height):
    """True when the target box is this source's ratio to within one pixel of rounding.

    Such a box is exactly what ``linked_dimension`` produces, so it must be used as-is.
    Fitting it again would shave a pixel off (e.g. 513x257 for a 2:1 image became 512x256).
    """
    sw, sh = max(1, int(source_width)), max(1, int(source_height))
    tw, th = max(1, int(target_width)), max(1, int(target_height))
    return (
        abs(th - tw * sh / sw) <= 0.5 + 1e-9
        or abs(tw - th * sw / sh) <= 0.5 + 1e-9
    )


def target_size(source_width, source_height, target_width, target_height, preserve_aspect=False):
    """Return the requested output size for one source image.

    With ``preserve_aspect`` enabled the result always has the source's own ratio, so a
    square stays square and a rectangle stays a rectangle: a box that already matches the
    source ratio is used as typed, any other box is fitted inside without stretching.
    Otherwise the exact target dimensions are returned, which is useful for datasets that
    intentionally require a fixed matrix such as 768x768.
    """
    sw, sh = max(1, int(source_width)), max(1, int(source_height))
    tw, th = max(1, int(target_width)), max(1, int(target_height))
    if not preserve_aspect:
        return tw, th
    if matches_source_ratio(sw, sh, tw, th):
        return tw, th
    scale = min(tw / sw, th / sh)
    return max(1, round(sw * scale)), max(1, round(sh * scale))
