from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QMainWindow

from .. import startup_progress
from .color_settings import ColorSettingsBuilderMixin
from .editor_tabs import EditorTabsBuilderMixin
from .header_viewer import HeaderViewerBuilderMixin
from .settings_page import SettingsPageBuilderMixin
from .startup import StartupMixin
from .thumbnail_browser import ThumbnailBrowserBuilderMixin
from ..windows.mixins.ai import AIMixin
from ..windows.mixins.appearance import AppearanceMixin
from ..windows.mixins.dataset import DatasetMixin
from ..windows.mixins.embeddings import EmbeddingsMixin
from ..windows.mixins.file_ops import FileOperationsMixin
from ..windows.mixins.marks import MarksMixin
from ..windows.mixins.navigation import NavigationMixin
from ..windows.mixins.settings import SettingsMixin
from ..windows.mixins.workspace import WorkspaceMixin


class ImageTextEditor(StartupMixin, HeaderViewerBuilderMixin, EditorTabsBuilderMixin, SettingsPageBuilderMixin, ColorSettingsBuilderMixin, ThumbnailBrowserBuilderMixin, NavigationMixin, WorkspaceMixin, AppearanceMixin, MarksMixin, SettingsMixin, FileOperationsMixin, DatasetMixin, AIMixin, EmbeddingsMixin, QMainWindow):
    datasetChanged = Signal(object)
    undoTreeChanged = Signal()

    _clip_tokenizer = None

    _clip_tokenizer_failed = False

    _tokenizer_thread = None

    _tokenizer_worker = None

    def __init__(self):
        super().__init__()
        step = startup_progress.step           # tells the launch screen where we are (no-op after start-up)
        step("Loading settings and theme…", 0.10)
        self._init_state()
        step("Building the header…", 0.30)
        central, root = self._build_header()
        step("Building the image viewer…", 0.45)
        workspace = self._build_workspace_viewer(root)
        step("Building the caption editor…", 0.60)
        right = self._build_editor_tabs()
        self._finish_workspace(right, workspace)
        step("Building the thumbnail strip…", 0.75)
        self._build_thumbnail_browser(root)
        self._build_footer(root)
        step("Finishing up…", 0.90)
        self._finish_startup(central)
