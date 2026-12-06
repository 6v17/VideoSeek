"""Add, remove, and show media libraries."""

from __future__ import annotations

import os

from PySide6.QtWidgets import QFileDialog

from src.app.config import load_config
from src.services.library_service import (
    add_library,
    list_libraries,
    list_library_video_entries,
)
from src.services.subtitle_library_service import (
    add_subtitle_library,
    list_subtitle_libraries,
    list_subtitle_library_video_entries,
    register_subtitle_library_videos,
)
from src.utils import open_folder_in_explorer
from ui.widgets.list_find_bar import list_find_text_kwargs


class LibraryActionsMixin:
    """Library paths, trees, and register or remove actions.

    Mixed into ``ui.windows.library.LibraryGuiMixin``, not into MainWindow directly.
    """

    def _ensure_library_tree_hooks(self):
        if getattr(self, "_library_tree_hooks_ready", False):
            return
        visual = self.library_page.visual_video_tree
        subtitle = self.library_page.subtitle_video_tree
        visual.open_library_requested.connect(self.open_library_folder)
        subtitle.open_library_requested.connect(self.open_library_folder)
        visual.selection_changed.connect(self.refresh_remove_library_button)
        subtitle.selection_changed.connect(self.refresh_remove_library_button)
        visual.selection_changed.connect(self._refresh_remove_selected_videos_button)
        self._library_tree_hooks_ready = True

    def _asset_state_label(self, asset_state: str) -> str:
        state = str(asset_state or "").strip().lower() or "missing_asset"
        key = f"library_asset_state_{state}"
        return self.texts.get(key, state)

    def _visual_row_status_text(self, item: dict) -> str:
        state = str(item.get("asset_state") or "").strip().lower()
        if state == "sync_failed":
            reason_key = str(item.get("sync_failure_reason") or "").strip().lower()
            reason_text = (
                self.texts.get(f"library_sync_failure_reason_{reason_key}", reason_key)
                if reason_key
                else ""
            )
            label = reason_text or self._asset_state_label(state)
            return self._format_failure_with_detail(
                label,
                item.get("sync_failure_detail", ""),
                limit=96,
            )
        return self._asset_state_label(state or "missing_asset")

    @staticmethod
    def _visual_asset_status_tone(asset_state: str) -> str:
        state = str(asset_state or "").strip().lower()
        if state == "ready":
            return "ready"
        # Missing/broken vectors: yellow “needs sync” cue (no extra button required).
        if state in {"missing_asset", "broken_asset", "sync_failed"}:
            return "fix"
        return "pending"

    def _build_visual_tree_entries(self, *, register: bool = False) -> tuple[list[dict], list[str]]:
        from src.services.team_mode_service import is_team_client_mode

        if is_team_client_mode():
            from src.app.config import load_config
            from src.services.team_client_search import list_team_client_library_tree

            cfg = load_config()
            entries, library_paths = list_team_client_library_tree(
                str(cfg.get("team_server_url") or ""),
                api_port_default=int(cfg.get("team_api_port", 8765) or 8765),
            )
            rows = []
            for item in entries:
                state = str(item.get("asset_state") or "ready").strip().lower() or "ready"
                rows.append(
                    {
                        **item,
                        "status_text": self._visual_row_status_text({**item, "asset_state": state}),
                        "status_tone": self._visual_asset_status_tone(state),
                    }
                )
            return rows, library_paths

        libraries = list_libraries()
        # Avoid hashing/walking the whole tree on every UI refresh (10k+ videos).
        entries = list_library_video_entries(register=register)
        rows = []
        for item in entries:
            state = str(item.get("asset_state") or "").strip().lower()
            rows.append(
                {
                    **item,
                    "status_text": self._visual_row_status_text(item),
                    "status_tone": self._visual_asset_status_tone(state),
                }
            )
        return rows, list(libraries.keys())

    def _build_subtitle_tree_entries(self, *, register: bool = False) -> tuple[list[dict], list[str]]:
        from src.services.team_mode_service import is_team_client_mode
        from src.storage.dialogue_transcript_store import list_dialogue_transcript_summaries

        if is_team_client_mode():
            from src.app.config import load_config
            from src.services.team_client_search import list_team_client_subtitle_library_tree

            cfg = load_config()
            entries, library_paths = list_team_client_subtitle_library_tree(
                str(cfg.get("team_server_url") or ""),
                api_port_default=int(cfg.get("team_api_port", 8765) or 8765),
            )
            rows = []
            for item in entries:
                has_transcript = bool(item.get("has_transcript"))
                segment_count = int(item.get("segment_count") or 0)
                if has_transcript:
                    status = self.texts.get(
                        "dialogue_library_row_meta",
                        "{segments} cues",
                    ).format(segments=segment_count if segment_count else "✓")
                else:
                    status = self.texts.get("subtitle_library_status_missing", "Not extracted")
                rows.append(
                    {
                        **item,
                        "has_transcript": has_transcript,
                        "segment_count": segment_count,
                        "status_text": status,
                        "status_tone": "ready" if has_transcript else "pending",
                    }
                )
            return rows, library_paths

        # Global subtitle registry — independent of the active CLIP profile.
        libraries = list_subtitle_libraries()
        entries = list_subtitle_library_video_entries(register=register)
        # Recover empty shells (library folder exists but file rows were never scanned).
        if not entries and libraries and not register:
            try:
                register_subtitle_library_videos()
            except Exception as exc:
                from src.app.logging_utils import note_swallowed

                note_swallowed(exc, "ui/windows/gui_library.py:162")
                pass
            entries = list_subtitle_library_video_entries(register=False)
            libraries = list_subtitle_libraries()
        transcript_by_id = {
            str(row.get("video_id") or "").strip(): row
            for row in list_dialogue_transcript_summaries()
            if str(row.get("video_id") or "").strip()
        }
        rows = []
        for item in entries:
            video_id = str(item.get("video_id") or "").strip()
            record = transcript_by_id.get(video_id) or {}
            segment_count = int(record.get("segment_count") or 0)
            has_transcript = bool(record)
            if has_transcript:
                status = self.texts.get(
                    "dialogue_library_row_meta",
                    "{segments} cues",
                ).format(segments=segment_count)
            else:
                status = self.texts.get("subtitle_library_status_missing", "Not extracted")
            rows.append(
                {
                    **item,
                    "has_transcript": has_transcript,
                    "segment_count": segment_count,
                    "status_text": status,
                    "status_tone": "ready" if has_transcript else "pending",
                }
            )
        return rows, list(libraries.keys())

    def apply_team_client_library_payload(self, payload=None) -> None:
        """Apply prefetched shared visual/subtitle trees after a team-client connect."""
        from src.services.team_mode_service import is_team_client_mode

        payload = payload or {}
        if not is_team_client_mode():
            self.refresh_library_table()
            self.refresh_dialogue_library_table()
            return
        try:
            self._ensure_library_tree_hooks()
            open_text = self.texts.get("open_folder", self.texts.get("open", "Open"))
            empty_text = self.texts.get("library_list_empty", "No library folders yet.")
            status_template = self.texts.get("library_sync_status", "{ready}/{total} synced")
            shared_status = self.texts.get(
                "library_team_shared_status", "Shared · {ready}/{total}"
            )
            tree = self.library_page.visual_video_tree
            tree.set_libraries_remote(True)
            tree.set_action_texts(
                open_text=open_text,
                empty_text=empty_text,
                status_template=status_template,
                offline_status_text=self.texts.get(
                    "library_path_missing_status",
                    "Path missing",
                ),
                shared_status_template=shared_status,
                header_video=self.texts.get(
                    "library_col_video", self.texts.get("search_scope_video_col", "Video")
                ),
                header_count=self.texts.get("library_col_count", "Count"),
                header_status=self.texts.get("library_col_status", "Status"),
                header_action=self.texts.get("library_col_action", "Action"),
                **list_find_text_kwargs(self.texts),
            )
            visual_entries = list(payload.get("visual_entries") or [])
            visual_paths = list(payload.get("visual_library_paths") or [])
            rows = []
            for item in visual_entries:
                state = str(item.get("asset_state") or "ready").strip().lower() or "ready"
                rows.append(
                    {
                        **item,
                        "team_shared": True,
                        "status_text": self._visual_row_status_text({**item, "asset_state": state}),
                        "status_tone": self._visual_asset_status_tone(state),
                    }
                )
            tree.refresh_from_entries(rows, library_paths=visual_paths)
            self._refresh_library_action_hints()
            self._refresh_team_client_library_chrome()
            self.refresh_remove_library_button()
            if hasattr(self, "invalidate_search_scope_entries_cache"):
                self.invalidate_search_scope_entries_cache()
            if hasattr(self, "_refresh_search_scope_ui"):
                self._refresh_search_scope_ui(force_entries=True)

            subtitle_entries = list(payload.get("subtitle_entries") or [])
            subtitle_paths = list(payload.get("subtitle_library_paths") or [])
            empty_sub = self.texts.get(
                "dialogue_library_empty",
                "No subtitles yet. Add a video library, then Extract subtitles.",
            )
            status_sub = self.texts.get("library_extract_status", "{ready}/{total} extracted")
            sub_tree = self.library_page.subtitle_video_tree
            sub_tree.set_libraries_remote(True)
            sub_tree.set_action_texts(
                open_text=open_text,
                empty_text=empty_sub,
                status_template=status_sub,
                offline_status_text=self.texts.get(
                    "library_path_missing_status",
                    "Path missing",
                ),
                shared_status_template=shared_status,
                header_video=self.texts.get(
                    "library_col_video", self.texts.get("search_scope_video_col", "Video")
                ),
                header_count=self.texts.get("library_col_count", "Count"),
                header_status=self.texts.get("library_col_status", "Status"),
                header_action=self.texts.get("library_col_action", "Action"),
                **list_find_text_kwargs(self.texts),
            )
            sub_rows = []
            for item in subtitle_entries:
                has_transcript = bool(item.get("has_transcript"))
                segment_count = int(item.get("segment_count") or 0)
                if has_transcript:
                    status = self.texts.get(
                        "dialogue_library_row_meta",
                        "{segments} cues",
                    ).format(segments=segment_count if segment_count else "✓")
                else:
                    status = self.texts.get("subtitle_library_status_missing", "Not extracted")
                sub_rows.append(
                    {
                        **item,
                        "team_shared": True,
                        "source_exists": True,
                        "has_transcript": has_transcript,
                        "segment_count": segment_count,
                        "status_text": status,
                        "status_tone": "ready" if has_transcript else "pending",
                    }
                )
            sub_tree.refresh_from_entries(sub_rows, library_paths=subtitle_paths)
            if hasattr(self, "invalidate_dialogue_search_scope_entries_cache"):
                self.invalidate_dialogue_search_scope_entries_cache()
            if hasattr(self, "_refresh_search_scope_ui") and hasattr(self, "_search_scope_is_dialogue"):
                try:
                    if self._search_scope_is_dialogue():
                        self._refresh_search_scope_ui(force_entries=True)
                except Exception as exc:
                    from src.app.logging_utils import note_swallowed

                    note_swallowed(exc, "ui/windows/gui_library.py:299")
                    pass
        except Exception as exc:
            self.show_error_dialog(self.texts.get("library_load_failed", "Library load failed"), exc)

    def _is_subtitle_library_mode(self) -> bool:
        try:
            index = int(self.pages.currentIndex())
            order = tuple(getattr(self, "_nav_page_order", ()) or ())
        except Exception as exc:
            from src.app.logging_utils import note_swallowed

            note_swallowed(exc, "ui/windows/gui_library.py:_is_subtitle_library_mode")
            return False
        return 0 <= index < len(order) and order[index] == "dialogue"

    def _refresh_library_action_hints(self):
        self._label_library_actions(self.library_page, subtitle=False)
        dialogue = getattr(self, "dialogue_page", None)
        if dialogue is not None:
            self._label_library_actions(dialogue, subtitle=True)

        # Team-client chrome owns the hint text when active.
        try:
            from src.services.team_mode_service import is_team_client_mode

            if is_team_client_mode():
                return
        except Exception as exc:
            from src.app.logging_utils import note_swallowed

            note_swallowed(exc, "ui/windows/gui_library.py:364")
            pass

        for page in (self.library_page, dialogue):
            hint = getattr(page, "lbl_shared_library_hint", None) if page is not None else None
            if hint is not None:
                hint.hide()

    def _label_library_actions(self, page, *, subtitle: bool) -> None:
        if page is None:
            return
        add_btn = getattr(page, "btn_add_lib", None)
        remove_btn = getattr(page, "btn_remove_lib", None)
        if add_btn is not None:
            if subtitle:
                add_btn.setText(
                    self.texts.get(
                        "add_subtitle_library",
                        self.texts.get("add_folder", "Add Library"),
                    )
                )
            else:
                add_btn.setText(
                    self.texts.get(
                        "add_visual_library",
                        self.texts.get("add_folder", "Add Library"),
                    )
                )
        if remove_btn is not None:
            if subtitle:
                remove_btn.setText(
                    self.texts.get(
                        "remove_subtitle_library",
                        self.texts.get("remove_library", "Remove Library"),
                    )
                )
                remove_btn.setToolTip(
                    self.texts.get(
                        "remove_subtitle_library_hint",
                        self.texts.get("remove_library_hint", ""),
                    )
                )
            else:
                remove_btn.setText(
                    self.texts.get(
                        "remove_visual_library",
                        self.texts.get("remove_library", "Remove Library"),
                    )
                )
                remove_btn.setToolTip(
                    self.texts.get(
                        "remove_visual_library_hint",
                        self.texts.get("remove_library_hint", ""),
                    )
                )

    def _active_library_tree(self):
        if self._is_subtitle_library_mode():
            return self.library_page.subtitle_video_tree
        return self.library_page.visual_video_tree

    def refresh_remove_library_button(self):
        busy = (
            getattr(self, "_remove_library_running", False)
            or self.remove_library_worker_running()
            or getattr(self, "_remove_selected_videos_running", False)
            or self.remove_selected_videos_worker_running()
            or self.indexing_controller.is_busy()
            or self.dialogue_index_running()
        )
        pairs = (
            (self.library_page, "visual_video_tree"),
            (getattr(self, "dialogue_page", None), "subtitle_video_tree"),
        )
        for page, tree_name in pairs:
            if page is None:
                continue
            btn = getattr(page, "btn_remove_lib", None)
            tree = getattr(page, tree_name, None)
            if btn is None or tree is None:
                continue
            btn.setEnabled(False if busy else bool(tree.collect_checked_library_paths()))
        self._refresh_remove_selected_videos_button()

    def _refresh_remove_selected_videos_button(self):
        btn = getattr(self.library_page, "btn_remove_selected_videos", None)
        if btn is None:
            return
        if self._is_subtitle_library_mode():
            btn.setEnabled(False)
            return
        if (
            getattr(self, "_remove_library_running", False)
            or self.remove_library_worker_running()
            or getattr(self, "_remove_selected_videos_running", False)
            or self.remove_selected_videos_worker_running()
            or self.indexing_controller.is_busy()
            or self.dialogue_index_running()
        ):
            btn.setEnabled(False)
            return
        tree = self.library_page.visual_video_tree
        btn.setEnabled(bool(tree.collect_checked_video_ids()))

    def _refresh_team_library_tables_async(self) -> bool:
        """Fetch shared library trees off the UI thread. Returns True when scheduled."""
        from src.services.team_mode_service import is_team_client_mode
        from ui.workers import TeamLibraryFetchWorker

        if not is_team_client_mode():
            return False
        worker = getattr(self, "_team_library_fetch_worker", None)
        if worker is not None and worker.isRunning():
            return True
        try:
            self._ensure_library_tree_hooks()
            self.library_page.visual_video_tree.refresh_from_entries([], library_paths=[])
            self.library_page.subtitle_video_tree.refresh_from_entries([], library_paths=[])
            self._refresh_team_client_library_chrome()
        except Exception as exc:
            from src.app.logging_utils import note_swallowed

            note_swallowed(exc, "ui/windows/gui_library.py:team_clear")
        cfg = load_config()
        worker = TeamLibraryFetchWorker(
            str(cfg.get("team_server_url") or ""),
            api_port_default=int(cfg.get("team_api_port", 8765) or 8765),
            parent=self,
        )
        worker.finished_signal.connect(self._on_team_library_fetch_finished)
        worker.error_signal.connect(self._on_team_library_fetch_failed)
        self._team_library_fetch_worker = worker
        worker.start()
        return True

    def _on_team_library_fetch_finished(self, payload):
        self._team_library_fetch_worker = None
        try:
            self.apply_team_client_library_payload(payload)
        except Exception as exc:
            self.show_error_dialog(self.texts.get("library_load_failed", "Library load failed"), exc)

    def _on_team_library_fetch_failed(self, message: str):
        self._team_library_fetch_worker = None
        self.show_error_dialog(
            self.texts.get("library_load_failed", "Library load failed"),
            RuntimeError(str(message or "team library fetch failed")),
        )

    def refresh_library_table(self):
        from src.services.team_mode_service import is_team_client_mode

        if is_team_client_mode():
            self._refresh_team_library_tables_async()
            return

        tree = None
        try:
            self._ensure_library_tree_hooks()
            open_text = self.texts.get("open_folder", self.texts.get("open", "Open"))
            empty_text = self.texts.get("library_list_empty", "No library folders yet.")
            status_template = self.texts.get("library_sync_status", "{ready}/{total} synced")
            tree = self.library_page.visual_video_tree
            tree.set_libraries_remote(False)
            tree.set_action_texts(
                open_text=open_text,
                empty_text=empty_text,
                status_template=status_template,
                offline_status_text=self.texts.get(
                    "library_path_missing_status",
                    "Path missing",
                ),
                shared_status_template=self.texts.get(
                    "library_team_shared_status", "Shared · {ready}/{total}"
                ),
                header_video=self.texts.get(
                    "library_col_video", self.texts.get("search_scope_video_col", "Video")
                ),
                header_count=self.texts.get("library_col_count", "Count"),
                header_status=self.texts.get("library_col_status", "Status"),
                header_action=self.texts.get("library_col_action", "Action"),
                **list_find_text_kwargs(self.texts),
            )
            entries, library_paths = self._build_visual_tree_entries(register=False)
            tree.refresh_from_entries(entries, library_paths=library_paths)
            self._refresh_library_action_hints()
            self._refresh_team_client_library_chrome()
            self.refresh_remove_library_button()
            # Reuse the same entries for button state / search scope — avoid 2–3× full scans.
            cleanup_available = any(
                isinstance(item, dict) and not bool(item.get("source_exists")) for item in entries
            )
            self.apply_cleanup_missing_button_state(
                cleanup_available,
                force_disabled=self.cleanup_missing_button_busy(),
            )
            from src.services.library_service import collect_reindexable_missing_video_ids

            self.refresh_fix_missing_vectors_button(
                count=len(collect_reindexable_missing_video_ids(entries=entries))
            )
            seeded_scope = False
            if hasattr(self, "seed_visual_search_scope_entries"):
                seeded_scope = bool(self.seed_visual_search_scope_entries(entries))
            if not seeded_scope and hasattr(self, "invalidate_search_scope_entries_cache"):
                self.invalidate_search_scope_entries_cache()
            if hasattr(self, "_refresh_search_scope_ui"):
                self._refresh_search_scope_ui(force_entries=not seeded_scope)
            if hasattr(self, "_refresh_understanding_scope_options"):
                self._refresh_understanding_scope_options()
        except Exception as exc:
            # Never keep the previous local tree visible under client mode.
            from src.app.logging_utils import note_swallowed
            note_swallowed(exc, 'ui/windows/gui_library.py:484')
            if tree is not None and is_team_client_mode():
                try:
                    tree.refresh_from_entries([], library_paths=[])
                    self._refresh_team_client_library_chrome()
                except Exception as exc:
                    from src.app.logging_utils import note_swallowed

                    note_swallowed(exc, "ui/windows/gui_library.py:479")
                    pass
            self.show_error_dialog(self.texts["library_load_failed"], exc)
            return

    def _refresh_team_client_library_chrome(self) -> None:
        """Hide local indexing / mutate actions when browsing a shared team library."""
        from src.services.team_mode_service import is_team_client_mode

        client = is_team_client_mode()
        page = self.library_page
        debug_enabled = bool(getattr(self, "_debug_tools_enabled", False))
        visual_indexing = False
        dialogue_indexing = False
        try:
            visual_indexing = bool(self.indexing_controller.is_running())
        except Exception as exc:
            from src.app.logging_utils import note_swallowed

            note_swallowed(exc, "ui/windows/gui_library.py:495")
            visual_indexing = False
        try:
            dialogue_indexing = bool(self.dialogue_index_running())
        except Exception as exc:
            from src.app.logging_utils import note_swallowed

            note_swallowed(exc, "ui/windows/gui_library.py:499")
            dialogue_indexing = False

        visibility = {
            "btn_add_lib": not client,
            "btn_remove_lib": not client,
            "btn_sync_db": not client,
            "btn_refresh_visual_library": not client,
            "btn_remove_selected_videos": not client,
            "btn_vector_details": not client,
            "btn_build_dialogue_index": not client,
            "btn_reembed_dialogue": not client,
            "btn_clear_dialogue": not client,
            "btn_import_subtitle_srt": not client,
            "btn_export_dialogue": not client,
            "btn_refresh_dialogue_library": not client,
            "btn_subtitle_sample_advanced": not client,
            "input_subtitle_sample_interval": not client,
            "input_subtitle_sample_strategy": not client,
            "input_subtitle_ocr_batch": not client,
            "lbl_subtitle_sample_interval": not client,
            "lbl_subtitle_sample_strategy": not client,
            "lbl_subtitle_ocr_batch": not client,
            # Stop / debug must never be force-shown just because we left client mode.
            "btn_stop_index": (not client) and visual_indexing,
            "btn_stop_dialogue_index": (not client) and dialogue_indexing,
            "btn_debug_gpu_oom": (not client) and debug_enabled,
            "btn_debug_system_oom": (not client) and debug_enabled,
        }
        pages = [page]
        dialogue = getattr(self, "dialogue_page", None)
        if dialogue is not None:
            pages.append(dialogue)
        for host in pages:
            for name, visible in visibility.items():
                widget = getattr(host, name, None)
                if widget is not None:
                    widget.setVisible(bool(visible))
            action_caption = getattr(host, "lbl_action_caption", None)
            if action_caption is not None:
                action_caption.setVisible(not client)
        if client:
            advanced = getattr(page, "btn_subtitle_sample_advanced", None)
            if advanced is not None:
                advanced.setChecked(False)
            row = getattr(page, "subtitle_sample_advanced_row", None)
            if row is not None:
                row.setVisible(False)
        hint = getattr(page, "lbl_shared_library_hint", None)
        dialogue_hint = getattr(dialogue, "lbl_shared_library_hint", None) if dialogue is not None else None
        if hint is None and dialogue_hint is None:
            return
        shared_hint = self.texts.get(
            "library_team_shared_hint",
            "用户机：显示服务机共享库与字幕库（只读）。索引请在服务机完成；可用范围搜索限定片源。",
        )
        for label in (hint, dialogue_hint):
            if label is None:
                continue
            if client:
                label.setText(shared_hint)
                label.show()
            else:
                label.hide()
        if not client:
            self._refresh_library_action_hints()
        self._refresh_remove_selected_videos_button()
        self.apply_index_issue_button_state(bool(getattr(self, "_last_index_issues", ())))
        self.refresh_fix_missing_vectors_button(
            count=int(getattr(self, "_last_fix_missing_count", 0) or 0)
        )
        self.refresh_cleanup_missing_button_state(probe=False)

    def refresh_selected_visual_libraries(self):
        """Rescan checked libraries so newly dropped files appear in the tree."""
        from src.services.team_mode_service import is_team_client_mode

        if is_team_client_mode():
            self.show_info_dialog(
                self.texts.get("info_title", self.texts.get("success_title", "Info")),
                self.texts.get(
                    "library_team_readonly",
                    "用户机为只读：不能添加库或建索引，请在服务机操作。",
                ),
                kind="warning",
            )
            return
        if (
            self.indexing_controller.is_busy()
            or self.dialogue_index_running()
            or self.remove_library_worker_running()
        ):
            self.library_page.lbl_status.setText(self.texts.get("index_already_running", ""))
            return

        paths = self.library_page.visual_video_tree.collect_checked_library_paths()
        if not paths:
            self.show_info_dialog(
                self.texts.get("refresh_visual_library", "刷新选中库"),
                self.texts.get("library_select_libraries_first", "请先勾选一个或多个视频库。"),
                kind="info",
            )
            return

        self._begin_library_register_ui()
        if not self.indexing_controller.start_register(paths, then_index=False):
            self._end_library_register_ui()
            self.library_page.lbl_status.setText(self.texts.get("index_already_running", ""))

    def refresh_selected_subtitle_libraries(self):
        """Rescan checked subtitle libraries so newly dropped files appear in the tree."""
        from src.services.team_mode_service import is_team_client_mode

        if is_team_client_mode():
            self.show_info_dialog(
                self.texts.get("info_title", self.texts.get("success_title", "Info")),
                self.texts.get(
                    "library_team_readonly",
                    "用户机为只读：不能添加库或建索引，请在服务机操作。",
                ),
                kind="warning",
            )
            return
        if (
            self.indexing_controller.is_busy()
            or self.dialogue_index_running()
            or self.remove_library_worker_running()
        ):
            self.library_page.lbl_status.setText(self.texts.get("index_already_running", ""))
            return

        paths = self.library_page.subtitle_video_tree.collect_checked_library_paths()
        if not paths:
            self.show_info_dialog(
                self.texts.get("refresh_dialogue_library", "刷新"),
                self.texts.get("library_select_libraries_first", "请先勾选一个或多个视频库。"),
                kind="info",
            )
            return

        self._begin_library_register_ui()
        if not self.indexing_controller.start_register(
            paths,
            then_index=False,
            mode="subtitle",
            context={"subtitle_mode": True, "finish_kind": "refresh"},
        ):
            self._end_library_register_ui()
            self.library_page.lbl_status.setText(self.texts.get("index_already_running", ""))

    def sync_library(self, path):
        from src.services.team_mode_service import is_team_client_mode

        if is_team_client_mode():
            return
        if (
            self.indexing_controller.is_busy()
            or self.dialogue_index_running()
            or self.remove_library_worker_running()
        ):
            self.library_page.lbl_status.setText(self.texts.get("index_already_running", ""))
            return
        # Discover newly dropped files off the UI thread, then full-library index.
        self._begin_library_register_ui()
        started = self.indexing_controller.start_register(
            [path],
            then_index=True,
            index_kwargs={
                "target_lib": path,
                "rebuild_global_assets": False,
                "video_ids": None,
            },
        )
        if not started:
            self._end_library_register_ui()
            self.library_page.lbl_status.setText(self.texts.get("index_already_running", ""))

    def start_agent_library_sync(self, library_paths, video_ids=None):
        """Register then index libraries, or index the given videos only."""
        from src.services.indexing_runtime_status import set_index_prepare_running
        from src.services.team_mode_service import is_team_client_mode

        paths = [str(path or "").strip() for path in (library_paths or []) if str(path or "").strip()]
        if is_team_client_mode():
            return {"accepted": False, "reason": "team_client"}
        if self.is_startup_migration_busy():
            return {"accepted": False, "reason": "migration_busy"}
        if not self.check_runtime_resources(show_dialog=False):
            return {"accepted": False, "reason": "model_unavailable"}
        if (
            self.indexing_controller.is_busy()
            or self.dialogue_index_running()
            or self.remove_library_worker_running()
            or self.remove_selected_videos_worker_running()
        ):
            return {"accepted": False, "reason": "already_running"}
        if not paths:
            return {"accepted": False, "reason": "no_libraries"}

        ids = [str(item).strip() for item in (video_ids or []) if str(item or "").strip()]
        target = paths[0] if len(paths) == 1 else None
        if ids:
            set_index_prepare_running(True, target)
            started = self.start_index_update(
                target_lib=target,
                rebuild_global_assets=False,
                video_ids=ids,
            )
            if not started:
                return {"accepted": False, "reason": "already_running"}
            return {
                "accepted": True,
                "reason": "started",
                "library_paths": paths,
                "video_ids": ids,
            }

        set_index_prepare_running(True, target)
        self._begin_library_register_ui()
        started = self.indexing_controller.start_register(
            paths,
            then_index=True,
            index_kwargs={
                "target_lib": target,
                "rebuild_global_assets": False,
                "video_ids": None,
            },
        )
        if not started:
            set_index_prepare_running(False)
            self._end_library_register_ui()
            return {"accepted": False, "reason": "already_running"}
        return {"accepted": True, "reason": "started", "library_paths": paths}

    def start_agent_library_refresh(self, library_paths):
        """Rescan libraries into the video list. Does not index. GUI thread. No dialogs."""
        from src.services.indexing_runtime_status import set_index_prepare_running
        from src.services.team_mode_service import is_team_client_mode

        paths = [str(path or "").strip() for path in (library_paths or []) if str(path or "").strip()]
        if is_team_client_mode():
            return {"accepted": False, "reason": "team_client"}
        if self.is_startup_migration_busy():
            return {"accepted": False, "reason": "migration_busy"}
        if (
            self.indexing_controller.is_busy()
            or self.dialogue_index_running()
            or self.remove_library_worker_running()
            or self.remove_selected_videos_worker_running()
        ):
            return {"accepted": False, "reason": "already_running"}
        if not paths:
            return {"accepted": False, "reason": "no_libraries"}

        target = paths[0] if len(paths) == 1 else None
        set_index_prepare_running(True, target)
        self._begin_library_register_ui()
        started = self.indexing_controller.start_register(
            paths,
            then_index=False,
            context={"finish_kind": "refresh"},
        )
        if not started:
            set_index_prepare_running(False)
            self._end_library_register_ui()
            return {"accepted": False, "reason": "already_running"}
        return {"accepted": True, "reason": "started", "library_paths": paths}

    def start_agent_include_videos(self, plan):
        """Add or refresh the folders behind the user's videos, then index those videos."""
        from src.services.indexing_runtime_status import set_index_prepare_running
        from src.services.library_service import add_library
        from src.services.team_mode_service import is_team_client_mode

        plan = dict(plan or {})
        accepted = [dict(item) for item in (plan.get("accepted_videos") or []) if isinstance(item, dict)]
        rejected = [dict(item) for item in (plan.get("rejected") or []) if isinstance(item, dict)]
        if is_team_client_mode():
            return {"accepted": False, "reason": "team_client"}
        if self.is_startup_migration_busy():
            return {"accepted": False, "reason": "migration_busy"}
        if not self.check_runtime_resources(show_dialog=False):
            return {"accepted": False, "reason": "model_unavailable"}
        if (
            self.indexing_controller.is_busy()
            or self.dialogue_index_running()
            or self.remove_library_worker_running()
            or self.remove_selected_videos_worker_running()
        ):
            return {"accepted": False, "reason": "already_running"}

        added_paths = []
        failed_folders = set()
        for folder in list(plan.get("libraries_to_add") or []):
            try:
                result = add_library(folder)
            except Exception as exc:
                failed_folders.add(os.path.normcase(os.path.normpath(str(folder))))
                for item in accepted:
                    if os.path.normcase(os.path.normpath(str(item.get("library_path") or ""))) == os.path.normcase(
                        os.path.normpath(str(folder))
                    ):
                        rejected.append(
                            {
                                "video_path": item.get("video_path") or "",
                                "reason": "failed",
                                "message": str(exc),
                            }
                        )
                continue
            folder_key = os.path.normcase(os.path.normpath(str(folder)))
            if result.get("added") or str(result.get("reason") or "") == "exists":
                added_paths.append(str(result.get("path") or folder))
                canonical = str(result.get("path") or folder)
                for item in accepted:
                    if os.path.normcase(os.path.normpath(str(item.get("library_path") or ""))) == folder_key:
                        item["library_path"] = canonical
                continue
            failed_folders.add(folder_key)
            conflict = str(result.get("conflict_path") or "").strip()
            for item in list(accepted):
                if os.path.normcase(os.path.normpath(str(item.get("library_path") or ""))) != folder_key:
                    continue
                row = {"video_path": item.get("video_path") or "", "reason": "library_overlap"}
                if conflict:
                    row["conflict_path"] = conflict
                rejected.append(row)
        if failed_folders:
            accepted = [
                item
                for item in accepted
                if os.path.normcase(os.path.normpath(str(item.get("library_path") or ""))) not in failed_folders
            ]
        video_paths = [str(item.get("video_path") or "") for item in accepted if str(item.get("video_path") or "").strip()]
        if not video_paths:
            return {
                "accepted": False,
                "reason": "rejected",
                "rejected": rejected,
                "video_paths": [],
                "library_paths": [],
                "libraries_added": added_paths,
            }

        register_paths = []
        known_ids = []
        for item in accepted:
            library_path = str(item.get("library_path") or "").strip()
            video_id = str(item.get("video_id") or "").strip()
            if item.get("action") in {"refresh", "add"} and library_path and library_path not in register_paths:
                register_paths.append(library_path)
            if video_id:
                known_ids.append(video_id)
        library_paths = []
        for item in accepted:
            library_path = str(item.get("library_path") or "").strip()
            if library_path and library_path not in library_paths:
                library_paths.append(library_path)

        if not register_paths:
            target = library_paths[0] if len(library_paths) == 1 else None
            set_index_prepare_running(True, target)
            started = self.start_index_update(
                target_lib=target,
                rebuild_global_assets=False,
                video_ids=known_ids,
            )
            if not started:
                return {"accepted": False, "reason": "already_running", "rejected": rejected}
            return {
                "accepted": True,
                "reason": "started",
                "video_paths": video_paths,
                "video_ids": known_ids,
                "library_paths": library_paths,
                "libraries_added": added_paths,
                "rejected": rejected,
            }

        target = register_paths[0] if len(register_paths) == 1 else None
        set_index_prepare_running(True, target)
        self._begin_library_register_ui()
        started = self.indexing_controller.start_register(
            register_paths,
            then_index=False,
            context={"finish_kind": "include", "include_video_paths": video_paths},
        )
        if not started:
            set_index_prepare_running(False)
            self._end_library_register_ui()
            return {"accepted": False, "reason": "already_running", "rejected": rejected}
        return {
            "accepted": True,
            "reason": "started",
            "video_paths": video_paths,
            "library_paths": library_paths,
            "libraries_added": added_paths,
            "rejected": rejected,
        }

    def _start_include_index(self, video_paths):
        from src.services.agent_index_sync import _catalog_videos
        from src.services.indexing_runtime_status import set_index_prepare_running
        from src.services.search_scope import normalize_scope_path

        _by_id, by_path = _catalog_videos()
        ids = []
        libraries = []
        for raw in video_paths or []:
            hit = by_path.get(normalize_scope_path(str(raw or "")))
            if not hit:
                continue
            video_id, library_path = hit
            if video_id and video_id not in ids:
                ids.append(video_id)
            if library_path and library_path not in libraries:
                libraries.append(library_path)
        if not ids:
            set_index_prepare_running(False)
            self.library_page.lbl_status.setText(self.texts.get("index_updated_empty", ""))
            return
        target = libraries[0] if len(libraries) == 1 else None
        self.start_index_update(
            target_lib=target,
            rebuild_global_assets=False,
            video_ids=ids,
        )

    def start_agent_add_library(self, library_path):
        """Add one visual library, then register and index it. GUI thread. No dialogs."""
        from src.services.indexing_runtime_status import set_index_prepare_running
        from src.services.library_service import add_library
        from src.services.team_mode_service import is_team_client_mode

        if is_team_client_mode():
            return {"accepted": False, "reason": "team_client"}
        if self.is_startup_migration_busy():
            return {"accepted": False, "reason": "migration_busy"}
        if not self.check_runtime_resources(show_dialog=False):
            return {"accepted": False, "reason": "model_unavailable"}
        if (
            self.indexing_controller.is_busy()
            or self.dialogue_index_running()
            or self.remove_library_worker_running()
            or self.remove_selected_videos_worker_running()
        ):
            return {"accepted": False, "reason": "already_running"}

        try:
            result = add_library(library_path)
        except Exception as exc:
            return {"accepted": False, "reason": "failed", "message": str(exc)}
        path = str(result.get("path") or library_path or "").strip()
        if not result.get("added"):
            payload = {
                "accepted": False,
                "reason": str(result.get("reason") or "exists"),
                "library_path": path,
            }
            conflict = str(result.get("conflict_path") or "").strip()
            if conflict:
                payload["conflict_path"] = conflict
            return payload

        set_index_prepare_running(True, path)
        self._begin_library_register_ui()
        started = self.indexing_controller.start_register(
            [path],
            then_index=True,
            index_kwargs={
                "target_lib": path,
                "rebuild_global_assets": False,
                "video_ids": None,
            },
            context={"finish_kind": "library_added"},
        )
        if not started:
            set_index_prepare_running(False)
            self._end_library_register_ui()
            return {"accepted": False, "reason": "already_running", "added": True, "library_path": path}
        return {"accepted": True, "reason": "started", "added": True, "library_path": path}

    def _agent_library_blocked_reason(self):
        from src.services.team_mode_service import is_team_client_mode

        if is_team_client_mode():
            return "team_client"
        if self.is_startup_migration_busy():
            return "migration_busy"
        if (
            self.indexing_controller.is_busy()
            or self.dialogue_index_running()
            or self.remove_library_worker_running()
            or self.remove_selected_videos_worker_running()
        ):
            return "already_running"
        return ""

    def _mark_agent_subtitle_prepare(self, library_path):
        from src.services.indexing_runtime_status import set_index_prepare_running

        self._agent_subtitle_prepare = True
        set_index_prepare_running(True, library_path)

    def _clear_agent_subtitle_prepare(self):
        from src.services.indexing_runtime_status import set_index_prepare_running

        self._agent_subtitle_prepare = False
        if not self.indexing_controller.is_busy():
            set_index_prepare_running(False)

    def start_agent_subtitle_refresh(self, library_paths):
        """Rescan subtitle libraries. Does not extract. GUI thread. No dialogs."""
        from src.services.indexing_runtime_status import set_index_prepare_running

        paths = [str(path or "").strip() for path in (library_paths or []) if str(path or "").strip()]
        blocked = self._agent_library_blocked_reason()
        if blocked:
            return {"accepted": False, "reason": blocked}
        if not paths:
            return {"accepted": False, "reason": "no_libraries"}

        target = paths[0] if len(paths) == 1 else None
        set_index_prepare_running(True, target)
        self._begin_library_register_ui()
        started = self.indexing_controller.start_register(
            paths,
            then_index=False,
            mode="subtitle",
            context={"subtitle_mode": True, "finish_kind": "refresh", "silent": True},
        )
        if not started:
            set_index_prepare_running(False)
            self._end_library_register_ui()
            return {"accepted": False, "reason": "already_running"}
        return {"accepted": True, "reason": "started", "library_paths": paths}

    def start_agent_subtitle_sync(self, library_paths, video_ids=None, video_paths=None):
        """Register subtitle libraries, then extract subtitles that are not already stored."""
        from src.services.dialogue_index_service import ensure_dialogue_asr_ready
        from src.utils import has_ffmpeg

        paths = [str(path or "").strip() for path in (library_paths or []) if str(path or "").strip()]
        blocked = self._agent_library_blocked_reason()
        if blocked:
            return {"accepted": False, "reason": blocked}
        if not has_ffmpeg():
            return {"accepted": False, "reason": "ffmpeg_unavailable"}
        ready, _error = ensure_dialogue_asr_ready(import_engine=False)
        if not ready:
            return {"accepted": False, "reason": "ocr_unavailable"}
        if not paths:
            return {"accepted": False, "reason": "no_libraries"}

        ids = [str(item).strip() for item in (video_ids or []) if str(item or "").strip()] or None
        selected_paths = [str(item).strip() for item in (video_paths or []) if str(item or "").strip()] or None
        target = paths[0] if len(paths) == 1 else None
        if ids is not None or selected_paths is not None:
            self._mark_agent_subtitle_prepare(target)
            reason = self.start_agent_subtitle_extract(
                library_paths=paths,
                video_ids=ids,
                video_paths=selected_paths,
            )
            if reason != "started":
                self._clear_agent_subtitle_prepare()
                return {"accepted": False, "reason": reason, "library_paths": paths}
            payload = {"accepted": True, "reason": "started", "library_paths": paths}
            if ids is not None:
                payload["video_ids"] = ids
            if selected_paths is not None:
                payload["video_paths"] = selected_paths
            return payload
        context = {
            "subtitle_mode": True,
            "finish_kind": "subtitle_sync",
            "silent": True,
            "extract_library_paths": list(paths),
        }
        self._mark_agent_subtitle_prepare(target)
        self._begin_library_register_ui()
        started = self.indexing_controller.start_register(
            paths,
            then_index=False,
            mode="subtitle",
            context=context,
        )
        if not started:
            self._clear_agent_subtitle_prepare()
            self._end_library_register_ui()
            return {"accepted": False, "reason": "already_running"}
        return {"accepted": True, "reason": "started", "library_paths": paths}

    def start_agent_add_subtitle_library(self, library_path):
        """Add one subtitle library, then register and extract it. GUI thread. No dialogs."""
        from src.services.subtitle_library_service import add_subtitle_library

        blocked = self._agent_library_blocked_reason()
        if blocked:
            return {"accepted": False, "reason": blocked}
        try:
            result = add_subtitle_library(library_path)
        except Exception as exc:
            return {"accepted": False, "reason": "failed", "message": str(exc)}
        path = str(result.get("path") or library_path or "").strip()
        if not result.get("added"):
            payload = {
                "accepted": False,
                "reason": str(result.get("reason") or "exists"),
                "library_path": path,
            }
            conflict = str(result.get("conflict_path") or "").strip()
            if conflict:
                payload["conflict_path"] = conflict
            return payload
        started = self.start_agent_subtitle_sync([path])
        started["added"] = True
        started["library_path"] = path
        return started

    def start_agent_include_subtitle_videos(self, plan):
        """Add or refresh the folders behind the user's videos, then extract those videos."""
        from src.services.dialogue_index_service import ensure_dialogue_asr_ready
        from src.services.subtitle_library_service import add_subtitle_library
        from src.utils import has_ffmpeg

        plan = dict(plan or {})
        accepted = [dict(item) for item in (plan.get("accepted_videos") or []) if isinstance(item, dict)]
        rejected = [dict(item) for item in (plan.get("rejected") or []) if isinstance(item, dict)]
        blocked = self._agent_library_blocked_reason()
        if blocked:
            return {"accepted": False, "reason": blocked}
        if not has_ffmpeg():
            return {"accepted": False, "reason": "ffmpeg_unavailable"}
        ready, _error = ensure_dialogue_asr_ready(import_engine=False)
        if not ready:
            return {"accepted": False, "reason": "ocr_unavailable"}

        added_paths = []
        failed_folders = set()
        for folder in list(plan.get("libraries_to_add") or []):
            try:
                result = add_subtitle_library(folder)
            except Exception as exc:
                failed_folders.add(os.path.normcase(os.path.normpath(str(folder))))
                for item in accepted:
                    if os.path.normcase(os.path.normpath(str(item.get("library_path") or ""))) == os.path.normcase(
                        os.path.normpath(str(folder))
                    ):
                        rejected.append(
                            {
                                "video_path": item.get("video_path") or "",
                                "reason": "failed",
                                "message": str(exc),
                            }
                        )
                continue
            folder_key = os.path.normcase(os.path.normpath(str(folder)))
            if result.get("added") or str(result.get("reason") or "") == "exists":
                added_paths.append(str(result.get("path") or folder))
                canonical = str(result.get("path") or folder)
                for item in accepted:
                    if os.path.normcase(os.path.normpath(str(item.get("library_path") or ""))) == folder_key:
                        item["library_path"] = canonical
                continue
            failed_folders.add(folder_key)
            conflict = str(result.get("conflict_path") or "").strip()
            for item in list(accepted):
                if os.path.normcase(os.path.normpath(str(item.get("library_path") or ""))) != folder_key:
                    continue
                row = {"video_path": item.get("video_path") or "", "reason": "library_overlap"}
                if conflict:
                    row["conflict_path"] = conflict
                rejected.append(row)
        if failed_folders:
            accepted = [
                item
                for item in accepted
                if os.path.normcase(os.path.normpath(str(item.get("library_path") or ""))) not in failed_folders
            ]
        video_paths = [str(item.get("video_path") or "") for item in accepted if str(item.get("video_path") or "").strip()]
        if not video_paths:
            return {
                "accepted": False,
                "reason": "rejected",
                "rejected": rejected,
                "video_paths": [],
                "library_paths": [],
                "libraries_added": added_paths,
            }

        register_paths = []
        known_ids = []
        library_paths = []
        for item in accepted:
            library_path = str(item.get("library_path") or "").strip()
            video_id = str(item.get("video_id") or "").strip()
            if item.get("action") in {"refresh", "add"} and library_path and library_path not in register_paths:
                register_paths.append(library_path)
            if video_id:
                known_ids.append(video_id)
            if library_path and library_path not in library_paths:
                library_paths.append(library_path)

        if not register_paths:
            target = library_paths[0] if len(library_paths) == 1 else None
            self._mark_agent_subtitle_prepare(target)
            reason = self.start_agent_subtitle_extract(
                library_paths=library_paths,
                video_ids=known_ids,
                video_paths=video_paths,
            )
            if reason != "started":
                self._clear_agent_subtitle_prepare()
                return {
                    "accepted": False,
                    "reason": reason,
                    "rejected": rejected,
                    "video_paths": video_paths,
                    "library_paths": library_paths,
                }
            return {
                "accepted": True,
                "reason": "started",
                "video_paths": video_paths,
                "video_ids": known_ids,
                "library_paths": library_paths,
                "libraries_added": added_paths,
                "rejected": rejected,
            }

        target = register_paths[0] if len(register_paths) == 1 else None
        self._mark_agent_subtitle_prepare(target)
        self._begin_library_register_ui()
        started = self.indexing_controller.start_register(
            register_paths,
            then_index=False,
            mode="subtitle",
            context={
                "subtitle_mode": True,
                "finish_kind": "subtitle_include",
                "silent": True,
                "extract_library_paths": list(library_paths),
                "extract_video_paths": list(video_paths),
                "extract_video_ids": list(known_ids),
            },
        )
        if not started:
            self._clear_agent_subtitle_prepare()
            self._end_library_register_ui()
            return {"accepted": False, "reason": "already_running", "rejected": rejected}
        return {
            "accepted": True,
            "reason": "started",
            "video_paths": video_paths,
            "library_paths": library_paths,
            "libraries_added": added_paths,
            "rejected": rejected,
        }

    def _begin_library_register_ui(self):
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
        self.library_page.progress_bar.setVisible(True)
        self.library_page.progress_bar.setValue(0)
        self.library_page.lbl_status.setText(
            self.texts.get("library_registering", "正在扫描并登记视频...")
        )

    def _end_library_register_ui(self):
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
        self.library_page.progress_bar.setVisible(False)
        self.refresh_remove_library_button()

    def _update_library_register_progress(self, value, text):
        self.library_page.progress_bar.setValue(int(value))
        raw = str(text or "")
        if raw.startswith("register_library|"):
            parts = raw.split("|")
            if len(parts) >= 3 and parts[1].isdigit() and parts[2].isdigit():
                self.library_page.lbl_status.setText(
                    self.texts.get(
                        "library_registering_progress",
                        "正在登记库 {current}/{total}...",
                    ).format(current=parts[1], total=parts[2])
                )
                return
        self.library_page.lbl_status.setText(
            self.texts.get("library_registering", "正在扫描并登记视频...")
        )

    def _handle_library_register_error(self, message):
        self.library_page.progress_status.set_status_text(
            self.texts.get("library_load_failed", "Failed"),
            tone="warn",
        )

    def _finish_library_register(self, success, payload):
        result = dict(payload or {})
        then_index = bool(result.get("then_index"))
        subtitle_mode = bool(result.get("subtitle_mode")) or str(result.get("mode") or "") == "subtitle"
        finish_kind = str(result.get("finish_kind") or "refresh").strip() or "refresh"
        silent = bool(result.get("silent"))
        agent_extract = finish_kind in {"subtitle_sync", "subtitle_include"}
        include_paths = [
            str(path).strip()
            for path in (result.get("include_video_paths") or [])
            if str(path or "").strip()
        ]
        if not success or (not then_index and not include_paths and not agent_extract):
            from src.services.indexing_runtime_status import set_index_prepare_running

            set_index_prepare_running(False)
            self._agent_subtitle_prepare = False
        if not success:
            self._end_library_register_ui()
            error = str(result.get("error") or "").strip()
            self.show_error_dialog(
                self.texts.get("library_load_failed", "Failed"),
                error or self.texts.get("library_load_failed", "Failed"),
            )
            return
        if then_index:
            # Hand off to the normal index start path (buttons/progress handled there).
            self._end_library_register_ui()
            index_kwargs = dict(result.get("index_kwargs") or {})
            self.start_update_index(**index_kwargs)
            return
        if include_paths:
            self._end_library_register_ui()
            self._start_include_index(include_paths)
            return
        if agent_extract:
            self._end_library_register_ui()
            self.refresh_dialogue_library_table()
            reason = self.start_agent_subtitle_extract(
                library_paths=list(result.get("extract_library_paths") or []),
                video_ids=result.get("extract_video_ids"),
                video_paths=result.get("extract_video_paths"),
            )
            if reason != "started":
                self._clear_agent_subtitle_prepare()
                if reason == "no_targets":
                    self.library_page.lbl_status.setText(
                        self.texts.get(
                            "build_dialogue_index_no_targets",
                            "No ready videos to index.",
                        )
                    )
            return

        self._end_library_register_ui()
        if subtitle_mode:
            self.refresh_dialogue_library_table()
        else:
            self.refresh_library_table()
        if finish_kind == "library_added":
            message = self.texts.get("library_added", "Library added.")
        elif subtitle_mode:
            message = self.texts.get(
                "refresh_dialogue_library_done",
                "已刷新 {libraries} 个字幕库：新登记 {registered} 个视频。",
            ).format(
                libraries=int(result.get("libraries") or 0),
                registered=int(result.get("registered") or 0),
            )
        else:
            message = self.texts.get(
                "refresh_visual_library_done",
                "已刷新 {libraries} 个库：新登记 {registered} 个视频。",
            ).format(
                libraries=int(result.get("libraries") or 0),
                registered=int(result.get("registered") or 0),
            )
        self.library_page.lbl_status.setText(message)
        if silent:
            return
        self.show_info_dialog(
            self.texts.get("success_title", "Success"),
            message,
            kind="success",
        )

    def open_library_folder(self, path):
        from src.services.team_mode_service import is_team_client_mode

        if is_team_client_mode():
            # Shared mode has no directory listing. A folder falls through to the hint.
            if hasattr(self, "_open_team_result_in_browser"):
                self._open_team_result_in_browser(path)
            else:
                self.show_info_dialog(
                    self.texts.get("info_title", self.texts.get("success_title", "Info")),
                    self.texts.get(
                        "library_team_open_remote_hint",
                        "共享库文件在服务机上，用户机无法直接打开本地文件夹。请用搜索结果预览播放。",
                    ),
                    kind="info",
                )
            return
        open_folder_in_explorer(path)

    def select_video_folder(self):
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
        if (
            self.indexing_controller.is_busy()
            or self.dialogue_index_running()
            or self.remove_library_worker_running()
        ):
            self.library_page.lbl_status.setText(self.texts.get("index_already_running", ""))
            return
        path = QFileDialog.getExistingDirectory(self, self.texts["select_folder"])
        if not path:
            return
        subtitle_mode = self._is_subtitle_library_mode()
        try:
            if subtitle_mode:
                result = add_subtitle_library(path)
            else:
                result = add_library(path)
            if result.get("added"):
                lib_path = str(result.get("path") or path or "").strip() or path
                self._begin_library_register_ui()
                started = self.indexing_controller.start_register(
                    [lib_path],
                    mode="subtitle" if subtitle_mode else "visual",
                    context={
                        "finish_kind": "library_added",
                        "subtitle_mode": bool(subtitle_mode),
                    },
                )
                if not started:
                    self._end_library_register_ui()
                    if subtitle_mode:
                        self.refresh_dialogue_library_table()
                    else:
                        self.refresh_library_table()
                    self.library_page.lbl_status.setText(self.texts.get("index_already_running", ""))
            elif result.get("reason") == "overlap":
                message = self.texts["library_overlap"].format(path=result.get("conflict_path", ""))
                self.library_page.progress_status.set_status_text(message, tone="warn")
                self.show_info_dialog(self.texts["warning_title"], message, kind="warning")
            else:
                self.library_page.progress_status.set_status_text(self.texts["library_exists"], tone="warn")
                self.show_info_dialog(self.texts["warning_title"], self.texts["library_exists"], kind="warning")
        except Exception as exc:
            self.show_error_dialog(self.texts["library_add_failed"], exc)

    def remove_selected_libraries(self):
        tree = self._active_library_tree()
        paths = tree.collect_checked_library_paths()
        if not paths:
            self.refresh_remove_library_button()
            return
        self.remove_library_entry(paths)

    def remove_selected_library_videos(self):
        title = self.texts.get("remove_selected_videos", "Remove selected videos")
        if (
            getattr(self, "_remove_library_running", False)
            or self.remove_library_worker_running()
            or getattr(self, "_remove_selected_videos_running", False)
            or self.remove_selected_videos_worker_running()
            or self.indexing_controller.is_busy()
            or self.dialogue_index_running()
        ):
            self.library_page.lbl_status.setText(self.texts.get("index_already_running", ""))
            return
        if self._is_subtitle_library_mode():
            return

        entries = self.library_page.visual_video_tree.collect_checked_entries()
        if not entries:
            self.show_info_dialog(
                title,
                self.texts.get(
                    "remove_selected_videos_empty",
                    "Check one or more videos first.",
                ),
                kind="info",
            )
            self._refresh_remove_selected_videos_button()
            return

        confirm = self.texts.get(
            "remove_selected_videos_confirm",
            "Remove {count} checked videos from the library and clear their CLIP indexes?",
        ).format(count=len(entries))
        if not self.show_confirm_dialog(self.texts.get("confirm_title", "Confirm"), confirm):
            return

        from ui.workers import RemoveSelectedVideosWorker

        self._remove_selected_videos_running = True
        self.library_page.btn_sync_db.setEnabled(False)
        self.library_page.btn_refresh_visual_library.setEnabled(False)
        if hasattr(self.library_page, "btn_fix_missing_vectors"):
            self.library_page.btn_fix_missing_vectors.setEnabled(False)
        self.library_page.btn_add_lib.setEnabled(False)
        self.library_page.btn_remove_lib.setEnabled(False)
        self.apply_cleanup_missing_button_state(bool(getattr(self, "_last_cleanup_missing_available", False)), force_disabled=True)
        self.library_page.btn_remove_selected_videos.setEnabled(False)
        self.library_page.btn_vector_details.setEnabled(False)
        self.library_page.progress_bar.setVisible(True)
        self.library_page.progress_bar.setValue(0)
        self.library_page.lbl_status.setText(
            self.texts.get("remove_selected_videos", "Remove selected videos") + "…"
        )

        worker = RemoveSelectedVideosWorker(entries)
        self.remove_selected_videos_worker = worker
        worker.progress_signal.connect(self._update_remove_selected_videos_progress)
        worker.error_signal.connect(self._handle_remove_selected_videos_error)
        worker.finished_signal.connect(self._finish_remove_selected_videos)
        worker.finished.connect(lambda w=worker: self._cleanup_remove_selected_videos_worker(w))
        worker.start()

    def remove_selected_videos_worker_running(self) -> bool:
        worker = getattr(self, "remove_selected_videos_worker", None)
        return bool(worker is not None and worker.isRunning())

    def _cleanup_remove_selected_videos_worker(self, worker) -> None:
        if getattr(self, "remove_selected_videos_worker", None) is worker:
            self.remove_selected_videos_worker = None

    def _update_remove_selected_videos_progress(self, value, text):
        self.library_page.progress_bar.setValue(int(value))
        raw = str(text or "")
        if raw.startswith("remove_videos|"):
            parts = raw.split("|")
            if len(parts) >= 4 and parts[1].isdigit() and parts[2].isdigit():
                self.library_page.lbl_status.setText(
                    self.texts.get(
                        "remove_selected_videos_progress",
                        "Removing selected videos… {current}/{total}",
                    ).format(current=parts[1], total=parts[2])
                )
                return
        if raw:
            self.library_page.lbl_status.setText(raw)

    def _handle_remove_selected_videos_error(self, message):
        self.show_error_dialog(
            self.texts.get("remove_selected_videos_failed", "Failed to remove selected videos"),
            message,
        )

    def _finish_remove_selected_videos(self, success, result):
        try:
            self.library_page.progress_bar.setVisible(False)
            self.library_page.progress_bar.setValue(0)
            self.library_page.btn_sync_db.setEnabled(True)
            self.library_page.btn_refresh_visual_library.setEnabled(True)
            self.library_page.btn_add_lib.setEnabled(True)
            self.refresh_cleanup_missing_button_state(probe=True)
            self.refresh_fix_missing_vectors_button()
            self.library_page.btn_vector_details.setEnabled(True)
            payload = result if isinstance(result, dict) else {}
            if success:
                self.library_page.lbl_status.setText(
                    self.texts.get(
                        "remove_selected_videos_done",
                        "Removed {removed} video row(s); cleared {deleted} index payload(s), kept {shared} shared.",
                    ).format(
                        removed=int(payload.get("removed_count") or 0),
                        deleted=int(payload.get("deleted_payload_count") or 0),
                        shared=int(payload.get("kept_shared_count") or 0),
                    )
                )
                self.refresh_library_table()
                if hasattr(self, "invalidate_search_scope_entries_cache"):
                    self.invalidate_search_scope_entries_cache()
                if hasattr(self, "_refresh_search_scope_ui"):
                    try:
                        self._refresh_search_scope_ui(force_entries=True)
                    except Exception as exc:
                        from src.app.logging_utils import note_swallowed

                        note_swallowed(exc, "ui/windows/gui_library.py:974")
                        pass
            else:
                self.library_page.progress_status.set_status_text(
                    self.texts.get("remove_selected_videos_failed", "Failed to remove selected videos"),
                    tone="warn",
                )
        finally:
            self._remove_selected_videos_running = False
            self.refresh_remove_library_button()
            self._refresh_team_client_library_chrome()

    def remove_library_entry(self, path):
        if getattr(self, "_remove_library_running", False) or self.remove_library_worker_running():
            self.library_page.lbl_status.setText(self.texts.get("index_already_running", ""))
            return
        if (
            self.indexing_controller.is_busy()
            or self.dialogue_index_running()
        ):
            self.library_page.lbl_status.setText(self.texts.get("index_already_running", ""))
            return
        if isinstance(path, (list, tuple, set)):
            paths = [str(p or "").strip() for p in path if str(p or "").strip()]
        else:
            paths = [str(path or "").strip()] if str(path or "").strip() else []
        if not paths:
            return
        subtitle_mode = self._is_subtitle_library_mode()
        if subtitle_mode:
            single_key = "remove_subtitle_library_confirm"
            multi_key = "remove_subtitle_libraries_confirm"
            single_default = "Remove this subtitle library and its OCR data?\n{path}"
            multi_default = (
                "Remove {count} selected subtitle libraries and their OCR data?\n\n{paths}"
            )
        else:
            single_key = "remove_visual_library_confirm"
            multi_key = "remove_visual_libraries_confirm"
            single_default = (
                "Remove this visual library and its CLIP index from the current model?\n{path}"
            )
            multi_default = (
                "Remove {count} selected visual libraries and their CLIP indexes "
                "from the current model?\n\n{paths}"
            )
        if len(paths) == 1:
            confirm = self.texts.get(single_key, single_default).format(path=paths[0])
        else:
            confirm = self.texts.get(multi_key, multi_default).format(
                count=len(paths), paths="\n".join(paths)
            )
        if not self.show_confirm_dialog(self.texts["confirm_title"], confirm):
            return

        from ui.workers import RemoveLibraryWorker

        self._remove_library_running = True
        self._remove_library_mode = "subtitle" if subtitle_mode else "visual"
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
        self.library_page.progress_bar.setVisible(True)
        self.library_page.progress_bar.setValue(0)
        self.library_page.lbl_status.setText(
            self.texts.get("library_removing", "Removing library...")
        )

        worker = RemoveLibraryWorker(
            paths,
            mode="subtitle" if subtitle_mode else "visual",
        )
        self.remove_library_worker = worker
        worker.progress_signal.connect(self._update_remove_library_progress)
        worker.error_signal.connect(self._handle_remove_library_error)
        worker.finished_signal.connect(self._finish_remove_library)
        worker.finished.connect(lambda w=worker: self._cleanup_remove_library_worker(w))
        worker.start()

    def remove_library_worker_running(self) -> bool:
        worker = getattr(self, "remove_library_worker", None)
        return bool(worker is not None and worker.isRunning())

    def _cleanup_remove_library_worker(self, worker) -> None:
        if getattr(self, "remove_library_worker", None) is worker:
            self.remove_library_worker = None
        try:
            worker.deleteLater()
        except Exception as exc:
            from src.app.logging_utils import note_swallowed

            note_swallowed(exc, "ui/windows/gui_library.py:1073")
            pass

    def _update_remove_library_progress(self, value, text):
        self.library_page.progress_bar.setValue(int(value))
        raw = str(text or "")
        if raw.startswith("remove_library|"):
            parts = raw.split("|")
            if len(parts) >= 3 and parts[1].isdigit() and parts[2].isdigit():
                self.library_page.lbl_status.setText(
                    self.texts.get(
                        "library_removing_progress",
                        "Removing library {current}/{total}...",
                    ).format(current=parts[1], total=parts[2])
                )
                return
            stage = parts[1] if len(parts) > 1 else ""
            if stage == "compact":
                self.library_page.lbl_status.setText(
                    self.texts.get("library_removing_compact", "Compacting index storage...")
                )
                return
            if stage == "transcripts":
                self.library_page.lbl_status.setText(
                    self.texts.get("library_removing_transcripts", "Cleaning subtitle data...")
                )
                return
        self.library_page.lbl_status.setText(
            self.texts.get("library_removing", "Removing library...")
        )

    def _handle_remove_library_error(self, message):
        self.show_error_dialog(self.texts["library_remove_failed"], message)

    def _finish_remove_library(self, success):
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
            self.library_page.progress_bar.setVisible(False)
            if success:
                # Defer tree rebuilds so the finished signal returns quickly.
                from PySide6.QtCore import QTimer

                mode = str(getattr(self, "_remove_library_mode", "visual") or "visual")
                if mode == "subtitle":
                    QTimer.singleShot(0, self.refresh_dialogue_library_table)
                else:
                    QTimer.singleShot(0, self.refresh_library_table)
                status_text = self.texts["library_removed"]
                self.library_page.lbl_status.setText(status_text)
                self.show_info_dialog(self.texts["success_title"], status_text, kind="success")
            else:
                self.library_page.progress_status.set_status_text(
                    self.texts["library_remove_failed"],
                    tone="warn",
                )
        finally:
            self._remove_library_running = False
            self._remove_library_mode = ""
            self.refresh_remove_library_button()
            self.refresh_fix_missing_vectors_button()

    def load_subtitle_sample_interval(self):
        from src.app.config import DEFAULT_CONFIG

        try:
            config = load_config()
            value = float(
                config.get(
                    "subtitle_sample_interval_sec",
                    DEFAULT_CONFIG["subtitle_sample_interval_sec"],
                )
            )
        except Exception:
            value = float(DEFAULT_CONFIG["subtitle_sample_interval_sec"])
        value = max(0.1, min(6.0, value))
        spin = self.library_page.input_subtitle_sample_interval
        spin.blockSignals(True)
        spin.setValue(value)
        spin.blockSignals(False)

    def read_subtitle_sample_interval(self) -> float:
        from src.app.config import save_config

        spin = self.library_page.input_subtitle_sample_interval
        value = max(0.1, min(6.0, float(spin.value())))
        spin.blockSignals(True)
        spin.setValue(value)
        spin.blockSignals(False)
        try:
            config = load_config()
            previous = config.get("subtitle_sample_interval_sec")
            if previous is None or abs(float(previous) - value) > 1e-6:
                config["subtitle_sample_interval_sec"] = value
                save_config(config)
        except Exception as exc:
            from src.app.logging_utils import note_swallowed

            note_swallowed(exc, "ui/windows/gui_library.py:1345")
            pass
        return value

    def _on_subtitle_sample_interval_changed(self, _value=None):
        self.read_subtitle_sample_interval()

    def load_subtitle_sample_strategy(self):
        from src.app.config import DEFAULT_CONFIG
        from src.services.subtitle_sample_strategy import (
            SUBTITLE_SAMPLE_STRATEGY_TIMELINE,
            SUBTITLE_SAMPLE_STRATEGY_VAD,
            normalize_subtitle_sample_strategy,
        )

        try:
            config = load_config()
            value = normalize_subtitle_sample_strategy(
                config.get(
                    "subtitle_sample_strategy",
                    DEFAULT_CONFIG.get("subtitle_sample_strategy", SUBTITLE_SAMPLE_STRATEGY_TIMELINE),
                )
            )
        except Exception:
            value = SUBTITLE_SAMPLE_STRATEGY_TIMELINE
        combo = self.library_page.input_subtitle_sample_strategy
        combo.blockSignals(True)
        combo.clear()
        combo.addItem(
            self.texts.get("subtitle_sample_strategy_timeline", "Timeline probe"),
            SUBTITLE_SAMPLE_STRATEGY_TIMELINE,
        )
        combo.addItem(
            self.texts.get("subtitle_sample_strategy_vad", "VAD fast"),
            SUBTITLE_SAMPLE_STRATEGY_VAD,
        )
        index = combo.findData(value)
        combo.setCurrentIndex(0 if index < 0 else index)
        combo.blockSignals(False)

    def read_subtitle_sample_strategy(self) -> str:
        from src.app.config import save_config
        from src.services.subtitle_sample_strategy import (
            SUBTITLE_SAMPLE_STRATEGY_TIMELINE,
            normalize_subtitle_sample_strategy,
        )

        combo = self.library_page.input_subtitle_sample_strategy
        value = normalize_subtitle_sample_strategy(combo.currentData() or SUBTITLE_SAMPLE_STRATEGY_TIMELINE)
        try:
            config = load_config()
            previous = normalize_subtitle_sample_strategy(config.get("subtitle_sample_strategy"))
            if previous != value:
                config["subtitle_sample_strategy"] = value
                save_config(config)
        except Exception as exc:
            from src.app.logging_utils import note_swallowed

            note_swallowed(exc, "ui/windows/gui_library.py:1400")
            pass
        return value

    def _on_subtitle_sample_strategy_changed(self, _value=None):
        self.read_subtitle_sample_strategy()

    def _subtitle_strategy_label(self, strategy: str | None = None) -> str:
        from src.services.subtitle_sample_strategy import (
            SUBTITLE_SAMPLE_STRATEGY_VAD,
            normalize_subtitle_sample_strategy,
        )

        value = normalize_subtitle_sample_strategy(strategy or self.read_subtitle_sample_strategy())
        if value == SUBTITLE_SAMPLE_STRATEGY_VAD:
            return self.texts.get("subtitle_sample_strategy_vad", "VAD fast")
        return self.texts.get("subtitle_sample_strategy_timeline", "Timeline probe")

    def load_subtitle_ocr_batch(self):
        from src.app.config import DEFAULT_CONFIG

        try:
            config = load_config()
            value = int(
                config.get(
                    "subtitle_ocr_batch_size",
                    DEFAULT_CONFIG["subtitle_ocr_batch_size"],
                )
            )
        except Exception:
            value = int(DEFAULT_CONFIG["subtitle_ocr_batch_size"])
        value = max(1, min(6, value))
        spin = self.library_page.input_subtitle_ocr_batch
        spin.blockSignals(True)
        spin.setValue(value)
        spin.blockSignals(False)

    def read_subtitle_ocr_batch(self) -> int:
        from src.app.config import save_config

        spin = self.library_page.input_subtitle_ocr_batch
        value = max(1, min(6, int(spin.value())))
        spin.blockSignals(True)
        spin.setValue(value)
        spin.blockSignals(False)
        try:
            config = load_config()
            previous = config.get("subtitle_ocr_batch_size")
            if previous is None or int(previous) != value:
                config["subtitle_ocr_batch_size"] = value
                save_config(config)
        except Exception as exc:
            from src.app.logging_utils import note_swallowed

            note_swallowed(exc, "ui/windows/gui_library.py:1451")
            pass
        return value

    def _on_subtitle_ocr_batch_changed(self, _value=None):
        self.read_subtitle_ocr_batch()

    def _on_library_tab_changed(self, index: int):
        self._refresh_library_action_hints()
        self.refresh_remove_library_button()
        if int(index) == 1:
            self.refresh_dialogue_library_table()

    def refresh_dialogue_library_table(self):
        from src.services.team_mode_service import is_team_client_mode

        if is_team_client_mode():
            self._refresh_team_library_tables_async()
            return

        try:
            from src.services.subtitle_library_service import prune_missing_subtitle_sources

            try:
                # Never auto-delete OCR here. Offline/removable drives must not wipe transcripts.
                prune_missing_subtitle_sources(clear_orphan_transcripts=False)
            except Exception as exc:
                from src.app.logging_utils import note_swallowed

                note_swallowed(exc, "ui/windows/gui_library.py:1474")
                pass
            self._ensure_library_tree_hooks()
            open_text = self.texts.get("open_folder", self.texts.get("open", "Open"))
            empty_text = self.texts.get(
                "dialogue_library_empty",
                "No subtitles yet. Add a video library, then Extract subtitles.",
            )
            status_template = self.texts.get("library_extract_status", "{ready}/{total} extracted")
            tree = self.library_page.subtitle_video_tree
            tree.set_libraries_remote(False)
            tree.set_action_texts(
                open_text=open_text,
                empty_text=empty_text,
                status_template=status_template,
                offline_status_text=self.texts.get(
                    "library_path_missing_status",
                    "Path missing",
                ),
                shared_status_template=self.texts.get(
                    "library_team_shared_status", "Shared · {ready}/{total}"
                ),
                header_video=self.texts.get(
                    "library_col_video", self.texts.get("search_scope_video_col", "Video")
                ),
                header_count=self.texts.get("library_col_count", "Count"),
                header_status=self.texts.get("library_col_status", "Status"),
                header_action=self.texts.get("library_col_action", "Action"),
                **list_find_text_kwargs(self.texts),
            )
            entries, library_paths = self._build_subtitle_tree_entries(register=False)
            tree.refresh_from_entries(entries, library_paths=library_paths)
            self._refresh_team_client_library_chrome()
            self.refresh_remove_library_button()
            if hasattr(self, "invalidate_dialogue_search_scope_entries_cache"):
                self.invalidate_dialogue_search_scope_entries_cache()
            if hasattr(self, "_refresh_search_scope_ui") and hasattr(self, "_search_scope_is_dialogue"):
                try:
                    if self._search_scope_is_dialogue():
                        self._refresh_search_scope_ui(force_entries=True)
                except Exception as exc:
                    from src.app.logging_utils import note_swallowed

                    note_swallowed(exc, "ui/windows/gui_library.py:1512")
                    pass
        except Exception as exc:
            if is_team_client_mode():
                try:
                    self.library_page.subtitle_video_tree.refresh_from_entries([], library_paths=[])
                    self._refresh_team_client_library_chrome()
                except Exception as exc:
                    from src.app.logging_utils import note_swallowed

                    note_swallowed(exc, "ui/windows/gui_library.py:1519")
                    pass
            self.show_error_dialog(self.texts.get("library_load_failed", "Library load failed"), exc)

    def import_subtitle_srt(self):
        from PySide6.QtWidgets import QFileDialog

        from src.services.subtitle_srt_import import (
            apply_subtitle_srt_import,
            plan_subtitle_srt_import,
        )

        title = self.texts.get("import_subtitle_srt_title", "Import subtitles")
        if (
            self.indexing_controller.is_busy()
            or self.dialogue_index_running()
            or self.remove_library_worker_running()
        ):
            self.show_info_dialog(
                title,
                self.texts.get("index_already_running", ""),
                kind="info",
            )
            return

        paths, _selected = QFileDialog.getOpenFileNames(
            self,
            title,
            "",
            self.texts.get("import_subtitle_srt_filter", "SRT (*.srt)"),
        )
        if not paths:
            return

        try:
            plan = plan_subtitle_srt_import(paths)
        except Exception as exc:
            self.show_error_dialog(
                self.texts.get("import_subtitle_srt_failed", "Subtitle import failed"),
                exc,
            )
            return

        matches = list(plan.get("matches") or [])
        unmatched = list(plan.get("unmatched") or [])
        skipped = list(plan.get("skipped") or [])
        if not matches:
            self.show_info_dialog(
                title,
                self._subtitle_srt_import_message(
                    self.texts.get(
                        "import_subtitle_srt_no_match",
                        "No SRT matched a video in the library.",
                    ),
                    unmatched,
                    skipped,
                ),
                kind="info",
            )
            return

        segments = sum(int(item.get("segment_count") or 0) for item in matches)
        replaced = sum(1 for item in matches if item.get("replaces"))
        confirm = self.texts.get(
            "import_subtitle_srt_confirm",
            "Write {count} SRT file(s)?",
        ).format(
            count=len(matches),
            segments=segments,
            replaced=replaced,
            unmatched=len(unmatched),
            skipped=len(skipped),
        )
        if not self.show_confirm_dialog(self.texts.get("confirm_title", "Confirm"), confirm):
            return

        try:
            applied = apply_subtitle_srt_import(matches)
        except Exception as exc:
            self.show_error_dialog(
                self.texts.get("import_subtitle_srt_failed", "Subtitle import failed"),
                exc,
            )
            return

        if int(applied.get("imported") or 0) <= 0:
            detail = "; ".join(applied.get("errors") or []) or self.texts.get(
                "import_subtitle_srt_failed",
                "Subtitle import failed",
            )
            self.show_error_dialog(
                self.texts.get("import_subtitle_srt_failed", "Subtitle import failed"),
                detail,
            )
            return

        done = self.texts.get(
            "import_subtitle_srt_done",
            "Wrote {count} video(s), {segments} cues.",
        ).format(
            count=int(applied.get("imported") or 0),
            segments=int(applied.get("segments") or 0),
        )
        message = self._subtitle_srt_import_message(done, unmatched, skipped)
        errors = list(applied.get("errors") or [])
        if errors:
            message = message + "\n" + "\n".join(errors[:8])
        self.show_info_dialog(
            self.texts.get("success_title", "Success"),
            message,
            kind="success",
        )
        self.library_page.lbl_status.setText(done)
        self.refresh_dialogue_library_table()

    def _subtitle_srt_import_message(self, lead: str, unmatched: list, skipped: list) -> str:
        lines = [str(lead or "").strip()]
        if unmatched:
            lines.append(
                self.texts.get(
                    "import_subtitle_srt_unmatched",
                    "Unmatched ({count}):\n{names}",
                ).format(count=len(unmatched), names=self._subtitle_srt_names(unmatched))
            )
        if skipped:
            lines.append(
                self.texts.get(
                    "import_subtitle_srt_skipped",
                    "Skipped ({count}):\n{names}",
                ).format(
                    count=len(skipped),
                    names=self._subtitle_srt_names(
                        skipped,
                        path_key="srt_path",
                        reason_key="reason",
                    ),
                )
            )
        return "\n".join(line for line in lines if line)

    def _subtitle_srt_names(self, items, *, path_key: str = "", reason_key: str = "", limit: int = 8) -> str:
        import os

        names: list[str] = []
        for item in list(items or [])[:limit]:
            if isinstance(item, str):
                label = os.path.basename(item)
                reason = ""
            else:
                label = os.path.basename(str(item.get(path_key or "srt_path") or ""))
                reason = str(item.get(reason_key) or "").strip() if reason_key else ""
            if reason:
                reason_text = self.texts.get(f"import_subtitle_srt_reason_{reason}", reason)
                label = f"{label} ({reason_text})"
            if label:
                names.append(label)
        extra = len(list(items or [])) - len(names)
        text = "\n".join(names)
        if extra > 0:
            text = f"{text}\n+{extra}" if text else f"+{extra}"
        return text

    def export_dialogue_library(self):
        from PySide6.QtWidgets import QFileDialog, QInputDialog

        from src.services.dialogue_export_service import export_dialogue_transcripts
        from src.storage.dialogue_transcript_store import list_dialogue_transcript_summaries

        title = self.texts.get("export_dialogue_library_title", "Export dialogue")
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

        # Metadata only — do not parse full segment payloads for the empty check.
        if not list_dialogue_transcript_summaries(video_ids=selected_ids):
            self.show_info_dialog(
                title,
                self.texts.get("export_dialogue_library_empty", "No shared dialogue to export."),
                kind="info",
            )
            return

        format_labels = [
            self.texts.get("export_dialogue_format_srt", "SRT (.srt)"),
            self.texts.get("export_dialogue_format_txt", "TXT (.txt)"),
            self.texts.get("export_dialogue_format_json", "JSON (.json)"),
        ]
        format_keys = ["srt", "txt", "json"]
        chosen, ok = QInputDialog.getItem(
            self,
            title,
            self.texts.get("export_dialogue_library_pick_format", "Choose export format"),
            format_labels,
            0,
            False,
        )
        if not ok:
            return
        try:
            fmt = format_keys[format_labels.index(chosen)]
        except ValueError:
            fmt = "srt"

        out_dir = QFileDialog.getExistingDirectory(
            self,
            self.texts.get("export_dialogue_library_pick_dir", "Choose export folder"),
        )
        if not out_dir:
            return

        result = export_dialogue_transcripts(
            out_dir,
            format=fmt,
            video_ids=selected_ids,
        )
        if not result.get("ok") and int(result.get("exported") or 0) <= 0:
            self.show_error_dialog(
                self.texts.get("export_dialogue_library_failed", "Dialogue export failed"),
                str(result.get("error") or "export failed"),
            )
            return
        self.show_info_dialog(
            self.texts.get("success_title", "Success"),
            self.texts.get(
                "export_dialogue_library_done",
                "Exported {count} file(s) to:\n{path}",
            ).format(count=int(result.get("exported") or 0), path=result.get("output_dir") or out_dir),
            kind="success",
        )
        self.library_page.lbl_status.setText(
            self.texts.get(
                "export_dialogue_library_done",
                "Exported {count} file(s).",
            ).format(count=int(result.get("exported") or 0), path=result.get("output_dir") or out_dir)
        )

    def _wire_library_page(self):
        """Connect the library and dialogue index controls."""
        self.library_page.btn_add_lib.clicked.connect(self.select_video_folder)
        self.library_page.btn_remove_lib.clicked.connect(self.remove_selected_libraries)
        self.dialogue_page.btn_add_lib.clicked.connect(self.select_video_folder)
        self.dialogue_page.btn_remove_lib.clicked.connect(self.remove_selected_libraries)
        self.library_page.btn_remove_selected_videos.clicked.connect(
            self.remove_selected_library_videos
        )
        self.library_page.btn_sync_db.clicked.connect(
            lambda: self.start_update_index(checked_only=True)
        )
        self.library_page.btn_refresh_visual_library.clicked.connect(
            self.refresh_selected_visual_libraries
        )
        self.library_page.btn_build_dialogue_index.clicked.connect(self.start_dialogue_index)
        self.library_page.btn_reembed_dialogue.clicked.connect(self.start_dialogue_reembed)
        self.library_page.btn_clear_dialogue.clicked.connect(self.clear_selected_dialogue_transcripts)
        self.library_page.btn_refresh_dialogue_library.clicked.connect(
            self.refresh_selected_subtitle_libraries
        )
        self.library_page.btn_import_subtitle_srt.clicked.connect(self.import_subtitle_srt)
        self.library_page.btn_export_dialogue.clicked.connect(self.export_dialogue_library)
        self.library_page.input_subtitle_sample_interval.editingFinished.connect(
            self._on_subtitle_sample_interval_changed
        )
        self.library_page.input_subtitle_sample_strategy.currentIndexChanged.connect(
            self._on_subtitle_sample_strategy_changed
        )
        self.library_page.input_subtitle_ocr_batch.editingFinished.connect(
            self._on_subtitle_ocr_batch_changed
        )
        self.library_page.input_subtitle_ocr_batch.valueChanged.connect(
            self._on_subtitle_ocr_batch_changed
        )
        self.library_page.btn_stop_dialogue_index.clicked.connect(self.stop_update_index)
        self.library_page.btn_stop_index.clicked.connect(self.stop_update_index)
        self.library_page.btn_index_issues.clicked.connect(self.show_last_index_issue_details)
        self.library_page.btn_fix_missing_vectors.clicked.connect(self.start_fix_missing_vectors)
        self.library_page.btn_cleanup_missing.clicked.connect(self.cleanup_missing_library_vectors)
        self.library_page.btn_vector_details.clicked.connect(self.show_local_vector_details)
        self.library_page.btn_debug_gpu_oom.clicked.connect(self.start_debug_gpu_oom)
        self.library_page.btn_debug_system_oom.clicked.connect(self.start_debug_system_oom)

