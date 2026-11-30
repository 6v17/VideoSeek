"""Window fields, the first presentation, and work after the first paint."""

import time
from collections import deque

from PySide6.QtCore import QTimer

from src.app.config import load_config
from src.app.i18n import get_texts
from src.app.logging_utils import get_logger
from src.app.plugins import resolve_nav_page_order
from src.services.about_service import get_local_about_payload
from src.services.notice_service import get_local_notice_payload
from src.services.version_service import get_local_version_status
from src.utils import sync_ffmpeg_path_to_config, sync_model_dir_to_config

_startup_logger = get_logger("gui.startup")


class StartupFinishGuiMixin:
    """Owns the window fields, the first presentation, and the idle startup work."""

    def _finish_startup_sequence(self):
        t0 = time.perf_counter()
        synced_model_dir = sync_model_dir_to_config()
        synced_path = sync_ffmpeg_path_to_config()
        if synced_model_dir:
            self.settings_page.input_model_dir.setText(synced_model_dir)
        if synced_path:
            self.settings_page.input_ffmpeg_path.setText(synced_path)
        self._startup_complete = True
        # CLIP + VLC warmup is deferred until first visual search / library sync.
        # Show UI first; heavy orphan/index cleanup can wait until the event loop is idle.
        t_lib = time.perf_counter()
        self.refresh_library_table()
        _startup_logger.info("refresh_library_table %.2fs", time.perf_counter() - t_lib)
        self.refresh_search_presets_ui()
        self._prompt_resume_partial_indexing()
        self.app_meta_controller.refresh(self.language)
        # Avoid a second blocking remote library dump right after refresh above.
        self._apply_team_mode_settings(refresh_library=False)
        self._apply_agent_api_settings()
        QTimer.singleShot(0, self._bootstrap_understanding_resources)
        QTimer.singleShot(1500, self._idle_maintain_library_metadata)
        QTimer.singleShot(700, self._maybe_auto_show_startup_notices)
        _startup_logger.info("_finish_startup_sequence total %.2fs", time.perf_counter() - t0)

    def _idle_maintain_library_metadata(self) -> None:
        try:
            from src.services.library_service import maintain_library_metadata

            maintain_library_metadata()
        except Exception as exc:
            from src.app.logging_utils import note_swallowed

            note_swallowed(exc, "ui/windows/gui_startup_finish.py:maintain_library")
            pass

    def _bootstrap_understanding_resources(self):
        """Copy built-in understanding profiles/components once after startup (off the page-click path)."""
        try:
            from src.services.understanding_resource_service import (
                ensure_understanding_components_installed,
                ensure_understanding_profiles_installed,
            )

            ensure_understanding_profiles_installed()
            ensure_understanding_components_installed()
        except Exception as exc:
            from src.app.logging_utils import note_swallowed

            note_swallowed(exc, "ui/windows/gui_startup_finish.py:bootstrap_understanding")
            pass

    def _init_window_fields(self):
        """Set the fields the rest of startup reads before any page is shown."""
        self._init_startup_migration_state()
        self.startup_cancelled = False
        self._close_when_indexing_stops = False
        self.current_img_path = None
        self.notice_payload = None
        self.about_payload = None
        self._startup_complete = False
        self._update_notice_auto_show_pending = False
        self._runtime_warmup_ready = False
        self._warmup_ready_callbacks = []
        self._warmup_started_bundle = False
        self._clip_warmup_done = False
        self._vlc_warmup_done = False
        self._defer_runtime_warmup = False
        self._preview_dialog_cooldown_until = 0.0
        self._preview_dialog_opening = False
        self._preview_export_queue = deque()
        self._preview_export_active = {}
        self._preview_export_seq = 0
        self._preview_export_tasks = []
        self._local_vector_detail_worker = None
        self._model_package_import_worker = None
        self._ffmpeg_imported_with_package = False
        self._settings_dirty = False
        self._settings_loading = False
        self._settings_dirty_tracking_bound = False
        self._last_index_issues = []
        self._last_index_issue_target = None
        self._search_indexing_notice_effect = None
        self._search_indexing_notice_animation = None
        self._plugin_page_widgets = {}
        self._plugin_page_specs = {}
        self._nav_page_order = resolve_nav_page_order(self._BUILTIN_NAV_PAGE_ORDER)
        cfg = load_config()
        self._debug_tools_enabled = bool(cfg.get("show_debug_test_buttons", False))
        self.is_dark_mode = cfg.get("theme", "dark") == "dark"
        self.language = cfg.get("language", "zh")
        self.texts = get_texts(self.language)
        self.version_info = get_local_version_status(self.language)
        self.notice_payload = get_local_notice_payload(self.language)
        self.about_payload = get_local_about_payload(self.language)

    def _present_main_window(self):
        """Apply saved settings and theme once the controllers exist."""
        self.apply_texts()
        self._bind_settings_dirty_tracking()
        self.load_settings_values()
        # Do not force image_search_mode after load — persisted frame / video_discovery /
        # chunk / precise must survive restart. New installs already default to frame.
        if hasattr(self, "_refresh_search_panel_state"):
            self._refresh_search_panel_state()
        self._set_settings_dirty(False)
        self.check_runtime_resources(show_dialog=False)
        if self.startup_cancelled:
            self.search_controller.shutdown()
            self.preview_controller.shutdown()
            return
        self.theme_manager.bind_screen()
        self.apply_theme()
