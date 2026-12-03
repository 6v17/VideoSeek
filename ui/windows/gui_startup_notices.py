"""Startup free-notice and update-notice dialogs."""

from PySide6.QtCore import QTimer

from src.app.config import load_config, save_config
from ui.dialogs import NoticeDialog


class StartupNoticesGuiMixin:
    """Show the free-use notice once, then an update notice when a new version exists.

    Mixed into ``ui.windows.startup.StartupGuiMixin``.
    """

    def show_notice(self):
        had_update = bool(self.version_info and self.version_info.get("has_update"))
        NoticeDialog(
            self,
            self.is_dark_mode,
            self.language,
            notice=self.notice_payload,
            version_info=self.version_info,
        ).exec()
        if had_update:
            self._mark_update_notice_seen()

    def _should_auto_show_free_notice(self) -> bool:
        if not getattr(self, "_startup_complete", False):
            return False
        # Session lock: once claimed/shown this run, never queue again.
        if getattr(self, "_free_notice_handled", False):
            return False
        try:
            config = load_config()
        except Exception as _swallowed:
            from src.app.logging_utils import note_swallowed

            note_swallowed(_swallowed, "ui/windows/gui_startup_notices.py:free")
            return False
        return not bool(config.get("free_notice_seen", False))

    def _mark_free_notice_seen(self) -> None:
        self._free_notice_handled = True
        try:
            config = load_config()
            config["free_notice_seen"] = True
            save_config(config)
        except Exception as _swallowed:
            from src.app.logging_utils import note_swallowed

            note_swallowed(_swallowed, "ui/windows/gui_startup_notices.py:mark_free")
            return

    def _should_auto_show_update_notice(self) -> bool:
        if not getattr(self, "_startup_complete", False):
            return False
        # Wait until free-notice flow is finished for this session.
        if getattr(self, "_free_notice_auto_show_pending", False):
            return False
        if self._should_auto_show_free_notice():
            return False
        info = self.version_info or {}
        if not info.get("has_update"):
            return False
        latest = str(info.get("latest_version") or "").strip()
        if not latest:
            return False
        try:
            config = load_config()
        except Exception as _swallowed:
            from src.app.logging_utils import note_swallowed

            note_swallowed(_swallowed, "ui/windows/gui_startup_notices.py:update")
            return False
        dismissed = str(config.get("update_notice_dismissed_version") or "").strip()
        return dismissed != latest

    def _mark_update_notice_seen(self) -> None:
        info = self.version_info or {}
        latest = str(info.get("latest_version") or "").strip()
        if not latest:
            return
        try:
            config = load_config()
            config["update_notice_dismissed_version"] = latest
            save_config(config)
        except Exception as _swallowed:
            from src.app.logging_utils import note_swallowed

            note_swallowed(_swallowed, "ui/windows/gui_startup_notices.py:mark_update")
            return

    def _maybe_auto_show_startup_notices(self) -> None:
        if not getattr(self, "_startup_complete", False):
            return
        if getattr(self, "_startup_notices_scheduled", False):
            return
        self._startup_notices_scheduled = True
        if self._should_auto_show_free_notice():
            self._maybe_auto_show_free_notice()
            return
        self._maybe_auto_show_update_notice()

    def _maybe_auto_show_free_notice(self) -> None:
        if not self._should_auto_show_free_notice():
            self._maybe_auto_show_update_notice()
            return
        if getattr(self, "_free_notice_auto_show_pending", False):
            return
        # Claim + persist before the modal opens, so overlapping startup callbacks
        # cannot queue a second dialog while .exec() is blocking.
        self._free_notice_auto_show_pending = True
        self._mark_free_notice_seen()
        QTimer.singleShot(200, self._auto_show_free_notice)

    def _auto_show_free_notice(self) -> None:
        self._free_notice_auto_show_pending = False
        self.show_info_dialog(
            self.texts.get("free_notice_title", "使用说明"),
            self.texts.get(
                "free_notice_body",
                "VideoSeek 永久免费。\n有人收费卖给你或收代装费，那是骗子。\n官方：https://github.com/6v17/VideoSeek",
            ),
            kind="info",
        )
        self._maybe_auto_show_update_notice()

    def _maybe_auto_show_update_notice(self) -> None:
        if not self._should_auto_show_update_notice():
            return
        if getattr(self, "_update_notice_auto_show_pending", False):
            return
        self._update_notice_auto_show_pending = True
        QTimer.singleShot(300, self._auto_show_update_notice)

    def _auto_show_update_notice(self) -> None:
        self._update_notice_auto_show_pending = False
        if not self._should_auto_show_update_notice():
            return
        self.show_notice()
