"""Understanding page copy."""


class UnderstandingTextsMixin:
    def apply_understanding_texts(self, t):
        self.understanding_page.header.title.setText(t["understanding_page_title"])
        self.understanding_page.header.set_badge(
            t.get("understanding_page_badge", "Beta"),
            visible=True,
        )
        self.understanding_page.header.badge.setToolTip(
            t.get(
                "understanding_page_badge_tip",
                "Test feature: APIs and storage may still change.",
            )
        )
        desc_key = (
            "understanding_page_desc_motion"
            if getattr(self.understanding_page, "_include_motion_steps", False)
            else "understanding_page_desc"
        )
        self.understanding_page.header.title.setToolTip(t.get(desc_key, ""))
        self.understanding_page.header.subtitle.clear()
        self.understanding_page.header.subtitle.setVisible(False)
        self.understanding_page.workspace_title.setText(t["understanding_workspace_title"])
        if hasattr(self.understanding_page, "apply_wizard_texts"):
            self.understanding_page.apply_wizard_texts(t)
        if hasattr(self.understanding_page, "select_hint"):
            select_tip = t.get(
                "understanding_step_select_hint_motion",
                t.get("understanding_step_select_hint", ""),
            )
            self.understanding_page.select_hint.setText(select_tip)
            self.understanding_page.workspace_title.setToolTip(select_tip)
        if hasattr(self.understanding_page, "generate_title"):
            self.understanding_page.generate_title.setText(
                t.get("understanding_step_generate_title_motion", "3. Visual understanding")
            )
        if hasattr(self.understanding_page, "export_title"):
            self.understanding_page.export_title.setText(
                t.get("understanding_step_export_title_motion", "4. Edit plan")
            )
        if hasattr(self.understanding_page, "export_hint"):
            export_tip = t.get(
                "understanding_step_export_hint_motion",
                t.get("understanding_step_export_hint", ""),
            )
            self.understanding_page.export_hint.setText(export_tip)
            if hasattr(self.understanding_page, "export_title"):
                self.understanding_page.export_title.setToolTip(export_tip)
        if hasattr(self.understanding_page, "dialogue_title"):
            self.understanding_page.dialogue_title.setText(
                t.get("understanding_step_dialogue_title_motion", "2. Extract lines")
            )
        if hasattr(self.understanding_page, "dialogue_hint"):
            dialogue_tip = t.get("understanding_step_dialogue_hint", "")
            self.understanding_page.dialogue_hint.setText(dialogue_tip)
            if hasattr(self.understanding_page, "dialogue_title"):
                self.understanding_page.dialogue_title.setToolTip(dialogue_tip)
        if hasattr(self.understanding_page, "btn_open_subtitle_library"):
            self.understanding_page.btn_open_subtitle_library.setText(
                t.get("understanding_step_dialogue_open", "Extract subtitles")
            )
        if hasattr(self.understanding_page, "btn_dialogue_mode_ocr"):
            self.understanding_page.btn_dialogue_mode_ocr.setText(
                t.get("understanding_dialogue_mode_ocr", "Hard subs")
            )
            self.understanding_page.btn_dialogue_mode_ocr.setToolTip(
                t.get(
                    "understanding_dialogue_mode_ocr_tip",
                    "Read burned-in subtitles with local RapidOCR.",
                )
            )
        if hasattr(self.understanding_page, "btn_dialogue_mode_asr"):
            self.understanding_page.btn_dialogue_mode_asr.setText(
                t.get("understanding_dialogue_mode_asr", "No subs")
            )
            self.understanding_page.btn_dialogue_mode_asr.setToolTip(
                t.get(
                    "understanding_dialogue_mode_asr_tip",
                    "Use speech recognition when the picture has no subtitles.",
                )
            )
        if hasattr(self, "_sync_dialogue_extract_label"):
            self._sync_dialogue_extract_label()
        elif hasattr(self.understanding_page, "btn_extract_asr"):
            self.understanding_page.btn_extract_asr.setText(
                t.get("understanding_step_dialogue_extract_asr", "Extract")
            )
        if hasattr(self.understanding_page, "btn_reload_dialogue_from_library"):
            self.understanding_page.btn_reload_dialogue_from_library.setText(
                t.get("understanding_step_dialogue_from_library", "From library")
            )
            self.understanding_page.btn_reload_dialogue_from_library.setToolTip(
                t.get(
                    "understanding_step_dialogue_from_library_tip",
                    "Replace this page’s dialogue with cues from the subtitle library (e.g. after importing a cleaned SRT).",
                )
            )
        if hasattr(self.understanding_page, "btn_cluster_speakers"):
            self.understanding_page.btn_cluster_speakers.setText(
                t.get("understanding_step_dialogue_cluster", "Cluster")
            )
            self.understanding_page.btn_cluster_speakers.setToolTip(
                t.get(
                    "understanding_step_dialogue_cluster_tip",
                    "Fill empty Speaker cells from local CAM++ voice clusters. Manual names are kept.",
                )
            )
        if hasattr(self.understanding_page, "btn_rename_speakers"):
            self.understanding_page.btn_rename_speakers.setText(
                t.get("understanding_step_dialogue_rename", "Rename speakers")
            )
            self.understanding_page.btn_rename_speakers.setToolTip(
                t.get(
                    "understanding_step_dialogue_rename_tip",
                    "Rename every line that shares a speaker label, such as 声线1 → a character name.",
                )
            )
        if hasattr(self.understanding_page, "btn_reset_speakers"):
            self.understanding_page.btn_reset_speakers.setText(
                t.get("understanding_step_dialogue_reset_speakers", "Reset speakers")
            )
            self.understanding_page.btn_reset_speakers.setToolTip(
                t.get(
                    "understanding_step_dialogue_reset_speakers_tip",
                    "Clear every speaker label on this video (including manual names) so you can cluster again.",
                )
            )
        if hasattr(self.understanding_page, "btn_delete_selected_dialogue"):
            self.understanding_page.btn_delete_selected_dialogue.setText(
                t.get("understanding_step_dialogue_delete_selected", "Delete")
            )
            self.understanding_page.btn_delete_selected_dialogue.setToolTip(
                t.get(
                    "understanding_step_dialogue_delete_selected_tip",
                    "Delete the checked lines. Edits stay on this page.",
                )
            )
        if hasattr(self.understanding_page, "btn_export_dialogue_json"):
            self.understanding_page.btn_export_dialogue_json.setText(
                t.get("understanding_step_dialogue_export_json", "Export JSON")
            )
        if hasattr(self.understanding_page, "recap_prompt_label"):
            self.understanding_page.recap_prompt_label.setText(
                t.get("understanding_recap_prompt_label", "Recap prompts")
            )
        if hasattr(self.understanding_page, "recap_prompt_hint"):
            recap_prompt_tip = t.get("understanding_recap_prompt_hint", "")
            self.understanding_page.recap_prompt_hint.setText(recap_prompt_tip)
            if hasattr(self.understanding_page, "recap_prompt_label"):
                self.understanding_page.recap_prompt_label.setToolTip(recap_prompt_tip)
        if hasattr(self.understanding_page, "btn_reset_recap_prompt"):
            self.understanding_page.btn_reset_recap_prompt.setText(
                t.get("understanding_recap_prompt_reset", "Restore")
            )
        if hasattr(self.understanding_page, "recap_prompt_tabs"):
            tabs = self.understanding_page.recap_prompt_tabs
            tabs.setTabText(0, t.get("understanding_recap_prompt_tab_plan", "1. Plan"))
            tabs.setTabText(1, t.get("understanding_recap_prompt_tab_match", "2. Match"))
            tabs.setTabText(2, t.get("understanding_recap_prompt_tab_captions", "3. Captions"))
            if tabs.count() > 3:
                tabs.setTabText(3, t.get("understanding_recap_prompt_tab_polish", "4. Polish"))
        if hasattr(self.understanding_page, "recap_start_hint"):
            self.understanding_page.recap_start_hint.setText(
                t.get(
                    "understanding_recap_start_hint",
                    "One-click runs all three steps. The step buttons generate or redo that step only.",
                )
            )
        if hasattr(self, "_ensure_recap_prompt_default"):
            self._ensure_recap_prompt_default()
        if hasattr(self.understanding_page, "dialogue_table"):
            self.understanding_page.dialogue_table.apply_header_labels(t)
        if hasattr(self.understanding_page, "recap_review_title"):
            self.understanding_page.recap_review_title.setText(
                t.get("understanding_recap_review_title", "Recap review")
            )
        if hasattr(self.understanding_page, "recap_review_hint"):
            review_tip = t.get("understanding_recap_review_hint", "")
            self.understanding_page.recap_review_hint.setText(review_tip)
            if hasattr(self.understanding_page, "recap_review_title"):
                self.understanding_page.recap_review_title.setToolTip(review_tip)
        stretch_tip = t.get("understanding_stretch_handle_tip", "Drag to resize height")
        for attr in (
            "_dialogue_table_stretch",
            "_recap_review_stretch",
            "_chunk_caption_stretch",
            "_vlm_prompt_stretch",
            "_recap_prompt_stretch",
        ):
            handle = getattr(self.understanding_page, attr, None)
            if handle is not None and hasattr(handle, "set_tooltip_text"):
                handle.set_tooltip_text(stretch_tip)
        if hasattr(self.understanding_page, "btn_edit_recap_unit_vo"):
            self.understanding_page.btn_edit_recap_unit_vo.setText(
                t.get("understanding_recap_review_edit_action", "Edit VO")
            )
            self.understanding_page.btn_edit_recap_unit_vo.setToolTip(
                t.get("understanding_recap_review_edit_tip", "")
            )
        if hasattr(self.understanding_page, "btn_recap_shot_up"):
            self.understanding_page.btn_recap_shot_up.setText(
                t.get("understanding_recap_review_shot_up", "Move up")
            )
        if hasattr(self.understanding_page, "btn_recap_shot_down"):
            self.understanding_page.btn_recap_shot_down.setText(
                t.get("understanding_recap_review_shot_down", "Move down")
            )
        if hasattr(self.understanding_page, "btn_add_recap_shot"):
            self.understanding_page.btn_add_recap_shot.setText(
                t.get("understanding_recap_review_add_shot", "Add shot")
            )
            self.understanding_page.btn_add_recap_shot.setToolTip(
                t.get("understanding_recap_review_add_shot_tip", "")
            )
        if hasattr(self.understanding_page, "btn_delete_recap"):
            self.understanding_page.btn_delete_recap.setText(
                t.get("understanding_recap_review_delete_action", "Delete")
            )
            self.understanding_page.btn_delete_recap.setToolTip(
                t.get("understanding_recap_review_delete_tip", "")
            )
        if hasattr(self.understanding_page, "recap_review_tree"):
            headers = t.get(
                "understanding_recap_review_headers",
                ["Unit", "Recap", "Source", "VO / role"],
            )
            if isinstance(headers, (list, tuple)) and len(headers) >= 4:
                self.understanding_page.recap_review_tree.setHeaderLabels(
                    [str(headers[0]), str(headers[1]), str(headers[2]), str(headers[3])]
                )
        cfg = self._understanding_config_widgets()
        dialog = getattr(self, "understanding_services_dialog", None)
        if dialog is not None:
            dialog.apply_texts(t)
        cfg.label_vlm_provider_mode.setText(t["understanding_vlm_provider_mode_label"])
        cfg.input_vlm_provider_mode.setToolTip(t["understanding_vlm_provider_mode_hint"])
        current_vlm_mode = cfg.input_vlm_provider_mode.currentData()
        self._populate_vlm_provider_mode_options(current_vlm_mode or "local")
        cfg.label_vlm_provider_preset.setText(t["understanding_vlm_provider_preset_label"])
        cfg.input_vlm_provider_preset.setToolTip(t["understanding_vlm_provider_preset_hint"])
        current_vlm_preset = cfg.input_vlm_provider_preset.currentData()
        self._populate_vlm_provider_preset_options(current_vlm_mode or "local", current_vlm_preset or "lm_studio")
        self._sync_vlm_provider_ui()
        cfg.label_remote_vlm_base_url.setText(t["setting_remote_vlm_base_url"])
        cfg.input_remote_vlm_base_url.setToolTip(t["setting_remote_vlm_base_url_hint"])
        cfg.label_remote_vlm_api_key.setText(t["setting_remote_vlm_api_key"])
        cfg.input_remote_vlm_api_key.setToolTip(t["setting_remote_vlm_api_key_hint"])
        cfg.label_remote_vlm_model.setText(t["setting_remote_vlm_model"])
        cfg.input_remote_vlm_model.setToolTip(t["setting_remote_vlm_model_hint"])
        self.understanding_page.label_caption_language.setText(t["understanding_caption_language_label"])
        current_language = self.understanding_page.input_caption_language.currentData()
        self._populate_understanding_caption_language_options(current_language or "zh")
        self.understanding_page.input_caption_language.setToolTip(t["understanding_caption_language_hint"])
        if hasattr(self.understanding_page, "mode_label"):
            self.understanding_page.mode_label.setText(t.get("understanding_mode_label", "Mode"))
        if hasattr(self.understanding_page, "mode_hint"):
            mode_tip = t.get("understanding_mode_hint", "")
            self.understanding_page.mode_hint.setText(mode_tip)
            if hasattr(self.understanding_page, "mode_label"):
                self.understanding_page.mode_label.setToolTip(mode_tip)
        if hasattr(self.understanding_page, "input_understanding_mode"):
            current_mode = self.understanding_page.input_understanding_mode.currentData()
            self._populate_understanding_mode_options(current_mode or "tags")
        cfg.label_caption_concurrency.setText(t["understanding_caption_concurrency_label"])
        cfg.input_caption_concurrency.setToolTip(t["understanding_caption_concurrency_hint"])
        if hasattr(self.understanding_page, "vlm_prompt_label"):
            self.understanding_page.vlm_prompt_label.setText(
                t.get("understanding_vlm_prompt_label", t.get("understanding_use_custom_prompts", "Vision prompts"))
            )
        if hasattr(self.understanding_page, "vlm_prompt_hint"):
            prompt_tip = t.get(
                "understanding_vlm_prompt_hint",
                t.get("understanding_custom_prompts_hint", ""),
            )
            self.understanding_page.vlm_prompt_hint.setText(prompt_tip)
            if hasattr(self.understanding_page, "vlm_prompt_label"):
                self.understanding_page.vlm_prompt_label.setToolTip(prompt_tip)
        if hasattr(self.understanding_page, "btn_reset_custom_prompts"):
            self.understanding_page.btn_reset_custom_prompts.setText(
                t.get(
                    "understanding_vlm_prompt_reset",
                    t.get("understanding_reset_custom_prompts", "Restore"),
                )
            )
        if hasattr(self.understanding_page, "vlm_prompt_tabs"):
            tabs = self.understanding_page.vlm_prompt_tabs
            tabs.setTabText(
                0,
                t.get(
                    "understanding_vlm_prompt_tab_tag",
                    t.get("understanding_custom_tag_prompt_label", t["understanding_custom_caption_prompt_label"]),
                ),
            )
            tabs.setTabText(
                1,
                t.get(
                    "understanding_vlm_prompt_tab_motion",
                    t.get("understanding_custom_motion_prompt_label", "Segment change"),
                ),
            )
        if hasattr(self.understanding_page, "btn_open_services"):
            self.understanding_page.btn_open_services.setText(
                t.get("understanding_open_services", t.get("understanding_config_title", "Model services"))
            )
        self.understanding_page.scope_label.setText(t["understanding_scope_label"])
        self.understanding_page.video_label.setText(t["understanding_video_label"])
        self.understanding_page.timeline_label.setText(t["understanding_timeline_label"])
        self.understanding_page.timeline_label.setToolTip(t["understanding_timeline_hint"])
        self.understanding_page.timeline_hint.setText(t["understanding_timeline_hint"])
        self.understanding_page.chunk_preview_label.setText(
            t.get("understanding_chunk_preview_title", "This segment")
        )
        self.understanding_page.btn_chunk_preview_close.setText(
            t.get("understanding_chunk_preview_close", "Close preview")
        )
        layer = getattr(self.understanding_page, "embedded_preview", None)
        if layer is not None and hasattr(layer, "btn_preview_back"):
            layer.btn_preview_back.setText(t.get("understanding_preview_back", "Back to understanding"))
        if getattr(self, "_understanding_preview_embedded", False) or getattr(self, "_search_preview_embedded", False):
            self._sync_preview_layer_chrome()
        self.understanding_page.btn_evidence_details.setText(t["library_evidence_detail"])
        self.understanding_page.btn_export_video_json.setText(t["understanding_export_video_json"])
        self.understanding_page.btn_export_recap.setText(t.get("understanding_export_recap", "Recap"))
        self.understanding_page.btn_export_recap.setToolTip(
            t.get("understanding_export_recap_tip", "")
        )
        if hasattr(self.understanding_page, "btn_recap_step_plan"):
            self.understanding_page.btn_recap_step_plan.setText(
                t.get("understanding_recap_step_plan", "Plan")
            )
            self.understanding_page.btn_recap_step_plan.setToolTip(
                t.get("understanding_recap_step_plan_tip", "")
            )
        if hasattr(self.understanding_page, "btn_recap_step_match"):
            self.understanding_page.btn_recap_step_match.setText(
                t.get("understanding_recap_step_match", "Match")
            )
            self.understanding_page.btn_recap_step_match.setToolTip(
                t.get("understanding_recap_step_match_tip", "")
            )
        if hasattr(self.understanding_page, "btn_recap_step_captions"):
            self.understanding_page.btn_recap_step_captions.setText(
                t.get("understanding_recap_step_captions", "Captions")
            )
            self.understanding_page.btn_recap_step_captions.setToolTip(
                t.get("understanding_recap_step_captions_tip", "")
            )
        if hasattr(self.understanding_page, "btn_edit_recap_beats"):
            self.understanding_page.btn_edit_recap_beats.setText(
                t.get("understanding_recap_edit_beats", "Edit plan")
            )
            self.understanding_page.btn_edit_recap_beats.setToolTip(
                t.get("understanding_recap_edit_beats_tip", "")
            )
        if hasattr(self.understanding_page, "btn_recap_jianying"):
            self.understanding_page.btn_recap_jianying.setText(
                t.get("understanding_recap_jianying", "Jianying")
            )
            self.understanding_page.btn_recap_jianying.setToolTip(
                t.get("understanding_recap_jianying_tip", "")
            )
        if hasattr(self.understanding_page, "btn_recap_fcpxml"):
            self.understanding_page.btn_recap_fcpxml.setText(
                t.get("understanding_recap_fcpxml", "Export FCPXML")
            )
            self.understanding_page.btn_recap_fcpxml.setToolTip(
                t.get("understanding_recap_fcpxml_tip", "")
            )
        self.understanding_page.btn_understanding_setup.setText(t["understanding_setup_action"])
        self.understanding_page.btn_stop.setText(t["stop"])
        if hasattr(self.understanding_page, "btn_stop_asr"):
            self.understanding_page.btn_stop_asr.setText(t["stop"])
        from ui.widgets.understanding_action_icons import apply_understanding_dialogue_icons

        apply_understanding_dialogue_icons(
            self.understanding_page,
            is_dark=bool(getattr(self, "is_dark_mode", True)),
        )
        self._sync_understanding_mode_ui(
            reload_dialogue=self._is_current_page("understanding")
        )
        if self._is_current_page("understanding"):
            if hasattr(self, "refresh_understanding_page_fast"):
                self.refresh_understanding_page_fast()
        else:
            self._refresh_understanding_ui()
            if hasattr(self, "refresh_understanding_settings_status"):
                self.refresh_understanding_settings_status()

    def set_understanding_idle_status(self, text: str) -> None:
        controller = getattr(self, "understanding_controller", None)
        if controller is not None and controller.is_running():
            return
        page = getattr(self, "understanding_page", None)
        label = getattr(page, "lbl_status", None) if page is not None else None
        if label is not None:
            label.setText(text)
