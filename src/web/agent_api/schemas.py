"""Pydantic request/response schemas for the Agent API."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from ._fastapi import BaseModel, Field, _IMPORT_ERROR
from .constants import DEFAULT_FRAME_PAD_AFTER_SEC, DEFAULT_FRAME_PAD_BEFORE_SEC

# Bounds so pad_* cannot invent negative durations and base64/vectors stay bounded.
_MAX_PAD_SEC = 300.0
_MAX_QUERY_VECTOR_DIM = 4096
# ~20MB decoded JPEG/PNG (base64 expands ~4/3).
_MAX_IMAGE_BASE64_CHARS = (20 * 1024 * 1024 * 4) // 3 + 64


def _pad_field(default: float):
    """Use Pydantic bounds when available; plain default under the import stub."""
    if _IMPORT_ERROR is not None:
        return default
    return Field(default=default, ge=0.0, le=_MAX_PAD_SEC)


def _optional_str_field(*, max_length: int):
    if _IMPORT_ERROR is not None:
        return None
    return Field(default=None, max_length=max_length)


def _optional_vector_field(*, max_length: int):
    if _IMPORT_ERROR is not None:
        return None
    return Field(default=None, max_length=max_length)


class AgentSearchScope(BaseModel):
    video_paths: Optional[List[str]] = None
    library_paths: Optional[List[str]] = None
    use_saved_scope: bool = False


class AgentSearchRequest(BaseModel):
    query: Optional[str] = None
    preset_id: Optional[str] = None
    query_type: str = "text"
    # Alias for image search: same as query + query_type=image_path
    image_path: Optional[str] = None
    # Team client upload: decode to a temp file on the server
    image_base64: Optional[str] = _optional_str_field(max_length=_MAX_IMAGE_BASE64_CHARS)
    image_mime: Optional[str] = None
    # visual (default) | dialogue | tags — orthogonal to mode frame/chunk
    search_kind: Optional[str] = None
    top_k: Optional[int] = None
    mode: Optional[str] = None
    search_mode: Optional[str] = None  # alias of mode for team clients
    min_score: Optional[float] = None
    search_precision_mode: Optional[str] = None
    # Image search: keep best hit per video (desktop 「视频择优」).
    video_discovery_enabled: Optional[bool] = None
    # Precomputed CLIP vector (compose / presets). When set, server skips re-encoding.
    query_vector: Optional[List[float]] = _optional_vector_field(max_length=_MAX_QUERY_VECTOR_DIM)
    # Embedding space the query_vector was encoded in (team clients send their active
    # model's space). The server rejects vectors from an incompatible space instead of
    # silently returning garbage cosine neighbors.
    embedding_space: Optional[str] = None
    # Dialogue/tags: exact | fuzzy | auto (team clients may also send via search_mode).
    match_mode: Optional[str] = None
    # Visual text search: multi-route CLIP + RRF. null = use server text_search_enhance_enabled.
    text_enhance: Optional[bool] = None
    client_request_id: Optional[str] = None
    scope: Optional[AgentSearchScope] = None
    expand_frame_hits: bool = True
    pad_before_sec: float = _pad_field(DEFAULT_FRAME_PAD_BEFORE_SEC)
    pad_after_sec: float = _pad_field(DEFAULT_FRAME_PAD_AFTER_SEC)
    preview_anchor_sec: Optional[float] = None
    # Coarse-hit score and top1-top2 gap for in-video locate. Desktop keeps these
    # locally; the team client must send them or the server locate window stays wide.
    locate_anchor_score: Optional[float] = None
    locate_score_margin: Optional[float] = None
    team_play_urls: bool = False
    # Desktop user machines have no frame index. The server attaches each hit's
    # frame vector so grouping matches a search run on the server itself.
    include_frame_vectors: bool = False
    # Opt-in JPEG on each distinct shot. Off by default so a normal search stays small.
    return_thumbs: Optional[bool] = None
    thumb_max_edge: Optional[int] = None
    thumb_limit: Optional[int] = None
    # single (default) = scoring frame; strip = start/peak/end filmstrip with timestamps.
    thumb_mode: Optional[str] = None
    # Default true: keep the lead of each repeated shot and drop the rest.
    # false returns every row so the agent can compare.
    dedupe: bool = True


class AgentBatchSearchExportOptions(BaseModel):
    """Optional: export top hits after batch search (no separate items[] glue)."""

    output_dir: str
    encode_mode: Optional[str] = "copy"
    silent: Optional[bool] = None
    keep_per_source: int = Field(default=1, ge=1, le=50)
    dedupe: bool = True
    continue_on_error: bool = True


class AgentBatchSearchRequest(BaseModel):
    """Batch search: explicit queries and/or all images under image_folder."""

    queries: List[AgentSearchRequest] = Field(default_factory=list)
    image_folder: Optional[str] = None
    search_kind: Optional[str] = None
    top_k: Optional[int] = None
    mode: Optional[str] = None
    min_score: Optional[float] = None
    search_precision_mode: Optional[str] = None
    video_discovery_enabled: Optional[bool] = None
    text_enhance: Optional[bool] = None
    continue_on_error: bool = True
    scope: Optional[AgentSearchScope] = None
    expand_frame_hits: bool = True
    pad_before_sec: float = _pad_field(DEFAULT_FRAME_PAD_BEFORE_SEC)
    pad_after_sec: float = _pad_field(DEFAULT_FRAME_PAD_AFTER_SEC)
    return_thumbs: Optional[bool] = None
    thumb_max_edge: Optional[int] = None
    thumb_limit: Optional[int] = None
    thumb_mode: Optional[str] = None
    dedupe: bool = True
    export: Optional[AgentBatchSearchExportOptions] = None


class AgentManifestItem(BaseModel):
    id: Optional[str] = None
    query: Optional[str] = None
    client_request_id: Optional[str] = None
    video_path: str
    start_sec: float
    end_sec: float
    score: Optional[float] = None
    rank: Optional[int] = None
    notes: Optional[str] = None


class AgentManifestRequest(BaseModel):
    project: str = "rough-cut"
    items: Optional[List[AgentManifestItem]] = None
    sources: Optional[List[Dict[str, Any]]] = None
    keep_per_source: int = Field(default=2, ge=1, le=50)
    dedupe: bool = True
    write_path: Optional[str] = None
    expand_frame_hits: bool = True
    pad_before_sec: float = _pad_field(DEFAULT_FRAME_PAD_BEFORE_SEC)
    pad_after_sec: float = _pad_field(DEFAULT_FRAME_PAD_AFTER_SEC)
    mode: Optional[str] = None


class AgentFrameExtractRequest(BaseModel):
    """Single-frame JPEG extract at time_sec (local video_path on the API host)."""

    video_path: str
    time_sec: float
    # Longest edge after optional downscale (64–1920); default applied in execute.
    max_edge: Optional[int] = None
    client_request_id: Optional[str] = None


class AgentBatchFrameExtractRequest(BaseModel):
    """Batch single-frame extracts (JPEG base64). Default max_edge applies to items that omit it."""

    items: List[AgentFrameExtractRequest] = Field(default_factory=list)
    max_edge: Optional[int] = None
    continue_on_error: bool = True


class AgentTimelineClipItem(BaseModel):
    """One clip for timeline export: point (time_sec) or range (start_sec/end_sec)."""

    video_path: str
    time_sec: Optional[float] = None
    start_sec: Optional[float] = None
    end_sec: Optional[float] = None
    client_request_id: Optional[str] = None


class AgentTimelinePlanShot(BaseModel):
    """One pool shot. end_sec lets fit_chunk stop at the indexed chunk."""

    video_path: str
    start_sec: float
    end_sec: Optional[float] = None


class AgentTimelinePlan(BaseModel):
    """Expand a short shot pool onto a beat grid instead of listing every cut."""

    bpm: float
    total_sec: float
    shots: List[AgentTimelinePlanShot] = Field(default_factory=list)
    beats_per_cut: float = 2.0
    # When true, a cut is min(chunk_len, beat_len) so a 1s chunk stays 1s.
    fit_chunk: bool = False


class AgentTimelineAudio(BaseModel):
    """One music file laid under the cut. Starts at start_sec and runs to the end."""

    path: str
    start_sec: float = 0.0
    volume: float = 1.0
    fade_out_sec: float = 0.0


class AgentTimelineExportRequest(BaseModel):
    """Multi-clip NLE/Jianying timeline: jianying | fcpxml | fcp7_xml."""

    format: str
    items: List[AgentTimelineClipItem] = Field(default_factory=list)
    # Prefer this over hand-written items when the cut follows a beat grid.
    plan: Optional[AgentTimelinePlan] = None
    audio: Optional[AgentTimelineAudio] = None
    # Default true: one clip per video_path + start (±1s). false keeps the raw list.
    dedupe: bool = True
    project: Optional[str] = None
    # XML: full file path, or output_dir (+ auto filename). Jianying ignores these.
    write_path: Optional[str] = None
    output_dir: Optional[str] = None
    drafts_dir: Optional[str] = None
    draft_name: Optional[str] = None
    client_request_id: Optional[str] = None


class AgentExportClipRequest(BaseModel):
    video_path: str
    start_sec: float
    end_sec: float
    # Provide output_path (full file) or output_dir (auto filename), not both.
    output_path: Optional[str] = None
    output_dir: Optional[str] = None
    client_request_id: Optional[str] = None
    silent: Optional[bool] = None
    encode_mode: Optional[str] = "copy"


class AgentBatchExportClipItem(BaseModel):
    video_path: str
    start_sec: float
    end_sec: float
    output_path: str
    client_request_id: Optional[str] = None
    silent: Optional[bool] = None
    encode_mode: Optional[str] = None


class AgentAddLibraryRequest(BaseModel):
    """Add one existing folder as a visual library, then register and index it."""

    library_path: str


class AgentIncludeVideosRequest(BaseModel):
    """Register the folders behind these videos, then index only these files."""

    video_paths: List[str]


class AgentLibraryRefreshRequest(BaseModel):
    """Rescan libraries into the video list. Does not index."""

    library_path: Optional[str] = None


class AgentIndexSyncRequest(BaseModel):
    """Sync libraries, or only the listed videos. Omit both video fields to sync a whole library."""

    library_path: Optional[str] = None
    video_ids: Optional[List[str]] = None
    video_paths: Optional[List[str]] = None


class AgentBatchExportClipsRequest(BaseModel):
    items: List[AgentBatchExportClipItem] = Field(default_factory=list)
    silent: Optional[bool] = None
    encode_mode: Optional[str] = "copy"
    continue_on_error: bool = True
