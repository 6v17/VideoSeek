"""Search bar, presets, and how the search page shows results."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer

from src.services.search_preset_model import list_presets
from src.storage.config_store import get_search_scope_library_paths


class SearchPanelStateMixin:
    """Search bar state, saved presets, and result-view chrome.

    Mixed into ``ui.windows.search.SearchGuiMixin``.
    """

    SEARCH_TAB_IMAGE = "image"
    SEARCH_TAB_TEXT = "text"
    SEARCH_TAB_COMPOSE = "compose"
    SEARCH_TAB_GALLERY = "gallery"
    SEARCH_TAB_DIALOGUE = "dialogue"
    SEARCH_TAB_TAGS = "tags"

    IMAGE_SEARCH_MODES = ("frame", "video_discovery", "precise", "chunk")

    def _search_has_image_query(self) -> bool:
        return bool(str(getattr(self, "current_img_path", "") or "").strip())

    def _search_has_text_query(self) -> bool:
        if not hasattr(self, "search_page"):
            return False
        return bool(self.search_page.search_panel.text_query())

    def _search_has_dialogue_query(self) -> bool:
        if not hasattr(self, "search_page"):
            return False
        return bool(self.search_page.search_panel.dialogue_query())

    def _search_has_tags_query(self) -> bool:
        if not hasattr(self, "search_page"):
            return False
        panel = self.search_page.search_panel
        if hasattr(panel, "tag_search_terms"):
            return bool(panel.tag_search_terms())
        return bool(panel.tags_query())

    def _search_has_compose_query(self) -> bool:
        if not hasattr(self, "search_page"):
            return False
        compose_form = getattr(self.search_page.search_panel, "compose_form", None)
        if compose_form is None:
            return False
        return compose_form.has_content()

    def _search_has_gallery_query(self) -> bool:
        if not hasattr(self, "search_page"):
            return False
        gallery_form = getattr(self.search_page.search_panel, "gallery_form", None)
        if gallery_form is None:
            return False
        return gallery_form.has_content()

    def _search_query_tab_order(self) -> tuple[str, ...]:
        return (
            self.SEARCH_TAB_IMAGE,
            self.SEARCH_TAB_TEXT,
            self.SEARCH_TAB_COMPOSE,
            self.SEARCH_TAB_GALLERY,
            self.SEARCH_TAB_DIALOGUE,
            self.SEARCH_TAB_TAGS,
        )

    def _search_active_tab(self) -> str:
        if not hasattr(self, "search_page"):
            return self.SEARCH_TAB_IMAGE
        tabs = getattr(self.search_page, "search_query_tabs", None)
        if tabs is None:
            return self.SEARCH_TAB_IMAGE
        order = self._search_query_tab_order()
        index = int(tabs.currentIndex())
        if 0 <= index < len(order):
            return order[index]
        return self.SEARCH_TAB_IMAGE

    def _set_search_query_tab(self, tab: str) -> None:
        if not hasattr(self, "search_page"):
            return
        tabs = getattr(self.search_page, "search_query_tabs", None)
        if tabs is None:
            return
        normalized = str(tab or "").strip().lower()
        order = self._search_query_tab_order()
        target = order.index(normalized) if normalized in order else 0
        if tabs.currentIndex() != target:
            tabs.setCurrentIndex(target)

    def _run_search_example(self, text: str) -> None:
        query = str(text or "").strip()
        if not query or not hasattr(self, "search_page"):
            return
        self._set_search_query_tab(self.SEARCH_TAB_TEXT)
        editor = getattr(self.search_page.search_panel, "text_search", None)
        if editor is None:
            return
        editor.setPlainText(query)
        self.start_search()

    def _search_input_world(self) -> str:
        tab = self._search_active_tab()
        if tab == self.SEARCH_TAB_TEXT:
            return "text" if self._search_has_text_query() else "empty"
        if tab == self.SEARCH_TAB_COMPOSE:
            return "compose" if self._search_has_compose_query() else "empty"
        if tab == self.SEARCH_TAB_GALLERY:
            return "gallery" if self._search_has_gallery_query() else "empty"
        if tab == self.SEARCH_TAB_DIALOGUE:
            return "dialogue" if self._search_has_dialogue_query() else "empty"
        if tab == self.SEARCH_TAB_TAGS:
            return "tags" if self._search_has_tags_query() else "empty"
        return "image" if self._search_has_image_query() else "empty"

    def _search_scope_is_global(self) -> bool:
        if not self._search_scope_picker_available():
            return True
        if getattr(self, "_search_scope_mode", "all") != "selected":
            return True
        if getattr(self, "_search_scope_video_paths", None):
            return False
        return not bool(get_search_scope_library_paths())

    def _text_search_mode_from_ui(self) -> str:
        if hasattr(self, "search_page"):
            mode = str(self.search_page.search_mode.currentData() or "").strip().lower()
            if mode == "chunk":
                return "chunk"
            if mode == "frame":
                return "frame"
        from src.storage.config_store import get_search_mode

        resolved = str(get_search_mode() or "frame").strip().lower()
        return "chunk" if resolved == "chunk" else "frame"

    def _image_search_mode_from_ui(self) -> str:
        if hasattr(self, "search_page"):
            mode = str(self.search_page.image_search_mode.currentData() or "").strip().lower()
            if mode in self.IMAGE_SEARCH_MODES:
                return mode
        from src.storage.config_store import get_image_search_mode

        return get_image_search_mode()

    def _set_image_search_mode_ui(self, mode: str) -> None:
        normalized = str(mode or "frame").strip().lower()
        if normalized not in self.IMAGE_SEARCH_MODES:
            normalized = "frame"
        combo = self.search_page.image_search_mode
        combo.blockSignals(True)
        index = combo.findData(normalized)
        if index >= 0:
            combo.setCurrentIndex(index)
        combo.blockSignals(False)

    def _set_search_precision_mode_ui(self, mode: str) -> None:
        self._set_search_query_tab(self.SEARCH_TAB_IMAGE)
        if str(mode or "").strip().lower() == "precise":
            self._set_image_search_mode_ui("precise")
        else:
            self._set_image_search_mode_ui("frame")
        self._refresh_search_panel_state()

    def _search_precision_effective(self, *, is_text: bool, has_image: bool) -> bool:
        if is_text and not has_image:
            return False
        return bool(has_image)

    def _resolve_search_precision_mode(self, *, is_text: bool, has_image: bool) -> str:
        if not self._search_precision_effective(is_text=is_text, has_image=has_image):
            return "fast"
        return "precise" if self._image_search_mode_from_ui() == "precise" else "fast"

    def resolve_video_discovery_enabled(self, *, is_text: bool, has_image: bool) -> bool:
        if is_text or not has_image:
            return False
        return self._image_search_mode_from_ui() == "video_discovery"

    def _resolve_effective_search_mode(
        self,
        *,
        is_text: bool,
        has_image: bool,
        search_precision_mode: str | None = None,
    ) -> str:
        if is_text and not has_image:
            from src.services.search_scope import resolve_active_search_mode

            return resolve_active_search_mode()
        image_mode = self._image_search_mode_from_ui()
        if image_mode in {"video_discovery", "precise"}:
            return "frame"
        return image_mode

    def _populate_text_search_mode_combo(self) -> None:
        if not hasattr(self, "search_page"):
            return
        page = self.search_page
        texts = getattr(self, "texts", {}) or {}
        current_mode = str(page.search_mode.currentData() or "").strip().lower()
        page.search_mode.blockSignals(True)
        page.search_mode.clear()
        page.search_mode.addItem(texts.get("setting_search_mode_frame", "Frame"), "frame")
        page.search_mode.addItem(texts.get("setting_search_mode_chunk", "Chunk"), "chunk")
        target = current_mode if current_mode in {"frame", "chunk"} else "chunk"
        target_index = page.search_mode.findData(target)
        if target_index >= 0:
            page.search_mode.setCurrentIndex(target_index)
        page.search_mode.blockSignals(False)

    def _populate_text_search_enhance_combo(self) -> None:
        if not hasattr(self, "search_page"):
            return
        page = self.search_page
        combo = getattr(page, "text_search_enhance", None)
        label = getattr(page, "text_search_enhance_label", None)
        if combo is None:
            return
        texts = getattr(self, "texts", {}) or {}
        from src.storage.config_store import get_text_search_enhance_enabled

        enabled = bool(get_text_search_enhance_enabled())
        combo.blockSignals(True)
        combo.clear()
        combo.addItem(
            texts.get("setting_text_search_enhance_enabled_option_off", "Off"),
            False,
        )
        combo.addItem(
            texts.get("setting_text_search_enhance_enabled_option_on", "On"),
            True,
        )
        restore = combo.findData(enabled)
        combo.setCurrentIndex(0 if restore < 0 else restore)
        combo.blockSignals(False)
        if label is not None:
            label.setText(
                texts.get(
                    "search_text_enhance_label",
                    texts.get("setting_text_search_enhance_enabled", ""),
                )
            )
        hint = texts.get(
            "search_text_enhance_hint",
            texts.get("setting_text_search_enhance_enabled_hint", ""),
        )
        if label is not None:
            label.setToolTip(hint)
        combo.setToolTip(hint)

    def _populate_result_grouping_combo(self) -> None:
        if not hasattr(self, "search_page"):
            return
        combo = getattr(self.search_page, "result_grouping", None)
        label = getattr(self.search_page, "result_grouping_label", None)
        if combo is None:
            return
        texts = getattr(self, "texts", {}) or {}
        from src.app.config import load_config

        config = load_config()
        enabled = bool(config.get("search_result_grouping_enabled", True))
        sensitivity = str(config.get("search_result_grouping_sensitivity") or "standard").strip().lower()
        current = "off" if not enabled else sensitivity if sensitivity in {"loose", "standard", "strict"} else "standard"
        combo.blockSignals(True)
        combo.clear()
        combo.addItem(texts.get("search_result_grouping_off", "Off"), "off")
        combo.addItem(texts.get("search_result_grouping_loose", "Loose"), "loose")
        combo.addItem(texts.get("search_result_grouping_standard", "Standard"), "standard")
        combo.addItem(texts.get("search_result_grouping_strict", "Strict"), "strict")
        restore = combo.findData(current)
        combo.setCurrentIndex(2 if restore < 0 else restore)
        combo.blockSignals(False)
        hint = str(texts.get("search_result_grouping_hint") or "")
        combo.setToolTip(hint)
        if label is not None:
            label.setText(texts.get("search_result_grouping_label", "聚组"))
            label.setToolTip(hint)

    def _set_text_search_enhance_ui(self, enabled: bool) -> None:
        if not hasattr(self, "search_page"):
            return
        combo = getattr(self.search_page, "text_search_enhance", None)
        if combo is None:
            return
        if combo.count() <= 0:
            self._populate_text_search_enhance_combo()
        combo.blockSignals(True)
        index = combo.findData(bool(enabled))
        if index >= 0:
            combo.setCurrentIndex(index)
        combo.blockSignals(False)

    def _populate_image_search_mode_combo(self) -> None:
        if not hasattr(self, "search_page"):
            return
        page = self.search_page
        texts = getattr(self, "texts", {}) or {}
        current_mode = page.image_search_mode.currentData()
        page.image_search_mode.blockSignals(True)
        page.image_search_mode.clear()
        labels = {
            "chunk": texts.get("search_image_mode_chunk", texts.get("setting_search_mode_chunk", "Chunk")),
            "frame": texts.get("search_image_mode_frame", texts.get("setting_search_mode_frame", "Frame")),
            "video_discovery": texts.get("search_image_mode_video_discovery", texts.get("search_video_discovery_label", "Best per video")),
            "precise": texts.get("search_image_mode_precise", texts.get("search_precision_label", "Deep search")),
        }
        for mode in self.IMAGE_SEARCH_MODES:
            page.image_search_mode.addItem(labels[mode], mode)
            tip_key = f"search_image_mode_{mode}_tip"
            tip = texts.get(tip_key, "")
            if tip:
                item_index = page.image_search_mode.count() - 1
                page.image_search_mode.setItemData(item_index, tip, Qt.ItemDataRole.ToolTipRole)
        normalized = str(current_mode or "frame").strip().lower()
        if normalized not in self.IMAGE_SEARCH_MODES:
            normalized = "frame"
        target_index = page.image_search_mode.findData(normalized)
        if target_index >= 0:
            page.image_search_mode.setCurrentIndex(target_index)
        page.image_search_mode.blockSignals(False)

    def _populate_dialogue_search_mode_combo(self) -> None:
        if not hasattr(self, "search_page"):
            return
        page = self.search_page
        combo = getattr(page, "dialogue_search_mode", None)
        if combo is None:
            return
        texts = getattr(self, "texts", {}) or {}
        current_mode = str(combo.currentData() or "").strip().lower()
        combo.blockSignals(True)
        combo.clear()
        combo.addItem(texts.get("search_dialogue_match_exact", "Exact"), "exact")
        combo.addItem(texts.get("search_dialogue_match_fuzzy", "Fuzzy"), "fuzzy")
        # Prefer preserved selection; migrate legacy "segment" → exact.
        if current_mode in {"fuzzy", "tolerant", "approx"}:
            target = "fuzzy"
        else:
            target = "exact"
        target_index = combo.findData(target)
        if target_index >= 0:
            combo.setCurrentIndex(target_index)
        else:
            combo.setCurrentIndex(0)
        combo.blockSignals(False)
        cluster = getattr(page, "dialogue_search_mode_cluster", None)
        if cluster is not None:
            cluster.setVisible(True)
        label = getattr(page, "dialogue_search_mode_label", None)
        if label is not None:
            label.setText(texts.get("search_dialogue_match_label", "Match mode"))

    def _dialogue_match_mode_from_ui(self) -> str:
        if not hasattr(self, "search_page"):
            return "exact"
        combo = getattr(self.search_page, "dialogue_search_mode", None)
        if combo is None:
            return "exact"
        mode = str(combo.currentData() or "exact").strip().lower()
        if mode in {"fuzzy", "tolerant", "approx"}:
            return "fuzzy"
        return "exact"

    def _refresh_search_panel_state(self, *, refresh_scope: bool = True) -> None:
        if not hasattr(self, "search_page"):
            return

        if refresh_scope:
            self._refresh_search_scope_ui()
        if hasattr(self, "refresh_skip_edges_summary"):
            self.refresh_skip_edges_summary()

        page = self.search_page
        texts = getattr(self, "texts", {}) or {}
        tabs = getattr(page, "search_query_tabs", None)
        active_tab = self._search_active_tab()
        if tabs is not None:
            tab_labels = (
                ("search_tab_image", "Image", ""),
                ("search_tab_text", "Text", ""),
                ("search_tab_compose", "Compose", ""),
                ("search_tab_gallery", "Pictures", "search_tab_gallery_tip"),
                ("search_tab_dialogue", "Subs", "search_tab_dialogue_tip"),
                ("search_tab_tags", "Tags", "search_tab_tags"),
            )
            for index, (key, fallback, tip_key) in enumerate(tab_labels):
                if tabs.count() <= index:
                    break
                tabs.setTabText(index, texts.get(key, fallback))
                tip = texts.get(tip_key, "") if tip_key else ""
                tabs.setTabToolTip(index, tip or tabs.tabText(index))
            bar = tabs.tabBar()
            if bar is not None:
                bar.setUsesScrollButtons(False)
                bar.setExpanding(False)
        compose_form = getattr(page.search_panel, "compose_form", None)
        if compose_form is not None:
            compose_form.set_texts(texts)
        gallery_form = getattr(page.search_panel, "gallery_form", None)
        if gallery_form is not None:
            gallery_form.set_texts(texts)
            gallery_form.input_description.setPlaceholderText(
                texts.get(
                    "search_tab_gallery_placeholder",
                    texts.get("gallery_query_placeholder", ""),
                )
            )
        board = getattr(page, "gallery_board", None)
        if board is not None:
            board.set_texts(texts)
        gallery_results = getattr(page, "gallery_results", None)
        if gallery_results is not None and not gallery_results.grid.count():
            gallery_results.set_empty_message(texts.get("gallery_results_empty", ""))
        if hasattr(page, "set_gallery_results_active"):
            page.set_gallery_results_active(active_tab == self.SEARCH_TAB_GALLERY)
        if active_tab == self.SEARCH_TAB_GALLERY:
            page.results_title.setText(
                texts.get("search_gallery_results_title", texts.get("results_panel", ""))
            )
        elif texts.get("results_panel"):
            page.results_title.setText(texts.get("results_panel", ""))

        btn_save_preset = getattr(page.search_panel, "btn_save_preset", None)
        if btn_save_preset is not None:
            btn_save_preset.setText(texts.get("search_compose_save_preset", "Save preset"))
            btn_save_preset.setVisible(active_tab == self.SEARCH_TAB_COMPOSE)
        sync_presets = getattr(page.search_panel, "_sync_compose_preset_row", None)
        if callable(sync_presets):
            sync_presets()
        if hasattr(page.search_panel, "show_score_kind"):
            page.search_panel.show_score_kind(self._active_search_score_kind())

        gallery_tab = active_tab == self.SEARCH_TAB_GALLERY
        mode_stack = getattr(page, "search_mode_options_stack", None)
        if mode_stack is not None:
            mode_stack.setVisible(not gallery_tab)
            if gallery_tab:
                mode_stack.setCurrentIndex(2)
            elif active_tab in {self.SEARCH_TAB_TEXT, self.SEARCH_TAB_COMPOSE}:
                # Compose only needs frame/chunk granularity (same control as text).
                mode_stack.setCurrentIndex(0)
            elif active_tab == self.SEARCH_TAB_IMAGE:
                mode_stack.setCurrentIndex(1)
            elif active_tab in {self.SEARCH_TAB_DIALOGUE, self.SEARCH_TAB_TAGS}:
                mode_stack.setCurrentIndex(3)
            else:
                mode_stack.setCurrentIndex(2)
        page.skip_edges_cluster.setVisible(not gallery_tab)
        page.result_grouping_cluster.setVisible(not gallery_tab)

        if active_tab in {self.SEARCH_TAB_TEXT, self.SEARCH_TAB_COMPOSE}:
            page.search_mode_label.setText(texts.get("setting_search_mode", ""))
            self._populate_text_search_mode_combo()
            hint = texts.get("search_text_mode_hint", texts.get("search_mode_hint", ""))
            page.search_mode_label.setToolTip(hint)
            page.search_mode.setToolTip(hint)
            enhance_combo = getattr(page, "text_search_enhance", None)
            enhance_label = getattr(page, "text_search_enhance_label", None)
            show_enhance = active_tab in {self.SEARCH_TAB_TEXT, self.SEARCH_TAB_COMPOSE}
            if enhance_combo is not None:
                enhance_combo.setVisible(show_enhance)
            if enhance_label is not None:
                enhance_label.setVisible(show_enhance)
            cluster = getattr(page, "text_granularity_cluster", None)
            panel = getattr(page, "search_panel", None)
            if cluster is not None and panel is not None:
                if hasattr(panel, "relayout_inline_fields"):
                    panel.relayout_inline_fields()
                else:
                    width = (
                        getattr(panel, "_text_options_width_with_enhance", None)
                        if show_enhance
                        else getattr(panel, "_text_options_width_mode_only", None)
                    )
                    if width:
                        cluster.setMinimumWidth(int(width))
            if show_enhance:
                self._populate_text_search_enhance_combo()
        self._populate_result_grouping_combo()

        if active_tab == self.SEARCH_TAB_IMAGE:
            page.image_search_mode_label.setText(texts.get("search_image_mode_label", texts.get("setting_search_mode", "")))
            self._populate_image_search_mode_combo()
            current_image_mode = str(page.image_search_mode.currentData() or "frame").strip().lower()
            hint = texts.get(
                f"search_image_mode_{current_image_mode}_tip",
                texts.get("search_image_mode_hint", ""),
            )
            page.image_search_mode_label.setToolTip(hint)
            page.image_search_mode.setToolTip(hint)

        if active_tab in {self.SEARCH_TAB_DIALOGUE, self.SEARCH_TAB_TAGS}:
            self._populate_dialogue_search_mode_combo()
            dialogue_mode = getattr(page, "dialogue_search_mode", None)
            mode = self._dialogue_match_mode_from_ui()
            if active_tab == self.SEARCH_TAB_TAGS:
                hint_key = (
                    "search_tags_match_fuzzy_hint"
                    if mode == "fuzzy"
                    else "search_tags_match_exact_hint"
                )
                tip = texts.get(hint_key, texts.get("search_tags_mode_hint", ""))
                label_text = texts.get(
                    "search_tags_match_label",
                    texts.get("search_dialogue_match_label", "Match mode"),
                )
            else:
                hint_key = (
                    "search_dialogue_match_fuzzy_hint"
                    if mode == "fuzzy"
                    else "search_dialogue_match_exact_hint"
                )
                tip = texts.get(
                    hint_key,
                    texts.get("search_dialogue_match_segment_hint", ""),
                )
                label_text = texts.get("search_dialogue_match_label", "Match mode")
            if dialogue_mode is not None:
                dialogue_mode.setToolTip(tip)
            label = getattr(page, "dialogue_search_mode_label", None)
            if label is not None:
                label.setText(label_text)
                label.setToolTip(tip)

        dialogue_hint = getattr(page, "lbl_dialogue_hint", None)
        if dialogue_hint is not None:
            dialogue_hint.setText(self._dialogue_search_hint_text(texts))
            dialogue_hint.setVisible(active_tab == self.SEARCH_TAB_DIALOGUE)

        tags_hint = getattr(page, "lbl_tags_hint", None)
        if tags_hint is not None:
            tags_hint.setText(self._tags_search_hint_text(texts))
            tags_hint.setVisible(active_tab == self.SEARCH_TAB_TAGS)
        tags_form = getattr(getattr(page, "search_panel", None), "tags_form", None)
        if tags_form is not None:
            tags_form.set_placeholder(
                texts.get("search_tags_placeholder", "Filter tags, or pick from suggestions…")
            )
            tags_form.set_nav_tooltips(
                texts.get("search_tags_scroll_prev", "Previous tag"),
                texts.get("search_tags_scroll_next", "Next tag"),
            )

        panel = getattr(page, "search_panel", None)
        if panel is not None and hasattr(panel, "relayout_inline_fields"):
            panel.relayout_inline_fields()

        self._refresh_search_model_display()
        self._refresh_search_filter_summary()

    def _active_search_score_kind(self) -> str | None:
        """Same rules as the search itself. Do not keep a second copy here."""
        from src.storage.config_store import resolve_search_score_kind

        active = self._search_active_tab()
        if active == self.SEARCH_TAB_TAGS:
            return resolve_search_score_kind(search_kind="tags")
        if active == self.SEARCH_TAB_DIALOGUE:
            return resolve_search_score_kind(
                search_kind="dialogue",
                search_mode=self._dialogue_match_mode_from_ui(),
            )
        if active in {self.SEARCH_TAB_COMPOSE, self.SEARCH_TAB_GALLERY}:
            return resolve_search_score_kind(search_kind="compose")
        if active == self.SEARCH_TAB_TEXT:
            return resolve_search_score_kind(is_text=True)
        image_mode = self._image_search_mode_from_ui()
        return resolve_search_score_kind(
            is_text=False,
            search_mode="chunk" if image_mode == "chunk" else "frame",
        )

    def _load_search_score_thresholds(self) -> None:
        from src.storage.config_store import get_search_min_score

        panel = getattr(getattr(self, "search_page", None), "search_panel", None)
        if panel is None or not hasattr(panel, "set_score_thresholds"):
            return
        kinds = tuple(getattr(panel, "_score_values", {}) or {})
        panel.set_score_thresholds(**{kind: get_search_min_score(kind=kind) for kind in kinds})

    def _slider_search_min_score(self) -> float | None:
        """Use the number on the slider, including 0%. Do not keep searching the last saved file."""
        panel = getattr(getattr(self, "search_page", None), "search_panel", None)
        kind = self._active_search_score_kind()
        if panel is None or not kind or not hasattr(panel, "score_threshold"):
            return None
        self._save_search_score_threshold(kind)
        return float(panel.score_threshold(kind))

    def _on_search_score_threshold_changed(self, _value: int) -> None:
        panel = getattr(getattr(self, "search_page", None), "search_panel", None)
        slider = getattr(panel, "score_input", None) if panel is not None else None
        if slider is not None and slider.isSliderDown():
            return
        kind = getattr(panel, "_score_kind", None) if panel is not None else None
        if kind:
            self._save_search_score_threshold(kind)
            self._schedule_score_slider_research(panel.score_threshold(kind))

    def _save_search_score_threshold(self, kind: str) -> None:
        from src.app.config import load_config, save_config

        panel = getattr(getattr(self, "search_page", None), "search_panel", None)
        if panel is None:
            return
        from src.storage.config_store import search_min_score_config_key

        key = search_min_score_config_key(kind)
        if key is None:
            return
        config = load_config()
        config[key] = panel.score_threshold(kind)
        save_config(config)
        self._refresh_search_filter_summary()

    def _schedule_score_slider_research(self, min_score: float) -> None:
        """The open result list was filtered already. Search again after the slider settles."""
        self._pending_score_research = float(min_score)
        timer = getattr(self, "_score_research_timer", None)
        if timer is None:
            from PySide6.QtCore import QTimer

            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(self._rerun_search_for_score_slider)
            self._score_research_timer = timer
        timer.start(300)

    def _rerun_search_for_score_slider(self) -> None:
        controller = getattr(self, "search_controller", None)
        if controller is None or not hasattr(controller, "restart_with_min_score"):
            return
        score = getattr(self, "_pending_score_research", None)
        if score is None:
            return
        controller.restart_with_min_score(score)

    def _refresh_search_filter_summary(self) -> None:
        page = getattr(self, "search_page", None)
        panel = getattr(page, "search_panel", None) if page is not None else None
        if panel is None or not hasattr(panel, "set_filter_summary"):
            return
        texts = getattr(self, "texts", {}) or {}
        parts: list[str] = []
        active = self._search_active_tab()
        gallery_tab = active == self.SEARCH_TAB_GALLERY
        try:
            scope_is_default = self._search_scope_is_global()
        except Exception:
            scope_is_default = True
        if gallery_tab:
            scope_is_default = True
        if not scope_is_default:
            scope = str(page.search_scope_select.toolTip() or "").splitlines()
            scope_text = scope[0].strip() if scope else ""
            if not scope_text:
                scope_text = page.search_scope_select.currentText().strip()
            if scope_text:
                parts.append(scope_text)
        if not gallery_tab:
            skip = page.btn_skip_edges.currentText().strip()
            skip_defaults = {
                str(texts.get("search_skip_edges_off") or "").strip(),
                str(texts.get("setting_skip_edges_empty") or "").strip(),
            }
            if skip and skip not in skip_defaults:
                parts.append(skip)
        if active in {self.SEARCH_TAB_TEXT, self.SEARCH_TAB_COMPOSE}:
            if self._text_search_mode_from_ui() != "chunk":
                mode = page.search_mode.currentText().strip()
                if mode:
                    parts.append(mode)
            enhance = getattr(page, "text_search_enhance", None)
            if enhance is not None and bool(enhance.currentData()):
                label = str(texts.get("search_text_enhance_label") or "").strip()
                if label:
                    parts.append(label)
        elif active == self.SEARCH_TAB_IMAGE:
            if self._image_search_mode_from_ui() != "frame":
                mode = page.image_search_mode.currentText().strip()
                if mode:
                    parts.append(mode)
        elif active in {self.SEARCH_TAB_DIALOGUE, self.SEARCH_TAB_TAGS}:
            if self._dialogue_match_mode_from_ui() != "exact":
                combo = getattr(page, "dialogue_search_mode", None)
                mode = combo.currentText().strip() if combo is not None else ""
                if mode:
                    parts.append(mode)
        if not gallery_tab:
            grouping = getattr(page, "result_grouping", None)
            grouping_choice = str(grouping.currentData() or "") if grouping is not None else ""
            if grouping_choice == "off":
                parts.append(str(texts.get("search_result_grouping_off_summary") or "聚组关"))
            elif grouping_choice in {"loose", "strict"}:
                label = grouping.currentText().strip() if grouping is not None else ""
                if label:
                    parts.append(label)
        score_kind = self._active_search_score_kind()
        if score_kind is not None:
            from src.app.config import DEFAULT_CONFIG
            from src.storage.config_store import search_min_score_config_key

            key = search_min_score_config_key(score_kind)
            if key is None:
                panel.set_filter_summary(" · ".join(parts))
                return
            percent = int(round(panel.score_threshold(score_kind) * 100))
            default_percent = int(round(float(DEFAULT_CONFIG[key]) * 100))
            if percent != default_percent:
                label = panel.score_label.text().strip()
                parts.append(f"{label} {percent}%" if label else f"{percent}%")
        panel.set_filter_summary(" · ".join(parts))

    def _dialogue_search_hint_text(self, texts) -> str:
        mode = self._dialogue_match_mode_from_ui()
        if mode == "fuzzy":
            fallback = texts.get(
                "search_dialogue_match_fuzzy_hint",
                "Fuzzy match: complete query spans first, then single-char hit rate.",
            )
            ready_key = "search_dialogue_match_fuzzy_hint_ready"
        else:
            fallback = texts.get(
                "search_dialogue_match_exact_hint",
                texts.get(
                    "search_dialogue_match_segment_hint",
                    "Exact substring match on OCR subtitle text.",
                ),
            )
            ready_key = "search_dialogue_match_exact_hint_ready"
        try:
            import time

            from src.storage.lance_dialogue_search import get_dialogue_index_stats

            # Typing/tab switches must not re-walk all transcript files.
            now = time.monotonic()
            cached = getattr(self, "_dialogue_stats_cache", None)
            if cached and (now - float(cached.get("at", 0.0))) < 30.0:
                indexed = int(cached.get("indexed") or 0)
            else:
                stats = get_dialogue_index_stats()
                indexed = int(stats.get("dialogue_indexed_videos") or 0)
                self._dialogue_stats_cache = {"at": now, "indexed": indexed}
            if indexed > 0:
                return texts.get(ready_key, fallback).format(count=indexed)
        except Exception as exc:
            from src.app.logging_utils import note_swallowed

            note_swallowed(exc, "ui/windows/gui_search_panel_state.py:557")
            pass
        return fallback

    def _tags_search_hint_text(self, texts) -> str:
        mode = self._dialogue_match_mode_from_ui()
        if mode == "fuzzy":
            fallback = texts.get(
                "search_tags_match_fuzzy_hint",
                "Fuzzy match on VLM tags. Generate tags on the Understanding page first.",
            )
            ready_key = "search_tags_match_fuzzy_hint_ready"
        else:
            fallback = texts.get(
                "search_tags_match_exact_hint",
                texts.get(
                    "search_tags_mode_hint",
                    "Exact substring match on VLM tags. Generate tags on the Understanding page first.",
                ),
            )
            ready_key = "search_tags_match_exact_hint_ready"
        try:
            import time

            from src.storage.evidence_tags_store import get_tag_index_stats

            now = time.monotonic()
            cached = getattr(self, "_tags_stats_cache", None)
            if cached and (now - float(cached.get("at", 0.0))) < 30.0:
                indexed = int(cached.get("indexed") or 0)
            else:
                stats = get_tag_index_stats()
                indexed = int(stats.get("tag_indexed_videos") or 0)
                self._tags_stats_cache = {"at": now, "indexed": indexed}
            if indexed > 0:
                # Keep one short status line; interaction tips live in the placeholder.
                return texts.get(ready_key, fallback).format(count=indexed)
        except Exception as exc:
            from src.app.logging_utils import note_swallowed

            note_swallowed(exc, "ui/windows/gui_search_panel_state.py:594")
            pass
        return fallback

    def _refresh_search_model_display(self) -> None:
        if not hasattr(self, "search_page"):
            return
        texts = getattr(self, "texts", {}) or {}
        page = self.search_page
        active_tab = self._search_active_tab()
        try:
            from src.app.config import load_config
            from src.services.model_profile_display import (
                format_active_model_search_label,
                format_text_search_model_hint,
            )

            # Keep stable text for layout; hide only when the query bar is folded.
            panel = getattr(page, "search_panel", None)
            collapsed = bool(getattr(panel, "_query_collapsed", False))
            page.lbl_active_model.setVisible(not collapsed)
            config = load_config()
            self._sync_cloud_embedding_badge(texts, config=config)
            if active_tab == self.SEARCH_TAB_DIALOGUE:
                page.lbl_active_model.setText(
                    texts.get(
                        "search_dialogue_runtime_label",
                        "Subtitle search (global library, no CLIP required)",
                    )
                )
                page.lbl_text_model_hint.setVisible(False)
                return
            if active_tab == self.SEARCH_TAB_TAGS:
                page.lbl_active_model.setText(
                    texts.get(
                        "search_tags_runtime_label",
                        "Tag search (VLM tags projection, no CLIP required)",
                    )
                )
                page.lbl_text_model_hint.setVisible(False)
                return

            model_label = format_active_model_search_label(config)
            page.lbl_active_model.setText(
                texts.get("search_active_model", "Active model: {model}").format(model=model_label)
            )
            hint = format_text_search_model_hint(texts, config=config)
            page.lbl_text_model_hint.setText(hint)
            page.lbl_text_model_hint.setVisible(bool(hint) and active_tab == self.SEARCH_TAB_TEXT)
        except Exception as exc:
            from src.app.logging_utils import note_swallowed

            note_swallowed(exc, "ui/windows/gui_search_panel_state.py:_refresh_search_model_display")
            if active_tab == self.SEARCH_TAB_DIALOGUE:
                page.lbl_active_model.setText(
                    texts.get(
                        "search_dialogue_runtime_label",
                        "Subtitle search (global library, no CLIP required)",
                    )
                )
            elif active_tab == self.SEARCH_TAB_TAGS:
                page.lbl_active_model.setText(
                    texts.get(
                        "search_tags_runtime_label",
                        "Tag search (VLM tags projection, no CLIP required)",
                    )
                )
            else:
                page.lbl_active_model.setText("")
            panel = getattr(page, "search_panel", None)
            collapsed = bool(getattr(panel, "_query_collapsed", False))
            page.lbl_active_model.setVisible(not collapsed)
            page.lbl_text_model_hint.setVisible(False)
            self._sync_cloud_embedding_badge(texts, config=None)

    def _sync_cloud_embedding_badge(self, texts, config=None) -> None:
        badge = getattr(getattr(self, "search_page", None), "lbl_cloud_embedding", None)
        if badge is None:
            return
        provider = ""
        if config is not None:
            from src.storage.config_store import get_active_model_profile

            provider = str(get_active_model_profile(config=config).get("provider") or "").strip()
        visible = provider == "qwen3_vl_embedding_cloud"
        badge.setText(texts.get("search_cloud_embedding_badge", "云嵌入"))
        badge.setToolTip(texts.get("search_cloud_embedding_badge_tip", ""))
        badge.setProperty("state", "warn" if visible else "neutral")
        badge.setVisible(visible)
        from ui.widgets.styles import repolish_widget

        repolish_widget(badge)

    def _refresh_search_precision_controls(self) -> None:
        self._refresh_search_panel_state()

    def _on_search_mode_changed(self) -> None:
        self._save_search_mode()
        self._refresh_search_panel_state()
        controller = getattr(self, "search_controller", None)
        if controller is not None and hasattr(controller, "_sync_condition_bar"):
            controller._sync_condition_bar()

    def _on_text_search_enhance_changed(self) -> None:
        self._save_text_search_enhance()
        self._refresh_search_panel_state()
        controller = getattr(self, "search_controller", None)
        if controller is not None and hasattr(controller, "_sync_condition_bar"):
            controller._sync_condition_bar()

    def _on_image_search_mode_changed(self) -> None:
        self._save_image_search_mode()
        self._refresh_search_panel_state()

    def _on_dialogue_search_mode_changed(self) -> None:
        self._refresh_search_panel_state()

    def _ensure_tag_suggest_timer(self):
        timer = getattr(self, "_tag_suggest_timer", None)
        if timer is not None:
            return timer
        from PySide6.QtCore import QTimer

        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.setInterval(140)
        timer.timeout.connect(self._refresh_tag_suggestions)
        self._tag_suggest_timer = timer
        return timer

    def _on_tags_query_changed(self, *_args) -> None:
        # Typing only refreshes the suggestion list. Rebuilding the whole
        # search bar on each character closed the popup and did extra work.
        if self._search_active_tab() != self.SEARCH_TAB_TAGS:
            return
        self._ensure_tag_suggest_timer().start()

    def _on_tag_selection_changed(self) -> None:
        if self._search_active_tab() != self.SEARCH_TAB_TAGS:
            return
        # Chips only change the query; search runs via 搜索 / Enter.
        self._ensure_tag_suggest_timer().start()

    def _on_tag_search_activate(self) -> None:
        if not hasattr(self, "_run_tag_search"):
            return
        panel = getattr(getattr(self, "search_page", None), "search_panel", None)
        if panel is None:
            return
        terms = panel.tag_search_terms() if hasattr(panel, "tag_search_terms") else []
        if not terms:
            self.search_page.lbl_status.setText(
                self.texts.get("search_empty_tags", self.texts.get("empty_query", ""))
            )
            return
        self._run_tag_search(required_tags=terms, sync_ui=False)

    def _refresh_tag_suggestions(self) -> None:
        if not hasattr(self, "search_page"):
            return
        if self._search_active_tab() != self.SEARCH_TAB_TAGS:
            return
        panel = self.search_page.search_panel
        form = getattr(panel, "tags_form", None)
        query = form.filter_text() if form is not None else panel.tags_query()
        exclude = form.selected_tags() if form is not None else []
        try:
            from src.storage.evidence_tags_store import suggest_tags

            # Selected chips: only suggest tags that still co-occur on AND-matching chunks.
            tags = suggest_tags(
                query,
                limit=48,
                exclude_tags=exclude,
                required_tags=exclude or None,
            )
        except Exception as exc:
            from src.app.logging_utils import note_swallowed

            note_swallowed(exc, "ui/windows/gui_search_panel_state.py:738")
            tags = []
        panel.show_tag_suggestions(tags)

    def _hide_tag_suggestions(self) -> None:
        # Kept for callers (e.g. understanding page); inline list is refreshed, not hidden.
        if self._search_active_tab() == self.SEARCH_TAB_TAGS:
            self._refresh_tag_suggestions()

    def _on_tag_suggest_chosen(self, tag: str) -> None:
        # Chip add + activate_search already fire from TagSearchForm.
        _ = tag

    def _on_search_query_tab_changed(self, _index: int = 0) -> None:
        self._refresh_search_panel_state()
        if self._search_active_tab() == self.SEARCH_TAB_TAGS:
            self._ensure_tag_suggest_timer().start()
        if hasattr(self, "_refresh_search_scope_ui"):
            self._refresh_search_scope_ui(force_entries=True)
        controller = getattr(self, "image_gallery_controller", None)
        if self._search_active_tab() == self.SEARCH_TAB_GALLERY:
            page = getattr(self, "search_page", None)
            stack = getattr(page, "browse_stack", None) if page is not None else None
            slot = getattr(page, "results_slot", None) if page is not None else None
            if stack is not None and slot is not None and stack.currentWidget() is not slot:
                stack.setCurrentWidget(slot)
            preview = getattr(self, "preview_controller", None)
            if preview is not None:
                preview.stop_preview()
        elif controller is not None:
            controller.clear_still()

    def open_compose_search_tab(self) -> None:
        self.switch_page("search")
        self._set_search_query_tab(self.SEARCH_TAB_COMPOSE)
        self._refresh_search_panel_state()

    def _init_search_presets_ui(self):
        bar = getattr(self.search_page, "search_presets_bar", None)
        if bar is None:
            return
        bar.preset_clicked.connect(self.run_search_preset)
        btn_manage = getattr(self.search_page, "btn_manage_presets", None)
        if btn_manage is not None:
            btn_manage.clicked.connect(self.open_search_preset_manager)

    def refresh_search_presets_ui(self):
        bar = getattr(self.search_page, "search_presets_bar", None)
        if bar is None:
            return
        bar.set_texts(self.texts)
        bar.set_presets(list_presets())
        btn_manage = getattr(self.search_page, "btn_manage_presets", None)
        if btn_manage is not None:
            btn_manage.setText(self.texts.get("search_presets_manage", "Manage presets"))

    def build_search_preset_draft(self) -> tuple[dict, dict]:
        if self._search_active_tab() == self.SEARCH_TAB_COMPOSE:
            return self.search_page.search_panel.compose_form.to_draft(), {}

        text_query = self.search_page.search_panel.text_query()
        image_path = str(getattr(self, "current_img_path", "") or "").strip()
        default_name = text_query[:24] if text_query else self.texts.get("search_presets_default_image_name", "Preset")
        if not default_name:
            default_name = self.texts.get("search_presets_save_prompt", "Preset")

        return (
            {
                "name": default_name,
                "query": text_query,
                "source_image_paths": [image_path] if image_path else [],
            },
            {},
        )

    def apply_search_preset_to_ui(self, preset):
        preset = dict(preset or {})
        self._set_search_query_tab(self.SEARCH_TAB_COMPOSE)
        self.current_img_path = None
        self.search_page.img_label.clear()
        self.search_page.search_panel.compose_form.load_preset(preset)
        self._refresh_search_panel_state()

    def run_search_preset(self, preset_id: str):
        if not self._ensure_startup_migration_idle("feature_search"):
            return
        if not self.check_runtime_resources():
            self.search_page.lbl_status.setText(self.texts["model_features_disabled"])
            return
        if not self._validate_search_scope():
            self.search_page.lbl_status.setText(self.texts.get("search_scope_none_selected", ""))
            return
        if self.search_controller.is_search_running():
            self.search_page.lbl_status.setText(self.texts.get("search_busy", self.texts["searching"]))
            return
        self.switch_page("search")
        self.search_controller.start_preset_search(preset_id)

    def open_search_preset_manager(self):
        if not self.check_runtime_resources():
            self.search_page.lbl_status.setText(self.texts["model_features_disabled"])
            return
        from ui.dialogs.search_preset_dialog import SearchPresetManageDialog

        dialog = SearchPresetManageDialog(self, language=self.language, is_dark=self.is_dark_mode)
        dialog.exec()
        self.refresh_search_presets_ui()

    def _on_results_view_mode_clicked(self, button_id: int) -> None:
        mode = "grid" if int(button_id) == 1 else "table"
        self._set_results_view_mode(mode, persist=True, rerender=True)

    def _apply_results_view_mode_from_config(self) -> None:
        from src.app.config import load_config

        mode = str(load_config().get("search_results_view_mode") or "grid").strip().lower()
        self._set_results_view_mode(mode, persist=False, rerender=False)

    def _set_results_view_mode(self, mode: str, *, persist: bool = True, rerender: bool = True) -> None:
        from src.app.config import load_config, save_config
        from ui.widgets.result_view import VIEW_GRID, VIEW_TABLE

        next_mode = VIEW_GRID if str(mode or "").strip().lower() == VIEW_GRID else VIEW_TABLE
        page = self.search_page
        page.result_view.set_view_mode(next_mode, emit=False)
        page.btn_results_view_table.setChecked(next_mode == VIEW_TABLE)
        page.btn_results_view_grid.setChecked(next_mode == VIEW_GRID)
        if persist:
            config = load_config()
            if str(config.get("search_results_view_mode") or "") != next_mode:
                config["search_results_view_mode"] = next_mode
                save_config(config)
        if rerender and getattr(self.search_controller, "_source_hits", None):
            self.search_controller.rebuild_grouped_results(pin_top=False)
        elif rerender and getattr(self.search_controller, "_all_results", None):
            self.search_controller._render_current_page()

    def _save_config_field(self, key: str, value) -> None:
        from src.app.config import load_config, save_config

        config = load_config()
        if config.get(key) == value:
            return
        config[key] = value
        save_config(config)

    def _apply_search_chrome_from_config(self) -> None:
        from src.app.config import load_config

        config = load_config()
        page = self.search_page
        page.set_search_collapsed(bool(config.get("search_query_collapsed")), emit=False)
        page.set_preview_collapsed(bool(config.get("search_preview_collapsed")), emit=False)
        page.set_results_display_scale(
            config.get("search_results_display_scale", 100),
            emit=False,
            snap=True,
        )
        if page.preview_collapsed:
            QTimer.singleShot(0, self._sync_docked_native_surfaces)

    def _on_search_card_collapsed(self, collapsed: bool) -> None:
        self._save_config_field("search_query_collapsed", bool(collapsed))

    def _on_preview_card_collapsed(self, collapsed: bool) -> None:
        self._save_config_field("search_preview_collapsed", bool(collapsed))
        self._sync_docked_native_surfaces()
        if not collapsed:
            from ui.windows.gui_sidebar import adopt_search_preview_width

            adopt_search_preview_width(self)

    def _on_results_display_scale_settled(self, percent: int) -> None:
        from ui.widgets.result_grid import clamp_result_scale_percent

        percent = clamp_result_scale_percent(percent, snap=True)
        self.search_page.set_results_display_scale(percent, emit=False, snap=True)
        self._save_config_field("search_results_display_scale", percent)
        controller = getattr(self, "search_controller", None)
        ensure = getattr(controller, "_ensure_visible_thumbnails", None)
        if callable(ensure):
            ensure()
