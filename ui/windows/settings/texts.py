"""Settings page copy."""


class SettingsTextsMixin:
    def apply_settings_texts(self, t, config):
        self.settings_page.header.title.setText(t["settings_page_title"])
        self.settings_page.header.subtitle.setText(t["settings_page_desc"])
        self.settings_page.header.subtitle.show()
        self.settings_page.general_title.setText(t["settings_group_title"])
        self.settings_page.btn_save.setText(t["save_settings"])
        self.settings_page.btn_reset.setText(t["reset_settings"])
        self.settings_page.configure_form_labels(t)
        self.refresh_search_telemetry_panel()
        self.refresh_pending_cleanup_actions(config)
        self.settings_page.lbl_status.setText(t["settings_hint"])
        self._bind_sampling_preview_signals()
        self.update_sampling_preview()
