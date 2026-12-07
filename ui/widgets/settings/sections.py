"""The seven settings cards: which row goes where, and the words on each row."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QGridLayout, QWidget

from ui.widgets.components import fallback_text as _fallback_text
from ui.widgets.settings.controls import ElidedPathEdit, SettingsDrillRow
from ui.widgets.styles import repolish_widget


class SettingsSectionsMixin:
    """Fills the search, preview, index, model, and path cards."""

    def _init_settings_section_forms(self):
        self.section_search_card, self.section_search_form = self._create_settings_section(self.section_search_title)
        self.section_fast_image_search_card, self.section_fast_image_search_form = self._create_settings_section(
            self.section_fast_image_search_title
        )
        self.section_precise_search_card, self.section_precise_search_form = self._create_settings_section(
            self.section_precise_search_title
        )
        self.section_preview_card, self.section_preview_form = self._create_settings_section(self.section_preview_title)
        for card in (
            self.section_fast_image_search_card,
            self.section_precise_search_card,
            self.section_preview_card,
        ):
            self.set_settings_section_role(card, "follow")
        self.section_indexing_card, self.section_indexing_form = self._create_settings_section(self.section_indexing_title)
        self.section_model_gpu_card, self.section_model_gpu_form = self._create_settings_section(self.section_model_gpu_title)
        self.section_paths_card, self.section_paths_form = self._create_settings_section(self.section_paths_title)
        self.section_general_form_host = QWidget()
        self.section_general_form = QGridLayout(self.section_general_form_host)
        self.section_general_form.setContentsMargins(16, 8, 16, 12)
        self.section_general_form.setHorizontalSpacing(16)
        self.section_general_form.setVerticalSpacing(20)
        self.section_general_form.setColumnMinimumWidth(0, 180)
        self.section_general_form.setColumnStretch(0, 0)
        self.section_general_form.setColumnStretch(1, 1)
        self._add_setting_row(
            self.section_search_form,
            0,
            self.label_lance_ann_enabled,
            self.input_lance_ann_enabled,
            self.hint_lance_ann_enabled,
        )
        self._add_setting_row(
            self.section_fast_image_search_form,
            0,
            self.label_frame_neighbor_rerank_enabled,
            self.input_frame_neighbor_rerank_enabled,
            self.hint_frame_neighbor_rerank_enabled,
        )
        self.frame_neighbor_rerank_top_n_row = self._add_setting_row(
            self.section_fast_image_search_form,
            1,
            self.label_frame_neighbor_rerank_top_n,
            self.input_frame_neighbor_rerank_top_n,
            self.hint_frame_neighbor_rerank_top_n,
        )
        self.frame_neighbor_rerank_window_row = self._add_setting_row(
            self.section_fast_image_search_form,
            2,
            self.label_frame_neighbor_rerank_window,
            self.input_frame_neighbor_rerank_window,
            self.hint_frame_neighbor_rerank_window,
        )
        self._add_setting_row(
            self.section_precise_search_form,
            0,
            self.label_image_search_fetch_multiplier,
            self.input_image_search_fetch_multiplier,
            self.hint_image_search_fetch_multiplier,
        )
        self._add_setting_row(
            self.section_precise_search_form,
            1,
            self.label_image_pixel_rerank_top_n,
            self.input_image_pixel_rerank_top_n,
            self.hint_image_pixel_rerank_top_n,
        )
        self._add_setting_row(
            self.section_precise_search_form,
            2,
            self.label_image_pixel_rerank_probe_mode,
            self.input_image_pixel_rerank_probe_mode,
            self.hint_image_pixel_rerank_probe_mode,
        )
        self.image_pixel_rerank_time_window_row = self._add_setting_row(
            self.section_precise_search_form,
            3,
            self.label_image_pixel_rerank_time_window_sec,
            self.input_image_pixel_rerank_time_window_sec,
            self.hint_image_pixel_rerank_time_window_sec,
        )
        self.image_pixel_rerank_probe_step_row = self._add_setting_row(
            self.section_precise_search_form,
            4,
            self.label_image_pixel_rerank_probe_step_sec,
            self.input_image_pixel_rerank_probe_step_sec,
            self.hint_image_pixel_rerank_probe_step_sec,
        )

        self._add_setting_row(self.section_preview_form, 0, self.label_preview_seconds, self.input_preview_seconds, self.hint_preview_seconds)
        self._add_setting_row(self.section_preview_form, 1, self.label_thumb_width, self.input_thumb_width, self.hint_thumb_width)
        self._add_setting_row(self.section_preview_form, 2, self.label_thumb_height, self.input_thumb_height, self.hint_thumb_height)
        self._add_setting_row(
            self.section_preview_form,
            3,
            self.label_export_video_silent,
            self.input_export_video_silent,
            self.hint_export_video_silent,
        )

        self._add_setting_row(
            self.section_indexing_form,
            0,
            self.label_fps,
            self.input_sampling_bundle,
            self.hint_fps,
            show_help=False,
        )
        self._add_setting_row(
            self.section_indexing_form,
            1,
            self.label_embedding_batch_size,
            self.input_embedding_batch_size,
            self.hint_embedding_batch_size,
        )
        self._add_setting_row(
            self.section_indexing_form,
            2,
            self.label_indexing_video_workers,
            self.input_indexing_video_workers,
            self.hint_indexing_video_workers,
        )
        self.drill_chunk = SettingsDrillRow()
        self.section_indexing_form.addWidget(self.drill_chunk, 3, 0, 1, 2)
        self._add_setting_row(
            self.drill_chunk.form,
            0,
            self.label_similarity_threshold,
            self.input_similarity_threshold,
            self.hint_similarity_threshold,
        )
        self._add_setting_row(
            self.drill_chunk.form,
            1,
            self.label_min_chunk_size,
            self.input_min_chunk_size,
            self.hint_min_chunk_size,
        )
        self._add_setting_row(
            self.drill_chunk.form,
            2,
            self.label_min_chunk_duration,
            self.input_min_chunk_duration,
            self.hint_min_chunk_duration,
        )
        self._add_setting_row(
            self.section_general_form,
            0,
            self.label_close_window_action,
            self.input_close_window_action,
            self.hint_close_window_action,
        )
        # Agent API + team roles are one share-mode dropdown (see input_team_mode).
        self.label_agent_api_enabled.hide()
        self.hint_agent_api_enabled.hide()
        self._add_setting_row(
            self.section_general_form,
            1,
            self.label_team_mode,
            self.input_team_bundle,
            self.hint_team_mode,
        )
        self._add_setting_row(
            self.section_general_form,
            2,
            self.label_auto_cleanup_missing_files,
            self.input_auto_cleanup_missing_files,
            self.hint_auto_cleanup_missing_files,
        )
        self._add_setting_row(
            self.section_general_form,
            3,
            self.label_mobile_bridge,
            self.mobile_bridge_row,
            self.hint_mobile_bridge,
        )
        self._add_setting_row(
            self.section_model_gpu_form,
            0,
            self.label_prefer_gpu,
            self.input_prefer_gpu,
            self.hint_prefer_gpu,
        )
        self._add_setting_row(
            self.section_model_gpu_form,
            1,
            self.label_inference_ep,
            self.input_inference_ep,
            self.hint_inference_ep,
        )
        self._add_setting_row(
            self.section_model_gpu_form,
            2,
            self.label_experimental_hw_decode,
            self.input_experimental_hw_decode,
            self.hint_experimental_hw_decode,
        )
        self._add_setting_row(
            self.section_model_gpu_form,
            3,
            self.label_gpu_probe_unknown_keep_gpu,
            self.input_gpu_probe_unknown_keep_gpu,
            self.hint_gpu_probe_unknown_keep_gpu,
        )
        self._add_setting_row(
            self.section_model_gpu_form,
            4,
            self.label_active_model_profile,
            self.input_active_model_profile_bundle,
            self.hint_active_model_profile,
        )
        self._add_setting_row(
            self.section_model_gpu_form,
            5,
            self.label_cloud_vl_enabled,
            self.input_cloud_vl_enabled,
            self.hint_cloud_vl_enabled,
        )
        self._add_setting_row(
            self.section_model_gpu_form,
            6,
            self.label_cloud_vl_api_key,
            self.input_cloud_vl_api_key,
            self.hint_cloud_vl_api_key,
        )
        self._add_setting_row(
            self.section_model_gpu_form,
            7,
            self.label_cloud_vl_dimension,
            self.input_cloud_vl_dimension,
            self.hint_cloud_vl_dimension,
        )
        self._add_setting_row(
            self.section_paths_form,
            0,
            self.label_data_root,
            self.input_data_root_bundle,
            self.hint_data_root,
        )
        self._add_setting_row(
            self.section_paths_form,
            1,
            self.label_ffmpeg_path,
            self.input_ffmpeg_path_bundle,
            self.hint_ffmpeg_path,
        )
        self._add_setting_row(
            self.section_paths_form,
            2,
            self.label_model_dir,
            self.input_model_dir_bundle,
            self.hint_model_dir,
        )
        self._add_setting_row(
            self.section_paths_form,
            3,
            self.label_model_migrate,
            self.input_model_migrate_bundle,
            self.hint_model_migrate,
        )
        self._add_setting_row(
            self.section_paths_form,
            4,
            self.label_legacy_migration,
            self.input_legacy_migration_bundle,
            self.hint_legacy_migration,
        )
        self._add_setting_row(
            self.section_paths_form,
            5,
            self.label_pc_migrate,
            self.input_pc_migrate_bundle,
            self.hint_pc_migrate,
        )
        for widget in (
            self.input_similarity_threshold,
            self.input_min_chunk_size,
            self.input_min_chunk_duration,
        ):
            widget.valueChanged.connect(self._refresh_drill_summaries)

    def _apply_setting_hint(self, hint_label, text, *widgets) -> None:
        """Keep the click-detail copy, and hang the same sentence on the control.

        Combo tooltips show the current option (the box overwrites them on change).
        Path fields show the full path. Those two keep the explanation on the label.
        """
        message = str(text or "")
        hint_label.setText(message)
        for widget in widgets:
            if widget is None or isinstance(widget, (QComboBox, ElidedPathEdit)):
                continue
            widget.setToolTip(message)

    def configure_form_labels(self, texts):
        self._current_texts = texts
        self.section_search_title.setText(_fallback_text(texts, "settings_section_search", "索引优化", "Index tuning"))
        self.section_fast_image_search_title.setText(
            _fallback_text(texts, "settings_section_fast_image_search", "快速图搜", "Fast image search")
        )
        self.section_precise_search_title.setText(
            _fallback_text(texts, "settings_section_precise_search", "图搜精搜", "Precise image search")
        )
        self.section_preview_title.setText(_fallback_text(texts, "settings_section_preview", "预览设置", "Preview settings"))
        self.section_indexing_title.setText(
            _fallback_text(texts, "settings_section_indexing", "视频索引", "Indexing")
        )
        self.section_model_gpu_title.setText(
            _fallback_text(texts, "settings_section_model_gpu", "模型与 GPU", "Model & GPU")
        )
        self.section_paths_title.setText(
            _fallback_text(texts, "settings_section_paths", "路径管理", "Paths")
        )
        self.runtime_status_title.setText(_fallback_text(texts, "settings_runtime_status", "当前运行状态", "Runtime"))
        self.search_telemetry_title.setText(
            _fallback_text(texts, "search_telemetry_panel_title", "搜索遥测", "Search telemetry")
        )
        self.btn_refresh_search_telemetry.setText(
            texts.get("search_telemetry_panel_refresh", "Refresh")
        )
        self.label_fps.setText(texts["setting_fps"])
        self.drill_chunk.set_label(_fallback_text(texts, "settings_drill_chunk", "片段参数", "Chunk parameters"))
        self.btn_share_mode_actions.setAccessibleName(
            texts.get("setting_share_mode", texts.get("setting_team_mode", "搜索接口"))
        )
        self.btn_share_mode_actions.setToolTip(
            texts.get("setting_share_mode_actions_tip", "点击展开接口操作")
        )
        current_mode = self.get_sampling_fps_mode()
        self.input_sampling_fps_mode.blockSignals(True)
        self.input_sampling_fps_mode.clear()
        self.input_sampling_fps_mode.addItem(texts["setting_sampling_fps_mode_fixed"], "fixed")
        self.input_sampling_fps_mode.addItem(texts["setting_sampling_fps_mode_dynamic"], "dynamic")
        restore_index = self.input_sampling_fps_mode.findData(current_mode)
        self.input_sampling_fps_mode.setCurrentIndex(0 if restore_index < 0 else restore_index)
        self.input_sampling_fps_mode.blockSignals(False)
        self.input_sampling_fps_rules.setPlaceholderText(texts["setting_sampling_fps_rules_placeholder"])
        self.btn_edit_sampling_rules.setText(texts["setting_sampling_fps_rules_edit"])
        self.refresh_sampling_rules_summary()
        self.label_lance_ann_enabled.setText(texts["setting_lance_ann_enabled"])
        current_lance_ann = self.input_lance_ann_enabled.currentData()
        self.input_lance_ann_enabled.blockSignals(True)
        self.input_lance_ann_enabled.clear()
        self.input_lance_ann_enabled.addItem(texts["setting_lance_ann_enabled_option_off"], False)
        self.input_lance_ann_enabled.addItem(texts["setting_lance_ann_enabled_option_on"], True)
        restore_ann = self.input_lance_ann_enabled.findData(current_lance_ann)
        self.input_lance_ann_enabled.setCurrentIndex(0 if restore_ann < 0 else restore_ann)
        self.input_lance_ann_enabled.blockSignals(False)
        self.label_frame_neighbor_rerank_enabled.setText(texts["setting_frame_neighbor_rerank_enabled"])
        self.label_frame_neighbor_rerank_top_n.setText(texts["setting_frame_neighbor_rerank_top_n"])
        self.label_frame_neighbor_rerank_window.setText(texts["setting_frame_neighbor_rerank_window"])
        self.label_image_pixel_rerank_top_n.setText(texts["setting_image_pixel_rerank_top_n"])
        self.label_image_pixel_rerank_probe_mode.setText(texts["setting_image_pixel_rerank_probe_mode"])
        self.label_image_pixel_rerank_time_window_sec.setText(texts["setting_image_pixel_rerank_time_window_sec"])
        self.label_image_pixel_rerank_probe_step_sec.setText(texts["setting_image_pixel_rerank_probe_step_sec"])
        self.label_image_search_fetch_multiplier.setText(texts["setting_image_search_fetch_multiplier"])
        self.label_preview_seconds.setText(texts["setting_preview_seconds"])
        self.label_thumb_width.setText(texts["setting_thumb_width"])
        self.label_thumb_height.setText(texts["setting_thumb_height"])
        self.label_export_video_silent.setText(texts["setting_export_video_silent"])
        self.label_embedding_batch_size.setText(texts["setting_embedding_batch_size"])
        self.label_indexing_video_workers.setText(texts["setting_indexing_video_workers"])
        self.label_similarity_threshold.setText(texts["setting_similarity_threshold"])
        self.label_min_chunk_size.setText(texts["setting_min_chunk_size"])
        self.label_min_chunk_duration.setText(texts["setting_min_chunk_duration"])
        self.label_prefer_gpu.setText(texts["setting_prefer_gpu"])
        self.label_inference_ep.setText(texts["setting_inference_ep"])
        self.label_experimental_hw_decode.setText(texts["setting_experimental_hw_decode"])
        self.label_gpu_probe_unknown_keep_gpu.setText(texts["setting_gpu_probe_unknown_keep_gpu"])
        self.label_auto_cleanup_missing_files.setText(texts["setting_auto_cleanup_missing_files"])
        self.label_close_window_action.setText(texts["setting_close_window_action"])
        self.label_agent_api_enabled.setText(texts["setting_agent_api_enabled"])
        self.label_team_mode.setText(
            texts.get(
                "setting_share_mode",
                texts.get("setting_team_mode", "搜索接口"),
            )
        )
        current_team_mode = self.input_team_mode.currentData()
        self.input_team_mode.blockSignals(True)
        self.input_team_mode.clear()
        self.input_team_mode.addItem(
            texts.get("setting_team_mode_off", "关闭"), "off"
        )
        self.input_team_mode.addItem(
            texts.get("setting_team_mode_agent", "本机 Agent API"), "agent"
        )
        self.input_team_mode.addItem(
            texts.get("setting_team_mode_server", "本机作为服务机"), "server"
        )
        self.input_team_mode.addItem(
            texts.get("setting_team_mode_client", "本机作为用户机"), "client"
        )
        restore_team = self.input_team_mode.findData(current_team_mode)
        self.input_team_mode.setCurrentIndex(0 if restore_team < 0 else restore_team)
        self.input_team_mode.blockSignals(False)
        self.btn_copy_agent_api_url.setText(texts["setting_agent_api_copy_url"])
        self.btn_copy_agent_api_url.setToolTip(
            texts.get("setting_agent_api_copy_url_tip", "复制接口地址")
        )
        self.btn_copy_agent_starter.setText(texts["setting_agent_api_copy_starter"])
        self.btn_copy_agent_starter.setToolTip(
            texts.get("setting_agent_api_copy_starter_tip", "复制接入说明")
        )
        self.btn_copy_mcp_config.setText(texts["setting_agent_api_copy_mcp"])
        self.btn_copy_mcp_config.setToolTip(
            texts.get("setting_agent_api_copy_mcp_tip", "复制 MCP 配置")
        )
        self.btn_copy_team_share_url.setText(texts["setting_agent_api_copy_url"])
        self.btn_copy_team_share_url.setToolTip(
            texts.get("setting_agent_api_copy_url_tip", "复制接口地址")
        )
        self.btn_edit_team_client_url.setText("")
        self.btn_edit_team_client_url.setAccessibleName(
            texts.get("setting_team_edit_client_url_tip", "编辑服务地址")
        )
        self.btn_edit_team_client_url.setToolTip(
            texts.get("setting_team_edit_client_url_tip", "编辑服务地址")
        )
        self.apply_share_edit_icon()
        for action_button in (
            self.btn_copy_agent_api_url,
            self.btn_copy_agent_starter,
            self.btn_copy_mcp_config,
            self.btn_copy_team_share_url,
        ):
            action_button.setFixedWidth(action_button.sizeHint().width())
        self._hide_share_mode_actions()
        self.label_mobile_bridge.setText(texts.get("mobile_bridge_toggle_label", "手机上传"))
        self.btn_mobile_qr.setText(texts.get("mobile_bridge_qr", "二维码"))
        self._apply_setting_hint(
            self.hint_mobile_bridge,
            texts.get("mobile_bridge_settings_hint", ""),
            self.label_mobile_bridge,
            self.mobile_bridge_row,
        )
        current_agent_api_enabled = self.input_agent_api_enabled.currentData()
        self.input_agent_api_enabled.blockSignals(True)
        self.input_agent_api_enabled.clear()
        self.input_agent_api_enabled.addItem(texts["setting_agent_api_enabled_option_off"], False)
        self.input_agent_api_enabled.addItem(texts["setting_agent_api_enabled_option_on"], True)
        restore_index = self.input_agent_api_enabled.findData(current_agent_api_enabled)
        self.input_agent_api_enabled.setCurrentIndex(0 if restore_index < 0 else restore_index)
        self.input_agent_api_enabled.blockSignals(False)
        self.label_active_model_profile.setText(
            _fallback_text(texts, "setting_active_model_profile", "当前模型", "Active Model")
        )
        manage = texts.get("setting_model_profile_manage", "管理")
        self.btn_manage_model_profile.setAccessibleName(manage)
        self.btn_manage_model_profile.setToolTip(
            texts.get("setting_model_profile_manage_tip", "点击展开模型操作")
        )
        self._hide_model_profile_actions()
        current_prefer_gpu = self.input_prefer_gpu.currentData()
        self.input_prefer_gpu.blockSignals(True)
        self.input_prefer_gpu.clear()
        self.input_prefer_gpu.addItem(texts["setting_prefer_gpu_option_gpu"], True)
        self.input_prefer_gpu.addItem(texts["setting_prefer_gpu_option_cpu"], False)
        restore_index = self.input_prefer_gpu.findData(current_prefer_gpu)
        self.input_prefer_gpu.setCurrentIndex(0 if restore_index < 0 else restore_index)
        self.input_prefer_gpu.blockSignals(False)
        current_inference_ep = self.input_inference_ep.currentData()
        self.input_inference_ep.blockSignals(True)
        self.input_inference_ep.clear()
        self.input_inference_ep.addItem(texts["setting_inference_ep_option_auto"], "auto")
        self.input_inference_ep.addItem(texts["setting_inference_ep_option_cuda"], "cuda")
        self.input_inference_ep.addItem(texts["setting_inference_ep_option_dml"], "dml")
        self.input_inference_ep.addItem(texts["setting_inference_ep_option_cpu"], "cpu")
        restore_ep = self.input_inference_ep.findData(current_inference_ep)
        self.input_inference_ep.setCurrentIndex(0 if restore_ep < 0 else restore_ep)
        self.input_inference_ep.blockSignals(False)
        current_experimental_hw_decode = self.input_experimental_hw_decode.currentData()
        self.input_experimental_hw_decode.blockSignals(True)
        self.input_experimental_hw_decode.clear()
        self.input_experimental_hw_decode.addItem(texts["setting_experimental_hw_decode_option_off"], False)
        self.input_experimental_hw_decode.addItem(texts["setting_experimental_hw_decode_option_on"], True)
        restore_hw_index = self.input_experimental_hw_decode.findData(current_experimental_hw_decode)
        self.input_experimental_hw_decode.setCurrentIndex(0 if restore_hw_index < 0 else restore_hw_index)
        self.input_experimental_hw_decode.blockSignals(False)
        current_gpu_probe_unknown_keep_gpu = self.input_gpu_probe_unknown_keep_gpu.currentData()
        self.input_gpu_probe_unknown_keep_gpu.blockSignals(True)
        self.input_gpu_probe_unknown_keep_gpu.clear()
        self.input_gpu_probe_unknown_keep_gpu.addItem(texts["setting_gpu_probe_unknown_keep_gpu_option_off"], False)
        self.input_gpu_probe_unknown_keep_gpu.addItem(texts["setting_gpu_probe_unknown_keep_gpu_option_on"], True)
        restore_index = self.input_gpu_probe_unknown_keep_gpu.findData(current_gpu_probe_unknown_keep_gpu)
        self.input_gpu_probe_unknown_keep_gpu.setCurrentIndex(0 if restore_index < 0 else restore_index)
        self.input_gpu_probe_unknown_keep_gpu.blockSignals(False)
        current_auto_cleanup_missing_files = self.input_auto_cleanup_missing_files.currentData()
        self.input_auto_cleanup_missing_files.blockSignals(True)
        self.input_auto_cleanup_missing_files.clear()
        self.input_auto_cleanup_missing_files.addItem(texts["setting_auto_cleanup_missing_files_option_off"], False)
        self.input_auto_cleanup_missing_files.addItem(texts["setting_auto_cleanup_missing_files_option_on"], True)
        restore_index = self.input_auto_cleanup_missing_files.findData(current_auto_cleanup_missing_files)
        self.input_auto_cleanup_missing_files.setCurrentIndex(0 if restore_index < 0 else restore_index)
        self.input_auto_cleanup_missing_files.blockSignals(False)
        current_close_window_action = self.input_close_window_action.currentData()
        self.input_close_window_action.blockSignals(True)
        self.input_close_window_action.clear()
        self.input_close_window_action.addItem(texts["setting_close_window_action_exit"], "exit")
        self.input_close_window_action.addItem(texts["setting_close_window_action_tray"], "tray")
        restore_index = self.input_close_window_action.findData(current_close_window_action)
        self.input_close_window_action.setCurrentIndex(0 if restore_index < 0 else restore_index)
        self.input_close_window_action.blockSignals(False)
        current_export_video_silent = self.input_export_video_silent.currentData()
        self.input_export_video_silent.blockSignals(True)
        self.input_export_video_silent.clear()
        self.input_export_video_silent.addItem(texts["setting_export_video_silent_option_off"], False)
        self.input_export_video_silent.addItem(texts["setting_export_video_silent_option_on"], True)
        restore_index = self.input_export_video_silent.findData(current_export_video_silent)
        self.input_export_video_silent.setCurrentIndex(0 if restore_index < 0 else restore_index)
        self.input_export_video_silent.blockSignals(False)
        current_neighbor_rerank_enabled = self.input_frame_neighbor_rerank_enabled.currentData()
        self.input_frame_neighbor_rerank_enabled.blockSignals(True)
        self.input_frame_neighbor_rerank_enabled.clear()
        self.input_frame_neighbor_rerank_enabled.addItem(texts["setting_frame_neighbor_rerank_enabled_option_off"], False)
        self.input_frame_neighbor_rerank_enabled.addItem(texts["setting_frame_neighbor_rerank_enabled_option_on"], True)
        restore_index = self.input_frame_neighbor_rerank_enabled.findData(current_neighbor_rerank_enabled)
        self.input_frame_neighbor_rerank_enabled.setCurrentIndex(0 if restore_index < 0 else restore_index)
        self.input_frame_neighbor_rerank_enabled.blockSignals(False)
        current_image_pixel_probe_mode = self.input_image_pixel_rerank_probe_mode.currentData()
        self.input_image_pixel_rerank_probe_mode.blockSignals(True)
        self.input_image_pixel_rerank_probe_mode.clear()
        self.input_image_pixel_rerank_probe_mode.addItem(texts["setting_image_pixel_rerank_probe_mode_index"], "index")
        self.input_image_pixel_rerank_probe_mode.addItem(texts["setting_image_pixel_rerank_probe_mode_fixed"], "fixed")
        restore_index = self.input_image_pixel_rerank_probe_mode.findData(current_image_pixel_probe_mode)
        self.input_image_pixel_rerank_probe_mode.setCurrentIndex(0 if restore_index < 0 else restore_index)
        self.input_image_pixel_rerank_probe_mode.blockSignals(False)
        self.label_data_root.setText(texts["setting_data_root"])
        self.btn_browse_data_root.setText(texts["browse_data_root"])
        self.btn_browse_ffmpeg_path.setText(texts["browse_file"])
        self.btn_browse_model_dir.setText(texts["browse_folder"])
        self.btn_migrate_model_dir.setText(texts["migrate_model_root"])
        self.label_model_migrate.setText(texts["migrate_model_root"])
        self.label_legacy_migration.setText(
            texts.get("setting_legacy_migration", "遗留索引")
        )
        self.btn_migrate_legacy_index.setText(
            texts.get("legacy_migration_run", "迁移遗留索引")
        )
        self._apply_setting_hint(
            self.hint_legacy_migration,
            texts.get(
                "setting_legacy_migration_hint",
                "将旧版 npy/faiss 导入 Lance（无需整库重算）。新用户一般无需操作。",
            ),
            self.label_legacy_migration,
            self.input_legacy_migration_bundle,
        )
        self.lbl_legacy_migration_status.setText(
            texts.get("legacy_migration_status_ready", "当前已是最新结构。")
        )
        self.label_pc_migrate.setText(
            texts.get("setting_pc_migrate", "换机迁移")
        )
        self.btn_export_pc_migrate.setText(
            texts.get("pc_migrate_export", "导出迁移包")
        )
        self.btn_import_pc_migrate.setText(
            texts.get("pc_migrate_import", "导入迁移包")
        )
        self._apply_setting_hint(
            self.hint_pc_migrate,
            texts.get(
                "setting_pc_migrate_hint",
                "把应用数据目录导出到U盘/网盘，再到新电脑导入。不含模型；导入后可重绑视频库路径。",
            ),
            self.label_pc_migrate,
            self.input_pc_migrate_bundle,
        )
        self.btn_download_runtime_resources.setText(texts.get("import_runtime_resources", "导入"))
        self.btn_download_runtime_resources.setToolTip(
            texts.get("download_models", "下载运行资源")
        )
        self.btn_rediscover_models.setText(texts.get("model_rediscover", "探测"))
        self.btn_rediscover_models.setToolTip(
            texts.get(
                "model_rediscover_hint",
                "扫描模型目录，把磁盘上已有的完整模型包重新登记到切换列表。",
            )
        )
        self.btn_remove_model_profile.setText(texts.get("remove_model_profile", "移除"))
        self.btn_remove_model_profile.setToolTip(
            texts.get(
                "remove_model_profile_confirm",
                "确定移除当前模型并删除其模型资源与模型数据目录吗？",
            )
        )
        for action_button in (
            self.btn_rediscover_models,
            self.btn_download_runtime_resources,
            self.btn_remove_model_profile,
        ):
            action_button.setFixedWidth(action_button.sizeHint().width())
        self.btn_cleanup_old_data_root.setText(texts["cleanup_old_data_root"])
        self.btn_cleanup_old_model_dir.setText(texts["cleanup_old_model_dir"])
        self.label_ffmpeg_path.setText(texts["setting_ffmpeg_path"])
        self.label_model_dir.setText(texts["setting_model_dir"])
        self._apply_setting_hint(self.hint_fps, texts["setting_fps_hint"], self.label_fps, self.input_sampling_bundle)
        self._apply_setting_hint(self.hint_sampling_fps_mode, texts["setting_sampling_fps_mode_hint"])
        self._apply_setting_hint(
            self.hint_sampling_fps_rules,
            texts["setting_sampling_fps_rules_hint"],
        )
        self._apply_setting_hint(self.hint_sampling_fps_preview, texts["setting_sampling_fps_preview"])
        self._apply_setting_hint(
            self.hint_lance_ann_enabled,
            texts["setting_lance_ann_enabled_hint"],
            self.label_lance_ann_enabled,
            self.input_lance_ann_enabled,
        )
        self._apply_setting_hint(
            self.hint_frame_neighbor_rerank_enabled,
            texts["setting_frame_neighbor_rerank_enabled_hint"],
            self.label_frame_neighbor_rerank_enabled,
            self.input_frame_neighbor_rerank_enabled,
        )
        self._apply_setting_hint(
            self.hint_frame_neighbor_rerank_top_n,
            texts["setting_frame_neighbor_rerank_top_n_hint"],
            self.label_frame_neighbor_rerank_top_n,
            self.input_frame_neighbor_rerank_top_n,
        )
        self._apply_setting_hint(
            self.hint_frame_neighbor_rerank_window,
            texts["setting_frame_neighbor_rerank_window_hint"],
            self.label_frame_neighbor_rerank_window,
            self.input_frame_neighbor_rerank_window,
        )
        self._apply_setting_hint(
            self.hint_image_pixel_rerank_top_n,
            texts["setting_image_pixel_rerank_top_n_hint"],
            self.label_image_pixel_rerank_top_n,
            self.input_image_pixel_rerank_top_n,
        )
        self._apply_setting_hint(
            self.hint_image_pixel_rerank_probe_mode,
            texts["setting_image_pixel_rerank_probe_mode_hint"],
            self.label_image_pixel_rerank_probe_mode,
            self.input_image_pixel_rerank_probe_mode,
        )
        self._apply_setting_hint(
            self.hint_image_pixel_rerank_time_window_sec,
            texts["setting_image_pixel_rerank_time_window_sec_hint"],
            self.label_image_pixel_rerank_time_window_sec,
            self.input_image_pixel_rerank_time_window_sec,
        )
        self._apply_setting_hint(
            self.hint_image_pixel_rerank_probe_step_sec,
            texts["setting_image_pixel_rerank_probe_step_sec_hint"],
            self.label_image_pixel_rerank_probe_step_sec,
            self.input_image_pixel_rerank_probe_step_sec,
        )
        self._apply_setting_hint(
            self.hint_image_search_fetch_multiplier,
            texts["setting_image_search_fetch_multiplier_hint"],
            self.label_image_search_fetch_multiplier,
            self.input_image_search_fetch_multiplier,
        )
        self._apply_setting_hint(
            self.hint_preview_seconds,
            texts["setting_preview_seconds_hint"],
            self.label_preview_seconds,
            self.input_preview_seconds,
        )
        self._apply_setting_hint(
            self.hint_thumb_width, texts["setting_thumb_width_hint"], self.label_thumb_width, self.input_thumb_width
        )
        self._apply_setting_hint(
            self.hint_thumb_height, texts["setting_thumb_height_hint"], self.label_thumb_height, self.input_thumb_height
        )
        self._apply_setting_hint(
            self.hint_export_video_silent,
            texts["setting_export_video_silent_hint"],
            self.label_export_video_silent,
            self.input_export_video_silent,
        )
        self._apply_setting_hint(
            self.hint_embedding_batch_size,
            texts["setting_embedding_batch_size_hint"],
            self.label_embedding_batch_size,
            self.input_embedding_batch_size,
        )
        self._apply_setting_hint(
            self.hint_indexing_video_workers,
            texts["setting_indexing_video_workers_hint"],
            self.label_indexing_video_workers,
            self.input_indexing_video_workers,
        )
        self._apply_setting_hint(
            self.hint_similarity_threshold,
            texts["setting_similarity_threshold_hint"],
            self.label_similarity_threshold,
            self.input_similarity_threshold,
        )
        self._apply_setting_hint(
            self.hint_min_chunk_size,
            texts["setting_min_chunk_size_hint"],
            self.label_min_chunk_size,
            self.input_min_chunk_size,
        )
        self._apply_setting_hint(
            self.hint_min_chunk_duration,
            texts["setting_min_chunk_duration_hint"],
            self.label_min_chunk_duration,
            self.input_min_chunk_duration,
        )
        self._apply_setting_hint(
            self.hint_prefer_gpu, texts["setting_prefer_gpu_hint"], self.label_prefer_gpu, self.input_prefer_gpu
        )
        self._apply_setting_hint(
            self.hint_inference_ep, texts["setting_inference_ep_hint"], self.label_inference_ep, self.input_inference_ep
        )
        self._apply_setting_hint(
            self.hint_experimental_hw_decode,
            texts["setting_experimental_hw_decode_hint"],
            self.label_experimental_hw_decode,
            self.input_experimental_hw_decode,
        )
        self._apply_setting_hint(
            self.hint_gpu_probe_unknown_keep_gpu,
            texts["setting_gpu_probe_unknown_keep_gpu_hint"],
            self.label_gpu_probe_unknown_keep_gpu,
            self.input_gpu_probe_unknown_keep_gpu,
        )
        self._apply_setting_hint(
            self.hint_auto_cleanup_missing_files,
            texts["setting_auto_cleanup_missing_files_hint"],
            self.label_auto_cleanup_missing_files,
            self.input_auto_cleanup_missing_files,
        )
        self._apply_setting_hint(
            self.hint_close_window_action,
            texts["setting_close_window_action_hint"],
            self.label_close_window_action,
            self.input_close_window_action,
        )
        self._apply_setting_hint(
            self.hint_agent_api_enabled,
            texts["setting_agent_api_enabled_hint"],
            self.label_agent_api_enabled,
            self.input_agent_api_enabled,
        )
        self._apply_setting_hint(
            self.hint_team_mode,
            texts.get(
                "setting_share_mode_hint",
                texts.get(
                    "setting_team_mode_hint",
                    "关闭 / 本机 Agent API / 服务机 / 用户机。选用户机会弹出地址框；保存设置后才生效。",
                ),
            ),
            self.label_team_mode,
            self.input_team_bundle,
        )
        self._apply_setting_hint(
            self.hint_active_model_profile,
            _fallback_text(
                texts,
                "setting_active_model_profile_hint",
                "切换后将使用该模型独立的数据目录与模型资源目录。",
                "Switching changes both model resources and model-scoped data paths.",
            ),
            self.label_active_model_profile,
            self.input_active_model_profile_bundle,
        )
        self.label_cloud_vl_enabled.setText(
            _fallback_text(texts, "setting_cloud_vl_enabled", "云嵌入备选", "Cloud embedding")
        )
        self.label_cloud_vl_api_key.setText(
            _fallback_text(texts, "setting_cloud_vl_api_key", "云嵌入 API Key", "Cloud embedding API key")
        )
        self.label_cloud_vl_dimension.setText(
            _fallback_text(texts, "setting_cloud_vl_dimension", "云嵌入维度", "Cloud embedding dimension")
        )
        self._apply_setting_hint(
            self.hint_cloud_vl_enabled,
            texts.get(
                "setting_cloud_vl_enabled_hint",
                "开启后，抽出的每一帧会以 JPEG 上传到你配置的云端计算向量。素材不再只留在本机。",
            ),
            self.label_cloud_vl_enabled,
            self.input_cloud_vl_enabled,
        )
        self._apply_setting_hint(
            self.hint_cloud_vl_api_key,
            texts.get(
                "setting_cloud_vl_api_key_hint",
                "北京地域的 DashScope Key。留空则沿用理解设置里通义千问视觉的 Key。",
            ),
            self.label_cloud_vl_api_key,
            self.input_cloud_vl_api_key,
        )
        self.input_cloud_vl_api_key.setPlaceholderText(
            texts.get("setting_cloud_vl_api_key_placeholder", "留空则沿用通义千问视觉 Key")
        )
        self._apply_setting_hint(
            self.hint_cloud_vl_dimension,
            texts.get(
                "setting_cloud_vl_dimension_hint",
                "写入该档案的向量维度，默认 2048。更改后是另一套空索引，需要重新同步。",
            ),
            self.label_cloud_vl_dimension,
            self.input_cloud_vl_dimension,
        )
        current_cloud_enabled = self.input_cloud_vl_enabled.currentData()
        self.input_cloud_vl_enabled.blockSignals(True)
        self.input_cloud_vl_enabled.clear()
        self.input_cloud_vl_enabled.addItem(
            texts.get("setting_cloud_vl_enabled_option_off", "关闭"), False
        )
        self.input_cloud_vl_enabled.addItem(
            texts.get("setting_cloud_vl_enabled_option_on", "开启"), True
        )
        restore_cloud = self.input_cloud_vl_enabled.findData(current_cloud_enabled)
        self.input_cloud_vl_enabled.setCurrentIndex(0 if restore_cloud < 0 else restore_cloud)
        self.input_cloud_vl_enabled.blockSignals(False)
        current_cloud_dim = self.input_cloud_vl_dimension.currentData()
        self.input_cloud_vl_dimension.blockSignals(True)
        self.input_cloud_vl_dimension.clear()
        for dimension in (256, 512, 768, 1024, 1536, 2048, 2560):
            self.input_cloud_vl_dimension.addItem(str(dimension), dimension)
        restore_dim = self.input_cloud_vl_dimension.findData(current_cloud_dim)
        default_dim = self.input_cloud_vl_dimension.findData(2048)
        if restore_dim >= 0:
            self.input_cloud_vl_dimension.setCurrentIndex(restore_dim)
        elif default_dim >= 0:
            self.input_cloud_vl_dimension.setCurrentIndex(default_dim)
        self.input_cloud_vl_dimension.blockSignals(False)
        self._apply_setting_hint(
            self.hint_data_root,
            texts["setting_data_root_hint"],
            self.label_data_root,
            self.input_data_root_bundle,
        )
        self._apply_setting_hint(
            self.hint_ffmpeg_path,
            texts["setting_ffmpeg_path_hint"],
            self.label_ffmpeg_path,
            self.input_ffmpeg_path_bundle,
        )
        self.hint_ffmpeg_active.setText(texts["setting_ffmpeg_active"].format(path=texts["setting_ffmpeg_unknown"]))
        self.hint_inference_backend.setText(
            texts["setting_inference_backend"].format(backend=texts["setting_inference_uninitialized"])
        )
        self.hint_inference_backend.setProperty("state", "neutral")
        self.btn_show_runtime_diagnostics.setText(texts.get("setting_show_runtime_diagnostics", "Diagnostics"))
        self.btn_export_logs.setText(texts.get("setting_export_logs", "Export logs"))
        self.hint_gpu_runtime.setText(texts["setting_gpu_runtime_link_only"])
        self.hint_gpu_runtime.setOpenExternalLinks(True)
        self.hint_gpu_runtime.setTextFormat(Qt.RichText)
        self.hint_gpu_runtime.setTextInteractionFlags(Qt.TextBrowserInteraction)
        self.hint_gpu_runtime.setVisible(False)
        self._apply_setting_hint(
            self.hint_model_dir,
            texts["setting_model_dir_hint"],
            self.label_model_dir,
            self.input_model_dir_bundle,
        )
        self._apply_setting_hint(
            self.hint_model_migrate,
            texts.get(
                "setting_model_migrate_hint",
                "把当前模型目录复制到一个空文件夹并切换过去。只改指向时，点上方模型目录右侧的图标。",
            ),
            self.label_model_migrate,
            self.input_model_migrate_bundle,
        )
        self._apply_setting_hint(
            self.hint_legacy_migration,
            texts.get(
                "setting_legacy_migration_hint",
                "将旧版 npy/faiss 导入 Lance（无需整库重算）。新用户一般无需操作。",
            ),
            self.label_legacy_migration,
            self.input_legacy_migration_bundle,
        )
        self._update_sampling_mode_visibility()
        self._update_frame_neighbor_rerank_visibility()
        self._update_image_pixel_probe_mode_visibility()
        for label in [
            self.label_fps,
            self.drill_chunk.label,
            self.label_lance_ann_enabled,
            self.label_frame_neighbor_rerank_enabled,
            self.label_frame_neighbor_rerank_top_n,
            self.label_frame_neighbor_rerank_window,
            self.label_image_pixel_rerank_top_n,
            self.label_image_pixel_rerank_probe_mode,
            self.label_image_pixel_rerank_time_window_sec,
            self.label_image_pixel_rerank_probe_step_sec,
            self.label_image_search_fetch_multiplier,
            self.label_preview_seconds,
            self.label_thumb_width,
            self.label_thumb_height,
            self.label_export_video_silent,
            self.label_embedding_batch_size,
            self.label_indexing_video_workers,
            self.label_similarity_threshold,
            self.label_min_chunk_size,
            self.label_min_chunk_duration,
            self.label_prefer_gpu,
            self.label_inference_ep,
            self.label_experimental_hw_decode,
            self.label_gpu_probe_unknown_keep_gpu,
            self.label_auto_cleanup_missing_files,
            self.label_close_window_action,
            self.label_agent_api_enabled,
            self.label_team_mode,
            self.label_mobile_bridge,
            self.label_active_model_profile,
            self.label_data_root,
            self.label_ffmpeg_path,
            self.label_model_dir,
            self.label_model_migrate,
            self.label_legacy_migration,
            self.label_pc_migrate,
        ]:
            self._configure_setting_label(label)
            label.setProperty("detailActive", False)
            repolish_widget(label)
        self._sync_setting_hint_tooltips()
        columns = getattr(self, "settings_columns", None)
        if columns is not None:
            columns.fit_labels()
        self._refresh_drill_summaries()
