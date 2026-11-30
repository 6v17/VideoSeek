"""Timeline for the video open on the understanding page."""

from __future__ import annotations

import os
import time
from contextlib import contextmanager

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QScrollArea

from src.app.config import load_config
from src.services.library_service import list_libraries
from src.services.understanding_resource_service import (
    get_understanding_resource_status,
)
from src.services.understanding_service import (
    chunk_meta_matches_payload,
    list_ready_video_entries,
    load_evidence_bundle,
    resolve_video_context,
)
from src.services.indexing_service import load_video_chunks_by_id
from src.utils import format_timecode_range
from ui.widgets.chunk_timeline import ChunkTimelineSegment




class UnderstandingTimelineMixin:
    """Video choice, chunks, and sample frames; mixed into MainWindow."""

    def _is_current_page(self, page_name: str) -> bool:
        return self.pages.currentIndex() == self._nav_page_index(page_name)

    def _refresh_understanding_scope_options(self):
        if not hasattr(self, "understanding_page"):
            return
        combo = self.understanding_page.scope_combo
        current = combo.currentData(Qt.ItemDataRole.UserRole)
        combo.blockSignals(True)
        combo.clear()
        combo.addItem(self.texts.get("understanding_scope_all", "All libraries"), "")
        for path in list_libraries().keys():
            path = str(path or "").strip()
            if not path:
                continue
            combo.addItem(path, path)
        restore_index = 0
        if current:
            for index in range(combo.count()):
                if combo.itemData(index, Qt.ItemDataRole.UserRole) == current:
                    restore_index = index
                    break
        combo.setCurrentIndex(restore_index)
        combo.blockSignals(False)
        self._understanding_page_warm = True
        self._refresh_understanding_video_options()

    def _refresh_understanding_video_options(self):
        if not hasattr(self, "understanding_page"):
            return
        page = self.understanding_page
        combo = page.video_combo
        current = combo.currentData(Qt.ItemDataRole.UserRole)
        target_lib = self.selected_understanding_target_lib()
        empty_text = self.texts.get("understanding_video_none", "No indexed videos")
        filter_text = self.texts.get("understanding_video_filter", "Filter videos…")
        if hasattr(combo, "set_placeholders"):
            combo.set_placeholders(empty=empty_text, filter_text=filter_text)

        combo.blockSignals(True)
        try:
            entries = list_ready_video_entries(library_path=target_lib, config=load_config())
            items: list[tuple[str, str]] = []
            # When browsing all libraries, prefix with folder name to disambiguate.
            show_lib_prefix = not bool(target_lib)
            for entry in entries:
                video_id = str(entry.get("video_id", "") or "").strip()
                if not video_id:
                    continue
                rel_path = str(entry.get("video_rel_path", "") or video_id).strip()
                library_path = str(entry.get("library_path", "") or "").strip()
                if show_lib_prefix and library_path:
                    lib_name = os.path.basename(os.path.normpath(library_path)) or library_path
                    label = f"{lib_name} / {rel_path}"
                else:
                    label = rel_path
                items.append((label, video_id))
            if hasattr(combo, "set_items"):
                combo.set_items(items, current_data=current)
            else:
                combo.clear()
                for label, video_id in items:
                    combo.addItem(label, video_id)
                if combo.count() == 0:
                    combo.addItem(empty_text, "")
                restore_index = 0
                if current:
                    found = combo.findData(current, Qt.ItemDataRole.UserRole)
                    if found >= 0:
                        restore_index = found
                combo.setCurrentIndex(restore_index)
        finally:
            combo.blockSignals(False)
        self.load_understanding_video_timeline()

    def selected_understanding_video_id(self):
        if not hasattr(self, "understanding_page"):
            return ""
        return str(self.understanding_page.video_combo.currentData(Qt.ItemDataRole.UserRole) or "").strip()

    def _on_understanding_scope_changed(self, *_args):
        self._refresh_understanding_video_options()

    def _on_understanding_video_changed(self, *_args):
        self.load_understanding_video_timeline()

    def _on_understanding_chunk_clicked(self, index: int):
        self._show_understanding_chunk_detail(int(index))

    def _understanding_chunk_playback_times(self, index: int) -> tuple[float, float, float] | None:
        index_chunks = getattr(self, "understanding_index_chunks", []) or []
        chunk_index = int(index)
        if not (0 <= chunk_index < len(index_chunks)):
            return None
        chunk = index_chunks[chunk_index]
        start_sec = float(chunk.get("start", 0.0))
        end_sec = float(chunk.get("end", start_sec))
        if end_sec <= start_sec:
            end_sec = start_sec + 0.1

        payload = dict(getattr(self, "understanding_chunk_payloads", {}).get(chunk_index) or {})
        sample = dict(payload.get("sample") or {})
        stamps = list(sample.get("timestamps_sec") or [])
        if stamps:
            suggested_sec = float(stamps[0])
        elif sample.get("timestamp_sec") is not None:
            suggested_sec = float(sample.get("timestamp_sec"))
        else:
            suggested_sec = (start_sec + end_sec) / 2.0
        return start_sec, end_sec, suggested_sec

    def _on_understanding_chunk_double_clicked(self, index: int):
        if not hasattr(self, "understanding_page"):
            return
        page = self.understanding_page
        playback_times = self._understanding_chunk_playback_times(index)
        if playback_times is None:
            return
        start_sec, end_sec, suggested_sec = playback_times

        video_path = self._current_understanding_preview_path()
        if not video_path:
            self.show_info_dialog(
                self.texts.get("warning_title", "Warning"),
                self.texts.get("understanding_chunk_preview_no_video", "Video file not found."),
                kind="warning",
            )
            return

        self._show_understanding_chunk_detail(int(index))
        self._preview_strip_kind = "chunks"
        opened = self._enter_understanding_preview_layer(
            video_path,
            start_sec,
            end_sec,
            suggested_sec=suggested_sec,
            on_status=page.lbl_status.setText,
        )
        if opened:
            self._sync_preview_layer_chrome()
            page.lbl_status.setText(
                self.texts.get(
                    "understanding_chunk_play_started",
                    "Playing segment {index}: {range}",
                ).format(
                    index=int(index) + 1,
                    range=format_timecode_range(start_sec, end_sec),
                )
            )

    def _set_understanding_readonly_text(self, widget, text: str):
        widget.setPlainText(str(text or ""))

    def chunk_payload_has_evidence(self, payload) -> bool:
        if not isinstance(payload, dict):
            return False
        if str(payload.get("visible") or "").strip() or str(payload.get("change") or "").strip():
            return True
        tags = [str(item).strip() for item in list(payload.get("tags") or []) if str(item or "").strip()]
        if tags:
            return True
        evidence = dict(payload.get("evidence") or {})
        vision = dict(evidence.get("vision") or {})
        caption_payload = dict(vision.get("image_caption") or {})
        if str(caption_payload.get("visible") or "").strip() or str(caption_payload.get("change") or "").strip():
            return True
        caption = str(caption_payload.get("text", "") or "").strip()
        return bool(caption)

    def load_understanding_video_timeline(self):
        if not hasattr(self, "understanding_page"):
            return
        with self.freeze_understanding_page_scroll():
            self._load_understanding_video_timeline_impl()

    def _load_understanding_video_timeline_impl(self):
        page = self.understanding_page
        video_id = self.selected_understanding_video_id()
        self.understanding_chunk_payloads = {}
        if not video_id:
            page.chunk_timeline.set_segments([])
            page.chunk_time_label.setText("")
            self._set_understanding_readonly_text(
                page.chunk_caption_text,
                self.texts.get("understanding_video_select_hint", "Select an indexed video."),
            )
            self._understanding_video_context = {}
            self.refresh_understanding_dialogue_step()
            self.sync_recap_export_button()
            if hasattr(self, "refresh_recap_review_panel"):
                self.refresh_recap_review_panel()
            return

        config = load_config()
        try:
            self._understanding_video_context = resolve_video_context(
                video_id,
                config=config,
                probe_duration=False,
            )
        except Exception as exc:
            from src.app.logging_utils import note_swallowed

            note_swallowed(exc, "ui/windows/gui_understanding_timeline.py:1164")
            self._understanding_video_context = {}
        index_chunks = load_video_chunks_by_id(video_id, config)
        self.understanding_index_chunks = list(index_chunks)
        evidence = load_evidence_bundle(
            video_id,
            config=config,
            mode=self.current_understanding_mode(),
        ) or {}
        evidence_chunks = {
            int(item.get("chunk_index", -1)): dict(item)
            for item in (evidence.get("chunks") or [])
            if isinstance(item, dict)
        }
        segments: list[ChunkTimelineSegment] = []
        for index, chunk in enumerate(index_chunks):
            payload = evidence_chunks.get(index)
            # Same timing gate as resume: chunk_index alone is not stable after re-chunk.
            if payload is not None and not chunk_meta_matches_payload(chunk, payload, index):
                payload = None
            if payload is not None:
                self.understanding_chunk_payloads[index] = payload
            else:
                self.understanding_chunk_payloads.pop(index, None)
            state = "ready" if payload is not None and self.chunk_payload_has_evidence(payload) else "pending"
            segments.append(
                ChunkTimelineSegment(
                    start_sec=float(chunk.get("start", 0.0)),
                    end_sec=float(chunk.get("end", chunk.get("start", 0.0))),
                    state=state,
                )
            )
        duration_sec = float(self._understanding_video_context.get("duration_sec") or 0.0)
        if duration_sec <= 0:
            duration_sec = max((float(segment.end_sec) for segment in segments), default=0.0)
        page.chunk_timeline.set_segments(segments, duration_sec=duration_sec)
        if segments:
            page.chunk_timeline.set_selected_index(0)
            self._show_understanding_chunk_detail_impl(0)
        else:
            page.chunk_time_label.setText("")
            self._set_understanding_readonly_text(
                page.chunk_caption_text,
                self.texts.get("understanding_video_no_chunks", "No semantic chunks for this video."),
            )

        self.refresh_understanding_dialogue_step()
        self.sync_recap_export_button()
        if hasattr(self, "refresh_recap_review_panel"):
            self.refresh_recap_review_panel()

    def _pixmap_from_bgr_frame(self, frame, *, height: int = 96):
        if frame is None or getattr(frame, "size", 0) == 0:
            return QPixmap()
        try:
            import cv2
            import numpy as np
        except Exception:
            return QPixmap()
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        rgb = np.ascontiguousarray(rgb)
        h, w, channels = rgb.shape
        image = QImage(rgb.data, w, h, channels * w, QImage.Format.Format_RGB888).copy()
        pixmap = QPixmap.fromImage(image)
        if pixmap.isNull() or height <= 0:
            return pixmap
        return pixmap.scaledToHeight(int(height), Qt.TransformationMode.SmoothTransformation)

    def _clear_understanding_sample_frames(self):
        page = getattr(self, "understanding_page", None)
        if page is None or not hasattr(page, "chunk_frame_start"):
            return
        page.chunk_frame_start.clear()
        page.chunk_frame_end.clear()
        page.chunk_frame_start.setText("")
        page.chunk_frame_end.setText("")

    def _update_understanding_sample_frames(self, payload: dict | None):
        page = getattr(self, "understanding_page", None)
        if page is None or not hasattr(page, "chunk_sample_frames"):
            return
        page.chunk_sample_frames.setVisible(True)
        sample = dict((payload or {}).get("sample") or {})
        stamps = [float(item) for item in list(sample.get("timestamps_sec") or []) if item is not None]
        if not stamps and sample.get("timestamp_sec") is not None:
            stamps = [float(sample.get("timestamp_sec"))]
        context = dict(getattr(self, "_understanding_video_context", {}) or {})
        video_path = str(context.get("video_path", "") or "").strip()
        if not video_path or not stamps:
            self._clear_understanding_sample_frames()
            return
        from src.media.thumbnail import get_single_thumbnail

        frame_height = 150
        if hasattr(page, "chunk_frame_start"):
            frame_height = max(96, int(page.chunk_frame_start.height() or 150))
        start_pix = self._pixmap_from_bgr_frame(
            get_single_thumbnail(video_path, stamps[0]),
            height=frame_height,
        )
        end_stamp = stamps[1] if len(stamps) > 1 else stamps[0]
        end_pix = self._pixmap_from_bgr_frame(
            get_single_thumbnail(video_path, end_stamp),
            height=frame_height,
        )
        page.chunk_frame_start.setPixmap(start_pix)
        page.chunk_frame_end.setPixmap(end_pix)

    def _overlapping_dialogue_text(self, start_sec: float, end_sec: float) -> str:
        video_id = self.selected_understanding_video_id()
        if not video_id:
            return ""
        try:
            from src.storage.dialogue_transcript_store import iter_shared_transcript_segment_rows

            lines: list[str] = []
            for row in iter_shared_transcript_segment_rows(video_id=video_id):
                cue_start = float(row.get("start", 0.0) or 0.0)
                cue_end = float(row.get("end", cue_start) or cue_start)
                if cue_end < start_sec or cue_start > end_sec:
                    continue
                text = str(row.get("text") or "").strip()
                if not text:
                    continue
                speaker = str(row.get("speaker") or "").strip()
                lines.append(f"{speaker}：{text}" if speaker else text)
                if len(lines) >= 12:
                    break
            return "\n".join(lines)
        except Exception as _swallowed:
            from src.app.logging_utils import note_swallowed
            note_swallowed(_swallowed, 'ui/windows/gui_understanding_timeline.py:1288')
            return ""

    def _show_understanding_chunk_detail(self, index: int, payload=None):
        if not hasattr(self, "understanding_page"):
            return
        with self.freeze_understanding_page_scroll():
            self._show_understanding_chunk_detail_impl(index, payload)

    def _show_understanding_chunk_detail_impl(self, index: int, payload=None):
        page = self.understanding_page
        page.chunk_timeline.set_selected_index(int(index))
        if payload is None:
            payload = dict(self.understanding_chunk_payloads.get(int(index)) or {})
        if not payload and int(index) >= 0:
            index_chunks = getattr(self, "understanding_index_chunks", []) or []
            if int(index) < len(index_chunks):
                chunk = index_chunks[int(index)]
                start_sec = float(chunk.get("start", 0.0))
                end_sec = float(chunk.get("end", 0.0))
                page.chunk_time_label.setText(
                    self.texts.get("understanding_chunk_time", "Segment {index}: {range}").format(
                        index=int(index) + 1,
                        range=format_timecode_range(start_sec, end_sec),
                    )
                )
                pending = self.texts.get("understanding_chunk_pending", "Not generated yet.")
                dialogue = self._overlapping_dialogue_text(start_sec, end_sec)
                if dialogue:
                    pending = (
                        pending
                        + "\n\n"
                        + self.texts.get("understanding_chunk_dialogue_heading", "Dialogue")
                        + "\n"
                        + dialogue
                    )
                self._set_understanding_readonly_text(page.chunk_caption_text, pending)
                self._clear_understanding_sample_frames()
                if hasattr(page, "chunk_sample_frames"):
                    page.chunk_sample_frames.setVisible(True)
                return
        if not payload:
            return
        start_sec = float(payload.get("start_sec", 0.0))
        end_sec = float(payload.get("end_sec", start_sec))
        page.chunk_time_label.setText(
            self.texts.get("understanding_chunk_time", "Segment {index}: {range}").format(
                index=int(payload.get("chunk_index", index)) + 1,
                range=format_timecode_range(start_sec, end_sec),
            )
        )
        vision = dict(dict(payload.get("evidence") or {}).get("vision") or {})
        caption = str(dict(vision.get("image_caption") or {}).get("text", "") or "").strip()
        # Prefer structured motion fields when present (change mode).
        visible = str(payload.get("visible") or dict(vision.get("image_caption") or {}).get("visible") or "").strip()
        change = str(payload.get("change") or dict(vision.get("image_caption") or {}).get("change") or "").strip()
        if visible or change:
            from src.services.understanding_tags import format_motion_cap_text

            display = format_motion_cap_text(visible, change) or caption
        else:
            display = caption
        # Tags belong to tags mode only — never append them on the change-mode detail card.
        from src.services.understanding_resource_service import UNDERSTANDING_MODE_MOTION

        if self.current_understanding_mode() != UNDERSTANDING_MODE_MOTION:
            tags = [str(item).strip() for item in list(payload.get("tags") or []) if str(item or "").strip()]
            if not tags:
                nested = dict(vision.get("image_caption") or {}).get("tags") or []
                tags = [str(item).strip() for item in list(nested) if str(item or "").strip()]
            if tags:
                from src.services.understanding_tags import format_tags_for_display

                display = (display + "\n\n" if display else "") + format_tags_for_display(tags)
        dialogue = self._overlapping_dialogue_text(start_sec, end_sec)
        if dialogue:
            display = (
                (display or self.texts.get("understanding_chunk_no_caption", "No caption."))
                + "\n\n"
                + self.texts.get("understanding_chunk_dialogue_heading", "Dialogue")
                + "\n"
                + dialogue
            )
        self._set_understanding_readonly_text(
            page.chunk_caption_text,
            display or self.texts.get("understanding_chunk_no_caption", "No caption."),
        )
        self._update_understanding_sample_frames(payload)

    def _handle_recap_motion_chunk(self, index, total, payload) -> None:
        page = getattr(self, "understanding_page", None)
        if page is None or not hasattr(page, "chunk_timeline"):
            return
        chunk_index = int(index)
        self.understanding_chunk_payloads[chunk_index] = dict(payload or {})
        page.chunk_timeline.set_segment_state(chunk_index, "ready")
        # Do not auto-select / rewrite the detail card per chunk — that reflows
        # captions + sample frames and yanks the page scroll upward.
        _ = total

    def _handle_understanding_chunk_completed(self, index, total, payload):
        if not hasattr(self, "understanding_page"):
            return
        page = self.understanding_page
        chunk_index = int(index)
        self.understanding_chunk_payloads[chunk_index] = dict(payload or {})
        page.chunk_timeline.set_segment_state(chunk_index, "ready")
        next_index = chunk_index + 1
        page.chunk_timeline.set_generating_index(next_index if next_index < int(total) else -1)
        # Timeline color only while generating. Opening every chunk's detail panel
        # (text + dual thumbnails) makes the outer page scroll jump.
        selected = int(page.chunk_timeline.selected_index())
        if selected == chunk_index:
            self._show_understanding_chunk_detail(chunk_index, payload)

    def _prepare_understanding_timeline_for_generation(self):
        page = self.understanding_page
        self.load_understanding_video_timeline()
        total = page.chunk_timeline.segment_count()
        first_pending = None
        for index in range(total):
            payload = dict(self.understanding_chunk_payloads.get(index) or {})
            if self.chunk_payload_has_evidence(payload):
                page.chunk_timeline.set_segment_state(index, "ready")
            else:
                page.chunk_timeline.set_segment_state(index, "pending")
                if first_pending is None:
                    first_pending = index
        page.chunk_timeline.set_generating_index(
            first_pending if first_pending is not None else (0 if total else -1)
        )

    def selected_understanding_target_lib(self):
        if not hasattr(self, "understanding_page"):
            return None
        value = self.understanding_page.scope_combo.currentData(Qt.ItemDataRole.UserRole)
        path = str(value or "").strip()
        return path or None

    def _invalidate_understanding_status_cache(self) -> None:
        self._understanding_status_cache = None

    def fetch_understanding_resource_status(
        self,
        *,
        probe_remote: bool = False,
        install_bootstrap: bool = False,
        use_cache: bool = True,
    ) -> dict:
        cache_key = (bool(probe_remote), bool(install_bootstrap))
        cache = getattr(self, "_understanding_status_cache", None)
        now = time.monotonic()
        if (
            use_cache
            and isinstance(cache, dict)
            and cache.get("key") == cache_key
            and now - float(cache.get("at", 0.0) or 0.0) < 3.0
        ):
            return dict(cache.get("status") or {})

        try:
            status = get_understanding_resource_status(
                config=load_config(),
                probe_remote=probe_remote,
                remote_probe_timeout_sec=2.0,
                install_bootstrap=install_bootstrap,
            )
        except Exception:
            status = {"understanding_ready": False, "missing_components": []}
        self._understanding_status_cache = {"key": cache_key, "at": now, "status": dict(status)}
        return status

    def _deferred_understanding_page_refresh(self) -> None:
        self._understanding_page_refresh_pending = False
        if not self._is_current_page("understanding"):
            return
        # Subsequent visits: keep last video list / timeline / dialogue as-is.
        # Library/indexing/ASR handlers invalidate via _refresh_understanding_scope_options
        # or explicit dialogue/timeline reloads.
        if getattr(self, "_understanding_page_warm", False):
            return
        page = getattr(self, "understanding_page", None)
        if page is not None and hasattr(page, "lbl_status"):
            page.lbl_status.setText(
                self.texts.get("understanding_loading_videos", "Loading indexed videos…")
            )
        if not getattr(self, "understanding_settings_applied", False):
            if hasattr(self, "load_understanding_settings"):
                self.load_understanding_settings(refresh_status=False)
            self.understanding_settings_applied = True
        if hasattr(self, "_refresh_understanding_scope_options"):
            self._refresh_understanding_scope_options()
        else:
            self._understanding_page_warm = True
        self.refresh_understanding_page_fast(install_bootstrap=False)
        if page is not None and hasattr(page, "lbl_status"):
            current = str(page.lbl_status.text() or "")
            if current == self.texts.get("understanding_loading_videos", "Loading indexed videos…"):
                page.lbl_status.setText("")

    def refresh_understanding_page_fast(self, *, install_bootstrap: bool = False):
        status = self.fetch_understanding_resource_status(
            probe_remote=False,
            install_bootstrap=install_bootstrap,
        )
        self._refresh_understanding_ui(status=status)
        self.refresh_understanding_settings_status(status=status)

    def _refresh_understanding_ui(self, status=None, *, probe_remote: bool = False):
        if not hasattr(self, "understanding_page"):
            return
        if status is None:
            status = self.fetch_understanding_resource_status(
                probe_remote=probe_remote,
                install_bootstrap=probe_remote,
                use_cache=not probe_remote,
            )

        ready = bool(status.get("understanding_ready"))
        missing = ", ".join(status.get("missing_components") or [])
        understanding_running = getattr(self, "understanding_controller", None) and self.understanding_controller.is_running()
        indexing_running = self.indexing_controller.is_running()
        page = self.understanding_page

        # The shell already has one status chip in the top bar. This page keeps
        # the description-service line inside the step, not as a second strip.
        page.understanding_notice.hide()
        page.understanding_notice.setMinimumHeight(0)
        page.understanding_notice.setMaximumHeight(0)
        not_ready_text = self.texts.get(
            "understanding_not_ready_banner",
            "Understanding models are not ready: {missing}. Import components and choose a profile in Settings.",
        ).format(missing=missing or self.texts.get("understanding_not_ready", "Not ready"))

        has_video = bool(self.selected_understanding_video_id())
        page.btn_generate_evidence.setEnabled(
            ready and not understanding_running and not indexing_running and has_video
        )
        page.btn_generate_batch.setEnabled(ready and not understanding_running and not indexing_running)
        if hasattr(page, "btn_project_tags"):
            page.btn_project_tags.setEnabled(not understanding_running and not indexing_running)
        page.btn_evidence_details.setEnabled(not understanding_running)
        page.btn_export_video_json.setEnabled(
            not understanding_running and self.current_video_has_exportable_evidence()
        )
        self.sync_recap_export_button(running=understanding_running)
        page.scope_combo.setEnabled(not understanding_running)
        page.video_combo.setEnabled(not understanding_running)
        self.set_understanding_config_enabled(not understanding_running)
        if ready:
            page.lbl_understanding_hint.setText(
                self.texts.get(
                    "understanding_library_ready_hint",
                    "Local models are ready. Configure the description service and use Test connection before generating.",
                )
            )
        else:
            page.lbl_understanding_hint.setText(not_ready_text)
        if not ready:
            tip = self.texts.get("understanding_not_ready", "Not ready")
            page.btn_generate_evidence.setToolTip(tip)
        else:
            page.btn_generate_evidence.setToolTip("")
        # Labels / workflow chrome are owned by load_understanding_settings /
        # language refresh — do not re-run _sync_understanding_mode_ui here.

    def _current_understanding_preview_path(self) -> str:
        context = dict(getattr(self, "_understanding_video_context", {}) or {})
        path = str(context.get("video_path") or "").strip()
        if path and os.path.isfile(path):
            return path
        video_id = self.selected_understanding_video_id()
        if not video_id:
            return ""
        try:
            from src.services.understanding_service import resolve_video_context

            context = resolve_video_context(video_id, config=load_config(), probe_duration=False)
            self._understanding_video_context = context
            path = str(context.get("video_path") or "").strip()
            if path and os.path.isfile(path):
                return path
        except Exception as exc:
            from src.app.logging_utils import note_swallowed

            note_swallowed(exc, "ui/windows/gui_understanding_timeline.py:2537")
            pass
        return ""

    def _play_understanding_range(
        self,
        start_sec: float,
        end_sec: float,
        *,
        caption_text=None,
    ) -> None:
        page = getattr(self, "understanding_page", None)
        video_path = self._current_understanding_preview_path()
        if not video_path:
            self.show_info_dialog(
                self.texts.get("warning_title", "Warning"),
                self.texts.get("understanding_chunk_preview_no_video", "Video file not found."),
                kind="warning",
            )
            return
        start_sec = float(start_sec)
        end_sec = float(end_sec)
        if end_sec <= start_sec:
            end_sec = start_sec + 0.1
        self._preview_strip_kind = "dialogue"
        self._preview_dialogue_video_id = self.selected_understanding_video_id()
        opened = self._enter_understanding_preview_layer(
            video_path,
            start_sec,
            end_sec,
            suggested_sec=start_sec,
            on_status=None if page is None else page.lbl_status.setText,
        )
        if not opened:
            return
        self._sync_preview_layer_chrome()
        self._set_understanding_dialogue_play_status(page, start_sec, end_sec)

    def _set_understanding_dialogue_play_status(self, page, start_sec: float, end_sec: float) -> None:
        if page is None:
            return
        message = self.texts.get(
            "understanding_dialogue_play_started",
            "Playing line {range}",
        ).format(range=format_timecode_range(start_sec, end_sec))
        page.lbl_status.setText(message)
        if hasattr(page, "dialogue_status"):
            page.dialogue_status.setText(message)

    def _understanding_outer_scroll(self) -> QScrollArea | None:
        page = getattr(self, "understanding_page", None)
        if page is None:
            return None
        viewport = page.parentWidget()
        if viewport is None:
            return None
        parent = viewport.parentWidget()
        return parent if isinstance(parent, QScrollArea) else None

    @contextmanager
    def freeze_understanding_page_scroll(self):
        """Keep the page viewport still across layout/visibility churn."""
        scroll = self._understanding_outer_scroll()
        bar = scroll.verticalScrollBar() if scroll is not None else None
        pos = int(bar.value()) if bar is not None else 0
        try:
            yield
        finally:
            if bar is not None:
                bar.setValue(pos)
                # Late reflow (text/pixmap) can still nudge scroll after this frame.
                QTimer.singleShot(0, lambda b=bar, p=pos: b.setValue(p))

    def _select_understanding_chunk_at(self, timestamp_sec: float) -> None:
        chunks = list(getattr(self, "understanding_index_chunks", []) or [])
        if not chunks:
            return
        target = float(timestamp_sec)
        match = 0
        for index, chunk in enumerate(chunks):
            start = float(chunk.get("start", 0.0) or 0.0)
            end = float(chunk.get("end", start) or start)
            if start <= target <= end or (index == 0 and target < start):
                match = index
                break
            if target >= start:
                match = index
        page = self.understanding_page
        page.chunk_timeline.set_selected_index(match)
        QTimer.singleShot(0, lambda idx=match: page.chunk_timeline.set_selected_index(idx))
        self._show_understanding_chunk_detail(match)

    def _ensure_understanding_timeline_on_screen(self) -> None:
        # Intentionally no-op for the page QScrollArea.
        # ensureWidgetVisible used to yank the whole understanding page to the
        # timeline whenever recap/selection updated — felt like every click jumped.
        # ChunkTimelineWidget already scrolls horizontally to the selected segment.
        return

