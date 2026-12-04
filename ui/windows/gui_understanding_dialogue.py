"""Dialogue review, export, and evidence details on the understanding page."""

from __future__ import annotations

import json
import os

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication, QAbstractItemView, QFileDialog

from src.app.config import load_config
from src.services.understanding_service import (
    clear_all_evidence,
    list_local_evidence_details,
    load_evidence_bundle,
)
from src.utils import format_timecode_range, open_folder_in_explorer, open_in_explorer
from ui.dialogs import ResourceTableDialog




class UnderstandingDialogueMixin:
    """Dialogue cues, export, and evidence details; mixed into MainWindow."""

    def _current_video_has_motion_evidence(self) -> bool:
        from src.services.understanding_resource_service import UNDERSTANDING_MODE_MOTION

        video_id = self.selected_understanding_video_id()
        if not video_id:
            return False
        return (
            load_evidence_bundle(
                video_id,
                config=load_config(),
                mode=UNDERSTANDING_MODE_MOTION,
            )
            is not None
        )

    def _current_video_recap_dialogue_status(self) -> dict:
        video_id = self.selected_understanding_video_id()
        if not video_id:
            return {"ready": False, "count": 0, "source": ""}
        from src.services.understanding_dialogue import ensure_working_copy

        payload = ensure_working_copy(video_id, config=load_config())
        cues = list(payload.get("cues") or [])
        return {
            "ready": bool(cues),
            "count": len(cues),
            "source": str(payload.get("asr_source") or ""),
            "origin": str(payload.get("origin") or ""),
        }

    def _current_video_has_recap_dialogue(self) -> bool:
        page = getattr(self, "understanding_page", None)
        table = getattr(page, "dialogue_table", None) if page is not None else None
        if table is not None:
            return table.rowCount() > 0
        return bool(self._current_video_recap_dialogue_status().get("ready"))

    def _current_video_can_export_recap(self) -> bool:
        return self._current_video_has_recap_dialogue()

    def _current_video_has_recap_beats(self) -> bool:
        from src.services.recap_io import load_recap_beats

        video_id = self.selected_understanding_video_id()
        video_path = self._current_recap_video_path()
        if not video_id or not video_path:
            return False
        return load_recap_beats(video_path, video_id=video_id) is not None

    def _current_video_has_recap_cuts(self) -> bool:
        from src.services.recap_io import load_recap_cuts

        video_id = self.selected_understanding_video_id()
        video_path = self._current_recap_video_path()
        if not video_id or not video_path:
            return False
        payload = load_recap_cuts(video_path, video_id=video_id)
        if payload is None:
            return False
        # Wave checkpoints / cancelled matches must not unlock captions/export.
        return not bool(payload.get("incomplete"))

    def _dialogue_source_label(self, source: str) -> str:
        text = str(source or "").strip().lower()
        if "ocr" in text or text in {"subtitle", "subtitles"}:
            return self.texts.get("understanding_dialogue_source_ocr", "Hard-sub OCR")
        return self.texts.get("understanding_dialogue_source_asr", "Speech ASR")

    def refresh_understanding_dialogue_step(self) -> None:
        page = getattr(self, "understanding_page", None)
        if page is None or not hasattr(page, "dialogue_card"):
            return
        from src.services.understanding_resource_service import UNDERSTANDING_MODE_MOTION

        with self.freeze_understanding_page_scroll():
            page.dialogue_card.setVisible(
                self.current_understanding_mode() == UNDERSTANDING_MODE_MOTION
            )
            video_id = self.selected_understanding_video_id()
            cues = []
            origin = ""
            if video_id:
                from src.services.understanding_dialogue import ensure_working_copy

                context = getattr(self, "_understanding_video_context", None) or {}
                payload = ensure_working_copy(
                    video_id,
                    video_path=str(context.get("video_path") or ""),
                    library_path=str(context.get("library_path") or ""),
                    config=load_config(),
                )
                cues = list(payload.get("cues") or [])
                origin = str(payload.get("origin") or "")
            self._populate_understanding_dialogue_table(cues)
            source = self._dialogue_source_label(str((cues[0] or {}).get("asr_source") or "") if cues else "")
            local_note = self.texts.get(
                "understanding_dialogue_local_only",
                "Edits here do not change the subtitle library.",
            )
            if origin == "library" and cues:
                detail = self.texts.get(
                    "understanding_dialogue_from_library",
                    "Copied {count} cues from the subtitle library ({source}). Edits here stay on this page.",
                ).format(count=len(cues), source=source)
                short = self.texts.get(
                    "understanding_dialogue_from_library_short",
                    "{count}",
                ).format(count=len(cues), source=source)
            elif cues:
                from src.services.recap_service import recap_speaker_stats

                unnamed = int(recap_speaker_stats(cues).get("unnamed") or 0)
                if unnamed > 0:
                    detail = (
                        self.texts.get(
                            "understanding_step_dialogue_unnamed",
                            "{count} cues ({source}); {unnamed} still unnamed.",
                        ).format(count=len(cues), source=source, unnamed=unnamed)
                        + " "
                        + local_note
                    )
                    short = self.texts.get(
                        "understanding_step_dialogue_unnamed_short",
                        "{count}",
                    ).format(count=len(cues), source=source, unnamed=unnamed)
                else:
                    detail = (
                        self.texts.get(
                            "understanding_step_dialogue_ready",
                            "Showing {count} cues from this video ({source}). Double-click to play that speech span; Edit to rename.",
                        ).format(count=len(cues), source=source)
                        + " "
                        + local_note
                    )
                    short = self.texts.get(
                        "understanding_step_dialogue_ready_short",
                        "{count}",
                    ).format(count=len(cues), source=source)
            else:
                detail = self.texts.get(
                    "understanding_step_dialogue_empty",
                    "No speech dialogue for this video yet. Extract speech here.",
                )
                short = self.texts.get("understanding_step_dialogue_empty_short", "No dialogue")
            page.dialogue_status.setText(short)
            page.dialogue_status.setToolTip(detail)
            self._sync_asr_extract_button()

    def _populate_understanding_dialogue_table(self, cues: list) -> None:
        from PySide6.QtWidgets import QTableWidgetItem

        from ui.widgets.table_specs import UnderstandingDialogueCol as Col
        from ui.widgets.typography import apply_tabular_item

        page = getattr(self, "understanding_page", None)
        table = getattr(page, "dialogue_table", None) if page is not None else None
        if table is None:
            return
        rows = list(cues or [])
        table.blockSignals(True)
        table.setRowCount(0)
        table.setRowCount(len(rows))
        edit_label = self.texts.get("understanding_dialogue_edit", "Edit")
        delete_label = self.texts.get("understanding_dialogue_delete", "Delete")
        for index, cue in enumerate(rows):
            start = float(cue.get("start") or 0.0)
            end = float(cue.get("end") or start)
            try:
                seg_index = int(cue.get("seg_index", index))
            except (TypeError, ValueError):
                seg_index = index
            check_item = QTableWidgetItem()
            check_item.setFlags(
                (Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsSelectable)
                & ~Qt.ItemFlag.ItemIsEditable
            )
            check_item.setCheckState(Qt.CheckState.Unchecked)
            check_item.setData(Qt.ItemDataRole.UserRole + 1, seg_index)
            time_item = apply_tabular_item(QTableWidgetItem(format_timecode_range(start, end)))
            time_item.setData(Qt.ItemDataRole.UserRole, start)
            time_item.setData(Qt.ItemDataRole.UserRole + 1, seg_index)
            time_item.setData(Qt.ItemDataRole.UserRole + 2, end)
            time_item.setFlags(time_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            speaker_item = QTableWidgetItem(str(cue.get("speaker") or "").strip())
            speaker_item.setData(Qt.ItemDataRole.UserRole, seg_index)
            speaker_item.setFlags(speaker_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            text_item = QTableWidgetItem(str(cue.get("text") or "").strip())
            text_item.setFlags(text_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            text_item.setToolTip(text_item.text())
            table.setItem(index, Col.CHECK, check_item)
            table.setItem(index, Col.RANGE, time_item)
            table.setItem(index, Col.SPEAKER, speaker_item)
            table.setItem(index, Col.TEXT, text_item)
        table.blockSignals(False)
        self._dialogue_action_labels = (edit_label, delete_label)
        self._dialogue_action_rows = set()
        self._ensure_dialogue_action_scroll(table)
        self._schedule_dialogue_action_widgets()

    def _ensure_dialogue_action_scroll(self, table) -> None:
        if getattr(table, "_dialogue_actions_hooked", False):
            return
        table._dialogue_actions_hooked = True
        bar = table.verticalScrollBar()
        bar.valueChanged.connect(self._schedule_dialogue_action_widgets)
        bar.rangeChanged.connect(self._schedule_dialogue_action_widgets)

    def _schedule_dialogue_action_widgets(self, *_args) -> None:
        if getattr(self, "_dialogue_actions_scheduled", False):
            return
        self._dialogue_actions_scheduled = True
        QTimer.singleShot(0, self._sync_dialogue_action_widgets)

    def _dialogue_action_span(self, table) -> tuple[int, int]:
        count = table.rowCount()
        if count <= 0:
            return 0, -1
        viewport_h = table.viewport().height()
        top = table.rowAt(0) if viewport_h > 0 else -1
        bottom = table.rowAt(max(0, viewport_h - 1)) if viewport_h > 0 else -1
        if top < 0:
            top = 0
        if bottom < 0:
            row_h = max(1, table.verticalHeader().defaultSectionSize())
            visible = max(8, (max(viewport_h, 44) + row_h - 1) // row_h)
            bottom = min(count - 1, top + visible)
        return max(0, top - 2), min(count - 1, bottom + 2)

    def _dialogue_action_host(self, row: int):
        from PySide6.QtWidgets import QHBoxLayout, QPushButton, QSizePolicy, QWidget

        edit_label, delete_label = getattr(self, "_dialogue_action_labels", ("Edit", "Delete"))
        edit_button = QPushButton(edit_label)
        edit_button.setObjectName("GhostButton")
        edit_button.setProperty("class", "TableBtn")
        edit_button.setCursor(Qt.CursorShape.PointingHandCursor)
        edit_button.setFixedSize(56, 30)
        edit_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        edit_button.setAutoDefault(False)
        edit_button.setDefault(False)
        edit_button.clicked.connect(lambda _checked=False, r=row: self._edit_understanding_dialogue_cue(r))
        delete_button = QPushButton(delete_label)
        delete_button.setObjectName("DangerGhostButton")
        delete_button.setProperty("class", "TableDeleteBtn")
        delete_button.setCursor(Qt.CursorShape.PointingHandCursor)
        delete_button.setFixedSize(56, 30)
        delete_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        delete_button.setAutoDefault(False)
        delete_button.setDefault(False)
        delete_button.clicked.connect(lambda _checked=False, r=row: self._delete_understanding_dialogue_cue(r))
        host = QWidget()
        host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        row_layout = QHBoxLayout(host)
        row_layout.setContentsMargins(4, 0, 8, 0)
        row_layout.setSpacing(8)
        row_layout.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        row_layout.addWidget(edit_button)
        row_layout.addWidget(delete_button)
        return host

    def _sync_dialogue_action_widgets(self) -> None:
        """Edit and delete buttons exist only for rows on screen."""
        from ui.widgets.table_specs import UnderstandingDialogueCol as Col

        self._dialogue_actions_scheduled = False
        page = getattr(self, "understanding_page", None)
        table = getattr(page, "dialogue_table", None) if page is not None else None
        if table is None:
            return
        count = table.rowCount()
        mounted = set(getattr(self, "_dialogue_action_rows", set()))
        if count <= 0:
            self._dialogue_action_rows = set()
            return
        first, last = self._dialogue_action_span(table)
        wanted = set(range(first, last + 1)) if last >= first else set()
        for row in list(mounted):
            if row in wanted and row < count:
                continue
            widget = table.cellWidget(row, Col.ACTIONS) if 0 <= row < count else None
            if widget is not None:
                table.removeCellWidget(row, Col.ACTIONS)
                widget.deleteLater()
            mounted.discard(row)
        for row in sorted(wanted):
            if row in mounted and table.cellWidget(row, Col.ACTIONS) is not None:
                continue
            table.setCellWidget(row, Col.ACTIONS, self._dialogue_action_host(row))
            mounted.add(row)
        self._dialogue_action_rows = mounted

    def _edit_understanding_dialogue_cue(self, row: int) -> None:
        from ui.dialogs.dialogue_cue import DialogueCueDialog
        from ui.widgets.table_specs import UnderstandingDialogueCol as Col

        page = getattr(self, "understanding_page", None)
        table = getattr(page, "dialogue_table", None) if page is not None else None
        video_id = self.selected_understanding_video_id()
        if table is None or not video_id:
            return
        item = table.item(int(row), Col.RANGE)
        if item is None:
            return
        try:
            start = float(item.data(Qt.ItemDataRole.UserRole))
            seg_index = int(item.data(Qt.ItemDataRole.UserRole + 1))
        except (TypeError, ValueError):
            return
        try:
            end = float(item.data(Qt.ItemDataRole.UserRole + 2))
        except (TypeError, ValueError):
            end = start
        speaker_item = table.item(int(row), Col.SPEAKER)
        text_item = table.item(int(row), Col.TEXT)
        dialog = DialogueCueDialog(
            self,
            texts=self.texts,
            start=start,
            end=end,
            speaker=str(speaker_item.text() if speaker_item is not None else "").strip(),
            text=str(text_item.text() if text_item is not None else "").strip(),
        )
        if dialog.exec() != DialogueCueDialog.DialogCode.Accepted:
            return
        cue = dialog.result_cue() or {}
        from src.services.understanding_dialogue import update_working_cue

        if not update_working_cue(
            video_id,
            seg_index,
            start=float(cue.get("start") or start),
            end=float(cue.get("end") or end),
            text=str(cue.get("text") or ""),
            speaker=str(cue.get("speaker") or ""),
            config=load_config(),
        ):
            self.show_info_dialog(
                self.texts.get("warning_title", "Warning"),
                self.texts.get("understanding_dialogue_edit_failed", "Could not save this line."),
                kind="warning",
            )
            return
        self.refresh_understanding_dialogue_step()
        table = getattr(page, "dialogue_table", None)
        if table is not None:
            from ui.widgets.table_specs import UnderstandingDialogueCol as Col

            for index in range(table.rowCount()):
                time_item = table.item(index, Col.RANGE)
                if time_item is None:
                    continue
                try:
                    if int(time_item.data(Qt.ItemDataRole.UserRole + 1)) == seg_index:
                        table.selectRow(index)
                        break
                except (TypeError, ValueError):
                    continue
        if hasattr(self, "_sync_asr_extract_button"):
            self._sync_asr_extract_button()

    def _delete_understanding_dialogue_cue(self, row: int) -> None:
        from ui.widgets.table_specs import UnderstandingDialogueCol as Col

        page = getattr(self, "understanding_page", None)
        table = getattr(page, "dialogue_table", None) if page is not None else None
        video_id = self.selected_understanding_video_id()
        if table is None or not video_id:
            return
        item = table.item(int(row), Col.RANGE)
        if item is None:
            return
        try:
            seg_index = int(item.data(Qt.ItemDataRole.UserRole + 1))
        except (TypeError, ValueError):
            return
        text_item = table.item(int(row), Col.TEXT)
        line = str(text_item.text() if text_item is not None else "").strip()
        preview = line if len(line) <= 48 else line[:48] + "…"
        if not self.show_confirm_dialog(
            self.texts.get("confirm_title", "Confirm"),
            self.texts.get(
                "understanding_dialogue_delete_confirm",
                "Delete this line?\n{text}",
            ).format(text=preview or "—"),
            kind="warning",
        ):
            return
        from src.services.understanding_dialogue import delete_working_cue

        if not delete_working_cue(video_id, seg_index, config=load_config()):
            self.show_info_dialog(
                self.texts.get("warning_title", "Warning"),
                self.texts.get("understanding_dialogue_delete_failed", "Could not delete this line."),
                kind="warning",
            )
            return
        self.refresh_understanding_dialogue_step()
        if hasattr(self, "_sync_asr_extract_button"):
            self._sync_asr_extract_button()

    def _selected_understanding_dialogue_seg_indices(self) -> list[int]:
        from ui.widgets.table_specs import UnderstandingDialogueCol as Col

        page = getattr(self, "understanding_page", None)
        table = getattr(page, "dialogue_table", None) if page is not None else None
        if table is None:
            return []
        indices: list[int] = []
        seen: set[int] = set()
        for row in range(table.rowCount()):
            check = table.item(row, Col.CHECK)
            if check is None or check.checkState() != Qt.CheckState.Checked:
                continue
            time_item = table.item(row, Col.RANGE)
            if time_item is None:
                continue
            try:
                seg_index = int(time_item.data(Qt.ItemDataRole.UserRole + 1))
            except (TypeError, ValueError):
                continue
            if seg_index in seen:
                continue
            seen.add(seg_index)
            indices.append(seg_index)
        return indices

    def _delete_selected_understanding_dialogue_cues(self) -> None:
        video_id = self.selected_understanding_video_id()
        if not video_id:
            self.show_info_dialog(
                self.texts.get("warning_title", "Warning"),
                self.texts.get("understanding_video_select_hint", "Select an indexed video."),
                kind="warning",
            )
            return
        seg_indices = self._selected_understanding_dialogue_seg_indices()
        if not seg_indices:
            self.show_info_dialog(
                self.texts.get("warning_title", "Warning"),
                self.texts.get(
                    "understanding_dialogue_delete_selected_empty",
                    "Check one or more lines first.",
                ),
                kind="warning",
            )
            return
        if not self.show_confirm_dialog(
            self.texts.get("confirm_title", "Confirm"),
            self.texts.get(
                "understanding_dialogue_delete_selected_confirm",
                "Delete {count} checked lines?",
            ).format(count=len(seg_indices)),
            kind="warning",
        ):
            return
        from src.services.understanding_dialogue import delete_working_cues

        removed = delete_working_cues(video_id, seg_indices, config=load_config())
        if removed <= 0:
            self.show_info_dialog(
                self.texts.get("warning_title", "Warning"),
                self.texts.get(
                    "understanding_dialogue_delete_selected_failed",
                    "Could not delete the checked lines.",
                ),
                kind="warning",
            )
            return
        self.refresh_understanding_dialogue_step()
        if hasattr(self, "_sync_asr_extract_button"):
            self._sync_asr_extract_button()

    def _on_understanding_dialogue_speaker_changed(self, item) -> None:
        from PySide6.QtCore import Qt

        from ui.widgets.table_specs import UnderstandingDialogueCol as Col

        if item is None or int(item.column()) != int(Col.SPEAKER):
            return
        video_id = self.selected_understanding_video_id()
        if not video_id:
            return
        try:
            seg_index = int(item.data(Qt.ItemDataRole.UserRole))
        except (TypeError, ValueError):
            return
        from src.storage.dialogue_transcript_store import normalize_dialogue_speaker
        from src.services.understanding_dialogue import update_working_speaker

        speaker = normalize_dialogue_speaker(item.text())
        if speaker != str(item.text() or ""):
            table = item.tableWidget()
            if table is not None:
                table.blockSignals(True)
            item.setText(speaker)
            if table is not None:
                table.blockSignals(False)
        update_working_speaker(video_id, seg_index, speaker, config=load_config())
        if hasattr(self, "_sync_asr_extract_button"):
            self._sync_asr_extract_button()

    def _on_understanding_dialogue_cell_clicked(self, row: int, column: int) -> None:
        # Keep row selection only — do not jump to the VLM chunk timeline.
        _ = (row, column)

    def _on_understanding_dialogue_selection_changed(self, *_args) -> None:
        """Multi-select range becomes the exact checkbox set (add and remove)."""
        from ui.widgets.table_specs import UnderstandingDialogueCol as Col

        page = getattr(self, "understanding_page", None)
        table = getattr(page, "dialogue_table", None) if page is not None else None
        if table is None:
            return
        model = table.selectionModel()
        if model is None:
            return
        selected = {int(index.row()) for index in model.selectedRows()}
        # Single-click must not wipe hand-checked boxes; drag / Shift range replaces them.
        if len(selected) < 2:
            return
        table.blockSignals(True)
        try:
            for row in range(table.rowCount()):
                check = table.item(row, Col.CHECK)
                if check is None:
                    continue
                want = Qt.CheckState.Checked if row in selected else Qt.CheckState.Unchecked
                if check.checkState() != want:
                    check.setCheckState(want)
        finally:
            table.blockSignals(False)

    def _on_understanding_dialogue_cell_double_clicked(self, row: int, column: int) -> None:
        """Play this ASR cue's video span (not the overlapping VLM chunk)."""
        from ui.widgets.table_specs import UnderstandingDialogueCol as Col

        if int(column) in (int(Col.CHECK), int(Col.ACTIONS)):
            return
        page = getattr(self, "understanding_page", None)
        table = getattr(page, "dialogue_table", None) if page is not None else None
        if table is None:
            return
        item = table.item(int(row), Col.RANGE)
        if item is None:
            return
        try:
            start = float(item.data(Qt.ItemDataRole.UserRole))
        except (TypeError, ValueError):
            return
        try:
            end = float(item.data(Qt.ItemDataRole.UserRole + 2))
        except (TypeError, ValueError):
            end = start
        self._play_understanding_range(start, end)

    def sync_recap_export_button(self, *, running: bool | None = None) -> None:
        page = getattr(self, "understanding_page", None)
        if page is None or not hasattr(page, "btn_export_recap"):
            return
        if running is None:
            running = bool(
                getattr(self, "understanding_controller", None)
                and self.understanding_controller.is_running()
            ) or getattr(self, "_recap_worker", None) is not None or getattr(
                self, "_recap_clip_caption_worker", None
            ) is not None or getattr(
                self, "_recap_rematch_beat_worker", None
            ) is not None or getattr(
                self, "_recap_rematch_weak_worker", None
            ) is not None or getattr(
                self, "_asr_worker", None
            ) is not None or getattr(self, "_speaker_cluster_worker", None) is not None
        can = (not running) and self._current_video_can_export_recap()
        has_cuts = self._current_video_has_recap_cuts()
        has_beats = self._current_video_has_recap_beats()
        can_sidecar = (not running) and has_cuts
        dialogue_missing = self.texts.get(
            "understanding_export_recap_dialogue_missing",
            "Extract speech ASR here first. Recap does not use hard-sub OCR.",
        )
        page.btn_export_recap.setEnabled(can)
        if hasattr(page, "btn_recap_step_plan"):
            page.btn_recap_step_plan.setEnabled(can)
        if hasattr(page, "btn_recap_step_match"):
            page.btn_recap_step_match.setEnabled((not running) and has_beats)
        if hasattr(page, "btn_recap_step_captions"):
            page.btn_recap_step_captions.setEnabled((not running) and has_cuts)
        if hasattr(page, "btn_edit_recap_beats"):
            page.btn_edit_recap_beats.setEnabled((not running) and has_beats)
        if hasattr(page, "btn_recap_jianying"):
            page.btn_recap_jianying.setEnabled(can_sidecar)
        if hasattr(page, "btn_recap_fcpxml"):
            page.btn_recap_fcpxml.setEnabled(can_sidecar)
        if hasattr(page, "input_recap_prompt"):
            page.input_recap_prompt.setEnabled(not running)
        if hasattr(page, "input_recap_plan_prompt"):
            page.input_recap_plan_prompt.setEnabled(not running)
        if hasattr(page, "input_recap_caption_prompt"):
            page.input_recap_caption_prompt.setEnabled(not running)
        if hasattr(page, "input_recap_polish_prompt"):
            page.input_recap_polish_prompt.setEnabled(not running)
        if hasattr(page, "btn_reset_recap_prompt"):
            page.btn_reset_recap_prompt.setEnabled(not running)
        if hasattr(page, "recap_prompt_tabs"):
            page.recap_prompt_tabs.setEnabled(not running)
        if can:
            page.btn_export_recap.setToolTip(self.texts.get("understanding_export_recap_tip", ""))
            if hasattr(page, "btn_recap_step_plan"):
                page.btn_recap_step_plan.setToolTip(
                    self.texts.get("understanding_recap_step_plan_tip", "")
                )
        elif not self._current_video_has_recap_dialogue():
            page.btn_export_recap.setToolTip(dialogue_missing)
            if hasattr(page, "btn_recap_step_plan"):
                page.btn_recap_step_plan.setToolTip(dialogue_missing)
        else:
            page.btn_export_recap.setToolTip("")
            if hasattr(page, "btn_recap_step_plan"):
                page.btn_recap_step_plan.setToolTip("")
        if hasattr(page, "btn_recap_step_match"):
            page.btn_recap_step_match.setToolTip(
                self.texts.get("understanding_recap_step_match_tip", "")
                if has_beats
                else self.texts.get(
                    "understanding_recap_beats_missing",
                    "No story plan yet. Plan the outline first.",
                )
            )
        if hasattr(page, "btn_recap_step_captions"):
            page.btn_recap_step_captions.setToolTip(
                self.texts.get("understanding_recap_step_captions_tip", "")
                if has_cuts
                else self.texts.get(
                    "understanding_recap_cuts_missing",
                    "No cut list yet. Match shots first.",
                )
            )
        missing_cuts = self.texts.get(
            "understanding_recap_export_missing",
            "Generate recap cuts first.",
        )
        if hasattr(page, "btn_recap_jianying"):
            page.btn_recap_jianying.setToolTip(
                self.texts.get("understanding_recap_jianying_tip", "") if has_cuts else missing_cuts
            )
        if hasattr(page, "btn_recap_fcpxml"):
            page.btn_recap_fcpxml.setToolTip(
                self.texts.get("understanding_recap_fcpxml_tip", "") if has_cuts else missing_cuts
            )
        if hasattr(page, "btn_edit_recap_beats"):
            page.btn_edit_recap_beats.setToolTip(
                self.texts.get("understanding_recap_edit_beats_tip", "")
                if has_beats
                else self.texts.get(
                    "understanding_recap_beats_missing",
                    "No story plan yet. Start from stage 1.",
                )
            )
        if hasattr(self, "_sync_recap_review_rewrite_button"):
            self._sync_recap_review_rewrite_button()

    def open_subtitle_library_for_recap(self) -> None:
        self.switch_page("dialogue")

    def current_video_has_exportable_evidence(self) -> bool:
        video_id = self.selected_understanding_video_id()
        if not video_id:
            return False
        # Prefer in-memory timeline payloads when already loaded for this video.
        payloads = getattr(self, "understanding_chunk_payloads", None) or {}
        context = getattr(self, "_understanding_video_context", None) or {}
        if payloads and str(context.get("video_id") or "").strip() == video_id:
            return any(
                isinstance(payload, dict) and self.chunk_payload_has_evidence(payload)
                for payload in payloads.values()
            )
        from src.services.understanding_service import evidence_exists_for_video

        return bool(
            evidence_exists_for_video(
                video_id,
                config=load_config(),
                mode=self.current_understanding_mode(),
            )
        )

    def _default_understanding_export_name(self, evidence: dict) -> str:
        video = dict(evidence.get("video") or {})
        rel_path = str(video.get("video_rel_path") or video.get("video_id") or "video").strip()
        stem = os.path.splitext(os.path.basename(rel_path))[0] or "video"
        return f"{stem}_motion.json"

    def export_current_video_understanding_json(self):
        video_id = self.selected_understanding_video_id()
        if not video_id:
            self.show_info_dialog(
                self.texts.get("warning_title", "Warning"),
                self.texts.get("understanding_video_select_hint", "Select an indexed video."),
                kind="warning",
            )
            return
        evidence = load_evidence_bundle(
            video_id,
            config=load_config(),
            mode=self.current_understanding_mode(),
        )
        if not evidence:
            self.show_info_dialog(
                self.texts.get("warning_title", "Warning"),
                self.texts.get("understanding_export_video_empty", "No understanding evidence for this video yet."),
                kind="warning",
            )
            return
        default_name = self._default_understanding_export_name(evidence)
        path, _ = QFileDialog.getSaveFileName(
            self,
            self.texts.get("understanding_export_video_title", "Export Video Understanding JSON"),
            default_name,
            self.texts.get("details_export_filter", "JSON Files (*.json)"),
        )
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(evidence, handle, ensure_ascii=False, indent=2)
        except Exception as exc:
            from src.app.logging_utils import note_swallowed
            note_swallowed(exc, 'ui/windows/gui_understanding_dialogue.py:2745')
            self.show_error_dialog(self.texts.get("details_export_failed", "Export failed."), exc)
            return
        message = self.texts.get("details_export_done", "Exported: {path}").format(path=path)
        self.understanding_page.lbl_status.setText(message)
        self.show_info_dialog(self.texts.get("success_title", "Success"), message, kind="success")

    def show_local_evidence_details(self):
        try:
            detail = list_local_evidence_details(mode=self.current_understanding_mode())
            dialog = self._create_evidence_detail_dialog(detail)
            dialog.exec()
        except Exception as exc:
            self.show_error_dialog(self.texts["library_evidence_load_failed"], exc)

    def _create_evidence_detail_dialog(self, detail):
        yes_text = self.texts["details_yes"]
        no_text = self.texts["details_no"]
        rows, payloads = self._build_local_evidence_detail_rows(detail, yes_text=yes_text, no_text=no_text)
        title = self.texts.get("library_evidence_title_motion", self.texts["library_evidence_title"])
        subtitle = self.texts["library_evidence_subtitle"].format(
            total=detail["total_entries"],
            evidence_dir=detail["evidence_dir"],
        )
        invalid_state_text = self.texts.get("library_evidence_state_invalid", "Invalid")
        return ResourceTableDialog(
            parent=self,
            is_dark=self.is_dark_mode,
            language=self.language,
            title=title,
            subtitle=subtitle,
            headers=self.texts["library_evidence_headers"],
            rows=rows,
            row_payloads=payloads,
            export_default_name="local_evidence_details.json",
            stretch_column=2,
            allow_sorting=False,
            selection_mode=QAbstractItemView.ExtendedSelection,
            fixed_column_widths={
                0: 52,
                1: 200,
                2: 200,
                3: 120,
                4: 96,
                5: 140,
                6: 120,
                7: 180,
                8: 86,
                9: 86,
                10: 72,
                11: 148,
                12: 120,
            },
            issue_row_predicate=lambda row, invalid_text=invalid_state_text: row[12] == invalid_text,
            extra_actions=[
                {
                    "label": self.texts.get("library_evidence_open_dir", "Open Evidence Folder"),
                    "object_name": "AccentGhostButton",
                    "handler": self._open_evidence_detail_folder,
                    "context": False,
                },
                {
                    "label": self.texts.get("library_evidence_delete_selected", "Delete Selected"),
                    "object_name": "DangerGhostButton",
                    "handler": self._delete_selected_evidence_records,
                },
                {
                    "label": self.texts.get("library_evidence_clear_all", "Clear All Evidence"),
                    "object_name": "DangerGhostButton",
                    "handler": self._clear_all_evidence_records,
                    "context": False,
                },
            ],
            row_double_click_handler=self._open_evidence_detail_payload,
        )

    def _reload_evidence_detail_dialog(self, dialog):
        detail = list_local_evidence_details(mode=self.current_understanding_mode())
        yes_text = self.texts["details_yes"]
        no_text = self.texts["details_no"]
        rows, payloads = self._build_local_evidence_detail_rows(detail, yes_text=yes_text, no_text=no_text)
        dialog.set_rows(rows, payloads)
        return detail

    def _delete_selected_evidence_records(self, dialog):
        selected = dialog.get_selected_payloads()
        if not selected:
            dialog.status_hint.setText(self.texts["details_nothing_selected"])
            return
        if not self.show_confirm_dialog(
            self.texts["confirm_title"],
            self.texts["library_evidence_delete_confirm"].format(count=len(selected)),
            kind="warning",
        ):
            return
        paths = []
        video_ids: set[str] = set()
        for item in selected:
            evidence_file = str(item.get("evidence_file", "") or "").strip()
            if evidence_file:
                paths.append(evidence_file)
                paths.append(f"{evidence_file}.tmp")
            video_id = str(item.get("video_id", "") or "").strip()
            if video_id:
                video_ids.add(video_id)
        from src.services.understanding_service import remove_paths as _remove_paths

        removed, errors = _remove_paths(paths)
        # Keep tag search in sync: deleting evidence JSON must drop its projection rows.
        if video_ids:
            try:
                from src.storage.evidence_tags_store import delete_video_tags

                for video_id in sorted(video_ids):
                    delete_video_tags(video_id)
            except Exception:
                from src.app.logging_utils import get_logger

                get_logger("gui_understanding").exception(
                    "Failed to clear tag projection after evidence delete"
                )
        detail = self._reload_evidence_detail_dialog(dialog)
        deleted_count = len({os.path.splitext(os.path.basename(path))[0] for path in removed})
        error_count = len(errors or [])
        if error_count:
            dialog.status_hint.setText(
                self.texts["library_evidence_delete_done_with_errors"].format(
                    count=deleted_count,
                    errors=error_count,
                )
            )
        else:
            dialog.status_hint.setText(
                self.texts["library_evidence_delete_done"].format(
                    count=deleted_count,
                    total=detail["evidence_count"],
                )
            )
        self.load_understanding_video_timeline()

    def _clear_all_evidence_records(self, dialog):
        detail = list_local_evidence_details()
        if int(detail.get("total_entries", 0) or 0) <= 0:
            dialog.status_hint.setText(self.texts.get("library_evidence_clear_empty", "No evidence files to clear."))
            return
        if not self.show_confirm_dialog(
            self.texts.get("library_evidence_clear_confirm_title", self.texts["confirm_title"]),
            self.texts["library_evidence_clear_confirm"].format(count=detail["total_entries"]),
            kind="warning",
        ):
            return
        result = clear_all_evidence()
        detail = self._reload_evidence_detail_dialog(dialog)
        deleted_count = int(result.get("deleted_count", 0) or 0)
        error_count = len(result.get("errors") or [])
        if error_count:
            dialog.status_hint.setText(
                self.texts["library_evidence_clear_done_with_errors"].format(
                    count=deleted_count,
                    errors=error_count,
                )
            )
        else:
            dialog.status_hint.setText(
                self.texts["library_evidence_clear_done"].format(
                    count=deleted_count,
                    total=detail["evidence_count"],
                )
            )

    def _build_local_evidence_detail_rows(self, detail, *, yes_text, no_text):
        rows = []
        payloads = []
        for index, item in enumerate(detail.get("entries") or [], start=1):
            clip_label = str(item.get("clip_model", "") or "").strip()
            provider = str(item.get("search_provider", "") or "").strip()
            if clip_label and provider:
                clip_label = f"{provider}/{clip_label}"
            rows.append(
                [
                    index,
                    item.get("library_path", ""),
                    item.get("video_rel_path", ""),
                    clip_label,
                    item.get("caption_model", "") or "",
                    item.get("other_models", "") or "",
                    os.path.basename(item.get("evidence_file", "") or "") if item.get("evidence_file") else "",
                    yes_text if item.get("source_exists") else no_text,
                    yes_text,
                    int(item.get("chunk_count", 0) or 0),
                    item.get("generated_at", "") or "",
                    self._local_evidence_state_text(item.get("evidence_state", "")),
                ]
            )
            payloads.append(item)
        return rows, payloads

    def _local_evidence_state_text(self, evidence_state):
        state_key = str(evidence_state or "").strip().lower() or "missing"
        return self.texts.get(f"library_evidence_state_{state_key}", state_key)

    def _open_evidence_detail_payload(self, dialog, payload, item=None):
        column = item.column() if item is not None else 7
        library_path = str(payload.get("library_path", "") or "").strip()
        video_rel_path = str(payload.get("video_rel_path", "") or "").strip()
        evidence_file = str(payload.get("evidence_file", "") or "").strip()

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
            video_path = os.path.normpath(os.path.join(library_path, video_rel_path))
            if os.path.exists(video_path):
                open_in_explorer(video_path)
            else:
                open_folder_in_explorer(library_path)
            dialog.status_hint.setText(video_path)
            return

        if column == 7:
            if not evidence_file:
                dialog.status_hint.setText(self.texts.get("library_evidence_missing_file", "No evidence file yet."))
                return
            if os.path.exists(evidence_file):
                open_in_explorer(evidence_file)
            else:
                parent_dir = os.path.dirname(evidence_file)
                if parent_dir:
                    open_folder_in_explorer(parent_dir)
            dialog.status_hint.setText(evidence_file)
            return

        if not evidence_file:
            dialog.status_hint.setText(self.texts.get("library_evidence_missing_file", "No evidence file yet."))
            return
        if os.path.exists(evidence_file):
            open_in_explorer(evidence_file)
        else:
            parent_dir = os.path.dirname(evidence_file)
            if parent_dir:
                open_folder_in_explorer(parent_dir)
        dialog.status_hint.setText(evidence_file)

    def _open_selected_evidence_detail_path(self, dialog):
        selected = dialog.get_selected_payloads()
        if not selected:
            dialog.status_hint.setText(self.texts["details_nothing_selected"])
            return
        self._open_evidence_detail_payload(dialog, selected[0], dialog.table.currentItem())

    def _copy_selected_evidence_detail_path(self, dialog):
        selected = dialog.get_selected_payloads()
        if not selected:
            dialog.status_hint.setText(self.texts["details_nothing_selected"])
            return
        payload = selected[0]
        target_path = str(payload.get("evidence_file", "") or "").strip()
        if not target_path:
            dialog.status_hint.setText(self.texts.get("library_evidence_missing_file", "No evidence file yet."))
            return
        QApplication.clipboard().setText(target_path)
        dialog.status_hint.setText(self.texts["details_copy_done"])

    def _open_evidence_detail_folder(self, dialog):
        try:
            from src.services.understanding_paths import get_evidence_mode_dir, get_evidence_root

            mode = self.current_understanding_mode()
            evidence_dir = os.path.normpath(get_evidence_mode_dir(mode, config=load_config()))
            os.makedirs(evidence_dir, exist_ok=True)
            open_folder_in_explorer(evidence_dir)
            dialog.status_hint.setText(evidence_dir)
            return
        except Exception as exc:
            from src.app.logging_utils import note_swallowed
            note_swallowed(exc, 'ui/windows/gui_understanding_dialogue.py:3009')
            try:
                evidence_dir = os.path.normpath(get_evidence_root(config=load_config()))
                os.makedirs(evidence_dir, exist_ok=True)
                open_folder_in_explorer(evidence_dir)
                dialog.status_hint.setText(evidence_dir)
                return
            except Exception as _swallowed:
                from src.app.logging_utils import note_swallowed
                note_swallowed(_swallowed, 'ui/windows/gui_understanding_dialogue.py:3016')
                dialog.status_hint.setText(str(exc))
                return

    def _wire_understanding_page(self):
        """Connect the understanding page and its service forms."""
        self.understanding_page.btn_generate_evidence.clicked.connect(self.start_generate_understanding_evidence)
        self.understanding_page.btn_generate_batch.clicked.connect(self.start_generate_understanding_batch)
        if hasattr(self.understanding_page, "btn_project_tags"):
            self.understanding_page.btn_project_tags.clicked.connect(self.project_understanding_tags_index)
        self.understanding_page.btn_evidence_details.clicked.connect(self.show_local_evidence_details)
        self.understanding_page.btn_export_video_json.clicked.connect(self.export_current_video_understanding_json)
        self.understanding_page.btn_export_recap.clicked.connect(
            lambda *_args: self.export_current_video_recap("plan")
        )
        if hasattr(self.understanding_page, "btn_recap_step_plan"):
            self.understanding_page.btn_recap_step_plan.clicked.connect(
                lambda *_args: self.export_current_video_recap("plan_only")
            )
        if hasattr(self.understanding_page, "btn_recap_step_match"):
            self.understanding_page.btn_recap_step_match.clicked.connect(
                lambda *_args: self.export_current_video_recap("match")
            )
        if hasattr(self.understanding_page, "btn_recap_step_captions"):
            self.understanding_page.btn_recap_step_captions.clicked.connect(
                lambda *_args: self.export_current_video_recap("captions")
            )
        if hasattr(self.understanding_page, "btn_edit_recap_beats"):
            self.understanding_page.btn_edit_recap_beats.clicked.connect(self.edit_current_recap_beats)
        if hasattr(self.understanding_page, "btn_recap_jianying"):
            self.understanding_page.btn_recap_jianying.clicked.connect(self.export_current_recap_jianying)
        if hasattr(self.understanding_page, "btn_recap_fcpxml"):
            self.understanding_page.btn_recap_fcpxml.clicked.connect(self.export_current_recap_fcpxml)
        if hasattr(self.understanding_page, "btn_open_subtitle_library"):
            self.understanding_page.btn_open_subtitle_library.clicked.connect(
                self.open_subtitle_library_for_recap
            )
        if hasattr(self.understanding_page, "btn_extract_asr"):
            self.understanding_page.btn_extract_asr.clicked.connect(self.extract_current_video_asr)
        if hasattr(self.understanding_page, "btn_reload_dialogue_from_library"):
            self.understanding_page.btn_reload_dialogue_from_library.clicked.connect(
                self.reload_understanding_dialogue_from_library
            )
        if hasattr(self.understanding_page, "btn_dialogue_mode_ocr"):
            self.understanding_page.btn_dialogue_mode_ocr.toggled.connect(self._sync_dialogue_extract_label)
        if hasattr(self.understanding_page, "btn_dialogue_mode_asr"):
            self.understanding_page.btn_dialogue_mode_asr.toggled.connect(self._sync_dialogue_extract_label)
        if hasattr(self.understanding_page, "btn_cluster_speakers"):
            self.understanding_page.btn_cluster_speakers.clicked.connect(self.cluster_current_video_speakers)
        if hasattr(self.understanding_page, "btn_rename_speakers"):
            self.understanding_page.btn_rename_speakers.clicked.connect(self.rename_current_video_speakers)
        if hasattr(self.understanding_page, "btn_reset_speakers"):
            self.understanding_page.btn_reset_speakers.clicked.connect(self.reset_current_video_speakers)
        if hasattr(self.understanding_page, "btn_delete_selected_dialogue"):
            self.understanding_page.btn_delete_selected_dialogue.clicked.connect(
                self._delete_selected_understanding_dialogue_cues
            )
        if hasattr(self.understanding_page, "btn_export_dialogue_json"):
            self.understanding_page.btn_export_dialogue_json.clicked.connect(
                self.export_current_video_dialogue_json
            )
        if hasattr(self.understanding_page, "btn_reset_recap_prompt"):
            self.understanding_page.btn_reset_recap_prompt.clicked.connect(self.reset_recap_prompt)
        if hasattr(self.understanding_page, "dialogue_table"):
            self.understanding_page.dialogue_table.cellClicked.connect(
                self._on_understanding_dialogue_cell_clicked
            )
            self.understanding_page.dialogue_table.cellDoubleClicked.connect(
                self._on_understanding_dialogue_cell_double_clicked
            )
            self.understanding_page.dialogue_table.itemChanged.connect(
                self._on_understanding_dialogue_speaker_changed
            )
            selection_model = self.understanding_page.dialogue_table.selectionModel()
            if selection_model is not None:
                selection_model.selectionChanged.connect(
                    self._on_understanding_dialogue_selection_changed
                )
        if hasattr(self.understanding_page, "recap_review_tree"):
            self.understanding_page.recap_review_tree.itemClicked.connect(
                self._on_recap_review_item_clicked
            )
            self.understanding_page.recap_review_tree.itemDoubleClicked.connect(
                self._on_recap_review_item_double_clicked
            )
            self.understanding_page.recap_review_tree.itemSelectionChanged.connect(
                self._sync_recap_review_rewrite_button
            )
        if hasattr(self.understanding_page, "btn_edit_recap_unit_vo"):
            self.understanding_page.btn_edit_recap_unit_vo.clicked.connect(
                self.edit_selected_recap_unit_vo
            )
        if hasattr(self.understanding_page, "btn_recap_shot_up"):
            self.understanding_page.btn_recap_shot_up.clicked.connect(
                lambda: self.move_selected_recap_shot(-1)
            )
        if hasattr(self.understanding_page, "btn_recap_shot_down"):
            self.understanding_page.btn_recap_shot_down.clicked.connect(
                lambda: self.move_selected_recap_shot(1)
            )
        if hasattr(self.understanding_page, "btn_add_recap_shot"):
            self.understanding_page.btn_add_recap_shot.clicked.connect(
                self.add_shot_to_selected_recap_unit
            )
        if hasattr(self.understanding_page, "btn_delete_recap"):
            self.understanding_page.btn_delete_recap.clicked.connect(
                self.delete_selected_recap_review
            )
        self.understanding_page.btn_understanding_setup.clicked.connect(self.open_understanding_settings)
        if hasattr(self.understanding_page, "btn_open_services"):
            self.understanding_page.btn_open_services.clicked.connect(self.open_understanding_settings)
        self.understanding_page.btn_stop.clicked.connect(self.stop_understanding_generation)
        if hasattr(self.understanding_page, "btn_stop_asr"):
            self.understanding_page.btn_stop_asr.clicked.connect(self.stop_understanding_generation)
        self.understanding_services_dialog.btn_save_config.clicked.connect(self.save_understanding_settings)
        self.understanding_services_dialog.btn_test_vlm_connection.clicked.connect(
            self.test_understanding_service_connection
        )
        form = self.understanding_services_dialog.vlm_form
        self.understanding_page.btn_reset_custom_prompts.clicked.connect(self._on_reset_custom_prompts_clicked)
        self.understanding_page.input_caption_language.currentIndexChanged.connect(
            self._on_understanding_caption_language_changed
        )
        if hasattr(self.understanding_page, "input_understanding_mode"):
            self.understanding_page.input_understanding_mode.currentIndexChanged.connect(
                self._on_understanding_mode_changed
            )
        form.input_vlm_provider_mode.currentIndexChanged.connect(self._on_vlm_provider_mode_changed)
        form.input_vlm_provider_preset.currentIndexChanged.connect(self._on_vlm_provider_preset_changed)
        llm_form = self.understanding_services_dialog.llm_form
        llm_form.input_llm_provider_mode.currentIndexChanged.connect(self._on_llm_provider_mode_changed)
        llm_form.input_llm_provider_preset.currentIndexChanged.connect(self._on_llm_provider_preset_changed)
        asr_form = self.understanding_services_dialog.asr_form
        asr_form.input_asr_provider_mode.currentIndexChanged.connect(self._on_asr_provider_mode_changed)
        asr_form.input_asr_provider_preset.currentIndexChanged.connect(self._on_asr_provider_preset_changed)
        self.understanding_page.scope_combo.currentIndexChanged.connect(self._on_understanding_scope_changed)
        self.understanding_page.video_combo.currentIndexChanged.connect(self._on_understanding_video_changed)
        self.understanding_page.chunk_timeline.chunk_clicked.connect(self._on_understanding_chunk_clicked)
        self.understanding_page.chunk_timeline.chunk_double_clicked.connect(self._on_understanding_chunk_double_clicked)
        self.understanding_page.btn_chunk_preview_close.clicked.connect(self._leave_understanding_preview)
        self.understanding_chunk_payloads = {}
        self.understanding_index_chunks = []

