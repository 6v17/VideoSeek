"""Work that runs after the main window has painted."""

import time

from PySide6.QtCore import QTimer

from src.app.logging_utils import get_logger
from src.utils import sync_ffmpeg_path_to_config, sync_model_dir_to_config

_startup_logger = get_logger("gui.startup")


class StartupFinishGuiMixin:
    """Refreshes the library and installs built-in understanding files after first paint."""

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
