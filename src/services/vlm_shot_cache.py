"""Source-level cache for VLM motion notes on individual shots.

A shot is identified by its indexed video and source range, not by a draft
clip id, so the expensive VLM result survives across drafts and cuts. A re-cut
or lightly trimmed shot reuses the note of the nearest cached range (see
``RANGE_MATCH_MIN_IOU``). The cache key also includes the active VLM
model/prompt/profile fingerprint and the source file stamp; changing any of
them misses instead of reusing stale notes.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from typing import Any, Mapping, Sequence

from src.app.config import get_data_storage_paths
from src.app.logging_utils import get_logger, note_swallowed

logger = get_logger("vlm_shot_cache")

SCHEMA_VERSION = 1
# A re-cut or trimmed shot reuses a cached note when its source range overlaps
# the cached one this much (intersection over union). Below it enough picture
# differs that the VLM is worth paying for again.
RANGE_MATCH_MIN_IOU = 0.8
# Safety bound on one video's cache file; the newest notes are kept.
MAX_ENTRIES_PER_VIDEO = 20000
_LOCK = threading.RLock()
_SAFE_ID_RE = re.compile(r"[^\w.\-]+", flags=re.UNICODE)


def _safe_id(value: str) -> str:
    name = _SAFE_ID_RE.sub("_", str(value or "").strip()).strip("._")
    return name or "video"


def cache_dir(config=None) -> str:
    # A caller passing ``data_dir`` directly (tests, embedded callers) means that
    # directory; otherwise resolve the app's configured data directory.
    if isinstance(config, Mapping) and str(config.get("data_dir") or "").strip():
        return os.path.join(str(config.get("data_dir")), "vlm_cache", "shots")
    paths = get_data_storage_paths(config=config)
    data_dir = str(paths.get("data_dir") or "").strip()
    if not data_dir:
        raise ValueError("data_dir is not configured")
    return os.path.join(data_dir, "vlm_cache", "shots")


def cache_path(video_id: str, *, config=None) -> str:
    return os.path.join(cache_dir(config=config), f"{_safe_id(video_id)}.json")


def vlm_fingerprint(config=None) -> str:
    """Stable fingerprint of the active VLM profile/prompt/model (never API keys)."""
    from src.app.config import load_config
    from src.services.understanding_resource_service import (
        get_active_understanding_profile,
        normalize_understanding_config,
        resolve_motion_prompt,
    )

    cfg = normalize_understanding_config(config if isinstance(config, Mapping) else load_config())
    raw_vlm = dict((cfg.get("understanding") or {}).get("remote_vlm") or {})
    profile_id = ""
    manifest: Any = {}
    try:
        profile = get_active_understanding_profile(cfg) or {}
        profile_id = str(profile.get("id") or profile.get("profile_id") or "")
        manifest = profile.get("manifest") or {}
    except Exception as exc:
        logger.debug("vlm cache profile fingerprint fallback: %s", exc)
    payload = {
        "profile": profile_id,
        "manifest": manifest,
        "provider_mode": str(raw_vlm.get("provider_mode") or ""),
        "provider_preset": str(raw_vlm.get("provider_preset") or ""),
        "base_url": str(raw_vlm.get("base_url") or ""),
        "model": str(raw_vlm.get("model") or ""),
        "caption_language": str(raw_vlm.get("caption_language") or ""),
        "use_custom_prompts": bool(raw_vlm.get("use_custom_prompts")),
        "motion_prompt": resolve_motion_prompt(raw_vlm),
    }
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha1(encoded).hexdigest()[:16]


def source_stamp(source: str) -> str:
    """Cheap file identity so a replaced video does not reuse old notes."""
    try:
        stat = os.stat(str(source or ""))
    except OSError:
        return ""
    return f"{stat.st_size}:{int(stat.st_mtime_ns)}"


def _entry_key(src_in: float, src_out: float, fingerprint: str, stamp: str = "") -> str:
    return f"{round(float(src_in), 3):.3f}:{round(float(src_out), 3):.3f}:{fingerprint}:{stamp}"


def _read_payload(video_id: str, *, config=None) -> dict[str, Any]:
    path = cache_path(video_id, config=config)
    if not os.path.isfile(path):
        return {}
    try:
        payload = json.loads(open(path, "r", encoding="utf-8").read())
    except (OSError, ValueError, UnicodeDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _entries_map(payload: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    entries = payload.get("entries")
    result: dict[str, dict[str, Any]] = {}
    rows = entries.values() if isinstance(entries, Mapping) else entries if isinstance(entries, list) else ()
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        try:
            src_in = round(float(row.get("src_in")), 3)
            src_out = round(float(row.get("src_out")), 3)
        except (TypeError, ValueError):
            continue
        visible = str(row.get("visible") or "").strip()
        change = str(row.get("change") or "").strip()
        fingerprint = str(row.get("fingerprint") or "")
        stamp = str(row.get("source_stamp") or "")
        if not (visible or change) or not fingerprint:
            continue
        key = _entry_key(src_in, src_out, fingerprint, stamp)
        result[key] = {
            "src_in": src_in,
            "src_out": src_out,
            "fingerprint": fingerprint,
            "source_stamp": stamp,
            "visible": visible,
            "change": change,
            "updated_at": float(row.get("updated_at") or 0.0),
        }
    return result


def load_entries(video_id: str, *, config=None) -> dict[str, dict[str, Any]]:
    if not str(video_id or "").strip():
        return {}
    try:
        return _entries_map(_read_payload(video_id, config=config))
    except Exception as exc:
        # A cache that cannot be read only costs the VLM another call; say so and go on.
        note_swallowed(exc, "src/services/vlm_shot_cache.py:load_entries")
        return {}


def lookup(
    entries: Mapping[str, Mapping[str, Any]],
    src_in: float,
    src_out: float,
    fingerprint: str,
    *,
    stamp: str = "",
) -> dict[str, Any] | None:
    """Cached note for a shot: the exact range first, then the nearest re-cut of it."""
    if not entries or not fingerprint:
        return None
    note = _note(entries.get(_entry_key(src_in, src_out, fingerprint, stamp)))
    if note is not None:
        return {**note, "match": "exact"}
    return _range_match(entries, src_in, src_out, fingerprint, stamp)


def _note(row: Any) -> dict[str, str] | None:
    if not isinstance(row, Mapping):
        return None
    visible = str(row.get("visible") or "").strip()
    change = str(row.get("change") or "").strip()
    if not (visible or change):
        return None
    return {"visible": visible, "change": change}


def _range_match(
    entries: Mapping[str, Mapping[str, Any]],
    src_in: float,
    src_out: float,
    fingerprint: str,
    stamp: str,
) -> dict[str, Any] | None:
    """The same picture re-cut or lightly trimmed: best overlap above the floor."""
    start = round(float(src_in), 3)
    end = round(float(src_out), 3)
    length = end - start
    if length <= 0.0:
        return None
    best: tuple[float, float] = (0.0, 0.0)
    best_row: Mapping[str, Any] | None = None
    for row in entries.values():
        if row.get("fingerprint") != fingerprint or row.get("source_stamp") != stamp:
            continue
        other_in = float(row["src_in"])
        other_out = float(row["src_out"])
        other_length = other_out - other_in
        if other_length <= 0.0:
            continue
        overlap = min(end, other_out) - max(start, other_in)
        if overlap <= 0.0:
            continue
        score = (overlap / (length + other_length - overlap), -abs(other_length - length))
        if score > best:
            best = score
            best_row = row
    if best_row is None or best[0] < RANGE_MATCH_MIN_IOU:
        return None
    note = _note(best_row)
    if note is None:
        return None
    return {
        **note,
        "match": "range",
        "cached_src_in": best_row["src_in"],
        "cached_src_out": best_row["src_out"],
    }


def store_entries(
    video_id: str,
    source: str,
    rows: Sequence[Mapping[str, Any]],
    fingerprint: str,
    *,
    stamp: str = "",
    config=None,
) -> None:
    """Merge successful VLM notes into the per-video cache file atomically."""
    video_key = str(video_id or "").strip()
    if not video_key or not rows or not fingerprint:
        return
    try:
        with _LOCK:
            path = cache_path(video_key, config=config)
            payload = _read_payload(video_key, config=config)
            entries = _entries_map(payload)
            now = time.time()
            for row in rows:
                try:
                    src_in = round(float(row.get("src_in")), 3)
                    src_out = round(float(row.get("src_out")), 3)
                except (TypeError, ValueError):
                    continue
                visible = str(row.get("visible") or "").strip()
                change = str(row.get("change") or "").strip()
                if not (visible or change):
                    continue
                key = _entry_key(src_in, src_out, fingerprint, stamp)
                entries[key] = {
                    "src_in": src_in,
                    "src_out": src_out,
                    "fingerprint": fingerprint,
                    "source_stamp": stamp,
                    "visible": visible,
                    "change": change,
                    "updated_at": now,
                }
            if len(entries) > MAX_ENTRIES_PER_VIDEO:
                newest = sorted(entries.values(), key=lambda item: item["updated_at"], reverse=True)
                entries = {
                    _entry_key(item["src_in"], item["src_out"], item["fingerprint"], item["source_stamp"]): item
                    for item in newest[:MAX_ENTRIES_PER_VIDEO]
                }
                logger.info("VLM shot cache trimmed to %s entries for %s", MAX_ENTRIES_PER_VIDEO, video_key)
            out = {
                "schema_version": SCHEMA_VERSION,
                "video_id": video_key,
                "source": str(source or ""),
                "entries": sorted(entries.values(), key=lambda item: (item["src_in"], item["src_out"], item["fingerprint"], item["source_stamp"])),
            }
            os.makedirs(os.path.dirname(path), exist_ok=True)
            temp = path + ".tmp"
            with open(temp, "w", encoding="utf-8") as handle:
                json.dump(out, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
            os.replace(temp, path)
    except Exception as exc:
        logger.warning("vlm cache write failed for %s: %s", video_id, exc)
