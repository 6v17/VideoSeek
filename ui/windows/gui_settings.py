"""Settings page wiring — extracted from MainWindow to shrink gui.py."""

from __future__ import annotations

import os

from PySide6.QtCore import QEventLoop
from PySide6.QtWidgets import QApplication, QFileDialog

from ui.controllers.agent_api_controller import AgentApiController
from ui.controllers.team_mode_controller import TeamModeController

from src.app.config import (
    DEFAULT_CONFIG,
    get_configured_data_root,
    load_config,
    save_config,
)
from src.core.chunk_policy import CHUNK_POLICY_CUSTOM
from src.services.storage_service import (
    cleanup_old_data_root as cleanup_old_data_root_service,
    cleanup_old_model_dir as cleanup_old_model_dir_service,
)
from src.storage.config_store import get_effective_model_dir, resolve_provider_dir
from src.utils import (
    ensure_sampling_fps_rules_open_tail,
    normalize_sampling_fps_mode,
    normalize_sampling_fps_rules_text,
    resolve_sampling_fps,
    sync_ffmpeg_path_to_config,
    sync_model_dir_to_config,
    uniform_sampling_fps,
    validate_sampling_fps_rules_full_coverage,
)
from ui.dialogs import SamplingRulesDialog
from ui.dialogs.busy_progress import AppBusyDialog
from ui.threading_utils import shutdown_thread
from ui.workers import (
    PcMigrateWorker,
    StorageRootMigrateWorker,
    TeamConnectWorker,
    TeamServerLifecycleWorker,
)


class SettingsGuiMixin:
    """Load/save settings, data root, model dir, sampling UI; mixed into `MainWindow`."""

    def load_settings_values(self):
        self._settings_loading = True
        try:
            config = load_config()
        except Exception as exc:
            from src.app.logging_utils import note_swallowed
            note_swallowed(exc, 'ui/windows/gui_settings.py:48')
            self._settings_loading = False
            self.show_error_dialog(self.texts["settings_load_failed"], exc)
            return
        self._populate_model_profile_options(config)
        sampling_fps_mode = normalize_sampling_fps_mode(
            config.get("sampling_fps_mode", DEFAULT_CONFIG["sampling_fps_mode"])
        )
        self.settings_page.set_sampling_fps_mode(sampling_fps_mode)
        self.settings_page.input_fps.setValue(config.get("fps", DEFAULT_CONFIG["fps"]))
        sampling_rules = normalize_sampling_fps_rules_text(
            config.get("sampling_fps_rules", DEFAULT_CONFIG["sampling_fps_rules"])
        )
        if sampling_fps_mode == "dynamic" and not sampling_rules:
            sampling_rules = DEFAULT_CONFIG["sampling_fps_rules"]
        self.settings_page.set_sampling_fps_rules_text(sampling_rules)
        lance_ann_enabled = bool(config.get("lance_ann_enabled", DEFAULT_CONFIG["lance_ann_enabled"]))
        self.settings_page.input_lance_ann_enabled.setCurrentIndex(1 if lance_ann_enabled else 0)
        frame_neighbor_rerank_enabled = bool(
            config.get(
                "frame_neighbor_rerank_enabled",
                DEFAULT_CONFIG["frame_neighbor_rerank_enabled"],
            )
        )
        self.settings_page.input_frame_neighbor_rerank_enabled.setCurrentIndex(1 if frame_neighbor_rerank_enabled else 0)
        self.settings_page.input_frame_neighbor_rerank_top_n.setValue(
            int(
                config.get(
                    "frame_neighbor_rerank_top_n",
                    DEFAULT_CONFIG["frame_neighbor_rerank_top_n"],
                )
            )
        )
        self.settings_page.input_frame_neighbor_rerank_window.setValue(
            int(
                config.get(
                    "frame_neighbor_rerank_window",
                    DEFAULT_CONFIG["frame_neighbor_rerank_window"],
                )
            )
        )
        self.settings_page.input_image_pixel_rerank_top_n.setValue(
            int(
                config.get(
                    "image_pixel_rerank_top_n",
                    DEFAULT_CONFIG["image_pixel_rerank_top_n"],
                )
            )
        )
        probe_mode = str(
            config.get(
                "image_pixel_rerank_probe_mode",
                DEFAULT_CONFIG["image_pixel_rerank_probe_mode"],
            )
        ).strip().lower()
        probe_mode_index = self.settings_page.input_image_pixel_rerank_probe_mode.findData(probe_mode)
        self.settings_page.input_image_pixel_rerank_probe_mode.setCurrentIndex(
            0 if probe_mode_index < 0 else probe_mode_index
        )
        self.settings_page.input_image_pixel_rerank_time_window_sec.setValue(
            float(
                config.get(
                    "image_pixel_rerank_time_window_sec",
                    DEFAULT_CONFIG["image_pixel_rerank_time_window_sec"],
                )
            )
        )
        self.settings_page.input_image_pixel_rerank_probe_step_sec.setValue(
            float(
                config.get(
                    "image_pixel_rerank_probe_step_sec",
                    DEFAULT_CONFIG["image_pixel_rerank_probe_step_sec"],
                )
            )
        )
        self.settings_page.input_image_search_fetch_multiplier.setValue(
            int(
                config.get(
                    "image_search_fetch_multiplier",
                    DEFAULT_CONFIG["image_search_fetch_multiplier"],
                )
            )
        )
        self.settings_page.input_preview_seconds.setValue(
            config.get("preview_seconds", DEFAULT_CONFIG["preview_seconds"])
        )
        self.settings_page.input_thumb_width.setValue(
            config.get("thumb_width", DEFAULT_CONFIG["thumb_width"])
        )
        self.settings_page.input_thumb_height.setValue(
            config.get("thumb_height", DEFAULT_CONFIG["thumb_height"])
        )
        export_video_silent = bool(config.get("export_video_silent", DEFAULT_CONFIG["export_video_silent"]))
        self.settings_page.input_export_video_silent.setCurrentIndex(1 if export_video_silent else 0)
        self.settings_page.input_embedding_batch_size.setValue(
            int(config.get("embedding_batch_size", DEFAULT_CONFIG["embedding_batch_size"]))
        )
        self.settings_page.input_indexing_video_workers.setValue(
            int(config.get("indexing_video_workers", DEFAULT_CONFIG["indexing_video_workers"]))
        )
        from src.storage.config_store import get_image_search_mode

        if hasattr(self, "_refresh_search_panel_state"):
            self._refresh_search_panel_state()
        search_mode = str(config.get("search_mode", DEFAULT_CONFIG["search_mode"]) or "frame").strip().lower()
        text_mode_index = self.search_page.search_mode.findData(search_mode)
        if text_mode_index < 0:
            text_mode_index = self.search_page.search_mode.findData("frame")
        if text_mode_index >= 0:
            self.search_page.search_mode.blockSignals(True)
            self.search_page.search_mode.setCurrentIndex(text_mode_index)
            self.search_page.search_mode.blockSignals(False)
        image_search_mode = get_image_search_mode(config)
        image_mode_index = self.search_page.image_search_mode.findData(image_search_mode)
        if image_mode_index < 0:
            image_mode_index = self.search_page.image_search_mode.findData("frame")
        if image_mode_index >= 0:
            self.search_page.image_search_mode.blockSignals(True)
            self.search_page.image_search_mode.setCurrentIndex(image_mode_index)
            self.search_page.image_search_mode.blockSignals(False)
        self.settings_page.input_similarity_threshold.setValue(
            config.get("similarity_threshold", DEFAULT_CONFIG["similarity_threshold"])
        )
        self.settings_page.input_min_chunk_size.setValue(
            config.get("min_chunk_size", DEFAULT_CONFIG["min_chunk_size"])
        )
        self.settings_page.input_min_chunk_duration.setValue(
            config.get("min_chunk_duration", DEFAULT_CONFIG["min_chunk_duration"])
        )
        prefer_gpu = config.get("prefer_gpu", DEFAULT_CONFIG["prefer_gpu"])
        self.settings_page.input_prefer_gpu.setCurrentIndex(0 if prefer_gpu else 1)
        from src.core.cloud_vl_embedding import normalize_cloud_vl_settings

        cloud_vl = normalize_cloud_vl_settings(config.get("cloud_vl_embedding"))
        cloud_enabled_index = self.settings_page.input_cloud_vl_enabled.findData(bool(cloud_vl["enabled"]))
        self.settings_page.input_cloud_vl_enabled.setCurrentIndex(0 if cloud_enabled_index < 0 else cloud_enabled_index)
        self.settings_page.input_cloud_vl_api_key.setText(str(cloud_vl["api_key"] or ""))
        cloud_dim_index = self.settings_page.input_cloud_vl_dimension.findData(int(cloud_vl["dimension"]))
        if cloud_dim_index >= 0:
            self.settings_page.input_cloud_vl_dimension.setCurrentIndex(cloud_dim_index)
        inference_ep = str(config.get("inference_ep", DEFAULT_CONFIG["inference_ep"]) or "auto").strip().lower()
        ep_index = self.settings_page.input_inference_ep.findData(inference_ep)
        self.settings_page.input_inference_ep.setCurrentIndex(0 if ep_index < 0 else ep_index)
        experimental_hw_decode = bool(
            config.get("experimental_hw_decode", DEFAULT_CONFIG["experimental_hw_decode"])
        )
        self.settings_page.input_experimental_hw_decode.setCurrentIndex(1 if experimental_hw_decode else 0)
        gpu_probe_unknown_keep_gpu = bool(
            config.get("gpu_probe_unknown_keep_gpu", DEFAULT_CONFIG["gpu_probe_unknown_keep_gpu"])
        )
        self.settings_page.input_gpu_probe_unknown_keep_gpu.setCurrentIndex(1 if gpu_probe_unknown_keep_gpu else 0)
        auto_cleanup_missing_files = bool(
            config.get("auto_cleanup_missing_files", DEFAULT_CONFIG["auto_cleanup_missing_files"])
        )
        self.settings_page.input_auto_cleanup_missing_files.setCurrentIndex(1 if auto_cleanup_missing_files else 0)
        close_window_action = str(config.get("close_window_action", DEFAULT_CONFIG["close_window_action"]))
        tray_index = self.settings_page.input_close_window_action.findData("tray")
        self.settings_page.input_close_window_action.setCurrentIndex(
            tray_index if close_window_action == "tray" and tray_index >= 0 else 0
        )
        agent_api_enabled = bool(config.get("agent_api_enabled", DEFAULT_CONFIG["agent_api_enabled"]))
        self.settings_page.input_agent_api_enabled.setCurrentIndex(1 if agent_api_enabled else 0)
        # Unified share-mode combo: off / agent / server / client
        self._sync_team_mode_widgets_from_session(config)
        self.settings_page.input_data_root.setText(get_configured_data_root(config))
        self.settings_page.input_ffmpeg_path.setText(config.get("ffmpeg_path", DEFAULT_CONFIG["ffmpeg_path"]))
        self.settings_page.input_model_dir.setText(config.get("model_dir", DEFAULT_CONFIG["model_dir"]))
        self.push_inference_status()
        self._update_sampling_rules_feedback()
        self._update_sampling_preview()
        self._refresh_pending_cleanup_actions(config)
        self._settings_loading = False
        self._set_settings_dirty(False)
        self._refresh_team_mode_status()
        if hasattr(self, "_refresh_legacy_migration_settings_ui"):
            self._refresh_legacy_migration_settings_ui()
        if hasattr(self, "_refresh_search_precision_controls"):
            self._refresh_search_precision_controls()
        if hasattr(self, "_refresh_skip_edges_summary"):
            self._refresh_skip_edges_summary()
        if hasattr(self, "load_understanding_settings"):
            self.load_understanding_settings()

    def _resolve_share_mode(self, config=None) -> str:
        """Active UI mode: team role wins; else agent API preference; else off."""
        from src.services.team_mode_service import get_team_mode

        mode = get_team_mode()
        if mode in ("server", "client"):
            return mode
        cfg = config or load_config()
        if bool(cfg.get("agent_api_enabled", DEFAULT_CONFIG["agent_api_enabled"])):
            return "agent"
        return "off"

    def _sync_team_mode_widgets_from_session(self, config=None):
        config = config or load_config()
        share_mode = self._resolve_share_mode(config)
        page = self.settings_page
        page.input_team_mode.blockSignals(True)
        idx = page.input_team_mode.findData(share_mode)
        page.input_team_mode.setCurrentIndex(0 if idx < 0 else idx)
        page.input_team_mode.blockSignals(False)
        page.input_team_server_url.blockSignals(True)
        page.input_team_server_url.setText(str(config.get("team_server_url") or ""))
        page.input_team_server_url.blockSignals(False)
        # Keep hidden agent toggle aligned with combo (except server/client keep prior pref).
        if share_mode == "agent":
            page.input_agent_api_enabled.setCurrentIndex(1)
        elif share_mode == "off":
            page.input_agent_api_enabled.setCurrentIndex(0)
        self._update_share_mode_chrome(share_mode)

    def _preview_server_api_url(self) -> str:
        from src.services.team_mode_service import get_preferred_team_ports
        from src.services.team_paths import detect_lan_ip

        api_port, _media_port = get_preferred_team_ports()
        return f"http://{detect_lan_ip()}:{api_port}"

    def _preview_server_media_url(self) -> str:
        from src.services.team_mode_service import get_preferred_team_ports
        from src.services.team_paths import detect_lan_ip

        _api_port, media_port = get_preferred_team_ports()
        return f"http://{detect_lan_ip()}:{media_port}"

    def _update_share_mode_chrome(self, mode: str | None = None, *, pending: bool = False):
        """Show mode-specific controls under the share-mode combo."""
        if not hasattr(self, "settings_page"):
            return
        page = self.settings_page
        mode = str(mode or page.input_team_mode.currentData() or "off")
        page.share_agent_panel.setVisible(mode == "agent")
        page.share_client_panel.setVisible(mode == "client")
        page.btn_open_team_share.setVisible(mode == "server")
        page.share_server_panel.setVisible(mode == "server")
        if mode != "server" and page.team_share_dialog.isVisible():
            page.team_share_dialog.hide()

        if mode == "server":
            api_url = self._preview_server_api_url()
            if not pending and hasattr(self, "team_mode_controller"):
                from src.services.team_mode_service import get_team_mode

                if get_team_mode() == "server":
                    status = self.team_mode_controller.refresh_status()
                    api_url = str(status.get("api_base_url") or api_url).strip() or api_url
            page.input_team_share_url.setText(api_url)
            page.btn_copy_team_share_url.setEnabled(bool(api_url))
        elif mode == "client":
            url = str(page.input_team_server_url.text() or "").strip()
            if url:
                page.lbl_team_client_url.setText(
                    self.texts.get(
                        "setting_team_client_url_display",
                        "服务机：{url}",
                    ).format(url=url)
                )
            else:
                page.lbl_team_client_url.setText(
                    self.texts.get(
                        "setting_team_client_url_empty",
                        "尚未填写服务机地址",
                    )
                )
        elif mode == "agent":
            running = hasattr(self, "agent_api_controller") and self.agent_api_controller.is_running()
            page.btn_copy_agent_api_url.setEnabled(bool(running and not pending))
            page.btn_copy_agent_starter.setEnabled(bool(running and not pending))
            page.btn_copy_mcp_config.setEnabled(not pending)

    def _on_edit_team_client_url(self):
        from ui.dialogs.team_mode_dialog import prompt_team_client_url

        page = self.settings_page
        chosen = prompt_team_client_url(
            self,
            self.texts,
            initial_url=str(page.input_team_server_url.text() or "").strip(),
        )
        if chosen is None:
            return
        page.input_team_server_url.setText(chosen)
        self._mark_settings_dirty()
        self._update_share_mode_chrome("client", pending=True)
        page.lbl_team_status.setText(
            self.texts.get(
                "setting_team_status_client_pending",
                "待保存：用户机将连接上方地址",
            )
        )

    def _on_copy_team_share_url(self):
        page = self.settings_page
        url = str(page.input_team_share_url.text() or "").strip()
        if not url:
            return
        QApplication.clipboard().setText(url)
        page.lbl_status.setText(
            self.texts.get("setting_agent_api_copy_url_done", "已复制接口地址。")
        )

    def _on_team_mode_ui_changed(self, *_args):
        """Dropdown prepares pending role; chrome updates inline. Save applies."""
        if getattr(self, "_team_mode_ui_applying", False):
            return

        page = self.settings_page
        new_mode = str(page.input_team_mode.currentData() or "off")
        if new_mode == "agent":
            page.input_agent_api_enabled.setCurrentIndex(1)
        elif new_mode == "off":
            page.input_agent_api_enabled.setCurrentIndex(0)

        self._mark_settings_dirty()
        self._update_share_mode_chrome(new_mode, pending=True)

        if new_mode == "client":
            page.lbl_team_status.setText(
                self.texts.get(
                    "setting_team_status_client_pending",
                    "待保存：用户机将连接上方地址",
                )
            )
        elif new_mode == "server":
            page.lbl_team_status.setText(
                self.texts.get(
                    "setting_team_status_server_pending",
                    "待保存：启动服务机后，用户机填写上方 API 地址即可连接",
                )
            )
        elif new_mode == "agent":
            page.lbl_team_status.setText(
                self.texts.get(
                    "setting_team_status_agent_pending",
                    "待保存：开启本机 Agent API（仅本机可访问）",
                )
            )
        else:
            if self._resolve_share_mode() == "off":
                page.lbl_team_status.setText(
                    self.texts.get("setting_team_status_off", "已关闭")
                )
            else:
                page.lbl_team_status.setText(
                    self.texts.get(
                        "setting_team_status_off_pending",
                        "待保存：关闭接口",
                    )
                )

    def _team_switch_cancelled(self) -> bool:
        return bool(getattr(self, "_application_shutting_down", False))

    def _abandon_team_switch_workers(self):
        """Stop a team connect/lifecycle wait so quit cannot fall through into save_config."""
        for loop_name in ("_team_connect_loop", "_team_lifecycle_loop"):
            loop = getattr(self, loop_name, None)
            if loop is None:
                continue
            try:
                loop.quit()
            except Exception as exc:
                from src.app.logging_utils import note_swallowed

                note_swallowed(exc, "ui/windows/gui_settings.py:408")
                pass
        shutdown_thread(getattr(self, "_team_connect_worker", None), stop_first=True)
        shutdown_thread(getattr(self, "_team_lifecycle_worker", None), stop_first=True)

    def _on_team_connect_progress(self, phase):
        dialog = getattr(self, "_team_connect_dialog", None)
        if dialog is None:
            return
        key = str(phase or "").strip().lower()
        if key == "connecting":
            dialog.setLabelText(self.texts.get("setting_team_connecting", "正在连接服务机…"))
        else:
            dialog.setLabelText(
                self.texts.get("setting_team_loading_library", "正在加载共享片库与字幕库…")
            )

    def _on_team_connect_finished(self, payload):
        if self.sender() is not getattr(self, "_team_connect_worker", None):
            return
        box = getattr(self, "_team_connect_box", None)
        if box is not None:
            box["payload"] = dict(payload or {})
        loop = getattr(self, "_team_connect_loop", None)
        if loop is not None:
            loop.quit()

    def _on_team_connect_error(self, message):
        if self.sender() is not getattr(self, "_team_connect_worker", None):
            return
        box = getattr(self, "_team_connect_box", None)
        if box is not None:
            box["error"] = str(message or "").strip() or "connect failed"
        loop = getattr(self, "_team_connect_loop", None)
        if loop is not None:
            loop.quit()

    def _on_team_lifecycle_progress(self, phase):
        dialog = getattr(self, "_team_lifecycle_dialog", None)
        if dialog is None:
            return
        action = str(getattr(self, "_team_lifecycle_action", "") or "")
        dialog.setLabelText(self._team_server_progress_label(phase, action=action))

    def _on_team_lifecycle_finished(self, payload):
        if self.sender() is not getattr(self, "_team_lifecycle_worker", None):
            return
        box = getattr(self, "_team_lifecycle_box", None)
        if box is not None:
            box["status"] = dict(payload or {})
        loop = getattr(self, "_team_lifecycle_loop", None)
        if loop is not None:
            loop.quit()

    def _on_team_lifecycle_error(self, message):
        if self.sender() is not getattr(self, "_team_lifecycle_worker", None):
            return
        box = getattr(self, "_team_lifecycle_box", None)
        if box is not None:
            box["error"] = str(message or "").strip() or "server lifecycle failed"
        loop = getattr(self, "_team_lifecycle_loop", None)
        if loop is not None:
            loop.quit()

    def _apply_team_mode_from_ui(self):
        """Apply pending share mode from settings widgets (called from Save)."""
        if getattr(self, "_team_mode_ui_applying", False):
            return
        from src.services.team_mode_service import get_team_mode, set_session_team_mode
        from ui.dialogs.team_mode_dialog import prompt_team_client_url

        self._team_mode_ui_applying = True
        try:
            config = load_config()
            previous_team = get_team_mode()
            previous_share = self._resolve_share_mode(config)
            previous_url = str(config.get("team_server_url") or "").strip()
            previous_agent = bool(config.get("agent_api_enabled", DEFAULT_CONFIG["agent_api_enabled"]))
            new_mode = str(self.settings_page.input_team_mode.currentData() or "off")
            new_url = str(self.settings_page.input_team_server_url.text() or "").strip()

            # Persist agent preference from unified combo; team role stays session-only.
            if new_mode == "agent":
                config["agent_api_enabled"] = True
            elif new_mode == "off":
                config["agent_api_enabled"] = False
            else:
                # server/client: keep last local Agent preference for when team ends
                config["agent_api_enabled"] = previous_agent
            config["team_mode"] = "off"
            config["team_server_url"] = new_url
            save_config(config)
            self.settings_page.input_agent_api_enabled.setCurrentIndex(
                1 if config["agent_api_enabled"] else 0
            )

            if new_mode == "client" and not new_url:
                chosen = prompt_team_client_url(self, self.texts, initial_url=previous_url)
                if not chosen:
                    set_session_team_mode(previous_team)
                    config["team_server_url"] = previous_url
                    config["agent_api_enabled"] = previous_agent
                    save_config(config)
                    self._sync_team_mode_widgets_from_session(config)
                    self._apply_team_mode_settings(refresh_library=True)
                    self._apply_agent_api_settings()
                    return
                new_url = chosen
                self.settings_page.input_team_server_url.setText(new_url)
                config["team_server_url"] = new_url
                save_config(config)

            if new_mode == previous_share and (new_mode != "client" or new_url == previous_url):
                if new_mode == "server":
                    self._apply_team_mode_settings(refresh_library=False)
                    self._apply_agent_api_settings()
                elif new_mode == "agent":
                    set_session_team_mode("off")
                    self._apply_team_mode_settings(refresh_library=False)
                    self._apply_agent_api_settings()
                else:
                    self._refresh_team_mode_status()
                return

            title = self.texts.get("setting_share_mode", self.texts.get("setting_team_mode", "搜索接口"))
            label = self.texts.get("setting_team_connecting", "正在连接团队模式…")
            if new_mode == "server":
                label = self.texts.get("setting_team_starting_server", "正在启动服务机…")
            elif new_mode == "client":
                label = self.texts.get("setting_team_connecting", "正在连接服务机…")
            elif new_mode == "agent":
                label = self.texts.get("setting_agent_api_status_pending", "正在启动本机 Agent API…")
            elif new_mode == "off":
                label = self.texts.get("setting_team_stopping", "正在关闭…")

            dialog = AppBusyDialog(
                self,
                title=title,
                label=label,
                maximum=0,
                minimum_width=440,
            )
            dialog.show()
            try:
                api_port = int(config.get("team_api_port", 8765) or 8765)
                preload = {}
                status = None
                if new_mode == "client":
                    worker = TeamConnectWorker(new_mode, new_url, api_port=api_port)
                    loop = QEventLoop()
                    box = {"payload": None, "error": None}
                    self._team_connect_worker = worker
                    self._team_connect_loop = loop
                    self._team_connect_box = box
                    self._team_connect_dialog = dialog
                    worker.progress_signal.connect(self._on_team_connect_progress)
                    worker.finished_signal.connect(self._on_team_connect_finished)
                    worker.error_signal.connect(self._on_team_connect_error)
                    worker.start()
                    loop.exec()
                    self._team_connect_loop = None
                    shutdown_thread(worker, stop_first=True)
                    self._team_connect_worker = None
                    if self._team_switch_cancelled():
                        return
                    if box["error"]:
                        set_session_team_mode(previous_team)
                        config["team_server_url"] = previous_url
                        config["agent_api_enabled"] = previous_agent
                        save_config(config)
                        self._sync_team_mode_widgets_from_session(config)
                        fail_title = self.texts.get(
                            "setting_team_client_connect_failed_title",
                            "连接服务机失败",
                        )
                        fail_body = self.texts.get(
                            "setting_team_client_connect_failed_body",
                            "地址：{url}\n\n{detail}",
                        ).format(url=new_url or "—", detail=box["error"])
                        self.show_info_dialog(fail_title, fail_body, kind="warning")
                        self._apply_team_mode_settings(refresh_library=True)
                        self._apply_agent_api_settings()
                        return
                    preload = box["payload"] or {}

                # Session team role is only server/client; agent/off clear it.
                set_session_team_mode(new_mode if new_mode in ("server", "client") else "off")
                self._sync_team_mode_widgets_from_session(config)

                needs_server_lifecycle = new_mode == "server" or previous_team == "server"
                if needs_server_lifecycle and hasattr(self, "team_mode_controller"):
                    action = "start" if new_mode == "server" else "stop"
                    lifecycle = TeamServerLifecycleWorker(self.team_mode_controller, action)
                    life_loop = QEventLoop()
                    life_box = {"status": None, "error": None}
                    self._team_lifecycle_worker = lifecycle
                    self._team_lifecycle_loop = life_loop
                    self._team_lifecycle_box = life_box
                    self._team_lifecycle_dialog = dialog
                    self._team_lifecycle_action = action
                    lifecycle.progress_signal.connect(self._on_team_lifecycle_progress)
                    lifecycle.finished_signal.connect(self._on_team_lifecycle_finished)
                    lifecycle.error_signal.connect(self._on_team_lifecycle_error)
                    lifecycle.start()
                    life_loop.exec()
                    self._team_lifecycle_loop = None
                    shutdown_thread(lifecycle, stop_first=True)
                    self._team_lifecycle_worker = None
                    if self._team_switch_cancelled():
                        return
                    if life_box["error"]:
                        set_session_team_mode(previous_team)
                        config["agent_api_enabled"] = previous_agent
                        save_config(config)
                        self._sync_team_mode_widgets_from_session(config)
                        self.show_info_dialog(
                            self.texts.get("error_title", "Error"),
                            self.texts.get(
                                "setting_team_server_start_failed",
                                "服务机启动失败：\n{detail}",
                            ).format(detail=life_box["error"]),
                            kind="warning",
                        )
                        if hasattr(self, "team_mode_controller"):
                            # Best-effort restore previous role.
                            set_session_team_mode(previous_team)
                            self.team_mode_controller.apply_from_config()
                        self._apply_agent_api_settings()
                        self._refresh_team_mode_status()
                        return
                    status = life_box["status"]
                elif hasattr(self, "team_mode_controller"):
                    status = self.team_mode_controller.apply_from_config()

                if new_mode == "client" and hasattr(self, "apply_team_client_library_payload"):
                    self.apply_team_client_library_payload(preload)
                elif new_mode in ("server", "off", "agent") and hasattr(self, "refresh_library_table"):
                    # Leaving client or changing ownership may need library refresh.
                    if previous_share == "client" or new_mode == "server":
                        self.refresh_library_table()
                        if hasattr(self, "refresh_dialogue_library_table"):
                            self.refresh_dialogue_library_table()
                self._apply_agent_api_settings()
                self._refresh_team_mode_status(status)
                if new_mode == "server" and isinstance(status, dict):
                    if status.get("port_note"):
                        self.settings_page.lbl_status.setText(str(status.get("port_note")))
                    media_err = str(status.get("error") or "").strip()
                    if media_err:
                        # API may still be up for search; surface media failure so
                        # previews/thumbnails are not silently broken for clients.
                        self.show_info_dialog(
                            self.texts.get("error_title", "Error"),
                            self.texts.get(
                                "setting_team_media_start_failed",
                                "搜索服务已启动，但视频分享（nginx）失败，用户机将无法预览：\n{detail}",
                            ).format(detail=media_err),
                            kind="warning",
                        )
            finally:
                dialog.close()
        except Exception as exc:
            self.show_error_dialog(self.texts.get("settings_save_failed", "Save failed"), exc)
        finally:
            self._team_mode_ui_applying = False

    def _team_server_progress_label(self, phase: str, *, action: str = "start") -> str:
        key = str(phase or "").strip().lower()
        mapping = {
            "allocating_ports": self.texts.get(
                "setting_team_progress_allocating_ports", "正在检查可用端口…"
            ),
            "stopping_old": self.texts.get(
                "setting_team_progress_stopping_old", "正在停用旧接口…"
            ),
            "starting_media": self.texts.get(
                "setting_team_progress_starting_media", "正在启动视频分享…"
            ),
            "starting_api": self.texts.get(
                "setting_team_progress_starting_api", "正在启动搜索 API…"
            ),
            "starting_api_retry": self.texts.get(
                "setting_team_progress_starting_api_retry", "端口冲突，正在换端口重试…"
            ),
            "stopping_api": self.texts.get(
                "setting_team_progress_stopping_api", "正在关闭搜索 API…"
            ),
            "stopping_media": self.texts.get(
                "setting_team_progress_stopping_media", "正在关闭视频分享…"
            ),
            "restoring_agent": self.texts.get(
                "setting_team_progress_restoring_agent", "正在恢复本机 Agent API…"
            ),
            "ready": self.texts.get("setting_team_progress_ready", "即将完成…"),
        }
        if key in mapping:
            return mapping[key]
        if action == "stop":
            return self.texts.get("setting_team_stopping", "正在关闭服务机…")
        return self.texts.get("setting_team_starting_server", "正在启动服务机…")

    def _bind_settings_dirty_tracking(self):
        if self._settings_dirty_tracking_bound:
            return
        self._settings_dirty_tracking_bound = True
        editors = [
            self.settings_page.input_fps,
            self.settings_page.input_lance_ann_enabled,
            self.settings_page.input_frame_neighbor_rerank_enabled,
            self.settings_page.input_frame_neighbor_rerank_top_n,
            self.settings_page.input_frame_neighbor_rerank_window,
            self.settings_page.input_image_pixel_rerank_top_n,
            self.settings_page.input_image_pixel_rerank_probe_mode,
            self.settings_page.input_image_pixel_rerank_time_window_sec,
            self.settings_page.input_image_pixel_rerank_probe_step_sec,
            self.settings_page.input_image_search_fetch_multiplier,
            self.settings_page.input_preview_seconds,
            self.settings_page.input_thumb_width,
            self.settings_page.input_thumb_height,
            self.settings_page.input_export_video_silent,
            self.settings_page.input_embedding_batch_size,
            self.settings_page.input_indexing_video_workers,
            self.settings_page.input_similarity_threshold,
            self.settings_page.input_min_chunk_size,
            self.settings_page.input_min_chunk_duration,
            self.settings_page.input_prefer_gpu,
            self.settings_page.input_inference_ep,
            self.settings_page.input_experimental_hw_decode,
            self.settings_page.input_gpu_probe_unknown_keep_gpu,
            self.settings_page.input_auto_cleanup_missing_files,
            self.settings_page.input_close_window_action,
            self.settings_page.input_agent_api_enabled,
            # team_mode dirty is handled in _on_team_mode_ui_changed (after dialogs),
            # so cancelling the client URL dialog does not leave a false dirty state.
            self.settings_page.input_team_server_url,
            self.settings_page.input_active_model_profile,
            self.settings_page.input_data_root,
            self.settings_page.input_ffmpeg_path,
            self.settings_page.input_model_dir,
            self.settings_page.input_sampling_fps_mode,
            self.settings_page.input_sampling_fps_rules,
        ]
        for widget in editors:
            if hasattr(widget, "valueChanged"):
                widget.valueChanged.connect(self._mark_settings_dirty)
            elif hasattr(widget, "currentIndexChanged"):
                widget.currentIndexChanged.connect(self._mark_settings_dirty)
            elif hasattr(widget, "textChanged"):
                widget.textChanged.connect(self._mark_settings_dirty)

    def _mark_settings_dirty(self, *_args):
        if self._settings_loading:
            return
        self._set_settings_dirty(True)

    def _set_settings_dirty(self, dirty):
        dirty = bool(dirty)
        self._settings_dirty = dirty
        btn = self.settings_page.btn_save
        btn.setEnabled(dirty)
        # One primary on the settings action row. Dirty state is enabled/disabled,
        # so a clean form does not demote Save back to a ghost button.
        if btn.objectName() != "PrimaryButton":
            btn.setObjectName("PrimaryButton")
            style = btn.style()
            style.unpolish(btn)
            style.polish(btn)
            btn.update()

    def _populate_model_profile_options(self, config):
        models = dict(config.get("models") or {})
        profiles = [item for item in models.get("profiles", []) if isinstance(item, dict)]
        active_profile_id = str(models.get("active_profile", "") or "").strip()
        combo = self.settings_page.input_active_model_profile
        combo.blockSignals(True)
        combo.clear()
        for profile in profiles:
            profile_id = str(profile.get("id", "") or "").strip()
            if not profile_id:
                continue
            runtime = dict(profile.get("runtime") or {})
            provider = str(profile.get("provider", "") or "").strip()
            provider_dir = resolve_provider_dir(provider)
            model_variant = str(runtime.get("model_variant", "") or profile.get("model_variant", "") or "").strip()
            if not model_variant:
                model_variant = "vit-base-patch32"
            if provider == "qwen3_vl_embedding_cloud":
                display_name = str(profile.get("display_name") or "").strip() or "Qwen3-VL Embedding（云）"
            else:
                display_name = f"{provider_dir} / {model_variant}"
            combo.addItem(display_name, profile_id)
        if combo.count() == 0:
            combo.addItem(
                self.texts.get("model_profile_none", "No model imported"),
                "",
            )
            active_profile_id = ""
        index = combo.findData(active_profile_id)
        combo.setCurrentIndex(0 if index < 0 else index)
        combo.blockSignals(False)

    def _on_active_model_profile_changed(self, _index):
        config = load_config()
        selected_profile_id = str(self.settings_page.input_active_model_profile.currentData() or "").strip()
        models = dict(config.get("models") or {})
        profiles = [item for item in models.get("profiles", []) if isinstance(item, dict)]
        for profile in profiles:
            if str(profile.get("id", "") or "").strip() != selected_profile_id:
                continue
            runtime = dict(profile.get("runtime") or {})
            prefer_gpu = bool(runtime.get("prefer_gpu", DEFAULT_CONFIG["prefer_gpu"]))
            model_dir = str(runtime.get("model_dir", "") or "").strip() or config.get("model_dir", DEFAULT_CONFIG["model_dir"])
            self.settings_page.input_prefer_gpu.setCurrentIndex(0 if prefer_gpu else 1)
            self.settings_page.input_model_dir.setText(model_dir)
            cloud_selected = selected_profile_id == "qwen3_vl_embedding_cloud"
            cloud_index = self.settings_page.input_cloud_vl_enabled.findData(cloud_selected)
            if cloud_index >= 0:
                self.settings_page.input_cloud_vl_enabled.setCurrentIndex(cloud_index)
            break

    def save_settings(self):
        if not self._ensure_startup_migration_idle("feature_settings"):
            return
        try:
            config = load_config()
            current_data_root = get_configured_data_root(config)
            previous_fps = config.get("fps", DEFAULT_CONFIG["fps"] )
            previous_sampling_fps_mode = normalize_sampling_fps_mode(
                config.get("sampling_fps_mode", DEFAULT_CONFIG["sampling_fps_mode"])
            )
            previous_sampling_fps_rules = normalize_sampling_fps_rules_text(
                config.get("sampling_fps_rules", DEFAULT_CONFIG["sampling_fps_rules"])
            )
            previous_similarity_threshold = float(
                config.get("similarity_threshold", DEFAULT_CONFIG["similarity_threshold"])
            )
            previous_embedding_batch_size = int(
                config.get("embedding_batch_size", DEFAULT_CONFIG["embedding_batch_size"])
            )
            previous_min_chunk_size = int(config.get("min_chunk_size", DEFAULT_CONFIG["min_chunk_size"]))
            previous_min_chunk_duration = float(
                config.get("min_chunk_duration", DEFAULT_CONFIG["min_chunk_duration"])
            )
            previous_prefer_gpu = config.get("prefer_gpu", DEFAULT_CONFIG["prefer_gpu"])
            previous_inference_ep = str(
                config.get("inference_ep", DEFAULT_CONFIG["inference_ep"]) or "auto"
            ).strip().lower()
            previous_gpu_probe_unknown_keep_gpu = bool(
                config.get("gpu_probe_unknown_keep_gpu", DEFAULT_CONFIG["gpu_probe_unknown_keep_gpu"])
            )
            previous_lance_ann_enabled = bool(
                config.get("lance_ann_enabled", DEFAULT_CONFIG["lance_ann_enabled"])
            )
            previous_models = dict(config.get("models") or {})
            previous_active_profile_id = str(previous_models.get("active_profile", "") or "").strip()
            try:
                previous_effective_model_dir = str(get_effective_model_dir(config=config) or "").strip()
            except Exception as exc:
                from src.app.logging_utils import note_swallowed

                note_swallowed(exc, "ui/windows/gui_settings.py:897")
                previous_effective_model_dir = ""
            new_fps = self.settings_page.input_fps.value()
            new_sampling_fps_mode = normalize_sampling_fps_mode(
                self.settings_page.get_sampling_fps_mode()
            )
            user_sampling_fps_rules = normalize_sampling_fps_rules_text(
                self.settings_page.get_sampling_fps_rules_text()
            )
            new_sampling_fps_rules = user_sampling_fps_rules
            if new_sampling_fps_mode == "dynamic":
                new_sampling_fps_rules = ensure_sampling_fps_rules_open_tail(new_sampling_fps_rules, default_tail_fps=1)
            auto_tail_rule = ""
            if (
                new_sampling_fps_mode == "dynamic"
                and user_sampling_fps_rules
                and new_sampling_fps_rules != user_sampling_fps_rules
            ):
                auto_tail_rule = new_sampling_fps_rules[len(user_sampling_fps_rules):].lstrip(" ;")
            rules_valid, _ = validate_sampling_fps_rules_full_coverage(new_sampling_fps_rules)
            if new_sampling_fps_mode == "dynamic" and new_sampling_fps_rules and not rules_valid:
                self.settings_page.lbl_status.setText(self.texts["setting_sampling_fps_rules_invalid"] )
                self.show_info_dialog(
                    self.texts["error_title"],
                    self.texts["setting_sampling_fps_rules_invalid"],
                    kind="warning",
                )
                return
            new_similarity_threshold = float(self.settings_page.input_similarity_threshold.value())
            new_embedding_batch_size = int(self.settings_page.input_embedding_batch_size.value())
            new_indexing_video_workers = int(self.settings_page.input_indexing_video_workers.value())
            new_min_chunk_size = int(self.settings_page.input_min_chunk_size.value())
            new_min_chunk_duration = float(self.settings_page.input_min_chunk_duration.value())
            config["fps"] = new_fps
            config["sampling_fps_mode"] = new_sampling_fps_mode
            # Preserve the user's rule set even while fixed mode is active so
            # switching back to dynamic mode does not silently drop it.
            config["sampling_fps_rules"] = new_sampling_fps_rules
            config["lance_ann_enabled"] = bool(self.settings_page.input_lance_ann_enabled.currentData())
            config["frame_neighbor_rerank_enabled"] = bool(
                self.settings_page.input_frame_neighbor_rerank_enabled.currentData()
            )
            config["frame_neighbor_rerank_top_n"] = int(
                self.settings_page.input_frame_neighbor_rerank_top_n.value()
            )
            config["frame_neighbor_rerank_window"] = int(
                self.settings_page.input_frame_neighbor_rerank_window.value()
            )
            config["image_pixel_rerank_top_n"] = int(
                self.settings_page.input_image_pixel_rerank_top_n.value()
            )
            config["image_pixel_rerank_probe_mode"] = str(
                self.settings_page.input_image_pixel_rerank_probe_mode.currentData() or "index"
            )
            config["image_pixel_rerank_time_window_sec"] = float(
                self.settings_page.input_image_pixel_rerank_time_window_sec.value()
            )
            config["image_pixel_rerank_probe_step_sec"] = float(
                self.settings_page.input_image_pixel_rerank_probe_step_sec.value()
            )
            config["image_search_fetch_multiplier"] = int(
                self.settings_page.input_image_search_fetch_multiplier.value()
            )
            config["preview_seconds"] = self.settings_page.input_preview_seconds.value()
            config["thumb_width"] = self.settings_page.input_thumb_width.value()
            config["thumb_height"] = self.settings_page.input_thumb_height.value()
            config["export_video_silent"] = bool(self.settings_page.input_export_video_silent.currentData())
            config["embedding_batch_size"] = new_embedding_batch_size
            config["indexing_video_workers"] = new_indexing_video_workers
            config["similarity_threshold"] = new_similarity_threshold
            config["min_chunk_size"] = new_min_chunk_size
            config["min_chunk_duration"] = new_min_chunk_duration
            config["chunk_policy"] = CHUNK_POLICY_CUSTOM
            config["prefer_gpu"] = bool(self.settings_page.input_prefer_gpu.currentData())
            from src.core.cloud_vl_embedding import normalize_cloud_vl_settings

            previous_cloud_vl = normalize_cloud_vl_settings(config.get("cloud_vl_embedding"))
            cloud_vl_turning_on = (not previous_cloud_vl["enabled"]) and bool(
                self.settings_page.input_cloud_vl_enabled.currentData()
            )
            if cloud_vl_turning_on and not self.show_confirm_dialog(
                self.texts.get("setting_cloud_vl_confirm_title", "开启云嵌入"),
                self.texts.get(
                    "setting_cloud_vl_confirm_body",
                    "开启后，同步抽出的每一帧都会以 JPEG 上传到你配置的云端计算向量。素材不再只留在本机。",
                ),
                kind="warning",
                confirm_text=self.texts.get("setting_cloud_vl_confirm_ok", "仍然开启"),
                cancel_text=self.texts.get("setting_cloud_vl_confirm_cancel", "保持关闭"),
            ):
                off_index = self.settings_page.input_cloud_vl_enabled.findData(False)
                if off_index >= 0:
                    self.settings_page.input_cloud_vl_enabled.setCurrentIndex(off_index)
                profile_combo = self.settings_page.input_active_model_profile
                if str(profile_combo.currentData() or "") == "qwen3_vl_embedding_cloud":
                    restore_index = profile_combo.findData(previous_active_profile_id)
                    if restore_index >= 0:
                        profile_combo.setCurrentIndex(restore_index)
                return
            config["cloud_vl_embedding"] = normalize_cloud_vl_settings(
                {
                    "enabled": bool(self.settings_page.input_cloud_vl_enabled.currentData()),
                    "api_key": self.settings_page.input_cloud_vl_api_key.text().strip(),
                    "dimension": self.settings_page.input_cloud_vl_dimension.currentData() or 2048,
                    "model": previous_cloud_vl["model"],
                    "base_url": previous_cloud_vl["base_url"],
                    "previous_profile_id": previous_cloud_vl.get("previous_profile_id", ""),
                }
            )
            config["inference_ep"] = str(
                self.settings_page.input_inference_ep.currentData() or DEFAULT_CONFIG["inference_ep"]
            ).strip().lower()
            config["experimental_hw_decode"] = bool(
                self.settings_page.input_experimental_hw_decode.currentData()
            )
            config["gpu_probe_unknown_keep_gpu"] = bool(
                self.settings_page.input_gpu_probe_unknown_keep_gpu.currentData()
            )
            config["auto_cleanup_missing_files"] = bool(
                self.settings_page.input_auto_cleanup_missing_files.currentData()
            )
            config["close_window_action"] = str(
                self.settings_page.input_close_window_action.currentData() or "exit"
            )
            share_mode = str(self.settings_page.input_team_mode.currentData() or "off")
            if share_mode == "agent":
                config["agent_api_enabled"] = True
            elif share_mode == "off":
                config["agent_api_enabled"] = False
            else:
                # server/client: preserve last local Agent preference
                config["agent_api_enabled"] = bool(
                    self.settings_page.input_agent_api_enabled.currentData()
                )
            self.settings_page.input_agent_api_enabled.setCurrentIndex(
                1 if config["agent_api_enabled"] else 0
            )
            # Team role is session-only; never persist server/client.
            config["team_mode"] = "off"
            config["team_server_url"] = str(self.settings_page.input_team_server_url.text() or "").strip()
            selected_profile_id = str(self.settings_page.input_active_model_profile.currentData() or "").strip()
            models = config.get("models")
            if not isinstance(models, dict):
                models = {}
                config["models"] = models
            profiles = models.get("profiles")
            if not isinstance(profiles, list):
                profiles = []
                models["profiles"] = profiles
            if selected_profile_id:
                models["active_profile"] = selected_profile_id
            requested_data_root = self._normalize_requested_data_root(self.settings_page.input_data_root.text())
            config["ffmpeg_path"] = self.settings_page.input_ffmpeg_path.text().strip()
            config["model_dir"] = self.settings_page.input_model_dir.text().strip() or DEFAULT_CONFIG["model_dir"]
            if selected_profile_id:
                for idx, item in enumerate(profiles):
                    if not isinstance(item, dict):
                        continue
                    if str(item.get("id", "") or "").strip() != selected_profile_id:
                        continue
                    updated_item = dict(item)
                    runtime = dict(updated_item.get("runtime") or {})
                    runtime["prefer_gpu"] = config["prefer_gpu"]
                    runtime["model_dir"] = config["model_dir"]
                    updated_item["runtime"] = runtime
                    profiles[idx] = updated_item
                    break
            try:
                new_effective_model_dir = str(get_effective_model_dir(config=config) or "").strip()
            except Exception as exc:
                from src.app.logging_utils import note_swallowed

                note_swallowed(exc, "ui/windows/gui_settings.py:1033")
                new_effective_model_dir = ""
            profile_switched = bool(selected_profile_id) and selected_profile_id != previous_active_profile_id
            effective_model_dir_changed = (
                os.path.normcase(os.path.normpath(previous_effective_model_dir or ""))
                != os.path.normcase(os.path.normpath(new_effective_model_dir or ""))
            )
            migration_result = self._migrate_data_root_if_needed(current_data_root, requested_data_root)
            if migration_result is False:
                return
            config["data_root"] = requested_data_root
            if isinstance(migration_result, dict) and migration_result.get("migrated"):
                if migration_result.get("old_remaining"):
                    config["pending_cleanup_data_root"] = migration_result.get("old_data_root", "")
                else:
                    config.pop("pending_cleanup_data_root", None)
            save_config(config)
            saved_config = load_config()
            saved_active_profile_id = str((saved_config.get("models") or {}).get("active_profile") or "").strip()
            saved_cloud_vl = normalize_cloud_vl_settings(saved_config.get("cloud_vl_embedding"))
            if saved_active_profile_id and saved_active_profile_id != previous_active_profile_id:
                profile_switched = True
            if (
                bool(previous_cloud_vl.get("enabled")) != bool(saved_cloud_vl.get("enabled"))
                or int(previous_cloud_vl.get("dimension") or 0) != int(saved_cloud_vl.get("dimension") or 0)
            ):
                profile_switched = True
            self._populate_model_profile_options(saved_config)
            if previous_lance_ann_enabled != bool(config.get("lance_ann_enabled")):
                try:
                    from src.app.logging_utils import get_logger
                    from src.storage.config_store import get_local_model_asset_dirs
                    from src.storage.lance_store import (
                        drop_lance_vector_indexes,
                        ensure_lance_vector_indexes,
                        is_lance_ann_enabled,
                    )

                    base_dir = get_local_model_asset_dirs(config=config)["base_dir"]
                    if is_lance_ann_enabled(config):
                        ensure_lance_vector_indexes(base_dir, config=config)
                    else:
                        drop_lance_vector_indexes(base_dir)
                except Exception as exc:
                    get_logger("gui_settings").warning(
                        "ANN index maintain after settings save failed: %s", exc
                    )
            self._refresh_pending_cleanup_actions(config)
            self.settings_page.input_data_root.setText(get_configured_data_root(config))
            effective_rules = new_sampling_fps_rules if new_sampling_fps_mode == "dynamic" else ""
            fps_changed = (
                previous_fps != new_fps
                or previous_sampling_fps_mode != new_sampling_fps_mode
                or previous_sampling_fps_rules != effective_rules
            )
            chunk_changed = (
                previous_similarity_threshold != new_similarity_threshold
                or previous_min_chunk_size != new_min_chunk_size
                or previous_min_chunk_duration != new_min_chunk_duration
            )
            if (
                previous_prefer_gpu != config["prefer_gpu"]
                or previous_inference_ep != config["inference_ep"]
                or previous_gpu_probe_unknown_keep_gpu != config["gpu_probe_unknown_keep_gpu"]
                or previous_embedding_batch_size != config["embedding_batch_size"]
                or profile_switched
                or effective_model_dir_changed
                or previous_cloud_vl != normalize_cloud_vl_settings(config.get("cloud_vl_embedding"))
            ):
                from src.core.clip_embedding import reset_engine

                reset_engine()
            if not config["model_dir"]:
                synced_model_dir = sync_model_dir_to_config()
                if synced_model_dir:
                    self.settings_page.input_model_dir.setText(synced_model_dir)
            if not config["ffmpeg_path"]:
                synced_path = sync_ffmpeg_path_to_config()
                if synced_path:
                    self.settings_page.input_ffmpeg_path.setText(synced_path)
            self.check_runtime_resources(show_dialog=False)
            self.push_inference_status()
            if hasattr(self, "_refresh_understanding_ui"):
                self._refresh_understanding_ui()
            self._update_sampling_preview()
            if profile_switched:
                self.refresh_library_table()
            if profile_switched and hasattr(self, "refresh_search_presets_ui"):
                self.refresh_search_presets_ui()
            save_message = self._build_settings_save_message(fps_changed, chunk_changed)
            if auto_tail_rule:
                save_message = f"{save_message}\n\n{self.texts['sampling_rules_auto_tail_added'].format(rule=auto_tail_rule)}"
            if profile_switched:
                save_message = f"{save_message}\n\n{self.texts['model_profile_switched_rebuild_hint']}"
            if isinstance(migration_result, dict) and migration_result.get("migrated"):
                save_message = f"{save_message}\n\n{self._build_data_root_migration_message(migration_result, requested_data_root)}"
            self.settings_page.lbl_status.setText(save_message)
            self.show_info_dialog(self.texts["success_title"], save_message, kind="success")
            if isinstance(migration_result, dict) and migration_result.get("migrated"):
                self._offer_cleanup_old_after_storage_migrate("data", migration_result)
            self._set_settings_dirty(False)
            # Unified share-mode apply owns Agent API + team server/client startup.
            self._apply_team_mode_from_ui()
        except Exception as exc:
            detail = str(exc or "").strip()
            if "Data migration failed" in detail or "migration failed" in detail.lower():
                self.show_error_dialog(self.texts.get("data_root_move_failed", self.texts["settings_save_failed"]), exc)
            else:
                self.show_error_dialog(self.texts["settings_save_failed"], exc)

    def _apply_agent_api_settings(self):
        if not hasattr(self, "agent_api_controller"):
            return
        from src.web.agent_api import is_agent_api_enabled
        from src.services.team_mode_service import get_team_mode

        if get_team_mode() == "server":
            self.agent_api_controller.stop()
            self._refresh_agent_api_status()
            return
        if is_agent_api_enabled():
            url = self.agent_api_controller.start()
            if not url:
                self.show_info_dialog(
                    self.texts["error_title"],
                    self.texts.get("setting_agent_api_start_failed", "Failed to start local API."),
                    kind="warning",
                )
        else:
            self.agent_api_controller.stop()
        self._refresh_agent_api_status()

    def _apply_team_mode_settings(self, *, refresh_library: bool = True):
        if not hasattr(self, "team_mode_controller"):
            return
        status = self.team_mode_controller.apply_from_config()
        self._refresh_team_mode_status(status)
        # Library data source follows team_mode; refresh so 用户机 shows the
        # shared tree without requiring an app restart. Callers that already
        # refreshed (startup) should pass refresh_library=False.
        if refresh_library and hasattr(self, "refresh_library_table"):
            self.refresh_library_table()
        if hasattr(self, "_refresh_skip_edges_summary"):
            self._refresh_skip_edges_summary()

    def _refresh_team_mode_status(self, status=None):
        if not hasattr(self, "settings_page"):
            return
        page = self.settings_page
        from src.services.team_mode_service import get_team_mode

        team = get_team_mode()
        combo_mode = str(page.input_team_mode.currentData() or "off")

        if team == "server" or combo_mode == "server":
            if status is None and hasattr(self, "team_mode_controller") and team == "server":
                status = self.team_mode_controller.refresh_status()
            status = status or {}
            api = str(status.get("api_base_url") or self._preview_server_api_url()).strip()
            media = str(status.get("media_base_url") or self._preview_server_media_url()).strip()
            err = str(status.get("error") or "").strip()
            mounts = int(len(status.get("mounts") or []))
            if team == "server":
                text = self.texts.get(
                    "setting_team_status_server",
                    "服务机已启动 · 视频 {media} · 挂载库 {n}",
                ).format(api=api, media=media, n=mounts)
                note = str(status.get("port_note") or "").strip()
                if note:
                    text = f"{text}\n{note}"
                if err and err != note:
                    text = f"{text}\n{err}"
            else:
                text = self.texts.get(
                    "setting_team_status_server_pending",
                    "待保存：启动服务机后，用户机填写上方 API 地址即可连接",
                )
            page.lbl_team_status.setText(text)
            self._update_share_mode_chrome("server", pending=team != "server")
            page.input_team_server_url.hide()
            return

        if team == "client" or combo_mode == "client":
            url = str(page.input_team_server_url.text() or "").strip()
            if status is None and hasattr(self, "team_mode_controller") and team == "client":
                status = self.team_mode_controller.refresh_status()
            status = status or {}
            url = str(status.get("server_url") or url).strip()
            if url:
                page.input_team_server_url.blockSignals(True)
                page.input_team_server_url.setText(url)
                page.input_team_server_url.blockSignals(False)
            if team == "client":
                page.lbl_team_status.setText(
                    self.texts.get("setting_team_status_client", "用户机 · 已连接")
                )
            else:
                page.lbl_team_status.setText(
                    self.texts.get(
                        "setting_team_status_client_pending",
                        "待保存：用户机将连接上方地址",
                    )
                )
            self._update_share_mode_chrome("client", pending=team != "client")
            page.input_team_server_url.hide()
            return

        running = hasattr(self, "agent_api_controller") and self.agent_api_controller.is_running()
        cfg = load_config()
        agent_pref = bool(cfg.get("agent_api_enabled", DEFAULT_CONFIG["agent_api_enabled"]))
        if combo_mode == "agent" or (combo_mode == "off" and agent_pref):
            if running:
                page.lbl_team_status.setText(
                    self.texts.get(
                        "setting_team_status_agent",
                        "本机 Agent API · {url}",
                    ).format(url=self.agent_api_controller.get_base_url())
                )
            elif combo_mode == "agent" and bool(getattr(self, "_settings_dirty", False)):
                page.lbl_team_status.setText(
                    self.texts.get(
                        "setting_team_status_agent_pending",
                        "待保存：开启本机 Agent API（仅本机可访问）",
                    )
                )
            else:
                page.lbl_team_status.setText(
                    self.texts.get(
                        "setting_team_status_agent_stopped",
                        "本机 Agent API · 未启动",
                    )
                )
            self._update_share_mode_chrome(
                "agent",
                pending=not running or bool(getattr(self, "_settings_dirty", False)),
            )
        else:
            page.lbl_team_status.setText(
                self.texts.get("setting_team_status_off", "已关闭")
            )
            self._update_share_mode_chrome("off")
        page.input_team_server_url.hide()

    def _refresh_agent_api_status(self):
        # Status lives on the unified share-mode row now.
        self._refresh_team_mode_status()

    def _build_agent_starter_text(self) -> str:
        if not hasattr(self, "agent_api_controller") or not self.agent_api_controller.is_running():
            return ""
        from src.services.agent_starter_service import build_agent_starter_text
        from src.web.agent_api import build_health_payload

        base_url = self.agent_api_controller.get_base_url()
        health = build_health_payload()
        locale = getattr(self, "language", "zh") or "zh"
        return build_agent_starter_text(base_url, health, locale=locale)

    def _current_share_api_url(self) -> str:
        from src.services.team_mode_service import get_team_mode

        if get_team_mode() == "server" and hasattr(self, "team_mode_controller"):
            status = self.team_mode_controller.refresh_status()
            return str(status.get("api_base_url") or "").strip()
        if hasattr(self, "agent_api_controller") and self.agent_api_controller.is_running():
            return str(self.agent_api_controller.get_base_url() or "").strip()
        return ""

    def copy_agent_api_url(self):
        url = self._current_share_api_url()
        if not url:
            return
        QApplication.clipboard().setText(url)
        self.settings_page.lbl_status.setText(
            self.texts.get("setting_agent_api_copy_url_done", "Interface URL copied.")
        )

    def copy_agent_starter(self):
        starter = self._build_agent_starter_text()
        if not starter:
            self.settings_page.lbl_status.setText(
                self.texts.get(
                    "setting_agent_api_starter_unavailable",
                    "API is not running; cannot build setup notes.",
                )
            )
            return
        QApplication.clipboard().setText(starter)
        self.settings_page.lbl_status.setText(
            self.texts.get(
                "setting_agent_api_copy_starter_done",
                "Setup notes copied.",
            )
        )

    def copy_mcp_config(self):
        from src.web.mcp_server import cursor_mcp_config_text

        self._enable_local_agent_api_for_mcp()
        QApplication.clipboard().setText(cursor_mcp_config_text())
        self.settings_page.lbl_status.setText(
            self.texts.get(
                "setting_agent_api_copy_mcp_done",
                "MCP config copied.",
            )
        )

    def _enable_local_agent_api_for_mcp(self) -> None:
        """Turning on MCP is the consent to open the loopback search API."""
        share_mode = str(self.settings_page.input_team_mode.currentData() or "off")
        if share_mode in {"server", "client"}:
            return
        config = load_config()
        config["agent_api_enabled"] = True
        save_config(config)
        page = self.settings_page
        page.input_agent_api_enabled.setCurrentIndex(1)
        agent_index = page.input_team_mode.findData("agent")
        if agent_index >= 0:
            page.input_team_mode.blockSignals(True)
            page.input_team_mode.setCurrentIndex(agent_index)
            page.input_team_mode.blockSignals(False)
        self._update_share_mode_chrome("agent")
        self._apply_agent_api_settings()

    def reset_settings(self):
        try:
            if not self.show_confirm_dialog(
                self.texts["confirm_title"],
                self.texts.get("reset_settings_confirm", "Restore parameter defaults now?"),
            ):
                self.settings_page.lbl_status.setText(self.texts["settings_hint"])
                return
            config = load_config()
            current_data_root = get_configured_data_root(config)
            previous_prefer_gpu = config.get("prefer_gpu", DEFAULT_CONFIG["prefer_gpu"])
            previous_inference_ep = str(
                config.get("inference_ep", DEFAULT_CONFIG["inference_ep"]) or "auto"
            ).strip().lower()
            preserved_values = {
                "theme": config.get("theme"),
                "language": config.get("language"),
                "data_root": config.get("data_root"),
                "model_dir": config.get("model_dir"),
                "ffmpeg_path": config.get("ffmpeg_path"),
                "models": config.get("models"),
                "pending_cleanup_data_root": config.get("pending_cleanup_data_root"),
                "pending_cleanup_model_dir": config.get("pending_cleanup_model_dir"),
            }
            for key, value in DEFAULT_CONFIG.items():
                if key in {
                    "theme",
                    "language",
                    "data_root",
                    "model_dir",
                    "ffmpeg_path",
                    "models",
                    "pending_cleanup_data_root",
                    "pending_cleanup_model_dir",
                }:
                    continue
                config[key] = value
            config.update({k: v for k, v in preserved_values.items() if v is not None})
            requested_data_root = self._normalize_requested_data_root(str(config.get("data_root", current_data_root) or current_data_root))
            migration_result = None
            save_config(config)
            self._refresh_pending_cleanup_actions(config)
            if (
                previous_prefer_gpu != config.get("prefer_gpu", DEFAULT_CONFIG["prefer_gpu"])
                or previous_inference_ep
                != str(config.get("inference_ep", DEFAULT_CONFIG["inference_ep"]) or "auto").strip().lower()
            ):
                from src.core.clip_embedding import reset_engine

                reset_engine()
            synced_model_dir = sync_model_dir_to_config()
            synced_path = sync_ffmpeg_path_to_config()
            self.load_settings_values()
            if hasattr(self, "load_understanding_settings"):
                self.load_understanding_settings()
            if synced_model_dir:
                self.settings_page.input_model_dir.setText(synced_model_dir)
            if synced_path:
                self.settings_page.input_ffmpeg_path.setText(synced_path)
            self.check_runtime_resources(show_dialog=False)
            self.push_inference_status()
            self._update_sampling_preview()
            reset_message = self.texts["reset_settings_done"]
            if isinstance(migration_result, dict) and migration_result.get("migrated"):
                reset_message = f"{reset_message}\n\n{self._build_data_root_migration_message(migration_result, requested_data_root)}"
            self.settings_page.lbl_status.setText(reset_message)
            self.show_info_dialog(self.texts["success_title"], reset_message, kind="success")
            self._apply_agent_api_settings()
        except Exception as exc:
            self.show_error_dialog(self.texts["settings_save_failed"], exc)

    def _normalize_requested_data_root(self, raw_value):
        value = str(raw_value or "").strip()
        if not value:
            value = DEFAULT_CONFIG["data_root"]
        return os.path.normpath(os.path.abspath(os.path.expanduser(value)))

    def _run_storage_root_migration(self, kind: str, target_root: str):
        """Run data/model migrate on a worker thread with a modal progress dialog."""
        kind_key = str(kind or "").strip().lower()
        if kind_key == "model":
            title = self.texts.get("model_root_move_progress_title", self.texts.get("migrate_model_root", "模型搬家"))
            label = self.texts.get("model_root_move_progress_label", "正在复制模型文件，请稍候…")
        else:
            title = self.texts.get("data_root_move_progress_title", self.texts.get("browse_data_root", "数据搬家"))
            label = self.texts.get("data_root_move_progress_label", "正在复制数据文件，请稍候…")

        dialog = AppBusyDialog(
            self,
            title=title,
            label=label,
            maximum=100,
            minimum_width=460,
        )
        dialog.setValue(0)
        dialog.show()
        QApplication.processEvents()

        worker = StorageRootMigrateWorker(kind_key, target_root)
        loop = QEventLoop()
        box = {"result": None, "error": None}

        def _on_progress(value, text):
            dialog.setValue(max(0, min(100, int(value))))
            message = str(text or "").strip()
            if message:
                dialog.setLabelText(message)

        def _on_finished(payload):
            box["result"] = dict(payload or {})
            dialog.setValue(100)
            loop.quit()

        def _on_error(message):
            box["error"] = str(message or "").strip() or "migration failed"
            loop.quit()

        worker.progress_signal.connect(_on_progress)
        worker.finished_signal.connect(_on_finished)
        worker.error_signal.connect(_on_error)
        worker.start()
        loop.exec()
        shutdown_thread(worker)
        dialog.close()
        if box["error"]:
            raise RuntimeError(box["error"])
        return box["result"] or {}

    def _migrate_data_root_if_needed(self, current_data_root, requested_data_root):
        if os.path.normcase(requested_data_root) == os.path.normcase(current_data_root):
            return None
        confirmed = self.show_confirm_dialog(
            self.texts["confirm_title"],
            self.texts["data_root_move_confirm"].format(path=requested_data_root),
        )
        if not confirmed:
            self.settings_page.lbl_status.setText(self.texts["settings_hint"])
            return False
        return self._run_storage_root_migration("data", requested_data_root)

    def _build_data_root_migration_message(self, migration_result, fallback_new_path):
        result = dict(migration_result or {})
        old_path = str(result.get("old_data_root", "") or "").strip()
        new_path = str(result.get("new_data_root", "") or "").strip() or str(fallback_new_path or "").strip()
        mode = str(result.get("transfer_mode", "") or "").strip().lower()
        if mode == "move":
            template = self.texts.get("data_root_move_success_moved_detail", "") or self.texts.get(
                "data_root_move_success_detail", ""
            )
        elif mode == "copy":
            template = self.texts.get("data_root_move_success_copied_detail", "") or self.texts.get(
                "data_root_move_success_detail", ""
            )
        else:
            template = self.texts.get("data_root_move_success_detail", "")
        if old_path and new_path and template:
            return template.format(old_path=old_path, new_path=new_path)
        return self.texts["data_root_move_success"].format(path=new_path or fallback_new_path)

    def _offer_cleanup_old_after_storage_migrate(self, kind: str, migration_result):
        """After a cross-volume copy, ask once whether to delete the leftover old tree."""
        result = dict(migration_result or {})
        if not result.get("migrated") or not result.get("old_remaining"):
            return
        kind_key = str(kind or "").strip().lower()
        config = load_config()
        try:
            if kind_key == "model":
                old_path = str(result.get("old_model_dir", "") or "").strip()
                if not old_path or not os.path.exists(old_path):
                    return
                prompt = self.texts.get("model_root_move_delete_old_confirm", "").format(path=old_path)
                if not prompt or not self.show_confirm_dialog(self.texts["confirm_title"], prompt, kind="warning"):
                    self._refresh_pending_cleanup_actions(config)
                    return
                active = get_effective_model_dir(config=config)
                cleanup_result = cleanup_old_model_dir_service(old_path, active_model_dir=active)
                config.pop("pending_cleanup_model_dir", None)
                save_config(config)
                self._refresh_pending_cleanup_actions(config)
                if cleanup_result.get("cleaned"):
                    message = self.texts["cleanup_old_model_dir_done"].format(
                        path=cleanup_result.get("old_model_dir", old_path)
                    )
                    self.settings_page.lbl_status.setText(message)
                    self.show_info_dialog(self.texts["success_title"], message, kind="success")
                return

            old_path = str(result.get("old_data_root", "") or "").strip()
            if not old_path:
                return
            old_data_dir = str(result.get("old_data_dir", "") or "").strip()
            if old_data_dir and not os.path.exists(old_data_dir):
                return
            prompt = self.texts.get("data_root_move_delete_old_confirm", "").format(path=old_path)
            if not prompt or not self.show_confirm_dialog(self.texts["confirm_title"], prompt, kind="warning"):
                self._refresh_pending_cleanup_actions(config)
                return
            active_root = get_configured_data_root(config)
            cleanup_result = cleanup_old_data_root_service(old_path, active_data_root=active_root)
            config.pop("pending_cleanup_data_root", None)
            save_config(config)
            self._refresh_pending_cleanup_actions(config)
            if cleanup_result.get("cleaned"):
                message = self.texts["cleanup_old_data_root_done"].format(
                    path=cleanup_result.get("old_data_dir", old_path)
                )
                self.settings_page.lbl_status.setText(message)
                self.show_info_dialog(self.texts["success_title"], message, kind="success")
        except Exception as exc:
            key = "cleanup_old_model_dir_failed" if kind_key == "model" else "cleanup_old_data_root_failed"
            self.show_error_dialog(self.texts.get(key, key), exc)

    def _browse_data_root(self):
        current_path = self._normalize_requested_data_root(self.settings_page.input_data_root.text())
        selected_path = QFileDialog.getExistingDirectory(
            self,
            self.texts["browse_folder"],
            current_path,
        )
        if not selected_path:
            return
        self.settings_page.input_data_root.setText(os.path.normpath(selected_path))

    def _get_pending_cleanup_data_root(self, config=None):
        current_config = dict(config or load_config())
        pending_root = str(current_config.get("pending_cleanup_data_root", "") or "").strip()
        if not pending_root:
            return ""
        pending_root = self._normalize_requested_data_root(pending_root)
        active_root = get_configured_data_root(current_config)
        if os.path.normcase(pending_root) == os.path.normcase(active_root):
            return ""
        return pending_root

    def _refresh_pending_cleanup_action(self, config=None):
        pending_root = self._get_pending_cleanup_data_root(config)
        self.settings_page.btn_cleanup_old_data_root.setVisible(bool(pending_root))
        if pending_root:
            self.settings_page.btn_cleanup_old_data_root.setToolTip(
                self.texts["cleanup_old_data_root_pending"].format(path=pending_root)
            )
        else:
            self.settings_page.btn_cleanup_old_data_root.setToolTip("")
        return pending_root

    def _get_pending_cleanup_model_dir(self, config=None):
        current_config = dict(config or load_config())
        pending = str(current_config.get("pending_cleanup_model_dir", "") or "").strip()
        if not pending:
            return ""
        pending = os.path.normpath(os.path.abspath(os.path.expanduser(pending)))
        try:
            active = get_effective_model_dir(config=current_config)
        except Exception:
            return pending
        active_norm = os.path.normpath(os.path.abspath(os.path.expanduser(str(active or "").strip())))
        if pending and active_norm and os.path.normcase(pending) == os.path.normcase(active_norm):
            return ""
        return pending

    def _refresh_pending_cleanup_model_action(self, config=None):
        pending_path = self._get_pending_cleanup_model_dir(config)
        self.settings_page.btn_cleanup_old_model_dir.setVisible(bool(pending_path))
        if pending_path:
            self.settings_page.btn_cleanup_old_model_dir.setToolTip(
                self.texts["cleanup_old_model_dir_pending"].format(path=pending_path)
            )
        else:
            self.settings_page.btn_cleanup_old_model_dir.setToolTip("")
        return pending_path

    def _refresh_pending_cleanup_actions(self, config=None):
        self._refresh_pending_cleanup_action(config)
        self._refresh_pending_cleanup_model_action(config)

    def cleanup_old_data_root(self):
        config = load_config()
        current_data_root = get_configured_data_root(config)
        target_root = self._get_pending_cleanup_data_root(config)
        try:
            if not target_root:
                message = self.texts["cleanup_old_data_root_unavailable"]
                self.settings_page.lbl_status.setText(message)
                self.show_info_dialog(self.texts["warning_title"], message, kind="warning")
                self._refresh_pending_cleanup_actions(config)
                return

            if os.path.normcase(target_root) == os.path.normcase(current_data_root):
                message = self.texts["cleanup_old_data_root_active_error"].format(path=target_root)
                self.settings_page.lbl_status.setText(message)
                self.show_info_dialog(self.texts["warning_title"], message, kind="warning")
                return

            if not self.show_confirm_dialog(
                self.texts["confirm_title"],
                self.texts["cleanup_old_data_root_confirm"].format(path=target_root),
                kind="warning",
            ):
                self.settings_page.lbl_status.setText(self.texts["settings_hint"])
                return

            if not self.show_confirm_dialog(
                self.texts["confirm_title"],
                self.texts["cleanup_old_data_root_confirm_again"].format(
                    path=target_root,
                    active_path=current_data_root,
                ),
                kind="warning",
            ):
                self.settings_page.lbl_status.setText(self.texts["settings_hint"])
                return

            result = cleanup_old_data_root_service(target_root, active_data_root=current_data_root)
            config.pop("pending_cleanup_data_root", None)
            save_config(config)
            self._refresh_pending_cleanup_actions(config)
            if result.get("cleaned"):
                message = self.texts["cleanup_old_data_root_done"].format(path=result.get("old_data_dir", target_root))
                self.settings_page.lbl_status.setText(message)
                self.show_info_dialog(self.texts["success_title"], message, kind="success")
                return

            message = self.texts["cleanup_old_data_root_missing"].format(path=result.get("old_data_dir", target_root))
            self.settings_page.lbl_status.setText(message)
            self.show_info_dialog(self.texts["warning_title"], message, kind="warning")
        except Exception as exc:
            self.show_error_dialog(self.texts["cleanup_old_data_root_failed"], exc)

    def cleanup_old_model_dir(self):
        config = load_config()
        target_dir = self._get_pending_cleanup_model_dir(config)
        try:
            active_dir = get_effective_model_dir(config=config)
        except Exception as exc:
            from src.app.logging_utils import note_swallowed
            note_swallowed(exc, 'ui/windows/gui_settings.py:1595')
            self.show_error_dialog(self.texts["cleanup_old_model_dir_failed"], exc)
            return
        try:
            if not target_dir:
                message = self.texts["cleanup_old_model_dir_unavailable"]
                self.settings_page.lbl_status.setText(message)
                self.show_info_dialog(self.texts["warning_title"], message, kind="warning")
                self._refresh_pending_cleanup_actions(config)
                return

            if os.path.normcase(target_dir) == os.path.normcase(os.path.normpath(active_dir)):
                message = self.texts["cleanup_old_model_dir_active_error"].format(path=target_dir)
                self.settings_page.lbl_status.setText(message)
                self.show_info_dialog(self.texts["warning_title"], message, kind="warning")
                return

            if not self.show_confirm_dialog(
                self.texts["confirm_title"],
                self.texts["cleanup_old_model_dir_confirm"].format(path=target_dir),
                kind="warning",
            ):
                self.settings_page.lbl_status.setText(self.texts["settings_hint"])
                return

            if not self.show_confirm_dialog(
                self.texts["confirm_title"],
                self.texts["cleanup_old_model_dir_confirm_again"].format(
                    path=target_dir,
                    active_path=active_dir,
                ),
                kind="warning",
            ):
                self.settings_page.lbl_status.setText(self.texts["settings_hint"])
                return

            result = cleanup_old_model_dir_service(target_dir, active_model_dir=active_dir)
            config.pop("pending_cleanup_model_dir", None)
            save_config(config)
            self._refresh_pending_cleanup_actions(config)
            if result.get("cleaned"):
                message = self.texts["cleanup_old_model_dir_done"].format(
                    path=result.get("old_model_dir", target_dir)
                )
                self.settings_page.lbl_status.setText(message)
                self.show_info_dialog(self.texts["success_title"], message, kind="success")
                return

            message = self.texts["cleanup_old_model_dir_missing"].format(
                path=result.get("old_model_dir", target_dir)
            )
            self.settings_page.lbl_status.setText(message)
            self.show_info_dialog(self.texts["warning_title"], message, kind="warning")
        except Exception as exc:
            self.show_error_dialog(self.texts["cleanup_old_model_dir_failed"], exc)

    def _browse_ffmpeg_path(self):
        current_path = self.settings_page.input_ffmpeg_path.text().strip()
        initial_dir = os.path.dirname(current_path) if current_path else ""
        selected_path, _ = QFileDialog.getOpenFileName(
            self,
            self.texts["browse_file"],
            initial_dir,
            "Executable Files (*.exe);;All Files (*.*)",
        )
        if not selected_path:
            return
        self.settings_page.input_ffmpeg_path.setText(os.path.normpath(selected_path))

    def _browse_model_dir(self):
        current_path = self.settings_page.input_model_dir.text().strip()
        initial_dir = current_path if current_path and os.path.isdir(current_path) else ""
        selected_path = QFileDialog.getExistingDirectory(
            self,
            self.texts["browse_folder"],
            initial_dir,
        )
        if not selected_path:
            return
        self.settings_page.input_model_dir.setText(os.path.normpath(selected_path))

    def _migrate_legacy_index(self):
        t = self.texts
        if not self._ensure_startup_migration_idle("feature_settings"):
            return
        from src.storage.migration_runner import needs_background_startup_migration

        if not needs_background_startup_migration():
            self.start_manual_legacy_migration()
            return
        confirm = t.get(
            "legacy_migration_confirm",
            "Import leftover npy/faiss vectors into Lance for the active profile? "
            "This does not re-encode videos. Continue?",
        )
        if not self.show_confirm_dialog(t.get("confirm_title", "Confirm"), confirm):
            return
        self.start_manual_legacy_migration()

    def _run_pc_migrate_worker(self, kind: str, path: str, *, target_data_root: str = ""):
        kind_key = str(kind or "").strip().lower()
        if kind_key == "export":
            title = self.texts.get("pc_migrate_export_progress_title", "导出迁移包")
            label = self.texts.get("pc_migrate_export_progress_label", "正在导出应用数据…")
        else:
            title = self.texts.get("pc_migrate_import_progress_title", "导入迁移包")
            label = self.texts.get("pc_migrate_import_progress_label", "正在导入应用数据…")

        dialog = AppBusyDialog(
            self,
            title=title,
            label=label,
            maximum=100,
            minimum_width=460,
        )
        dialog.setValue(0)
        dialog.show()
        QApplication.processEvents()

        worker = PcMigrateWorker(kind_key, path, target_data_root=target_data_root)
        loop = QEventLoop()
        box = {"result": None, "error": None}

        def _on_progress(value, text):
            dialog.setValue(max(0, min(100, int(value))))
            message = str(text or "").strip()
            if message:
                dialog.setLabelText(message)

        def _on_finished(payload):
            box["result"] = dict(payload or {})
            dialog.setValue(100)
            loop.quit()

        def _on_error(message):
            box["error"] = str(message or "").strip() or "pc migrate failed"
            loop.quit()

        worker.progress_signal.connect(_on_progress)
        worker.finished_signal.connect(_on_finished)
        worker.error_signal.connect(_on_error)
        worker.start()
        loop.exec()
        shutdown_thread(worker)
        dialog.close()
        if box["error"]:
            raise RuntimeError(box["error"])
        return box["result"] or {}

    def _export_pc_migrate_bundle(self):
        from src.services.pc_migrate_service import suggest_export_dir_name

        t = self.texts
        parent = QFileDialog.getExistingDirectory(
            self,
            t.get("pc_migrate_export_pick_parent", "选择导出位置（将在其中新建文件夹）"),
            "",
        )
        if not parent:
            return
        dest = os.path.normpath(os.path.join(parent, suggest_export_dir_name()))
        if os.path.exists(dest) and os.listdir(dest):
            self.show_info_dialog(
                t.get("warning_title", "注意"),
                t.get("pc_migrate_export_dest_busy", "目标文件夹已存在且非空：{path}").format(path=dest),
                kind="warning",
            )
            return
        if not self.show_confirm_dialog(
            t.get("confirm_title", "确认"),
            t.get(
                "pc_migrate_export_confirm",
                "导出应用数据到：\n{path}\n\n不含模型与 API 密钥。请将整个文件夹拷到新电脑后再导入。",
            ).format(path=dest),
        ):
            return
        try:
            os.makedirs(dest, exist_ok=True)
            result = self._run_pc_migrate_worker("export", dest)
        except Exception as exc:
            self.show_error_dialog(t.get("pc_migrate_export_failed", "导出迁移包失败"), exc)
            return
        msg = t.get(
            "pc_migrate_export_done",
            "已导出迁移包：\n{path}\n\n文件数：{files}，视频库：{libraries}",
        ).format(
            path=result.get("dest_dir") or dest,
            files=result.get("file_count", 0),
            libraries=result.get("library_count", 0),
        )
        self.settings_page.lbl_status.setText(msg)
        self.show_info_dialog(t.get("success_title", "完成"), msg, kind="success")

    def _prompt_library_remaps(self, missing_paths: list[str]) -> dict[str, str]:
        if not missing_paths:
            return {}
        from ui.dialogs.pc_migrate_remap import PcMigrateRemapDialog

        dialog = PcMigrateRemapDialog(
            self,
            texts=self.texts,
            missing_paths=list(missing_paths),
            is_dark=bool(getattr(self, "is_dark", True)),
        )
        if dialog.exec() != dialog.Accepted:
            return {}
        return dialog.remaps()

    def _import_pc_migrate_bundle(self):
        from src.services.pc_migrate_service import apply_library_path_remaps, load_pc_migrate_manifest

        t = self.texts
        bundle = QFileDialog.getExistingDirectory(
            self,
            t.get("pc_migrate_import_pick_bundle", "选择迁移包文件夹（含 manifest.json）"),
            "",
        )
        if not bundle:
            return
        try:
            manifest = load_pc_migrate_manifest(bundle)
        except Exception as exc:
            self.show_error_dialog(t.get("pc_migrate_import_invalid", "不是有效的迁移包"), exc)
            return

        current_root = get_configured_data_root(load_config())
        target = QFileDialog.getExistingDirectory(
            self,
            t.get(
                "pc_migrate_import_pick_target",
                "选择本机数据根目录（将写入 data/；须为空或新建）",
            ),
            current_root or "",
        )
        if not target:
            return
        target = os.path.normpath(os.path.abspath(os.path.expanduser(target)))
        exported_at = str((manifest or {}).get("exported_at") or "")
        if not self.show_confirm_dialog(
            t.get("confirm_title", "确认"),
            t.get(
                "pc_migrate_import_confirm",
                "从迁移包导入到：\n{path}\n\n导出时间：{exported_at}\n文件约：{files}\n\n"
                "目标 data/ 必须为空。导入后需重启应用；模型请在新电脑另行准备。",
            ).format(
                path=target,
                exported_at=exported_at or "-",
                files=(manifest or {}).get("file_count", "?"),
            ),
        ):
            return
        try:
            result = self._run_pc_migrate_worker("import", bundle, target_data_root=target)
        except Exception as exc:
            self.show_error_dialog(t.get("pc_migrate_import_failed", "导入迁移包失败"), exc)
            return

        missing = list(result.get("missing_libraries") or [])
        remapped = 0
        if missing:
            remaps = self._prompt_library_remaps(missing)
            if remaps:
                try:
                    remap_result = apply_library_path_remaps(remaps)
                    remapped = int(remap_result.get("remapped") or 0)
                except Exception as exc:
                    self.show_error_dialog(
                        t.get("pc_migrate_remap_failed", "库路径重绑失败"),
                        exc,
                    )

        self.load_settings_values()
        if hasattr(self, "refresh_library_table"):
            try:
                self.refresh_library_table()
            except Exception:
                pass
        if hasattr(self, "refresh_dialogue_library_table"):
            try:
                self.refresh_dialogue_library_table()
            except Exception:
                pass
        msg = t.get(
            "pc_migrate_import_done",
            "导入完成。数据目录：{path}\n文件数：{files}\n缺失库路径：{missing}\n已重绑：{remapped}\n\n请重启 VideoSeek 后再搜索。",
        ).format(
            path=result.get("target_data_root") or target,
            files=result.get("file_count", 0),
            missing=len(missing),
            remapped=remapped,
        )
        self.settings_page.lbl_status.setText(msg)
        self.show_info_dialog(t.get("success_title", "完成"), msg, kind="success")

    def _migrate_model_root(self):
        t = self.texts
        try:
            config = load_config()
            source = get_effective_model_dir(config=config)
        except Exception as exc:
            from src.app.logging_utils import note_swallowed
            note_swallowed(exc, 'ui/windows/gui_settings.py:1699')
            self.show_error_dialog(t["model_root_move_failed"], exc)
            return
        if not source or not os.path.isdir(source):
            self.show_info_dialog(t["warning_title"], t["model_root_move_source_missing"], kind="warning")
            return
        initial = source
        dest = QFileDialog.getExistingDirectory(self, t["model_root_move_pick_target"], initial)
        if not dest:
            return
        dest = os.path.normpath(os.path.abspath(os.path.expanduser(dest)))
        if os.path.normcase(dest) == os.path.normcase(source):
            self.show_info_dialog(t["warning_title"], t["model_root_move_same_path"], kind="warning")
            return
        if not self.show_confirm_dialog(t["confirm_title"], t["model_root_move_confirm"].format(source=source, dest=dest)):
            self.settings_page.lbl_status.setText(t["settings_hint"])
            return
        try:
            result = self._run_storage_root_migration("model", dest)
        except Exception as exc:
            from src.app.logging_utils import note_swallowed
            note_swallowed(exc, 'ui/windows/gui_settings.py:1718')
            self.show_error_dialog(t["model_root_move_failed"], exc)
            return
        if not result.get("migrated") and result.get("reason") == "same_path":
            return
        self.load_settings_values()
        synced = sync_model_dir_to_config()
        if synced:
            self.settings_page.input_model_dir.setText(synced)
        self.check_runtime_resources(show_dialog=False)
        self.push_inference_status()
        old_path = str(result.get("old_model_dir", "") or "")
        new_path = str(result.get("new_model_dir", "") or "")
        detail = str(t.get("model_root_move_success_detail") or "").strip()
        if detail and old_path and new_path:
            msg = detail.format(old_path=old_path, new_path=new_path)
        else:
            msg = t["model_root_move_success"].format(path=new_path or dest)
        self.settings_page.lbl_status.setText(msg)
        self.show_info_dialog(t["success_title"], msg, kind="success")
        self._offer_cleanup_old_after_storage_migrate("model", result)
        self._refresh_pending_cleanup_actions()

    def _bind_sampling_preview_signals(self):
        if getattr(self, "_sampling_preview_bound", False):
            return
        self._sampling_preview_bound = True
        self.settings_page.input_fps.valueChanged.connect(self._update_sampling_preview)
        self.settings_page.input_sampling_fps_mode.currentIndexChanged.connect(self._handle_sampling_mode_preview_changed)
        self.settings_page.input_sampling_fps_mode.currentIndexChanged.connect(self._handle_sampling_mode_feedback_changed)
        self.settings_page.input_sampling_fps_rules.textChanged.connect(self._update_sampling_preview)
        self.settings_page.input_sampling_fps_rules.textChanged.connect(self._update_sampling_rules_feedback)

    def _handle_sampling_mode_preview_changed(self, *_args):
        self._ensure_dynamic_sampling_defaults()
        self._update_sampling_preview()

    def _handle_sampling_mode_feedback_changed(self, *_args):
        self._ensure_dynamic_sampling_defaults()
        self._update_sampling_rules_feedback()

    def _open_sampling_rules_dialog(self):
        page = self.settings_page
        if normalize_sampling_fps_mode(page.get_sampling_fps_mode()) == "dynamic":
            rules_text = page.get_sampling_fps_rules_text()
        else:
            rules_text = f"0-={page.input_fps.value():g}"
        if not str(rules_text or "").strip():
            rules_text = f"0-={page.input_fps.value():g}"
        dialog = SamplingRulesDialog(
            parent=self,
            is_dark=self.is_dark_mode,
            language=self.language,
            rules_text=rules_text,
        )
        if not dialog.exec():
            return
        applied = dialog.rules_text()
        uniform = uniform_sampling_fps(applied)
        if uniform is not None:
            page.set_sampling_fps_mode("fixed")
            page.input_fps.setValue(uniform)
            page.set_sampling_fps_rules_text(f"0-={uniform:g}")
        else:
            page.set_sampling_fps_mode("dynamic")
            page.set_sampling_fps_rules_text(applied)
        self._update_sampling_rules_feedback()
        self._update_sampling_preview()

    def _ensure_dynamic_sampling_defaults(self):
        if normalize_sampling_fps_mode(self.settings_page.get_sampling_fps_mode()) != "dynamic":
            return
        current_rules_text = normalize_sampling_fps_rules_text(self.settings_page.get_sampling_fps_rules_text())
        if current_rules_text:
            return
        self.settings_page.set_sampling_fps_rules_text(DEFAULT_CONFIG["sampling_fps_rules"])

    def _update_sampling_rules_feedback(self):
        current_rules_text = self.settings_page.get_sampling_fps_rules_text()
        rules_text = normalize_sampling_fps_rules_text(current_rules_text)
        sampling_fps_mode = normalize_sampling_fps_mode(self.settings_page.get_sampling_fps_mode())
        if sampling_fps_mode == "dynamic":
            rules_text = ensure_sampling_fps_rules_open_tail(rules_text, default_tail_fps=1)
        if current_rules_text != rules_text:
            self.settings_page.set_sampling_fps_rules_text(rules_text)
            return
        if sampling_fps_mode != "dynamic":
            self.settings_page.set_sampling_rules_error_state(False)
            return

        is_valid, _ = validate_sampling_fps_rules_full_coverage(rules_text)
        if rules_text and not is_valid:
            self.settings_page.set_sampling_rules_error_state(True)
            return

        self.settings_page.set_sampling_rules_error_state(False)

    def _update_sampling_preview(self):
        base_fps = float(self.settings_page.input_fps.value())
        sampling_fps_mode = normalize_sampling_fps_mode(self.settings_page.get_sampling_fps_mode())
        rules_text = normalize_sampling_fps_rules_text(self.settings_page.get_sampling_fps_rules_text())
        if sampling_fps_mode == "dynamic":
            rules_text = ensure_sampling_fps_rules_open_tail(rules_text, default_tail_fps=1)
        rules_valid, _ = validate_sampling_fps_rules_full_coverage(rules_text)
        if sampling_fps_mode == "dynamic" and rules_text and not rules_valid:
            return
        samples = [
            ("2m", 120.0),
            ("10m", 600.0),
            ("30m", 1800.0),
            ("2h", 7200.0),
        ]
        preview_parts = []
        for label, duration_sec in samples:
            fps_value = resolve_sampling_fps(
                duration_sec=duration_sec,
                config={
                    "fps": base_fps,
                    "sampling_fps_mode": sampling_fps_mode,
                    "sampling_fps_rules": rules_text,
                },
            )
            frame_count = max(1, int(round(duration_sec * fps_value)))
            if self.language == "zh":
                preview_parts.append(f"{label} -> {fps_value:.2f} FPS / ~{frame_count}\u5e27")
            else:
                preview_parts.append(f"{label} -> {fps_value:.2f} FPS / ~{frame_count} frames")

        if self.language != "zh":
            prefix = "Fixed sampling" if sampling_fps_mode == "fixed" else "Duration-range sampling"
        else:
            prefix = "\u56fa\u5b9a\u91c7\u6837" if sampling_fps_mode == "fixed" else "\u603b\u957f\u5ea6\u533a\u95f4\u91c7\u6837"
        self.settings_page.hint_sampling_fps_preview.setText(f"{prefix}: " + " | ".join(preview_parts))

    def _build_settings_save_message(self, fps_changed, chunk_changed):
        if fps_changed and chunk_changed:
            return self.texts["settings_saved_mixed_rebuild"]
        if fps_changed:
            return self.texts["settings_saved_full_rebuild"]
        if chunk_changed:
            return self.texts["settings_saved_chunk_rebuild"]
        return self.texts["settings_saved_no_rebuild"]

    def _wire_settings_page(self):
        """Connect the settings page controls."""
        self.settings_page.btn_save.clicked.connect(self.save_settings)
        self.settings_page.btn_reset.clicked.connect(self.reset_settings)
        self.settings_page.btn_open_sampling.clicked.connect(self._open_sampling_rules_dialog)
        self.settings_page.btn_browse_data_root.clicked.connect(self._browse_data_root)
        self.settings_page.btn_browse_ffmpeg_path.clicked.connect(self._browse_ffmpeg_path)
        self.settings_page.btn_browse_model_dir.clicked.connect(self._browse_model_dir)
        self.settings_page.btn_migrate_model_dir.clicked.connect(self._migrate_model_root)
        self.settings_page.btn_migrate_legacy_index.clicked.connect(self._migrate_legacy_index)
        self.settings_page.btn_export_pc_migrate.clicked.connect(self._export_pc_migrate_bundle)
        self.settings_page.btn_import_pc_migrate.clicked.connect(self._import_pc_migrate_bundle)
        self.settings_page.btn_rediscover_models.clicked.connect(self.rediscover_model_profiles)
        self.settings_page.btn_download_runtime_resources.clicked.connect(self.open_runtime_resource_dialog)
        self.settings_page.btn_remove_model_profile.clicked.connect(self.remove_current_model_profile)
        self.settings_page.input_active_model_profile.currentIndexChanged.connect(self._on_active_model_profile_changed)
        self.settings_page.btn_show_runtime_diagnostics.clicked.connect(self.show_runtime_diagnostics)
        self.settings_page.btn_export_logs.clicked.connect(self.export_app_logs)
        self.settings_page.btn_refresh_search_telemetry.clicked.connect(self.refresh_search_telemetry_panel)
        self.settings_page.btn_cleanup_old_data_root.clicked.connect(self.cleanup_old_data_root)
        self.settings_page.btn_cleanup_old_model_dir.clicked.connect(self.cleanup_old_model_dir)
        self.settings_page.btn_copy_agent_api_url.clicked.connect(self.copy_agent_api_url)
        self.settings_page.btn_copy_agent_starter.clicked.connect(self.copy_agent_starter)
        self.settings_page.btn_copy_mcp_config.clicked.connect(self.copy_mcp_config)
        self.settings_page.btn_copy_team_share_url.clicked.connect(self._on_copy_team_share_url)
        self.settings_page.btn_edit_team_client_url.clicked.connect(self._on_edit_team_client_url)
        self.settings_page.input_team_mode.currentIndexChanged.connect(self._on_team_mode_ui_changed)
        # team_server_url is edited via dialog; no inline editingFinished apply.

    def _bind_share_controllers(self):
        """Create the agent API and team-share controllers."""
        self.agent_api_controller = AgentApiController(self)
        self.team_mode_controller = TeamModeController(self)
