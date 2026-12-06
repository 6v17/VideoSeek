"""Start a desktop subtitle-library sync from the Agent API.

Same four actions as the visual library: add a folder, include files,
refresh the file list, or sync (register, then extract subtitles that
are not already in the library). The call returns once the desktop accepts
the job. It does not wait for OCR to finish.
"""

from __future__ import annotations

import os
import threading
from typing import Any, Callable, Dict, List, Optional

from src.services.agent_index_sync import (
    AgentIndexSyncRejected,
    _MAX_SYNC_VIDEOS,
    _directory_contains,
    _norm_path,
    _overlap_conflict,
    _video_suffix_ok,
)
from src.web.agent_api.constants import API_VERSION

Handler = Callable[..., Dict[str, Any]]
AddHandler = Callable[[str], Dict[str, Any]]

_lock = threading.Lock()
_sync_handler: Optional[Handler] = None
_add_handler: Optional[AddHandler] = None
_refresh_handler: Optional[Handler] = None
_include_handler: Optional[Handler] = None

_STATUS = {
    "unknown_library": 400,
    "unknown_video": 400,
    "video_outside_library": 400,
    "video_selection_empty": 400,
    "no_targets": 400,
    "too_many_videos": 400,
    "no_libraries": 400,
    "library_path_required": 400,
    "invalid_library_path": 400,
    "invalid_video_path": 400,
    "team_client": 403,
    "already_running": 409,
    "library_exists": 409,
    "library_overlap": 409,
    "migration_busy": 409,
    "ocr_unavailable": 503,
    "ffmpeg_unavailable": 503,
    "desktop_unavailable": 503,
    "desktop_timeout": 503,
    "failed": 500,
}

_MESSAGES = {
    "unknown_library": "library_path is not a known subtitle library. Use list_libraries kind=subtitle_libraries.",
    "unknown_video": "That video is not in the subtitle library. Refresh it, then list subtitle_videos with ready_only=false.",
    "video_outside_library": "That video is not in library_path.",
    "video_selection_empty": "video_ids or video_paths is empty.",
    "no_targets": "Those videos are registered but not on disk, so there is nothing to extract.",
    "too_many_videos": "At most 2000 videos per sync.",
    "no_libraries": "No subtitle libraries are configured.",
    "library_path_required": "library_path is required.",
    "invalid_library_path": "library_path must be an existing absolute folder.",
    "invalid_video_path": "video_path must be an existing absolute video file.",
    "library_exists": "That folder is already a subtitle library. Sync it to pick up new files.",
    "library_overlap": "That folder overlaps an existing subtitle library.",
    "team_client": "Team clients cannot sync. Sync on the server machine.",
    "already_running": "A library sync or subtitle extract is already running.",
    "migration_busy": "Startup migration is still running.",
    "ocr_unavailable": "Import RapidOCR before syncing the subtitle library.",
    "ffmpeg_unavailable": "FFmpeg is required for subtitle extraction.",
    "desktop_unavailable": "Desktop is not ready to start a subtitle sync.",
    "desktop_timeout": "Desktop did not accept the subtitle sync in time.",
    "failed": "Failed to start subtitle sync.",
}


def register_agent_subtitle_sync_handler(handler: Handler) -> None:
    global _sync_handler
    with _lock:
        _sync_handler = handler


def unregister_agent_subtitle_sync_handler(handler: Handler) -> None:
    global _sync_handler
    with _lock:
        if _sync_handler is handler:
            _sync_handler = None


def register_agent_subtitle_add_handler(handler: AddHandler) -> None:
    global _add_handler
    with _lock:
        _add_handler = handler


def unregister_agent_subtitle_add_handler(handler: AddHandler) -> None:
    global _add_handler
    with _lock:
        if _add_handler is handler:
            _add_handler = None


def register_agent_subtitle_refresh_handler(handler: Handler) -> None:
    global _refresh_handler
    with _lock:
        _refresh_handler = handler


def unregister_agent_subtitle_refresh_handler(handler: Handler) -> None:
    global _refresh_handler
    with _lock:
        if _refresh_handler is handler:
            _refresh_handler = None


def register_agent_subtitle_include_handler(handler: Handler) -> None:
    global _include_handler
    with _lock:
        _include_handler = handler


def unregister_agent_subtitle_include_handler(handler: Handler) -> None:
    global _include_handler
    with _lock:
        if _include_handler is handler:
            _include_handler = None


def agent_subtitle_sync_available() -> bool:
    with _lock:
        return (
            _sync_handler is not None
            and _add_handler is not None
            and _refresh_handler is not None
            and _include_handler is not None
        )


def _reject(reason: str) -> None:
    code = reason if reason in _STATUS else "failed"
    raise AgentIndexSyncRejected(_STATUS[code], code, _MESSAGES[code])


def _request_sync(library_paths: List[str], video_ids, video_paths) -> Dict[str, Any]:
    with _lock:
        handler = _sync_handler
    if handler is None:
        return {"accepted": False, "reason": "desktop_unavailable"}
    result = handler(list(library_paths), video_ids, video_paths)
    return dict(result or {})


def _request_refresh(library_paths: List[str]) -> Dict[str, Any]:
    with _lock:
        handler = _refresh_handler
    if handler is None:
        return {"accepted": False, "reason": "desktop_unavailable"}
    return dict(handler(list(library_paths)) or {})


def _request_add(library_path: str) -> Dict[str, Any]:
    with _lock:
        handler = _add_handler
    if handler is None:
        return {"accepted": False, "reason": "desktop_unavailable"}
    return dict(handler(str(library_path or "")) or {})


def _request_include(plan: Dict[str, Any]) -> Dict[str, Any]:
    with _lock:
        handler = _include_handler
    if handler is None:
        return {"accepted": False, "reason": "desktop_unavailable"}
    return dict(handler(dict(plan)) or {})


def resolve_subtitle_library_paths(library_path: Optional[str] = None) -> List[str]:
    from src.services.search_scope import normalize_scope_path
    from src.services.subtitle_library_service import list_subtitle_libraries

    libraries = list_subtitle_libraries(seed=False)
    keys = [str(key) for key in libraries.keys() if str(key or "").strip()]
    raw = str(library_path or "").strip()
    if not raw:
        if not keys:
            _reject("no_libraries")
        return keys
    target = normalize_scope_path(raw)
    for key in keys:
        if normalize_scope_path(key) == target:
            return [key]
    _reject("unknown_library")
    return []


def _subtitle_catalog() -> tuple[Dict[str, str], Dict[str, tuple[str, str]]]:
    from src.services.search_scope import normalize_scope_path
    from src.services.subtitle_library_service import list_subtitle_library_video_entries

    by_id: Dict[str, str] = {}
    by_path: Dict[str, tuple[str, str]] = {}
    for item in list_subtitle_library_video_entries(register=False):
        video_id = str(item.get("video_id") or "").strip()
        library_path = str(item.get("library_path") or "").strip()
        video_path = str(item.get("video_path") or "").strip()
        if not video_id or not library_path:
            continue
        by_id[video_id] = library_path
        if video_path:
            by_path[normalize_scope_path(video_path)] = (video_id, library_path)
    return by_id, by_path


def resolve_subtitle_selection(
    library_path: Optional[str],
    video_ids: Optional[List[str]],
    video_paths: Optional[List[str]],
) -> tuple[Optional[List[str]], Optional[List[str]], List[str]]:
    """Return video ids, video paths, and library paths. None ids means the whole library."""
    ids_in = [str(item).strip() for item in (video_ids or []) if str(item or "").strip()]
    paths_in = [str(item).strip() for item in (video_paths or []) if str(item or "").strip()]
    asked = video_ids is not None or video_paths is not None
    if asked and not ids_in and not paths_in:
        _reject("video_selection_empty")
    if not ids_in and not paths_in:
        return None, None, resolve_subtitle_library_paths(library_path)
    if len(ids_in) + len(paths_in) > _MAX_SYNC_VIDEOS:
        _reject("too_many_videos")

    from src.services.search_scope import normalize_scope_path

    scope_paths = resolve_subtitle_library_paths(library_path) if library_path else []
    scope = scope_paths[0] if scope_paths else ""
    scope_key = normalize_scope_path(scope) if scope else ""
    by_id, by_path = _subtitle_catalog()

    chosen_ids: List[str] = []
    chosen_paths: List[str] = []
    libs: List[str] = []
    seen: set[str] = set()

    def take(vid: str, lib: str, path: str) -> None:
        if scope_key and normalize_scope_path(lib) != scope_key:
            _reject("video_outside_library")
        if vid in seen:
            return
        seen.add(vid)
        chosen_ids.append(vid)
        if path:
            chosen_paths.append(path)
        if lib not in libs:
            libs.append(lib)

    for vid in ids_in:
        lib = by_id.get(vid)
        if not lib:
            _reject("unknown_video")
        take(vid, lib, "")
    for path in paths_in:
        hit = by_path.get(normalize_scope_path(path))
        if not hit:
            _reject("unknown_video")
        take(hit[0], hit[1], path)
    return chosen_ids, chosen_paths, libs


def _started(paths: List[str], extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    from src.services.indexing_runtime_status import get_index_sync_status

    payload: Dict[str, Any] = {
        "api_version": API_VERSION,
        "ok": True,
        "accepted": True,
        "reason": "started",
        "library_kind": "subtitle",
        "library_paths": [str(path) for path in paths],
        **get_index_sync_status(),
    }
    if extra:
        payload.update(extra)
    return payload


def _guard_client() -> None:
    from src.services.team_mode_service import is_team_client_mode

    if is_team_client_mode():
        _reject("team_client")


def execute_agent_subtitle_sync(
    library_path: Optional[str] = None,
    video_ids: Optional[List[str]] = None,
    video_paths: Optional[List[str]] = None,
) -> Dict[str, Any]:
    _guard_client()
    selected_ids, selected_paths, paths = resolve_subtitle_selection(library_path, video_ids, video_paths)
    result = _request_sync(paths, selected_ids, selected_paths)
    if not result.get("accepted"):
        _reject(str(result.get("reason") or "failed"))
    accepted_paths = result.get("library_paths") or paths
    extra: Dict[str, Any] = {}
    if selected_ids is not None:
        extra["video_ids"] = list(selected_ids)
    if selected_paths:
        extra["video_paths"] = list(selected_paths)
    return _started(list(accepted_paths), extra)


def execute_agent_subtitle_refresh(library_path: Optional[str] = None) -> Dict[str, Any]:
    _guard_client()
    paths = resolve_subtitle_library_paths(library_path)
    result = _request_refresh(paths)
    if not result.get("accepted"):
        _reject(str(result.get("reason") or "failed"))
    return _started(list(result.get("library_paths") or paths))


def _require_folder(library_path: Optional[str]) -> str:
    raw = str(library_path or "").strip().strip('"')
    if not raw:
        _reject("library_path_required")
    if not os.path.isabs(raw) or not os.path.isdir(raw):
        _reject("invalid_library_path")
    return raw


def execute_agent_add_subtitle_library(library_path: Optional[str] = None) -> Dict[str, Any]:
    _guard_client()
    folder = _require_folder(library_path)
    result = _request_add(folder)
    if not result.get("accepted"):
        reason = str(result.get("reason") or "failed")
        if reason == "exists":
            _reject("library_exists")
        if reason == "overlap":
            conflict = str(result.get("conflict_path") or "").strip()
            message = _MESSAGES["library_overlap"]
            if conflict:
                message = f"That folder overlaps {conflict}."
            raise AgentIndexSyncRejected(409, "library_overlap", message)
        _reject(reason)
    path = str(result.get("library_path") or folder)
    return _started([path], {"added": True, "library_path": path})


def plan_include_subtitle_videos(video_paths: Optional[List[str]]) -> Dict[str, Any]:
    incoming = [str(item or "").strip().strip('"') for item in (video_paths or [])]
    incoming = [item for item in incoming if item]
    if not incoming:
        _reject("video_selection_empty")
    if len(incoming) > _MAX_SYNC_VIDEOS:
        _reject("too_many_videos")

    from src.services.search_scope import normalize_scope_path
    from src.services.subtitle_library_service import list_subtitle_libraries

    libraries = [str(key) for key in list_subtitle_libraries(seed=False).keys() if str(key or "").strip()]
    _by_id, by_path = _subtitle_catalog()
    accepted: List[Dict[str, str]] = []
    rejected: List[Dict[str, str]] = []
    outside: List[str] = []

    for raw in incoming:
        if not os.path.isabs(raw) or not os.path.isfile(raw) or not _video_suffix_ok(raw):
            rejected.append({"video_path": raw, "reason": "invalid_video_path"})
            continue
        abs_path = os.path.normpath(raw)
        owners = [lib for lib in libraries if _directory_contains(lib, abs_path)]
        owners.sort(key=lambda item: len(_norm_path(item)), reverse=True)
        if owners:
            known = by_path.get(normalize_scope_path(abs_path))
            accepted.append(
                {
                    "video_path": abs_path,
                    "library_path": owners[0],
                    "action": "extract" if known else "refresh",
                    "video_id": known[0] if known else "",
                }
            )
            continue
        outside.append(abs_path)

    grouped: Dict[str, List[str]] = {}
    for abs_path in outside:
        grouped.setdefault(os.path.normpath(os.path.dirname(abs_path)), []).append(abs_path)
    folded: Dict[str, List[str]] = {}
    outer_for: Dict[str, str] = {}
    for parent in grouped:
        container = parent
        for other in grouped:
            if other != parent and _directory_contains(other, parent) and len(_norm_path(other)) < len(_norm_path(container)):
                container = other
        outer_for[parent] = container
    for parent, files in grouped.items():
        folded.setdefault(outer_for[parent], []).extend(files)

    libraries_to_add: List[str] = []
    for parent, files in folded.items():
        conflict = _overlap_conflict(parent, libraries)
        if conflict:
            for file_path in files:
                rejected.append(
                    {"video_path": file_path, "reason": "library_overlap", "conflict_path": conflict}
                )
            continue
        libraries_to_add.append(parent)
        for file_path in files:
            accepted.append(
                {
                    "video_path": file_path,
                    "library_path": parent,
                    "action": "add",
                    "video_id": "",
                }
            )

    register: List[str] = []
    for item in accepted:
        if item["action"] in {"refresh", "add"} and item["library_path"] not in register:
            register.append(item["library_path"])
    return {
        "accepted_videos": accepted,
        "rejected": rejected,
        "libraries_to_add": libraries_to_add,
        "libraries_to_register": register,
        "video_paths": [item["video_path"] for item in accepted],
    }


def execute_agent_include_subtitle_videos(video_paths: Optional[List[str]] = None) -> Dict[str, Any]:
    _guard_client()
    plan = plan_include_subtitle_videos(video_paths)
    if not plan["video_paths"]:
        return {
            "api_version": API_VERSION,
            "ok": True,
            "accepted": False,
            "reason": "rejected",
            "library_kind": "subtitle",
            "rejected": plan["rejected"],
            "video_paths": [],
            "library_paths": [],
        }
    result = _request_include(plan)
    if not result.get("accepted"):
        reason = str(result.get("reason") or "failed")
        if reason == "rejected":
            return {
                "api_version": API_VERSION,
                "ok": True,
                "accepted": False,
                "reason": "rejected",
                "library_kind": "subtitle",
                "rejected": result.get("rejected") or plan["rejected"],
                "video_paths": [],
                "library_paths": [],
            }
        _reject(reason)
    return _started(
        list(result.get("library_paths") or plan["libraries_to_register"]),
        {
            "video_paths": list(result.get("video_paths") or plan["video_paths"]),
            "libraries_added": list(result.get("libraries_added") or plan["libraries_to_add"]),
            "rejected": list(result.get("rejected") or plan["rejected"]),
        },
    )
