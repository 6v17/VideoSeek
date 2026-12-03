"""Team share mode: server, client, and the switch between them."""

from PySide6.QtCore import QEventLoop
from PySide6.QtWidgets import QApplication

from src.app.config import DEFAULT_CONFIG, load_config, save_config
from ui.dialogs.busy_progress import AppBusyDialog
from ui.threading_utils import shutdown_thread
from ui.workers import TeamConnectWorker, TeamServerLifecycleWorker


class SettingsTeamMixin:
    """Shows the share mode and switches the team server or client.

    Mixed into ``ui.windows.settings.SettingsGuiMixin``.
    """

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

    def sync_team_mode_widgets_from_session(self, config=None):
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
        self.update_share_mode_chrome(share_mode)

    def preview_server_api_url(self) -> str:
        from src.services.team_mode_service import get_preferred_team_ports
        from src.services.team_paths import detect_lan_ip

        api_port, _media_port = get_preferred_team_ports()
        return f"http://{detect_lan_ip()}:{api_port}"

    def _preview_server_media_url(self) -> str:
        from src.services.team_mode_service import get_preferred_team_ports
        from src.services.team_paths import detect_lan_ip

        _api_port, media_port = get_preferred_team_ports()
        return f"http://{detect_lan_ip()}:{media_port}"

    def update_share_mode_chrome(self, mode: str | None = None, *, pending: bool = False):
        """Show mode-specific controls under the share-mode combo."""
        if not hasattr(self, "settings_page"):
            return
        page = self.settings_page
        mode = str(mode or page.input_team_mode.currentData() or "off")
        page.share_agent_row.setVisible(mode == "agent")
        page.share_client_panel.setVisible(mode == "client")
        page.btn_open_team_share.setVisible(mode == "server")
        page.share_server_panel.setVisible(mode == "server")
        if mode != "server" and page.team_share_dialog.isVisible():
            page.team_share_dialog.hide()

        if mode == "server":
            api_url = self.preview_server_api_url()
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
        self.mark_settings_dirty()
        self.update_share_mode_chrome("client", pending=True)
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

        self.mark_settings_dirty()
        self.update_share_mode_chrome(new_mode, pending=True)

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
                    self.sync_team_mode_widgets_from_session(config)
                    self._apply_team_mode_settings(refresh_library=True)
                    self.apply_agent_api_settings()
                    return
                new_url = chosen
                self.settings_page.input_team_server_url.setText(new_url)
                config["team_server_url"] = new_url
                save_config(config)

            if new_mode == previous_share and (new_mode != "client" or new_url == previous_url):
                if new_mode == "server":
                    self._apply_team_mode_settings(refresh_library=False)
                    self.apply_agent_api_settings()
                elif new_mode == "agent":
                    set_session_team_mode("off")
                    self._apply_team_mode_settings(refresh_library=False)
                    self.apply_agent_api_settings()
                else:
                    self.refresh_team_mode_status()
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
                        self.sync_team_mode_widgets_from_session(config)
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
                        self.apply_agent_api_settings()
                        return
                    preload = box["payload"] or {}

                # Session team role is only server/client; agent/off clear it.
                set_session_team_mode(new_mode if new_mode in ("server", "client") else "off")
                self.sync_team_mode_widgets_from_session(config)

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
                        self.sync_team_mode_widgets_from_session(config)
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
                        self.apply_agent_api_settings()
                        self.refresh_team_mode_status()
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
                self.apply_agent_api_settings()
                self.refresh_team_mode_status(status)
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

    def _apply_team_mode_settings(self, *, refresh_library: bool = True):
        if not hasattr(self, "team_mode_controller"):
            return
        status = self.team_mode_controller.apply_from_config()
        self.refresh_team_mode_status(status)
        # Library data source follows team_mode; refresh so 用户机 shows the
        # shared tree without requiring an app restart. Callers that already
        # refreshed (startup) should pass refresh_library=False.
        if refresh_library and hasattr(self, "refresh_library_table"):
            self.refresh_library_table()
        if hasattr(self, "refresh_skip_edges_summary"):
            self.refresh_skip_edges_summary()

    def refresh_team_mode_status(self, status=None):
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
            api = str(status.get("api_base_url") or self.preview_server_api_url()).strip()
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
            self.update_share_mode_chrome("server", pending=team != "server")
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
            self.update_share_mode_chrome("client", pending=team != "client")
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
            self.update_share_mode_chrome(
                "agent",
                pending=not running or bool(getattr(self, "_settings_dirty", False)),
            )
        else:
            page.lbl_team_status.setText(
                self.texts.get("setting_team_status_off", "已关闭")
            )
            self.update_share_mode_chrome("off")
        page.input_team_server_url.hide()
