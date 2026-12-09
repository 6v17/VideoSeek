"""Condition narrowing on one fetched result window.

The first search is an ordinary library search. Later conditions score that
fetched window and intersect. Quantiles are taken on the whole window, so
who stays does not depend on condition order. The list is ordered by the
latest narrowing condition, strongest first.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from src.domain.search_hit import SearchHit, coerce_search_hit

TAU_WIDE = "wide"
TAU_DEFAULT = "default"
TAU_STRICT = "strict"
TAU_QUANTILE = {
    TAU_WIDE: 0.50,
    TAU_DEFAULT: 0.70,
    TAU_STRICT: 0.90,
}


@dataclass(frozen=True)
class EmptyDiagnosis:
    """Why the window is empty.

    ``left`` and ``right`` name a pair with nothing in common. ``left`` alone
    means that one condition kept nobody. Both None means only the whole set is empty.
    """

    left: int | None
    right: int | None


@dataclass
class ConditionLayer:
    text: str
    scores: np.ndarray
    query_vector: np.ndarray | None = None
    tau: str | None = None
    anchor: bool = False


@dataclass
class ConditionSession:
    cache_key: tuple
    hits: list[SearchHit]
    raw: list
    matrix: np.ndarray
    layers: list[ConditionLayer] = field(default_factory=list)
    global_tau: str = TAU_DEFAULT
    diagnosis: EmptyDiagnosis | None = None
    anchor_text: str = ""
    sort_scores: np.ndarray | None = None

    @classmethod
    def open(cls, *, cache_key, hits, vectors, anchor_text: str) -> ConditionSession | None:
        rows = [coerce_search_hit(row) for row in hits or []]
        stacked = stack_vectors(vectors)
        if not rows or stacked is None or len(stacked) != len(rows):
            return None
        scores = np.array([float(row.score) for row in rows], dtype=np.float64)
        text = str(anchor_text or "").strip()
        session = cls(
            cache_key=cache_key,
            hits=rows,
            raw=list(vectors),
            matrix=normalize_rows(stacked),
            layers=[
                ConditionLayer(
                    text=text,
                    scores=scores.copy(),
                    query_vector=None,
                    tau=None,
                    anchor=True,
                )
            ],
            anchor_text=text,
            sort_scores=scores,
        )
        return session

    def add_layer(self, text: str, query_vector) -> None:
        vector = np.asarray(query_vector, dtype=np.float64).reshape(-1)
        width = int(self.matrix.shape[1])
        if int(vector.size) != width:
            raise ValueError("query vector width does not match the result vectors")
        norm = float(np.linalg.norm(vector))
        if norm <= 1e-12:
            raise ValueError("query vector is empty")
        unit = vector / norm
        self.layers.append(
            ConditionLayer(
                text=str(text or "").strip(),
                scores=self.matrix @ unit,
                query_vector=unit,
                tau=None,
            )
        )

    def extend(self, hits, vectors) -> int:
        """Add newly fetched window rows and score them with the vectors already stored."""
        rows = [coerce_search_hit(row) for row in hits or []]
        stacked = stack_vectors(vectors)
        if not rows or stacked is None or len(stacked) != len(rows):
            return 0
        if int(stacked.shape[1]) != int(self.matrix.shape[1]):
            return 0
        extra = normalize_rows(stacked)
        anchor = np.array([float(row.score) for row in rows], dtype=np.float64)
        if self.sort_scores is not None:
            self.sort_scores = np.concatenate([np.asarray(self.sort_scores, dtype=np.float64), anchor])
        for layer in self.layers:
            if layer.anchor:
                layer.scores = np.concatenate([layer.scores, anchor])
                continue
            if layer.query_vector is None:
                extra_scores = np.full(len(rows), -1.0)
            else:
                extra_scores = extra @ layer.query_vector
            layer.scores = np.concatenate([layer.scores, extra_scores])
        self.matrix = np.vstack([self.matrix, extra])
        self.raw.extend(list(vectors))
        self.hits.extend(rows)
        return len(rows)

    def drop_narrowing_layers(self) -> None:
        """Keep the fetched-window chip. Later Enter with an empty box re-searches it."""
        self.layers = [layer for layer in self.layers if layer.anchor]
        self.diagnosis = None


def make_cache_key(
    *,
    libraries,
    anchor_query: str,
    model_profile: str,
    mode: str,
    search_kind: str,
    text_enhance: bool,
) -> tuple:
    libs = tuple(sorted(str(path) for path in (libraries or [])))
    kind = str(search_kind or "visual").strip().lower() or "visual"
    return (
        libs,
        " ".join(str(anchor_query or "").split()),
        str(model_profile or "").strip(),
        str(mode or "").strip().lower(),
        kind,
        bool(text_enhance),
    )


def stack_vectors(vectors) -> np.ndarray | None:
    if not isinstance(vectors, (list, tuple)) or not vectors:
        return None
    rows = []
    width = None
    for item in vectors:
        if item is None:
            return None
        arr = np.asarray(item, dtype=np.float64).reshape(-1)
        if arr.size == 0:
            return None
        if width is None:
            width = int(arr.size)
        elif int(arr.size) != width:
            return None
        rows.append(arr)
    return np.vstack(rows)


def normalize_rows(matrix: np.ndarray) -> np.ndarray:
    arr = np.asarray(matrix, dtype=np.float64)
    if arr.ndim == 1:
        arr = arr.reshape(1, -1)
    norms = np.linalg.norm(arr, axis=1, keepdims=True)
    norms = np.maximum(norms, 1e-12)
    return arr / norms


def keep_mask(scores: np.ndarray, quantile: float) -> np.ndarray:
    values = np.asarray(scores, dtype=np.float64).reshape(-1)
    if values.size == 0:
        return np.zeros(0, dtype=bool)
    finite = np.isfinite(values)
    if not np.any(finite):
        return np.zeros(values.shape, dtype=bool)
    tau = float(np.quantile(values[finite], float(quantile)))
    return finite & (values >= tau)


def resolve_tau(override: str | None, global_tau: str) -> str:
    chosen = str(override or global_tau or TAU_DEFAULT)
    if chosen not in TAU_QUANTILE:
        return TAU_DEFAULT
    return chosen


def select_indices(session: ConditionSession) -> tuple[list[int], EmptyDiagnosis | None]:
    """Return kept row indexes.

    The first layer is the ordinary search. It does not cut, and while it is the
    only layer the rows stay in that search's order. Each later layer narrows
    inside the fetched window. The survivors are then ordered by the latest
    narrowing layer, strongest match first, so the new search is visible.
    """
    if not session.layers:
        return list(range(len(session.hits))), None
    anchor_index = next((i for i, layer in enumerate(session.layers) if layer.anchor), None)
    # Sessions built without the flag still treat the first entry as the search.
    # Once a real search marked its anchor, removing that chip leaves only cuts.
    if anchor_index is None and session.sort_scores is None:
        anchor_index = 0
    cut_indexes = [i for i in range(len(session.layers)) if i != anchor_index]
    if cut_indexes:
        sort_scores = np.asarray(session.layers[cut_indexes[-1]].scores, dtype=np.float64)
    elif session.sort_scores is not None and len(session.sort_scores) == len(session.hits):
        sort_scores = np.asarray(session.sort_scores, dtype=np.float64)
    elif anchor_index is not None:
        sort_scores = np.asarray(session.layers[anchor_index].scores, dtype=np.float64)
    else:
        sort_scores = np.asarray(session.layers[0].scores, dtype=np.float64)
    if not cut_indexes:
        order = np.argsort(-sort_scores, kind="mergesort")
        return [int(pos) for pos in order], None
    masks = []
    for index in cut_indexes:
        layer = session.layers[index]
        quantile = TAU_QUANTILE[resolve_tau(layer.tau, session.global_tau)]
        masks.append(keep_mask(layer.scores, quantile))
    keep = masks[0].copy()
    for mask in masks[1:]:
        keep = keep & mask
    picked = np.flatnonzero(keep)
    order = np.argsort(-sort_scores[picked], kind="mergesort")
    indexes = [int(picked[pos]) for pos in order]
    if indexes:
        return indexes, None
    if len(masks) < 2:
        return [], EmptyDiagnosis(cut_indexes[0], None)
    for left in range(len(masks)):
        for right in range(left + 1, len(masks)):
            if not np.any(masks[left] & masks[right]):
                return [], EmptyDiagnosis(cut_indexes[left], cut_indexes[right])
    return [], EmptyDiagnosis(None, None)
