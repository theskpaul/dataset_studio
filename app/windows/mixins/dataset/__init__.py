"""Dataset selection, statistics, caption import/export and prompt metadata, composed from focused mixins."""

from __future__ import annotations

from .thumbnail_strip import ThumbnailStripMixin
from .stats import DatasetStatsMixin
from .selection import PairSelectionMixin
from .action_states import ActionStatesMixin
from .caption_io import CaptionIOMixin
from .prompt_metadata import PromptMetadataMixin


class DatasetMixin(ThumbnailStripMixin, DatasetStatsMixin, PairSelectionMixin, ActionStatesMixin, CaptionIOMixin, PromptMetadataMixin):
    """Composite of the focused mixins in this package."""

