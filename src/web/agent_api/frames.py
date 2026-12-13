"""Single-frame extract for Agent API (JPEG base64)."""

from __future__ import annotations

import base64
import os
import time
from typing import Any, Dict, List, Optional

from .constants import API_VERSION
from .schemas import AgentBatchFrameExtractRequest, AgentFrameExtractRequest

DEFAULT_FRAME_MAX_EDGE = 1280
_MIN_FRAME_MAX_EDGE = 64
_MAX_FRAME_MAX_EDGE = 1920
_JPEG_QUALITY = 85
MAX_BATCH_FRAME_EXTRACT = 16
DEFAULT_SEARCH_THUMB_EDGE = 320
_MAX_SEARCH_THUMB_EDGE = 640
_SEARCH_THUMB_JPEG_QUALITY = 80
DEFAULT_SEARCH_THUMB_COUNT = 4
MAX_SEARCH_THUMBS = 16
DEFAULT_SEARCH_THUMB_MODE = "single"
_STRIP_MIN_SPAN_SEC = 0.5
_STRIP_MERGE_GAP_SEC = 0.25


def _require_indexed_video_path(video_path: str) -> str:
    """Resolve ``video_path`` only when it belongs to an indexed (or subtitle) library."""
    raw = str(video_path or "").strip()
    if not raw:
        raise FileNotFoundError("video_path does not exist")
    from src.services.search_scope import (
        load_searchable_path_index,
        load_subtitle_searchable_path_index,
        normalize_scope_path,
    )

    try:
        key = normalize_scope_path(os.path.abspath(os.path.expanduser(raw)))
    except (OSError, ValueError) as exc:
        raise FileNotFoundError(f"video_path does not exist: {video_path}") from exc

    for loader in (load_searchable_path_index, load_subtitle_searchable_path_index):
        index = loader()
        canonical = index.by_normalized_path.get(key)
        if canonical and os.path.isfile(canonical):
            return canonical
    raise FileNotFoundError(f"video_path does not exist: {video_path}")


def _clamp_max_edge(max_edge: Optional[int]) -> int:
    if max_edge is None:
        return DEFAULT_FRAME_MAX_EDGE
    try:
        value = int(max_edge)
    except (TypeError, ValueError) as exc:
        raise ValueError("max_edge must be an integer") from exc
    return max(_MIN_FRAME_MAX_EDGE, min(_MAX_FRAME_MAX_EDGE, value))


def clamp_search_thumb_limit(limit: Optional[int]) -> int:
    """How many distinct shots get a picture. Omitted requests stay at four."""
    if limit is None:
        return DEFAULT_SEARCH_THUMB_COUNT
    try:
        value = int(limit)
    except (TypeError, ValueError) as exc:
        raise ValueError("thumb_limit must be an integer") from exc
    return max(1, min(MAX_SEARCH_THUMBS, value))


def clamp_search_thumb_edge(max_edge: Optional[int]) -> int:
    """Longest edge for a search thumbnail. Smaller than a full extract frame."""
    if max_edge is None:
        return DEFAULT_SEARCH_THUMB_EDGE
    try:
        value = int(max_edge)
    except (TypeError, ValueError) as exc:
        raise ValueError("thumb_max_edge must be an integer") from exc
    return max(_MIN_FRAME_MAX_EDGE, min(_MAX_SEARCH_THUMB_EDGE, value))


def normalize_search_thumb_mode(mode: Optional[str]) -> str:
    text = str(mode or "").strip().lower()
    if not text:
        return DEFAULT_SEARCH_THUMB_MODE
    if text not in {"single", "strip"}:
        raise ValueError("thumb_mode must be single or strip")
    return text


def strip_sample_times(
    start_sec: float, end_sec: float, peak_sec: float, *, duration_sec: Optional[float] = None
) -> List[tuple[str, float]]:
    """Chronological start/peak/end timestamps inside a span, keeping the scoring frame."""
    start = max(0.0, float(start_sec))
    end = float(end_sec)
    peak = max(0.0, float(peak_sec))
    if end - start < _STRIP_MIN_SPAN_SEC:
        return [("peak", peak)]
    eps = min(0.05, (end - start) * 0.05)
    tail = max(start, end - eps)
    if duration_sec is not None and float(duration_sec) > 0:
        tail = min(tail, max(start, float(duration_sec) - 0.25))
    points = [
        ("start", start + eps),
        ("peak", min(max(peak, start), end)),
        ("end", tail),
    ]
    points.sort(key=lambda item: item[1])
    merged: List[tuple[str, float]] = []
    for label, time_sec in points:
        if merged and time_sec - merged[-1][1] < _STRIP_MERGE_GAP_SEC:
            if label == "peak":
                merged[-1] = ("peak", time_sec)
            continue
        merged.append((label, time_sec))
    return merged


def _encode_jpeg(frame) -> Optional[bytes]:
    import cv2

    ok, buffer = cv2.imencode(
        ".jpg",
        frame,
        [int(cv2.IMWRITE_JPEG_QUALITY), _SEARCH_THUMB_JPEG_QUALITY],
    )
    if not ok or buffer is None:
        return None
    return buffer.tobytes()


def encode_search_thumb(video_path: str, time_sec: float, max_edge: int) -> Optional[Dict[str, Any]]:
    """One confirmation JPEG. A miss returns None so the search result still stands."""
    from src.media.thumbnail import get_single_thumbnail

    frame = get_single_thumbnail(str(video_path or ""), max(0.0, float(time_sec)))
    if frame is None or getattr(frame, "size", 0) == 0:
        return None
    frame = _resize_bgr(frame, int(max_edge))
    raw = _encode_jpeg(frame)
    if raw is None:
        return None
    height, width = int(frame.shape[0]), int(frame.shape[1])
    return {
        "thumb_base64": base64.b64encode(raw).decode("ascii"),
        "thumb_width": width,
        "thumb_height": height,
        "thumb_time_sec": max(0.0, float(time_sec)),
    }


def encode_search_thumb_strip(
    video_path: str, times: List[tuple[str, float]], max_edge: int
) -> Optional[Dict[str, Any]]:
    """Horizontal filmstrip with per-panel ASCII timestamps. One VideoCapture for local files."""
    import cv2

    from src.media.thumbnail import draw_top_caption_bar, get_single_thumbnail, read_captured_frame

    path = str(video_path or "")
    if not path or len(times) < 2:
        return None
    frames: List[Any] = [None] * len(times)
    if not path.lower().startswith(("http://", "https://")):
        capture = cv2.VideoCapture(path)
        try:
            if capture.isOpened():
                for index, (_label, time_sec) in enumerate(times):
                    frame, _landed = read_captured_frame(capture, cv2, time_sec)
                    if frame is not None and getattr(frame, "size", 0) > 0:
                        frames[index] = frame
        finally:
            capture.release()
    for index, (_label, time_sec) in enumerate(times):
        if frames[index] is None:
            frame = get_single_thumbnail(path, max(0.0, float(time_sec)))
            if frame is not None and getattr(frame, "size", 0) > 0:
                frames[index] = frame
    panels = [
        draw_top_caption_bar(_resize_bgr(frames[index], int(max_edge)), f"{label} {time_sec:.1f}s")
        for index, (label, time_sec) in enumerate(times)
        if frames[index] is not None
    ]
    if not panels:
        return None
    height = min(int(panel.shape[0]) for panel in panels)
    resized = []
    for panel in panels:
        if int(panel.shape[0]) == height:
            resized.append(panel)
        else:
            width = max(1, int(round(panel.shape[1] * (height / float(panel.shape[0])))))
            resized.append(cv2.resize(panel, (width, height), interpolation=cv2.INTER_AREA))
    strip = cv2.hconcat(resized)
    raw = _encode_jpeg(strip)
    if raw is None:
        return None
    peak_time = next((t for label, t in times if label == "peak"), times[0][1])
    return {
        "thumb_base64": base64.b64encode(raw).decode("ascii"),
        "thumb_width": int(strip.shape[1]),
        "thumb_height": int(strip.shape[0]),
        "thumb_time_sec": max(0.0, float(peak_time)),
        "thumb_mode": "strip",
        "thumb_times_sec": [round(float(t), 3) for _label, t in times],
    }


def _resize_bgr(frame, max_edge: int):
    import cv2

    height, width = int(frame.shape[0]), int(frame.shape[1])
    longest = max(height, width)
    if longest <= 0 or longest <= max_edge:
        return frame
    scale = float(max_edge) / float(longest)
    new_w = max(1, int(round(width * scale)))
    new_h = max(1, int(round(height * scale)))
    return cv2.resize(frame, (new_w, new_h), interpolation=cv2.INTER_AREA)


def execute_agent_frame_extract(body: AgentFrameExtractRequest) -> Dict[str, Any]:
    started = time.perf_counter()
    source = _require_indexed_video_path(body.video_path)
    try:
        time_sec = max(0.0, float(body.time_sec))
    except (TypeError, ValueError) as exc:
        raise ValueError("time_sec must be a number") from exc
    max_edge = _clamp_max_edge(body.max_edge)

    from src.media.thumbnail import get_single_thumbnail

    frame = get_single_thumbnail(source, time_sec)
    if frame is None or getattr(frame, "size", 0) == 0:
        raise RuntimeError(f"failed to extract frame at {time_sec:.3f}s from {source}")

    frame = _resize_bgr(frame, max_edge)
    import cv2

    ok, buffer = cv2.imencode(
        ".jpg",
        frame,
        [int(cv2.IMWRITE_JPEG_QUALITY), _JPEG_QUALITY],
    )
    if not ok or buffer is None:
        raise RuntimeError("failed to encode JPEG frame")

    height, width = int(frame.shape[0]), int(frame.shape[1])
    image_b64 = base64.b64encode(buffer.tobytes()).decode("ascii")
    return {
        "api_version": API_VERSION,
        "ok": True,
        "video_path": source,
        "time_sec": time_sec,
        "width": width,
        "height": height,
        "mime": "image/jpeg",
        "image_base64": image_b64,
        "client_request_id": body.client_request_id,
        "meta": {
            "elapsed_ms": int((time.perf_counter() - started) * 1000),
            "max_edge": max_edge,
        },
    }


def execute_agent_batch_frame_extract(body: AgentBatchFrameExtractRequest) -> Dict[str, Any]:
    started = time.perf_counter()
    items = list(body.items or [])
    if not items:
        raise ValueError("items must not be empty.")
    if len(items) > MAX_BATCH_FRAME_EXTRACT:
        raise ValueError(f"Batch frame extract exceeds limit ({MAX_BATCH_FRAME_EXTRACT}).")

    batch_max_edge = body.max_edge
    continue_on_error = bool(body.continue_on_error)
    results: List[Dict[str, Any]] = []
    succeeded = 0
    failed = 0

    for item in items:
        effective = item
        if item.max_edge is None and batch_max_edge is not None:
            effective = AgentFrameExtractRequest(
                video_path=item.video_path,
                time_sec=item.time_sec,
                max_edge=batch_max_edge,
                client_request_id=item.client_request_id,
            )
        try:
            payload = execute_agent_frame_extract(effective)
            results.append(payload)
            succeeded += 1
        except (FileNotFoundError, ValueError, RuntimeError) as exc:
            failed += 1
            code = "invalid_request"
            if isinstance(exc, FileNotFoundError):
                code = "not_found"
            elif isinstance(exc, RuntimeError):
                code = "frame_extract_failed"
            results.append(
                {
                    "ok": False,
                    "video_path": str(item.video_path or ""),
                    "time_sec": item.time_sec,
                    "client_request_id": item.client_request_id,
                    "error": {"code": code, "message": str(exc)},
                }
            )
            if not continue_on_error:
                break
        except Exception as exc:
            failed += 1
            results.append(
                {
                    "ok": False,
                    "video_path": str(item.video_path or ""),
                    "time_sec": item.time_sec,
                    "client_request_id": item.client_request_id,
                    "error": {"code": "frame_extract_failed", "message": str(exc)},
                }
            )
            if not continue_on_error:
                break

    return {
        "api_version": API_VERSION,
        "ok": failed == 0,
        "results": results,
        "meta": {
            "elapsed_ms": int((time.perf_counter() - started) * 1000),
            "total": len(items),
            "succeeded": succeeded,
            "failed": failed,
            "continue_on_error": continue_on_error,
            "max_batch_frame_extract": MAX_BATCH_FRAME_EXTRACT,
            "max_edge": _clamp_max_edge(batch_max_edge) if batch_max_edge is not None else None,
        },
    }
