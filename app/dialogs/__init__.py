"""Dialogs, one module per dialog. Import from here: ``from app.dialogs import CropDialog``."""

from .dataset_health import DatasetHealthDialog, DatasetHealthWorker
from .group_picker import GroupPickerDialog
from .similarity_search import SimilaritySearchDialog
from .pre_upload_check import PreUploadCheckDialog
from .duplicates import compute_dhash, DuplicatesDialog
from .merge_directories import MergeDirectoriesDialog
from .tag_stats import NumericTableItem, TagStatsPanel
from .ai_caption import AICaptionDialog, BatchAICaptionDialog
from .simple_dialogs import (
    BatchRenameDialog, CaptionStorageDialog, CSVDialog, FindReplaceDialog, ThemeDialog,
)
from .batch_progress import BatchProgressDialog
from .settings_dialog import SettingsDialog
from .scale_images import ScaleImagesDialog
from .crop_preview import CropPreviewWidget
from .crop_dialog import CropDialog
from .image_preview import ImagePreviewDialog
from .compare_images import AddImagesDialog, CompareDialog
from .undo_tree import UndoTreeDialog
from .animation_manager_dialog import AnimationManagerDialog
from .upscaler_model_dialog import UpscalerModelDialog
from .pending_captions_dialog import PendingCaptionsDialog
from .image_history_dialog import DatasetHistoryDialog, ImageHistoryDialog

__all__ = [
    "AnimationManagerDialog",
    "NumericTableItem",
    "PreUploadCheckDialog",
    "AICaptionDialog",
    "BatchAICaptionDialog",
    "BatchProgressDialog",
    "BatchRenameDialog",
    "CaptionStorageDialog",
    "compute_dhash",
    "AddImagesDialog",
    "CompareDialog",
    "CropDialog",
    "CropPreviewWidget",
    "CSVDialog",
    "DatasetHealthDialog",
    "DatasetHealthWorker",
    "DuplicatesDialog",
    "FindReplaceDialog",
    "GroupPickerDialog",
    "DatasetHistoryDialog",
    "ImageHistoryDialog",
    "ImagePreviewDialog",
    "MergeDirectoriesDialog",
    "PendingCaptionsDialog",
    "ScaleImagesDialog",
    "SimilaritySearchDialog",
    "TagStatsPanel",
    "SettingsDialog",
    "ThemeDialog",
    "UndoTreeDialog",
    "UpscalerModelDialog",
]
