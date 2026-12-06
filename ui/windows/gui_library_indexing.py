"""Run visual and dialogue index jobs."""

from __future__ import annotations

import os
import time

from PySide6.QtCore import QEasingCurve, QPropertyAnimation
from PySide6.QtWidgets import QGraphicsOpacityEffect

from ui.controllers.indexing_controller import IndexingController
from src.app.indexing_progress import format_progress_text
from src.services.indexing_service import filter_index_problem_issues


class LibraryIndexingGuiMixin:
    """Index runs, progress, and the indexing controller.

    Mixed into ``ui.windows.library.LibraryGuiMixin``.
    """

    def start_update_index(
        self,
        target_lib=None,
        rebuild_global_assets=True,
        video_ids=None,
        *,
        checked_only: bool = False,
    ):
        from src.services.team_mode_service import is_team_client_mode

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
        selected_ids = video_ids
        if checked_only:
            selected_ids = self.library_page.visual_video_tree.collect_checked_video_ids()
            if not selected_ids:
                self.show_info_dialog(
                    self.texts.get("sync_selected_videos", self.texts.get("update_index", "Sync")),
                    self.texts.get("library_select_videos_first", "Select one or more videos first."),
                    kind="info",
                )
                return
        self.start_index_update(
            target_lib=target_lib,
            force_cleanup_missing_files=False,
            rebuild_global_assets=rebuild_global_assets,
            video_ids=selected_ids,
        )

    def start_dialogue_index(self):
        self._start_dialogue_index_job(mode="auto")

    def start_dialogue_reembed(self):
        # Force OCR rebuild (button label: re-extract subtitles).
        self._start_dialogue_index_job(mode="ocr")

    def clear_selected_dialogue_transcripts(self):
        from src.services.subtitle_library_service import clear_subtitle_transcripts
        from src.storage.dialogue_transcript_store import list_dialogue_transcript_summaries

        title = self.texts.get("clear_dialogue_index", "Clear selected subtitles")
        if self.dialogue_index_running() or self.remove_library_worker_running():
            self.library_page.lbl_status.setText(self.texts.get("index_already_running", ""))
            return

        selected_ids = [
            str(vid).strip()
            for vid in self.library_page.subtitle_video_tree.collect_checked_video_ids()
            if str(vid).strip()
        ]
        if not selected_ids:
            self.show_info_dialog(
                title,
                self.texts.get("library_select_videos_first", "Select one or more videos first."),
                kind="info",
            )
            return

        existing = list_dialogue_transcript_summaries(video_ids=selected_ids)
        if not existing:
            self.show_info_dialog(
                title,
                self.texts.get(
                    "clear_dialogue_index_no_targets",
                    "None of the checked videos have subtitles to clear.",
                ),
                kind="info",
            )
            return

        confirm = self.texts.get(
            "clear_dialogue_index_confirm",
            "Clear OCR subtitle data for {count} checked videos?",
        ).format(count=len(existing))
        if not self.show_confirm_dialog(self.texts.get("confirm_title", "Confirm"), confirm):
            return

        try:
            result = clear_subtitle_transcripts([row["video_id"] for row in existing])
        except Exception as exc:
            from src.app.logging_utils import note_swallowed
            note_swallowed(exc, 'ui/windows/gui_library_indexing.py:1300')
            self.show_error_dialog(
                self.texts.get("clear_dialogue_index_failed", "Failed to clear subtitles"),
                str(exc).strip() or repr(exc),
            )
            return

        self.refresh_dialogue_library_table()
        self.library_page.lbl_status.setText(
            self.texts.get(
                "clear_dialogue_index_done",
                "Cleared subtitles for {cleared} video(s) (requested {requested}).",
            ).format(
                cleared=int(result.get("cleared_count") or 0),
                requested=int(result.get("requested_count") or 0),
            )
        )

    def _format_dialogue_stage(self, stage_token: str) -> str:
        token = str(stage_token or "").strip()
        if not token:
            return ""
        head = token.split("|", 1)[0]
        detail = ""
        if token.startswith("dialogue_embed|") or token.startswith("subtitle_ocr|"):
            parts = token.split("|")
            if len(parts) >= 3:
                detail = f"{parts[1]}/{parts[2]}"
            head = "dialogue_embed" if token.startswith("dialogue_embed|") else "subtitle_ocr"
        mapping = {
            "dialogue_extract": "dialogue_stage_extract",
            "dialogue_asr": "dialogue_stage_asr",
            "dialogue_merge": "dialogue_stage_merge",
            "dialogue_save_transcript": "dialogue_stage_save_transcript",
            "dialogue_reuse_transcripts": "dialogue_stage_reuse",
            "dialogue_embed": "dialogue_stage_embed",
            "dialogue_upsert": "dialogue_stage_upsert",
            "dialogue_done": "dialogue_stage_done",
            "dialogue_index_done": "dialogue_stage_done",
            "subtitle_extract_audio": "dialogue_stage_extract",
            "subtitle_probe": "dialogue_stage_extract",
            "subtitle_vad": "dialogue_stage_asr",
            "subtitle_ocr": "dialogue_stage_ocr",
            "subtitle_merge": "dialogue_stage_merge",
            "subtitle_reuse": "dialogue_stage_reuse",
            "subtitle_done": "dialogue_stage_done",
        }
        key = mapping.get(head, "")
        if not key:
            return token
        template = self.texts.get(key, token)
        try:
            return template.format(detail=detail or "…")
        except Exception:
            return template

    def _start_dialogue_index_job(self, *, mode: str = "auto"):
        if not self._ensure_startup_migration_idle("feature_indexing"):
            return
        title_key = "build_dialogue_index"
        mode_value = str(mode or "auto").strip().lower() or "auto"
        reembed = mode_value == "reembed"
        if reembed:
            title_key = "reembed_dialogue_index"
        elif mode_value == "ocr":
            title_key = "build_dialogue_index"
        title = self.texts.get(title_key, title_key)

        if (
            self.indexing_controller.is_busy()
            or self.dialogue_index_running()
            or self.remove_library_worker_running()
        ):
            message = self.texts.get("index_already_running", "An indexing job is already running.")
            self.library_page.progress_status.set_status_text(message, tone="warn")
            self.show_info_dialog(title, message, kind="warning")
            return

        # Subtitle OCR needs FFmpeg + RapidOCR, not CLIP visual models.
        from src.utils import has_ffmpeg

        if not has_ffmpeg():
            message = self.texts.get(
                "build_dialogue_index_missing_ffmpeg",
                "FFmpeg is required for subtitle extraction. Configure it in Settings.",
            )
            self.library_page.lbl_status.setText(message)
            self.show_info_dialog(title, message, kind="warning")
            return

        try:
            self._run_dialogue_index_job(mode=mode_value, title=title, reembed=reembed)
        except Exception as exc:
            from src.app.logging_utils import get_logger

            get_logger("gui").exception("Subtitle extract UI failed before worker start")
            self.show_error_dialog(
                self.texts.get("build_dialogue_index_failed", "Dialogue index failed"),
                str(exc).strip() or repr(exc),
            )

    def _resolve_dialogue_index_targets(self, selected_ids: set[str]) -> list[dict]:
        """Build extract targets from the tree / registry without rescanning disks."""

        from src.services.dialogue_index_service import list_dialogue_index_targets

        targets: list[dict] = []
        seen: set[str] = set()
        tree = self.library_page.subtitle_video_tree
        for ent in tree.collect_checked_entries():
            video_id = str((ent or {}).get("video_id") or "").strip()
            if not video_id or video_id in seen:
                continue
            if selected_ids and video_id not in selected_ids:
                continue
            video_path = str((ent or {}).get("video_path") or "").strip()
            if not video_path:
                continue
            if (ent or {}).get("source_exists") is False:
                continue
            if not os.path.isfile(video_path):
                continue
            seen.add(video_id)
            targets.append(
                {
                    "video_id": video_id,
                    "video_path": video_path,
                    "library_path": str((ent or {}).get("library_path") or ""),
                }
            )

        missing_ids = selected_ids - seen if selected_ids else set()
        if missing_ids:
            for item in list_dialogue_index_targets(register=False):
                video_id = str((item or {}).get("video_id") or "").strip()
                if video_id not in missing_ids or video_id in seen:
                    continue
                seen.add(video_id)
                targets.append(dict(item))
        return targets

    def _run_dialogue_index_job(self, *, mode: str, title: str, reembed: bool):
        from src.services.dialogue_index_service import (
            ensure_dialogue_asr_ready,
            list_dialogue_reembed_targets,
        )
        from src.storage.dialogue_transcript_store import list_dialogue_transcript_summaries

        self.switch_page("dialogue")
        mode_value = str(mode or "auto").strip().lower() or "auto"

        selected_ids = {
            str(vid).strip()
            for vid in self.library_page.subtitle_video_tree.collect_checked_video_ids()
            if str(vid).strip()
        }
        if not selected_ids:
            self.show_info_dialog(
                title,
                self.texts.get("library_select_videos_first", "Select one or more videos first."),
                kind="info",
            )
            return

        self.library_page.lbl_status.setText(
            self.texts.get("build_dialogue_index_preparing", "Preparing subtitle extraction…")
        )

        if reembed:
            targets = [
                item
                for item in list_dialogue_reembed_targets()
                if str((item or {}).get("video_id") or "").strip() in selected_ids
            ]
            if not targets:
                self.show_info_dialog(
                    title,
                    self.texts.get(
                        "reembed_dialogue_index_no_targets",
                        "No dialogue transcripts to re-embed.",
                    ),
                    kind="info",
                )
                return
            confirm = self.texts.get(
                "reembed_dialogue_index_confirm",
                "Force re-OCR subtitles for {count} videos (strategy: {strategy})?",
            ).format(count=len(targets), strategy=self._subtitle_strategy_label())
            running = self.texts.get(
                "reembed_dialogue_index_running",
                "Re-embedding dialogue vectors...",
            )
        else:
            targets = self._resolve_dialogue_index_targets(selected_ids)
            if not targets:
                self.show_info_dialog(
                    title,
                    self.texts.get(
                        "build_dialogue_index_no_targets",
                        "No ready videos to index. Selected files may be missing on disk, "
                        "or are not registered in the subtitle library — refresh the list and retry.",
                    ),
                    kind="info",
                )
                return
            existing_ids = {
                str(row.get("video_id") or "").strip()
                for row in list_dialogue_transcript_summaries()
            }
            needs_asr = any(
                str((item or {}).get("video_id") or "").strip() not in existing_ids for item in targets
            )
            # Lightweight check only (no RapidOCR/ORT import on UI thread).
            # mode=ocr is "re-extract" and always runs OCR.
            if mode_value == "ocr" or needs_asr:
                asr_ready, asr_error = ensure_dialogue_asr_ready(import_engine=False)
                if not asr_ready:
                    self.show_info_dialog(
                        title,
                        self.texts.get(
                            "build_dialogue_index_missing_asr",
                            "Import RapidOCR first (Understanding / Settings → Import Model).",
                        )
                        + (f"\n\n{asr_error}" if asr_error else ""),
                        kind="warning",
                    )
                    return
            confirm = self.texts.get(
                "build_dialogue_index_confirm",
                "Build dialogue index for {count} videos (strategy: {strategy})?",
            ).format(count=len(targets), strategy=self._subtitle_strategy_label())
            running = self.texts.get("build_dialogue_index_running", "Building dialogue index...")

        # Show confirm immediately — do not import OCR engines before the dialog.
        if not self.show_confirm_dialog(
            self.texts.get("confirm_title", "Confirm"),
            confirm,
            kind="info",
        ):
            return

        self._launch_dialogue_index_worker(targets, mode_value=mode_value, running=running)

    def start_agent_subtitle_extract(self, *, library_paths=None, video_ids=None, video_paths=None):
        """Extract subtitles for the given videos. No confirm dialog. Returns a reason."""
        from src.services.dialogue_index_service import (
            ensure_dialogue_asr_ready,
            list_dialogue_index_targets,
        )
        from src.services.search_scope import normalize_scope_path
        from src.storage.dialogue_transcript_store import list_dialogue_transcript_summaries
        from src.utils import has_ffmpeg

        if (
            self.indexing_controller.is_busy()
            or self.dialogue_index_running()
            or self.remove_library_worker_running()
        ):
            return "already_running"
        if not has_ffmpeg():
            self.library_page.lbl_status.setText(
                self.texts.get(
                    "build_dialogue_index_missing_ffmpeg",
                    "FFmpeg is required for subtitle extraction.",
                )
            )
            return "ffmpeg_unavailable"

        libs = {
            normalize_scope_path(path)
            for path in (library_paths or [])
            if str(path or "").strip()
        }
        ids = {str(item).strip() for item in (video_ids or []) if str(item or "").strip()}
        paths = {
            normalize_scope_path(path)
            for path in (video_paths or [])
            if str(path or "").strip()
        }
        narrow = video_ids is not None or video_paths is not None
        targets = []
        for item in list_dialogue_index_targets(register=False):
            library_path = normalize_scope_path(str(item.get("library_path") or ""))
            video_id = str(item.get("video_id") or "").strip()
            video_path = normalize_scope_path(str(item.get("video_path") or ""))
            if libs and library_path not in libs:
                continue
            if narrow and video_id not in ids and video_path not in paths:
                continue
            targets.append(dict(item))
        if not targets:
            return "no_targets"

        existing_ids = {
            str(row.get("video_id") or "").strip()
            for row in list_dialogue_transcript_summaries()
        }
        needs_asr = any(str(item.get("video_id") or "").strip() not in existing_ids for item in targets)
        if needs_asr:
            asr_ready, _asr_error = ensure_dialogue_asr_ready(import_engine=False)
            if not asr_ready:
                self.library_page.lbl_status.setText(
                    self.texts.get(
                        "build_dialogue_index_missing_asr",
                        "Import RapidOCR before extracting subtitles.",
                    )
                )
                return "ocr_unavailable"

        running = self.texts.get("build_dialogue_index_running", "Building dialogue index...")
        if not self._launch_dialogue_index_worker(targets, mode_value="auto", running=running, silent=True):
            return "failed"
        return "started"

    def _launch_dialogue_index_worker(self, targets, *, mode_value, running, silent=False):
        from src.storage.dialogue_transcript_store import ensure_shared_transcripts

        try:
            ensure_shared_transcripts()
        except Exception as exc:
            from src.app.logging_utils import note_swallowed

            note_swallowed(exc, "ui/windows/gui_library_indexing.py:launch_dialogue")
            message = str(exc).strip() or repr(exc)
            if silent:
                self.library_page.lbl_status.setText(message)
            else:
                self.show_error_dialog(
                    self.texts.get("build_dialogue_index_failed", "Dialogue index failed"),
                    message,
                )
            return False

        from ui.workers import DialogueIndexWorker

        sample_interval_sec = self.read_subtitle_sample_interval()
        sample_strategy = self.read_subtitle_sample_strategy()
        ocr_batch_size = self.read_subtitle_ocr_batch()

        self.library_page.btn_sync_db.setEnabled(False)
        self.library_page.btn_refresh_visual_library.setEnabled(False)
        if hasattr(self.library_page, "btn_fix_missing_vectors"):
            self.library_page.btn_fix_missing_vectors.setEnabled(False)
        self.library_page.btn_build_dialogue_index.setEnabled(False)
        self.library_page.btn_reembed_dialogue.setEnabled(False)
        self.library_page.btn_clear_dialogue.setEnabled(False)
        self.library_page.btn_import_subtitle_srt.setEnabled(False)
        self.library_page.btn_export_dialogue.setEnabled(False)
        self.library_page.btn_refresh_dialogue_library.setEnabled(False)
        self.library_page.input_subtitle_sample_interval.setEnabled(False)
        self.library_page.input_subtitle_sample_strategy.setEnabled(False)
        self.library_page.input_subtitle_ocr_batch.setEnabled(False)
        self.library_page.btn_add_lib.setEnabled(False)
        self.library_page.btn_remove_lib.setEnabled(False)
        self.apply_cleanup_missing_button_state(bool(getattr(self, "_last_cleanup_missing_available", False)), force_disabled=True)
        self.library_page.btn_stop_dialogue_index.setEnabled(True)
        self.library_page.btn_stop_dialogue_index.setVisible(True)
        self.library_page.progress_bar.setVisible(True)
        self.library_page.progress_bar.setValue(0)
        self.library_page.lbl_status.setText(running)
        self._dialogue_index_ui_mode = mode_value

        worker = DialogueIndexWorker(
            targets=targets,
            mode=mode_value,
            sample_interval_sec=sample_interval_sec,
            sample_strategy=sample_strategy,
            ocr_batch_size=ocr_batch_size,
        )
        self.dialogue_index_worker = worker
        worker.progress_signal.connect(self._update_dialogue_index_progress)
        worker.error_signal.connect(self._handle_dialogue_index_error)
        worker.finished_signal.connect(self._finish_dialogue_index)
        # Keep the QThread alive until Qt reports it has fully stopped; clearing the
        # Python ref from finished_signal (emitted inside run()) can native-crash.
        worker.finished.connect(lambda w=worker: self._cleanup_dialogue_index_worker(w))
        worker.start()
        return True

    def dialogue_index_running(self) -> bool:
        worker = getattr(self, "dialogue_index_worker", None)
        return bool(worker is not None and worker.isRunning())

    def _cleanup_dialogue_index_worker(self, worker) -> None:
        if getattr(self, "dialogue_index_worker", None) is worker:
            self.dialogue_index_worker = None
        try:
            worker.deleteLater()
        except Exception as exc:
            from src.app.logging_utils import note_swallowed

            note_swallowed(exc, "ui/windows/gui_library_indexing.py:1897")
            pass

    def _update_dialogue_index_progress(self, value, text):
        self.library_page.progress_bar.setValue(int(value))
        raw = str(text or "")
        reembed = str(getattr(self, "_dialogue_index_ui_mode", "") or "") == "reembed"
        if raw.startswith("dialogue_index|"):
            parts = raw.split("|")
            if len(parts) >= 3:
                stage_token = "|".join(parts[3:]) if len(parts) > 3 else ""
                stage = self._format_dialogue_stage(stage_token) or stage_token or "…"
                self.library_page.lbl_status.setText(
                    self.texts.get(
                        "build_dialogue_index_progress",
                        "Dialogue {current}/{total}: {stage}",
                    ).format(current=parts[1], total=parts[2], stage=stage)
                )
                return
        self.library_page.lbl_status.setText(
            self.texts.get(
                "reembed_dialogue_index_running" if reembed else "build_dialogue_index_running",
                "Building dialogue index...",
            )
        )

    def _handle_dialogue_index_error(self, message):
        self.show_error_dialog(
            self.texts.get("build_dialogue_index_failed", "Dialogue index failed"),
            message,
        )

    def _finish_dialogue_index(self, success, stopped, summary):
        if getattr(self, "_agent_subtitle_prepare", False):
            self._clear_agent_subtitle_prepare()
        try:
            self.library_page.btn_sync_db.setEnabled(True)
            self.library_page.btn_refresh_visual_library.setEnabled(True)
            self.library_page.btn_build_dialogue_index.setEnabled(True)
            self.library_page.btn_reembed_dialogue.setEnabled(True)
            self.library_page.btn_clear_dialogue.setEnabled(True)
            self.library_page.btn_import_subtitle_srt.setEnabled(True)
            self.library_page.btn_export_dialogue.setEnabled(True)
            self.library_page.btn_refresh_dialogue_library.setEnabled(True)
            self.library_page.input_subtitle_sample_interval.setEnabled(True)
            self.library_page.input_subtitle_sample_strategy.setEnabled(True)
            self.library_page.input_subtitle_ocr_batch.setEnabled(True)
            self.library_page.btn_add_lib.setEnabled(True)
            self.refresh_cleanup_missing_button_state(probe=True)
            self.refresh_fix_missing_vectors_button()
            self.library_page.btn_stop_dialogue_index.setEnabled(False)
            self.library_page.btn_stop_dialogue_index.setVisible(False)
            self.library_page.progress_bar.setVisible(False)
            self.refresh_remove_library_button()
            payload = dict(summary or {})
            reembed = str(payload.get("mode") or getattr(self, "_dialogue_index_ui_mode", "") or "") == "reembed"
            self._dialogue_index_ui_mode = ""
            failed_count = int(payload.get("failed", 0) or 0)
            errors = [str(item).strip() for item in list(payload.get("errors") or []) if str(item).strip()]
            if stopped:
                status = self.texts.get("build_dialogue_index_stopped", "Dialogue index stopped.")
            elif success:
                done_key = "reembed_dialogue_index_done" if reembed else "build_dialogue_index_done"
                status = self.texts.get(
                    done_key,
                    "Dialogue index done: {ok} ok, {failed} failed, {segments} segments.",
                ).format(
                    ok=int(payload.get("ok", 0) or 0),
                    failed=failed_count,
                    segments=int(payload.get("segment_rows", 0) or 0),
                    reused=int(payload.get("reused", 0) or 0),
                )
            else:
                status = self.texts.get("build_dialogue_index_failed", "Dialogue index failed")
            attention = (not success and not stopped) or failed_count > 0
            self.library_page.progress_status.set_status_text(status, tone="warn" if attention else "")
            # Per-video OCR failures used to finish "successfully" with only a status
            # line — packaged installs missing RapidOCR config.yaml looked like no UI reaction.
            if (not stopped) and failed_count > 0:
                detail_lines = errors[:5]
                if len(errors) > 5:
                    detail_lines.append(f"… (+{len(errors) - 5})")
                detail = "\n".join(detail_lines)
                self.show_error_dialog(
                    self.texts.get("build_dialogue_index_failed", "Dialogue index failed"),
                    status + (f"\n\n{detail}" if detail else ""),
                )
        finally:
            # Defer tree rebuild so this slot returns before touching heavy UI/SQLite,
            # and so the worker thread can fully exit first.
            from PySide6.QtCore import QTimer

            QTimer.singleShot(0, self._refresh_after_dialogue_index)

    def _refresh_after_dialogue_index(self) -> None:
        try:
            self.refresh_library_table()
        except Exception as exc:
            from src.app.logging_utils import note_swallowed

            note_swallowed(exc, "ui/windows/gui_library_indexing.py:1990")
            pass
        try:
            self.refresh_dialogue_library_table()
        except Exception as exc:
            from src.app.logging_utils import note_swallowed

            note_swallowed(exc, "ui/windows/gui_library_indexing.py:1994")
            pass
        if hasattr(self, "_sync_tray_stop_action"):
            try:
                self._sync_tray_stop_action()
            except Exception as exc:
                from src.app.logging_utils import note_swallowed

                note_swallowed(exc, "ui/windows/gui_library_indexing.py:1999")
                pass

    def start_debug_gpu_oom(self):
        self.start_index_update(debug_failure="gpu_oom")

    def start_debug_system_oom(self):
        self.start_index_update(debug_failure="system_oom")

    def start_index_update(
        self,
        target_lib=None,
        force_cleanup_missing_files=False,
        cleanup_missing_entries=None,
        rebuild_global_assets=True,
        debug_failure="",
        index_from_vectors_only=False,
        video_ids=None,
    ):
        try:
            from src.services.indexing_runtime_status import set_index_prepare_running

            if not self.check_runtime_resources():
                set_index_prepare_running(False)
                return False
            if not getattr(self, "_runtime_warmup_ready", False):
                self.ensure_runtime_warmup(
                    lambda: self.start_index_update(
                        target_lib=target_lib,
                        force_cleanup_missing_files=force_cleanup_missing_files,
                        cleanup_missing_entries=cleanup_missing_entries,
                        rebuild_global_assets=rebuild_global_assets,
                        debug_failure=debug_failure,
                        index_from_vectors_only=index_from_vectors_only,
                        video_ids=video_ids,
                    )
                )
                return True
            self.switch_page("library")
            if (
                self.indexing_controller.is_busy()
                or self.dialogue_index_running()
                or self.remove_library_worker_running()
            ):
                set_index_prepare_running(False)
                self.library_page.lbl_status.setText(self.texts.get("index_already_running", ""))
                return False
            self.library_page.btn_sync_db.setEnabled(False)
            self.library_page.btn_refresh_visual_library.setEnabled(False)
            if hasattr(self.library_page, "btn_fix_missing_vectors"):
                self.library_page.btn_fix_missing_vectors.setEnabled(False)
            self.library_page.btn_build_dialogue_index.setEnabled(False)
            self.library_page.btn_reembed_dialogue.setEnabled(False)
            self.library_page.btn_clear_dialogue.setEnabled(False)
            self.library_page.btn_import_subtitle_srt.setEnabled(False)
            self.library_page.btn_export_dialogue.setEnabled(False)
            self.library_page.input_subtitle_sample_interval.setEnabled(False)
            self.library_page.input_subtitle_sample_strategy.setEnabled(False)
            self.library_page.input_subtitle_ocr_batch.setEnabled(False)
            self.library_page.btn_stop_index.setEnabled(True)
            self.library_page.btn_stop_index.setVisible(True)
            self.library_page.btn_add_lib.setEnabled(False)
            self.library_page.btn_remove_lib.setEnabled(False)
            self.apply_index_issue_button_state(False)
            self.apply_cleanup_missing_button_state(bool(getattr(self, "_last_cleanup_missing_available", False)), force_disabled=True)
            if getattr(self, "_debug_tools_enabled", False):
                self.library_page.btn_debug_gpu_oom.setEnabled(False)
                self.library_page.btn_debug_system_oom.setEnabled(False)
            self.library_page.progress_bar.setVisible(True)
            self._last_index_issues = []
            self.last_index_issue_target = target_lib
            self._indexing_progress_file_index = 0
            self._indexing_progress_ui_at = 0.0
            self._indexing_tree_refresh_at = 0.0
            # Do not rebuild the video tree here — expensive for huge libraries.
            start_kwargs = {
                "target_lib": target_lib,
                "force_cleanup_missing_files": force_cleanup_missing_files,
                "cleanup_missing_entries": cleanup_missing_entries,
                "rebuild_global_assets": rebuild_global_assets,
                "index_from_vectors_only": index_from_vectors_only,
                "video_ids": video_ids,
            }
            if debug_failure:
                start_kwargs["debug_failure"] = debug_failure
            if self.indexing_controller.start(**start_kwargs):
                self.ui_state.set_indexing_running(True)
                if hasattr(self, "_sync_tray_stop_action"):
                    self._sync_tray_stop_action()
            else:
                set_index_prepare_running(False)
                self._refresh_search_session_hint()
                if hasattr(self, "_refresh_understanding_ui"):
                    self._refresh_understanding_ui()
                return False
            self._refresh_search_session_hint()
            if hasattr(self, "_refresh_understanding_ui"):
                self._refresh_understanding_ui()
            return True
        except Exception as exc:
            from src.services.indexing_runtime_status import set_index_prepare_running

            set_index_prepare_running(False)
            self.show_error_dialog(self.texts["index_start_failed"], exc)
            return False

    def stop_update_index(self):
        if self.dialogue_index_running():
            worker = getattr(self, "dialogue_index_worker", None)
            if worker is not None and hasattr(worker, "stop"):
                worker.stop()
                self.library_page.lbl_status.setText(self.texts["index_stop_requested"])
                self.library_page.btn_stop_index.setEnabled(False)
            return
        if not self.indexing_controller.is_running():
            return
        if self.indexing_controller.request_stop():
            self.library_page.lbl_status.setText(self.texts["index_stop_requested"])
            self.library_page.btn_stop_index.setEnabled(False)

    def _update_indexing_progress(self, value, text):
        from src.app.indexing_progress import parse_progress_token

        now = time.monotonic()
        raw = str(text or "")
        activity = getattr(getattr(self, "sidebar", None), "activity", None)
        if activity is not None:
            activity.note_index(raw, now=now)
        payload = parse_progress_token(raw) or {}
        file_index = int(payload.get("file_index") or 0)
        stage = str(payload.get("stage") or "").strip().lower()
        last_file = int(getattr(self, "_indexing_progress_file_index", 0) or 0)
        file_changed = bool(file_index and file_index != last_file)
        if file_changed:
            self._indexing_progress_file_index = file_index

        # Tree rebuild is O(libraries) header work + meta load; never do it per file
        # when users have 10k+ videos. Refresh at most every few seconds, or on finish.
        if file_changed or stage == "file":
            last_tree = float(getattr(self, "_indexing_tree_refresh_at", 0.0) or 0.0)
            if now - last_tree >= 4.0:
                self._indexing_tree_refresh_at = now
                self.refresh_library_table()
            if hasattr(self, "_sync_tray_stop_action"):
                self._sync_tray_stop_action()

        last_ui = float(getattr(self, "_indexing_progress_ui_at", 0.0) or 0.0)
        if not file_changed and now - last_ui < 0.2:
            return
        self._indexing_progress_ui_at = now
        self.library_page.progress_bar.setValue(int(value))
        self.library_page.lbl_status.setText(format_progress_text(raw, self.texts))

    def _finish_indexing(self, success, target_lib, stopped=False, has_search_assets=False, issues=None, rebuild_global_assets=True):
        activity = getattr(getattr(self, "sidebar", None), "activity", None)
        if activity is not None:
            activity.note_index_idle()
        self.ui_state.set_indexing_running(False)
        self.library_page.btn_sync_db.setEnabled(True)
        self.library_page.btn_refresh_visual_library.setEnabled(True)
        self.library_page.btn_build_dialogue_index.setEnabled(True)
        self.library_page.btn_reembed_dialogue.setEnabled(True)
        self.library_page.btn_clear_dialogue.setEnabled(True)
        self.library_page.btn_import_subtitle_srt.setEnabled(True)
        self.library_page.btn_export_dialogue.setEnabled(True)
        self.library_page.input_subtitle_sample_interval.setEnabled(True)
        self.library_page.input_subtitle_sample_strategy.setEnabled(True)
        self.library_page.input_subtitle_ocr_batch.setEnabled(True)
        self.library_page.btn_stop_index.setEnabled(False)
        self.library_page.btn_stop_index.setVisible(False)
        self.library_page.btn_add_lib.setEnabled(True)
        if getattr(self, "_debug_tools_enabled", False):
            self.library_page.btn_debug_gpu_oom.setEnabled(True)
            self.library_page.btn_debug_system_oom.setEnabled(True)
        self.library_page.progress_bar.setVisible(False)
        self.push_inference_status()
        self.refresh_library_table()
        self.refresh_remove_library_button()
        issue_list = filter_index_problem_issues(issues)
        issue_count = len(issue_list)
        self._last_index_issues = issue_list
        self.last_index_issue_target = target_lib
        self.apply_index_issue_button_state(issue_count > 0)
        selection_matched_none = any(
            str(item.get("reason") or "").strip().lower() == "selection_matched_none"
            for item in issue_list
            if isinstance(item, dict)
        )
        if stopped:
            status_text = self.texts["index_stopped"]
            try:
                from src.services.library_service import collect_reindexable_missing_video_ids

                leftover = len(collect_reindexable_missing_video_ids())
            except Exception as exc:
                from src.app.logging_utils import note_swallowed

                note_swallowed(exc, "ui/windows/gui_library_indexing.py:2284")
                leftover = 0
            if leftover:
                status_text = (
                    f"{status_text} "
                    + self.texts.get(
                        "index_stopped_fix_hint",
                        "仍有 {count} 个可修复项，可点「修复向量」继续。",
                    ).format(count=leftover)
                )
        elif success:
            if selection_matched_none:
                status_text = self.texts.get(
                    "library_sync_failure_reason_selection_matched_none",
                    self.texts["index_updated_empty"],
                )
            elif has_search_assets:
                status_text = self.texts["index_updated_single"] if target_lib else self.texts["index_updated"]
            else:
                status_text = self.texts["index_updated_empty_single"] if target_lib else self.texts["index_updated_empty"]
            if issue_count:
                status_text = f"{status_text} {self.texts['index_issue_summary'].format(count=issue_count)}"
            try:
                from src.services.library_service import collect_reindexable_missing_video_ids

                leftover = len(collect_reindexable_missing_video_ids())
            except Exception as exc:
                from src.app.logging_utils import note_swallowed

                note_swallowed(exc, "ui/windows/gui_library_indexing.py:2310")
                leftover = 0
            if leftover:
                status_text = (
                    f"{status_text} "
                    + self.texts.get(
                        "fix_missing_vectors_after_sync_hint",
                        "另有 {count} 个向量缺失（源文件仍在），可点「修复向量」。",
                    ).format(count=leftover)
                )
            if (not has_search_assets or selection_matched_none) and not stopped:
                if selection_matched_none:
                    dialog_text = self.texts.get(
                        "index_selection_matched_none_dialog",
                        status_text,
                    )
                else:
                    dialog_text = self.texts.get(
                        "index_updated_empty_dialog",
                        status_text,
                    )
                self.show_info_dialog(
                    self.texts.get("warning_title", self.texts.get("success_title", "Warning")),
                    dialog_text,
                    kind="warning",
                )
        else:
            status_text = self.texts["index_failed"]
        needs_attention = (not success) or bool(issue_count) or selection_matched_none
        if success or stopped:
            needs_attention = needs_attention or bool(leftover)
        if success and not stopped and not has_search_assets:
            needs_attention = True
        self.library_page.progress_status.set_status_text(
            status_text,
            tone="warn" if needs_attention else "",
        )
        self.refresh_fix_missing_vectors_button()
        self._refresh_search_session_hint()
        if hasattr(self, "_refresh_understanding_ui"):
            self._refresh_understanding_ui()
        self._show_index_issue_guidance(issue_list)
        if hasattr(self, "_sync_tray_stop_action"):
            self._sync_tray_stop_action()
        if hasattr(self, "_maybe_close_when_busy_work_stops"):
            self._maybe_close_when_busy_work_stops()
        elif self._close_when_indexing_stops:
            self._close_when_indexing_stops = False
            self.close()

    def _refresh_search_session_hint(self):
        if hasattr(self, "_refresh_search_panel_state"):
            self._refresh_search_panel_state()
        indexing_running = self.ui_state.indexing_running
        self.search_page.indexing_notice.setVisible(indexing_running)
        if indexing_running:
            self._start_search_indexing_notice_animation()
        else:
            self._stop_search_indexing_notice_animation()

    def _start_search_indexing_notice_animation(self):
        if self._search_indexing_notice_effect is None:
            effect = QGraphicsOpacityEffect(self.search_page.indexing_notice)
            effect.setOpacity(1.0)
            self.search_page.indexing_notice.setGraphicsEffect(effect)
            self._search_indexing_notice_effect = effect
        if self._search_indexing_notice_animation is None:
            animation = QPropertyAnimation(self._search_indexing_notice_effect, b"opacity", self)
            animation.setStartValue(1.0)
            animation.setEndValue(0.55)
            animation.setDuration(900)
            animation.setEasingCurve(QEasingCurve.InOutSine)
            animation.setLoopCount(-1)
            self._search_indexing_notice_animation = animation
        if self._search_indexing_notice_animation.state() != QPropertyAnimation.Running:
            self._search_indexing_notice_animation.start()

    def _stop_search_indexing_notice_animation(self):
        animation = self._search_indexing_notice_animation
        if animation is not None and animation.state() == QPropertyAnimation.Running:
            animation.stop()
        if self._search_indexing_notice_effect is not None:
            self._search_indexing_notice_effect.setOpacity(1.0)

    def _bind_indexing_controller(self):
        """Create the library indexing controller."""
        self.indexing_controller = IndexingController(self)
        self.indexing_controller.status_changed.connect(self._update_indexing_progress)
        self.indexing_controller.runtime_status_changed.connect(self.push_inference_status)
        self.indexing_controller.error_occurred.connect(self._handle_indexing_error)
        self.indexing_controller.finished.connect(self._finish_indexing)
        self.indexing_controller.register_progress.connect(self._update_library_register_progress)
        self.indexing_controller.register_error.connect(self._handle_library_register_error)
        self.indexing_controller.register_finished.connect(self._finish_library_register)
        self.dialogue_index_worker = None
