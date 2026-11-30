"""Manual / optional data migration — banner, worker, and action guards.

Heavy npy/Lance upgrades are no longer auto-run at launch. Launch only does a
quick check; if work is needed, a dismissible tip points users to Settings.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QTimer

from src.app.config import (
    pop_migration_notice,
    pop_startup_migration_summary,
    set_startup_migration_summary,
)
from src.services.library_service import list_partial_libraries
from src.app.logging_utils import get_logger
from ui.threading_utils import shutdown_thread
from ui.widgets.styles import set_runtime_banner_warn
from ui.workers import StartupMigrationWorker

logger = get_logger("gui.startup_migration")


class _FinishAfterFirstPaint(QObject):
    """Run cold-start finish once the main window has painted once."""

    def __init__(self, host):
        super().__init__(host)
        self._host = host
        self._armed = True

    def eventFilter(self, obj, event):
        if (
            self._armed
            and obj is self._host
            and event.type() == QEvent.Type.Paint
            and not getattr(self._host, "_startup_complete", False)
        ):
            self._armed = False
            self._host.removeEventFilter(self)
            logger.info("first paint observed; scheduling deferred startup finish")
            QTimer.singleShot(0, self._host._run_scheduled_finish_startup_sequence)
        return False


class StartupMigrationGuiMixin:
    """Background data migration with guarded indexing/search actions."""

    def _init_startup_migration_state(self):
        self._startup_migration_busy = False
        self._startup_migration_worker = None
        self._startup_migration_finish_scheduled = False
        self._legacy_migration_tip_visible = False

    def begin_startup_migration(self):
        """Post-show bootstrap: quick check only; never auto-start heavy migrate."""
        if getattr(self, "startup_cancelled", False):
            return
        import time

        from src.storage.migration_runner import run_startup_migration_quick

        t0 = time.perf_counter()
        try:
            summary = run_startup_migration_quick()
        except Exception as exc:
            logger.exception("Startup migration quick check failed")
            self.show_error_dialog(self.texts["startup_migration_failed_title"], exc)
            self.close()
            return
        logger.info("run_startup_migration_quick %.2fs", time.perf_counter() - t0)

        set_startup_migration_summary(summary)
        if summary.get("needs_background"):
            logger.info("Legacy data migration needed; deferring to Settings (no auto-run)")
            self._legacy_migration_tip_visible = True
            self._refresh_legacy_migration_settings_ui()
            if not getattr(self, "_startup_complete", False):
                self._schedule_finish_startup_sequence()
            self._show_legacy_migration_tip_banner()
            return

        self._legacy_migration_tip_visible = False
        self._on_startup_migration_finished(summary)

    def _schedule_finish_startup_sequence(self) -> None:
        """Let the first frame paint before refresh_library_table / notices block the UI."""
        if getattr(self, "_startup_complete", False):
            return
        if getattr(self, "_startup_migration_finish_scheduled", False):
            return
        self._startup_migration_finish_scheduled = True
        probe = _FinishAfterFirstPaint(self)
        self._startup_finish_paint_probe = probe
        self.installEventFilter(probe)
        # Safety: headless / no paint still needs library bootstrap.
        QTimer.singleShot(300, self._run_scheduled_finish_startup_sequence)
        logger.info("deferred _finish_startup_sequence until first paint (fallback 300ms)")

    def _run_scheduled_finish_startup_sequence(self) -> None:
        if getattr(self, "_startup_complete", False):
            return
        probe = getattr(self, "_startup_finish_paint_probe", None)
        if probe is not None:
            try:
                self.removeEventFilter(probe)
            except Exception:
                pass
            self._startup_finish_paint_probe = None
        self._finish_startup_sequence()

    def start_manual_legacy_migration(self) -> bool:
        """User-triggered migrate from Settings. Returns False if already busy."""
        if self.is_startup_migration_busy():
            self._ensure_startup_migration_idle("feature_settings")
            return False
        from src.storage.migration_runner import needs_background_startup_migration

        if not needs_background_startup_migration():
            self.show_info_dialog(
                self.texts.get("legacy_migration_up_to_date_title", "Data layout"),
                self.texts.get(
                    "legacy_migration_up_to_date_body",
                    "Local search data is already up to date. No migration needed.",
                ),
                kind="info",
            )
            self._legacy_migration_tip_visible = False
            self._refresh_legacy_migration_settings_ui()
            if hasattr(self, "push_resources_status"):
                self.push_resources_status()
            return False

        self._legacy_migration_tip_visible = False
        self._startup_migration_busy = True
        self._apply_startup_migration_lock(True)
        self._update_startup_migration_banner(0, self.texts["startup_migration_running"])
        self._refresh_legacy_migration_settings_ui()
        self._start_startup_migration_worker()
        return True

    def _start_startup_migration_worker(self):
        shutdown_thread(getattr(self, "_startup_migration_worker", None))
        self._startup_migration_worker = StartupMigrationWorker()
        self._startup_migration_worker.progress_signal.connect(self._on_startup_migration_progress)
        self._startup_migration_worker.finished_signal.connect(self._on_startup_migration_finished)
        self._startup_migration_worker.error_signal.connect(self._on_startup_migration_failed)
        self._startup_migration_worker.start()

    def _on_startup_migration_progress(self, value, text):
        self._update_startup_migration_banner(int(value), str(text))

    def _on_startup_migration_finished(self, summary):
        shutdown_thread(getattr(self, "_startup_migration_worker", None))
        self._startup_migration_worker = None
        self._startup_migration_busy = False
        self._legacy_migration_tip_visible = False
        self._apply_startup_migration_lock(False)
        self._hide_startup_migration_banner()
        set_startup_migration_summary(summary)
        self._refresh_legacy_migration_settings_ui()
        self._show_startup_migration_notice()
        if not getattr(self, "_startup_complete", False):
            # Cold start: paint the empty window first, then load library chrome.
            self._schedule_finish_startup_sequence()
        else:
            self.refresh_library_table()
            if hasattr(self, "push_resources_status"):
                self.push_resources_status()

    def _on_startup_migration_failed(self, error_text):
        shutdown_thread(getattr(self, "_startup_migration_worker", None))
        self._startup_migration_worker = None
        self._startup_migration_busy = False
        self._apply_startup_migration_lock(False)
        self._hide_startup_migration_banner()
        self._refresh_legacy_migration_settings_ui()
        logger.error("Background data migration failed: %s", error_text)
        self.show_error_dialog(self.texts["startup_migration_failed_title"], error_text)
        # Tip can come back if legacy work is still pending.
        from src.storage.migration_runner import needs_background_startup_migration

        if needs_background_startup_migration():
            self._legacy_migration_tip_visible = True
            self._show_legacy_migration_tip_banner()

    def is_startup_migration_busy(self):
        return bool(getattr(self, "_startup_migration_busy", False))

    def _ensure_startup_migration_idle(self, feature_key: str) -> bool:
        if not self.is_startup_migration_busy():
            return True
        self.show_info_dialog(
            self.texts["startup_migration_busy_title"],
            self.texts["startup_migration_busy_body"].format(feature=self.texts.get(feature_key, feature_key)),
            kind="warning",
        )
        return False

    def _apply_startup_migration_lock(self, locked: bool):
        widgets = [
            self.search_page.btn_search,
            self.library_page.btn_sync_db,
            self.library_page.btn_refresh_visual_library,
            self.settings_page.btn_save,
        ]
        btn_migrate = getattr(self.settings_page, "btn_migrate_legacy_index", None)
        if btn_migrate is not None:
            widgets.append(btn_migrate)
        for widget in widgets:
            widget.setEnabled(not locked)
        if not locked:
            self._refresh_legacy_migration_settings_ui()

    def _update_startup_migration_banner(self, value: int, text: str):
        hint = self.sidebar.runtime_hint
        hint.setText(self.texts["startup_migration_banner"].format(percent=int(value), message=text))
        hint.setProperty("state", "warn")
        hint.show()
        banner = getattr(self, "runtime_banner", None)
        banner_text = getattr(self, "runtime_banner_text", None)
        action = getattr(self, "runtime_banner_action", None)
        if banner is not None and banner_text is not None and action is not None:
            action.hide()
            banner_text.setText(self.texts["startup_migration_banner"].format(percent=int(value), message=text))
            set_runtime_banner_warn(banner, True)
            banner.show()
        if hasattr(self, "_start_runtime_inline_tip_breathing"):
            self._start_runtime_inline_tip_breathing()

    def _hide_startup_migration_banner(self):
        self.sidebar.runtime_hint.hide()
        banner = getattr(self, "runtime_banner", None)
        action = getattr(self, "runtime_banner_action", None)
        if banner is not None:
            banner.setProperty("tipKind", "")
            banner.hide()
        if action is not None:
            action.show()
        if hasattr(self, "_stop_runtime_inline_tip_breathing"):
            self._stop_runtime_inline_tip_breathing()
        if hasattr(self, "push_resources_status"):
            self.push_resources_status()

    def _show_legacy_migration_tip_banner(self):
        if not getattr(self, "_legacy_migration_tip_visible", False):
            return
        if self.is_startup_migration_busy():
            return
        tip = self.texts.get(
            "legacy_migration_tip_banner",
            "Legacy search index detected. Migrate it under Settings when ready.",
        )
        action_text = self.texts.get("legacy_migration_tip_action", "Open Settings")
        hint = self.sidebar.runtime_hint
        hint.setText(tip)
        hint.setProperty("state", "warn")
        hint.show()
        banner = getattr(self, "runtime_banner", None)
        banner_text = getattr(self, "runtime_banner_text", None)
        action = getattr(self, "runtime_banner_action", None)
        if banner is not None and banner_text is not None and action is not None:
            banner_text.setText(tip)
            action.setText(action_text)
            banner.setProperty("tipKind", "legacy_migration")
            action.show()
            set_runtime_banner_warn(banner, True)
            banner.show()
        if hasattr(self, "_start_runtime_inline_tip_breathing"):
            self._start_runtime_inline_tip_breathing()

    def _dismiss_legacy_migration_tip(self):
        self._legacy_migration_tip_visible = False
        self.sidebar.runtime_hint.hide()
        if hasattr(self, "push_resources_status"):
            self.push_resources_status()

    def _open_settings_for_legacy_migration(self):
        self._dismiss_legacy_migration_tip()
        try:
            self.switch_page("settings")
        except Exception:
            try:
                self.stack.setCurrentWidget(self.settings_page)
            except Exception as exc:
                from src.app.logging_utils import note_swallowed

                note_swallowed(exc, "ui/windows/gui_startup_migration.py:235")
                pass
        self._refresh_legacy_migration_settings_ui()
        btn = getattr(self.settings_page, "btn_migrate_legacy_index", None)
        if btn is not None:
            btn.setFocus()

    def _refresh_legacy_migration_settings_ui(self):
        page = getattr(self, "settings_page", None)
        if page is None:
            return
        status = getattr(page, "lbl_legacy_migration_status", None)
        btn = getattr(page, "btn_migrate_legacy_index", None)
        if status is None and btn is None:
            return
        from src.storage.migration_runner import needs_background_startup_migration

        busy = self.is_startup_migration_busy()
        needed = False if busy else needs_background_startup_migration()
        if status is not None:
            if busy:
                status_text = self.texts.get("legacy_migration_status_busy", "Migration in progress…")
            elif needed:
                status_text = self.texts.get(
                    "legacy_migration_status_needed",
                    "Legacy index found — migrate when convenient.",
                )
            else:
                status_text = self.texts.get("legacy_migration_status_ready", "Already up to date.")
            status.setText(status_text)
            status.setToolTip(status_text)
        if btn is not None and not busy:
            btn.setEnabled(True)
        show_action = needed and not busy
        if hasattr(page, "set_legacy_migration_action_visible"):
            page.set_legacy_migration_action_visible(show_action)
        elif btn is not None:
            btn.setVisible(show_action)
        if show_action and btn is not None:
            btn.setToolTip(status.text() if status is not None else "")

    def _show_startup_migration_notice(self):
        parts = []
        config_notice = pop_migration_notice()
        if config_notice:
            parts.append(
                self.texts["migration_notice_body"].format(
                    config_file=config_notice["config_file"],
                    data_dir=config_notice["data_dir"],
                )
            )

        summary = pop_startup_migration_summary()
        summary_text = self._build_startup_migration_summary_text(summary)
        if summary_text:
            parts.append(summary_text)

        if not parts:
            return

        if config_notice and summary_text:
            title = self.texts["migration_combined_title"]
        elif summary_text:
            title = self.texts["migration_summary_title"]
        else:
            title = self.texts["migration_notice_title"]
        self.show_info_dialog(title, "\n\n".join(parts), kind="info")

    def _build_startup_migration_summary_text(self, summary):
        if not isinstance(summary, dict):
            return ""

        lines = []
        schema_lines = []
        local_files = int(summary.get("migrated_local_asset_files", 0) or 0)
        local_payloads = int(summary.get("migrated_local_payloads", 0) or 0)
        global_payloads = int(summary.get("migrated_global_payloads", 0) or 0)
        remote_payloads = int(summary.get("migrated_remote_payloads", 0) or 0)
        if local_files > 0:
            schema_lines.append(
                self.texts["migration_summary_schema_local_files"].format(count=local_files)
            )
        if local_payloads > 0:
            schema_lines.append(
                self.texts["migration_summary_schema_local_payloads"].format(count=local_payloads)
            )
        if global_payloads > 0:
            schema_lines.append(
                self.texts["migration_summary_schema_global"].format(count=global_payloads)
            )
        if remote_payloads > 0:
            schema_lines.append(
                self.texts["migration_summary_schema_remote"].format(count=remote_payloads)
            )
        if schema_lines:
            lines.append(self.texts["migration_summary_schema_section"])
            lines.extend(schema_lines)

        video_lines = []
        migrated_video_ids = int(summary.get("migrated_video_ids", 0) or 0)
        failed_video_ids = int(summary.get("failed_video_ids", 0) or 0)
        if migrated_video_ids > 0:
            video_lines.append(
                self.texts["migration_summary_video_id_migrated"].format(count=migrated_video_ids)
            )
        if failed_video_ids > 0:
            video_lines.append(
                self.texts["migration_summary_video_id_failed"].format(count=failed_video_ids)
            )
        if summary.get("pending_legacy"):
            video_lines.append(self.texts["migration_summary_video_id_pending"])
        if video_lines:
            lines.append(self.texts["migration_summary_video_id_section"])
            lines.extend(video_lines)

        if summary.get("search_index_upgraded"):
            if int(summary.get("lance_videos_imported", 0) or 0) > 0 or int(
                summary.get("lance_legacy_removed", 0) or 0
            ) > 0:
                lines.append(self.texts["migration_summary_lance_section"])
                imported = int(summary.get("lance_videos_imported", 0) or 0)
                if imported > 0:
                    lines.append(
                        self.texts["migration_summary_lance_imported"].format(count=imported)
                    )
                removed = int(summary.get("lance_legacy_removed", 0) or 0)
                if removed > 0:
                    lines.append(
                        self.texts["migration_summary_lance_legacy_removed"].format(count=removed)
                    )
                failed = int(summary.get("lance_videos_failed", 0) or 0)
                if failed > 0:
                    lines.append(
                        self.texts["migration_summary_lance_import_failed"].format(count=failed)
                    )
            else:
                lines.append(self.texts["migration_summary_search_index_section"])
                lines.append(
                    self.texts["migration_summary_search_index_built"].format(
                        count=int(summary.get("search_index_libraries_built", 0) or 0),
                    )
                )
                if summary.get("search_index_global_built"):
                    lines.append(self.texts["migration_summary_search_index_global"])

        backup_dir = str(summary.get("backup_dir", "") or "").strip()
        if backup_dir:
            lines.append(self.texts["migration_summary_backup"].format(path=backup_dir))

        if not lines:
            return ""
        return self.texts["migration_summary_intro"] + "\n\n" + "\n".join(lines)

    def _prompt_resume_partial_indexing(self):
        partial_libraries = list_partial_libraries(include_offline=False)
        if not partial_libraries or self.indexing_controller.is_running():
            return

        if len(partial_libraries) == 1:
            message = self.texts["partial_resume_body_single"].format(library=partial_libraries[0])
        else:
            message = self.texts["partial_resume_body_multi"].format(count=len(partial_libraries))

        if not self.show_confirm_dialog(
            self.texts["partial_resume_title"],
            message,
            kind="warning",
        ):
            return

        self.switch_page("library")
        self.library_page.lbl_status.setText(self.texts["partial_resume_status"])
        self.start_update_index()
