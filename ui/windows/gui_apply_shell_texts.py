"""Chrome, gallery, and settings copy for MainWindow.apply_texts.

Search copy lives on `ui.windows.search.SearchGuiMixin.apply_search_texts`.
"""

from src.app.config import get_app_version
from src.app.plugins import get_registry
from ui.widgets.button_roles import set_button_role


class ApplyShellTextsMixin:
    """Fills the window chrome and the gallery and settings pages."""

    def _apply_texts_chrome(self, t):
        self.setWindowTitle(f"{t['app_name']} v{get_app_version()}")
        self.sidebar.title.setText(t["app_name"])
        self.sidebar.subtitle.setText(t["app_subtitle"])
        self.sidebar.hero_tag.setText(t["hero_tag"])
        self.sidebar.btn_sidebar_more.setToolTip(t.get("sidebar_more", "更多"))
        self.sidebar.hero_title.setText(t["hero_title"])
        self.sidebar.hero_body.setText(t["hero_body"])
        self.sidebar.btn_page_search.setText(t["nav_search"])
        self.sidebar.btn_page_library.setText(t["nav_library"])
        self.sidebar.btn_page_dialogue.setText(t.get("nav_dialogue", "Subtitles"))
        self.sidebar.btn_page_gallery.setText(t["nav_gallery"])
        self.sidebar.btn_page_understanding.setText(t["nav_understanding"])
        self.sidebar.btn_page_settings.setText(t["nav_settings"])
        self.sidebar.btn_collapse.setToolTip(t.get("nav_sidebar_hide", "隐藏侧边栏 (Ctrl+B)"))
        restore = getattr(self, "btn_sidebar_restore", None)
        if restore is not None:
            restore.setToolTip(t.get("nav_sidebar_show", "显示侧边栏 (Ctrl+B)"))
        for page_id, spec in self._plugin_page_specs.items():
            button = self.sidebar.nav_button(page_id)
            if button is not None:
                button.setText(t.get(spec.label_key, page_id))
        for feature in get_registry().features:
            feature.apply_texts(self)
        self.sidebar.btn_notice.setText(
            t["notice_short_update"]
            if self.version_info and self.version_info.get("has_update")
            else t["notice_short"]
        )
        if self.version_info and self.version_info.get("has_update"):
            set_button_role(self.sidebar.btn_notice, "AccentGhostButton", chrome="update")
        else:
            set_button_role(self.sidebar.btn_notice, "GhostButton", chrome="sidebarFooter")
        self.sidebar.btn_notice.style().unpolish(self.sidebar.btn_notice)
        self.sidebar.btn_notice.style().polish(self.sidebar.btn_notice)
        self.sidebar.btn_notice.update()
        self.sidebar.btn_about.setText(t["about_short"])
        set_button_role(self.sidebar.btn_about, "GhostButton", chrome="sidebarFooter")
        self.sidebar.btn_about.style().unpolish(self.sidebar.btn_about)
        self.sidebar.btn_about.style().polish(self.sidebar.btn_about)
        self.sidebar.btn_about.update()
        self.sidebar.btn_language.setText(t["language_toggle"])
        self._refresh_sidebar_icon_buttons(t)
        self.sidebar.runtime_hint.hide()
        self.sidebar.runtime_hint.setToolTip("")

    def _apply_texts_gallery_page(self, t):
        page = getattr(self, "gallery_page", None)
        if page is None:
            return
        page.apply_texts(t)
        controller = getattr(self, "image_gallery_controller", None)
        if controller is not None and not controller.is_busy():
            controller.refresh()

    def _apply_texts_settings_and_finish(self, t, config):
        self.settings_page.header.title.setText(t["settings_page_title"])
        self.settings_page.header.subtitle.setText(t["settings_page_desc"])
        self.settings_page.header.subtitle.show()
        self.settings_page.general_title.setText(t["settings_group_title"])
        self.settings_page.btn_save.setText(t["save_settings"])
        self.settings_page.btn_reset.setText(t["reset_settings"])
        self.settings_page.configure_form_labels(t)
        self.refresh_search_telemetry_panel()
        if hasattr(self, "_rebuild_tray_menu"):
            self._rebuild_tray_menu()
        self.push_inference_status()
        self.refresh_pending_cleanup_actions(config)

        if not self.current_img_path and not self.search_page.img_label.pixmap():
            self.search_page.img_label.setText(t["image_drop_hint"])
        if hasattr(self.search_page.img_label, "set_caption"):
            self.search_page.img_label.set_caption(t.get("image_upload_label", "选择图片 / 拖入图片"))
        if hasattr(self.search_page.img_label, "set_clear_tip"):
            self.search_page.img_label.set_clear_tip(t.get("image_query_clear", "移除图片"))

        self.search_page.lbl_status.setText(t["ready"])
        library_status = self.library_page.lbl_status
        idle_status = {str(t.get("ready") or "").strip(), "就绪", "Ready", ""}
        if library_status.text().strip() in idle_status:
            library_status.setText("")
        self.set_understanding_idle_status(t["ready"])
        self.settings_page.lbl_status.setText(t["settings_hint"])
        self._bind_sampling_preview_signals()
        self.update_sampling_preview()
        if hasattr(self, "push_resources_status"):
            self.push_resources_status()
        if self._startup_complete:
            self.refresh_library_table()
            self.refresh_search_presets_ui()

