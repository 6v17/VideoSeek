"""Run understanding evidence generation."""

from __future__ import annotations

import time

from PySide6.QtCore import Qt

from src.app.config import load_config
from ui.controllers.understanding_controller import UnderstandingController
from src.app.indexing_progress import format_progress_text
from src.services.understanding_service import (
    list_ready_video_entries,
)




class UnderstandingActionsMixin:
    """Start, stop, and report understanding generation.

    Mixed into ``ui.windows.understanding.UnderstandingGuiMixin``.
    """

    def start_generate_understanding_evidence(self, target_lib=None, video_id=None):
        if not self._ensure_startup_migration_idle("feature_understanding"):
            return
        if self.indexing_controller.is_running():
            return
        if getattr(self, "understanding_controller", None) and self.understanding_controller.is_running():
            return
        try:
            # Do not probe the remote VLM on the UI thread — that can stall ~3s.
            status = self.fetch_understanding_resource_status(
                probe_remote=False,
                install_bootstrap=False,
            )
        except Exception as exc:
            from src.app.logging_utils import note_swallowed
            note_swallowed(exc, 'ui/windows/gui_understanding.py:1647')
            self.show_error_dialog(self.texts.get("understanding_generation_failed", "Failed to generate evidence."), exc)
            return
        if not status.get("understanding_ready"):
            self._refresh_understanding_ui(status=status)
            self.show_info_dialog(
                self.texts.get("warning_title", "Warning"),
                self.texts.get("understanding_not_ready", "Understanding models are not ready."),
                kind="warning",
            )
            return

        video_id = str(video_id or self.selected_understanding_video_id() or "").strip()
        if not video_id:
            self.show_info_dialog(
                self.texts.get("warning_title", "Warning"),
                self.texts.get("understanding_video_select_hint", "Select an indexed video."),
                kind="warning",
            )
            return
        if self.understanding_page.chunk_timeline.segment_count() <= 0:
            self.show_info_dialog(
                self.texts.get("warning_title", "Warning"),
                self.texts.get("understanding_video_no_chunks", "No semantic chunks for this video."),
                kind="warning",
            )
            return

        self.persist_understanding_job_options()
        page = self.understanding_page
        self.switch_page("understanding")
        page.btn_generate_evidence.setEnabled(False)
        if hasattr(page, "btn_generate_batch"):
            page.btn_generate_batch.setEnabled(False)
        if hasattr(page, "btn_project_tags"):
            page.btn_project_tags.setEnabled(False)
        page.btn_evidence_details.setEnabled(False)
        page.btn_export_video_json.setEnabled(False)
        self.sync_recap_export_button(running=True)
        if hasattr(page, "btn_extract_asr"):
            page.btn_extract_asr.setEnabled(False)
        if hasattr(page, "btn_reload_dialogue_from_library"):
            page.btn_reload_dialogue_from_library.setEnabled(False)
        if hasattr(page, "btn_cluster_speakers"):
            page.btn_cluster_speakers.setEnabled(False)
        if hasattr(page, "btn_rename_speakers"):
            page.btn_rename_speakers.setEnabled(False)
        if hasattr(page, "btn_reset_speakers"):
            page.btn_reset_speakers.setEnabled(False)
        if hasattr(page, "btn_delete_selected_dialogue"):
            page.btn_delete_selected_dialogue.setEnabled(False)
        if hasattr(page, "btn_export_dialogue_json"):
            page.btn_export_dialogue_json.setEnabled(False)
        page.scope_combo.setEnabled(False)
        page.video_combo.setEnabled(False)
        self.set_understanding_config_enabled(False)
        page.btn_stop.setEnabled(True)
        page.btn_stop.setVisible(True)
        with self.freeze_understanding_page_scroll():
            page.progress_bar.setVisible(True)
            page.lbl_status.setText(
                self.texts.get("understanding_generation_started", "Generating…")
            )
            page.understanding_notice.hide()
            self._prepare_understanding_timeline_for_generation()
            resumed = sum(
                1
                for index in range(page.chunk_timeline.segment_count())
                if self.chunk_payload_has_evidence(self.understanding_chunk_payloads.get(index))
            )
            if resumed > 0:
                page.lbl_status.setText(
                    self.texts.get(
                        "understanding_generation_resuming",
                        "Resuming: {saved} segments already saved.",
                    ).format(saved=resumed)
                )

        if self.understanding_controller.start_video(video_id, mode=self.current_understanding_mode()):
            if hasattr(self, "_sync_tray_stop_action"):
                self._sync_tray_stop_action()

    def project_understanding_tags_index(self):
        """Rebuild tag search projection from evidence/tags JSON (manual; does not run VLM)."""
        if not self._ensure_startup_migration_idle("feature_understanding"):
            return
        if self.indexing_controller.is_running():
            return
        if getattr(self, "understanding_controller", None) and self.understanding_controller.is_running():
            return
        page = self.understanding_page
        page.btn_project_tags.setEnabled(False)
        page.lbl_status.setText(
            self.texts.get("understanding_project_tags_running", "Syncing tags to search…")
        )
        try:
            from src.app.config import load_config
            from src.storage.evidence_tags_store import rebuild_all_from_json

            result = rebuild_all_from_json(config=load_config())
        except Exception as exc:
            from src.app.logging_utils import note_swallowed
            note_swallowed(exc, 'ui/windows/gui_understanding.py:1743')
            page.btn_project_tags.setEnabled(True)
            self.show_error_dialog(
                self.texts.get("understanding_project_tags_failed", "Failed to sync tags to search."),
                exc,
            )
            return

        if hasattr(self, "_tags_stats_cache"):
            self._tags_stats_cache = None
        if hasattr(self, "invalidate_tag_search_scope_entries_cache"):
            self.invalidate_tag_search_scope_entries_cache()
        if hasattr(self, "_hide_tag_suggestions"):
            self._hide_tag_suggestions()
        videos = int(result.get("videos_projected") or 0)
        rows = int(result.get("tag_rows") or 0)
        errors = list(result.get("errors") or [])
        page.lbl_status.setText(
            self.texts.get(
                "understanding_project_tags_done",
                "Tag library indexed: {videos} video(s), {rows} tag row(s).",
            ).format(videos=videos, rows=rows)
        )
        page.btn_project_tags.setEnabled(True)
        if errors:
            self.show_info_dialog(
                self.texts.get("warning_title", "Warning"),
                self.texts.get(
                    "understanding_project_tags_partial",
                    "Indexed with {count} error(s). First: {first}",
                ).format(count=len(errors), first=errors[0]),
                kind="warning",
            )
        elif videos <= 0:
            scanned = int(result.get("videos_scanned") or 0)
            by_store = result.get("scanned_by_store") or {}
            if scanned > 0:
                detail = ", ".join(f"{k}={v}" for k, v in sorted(by_store.items()) if v)
                self.show_info_dialog(
                    self.texts.get("info_title", self.texts.get("success_title", "Info")),
                    self.texts.get(
                        "understanding_project_tags_no_tag_fields",
                        "Found {scanned} evidence file(s) ({detail}) but none had chunk tags to index.",
                    ).format(scanned=scanned, detail=detail or "-"),
                    kind="info",
                )
            else:
                self.show_info_dialog(
                    self.texts.get("info_title", self.texts.get("success_title", "Info")),
                    self.texts.get(
                        "understanding_project_tags_empty",
                        "No tags JSON found to index. Generate tags on the Understanding page first.",
                    ),
                    kind="info",
                )

    def start_generate_understanding_batch(self):
        if not self._ensure_startup_migration_idle("feature_understanding"):
            return
        if self.indexing_controller.is_running():
            return
        if getattr(self, "understanding_controller", None) and self.understanding_controller.is_running():
            return
        try:
            # Do not probe the remote VLM on the UI thread — that can stall ~3s.
            status = self.fetch_understanding_resource_status(
                probe_remote=False,
                install_bootstrap=False,
            )
        except Exception as exc:
            from src.app.logging_utils import note_swallowed
            note_swallowed(exc, 'ui/windows/gui_understanding.py:1808')
            self.show_error_dialog(self.texts.get("understanding_generation_failed", "Failed to generate evidence."), exc)
            return
        if not status.get("understanding_ready"):
            self._refresh_understanding_ui(status=status)
            self.show_info_dialog(
                self.texts.get("warning_title", "Warning"),
                self.texts.get("understanding_not_ready", "Understanding models are not ready."),
                kind="warning",
            )
            return

        mode = self.current_understanding_mode()
        target_lib = self.selected_understanding_target_lib() or None
        from src.services.understanding_service import evidence_exists_for_video

        entries = list_ready_video_entries(library_path=target_lib or "", config=load_config())
        pending = [
            entry
            for entry in entries
            if str(entry.get("video_id", "") or "").strip()
            and not evidence_exists_for_video(
                str(entry.get("video_id", "") or "").strip(),
                config=load_config(),
                mode=mode,
            )
        ]
        if not pending:
            self.show_info_dialog(
                self.texts.get("info_title", self.texts.get("success_title", "Info")),
                self.texts.get(
                    "understanding_batch_empty",
                    "No pending videos in this scope for the current mode.",
                ),
                kind="info",
            )
            return

        if not self.show_confirm_dialog(
            self.texts.get("confirm_title", "Confirm"),
            self.texts.get(
                "understanding_batch_confirm",
                "Queue {count} videos in the current scope for {mode}? Already finished ones are skipped. Processes one video at a time.",
            ).format(
                count=len(pending),
                mode=self.texts.get("understanding_mode_motion", mode),
            ),
            kind="question",
        ):
            return

        self.persist_understanding_job_options()
        page = self.understanding_page
        self.switch_page("understanding")
        page.btn_generate_evidence.setEnabled(False)
        page.btn_generate_batch.setEnabled(False)
        if hasattr(page, "btn_project_tags"):
            page.btn_project_tags.setEnabled(False)
        page.btn_evidence_details.setEnabled(False)
        page.btn_export_video_json.setEnabled(False)
        self.sync_recap_export_button(running=True)
        if hasattr(page, "btn_extract_asr"):
            page.btn_extract_asr.setEnabled(False)
        if hasattr(page, "btn_reload_dialogue_from_library"):
            page.btn_reload_dialogue_from_library.setEnabled(False)
        if hasattr(page, "btn_cluster_speakers"):
            page.btn_cluster_speakers.setEnabled(False)
        if hasattr(page, "btn_rename_speakers"):
            page.btn_rename_speakers.setEnabled(False)
        if hasattr(page, "btn_reset_speakers"):
            page.btn_reset_speakers.setEnabled(False)
        if hasattr(page, "btn_delete_selected_dialogue"):
            page.btn_delete_selected_dialogue.setEnabled(False)
        if hasattr(page, "btn_export_dialogue_json"):
            page.btn_export_dialogue_json.setEnabled(False)
        page.scope_combo.setEnabled(False)
        page.video_combo.setEnabled(False)
        self.set_understanding_config_enabled(False)
        page.btn_stop.setEnabled(True)
        page.btn_stop.setVisible(True)
        page.progress_bar.setVisible(True)
        page.progress_bar.setValue(0)
        page.lbl_status.setText(
            self.texts.get(
                "understanding_batch_started",
                "Batch queued: {count} videos…",
            ).format(count=len(pending))
        )
        page.understanding_notice.hide()

        if self.understanding_controller.start(target_lib=target_lib, mode=mode, skip_existing=True):
            if hasattr(self, "_sync_tray_stop_action"):
                self._sync_tray_stop_action()

    def _on_understanding_batch_video_started(self, video_id, current, total):
        video_id = str(video_id or "").strip()
        if not video_id or not hasattr(self, "understanding_page"):
            return
        page = self.understanding_page
        combo = page.video_combo
        # SearchableIdCombo has findData/currentData, not QComboBox.itemData.
        index = combo.findData(video_id, Qt.ItemDataRole.UserRole) if hasattr(combo, "findData") else -1
        if index >= 0 and combo.currentIndex() != index:
            combo.blockSignals(True)
            try:
                combo.setCurrentIndex(index)
            finally:
                combo.blockSignals(False)
        # Always refresh pending/ready markers — first queue item may already be selected.
        self._prepare_understanding_timeline_for_generation()
        page.lbl_status.setText(
            self.texts.get(
                "understanding_batch_progress",
                "Queue {current}/{total}: {video_id}",
            ).format(current=int(current), total=int(total), video_id=video_id)
        )
        page.progress_bar.setVisible(True)
        if page.progress_bar.maximum() <= 0:
            page.progress_bar.setMaximum(100)

    def stop_understanding_generation(self):
        weak_worker = getattr(self, "_recap_rematch_weak_worker", None)
        if weak_worker is not None:
            weak_worker.stop()
            page = self.understanding_page
            page.lbl_status.setText(self.texts.get("understanding_stop_requested", "Stopping…"))
            page.btn_stop.setEnabled(False)
            if hasattr(page, "recap_progress_status"):
                page.recap_progress_status.set_status_text(
                    self.texts.get("understanding_stop_requested", "Stopping…")
                )
            return
        rematch_worker = getattr(self, "_recap_rematch_beat_worker", None)
        if rematch_worker is not None:
            rematch_worker.stop()
            page = self.understanding_page
            page.lbl_status.setText(self.texts.get("understanding_stop_requested", "Stopping…"))
            page.btn_stop.setEnabled(False)
            if hasattr(page, "recap_progress_status"):
                page.recap_progress_status.set_status_text(
                    self.texts.get("understanding_stop_requested", "Stopping…")
                )
            return
        clip_worker = getattr(self, "_recap_clip_caption_worker", None)
        if clip_worker is not None:
            clip_worker.stop()
            page = self.understanding_page
            page.lbl_status.setText(self.texts.get("understanding_stop_requested", "Stopping…"))
            page.btn_stop.setEnabled(False)
            if hasattr(page, "recap_progress_status"):
                page.recap_progress_status.set_status_text(
                    self.texts.get("understanding_stop_requested", "Stopping…")
                )
            return
        recap_worker = getattr(self, "_recap_worker", None)
        if recap_worker is not None:
            recap_worker.stop()
            page = self.understanding_page
            page.lbl_status.setText(self.texts.get("understanding_stop_requested", "Stopping…"))
            page.btn_stop.setEnabled(False)
            if hasattr(page, "recap_progress_status"):
                page.recap_progress_status.set_status_text(
                    self.texts.get("understanding_stop_requested", "Stopping…")
                )
            return
        worker = getattr(self, "_asr_worker", None)
        if worker is not None:
            worker.stop()
            page = self.understanding_page
            page.lbl_status.setText(self.texts.get("understanding_stop_requested", "Stopping…"))
            page.btn_stop.setEnabled(False)
            if hasattr(page, "btn_stop_asr"):
                page.btn_stop_asr.setEnabled(False)
            if hasattr(page, "dialogue_status"):
                page.dialogue_status.setText(self.texts.get("understanding_stop_requested", "Stopping…"))
            return
        cluster_worker = getattr(self, "_speaker_cluster_worker", None)
        if cluster_worker is not None:
            cluster_worker.stop()
            page = self.understanding_page
            page.lbl_status.setText(self.texts.get("understanding_stop_requested", "Stopping…"))
            page.btn_stop.setEnabled(False)
            if hasattr(page, "btn_stop_asr"):
                page.btn_stop_asr.setEnabled(False)
            if hasattr(page, "dialogue_status"):
                page.dialogue_status.setText(self.texts.get("understanding_stop_requested", "Stopping…"))
            return
        if not getattr(self, "understanding_controller", None) or not self.understanding_controller.is_running():
            return
        if self.understanding_controller.request_stop():
            self.understanding_page.lbl_status.setText(self.texts.get("understanding_stop_requested", "Stopping…"))
            self.understanding_page.btn_stop.setEnabled(False)

    def shutdown_understanding_side_workers(self):
        """Stop and join ASR/recap side workers on app quit (shared wait budget)."""

        attrs = (
            "_recap_rematch_weak_worker",
            "_recap_rematch_beat_worker",
            "_recap_clip_caption_worker",
            "_recap_worker",
            "_asr_worker",
            "_speaker_cluster_worker",
            "_asr_connection_test_worker",
        )
        from src.app.logging_utils import get_logger
        from ui.threading_utils import park_running_thread

        log = get_logger("understanding.ui")
        running = []
        for attr in attrs:
            worker = getattr(self, attr, None)
            if worker is None:
                continue
            if getattr(worker, "isRunning", lambda: False)():
                try:
                    worker.blockSignals(True)
                except Exception as exc:
                    log.debug("understanding worker blockSignals failed: %s", exc)
                if hasattr(worker, "stop"):
                    try:
                        worker.stop()
                    except Exception as exc:
                        log.debug("understanding worker stop failed: %s", exc)
                try:
                    worker.requestInterruption()
                except Exception as exc:
                    log.debug("understanding worker interrupt failed: %s", exc)
                try:
                    worker.quit()
                except Exception as exc:
                    log.debug("understanding worker quit failed: %s", exc)
                running.append((attr, worker))
            else:
                setattr(self, attr, None)
        # Cap total wait across workers (~3s), not 3s × N.
        deadline = time.monotonic() + 3.0
        for attr, worker in running:
            remaining_ms = max(0, int((deadline - time.monotonic()) * 1000))
            if remaining_ms > 0:
                try:
                    worker.wait(remaining_ms)
                except Exception as exc:
                    log.debug("understanding worker wait failed: %s", exc)
            park_running_thread(worker)
            setattr(self, attr, None)

    def understanding_side_workers_busy(self) -> bool:
        """True when any ASR/recap side QThread is still running."""
        for attr in (
            "_recap_rematch_weak_worker",
            "_recap_rematch_beat_worker",
            "_recap_clip_caption_worker",
            "_recap_worker",
            "_asr_worker",
            "_speaker_cluster_worker",
            "_asr_connection_test_worker",
        ):
            worker = getattr(self, attr, None)
            if worker is not None and getattr(worker, "isRunning", lambda: False)():
                return True
        return False

    def request_stop_understanding_side_workers(self) -> bool:
        """Ask side workers to stop without joining (used by close-choice stop_exit)."""
        stopped_any = False
        for attr in (
            "_recap_rematch_weak_worker",
            "_recap_rematch_beat_worker",
            "_recap_clip_caption_worker",
            "_recap_worker",
            "_asr_worker",
            "_speaker_cluster_worker",
            "_asr_connection_test_worker",
        ):
            worker = getattr(self, attr, None)
            if worker is None or not getattr(worker, "isRunning", lambda: False)():
                continue
            stopped_any = True
            if hasattr(worker, "stop"):
                try:
                    worker.stop()
                except Exception as exc:
                    from src.app.logging_utils import note_swallowed

                    note_swallowed(exc, "ui/windows/gui_understanding.py:2086")
                    pass
            try:
                worker.requestInterruption()
            except Exception as exc:
                from src.app.logging_utils import note_swallowed

                note_swallowed(exc, "ui/windows/gui_understanding.py:2090")
                pass
            try:
                worker.quit()
            except Exception as exc:
                from src.app.logging_utils import note_swallowed

                note_swallowed(exc, "ui/windows/gui_understanding.py:2094")
                pass
        return stopped_any

    def _update_understanding_progress(self, value, text):
        if hasattr(self, "_sync_tray_stop_action"):
            self._sync_tray_stop_action()
        page = self.understanding_page
        label = format_progress_text(text, self.texts)
        page.progress_bar.setVisible(True)
        page.progress_bar.setValue(value)
        page.lbl_status.setText(label)
        if getattr(self, "_asr_worker", None) is not None or getattr(
            self, "_speaker_cluster_worker", None
        ) is not None:
            if hasattr(page, "dialogue_progress_bar"):
                page.dialogue_progress_bar.setVisible(True)
                page.dialogue_progress_bar.setValue(value)
            if hasattr(page, "dialogue_progress_status"):
                page.dialogue_progress_status.set_status_text(label)
            if hasattr(page, "dialogue_status"):
                page.dialogue_status.setText(label)

    def _finish_understanding_generation(self, success, target, stopped=False, result=None):
        result = dict(result or {})
        page = self.understanding_page
        page.btn_generate_evidence.setEnabled(True)
        if hasattr(page, "btn_generate_batch"):
            page.btn_generate_batch.setEnabled(True)
        if hasattr(page, "btn_project_tags"):
            page.btn_project_tags.setEnabled(True)
        page.btn_evidence_details.setEnabled(True)
        page.btn_export_video_json.setEnabled(self.current_video_has_exportable_evidence())
        self.refresh_understanding_dialogue_step()
        self.sync_recap_export_button(running=False)
        page.scope_combo.setEnabled(True)
        page.video_combo.setEnabled(True)
        self.set_understanding_config_enabled(True)
        page.btn_stop.setEnabled(False)
        page.btn_stop.setVisible(False)
        page.progress_bar.setVisible(False)
        page.chunk_timeline.set_generating_index(-1)

        is_batch = bool(result.get("batch")) or (
            "generated_count" in result and "chunk_count" not in result and not result.get("video_id")
        )
        if is_batch:
            generated_count = int(result.get("generated_count", 0) or 0)
            error_count = int(result.get("error_count", len(result.get("errors") or [])) or 0)
            requested_count = int(result.get("requested_count", 0) or 0)
            if stopped:
                status_text = self.texts.get(
                    "understanding_batch_stopped",
                    "Batch stopped. Done {done}/{total}.",
                ).format(done=generated_count, total=requested_count)
            elif requested_count == 0:
                status_text = self.texts.get(
                    "understanding_batch_empty",
                    "No pending videos in this scope for the current mode.",
                )
            elif error_count:
                status_text = self.texts.get(
                    "understanding_batch_done_with_errors",
                    "Batch done: {done}/{total}, {errors} failed.",
                ).format(done=generated_count, total=requested_count, errors=error_count)
            else:
                status_text = self.texts.get(
                    "understanding_batch_done",
                    "Batch finished: {done}/{total}.",
                ).format(done=generated_count, total=requested_count)
            page.lbl_status.setText(status_text)
            self.load_understanding_video_timeline()
        elif result.get("video_id"):
            chunk_count = int(result.get("chunk_count", 0) or 0)
            chunk_total = int(result.get("chunk_total", chunk_count) or chunk_count)
            if stopped:
                status_text = self.texts.get(
                    "understanding_generation_stopped_partial",
                    "Stopped. Saved {saved}/{total} segments.",
                ).format(saved=chunk_count, total=chunk_total)
            elif success:
                status_text = self.texts.get(
                    "understanding_video_generation_done",
                    "Finished: {count} segments.",
                ).format(count=chunk_count)
            else:
                status_text = self.texts.get("understanding_generation_failed", "Failed.")
            page.lbl_status.setText(status_text)
            self.load_understanding_video_timeline()
        else:
            page.lbl_status.setText(self.texts.get("understanding_generation_failed", "Failed."))

        self._refresh_understanding_ui()
        if hasattr(self, "_sync_tray_stop_action"):
            self._sync_tray_stop_action()
        if hasattr(self, "_maybe_close_when_busy_work_stops"):
            self._maybe_close_when_busy_work_stops()
        elif getattr(self, "_close_when_indexing_stops", False):
            self._close_when_indexing_stops = False
            self.close()

    def _handle_understanding_error(self, error_text):
        detail = str(error_text or "").strip()
        if not detail:
            return
        self.show_error_dialog(self.texts.get("understanding_generation_failed", "Failed."), detail)

    def _bind_understanding_controller(self):
        """Create the understanding generation controller."""
        self.understanding_controller = UnderstandingController(self)
        self.understanding_controller.status_changed.connect(self._update_understanding_progress)
        self.understanding_controller.error_occurred.connect(self._handle_understanding_error)
        self.understanding_controller.chunk_completed.connect(self._handle_understanding_chunk_completed)
        self.understanding_controller.video_started.connect(self._on_understanding_batch_video_started)
        self.understanding_controller.finished.connect(self._finish_understanding_generation)
