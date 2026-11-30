from __future__ import annotations

from collections import OrderedDict
import weakref

from PySide6.QtCore import QFileSystemWatcher, QSize, QTimer
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QApplication, QPushButton

from .. import animation_manager, memory
from ..display_cache import DisplayImageCache
from ..notifications import NotificationCenter, StatusLine
from ..operation_history import UndoTree
from .. import core, diagnostics, plasma, ui_style, widget_opacity, window_effects
from ..buffered_settings import BufferedSettings
from ..settings_write_queue import SettingsWriteQueue


class StartupMixin:
    def _init_state(self):
        self.setWindowTitle("Dataset Studio")
        self.setAcceptDrops(True)       # drop images / .txt captions anywhere on the window
        # Comfortable default desktop size; prevent controls from being compressed past a usable size.
        self.resize(QSize(1800, 1000))
        # Keep the horizontal toolbar and image-navigation controls from
        # collapsing into one another when the window is resized.
        self.setMinimumSize(QSize(1400, 720))

        self.pairs = []
        self.current_pair = None
        self._thumbnail_generation = 0
        self.display_cache = DisplayImageCache(self)
        self._register_memory_reporter()
        self._thumbnail_index = 0
        self._thumbnail_tag_cache = {}
        self._file_digest_cache = OrderedDict()
        self._prefix_refresh_index = 0
        self.ai_metadata_label = None
        self.caption_source_mode = "auto"
        self.csv_path = ""
        self._history = []
        self._current_directory_path = None
        self._dataset_root_directory = None
        self._directory_navigation_history = []
        self._directory_navigation_index = -1
        self._directory_view_mode = "images"
        self._directory_snapshot = None
        self._stats_generation = 0
        self._stats_index = 0
        self._stats_tagged = 0
        self._stats_marked = 0
        self._directory_load_thread = None
        self._directory_load_worker = None
        self._directory_load_generation = 0
        self._operation_history = UndoTree(limit=200)
        self._pending_directory_load = None
        self._pending_reload_selection = None
        self._pending_directory_navigation = None
        self._directory_navigation_pending_index = None
        self._tag_suggestion_generation = 0
        self._tag_suggestion_index = 0
        self._tag_suggestion_counts = {}
        self._auto_reload_timer = QTimer(self)
        self._auto_reload_timer.setSingleShot(True)
        self._auto_reload_timer.setInterval(450)
        self._auto_reload_timer.timeout.connect(self._auto_reload_directory)
        self._directory_watcher = QFileSystemWatcher(self)
        self._directory_watcher.directoryChanged.connect(self._directory_changed)
        self._directory_watcher.fileChanged.connect(self._file_changed)

        # Every message and every running job goes through this one object (shown bottom left).
        self.notifications = NotificationCenter(self)
        self.status_label = StatusLine(self.notifications)   # old name, old API: setText() posts a message
        self._init_settings_state()
        self._init_appearance_state()
        QApplication.instance().installEventFilter(self)

    def _init_settings_state(self):
        """Read the saved settings into the attributes the rest of the window reads at start."""
        self.settings = BufferedSettings("DatasetStudio", "DatasetStudio")
        self.settings.immediate = not self.settings.value("experiments/buffered_settings", True, type=bool)
        self.settings_write_queue = SettingsWriteQueue(self.settings, self)
        self.animations = animation_manager.install(self.settings)          # per-animation on/off, length, curve (2.17.0)
        self.animations.changed.connect(lambda _key: self.settings_write_queue.changed())
        self._load_settings_values()
        self.content_rating_worker = None
        self.content_rating_thread = None
        self._content_rating_status = "Off"
        self._content_rating_total = 0
        self._content_rating_done = 0
        self._fix_marks = {}
        self._fix_config_path = None
        self.TASK_TYPES = ["Needs Changes", "Prompt Update", "Regenerate", "Review Prompt", "Review Image"]
        self.REJECT_MARK = "Reject"
        self._custom_mark_types = []
        self._workspace_sizes = self.settings.value("ui/workspace_sizes", [], type=list)
        self.strip_collapsed = self.settings.value("ui/strip_collapsed", False, type=bool)

    def _load_settings_values(self):
        """(Re-)read the saved values into the attributes the window uses. Also run after a Settings page reset."""
        self.caption_source_mode = self.settings.value("captions/mode", "auto")
        self.csv_path = self.settings.value("captions/csv_path", "")
        self.auto_number_imports = self.settings.value("import/auto_number", True, type=bool)
        self.use_system_accent_color = self.settings.value("ui/use_system_accent_color", True, type=bool)
        self.manual_accent_color = self.settings.value("ui/manual_accent_color", "#780000")
        self.preview_font_size = self.settings.value("font/preview", 10, type=int)
        self.edit_font_size = self.settings.value("font/edit", 10, type=int)
        self.metadata_font_size = self.settings.value("font/metadata", 10, type=int)
        self.tag_card_font_size = self.settings.value("font/tag_cards", 9, type=int)
        self.apply_ui_font()              # before the widgets exist, so all of them start with the chosen family
        self.tag_suggestion_limit = max(1, min(50, self.settings.value("caption/suggestion_limit", 8, type=int)))
        self.allow_duplicate_tags = self.settings.value("caption/allow_duplicate_tags", False, type=bool)
        self.auto_content_rating = self.settings.value("ai/auto_content_rating", True, type=bool)
        self.scale_up_method = self.settings.value("scale/up_method", "BICUBIC")
        self.scale_down_method = self.settings.value("scale/down_method", "LANCZOS")
        self.restore_last_session = self.settings.value("session/restore_last", True, type=bool)
        self.diagnostics_log_enabled = diagnostics.is_enabled() or self.settings.value("diagnostics/log_enabled", False, type=bool)
        self.diagnostics_log_level = str(self.settings.value("diagnostics/log_level", "events"))
        self.startup_splash_delay_ms = max(0, min(10000, self.settings.value("startup/splash_delay_ms", 0, type=int)))

    def _init_appearance_state(self):
        """Theme, colour scheme and window-background settings, applied once everything is read."""
        self._default_style_name = QApplication.style().objectName()
        self.theme_name = self.settings.value("ui/theme", "")
        self._base_palette = plasma.read_kde_palette() or QPalette(QApplication.palette())   # Plasma's colours when on KDE
        self._system_palette_signature = plasma.palette_signature(self._base_palette)
        self.corner_radius = ui_style.clamp_radius(self.settings.value("ui/corner_radius", ui_style.RADIUS_DEFAULT, type=int))
        core.refresh_image_extensions()          # image plugins (KDE kimageformats) are certainly known now
        self.round_images = self.settings.value("ui/round_images", True, type=bool)
        self.blur_background = self.settings.value("ui/blur_background", False, type=bool)
        self.blur_frost = self.settings.value("ui/blur_frost", True, type=bool)
        # Window opacity (100 = solid). Older versions only made the window see-through when the blur
        # was on, so an old value is taken over only in that case; everyone else starts solid.
        saved_opacity = self.settings.value("ui/window_opacity", None)
        if saved_opacity is None:
            saved_opacity = self.settings.value("ui/blur_opacity", window_effects.OPACITY_DEFAULT, type=int) if self.blur_background else 100
        self.blur_opacity = window_effects.clamp_opacity(saved_opacity)
        self.widget_opacity = widget_opacity.clamp(self.settings.value("ui/widget_opacity", 100, type=int))
        self.text_contrast = str(self.settings.value("ui/text_contrast", "auto"))
        self.keep_text_solid = self.settings.value("ui/keep_text_solid", False, type=bool)
        self.color_scheme = self.settings.value("ui/color_scheme", "system")
        self.custom_colors = self._load_custom_colors()
        self.frost_tint_mode = str(self.settings.value("ui/frost_tint_mode", "theme"))
        self.frost_tint_intensity = window_effects.clamp_intensity(
            self.settings.value("ui/frost_tint_intensity", window_effects.TINT_INTENSITY_DEFAULT, type=int))
        self.frost_tint_color = str(self.settings.value("ui/frost_tint_color", "#6a8caf"))
        self._image_tint = None
        self._apply_theme()
        self._apply_accent_color()
        self._apply_window_effects()
        self._watch_system_color_scheme()

    def _register_memory_reporter(self):
        """Feed app cache sizes into the DATASET_STUDIO_DEBUG_MEMORY detail line."""
        editor_ref = weakref.ref(self)  # never keep a closed editor alive

        def report():
            editor = editor_ref()
            if editor is None:
                return ""
            mib = 1048576
            text = f"pairs={len(editor.pairs)}"
            cache = getattr(editor, "display_cache", None)
            if cache is not None:
                text += f" display={cache._bytes // mib}MB/{len(cache._entries)}"
            model = getattr(editor, "thumbnail_model", None)
            if model is not None:
                text += f" strip={model.cached_icon_bytes // mib}MB/{len(model.icons)}"
            return text

        memory.register_reporter("app", report)

    def _finish_startup(self, central):
        self.text_edit.textChanged.connect(self.update_token_count)
        self.text_edit.textChanged.connect(self._update_tag_suggestion_bar)
        self._thumbnail_filter = "all"

        # Keep controls usable when the window is resized vertically.
        for button in central.findChildren(QPushButton):
            button.setMinimumHeight(max(button.minimumHeight(), 32))
            button.setMinimumWidth(max(button.minimumWidth(), 104))
        for button in (self.prev_button, self.next_button, self.view_large_button):
            button.setMinimumWidth(92)
        self._apply_ui_style()
        self._setup_menu_bar()
        if self.strip_collapsed:
            self._apply_strip_collapsed(True, animate=False)         # hidden when it was closed last time
        self._setup_primary_toolbar_actions()
        self._load_history()
        if self.restore_last_session:
            QTimer.singleShot(0, self._restore_last_session)
        self._set_dataset_action_states(False)
        self._start_diagnostics()
        QTimer.singleShot(3000, self._start_tokenizer_load)  # importing transformers holds the GIL in bursts: wait until the window has settled
