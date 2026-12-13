"""Search and batch search execution and related helpers."""

from __future__ import annotations

import os
from typing import Any, Dict, List, Mapping, Optional

from src.app.config import load_config
from src.app.logging_utils import get_logger
from src.domain.search_hit import SearchHit
from src.services.search_request_service import (
    normalize_search_precision_mode,
    resolve_search_query_inputs,
)
from src.services.search_scope import (
    format_indexed_video_ids,
    is_search_scoped,
    normalize_scope_path,
    per_library_indexes_ready,
    resolve_default_active_search_scope,
    resolve_effective_search_scope,
    resolve_explicit_scope_library_paths,
    resolve_explicit_scope_video_paths,
    resolve_fetch_top_k,
    resolve_hit_source_path,
    scope_request_is_explicit,
)
from src.services.search_service import run_dialogue_search, run_search, run_tag_search
from src.storage.config_store import (
    clamp_search_top_k,
    get_active_embedding_spec,
    get_search_scope_mode,
    get_search_top_k,
    get_text_search_enhance_enabled,
    resolve_effective_min_score,
)

from .constants import (
    API_VERSION,
    _BATCH_IMAGE_EXTENSIONS,
    _BATCH_TIMEOUT_MAX_SEC,
    MAX_BATCH_QUERIES,
    _duration_cache,
    _duration_cache_lock,
    acquire_search_slot,
)
from .errors import IndexNotReadyError, raise_api_error
from ._fastapi import HTTPException
from .export_ops import _attach_batch_search_export, _format_timecode
from .health import _agent_timeout_settings, _index_snapshot, _normalize_mode
from .schemas import AgentBatchSearchRequest, AgentSearchRequest, AgentSearchScope

logger = get_logger("agent_api")

_MAX_PAD_SEC = 300.0


def _bounded_pad_sec(value, *, field_name: str = "pad") -> float:
    """Reject negative / huge pads (Pydantic also bounds these when installed)."""
    try:
        sec = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} must be a number") from exc
    if sec < 0.0 or sec > _MAX_PAD_SEC:
        raise ValueError(f"{field_name} must be between 0 and {_MAX_PAD_SEC:g} seconds")
    return sec


def _coerce_agent_query_vector(raw) -> Any:
    """Accept a flat float list / nested list and return a (1, D) float32 row."""
    import numpy as np

    if raw is None:
        raise ValueError("query_vector is empty")
    try:
        arr = np.asarray(raw, dtype=np.float32)
    except (TypeError, ValueError) as exc:
        raise ValueError("query_vector must be a list of floats") from exc
    if arr.ndim == 0:
        raise ValueError("query_vector must be a list of floats")
    if arr.ndim > 2:
        raise ValueError("query_vector must be 1-D or a single row")
    if arr.ndim == 2:
        if arr.shape[0] != 1:
            raise ValueError("query_vector must be a single embedding row")
    else:
        arr = arr.reshape(1, -1)
    if arr.shape[1] < 8:
        raise ValueError("query_vector dimension looks invalid")
    if arr.shape[1] > 4096:
        raise ValueError("query_vector dimension exceeds limit (4096)")
    # Keep cosine-ready; clients normally send L2-normalized CLIP rows.
    norms = np.linalg.norm(arr, axis=1, keepdims=True)
    norms = np.maximum(norms, 1e-12)
    return (arr / norms).astype(np.float32)


def _resolve_team_play_urls(body, cfg) -> bool:
    """Turn on team play URLs for a server-mode library. A failed check stays off."""
    if bool(getattr(body, "team_play_urls", False)):
        return True
    try:
        from src.services.team_mode_service import is_team_server_mode

        return bool(is_team_server_mode(cfg))
    except Exception as exc:
        from src.app.logging_utils import note_swallowed

        note_swallowed(exc, "src/web/agent_api/search.py:team_play_urls")
        return False


def _resolve_dialogue_match_mode(body: AgentSearchRequest) -> str:
    raw = getattr(body, "match_mode", None)
    if raw is None or not str(raw).strip():
        # Team clients put exact/fuzzy in search_mode when search_kind=dialogue.
        raw = getattr(body, "search_mode", None)
    if raw is None or not str(raw).strip():
        raw = getattr(body, "mode", None)
    mode = str(raw or "auto").strip().lower()
    if mode in {"fuzzy", "tolerant", "approx"}:
        return "fuzzy"
    if mode in {"exact", "segment", "keyword", "literal"}:
        return "exact"
    if mode in {"auto", "semantic", "vector"}:
        return mode
    # Ignore visual modes (frame/chunk) leaked into dialogue requests.
    if mode in {"frame", "chunk", "precise", "video_discovery"}:
        return "auto"
    return "auto"


def _resolve_text_enhance_request(body: AgentSearchRequest, *, config=None) -> bool | None:
    """Return request override, or None to follow server config."""
    raw = getattr(body, "text_enhance", None)
    if raw is None:
        return None
    return bool(raw)


def _text_enhance_applied(
    *,
    is_text: bool,
    query_data,
    query_vector,
    text_enhance: bool | None,
    config=None,
) -> bool:
    from src.services.text_search_enhance import should_enhance_text_query

    cfg = config or load_config()
    enabled = (
        bool(get_text_search_enhance_enabled(cfg))
        if text_enhance is None
        else bool(text_enhance)
    )
    return bool(
        should_enhance_text_query(
            is_text=is_text,
            query_data=query_data,
            query_vector=query_vector,
            enabled=enabled,
        )
    )


def _clamp_top_k(top_k: Optional[int]) -> int:
    """Desktop windows pass an explicit size; omitted requests keep search_top_k."""
    config = load_config()
    return clamp_search_top_k(top_k, default=get_search_top_k(config))


def _normalize_agent_path(path: str) -> str:
    return normalize_scope_path(path)


def _scope_video_path_set(scope: Optional[AgentSearchScope]) -> Optional[set[str]]:
    paths = resolve_explicit_scope_video_paths(scope)
    if not paths:
        return None
    normalized = {_normalize_agent_path(item) for item in paths}
    return normalized or None


def _scope_library_path_set(scope: Optional[AgentSearchScope]) -> Optional[set[str]]:
    paths = resolve_explicit_scope_library_paths(scope)
    if not paths:
        return None
    normalized = {_normalize_agent_path(item) for item in paths}
    return normalized or None


def _resolve_scope_video_paths(scope: Optional[AgentSearchScope], config=None) -> Optional[List[str]]:
    return resolve_explicit_scope_video_paths(scope, config=config)


def _resolve_scope_library_paths(scope: Optional[AgentSearchScope], config=None) -> Optional[List[str]]:
    return resolve_explicit_scope_library_paths(scope, config=config)


def _per_library_indexes_ready(library_paths: Optional[List[str]], config=None) -> bool:
    return per_library_indexes_ready(library_paths, config=config)


def _search_index_ready_for_request(mode: str, scope: Optional[AgentSearchScope], config=None) -> bool:
    cfg = config or load_config()
    snapshot = _index_snapshot(mode, config=cfg)
    scope_library_paths = _resolve_scope_library_paths(scope, config=cfg)
    scope_video_paths = _resolve_scope_video_paths(scope, config=cfg)
    if scope_video_paths:
        return True
    if scope_library_paths and not scope_video_paths and _per_library_indexes_ready(scope_library_paths, config=cfg):
        return True
    return bool(snapshot["index_ready"])


def _resolve_fetch_top_k(top_k: int, scope: Optional[AgentSearchScope], config=None) -> int:
    cfg = config or load_config()
    scope_library_paths = _resolve_scope_library_paths(scope, config=cfg)
    scope_video_paths = _resolve_scope_video_paths(scope)
    return _resolve_fetch_top_k_for_paths(
        top_k,
        scope_video_paths,
        scope_library_paths,
        config=cfg,
    )


def _resolve_fetch_top_k_for_paths(
    top_k: int,
    scope_video_paths: Optional[List[str]],
    scope_library_paths: Optional[List[str]],
    config=None,
) -> int:
    cfg = config or load_config()
    scoped = is_search_scoped(video_paths=scope_video_paths, library_paths=scope_library_paths)
    if scoped and scope_library_paths and not scope_video_paths and _per_library_indexes_ready(scope_library_paths, config=cfg):
        return top_k
    return resolve_fetch_top_k(top_k, scoped)


def _scope_request_is_explicit(scope: Optional[AgentSearchScope]) -> bool:
    return scope_request_is_explicit(scope)


def _resolve_default_active_scope(config=None) -> tuple[Optional[List[str]], Optional[List[str]]]:
    return resolve_default_active_search_scope(config=config)


def _scope_from_resolved_paths(
    scope_video_paths: Optional[List[str]],
    scope_library_paths: Optional[List[str]],
) -> Optional[AgentSearchScope]:
    if scope_video_paths:
        return AgentSearchScope(video_paths=list(scope_video_paths))
    if scope_library_paths:
        return AgentSearchScope(library_paths=list(scope_library_paths))
    return None


def _resolve_agent_search_scope(
    body: AgentSearchRequest,
    *,
    preset_scope_video_paths: Optional[List[str]] = None,
    config=None,
) -> tuple[Optional[List[str]], Optional[List[str]]]:
    return resolve_effective_search_scope(
        body.scope,
        preset_scope_video_paths=preset_scope_video_paths,
        config=config,
    )


def _resolve_search_timeout_sec(body: AgentSearchRequest, config=None) -> float:
    cfg = config or load_config()
    timeouts = _agent_timeout_settings(cfg)
    if getattr(body, "preview_anchor_sec", None) is not None:
        return timeouts["search_timeout_precise_sec"]
    try:
        resolved = _resolve_agent_search_inputs(body, config=cfg, materialize_base64=False)
        if resolved["search_precision_mode"] == "precise":
            return timeouts["search_timeout_precise_sec"]
    except Exception:
        if str(body.search_precision_mode or "").strip().lower() == "precise":
            return timeouts["search_timeout_precise_sec"]
    return timeouts["search_timeout_fast_sec"]


def _batch_requests_precise_mode(body: AgentBatchSearchRequest, config=None) -> bool:
    cfg = config or load_config()
    try:
        queries = _resolve_batch_queries(body)
    except ValueError:
        return False
    for item in queries:
        if getattr(item, "preview_anchor_sec", None) is not None:
            return True
        try:
            resolved = _resolve_agent_search_inputs(item, config=cfg, materialize_base64=False)
        except Exception:
            # Best-effort precision probe: resolve failures (e.g.
            # embedding_space_mismatch raised for a bad query_vector) must not
            # block the batch — the per-item executor reports them properly.
            continue
        if resolved["search_precision_mode"] == "precise":
            return True
    return False


def _resolve_batch_timeout_sec(body: AgentBatchSearchRequest, config=None) -> float:
    cfg = config or load_config()
    timeouts = _agent_timeout_settings(cfg)
    per_item = (
        timeouts["search_timeout_precise_sec"]
        if _batch_requests_precise_mode(body, config=cfg)
        else timeouts["search_timeout_fast_sec"]
    )
    try:
        query_count = len(_resolve_batch_queries(body))
    except ValueError:
        query_count = len(body.queries or [])
    estimated = max(1, query_count) * per_item
    return min(_BATCH_TIMEOUT_MAX_SEC, max(timeouts["batch_timeout_sec"], estimated * 1.1))


def _build_scope_meta(scope: Optional[AgentSearchScope], config=None) -> Dict[str, Any]:
    cfg = config or load_config()
    scope_library_paths = _resolve_scope_library_paths(scope, config=cfg)
    scope_video_paths = _resolve_scope_video_paths(scope)
    scoped = is_search_scoped(video_paths=scope_video_paths, library_paths=scope_library_paths)
    uses_per_library = bool(
        scope_library_paths
        and not scope_video_paths
        and _per_library_indexes_ready(scope_library_paths, config=cfg)
    )
    return {
        "scope_applied": scoped,
        "scope_video_paths": scope_video_paths or [],
        "scope_library_paths": scope_library_paths or [],
        "scope_uses_per_library_indexes": uses_per_library,
        "scope_use_saved_scope": bool(scope and getattr(scope, "use_saved_scope", False)),
        "saved_search_scope_mode": get_search_scope_mode(cfg),
    }


def _get_video_duration_cached(video_path: str) -> Optional[float]:
    key = _normalize_agent_path(video_path)
    with _duration_cache_lock:
        if key in _duration_cache:
            return _duration_cache[key]
    duration = None
    probe_failed = False
    try:
        from src.utils import get_video_duration_seconds

        raw = get_video_duration_seconds(video_path)
        if raw is not None:
            duration = float(raw)
            if duration <= 0:
                duration = None
    except Exception as exc:
        from src.app.logging_utils import note_swallowed

        note_swallowed(exc, "src/web/agent_api/search.py:_get_video_duration_cached")
        probe_failed = True
        duration = None
    if not probe_failed:
        with _duration_cache_lock:
            _duration_cache[key] = duration
    return duration


def _is_frame_point_hit(start_sec: float, end_sec: float) -> bool:
    return abs(float(end_sec) - float(start_sec)) < 0.01


def _expand_clip_window(
    start_sec: float,
    end_sec: float,
    *,
    mode: str,
    expand_frame_hits: bool,
    pad_before_sec: float,
    pad_after_sec: float,
    video_path: str,
) -> Dict[str, Any]:
    raw_start = float(start_sec)
    raw_end = float(end_sec)
    clip_start = raw_start
    clip_end = raw_end
    padding_applied = False

    if expand_frame_hits and mode == "frame" and _is_frame_point_hit(raw_start, raw_end):
        clip_start = max(0.0, raw_start - float(pad_before_sec))
        clip_end = raw_end + float(pad_after_sec)
        padding_applied = True

    duration = _get_video_duration_cached(video_path)
    if duration is not None:
        clip_start = max(0.0, min(clip_start, duration))
        clip_end = max(clip_start, min(clip_end, duration))

    return {
        "start_sec": clip_start,
        "end_sec": clip_end,
        "raw_start_sec": raw_start,
        "raw_end_sec": raw_end,
        "padding_applied": padding_applied,
    }


def _normalize_search_kind(value: Optional[str]) -> str:
    kind = str(value or "").strip().lower()
    if kind in {"", "visual", "auto", "image", "text", "compose"}:
        # image/text/compose stay on visual CLIP path; Agent uses query_type for those.
        return "visual"
    if kind == "dialogue":
        return "dialogue"
    if kind == "tags":
        return "tags"
    raise ValueError(f"Unsupported search_kind: {value!r}. Use visual, dialogue, or tags.")


def _resolve_hit_video_path(hit: SearchHit, *, config=None) -> str:
    """Always prefer an absolute on-disk path (CLIP meta or subtitle library)."""
    raw = str(getattr(hit, "video_path", "") or "").strip()
    video_id = str(getattr(hit, "video_id", "") or "").strip()
    resolved = resolve_hit_source_path(raw, video_id, config=config)
    return resolved or raw


def _enrich_hit_payload(
    hit: SearchHit,
    *,
    rank: int,
    mode: str,
    expand_frame_hits: bool,
    pad_before_sec: float,
    pad_after_sec: float,
    config=None,
    team_play_urls: bool = False,
) -> Dict[str, Any]:
    video_path = _resolve_hit_video_path(hit, config=config)
    window = _expand_clip_window(
        hit.start_sec,
        hit.end_sec,
        mode=mode,
        expand_frame_hits=expand_frame_hits,
        pad_before_sec=pad_before_sec,
        pad_after_sec=pad_after_sec,
        video_path=video_path,
    )
    start_sec = float(window["start_sec"])
    end_sec = float(window["end_sec"])
    duration = _get_video_duration_cached(video_path)
    payload = {
        "rank": rank,
        "video_path": video_path,
        "start_sec": start_sec,
        "end_sec": end_sec,
        "score": float(hit.score),
        "duration_sec": max(0.0, end_sec - start_sec),
        "start_timecode": _format_timecode(start_sec),
        "end_timecode": _format_timecode(end_sec),
        "match_kind": str(getattr(hit, "match_kind", "") or mode or "frame"),
        "clip_window": {
            "start_sec": start_sec,
            "end_sec": end_sec,
            "padding_applied": bool(window["padding_applied"]),
            "raw_start_sec": float(window["raw_start_sec"]),
            "raw_end_sec": float(window["raw_end_sec"]),
        },
        # Indexed span before frame pad. Use this with a beat length; do not guess from padded duration_sec.
        "chunk_len": max(0.0, float(window["raw_end_sec"]) - float(window["raw_start_sec"])),
    }
    matched_text = str(getattr(hit, "matched_text", "") or "").strip()
    if matched_text:
        payload["matched_text"] = matched_text
    video_id = str(getattr(hit, "video_id", "") or "").strip()
    if video_id:
        payload["video_id"] = video_id
    if duration is not None:
        payload["video_duration_sec"] = duration
    if team_play_urls:
        try:
            from src.services.team_media_map import absolute_path_to_play_url
            from src.services.team_mode_service import get_active_media_base_url, get_active_media_mounts

            play_url = absolute_path_to_play_url(
                video_path,
                get_active_media_mounts(),
                media_base_url=get_active_media_base_url(),
            )
            if play_url:
                payload["play_url"] = play_url
        except Exception:
            logger.exception(
                "Failed to build team play_url video_id=%s path=%s",
                video_id or "-",
                video_path,
            )
    return payload


def _json_frame_vector(vector) -> List[float] | None:
    if vector is None:
        return None
    values = vector.reshape(-1).tolist() if hasattr(vector, "tolist") else list(vector)
    if not values:
        return None
    try:
        # Round-trip through float32 JSON would cost far more bytes than the
        # precision is worth for client-side grouping; 6 decimals is plenty.
        return [round(float(value), 6) for value in values]
    except (TypeError, ValueError):
        return None


def _hits_to_payload(
    hits: List[SearchHit],
    *,
    mode: str,
    expand_frame_hits: bool,
    pad_before_sec: float,
    pad_after_sec: float,
    team_play_urls: bool = False,
    frame_vectors=None,
) -> List[Dict[str, Any]]:
    vectors = list(frame_vectors) if frame_vectors is not None else None
    payloads: List[Dict[str, Any]] = []
    for rank, hit in enumerate(hits, start=1):
        payload = _enrich_hit_payload(
            hit,
            rank=rank,
            mode=mode,
            expand_frame_hits=expand_frame_hits,
            pad_before_sec=pad_before_sec,
            pad_after_sec=pad_after_sec,
            team_play_urls=team_play_urls,
        )
        if vectors is not None:
            vector = vectors[rank - 1] if rank - 1 < len(vectors) else None
            payload["frame_vector"] = _json_frame_vector(vector)
        payloads.append(payload)
    return payloads


def _score_spread(hits: List[SearchHit]) -> Dict[str, Any]:
    """Top score against the fifth hit, or the last hit when the page is shorter.

    The number is a cosine, not a probability. A gap near zero means this page
    is flat, so rank alone does not say the first row is a real match.
    """
    scores = [float(hit.score) for hit in hits]
    if not scores:
        return {"top1": None, "compared_rank": 0, "compared_score": None, "gap": None}
    index = min(4, len(scores) - 1)
    top1 = scores[0]
    compared = scores[index]
    return {
        "top1": top1,
        "compared_rank": index + 1,
        "compared_score": compared,
        "gap": top1 - compared,
    }


def _annotate_repeated_shots(hits: List[SearchHit], payloads: List[Dict[str, Any]], vectors, config) -> None:
    """Mark later rows that are the same shot as an earlier row. Rows stay in place.

    ``same_shot_count`` counts this page only, not every episode in the library.
    """
    if len(hits) < 2 or len(payloads) != len(hits):
        return
    sensitivity = str((config or {}).get("search_result_grouping_sensitivity") or "standard").strip().lower()
    if sensitivity not in {"loose", "standard", "strict"}:
        sensitivity = "standard"
    try:
        from src.services.search_result_groups import group_search_hits

        groups = group_search_hits(hits, vectors, enabled=True, sensitivity=sensitivity)
    except Exception as exc:
        from src.app.logging_utils import note_swallowed

        note_swallowed(exc, "src/web/agent_api/search.py:annotate_repeated_shots")
        return
    index_by_id = {id(hit): index for index, hit in enumerate(hits)}
    for group in groups:
        indexes = [index_by_id[id(hit)] for hit in group.members if id(hit) in index_by_id]
        if len(indexes) < 2:
            continue
        lead = min(indexes)
        payloads[lead]["same_shot_count"] = len(indexes)
        lead_id = str(payloads[lead].get("video_id") or "").strip()
        for index in indexes:
            if index == lead:
                continue
            payloads[index]["duplicate_of_rank"] = payloads[lead]["rank"]
            if lead_id:
                payloads[index]["duplicate_of"] = lead_id


def _apply_search_dedupe(
    hits: List[SearchHit],
    payloads: List[Dict[str, Any]],
    *,
    dedupe: bool,
) -> tuple[List[SearchHit], List[Dict[str, Any]], Dict[str, Any]]:
    """Default: drop rows marked duplicate_of_rank; keep lead + same_shot_count."""
    from src.services.manifest_export_service import dedupe_counts

    input_n = len(payloads)
    if not dedupe:
        return hits, payloads, dedupe_counts(input_count=input_n, kept_count=input_n, dedupe=False)
    kept_hits: List[SearchHit] = []
    kept_payloads: List[Dict[str, Any]] = []
    for hit, payload in zip(hits, payloads):
        if payload.get("duplicate_of_rank"):
            continue
        kept_hits.append(hit)
        kept_payloads.append(payload)
    return (
        kept_hits,
        kept_payloads,
        dedupe_counts(input_count=input_n, kept_count=len(kept_payloads), dedupe=True),
    )


def _finalize_visual_hits(
    body,
    hits: List[SearchHit],
    payloads: List[Dict[str, Any]],
    vectors,
    config,
) -> tuple[List[SearchHit], List[Dict[str, Any]], Dict[str, Any]]:
    """Annotate repeats, optionally collapse, then attach thumbs."""
    _annotate_repeated_shots(hits, payloads, vectors, config)
    hits, payloads, counts = _apply_search_dedupe(
        hits,
        payloads,
        dedupe=bool(getattr(body, "dedupe", True)),
    )
    thumb_meta = _attach_hit_thumbs(body, hits, payloads)
    if thumb_meta:
        counts = {**counts, **thumb_meta}
    return hits, payloads, counts


def _nonvisual_hit_meta(body, hits: List[SearchHit], payloads: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Dialogue/tag pages do not collapse; still echo input/kept/dropped."""
    from src.services.manifest_export_service import dedupe_counts

    counts = dedupe_counts(
        input_count=len(payloads),
        kept_count=len(payloads),
        dedupe=bool(getattr(body, "dedupe", True)),
    )
    thumb_meta = _attach_hit_thumbs(body, hits, payloads)
    if thumb_meta:
        counts.update(thumb_meta)
    return counts


def _thumb_time(hit: SearchHit) -> float:
    """Frame that scored. Chunk hits keep it on peak_sec; the row start is the segment."""
    peak = getattr(hit, "peak_sec", None)
    if peak is not None:
        return max(0.0, float(peak))
    return max(0.0, float(hit.start_sec))


def _attach_hit_thumbs(body, hits: List[SearchHit], payloads: List[Dict[str, Any]]) -> Dict[str, Any]:
    """JPEG for each distinct shot. Rows marked duplicate_of_rank reuse the earlier picture."""
    if not bool(getattr(body, "return_thumbs", False)):
        return {}
    from .frames import (
        clamp_search_thumb_edge,
        clamp_search_thumb_limit,
        encode_search_thumb,
        encode_search_thumb_strip,
        normalize_search_thumb_mode,
        strip_sample_times,
    )

    edge = clamp_search_thumb_edge(getattr(body, "thumb_max_edge", None))
    limit = clamp_search_thumb_limit(getattr(body, "thumb_limit", None))
    thumb_mode = normalize_search_thumb_mode(getattr(body, "thumb_mode", None))
    attached = 0
    failed = 0
    omitted = 0
    for hit, payload in zip(hits, payloads):
        if payload.get("duplicate_of_rank"):
            continue
        if attached >= limit:
            omitted += 1
            continue
        path = str(payload.get("video_path") or "").strip()
        encoded = None
        if path:
            peak_time = _thumb_time(hit)
            if thumb_mode == "strip":
                window = payload.get("clip_window") if isinstance(payload.get("clip_window"), dict) else {}
                times = strip_sample_times(
                    window.get("raw_start_sec", hit.start_sec),
                    window.get("raw_end_sec", hit.end_sec),
                    peak_time,
                    duration_sec=payload.get("video_duration_sec"),
                )
                if len(times) >= 2:
                    encoded = encode_search_thumb_strip(path, times, edge)
                else:
                    encoded = encode_search_thumb(path, peak_time, edge)
            else:
                encoded = encode_search_thumb(path, peak_time, edge)
        if not encoded:
            failed += 1
            continue
        payload.update(encoded)
        attached += 1
    return {
        "thumbs_attached": attached,
        "thumbs_failed": failed,
        "thumbs_omitted": omitted,
        "thumb_max_edge": edge,
        "thumb_limit": limit,
        "thumb_mode": thumb_mode,
    }


def _filter_hits(hits: List[SearchHit], min_score: Optional[float]) -> List[SearchHit]:
    from src.services.search_query import filter_hits_by_min_score

    return filter_hits_by_min_score(hits, min_score)


def _preset_to_agent_payload(preset: dict, config=None) -> Dict[str, Any]:
    from src.services.search_preset_service import describe_preset_content, resolve_preset_ref_paths

    preset = dict(preset or {})
    ref_count = len(resolve_preset_ref_paths(preset, config=config))
    query = str(preset.get("query", "") or "").strip()
    payload = {
        "id": str(preset.get("id", "") or "").strip(),
        "name": str(preset.get("name", "") or "").strip(),
        "query": query,
        "reference_image_count": ref_count,
        "summary": describe_preset_content(preset, config=config),
    }
    fusion = preset.get("fusion")
    if isinstance(fusion, dict):
        payload["fusion"] = fusion
    if preset.get("top_k") is not None:
        payload["top_k"] = preset.get("top_k")
    if preset.get("min_score") is not None:
        payload["min_score"] = preset.get("min_score")
    return payload


def list_agent_search_presets(config=None) -> Dict[str, Any]:
    from src.services.search_preset_service import list_presets

    cfg = config or load_config()
    presets = [_preset_to_agent_payload(item, config=cfg) for item in list_presets(config=cfg)]
    return {
        "api_version": API_VERSION,
        "ok": True,
        "presets": presets,
        "meta": {"count": len(presets)},
    }


def get_agent_search_preset(preset_id: str, config=None) -> Dict[str, Any]:
    from src.services.search_preset_service import get_preset

    preset_id = str(preset_id or "").strip()
    if not preset_id:
        raise ValueError("preset_id is required")
    cfg = config or load_config()
    preset = get_preset(preset_id, config=cfg)
    if preset is None:
        raise KeyError(f"Preset not found: {preset_id}")
    return {
        "api_version": API_VERSION,
        "ok": True,
        "preset": _preset_to_agent_payload(preset, config=cfg),
    }


def _cached_query_image_path(body: AgentSearchRequest) -> str:
    path = str(getattr(body, "_query_image_path", "") or "")
    if path and os.path.isfile(path):
        return path
    return ""


def _remember_query_image_path(body: AgentSearchRequest, path: str) -> None:
    object.__setattr__(body, "_query_image_path", path)


def _discard_materialized_agent_image(body: AgentSearchRequest) -> None:
    path = str(getattr(body, "_query_image_path", "") or "")
    if not path or not os.path.basename(path).startswith("team_query_"):
        return
    try:
        os.remove(path)
    except OSError:
        pass
    object.__setattr__(body, "_query_image_path", "")


def _synthetic_base64_image_query() -> Dict[str, Any]:
    """Image-shaped inputs for timeout checks that must not write a file."""
    return {
        "preset": None,
        "preset_id": None,
        "query_data": "",
        "query_label": "image",
        "query_type": "image_path",
        "is_text": False,
        "has_image": True,
        "query_vector": None,
        "pixel_query_data": None,
        "default_top_k": None,
        "default_min_score": None,
        "preset_scope_video_paths": None,
    }


def _normalize_agent_search_query_fields(body: AgentSearchRequest) -> tuple[Optional[str], str]:
    """Map common aliases (image_path / image_base64) onto query + query_type."""
    query = str(body.query or "").strip() or None
    query_type = str(body.query_type or "text").strip().lower() or "text"
    image_path = str(getattr(body, "image_path", None) or "").strip()
    image_b64 = str(getattr(body, "image_base64", None) or "").strip()
    if image_b64:
        cached = _cached_query_image_path(body)
        if cached:
            return cached, "image_path"
        import base64
        import tempfile

        from src.app.config import get_data_storage_paths

        # Cap before/after decode so a huge payload cannot fill disk.
        if len(image_b64) > (20 * 1024 * 1024 * 4) // 3 + 64:
            raise ValueError("image_base64 exceeds the 20MB upload limit.")
        raw = base64.b64decode(image_b64, validate=False)
        if len(raw) > 20 * 1024 * 1024:
            raise ValueError("image_base64 exceeds the 20MB upload limit.")
        mime = str(getattr(body, "image_mime", None) or "").strip().lower()
        ext = ".png"
        if "jpeg" in mime or "jpg" in mime:
            ext = ".jpg"
        elif "webp" in mime:
            ext = ".webp"
        elif "bmp" in mime:
            ext = ".bmp"
        paths = get_data_storage_paths()
        cache_dir = str(paths.get("mobile_upload_dir") or paths.get("preview_cache_dir") or tempfile.gettempdir())
        os.makedirs(cache_dir, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(prefix="team_query_", suffix=ext, dir=cache_dir)
        os.close(fd)
        with open(tmp_path, "wb") as handle:
            handle.write(raw)
        _remember_query_image_path(body, tmp_path)
        return tmp_path, "image_path"
    if image_path:
        if query and query != image_path:
            raise ValueError(
                "Provide either query or image_path, not both. "
                "For image search use query + query_type='image_path', or image_path alone."
            )
        return image_path, "image_path"
    return query, query_type


def _resolve_agent_search_inputs(
    body: AgentSearchRequest,
    config=None,
    *,
    materialize_base64: bool = True,
) -> Dict[str, Any]:
    cfg = config or load_config()
    explicit_vector = getattr(body, "query_vector", None)
    image_b64 = str(getattr(body, "image_base64", None) or "").strip()
    skip_query_resolve = bool(image_b64 and not materialize_base64 and explicit_vector is None and not body.preset_id)
    if skip_query_resolve:
        query_part = _synthetic_base64_image_query()
        query = None
        query_type = "image_path"
    else:
        query, query_type = _normalize_agent_search_query_fields(body)
    if not skip_query_resolve and not body.preset_id and not query and explicit_vector is None:
        raise ValueError(
            "Provide preset_id, query, or query_vector. "
            "For image search: {\"query\": \"D:/a.png\", \"query_type\": \"image_path\"} "
            "or shorthand {\"image_path\": \"D:/a.png\"}."
        )

    if explicit_vector is not None:
        coerced = _coerce_agent_query_vector(explicit_vector)
        client_space = str(getattr(body, "embedding_space", None) or "").strip()
        if client_space:
            active_spec = get_active_embedding_spec(cfg)
            server_space = str(active_spec.get("embedding_space") or "").strip()
            if client_space != server_space:
                raise_api_error(
                    400,
                    "embedding_space_mismatch",
                    "query_vector was encoded in embedding space "
                    f"'{client_space}', but this server indexes '{server_space}'. "
                    "The client and server use different embedding models. "
                    "Send the raw text/image instead so the server encodes the query.",
                )
        # Prefer caller's query_type so compose text-only vs image/mixed stays aligned.
        normalized_type = str(query_type or body.query_type or "text").strip().lower() or "text"
        if normalized_type not in {"text", "image_path"}:
            normalized_type = "text"
        is_text = normalized_type == "text"
        label = str(query or body.query or body.client_request_id or "compose").strip() or "compose"
        query_part = {
            "preset": None,
            "preset_id": None,
            "query_data": label,
            "query_label": label,
            "query_type": normalized_type,
            "is_text": is_text,
            "has_image": not is_text,
            "query_vector": coerced,
            "pixel_query_data": None,
            "default_top_k": None,
            "default_min_score": None,
            "preset_scope_video_paths": None,
        }
    elif not skip_query_resolve:
        query_part = resolve_search_query_inputs(
            preset_id=body.preset_id,
            query=query,
            query_type=query_type,
            config=cfg,
        )
    mode = _normalize_mode(body.mode or getattr(body, "search_mode", None))
    top_k = _clamp_top_k(body.top_k if body.top_k is not None else query_part.get("default_top_k"))
    search_precision_mode = normalize_search_precision_mode(
        body.search_precision_mode,
        is_text=bool(query_part["is_text"]),
        has_image=bool(query_part["has_image"]),
        config=cfg,
        use_agent_default=True,
    )
    explicit_min_score = body.min_score if body.min_score is not None else query_part.get("default_min_score")
    min_score = resolve_effective_min_score(
        explicit_min_score,
        config=cfg,
        search_kind=getattr(body, "search_kind", None),
        is_text=bool(query_part["is_text"]),
        search_mode=mode,
        search_precision_mode=search_precision_mode,
        video_discovery_enabled=getattr(body, "video_discovery_enabled", None),
    )
    scope_video_paths, scope_library_paths = resolve_effective_search_scope(
        body.scope,
        preset_scope_video_paths=query_part.get("preset_scope_video_paths"),
        config=cfg,
    )
    # Employee deep-locate scopes use play_url; rewrite to server filesystem paths.
    if scope_video_paths and any(
        str(p or "").strip().lower().startswith(("http://", "https://")) for p in scope_video_paths
    ):
        try:
            from src.services.team_media_map import rewrite_team_scope_video_paths

            scope_video_paths = rewrite_team_scope_video_paths(scope_video_paths)
        except Exception:
            logger.exception(
                "Failed to rewrite team play_url scope paths video_id=%s",
                format_indexed_video_ids(scope_video_paths),
            )

    team_play_urls = _resolve_team_play_urls(body, cfg)

    return {
        "preset": query_part.get("preset"),
        "preset_id": query_part.get("preset_id"),
        "query_label": query_part["query_label"],
        "query_data": query_part["query_data"],
        "query_type": query_part["query_type"],
        "is_text": query_part["is_text"],
        "has_image": query_part["has_image"],
        "query_vector": query_part.get("query_vector"),
        "pixel_query_data": query_part.get("pixel_query_data"),
        "mode": mode,
        "top_k": top_k,
        "min_score": min_score,
        "search_precision_mode": search_precision_mode,
        "video_discovery_enabled": getattr(body, "video_discovery_enabled", None),
        "team_play_urls": team_play_urls,
        "scope_library_paths": scope_library_paths,
        "scope_video_paths": scope_video_paths,
    }


def _scope_for_request_meta(body: AgentSearchRequest, resolved: Dict[str, Any]) -> Optional[AgentSearchScope]:
    if body.scope is not None:
        return body.scope
    return _scope_from_resolved_paths(
        resolved.get("scope_video_paths"),
        resolved.get("scope_library_paths"),
    )


def _resolve_preview_anchor_sec(body: AgentSearchRequest, resolved: Dict[str, Any]) -> Optional[float]:
    if body.preview_anchor_sec is None:
        return None
    try:
        anchor = max(0.0, float(body.preview_anchor_sec))
    except (TypeError, ValueError) as exc:
        raise ValueError("preview_anchor_sec must be a number") from exc
    if not resolved.get("has_image"):
        raise ValueError("preview_anchor_sec requires an image query")
    videos = [str(path or "").strip() for path in (resolved.get("scope_video_paths") or []) if str(path or "").strip()]
    if len(videos) != 1:
        raise ValueError("preview_anchor_sec requires scope.video_paths with exactly one video")
    return anchor


def _record_agent_search_telemetry(
    resolved: Dict[str, Any],
    hits: List[SearchHit],
    *,
    preview_anchor_sec: float | None = None,
) -> None:
    if not resolved.get("has_image") or not hits:
        return
    try:
        from src.services.image_search_rerank import is_likely_cropped_query_image
        from src.services.search_service import resolve_clip_confidence_tier_key
        from src.services.search_telemetry import record_crop_confidence

        query_data = resolved.get("query_data")
        pixel_query_data = resolved.get("pixel_query_data")
        rerank_query = pixel_query_data or query_data
        if not is_likely_cropped_query_image(rerank_query):
            return
        top_score = float(hits[0].score)
        tier_key = resolve_clip_confidence_tier_key(top_score)
        source = "crop_locate" if preview_anchor_sec is not None else "crop_search"
        record_crop_confidence(score=top_score, tier_key=tier_key, source=source)
    except Exception as exc:
        from src.app.logging_utils import note_swallowed

        note_swallowed(exc, "src/web/agent_api/search.py:record_agent_search_telemetry")


def get_agent_search_telemetry(*, locale: str = "zh", config=None) -> Dict[str, Any]:
    from src.services.search_telemetry import (
        format_telemetry_panel,
        get_telemetry_file_path,
        get_telemetry_summary,
        is_telemetry_enabled,
        reload_telemetry_state,
    )

    cfg = config or load_config()
    enabled = is_telemetry_enabled(cfg)
    language = "en" if str(locale or "").lower().startswith("en") else "zh"
    if enabled:
        reload_telemetry_state()
        summary = get_telemetry_summary()
        panel_text = format_telemetry_panel(language=language)
    else:
        summary = {}
        panel_text = format_telemetry_panel(language=language)

    return {
        "api_version": API_VERSION,
        "ok": True,
        "enabled": enabled,
        "summary": summary,
        "panel_text": panel_text,
        "file_path": get_telemetry_file_path(),
    }


def _skip_edges_meta(config) -> Dict[str, Any]:
    from src.services.search_edge_filter import skip_edges_api_meta

    return skip_edges_api_meta(config)


def execute_agent_search(body: AgentSearchRequest) -> Dict[str, Any]:
    # Request-scoped cleanup: thread-pool workers reuse threads; never leave a prior
    # search's index-step / edge lookup for the next request on the same thread.
    if bool(getattr(body, "return_thumbs", False)):
        from .frames import (
            clamp_search_thumb_edge,
            clamp_search_thumb_limit,
            normalize_search_thumb_mode,
        )

        clamp_search_thumb_edge(getattr(body, "thumb_max_edge", None))
        clamp_search_thumb_limit(getattr(body, "thumb_limit", None))
        normalize_search_thumb_mode(getattr(body, "thumb_mode", None))
    from src.services.search_hit_utils import reset_search_index_steps

    reset_search_index_steps()
    try:
        return _execute_agent_search_work(body)
    finally:
        _discard_materialized_agent_image(body)
        reset_search_index_steps()


def _execute_agent_search_work(body: AgentSearchRequest) -> Dict[str, Any]:
    config = load_config()
    search_kind = _normalize_search_kind(body.search_kind)
    if search_kind == "dialogue":
        return _execute_agent_dialogue_search(body, config=config)
    if search_kind == "tags":
        return _execute_agent_tag_search(body, config=config)

    resolved = _resolve_agent_search_inputs(body, config=config)
    preview_anchor_sec = _resolve_preview_anchor_sec(body, resolved)
    if preview_anchor_sec is not None:
        resolved["search_precision_mode"] = "precise"
    mode = resolved["mode"]
    top_k = resolved["top_k"]
    scope_video_paths = resolved["scope_video_paths"]
    scope_library_paths = resolved["scope_library_paths"]
    fetch_k = _resolve_fetch_top_k_for_paths(
        top_k,
        scope_video_paths,
        scope_library_paths,
        config=config,
    )
    snapshot = _index_snapshot(mode, config=config)
    if not _search_index_ready_for_request(mode, _scope_for_request_meta(body, resolved), config=config):
        raise IndexNotReadyError("Search index is not ready. Sync the library in VideoSeek first.")

    with acquire_search_slot():
        text_enhance = _resolve_text_enhance_request(body, config=config)
        search_kwargs = {
            "top_k": top_k,
            "scope_video_paths": scope_video_paths,
            "scope_library_paths": scope_library_paths,
            "query_vector": resolved["query_vector"],
            "search_precision_mode": resolved["search_precision_mode"],
            "pixel_query_data": resolved["pixel_query_data"],
            "video_discovery_enabled": resolved.get("video_discovery_enabled"),
            "text_enhance": text_enhance,
        }
        if preview_anchor_sec is not None:
            search_kwargs["preview_anchor_sec"] = preview_anchor_sec
            if body.locate_anchor_score is not None:
                search_kwargs["locate_anchor_score"] = float(body.locate_anchor_score)
            if body.locate_score_margin is not None:
                search_kwargs["locate_score_margin"] = float(body.locate_score_margin)
        # Always use run_search so frame and chunk text queries share enhance.
        hits = run_search(
            resolved["query_data"],
            is_text=bool(resolved["is_text"]),
            search_mode=mode,
            **search_kwargs,
        )
        enhance_applied = _text_enhance_applied(
            is_text=bool(resolved["is_text"]),
            query_data=resolved["query_data"],
            query_vector=resolved["query_vector"],
            text_enhance=text_enhance,
            config=config,
        )

        hits = _filter_hits(hits, resolved["min_score"])
        want_frame_vectors = bool(getattr(body, "include_frame_vectors", False))
        frame_vectors = None
        if want_frame_vectors or len(hits) >= 2:
            from src.services.search_result_groups import fetch_hit_frame_vectors

            frame_vectors = fetch_hit_frame_vectors(hits, config)
    _record_agent_search_telemetry(resolved, hits, preview_anchor_sec=preview_anchor_sec)
    scope_meta = _build_scope_meta(_scope_for_request_meta(body, resolved), config=config)
    response = {
        "api_version": API_VERSION,
        "ok": True,
        "query": resolved["query_label"],
        "query_type": resolved["query_type"],
        "search_kind": "visual",
        "mode": mode,
        "client_request_id": body.client_request_id,
        "hits": _hits_to_payload(
            hits,
            mode=mode,
            expand_frame_hits=bool(body.expand_frame_hits),
            pad_before_sec=_bounded_pad_sec(body.pad_before_sec, field_name="pad_before_sec"),
            pad_after_sec=_bounded_pad_sec(body.pad_after_sec, field_name="pad_after_sec"),
            team_play_urls=bool(getattr(body, "team_play_urls", False) or resolved.get("team_play_urls")),
            frame_vectors=frame_vectors if want_frame_vectors else None,
        ),
        "meta": {
            "returned": len(hits),
            "top_k": top_k,
            "score_spread": _score_spread(hits),
            "fetch_top_k": fetch_k,
            "search_precision_mode": resolved["search_precision_mode"],
            "video_discovery_enabled": resolved.get("video_discovery_enabled"),
            "text_enhance": text_enhance,
            "text_enhance_applied": bool(enhance_applied),
            "index_ready": True,
            "global_index_state": snapshot["global_index_state"],
            "search_index_schema_version": snapshot.get("search_index_schema_version"),
            **scope_meta,
            **_skip_edges_meta(config),
        },
    }
    if preview_anchor_sec is not None:
        response["meta"]["preview_anchor_sec"] = preview_anchor_sec
        response["meta"]["crop_locate"] = True
    if resolved["preset_id"]:
        response["preset_id"] = resolved["preset_id"]
        preset = resolved.get("preset") or {}
        if preset.get("name"):
            response["preset_name"] = str(preset.get("name"))
    # score_spread stays on the raw page; kept/dropped describe the collapsed page.
    hits, response["hits"], hit_meta = _finalize_visual_hits(
        body, hits, response["hits"], frame_vectors, config
    )
    response["meta"]["returned"] = len(response["hits"])
    response["meta"].update(hit_meta)
    return response


def _execute_agent_dialogue_search(body: AgentSearchRequest, *, config=None) -> Dict[str, Any]:
    from src.storage.lance_dialogue_search import get_dialogue_index_stats

    cfg = config or load_config()
    query = str(body.query or "").strip()
    if not query:
        raise ValueError("dialogue search requires a non-empty text query")
    query_type = str(body.query_type or "text").strip().lower() or "text"
    if query_type not in {"text", ""}:
        raise ValueError("dialogue search only supports query_type=text")

    top_k = _clamp_top_k(body.top_k)
    scope_video_paths, scope_library_paths = _resolve_agent_search_scope(body, config=cfg)
    fetch_k = _resolve_fetch_top_k_for_paths(
        top_k,
        scope_video_paths,
        scope_library_paths,
        config=cfg,
    )
    dialogue_stats = get_dialogue_index_stats(config=cfg)

    with acquire_search_slot():
        hits, message, matched_by = run_dialogue_search(
            query,
            top_k=top_k,
            scope_video_paths=scope_video_paths,
            scope_library_paths=scope_library_paths,
            min_score=resolve_effective_min_score(
                body.min_score,
                config=cfg,
                search_kind="dialogue",
                search_mode=_resolve_dialogue_match_mode(body),
            ),
            config=cfg,
            match_mode=_resolve_dialogue_match_mode(body),
        )

    scope_meta = _build_scope_meta(
        _scope_from_resolved_paths(scope_video_paths, scope_library_paths),
        config=cfg,
    )
    team_play_urls = _resolve_team_play_urls(body, cfg)
    response = {
        "api_version": API_VERSION,
        "ok": True,
        "query": query,
        "query_type": "text",
        "search_kind": "dialogue",
        "mode": "dialogue",
        "client_request_id": body.client_request_id,
        "hits": _hits_to_payload(
            hits,
            mode="dialogue",
            expand_frame_hits=False,
            pad_before_sec=0.0,
            pad_after_sec=0.0,
            team_play_urls=team_play_urls,
        ),
        "meta": {
            "returned": len(hits),
            "top_k": top_k,
            "fetch_top_k": fetch_k,
            "score_spread": _score_spread(hits),
            "dialogue_index_ready": bool(dialogue_stats.get("dialogue_index_ready")),
            "dialogue_indexed_videos": int(dialogue_stats.get("dialogue_indexed_videos") or 0),
            "dialogue_rows": int(dialogue_stats.get("dialogue_rows") or 0),
            "dialogue_matched_by": matched_by,
            **scope_meta,
        },
    }
    if message:
        response["message"] = message
    response["meta"].update(_nonvisual_hit_meta(body, hits, response["hits"]))
    return response


def _execute_agent_tag_search(body: AgentSearchRequest, *, config=None) -> Dict[str, Any]:
    from src.storage.evidence_tags_store import get_tag_index_stats

    cfg = config or load_config()
    query = str(body.query or "").strip()
    if not query:
        raise ValueError("tag search requires a non-empty text query")
    query_type = str(body.query_type or "text").strip().lower() or "text"
    if query_type not in {"text", ""}:
        raise ValueError("tag search only supports query_type=text")

    top_k = _clamp_top_k(body.top_k)
    scope_video_paths, scope_library_paths = _resolve_agent_search_scope(body, config=cfg)
    fetch_k = _resolve_fetch_top_k_for_paths(
        top_k,
        scope_video_paths,
        scope_library_paths,
        config=cfg,
    )
    tag_stats = get_tag_index_stats(config=cfg)

    with acquire_search_slot():
        hits, message, matched_by = run_tag_search(
            query,
            top_k=top_k,
            scope_video_paths=scope_video_paths,
            scope_library_paths=scope_library_paths,
            min_score=resolve_effective_min_score(
                body.min_score,
                config=cfg,
                search_kind="tags",
            ),
            config=cfg,
            match_mode=_resolve_dialogue_match_mode(body),
        )

    scope_meta = _build_scope_meta(
        _scope_from_resolved_paths(scope_video_paths, scope_library_paths),
        config=cfg,
    )
    team_play_urls = _resolve_team_play_urls(body, cfg)
    response = {
        "api_version": API_VERSION,
        "ok": True,
        "query": query,
        "query_type": "text",
        "search_kind": "tags",
        "mode": "tags",
        "client_request_id": body.client_request_id,
        "hits": _hits_to_payload(
            hits,
            mode="tags",
            expand_frame_hits=False,
            pad_before_sec=0.0,
            pad_after_sec=0.0,
            team_play_urls=team_play_urls,
        ),
        "meta": {
            "returned": len(hits),
            "top_k": top_k,
            "fetch_top_k": fetch_k,
            "score_spread": _score_spread(hits),
            "tag_index_ready": bool(tag_stats.get("tag_index_ready")),
            "tag_indexed_videos": int(tag_stats.get("tag_indexed_videos") or 0),
            "tag_rows": int(tag_stats.get("tag_rows") or 0),
            "tag_matched_by": matched_by,
            **scope_meta,
        },
    }
    if message:
        response["message"] = message
    response["meta"].update(_nonvisual_hit_meta(body, hits, response["hits"]))
    return response


def _merge_search_request(item: AgentSearchRequest, batch: AgentBatchSearchRequest) -> AgentSearchRequest:
    return AgentSearchRequest(
        query=item.query,
        preset_id=item.preset_id,
        query_type=item.query_type,
        image_path=item.image_path,
        image_base64=item.image_base64,
        image_mime=item.image_mime,
        query_vector=item.query_vector,
        embedding_space=item.embedding_space,
        search_kind=item.search_kind if item.search_kind is not None else batch.search_kind,
        top_k=item.top_k if item.top_k is not None else batch.top_k,
        mode=item.mode if item.mode is not None else batch.mode,
        search_mode=item.search_mode,
        min_score=item.min_score if item.min_score is not None else batch.min_score,
        search_precision_mode=(
            item.search_precision_mode
            if item.search_precision_mode is not None
            else batch.search_precision_mode
        ),
        video_discovery_enabled=(
            item.video_discovery_enabled
            if item.video_discovery_enabled is not None
            else batch.video_discovery_enabled
        ),
        text_enhance=(
            item.text_enhance if item.text_enhance is not None else batch.text_enhance
        ),
        match_mode=item.match_mode,
        client_request_id=item.client_request_id,
        scope=item.scope if item.scope is not None else batch.scope,
        expand_frame_hits=(
            item.expand_frame_hits
            if "expand_frame_hits" in item.model_fields_set
            else batch.expand_frame_hits
        ),
        pad_before_sec=(
            item.pad_before_sec
            if "pad_before_sec" in item.model_fields_set
            else batch.pad_before_sec
        ),
        pad_after_sec=(
            item.pad_after_sec
            if "pad_after_sec" in item.model_fields_set
            else batch.pad_after_sec
        ),
        preview_anchor_sec=item.preview_anchor_sec,
        locate_anchor_score=item.locate_anchor_score,
        locate_score_margin=item.locate_score_margin,
        team_play_urls=bool(getattr(item, "team_play_urls", False)),
        return_thumbs=(
            item.return_thumbs
            if "return_thumbs" in item.model_fields_set
            else batch.return_thumbs
        ),
        thumb_max_edge=(
            item.thumb_max_edge
            if "thumb_max_edge" in item.model_fields_set
            else batch.thumb_max_edge
        ),
        thumb_limit=(
            item.thumb_limit
            if "thumb_limit" in item.model_fields_set
            else batch.thumb_limit
        ),
        thumb_mode=(
            item.thumb_mode
            if "thumb_mode" in item.model_fields_set
            else batch.thumb_mode
        ),
        dedupe=item.dedupe if "dedupe" in item.model_fields_set else batch.dedupe,
    )


def _expand_image_folder(folder: str) -> List[AgentSearchRequest]:
    normalized = os.path.normpath(os.path.abspath(os.path.expanduser(str(folder).strip())))
    if not os.path.isdir(normalized):
        raise ValueError(f"image_folder is not a directory: {folder}")

    items = []
    for name in sorted(os.listdir(normalized)):
        path = os.path.join(normalized, name)
        if not os.path.isfile(path):
            continue
        if os.path.splitext(name)[1].lower() not in _BATCH_IMAGE_EXTENSIONS:
            continue
        items.append(
            AgentSearchRequest(
                query=path,
                query_type="image_path",
                client_request_id=name,
            )
        )
    return items


def _resolve_batch_queries(body: AgentBatchSearchRequest) -> List[AgentSearchRequest]:
    expanded = list(body.queries or [])
    if body.image_folder:
        expanded.extend(_expand_image_folder(body.image_folder))
    if not expanded:
        raise ValueError("Provide at least one entry in queries or a non-empty image_folder.")
    if len(expanded) > MAX_BATCH_QUERIES:
        raise ValueError(f"Batch size exceeds limit ({MAX_BATCH_QUERIES}).")
    return [_merge_search_request(item, body) for item in expanded]


# HTTPException raised by search internals (e.g. embedding_space_mismatch) must
# be visible in the batch loop; empty tuple when FastAPI is unavailable.
_HTTP_EXCEPTION_TYPES = (HTTPException,) if HTTPException is not None else ()


def _batch_item_error(
    item: AgentSearchRequest,
    code: str,
    message: str,
    *,
    query_type: Optional[str] = None,
    mode: Optional[str] = None,
) -> Dict[str, Any]:
    return {
        "ok": False,
        "client_request_id": item.client_request_id,
        "query": item.query or item.preset_id,
        "preset_id": item.preset_id,
        "query_type": query_type or item.query_type,
        "mode": mode,
        "hits": [],
        "error": {"code": code, "message": message},
    }


def _hit_shot_start(hit: Mapping[str, Any]) -> tuple[str, float]:
    window = hit.get("clip_window") if isinstance(hit.get("clip_window"), dict) else {}
    path = str(hit.get("video_path") or "").strip()
    if window.get("raw_start_sec") is not None:
        start = float(window["raw_start_sec"])
    else:
        start = float(hit.get("start_sec") or 0.0)
    return path, start


def _apply_batch_cross_dedupe(results: List[Dict[str, Any]], *, enabled: bool) -> Dict[str, Any]:
    """Drop a hit that already appeared as a kept shot on an earlier query in this batch."""
    from src.services.manifest_export_service import dedupe_counts, same_shot_start

    if not enabled:
        input_n = sum(int((row.get("meta") or {}).get("input") or len(row.get("hits") or [])) for row in results if row.get("ok"))
        kept_n = sum(len(row.get("hits") or []) for row in results if row.get("ok"))
        return dedupe_counts(input_count=input_n, kept_count=kept_n, dedupe=False)

    seen: List[tuple[str, float]] = []
    input_n = 0
    kept_n = 0
    for row in results:
        if not row.get("ok"):
            continue
        hits = list(row.get("hits") or [])
        meta = row.setdefault("meta", {})
        page_input = int(meta.get("input") if meta.get("input") is not None else len(hits))
        input_n += page_input
        kept_hits: List[Dict[str, Any]] = []
        for hit in hits:
            path, start = _hit_shot_start(hit)
            if path and any(
                same_shot_start(path, start, seen_path, seen_start) for seen_path, seen_start in seen
            ):
                continue
            kept_hits.append(hit)
            if path:
                seen.append((path, start))
        row["hits"] = kept_hits
        meta["input"] = page_input
        meta["kept"] = len(kept_hits)
        meta["dropped"] = max(0, page_input - len(kept_hits))
        meta["dedupe"] = True
        meta["returned"] = len(kept_hits)
        kept_n += len(kept_hits)
    counts = dedupe_counts(input_count=input_n, kept_count=kept_n, dedupe=True)
    counts["dedupe_scope"] = "batch"
    return counts


def execute_agent_batch_search(body: AgentBatchSearchRequest) -> Dict[str, Any]:
    from .errors import SearchEngineBusyError

    queries = _resolve_batch_queries(body)
    config = load_config()
    default_mode = _normalize_mode(body.mode)
    snapshot = _index_snapshot(default_mode, config=config)
    if _scope_request_is_explicit(body.scope):
        batch_scope = body.scope
    else:
        batch_video_paths, batch_library_paths = _resolve_default_active_scope(config=config)
        batch_scope = _scope_from_resolved_paths(batch_video_paths, batch_library_paths)
    if not _search_index_ready_for_request(default_mode, batch_scope, config=config):
        raise IndexNotReadyError("Search index is not ready. Sync the library in VideoSeek first.")

    results = []
    succeeded = 0
    failed = 0
    for item in queries:
        try:
            payload = execute_agent_search(item)
            payload["ok"] = True
            results.append(payload)
            succeeded += 1
        except (IndexNotReadyError, SearchEngineBusyError):
            # Same status codes as /search — never bury these in 200 ok:false.
            raise
        except _HTTP_EXCEPTION_TYPES as exc:
            detail = getattr(exc, "detail", None)
            code = ""
            if isinstance(detail, dict) and isinstance(detail.get("error"), dict):
                code = str(detail["error"].get("code") or "").strip()
            if code == "embedding_space_mismatch" and item.query_vector is not None:
                # The client-encoded vector is unusable on this server; retry the
                # item with the raw query so the server encodes it itself.
                retry_item = item.model_copy(
                    update={"query_vector": None, "embedding_space": None}
                )
                try:
                    payload = execute_agent_search(retry_item)
                    payload["ok"] = True
                    results.append(payload)
                    succeeded += 1
                    continue
                except (IndexNotReadyError, SearchEngineBusyError):
                    raise
                except Exception as retry_exc:
                    if not body.continue_on_error:
                        raise
                    failed += 1
                    results.append(_batch_item_error(item, "query_failed", str(retry_exc)))
                    continue
            if not body.continue_on_error:
                raise
            failed += 1
            results.append(_batch_item_error(item, code or "query_failed", str(exc)))
        except ValueError as exc:
            if not body.continue_on_error:
                raise
            failed += 1
            results.append(_batch_item_error(item, "invalid_request", str(exc)))
        except Exception as exc:
            if not body.continue_on_error:
                # Match /search: outer handler maps this to HTTP 422 query_failed.
                raise
            failed += 1
            results.append(_batch_item_error(item, "query_failed", str(exc)))

    batch_dedupe = bool(getattr(body, "dedupe", True))
    dedupe_meta = _apply_batch_cross_dedupe(results, enabled=batch_dedupe)

    payload = {
        "api_version": API_VERSION,
        "ok": failed == 0,
        "results": results,
        "meta": {
            "total": len(queries),
            "processed": len(results),
            "succeeded": succeeded,
            "failed": failed,
            "index_ready": True,
            "global_index_state": snapshot["global_index_state"],
            "continue_on_error": bool(body.continue_on_error),
            **dedupe_meta,
        },
    }
    if body.export is not None:
        payload = _attach_batch_search_export(payload, body, mode=default_mode)
    return payload
