"""Theme and language toggles for the main window."""

from src.app.config import load_config, save_config
from ui.controllers.app_meta_controller import AppMetaController
from ui.controllers.theme_manager import ThemeManager
from src.services.about_service import get_local_about_payload
from src.services.notice_service import get_local_notice_payload
from src.services.version_service import get_local_version_status


class ThemeLanguageGuiMixin:
    """Applies the saved theme and swaps the interface language."""

    def apply_theme(self):
        self.theme_manager.apply(self.is_dark_mode)
        self.update()
        self._refresh_sidebar_icon_buttons()
        panel = getattr(getattr(self, "search_page", None), "search_panel", None)
        if panel is not None and hasattr(panel, "apply_query_action_icons"):
            panel.apply_query_action_icons(bool(self.is_dark_mode))
        search_page = getattr(self, "search_page", None)
        if search_page is not None and hasattr(search_page, "apply_results_action_icons"):
            search_page.apply_results_action_icons(bool(self.is_dark_mode))
        from ui.widgets.library_action_icons import apply_library_toolbar_icons
        from ui.widgets.understanding_action_icons import apply_understanding_dialogue_icons

        dark = bool(self.is_dark_mode)
        for name in ("library_page", "dialogue_page", "gallery_page"):
            page = getattr(self, name, None)
            if page is not None:
                apply_library_toolbar_icons(page, is_dark=dark)
        settings = getattr(self, "settings_page", None)
        if settings is not None and hasattr(settings, "apply_share_edit_icon"):
            settings.apply_share_edit_icon(is_dark=dark)
        understanding = getattr(self, "understanding_page", None)
        if understanding is not None:
            apply_understanding_dialogue_icons(understanding, is_dark=dark)
        clone_page = getattr(self, "clone_page", None)
        if clone_page is not None and hasattr(clone_page, "apply_action_icons"):
            clone_page.apply_action_icons(dark)
        timeline = getattr(understanding, "chunk_timeline", None) if understanding is not None else None
        if timeline is not None:
            timeline.update()

    def toggle_theme(self):
        self.is_dark_mode = not self.is_dark_mode
        self.apply_theme()
        config = load_config()
        config["theme"] = "dark" if self.is_dark_mode else "light"
        save_config(config)

    def toggle_language(self):
        self.language = "en" if self.language == "zh" else "zh"
        config = load_config()
        config["language"] = self.language
        save_config(config)
        self.version_info = get_local_version_status(self.language)
        self.notice_payload = get_local_notice_payload(self.language)
        self.about_payload = get_local_about_payload(self.language)
        self.apply_texts()
        self.load_settings_values()
        # Rebuilding the stylesheet here unpolishes every widget, so the
        # transport shrinks for a frame and then snaps back. The theme did not change.
        self.app_meta_controller.refresh(self.language)

    def _bind_theme_and_meta(self):
        """Create the theme manager and the about/notice loader."""
        self.theme_manager = ThemeManager(self)
        self.app_meta_controller = AppMetaController(self)
        self.app_meta_controller.version_ready.connect(self._update_version_info)
        self.app_meta_controller.notice_ready.connect(self._update_notice_payload)
        self.app_meta_controller.about_ready.connect(self._update_about_payload)
