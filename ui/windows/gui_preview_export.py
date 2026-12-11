"""Queue and report preview clip exports."""

from __future__ import annotations

import os

from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
)

from src.app.logging_utils import get_logger
from src.utils import format_timecode_seconds, open_folder_in_explorer, open_in_explorer
from ui.dialogs.export_clip_mode_dialog import prompt_export_encode_mode
from ui.dialogs import ResourceTableDialog
from ui.playback.preview_dialog import ExportCancelledError, ExportClipWorker

logger = get_logger("gui_preview")

_EXPORT_ERROR_DETAIL_LIMIT = 240


def _export_failure_detail(result) -> str:
    """Best-effort human-readable reason: stderr tail, or the exception text."""
    if isinstance(result, Exception):
        return str(result).strip()[:_EXPORT_ERROR_DETAIL_LIMIT]
    stderr = str(getattr(result, "stderr", "") or "").strip()
    if stderr:
        return stderr[-_EXPORT_ERROR_DETAIL_LIMIT:]
    return f"ffmpeg exited with code {getattr(result, 'returncode', '?')}"


class PreviewExportMixin:
    """Preview export queue, progress, and finished files.

    Mixed into ``ui.windows.preview.PreviewGuiMixin``.
    """

    def _handle_preview_export_status(self, state, text):
        if state in {"queued", "running", "succeeded", "failed", "cancelled"}:
            self.search_page.lbl_status.setText(text)

    def _queue_preview_export(self, video_path, start_sec, end_sec, save_path, encode_mode=None):
        self._preview_export_seq += 1
        task = {
            "id": self._preview_export_seq,
            "video_path": str(video_path),
            "start_sec": float(start_sec),
            "end_sec": float(end_sec),
            "save_path": str(save_path),
            "encode_mode": encode_mode,
            "status": "queued",
            "worker": None,
            "result": None,
        }
        self._preview_export_queue.append(task)
        self._preview_export_tasks.append(task)
        running_count = len(self._preview_export_active)
        queued_count = len(self._preview_export_queue)
        self.search_page.lbl_status.setText(
            self.texts.get(
                "preview_dialog_export_queue_status",
                "Export queued. Running: {running} | Waiting: {queued}",
            ).format(running=running_count, queued=queued_count)
        )
        self._update_preview_action_button_styles()
        self._start_next_preview_exports()

    def _start_next_preview_exports(self):
        while len(self._preview_export_active) < 2 and self._preview_export_queue:
            task = self._preview_export_queue.popleft()
            worker = ExportClipWorker(
                self.preview_controller,
                task["video_path"],
                task["start_sec"],
                task["end_sec"],
                task["save_path"],
                encode_mode=task.get("encode_mode"),
            )
            task["worker"] = worker
            task["status"] = "running"
            self._preview_export_active[task["id"]] = task
            from ui.threading_utils import connect_on_receiver

            connect_on_receiver(
                worker,
                "finished_export(PyObject,QString)",
                self,
                lambda result, path, task_id=task["id"]: self._handle_preview_export_result(task_id, result, path),
            )
            connect_on_receiver(
                worker,
                "finished()",
                self,
                lambda task_id=task["id"]: self._handle_preview_export_finished(task_id),
            )
            worker.start()
            running_count = len(self._preview_export_active)
            queued_count = len(self._preview_export_queue)
            self.search_page.lbl_status.setText(
                self.texts.get(
                    "preview_dialog_export_running_status",
                    "Export started. Running: {running} | Waiting: {queued}",
                ).format(running=running_count, queued=queued_count)
            )

    def _handle_preview_export_result(self, task_id, result, save_path):
        task = self._preview_export_active.get(task_id)
        if task is None:
            return
        task["result"] = result
        if isinstance(result, ExportCancelledError):
            task["status"] = "cancelled"
            text = self.texts.get("preview_dialog_export_cancelled", "Export cancelled.")
        elif isinstance(result, Exception) or getattr(result, "returncode", 1) != 0:
            task["status"] = "failed"
            task["error_detail"] = _export_failure_detail(result)
            text = self.texts.get("export_clip_failed", "Failed to export clip.")
        else:
            task["status"] = "succeeded"
            task.pop("error_detail", None)
            text = self.texts.get("export_clip_success", "Clip exported: {path}").format(path=save_path)
        self.search_page.lbl_status.setText(text)

    def _handle_preview_export_finished(self, task_id):
        task = self._preview_export_active.pop(task_id, None)
        if task is None:
            self._start_next_preview_exports()
            return
        worker = task.get("worker")
        if worker is not None:
            try:
                worker.deleteLater()
            except Exception as exc:
                logger.debug("Preview export worker deleteLater failed: %s", exc)
        self._start_next_preview_exports()
        if self._preview_export_active or self._preview_export_queue:
            self.search_page.lbl_status.setText(
                self.texts.get(
                    "preview_dialog_export_queue_status",
                    "Export queued. Running: {running} | Waiting: {queued}",
                ).format(
                    running=len(self._preview_export_active),
                    queued=len(self._preview_export_queue),
                )
            )
        self._update_preview_action_button_styles()

    def _cancel_all_preview_exports(self, timeout_ms=3000):
        self._preview_export_queue.clear()
        for task in list(self._preview_export_active.values()):
            worker = task.get("worker")
            if worker is None:
                continue
            task["status"] = "cancelled"
            worker.cancel()
        for task in list(self._preview_export_active.values()):
            worker = task.get("worker")
            if worker is None:
                continue
            if not worker.wait(timeout_ms):
                return False
            try:
                worker.deleteLater()
            except Exception as exc:
                logger.debug("Preview export worker deleteLater failed during cancel: %s", exc)
        self._preview_export_active.clear()
        self._update_preview_action_button_styles()
        return True

    def show_preview_export_tasks(self):
        total = len(self._preview_export_tasks)
        if total == 0:
            self.show_info_dialog(
                self.texts.get("preview_export_tasks_title", "Preview Export Tasks"),
                self.texts.get("preview_export_tasks_empty", "No export tasks yet."),
                kind="info",
            )
            return
        headers = self.texts.get(
            "preview_export_tasks_headers",
            ["#", "Status", "Source Video", "Start", "End", "Output File", "Detail"],
        )
        rows = []
        for index, task in enumerate(self._preview_export_tasks, start=1):
            rows.append(
                [
                    index,
                    self._format_preview_export_status(task.get("status")),
                    os.path.basename(task.get("video_path", "")) or task.get("video_path", ""),
                    format_timecode_seconds(task.get("start_sec", 0.0)),
                    format_timecode_seconds(task.get("end_sec", 0.0)),
                    task.get("save_path", ""),
                    str(task.get("error_detail") or ""),
                ]
            )
        subtitle = self.texts.get(
            "preview_export_tasks_subtitle",
            "{total} tasks | running {running} | waiting {queued}",
        ).format(
            total=total,
            running=sum(1 for task in self._preview_export_tasks if task.get("status") == "running"),
            queued=sum(1 for task in self._preview_export_tasks if task.get("status") == "queued"),
        )
        ResourceTableDialog(
            parent=self,
            is_dark=self.is_dark_mode,
            language=self.language,
            title=self.texts.get("preview_export_tasks_title", "Preview Export Tasks"),
            subtitle=subtitle,
            headers=headers,
            rows=rows,
            row_payloads=self._preview_export_tasks,
            export_default_name="preview_export_tasks.json",
            stretch_column=5,
            allow_sorting=False,
            fixed_column_widths={
                0: 52,
                1: 100,
                3: 92,
                4: 92,
                6: 240,
            },
            row_double_click_handler=self._open_preview_export_payload,
        ).exec()

    def _format_preview_export_status(self, status):
        key = f"preview_export_status_{status or 'queued'}"
        return self.texts.get(key, str(status or "queued"))

    def _open_preview_export_payload(self, dialog, payload, item=None):
        output_path = str(payload.get("save_path", "")).strip()
        if not output_path:
            dialog.status_hint.setText(self.texts["details_nothing_selected"])
            return
        if os.path.exists(output_path):
            open_in_explorer(output_path)
        else:
            open_folder_in_explorer(os.path.dirname(output_path))
        dialog.status_hint.setText(output_path)

    def _open_selected_preview_export_path(self, dialog):
        selected = dialog.get_selected_payloads()
        if not selected:
            dialog.status_hint.setText(self.texts["details_nothing_selected"])
            return
        self._open_preview_export_payload(dialog, selected[0], dialog.table.currentItem())

    def _copy_selected_preview_export_path(self, dialog):
        selected = dialog.get_selected_payloads()
        if not selected:
            dialog.status_hint.setText(self.texts["details_nothing_selected"])
            return
        output_path = str(selected[0].get("save_path", "")).strip()
        if not output_path:
            dialog.status_hint.setText(self.texts["details_nothing_selected"])
            return
        QApplication.clipboard().setText(output_path)
        dialog.status_hint.setText(self.texts["details_copy_done"])

    def _prompt_export_encode_mode(self, *, segment_duration_sec: float | None = None) -> str | None:
        return prompt_export_encode_mode(
            self.texts,
            parent=self,
            segment_duration_sec=segment_duration_sec,
        )

    def handle_export_clip(self, path, sec, end_sec=None):
        segment_duration = None
        if end_sec is not None and float(end_sec) > float(sec) + 1e-3:
            segment_duration = float(end_sec) - float(sec)
        encode_mode = self._prompt_export_encode_mode(segment_duration_sec=segment_duration)
        if encode_mode is None:
            return
        from src.services.clip_export_service import (
            export_save_dialog_start,
            remember_export_path,
            suggested_export_clip_name,
        )

        suggested_name = suggested_export_clip_name(path, sec)

        save_path, _ = QFileDialog.getSaveFileName(
            self,
            self.texts.get("export_clip_title", "\u5bfc\u51fa\u9884\u89c8\u7247\u6bb5"),
            export_save_dialog_start(suggested_name),
            self.texts.get("export_clip_filter", "\u89c6\u9891\u6587\u4ef6 (*.mp4 *.mkv *.mov)"),
        )
        if not save_path:
            return
        from ui.dialogs.export_outside_prompt import confirm_outside_library_export

        if not confirm_outside_library_export(self, save_path, self.texts):
            return
        remember_export_path(save_path)
        self._queue_preview_export(
            path,
            float(sec),
            float(end_sec if end_sec is not None else sec),
            save_path,
            encode_mode=encode_mode,
        )

