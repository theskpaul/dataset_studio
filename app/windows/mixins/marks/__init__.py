"""Content-rating checks and fix/task marks, composed from focused mixins."""

from __future__ import annotations

from .content_rating import ContentRatingMixin
from .fix_marks import FixMarksMixin


class MarksMixin(ContentRatingMixin, FixMarksMixin):
    """Composite of the focused mixins in this package."""

