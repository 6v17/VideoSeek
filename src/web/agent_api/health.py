"""Index snapshot, health payload, ffmpeg, and capabilities helpers."""

from __future__ import annotations

from typing import Any, Dict, Optional

from src.app.config import load_config
from src.services.search_index_schema import (
    TARGET_SEARCH_INDEX_SCHEMA_VERSION,
    get_search_index_schema_version,
    list_library_search_index_summaries,
    needs_search_index_upgrade,
)
from src.services.search_request_service import default_agent_image_precision_mode
from src.services.clip_export_service import MAX_BATCH_EXPORT_CLIPS
from src.storage.config_store import (
    get_active_embedding_spec,
    get_local_model_asset_dirs,
    get_search_mode,
    get_search_scope_mode,
    get_text_search_enhance_enabled,
)

from .constants import (
    API_VERSION,
    _BATCH_TIMEOUT_FALLBACK_SEC,
    MAX_BATCH_QUERIES,
    MAX_TIMELINE_CLIPS,
    _SEARCH_TIMEOUT_FAST_FALLBACK_SEC,
    _SEARCH_TIMEOUT_PRECISE_FALLBACK_SEC,
    get_max_concurrent_searches,
    get_search_queue_wait_sec,
)


def _normalize_mode(mode: Optional[str]) -> str:
    """Omitted mode is a chunk. A frame point is only used when the caller asks."""
    normalized = str(mode or "").strip().lower()
    if normalized in {"frame", "chunk"}:
        return normalized
    return "chunk"


def _agent_timeout_settings(config=None) -> Dict[str, float]:
    cfg = config or load_config()
    try:
        fast = float(cfg.get("agent_api_search_timeout_fast_sec", _SEARCH_TIMEOUT_FAST_FALLBACK_SEC))
    except (TypeError, ValueError):
        fast = _SEARCH_TIMEOUT_FAST_FALLBACK_SEC
    try:
        precise = float(cfg.get("agent_api_search_timeout_precise_sec", _SEARCH_TIMEOUT_PRECISE_FALLBACK_SEC))
    except (TypeError, ValueError):
        precise = _SEARCH_TIMEOUT_PRECISE_FALLBACK_SEC
    try:
        batch = float(cfg.get("agent_api_batch_timeout_sec", _BATCH_TIMEOUT_FALLBACK_SEC))
    except (TypeError, ValueError):
        batch = _BATCH_TIMEOUT_FALLBACK_SEC
    return {
        "search_timeout_fast_sec": max(30.0, fast),
        "search_timeout_precise_sec": max(30.0, precise),
        "batch_timeout_sec": max(60.0, batch),
    }


def _count_library_videos() -> int:
    from src.services.library_service import list_libraries

    total = 0
    for library in list_libraries().values():
        files = library.get("files", {}) if isinstance(library, dict) else {}
        if isinstance(files, dict):
            total += len(files)
    return total


def _library_index_snapshot(config=None) -> Dict[str, Any]:
    from src.storage.asset_store import load_model_metadata

    cfg = config or load_config()
    meta = load_model_metadata(config=cfg)
    schema_version = get_search_index_schema_version(meta)
    summaries = (
        list_library_search_index_summaries(meta, config=cfg)
        if schema_version >= TARGET_SEARCH_INDEX_SCHEMA_VERSION
        else []
    )
    ready_count = sum(1 for item in summaries if str(item.get("status", "")).strip().lower() == "ready")
    stale_count = sum(1 for item in summaries if str(item.get("status", "")).strip().lower() == "stale")
    return {
        "search_index_schema_version": schema_version,
        "library_indexes_upgrade_needed": needs_search_index_upgrade(meta, config=cfg),
        "library_index_count": len(summaries),
        "library_indexes_ready": ready_count,
        "library_indexes_stale": stale_count,
    }


def _index_snapshot(mode: str, config=None) -> Dict[str, Any]:
    """Cheap index readiness snapshot — Lance row counts only, no FAISS materialization."""
    from src.storage.lance_store import read_lance_profile_summary

    cfg = config or load_config()
    profile_base_dir = get_local_model_asset_dirs(config=cfg)["base_dir"]
    lance = read_lance_profile_summary(profile_base_dir, include_dir_size=False)
    frame_vector_count = int(lance.get("frame_rows") or 0)
    chunk_vector_count = int(lance.get("chunk_rows") or 0)
    indexed_video_paths = int(lance.get("indexed_video_count") or 0)
    frame_ready = bool(lance.get("ready")) and frame_vector_count > 0
    chunk_ready = chunk_vector_count > 0
    if str(mode or "").strip().lower() == "chunk":
        vector_count = chunk_vector_count
        index_ready = chunk_ready
    else:
        vector_count = frame_vector_count
        index_ready = frame_ready
    global_state = "fresh"
    library_snapshot = _library_index_snapshot(cfg)
    return {
        "index_ready": index_ready,
        "vector_count": vector_count,
        "indexed_video_paths": indexed_video_paths,
        "global_index_state": global_state,
        "index_stale": global_state == "stale",
        "frame_index_ready": frame_ready,
        "chunk_index_ready": chunk_ready,
        "frame_vector_count": frame_vector_count,
        "chunk_vector_count": chunk_vector_count,
        **library_snapshot,
    }


def _build_index_id(spec: Dict[str, Any], snapshot: Dict[str, Any]) -> str:
    model_id = str(spec.get("model_id") or spec.get("provider") or "unknown").strip()
    dimension = int(spec.get("dimension") or 0)
    metric = str(spec.get("metric") or "ip").strip().lower() or "ip"
    embedding_space = str(spec.get("embedding_space") or model_id).strip()
    state = str(snapshot.get("global_index_state") or "fresh").strip().lower()
    return f"{embedding_space}_{dimension}_{metric}_{state}"


def _build_ffmpeg_info() -> Dict[str, Any]:
    from src.utils import has_ffmpeg, resolve_ffmpeg_path_info

    resolved_path, source = resolve_ffmpeg_path_info()
    available = bool(has_ffmpeg())
    path = str(resolved_path or "").strip()
    return {
        "ffmpeg_available": available,
        "ffmpeg_path": path,
        "ffmpeg_source": str(source or "missing"),
    }


def _build_capabilities(
    snapshot: Dict[str, Any],
    *,
    dialogue_index_ready: bool = False,
    tag_index_ready: bool = False,
) -> Dict[str, bool]:
    ffmpeg_info = _build_ffmpeg_info()
    capabilities = {
        "text_search": True,
        "image_search": True,
        "frame_search": bool(snapshot.get("frame_index_ready")),
        "chunk_search": bool(snapshot.get("chunk_index_ready")),
        "dialogue_search": bool(dialogue_index_ready),
        "tag_search": bool(tag_index_ready),
        "subtitle_library_discovery": True,
        "export_manifest": True,
        "export_clip": bool(ffmpeg_info.get("ffmpeg_available")),
        "library_discovery": True,
        "local_ffmpeg_clip": bool(ffmpeg_info.get("ffmpeg_available")),
        "batch_search": True,
        "search_presets": True,
        "search_precision": True,
        "search_telemetry": True,
        "crop_locate": True,
        "frame_extract": True,
        "batch_frame_extract": True,
        "timeline_export": True,
        "nle_xml_export": True,
        "jianying_draft": _jianying_draft_available(),
        "index_sync": _index_sync_available(),
        "subtitle_library_sync": _subtitle_library_sync_available(),
    }
    # What a plugin adds (draft editing, an MP4 renderer); the keys above win.
    from src.app.plugins import get_registry

    for key, value in get_registry().plugin_health()[0].items():
        capabilities.setdefault(key, value)
    return capabilities


def _index_sync_available() -> bool:
    try:
        from src.services.agent_index_sync import agent_index_sync_available

        return bool(agent_index_sync_available())
    except Exception as _swallowed:
        from src.app.logging_utils import note_swallowed

        note_swallowed(_swallowed, "src/web/agent_api/health.py:index_sync")
        return False


def _subtitle_library_sync_available() -> bool:
    try:
        from src.services.agent_subtitle_sync import agent_subtitle_sync_available

        return bool(agent_subtitle_sync_available())
    except Exception as _swallowed:
        from src.app.logging_utils import note_swallowed

        note_swallowed(_swallowed, "src/web/agent_api/health.py:subtitle_library_sync")
        return False


def _jianying_draft_available() -> bool:
    try:
        from src.services.jianying_draft_service import is_jianying_draft_support_available

        return bool(is_jianying_draft_support_available())
    except Exception as _swallowed:
        from src.app.logging_utils import note_swallowed
        note_swallowed(_swallowed, 'src/web/agent_api/health.py:190')
        return False


def _max_batch_frame_extract() -> int:
    try:
        from .frames import MAX_BATCH_FRAME_EXTRACT

        return int(MAX_BATCH_FRAME_EXTRACT)
    except Exception:
        return 16


def build_health_ping_payload() -> Dict[str, Any]:
    """Lightweight liveness for team-client connect probes (no index scan)."""
    return {
        "api_version": API_VERSION,
        "ok": True,
        "service": "videoseek-agent-api",
        "ping": True,
    }


def build_health_payload(mode: Optional[str] = None) -> Dict[str, Any]:
    # Probe clients historically used mode=summary; keep that as a cheap ping.
    if str(mode or "").strip().lower() in {"ping", "summary", "lite"}:
        return build_health_ping_payload()
    config = load_config()
    mode = _normalize_mode(mode)
    spec = get_active_embedding_spec(config=config)
    snapshot = _index_snapshot(mode)
    timeouts = _agent_timeout_settings(config)
    from src.services.search_telemetry import is_telemetry_enabled
    from src.services.indexing_runtime_status import get_index_sync_status
    from src.storage.evidence_tags_store import get_tag_index_stats
    from src.storage.lance_dialogue_search import get_dialogue_index_stats

    sync_status = get_index_sync_status()
    dialogue_stats = get_dialogue_index_stats(config=config)
    dialogue_ready = bool(dialogue_stats.get("dialogue_index_ready"))
    tag_stats = get_tag_index_stats(config=config)
    tag_ready = bool(tag_stats.get("tag_index_ready"))
    from src.services.clip_export_service import export_path_guard_strict, list_export_allowed_roots
    from src.services.search_edge_filter import get_search_skip_ranges_text
    from src.services.search_skip_ranges import search_skip_ranges_display

    export_strict = bool(export_path_guard_strict(config))
    export_roots = list_export_allowed_roots(config)
    skip_ranges = get_search_skip_ranges_text(config)
    payload = {
        "api_version": API_VERSION,
        "ok": True,
        "service": "videoseek-agent-api",
        "index_ready": bool(snapshot["index_ready"]),
        "index_stale": bool(snapshot["index_stale"]),
        "global_index_state": snapshot["global_index_state"],
        **sync_status,
        "index_id": _build_index_id(spec, snapshot),
        "search_mode_default": get_search_mode(config),
        "search_mode_checked": mode,
        "model": spec.get("model_id") or spec.get("provider"),
        "provider": spec.get("provider"),
        "embedding_space": spec.get("embedding_space"),
        "dimension": int(spec.get("dimension") or 0),
        "metric": spec.get("metric"),
        "capabilities": _build_capabilities(
            snapshot,
            dialogue_index_ready=dialogue_ready,
            tag_index_ready=tag_ready,
        ),
        "ffmpeg": _build_ffmpeg_info(),
        "video_count": _count_library_videos(),
        "vector_count": snapshot["vector_count"],
        "indexed_video_paths": snapshot["indexed_video_paths"],
        "frame_vector_count": snapshot["frame_vector_count"],
        "chunk_vector_count": snapshot["chunk_vector_count"],
        "search_index_schema_version": snapshot["search_index_schema_version"],
        "library_indexes_upgrade_needed": bool(snapshot["library_indexes_upgrade_needed"]),
        "library_index_count": snapshot["library_index_count"],
        "library_indexes_ready": snapshot["library_indexes_ready"],
        "library_indexes_stale": snapshot["library_indexes_stale"],
        "saved_search_scope_mode": get_search_scope_mode(config),
        "max_concurrent_searches": get_max_concurrent_searches(),
        "search_queue_wait_sec": get_search_queue_wait_sec(),
        "search_timeout_sec": timeouts["search_timeout_fast_sec"],
        "search_timeout_precise_sec": timeouts["search_timeout_precise_sec"],
        "agent_api_default_image_precision": default_agent_image_precision_mode(config),
        "max_batch_queries": MAX_BATCH_QUERIES,
        "max_batch_export_clips": MAX_BATCH_EXPORT_CLIPS,
        "max_batch_frame_extract": _max_batch_frame_extract(),
        "max_timeline_clips": MAX_TIMELINE_CLIPS,
        "batch_timeout_sec": timeouts["batch_timeout_sec"],
        "search_telemetry_enabled": is_telemetry_enabled(config),
        "dialogue_index_ready": dialogue_ready,
        "dialogue_indexed_videos": int(dialogue_stats.get("dialogue_indexed_videos") or 0),
        "dialogue_rows": int(dialogue_stats.get("dialogue_rows") or 0),
        "dialogue_match_modes": ["exact", "fuzzy"],
        "tag_index_ready": tag_ready,
        "tag_indexed_videos": int(tag_stats.get("tag_indexed_videos") or 0),
        "tag_rows": int(tag_stats.get("tag_rows") or 0),
        "tag_match_modes": ["exact", "fuzzy"],
        "text_search_enhance_enabled": bool(get_text_search_enhance_enabled(config)),
        "search_skip_ranges": skip_ranges,
        "search_skip_ranges_display": search_skip_ranges_display(skip_ranges),
        "team": _build_team_health(config),
        "export_path_guard_strict": export_strict,
        "export_allowed_roots": export_roots,
    }
    # Limits a plugin adds (its own caps and schema version); the keys above win.
    from src.app.plugins import get_registry

    for key, value in get_registry().plugin_health()[1].items():
        payload.setdefault(key, value)
    return payload


def _build_team_health(config) -> Dict[str, Any]:
    try:
        from src.services.team_mode_service import build_team_server_status, get_active_media_mounts, get_team_mode

        status = build_team_server_status(config)
        return {
            "mode": get_team_mode(config),
            "media_base_url": status.get("media_base_url") or "",
            "api_base_url": status.get("api_base_url") or "",
            "nginx_running": bool(status.get("nginx_running")),
            "mount_count": len(get_active_media_mounts() or status.get("mounts") or []),
            "mounts": status.get("mounts") or [],
        }
    except Exception:
        return {"mode": "off"}

