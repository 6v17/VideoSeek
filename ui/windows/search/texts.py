"""Search page copy."""


class SearchTextsMixin:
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

    def apply_search_texts(self, t):
        self.search_page.header.title.setText(t["search_page_title"])
        self.search_page.header.subtitle.setText(t.get("search_page_desc", ""))
        self.search_page.header.subtitle.setVisible(bool(t.get("search_page_desc", "")))
        self.search_page.indexing_notice_text.setText(t.get("search_during_indexing_hint", ""))
        self._refresh_search_panel_state()
        self.apply_preview_texts(t)
        table_tip = t.get("results_view_table_tip", "") or t.get("results_view_table", "列表")
        grid_tip = t.get("results_view_grid_tip", "") or t.get("results_view_grid", "网格")
        self.search_page.btn_results_view_table.setText("")
        self.search_page.btn_results_view_grid.setText("")
        self.search_page.btn_results_view_table.setToolTip(table_tip)
        self.search_page.btn_results_view_grid.setToolTip(grid_tip)
        self.search_page.btn_results_view_table.setAccessibleName(t.get("results_view_table", "列表"))
        self.search_page.btn_results_view_grid.setAccessibleName(t.get("results_view_grid", "网格"))
        self.search_page._apply_search_collapse_label()
        condition_bar = getattr(self.search_page, "condition_bar", None)
        if condition_bar is not None and hasattr(condition_bar, "set_texts"):
            condition_bar.set_texts(t)
        self.search_page.results_size_label.setText(t.get("results_size_label", "大小"))
        size_tip = t.get("results_size_tip", "调整每条结果的展示尺寸")
        self.search_page.results_size_label.setToolTip(size_tip)
        self.search_page.results_size_slider.setToolTip(size_tip)
        self.search_page.results_size_value.setToolTip(size_tip)
        self.search_page.btn_results_overflow.setToolTip(t.get("results_more_actions", "更多"))
        stop_export = getattr(self.search_page, "btn_stop_shot_list_export", None)
        if stop_export is not None:
            stop_export.setText(t.get("stop", "停止"))
        self._update_shot_list_button()
        placeholder = t.get("search_placeholder", "")
        field = getattr(self.search_page, "text_query_field", None)
        if field is not None and hasattr(field, "set_placeholder"):
            field.set_placeholder(placeholder)
        else:
            self.search_page.text_search.setPlaceholderText(placeholder)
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
        if hasattr(self.search_page, "apply_results_action_icons"):
            self.search_page.apply_results_action_icons(bool(getattr(self, "is_dark_mode", True)))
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

