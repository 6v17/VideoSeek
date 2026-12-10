"""Vector asset loading for local and library-scoped search (LanceDB)."""

from __future__ import annotations

import threading
from collections import OrderedDict

import numpy as np

from src.app.logging_utils import get_logger
from src.storage.config_store import get_local_model_asset_dirs
from src.storage.lance_search_index import (
    load_lance_chunk_search_assets,
    load_lance_frame_search_assets,
    lance_cache_key_for_profile,
    lance_search_is_ready,
)
from src.utils import canonicalize_library_path

logger = get_logger("search_assets")

_CACHE_LOCK = threading.Lock()
_FRAME_ASSET_CACHE = {"key": None, "value": (None, None, None)}
_CHUNK_ASSET_CACHE = {"key": None, "value": (None, None, None)}
# Each library-scoped entry holds that library's full float32 vector matrix in
# RAM, and cache keys embed the Lance state mtime, so re-indexing mints a new
# key while the stale matrix lingers. Bound the caches (LRU) so neither many
# libraries nor repeated re-indexes can grow memory without limit.
_MAX_LIBRARY_ASSET_ENTRIES = 4
_LIBRARY_FRAME_ASSET_CACHE: OrderedDict[tuple, tuple] = OrderedDict()
_LIBRARY_CHUNK_ASSET_CACHE: OrderedDict[tuple, tuple] = OrderedDict()


def _library_cache_get(cache: OrderedDict, cache_key) -> tuple | None:
    with _CACHE_LOCK:
        if cache_key not in cache:
            return None
        cache.move_to_end(cache_key)
        return cache[cache_key]


def _library_cache_set(cache: OrderedDict, cache_key, value) -> None:
    with _CACHE_LOCK:
        cache[cache_key] = value
        cache.move_to_end(cache_key)
        while len(cache) > _MAX_LIBRARY_ASSET_ENTRIES:
            cache.popitem(last=False)


def invalidate_search_asset_caches() -> None:
    with _CACHE_LOCK:
        _FRAME_ASSET_CACHE["key"] = None
        _FRAME_ASSET_CACHE["value"] = (None, None, None)
        _CHUNK_ASSET_CACHE["key"] = None
        _CHUNK_ASSET_CACHE["value"] = (None, None, None)
        _LIBRARY_FRAME_ASSET_CACHE.clear()
        _LIBRARY_CHUNK_ASSET_CACHE.clear()


def _profile_base_dir(config) -> str:
    return get_local_model_asset_dirs(config=config)["base_dir"]


def _log_lance_assets_missing(profile_base_dir: str, *, kind: str, config=None) -> None:
    from src.storage.video_id_migration import legacy_npy_vectors_present

    if legacy_npy_vectors_present(config):
        logger.error(
            "Lance %s search assets are missing under %s, but legacy npy vectors still exist. "
            "Finish startup Lance migration or re-index; search will not read npy.",
            kind,
            profile_base_dir,
        )
        return
    logger.warning(
        "Lance %s search assets are missing under %s. Please sync / re-index vectors first.",
        kind,
        profile_base_dir,
    )


def _cache_get(cache: dict, cache_key) -> tuple | None:
    with _CACHE_LOCK:
        if cache_key is not None and cache.get("key") == cache_key:
            return cache["value"]
    return None


def _cache_set(cache: dict, cache_key, value) -> None:
    """Store key+value under one lock so readers never see a mismatched pair."""
    with _CACHE_LOCK:
        cache["key"] = cache_key
        cache["value"] = value


def load_search_assets(config):
    profile_base_dir = _profile_base_dir(config)
    if not lance_search_is_ready(profile_base_dir):
        _log_lance_assets_missing(profile_base_dir, kind="frame", config=config)
        return None, None, None

    cache_key = lance_cache_key_for_profile(profile_base_dir, table_name="frames")
    hit = _cache_get(_FRAME_ASSET_CACHE, cache_key)
    if hit is not None:
        return hit

    value = load_lance_frame_search_assets(profile_base_dir)
    if value[0] is None:
        _log_lance_assets_missing(profile_base_dir, kind="frame", config=config)
        return None, None, None
    _cache_set(_FRAME_ASSET_CACHE, cache_key, value)
    return value


def load_chunk_search_assets(config):
    profile_base_dir = _profile_base_dir(config)
    if not lance_search_is_ready(profile_base_dir):
        _log_lance_assets_missing(profile_base_dir, kind="chunk", config=config)
        return None, None, None

    cache_key = lance_cache_key_for_profile(profile_base_dir, table_name="chunks")
    hit = _cache_get(_CHUNK_ASSET_CACHE, cache_key)
    if hit is not None:
        return hit

    value = load_lance_chunk_search_assets(profile_base_dir)
    if value[0] is None:
        _log_lance_assets_missing(profile_base_dir, kind="chunk", config=config)
        return None, None, None
    _cache_set(_CHUNK_ASSET_CACHE, cache_key, value)
    return value


def _library_indexes_ready(config, library_paths) -> bool:
    profile_base_dir = _profile_base_dir(config)
    if not lance_search_is_ready(profile_base_dir):
        return False
    roots = [str(path or "").strip() for path in (library_paths or []) if str(path or "").strip()]
    return bool(roots)


def load_library_frame_search_assets(library_path, config):
    profile_base_dir = _profile_base_dir(config)
    normalized_library = canonicalize_library_path(library_path)
    cache_key = lance_cache_key_for_profile(
        profile_base_dir,
        library_path=normalized_library,
        table_name="frames",
    )
    if cache_key is not None:
        hit = _library_cache_get(_LIBRARY_FRAME_ASSET_CACHE, cache_key)
        if hit is not None:
            return hit
    value = load_lance_frame_search_assets(
        profile_base_dir,
        library_path=library_path,
    )
    if cache_key is not None:
        _library_cache_set(_LIBRARY_FRAME_ASSET_CACHE, cache_key, value)
    return value


def load_library_chunk_search_assets(library_path, config):
    profile_base_dir = _profile_base_dir(config)
    normalized_library = canonicalize_library_path(library_path)
    cache_key = lance_cache_key_for_profile(
        profile_base_dir,
        library_path=normalized_library,
        table_name="chunks",
    )
    if cache_key is not None:
        hit = _library_cache_get(_LIBRARY_CHUNK_ASSET_CACHE, cache_key)
        if hit is not None:
            return hit
    value = load_lance_chunk_search_assets(
        profile_base_dir,
        library_path=library_path,
    )
    if cache_key is not None:
        _library_cache_set(_LIBRARY_CHUNK_ASSET_CACHE, cache_key, value)
    return value


def load_scoped_video_frame_search_assets(video_ids, config):
    """One Lance where-filtered frame index for many video_ids (no RAM dump)."""
    profile_base_dir = _profile_base_dir(config)
    ids = [str(value or "").strip() for value in (video_ids or []) if str(value or "").strip()]
    if not ids:
        return None, None, None
    if not lance_search_is_ready(profile_base_dir):
        _log_lance_assets_missing(profile_base_dir, kind="frame", config=config)
        return None, None, None
    return load_lance_frame_search_assets(profile_base_dir, video_ids=ids)


def load_scoped_video_chunk_search_assets(video_ids, config):
    """One Lance where-filtered chunk index for many video_ids (no per-video Python scan)."""
    profile_base_dir = _profile_base_dir(config)
    ids = [str(value or "").strip() for value in (video_ids or []) if str(value or "").strip()]
    if not ids:
        return None, None, None
    if not lance_search_is_ready(profile_base_dir):
        _log_lance_assets_missing(profile_base_dir, kind="chunk", config=config)
        return None, None, None
    return load_lance_chunk_search_assets(profile_base_dir, video_ids=ids)


def _load_per_video_frame_assets(video_id, abs_path, config, *, include_vectors: bool = True):
    profile_base_dir = _profile_base_dir(config)
    search_index, timestamps, video_paths = load_lance_frame_search_assets(
        profile_base_dir,
        video_id=video_id,
    )
    if search_index is None or timestamps is None or video_paths is None:
        return None, None, None, None
    ts = np.asarray(timestamps, dtype=np.float32).reshape(-1)
    count = int(search_index.ntotal)
    if count <= 0:
        return None, None, None, None
    vector_matrix = None
    if include_vectors:
        try:
            vector_matrix = np.asarray(search_index.vectors, dtype=np.float32)
        except Exception as exc:
            logger.debug("Per-video Lance vector matrix unavailable for %s: %s", video_id, exc)
    return search_index, ts, video_paths, vector_matrix


# Public names for cross-module callers (engineering.md rule 4).
profile_base_dir = _profile_base_dir
library_indexes_ready = _library_indexes_ready
load_per_video_frame_assets = _load_per_video_frame_assets
