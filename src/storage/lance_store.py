"""LanceDB vector storage for local search (frames/chunks tables, upsert, compact)."""

from __future__ import annotations

import json
import os
import threading
from typing import TYPE_CHECKING, Callable

import numpy as np

if TYPE_CHECKING:
    import pyarrow as pa

from src.app.logging_utils import get_logger
from src.storage.asset_store import load_metadata
from src.storage.video_identity import (
    canonicalize_library_path,
    canonicalize_video_path,
    rewrite_path_under_library_root,
)

logger = get_logger("lance_store")
_BATCH_STATE_LOCK = threading.Lock()
_PROFILE_MUTATION_LOCKS: dict[str, threading.RLock] = {}
_PROFILE_MUTATION_GUARD = threading.Lock()


def _profile_mutation_lock(profile_base_dir: str) -> threading.RLock:
    """Per-profile mutation lock.

    Re-entrant because ``import_npy_to_lance`` already holds it when
    ``_connect_lance`` recovers an interrupted upsert on the same thread.
    """
    key = os.path.normpath(str(profile_base_dir or ""))
    with _PROFILE_MUTATION_GUARD:
        lock = _PROFILE_MUTATION_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _PROFILE_MUTATION_LOCKS[key] = lock
        return lock


def _pa():
    """Lazy pyarrow — importing it at module load costs seconds on cold packaged starts."""
    import pyarrow as pa

    return pa

LANCE_DIR_NAME = "lance"
FRAMES_TABLE_NAME = "frames"
CHUNKS_TABLE_NAME = "chunks"
DIALOGUE_SEGMENTS_TABLE_NAME = "dialogue_segments"
LANCE_STORAGE_VERSION = 1
DIALOGUE_INDEX_STATE_READY = "ready"
DIALOGUE_INDEX_STATE_MISSING = "missing"
DIALOGUE_INDEX_STATE_FAILED = "failed"
_DIALOGUE_INDEX_STATES = {
    DIALOGUE_INDEX_STATE_READY,
    DIALOGUE_INDEX_STATE_MISSING,
    DIALOGUE_INDEX_STATE_FAILED,
}
LANCE_ANN_MIN_ROWS = 2000
# Legacy test override: when tests patch this True/False, helpers honor it over config.
LANCE_ANN_ENABLED = None
_INDEX_BATCH_DEPTH: dict[str, int] = {}
_INDEX_BATCH_PROGRESS: dict[str, ProgressCallback | None] = {}
_UPSERT_JOURNAL_NAME = "upsert_journal.json"
_VIDEO_PATH_CASE_MARKER = "video_path_case_v1"
_RECOVERED_UPSERT_PROFILES: set[str] = set()
_VIDEO_PATH_CASE_PROFILES: set[str] = set()
# Compact meta flushes during scan; larger interval cuts I/O at 10k+ libraries.
META_PERSIST_INTERVAL = 100

ProgressCallback = Callable[[int, str], None]

_FRAME_ROW_META_BYTES = 72
_CHUNK_ROW_META_BYTES = 64


def _is_test_mode() -> bool:
    return str(os.environ.get("VIDEOSEEK_TEST_MODE", "") or "").strip() in {"1", "true", "True", "yes"}


def _assert_user_data_mutation_allowed(profile_base_dir: str, *, action: str) -> None:
    """Block accidental writes to the real install data root while tests run."""
    if not _is_test_mode():
        return
    if str(os.environ.get("VIDEOSEEK_ALLOW_USER_DATA_MUTATION", "") or "").strip() in {"1", "true", "True"}:
        return
    profile_base_dir = os.path.normpath(str(profile_base_dir or ""))
    if not profile_base_dir:
        return
    local_app = os.environ.get("LOCALAPPDATA") or os.environ.get("USERPROFILE") or ""
    if not local_app:
        return
    protected_root = os.path.normcase(os.path.normpath(os.path.join(local_app, "VideoSeek")))
    candidate = os.path.normcase(profile_base_dir)
    if candidate == protected_root or candidate.startswith(protected_root + os.sep):
        raise RuntimeError(
            f"Refusing {action} on real VideoSeek user data during tests: {profile_base_dir}"
        )


def is_lance_ann_enabled(config=None) -> bool:
    """Whether IVF_PQ ANN indexes should be built/used (default off for recall)."""
    if LANCE_ANN_ENABLED is not None:
        return bool(LANCE_ANN_ENABLED)
    try:
        from src.app.config import DEFAULT_CONFIG, load_config

        runtime = dict(config) if config is not None else load_config()
        default = bool(DEFAULT_CONFIG.get("lance_ann_enabled", False))
        return bool(runtime.get("lance_ann_enabled", default))
    except Exception as _swallowed:
        from src.app.logging_utils import note_swallowed
        note_swallowed(_swallowed, 'src/storage/lance_store.py:87')
        return False


def resolve_lance_ann_min_rows(config=None) -> int:
    try:
        from src.app.config import CONFIG_BOUNDS, DEFAULT_CONFIG, load_config

        runtime = dict(config) if config is not None else load_config()
        default = int(DEFAULT_CONFIG.get("lance_ann_min_rows", LANCE_ANN_MIN_ROWS))
        value = int(runtime.get("lance_ann_min_rows", default))
        lo, hi = CONFIG_BOUNDS.get("lance_ann_min_rows", (500, 100000))
        return max(int(lo), min(int(hi), value))
    except Exception as exc:
        from src.app.logging_utils import note_swallowed

        note_swallowed(exc, "src/storage/lance_store.py:resolve_lance_ann_min_rows")
        return int(LANCE_ANN_MIN_ROWS)


def resolve_lance_ann_refine_multiplier(config=None) -> int:
    try:
        from src.app.config import CONFIG_BOUNDS, DEFAULT_CONFIG, load_config

        runtime = dict(config) if config is not None else load_config()
        default = int(DEFAULT_CONFIG.get("lance_ann_refine_multiplier", 4))
        value = int(runtime.get("lance_ann_refine_multiplier", default))
        lo, hi = CONFIG_BOUNDS.get("lance_ann_refine_multiplier", (2, 16))
        return max(int(lo), min(int(hi), value))
    except Exception as exc:
        from src.app.logging_utils import note_swallowed

        note_swallowed(exc, "src/storage/lance_store.py:resolve_lance_ann_refine_multiplier")
        return 4


def directory_size_bytes(path: str) -> int:
    normalized = os.path.normpath(str(path or ""))
    if not normalized or not os.path.exists(normalized):
        return 0
    if os.path.isfile(normalized):
        try:
            return os.path.getsize(normalized)
        except OSError:
            return 0
    total = 0
    for root, _dirs, files in os.walk(normalized):
        for name in files:
            file_path = os.path.join(root, name)
            try:
                total += os.path.getsize(file_path)
            except OSError:
                continue
    return total


def format_byte_size(value) -> str:
    size = float(value or 0)
    if size <= 0:
        return "0 B"
    units = ["B", "KB", "MB", "GB", "TB"]
    unit_index = 0
    while size >= 1024 and unit_index < len(units) - 1:
        size /= 1024
        unit_index += 1
    if unit_index == 0:
        return f"{int(size)} B"
    return f"{size:.1f} {units[unit_index]}"


def estimate_lance_video_payload_bytes(frame_count: int, chunk_count: int, *, dimension: int) -> int:
    dim = max(int(dimension or 0), 0)
    frames = max(int(frame_count or 0), 0)
    chunks = max(int(chunk_count or 0), 0)
    vector_bytes = (frames + chunks) * dim * 4
    meta_bytes = frames * _FRAME_ROW_META_BYTES + chunks * _CHUNK_ROW_META_BYTES
    return vector_bytes + meta_bytes


def allocate_lance_dir_bytes_by_weight(lance_dir_bytes: int, weights: dict[str, int]) -> dict[str, int]:
    total_weight = sum(max(int(value or 0), 0) for value in weights.values())
    if lance_dir_bytes <= 0 or total_weight <= 0:
        return {video_id: 0 for video_id in weights}
    allocated = {
        video_id: int(lance_dir_bytes * max(int(weight or 0), 0) / total_weight)
        for video_id, weight in weights.items()
    }
    remainder = int(lance_dir_bytes) - sum(allocated.values())
    if remainder > 0:
        target_video_id = max(weights, key=lambda video_id: max(int(weights.get(video_id, 0) or 0), 0))
        allocated[target_video_id] = allocated.get(target_video_id, 0) + remainder
    return allocated


def sum_legacy_vector_npy_bytes(vector_dir: str) -> int:
    folder = os.path.normpath(str(vector_dir or ""))
    if not folder or not os.path.isdir(folder):
        return 0
    total = 0
    for name in os.listdir(folder):
        if not name.lower().endswith("_vectors.npy"):
            continue
        file_path = os.path.join(folder, name)
        if not os.path.isfile(file_path):
            continue
        try:
            total += os.path.getsize(file_path)
        except OSError:
            continue
    return total


def get_lance_dir(profile_base_dir: str) -> str:
    return os.path.join(os.path.normpath(profile_base_dir), LANCE_DIR_NAME)


def get_lance_state_file(profile_base_dir: str) -> str:
    return os.path.join(get_lance_dir(profile_base_dir), "import_state.json")


def begin_lance_index_batch(profile_base_dir: str, progress_callback: ProgressCallback | None = None) -> None:
    key = os.path.normpath(str(profile_base_dir or ""))
    if not key:
        return
    try:
        recover_interrupted_lance_upserts(key)
    except Exception as exc:
        logger.error("Lance upsert journal recovery failed at batch start: %s", exc, exc_info=True)
    with _BATCH_STATE_LOCK:
        _INDEX_BATCH_DEPTH[key] = int(_INDEX_BATCH_DEPTH.get(key, 0) or 0) + 1
        if progress_callback is not None:
            _INDEX_BATCH_PROGRESS[key] = progress_callback


def end_lance_index_batch(profile_base_dir: str) -> None:
    key = os.path.normpath(str(profile_base_dir or ""))
    if not key:
        return
    with _BATCH_STATE_LOCK:
        depth = int(_INDEX_BATCH_DEPTH.get(key, 0) or 0)
        if depth > 1:
            _INDEX_BATCH_DEPTH[key] = depth - 1
            return
        _INDEX_BATCH_DEPTH.pop(key, None)
        progress_callback = _INDEX_BATCH_PROGRESS.pop(key, None)
    refresh_import_state(key)
    _invalidate_lance_search_caches(key)
    drop_lance_vector_indexes(key)
    if is_lance_ann_enabled():
        ensure_lance_vector_indexes(
            key,
            progress_callback=progress_callback,
            min_rows=resolve_lance_ann_min_rows(),
        )


def lance_index_batch_active(profile_base_dir: str) -> bool:
    key = os.path.normpath(str(profile_base_dir or ""))
    with _BATCH_STATE_LOCK:
        return int(_INDEX_BATCH_DEPTH.get(key, 0) or 0) > 0


def _count_profile_ready_videos(profile_base_dir: str) -> int:
    from src.storage.profile_library_store import get_library_db_path

    profile_base_dir = os.path.normpath(profile_base_dir)
    meta_file = os.path.join(profile_base_dir, "meta.json")
    db_path = get_library_db_path(profile_base_dir)
    if not os.path.isfile(meta_file) and not os.path.isfile(db_path):
        return 0
    meta = load_metadata(meta_file)
    count = 0
    for lib_data in (meta.get("libraries") or {}).values():
        for info in (lib_data.get("files") or {}).values():
            if str(info.get("asset_state", "")).strip().lower() != "ready":
                continue
            if str(info.get("vid", "") or "").strip():
                count += 1
    return count


count_profile_ready_videos = _count_profile_ready_videos


def _finalize_lance_maintenance(profile_base_dir: str) -> None:
    refresh_import_state(profile_base_dir)
    _invalidate_lance_search_caches(profile_base_dir)


def _lance_vector_index_status(table) -> tuple[bool, int]:
    try:
        indices = table.list_indices()
    except Exception:
        return False, 0
    for index in indices or []:
        columns = list(getattr(index, "columns", None) or [])
        if "vector" not in columns:
            continue
        unindexed = int(getattr(index, "num_unindexed_rows", 0) or 0)
        return True, unindexed
    return False, 0


def lance_ivf_partition_count(row_count: int) -> int:
    """How many IVF partitions Lance can train for this many vectors.

    Lance keeps about 256 vectors to train each partition. Asking for more
    only logs a warning and then trains fewer.
    """
    rows = max(int(row_count), 1)
    trainable = max(1, rows // 256)
    target = max(1, int(rows**0.5))
    return max(1, min(256, target, trainable))


def ensure_lance_vector_indexes(
    profile_base_dir: str,
    *,
    progress_callback: ProgressCallback | None = None,
    min_rows: int | None = None,
    config=None,
) -> dict:
    """Optional IVF_PQ index for speed; disabled by default because it reduces recall accuracy."""
    if not is_lance_ann_enabled(config):
        return {"built": [], "skipped": ["disabled"]}

    from lancedb.index import IvfPq

    profile_base_dir = os.path.normpath(profile_base_dir)
    if not os.path.isdir(get_lance_dir(profile_base_dir)):
        return {"built": [], "skipped": []}

    if min_rows is None:
        min_rows = resolve_lance_ann_min_rows(config)
    min_rows = max(int(min_rows or 0), 1)

    db = _connect_lance(profile_base_dir)
    built: list[str] = []
    skipped: list[str] = []
    for table_name in (FRAMES_TABLE_NAME, CHUNKS_TABLE_NAME, DIALOGUE_SEGMENTS_TABLE_NAME):
        if table_name not in _list_table_names(db):
            skipped.append(table_name)
            continue
        table = db.open_table(table_name)
        row_count = int(table.count_rows())
        if row_count < max(int(min_rows or 0), 1):
            skipped.append(table_name)
            continue
        has_index, unindexed_rows = _lance_vector_index_status(table)
        if has_index and unindexed_rows <= 0:
            skipped.append(table_name)
            continue
        if progress_callback:
            progress_callback(
                96,
                f"index_progress|lance_index|0|0|{row_count}|{row_count}|{table_name}",
            )
        num_partitions = lance_ivf_partition_count(row_count)
        try:
            table.create_index(
                "vector",
                config=IvfPq(
                    distance_type="cosine",
                    num_partitions=num_partitions,
                    num_sub_vectors=16,
                ),
                replace=not has_index,
            )
            built.append(table_name)
        except Exception as exc:
            logger.warning("Failed to build Lance ANN index for %s: %s", table_name, exc)
            skipped.append(table_name)
    return {"built": built, "skipped": skipped}


def drop_lance_vector_indexes(profile_base_dir: str) -> dict:
    """Remove IVF/PQ ANN indexes so Lance falls back to exact vector search."""
    profile_base_dir = os.path.normpath(profile_base_dir)
    _assert_user_data_mutation_allowed(profile_base_dir, action="drop Lance ANN indexes")
    if not os.path.isdir(get_lance_dir(profile_base_dir)):
        return {"dropped": []}

    db = _connect_lance(profile_base_dir)
    dropped: list[str] = []
    for table_name in (FRAMES_TABLE_NAME, CHUNKS_TABLE_NAME, DIALOGUE_SEGMENTS_TABLE_NAME):
        if table_name not in _list_table_names(db):
            continue
        table = db.open_table(table_name)
        try:
            indices = table.list_indices()
        except Exception as exc:
            logger.debug("Failed to list Lance indices for %s: %s", table_name, exc)
            continue
        for index in indices or []:
            columns = list(getattr(index, "columns", None) or [])
            if "vector" not in columns:
                continue
            index_name = str(getattr(index, "name", "") or "vector_idx")
            try:
                table.drop_index(index_name)
                dropped.append(f"{table_name}:{index_name}")
            except Exception as exc:
                logger.warning("Failed to drop Lance index %s on %s: %s", index_name, table_name, exc)
    if dropped:
        refresh_import_state(profile_base_dir)
        _invalidate_lance_search_caches(profile_base_dir)
    return {"dropped": dropped}


def compact_lance_storage(profile_base_dir: str) -> None:
    profile_base_dir = os.path.normpath(str(profile_base_dir or ""))
    _assert_user_data_mutation_allowed(profile_base_dir, action="compact Lance storage")
    profile_base_dir = os.path.normpath(profile_base_dir)
    if not os.path.isdir(get_lance_dir(profile_base_dir)):
        return
    try:
        db = _connect_lance(profile_base_dir)
        for table_name in (FRAMES_TABLE_NAME, CHUNKS_TABLE_NAME, DIALOGUE_SEGMENTS_TABLE_NAME):
            if table_name not in _list_table_names(db):
                continue
            db.open_table(table_name).optimize()
        refresh_import_state(profile_base_dir)
        _invalidate_lance_search_caches(profile_base_dir)
    except Exception as exc:
        logger.warning("Failed to compact Lance storage for %s: %s", profile_base_dir, exc)


def collect_meta_video_ids(meta) -> set[str]:
    valid_ids = set()
    for lib_data in (meta.get("libraries") or {}).values():
        for info in (lib_data.get("files") or {}).values():
            video_id = str(info.get("vid", "") or "").strip()
            if video_id:
                valid_ids.add(video_id)
    return valid_ids


def garbage_collect_orphan_lance_videos(
    meta,
    config=None,
    *,
    compact: bool = True,
    refresh_state: bool = True,
) -> list[str]:
    from src.storage.config_store import get_local_model_asset_dirs
    from src.storage.lance_search_index import get_lance_indexed_video_ids, lance_search_is_ready

    model_dirs = get_local_model_asset_dirs(config=config)
    profile_base_dir = os.path.normpath(model_dirs["base_dir"])
    _assert_user_data_mutation_allowed(profile_base_dir, action="orphan Lance GC")
    if not lance_search_is_ready(profile_base_dir):
        return []

    valid_ids = collect_meta_video_ids(meta)
    indexed_ids = get_lance_indexed_video_ids(profile_base_dir)
    orphan_ids = sorted(indexed_ids - valid_ids)
    if not orphan_ids:
        return []
    # Hard stop: empty meta must never mass-delete a populated Lance library.
    if not valid_ids and indexed_ids:
        logger.error(
            "Refusing orphan Lance GC: meta has 0 video ids but Lance has %d indexed videos "
            "(would wipe the library). profile=%s",
            len(indexed_ids),
            profile_base_dir,
        )
        return []

    for video_id in orphan_ids:
        delete_profile_video_vectors(
            video_id,
            config=config,
            refresh_state=False,
        )
    if refresh_state:
        refresh_import_state(profile_base_dir)
        _invalidate_lance_search_caches(profile_base_dir)
    if compact:
        compact_lance_storage(profile_base_dir)
    return orphan_ids


def read_lance_profile_summary(profile_base_dir: str, *, include_dir_size: bool = True) -> dict:
    """Read-only Lance table stats for diagnostics UI (does not rewrite import_state)."""
    from src.storage.lance_search_index import get_lance_indexed_video_ids, lance_search_is_ready

    profile_base_dir = os.path.normpath(profile_base_dir)
    summary = {
        "ready": False,
        "frame_rows": 0,
        "chunk_rows": 0,
        "indexed_video_count": 0,
        "dimension": 0,
        "lance_dir_bytes": 0,
    }
    if not os.path.isdir(get_lance_dir(profile_base_dir)):
        return summary
    try:
        if include_dir_size:
            summary["lance_dir_bytes"] = directory_size_bytes(get_lance_dir(profile_base_dir))
        summary["ready"] = lance_search_is_ready(profile_base_dir)
        summary["indexed_video_count"] = len(get_lance_indexed_video_ids(profile_base_dir))
        db = _connect_lance(profile_base_dir)
        if FRAMES_TABLE_NAME in _list_table_names(db):
            table = db.open_table(FRAMES_TABLE_NAME)
            summary["frame_rows"] = int(table.count_rows())
            if summary["frame_rows"] > 0:
                sample = table.search().select(["vector"]).limit(1).to_arrow()
                vector_value = sample["vector"][0].as_py()
                summary["dimension"] = len(vector_value or [])
        if CHUNKS_TABLE_NAME in _list_table_names(db):
            summary["chunk_rows"] = int(db.open_table(CHUNKS_TABLE_NAME).count_rows())
    except Exception as exc:
        logger.debug("Failed to read Lance profile summary for %s: %s", profile_base_dir, exc)
    return summary


def _vector_field_name(dimension: int):
    pa = _pa()
    return pa.field("vector", pa.list_(pa.float32(), dimension))


def frames_table_schema(dimension: int):
    pa = _pa()
    return pa.schema(
        [
            pa.field("video_id", pa.string()),
            pa.field("library_path", pa.string()),
            pa.field("video_path", pa.string()),
            pa.field("frame_index", pa.int32()),
            pa.field("timestamp", pa.float32()),
            _vector_field_name(dimension),
        ]
    )


def chunks_table_schema(dimension: int):
    pa = _pa()
    return pa.schema(
        [
            pa.field("video_id", pa.string()),
            pa.field("library_path", pa.string()),
            pa.field("video_path", pa.string()),
            pa.field("start", pa.float32()),
            pa.field("end", pa.float32()),
            _vector_field_name(dimension),
        ]
    )


def dialogue_segments_table_schema(dimension: int):
    pa = _pa()
    return pa.schema(
        [
            pa.field("video_id", pa.string()),
            pa.field("library_path", pa.string()),
            pa.field("video_path", pa.string()),
            pa.field("start", pa.float32()),
            pa.field("end", pa.float32()),
            pa.field("text", pa.string()),
            pa.field("language", pa.string()),
            pa.field("asr_source", pa.string()),
            pa.field("embedding_spec", pa.string()),
            _vector_field_name(dimension),
        ]
    )


def serialize_embedding_spec(spec: dict | None) -> str:
    payload = dict(spec or {})
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _read_import_state(profile_base_dir: str) -> dict:
    from src.storage.profile_library_store import load_import_state_dict

    try:
        return load_import_state_dict(profile_base_dir)
    except Exception as exc:
        logger.warning("Unreadable profile library import state %s: %s", profile_base_dir, exc)
        return {}


def _write_import_state(profile_base_dir: str, payload: dict) -> None:
    from src.storage.profile_library_store import save_import_state_dict

    save_import_state_dict(profile_base_dir, payload if isinstance(payload, dict) else {})


def _merge_import_state_videos(previous: dict, payload: dict) -> dict:
    merged = dict(payload)
    if isinstance(previous.get("videos"), dict):
        merged["videos"] = previous["videos"]
    return merged


def get_stored_chunk_config(profile_base_dir: str, video_id: str):
    from src.storage.profile_library_store import get_stored_chunk_config as _get_chunk

    return _get_chunk(profile_base_dir, video_id)


def set_stored_chunk_config(profile_base_dir: str, video_id: str, chunk_config: dict) -> None:
    from src.storage.profile_library_store import set_stored_chunk_config as _set_chunk

    _set_chunk(profile_base_dir, video_id, chunk_config)


def get_dialogue_index_state(profile_base_dir: str, video_id: str) -> str:
    from src.storage.profile_library_store import get_dialogue_index_state as _get_dialogue

    value = str(_get_dialogue(profile_base_dir, video_id) or "").strip().lower()
    if value in _DIALOGUE_INDEX_STATES:
        return value
    return DIALOGUE_INDEX_STATE_MISSING


def set_dialogue_index_state(
    profile_base_dir: str,
    video_id: str,
    dialogue_index_state: str,
    *,
    extras: dict | None = None,
) -> None:
    from src.storage.profile_library_store import set_dialogue_index_state as _set_dialogue

    _set_dialogue(
        profile_base_dir,
        video_id,
        dialogue_index_state,
        extras=extras,
    )


def _connect_lance(profile_base_dir: str):
    import lancedb

    profile_base_dir = os.path.normpath(str(profile_base_dir or ""))
    lance_dir = get_lance_dir(profile_base_dir)
    os.makedirs(lance_dir, exist_ok=True)
    if profile_base_dir and profile_base_dir not in _RECOVERED_UPSERT_PROFILES:
        # Mark first so nested connects during recovery do not recurse.
        _RECOVERED_UPSERT_PROFILES.add(profile_base_dir)
        try:
            recover_interrupted_lance_upserts(profile_base_dir)
        except Exception as exc:
            logger.error(
                "Lance upsert journal recovery failed for %s: %s",
                profile_base_dir,
                exc,
                exc_info=True,
            )
        try:
            normalize_lance_video_path_case(profile_base_dir)
        except Exception as exc:
            logger.error(
                "Lance video_path case normalize failed for %s: %s",
                profile_base_dir,
                exc,
                exc_info=True,
            )
    return lancedb.connect(lance_dir)


def _upsert_journal_path(profile_base_dir: str) -> str:
    return os.path.join(get_lance_dir(profile_base_dir), _UPSERT_JOURNAL_NAME)


def _read_upsert_journal(profile_base_dir: str) -> dict | None:
    path = _upsert_journal_path(profile_base_dir)
    if not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
    except Exception as exc:
        logger.error("Unreadable Lance upsert journal %s: %s", path, exc)
        return None
    return payload if isinstance(payload, dict) else None


def _write_upsert_journal(profile_base_dir: str, payload: dict) -> None:
    path = _upsert_journal_path(profile_base_dir)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp_path = f"{path}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, separators=(",", ":"))
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp_path, path)


def _clear_upsert_journal(profile_base_dir: str) -> None:
    path = _upsert_journal_path(profile_base_dir)
    try:
        os.remove(path)
    except FileNotFoundError:
        pass
    except Exception as exc:
        logger.warning("Failed to clear Lance upsert journal %s: %s", path, exc)


def _table_version(db, table_name: str) -> int | None:
    if table_name not in _list_table_names(db):
        return None
    try:
        return int(db.open_table(table_name).version)
    except Exception as _swallowed:
        from src.app.logging_utils import note_swallowed
        note_swallowed(_swallowed, 'src/storage/lance_store.py:661')
        return None


def _restore_table_to_version(db, table_name: str, pre_version: int | None) -> None:
    names = _list_table_names(db)
    if pre_version is None:
        # Table did not exist before this upsert; drop a partially created one.
        if table_name in names:
            try:
                db.drop_table(table_name)
            except Exception as exc:
                logger.error("Failed dropping partial Lance table %s: %s", table_name, exc)
        return
    if table_name not in names:
        return
    table = db.open_table(table_name)
    current = int(getattr(table, "version", pre_version) or pre_version)
    if current == int(pre_version):
        return
    table.restore(int(pre_version))


def _restore_from_upsert_journal(profile_base_dir: str, db=None) -> bool:
    journal = _read_upsert_journal(profile_base_dir)
    if not journal:
        return False
    video_id = str(journal.get("video_id", "") or "")
    tables = journal.get("tables") or []
    if not isinstance(tables, list) or not tables:
        _clear_upsert_journal(profile_base_dir)
        return False
    if db is None:
        import lancedb

        db = lancedb.connect(get_lance_dir(profile_base_dir))
    logger.error(
        "Restoring Lance tables after interrupted upsert video_id=%s tables=%s",
        video_id or "-",
        [item.get("table") for item in tables if isinstance(item, dict)],
    )
    for item in tables:
        if not isinstance(item, dict):
            continue
        table_name = str(item.get("table", "") or "").strip()
        if not table_name:
            continue
        pre_version = item.get("pre_version", None)
        if pre_version is not None:
            pre_version = int(pre_version)
        try:
            _restore_table_to_version(db, table_name, pre_version)
        except Exception as exc:
            logger.error(
                "Failed restoring Lance table %s to version %s: %s",
                table_name,
                pre_version,
                exc,
                exc_info=True,
            )
            raise
    _clear_upsert_journal(profile_base_dir)
    _invalidate_lance_search_caches(profile_base_dir)
    return True


def recover_interrupted_lance_upserts(profile_base_dir: str) -> bool:
    """Roll back a crash/kill mid-upsert using the on-disk version journal."""
    profile_base_dir = os.path.normpath(str(profile_base_dir or ""))
    if not profile_base_dir or not os.path.isdir(get_lance_dir(profile_base_dir)):
        return False
    with _profile_mutation_lock(profile_base_dir):
        if not _read_upsert_journal(profile_base_dir):
            return False
        return _restore_from_upsert_journal(profile_base_dir)


def _journaled_replace_video_tables(
    profile_base_dir: str,
    db,
    video_id: str,
    replacements: list[tuple[str, pa.Schema, list[dict]]],
) -> None:
    """Delete-then-append across one or more tables with crash-safe version journaling.

    A durable journal records each table's pre-mutation Lance version. On exception or
    process death before the journal is cleared, ``recover_interrupted_lance_upserts``
    restores those versions so other videos in the table are not left half-written.
    """
    profile_base_dir = os.path.normpath(str(profile_base_dir or ""))
    if not profile_base_dir:
        raise ValueError("profile_base_dir required for journaled Lance replace")
    with _profile_mutation_lock(profile_base_dir):
        _journaled_replace_video_tables_locked(profile_base_dir, db, video_id, replacements)


def _journaled_replace_video_tables_locked(
    profile_base_dir: str,
    db,
    video_id: str,
    replacements: list[tuple[str, pa.Schema, list[dict]]],
) -> None:
    _assert_user_data_mutation_allowed(profile_base_dir, action="journaled Lance replace")
    if _read_upsert_journal(profile_base_dir):
        # Previous run died mid-upsert; restore before starting another mutation.
        _restore_from_upsert_journal(profile_base_dir, db)

    tables_meta = []
    for table_name, _schema, _rows in replacements:
        tables_meta.append(
            {
                "table": table_name,
                "pre_version": _table_version(db, table_name),
            }
        )
    _write_upsert_journal(
        profile_base_dir,
        {
            "video_id": str(video_id or ""),
            "tables": tables_meta,
        },
    )
    try:
        for table_name, schema, new_rows in replacements:
            _delete_video_rows(db, table_name, video_id)
            if new_rows:
                _append_rows_to_table(db, table_name, schema, new_rows)
        _clear_upsert_journal(profile_base_dir)
    except Exception:
        try:
            _restore_from_upsert_journal(profile_base_dir, db)
        except Exception as restore_exc:
            logger.error(
                "Lance journal restore failed for %s: %s",
                video_id,
                restore_exc,
                exc_info=True,
            )
        raise


def _video_id_from_vector_file(file_name: str) -> str:
    suffix = "_vectors.npy"
    lower = file_name.lower()
    if not lower.endswith(suffix):
        return ""
    return file_name[: -len(suffix)]


def build_video_lookup(meta: dict) -> dict[str, dict[str, str]]:
    """Map video_id -> {library_path, video_path} from profile meta.json."""
    lookup: dict[str, dict[str, str]] = {}
    libraries = (meta or {}).get("libraries") or {}
    if not isinstance(libraries, dict):
        return lookup

    for root_path, lib_data in libraries.items():
        if not isinstance(lib_data, dict):
            continue
        library_path = canonicalize_library_path(root_path)
        files = lib_data.get("files") or {}
        if not isinstance(files, dict):
            continue
        for rel_path, info in files.items():
            if not isinstance(info, dict):
                continue
            video_id = str(info.get("vid", "") or "").strip()
            if not video_id:
                continue
            abs_path = canonicalize_video_path(os.path.join(root_path, rel_path))
            lookup[video_id] = {
                "library_path": library_path,
                "video_path": abs_path,
            }
    return lookup


def _infer_vector_dimension(vectors) -> int:
    array = np.asarray(vectors, dtype=np.float32)
    if array.ndim == 1:
        return int(array.shape[0])
    if array.ndim >= 2:
        return int(array.shape[1])
    return 0


def _vectors_to_fixed_list(vectors, dimension: int) -> list[list[float]]:
    from src.core.vector_norm import normalize_vectors as _normalize_vectors

    array = _normalize_vectors(vectors)
    if array.size == 0:
        return []
    if array.shape[1] != dimension:
        raise ValueError(f"Expected vector dimension {dimension}, got {array.shape[1]}")
    return array.tolist()


def _build_frame_rows(
    video_id: str,
    vectors,
    timestamps,
    *,
    library_path: str,
    video_path: str,
    dimension: int,
) -> list[dict]:
    vector_rows = _vectors_to_fixed_list(vectors, dimension)
    timestamp_values = np.asarray(timestamps, dtype=np.float32).reshape(-1)
    if len(vector_rows) != len(timestamp_values):
        raise ValueError(
            f"Mismatched vector/timestamp counts for {video_id}: "
            f"{len(vector_rows)} vs {len(timestamp_values)}"
        )
    return [
        {
            "video_id": video_id,
            "library_path": library_path,
            "video_path": video_path,
            "frame_index": int(frame_index),
            "timestamp": float(timestamp_values[frame_index]),
            "vector": vector_rows[frame_index],
        }
        for frame_index in range(len(vector_rows))
    ]


def _build_chunk_rows(
    video_id: str,
    chunks,
    *,
    library_path: str,
    video_path: str,
    dimension: int,
) -> list[dict]:
    from src.core.semantic_chunking import close_chunk_ranges

    rows = []
    for chunk in close_chunk_ranges(chunks or []):
        embedding = np.asarray(chunk.get("embedding"), dtype=np.float32).reshape(-1)
        if embedding.size == 0:
            continue
        if embedding.shape[0] != dimension:
            raise ValueError(
                f"Chunk dimension mismatch for {video_id}: expected {dimension}, got {embedding.shape[0]}"
            )
        norm = float(np.linalg.norm(embedding))
        if norm > 0:
            embedding = embedding / norm
        rows.append(
            {
                "video_id": video_id,
                "library_path": library_path,
                "video_path": video_path,
                "start": float(chunk.get("start", 0.0)),
                "end": float(chunk.get("end", 0.0)),
                "vector": embedding.astype(np.float32).tolist(),
            }
        )
    return rows


def _list_table_names(db) -> list[str]:
    list_tables = getattr(db, "list_tables", None)
    if callable(list_tables):
        result = list_tables()
        tables = getattr(result, "tables", None)
        if isinstance(tables, list):
            return [str(name) for name in tables]
        if isinstance(result, list):
            return [str(name) for name in result]
    table_names = getattr(db, "table_names", None)
    if callable(table_names):
        return [str(name) for name in table_names()]
    return []


def _append_rows_to_table(db, table_name: str, schema: pa.Schema, rows: list[dict]):
    if not rows:
        return
    if table_name not in _list_table_names(db):
        db.create_table(table_name, data=rows, schema=schema)
        return
    db.open_table(table_name).add(rows)


def _delete_video_rows(db, table_name: str, video_id: str) -> None:
    if table_name not in _list_table_names(db):
        return
    table = db.open_table(table_name)
    safe_id = video_id.replace("'", "''")
    table.delete(f"video_id = '{safe_id}'")


def _replace_video_rows(
    profile_base_dir: str,
    db,
    table_name: str,
    schema: pa.Schema,
    video_id: str,
    new_rows: list[dict],
) -> None:
    """Journaled single-table replace (crash-safe)."""
    _journaled_replace_video_tables(
        profile_base_dir,
        db,
        video_id,
        [(table_name, schema, new_rows)],
    )


def import_video_npy_to_lance(
    db,
    *,
    video_id: str,
    vector_file: str,
    video_lookup: dict[str, dict[str, str]],
    profile_base_dir: str = "",
    dimension: int | None = None,
    replace_existing: bool = True,
) -> dict:
    """Import one ``*_vectors.npy`` file into Lance tables."""
    stats = {
        "video_id": video_id,
        "vector_file": vector_file,
        "frame_rows": 0,
        "chunk_rows": 0,
        "skipped": False,
        "error": "",
    }
    if not video_id or not os.path.isfile(vector_file):
        stats["skipped"] = True
        return stats

    try:
        from src.core.faiss_index import load_vectors

        data = load_vectors(vector_file)
    except Exception as exc:
        stats["error"] = str(exc)
        return stats

    if not isinstance(data, dict):
        stats["error"] = "invalid payload"
        return stats

    vectors = data.get("vector")
    timestamps = data.get("timestamps")
    if vectors is None or timestamps is None:
        stats["error"] = "missing vector/timestamps"
        return stats

    resolved_dimension = int(dimension or _infer_vector_dimension(vectors))
    if resolved_dimension <= 0:
        stats["error"] = "invalid vector dimension"
        return stats

    location = video_lookup.get(video_id) or {}
    library_path = str(location.get("library_path", "") or "")
    video_path = str(location.get("video_path", "") or "")

    try:
        from src.core.semantic_chunking import unpack_chunks

        frame_rows = _build_frame_rows(
            video_id,
            vectors,
            timestamps,
            library_path=library_path,
            video_path=video_path,
            dimension=resolved_dimension,
        )
        chunk_rows = _build_chunk_rows(
            video_id,
            unpack_chunks(data.get("chunks")),
            library_path=library_path,
            video_path=video_path,
            dimension=resolved_dimension,
        )
    except ValueError as exc:
        stats["error"] = str(exc)
        return stats

    if replace_existing:
        if not profile_base_dir:
            stats["error"] = "missing profile_base_dir for journaled Lance replace"
            return stats
        _journaled_replace_video_tables(
            profile_base_dir,
            db,
            video_id,
            [
                (FRAMES_TABLE_NAME, frames_table_schema(resolved_dimension), frame_rows),
                (CHUNKS_TABLE_NAME, chunks_table_schema(resolved_dimension), chunk_rows),
            ],
        )
    else:
        if frame_rows:
            _append_rows_to_table(db, FRAMES_TABLE_NAME, frames_table_schema(resolved_dimension), frame_rows)
        if chunk_rows:
            _append_rows_to_table(db, CHUNKS_TABLE_NAME, chunks_table_schema(resolved_dimension), chunk_rows)
    if frame_rows:
        stats["frame_rows"] = len(frame_rows)
    if chunk_rows:
        stats["chunk_rows"] = len(chunk_rows)
    chunk_config = data.get("chunk_config")
    if isinstance(chunk_config, dict) and profile_base_dir:
        set_stored_chunk_config(profile_base_dir, video_id, chunk_config)
    return stats


def import_npy_to_lance(
    profile_base_dir: str,
    *,
    replace_existing: bool = True,
    progress_callback: ProgressCallback | None = None,
) -> dict:
    """Import all per-video ``*_vectors.npy`` under one model profile into LanceDB."""
    profile_base_dir = os.path.normpath(profile_base_dir)
    summary = {
        "profile_base_dir": profile_base_dir,
        "videos_total": 0,
        "videos_imported": 0,
        "videos_skipped": 0,
        "videos_failed": 0,
        "frame_rows": 0,
        "chunk_rows": 0,
        "dimension": 0,
        "errors": [],
        "busy": False,
    }
    from src.services.indexing_runtime_status import clear_index_sync_running, try_acquire_index_sync

    if not try_acquire_index_sync(profile_base_dir):
        summary["busy"] = True
        summary["errors"].append("An indexing task is already running.")
        return summary
    try:
        with _profile_mutation_lock(profile_base_dir):
            return _import_npy_to_lance_locked(
                profile_base_dir,
                summary,
                replace_existing=replace_existing,
                progress_callback=progress_callback,
            )
    finally:
        clear_index_sync_running()


def _import_npy_to_lance_locked(
    profile_base_dir: str,
    summary: dict,
    *,
    replace_existing: bool = True,
    progress_callback: ProgressCallback | None = None,
) -> dict:
    meta_file = os.path.join(profile_base_dir, "meta.json")
    vector_dir = os.path.join(profile_base_dir, "vector")

    if not os.path.isdir(vector_dir):
        summary["errors"].append(f"vector dir not found: {vector_dir}")
        return summary

    # load_metadata reads profile library.db (and migrates legacy meta.json if present).
    meta = load_metadata(meta_file)
    video_lookup = build_video_lookup(meta)
    npy_files = sorted(
        name
        for name in os.listdir(vector_dir)
        if name.lower().endswith("_vectors.npy")
    )
    summary["videos_total"] = len(npy_files)
    if not npy_files:
        return summary

    db = _connect_lance(profile_base_dir)
    if replace_existing:
        for table_name in _list_table_names(db):
            db.drop_table(table_name)

    locked_dimension = 0
    for index, file_name in enumerate(npy_files, start=1):
        video_id = _video_id_from_vector_file(file_name)
        vector_file = os.path.join(vector_dir, file_name)
        if progress_callback:
            progress_callback(
                int(index * 100 / max(len(npy_files), 1)),
                f"{index}/{len(npy_files)} {file_name}",
            )

        per_video = import_video_npy_to_lance(
            db,
            video_id=video_id,
            vector_file=vector_file,
            video_lookup=video_lookup,
            profile_base_dir=profile_base_dir,
            dimension=locked_dimension or None,
            replace_existing=not replace_existing,
        )
        if per_video.get("error"):
            summary["videos_failed"] += 1
            summary["errors"].append(f"{file_name}: {per_video['error']}")
            continue
        if per_video.get("skipped"):
            summary["videos_skipped"] += 1
            continue

        summary["videos_imported"] += 1
        summary["frame_rows"] += int(per_video.get("frame_rows", 0))
        summary["chunk_rows"] += int(per_video.get("chunk_rows", 0))
        if not locked_dimension:
            try:
                from src.core.faiss_index import load_vectors

                data = load_vectors(vector_file)
                locked_dimension = _infer_vector_dimension(data.get("vector"))
                summary["dimension"] = locked_dimension
            except Exception as exc:
                from src.app.logging_utils import note_swallowed

                note_swallowed(exc, "src/storage/lance_store.py:infer_import_dimension")

    _write_import_state(
        profile_base_dir,
        _merge_import_state_videos(
            _read_import_state(profile_base_dir),
            {
                "storage_version": LANCE_STORAGE_VERSION,
                "profile_base_dir": profile_base_dir,
                "videos_total": summary["videos_total"],
                "videos_imported": summary["videos_imported"],
                "videos_failed": summary["videos_failed"],
                "frame_rows": summary["frame_rows"],
                "chunk_rows": summary["chunk_rows"],
                "dimension": summary["dimension"],
            },
        ),
    )
    return summary


def refresh_import_state(profile_base_dir: str) -> dict:
    profile_base_dir = os.path.normpath(profile_base_dir)
    db = _connect_lance(profile_base_dir)
    frame_rows = 0
    chunk_rows = 0
    dimension = 0
    if FRAMES_TABLE_NAME in _list_table_names(db):
        table = db.open_table(FRAMES_TABLE_NAME)
        frame_rows = int(table.count_rows())
        if frame_rows > 0:
            sample = table.search().select(["vector"]).limit(1).to_arrow()
            vector_value = sample["vector"][0].as_py()
            dimension = len(vector_value or [])
    if CHUNKS_TABLE_NAME in _list_table_names(db):
        chunk_rows = int(db.open_table(CHUNKS_TABLE_NAME).count_rows())
    dialogue_rows = 0
    if DIALOGUE_SEGMENTS_TABLE_NAME in _list_table_names(db):
        dialogue_rows = int(db.open_table(DIALOGUE_SEGMENTS_TABLE_NAME).count_rows())
    vector_dir = os.path.join(profile_base_dir, "vector")
    videos_total = _count_profile_ready_videos(profile_base_dir)
    if os.path.isdir(vector_dir):
        npy_total = sum(1 for name in os.listdir(vector_dir) if name.lower().endswith("_vectors.npy"))
        videos_total = max(videos_total, npy_total)
    payload = _merge_import_state_videos(
        _read_import_state(profile_base_dir),
        {
            "storage_version": LANCE_STORAGE_VERSION,
            "profile_base_dir": profile_base_dir,
            "videos_total": videos_total,
            "videos_imported": videos_total,
            "videos_failed": 0,
            "frame_rows": frame_rows,
            "chunk_rows": chunk_rows,
            "dialogue_rows": dialogue_rows,
            "dimension": dimension,
        },
    )
    _write_import_state(profile_base_dir, payload)
    return payload


def upsert_profile_video_vectors(
    video_id: str,
    config=None,
    *,
    library_path: str = "",
    video_path: str = "",
) -> dict:
    """Import one video from legacy ``*_vectors.npy`` into Lance.

    Hot-path indexing must use ``upsert_profile_video_vectors_from_arrays``.
    This helper remains for migration tooling and tests only.
    """
    logger.warning(
        "upsert_profile_video_vectors reads legacy npy for %s; prefer array upsert or startup migration",
        video_id,
    )
    from src.storage.config_store import get_local_model_asset_dirs

    video_id = str(video_id or "").strip()
    if not video_id:
        return {"error": "missing video_id"}

    model_dirs = get_local_model_asset_dirs(config=config)
    profile_base_dir = model_dirs["base_dir"]
    vector_file = os.path.join(model_dirs["vector_dir"], f"{video_id}_vectors.npy")
    if not os.path.isfile(vector_file):
        return {"error": f"vector file not found: {vector_file}"}

    meta = load_metadata(model_dirs["meta_file"]) if os.path.isfile(model_dirs["meta_file"]) else {}
    video_lookup = build_video_lookup(meta)
    if library_path and video_path:
        video_lookup[video_id] = {
            "library_path": canonicalize_library_path(library_path),
            "video_path": canonicalize_video_path(video_path),
        }

    db = _connect_lance(profile_base_dir)
    result = import_video_npy_to_lance(
        db,
        video_id=video_id,
        vector_file=vector_file,
        video_lookup=video_lookup,
        profile_base_dir=profile_base_dir,
        replace_existing=True,
    )
    refresh_import_state(profile_base_dir)
    _invalidate_lance_search_caches(profile_base_dir)
    return result


def delete_profile_dialogue_segments(
    video_id: str,
    *,
    profile_base_dir: str,
    refresh_state: bool = False,
) -> None:
    """Delete Lance ``dialogue_segments`` rows and mark dialogue state missing.

    Does not touch frames/chunks (visual CLIP index).
    """
    video_id = str(video_id or "").strip()
    base = os.path.normpath(str(profile_base_dir or "").strip())
    if not video_id or not base:
        return
    if os.path.isdir(get_lance_dir(base)):
        try:
            db = _connect_lance(base)
            _delete_video_rows(db, DIALOGUE_SEGMENTS_TABLE_NAME, video_id)
        except Exception:
            logger.warning(
                "Failed to delete Lance dialogue_segments for %s under %s",
                video_id,
                base,
                exc_info=True,
            )
    set_dialogue_index_state(
        base,
        video_id,
        DIALOGUE_INDEX_STATE_MISSING,
        extras={
            "dialogue_segment_rows": 0,
            "dialogue_asr_source": "",
            "dialogue_error": "",
        },
    )
    if refresh_state:
        try:
            refresh_import_state(base)
            _invalidate_lance_search_caches(base)
        except Exception as exc:
            from src.app.logging_utils import note_swallowed

            note_swallowed(exc, "src/storage/lance_store.py:refresh_after_delete")


def delete_profile_video_vectors(
    video_id: str,
    config=None,
    *,
    refresh_state: bool = True,
) -> None:
    """Delete Lance rows for one video.

    Set ``refresh_state=False`` when deleting many videos in a batch, then call
    ``refresh_import_state`` / ``compact_lance_storage`` once at the end.
    """
    from src.storage.config_store import get_local_model_asset_dirs

    video_id = str(video_id or "").strip()
    if not video_id:
        return
    model_dirs = get_local_model_asset_dirs(config=config)
    profile_base_dir = model_dirs["base_dir"]
    _assert_user_data_mutation_allowed(profile_base_dir, action="delete Lance video vectors")
    if not os.path.isdir(get_lance_dir(profile_base_dir)):
        return
    db = _connect_lance(profile_base_dir)
    _delete_video_rows(db, FRAMES_TABLE_NAME, video_id)
    _delete_video_rows(db, CHUNKS_TABLE_NAME, video_id)
    _delete_video_rows(db, DIALOGUE_SEGMENTS_TABLE_NAME, video_id)
    set_dialogue_index_state(profile_base_dir, video_id, DIALOGUE_INDEX_STATE_MISSING)
    if refresh_state:
        refresh_import_state(profile_base_dir)
        _invalidate_lance_search_caches(profile_base_dir)


def list_dialogue_transcript_segments(
    video_id: str = "",
    *,
    config=None,
    profile_base_dir: str = "",
) -> list[dict]:
    """Return deduped ASR transcript rows (text/time), ignoring embedding_spec.

    Dialogue text is managed independently of the active CLIP profile; vectors are
    regenerated separately when the search model changes.
    """
    from src.storage.config_store import get_local_model_asset_dirs

    if profile_base_dir:
        base_dir = os.path.normpath(profile_base_dir)
    else:
        base_dir = get_local_model_asset_dirs(config=config)["base_dir"]
    if not os.path.isdir(get_lance_dir(base_dir)):
        return []
    db = _connect_lance(base_dir)
    if DIALOGUE_SEGMENTS_TABLE_NAME not in _list_table_names(db):
        return []
    table = db.open_table(DIALOGUE_SEGMENTS_TABLE_NAME)
    builder = table.search().select(
        ["video_id", "video_path", "library_path", "start", "end", "text", "language", "asr_source"]
    )
    vid = str(video_id or "").strip()
    if vid:
        builder = builder.where(f"video_id = '{vid.replace(chr(39), chr(39)+chr(39))}'")
    try:
        arrow = builder.limit(200_000).to_arrow()
    except Exception as exc:
        logger.error("List dialogue transcripts failed: %s", exc)
        return []

    rows: list[dict] = []
    seen: set[tuple[str, float, float, str]] = set()
    for index in range(arrow.num_rows):
        text = str(arrow["text"][index].as_py() or "").strip()
        if not text:
            continue
        video_key = str(arrow["video_id"][index].as_py() or "")
        start = float(arrow["start"][index].as_py() or 0.0)
        end = float(arrow["end"][index].as_py() or 0.0)
        key = (video_key, round(start, 3), round(end, 3), text)
        if key in seen:
            continue
        seen.add(key)
        rows.append(
            {
                "video_id": video_key,
                "video_path": str(arrow["video_path"][index].as_py() or ""),
                "library_path": str(arrow["library_path"][index].as_py() or ""),
                "start": start,
                "end": end,
                "text": text,
                "language": str(arrow["language"][index].as_py() or "").strip(),
                "asr_source": str(arrow["asr_source"][index].as_py() or "").strip(),
            }
        )
    rows.sort(key=lambda item: (item["video_id"], item["start"], item["end"]))
    return rows


def upsert_profile_dialogue_segments(
    video_id: str,
    segments: list[dict],
    *,
    library_path: str = "",
    video_path: str = "",
    embedding_spec: dict | None = None,
    config=None,
    profile_base_dir: str = "",
) -> dict:
    """Replace all Lance ``dialogue_segments`` rows for one video.

    Product OCR / hard-subtitle indexing does **not** write here — transcripts
    go to SQLite via ``dialogue_transcript_store``. Kept for legacy installs,
    migration cleanup companions, and unit tests. Prefer
    ``delete_profile_dialogue_segments`` when clearing old Lance dialogue rows.

    Each segment dict needs: start, end, text, language, asr_source, vector
    (1d float array).
    """
    from src.storage.config_store import get_local_model_asset_dirs

    video_id = str(video_id or "").strip()
    if not video_id:
        return {"error": "missing video_id", "segment_rows": 0}

    if profile_base_dir:
        base_dir = os.path.normpath(profile_base_dir)
    else:
        base_dir = get_local_model_asset_dirs(config=config)["base_dir"]

    spec = dict(embedding_spec or {})
    try:
        dimension = int(spec.get("dimension") or 0)
    except (TypeError, ValueError):
        dimension = 0
    if dimension <= 0 and segments:
        sample = np.asarray((segments[0] or {}).get("vector"), dtype=np.float32).reshape(-1)
        dimension = int(sample.shape[0])
    if dimension <= 0:
        return {"error": "missing embedding dimension", "segment_rows": 0}

    spec_json = serialize_embedding_spec(spec)
    lib_path = canonicalize_library_path(library_path) if library_path else ""
    media_path = canonicalize_video_path(video_path)
    rows: list[dict] = []
    for item in segments or []:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text", "") or "").strip()
        if not text:
            continue
        embedding = np.asarray(item.get("vector"), dtype=np.float32).reshape(-1)
        if embedding.size != dimension:
            raise ValueError(
                f"Dialogue vector dimension mismatch for {video_id}: "
                f"expected {dimension}, got {embedding.shape[0]}"
            )
        norm = float(np.linalg.norm(embedding))
        if norm > 0:
            embedding = embedding / norm
        rows.append(
            {
                "video_id": video_id,
                "library_path": lib_path,
                "video_path": media_path,
                "start": float(item.get("start", 0.0) or 0.0),
                "end": float(item.get("end", 0.0) or 0.0),
                "text": text,
                "language": str(item.get("language", "") or "").strip(),
                "asr_source": str(item.get("asr_source", "") or "").strip(),
                "embedding_spec": spec_json,
                "vector": embedding.astype(np.float32).tolist(),
            }
        )

    db = _connect_lance(base_dir)
    _replace_video_rows(
        base_dir,
        db,
        DIALOGUE_SEGMENTS_TABLE_NAME,
        dialogue_segments_table_schema(dimension),
        video_id,
        rows,
    )
    refresh_import_state(base_dir)
    _invalidate_lance_search_caches(base_dir)
    return {"video_id": video_id, "segment_rows": len(rows), "dimension": dimension}


def resolve_vector_search_backend(config=None) -> str:
    return "lance"


def should_use_lance_search(config=None, *, profile_base_dir: str = "") -> bool:
    from src.storage.config_store import get_local_model_asset_dirs
    from src.storage.lance_search_index import lance_search_is_ready

    base_dir = profile_base_dir or get_local_model_asset_dirs(config=config)["base_dir"]
    return lance_search_is_ready(base_dir)


def should_use_lance_storage(config=None, *, profile_base_dir: str = "") -> bool:
    """Vectors are always persisted to Lance."""
    return True


def _invalidate_lance_search_caches(profile_base_dir: str = "") -> None:
    try:
        from src.services.search_assets import invalidate_search_asset_caches
        from src.storage.lance_search_index import invalidate_lance_runtime_caches

        invalidate_lance_runtime_caches(profile_base_dir)
        invalidate_search_asset_caches()
    except Exception as exc:
        from src.app.logging_utils import note_swallowed

        note_swallowed(exc, "src/storage/lance_store.py:invalidate_lance_search_caches")


def _sql_string_literal(value: str) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def _lance_one_video_path(db, existing: set[str], video_id: str) -> str:
    """One stored video_path for ``video_id``, ignoring library_path."""
    if FRAMES_TABLE_NAME not in existing:
        return ""
    try:
        table = db.open_table(FRAMES_TABLE_NAME)
        builder = table.search().select(["video_path"]).where(
            f"video_id = {_sql_string_literal(video_id)}"
        )
        if hasattr(builder, "limit"):
            builder = builder.limit(1)
        arrow = builder.to_arrow()
    except Exception as exc:
        logger.warning("Lance video_id lookup failed for %s: %s", video_id, exc)
        return ""
    if arrow.num_rows <= 0 or "video_path" not in arrow.column_names:
        return ""
    return str(arrow["video_path"][0].as_py() or "").strip()


def normalize_lance_video_path_case(profile_base_dir: str) -> dict:
    """Rewrite stored ``video_path`` values to the same case fold as library roots.

    Older rows kept the original filename casing (``VID_001.mp4``). Neighbor
    fetches then missed those rows after hits were enriched to the on-disk name.
    Safe to call repeatedly; a marker skips work after the first pass.
    """
    profile_base_dir = os.path.normpath(str(profile_base_dir or ""))
    if not profile_base_dir:
        return {"ok": True, "updates": 0, "skipped": "empty"}
    if profile_base_dir in _VIDEO_PATH_CASE_PROFILES:
        return {"ok": True, "updates": 0, "skipped": "session"}
    lance_dir = get_lance_dir(profile_base_dir)
    marker = os.path.join(lance_dir, _VIDEO_PATH_CASE_MARKER)
    if os.path.isfile(marker):
        _VIDEO_PATH_CASE_PROFILES.add(profile_base_dir)
        return {"ok": True, "updates": 0, "skipped": "marker"}
    if not os.path.isdir(lance_dir):
        _VIDEO_PATH_CASE_PROFILES.add(profile_base_dir)
        return {"ok": True, "updates": 0, "skipped": "no_lance"}

    updates = 0
    with _profile_mutation_lock(profile_base_dir):
        if os.path.isfile(marker):
            _VIDEO_PATH_CASE_PROFILES.add(profile_base_dir)
            return {"ok": True, "updates": 0, "skipped": "marker"}
        db = _connect_lance(profile_base_dir)
        existing = set(_list_table_names(db))
        table_names = (FRAMES_TABLE_NAME, CHUNKS_TABLE_NAME, DIALOGUE_SEGMENTS_TABLE_NAME)
        by_video: dict[str, str] = {}
        if FRAMES_TABLE_NAME in existing:
            try:
                table = db.open_table(FRAMES_TABLE_NAME)
                arrow = table.search().select(["video_id", "video_path"]).to_arrow()
                if arrow.num_rows > 0 and "video_id" in arrow.column_names:
                    for index in range(arrow.num_rows):
                        video_id = str(arrow["video_id"][index].as_py() or "").strip()
                        if not video_id or video_id in by_video:
                            continue
                        raw = ""
                        if "video_path" in arrow.column_names:
                            raw = str(arrow["video_path"][index].as_py() or "").strip()
                        by_video[video_id] = raw
            except Exception as exc:
                logger.warning(
                    "Failed scanning Lance frames for video_path case normalize under %s: %s",
                    profile_base_dir,
                    exc,
                )
        for video_id, raw_path in by_video.items():
            folded = canonicalize_video_path(raw_path)
            if not folded or folded == raw_path:
                continue
            where = f"video_id = {_sql_string_literal(video_id)}"
            for table_name in table_names:
                if table_name not in existing:
                    continue
                try:
                    table = db.open_table(table_name)
                    if not hasattr(table, "update"):
                        raise RuntimeError("lancedb Table.update unavailable")
                    table.update(where=where, values={"video_path": folded})
                    updates += 1
                except Exception as exc:
                    logger.warning(
                        "Lance video_path case normalize failed for %s in %s/%s: %s",
                        video_id,
                        profile_base_dir,
                        table_name,
                        exc,
                    )
        try:
            with open(marker, "w", encoding="utf-8") as handle:
                handle.write("1\n")
        except OSError as exc:
            logger.warning("Could not write video_path case marker under %s: %s", lance_dir, exc)
    _VIDEO_PATH_CASE_PROFILES.add(profile_base_dir)
    if updates:
        _invalidate_lance_search_caches(profile_base_dir)
    return {"ok": True, "updates": updates}


def remap_lance_library_roots(
    profile_base_dir: str,
    remaps: dict[str, str],
    *,
    video_ids_by_root: dict[str, list[str]] | None = None,
) -> dict:
    """Rewrite ``library_path`` / ``video_path`` after a PC-migrate library remap.

    ``remaps`` keys should already be ``canonicalize_library_path`` results.
    Values are absolute destination roots (casing preserved).
    """
    profile_base_dir = os.path.normpath(str(profile_base_dir or ""))
    if not profile_base_dir or not remaps:
        return {"ok": True, "tables": 0, "updates": 0, "videos": 0}
    lance_dir = get_lance_dir(profile_base_dir)
    if not os.path.isdir(lance_dir):
        return {"ok": True, "tables": 0, "updates": 0, "videos": 0, "skipped": "no_lance"}

    _assert_user_data_mutation_allowed(profile_base_dir, action="remap Lance library roots")

    table_names = (FRAMES_TABLE_NAME, CHUNKS_TABLE_NAME, DIALOGUE_SEGMENTS_TABLE_NAME)
    updates = 0
    tables_touched = 0
    videos_touched = 0

    with _profile_mutation_lock(profile_base_dir):
        db = _connect_lance(profile_base_dir)
        existing = set(_list_table_names(db))
        for old_key, new_root in dict(remaps).items():
            old_canon = canonicalize_library_path(old_key) if old_key else ""
            new_abs = os.path.normpath(os.path.abspath(os.path.expanduser(str(new_root or "").strip())))
            if not old_canon or not new_abs:
                continue
            # Upserts store canonicalize(); also match a few historical forms.
            old_candidates = {
                old_canon,
                os.path.normpath(os.path.abspath(os.path.expanduser(str(old_key)))),
                str(old_key),
            }
            old_candidates = {c for c in old_candidates if str(c or "").strip()}
            new_stored = canonicalize_library_path(new_abs)
            lib_where = " OR ".join(
                f"library_path = {_sql_string_literal(candidate)}"
                for candidate in sorted(old_candidates)
            )

            # Distinct video_id -> rewritten video_path under the old root.
            video_updates: dict[str, str] = {}
            if FRAMES_TABLE_NAME in existing:
                try:
                    table = db.open_table(FRAMES_TABLE_NAME)
                    builder = table.search().select(["video_id", "video_path"])
                    if lib_where:
                        builder = builder.where(lib_where)
                    arrow = builder.to_arrow()
                    if arrow.num_rows > 0 and "video_id" in arrow.column_names:
                        for index in range(arrow.num_rows):
                            vid = str(arrow["video_id"][index].as_py() or "").strip()
                            if not vid or vid in video_updates:
                                continue
                            raw_path = ""
                            if "video_path" in arrow.column_names:
                                raw_path = str(arrow["video_path"][index].as_py() or "").strip()
                            rewritten = rewrite_path_under_library_root(raw_path, old_canon, new_abs)
                            if rewritten is None:
                                for candidate in old_candidates:
                                    rewritten = rewrite_path_under_library_root(
                                        raw_path, candidate, new_abs
                                    )
                                    if rewritten is not None:
                                        break
                            video_updates[vid] = rewritten or raw_path
                except Exception as exc:
                    logger.warning(
                        "Failed scanning Lance frames for library remap under %s: %s",
                        profile_base_dir,
                        exc,
                    )

            extra_ids = []
            if video_ids_by_root:
                extra_ids = list(video_ids_by_root.get(old_canon) or video_ids_by_root.get(old_key) or [])
            for raw_id in extra_ids:
                vid = str(raw_id or "").strip()
                if not vid or vid in video_updates:
                    continue
                raw_path = _lance_one_video_path(db, existing, vid)
                rewritten = rewrite_path_under_library_root(raw_path, old_canon, new_abs) if raw_path else None
                video_updates[vid] = rewritten or raw_path

            if video_updates:
                for video_id, new_video_path in video_updates.items():
                    where = f"video_id = {_sql_string_literal(video_id)}"
                    values = {"library_path": new_stored}
                    if new_video_path:
                        values["video_path"] = canonicalize_video_path(new_video_path)
                    touched_this_video = False
                    for table_name in table_names:
                        if table_name not in existing:
                            continue
                        try:
                            table = db.open_table(table_name)
                            if not hasattr(table, "update"):
                                raise RuntimeError("lancedb Table.update unavailable")
                            table.update(where=where, values=values)
                            tables_touched += 1
                            updates += 1
                            touched_this_video = True
                        except Exception as exc:
                            logger.warning(
                                "Lance remap failed for %s in %s/%s: %s",
                                video_id,
                                profile_base_dir,
                                table_name,
                                exc,
                            )
                    if touched_this_video:
                        videos_touched += 1
            else:
                # No row scan (empty / missing frames) — still rewrite library_path.
                for table_name in table_names:
                    if table_name not in existing:
                        continue
                    try:
                        table = db.open_table(table_name)
                        if not hasattr(table, "update"):
                            raise RuntimeError("lancedb Table.update unavailable")
                        table.update(where=lib_where, values={"library_path": new_stored})
                        tables_touched += 1
                        updates += 1
                    except Exception as exc:
                        logger.warning(
                            "Lance bulk library_path remap failed (%s / %s): %s",
                            profile_base_dir,
                            table_name,
                            exc,
                        )

    _invalidate_lance_search_caches(profile_base_dir)
    return {
        "ok": True,
        "tables": tables_touched,
        "updates": updates,
        "videos": videos_touched,
    }


def video_has_lance_vectors(video_id: str, config=None) -> bool:
    from src.storage.config_store import get_local_model_asset_dirs
    from src.storage.lance_search_index import lance_video_has_vectors

    video_id = str(video_id or "").strip()
    if not video_id:
        return False
    model_dirs = get_local_model_asset_dirs(config=config)
    return lance_video_has_vectors(model_dirs["base_dir"], video_id)


def _read_stored_video_location(profile_base_dir: str, video_id: str) -> tuple[str, str] | None:
    """Return stored (library_path, video_path), empty strings if missing, or None on read failure."""
    from src.storage.lance_search_index import get_lance_video_location

    return get_lance_video_location(profile_base_dir, video_id)


def upsert_profile_video_vectors_from_arrays(
    video_id: str,
    vectors,
    timestamps,
    config=None,
    *,
    library_path: str = "",
    video_path: str = "",
    chunks=None,
    chunk_config=None,
) -> dict:
    from src.storage.config_store import get_local_model_asset_dirs

    video_id = str(video_id or "").strip()
    if not video_id:
        return {"error": "missing video_id"}

    model_dirs = get_local_model_asset_dirs(config=config)
    profile_base_dir = model_dirs["base_dir"]
    resolved_dimension = _infer_vector_dimension(vectors)
    if resolved_dimension <= 0:
        return {"error": "invalid vector dimension"}

    location = {
        "library_path": canonicalize_library_path(library_path) if library_path else "",
        "video_path": canonicalize_video_path(video_path),
    }
    # Chunk rebuild callers often omit paths; never wipe stored location to "".
    if not location["library_path"] or not location["video_path"]:
        existing = _read_stored_video_location(profile_base_dir, video_id)
        if existing is None:
            return {
                "error": "could not read stored video location; refusing path overwrite",
                "video_id": video_id,
            }
        existing_lib, existing_path = existing
        if not location["library_path"] and existing_lib:
            location["library_path"] = existing_lib
        if not location["video_path"] and existing_path:
            location["video_path"] = existing_path
    if chunks is None:
        from src.storage.lance_search_index import load_lance_video_chunks

        chunks = load_lance_video_chunks(profile_base_dir, video_id)
    try:
        frame_rows = _build_frame_rows(
            video_id,
            vectors,
            timestamps,
            library_path=location["library_path"],
            video_path=location["video_path"],
            dimension=resolved_dimension,
        )
        chunk_rows = _build_chunk_rows(
            video_id,
            chunks or [],
            library_path=location["library_path"],
            video_path=location["video_path"],
            dimension=resolved_dimension,
        )
    except ValueError as exc:
        return {"error": str(exc)}

    db = _connect_lance(profile_base_dir)
    try:
        _journaled_replace_video_tables(
            profile_base_dir,
            db,
            video_id,
            [
                (FRAMES_TABLE_NAME, frames_table_schema(resolved_dimension), frame_rows),
                (CHUNKS_TABLE_NAME, chunks_table_schema(resolved_dimension), chunk_rows),
            ],
        )
    except Exception as exc:
        logger.error(
            "Lance replace failed for %s after validated row build; "
            "prior table versions were restored from the upsert journal when possible: %s",
            video_id,
            exc,
            exc_info=True,
        )
        try:
            _invalidate_lance_search_caches(profile_base_dir)
        except Exception as exc:
            from src.app.logging_utils import note_swallowed

            note_swallowed(exc, "src/storage/lance_store.py:invalidate_after_upsert_failure")
        return {"error": str(exc), "video_id": video_id, "frame_rows": 0, "chunk_rows": 0}

    if isinstance(chunk_config, dict):
        set_stored_chunk_config(profile_base_dir, video_id, chunk_config)
    if not lance_index_batch_active(profile_base_dir):
        _finalize_lance_maintenance(profile_base_dir)
    return {
        "video_id": video_id,
        "frame_rows": len(frame_rows),
        "chunk_rows": len(chunk_rows),
        "error": "",
    }


def import_all_model_profiles_to_lance(
    config=None,
    *,
    replace_existing: bool = True,
    progress_callback: ProgressCallback | None = None,
) -> list[dict]:
    from src.storage.video_id_migration import iter_model_asset_storage_roots

    summaries = []
    roots = list(iter_model_asset_storage_roots(config=config))
    for index, root in enumerate(roots, start=1):
        label = str(root.get("label", "") or root.get("base_dir", ""))
        if progress_callback:
            progress_callback(int((index - 1) * 100 / max(len(roots), 1)), f"profile {label}")
        summary = import_npy_to_lance(
            root["base_dir"],
            replace_existing=replace_existing,
            progress_callback=progress_callback,
        )
        summary["label"] = label
        summaries.append(summary)
    return summaries
