"""Startup data-layout check and action guards.

Launch only runs a quick synchronous check (schema bootstrap for fresh installs
and fast legacy scans). Heavy legacy npy/faiss import used to be user-triggered
from Settings; that entry point was removed, so leftover sidecars simply stay
on disk — Library → cleanup legacy can still reclaim them.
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
    """Startup data-layout check with guarded indexing and search actions.

    Mixed into ``ui.windows.startup.StartupGuiMixin``.
    """

    def _init_startup_migration_state(self):
        self._startup_migration_busy = False
        self._startup_migration_finish_scheduled = False

    def begin_startup_migration(self):
        """Post-show bootstrap: quick check only; never auto-run heavy migrate."""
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

        if summary.get("needs_background"):
            # Legacy npy/faiss import is no longer offered in the UI; leftover
            # sidecars stay on disk (Library → cleanup legacy reclaims them).
            logger.info("Legacy data work pending; continuing without migration UI")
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

    def _on_startup_migration_finished(self, summary):
        set_startup_migration_summary(summary)
        self._show_startup_migration_notice()
        if not getattr(self, "_startup_complete", False):
            # Cold start: paint the empty window first, then load library chrome.
            self._schedule_finish_startup_sequence()
        else:
            self.refresh_library_table()
            if hasattr(self, "push_resources_status"):
                self.push_resources_status()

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
