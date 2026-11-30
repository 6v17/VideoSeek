"""i18n apply_texts helpers for MainWindow (split out of gui.py)."""

from __future__ import annotations

from src.app.config import load_config
from src.app.i18n import get_texts


class ApplyTextsGuiMixin:
    """Runs the language refresh and keeps the version, notice, and about payloads."""

    def _update_version_info(self, version_info):
        self.version_info = version_info
        self.apply_texts()
        self._maybe_auto_show_startup_notices()

    def _update_notice_payload(self, notice_payload):
        self.notice_payload = notice_payload

    def _update_about_payload(self, about_payload):
        self.about_payload = about_payload

    def apply_texts(self):
        self.texts = get_texts(self.language)
        t = self.texts
        try:
            config = load_config()
        except Exception as exc:
            from src.app.logging_utils import note_swallowed
            note_swallowed(exc, "ui/windows/gui_apply_texts.py:apply_texts")
            self.show_error_dialog(t["settings_load_failed"], exc)
            return

        self._apply_texts_chrome(t)
        self._apply_texts_search_page(t)
        self._apply_texts_library_page(t)
        self._apply_texts_gallery_page(t)
        self._apply_texts_understanding_page(t)
        self._apply_texts_settings_and_finish(t, config)
        self._sync_top_bar()
