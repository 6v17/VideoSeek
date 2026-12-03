"""Index failures, missing files, and vector repair."""

from __future__ import annotations

import os

from PySide6.QtWidgets import QApplication, QAbstractItemView

from src.app.config import load_config
from src.services.indexing_service import list_missing_library_files
from src.services.library_service import (
    list_local_vector_details,
)
from src.storage.asset_store import load_model_metadata
from src.storage.lance_store import format_byte_size
from src.utils import open_folder_in_explorer, open_in_explorer
from ui.dialogs import ResourceTableDialog
from ui.workers import LocalVectorDetailsWorker


class LibraryIndexIssuesMixin:
    """Index issue dialogs, cleanup, and vector repair.

    Mixed into ``ui.windows.library.LibraryGuiMixin``.
    """

    def start_fix_missing_vectors(self):
        """Rebuild vectors for demoted / npy-only videos that still have a source file."""
        from src.services.library_service import collect_reindexable_missing_video_ids
        from src.services.team_mode_service import is_team_client_mode

        title = self.texts.get("fix_missing_vectors", "修复向量")
        if is_team_client_mode():
            self.show_info_dialog(
                self.texts.get("info_title", self.texts.get("success_title", "Info")),
                self.texts.get(
                    "library_team_readonly",
                    "用户机不能添加本地库。请在服务机添加并索引。",
                ),
                kind="warning",
            )
            return
        if not self._ensure_startup_migration_idle("feature_indexing"):
            return
        if (
            self.indexing_controller.is_busy()
            or self.dialogue_index_running()
            or self.remove_library_worker_running()
            or self.remove_selected_videos_worker_running()
        ):
            self.library_page.lbl_status.setText(self.texts.get("index_already_running", ""))
            return

        try:
            missing_ids = collect_reindexable_missing_video_ids()
        except Exception as exc:
            from src.app.logging_utils import note_swallowed
            note_swallowed(exc, 'ui/windows/gui_library_index_issues.py:1221')
            self.show_error_dialog(title, exc)
            return

        if not missing_ids:
            self.show_info_dialog(
                title,
                self.texts.get(
                    "fix_missing_vectors_empty",
                    "当前没有可修复的向量缺失项（源文件仍在、状态为缺失或仅有遗留 npy）。",
                ),
                kind="info",
            )
            self.refresh_fix_missing_vectors_button(count=0)
            return

        confirm = self.texts.get(
            "fix_missing_vectors_confirm",
            "将修复 {count} 个「向量/索引缺失」视频（源文件仍在磁盘，会重新嵌入）。开始吗？",
        ).format(count=len(missing_ids))
        if not self.show_confirm_dialog(self.texts.get("confirm_title", "Confirm"), confirm):
            return

        self.start_index_update(
            force_cleanup_missing_files=False,
            rebuild_global_assets=True,
            video_ids=missing_ids,
        )

    def cleanup_missing_library_vectors(self):
        try:
            config = load_config()
            meta = load_model_metadata(config=config)
            missing_entries = list(
                list_missing_library_files(meta, config, include_offline_roots=True)
            )
        except Exception as exc:
            from src.app.logging_utils import note_swallowed
            note_swallowed(exc, 'ui/windows/gui_library_index_issues.py:2019')
            self.show_error_dialog(self.texts["library_load_failed"], exc)
            return

        if not missing_entries:
            self.show_info_dialog(
                self.texts["cleanup_missing_vectors_preview_title"],
                self.texts["cleanup_missing_vectors_preview_empty"],
                kind="info",
            )
            return

        reviewed_entries = self._show_cleanup_preview_dialog(missing_entries)
        if reviewed_entries is None:
            return
        if not reviewed_entries:
            self.show_info_dialog(
                self.texts["cleanup_missing_vectors_preview_title"],
                self.texts["cleanup_missing_vectors_preview_empty"],
                kind="info",
            )
            return

        if not self.show_confirm_dialog(
            self.texts.get("cleanup_missing_vectors_confirm_title", self.texts["confirm_title"]),
            self.texts["cleanup_missing_vectors_confirm"].format(count=len(reviewed_entries)),
            kind="warning",
            confirm_text=self.texts.get(
                "cleanup_missing_vectors_confirm_action",
                self.texts.get("cleanup_missing_vectors_action", "清理失效索引"),
            ),
        ):
            return
        self.start_index_update(
            target_lib=None,
            force_cleanup_missing_files=True,
            cleanup_missing_entries=reviewed_entries,
        )

    def _show_cleanup_preview_dialog(self, missing_entries):
        rows = []
        for index, entry in enumerate(missing_entries, start=1):
            rows.append(
                [
                    index,
                    entry["library_path"],
                    entry["video_rel_path"],
                    entry.get("video_id", "") or "",
                    entry["abs_path"],
                ]
            )

        subtitle = self.texts["cleanup_missing_vectors_preview_summary"].format(
            count=len(missing_entries),
            libraries=len({entry["library_path"] for entry in missing_entries}),
        )
        dialog = ResourceTableDialog(
            parent=self,
            is_dark=self.is_dark_mode,
            language=self.language,
            title=self.texts["cleanup_missing_vectors_preview_title"],
            subtitle=subtitle,
            headers=self.texts["cleanup_missing_vectors_headers"],
            rows=rows,
            export_default_name=self.texts["cleanup_missing_vectors_export_name"],
            stretch_column=4,
            fixed_column_widths={
                0: 52,
                2: 220,
                3: 140,
            },
            confirm_mode=True,
            confirm_text=self.texts.get(
                "cleanup_missing_vectors_action",
                "清理失效索引",
            ),
            summary_text=self.texts["cleanup_missing_vectors_preview_continue"],
            row_payloads=missing_entries,
            show_utility_actions=False,
            extra_actions=[
                {
                    "label": self.texts.get(
                        "cleanup_missing_vectors_exclude",
                        self.texts.get("details_exclude_selected", "从列表排除"),
                    ),
                    "object_name": "GhostButton",
                    "handler": self._exclude_cleanup_preview_selection,
                }
            ],
            selection_mode=QAbstractItemView.ExtendedSelection,
        )
        if not dialog.exec():
            return None
        return dialog.row_payloads

    def _exclude_cleanup_preview_selection(self, dialog):
        removed = dialog.remove_selected_payloads()
        if not removed:
            dialog.status_hint.setText(self.texts["details_nothing_selected"])
            return
        dialog.status_hint.setText(self.texts["details_excluded_count"].format(count=removed))
        if not dialog.row_payloads:
            dialog.reject()

    def _handle_indexing_error(self, error_text):
        detail = str(error_text or "").strip()
        if not detail:
            return
        self.show_error_dialog(self.texts["index_failed"], detail)

    def _show_index_issue_guidance(self, issues):
        issue_list = list(issues or [])
        if not issue_list:
            return
        timestamp_issue_count = sum(1 for item in issue_list if item.get("reason") == "timestamp_drift")
        if timestamp_issue_count > 0:
            message = self.texts["index_issues_timestamp_guidance"].format(
                count=timestamp_issue_count,
                button=self.texts["index_issues_button"],
            )
            self.show_info_dialog(self.texts["warning_title"], message, kind="warning")
            return

        model_corrupt_count = sum(1 for item in issue_list if item.get("reason") == "model_corrupt")
        if model_corrupt_count > 0:
            message = self.texts["index_issues_model_corrupt_guidance"].format(
                count=model_corrupt_count,
                button=self.texts["index_issues_button"],
            )
            self.show_info_dialog(self.texts["warning_title"], message, kind="warning")
            return

        disk_full_count = sum(1 for item in issue_list if item.get("reason") == "disk_full")
        if disk_full_count > 0:
            message = self.texts["index_issues_disk_full_guidance"].format(
                count=disk_full_count,
                button=self.texts["index_issues_button"],
            )
            self.show_info_dialog(self.texts["warning_title"], message, kind="warning")
            return

        ffmpeg_count = sum(1 for item in issue_list if item.get("reason") == "ffmpeg_unavailable")
        if ffmpeg_count > 0:
            message = self.texts["index_issues_ffmpeg_guidance"].format(
                count=ffmpeg_count,
                button=self.texts["index_issues_button"],
            )
            self.show_info_dialog(self.texts["warning_title"], message, kind="warning")
            return

        gpu_issue_count = sum(1 for item in issue_list if item.get("reason") == "gpu_out_of_memory")
        system_issue_count = sum(1 for item in issue_list if item.get("reason") == "system_out_of_memory")
        if gpu_issue_count <= 0 and system_issue_count <= 0:
            return
        if gpu_issue_count >= system_issue_count:
            resource_text = self.texts["index_issues_memory_resource_gpu"]
            issue_count = gpu_issue_count
        else:
            resource_text = self.texts["index_issues_memory_resource_system"]
            issue_count = system_issue_count
        message = self.texts["index_issues_memory_guidance"].format(
            count=issue_count,
            resource=resource_text,
            button=self.texts["index_issues_button"],
        )
        self.show_info_dialog(self.texts["warning_title"], message, kind="warning")

    def apply_index_issue_button_state(self, has_issues):
        from src.services.team_mode_service import is_team_client_mode

        button = self.library_page.btn_index_issues
        show = bool(has_issues) and not is_team_client_mode()
        button.setVisible(show)
        button.setEnabled(show)
        button.setObjectName("WarningButton" if show else "GhostButton")
        button.style().unpolish(button)
        button.style().polish(button)
        button.update()
        self._sync_visual_repair_divider()

    def _probe_cleanup_missing_available(self) -> bool:
        """True when cleanup would find at least one invalid/missing source entry."""
        try:
            from src.services.team_mode_service import is_team_client_mode

            if is_team_client_mode():
                return False
            config = load_config()
            meta = load_model_metadata(config=config)
            for _entry in list_missing_library_files(meta, config, include_offline_roots=True):
                return True
        except Exception as _swallowed:
            from src.app.logging_utils import note_swallowed
            note_swallowed(_swallowed, 'ui/windows/gui_library_index_issues.py:2470')
            return False
        return False

    def apply_cleanup_missing_button_state(self, has_content, *, force_disabled: bool = False):
        button = getattr(self.library_page, "btn_cleanup_missing", None)
        if button is None:
            return
        has_content = bool(has_content)
        self._last_cleanup_missing_available = has_content
        button.setVisible(has_content)
        button.setEnabled(has_content and not force_disabled)
        button.setObjectName("WarningButton" if has_content else "GhostButton")
        style = button.style()
        if style is not None:
            style.unpolish(button)
            style.polish(button)
        button.update()
        self._sync_visual_repair_divider()

    def cleanup_missing_button_busy(self) -> bool:
        return bool(
            getattr(self, "_remove_library_running", False)
            or self.remove_library_worker_running()
            or getattr(self, "_remove_selected_videos_running", False)
            or self.remove_selected_videos_worker_running()
            or self.indexing_controller.is_busy()
            or self.dialogue_index_running()
        )

    def refresh_cleanup_missing_button_state(self, *, probe: bool = True):
        from src.services.team_mode_service import is_team_client_mode

        if is_team_client_mode():
            self.apply_cleanup_missing_button_state(False, force_disabled=True)
            return
        if probe:
            has_content = self._probe_cleanup_missing_available()
        else:
            has_content = bool(getattr(self, "_last_cleanup_missing_available", False))
        self.apply_cleanup_missing_button_state(
            has_content,
            force_disabled=self.cleanup_missing_button_busy(),
        )

    def refresh_fix_missing_vectors_button(self, count: int | None = None) -> None:
        from src.services.team_mode_service import is_team_client_mode

        btn = getattr(self.library_page, "btn_fix_missing_vectors", None)
        if btn is None:
            return
        if is_team_client_mode():
            btn.setEnabled(False)
            btn.setText(self.texts.get("fix_missing_vectors", "修复向量"))
            btn.setToolTip(self.texts.get("fix_missing_vectors_hint", ""))
            btn.setVisible(False)
            self._apply_fix_missing_vectors_button_chrome(btn, actionable=False)
            return
        busy = bool(
            self.indexing_controller.is_busy()
            or self.dialogue_index_running()
            or self.remove_library_worker_running()
            or self.remove_selected_videos_worker_running()
        )
        if count is None:
            try:
                from src.services.library_service import collect_reindexable_missing_video_ids

                count = len(collect_reindexable_missing_video_ids())
            except Exception:
                count = int(getattr(self, "_last_fix_missing_count", 0) or 0)
        self._last_fix_missing_count = int(count or 0)
        base = self.texts.get("fix_missing_vectors", "修复向量")
        if self._last_fix_missing_count > 0:
            btn.setText(
                self.texts.get("fix_missing_vectors_count", "修复 {count}").format(
                    label=base,
                    count=self._last_fix_missing_count,
                )
            )
        else:
            btn.setText(base)
        btn.setToolTip(
            self.texts.get(
                "fix_missing_vectors_hint",
                "为「向量/索引缺失」且源文件仍在的视频重新嵌入（无需先勾选）。",
            )
        )
        actionable = self._last_fix_missing_count > 0
        btn.setVisible(actionable)
        btn.setEnabled((not busy) and actionable)
        self._apply_fix_missing_vectors_button_chrome(btn, actionable=actionable)

    def _apply_fix_missing_vectors_button_chrome(self, button, *, actionable: bool) -> None:
        button.setObjectName("WarningButton" if actionable else "GhostButton")
        style = button.style()
        if style is not None:
            style.unpolish(button)
            style.polish(button)
        button.update()
        self._sync_visual_repair_divider()

    def _sync_visual_repair_divider(self) -> None:
        divider = getattr(self.library_page, "visual_repair_divider", None)
        if divider is None:
            return
        show = False
        for name in ("btn_index_issues", "btn_fix_missing_vectors", "btn_cleanup_missing"):
            button = getattr(self.library_page, name, None)
            if button is not None and not button.isHidden():
                show = True
                break
        divider.setVisible(show)

    def show_last_index_issue_details(self):
        if not self._last_index_issues:
            self.show_info_dialog(
                self.texts["index_issues_title"],
                self.texts["index_issues_empty"],
                kind="info",
            )
            return
        self.show_index_issue_details(self._last_index_issues, target_lib=self.last_index_issue_target)

    def show_index_issue_details(self, issues, target_lib=None):
        issue_list = list(issues or [])
        if not issue_list:
            return

        rows = []
        payloads = []
        for index, item in enumerate(issue_list, start=1):
            rows.append(
                [
                    index,
                    item.get("library_path", ""),
                    item.get("video_rel_path", ""),
                    self._format_index_issue_action(item.get("action")),
                    self._format_failure_with_detail(
                        self._format_index_issue_reason(item.get("reason")),
                        item.get("detail", ""),
                    ),
                ]
            )
            payloads.append(item)

        subtitle = self.texts["index_issues_subtitle"].format(
            count=len(issue_list),
            scope=self.texts["index_issues_scope_single"] if target_lib else self.texts["index_issues_scope_all"],
        )
        ResourceTableDialog(
            parent=self,
            is_dark=self.is_dark_mode,
            language=self.language,
            title=self.texts["index_issues_title"],
            subtitle=subtitle,
            headers=self.texts["index_issues_headers"],
            rows=rows,
            row_payloads=payloads,
            export_default_name="index_issues.json",
            stretch_column=2,
            allow_sorting=False,
            fixed_column_widths={
                0: 52,
                3: 120,
                4: 280,
            },
            issue_row_predicate=lambda _row: True,
            row_double_click_handler=self._open_index_issue_payload,
        ).exec()

    def _format_index_issue_action(self, action):
        action_key = str(action or "").strip().lower() or "skipped"
        return self.texts.get(f"index_issue_action_{action_key}", action_key)

    def _format_index_issue_reason(self, reason):
        reason_key = str(reason or "").strip().lower()
        if not reason_key:
            return ""
        return self.texts.get(
            f"index_issue_reason_{reason_key}",
            self.texts.get(f"library_sync_failure_reason_{reason_key}", reason_key),
        )

    def _format_failure_with_detail(self, reason_text, detail, *, limit: int = 180):
        label = str(reason_text or "").strip()
        extra = " ".join(str(detail or "").strip().split())
        if not extra:
            return label
        if len(extra) > limit:
            extra = extra[: max(0, limit - 1)].rstrip() + "…"
        if not label:
            return extra
        if extra.lower() in label.lower() or label.lower() in extra.lower():
            return extra if len(extra) >= len(label) else label
        return f"{label} — {extra}"

    def _open_index_issue_payload(self, dialog, payload, item=None):
        target_path = str(payload.get("abs_path", "")).strip()
        library_path = str(payload.get("library_path", "")).strip()
        detail = str(payload.get("detail", "")).strip()
        if not target_path and library_path:
            target_path = library_path
        if not target_path:
            dialog.status_hint.setText(detail or self.texts["details_nothing_selected"])
            return
        if os.path.exists(target_path):
            open_in_explorer(target_path)
        else:
            fallback_dir = os.path.dirname(target_path) or library_path
            if fallback_dir:
                open_folder_in_explorer(fallback_dir)
        dialog.status_hint.setText(f"{target_path} | {detail}" if detail else target_path)

    def _open_selected_index_issue_path(self, dialog):
        selected = dialog.get_selected_payloads()
        if not selected:
            dialog.status_hint.setText(self.texts["details_nothing_selected"])
            return
        self._open_index_issue_payload(dialog, selected[0], dialog.table.currentItem())

    def _copy_selected_index_issue_path(self, dialog):
        selected = dialog.get_selected_payloads()
        if not selected:
            dialog.status_hint.setText(self.texts["details_nothing_selected"])
            return
        payload = selected[0]
        target_path = str(payload.get("abs_path", "")).strip() or str(payload.get("library_path", "")).strip()
        if not target_path:
            dialog.status_hint.setText(self.texts["details_nothing_selected"])
            return
        QApplication.clipboard().setText(target_path)
        dialog.status_hint.setText(self.texts["details_copy_done"])

    def show_local_vector_details(self):
        try:
            # Fast first paint: skip dir-size / row-count scans on the UI thread.
            detail = list_local_vector_details(validate_contents=False, include_storage_stats=False)
            headers = self.texts["library_vectors_headers"]
            ready_state_text = self._local_vector_asset_state_text("ready")
            rows, payloads = self._build_local_vector_detail_rows(detail)
            subtitle = self._format_local_vector_subtitle(detail)
            dialog = ResourceTableDialog(
                parent=self,
                is_dark=self.is_dark_mode,
                language=self.language,
                title=self.texts["library_vectors_title"],
                subtitle=subtitle,
                headers=headers,
                rows=rows,
                row_payloads=payloads,
                export_default_name="local_vector_index_details.json",
                stretch_column=2,
                allow_sorting=False,
                fixed_column_widths={
                    0: 52,
                    1: 220,
                    3: 280,
                    4: 96,
                    5: 72,
                    6: 72,
                    7: 88,
                    8: 86,
                    9: 86,
                    10: 132,
                    11: 200,
                },
                issue_row_predicate=lambda row, ready_text=ready_state_text: row[10] != ready_text,
                extra_actions=[
                    {
                        "label": self.texts["library_vectors_legacy_cleanup"],
                        "object_name": "GhostButton",
                        "handler": self._cleanup_legacy_vector_sidecars,
                        "context": False,
                    },
                ],
                row_double_click_handler=self._open_vector_detail_payload,
            )
            dialog.set_summary_text(self.texts["library_vectors_validation_loading"])
            self._start_local_vector_detail_validation(dialog)
            dialog.exec()
        except Exception as exc:
            self.show_error_dialog(self.texts["library_vectors_load_failed"], exc)

    def _format_local_vector_subtitle(self, detail):
        storage_summary = detail.get("storage_summary") or {}
        lance_summary = detail.get("lance_summary") or {}
        lance_dir = str(detail.get("lance_dir", "") or "").strip()
        if not bool(detail.get("storage_stats_ready", True)):
            line = self.texts.get(
                "library_vectors_subtitle_loading",
                "{total} entries · {video_count} videos · loading storage stats…",
            ).format(
                total=detail["total_entries"],
                video_count=int(lance_summary.get("indexed_video_count", 0) or 0),
            )
        else:
            line = self.texts["library_vectors_subtitle"].format(
                total=detail["total_entries"],
                frame_rows=int(lance_summary.get("frame_rows", 0) or 0),
                chunk_rows=int(lance_summary.get("chunk_rows", 0) or 0),
                video_count=int(lance_summary.get("indexed_video_count", 0) or 0),
                total_storage=format_byte_size(storage_summary.get("total_storage_bytes", 0)),
            )
        if lance_dir:
            path_hint = self.texts.get(
                "library_vectors_lance_path_hint",
                "Lance: {lance_dir}",
            ).format(lance_dir=lance_dir)
            return f"{line}\n{path_hint}"
        return line

    def _cleanup_legacy_vector_sidecars(self, dialog):
        if not self.show_confirm_dialog(
            self.texts.get("confirm_title", "Confirm"),
            self.texts.get(
                "library_vectors_legacy_cleanup_confirm",
                "When Lance is ready, migration leftover npy/faiss files can be deleted safely. "
                "Search no longer reads them. Free disk space?",
            ),
            kind="warning",
        ):
            return
        try:
            from src.storage.lance_migration_runner import cleanup_safe_legacy_vector_sidecars

            result = cleanup_safe_legacy_vector_sidecars()
        except Exception as exc:
            from src.app.logging_utils import note_swallowed
            note_swallowed(exc, 'ui/windows/gui_library_index_issues.py:2769')
            self.show_error_dialog(self.texts["library_vectors_load_failed"], exc)
            return

        message_key = str(result.get("message_key") or "library_vectors_legacy_cleanup_done")
        message = self.texts.get(message_key, message_key)
        if "{removed}" in message or "{bytes}" in message:
            message = message.format(
                removed=int(result.get("removed", 0) or 0),
                bytes=format_byte_size(int(result.get("bytes_freed_estimate", 0) or 0)),
            )
        if dialog is not None and dialog.isVisible():
            dialog.status_hint.setText(message)
            try:
                detail = list_local_vector_details(validate_contents=False, include_storage_stats=False)
                rows, payloads = self._build_local_vector_detail_rows(detail)
                dialog.set_rows(rows, payloads)
                dialog.set_subtitle(self._format_local_vector_subtitle(detail))
                dialog.set_summary_text(self.texts["library_vectors_validation_loading"])
                self._start_local_vector_detail_validation(dialog)
            except Exception as exc:
                from src.app.logging_utils import note_swallowed

                note_swallowed(exc, "ui/windows/gui_library_index_issues.py:2791")
                pass
        else:
            self.show_info_dialog(
                self.texts.get("library_vectors_legacy_cleanup", "Cleanup legacy npy/faiss"),
                message,
                kind="info",
            )

    def _build_local_vector_detail_rows(self, detail):
        rows = []
        payloads = []
        lance_dir = str(detail.get("lance_dir", "") or "")
        for index, item in enumerate(detail["entries"], start=1):
            payload = dict(item)
            payload["lance_dir"] = lance_dir
            frame_count = int(item.get("lance_frame_count", 0) or 0)
            chunk_count = int(item.get("lance_chunk_count", 0) or 0)
            storage_bytes = int(item.get("storage_bytes", 0) or 0)
            rows.append(
                [
                    index,
                    item["library_path"],
                    item["video_rel_path"],
                    item.get("video_id", ""),
                    self.texts["details_yes"] if item.get("lance_ready") else self.texts["details_no"],
                    str(frame_count) if item.get("lance_ready") else "-",
                    str(chunk_count) if item.get("lance_ready") else "-",
                    format_byte_size(storage_bytes) if storage_bytes > 0 else "-",
                    self.texts["details_yes"] if item.get("legacy_npy_exists") else self.texts["details_no"],
                    self.texts["details_yes"] if item.get("source_exists") else self.texts["details_no"],
                    self._local_vector_asset_state_text(item.get("asset_state", "")),
                    self._format_failure_with_detail(
                        self._local_vector_failure_reason_text(item.get("sync_failure_reason", "")),
                        item.get("sync_failure_detail", ""),
                    ),
                ]
            )
            payloads.append(payload)
        return rows, payloads

    def _start_local_vector_detail_validation(self, dialog):
        worker = LocalVectorDetailsWorker()
        self._local_vector_detail_worker = worker
        from ui.threading_utils import connect_on_receiver

        connect_on_receiver(
            worker,
            "result_ready(QVariantMap)",
            self,
            lambda detail, dlg=dialog: self._finish_local_vector_detail_validation(dlg, detail),
        )
        connect_on_receiver(
            worker,
            "error_signal(QString)",
            self,
            lambda _message, dlg=dialog: self._fail_local_vector_detail_validation(dlg),
        )
        connect_on_receiver(
            worker,
            "finished()",
            self,
            lambda active_worker=worker: self._cleanup_local_vector_detail_worker(active_worker),
        )
        worker.start()

    def _finish_local_vector_detail_validation(self, dialog, detail):
        if dialog is None or not dialog.isVisible():
            return
        rows, payloads = self._build_local_vector_detail_rows(detail)
        dialog.set_rows(rows, payloads)
        dialog.set_subtitle(self._format_local_vector_subtitle(detail))
        dialog.set_summary_text(self.texts["library_vectors_validation_done"])

    def _fail_local_vector_detail_validation(self, dialog):
        if dialog is None or not dialog.isVisible():
            return
        dialog.set_summary_text(self.texts["library_vectors_validation_failed"])

    def _cleanup_local_vector_detail_worker(self, worker):
        if self._local_vector_detail_worker is worker:
            self._local_vector_detail_worker = None
        try:
            worker.deleteLater()
        except Exception as exc:
            from src.app.logging_utils import note_swallowed

            note_swallowed(exc, "ui/windows/gui_library_index_issues.py:2875")
            pass

    def _local_vector_asset_state_text(self, asset_state):
        state_key = str(asset_state or "").strip().lower() or "ready"
        return self.texts.get(f"library_asset_state_{state_key}", state_key)

    def _local_vector_failure_reason_text(self, reason):
        reason_key = str(reason or "").strip().lower()
        if not reason_key:
            return ""
        return self.texts.get(f"library_sync_failure_reason_{reason_key}", reason_key)

    def _open_vector_detail_payload(self, dialog, payload, item=None):
        column = item.column() if item is not None else 1
        library_path = str(payload.get("library_path", "")).strip()
        video_rel_path = str(payload.get("video_rel_path", "")).strip()
        video_id = str(payload.get("video_id", "")).strip()
        legacy_npy_file = str(payload.get("legacy_npy_file") or payload.get("vector_file", "")).strip()
        lance_dir = str(payload.get("lance_dir", "")).strip()

        if column == 1:
            if not library_path:
                dialog.status_hint.setText(self.texts["details_nothing_selected"])
                return
            open_folder_in_explorer(library_path)
            dialog.status_hint.setText(library_path)
            return

        if column == 2:
            if not library_path or not video_rel_path:
                dialog.status_hint.setText(self.texts["details_nothing_selected"])
                return
            video_path = os.path.join(library_path, video_rel_path)
            if os.path.exists(video_path):
                open_in_explorer(video_path)
                dialog.status_hint.setText(video_path)
            else:
                open_folder_in_explorer(library_path)
                dialog.status_hint.setText(video_path)
            return

        if column == 3:
            if not video_id:
                dialog.status_hint.setText(self.texts["details_nothing_selected"])
                return
            QApplication.clipboard().setText(video_id)
            dialog.status_hint.setText(self.texts["details_copy_done"])
            return

        if column == 4:
            target_dir = lance_dir
            if not target_dir:
                dialog.status_hint.setText(self.texts["details_nothing_selected"])
                return
            open_folder_in_explorer(target_dir) if os.path.isdir(target_dir) else open_in_explorer(target_dir)
            dialog.status_hint.setText(target_dir)
            return

        if column == 7:
            lance_bytes = int(payload.get("lance_storage_bytes", 0) or 0)
            legacy_bytes = int(payload.get("legacy_npy_bytes", 0) or 0)
            dialog.status_hint.setText(
                f"Lance {format_byte_size(lance_bytes)} + legacy {format_byte_size(legacy_bytes)}"
            )
            return

        if column == 8:
            if not legacy_npy_file:
                dialog.status_hint.setText(self.texts["details_nothing_selected"])
                return
            if os.path.exists(legacy_npy_file):
                open_in_explorer(legacy_npy_file)
            else:
                open_folder_in_explorer(os.path.dirname(legacy_npy_file))
            hint = self.texts.get("library_vectors_legacy_npy_hint", "").format(path=legacy_npy_file)
            dialog.status_hint.setText(hint or legacy_npy_file)

    def _open_selected_vector_detail_path(self, dialog):
        selected = dialog.get_selected_payloads()
        if not selected:
            dialog.status_hint.setText(self.texts["details_nothing_selected"])
            return
        self._open_vector_detail_payload(dialog, selected[0], dialog.table.currentItem())

    def _copy_selected_vector_detail_path(self, dialog):
        selected = dialog.get_selected_payloads()
        if not selected:
            dialog.status_hint.setText(self.texts["details_nothing_selected"])
            return
        payload = selected[0]
        target_path = (
            payload.get("video_id")
            or payload.get("lance_dir")
            or payload.get("legacy_npy_file")
            or payload.get("vector_file")
            or ""
        )
        QApplication.clipboard().setText(str(target_path))
        dialog.status_hint.setText(self.texts["details_copy_done"])

