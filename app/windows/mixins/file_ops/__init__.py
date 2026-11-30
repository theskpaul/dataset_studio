"""File and directory operations, composed from focused mixins."""

from __future__ import annotations

from .deletion import DeletionMixin
from .caption_tokens import CaptionTokensMixin
from .image_ops import ImageOpsMixin
from .renaming import RenamingMixin
from .import_export import ImportExportMixin
from .directory_navigation import DirectoryNavigationMixin
from .directory_cards import DirectoryCardsMixin
from .directory_loading import DirectoryLoadingMixin
from .groups import GroupsMixin
from .disk_sync import DiskSyncMixin
from .drop_import import DropImportMixin


class FileOperationsMixin(DropImportMixin, DiskSyncMixin, DeletionMixin, CaptionTokensMixin, ImageOpsMixin, RenamingMixin, ImportExportMixin, DirectoryNavigationMixin, DirectoryCardsMixin, DirectoryLoadingMixin, GroupsMixin):
    """Composite of the focused mixins in this package."""

