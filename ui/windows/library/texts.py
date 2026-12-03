"""Library and subtitle-library copy."""

from ui.widgets.list_find_bar import list_find_text_kwargs


class LibraryTextsMixin:
    def apply_library_texts(self, t):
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
        if hasattr(self, "refresh_fix_missing_vectors_button"):
            self.refresh_fix_missing_vectors_button()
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
        self.apply_index_issue_button_state(bool(self._last_index_issues))
        self.refresh_cleanup_missing_button_state(probe=True)
        from ui.widgets.library_action_icons import apply_library_toolbar_icons

        dark = bool(getattr(self, "is_dark_mode", True))
        apply_library_toolbar_icons(self.library_page, is_dark=dark)
        dialogue = getattr(self, "dialogue_page", None)
        if dialogue is not None and dialogue is not self.library_page:
            apply_library_toolbar_icons(dialogue, is_dark=dark)
