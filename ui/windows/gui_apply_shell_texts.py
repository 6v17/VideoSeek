"""Chrome, search, gallery, and settings copy for MainWindow.apply_texts."""

from src.app.config import get_app_version
from src.app.plugins import get_registry
from ui.widgets.button_roles import set_button_role


class ApplyShellTextsMixin:
    """Fills the window chrome and the search, gallery, and settings pages."""

    def _apply_search_idle_hint(self, t) -> None:
        """The list starts as a prompt. A finished search keeps its own empty line."""
        page = getattr(self, "search_page", None)
        view = getattr(page, "result_view", None)
        if view is None or not hasattr(view, "set_empty_message"):
            return
        idle = str((t or {}).get("search_idle_hint") or "").strip()
        if not idle:
            return
        from src.app.copy_overrides import COPY_OVERRIDES
        from src.app.i18n import TEXTS

        known = {""}
        for lang in ("zh", "en"):
            bundle = TEXTS.get(lang) or {}
            known.add(str(bundle.get("search_idle_hint") or "").strip())
            known.add(str(bundle.get("no_results") or "").strip())
            known.add(str((COPY_OVERRIDES.get(lang) or {}).get("no_results") or "").strip())
        current = str(getattr(view, "_empty_message", "") or "").strip()
        if current in known:
            view.set_empty_message(idle)
        if hasattr(view, "set_empty_examples"):
            examples = [
                str((t or {}).get(key) or "").strip()
                for key in ("search_example_1", "search_example_2", "search_example_3")
            ]
            view.set_empty_examples([item for item in examples if item])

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

    def _apply_texts_search_page(self, t):
        self.search_page.header.title.setText(t["search_page_title"])
        self.search_page.header.subtitle.setText(t.get("search_page_desc", ""))
        self.search_page.header.subtitle.setVisible(bool(t.get("search_page_desc", "")))
        self.search_page.indexing_notice_text.setText(t.get("search_during_indexing_hint", ""))
        self._refresh_search_panel_state()
        self.search_page.preview_title.setText(t["preview_panel"])
        detail_title = getattr(getattr(self.search_page, "preview_panel", None), "detail_title", None)
        if detail_title is not None:
            detail_title.setText(t.get("search_preview_detail", "当前视频"))
        if hasattr(self.search_page, "expanded_chrome"):
            self._ensure_preview_chrome()
        preview_dialog = getattr(self, "_preview_dialog", None)
        apply_preview = getattr(preview_dialog, "apply_texts", None)
        if callable(apply_preview):
            apply_preview(t)
        table_tip = t.get("results_view_table_tip", "") or t.get("results_view_table", "列表")
        grid_tip = t.get("results_view_grid_tip", "") or t.get("results_view_grid", "网格")
        self.search_page.btn_results_view_table.setText("")
        self.search_page.btn_results_view_grid.setText("")
        self.search_page.btn_results_view_table.setToolTip(table_tip)
        self.search_page.btn_results_view_grid.setToolTip(grid_tip)
        self.search_page.btn_results_view_table.setAccessibleName(t.get("results_view_table", "列表"))
        self.search_page.btn_results_view_grid.setAccessibleName(t.get("results_view_grid", "网格"))
        self.search_page._apply_search_collapse_label()
        self.search_page.preview_panel.btn_collapse.setToolTip(t.get("preview_card_collapse", "收起预览"))
        self.search_page.btn_preview_restore.setToolTip(t.get("preview_card_expand", "展开预览"))
        self.search_page.results_size_label.setText(t.get("results_size_label", "大小"))
        size_tip = t.get("results_size_tip", "调整每条结果的展示尺寸")
        self.search_page.results_size_label.setToolTip(size_tip)
        self.search_page.results_size_slider.setToolTip(size_tip)
        self.search_page.results_size_value.setToolTip(size_tip)
        self.search_page.btn_results_overflow.setToolTip(t.get("results_more_actions", "更多"))
        self.search_page.btn_preview_back.setText(t.get("search_preview_back", "返回结果"))
        self.search_page.preview_strip_label.setText(t.get("search_preview_strip", "同视频就近候选"))
        self.search_page.preview_strip_label.setToolTip(t.get("search_preview_strip_tip", "双击播放"))
        self.search_page.preview_detail_title.setText(t.get("search_preview_detail", "当前视频"))
        self.search_page.btn_export_tasks.setText(t.get("preview_export_tasks", "Export Tasks"))
        stop_export = getattr(self.search_page, "btn_stop_shot_list_export", None)
        if stop_export is not None:
            stop_export.setText(t.get("stop", "停止"))
        self._update_shot_list_button()
        self._update_preview_action_button_styles()
        self.search_page.text_search.setPlaceholderText(t["search_placeholder"])
        dialogue = getattr(self.search_page, "dialogue_search", None)
        if dialogue is not None:
            dialogue.setPlaceholderText(t.get("search_dialogue_placeholder", "输入字幕里出现过的词或短句..."))
        self._update_mobile_bridge_controls()
        self.search_page.btn_search.setText(t["search"])
        self.search_page.btn_clear.setText(t["clear"])
        filters = getattr(self.search_page, "btn_filters", None)
        if filters is not None:
            filters.setText(t.get("search_filters_toggle", "高级"))
            filters.setToolTip(t.get("search_filters_toggle_tip", ""))
        panel = getattr(self.search_page, "search_panel", None)
        if panel is not None and hasattr(panel, "apply_query_action_icons"):
            panel.apply_query_action_icons(bool(getattr(self, "is_dark_mode", True)))
        panel = self.search_page.search_panel
        score_hint = t.get("search_min_score_hint", "")
        panel.score_label.setText(t.get("search_min_score_label", "最低相似度"))
        panel.score_label.setToolTip(score_hint)
        panel.score_input.setToolTip(score_hint)
        panel.score_value.setToolTip(score_hint)
        self.search_page.search_scope_label.setText(t.get("search_scope_label", ""))
        self.search_page.skip_edges_label.setText(t.get("search_skip_edges_label", "跳过时段"))
        if hasattr(self, "refresh_skip_edges_summary"):
            self.refresh_skip_edges_summary()
        panel = getattr(self.search_page, "search_panel", None)
        if panel is not None and hasattr(panel, "relayout_inline_fields"):
            panel.relayout_inline_fields()
        self.search_page.preview_placeholder.setText(t["preview_placeholder"])
        self.result_table.apply_header_labels(t)
        self._apply_search_idle_hint(t)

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
        if not (
            getattr(self, "understanding_controller", None)
            and self.understanding_controller.is_running()
        ):
            self.understanding_page.lbl_status.setText(t["ready"])
        self.settings_page.lbl_status.setText(t["settings_hint"])
        self._bind_sampling_preview_signals()
        self.update_sampling_preview()
        if hasattr(self, "push_resources_status"):
            self.push_resources_status()
        if self._startup_complete:
            self.refresh_library_table()
            self.refresh_search_presets_ui()

