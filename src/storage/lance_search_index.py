"""In-memory flat search index backed by LanceDB tables (FAISS-compatible surface)."""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass, replace
from typing import Sequence

import numpy as np

from src.app.logging_utils import get_logger
from src.core.vector_norm import normalize_vectors as _normalize_vectors
from src.storage.lance_store import (
    CHUNKS_TABLE_NAME,
    FRAMES_TABLE_NAME,
    _connect_lance,
    _lance_vector_index_status,
    _list_table_names,
    get_lance_dir,
    get_lance_state_file,
    is_lance_ann_enabled,
    resolve_lance_ann_refine_multiplier,
)
from src.storage.video_identity import canonicalize_library_path

logger = get_logger("lance_search_index")

_READY_CACHE: dict[str, tuple[float, bool]] = {}
_INDEXED_VIDEO_IDS_CACHE: dict[str, tuple[float, frozenset[str]]] = {}
_VIDEO_ROW_COUNTS_CACHE: dict[str, tuple[float, dict[str, dict[str, int]]]] = {}
_LIBRARY_PATHS_BY_VIDEO_CACHE: dict[str, tuple[float, dict[str, str]]] = {}
_VIDEO_END_CACHE: dict[str, tuple[float, dict[str, float]]] = {}
_CHUNK_RANGE_CACHE: dict[str, tuple[float, dict[str, list[tuple[float, float]]]]] = {}
_LANCE_ROW_SCAN_LIMIT = 2_000_000


def _lance_state_mtime(profile_base_dir: str) -> float:
    """Cache token for Lance readiness; prefers profile ``library.db`` over legacy JSON."""
    from src.storage.profile_library_store import get_library_db_path, library_db_cache_token

    _path, mtime, revision = library_db_cache_token(profile_base_dir)
    if mtime > 0:
        return float(mtime) + (float(revision) * 1e-9)
    try:
        return os.path.getmtime(get_lance_state_file(profile_base_dir))
    except OSError:
        pass
    try:
        return os.path.getmtime(get_library_db_path(profile_base_dir))
    except OSError:
        return 0.0


lance_state_mtime = _lance_state_mtime


def invalidate_lance_runtime_caches(profile_base_dir: str = "") -> None:
    if profile_base_dir:
        key = os.path.normpath(profile_base_dir)
        _READY_CACHE.pop(key, None)
        _INDEXED_VIDEO_IDS_CACHE.pop(key, None)
        _VIDEO_ROW_COUNTS_CACHE.pop(key, None)
        _LIBRARY_PATHS_BY_VIDEO_CACHE.pop(key, None)
        _VIDEO_END_CACHE.pop(key, None)
        _CHUNK_RANGE_CACHE.pop(key, None)
    else:
        _READY_CACHE.clear()
        _INDEXED_VIDEO_IDS_CACHE.clear()
        _VIDEO_ROW_COUNTS_CACHE.clear()
        _LIBRARY_PATHS_BY_VIDEO_CACHE.clear()
        _VIDEO_END_CACHE.clear()
        _CHUNK_RANGE_CACHE.clear()
    try:
        from src.services.understanding_service import invalidate_ready_video_entries_cache

        invalidate_ready_video_entries_cache()
    except Exception as exc:
        from src.app.logging_utils import note_swallowed

        note_swallowed(exc, "src/storage/lance_search_index.py:invalidate_ready_video_entries_cache")


def _neighbor_rows_from_arrow(arrow) -> list[LanceSearchRow]:
    if arrow is None or arrow.num_rows <= 0:
        return []
    timestamps = arrow["timestamp"].to_pylist()
    paths = arrow["video_path"].to_pylist()
    vectors = arrow["vector"].to_pylist()
    rows: list[LanceSearchRow] = []
    for index in range(arrow.num_rows):
        rows.append(
            LanceSearchRow(
                score=0.0,
                video_path=str(paths[index] or ""),
                timestamp=float(timestamps[index]),
                vector=np.asarray(vectors[index], dtype=np.float32).reshape(-1),
            )
        )
    return rows


def _sql_literal(value: str) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def _video_path_predicate(path: str) -> str:
    """Match a stored video_path without caring about letter case.

    Frames used to keep the original filename casing. Hits then come back with the
    real on-disk name (``VID_001.mp4``), so an exact equality misses the row.
    """
    text = str(path or "").strip()
    if not text:
        return "1 = 0"
    return f"lower(video_path) = {_sql_literal(os.path.normpath(text).lower())}"


def _normalize_video_ids(video_ids: Sequence[str] | None) -> list[str]:
    if video_ids is None:
        return []
    seen: set[str] = set()
    ordered: list[str] = []
    for raw in video_ids:
        value = str(raw or "").strip()
        if not value or value in seen:
            continue
        seen.add(value)
        ordered.append(value)
    return ordered


def _build_video_ids_predicate(video_ids: Sequence[str]) -> str:
    ids = _normalize_video_ids(list(video_ids))
    if not ids:
        return "1 = 0"
    if len(ids) == 1:
        return f"video_id = {_sql_literal(ids[0])}"
    joined = ", ".join(_sql_literal(value) for value in ids)
    return f"video_id IN ({joined})"


def _build_scope_where(
    *,
    library_path: str = "",
    video_id: str = "",
    video_ids: Sequence[str] | None = None,
) -> str:
    predicates = []
    if video_ids is not None:
        predicates.append(_build_video_ids_predicate(video_ids))
    else:
        normalized_video = str(video_id or "").strip()
        if normalized_video:
            predicates.append(f"video_id = {_sql_literal(normalized_video)}")
    normalized_library = canonicalize_library_path(library_path) if library_path else ""
    if normalized_library:
        predicates.append(f"library_path = {_sql_literal(normalized_library)}")
    return " AND ".join(predicates)


def _vectors_from_arrow_column(column, num_rows: int) -> np.ndarray:
    import pyarrow as pa

    values = column.combine_chunks()
    if pa.types.is_fixed_size_list(values.type):
        flat = values.values.to_numpy(zero_copy_only=False)
        dimension = int(values.type.list_size)
        if dimension <= 0 or num_rows <= 0:
            return np.empty((0, 0), dtype=np.float32)
        return np.asarray(flat, dtype=np.float32).reshape(num_rows, dimension)
    if pa.types.is_list(values.type):
        return np.asarray(values.to_pylist(), dtype=np.float32)
    return np.asarray(values.to_pylist(), dtype=np.float32)


def _load_columns_arrow(
    table,
    columns: Sequence[str],
    *,
    library_path: str = "",
    video_id: str = "",
    video_ids: Sequence[str] | None = None,
    limit: int = _LANCE_ROW_SCAN_LIMIT,
):
    where = _build_scope_where(library_path=library_path, video_id=video_id, video_ids=video_ids)
    builder = table.search().select(list(columns))
    if where:
        builder = builder.where(where)
    return builder.limit(int(limit)).to_arrow()


def _scan_all_column_values(table, column: str) -> list:
    """Load every non-null value of ``column`` without the fixed 2M search cap.

    Prefer ``search().select([column]).limit(count_rows)`` — works with stock
    ``lancedb`` (no optional ``pylance``). ``table.to_lance()`` needs pylance and
    is skipped in packaged builds.
    """
    column = str(column or "").strip()
    if not column:
        return []
    try:
        total_rows = int(table.count_rows())
    except Exception as exc:
        from src.app.logging_utils import note_swallowed

        note_swallowed(exc, "src/storage/lance_search_index.py:count_rows")
        total_rows = -1
    if total_rows == 0:
        return []

    if total_rows > 0:
        try:
            arrow = _load_columns_arrow(table, [column], limit=total_rows)
            if arrow.num_rows > 0 and column in arrow.column_names:
                values = [value for value in arrow[column].to_pylist() if value]
                if int(arrow.num_rows) >= total_rows:
                    return values
                logger.warning(
                    "Lance %s listing incomplete via search limit=count: got %s/%s rows; "
                    "trying take_offsets",
                    column,
                    arrow.num_rows,
                    total_rows,
                )
        except Exception as exc:
            logger.debug("Lance search column scan failed for %s: %s", column, exc)

    # Fallback: take_offsets pages with column projection (still no pylance).
    take_offsets = getattr(table, "take_offsets", None)
    if total_rows > 0 and callable(take_offsets):
        try:
            values: list = []
            page = 65_536
            for start in range(0, total_rows, page):
                end = min(start + page, total_rows)
                builder = take_offsets(list(range(start, end)))
                select = getattr(builder, "select", None)
                if callable(select):
                    builder = select([column])
                arrow = builder.to_arrow()
                if column not in arrow.column_names:
                    continue
                values.extend(value for value in arrow[column].to_pylist() if value)
            if values or total_rows == 0:
                return values
        except Exception as exc:
            logger.debug("Lance take_offsets column scan failed for %s: %s", column, exc)

    # Last resort: historical capped search (may truncate very large tables).
    try:
        arrow = _load_columns_arrow(table, [column], limit=_LANCE_ROW_SCAN_LIMIT)
    except Exception as exc:
        from src.app.logging_utils import note_swallowed

        note_swallowed(exc, "src/storage/lance_search_index.py:capped_column_scan")
        return []
    if arrow.num_rows <= 0 or column not in arrow.column_names:
        return []
    if total_rows > int(arrow.num_rows):
        logger.warning(
            "Lance %s listing truncated via search().limit: got %s/%s rows; "
            "indexed video id set may be incomplete",
            column,
            arrow.num_rows,
            total_rows,
        )
    return [value for value in arrow[column].to_pylist() if value]


def _load_table_arrow(
    table,
    *,
    library_path: str = "",
    video_id: str = "",
    video_ids: Sequence[str] | None = None,
    columns: Sequence[str] | None = None,
):
    where = _build_scope_where(library_path=library_path, video_id=video_id, video_ids=video_ids)
    if where or columns:
        builder = table.search()
        if where:
            builder = builder.where(where)
        if columns:
            builder = builder.select(list(columns))
        return builder.limit(_LANCE_ROW_SCAN_LIMIT).to_arrow()
    return table.search().limit(_LANCE_ROW_SCAN_LIMIT).to_arrow()


def _lance_distance_to_score(distance: float) -> float:
    # Cosine distance on normalized vectors equals 1 - inner product.
    return 1.0 - float(distance)


@dataclass(frozen=True)
class LanceSearchRow:
    score: float
    video_path: str
    video_id: str = ""
    timestamp: float | None = None
    start: float | None = None
    end: float | None = None
    vector: np.ndarray | None = None


class LanceTableSearchIndex:
    """Query Lance tables directly instead of materializing all vectors in RAM."""

    def __init__(self, table, *, where: str = "", is_chunk: bool = False, config=None):
        self._table = table
        self._where = str(where or "").strip()
        self._is_chunk = bool(is_chunk)
        self._ntotal = self._count_rows()
        self._d = self._read_dimension()
        self._row_local = threading.local()
        self._ann_enabled = is_lance_ann_enabled(config)
        self._ann_refine_multiplier = resolve_lance_ann_refine_multiplier(config)
        self._has_vector_index = self._detect_vector_index()

    def _detect_vector_index(self) -> bool:
        try:
            has_index, unindexed = _lance_vector_index_status(self._table)
            return bool(has_index) and int(unindexed or 0) <= 0
        except Exception as exc:
            from src.app.logging_utils import note_swallowed

            note_swallowed(exc, "src/storage/lance_search_index.py:vector_index_probe")
            return False

    def _count_rows(self) -> int:
        try:
            if self._where:
                return int(self._table.count_rows(filter=self._where))
            return int(self._table.count_rows())
        except Exception as exc:
            logger.warning("Lance row count failed: %s", exc)
            raise

    def _read_dimension(self) -> int:
        try:
            arrow = self._table.search().select(["vector"]).limit(1).to_arrow()
            if arrow.num_rows <= 0:
                return 0
            vector_value = arrow["vector"][0].as_py()
            return len(vector_value or [])
        except Exception as exc:
            from src.app.logging_utils import note_swallowed

            note_swallowed(exc, "src/storage/lance_search_index.py:dimension_probe")
            return 0

    @property
    def ntotal(self) -> int:
        return int(self._ntotal)

    @property
    def d(self) -> int:
        return int(self._d)

    def _set_last_rows(self, rows: list[LanceSearchRow]) -> None:
        # Per-thread snapshot. The cached index is shared by the desktop worker
        # and the mobile bridge; a shared list would let one search's reconstruct
        # read the other search's vectors.
        self._row_local.rows = rows

    def _get_last_rows(self) -> list[LanceSearchRow]:
        rows = getattr(self._row_local, "rows", None)
        return rows if rows is not None else []

    @property
    def last_rows(self) -> list[LanceSearchRow]:
        return list(self._get_last_rows())

    def _build_vector_search(self, query_vector, *, use_ann: bool = False):
        query = np.asarray(query_vector, dtype=np.float32)
        if query.ndim == 2:
            if query.shape[0] != 1:
                raise RuntimeError("LanceTableSearchIndex expects a single query row")
            query = query[0]
        builder = self._table.search(np.asarray(query, dtype=np.float32).tolist()).metric("cosine")
        if self._where:
            builder = builder.where(self._where)
        if use_ann:
            # Prefer broader recall when ANN is on; exact refine re-ranks candidates.
            nprobes = getattr(builder, "nprobes", None)
            if callable(nprobes):
                try:
                    builder = nprobes(64)
                except Exception as exc:
                    from src.app.logging_utils import note_swallowed

                    note_swallowed(exc, "src/storage/lance_search_index.py:nprobes")
            return builder
        # IVF_PQ indexes trade recall for speed; default path stays exact.
        if hasattr(builder, "bypass_vector_index"):
            builder = builder.bypass_vector_index()
        return builder

    @staticmethod
    def _refine_rows_exact_cosine(query_vector, rows: list[LanceSearchRow], top_k: int) -> list[LanceSearchRow]:
        if not rows or top_k <= 0:
            return []
        query = np.asarray(query_vector, dtype=np.float32).reshape(1, -1)
        query = _normalize_vectors(query)[0]
        refined: list[LanceSearchRow] = []
        for row in rows:
            if row.vector is None:
                refined.append(row)
                continue
            vector = np.asarray(row.vector, dtype=np.float32).reshape(1, -1)
            vector = _normalize_vectors(vector)[0]
            score = float(np.dot(query, vector))
            refined.append(replace(row, score=score))
        refined.sort(key=lambda item: float(item.score), reverse=True)
        return refined[:top_k]

    def search_rows(self, query_vector, top_k: int) -> list[LanceSearchRow]:
        actual_k = min(max(int(top_k), 0), self._ntotal)
        if actual_k <= 0:
            self._set_last_rows([])
            return []

        query = np.asarray(query_vector, dtype=np.float32)
        if query.ndim == 1:
            query = query.reshape(1, -1)
        if query.shape[0] != 1:
            raise RuntimeError("LanceTableSearchIndex expects a single query row")
        query_dim = int(query.shape[1])
        if self._d > 0 and query_dim != self._d:
            raise RuntimeError(
                f"Search index dimension mismatch (query={query_dim}, index={self._d}). "
                "Current model uses a different embedding space. For local search, rebuild the index for the active model; for team search, send the raw text/image so the server encodes the query."
            )

        use_ann = bool(self._ann_enabled and self._has_vector_index)
        fetch_k = actual_k
        if use_ann:
            fetch_k = min(self._ntotal, max(actual_k, actual_k * int(self._ann_refine_multiplier)))

        arrow = None
        try:
            arrow = self._build_vector_search(query, use_ann=use_ann).limit(fetch_k).to_arrow()
        except Exception as exc:
            if use_ann:
                logger.warning("Lance ANN search failed; falling back to exact scan: %s", exc)
                use_ann = False
                try:
                    arrow = self._build_vector_search(query, use_ann=False).limit(actual_k).to_arrow()
                except Exception as exact_exc:
                    logger.error("Lance vector search failed: %s", exact_exc)
                    self._set_last_rows([])
                    return []
            else:
                logger.error("Lance vector search failed: %s", exc)
                self._set_last_rows([])
                return []

        rows: list[LanceSearchRow] = []
        if arrow is None or arrow.num_rows <= 0:
            self._set_last_rows(rows)
            return rows

        timestamps = arrow["timestamp"].to_pylist() if "timestamp" in arrow.column_names else [None] * arrow.num_rows
        starts = arrow["start"].to_pylist() if "start" in arrow.column_names else [None] * arrow.num_rows
        ends = arrow["end"].to_pylist() if "end" in arrow.column_names else [None] * arrow.num_rows
        paths = arrow["video_path"].to_pylist()
        video_ids = (
            arrow["video_id"].to_pylist()
            if "video_id" in arrow.column_names
            else [""] * arrow.num_rows
        )
        distances = arrow["_distance"].to_pylist()
        vectors = arrow["vector"].to_pylist()
        for index in range(arrow.num_rows):
            vector = np.asarray(vectors[index], dtype=np.float32).reshape(-1)
            rows.append(
                LanceSearchRow(
                    score=_lance_distance_to_score(float(distances[index])),
                    video_path=str(paths[index] or ""),
                    video_id=str(video_ids[index] or ""),
                    timestamp=float(timestamps[index]) if timestamps[index] is not None else None,
                    start=float(starts[index]) if starts[index] is not None else None,
                    end=float(ends[index]) if ends[index] is not None else None,
                    vector=vector,
                )
            )
        if use_ann:
            rows = self._refine_rows_exact_cosine(query, rows, actual_k)
        elif len(rows) > actual_k:
            rows = rows[:actual_k]
        self._set_last_rows(rows)
        return rows

    def _neighbor_scope_predicates(self, video_id: str = "") -> list[str]:
        """Scope a neighbor read without repeating a library-sized video_id IN list.

        A seed ``video_id`` is always pinned. Two files that fold to the same
        path (``VID_001.mp4`` vs ``vid_001.mp4``) must not share vectors.
        """
        where = str(self._where or "")
        vid = str(video_id or "").strip()
        if "video_id IN (" in where:
            return [f"video_id = {_sql_literal(vid)}"] if vid else []
        predicates = []
        if where:
            predicates.append(f"({where})")
        if vid:
            predicates.append(f"video_id = {_sql_literal(vid)}")
        return predicates

    def search(self, query_vector, top_k: int):
        rows = self.search_rows(query_vector, top_k)
        empty = np.empty((1, 0), dtype=np.float32)
        empty_ids = np.full((1, 0), -1, dtype=np.int64)
        if not rows:
            return empty, empty_ids
        scores = np.asarray([row.score for row in rows], dtype=np.float32).reshape(1, -1)
        indices = np.arange(len(rows), dtype=np.int64).reshape(1, -1)
        return scores, indices

    def reconstruct(self, index_value: int):
        rows = self._get_last_rows()
        idx = int(index_value)
        if idx < 0 or idx >= len(rows):
            raise IndexError(index_value)
        vector = rows[idx].vector
        if vector is None:
            raise IndexError(index_value)
        return np.asarray(vector, dtype=np.float32)

    def _read_neighbor_rows(self, predicates: list[str], limit: int) -> list[LanceSearchRow]:
        where = " AND ".join(item for item in predicates if item)
        if not where:
            return []
        try:
            arrow = (
                self._table.search()
                .where(where)
                .select(["timestamp", "video_path", "vector"])
                .limit(max(int(limit), 1))
                .to_arrow()
            )
        except Exception as exc:
            from src.app.logging_utils import note_swallowed

            note_swallowed(exc, "src/storage/lance_search_index.py:neighbor_fetch")
            return []
        return _neighbor_rows_from_arrow(arrow)

    def fetch_neighbor_rows(
        self,
        *,
        video_path: str,
        center_sec: float,
        window_sec: float,
        limit: int = 512,
        video_id: str = "",
    ) -> list[LanceSearchRow]:
        normalized_path = str(video_path or "").strip()
        if not normalized_path:
            return []
        center = float(center_sec)
        window = max(0.0, float(window_sec))
        lo = center - window
        hi = center + window
        path_and_time = [
            _video_path_predicate(normalized_path),
            f"timestamp >= {lo}",
            f"timestamp <= {hi}",
        ]
        rows = self._read_neighbor_rows(
            self._neighbor_scope_predicates(video_id) + path_and_time,
            limit,
        )
        if rows or not str(video_id or "").strip():
            return rows
        return self._read_neighbor_rows(
            self._neighbor_scope_predicates("") + path_and_time,
            limit,
        )

    def fetch_neighbor_rows_grouped(
        self,
        seeds: Sequence[tuple],
        *,
        window_sec: float,
        limit_per_seed: int = 512,
    ) -> list[list[LanceSearchRow]]:
        """Neighbor rows for each seed. One video is read in small OR batches."""
        window = max(0.0, float(window_sec))
        per_seed = max(int(limit_per_seed), 1)
        grouped: dict[tuple[str, str], list[tuple[int, float]]] = {}
        results: list[list[LanceSearchRow]] = [[] for _ in seeds]
        for index, seed in enumerate(seeds):
            path = str(seed[0] or "").strip()
            if not path:
                continue
            video_id = str(seed[2] or "").strip() if len(seed) > 2 else ""
            grouped.setdefault((path, video_id), []).append((index, float(seed[1])))
        for (path, video_id), items in grouped.items():
            path_sql = _video_path_predicate(path)
            for batch in _neighbor_clause_batches(items, window):
                clauses = [
                    f"(timestamp >= {lo} AND timestamp <= {hi})"
                    for _index, lo, hi in batch
                ]
                time_sql = "(" + " OR ".join(clauses) + ")"
                rows = self._read_neighbor_rows(
                    self._neighbor_scope_predicates(video_id) + [path_sql, time_sql],
                    per_seed * len(batch),
                )
                if not rows and video_id:
                    rows = self._read_neighbor_rows(
                        self._neighbor_scope_predicates("") + [path_sql, time_sql],
                        per_seed * len(batch),
                    )
                for seed_index, lo, hi in batch:
                    results[seed_index] = [
                        row
                        for row in rows
                        if row.timestamp is not None and lo <= float(row.timestamp) <= hi
                    ]
        return results


# Lance parses a filter by recursing once per OR. A few hundred hit windows on one
# video overflow the native stack (0xc00000fd) and take the process down.
_NEIGHBOR_CLAUSE_BATCH = 32


def _neighbor_clause_batches(items, window: float, batch_size: int = _NEIGHBOR_CLAUSE_BATCH):
    """Split one video's seed windows so each Lance filter stays shallow."""
    windows = [
        (int(index), float(center) - window, float(center) + window)
        for index, center in items
    ]
    size = max(1, int(batch_size))
    for start in range(0, len(windows), size):
        yield windows[start : start + size]


class InMemoryFlatSearchIndex:
    """Minimal IndexFlatIP-compatible index for normalized vectors."""

    def __init__(self, vectors: np.ndarray):
        matrix = _normalize_vectors(np.asarray(vectors, dtype=np.float32))
        if matrix.ndim == 1:
            matrix = matrix.reshape(1, -1)
        if matrix.size == 0:
            matrix = np.empty((0, 0), dtype=np.float32)
        self._vectors = matrix
        self.d = int(matrix.shape[1]) if matrix.ndim == 2 and matrix.shape[0] > 0 else 0
        self.ntotal = int(matrix.shape[0]) if matrix.ndim == 2 else 0

    @property
    def vectors(self) -> np.ndarray:
        return self._vectors

    def search(self, query_vector, top_k: int):
        actual_k = min(int(top_k), self.ntotal)
        empty = np.empty((1, 0), dtype=np.float32)
        if actual_k <= 0:
            return empty, np.full((1, 0), -1, dtype=np.int64)

        query = np.asarray(query_vector, dtype=np.float32)
        if query.ndim == 1:
            query = query.reshape(1, -1)
        if query.shape[0] != 1:
            raise RuntimeError("InMemoryFlatSearchIndex expects a single query row")
        if self.d > 0 and query.shape[1] != self.d:
            raise RuntimeError(
                f"Search index dimension mismatch (query={query.shape[1]}, index={self.d})"
            )

        query_row = query[0]
        scores = self._vectors @ query_row
        if actual_k >= len(scores):
            order = np.argsort(-scores, kind="stable")
        else:
            partition = np.argpartition(-scores, actual_k - 1)[:actual_k]
            order = partition[np.argsort(-scores[partition], kind="stable")]
        selected = order[:actual_k]
        distances = scores[selected].astype(np.float32).reshape(1, -1)
        indices = selected.astype(np.int64).reshape(1, -1)
        return distances, indices

    def reconstruct(self, index_value: int):
        idx = int(index_value)
        if idx < 0 or idx >= self.ntotal:
            raise IndexError(index_value)
        return np.asarray(self._vectors[idx], dtype=np.float32)


def lance_search_is_ready(profile_base_dir: str) -> bool:
    profile_base_dir = os.path.normpath(profile_base_dir)
    state_mtime = _lance_state_mtime(profile_base_dir)
    cached = _READY_CACHE.get(profile_base_dir)
    if cached is not None and cached[0] == state_mtime:
        return cached[1]

    result = False
    lance_dir = get_lance_dir(profile_base_dir)
    if os.path.isdir(lance_dir):
        try:
            db = _connect_lance(profile_base_dir)
            if FRAMES_TABLE_NAME in _list_table_names(db):
                result = db.open_table(FRAMES_TABLE_NAME).count_rows() > 0
        except Exception as exc:
            logger.debug("Lance search readiness check failed for %s: %s", profile_base_dir, exc)
    _READY_CACHE[profile_base_dir] = (state_mtime, result)
    return result


def get_lance_indexed_video_ids(profile_base_dir: str) -> frozenset[str]:
    profile_base_dir = os.path.normpath(profile_base_dir)
    if not lance_search_is_ready(profile_base_dir):
        return frozenset()
    state_mtime = _lance_state_mtime(profile_base_dir)
    cached = _INDEXED_VIDEO_IDS_CACHE.get(profile_base_dir)
    if cached is not None and cached[0] == state_mtime:
        return cached[1]

    db = _connect_lance(profile_base_dir)
    if FRAMES_TABLE_NAME not in _list_table_names(db):
        return frozenset()
    table = db.open_table(FRAMES_TABLE_NAME)
    try:
        raw_ids = _scan_all_column_values(table, "video_id")
    except Exception as exc:
        logger.debug("Failed to list Lance video ids for %s: %s", profile_base_dir, exc)
        return frozenset()
    ids = frozenset(str(value) for value in raw_ids if value)
    _INDEXED_VIDEO_IDS_CACHE[profile_base_dir] = (state_mtime, ids)
    return ids


def lance_video_has_vectors(profile_base_dir: str, video_id: str) -> bool:
    video_id = str(video_id or "").strip()
    if not video_id or not lance_search_is_ready(profile_base_dir):
        return False
    try:
        db = _connect_lance(profile_base_dir)
        if FRAMES_TABLE_NAME not in _list_table_names(db):
            return False
        table = db.open_table(FRAMES_TABLE_NAME)
        where = _build_scope_where(video_id=video_id)
        if where:
            return int(table.count_rows(filter=where)) > 0
        return int(table.count_rows()) > 0
    except Exception as exc:
        from src.app.logging_utils import note_swallowed

        note_swallowed(exc, "src/storage/lance_search_index.py:probe_vectors")
        return False


def get_lance_video_library_path(profile_base_dir: str, video_id: str) -> str:
    """Return one stored ``library_path`` for ``video_id``, or empty string."""
    location = get_lance_video_location(profile_base_dir, video_id)
    if location is None:
        return ""
    library_path, _video_path = location
    return library_path


def get_lance_video_location(
    profile_base_dir: str, video_id: str
) -> tuple[str, str] | None:
    """Return ``(library_path, video_path)`` for ``video_id``.

    - ``("", "")`` when Lance is empty / video missing (safe to write new paths)
    - ``None`` when the read failed (caller must not overwrite stored paths with "")
    """
    video_id = str(video_id or "").strip()
    if not video_id or not lance_search_is_ready(profile_base_dir):
        return "", ""
    try:
        db = _connect_lance(profile_base_dir)
        if FRAMES_TABLE_NAME not in _list_table_names(db):
            return "", ""
        table = db.open_table(FRAMES_TABLE_NAME)
        where = _build_scope_where(video_id=video_id)
        builder = table.search().select(["library_path", "video_path"])
        if where:
            builder = builder.where(where)
        arrow = builder.limit(1).to_arrow()
        if arrow.num_rows <= 0:
            return "", ""
        library_path = ""
        video_path = ""
        if "library_path" in arrow.column_names:
            library_path = canonicalize_library_path(str(arrow["library_path"][0].as_py() or ""))
        if "video_path" in arrow.column_names:
            from src.storage.video_identity import canonicalize_video_path

            raw = str(arrow["video_path"][0].as_py() or "").strip()
            video_path = canonicalize_video_path(raw) if raw else ""
        return library_path, video_path
    except Exception as exc:
        from src.app.logging_utils import note_swallowed

        note_swallowed(exc, "src/storage/lance_search_index.py:read_location")
        return None


def get_lance_video_library_paths(profile_base_dir: str) -> dict[str, str]:
    """Batch map ``video_id -> library_path`` from frames (mtime-cached).

    First non-empty path wins per video. Empty string means the video is indexed
    but has no stored library_path yet.
    """
    profile_base_dir = os.path.normpath(profile_base_dir)
    if not lance_search_is_ready(profile_base_dir):
        return {}
    state_mtime = _lance_state_mtime(profile_base_dir)
    cached = _LIBRARY_PATHS_BY_VIDEO_CACHE.get(profile_base_dir)
    if cached is not None and cached[0] == state_mtime:
        return cached[1]

    ids, paths = _load_lance_video_id_library_path_snapshot(profile_base_dir)
    if ids:
        _INDEXED_VIDEO_IDS_CACHE[profile_base_dir] = (state_mtime, ids)
    _LIBRARY_PATHS_BY_VIDEO_CACHE[profile_base_dir] = (state_mtime, paths)
    return paths


def get_lance_video_index_snapshot(profile_base_dir: str) -> tuple[frozenset[str], dict[str, str]]:
    """One frames scan for sync: indexed ids + ``video_id -> library_path``."""
    profile_base_dir = os.path.normpath(profile_base_dir)
    if not lance_search_is_ready(profile_base_dir):
        return frozenset(), {}
    state_mtime = _lance_state_mtime(profile_base_dir)
    cached_ids = _INDEXED_VIDEO_IDS_CACHE.get(profile_base_dir)
    cached_paths = _LIBRARY_PATHS_BY_VIDEO_CACHE.get(profile_base_dir)
    if (
        cached_ids is not None
        and cached_paths is not None
        and cached_ids[0] == state_mtime
        and cached_paths[0] == state_mtime
    ):
        return cached_ids[1], cached_paths[1]

    ids, paths = _load_lance_video_id_library_path_snapshot(profile_base_dir)
    _INDEXED_VIDEO_IDS_CACHE[profile_base_dir] = (state_mtime, ids)
    _LIBRARY_PATHS_BY_VIDEO_CACHE[profile_base_dir] = (state_mtime, paths)
    return ids, paths


def _load_lance_video_id_library_path_snapshot(
    profile_base_dir: str,
) -> tuple[frozenset[str], dict[str, str]]:
    db = _connect_lance(profile_base_dir)
    if FRAMES_TABLE_NAME not in _list_table_names(db):
        return frozenset(), {}
    table = db.open_table(FRAMES_TABLE_NAME)
    try:
        pairs = _scan_all_column_pairs(table, "video_id", "library_path")
    except Exception as exc:
        logger.debug("Failed to list Lance video library paths for %s: %s", profile_base_dir, exc)
        return frozenset(), {}
    ids: set[str] = set()
    paths: dict[str, str] = {}
    for raw_vid, raw_lib in pairs:
        video_id = str(raw_vid or "").strip()
        if not video_id:
            continue
        ids.add(video_id)
        if video_id in paths:
            continue
        paths[video_id] = canonicalize_library_path(str(raw_lib or ""))
    return frozenset(ids), paths


def _scan_all_column_pairs(table, column_a: str, column_b: str) -> list[tuple[object, object]]:
    """Load aligned ``(column_a, column_b)`` pairs without the fixed 2M search cap."""
    column_a = str(column_a or "").strip()
    column_b = str(column_b or "").strip()
    if not column_a or not column_b:
        return []
    try:
        total_rows = int(table.count_rows())
    except Exception as exc:
        from src.app.logging_utils import note_swallowed

        note_swallowed(exc, "src/storage/lance_search_index.py:count_rows")
        total_rows = -1
    if total_rows == 0:
        return []

    def _pairs_from_arrow(arrow) -> list[tuple[object, object]]:
        if arrow.num_rows <= 0:
            return []
        if column_a not in arrow.column_names or column_b not in arrow.column_names:
            return []
        values_a = arrow[column_a].to_pylist()
        values_b = arrow[column_b].to_pylist()
        return list(zip(values_a, values_b))

    if total_rows > 0:
        try:
            arrow = _load_columns_arrow(table, [column_a, column_b], limit=total_rows)
            pairs = _pairs_from_arrow(arrow)
            if int(arrow.num_rows) >= total_rows:
                return pairs
            logger.warning(
                "Lance %s/%s listing incomplete via search limit=count: got %s/%s rows; "
                "trying take_offsets",
                column_a,
                column_b,
                arrow.num_rows,
                total_rows,
            )
        except Exception as exc:
            logger.debug("Lance search column-pair scan failed for %s/%s: %s", column_a, column_b, exc)

    take_offsets = getattr(table, "take_offsets", None)
    if total_rows > 0 and callable(take_offsets):
        try:
            pairs: list[tuple[object, object]] = []
            page = 65_536
            for start in range(0, total_rows, page):
                end = min(start + page, total_rows)
                builder = take_offsets(list(range(start, end)))
                select = getattr(builder, "select", None)
                if callable(select):
                    builder = select([column_a, column_b])
                arrow = builder.to_arrow()
                pairs.extend(_pairs_from_arrow(arrow))
            if pairs or total_rows == 0:
                return pairs
        except Exception as exc:
            logger.debug(
                "Lance take_offsets column-pair scan failed for %s/%s: %s",
                column_a,
                column_b,
                exc,
            )

    try:
        arrow = _load_columns_arrow(table, [column_a, column_b], limit=_LANCE_ROW_SCAN_LIMIT)
    except Exception as exc:
        from src.app.logging_utils import note_swallowed

        note_swallowed(exc, "src/storage/lance_search_index.py:capped_column_pair_scan")
        return []
    return _pairs_from_arrow(arrow)


def _count_video_ids_in_table(table, *, column: str = "video_id") -> dict[str, int]:
    from collections import Counter

    try:
        raw_values = _scan_all_column_values(table, column)
    except Exception as exc:
        from src.app.logging_utils import note_swallowed

        note_swallowed(exc, "src/storage/lance_search_index.py:count_column_values")
        return {}
    if not raw_values:
        return {}
    return {
        str(value): int(count)
        for value, count in Counter(str(value) for value in raw_values if value).items()
    }


def get_lance_video_row_counts(profile_base_dir: str) -> dict[str, dict[str, int]]:
    """Batch-read per-video frame/chunk row counts from Lance tables."""
    profile_base_dir = os.path.normpath(profile_base_dir)
    if not lance_search_is_ready(profile_base_dir):
        return {}
    state_mtime = _lance_state_mtime(profile_base_dir)
    cached = _VIDEO_ROW_COUNTS_CACHE.get(profile_base_dir)
    if cached is not None and cached[0] == state_mtime:
        return cached[1]

    counts: dict[str, dict[str, int]] = {}
    try:
        db = _connect_lance(profile_base_dir)
        table_names = _list_table_names(db)
        if FRAMES_TABLE_NAME in table_names:
            for video_id, frame_count in _count_video_ids_in_table(db.open_table(FRAMES_TABLE_NAME)).items():
                counts.setdefault(video_id, {"frame_count": 0, "chunk_count": 0})["frame_count"] = frame_count
        if CHUNKS_TABLE_NAME in table_names:
            for video_id, chunk_count in _count_video_ids_in_table(db.open_table(CHUNKS_TABLE_NAME)).items():
                counts.setdefault(video_id, {"frame_count": 0, "chunk_count": 0})["chunk_count"] = chunk_count
    except Exception as exc:
        logger.debug("Failed to read Lance per-video row counts for %s: %s", profile_base_dir, exc)
        counts = {}

    _VIDEO_ROW_COUNTS_CACHE[profile_base_dir] = (state_mtime, counts)
    return counts


def _lance_cache_key(profile_base_dir: str, *, library_path: str = "", table_name: str = FRAMES_TABLE_NAME) -> tuple:
    """Identity for in-process search-asset reuse.

    Keyed on ``library.db`` (mtime + revision), not the legacy
    ``lance/import_state.json`` file. That JSON is no longer written, so a
    missing file used to disable the cache and reopen Lance on every search.
    """
    return (
        os.path.abspath(get_lance_dir(profile_base_dir)),
        _lance_state_mtime(profile_base_dir),
        table_name,
        os.path.normcase(library_path or ""),
    )


def _table_to_arrays(table, *, library_path: str = "", video_id: str = ""):
    normalized_library = canonicalize_library_path(library_path) if library_path else ""
    normalized_video = str(video_id or "").strip()
    arrow = _load_table_arrow(
        table,
        library_path=normalized_library,
        video_id=normalized_video,
    )
    if "frame_index" in arrow.column_names:
        import pyarrow.compute as pc

        indices = pc.sort_indices(arrow, sort_keys=[("frame_index", "ascending")])
        arrow = arrow.take(indices)
    if arrow.num_rows <= 0:
        return None, None, None

    timestamps = np.asarray(arrow["timestamp"].to_numpy(zero_copy_only=False), dtype=np.float32).reshape(-1)
    video_paths = [str(value) for value in arrow["video_path"].to_pylist()]
    vectors = _vectors_from_arrow_column(arrow["vector"], arrow.num_rows)
    if vectors.ndim != 2 or len(video_paths) != vectors.shape[0] or len(timestamps) != vectors.shape[0]:
        raise RuntimeError("Invalid Lance frame table shape")
    return vectors, timestamps, video_paths


def _chunk_table_to_arrays(table, *, library_path: str = "", video_id: str = ""):
    normalized_library = canonicalize_library_path(library_path) if library_path else ""
    normalized_video = str(video_id or "").strip()
    arrow = _load_table_arrow(
        table,
        library_path=normalized_library,
        video_id=normalized_video,
    )
    if arrow.num_rows <= 0:
        return None, None, None

    starts = np.asarray(arrow["start"].to_numpy(zero_copy_only=False), dtype=np.float32).reshape(-1)
    ends = np.asarray(arrow["end"].to_numpy(zero_copy_only=False), dtype=np.float32).reshape(-1)
    video_paths = [str(value) for value in arrow["video_path"].to_pylist()]
    vectors = _vectors_from_arrow_column(arrow["vector"], arrow.num_rows)
    ranges = np.stack([starts, ends], axis=1).astype(np.float32)
    if vectors.ndim != 2 or len(video_paths) != vectors.shape[0] or len(ranges) != vectors.shape[0]:
        raise RuntimeError("Invalid Lance chunk table shape")
    return vectors, ranges, video_paths


def _open_lance_table(profile_base_dir: str, table_name: str):
    db = _connect_lance(profile_base_dir)
    if table_name not in _list_table_names(db):
        return None
    return db.open_table(table_name)


def _should_materialize_in_memory(
    *,
    library_path: str = "",
    video_id: str = "",
    video_ids: Sequence[str] | None = None,
) -> bool:
    # Multi-id scope must stream via Lance where-filter; materializing would reload
    # every selected video into RAM (the slow "指定视频" path).
    if video_ids is not None:
        return False
    return bool(str(video_id or "").strip())


def load_lance_frame_search_assets(
    profile_base_dir: str,
    *,
    library_path: str = "",
    video_id: str = "",
    video_ids: Sequence[str] | None = None,
):
    if not lance_search_is_ready(profile_base_dir):
        return None, None, None
    table = _open_lance_table(profile_base_dir, FRAMES_TABLE_NAME)
    if table is None:
        return None, None, None

    if not _should_materialize_in_memory(
        library_path=library_path,
        video_id=video_id,
        video_ids=video_ids,
    ):
        where = _build_scope_where(
            library_path=library_path,
            video_id=video_id,
            video_ids=video_ids,
        )
        return LanceTableSearchIndex(table, where=where, is_chunk=False), None, None

    normalized_library = canonicalize_library_path(library_path) if library_path else ""
    try:
        vectors, timestamps, video_paths = _table_to_arrays(
            table,
            library_path=normalized_library,
            video_id=str(video_id or "").strip(),
        )
    except Exception as exc:
        logger.error("Failed to load Lance frame search assets: %s", exc)
        return None, None, None
    if vectors is None:
        return None, None, None
    return InMemoryFlatSearchIndex(vectors), timestamps, video_paths


def load_lance_chunk_search_assets(
    profile_base_dir: str,
    *,
    library_path: str = "",
    video_ids: Sequence[str] | None = None,
):
    if not lance_search_is_ready(profile_base_dir):
        return None, None, None
    table = _open_lance_table(profile_base_dir, CHUNKS_TABLE_NAME)
    if table is None:
        return None, None, None

    if not _should_materialize_in_memory(library_path=library_path, video_ids=video_ids):
        where = _build_scope_where(library_path=library_path, video_ids=video_ids)
        return LanceTableSearchIndex(table, where=where, is_chunk=True), None, None

    normalized_library = canonicalize_library_path(library_path) if library_path else ""
    try:
        vectors, ranges, video_paths = _chunk_table_to_arrays(table, library_path=normalized_library)
    except Exception as exc:
        logger.error("Failed to load Lance chunk search assets: %s", exc)
        return None, None, None
    if vectors is None:
        return None, None, None
    return InMemoryFlatSearchIndex(vectors), ranges, video_paths


def lance_cache_key_for_profile(profile_base_dir: str, *, library_path: str = "", table_name: str = FRAMES_TABLE_NAME):
    return _lance_cache_key(profile_base_dir, library_path=library_path, table_name=table_name)


def _accumulate_video_ends(lookup: dict[str, float], pairs) -> None:
    from src.storage.video_identity import canonicalize_video_path

    for raw_path, raw_value in pairs:
        path = canonicalize_video_path(raw_path)
        if not path:
            continue
        try:
            value = float(raw_value)
        except (TypeError, ValueError):
            continue
        if value < 0:
            continue
        previous = lookup.get(path)
        if previous is None or value > previous:
            lookup[path] = value


def _scan_lance_video_end_lookup(profile_base_dir: str) -> dict[str, float]:
    """Max indexed time per video_path. Frame timestamp and chunk end both count."""
    db = _connect_lance(profile_base_dir)
    names = set(_list_table_names(db))
    lookup: dict[str, float] = {}
    if FRAMES_TABLE_NAME in names:
        _accumulate_video_ends(
            lookup,
            _scan_all_column_pairs(db.open_table(FRAMES_TABLE_NAME), "video_path", "timestamp"),
        )
    if CHUNKS_TABLE_NAME in names:
        _accumulate_video_ends(
            lookup,
            _scan_all_column_pairs(db.open_table(CHUNKS_TABLE_NAME), "video_path", "end"),
        )
    return lookup


def get_lance_video_end_lookup(profile_base_dir: str) -> dict[str, float]:
    """Last indexed time per video, for ``end-*`` skip rules on the streaming search path.

    Global and library searches do not materialize timestamps, so the in-memory
    end map stays empty unless this scan fills it. The result is cached until
    ``library.db`` changes or runtime caches are invalidated.
    """
    profile_base_dir = os.path.normpath(profile_base_dir)
    if not profile_base_dir or not lance_search_is_ready(profile_base_dir):
        return {}
    state_mtime = _lance_state_mtime(profile_base_dir)
    cached = _VIDEO_END_CACHE.get(profile_base_dir)
    if cached is not None and cached[0] == state_mtime:
        return cached[1]

    try:
        lookup = _scan_lance_video_end_lookup(profile_base_dir)
    except Exception as exc:
        from src.app.logging_utils import note_swallowed

        note_swallowed(exc, "src/storage/lance_search_index.py:video_end_lookup")
        return {}
    _VIDEO_END_CACHE[profile_base_dir] = (state_mtime, lookup)
    return lookup


def load_lance_video_frame_arrays(profile_base_dir: str, video_id: str):
    if not lance_search_is_ready(profile_base_dir):
        return None, None
    db = _connect_lance(profile_base_dir)
    if FRAMES_TABLE_NAME not in _list_table_names(db):
        return None, None
    table = db.open_table(FRAMES_TABLE_NAME)
    try:
        vectors, timestamps, _paths = _table_to_arrays(
            table,
            video_id=str(video_id or "").strip(),
        )
    except Exception as exc:
        logger.error("Failed to load Lance frame vectors for %s: %s", video_id, exc)
        return None, None
    if vectors is None:
        return None, None
    return vectors, timestamps


def load_lance_video_chunks(profile_base_dir: str, video_id: str):
    if not lance_search_is_ready(profile_base_dir):
        return []
    db = _connect_lance(profile_base_dir)
    if CHUNKS_TABLE_NAME not in _list_table_names(db):
        return []
    table = db.open_table(CHUNKS_TABLE_NAME)
    try:
        vectors, ranges, _paths = _chunk_table_to_arrays(
            table,
            video_id=str(video_id or "").strip(),
        )
    except Exception as exc:
        logger.error("Failed to load Lance chunks for %s: %s", video_id, exc)
        return []
    if vectors is None:
        return []
    chunks = []
    for index in range(len(vectors)):
        chunks.append(
            {
                "start": float(ranges[index][0]),
                "end": float(ranges[index][1]),
                "embedding": vectors[index],
            }
        )
    from src.core.semantic_chunking import close_chunk_ranges

    return close_chunk_ranges(chunks)


def load_lance_chunk_time_ranges(
    profile_base_dir: str,
    *,
    library_path: str = "",
    video_ids: Sequence[str] | None = None,
) -> dict[str, list[tuple[float, float]]]:
    """Stream chunk (start, end) by video_path without materializing embeddings."""
    profile_base_dir = os.path.normpath(profile_base_dir)
    cacheable = not str(library_path or "").strip() and not video_ids
    state_mtime = _lance_state_mtime(profile_base_dir) if cacheable else 0.0
    if cacheable:
        cached = _CHUNK_RANGE_CACHE.get(profile_base_dir)
        if cached is not None and cached[0] == state_mtime:
            return cached[1]
    if not lance_search_is_ready(profile_base_dir):
        return {}
    table = _open_lance_table(profile_base_dir, CHUNKS_TABLE_NAME)
    if table is None:
        if cacheable:
            _CHUNK_RANGE_CACHE[profile_base_dir] = (state_mtime, {})
        return {}
    try:
        arrow = _load_columns_arrow(
            table,
            ["video_path", "start", "end"],
            library_path=library_path,
            video_ids=video_ids,
        )
    except Exception as exc:
        logger.warning("Lance chunk time range scan failed: %s", exc)
        raise
    if arrow.num_rows <= 0:
        if cacheable:
            _CHUNK_RANGE_CACHE[profile_base_dir] = (state_mtime, {})
        return {}
    paths = [str(value or "") for value in arrow["video_path"].to_pylist()]
    starts = arrow["start"].to_pylist()
    ends = arrow["end"].to_pylist()
    by_path: dict[str, list[tuple[float, float]]] = {}
    for index, path in enumerate(paths):
        key = str(path or "").strip()
        if not key:
            continue
        by_path.setdefault(key, []).append((float(starts[index] or 0.0), float(ends[index] or 0.0)))
    from src.core.semantic_chunking import close_chunk_ranges

    for key, ranges in list(by_path.items()):
        closed = close_chunk_ranges([{"start": start, "end": end} for start, end in ranges])
        by_path[key] = [(float(row["start"]), float(row["end"])) for row in closed]
    if cacheable:
        _CHUNK_RANGE_CACHE[profile_base_dir] = (state_mtime, by_path)
    return by_path
