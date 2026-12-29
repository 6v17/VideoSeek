from __future__ import annotations

import json
import os
import threading
import time
from collections import deque
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence

from src.app.config import load_config
from src.app.logging_utils import get_logger
from src.core.understanding.pipeline import UnderstandingPipeline
from src.core.understanding.base import UnderstandingStoppedError
from src.domain.evidence_bundle import (
    EVIDENCE_BUNDLE_SCHEMA_VERSION,
    evidence_bundle_to_dict,
    validate_evidence_bundle,
)
from src.services.understanding_paths import (
    get_evidence_motion_dir,
    get_evidence_path,
    get_evidence_root,
    get_evidence_summaries_dir,
    get_evidence_tags_dir,
    get_evidence_videos_dir,
    get_legacy_evidence_path,
    iter_evidence_candidate_paths,
)
from src.services.understanding_resource_service import (
    SPLIT_UNDERSTANDING_MODES,
    UNDERSTANDING_MODE_MOTION,
    UNDERSTANDING_MODE_SUMMARY,
    UNDERSTANDING_MODE_TAGS,
    get_active_understanding_profile,
    get_remote_vlm_concurrency,
    get_remote_vlm_settings,
    get_understanding_resource_status,
    load_profile_manifest,
    normalize_understanding_mode,
)
from src.storage.asset_store import load_model_metadata
from src.storage.config_store import get_active_embedding_spec, get_active_model_profile
from src.storage.video_identity import canonicalize_library_path

logger = get_logger("understanding.service")


class UnderstandingGenerationError(RuntimeError):
    """Raised when evidence generation cannot proceed."""


def _config_with_understanding_mode(config: Mapping[str, Any] | None, mode: str | None) -> dict[str, Any]:
    cfg = dict(config or load_config())
    understanding = dict(cfg.get("understanding") or {})
    remote_vlm = dict(understanding.get("remote_vlm") or {})
    resolved = normalize_understanding_mode(mode or remote_vlm.get("understanding_mode") or UNDERSTANDING_MODE_TAGS)
    remote_vlm["understanding_mode"] = resolved
    understanding["remote_vlm"] = remote_vlm
    cfg["understanding"] = understanding
    return cfg


_worker_pipelines: dict[int, UnderstandingPipeline] = {}
_worker_pipelines_lock = threading.Lock()


class CaptionConcurrencyController:
    """Adaptive in-flight limit for caption/VLM requests (min 1 .. max from config)."""

    _FAST_RATIO = 0.25
    _SLOW_RATIO = 0.65
    _SUCCESS_STREAK_TO_INCREASE = 2

    def __init__(
        self,
        max_concurrency: int,
        *,
        timeout_sec: float = 120.0,
        penalize_slow_success: bool = True,
        start_concurrency: int | None = None,
    ):
        max_value = max(1, min(4, int(max_concurrency)))
        self.max_concurrency = max_value
        self.min_concurrency = 1
        default_start = min(2, max_value) if max_value > 1 else 1
        if start_concurrency is not None:
            default_start = max(1, min(max_value, int(start_concurrency)))
        self.current_concurrency = default_start
        self._timeout_sec = max(5.0, float(timeout_sec))
        self._penalize_slow_success = bool(penalize_slow_success)
        self._success_streak = 0
        self._lock = threading.Lock()

    @property
    def fast_threshold_sec(self) -> float:
        return max(8.0, self._timeout_sec * self._FAST_RATIO)

    @property
    def slow_threshold_sec(self) -> float:
        return max(self.fast_threshold_sec + 1.0, self._timeout_sec * self._SLOW_RATIO)

    def active_limit(self) -> int:
        with self._lock:
            return self.current_concurrency

    def note_success(self, elapsed_sec: float) -> None:
        with self._lock:
            previous = self.current_concurrency
            elapsed = max(0.0, float(elapsed_sec))
            if self._penalize_slow_success and elapsed >= self.slow_threshold_sec:
                self._success_streak = 0
                self._decrease_locked()
            elif elapsed <= self.fast_threshold_sec:
                self._success_streak += 1
                if self._success_streak >= self._SUCCESS_STREAK_TO_INCREASE:
                    self._increase_locked()
                    self._success_streak = 0
            else:
                self._success_streak = 0
            self._log_change(previous)

    def note_failure(self) -> None:
        with self._lock:
            previous = self.current_concurrency
            self._success_streak = 0
            self._decrease_locked()
            self._log_change(previous)

    def note_empty_result(self) -> None:
        with self._lock:
            previous = self.current_concurrency
            self._success_streak = 0
            self._decrease_locked()
            self._log_change(previous)

    def _increase_locked(self) -> None:
        self.current_concurrency = min(self.max_concurrency, self.current_concurrency + 1)

    def _decrease_locked(self) -> None:
        self.current_concurrency = max(self.min_concurrency, self.current_concurrency - 1)

    def _log_change(self, previous: int) -> None:
        if self.current_concurrency != previous:
            logger.info(
                "Caption concurrency adjusted: %s -> %s (max %s)",
                previous,
                self.current_concurrency,
                self.max_concurrency,
            )


def _get_worker_pipeline(
    *,
    profile_manifest: Mapping[str, Any],
    config: Mapping[str, Any],
    model_dir: str | None,
) -> UnderstandingPipeline:
    thread_id = threading.get_ident()
    with _worker_pipelines_lock:
        pipeline = _worker_pipelines.get(thread_id)
        if pipeline is None:
            output_mode = normalize_understanding_mode(
                dict(dict(config.get("understanding") or {}).get("remote_vlm") or {}).get(
                    "understanding_mode"
                )
            )
            pipeline = UnderstandingPipeline(
                profile_manifest,
                model_dir=model_dir,
                config=config,
                output_mode=output_mode,
            )
            _worker_pipelines[thread_id] = pipeline
        return pipeline


def _close_worker_pipelines() -> None:
    with _worker_pipelines_lock:
        for pipeline in _worker_pipelines.values():
            try:
                pipeline.close()
            except Exception as exc:
                logger.warning("Failed to close understanding worker pipeline: %s", exc)
        _worker_pipelines.clear()


def _run_single_chunk(
    *,
    chunk_index: int,
    chunk: Mapping[str, Any],
    video_path: str,
    profile_manifest: Mapping[str, Any],
    config: Mapping[str, Any],
    model_dir: str | None,
    should_stop_callback=None,
    sample_strategy: str | None = None,
) -> dict[str, Any]:
    if should_stop_callback and should_stop_callback():
        raise UnderstandingStoppedError("Evidence generation stopped by user")
    pipeline = _get_worker_pipeline(
        profile_manifest=profile_manifest,
        config=config,
        model_dir=model_dir,
    )
    return pipeline.run_chunk(
        video_path=video_path,
        chunk=chunk,
        chunk_index=chunk_index,
        should_stop_callback=should_stop_callback,
        sample_strategy=sample_strategy,
    )


def _process_completed_chunk(
    *,
    video_id: str,
    chunk_index: int,
    result: Mapping[str, Any],
    total: int,
    completed: dict[int, dict[str, Any]],
    state_lock: threading.Lock,
    video_context: Mapping[str, Any],
    profile_id: str,
    checkpoint_pipeline: UnderstandingPipeline,
    config: Mapping[str, Any],
    generated_at: str | None,
) -> str:
    with state_lock:
        completed[chunk_index] = dict(result)
        return _checkpoint_evidence_bundle(
            video_id,
            video_context=video_context,
            profile_id=profile_id,
            pipeline=checkpoint_pipeline,
            completed=completed,
            chunk_total=total,
            config=config,
            generation_status="in_progress",
            generated_at=generated_at,
            mode=dict(dict(config.get("understanding") or {}).get("remote_vlm") or {}).get(
                "understanding_mode"
            ),
        )


def _motion_cache_chunk_payload(
    chunk_index: int,
    chunk: Mapping[str, Any],
    cached: Mapping[str, Any],
    profile_manifest: Mapping[str, Any],
) -> dict[str, Any]:
    """Build an evidence chunk from a source-level VLM cache hit."""
    from src.services.understanding_tags import format_motion_cap_text

    start = float(chunk.get("start", 0.0) or 0.0)
    end = float(chunk.get("end", start) or start)
    component_id = "vision/image_caption/remote"
    for step in profile_manifest.get("pipeline") or []:
        if (
            isinstance(step, Mapping)
            and str(step.get("step") or "") == "image_caption"
            and str(step.get("component") or "").strip()
        ):
            component_id = str(step.get("component"))
            break
    visible = str(cached.get("visible") or "").strip()
    change = str(cached.get("change") or "").strip()
    text = format_motion_cap_text(visible, change)
    return {
        "chunk_index": int(chunk_index),
        "start_sec": start,
        "end_sec": end,
        "sample": {"timestamp_sec": round((start + end) / 2.0, 3), "strategy": "vlm_cache"},
        "tags": [],
        "evidence": {
            "vision": {
                "image_caption": {
                    "source": component_id,
                    "text": text,
                    "raw_text": text,
                    "tags": [],
                    "visible": visible,
                    "change": change,
                    "inferred": "",
                    "inferred_weight": 0.0,
                }
            },
            "audio": {},
        },
    }


def _cache_motion_note(
    payload: Mapping[str, Any],
) -> tuple[str, str] | None:
    """Return the parsed motion note when a chunk payload is worth caching."""
    vision = dict(dict(payload.get("evidence") or {}).get("vision") or {})
    caption = dict(vision.get("image_caption") or {})
    if caption.get("parse_failed"):
        return None
    visible = str(caption.get("visible") or "").strip()
    change = str(caption.get("change") or "").strip()
    if not (visible or change):
        text = str(caption.get("text") or "").strip()
        if not text:
            return None
        return text, ""
    return visible, change


def _run_pending_chunks(
    *,
    video_id: str,
    video_context: Mapping[str, Any],
    chunks: list[Mapping[str, Any]],
    profile_manifest: Mapping[str, Any],
    profile_id: str,
    checkpoint_pipeline: UnderstandingPipeline,
    config: Mapping[str, Any],
    model_dir: str | None,
    completed: dict[int, dict[str, Any]],
    total: int,
    generated_at: str | None,
    should_stop_callback=None,
    chunk_completed_callback=None,
    only_indices: set[int] | None = None,
    dense_indices: set[int] | None = None,
    on_chunk_payload=None,
) -> str:
    pending_indices = [
        index
        for index in range(total)
        if index not in completed and (only_indices is None or index in only_indices)
    ]
    if not pending_indices:
        return ""

    max_concurrency = get_remote_vlm_concurrency(config)
    remote_vlm = get_remote_vlm_settings(config)
    video_path = str(video_context["video_path"])
    output_path = ""
    state_lock = threading.Lock()

    def _emit_resumed_chunks() -> None:
        if not chunk_completed_callback:
            return
        for chunk_index in sorted(completed.keys()):
            chunk_completed_callback(chunk_index, total, completed[chunk_index])

    def _handle_chunk_done(chunk_index: int, result: dict[str, Any]) -> None:
        nonlocal output_path
        # Empty / failed chunks must not enter `completed` or the checkpoint —
        # otherwise UI reports success, resume skips them, and retry stays dead.
        if not chunk_payload_has_evidence(result):
            logger.warning(
                "Refusing to checkpoint empty evidence chunk %s for %s",
                chunk_index,
                video_id,
            )
            return
        checkpoint_path = _process_completed_chunk(
            video_id=video_id,
            chunk_index=chunk_index,
            result=result,
            total=total,
            completed=completed,
            state_lock=state_lock,
            video_context=video_context,
            profile_id=profile_id,
            checkpoint_pipeline=checkpoint_pipeline,
            config=config,
            generated_at=generated_at,
        )
        if checkpoint_path:
            output_path = checkpoint_path
        if callable(on_chunk_payload):
            on_chunk_payload(chunk_index, result)
        if chunk_completed_callback:
            chunk_completed_callback(chunk_index, total, result)

    def _sample_strategy(chunk_index: int) -> str | None:
        if dense_indices and chunk_index in dense_indices:
            from src.core.understanding.pipeline import KEYFRAME_STRATEGY_INTERIOR_QUAD

            return KEYFRAME_STRATEGY_INTERIOR_QUAD
        return None

    def _run_sequential() -> None:
        _emit_resumed_chunks()
        for chunk_index in pending_indices:
            if should_stop_callback and should_stop_callback():
                break
            for attempt in range(1, 4):
                if should_stop_callback and should_stop_callback():
                    break
                result = dict(
                    _run_single_chunk(
                        chunk_index=chunk_index,
                        chunk=chunks[chunk_index],
                        video_path=video_path,
                        profile_manifest=profile_manifest,
                        config=config,
                        model_dir=model_dir,
                        should_stop_callback=should_stop_callback,
                        sample_strategy=_sample_strategy(chunk_index),
                    )
                )
                if chunk_payload_has_evidence(result):
                    _handle_chunk_done(chunk_index, result)
                    break
                if attempt < 3 and not (should_stop_callback and should_stop_callback()):
                    logger.warning(
                        "Understanding chunk %s returned empty evidence (attempt %s/3)",
                        chunk_index,
                        attempt,
                    )
                    continue
                logger.warning(
                    "Understanding chunk %s empty after retries",
                    chunk_index,
                )

    if max_concurrency <= 1:
        _run_sequential()
        return output_path

    from src.services.understanding_resource_service import (
        REMOTE_VLM_MODE_CLOUD,
        normalize_remote_vlm_provider_mode,
    )

    cloud_vlm = normalize_remote_vlm_provider_mode(remote_vlm.get("provider_mode")) == REMOTE_VLM_MODE_CLOUD
    cloud_start = min(max_concurrency, 3) if cloud_vlm and max_concurrency > 1 else None
    controller = CaptionConcurrencyController(
        max_concurrency,
        timeout_sec=float(remote_vlm.get("timeout_sec", 120) or 120),
        penalize_slow_success=not cloud_vlm,
        start_concurrency=cloud_start,
    )
    logger.info(
        "Running understanding evidence for %s with adaptive caption concurrency (max=%s, start=%s, pending=%s)",
        video_id,
        max_concurrency,
        controller.active_limit(),
        len(pending_indices),
    )
    _emit_resumed_chunks()
    stop_event = threading.Event()
    pending_queue: deque[int] = deque(pending_indices)
    retry_counts: dict[int, int] = {}
    in_flight: dict[Future, tuple[int, float]] = {}

    def _should_stop() -> bool:
        return stop_event.is_set() or bool(should_stop_callback and should_stop_callback())

    def _worker(chunk_index: int) -> tuple[int, dict[str, Any] | None, float, Exception | None]:
        started = time.monotonic()
        if _should_stop():
            return chunk_index, None, 0.0, None
        try:
            result = _run_single_chunk(
                chunk_index=chunk_index,
                chunk=chunks[chunk_index],
                video_path=video_path,
                profile_manifest=profile_manifest,
                config=config,
                model_dir=model_dir,
                should_stop_callback=_should_stop,
                sample_strategy=_sample_strategy(chunk_index),
            )
            return chunk_index, dict(result), time.monotonic() - started, None
        except UnderstandingStoppedError:
            stop_event.set()
            return chunk_index, None, time.monotonic() - started, None
        except Exception as exc:
            return chunk_index, None, time.monotonic() - started, exc

    def _schedule_more(executor: ThreadPoolExecutor) -> None:
        while pending_queue and len(in_flight) < controller.active_limit() and not _should_stop():
            chunk_index = pending_queue.popleft()
            future = executor.submit(_worker, chunk_index)
            in_flight[future] = (chunk_index, time.monotonic())

    def _retry_or_drop(result_index: int, *, reason: str) -> None:
        attempts = retry_counts.get(result_index, 0) + 1
        retry_counts[result_index] = attempts
        if attempts <= 2 and not _should_stop():
            pending_queue.appendleft(result_index)
            logger.warning(
                "Understanding chunk %s %s (attempt %s/2)",
                result_index,
                reason,
                attempts,
            )
        else:
            logger.warning(
                "Understanding chunk %s %s after retries",
                result_index,
                reason,
            )

    executor = ThreadPoolExecutor(max_workers=max_concurrency, thread_name_prefix="understanding-chunk")
    try:
        _schedule_more(executor)
        while in_flight:
            if _should_stop():
                stop_event.set()
            done, _pending = wait(in_flight.keys(), timeout=0.2, return_when=FIRST_COMPLETED)
            if not done:
                continue
            for future in done:
                chunk_index, _started = in_flight.pop(future)
                try:
                    result_index, result, elapsed, error = future.result()
                except Exception as exc:
                    result_index, result, elapsed, error = chunk_index, None, 0.0, exc

                if error is not None:
                    controller.note_failure()
                    _retry_or_drop(result_index, reason=f"failed: {error}")
                    continue

                if result is None:
                    continue

                if chunk_payload_has_evidence(result):
                    controller.note_success(elapsed)
                    _handle_chunk_done(result_index, result)
                else:
                    controller.note_empty_result()
                    _retry_or_drop(result_index, reason="returned empty evidence")

            _schedule_more(executor)
    finally:
        stop_event.set()
        executor.shutdown(wait=True, cancel_futures=True)
        _close_worker_pipelines()

    return output_path

def _atomic_write_json(path: str, payload: Mapping[str, Any]) -> None:
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    temp_path = f"{path}.tmp"
    with open(temp_path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
    os.replace(temp_path, path)


def _utc_timestamp() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def chunk_payload_has_evidence(payload: Mapping[str, Any] | None) -> bool:
    if not isinstance(payload, dict):
        return False
    tags = [str(item).strip() for item in list(payload.get("tags") or []) if str(item or "").strip()]
    if tags:
        return True
    evidence = dict(payload.get("evidence") or {})
    vision = dict(evidence.get("vision") or {})
    caption = str(dict(vision.get("image_caption") or {}).get("text", "") or "").strip()
    return bool(caption)


def _index_chunk_payloads(chunks: list[Any] | None) -> dict[int, dict[str, Any]]:
    indexed: dict[int, dict[str, Any]] = {}
    for item in chunks or []:
        if not isinstance(item, dict):
            continue
        try:
            chunk_index = int(item.get("chunk_index", -1))
        except (TypeError, ValueError):
            continue
        if chunk_index < 0:
            continue
        indexed[chunk_index] = dict(item)
    return indexed


def chunk_meta_matches_payload(
    chunk_meta: Mapping[str, Any],
    payload: Mapping[str, Any],
    chunk_index: int,
) -> bool:
    """True when evidence row still lines up with the current index chunk times.

    Chunk index alone is not a stable key after re-chunking; UI and tag projection
    must use the same timing check as resume.
    """
    if int(payload.get("chunk_index", -1)) != int(chunk_index):
        return False
    try:
        from src.core.semantic_chunking import chunk_end_matches

        start = float(chunk_meta.get("start", 0.0))
        end = float(chunk_meta.get("end", start))
        return abs(float(payload.get("start_sec", -1)) - start) < 0.05 and chunk_end_matches(
            end, payload.get("end_sec", -1)
        )
    except (TypeError, ValueError):
        return False


# Backward-compatible private alias.
_chunk_meta_matches_payload = chunk_meta_matches_payload


def _load_resumable_chunk_payloads(
    existing_bundle: Mapping[str, Any] | None,
    chunks: list[Mapping[str, Any]],
) -> dict[int, dict[str, Any]]:
    indexed = _index_chunk_payloads(list((existing_bundle or {}).get("chunks") or []))
    resumable: dict[int, dict[str, Any]] = {}
    for chunk_index, chunk_meta in enumerate(chunks):
        payload = indexed.get(chunk_index)
        if payload is None:
            continue
        if not chunk_meta_matches_payload(chunk_meta, payload, chunk_index):
            logger.warning(
                "Skipping stale evidence chunk %s for video; index chunk timing changed",
                chunk_index,
            )
            continue
        if chunk_payload_has_evidence(payload):
            resumable[chunk_index] = payload
    return resumable


def _ordered_chunk_payloads(completed: Mapping[int, Mapping[str, Any]]) -> list[dict[str, Any]]:
    return [dict(completed[index]) for index in sorted(completed.keys())]


def _build_chunk_source_payload(config: Mapping[str, Any]) -> dict[str, str]:
    search_profile = get_active_model_profile(config=config)
    embedding_spec = get_active_embedding_spec(config=config)
    runtime = dict(search_profile.get("runtime") or {})
    search_variant = str(runtime.get("model_variant", "") or search_profile.get("model_variant", "") or "").strip()
    if not search_variant:
        search_variant = "vit-base-patch32"
    return {
        "search_profile_id": str(embedding_spec.get("model_id", "") or search_profile.get("id", "") or ""),
        "search_provider": str(search_profile.get("provider", "") or embedding_spec.get("provider", "") or ""),
        "search_variant": search_variant,
    }


def _assemble_evidence_payload(
    *,
    video_context: Mapping[str, Any],
    profile_id: str,
    pipeline: UnderstandingPipeline,
    chunk_payloads: list[Mapping[str, Any]],
    config: Mapping[str, Any],
    generation_status: str,
    chunk_total: int,
    summary_payload: Mapping[str, Any] | None = None,
    generated_at: str | None = None,
) -> dict[str, Any]:
    provenance = {
        "understanding_profile_id": profile_id,
        "components": pipeline.component_map(),
        "chunk_source": _build_chunk_source_payload(config),
        "keyframe_strategy": pipeline.keyframe_strategy,
        "generated_at": str(generated_at or _utc_timestamp()),
        "updated_at": _utc_timestamp(),
        "generation_status": str(generation_status or "completed"),
        "chunk_total": int(chunk_total),
        "chunks_completed": len(chunk_payloads),
    }
    components_map = provenance["components"]
    if any(
        str(key) == "image_caption" and "remote" in str(value).lower()
        for key, value in components_map.items()
    ):
        from src.services.understanding_resource_service import get_remote_vlm_settings

        remote_model = str(get_remote_vlm_settings(config).get("model") or "").strip()
        if remote_model:
            provenance["remote_vlm_model"] = remote_model
    payload: dict[str, Any] = {
        "schema_version": EVIDENCE_BUNDLE_SCHEMA_VERSION,
        "video": {
            "video_id": str(video_context["video_id"]),
            "video_path": str(video_context["video_path"]),
            "video_rel_path": str(video_context.get("video_rel_path", "") or ""),
            "library_path": str(video_context.get("library_path", "") or ""),
            "duration_sec": video_context.get("duration_sec"),
            "source_exists": bool(video_context.get("source_exists", True)),
        },
        "provenance": provenance,
        "chunks": list(chunk_payloads),
    }
    if summary_payload:
        payload["summary"] = dict(summary_payload)
    validate_evidence_bundle(payload)
    return payload


def _serialize_evidence_payload(payload: Mapping[str, Any]) -> dict[str, Any]:
    bundle = validate_evidence_bundle(payload)
    output = evidence_bundle_to_dict(bundle)
    provenance = dict(output.get("provenance") or {})
    raw_provenance = dict(payload.get("provenance") or {})
    for key in ("generation_status", "chunk_total", "chunks_completed", "updated_at"):
        if key in raw_provenance:
            provenance[key] = raw_provenance[key]
    output["provenance"] = provenance
    return output


def write_evidence_bundle(
    video_id: str,
    payload: Mapping[str, Any],
    *,
    config=None,
    mode: str | None = None,
) -> str:
    cfg = _config_with_understanding_mode(config, mode)
    output_mode = normalize_understanding_mode(
        mode
        or dict(dict(cfg.get("understanding") or {}).get("remote_vlm") or {}).get("understanding_mode")
        or UNDERSTANDING_MODE_TAGS
    )
    path = get_evidence_path(video_id, config=cfg, mode=output_mode)
    serialized = _serialize_evidence_payload(payload)
    provenance = dict(serialized.get("provenance") or {})
    provenance["understanding_mode"] = output_mode
    serialized["provenance"] = provenance
    _atomic_write_json(path, serialized)
    # Tag search projection is manual ("同步到搜索"); JSON remains the source of truth.
    return path


def _checkpoint_evidence_bundle(
    video_id: str,
    *,
    video_context: Mapping[str, Any],
    profile_id: str,
    pipeline: UnderstandingPipeline,
    completed: Mapping[int, Mapping[str, Any]],
    chunk_total: int,
    config: Mapping[str, Any],
    generation_status: str,
    generated_at: str | None = None,
    mode: str | None = None,
) -> str:
    payload = _assemble_evidence_payload(
        video_context=video_context,
        profile_id=profile_id,
        pipeline=pipeline,
        chunk_payloads=_ordered_chunk_payloads(completed),
        config=config,
        generation_status=generation_status,
        chunk_total=chunk_total,
        generated_at=generated_at,
    )
    return write_evidence_bundle(video_id, payload, config=config, mode=mode)


def resolve_video_context(video_id: str, config=None, *, probe_duration: bool = True) -> dict[str, Any]:
    from src.services.search_scope import iter_indexed_video_entries

    video_text = str(video_id or "").strip()
    if not video_text:
        raise UnderstandingGenerationError("video_id is required")

    cfg = dict(config or load_config())
    meta = load_model_metadata(config=cfg)
    matches: list[dict[str, Any]] = []
    for library_path, library_data in (meta.get("libraries") or {}).items():
        if not isinstance(library_data, dict):
            continue
        files = library_data.get("files") or {}
        if not isinstance(files, dict):
            continue
        root = os.path.normpath(str(library_path))
        for rel_path, info in files.items():
            if not isinstance(info, dict):
                continue
            if str(info.get("vid", "") or "").strip() != video_text:
                continue
            video_path = os.path.normpath(os.path.join(root, str(rel_path)))
            matches.append(
                {
                    "video_id": video_text,
                    "video_path": video_path,
                    "video_rel_path": str(rel_path),
                    "library_path": root,
                    "asset_state": str(info.get("asset_state", "") or "").strip().lower(),
                    "source_exists": os.path.isfile(video_path),
                }
            )
    chosen = _prefer_existing_video_match(matches)
    if chosen is not None:
        if probe_duration:
            from src.media.probe import get_video_duration_seconds

            duration_sec = get_video_duration_seconds(chosen["video_path"])
        else:
            duration_sec = None
        chosen["duration_sec"] = float(duration_sec) if duration_sec is not None else None
        return chosen

    for abs_path, candidate_id, info in iter_indexed_video_entries(meta):
        if candidate_id != video_text:
            continue
        if probe_duration:
            from src.media.probe import get_video_duration_seconds

            duration_sec = get_video_duration_seconds(abs_path)
        else:
            duration_sec = None
        library_path = ""
        video_rel_path = ""
        for root, library_data in (meta.get("libraries") or {}).items():
            files = (library_data or {}).get("files") or {}
            for rel_path, file_info in files.items():
                if str((file_info or {}).get("vid", "") or "").strip() == video_text:
                    library_path = os.path.normpath(str(root))
                    video_rel_path = str(rel_path)
                    break
            if library_path:
                break
        return {
            "video_id": video_text,
            "video_path": os.path.normpath(abs_path),
            "video_rel_path": video_rel_path,
            "library_path": library_path,
            "duration_sec": float(duration_sec) if duration_sec is not None else None,
            "source_exists": os.path.isfile(abs_path),
            "asset_state": str(info.get("asset_state", "") or "").strip().lower(),
        }

    raise UnderstandingGenerationError(f"Video not found in library metadata: {video_text}")


def resolve_current_media_path(
    video_id: str,
    *,
    stored: str = "",
    config=None,
) -> str:
    """Return a path that still exists after the library file was renamed or moved."""
    preferred = os.path.normpath(str(stored or "").strip())
    if preferred and os.path.isfile(preferred):
        return preferred
    vid = str(video_id or "").strip()
    if not vid:
        return preferred
    try:
        context = resolve_video_context(vid, config=config, probe_duration=False)
    except Exception:
        return preferred
    living = os.path.normpath(str(context.get("video_path") or "").strip())
    if living and os.path.isfile(living):
        return living
    return preferred


def _prefer_existing_video_match(matches: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not matches:
        return None
    living = [item for item in matches if item.get("source_exists")]
    pool = living or matches
    pool.sort(
        key=lambda item: (
            os.path.isabs(str(item.get("video_rel_path") or "")),
            len(str(item.get("video_rel_path") or "")),
        )
    )
    return dict(pool[0])


_READY_VIDEO_ENTRIES_CACHE: dict[tuple, tuple[float, tuple[dict[str, Any], ...]]] = {}


def invalidate_ready_video_entries_cache() -> None:
    _READY_VIDEO_ENTRIES_CACHE.clear()


def list_ready_video_entries(
    *,
    library_path: str | None = None,
    config=None,
    check_exists: bool = False,
) -> list[dict[str, Any]]:
    """List indexed-ready videos for pickers — meta ∩ Lance ids (optional path exists)."""
    from src.services.library_service import list_libraries
    from src.storage.config_store import get_local_model_asset_dirs
    from src.storage.lance_search_index import (
        lance_state_mtime as _lance_state_mtime,
        get_lance_indexed_video_ids,
        lance_search_is_ready,
    )

    cfg = dict(config or load_config())
    target_library = canonicalize_library_path(library_path) if library_path else ""
    profile_base_dir = os.path.normpath(get_local_model_asset_dirs(config=cfg)["base_dir"])
    lance_ready = lance_search_is_ready(profile_base_dir)
    state_mtime = _lance_state_mtime(profile_base_dir) if lance_ready else 0.0
    cache_key = (profile_base_dir, target_library, bool(check_exists), float(state_mtime))
    cached = _READY_VIDEO_ENTRIES_CACHE.get(cache_key)
    if cached is not None and cached[0] == float(state_mtime):
        return [dict(item) for item in cached[1]]

    lance_ids = get_lance_indexed_video_ids(profile_base_dir) if lance_ready else frozenset()

    ready_entries: list[dict[str, Any]] = []
    for library_path_key, library_data in list_libraries().items():
        entry_library = canonicalize_library_path(str(library_path_key or ""))
        if not entry_library:
            continue
        if target_library and entry_library != target_library:
            continue
        files = library_data.get("files", {}) if isinstance(library_data, dict) else {}
        for rel_path, info in files.items():
            if not isinstance(info, dict):
                continue
            video_id = str(info.get("vid", "") or "").strip()
            if not video_id or video_id not in lance_ids:
                continue
            rel = str(rel_path or "").strip()
            if not rel:
                continue
            video_path = os.path.normpath(os.path.join(entry_library, rel))
            if check_exists and not os.path.exists(video_path):
                continue
            ready_entries.append(
                {
                    "library_path": entry_library,
                    "video_rel_path": rel,
                    "video_id": video_id,
                    "source_exists": (not check_exists) or os.path.exists(video_path),
                    "asset_state": "ready",
                    "video_path": video_path,
                }
            )
    ready_entries = _collapse_duplicate_ready_video_entries(ready_entries)
    ready_entries.sort(key=lambda item: (item["library_path"], item["video_rel_path"]))
    _READY_VIDEO_ENTRIES_CACHE[cache_key] = (float(state_mtime), tuple(dict(item) for item in ready_entries))
    return ready_entries


def _collapse_duplicate_ready_video_entries(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep living files when the same video_id still has a renamed/missing row."""
    grouped: dict[str, list[dict[str, Any]]] = {}
    for entry in entries:
        video_id = str(entry.get("video_id") or "").strip()
        if not video_id:
            continue
        grouped.setdefault(video_id, []).append(entry)
    collapsed: list[dict[str, Any]] = []
    for items in grouped.values():
        if len(items) <= 1:
            collapsed.extend(items)
            continue
        living = [item for item in items if os.path.isfile(str(item.get("video_path") or ""))]
        collapsed.extend(living or items)
    return collapsed


def build_evidence_bundle_payload(
    *,
    video_context: Mapping[str, Any],
    chunks: list[Mapping[str, Any]],
    profile_manifest: Mapping[str, Any],
    profile_id: str,
    config=None,
    should_stop_callback=None,
    chunk_completed_callback=None,
    mode: str | None = None,
) -> dict[str, Any]:
    cfg = _config_with_understanding_mode(config, mode)
    output_mode = normalize_understanding_mode(
        dict(dict(cfg.get("understanding") or {}).get("remote_vlm") or {}).get("understanding_mode")
    )
    pipeline = UnderstandingPipeline(profile_manifest, config=cfg, output_mode=output_mode)
    try:
        chunk_payloads = pipeline.run_video_chunks(
            video_path=str(video_context["video_path"]),
            chunks=chunks,
            should_stop_callback=should_stop_callback,
            chunk_completed_callback=chunk_completed_callback,
        )
    finally:
        pipeline.close()

    if should_stop_callback and should_stop_callback():
        raise UnderstandingStoppedError("Evidence generation stopped by user")

    payload = _assemble_evidence_payload(
        video_context=video_context,
        profile_id=profile_id,
        pipeline=pipeline,
        chunk_payloads=chunk_payloads,
        config=cfg,
        generation_status="completed",
        chunk_total=len(chunk_payloads),
    )
    return payload


def _run_video_evidence_generation(
    *,
    video_id: str,
    video_context: Mapping[str, Any],
    chunks: list[Mapping[str, Any]],
    profile_manifest: Mapping[str, Any],
    profile_id: str,
    config: Mapping[str, Any],
    model_dir: str | None = None,
    should_stop_callback=None,
    chunk_completed_callback=None,
    mode: str | None = None,
    chunk_indices: Sequence[int] | None = None,
    dense_chunk_indices: Sequence[int] | None = None,
    force_chunk_indices: Sequence[int] | None = None,
) -> dict[str, Any]:
    cfg = _config_with_understanding_mode(config, mode)
    output_mode = normalize_understanding_mode(
        dict(dict(cfg.get("understanding") or {}).get("remote_vlm") or {}).get("understanding_mode")
    )
    total = len(chunks)
    existing_bundle = load_evidence_bundle(video_id, config=cfg, mode=output_mode) or {}
    generated_at = str(dict(existing_bundle.get("provenance") or {}).get("generated_at", "") or "").strip() or None
    completed = _load_resumable_chunk_payloads(existing_bundle, chunks)
    resumed_count = len(completed)
    only_indices: set[int] | None = None
    dense_indices: set[int] | None = None
    if chunk_indices:
        only_indices = set()
        for raw_index in chunk_indices:
            try:
                index = int(raw_index)
            except (TypeError, ValueError):
                continue
            if 0 <= index < total:
                only_indices.add(index)
        if not only_indices:
            return {
                "video_id": video_id,
                "evidence_path": "",
                "chunk_count": 0,
                "chunk_total": 0,
                "understanding_profile_id": profile_id,
                "understanding_mode": output_mode,
                "stopped": False,
                "resumed_from": resumed_count,
                "partial": True,
            }
    if dense_chunk_indices:
        dense_indices = set()
        for raw_index in dense_chunk_indices:
            try:
                index = int(raw_index)
            except (TypeError, ValueError):
                continue
            if only_indices is not None and index not in only_indices:
                continue
            if 0 <= index < total:
                dense_indices.add(index)
        if not dense_indices:
            dense_indices = None
    force_indices: set[int] = set()
    if force_chunk_indices:
        for raw_index in force_chunk_indices:
            try:
                index = int(raw_index)
            except (TypeError, ValueError):
                continue
            if 0 <= index < total:
                force_indices.add(index)
        if force_indices:
            if only_indices is None:
                only_indices = set(force_indices)
            else:
                only_indices.update(force_indices)
            for index in force_indices:
                completed.pop(index, None)
            resumed_count = len(completed)

    cache_fp = ""
    cache_stamp = ""
    cache_rows: list[dict[str, Any]] = []
    cache_enabled = output_mode == UNDERSTANDING_MODE_MOTION
    cache_video_path = str(video_context.get("video_path") or "")
    if cache_enabled:
        try:
            from src.services import vlm_shot_cache

            cache_fp = vlm_shot_cache.vlm_fingerprint(cfg)
            cache_stamp = vlm_shot_cache.source_stamp(cache_video_path)
            entries = vlm_shot_cache.load_entries(video_id, config=cfg)
            if entries and cache_fp:
                for index, chunk in enumerate(chunks):
                    if index in completed or index in force_indices:
                        continue
                    if dense_indices and index in dense_indices:
                        # Climax windows ask for the four-frame grid; a cached
                        # single-frame note would quietly downgrade them.
                        continue
                    if only_indices is not None and index not in only_indices:
                        continue
                    start = float(chunk.get("start", 0.0) or 0.0)
                    end = float(chunk.get("end", start) or start)
                    hit = vlm_shot_cache.lookup(entries, start, end, cache_fp, stamp=cache_stamp)
                    if hit is None:
                        continue
                    completed[index] = _motion_cache_chunk_payload(index, chunk, hit, profile_manifest)
        except Exception as exc:
            logger.debug("VLM shot cache unavailable for %s: %s", video_id, exc)
            cache_fp = ""

    if resumed_count:
        logger.info(
            "Resuming understanding evidence for %s: %s/%s chunks already saved",
            video_id,
            resumed_count,
            total,
        )

    def _collect_cache_note(chunk_index: int, payload: Mapping[str, Any]) -> None:
        if not cache_enabled or not cache_fp:
            return
        note = _cache_motion_note(payload)
        if note is None:
            return
        chunk = chunks[chunk_index] if 0 <= chunk_index < len(chunks) else {}
        try:
            src_in = round(float(chunk.get("start", 0.0) or 0.0), 3)
            src_out = round(float(chunk.get("end", src_in) or src_in), 3)
        except (TypeError, ValueError):
            return
        cache_rows.append(
            {
                "src_in": src_in,
                "src_out": src_out,
                "visible": note[0],
                "change": note[1],
            }
        )

    pipeline = UnderstandingPipeline(
        profile_manifest, model_dir=model_dir, config=cfg, output_mode=output_mode
    )
    output_path = ""
    try:
        try:
            output_path = _run_pending_chunks(
                video_id=video_id,
                video_context=video_context,
                chunks=chunks,
                profile_manifest=profile_manifest,
                profile_id=profile_id,
                checkpoint_pipeline=pipeline,
                config=cfg,
                model_dir=model_dir,
                completed=completed,
                total=total,
                generated_at=generated_at,
                should_stop_callback=should_stop_callback,
                chunk_completed_callback=chunk_completed_callback,
                only_indices=only_indices,
                dense_indices=dense_indices,
                on_chunk_payload=_collect_cache_note,
            )
        finally:
            if cache_rows and cache_fp:
                try:
                    vlm_shot_cache.store_entries(
                        video_id,
                        cache_video_path,
                        cache_rows,
                        cache_fp,
                        stamp=cache_stamp,
                        config=cfg,
                    )
                except Exception as exc:
                    logger.debug("VLM shot cache write failed for %s: %s", video_id, exc)

        saved_count = len(completed)
        if only_indices is not None:
            missing_requested = [index for index in sorted(only_indices) if index not in completed]
            stopped = bool(missing_requested) or bool(should_stop_callback and should_stop_callback())
            # Partial refill must not demote a full bundle; mark completed when every chunk is present.
            all_done = (not stopped) and total > 0 and all(index in completed for index in range(total))
            if all_done:
                chunk_payloads = [completed[index] for index in range(total)]
                final_payload = _assemble_evidence_payload(
                    video_context=video_context,
                    profile_id=profile_id,
                    pipeline=pipeline,
                    chunk_payloads=chunk_payloads,
                    config=cfg,
                    generation_status="completed",
                    chunk_total=total,
                    generated_at=generated_at,
                )
                output_path = write_evidence_bundle(
                    video_id, final_payload, config=cfg, mode=output_mode
                )
            elif saved_count > 0 and not output_path:
                output_path = _checkpoint_evidence_bundle(
                    video_id,
                    video_context=video_context,
                    profile_id=profile_id,
                    pipeline=pipeline,
                    completed=completed,
                    chunk_total=total,
                    config=cfg,
                    generation_status="in_progress",
                    generated_at=generated_at,
                    mode=output_mode,
                )
            return {
                "video_id": video_id,
                "evidence_path": output_path,
                "chunk_count": len(only_indices) - len(missing_requested),
                "chunk_total": len(only_indices),
                "understanding_profile_id": profile_id,
                "understanding_mode": output_mode,
                "stopped": stopped,
                "resumed_from": resumed_count,
                "partial": not all_done,
            }
        stopped = bool(should_stop_callback and should_stop_callback()) or saved_count < total
        if stopped:
            if saved_count > 0 and not output_path:
                output_path = _checkpoint_evidence_bundle(
                    video_id,
                    video_context=video_context,
                    profile_id=profile_id,
                    pipeline=pipeline,
                    completed=completed,
                    chunk_total=total,
                    config=cfg,
                    generation_status="in_progress",
                    generated_at=generated_at,
                    mode=output_mode,
                )
            return {
                "video_id": video_id,
                "evidence_path": output_path,
                "chunk_count": saved_count,
                "chunk_total": total,
                "understanding_profile_id": profile_id,
                "understanding_mode": output_mode,
                "stopped": True,
                "resumed_from": resumed_count,
            }

        chunk_payloads = [completed[index] for index in range(total)]
        final_payload = _assemble_evidence_payload(
            video_context=video_context,
            profile_id=profile_id,
            pipeline=pipeline,
            chunk_payloads=chunk_payloads,
            config=cfg,
            generation_status="completed",
            chunk_total=total,
            generated_at=generated_at,
        )
        output_path = write_evidence_bundle(
            video_id, final_payload, config=cfg, mode=output_mode
        )
        return {
            "video_id": video_id,
            "evidence_path": output_path,
            "chunk_count": total,
            "chunk_total": total,
            "understanding_profile_id": profile_id,
            "understanding_mode": output_mode,
            "stopped": False,
            "resumed_from": resumed_count,
            "caption_concurrency": get_remote_vlm_concurrency(cfg),
        }
    finally:
        pipeline.close()
        _close_worker_pipelines()


def _read_evidence_json_file(path: str) -> dict[str, Any] | None:
    if not path or not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
    except Exception as _swallowed:
        from src.app.logging_utils import note_swallowed
        note_swallowed(_swallowed, 'src/services/understanding_service.py:1076')
        return None
    if not isinstance(payload, dict):
        return None
    return payload


def load_evidence_bundle(
    video_id: str,
    *,
    config=None,
    mode: str | None = None,
    allow_cross_mode: bool = False,
) -> dict[str, Any] | None:
    """Load mode-specific evidence.

    Tags, summaries, and motion notes are sibling stores. Legacy ``evidence/videos``
    is only used when no split store has a file yet (pre-migration data).
    Motion never falls back to legacy (old midpoint tags are not motion evidence).
    """
    cfg = dict(config or load_config())
    resolved_mode = normalize_understanding_mode(
        mode
        or dict(dict(cfg.get("understanding") or {}).get("remote_vlm") or {}).get("understanding_mode")
        or UNDERSTANDING_MODE_TAGS
    )
    primary_path = get_evidence_path(video_id, config=cfg, mode=resolved_mode)
    payload = _read_evidence_json_file(primary_path)
    if payload is not None:
        return payload

    if allow_cross_mode:
        for path in iter_evidence_candidate_paths(video_id, config=cfg, mode=resolved_mode):
            payload = _read_evidence_json_file(path)
            if payload is not None:
                return payload
        return None

    if resolved_mode == UNDERSTANDING_MODE_MOTION:
        return None

    if any(
        os.path.isfile(get_evidence_path(video_id, config=cfg, mode=sibling))
        for sibling in SPLIT_UNDERSTANDING_MODES
        if sibling != resolved_mode
    ):
        return None
    return _read_evidence_json_file(get_legacy_evidence_path(video_id, config=cfg))

def _evidence_payload_is_complete(payload: Mapping[str, Any] | None) -> bool:
    """True when provenance says generation finished with all chunks present."""
    if not isinstance(payload, Mapping):
        return False
    provenance = payload.get("provenance")
    if not isinstance(provenance, Mapping):
        # Legacy files without provenance were written as finished products.
        return True
    status = str(provenance.get("generation_status") or "").strip().lower()
    if status and status != "completed":
        return False
    try:
        chunk_total = int(provenance.get("chunk_total") or 0)
    except (TypeError, ValueError):
        chunk_total = 0
    try:
        chunks_completed = int(provenance.get("chunks_completed") or 0)
    except (TypeError, ValueError):
        chunks_completed = 0
    if chunk_total > 0 and chunks_completed < chunk_total:
        return False
    chunks = payload.get("chunks")
    if chunk_total > 0 and isinstance(chunks, list) and len(chunks) < chunk_total:
        return False
    return True


def evidence_exists_for_video(
    video_id: str,
    *,
    config=None,
    mode: str | None = None,
) -> bool:
    """Return True when this mode already has usable completed evidence on disk.

    Mirrors ``load_evidence_bundle`` path selection, but also requires
    ``generation_status == completed`` (and chunk counts when present) so
    interrupted ``in_progress`` files are treated as resumable, not done.
    """
    cfg = dict(config or load_config())
    resolved_mode = normalize_understanding_mode(mode or UNDERSTANDING_MODE_TAGS)
    primary = get_evidence_path(video_id, config=cfg, mode=resolved_mode)
    if os.path.isfile(primary):
        return _evidence_payload_is_complete(_read_evidence_json_file(primary))
    if resolved_mode == UNDERSTANDING_MODE_MOTION:
        return False
    if any(
        os.path.isfile(get_evidence_path(video_id, config=cfg, mode=sibling))
        for sibling in SPLIT_UNDERSTANDING_MODES
        if sibling != resolved_mode
    ):
        return False
    legacy = get_legacy_evidence_path(video_id, config=cfg)
    if not os.path.isfile(legacy):
        return False
    return _evidence_payload_is_complete(_read_evidence_json_file(legacy))

def generate_evidence_for_video(
    video_id: str,
    *,
    config=None,
    model_dir: str | None = None,
    should_stop_callback=None,
    chunk_completed_callback=None,
    mode: str | None = None,
    chunk_indices: Sequence[int] | None = None,
    dense_chunk_indices: Sequence[int] | None = None,
    force_chunk_indices: Sequence[int] | None = None,
) -> dict[str, Any]:
    from src.services.indexing_service import load_video_chunks_by_id

    cfg = _config_with_understanding_mode(config, mode)
    status = get_understanding_resource_status(config=cfg, model_dir=model_dir)
    if not status.get("understanding_ready"):
        missing = ", ".join(status.get("missing_components") or [])
        raise UnderstandingGenerationError(
            f"Understanding resources are not ready (missing: {missing or 'unknown'})"
        )

    video_context = resolve_video_context(video_id, config=cfg)
    if not video_context.get("source_exists"):
        raise UnderstandingGenerationError(f"Video source file is missing: {video_context.get('video_path')}")

    chunks = load_video_chunks_by_id(video_id, cfg)
    if not chunks:
        raise UnderstandingGenerationError(f"No semantic chunks available for video: {video_id}")

    profile = get_active_understanding_profile(config=cfg)
    profile_id = str(profile.get("id", "") or "").strip()
    profile_manifest = dict(profile.get("manifest") or load_profile_manifest(profile_id, model_dir=model_dir))

    return _run_video_evidence_generation(
        video_id=video_id,
        video_context=video_context,
        chunks=chunks,
        profile_manifest=profile_manifest,
        profile_id=profile_id,
        config=cfg,
        model_dir=model_dir,
        should_stop_callback=should_stop_callback,
        chunk_completed_callback=chunk_completed_callback,
        mode=mode,
        chunk_indices=chunk_indices,
        dense_chunk_indices=dense_chunk_indices,
        force_chunk_indices=force_chunk_indices,
    )


def generate_evidence_batch(
    *,
    target_lib: str | None = None,
    config=None,
    model_dir: str | None = None,
    progress_callback=None,
    should_stop_callback=None,
    chunk_completed_callback=None,
    mode: str | None = None,
    skip_existing: bool = True,
    video_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Queue videos and process them one-by-one for the given understanding mode."""
    from src.services.library_service import list_libraries

    cfg = _config_with_understanding_mode(config, mode)
    output_mode = normalize_understanding_mode(
        mode
        or dict(dict(cfg.get("understanding") or {}).get("remote_vlm") or {}).get("understanding_mode")
        or UNDERSTANDING_MODE_TAGS
    )
    status = get_understanding_resource_status(config=cfg, model_dir=model_dir)
    if not status.get("understanding_ready"):
        missing = ", ".join(status.get("missing_components") or [])
        raise UnderstandingGenerationError(
            f"Understanding resources are not ready (missing: {missing or 'unknown'})"
        )

    requested_ids = [str(item or "").strip() for item in list(video_ids or []) if str(item or "").strip()]
    jobs: list[tuple[str, dict[str, Any]]] = []
    if requested_ids:
        for video_id in requested_ids:
            try:
                context = resolve_video_context(video_id, config=cfg, probe_duration=False)
            except Exception as exc:
                logger.warning("Skip batch video %s: %s", video_id, exc)
                continue
            jobs.append(
                (
                    str(context.get("library_path", "") or ""),
                    {
                        "video_id": video_id,
                        "library_path": str(context.get("library_path", "") or ""),
                        "video_rel_path": str(context.get("video_rel_path", "") or ""),
                    },
                )
            )
    else:
        if target_lib:
            library_paths = [canonicalize_library_path(target_lib)]
        else:
            library_paths = sorted(str(path) for path in list_libraries().keys())
        for library_path in library_paths:
            for entry in list_ready_video_entries(library_path=library_path, config=cfg):
                jobs.append((library_path, entry))

    if skip_existing:
        filtered: list[tuple[str, dict[str, Any]]] = []
        for library_path, entry in jobs:
            video_id = str(entry.get("video_id", "") or "").strip()
            if not video_id:
                continue
            if evidence_exists_for_video(video_id, config=cfg, mode=output_mode):
                continue
            filtered.append((library_path, entry))
        jobs = filtered

    generated: list[dict[str, Any]] = []
    errors: list[str] = []
    skipped_existing = 0
    stopped = False
    total = len(jobs)

    for index, (_library_path, entry) in enumerate(jobs):
        if should_stop_callback and should_stop_callback():
            stopped = True
            break
        video_id = str(entry.get("video_id", "") or "").strip()
        if not video_id:
            continue
        if progress_callback:
            progress = min(99, int((index / total) * 100)) if total else 0
            progress_callback(progress, video_id, index + 1, total)
        try:
            generated.append(
                generate_evidence_for_video(
                    video_id,
                    config=cfg,
                    model_dir=model_dir,
                    mode=output_mode,
                    should_stop_callback=should_stop_callback,
                    chunk_completed_callback=chunk_completed_callback,
                )
            )
        except UnderstandingStoppedError:
            stopped = True
            break
        except Exception as exc:
            logger.warning("Evidence generation failed for %s: %s", video_id, exc)
            errors.append(f"{video_id}: {exc}")

    if progress_callback and not stopped:
        progress_callback(100, "", total, total)

    return {
        "target_lib": canonicalize_library_path(target_lib) if target_lib else "",
        "understanding_mode": output_mode,
        "generated": generated,
        "errors": errors,
        "requested_count": total,
        "generated_count": len(generated),
        "error_count": len(errors),
        "skipped_existing": skipped_existing,
        "stopped": stopped,
        "batch": True,
    }


def generate_evidence_for_library(
    library_path: str,
    *,
    config=None,
    model_dir: str | None = None,
    progress_callback=None,
    should_stop_callback=None,
) -> dict[str, Any]:
    result = generate_evidence_batch(
        target_lib=library_path,
        config=config,
        model_dir=model_dir,
        progress_callback=progress_callback,
        should_stop_callback=should_stop_callback,
    )
    return {
        "library_path": canonicalize_library_path(library_path),
        "generated": result.get("generated") or [],
        "errors": result.get("errors") or [],
        "requested_count": int(result.get("requested_count", 0) or 0),
        "generated_count": int(result.get("generated_count", 0) or 0),
        "stopped": bool(result.get("stopped")),
    }


def _component_short_name(component_id: str) -> str:
    text = str(component_id or "").strip()
    if not text:
        return ""
    return text.rsplit("/", 1)[-1]


def _read_evidence_file_summary(evidence_path: str) -> dict[str, Any]:
    if not os.path.isfile(evidence_path):
        return {}
    try:
        with open(evidence_path, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
    except Exception:
        return {"load_error": True}

    if not isinstance(payload, dict):
        return {"load_error": True}

    provenance = dict(payload.get("provenance") or {})
    chunk_source = dict(provenance.get("chunk_source") or {})
    components = dict(provenance.get("components") or {})
    video = dict(payload.get("video") or {})
    caption_id = str(components.get("image_caption", "") or "").strip()
    other_ids = [
        str(value).strip()
        for key, value in components.items()
        if key != "image_caption" and str(value or "").strip()
    ]
    clip_model = str(chunk_source.get("search_variant", "") or "").strip()
    if not clip_model:
        clip_model = str(chunk_source.get("search_profile_id", "") or "").strip()

    video_path = str(video.get("video_path", "") or "").strip()
    source_exists = video.get("source_exists")
    if source_exists is None and video_path:
        source_exists = os.path.isfile(video_path)

    return {
        "video_id": str(video.get("video_id", "") or "").strip(),
        "video_path": video_path,
        "library_path": str(video.get("library_path", "") or "").strip(),
        "video_rel_path": str(video.get("video_rel_path", "") or "").strip(),
        "source_exists": bool(source_exists),
        "clip_model": clip_model,
        "search_provider": str(chunk_source.get("search_provider", "") or "").strip(),
        "caption_model": _component_short_name(caption_id),
        "other_models": ", ".join(_component_short_name(item) or item for item in other_ids),
        "understanding_profile_id": str(provenance.get("understanding_profile_id", "") or "").strip(),
        "generated_at": str(provenance.get("generated_at", "") or "").strip(),
        "chunk_count": len(payload.get("chunks") or []),
        "load_error": False,
    }


def list_local_evidence_details(*, config=None, mode: str | None = None) -> dict[str, Any]:
    from src.services.library_service import list_local_vector_details

    cfg = dict(config or load_config())
    mode_filter = normalize_understanding_mode(mode) if mode else None
    evidence_dirs = [
        ("tags", os.path.normpath(get_evidence_tags_dir(config=cfg))),
        ("summaries", os.path.normpath(get_evidence_summaries_dir(config=cfg))),
        ("motion", os.path.normpath(get_evidence_motion_dir(config=cfg))),
        ("legacy", os.path.normpath(get_evidence_videos_dir(config=cfg))),
    ]
    if mode_filter == UNDERSTANDING_MODE_TAGS:
        evidence_dirs = [evidence_dirs[0], evidence_dirs[3]]
    elif mode_filter == UNDERSTANDING_MODE_SUMMARY:
        evidence_dirs = [evidence_dirs[1], evidence_dirs[3]]
    elif mode_filter == UNDERSTANDING_MODE_MOTION:
        evidence_dirs = [evidence_dirs[2]]
    library_by_video_id: dict[str, dict[str, Any]] = {}
    for item in list_local_vector_details(validate_contents=False).get("entries") or []:
        video_id = str(item.get("video_id", "") or "").strip()
        if video_id:
            library_by_video_id[video_id] = dict(item)

    entries: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str]] = set()
    split_video_ids: set[str] = set()
    for store_kind, evidence_dir in evidence_dirs:
        if not os.path.isdir(evidence_dir):
            continue
        for name in sorted(os.listdir(evidence_dir)):
            if not str(name).lower().endswith(".json"):
                continue
            evidence_file = os.path.normpath(os.path.join(evidence_dir, name))
            if not os.path.isfile(evidence_file):
                continue

            video_id = os.path.splitext(name)[0]
            summary = _read_evidence_file_summary(evidence_file)
            if not video_id:
                video_id = str(summary.get("video_id", "") or "").strip()
            if store_kind == "legacy" and video_id in split_video_ids:
                # Prefer the new tags/summaries file over the old combined one.
                continue
            dedupe_key = (video_id, store_kind)
            if dedupe_key in seen_keys:
                continue
            seen_keys.add(dedupe_key)
            if store_kind in {"tags", "summaries", "motion"} and video_id:
                split_video_ids.add(video_id)
            library_item = library_by_video_id.get(video_id, {})

            library_path = str(summary.get("library_path", "") or library_item.get("library_path", "") or "")
            video_rel_path = str(summary.get("video_rel_path", "") or library_item.get("video_rel_path", "") or "")
            source_exists = summary.get("source_exists")
            if source_exists is False and library_item:
                source_exists = bool(library_item.get("source_exists", False))
            elif summary.get("load_error"):
                source_exists = bool(library_item.get("source_exists", False))
            else:
                source_exists = bool(source_exists)

            if summary.get("load_error"):
                evidence_state = "invalid"
            else:
                evidence_state = "ready"

            entries.append(
                {
                    "library_path": library_path,
                    "video_rel_path": video_rel_path,
                    "video_id": video_id,
                    "source_exists": source_exists,
                    "asset_state": str(library_item.get("asset_state", "") or "").strip().lower(),
                    "evidence_file": evidence_file,
                    "evidence_store": store_kind,
                    "evidence_exists": True,
                    "evidence_state": evidence_state,
                    "clip_model": str(summary.get("clip_model", "") or ""),
                    "search_provider": str(summary.get("search_provider", "") or ""),
                    "caption_model": str(summary.get("caption_model", "") or ""),
                    "other_models": str(summary.get("other_models", "") or ""),
                    "understanding_profile_id": str(summary.get("understanding_profile_id", "") or ""),
                    "generated_at": str(summary.get("generated_at", "") or ""),
                    "chunk_count": int(summary.get("chunk_count", 0) or 0),
                }
            )

    count = len(entries)
    return {
        "evidence_dir": os.path.normpath(get_evidence_root(config=cfg)),
        "mode": mode_filter or "",
        "entries": entries,
        "total_entries": count,
        "evidence_count": count,
    }


def _evidence_file_paths(video_id: str, *, config=None) -> list[str]:
    paths: list[str] = []
    for mode in SPLIT_UNDERSTANDING_MODES:
        for base_path in iter_evidence_candidate_paths(video_id, config=config, mode=mode):
            paths.append(base_path)
            paths.append(f"{base_path}.tmp")
            root, _ext = os.path.splitext(base_path)
            paths.append(root + ".edits.json")
            paths.append(root + ".edits.json.tmp")
    return [os.path.normpath(path) for path in paths]


def _remove_paths(paths: list[str]) -> tuple[list[str], list[str]]:
    removed: list[str] = []
    errors: list[str] = []
    for path in paths:
        if not path or not os.path.isfile(path):
            continue
        try:
            os.remove(path)
            removed.append(path)
        except Exception as exc:
            logger.warning("Failed to delete evidence path %s: %s", path, exc)
            errors.append(f"{path}: {exc}")
    return removed, errors


remove_paths = _remove_paths


def delete_evidence_for_video(video_id: str, *, config=None) -> bool:
    removed, _errors = _remove_paths(_evidence_file_paths(video_id, config=config))
    try:
        from src.storage.evidence_tags_store import delete_video_tags

        delete_video_tags(str(video_id or "").strip(), config=config)
    except Exception:
        logger.exception("Failed to delete projected evidence tags for %s", video_id)
    return bool(removed)


def delete_evidence_for_videos(video_ids: list[str], *, config=None) -> dict[str, Any]:
    deleted: list[str] = []
    errors: list[str] = []
    for video_id in video_ids:
        video_text = str(video_id or "").strip()
        if not video_text:
            continue
        removed, item_errors = _remove_paths(_evidence_file_paths(video_text, config=config))
        errors.extend(item_errors)
        try:
            from src.storage.evidence_tags_store import delete_video_tags

            delete_video_tags(video_text, config=config)
        except Exception:
            logger.exception("Failed to delete projected evidence tags for %s", video_text)
        if removed:
            deleted.append(video_text)
    return {
        "deleted": deleted,
        "errors": errors,
        "deleted_count": len(deleted),
    }


def clear_all_evidence(*, config=None) -> dict[str, Any]:
    cfg = dict(config or load_config())
    try:
        from src.storage.evidence_tags_store import clear_all_tag_rows

        clear_all_tag_rows(config=cfg)
    except Exception:
        logger.exception("Failed to clear projected evidence tags")
    evidence_root = os.path.normpath(get_evidence_root(config=cfg))
    folders = [
        os.path.normpath(get_evidence_tags_dir(config=cfg)),
        os.path.normpath(get_evidence_summaries_dir(config=cfg)),
        os.path.normpath(get_evidence_motion_dir(config=cfg)),
        os.path.normpath(get_evidence_videos_dir(config=cfg)),
        evidence_root,
    ]
    deleted: list[str] = []
    errors: list[str] = []

    targets: list[str] = []
    seen_folders: set[str] = set()
    for folder in folders:
        key = os.path.normcase(folder)
        if key in seen_folders:
            continue
        seen_folders.add(key)
        if not os.path.isdir(folder):
            continue
        for name in sorted(os.listdir(folder)):
            path = os.path.join(folder, name)
            if os.path.isfile(path):
                targets.append(path)

    removed, errors = _remove_paths(targets)
    deleted.extend(os.path.basename(path) for path in removed)
    return {
        "deleted": deleted,
        "errors": errors,
        "deleted_count": len(removed),
    }
