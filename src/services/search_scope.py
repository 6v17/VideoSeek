"""Shared search scope helpers (library roots or explicit video paths)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from src.domain.search_hit import SearchHit

_PATH_INDEX_CACHE: dict[str, tuple[Any, "SearchablePathIndex"]] = {}
_SUBTITLE_PATH_INDEX_CACHE: dict[str, tuple[Any, "SearchablePathIndex"]] = {}


def _canonical_file_path(path: str) -> str:
    """Absolute normalized path without normcase (for filesystem calls)."""
    text = str(path or "").strip()
    return os.path.normpath(os.path.abspath(os.path.expanduser(text)))


def _path_is_file(path: str) -> bool:
    text = str(path or "").strip()
    if not text:
        return False
    try:
        return os.path.isfile(text)
    except OSError:
        return False


def normalize_scope_path(path: str) -> str:
    """Case-folded absolute path — same key as ``canonicalize_library_path``."""
    from src.storage.video_identity import canonicalize_library_path

    return canonicalize_library_path(path)


def lookup_indexed_video_id(video_path: str) -> str:
    """Indexed video_id for a local file, or empty when the path is not in the library."""
    raw = str(video_path or "").strip()
    if not raw or raw.lower().startswith(("http://", "https://")):
        return ""
    try:
        from src.app.config import load_config
        from src.storage.asset_store import load_model_metadata

        target = normalize_scope_path(raw)
        meta = load_model_metadata(config=load_config())
        for abs_path, video_id, _info in iter_indexed_video_entries(meta):
            if normalize_scope_path(abs_path) == target:
                return str(video_id or "").strip()
    except Exception as exc:
        from src.app.logging_utils import note_swallowed

        note_swallowed(exc, "src/services/search_scope.py:lookup_indexed_video_id")
        return ""
    return ""


def format_indexed_video_ids(paths) -> str:
    """Comma-separated indexed ids for log lines. '-' when none resolve."""
    found: list[str] = []
    for raw in paths or []:
        video_id = lookup_indexed_video_id(str(raw or ""))
        if video_id and video_id not in found:
            found.append(video_id)
    return ",".join(found) if found else "-"


def iter_indexed_video_entries(meta) -> Iterable[Tuple[str, str, dict]]:
    """Yield (abs_video_path, video_id, file_info) for entries under meta['libraries']."""
    libraries = meta.get("libraries", {}) if isinstance(meta, dict) else {}
    if not isinstance(libraries, dict):
        return
    for root_path, lib_data in libraries.items():
        root_text = str(root_path or "").strip()
        if not root_text or not isinstance(lib_data, dict):
            continue
        files = lib_data.get("files", {})
        if not isinstance(files, dict):
            continue
        for rel_path, info in files.items():
            if not isinstance(info, dict):
                continue
            rel_text = str(rel_path or "").strip()
            if not rel_text:
                continue
            video_id = str(info.get("vid", "") or "").strip()
            if not video_id:
                continue
            abs_path = normalize_scope_path(os.path.join(root_text, rel_text))
            yield abs_path, video_id, info


def build_indexed_video_lookup(meta) -> Dict[str, str]:
    return {abs_path: video_id for abs_path, video_id, _info in iter_indexed_video_entries(meta)}


def list_ready_video_paths_for_libraries(library_paths: Optional[Sequence[str]], config=None) -> List[str]:
    from src.storage.asset_store import load_model_metadata
    from src.app.config import load_config
    from src.services.library_service import _lance_indexed_video_ids

    cfg = config or load_config()
    meta = load_model_metadata(config=cfg)
    roots = _normalized_library_roots(library_paths)
    if not roots:
        return []
    lance_ids = _lance_indexed_video_ids(config=cfg)
    paths: List[str] = []
    seen: set[str] = set()
    for abs_path, video_id, info in iter_indexed_video_entries(meta):
        if str(info.get("asset_state", "")).strip().lower() != "ready":
            continue
        if lance_ids is not None and video_id not in lance_ids:
            continue
        if not any(video_path_under_library_root(abs_path, root) for root in roots):
            continue
        if not video_source_exists(abs_path):
            continue
        if abs_path in seen:
            continue
        seen.add(abs_path)
        paths.append(abs_path)
    return paths


def count_indexed_ready_videos(config=None) -> int:
    from src.app.logging_utils import get_logger
    from src.services.library_service import list_local_vector_details

    try:
        detail = list_local_vector_details(validate_contents=False, include_storage_stats=False)
    except Exception as exc:
        # Do not pretend the library is empty — callers treat 0 as "no indexed videos".
        get_logger("search_scope").warning(
            "count_indexed_ready_videos failed reading local vector details: %s",
            exc,
        )
        raise
    count = 0
    for ent in detail.get("entries", []):
        if not ent.get("source_exists"):
            continue
        if str(ent.get("asset_state", "")).strip().lower() != "ready":
            continue
        count += 1
    return count


def resolve_active_search_library_scope(config=None) -> list[str] | None:
    """Return selected library roots for the current search, or None for all libraries."""
    from src.services.library_service import list_search_scope_library_options, needs_search_index_schema_upgrade
    from src.services.team_mode_service import is_team_client_mode
    from src.storage.config_store import get_search_scope_library_paths, get_search_scope_mode, get_search_scope_video_paths

    if not is_team_client_mode(config) and needs_search_index_schema_upgrade(config):
        return None
    if get_search_scope_mode(config) != "selected":
        return None
    if get_search_scope_video_paths(config):
        return None
    # Team client: trust saved library paths (server roots); skip local option count.
    if is_team_client_mode(config):
        paths = get_search_scope_library_paths(config)
        return list(paths) if paths else None
    if len(list_search_scope_library_options()) < 2:
        return None
    paths = get_search_scope_library_paths(config)
    if not paths:
        return None
    return list(paths)


def resolve_active_search_video_scope(config=None) -> list[str] | None:
    """Return selected indexed video paths, or None to search all indexed videos."""
    from src.services.library_service import needs_search_index_schema_upgrade
    from src.services.team_mode_service import is_team_client_mode
    from src.storage.config_store import (
        get_search_scope_library_paths,
        get_search_scope_mode,
        get_search_scope_video_paths,
    )

    if not is_team_client_mode(config) and needs_search_index_schema_upgrade(config):
        return None
    if get_search_scope_mode(config) != "selected":
        return None
    video_paths = get_search_scope_video_paths(config)
    if video_paths:
        return list(video_paths)
    library_paths = get_search_scope_library_paths(config)
    if library_paths:
        # Keep this as library scope. Expanding every ready video into
        # video_id IN (...) made the Lance predicate, and every neighbor read, huge.
        return None
    return None


def resolve_default_active_search_scope(
    config=None,
) -> tuple[list[str] | None, list[str] | None]:
    """Mirror desktop Search scope picker: selected videos, else selected libraries, else all."""
    scope_video_paths = resolve_active_search_video_scope(config=config)
    scope_library_paths = None if scope_video_paths else resolve_active_search_library_scope(config=config)
    return scope_video_paths, scope_library_paths


def resolve_active_dialogue_search_library_scope(config=None) -> list[str] | None:
    """Selected global subtitle-library roots, or None for all subtitle libraries."""
    from src.services.subtitle_library_service import list_subtitle_search_scope_library_options
    from src.storage.config_store import (
        get_dialogue_search_scope_library_paths,
        get_dialogue_search_scope_mode,
        get_dialogue_search_scope_video_paths,
    )

    if get_dialogue_search_scope_mode(config) != "selected":
        return None
    if get_dialogue_search_scope_video_paths(config):
        return None
    if len(list_subtitle_search_scope_library_options(config=config)) < 2:
        return None
    paths = get_dialogue_search_scope_library_paths(config)
    if not paths:
        return None
    return list(paths)


def resolve_active_dialogue_search_video_scope(config=None) -> list[str] | None:
    """Selected subtitle-library video paths, or None to search all subtitle videos."""
    from src.storage.config_store import (
        get_dialogue_search_scope_mode,
        get_dialogue_search_scope_video_paths,
    )

    if get_dialogue_search_scope_mode(config) != "selected":
        return None
    video_paths = get_dialogue_search_scope_video_paths(config)
    if video_paths:
        return list(video_paths)
    # Keep library selection on library_path. Expanding every ready subtitle
    # video turned one library into a video_id IN (...) over the whole store.
    return None


def count_ready_dialogue_videos_for_libraries(library_paths, config=None) -> int:
    """How many ready subtitle videos sit under ``library_paths``. Display only."""
    roots = _normalized_library_roots(library_paths)
    if not roots:
        return 0
    from src.services.subtitle_library_service import list_subtitle_search_scope_entries

    seen: set[str] = set()
    for item in list_subtitle_search_scope_entries(config=config):
        if str(item.get("asset_state") or "").strip().lower() != "ready":
            continue
        abs_path = normalize_scope_path(str(item.get("video_path") or ""))
        if not abs_path or abs_path in seen:
            continue
        if not any(video_path_under_library_root(abs_path, root) for root in roots):
            continue
        seen.add(abs_path)
    return len(seen)


def resolve_default_active_dialogue_search_scope(
    config=None,
) -> tuple[list[str] | None, list[str] | None]:
    """Subtitle-tab scope: selected videos, else selected subtitle libraries, else all."""
    scope_video_paths = resolve_active_dialogue_search_video_scope(config=config)
    scope_library_paths = (
        None if scope_video_paths else resolve_active_dialogue_search_library_scope(config=config)
    )
    return scope_video_paths, scope_library_paths


def resolve_subtitle_scope_video_ids(
    *,
    video_paths: Optional[Sequence[str]] = None,
    library_paths: Optional[Sequence[str]] = None,
    config=None,
) -> Optional[List[str]]:
    """Map dialogue search scope to video ids using the global subtitle registry."""
    if not is_search_scoped(video_paths=video_paths, library_paths=library_paths):
        return None

    from src.services.subtitle_library_service import list_subtitle_library_video_entries

    entries = list_subtitle_library_video_entries(config=config, register=False)
    ordered: list[str] = []
    seen: set[str] = set()

    path_set = _normalized_video_path_set(video_paths)
    if path_set is not None:
        for item in entries:
            abs_path = normalize_scope_path(str(item.get("video_path") or ""))
            video_id = str(item.get("video_id") or "").strip()
            if not abs_path or not video_id or abs_path not in path_set:
                continue
            if video_id not in seen:
                seen.add(video_id)
                ordered.append(video_id)
        return ordered

    roots = _normalized_library_roots(library_paths)
    if not roots:
        return []
    for item in entries:
        abs_path = normalize_scope_path(str(item.get("video_path") or ""))
        video_id = str(item.get("video_id") or "").strip()
        if not abs_path or not video_id or video_id in seen:
            continue
        if not any(video_path_under_library_root(abs_path, root) for root in roots):
            continue
        seen.add(video_id)
        ordered.append(video_id)
    return ordered


def _read_scope_fields(scope) -> tuple[Optional[List[str]], Optional[List[str]], bool]:
    if scope is None:
        return None, None, False
    if isinstance(scope, dict):
        video_paths = scope.get("video_paths")
        library_paths = scope.get("library_paths")
        use_saved_scope = bool(scope.get("use_saved_scope", False))
    else:
        video_paths = getattr(scope, "video_paths", None)
        library_paths = getattr(scope, "library_paths", None)
        use_saved_scope = bool(getattr(scope, "use_saved_scope", False))
    videos = [str(item).strip() for item in (video_paths or []) if str(item or "").strip()] or None
    libraries = [str(item).strip() for item in (library_paths or []) if str(item or "").strip()] or None
    return videos, libraries, use_saved_scope


def scope_request_is_explicit(scope) -> bool:
    videos, libraries, use_saved_scope = _read_scope_fields(scope)
    if videos or libraries:
        return True
    return use_saved_scope


def resolve_explicit_scope_video_paths(scope, config=None) -> Optional[List[str]]:
    videos, _libraries, use_saved_scope = _read_scope_fields(scope)
    if videos:
        return videos
    if scope is None or not use_saved_scope:
        return None
    from src.app.config import load_config
    from src.storage.config_store import get_search_scope_mode, get_search_scope_video_paths

    cfg = config or load_config()
    if get_search_scope_mode(cfg) != "selected":
        return None
    saved = [str(item).strip() for item in get_search_scope_video_paths(cfg) if str(item or "").strip()]
    return saved or None


def resolve_explicit_scope_library_paths(scope, config=None) -> Optional[List[str]]:
    _videos, libraries, use_saved_scope = _read_scope_fields(scope)
    if libraries:
        return libraries
    if scope is None or not use_saved_scope:
        return None
    from src.app.config import load_config
    from src.storage.config_store import (
        get_search_scope_library_paths,
        get_search_scope_mode,
        get_search_scope_video_paths,
    )

    cfg = config or load_config()
    if get_search_scope_mode(cfg) != "selected":
        return None
    if get_search_scope_video_paths(cfg):
        return None
    saved = [str(item).strip() for item in get_search_scope_library_paths(cfg) if str(item or "").strip()]
    return saved or None


def resolve_effective_search_scope(
    scope,
    *,
    preset_scope_video_paths: Optional[Sequence[str]] = None,
    config=None,
) -> tuple[Optional[List[str]], Optional[List[str]]]:
    """Explicit request scope, else preset-owned videos, else desktop active scope."""
    if scope_request_is_explicit(scope):
        return (
            resolve_explicit_scope_video_paths(scope, config=config),
            resolve_explicit_scope_library_paths(scope, config=config),
        )
    preset_videos = [str(item).strip() for item in (preset_scope_video_paths or []) if str(item or "").strip()]
    if preset_videos:
        return preset_videos, None
    return resolve_default_active_search_scope(config=config)


def per_library_indexes_ready(library_paths: Optional[Sequence[str]], config=None) -> bool:
    if not library_paths:
        return False
    from src.app.config import load_config
    from src.services.search_index_schema import (
        TARGET_SEARCH_INDEX_SCHEMA_VERSION,
        get_search_index_schema_version,
        library_index_is_ready,
    )
    from src.storage.asset_store import load_model_metadata

    cfg = config or load_config()
    meta = load_model_metadata(config=cfg)
    if get_search_index_schema_version(meta) < TARGET_SEARCH_INDEX_SCHEMA_VERSION:
        return False
    return all(library_index_is_ready(path, config=cfg, meta=meta) for path in library_paths)


def resolve_active_search_mode(config=None) -> str:
    """Return frame/chunk mode for the current search UI setting."""
    from src.storage.config_store import get_search_mode

    return get_search_mode(config)


def resolve_fetch_top_k(top_k: int, scoped: bool) -> int:
    normalized_top_k = max(1, int(top_k))
    if scoped:
        # Keep the historical soft ceiling for modest top_k, but never fetch fewer
        # rows than the user-facing result limit (now up to 300).
        expanded = max(normalized_top_k * 5, normalized_top_k + 10)
        return max(normalized_top_k, min(200, expanded))
    return normalized_top_k


def resolve_per_video_fetch_top_k(top_k: int, video_count: int) -> int:
    normalized_top_k = max(1, int(top_k))
    if int(video_count) <= 1:
        expanded = max(normalized_top_k * 5, normalized_top_k + 10)
    else:
        expanded = max(normalized_top_k * 2, normalized_top_k + 5)
    return max(normalized_top_k, min(200, expanded))


def is_search_scoped(
    *,
    video_paths: Optional[Sequence[str]] = None,
    library_paths: Optional[Sequence[str]] = None,
) -> bool:
    if video_paths and any(str(item or "").strip() for item in video_paths):
        return True
    if library_paths and any(str(item or "").strip() for item in library_paths):
        return True
    return False


def resolve_scope_video_ids(
    *,
    video_paths: Optional[Sequence[str]] = None,
    library_paths: Optional[Sequence[str]] = None,
    config=None,
) -> Optional[List[str]]:
    """Map active search scope to video ids for store-level filtering.

    Returns ``None`` when the search is unscoped (caller should scan all).
    Returns an empty list when scoped but no matching indexed videos exist.
    """
    if not is_search_scoped(video_paths=video_paths, library_paths=library_paths):
        return None

    from src.app.config import load_config
    from src.storage.asset_store import load_model_metadata

    meta = load_model_metadata(config=config or load_config())
    lookup = build_indexed_video_lookup(meta)
    ordered: list[str] = []
    seen: set[str] = set()

    path_set = _normalized_video_path_set(video_paths)
    if path_set is not None:
        for abs_path, video_id in lookup.items():
            if abs_path not in path_set:
                continue
            if video_id and video_id not in seen:
                seen.add(video_id)
                ordered.append(video_id)
        return ordered

    roots = _normalized_library_roots(library_paths)
    if not roots:
        return []
    for abs_path, video_id, _info in iter_indexed_video_entries(meta):
        if not video_id or video_id in seen:
            continue
        if not any(video_path_under_library_root(abs_path, root) for root in roots):
            continue
        seen.add(video_id)
        ordered.append(video_id)
    return ordered


def _normalized_video_path_set(video_paths: Optional[Sequence[str]]) -> Optional[set[str]]:
    if not video_paths:
        return None
    allowed = {normalize_scope_path(item) for item in video_paths if str(item or "").strip()}
    return allowed or None


def _normalized_library_roots(library_paths: Optional[Sequence[str]]) -> List[str]:
    if not library_paths:
        return []
    roots = []
    for item in library_paths:
        text = str(item or "").strip()
        if text:
            roots.append(normalize_scope_path(text))
    return roots


def video_path_under_library_root(video_path: str, library_root: str) -> bool:
    normalized_video = normalize_scope_path(video_path)
    normalized_root = normalize_scope_path(library_root)
    if normalized_video == normalized_root:
        return True
    return normalized_video.startswith(normalized_root + os.sep)


def video_source_exists(video_path: str) -> bool:
    text = str(video_path or "").strip()
    if not text:
        return False
    if _path_is_file(text):
        return True
    canonical = _canonical_file_path(text)
    return _path_is_file(canonical)


@dataclass(frozen=True)
class SearchablePathIndex:
    by_video_id: Dict[str, str]
    by_normalized_path: Dict[str, str]

    @classmethod
    def from_meta(cls, meta) -> "SearchablePathIndex":
        by_video_id: Dict[str, str] = {}
        by_normalized_path: Dict[str, str] = {}
        for abs_path, video_id, info in iter_indexed_video_entries(meta):
            asset_state = str(info.get("asset_state", "")).strip().lower()
            if asset_state == "missing_source":
                continue
            if not _path_is_file(abs_path):
                continue
            canonical = _canonical_file_path(abs_path)
            by_video_id[video_id] = canonical
            by_normalized_path[normalize_scope_path(canonical)] = canonical
            by_normalized_path[normalize_scope_path(abs_path)] = canonical
        return cls(by_video_id=by_video_id, by_normalized_path=by_normalized_path)

    def resolve_path(self, video_path: str = "", video_id: str = "") -> str | None:
        vid = str(video_id or "").strip()
        if vid:
            canonical = self.by_video_id.get(vid)
            if canonical and _path_is_file(canonical):
                return canonical
        raw = str(video_path or "").strip()
        if not raw:
            return None
        normalized = normalize_scope_path(raw)
        canonical = self.by_normalized_path.get(normalized)
        if canonical and _path_is_file(canonical):
            return canonical
        if _path_is_file(raw):
            return _canonical_file_path(raw)
        if _path_is_file(normalized):
            return normalized
        return None


def load_searchable_path_index(config=None) -> SearchablePathIndex:
    from src.app.config import load_config
    from src.storage.asset_store import load_model_metadata
    from src.storage.config_store import get_local_model_asset_dirs
    from src.storage.profile_library_store import library_db_cache_token

    cfg = config or load_config()
    base_dir = get_local_model_asset_dirs(config=cfg)["base_dir"]
    cache_key, meta_mtime, revision = library_db_cache_token(base_dir)
    cache_token = (meta_mtime, revision)
    cached = _PATH_INDEX_CACHE.get(cache_key)
    if cached is not None and cached[0] == cache_token:
        return cached[1]
    index = SearchablePathIndex.from_meta(load_model_metadata(config=cfg))
    _PATH_INDEX_CACHE[cache_key] = (cache_token, index)
    return index


def invalidate_searchable_path_index_cache() -> None:
    _PATH_INDEX_CACHE.clear()
    _SUBTITLE_PATH_INDEX_CACHE.clear()


def load_subtitle_searchable_path_index(config=None) -> SearchablePathIndex:
    """Map subtitle-library video_id / path → absolute source path on disk."""
    from src.app.config import load_config
    from src.services.subtitle_library_service import list_subtitle_library_video_entries
    from src.storage.profile_library_store import library_db_cache_token
    from src.storage.subtitle_library_store import get_subtitle_library_base_dir

    cfg = config or load_config()
    base_dir = get_subtitle_library_base_dir(config=cfg)
    cache_key, meta_mtime, revision = library_db_cache_token(base_dir)
    cache_token = (meta_mtime, revision)
    cached = _SUBTITLE_PATH_INDEX_CACHE.get(cache_key)
    if cached is not None and cached[0] == cache_token:
        return cached[1]

    by_video_id: Dict[str, str] = {}
    by_normalized_path: Dict[str, str] = {}
    for item in list_subtitle_library_video_entries(config=cfg, register=False):
        video_id = str(item.get("video_id") or "").strip()
        abs_path = str(item.get("video_path") or "").strip()
        if not video_id or not abs_path or not _path_is_file(abs_path):
            continue
        canonical = _canonical_file_path(abs_path)
        by_video_id[video_id] = canonical
        by_normalized_path[normalize_scope_path(canonical)] = canonical
        by_normalized_path[normalize_scope_path(abs_path)] = canonical
    index = SearchablePathIndex(by_video_id=by_video_id, by_normalized_path=by_normalized_path)
    _SUBTITLE_PATH_INDEX_CACHE[cache_key] = (cache_token, index)
    return index


def resolve_hit_source_path(
    video_path: str = "",
    video_id: str = "",
    *,
    path_index: SearchablePathIndex | None = None,
    include_subtitle: bool = True,
    config=None,
) -> str | None:
    """Resolve an absolute existing source path from path and/or video_id."""
    index = path_index or load_searchable_path_index(config=config)
    resolved = index.resolve_path(video_path, video_id)
    if resolved:
        return resolved
    if not include_subtitle:
        return None
    # Explicit path_index means caller scoped resolution (tests / visual-only).
    if path_index is not None:
        return None
    return load_subtitle_searchable_path_index(config=config).resolve_path(video_path, video_id)


def enrich_hits_with_source_paths(
    hits: List[SearchHit],
    *,
    path_index: SearchablePathIndex | None = None,
    include_subtitle: bool = True,
    config=None,
) -> List[SearchHit]:
    """Fill empty/stale hit.video_path from indexes; keep hits that cannot resolve."""
    if not hits:
        return []
    enriched: List[SearchHit] = []
    for hit in hits:
        resolved = resolve_hit_source_path(
            hit.video_path,
            hit.video_id,
            path_index=path_index,
            include_subtitle=include_subtitle,
            config=config,
        )
        if not resolved or resolved == hit.video_path:
            enriched.append(hit)
            continue
        enriched.append(
            SearchHit(
                hit.start_sec,
                hit.end_sec,
                hit.score,
                resolved,
                match_kind=hit.match_kind,
                video_id=hit.video_id,
                matched_text=hit.matched_text,
            )
        )
    return enriched


def filter_hits_with_existing_sources(
    hits: List[SearchHit],
    *,
    path_index: SearchablePathIndex | None = None,
    config=None,
) -> List[SearchHit]:
    if not hits:
        return []
    filtered: List[SearchHit] = []
    for hit in hits:
        resolved = resolve_hit_source_path(
            hit.video_path,
            hit.video_id,
            path_index=path_index,
            include_subtitle=True,
            config=config,
        )
        if not resolved:
            continue
        if resolved == hit.video_path and not hit.video_id:
            filtered.append(hit)
            continue
        filtered.append(
            SearchHit(
                hit.start_sec,
                hit.end_sec,
                hit.score,
                resolved,
                match_kind=hit.match_kind,
                video_id=hit.video_id,
                matched_text=hit.matched_text,
            )
        )
    return filtered


def filter_hits_by_video_paths(hits: List[SearchHit], video_paths: Optional[Sequence[str]]) -> List[SearchHit]:
    allowed = _normalized_video_path_set(video_paths)
    if not allowed:
        return hits
    return [hit for hit in hits if normalize_scope_path(hit.video_path) in allowed]


def filter_hits_by_library_paths(hits: List[SearchHit], library_paths: Optional[Sequence[str]]) -> List[SearchHit]:
    roots = _normalized_library_roots(library_paths)
    if not roots:
        return hits
    filtered: List[SearchHit] = []
    for hit in hits:
        for root in roots:
            if video_path_under_library_root(hit.video_path, root):
                filtered.append(hit)
                break
    return filtered


def apply_search_scope(
    hits: List[SearchHit],
    *,
    video_paths: Optional[Sequence[str]] = None,
    library_paths: Optional[Sequence[str]] = None,
    top_k: Optional[int] = None,
) -> List[SearchHit]:
    scoped_hits = filter_hits_by_video_paths(hits, video_paths)
    scoped_hits = filter_hits_by_library_paths(scoped_hits, library_paths)
    if top_k is not None and int(top_k) > 0:
        return scoped_hits[: int(top_k)]
    return scoped_hits
