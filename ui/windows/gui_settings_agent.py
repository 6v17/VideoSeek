"""Local agent API: start it, copy its address, and build the setup notes."""

from PySide6.QtWidgets import QApplication

from src.app.config import load_config, save_config


class SettingsAgentMixin:
    """Starts the loopback search API and copies the address or MCP config.

    Mixed into ``ui.windows.settings.SettingsGuiMixin``.
    """

    def apply_agent_api_settings(self):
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

    def _refresh_agent_api_status(self):
        # Status lives on the unified share-mode row now.
        self.refresh_team_mode_status()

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
        self.update_share_mode_chrome("agent")
        self.apply_agent_api_settings()
