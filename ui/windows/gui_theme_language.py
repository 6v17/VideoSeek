"""Theme and language toggles for the main window."""

from src.app.config import load_config, save_config
from src.services.about_service import get_local_about_payload
from src.services.notice_service import get_local_notice_payload
from src.services.version_service import get_local_version_status


class ThemeLanguageGuiMixin:
    """Applies the saved theme and swaps the interface language."""

    def apply_theme(self):
        self.theme_manager.apply(self.is_dark_mode)
        self.update()
        self._refresh_sidebar_icon_buttons()
        timeline = getattr(getattr(self, "understanding_page", None), "chunk_timeline", None)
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
        self.apply_theme()
        self.app_meta_controller.refresh(self.language)
