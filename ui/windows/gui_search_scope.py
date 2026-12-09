"""Local search scope UI (per-video selection).

Visual / compose / image tabs use the CLIP library registry.
Dialogue (subtitle) tab uses the global subtitle library registry.
Tags tab uses videos present in the VLM tag projection index.
"""

from __future__ import annotations

import os

from src.services.library_service import list_local_vector_details, needs_search_index_schema_upgrade
from src.services.search_scope import list_ready_video_paths_for_libraries, normalize_scope_path
from src.services.subtitle_library_service import list_subtitle_search_scope_entries
from src.storage.config_store import (
    get_dialogue_search_scope_library_paths,
    get_dialogue_search_scope_mode,
    get_dialogue_search_scope_video_paths,
    get_search_scope_library_paths,
    get_search_scope_mode,
    get_search_scope_video_paths,
    save_dialogue_search_scope,
    save_search_scope,
)
from ui.dialogs.search_scope_editor import SearchScopeEditorDialog


class SearchScopeGuiMixin:
    """Per-video search scope. Mixed into ``ui.windows.search.SearchGuiMixin``."""

    def _init_search_scope_state(self) -> None:
        self._search_scope_mode = get_search_scope_mode()
        self._search_scope_video_paths = get_search_scope_video_paths()
        self._dialogue_search_scope_mode = get_dialogue_search_scope_mode()
        self._dialogue_search_scope_video_paths = get_dialogue_search_scope_video_paths()
        # Tags scope is session-local (projection set changes with「同步到搜索」).
        self._tag_search_scope_mode = "all"
        self._tag_search_scope_video_paths: list[str] = []
        self._search_scope_entries_cache: list = []
        self._dialogue_search_scope_entries_cache: list = []
        self._tag_search_scope_entries_cache: list = []
        self._search_scope_entries_dirty = True
        self._dialogue_search_scope_entries_dirty = True
        self._tag_search_scope_entries_dirty = True

    def _search_scope_kind(self) -> str:
        active = ""
        if hasattr(self, "_search_active_tab"):
            try:
                active = str(self._search_active_tab() or "")
            except Exception as exc:
                from src.app.logging_utils import note_swallowed

                note_swallowed(exc, "ui/windows/gui_search_scope.py:49")
                active = ""
        if active == getattr(self, "SEARCH_TAB_DIALOGUE", "dialogue"):
            return "dialogue"
        if active == getattr(self, "SEARCH_TAB_TAGS", "tags"):
            return "tags"
        return "visual"

    def _search_scope_is_dialogue(self) -> bool:
        return self._search_scope_kind() == "dialogue"

    def _search_scope_is_tags(self) -> bool:
        return self._search_scope_kind() == "tags"

    def _search_scope_entries_cache_for_kind(self) -> list:
        kind = self._search_scope_kind()
        if kind == "dialogue":
            return list(getattr(self, "_dialogue_search_scope_entries_cache", []) or [])
        if kind == "tags":
            return list(getattr(self, "_tag_search_scope_entries_cache", []) or [])
        return list(getattr(self, "_search_scope_entries_cache", []) or [])

    def _search_scope_ready_count(self) -> int:
        cache = self._search_scope_entries_cache_for_kind()
        if self._search_scope_is_tags():
            # Tag projection rows are searchable even when the media file is offline.
            return sum(
                1
                for ent in cache
                if str(ent.get("asset_state", "")).strip().lower() == "ready"
            )
        return sum(
            1
            for ent in cache
            if str(ent.get("asset_state", "")).strip().lower() == "ready"
            and bool(ent.get("source_exists", True))
        )

    def _search_scope_picker_available(self) -> bool:
        from src.services.team_mode_service import is_team_client_mode

        if self._search_scope_is_dialogue() or self._search_scope_is_tags():
            return self._search_scope_ready_count() >= 2
        if not is_team_client_mode() and needs_search_index_schema_upgrade():
            return False
        return self._search_scope_ready_count() >= 2

    def _refresh_search_scope_entries(self, *, force: bool = False) -> None:
        from src.services.team_mode_service import is_team_client_mode

        if self._search_scope_is_dialogue():
            if is_team_client_mode():
                try:
                    from src.app.config import load_config
                    from src.services.team_client_search import list_team_client_subtitle_scope_entries

                    cfg = load_config()
                    self._dialogue_search_scope_entries_cache = list_team_client_subtitle_scope_entries(
                        str(cfg.get("team_server_url") or ""),
                        api_port_default=int(cfg.get("team_api_port", 8765) or 8765),
                    )
                    self._dialogue_search_scope_entries_dirty = False
                except Exception as exc:
                    from src.app.logging_utils import note_swallowed

                    note_swallowed(exc, "ui/windows/gui_search_scope.py:team_dialogue_scope")
                    self._dialogue_search_scope_entries_cache = []
                    self._dialogue_search_scope_entries_dirty = True
                return
            if (
                not force
                and not getattr(self, "_dialogue_search_scope_entries_dirty", True)
                and self._dialogue_search_scope_entries_cache
            ):
                return
            try:
                self._dialogue_search_scope_entries_cache = list_subtitle_search_scope_entries()
                self._dialogue_search_scope_entries_dirty = False
            except Exception as exc:
                from src.app.logging_utils import note_swallowed

                note_swallowed(exc, "ui/windows/gui_search_scope.py:local_dialogue_scope")
                self._dialogue_search_scope_entries_cache = []
                self._dialogue_search_scope_entries_dirty = True
            return

        if self._search_scope_is_tags():
            if (
                not force
                and not getattr(self, "_tag_search_scope_entries_dirty", True)
                and self._tag_search_scope_entries_cache
            ):
                return
            try:
                from src.storage.evidence_tags_store import list_tag_search_scope_entries

                self._tag_search_scope_entries_cache = list_tag_search_scope_entries()
                self._tag_search_scope_entries_dirty = False
            except Exception as exc:
                from src.app.logging_utils import note_swallowed

                note_swallowed(exc, "ui/windows/gui_search_scope.py:tag_scope")
                self._tag_search_scope_entries_cache = []
                self._tag_search_scope_entries_dirty = True
            return

        if not force and not getattr(self, "_search_scope_entries_dirty", True) and self._search_scope_entries_cache:
            return
        try:
            if is_team_client_mode():
                from src.app.config import load_config
                from src.services.team_client_search import list_team_client_scope_entries

                cfg = load_config()
                self._search_scope_entries_cache = list_team_client_scope_entries(
                    str(cfg.get("team_server_url") or ""),
                    api_port_default=int(cfg.get("team_api_port", 8765) or 8765),
                )
            else:
                detail = list_local_vector_details(validate_contents=False, include_storage_stats=False)
                self._search_scope_entries_cache = list(detail.get("entries", []))
            self._search_scope_entries_dirty = False
        except Exception as exc:
            from src.app.logging_utils import note_swallowed

            note_swallowed(exc, "ui/windows/gui_search_scope.py:visual_scope")
            self._search_scope_entries_cache = []
            self._search_scope_entries_dirty = True

    def invalidate_search_scope_entries_cache(self) -> None:
        self._search_scope_entries_dirty = True

    def seed_visual_search_scope_entries(self, entries) -> bool:
        """Reuse library-list rows for visual scope (skip another Lance details scan)."""
        from src.services.team_mode_service import is_team_client_mode

        if self._search_scope_is_dialogue() or self._search_scope_is_tags():
            return False
        if is_team_client_mode():
            return False
        rows: list[dict] = []
        for entry in entries or []:
            if not isinstance(entry, dict):
                continue
            video_id = str(entry.get("video_id") or "").strip()
            if not video_id:
                continue
            rows.append(
                {
                    "video_id": video_id,
                    "video_path": entry.get("video_path"),
                    "library_path": entry.get("library_path"),
                    "video_rel_path": entry.get("video_rel_path"),
                    "asset_state": entry.get("asset_state"),
                    "source_exists": entry.get("source_exists"),
                }
            )
        self._search_scope_entries_cache = rows
        self._search_scope_entries_dirty = False
        return True

    def invalidate_dialogue_search_scope_entries_cache(self) -> None:
        self._dialogue_search_scope_entries_dirty = True

    def invalidate_tag_search_scope_entries_cache(self) -> None:
        self._tag_search_scope_entries_dirty = True

    def _active_scope_mode(self) -> str:
        kind = self._search_scope_kind()
        if kind == "dialogue":
            return str(getattr(self, "_dialogue_search_scope_mode", "all") or "all")
        if kind == "tags":
            return str(getattr(self, "_tag_search_scope_mode", "all") or "all")
        return str(getattr(self, "_search_scope_mode", "all") or "all")

    def _active_scope_video_paths(self) -> list[str]:
        kind = self._search_scope_kind()
        if kind == "dialogue":
            return list(getattr(self, "_dialogue_search_scope_video_paths", []) or [])
        if kind == "tags":
            return list(getattr(self, "_tag_search_scope_video_paths", []) or [])
        return list(getattr(self, "_search_scope_video_paths", []) or [])

    def _set_active_scope(self, mode: str, video_paths: list[str]) -> None:
        normalized_mode = "selected" if str(mode or "").strip().lower() == "selected" else "all"
        paths = [normalize_scope_path(path) for path in (video_paths or []) if str(path or "").strip()]
        kind = self._search_scope_kind()
        if kind == "dialogue":
            self._dialogue_search_scope_mode = normalized_mode
            self._dialogue_search_scope_video_paths = paths
            save_dialogue_search_scope(normalized_mode, video_paths=paths)
            self._dialogue_search_scope_mode = get_dialogue_search_scope_mode()
            self._dialogue_search_scope_video_paths = get_dialogue_search_scope_video_paths()
        elif kind == "tags":
            self._tag_search_scope_mode = normalized_mode
            self._tag_search_scope_video_paths = paths
        else:
            self._search_scope_mode = normalized_mode
            self._search_scope_video_paths = paths
            save_search_scope(normalized_mode, video_paths=paths)
            self._search_scope_mode = get_search_scope_mode()
            self._search_scope_video_paths = get_search_scope_video_paths()
        controller = getattr(self, "search_controller", None)
        if controller is not None and hasattr(controller, "_sync_condition_bar"):
            controller._sync_condition_bar()

    def _known_scope_paths(self, cache: list) -> set[str]:
        known_paths: set[str] = set()
        for ent in cache:
            if str(ent.get("asset_state", "")).strip().lower() != "ready":
                continue
            video_path = normalize_scope_path(str(ent.get("video_path", "") or "").strip())
            if video_path:
                known_paths.add(video_path)
            lib_path = str(ent.get("library_path", "") or "").strip()
            rel_path = str(ent.get("video_rel_path", "") or "").strip()
            if lib_path and rel_path:
                known_paths.add(normalize_scope_path(os.path.join(lib_path, rel_path)))
        return known_paths

    def _refresh_search_scope_ui(self, *, force_entries: bool = False) -> None:
        if not hasattr(self, "search_page"):
            return
        self._refresh_search_scope_entries(force=force_entries)
        show_scope = self._search_scope_picker_available()
        # Keep the cluster in layout so tab switches do not jump the panel.
        # 找图 does not search videos, so that row stays out of the way.
        gallery_tab = self._search_active_tab() == getattr(self, "SEARCH_TAB_GALLERY", "")
        self.search_page.search_scope_cluster.setVisible(not gallery_tab)

        cache = self._search_scope_entries_cache_for_kind()
        known_paths = self._known_scope_paths(cache)

        current_paths = [
            normalize_scope_path(path)
            for path in self._active_scope_video_paths()
            if str(path or "").strip()
        ]
        pruned_paths = [path for path in current_paths if path in known_paths]
        mode = self._active_scope_mode()
        if pruned_paths != current_paths:
            self._set_active_scope(mode, pruned_paths)
            mode = self._active_scope_mode()

        library_paths: list[str] = []
        if self._search_scope_is_dialogue():
            library_paths = get_dialogue_search_scope_library_paths()
        elif not self._search_scope_is_tags():
            library_paths = get_search_scope_library_paths()
        if mode == "selected" and not self._active_scope_video_paths() and not library_paths:
            self._set_active_scope("all", [])

        self.search_page.search_scope_select.setEnabled(show_scope)
        self._render_search_scope_picker()

    def _render_search_scope_picker(self) -> None:
        texts = self.texts
        mode = self._active_scope_mode()
        video_paths = self._active_scope_video_paths()
        if mode == "selected":
            if video_paths:
                count = len(video_paths)
            elif self._search_scope_is_dialogue():
                from src.services.search_scope import count_ready_dialogue_videos_for_libraries

                count = count_ready_dialogue_videos_for_libraries(get_dialogue_search_scope_library_paths())
            elif self._search_scope_is_tags():
                count = self._search_scope_ready_count()
            else:
                count = len(list_ready_video_paths_for_libraries(get_search_scope_library_paths()))
            summary = texts.get("search_scope_picker_partial", "{count}").format(count=count)
            display = texts.get("search_scope_picker_short", "{count}").format(count=count)
        else:
            if self._search_scope_is_tags():
                ready = self._search_scope_ready_count()
                summary = texts.get(
                    "search_scope_tags_all",
                    texts.get("search_scope_all", ""),
                )
                if ready > 0 and "{count}" in str(
                    texts.get("search_scope_tags_all_ready", "")
                ):
                    summary = texts.get(
                        "search_scope_tags_all_ready",
                        "{count} tagged video(s)",
                    ).format(count=ready)
                display = texts.get("search_scope_all_short", summary)
            else:
                summary = texts.get("search_scope_all", "")
                display = texts.get("search_scope_all_short", summary)
        self.search_page.search_scope_select.set_display_text(display, tooltip=summary)
        if hasattr(self, "_refresh_search_filter_summary"):
            self._refresh_search_filter_summary()

    def open_search_scope_editor(self) -> None:
        self._refresh_search_scope_entries(force=True)
        cache = self._search_scope_entries_cache_for_kind()
        if not cache:
            return
        dialog = SearchScopeEditorDialog(
            self,
            texts=self.texts,
            entries=cache,
            mode=self._active_scope_mode(),
            selected_video_paths=self._active_scope_video_paths(),
            is_dark=getattr(self, "is_dark_mode", True),
            language=getattr(self, "language", "zh"),
        )
        if dialog.exec():
            mode, video_paths = dialog.result_scope()
            self._set_active_scope(mode, video_paths)
            self._refresh_search_panel_state()

    def _resolve_active_search_video_scope(self):
        from src.services.search_scope import resolve_active_search_video_scope

        return resolve_active_search_video_scope()

    def _resolve_active_tag_search_scope(self) -> tuple[list[str] | None, list[str] | None]:
        """Tags-tab scope: selected projected videos, else all projected videos."""
        if self._active_scope_mode() != "selected":
            return None, None
        paths = [p for p in self._active_scope_video_paths() if str(p or "").strip()]
        return (paths or None), None

    def _validate_search_scope(self) -> bool:
        if not self._search_scope_picker_available():
            return True
        if self._active_scope_mode() != "selected":
            return True
        if self._active_scope_video_paths():
            return True
        if self._search_scope_is_dialogue():
            return bool(get_dialogue_search_scope_library_paths())
        if self._search_scope_is_tags():
            return False
        return bool(get_search_scope_library_paths())
