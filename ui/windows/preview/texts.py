"""Preview chrome copy on the search page."""


class PreviewTextsMixin:
    def apply_preview_texts(self, t):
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
        self.search_page.preview_panel.btn_collapse.setToolTip(t.get("preview_card_collapse", "收起预览"))
        self.search_page.btn_preview_restore.setToolTip(t.get("preview_card_expand", "展开预览"))
        self.search_page.btn_preview_back.setText(t.get("search_preview_back", "返回结果"))
        self.search_page.preview_strip_label.setText(t.get("search_preview_strip", "同视频就近候选"))
        self.search_page.preview_strip_label.setToolTip(t.get("search_preview_strip_tip", "双击播放"))
        self.search_page.preview_detail_title.setText(t.get("search_preview_detail", "当前视频"))
        self.search_page.btn_export_tasks.setText(t.get("preview_export_tasks", "Export Tasks"))
        self._update_preview_action_button_styles()
