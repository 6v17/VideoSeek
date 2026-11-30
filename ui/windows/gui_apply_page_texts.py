"""Library and understanding page copy for MainWindow.apply_texts."""

from ui.widgets.list_find_bar import list_find_text_kwargs


class ApplyPageTextsMixin:
    """Fills the library pages and the understanding page when the language changes."""

    def _apply_texts_library_page(self, t):
        self.library_page.header.title.setText(t["library_page_title"])
        self.library_page.header.subtitle.setText(t.get("library_page_desc", ""))
        self.library_page.header.subtitle.setVisible(bool(t.get("library_page_desc", "")))
        dialogue = getattr(self, "dialogue_page", None)
        if dialogue is not None:
            dialogue.header.title.setText(t.get("nav_dialogue", "Subtitles"))
            dialogue.header.subtitle.setText(t.get("dialogue_page_desc", ""))
            dialogue.header.subtitle.setVisible(bool(t.get("dialogue_page_desc", "")))
            caption = getattr(dialogue, "lbl_action_caption", None)
            if caption is not None:
                caption.setText(t.get("library_action_caption", ""))
        if getattr(self.library_page, "lbl_action_caption", None) is not None:
            self.library_page.lbl_action_caption.setText(
                t.get("library_action_caption", "Actions for current type")
            )
        self.library_page.table_title.setText(t["library_table_title"])
        self.library_page.dialogue_table_title.setText(
            t.get("dialogue_library_table_title", "Extracted dialogue")
        )
        if hasattr(self, "_refresh_library_action_hints"):
            self._refresh_library_action_hints()
        else:
            self.library_page.btn_add_lib.setText(t.get("add_folder", "Add Library"))
            self.library_page.btn_remove_lib.setText(t.get("remove_library", "Remove Library"))
            self.library_page.btn_remove_lib.setToolTip(t.get("remove_library_hint", ""))
            self.library_page.lbl_shared_library_hint.hide()
        if hasattr(self, "_refresh_team_client_library_chrome"):
            self._refresh_team_client_library_chrome()
        self.library_page.btn_sync_db.setText(
            t.get("sync_selected_videos", t.get("update_index", "Sync selected"))
        )
        self.library_page.btn_refresh_visual_library.setText("")
        self.library_page.btn_refresh_visual_library.setAccessibleName(
            t.get("refresh_visual_library", "刷新")
        )
        self.library_page.btn_refresh_visual_library.setToolTip(
            t.get(
                "refresh_visual_library_hint",
                "重新扫描勾选库文件夹，把新拖入的视频登记到列表（不会立刻建索；登记后请再点同步）。",
            )
        )
        shared_status = t.get("library_team_shared_status", "Shared · {ready}/{total}")
        try:
            from src.services.team_mode_service import is_team_client_mode

            libraries_remote = bool(is_team_client_mode())
        except Exception:
            libraries_remote = False
        self.library_page.visual_video_tree.set_libraries_remote(libraries_remote)
        self.library_page.visual_video_tree.set_action_texts(
            open_text=t.get("open_folder", "Open"),
            empty_text=t.get("library_list_empty", ""),
            empty_action=t.get("add_folder", "Add Library"),
            status_template=t.get("library_sync_status", "{ready}/{total} synced"),
            offline_status_text=t.get(
                "library_path_missing_status",
                "Path missing (check then Remove)",
            ),
            shared_status_template=shared_status,
            header_video=t.get("library_col_video", t.get("search_scope_video_col", "Video")),
            header_count=t.get("library_col_count", "Count"),
            header_status=t.get("library_col_status", "Status"),
            header_action=t.get("library_col_action", "Action"),
            **list_find_text_kwargs(t),
        )
        self.library_page.subtitle_video_tree.set_libraries_remote(libraries_remote)
        self.library_page.subtitle_video_tree.set_action_texts(
            open_text=t.get("open_folder", "Open"),
            empty_text=t.get("dialogue_library_empty", ""),
            empty_action=t.get("add_folder", "Add Library"),
            status_template=t.get("library_extract_status", "{ready}/{total} extracted"),
            offline_status_text=t.get(
                "library_path_missing_status",
                "Path missing (check then Remove)",
            ),
            shared_status_template=shared_status,
            header_video=t.get("library_col_video", t.get("search_scope_video_col", "Video")),
            header_count=t.get("library_col_count", "Count"),
            header_status=t.get("library_col_status", "Status"),
            header_action=t.get("library_col_action", "Action"),
            **list_find_text_kwargs(t),
        )
        self.library_page.btn_build_dialogue_index.setText(t.get("build_dialogue_index", "Build dialogue index"))
        self.library_page.btn_build_dialogue_index.setToolTip(
            t.get("build_dialogue_index_hint", "")
        )
        self.library_page.btn_reembed_dialogue.setText(
            t.get("reembed_dialogue_index", "Re-embed dialogue vectors")
        )
        self.library_page.btn_reembed_dialogue.setToolTip(
            t.get("reembed_dialogue_index_hint", "")
        )
        self.library_page.btn_clear_dialogue.setText(
            t.get("clear_dialogue_index", "Clear selected subtitles")
        )
        self.library_page.btn_clear_dialogue.setToolTip(
            t.get("clear_dialogue_index_hint", "")
        )
        self.library_page.lbl_subtitle_sample_interval.setText(
            t.get("subtitle_sample_interval", "Frame interval")
        )
        interval_tip = t.get(
            "subtitle_sample_interval_hint",
            "OCR frame sample interval inside speech segments (0.1–6.0s).",
        )
        self.library_page.lbl_subtitle_sample_interval.setToolTip(interval_tip)
        self.library_page.input_subtitle_sample_interval.setToolTip(interval_tip)
        if hasattr(self, "load_subtitle_sample_interval"):
            self.load_subtitle_sample_interval()
        self.library_page.lbl_subtitle_sample_strategy.setText(
            t.get("subtitle_sample_strategy", "Sample strategy")
        )
        strategy_tip = t.get("subtitle_sample_strategy_hint", "")
        self.library_page.lbl_subtitle_sample_strategy.setToolTip(strategy_tip)
        self.library_page.input_subtitle_sample_strategy.setToolTip(strategy_tip)
        if hasattr(self, "load_subtitle_sample_strategy"):
            self.load_subtitle_sample_strategy()
        self.library_page.lbl_subtitle_ocr_batch.setText(
            t.get("subtitle_ocr_batch", "OCR stack")
        )
        batch_tip = t.get(
            "subtitle_ocr_batch_hint",
            "Frames stacked per OCR pass (1–6). 1=per-frame; higher is usually faster, with automatic per-frame fallback if ambiguous.",
        )
        self.library_page.lbl_subtitle_ocr_batch.setToolTip(batch_tip)
        self.library_page.input_subtitle_ocr_batch.setToolTip(batch_tip)
        if hasattr(self, "load_subtitle_ocr_batch"):
            self.load_subtitle_ocr_batch()
        self.library_page.btn_import_subtitle_srt.setText(
            t.get("import_subtitle_srt", "Import")
        )
        self.library_page.btn_import_subtitle_srt.setToolTip(
            t.get("import_subtitle_srt_hint", "")
        )
        self.library_page.btn_export_dialogue.setText(
            t.get("export_dialogue_library", "Export dialogue")
        )
        self.library_page.btn_export_dialogue.setToolTip(
            t.get("export_dialogue_library_hint", "")
        )
        self.library_page.btn_subtitle_sample_advanced.setText(
            t.get("subtitle_sample_advanced", "Advanced")
        )
        self.library_page.btn_refresh_dialogue_library.setText("")
        self.library_page.btn_refresh_dialogue_library.setAccessibleName(
            t.get("refresh_dialogue_library", "Refresh")
        )
        self.library_page.btn_refresh_dialogue_library.setToolTip(
            t.get("refresh_dialogue_library_hint", "")
        )
        self.library_page.btn_stop_index.setText(t["stop"])
        self.library_page.btn_stop_dialogue_index.setText(t["stop"])
        self.library_page.btn_index_issues.setText(t["index_issues_button"])
        self.library_page.btn_fix_missing_vectors.setText(t.get("fix_missing_vectors", "修复向量"))
        self.library_page.btn_fix_missing_vectors.setToolTip(
            t.get(
                "fix_missing_vectors_hint",
                "为「向量/索引缺失」且源文件仍在的视频重新嵌入（无需先勾选）。",
            )
        )
        self.library_page.btn_cleanup_missing.setText(t["cleanup_missing_vectors"])
        if hasattr(self, "_refresh_fix_missing_vectors_button"):
            self._refresh_fix_missing_vectors_button()
        self.library_page.btn_remove_selected_videos.setText(
            t.get("remove_selected_videos", "Remove selected videos")
        )
        self.library_page.btn_remove_selected_videos.setToolTip(
            t.get("remove_selected_videos_hint", "")
        )
        self.library_page.btn_vector_details.setText(t["library_vectors_detail"])
        self.library_page.btn_debug_gpu_oom.setText(t["debug_gpu_oom"])
        self.library_page.btn_debug_system_oom.setText(t["debug_system_oom"])
        self.library_page.btn_debug_gpu_oom.setVisible(getattr(self, "_debug_tools_enabled", False))
        self.library_page.btn_debug_system_oom.setVisible(getattr(self, "_debug_tools_enabled", False))
        self._apply_index_issue_button_state(bool(self._last_index_issues))
        self._refresh_cleanup_missing_button_state(probe=True)

    def _apply_texts_understanding_page(self, t):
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
        self.understanding_page.header.subtitle.setText(t.get(desc_key, ""))
        self.understanding_page.header.subtitle.setVisible(bool(t.get(desc_key, "")))
        self.understanding_page.workspace_title.setText(t["understanding_workspace_title"])
        if hasattr(self.understanding_page, "apply_wizard_texts"):
            self.understanding_page.apply_wizard_texts(t)
        if hasattr(self.understanding_page, "select_hint"):
            self.understanding_page.select_hint.setText(
                t.get("understanding_step_select_hint_motion", t.get("understanding_step_select_hint", ""))
            )
        if hasattr(self.understanding_page, "generate_title"):
            self.understanding_page.generate_title.setText(
                t.get("understanding_step_generate_title_motion", "3. Visual understanding")
            )
        if hasattr(self.understanding_page, "export_title"):
            self.understanding_page.export_title.setText(
                t.get("understanding_step_export_title_motion", "4. Edit plan")
            )
        if hasattr(self.understanding_page, "export_hint"):
            self.understanding_page.export_hint.setText(
                t.get("understanding_step_export_hint_motion", t.get("understanding_step_export_hint", ""))
            )
        if hasattr(self.understanding_page, "dialogue_title"):
            self.understanding_page.dialogue_title.setText(
                t.get("understanding_step_dialogue_title_motion", "2. Extract lines")
            )
        if hasattr(self.understanding_page, "dialogue_hint"):
            self.understanding_page.dialogue_hint.setText(
                t.get("understanding_step_dialogue_hint", "")
            )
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
            self.understanding_page.recap_prompt_hint.setText(
                t.get("understanding_recap_prompt_hint", "")
            )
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
            self.understanding_page.recap_review_hint.setText(
                t.get("understanding_recap_review_hint", "")
            )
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
            self.understanding_page.mode_hint.setText(t.get("understanding_mode_hint", ""))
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
            self.understanding_page.vlm_prompt_hint.setText(
                t.get("understanding_vlm_prompt_hint", t.get("understanding_custom_prompts_hint", ""))
            )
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
        self._sync_understanding_mode_ui(
            reload_dialogue=self._is_current_page("understanding")
        )
        if self._is_current_page("understanding"):
            if hasattr(self, "_refresh_understanding_page_fast"):
                self._refresh_understanding_page_fast()
        else:
            self._refresh_understanding_ui()
            if hasattr(self, "_refresh_understanding_settings_status"):
                self._refresh_understanding_settings_status()
