import json
import os

from typing import List

from src.app.config import CONFIG_BOUNDS, CONFIG_ENUMS, DEFAULT_CONFIG, get_data_storage_paths, load_config, save_config
from src.core.semantic_chunking import chunk_config_payload
from src.storage.video_identity import canonicalize_library_path

_PROVIDER_DEFAULT_DIMENSION = {
    "clip_onnx": 512,
    "chinese_clip_onnx": 512,
    "siglip2_onnx": 768,
    "fgclip2_onnx": 768,
    "qwen3_vl_embedding_cloud": 2048,
}


def resolve_provider_dir(provider):
    provider = str(provider or "").strip()
    if provider == "clip_onnx":
        return "openai-clip"
    if provider == "siglip2_onnx":
        return "siglip2"
    if provider == "chinese_clip_onnx":
        return "chinese-clip"
    return provider.replace("_", "-")


def iter_provider_resource_dir_candidates(provider):
    primary = resolve_provider_dir(provider)
    yield primary
    # Early imports used provider.replace("_", "-") -> chinese-clip-onnx.
    if provider == "chinese_clip_onnx" and primary != "chinese-clip-onnx":
        yield "chinese-clip-onnx"


def resolve_model_resource_dir(model_root, provider, variant):
    root = os.path.normpath(os.path.abspath(os.fspath(str(model_root or "").strip())))
    variant_text = str(variant or "").strip() or "vit-base-patch32"
    last_candidate = os.path.join(root, resolve_provider_dir(provider), variant_text)
    if not root:
        return last_candidate
    for provider_dir in iter_provider_resource_dir_candidates(provider):
        candidate = os.path.join(root, provider_dir, variant_text)
        last_candidate = candidate
        if os.path.isdir(candidate):
            return candidate
    return last_candidate


def get_app_config():
    return load_config()


def save_app_config(config):
    save_config(config)


def get_data_paths(config=None):
    return get_data_storage_paths(config=config)


def get_config_schema_version(config=None):
    cfg = dict(config or load_config())
    try:
        return int(cfg.get("schema_version", 1))
    except (TypeError, ValueError):
        return 1


def _default_fallback_model_profile(cfg):
    fallback_model_dir = str(cfg.get("model_dir", "") or "").strip()
    return {
        "id": "clip_onnx_default",
        "provider": "clip_onnx",
        "display_name": "OpenAI CLIP",
        "enabled": True,
        "runtime": {
            "prefer_gpu": bool(cfg.get("prefer_gpu", True)),
            "model_dir": fallback_model_dir,
            "model_variant": "vit-base-patch32",
        },
        "files": {
            "visual_model": "clip_visual.onnx",
            "text_model": "clip_text.onnx",
            "tokenizer_vocab": "bpe_simple_vocab_16e6.txt.gz",
        },
        "capabilities": {
            "text_query": True,
            "image_query": True,
            "video_embedding": True,
            "cross_modal_search": True,
        },
    }


def get_active_model_profile(config=None):
    cfg = dict(config or load_config())
    schema_version = get_config_schema_version(cfg)
    if schema_version < 2:
        return _default_fallback_model_profile(cfg)
    models = cfg.get("models")
    if not isinstance(models, dict):
        models = {}
    profiles = models.get("profiles")
    if not isinstance(profiles, list) or not profiles:
        return _default_fallback_model_profile(cfg)
    active_profile_id = str(models.get("active_profile", "") or "").strip()
    if not active_profile_id and profiles:
        first = profiles[0]
        if isinstance(first, dict):
            active_profile_id = str(first.get("id", "") or "").strip()
    for profile in profiles:
        if isinstance(profile, dict) and str(profile.get("id", "") or "").strip() == active_profile_id:
            return dict(profile)
    if profiles and isinstance(profiles[0], dict):
        return dict(profiles[0])
    raise RuntimeError(f"Active model profile not found: {active_profile_id}")


def get_active_model_runtime(config=None):
    profile = get_active_model_profile(config=config)
    runtime = profile.get("runtime")
    if not isinstance(runtime, dict):
        raise RuntimeError("Missing runtime section in active model profile")
    return dict(runtime)


def get_effective_prefer_gpu(config=None):
    runtime = get_active_model_runtime(config=config)
    if "prefer_gpu" not in runtime:
        raise RuntimeError("Missing runtime.prefer_gpu in active model profile")
    return bool(runtime.get("prefer_gpu"))


def get_effective_model_dir(config=None):
    runtime = get_active_model_runtime(config=config)
    if "model_dir" not in runtime:
        raise RuntimeError("Missing runtime.model_dir in active model profile")
    return str(runtime.get("model_dir", "") or "").strip()


def get_local_model_asset_dirs(config=None):
    cfg = dict(config or load_config())
    data_paths = get_data_storage_paths(config=cfg)
    profile = get_active_model_profile(config=cfg)
    provider = str(profile.get("provider", "") or "").strip()
    if not provider:
        raise RuntimeError("Missing active model profile provider for local asset dirs")
    runtime = dict(profile.get("runtime") or {})
    model_variant = str(runtime.get("model_variant", "") or profile.get("model_variant", "") or "").strip()
    if not model_variant:
        model_variant = "vit-base-patch32"
    provider_dir = resolve_provider_dir(provider)
    base_dir = os.path.join(data_paths["data_dir"], "model_assets", provider_dir, model_variant)
    return {
        "base_dir": base_dir,
        "meta_file": os.path.join(base_dir, "meta.json"),
        "vector_dir": os.path.join(base_dir, "vector"),
        "index_dir": os.path.join(base_dir, "index"),
    }


def get_global_model_asset_paths(config=None):
    model_dirs = get_local_model_asset_dirs(config=config)
    global_dir = os.path.join(model_dirs["base_dir"], "global")
    return {
        "global_dir": global_dir,
        "cross_index_file": os.path.join(global_dir, "cross_video_index.faiss"),
        "cross_vector_file": os.path.join(global_dir, "cross_video_vectors.npy"),
        "cross_chunk_index_file": os.path.join(global_dir, "cross_chunk_index.faiss"),
        "cross_chunk_vector_file": os.path.join(global_dir, "cross_chunk_vectors.npy"),
    }


def get_model_profile_storage_paths(config=None):
    model_dirs = get_local_model_asset_dirs(config=config)
    global_paths = get_global_model_asset_paths(config=config)
    merged = dict(model_dirs)
    merged.update(global_paths)
    return merged


def get_active_model_resource_dir(config=None):
    profile = get_active_model_profile(config=config)
    runtime = dict(profile.get("runtime") or {})
    model_root = str(runtime.get("model_dir", "") or "").strip()
    if not model_root:
        raise RuntimeError("Missing runtime.model_dir in active model profile")
    provider = str(profile.get("provider", "") or "").strip()
    if not provider:
        raise RuntimeError("Missing profile provider for model resource directory")
    model_variant = str(runtime.get("model_variant", "") or profile.get("model_variant", "") or "").strip()
    if not model_variant:
        model_variant = "vit-base-patch32"
    return resolve_model_resource_dir(model_root, provider, model_variant)


def _read_projection_dim_from_hf_config(model_resource_dir: str) -> int:
    """HF ``config.json`` projection_dim is authoritative for CLIP-family packs."""
    config_path = os.path.join(str(model_resource_dir or "").strip(), "config.json")
    if not os.path.isfile(config_path):
        return 0
    try:
        with open(config_path, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
        raw = payload.get("projection_dim")
        if raw is None and isinstance(payload.get("text_config"), dict):
            raw = payload["text_config"].get("projection_dim")
        dimension = int(raw)
        return dimension if dimension > 0 else 0
    except (OSError, TypeError, ValueError, json.JSONDecodeError):
        return 0


def _read_on_disk_embedding_dimension(model_resource_dir: str) -> int:
    """Prefer HF config projection_dim, then packaged manifest, over stale profile metadata.

    Older Large packs wrongly shipped ``model_manifest.json`` with 512 while ONNX/config
    are 768 — config.json wins when present.
    """
    root = str(model_resource_dir or "").strip()
    if not root or not os.path.isdir(root):
        return 0

    dimension = _read_projection_dim_from_hf_config(root)
    if dimension > 0:
        return dimension

    manifest_path = os.path.join(root, "model_manifest.json")
    if os.path.isfile(manifest_path):
        try:
            with open(manifest_path, "r", encoding="utf-8") as handle:
                payload = json.load(handle)
            raw = payload.get("embedding_dimension", payload.get("dimension"))
            dimension = int(raw)
            if dimension > 0:
                return dimension
        except (OSError, TypeError, ValueError, json.JSONDecodeError):
            pass
    return 0


read_on_disk_embedding_dimension = _read_on_disk_embedding_dimension


def get_active_embedding_spec(config=None):
    cfg = dict(config or load_config())
    profile = get_active_model_profile(config=cfg)
    runtime = dict(profile.get("runtime") or {})
    capabilities = dict(profile.get("capabilities") or {})
    profile_id = str(profile.get("id", "") or "").strip() or "clip_onnx_default"
    provider = str(profile.get("provider", "") or "").strip() or "clip_onnx"

    embedding_space = str(
        runtime.get("embedding_space")
        or profile.get("embedding_space")
        or capabilities.get("embedding_space")
        or profile_id
    ).strip() or profile_id
    metric = str(
        runtime.get("metric")
        or profile.get("metric")
        or capabilities.get("metric")
        or "ip"
    ).strip().lower() or "ip"
    raw_dimension = (
        runtime.get("embedding_dimension")
        or runtime.get("dimension")
        or profile.get("embedding_dimension")
        or profile.get("dimension")
        or capabilities.get("embedding_dimension")
        or capabilities.get("dimension")
        or _PROVIDER_DEFAULT_DIMENSION.get(provider, 0)
    )
    try:
        dimension = int(raw_dimension)
    except (TypeError, ValueError):
        dimension = 0

    # Packaged model files are source of truth (fixes stale 512d labels for Large=768).
    # Cloud embedding has no local weight directory; the profile dimension is the source.
    disk_dimension = 0
    if provider != "qwen3_vl_embedding_cloud":
        try:
            disk_dimension = _read_on_disk_embedding_dimension(get_active_model_resource_dir(config=cfg))
        except Exception as exc:
            from src.app.logging_utils import note_swallowed

            note_swallowed(exc, "src/storage/config_store.py:read_on_disk_embedding_dimension")
            disk_dimension = 0
    if disk_dimension > 0:
        dimension = disk_dimension

    return {
        "model_id": profile_id,
        "provider": provider,
        "embedding_space": embedding_space,
        "dimension": dimension,
        "metric": metric,
    }


def _app_cfg(config=None):
    return dict(config or load_config())


# First search window. Each later window doubles (300, 600, 1200, …) once the
# user nears the loaded rows, and stops at SEARCH_TOP_K_MAX.
SEARCH_WINDOW_INITIAL = 300
SEARCH_WINDOW_LEAD = 100
SEARCH_CANDIDATE_LIMIT = SEARCH_WINDOW_INITIAL
# Safety ceiling for one request. Desktop growth doubles until this cap.
SEARCH_TOP_K_MAX = 10000


def _doubled_window_limit(current: int):
    """Next fetch size. Doubles, and never passes the safety ceiling."""
    if current >= SEARCH_TOP_K_MAX:
        return None
    nxt = current * 2
    if nxt > SEARCH_TOP_K_MAX:
        nxt = SEARCH_TOP_K_MAX
    return nxt if nxt > current else None


def next_result_window(limit, reached_index, exhausted=False, loaded_count=None):
    """Return the next fetch cap, or None when the current window still covers the user.

    ``reached_index`` is the furthest 0-based row that has entered the viewport.
    A full window grows at ``limit - lead`` (300 → 200, then 600 → 500).
    A short list, such as chunk search collapsing many frames into fewer segments,
    grows once the user reaches its last row. That shortfall is not the end of the index.
    The next cap doubles, and never passes SEARCH_TOP_K_MAX.
    """
    if exhausted:
        return None
    try:
        current = int(limit)
        reached = int(reached_index)
    except (TypeError, ValueError):
        return None
    if current <= 0 or reached < 0:
        return None
    nxt = _doubled_window_limit(current)
    if nxt is None:
        return None
    loaded = None
    if loaded_count is not None:
        try:
            loaded = int(loaded_count)
        except (TypeError, ValueError):
            loaded = None
    if loaded is not None and 0 < loaded < current - SEARCH_WINDOW_LEAD:
        if reached < loaded - 1:
            return None
        return nxt
    if reached + 1 < current - SEARCH_WINDOW_LEAD:
        return None
    return nxt


def result_window_loaded_count(source_count: int, visible_count: int, *, focused: bool = False) -> int:
    """Rows the user can scroll to. Grouping can show fewer rows than the fetched hits."""
    try:
        source = max(0, int(source_count))
    except (TypeError, ValueError):
        source = 0
    if focused:
        return source
    try:
        visible = max(0, int(visible_count))
    except (TypeError, ValueError):
        visible = 0
    if visible <= 0:
        return source
    return min(source, visible)


_SEARCH_MIN_SCORE_KEYS = {
    "image": "search_min_score_image",
    "image_chunk": "search_min_score_image_chunk",
    "text": "search_min_score_text",
    "compose": "search_min_score_compose",
    "dialogue": "search_min_score_dialogue",
}


def search_min_score_config_key(kind: str) -> str | None:
    return _SEARCH_MIN_SCORE_KEYS.get(str(kind or "").strip().lower())


def resolve_search_score_kind(
    *,
    search_kind: str | None = None,
    is_text: bool = False,
    search_mode: str | None = None,
    search_precision_mode: str | None = None,
    video_discovery_enabled: bool | None = None,
    compose_text: str | None = None,
    compose_image_paths: list | None = None,
) -> str | None:
    """Which stored floor applies. Frame, best-per-video, and deep search share one."""
    del search_precision_mode, video_discovery_enabled
    kind = str(search_kind or "").strip().lower()
    if kind == "tags":
        return None
    if kind == "dialogue":
        mode = str(search_mode or "").strip().lower()
        if mode in {"fuzzy", "tolerant", "approx"}:
            return "dialogue"
        return None
    if kind == "compose" or compose_text is not None or compose_image_paths is not None:
        return "compose"
    if is_text:
        return "text"
    if str(search_mode or "").strip().lower() == "chunk":
        return "image_chunk"
    return "image"


def clamp_search_top_k(top_k, *, default: int) -> int:
    """Honor an explicit window size. Missing or invalid values use ``default``."""
    try:
        value = int(default if top_k is None else top_k)
    except (TypeError, ValueError):
        value = int(default)
    return max(1, min(SEARCH_TOP_K_MAX, value))


def resolve_effective_min_score(
    explicit,
    *,
    config=None,
    search_kind: str | None = None,
    is_text: bool = False,
    search_mode: str | None = None,
    search_precision_mode: str | None = None,
    video_discovery_enabled: bool | None = None,
) -> float | None:
    """Use a caller-supplied floor, otherwise the host's per-mode slider."""
    if explicit is not None:
        try:
            return max(0.0, min(1.0, float(explicit)))
        except (TypeError, ValueError):
            pass
    kind = resolve_search_score_kind(
        search_kind=search_kind,
        is_text=is_text,
        search_mode=search_mode,
        search_precision_mode=search_precision_mode,
        video_discovery_enabled=video_discovery_enabled,
    )
    if kind is None:
        return None
    return get_search_min_score(config, kind)


def get_search_min_score(config=None, kind: str = "image") -> float:
    cfg = _app_cfg(config)
    score_kind = str(kind or "image").strip().lower()
    key = _SEARCH_MIN_SCORE_KEYS.get(score_kind, "search_min_score_image")
    raw = cfg.get(key, DEFAULT_CONFIG[key])
    try:
        value = float(raw)
    except (TypeError, ValueError):
        value = float(DEFAULT_CONFIG[key])
    return max(0.0, min(1.0, value))


def get_search_top_k(config=None) -> int:
    """First result window. Omitted top_k on desktop, team, and Agent all use this."""
    del config
    return int(SEARCH_CANDIDATE_LIMIT)


def get_search_mode(config=None) -> str:
    cfg = _app_cfg(config)
    mode = str(cfg.get("search_mode", DEFAULT_CONFIG["search_mode"]) or "").strip().lower()
    allowed = CONFIG_ENUMS["search_mode"]
    return mode if mode in allowed else str(DEFAULT_CONFIG["search_mode"])


def get_text_search_enhance_enabled(config=None) -> bool:
    return bool(
        _app_cfg(config).get(
            "text_search_enhance_enabled",
            DEFAULT_CONFIG["text_search_enhance_enabled"],
        )
    )


def get_image_search_mode(config=None) -> str:
    cfg = _app_cfg(config)
    mode = str(cfg.get("image_search_mode", DEFAULT_CONFIG["image_search_mode"]) or "").strip().lower()
    allowed = CONFIG_ENUMS["image_search_mode"]
    if mode in allowed:
        return mode
    if bool(cfg.get("search_video_discovery_enabled", DEFAULT_CONFIG["search_video_discovery_enabled"])):
        return "video_discovery"
    return str(DEFAULT_CONFIG["image_search_mode"])


def get_search_precision_mode(config=None) -> str:
    # Session-only UI toggle; never read persisted config.
    return str(DEFAULT_CONFIG["search_precision_mode"])


def get_search_video_discovery_enabled(config=None) -> bool:
    return bool(
        _app_cfg(config).get(
            "search_video_discovery_enabled",
            DEFAULT_CONFIG["search_video_discovery_enabled"],
        )
    )


def is_precise_image_search(config=None, search_precision_mode: str | None = None) -> bool:
    if search_precision_mode is None:
        return False
    mode = str(search_precision_mode).strip().lower()
    return mode == "precise"


def get_frame_neighbor_rerank_enabled(config=None) -> bool:
    return bool(_app_cfg(config).get("frame_neighbor_rerank_enabled", DEFAULT_CONFIG["frame_neighbor_rerank_enabled"]))


def get_frame_neighbor_rerank_top_n(config=None) -> int:
    cfg = _app_cfg(config)
    try:
        return int(cfg.get("frame_neighbor_rerank_top_n", DEFAULT_CONFIG["frame_neighbor_rerank_top_n"]))
    except (TypeError, ValueError):
        return int(DEFAULT_CONFIG["frame_neighbor_rerank_top_n"])


def get_frame_neighbor_rerank_window(config=None) -> int:
    cfg = _app_cfg(config)
    try:
        return int(cfg.get("frame_neighbor_rerank_window", DEFAULT_CONFIG["frame_neighbor_rerank_window"]))
    except (TypeError, ValueError):
        return int(DEFAULT_CONFIG["frame_neighbor_rerank_window"])


def get_config_fps(config=None) -> float:
    cfg = _app_cfg(config)
    try:
        v = float(cfg.get("fps", DEFAULT_CONFIG["fps"]))
        return v if v >= 0.01 else float(DEFAULT_CONFIG["fps"])
    except (TypeError, ValueError):
        return float(DEFAULT_CONFIG["fps"])


def get_similarity_threshold(config=None) -> float:
    cfg = _app_cfg(config)
    try:
        return float(cfg.get("similarity_threshold", DEFAULT_CONFIG["similarity_threshold"]))
    except (TypeError, ValueError):
        return float(DEFAULT_CONFIG["similarity_threshold"])


def get_chunk_policy(config=None) -> str:
    from src.core.chunk_policy import DEFAULT_CHUNK_POLICY, normalize_chunk_policy_id

    cfg = _app_cfg(config)
    policy = str(cfg.get("chunk_policy", DEFAULT_CONFIG.get("chunk_policy", DEFAULT_CHUNK_POLICY)) or "").strip().lower()
    allowed = CONFIG_ENUMS["chunk_policy"]
    if policy in allowed:
        return policy
    return normalize_chunk_policy_id(DEFAULT_CHUNK_POLICY)


def get_min_chunk_size(config=None) -> int:
    cfg = _app_cfg(config)
    try:
        return int(cfg.get("min_chunk_size", DEFAULT_CONFIG["min_chunk_size"]))
    except (TypeError, ValueError):
        return int(DEFAULT_CONFIG["min_chunk_size"])


def get_min_chunk_duration(config=None) -> float:
    cfg = _app_cfg(config)
    minimum, maximum = CONFIG_BOUNDS.get("min_chunk_duration", (0.0, 30.0))
    try:
        value = float(cfg.get("min_chunk_duration", DEFAULT_CONFIG["min_chunk_duration"]))
    except (TypeError, ValueError):
        value = float(DEFAULT_CONFIG["min_chunk_duration"])
    return max(minimum, min(maximum, value))


def get_chunk_edge_threshold(config=None) -> float:
    cfg = _app_cfg(config)
    minimum, maximum = CONFIG_BOUNDS.get("chunk_edge_threshold", (0.1, 1.0))
    try:
        value = float(cfg.get("chunk_edge_threshold", DEFAULT_CONFIG["chunk_edge_threshold"]))
    except (TypeError, ValueError):
        value = float(DEFAULT_CONFIG["chunk_edge_threshold"])
    return max(minimum, min(maximum, value))


def get_max_chunk_duration(config=None) -> float:
    cfg = _app_cfg(config)
    minimum, maximum = CONFIG_BOUNDS.get("max_chunk_duration", (0.0, 600.0))
    try:
        value = float(cfg.get("max_chunk_duration", DEFAULT_CONFIG["max_chunk_duration"]))
    except (TypeError, ValueError):
        value = float(DEFAULT_CONFIG["max_chunk_duration"])
    return max(minimum, min(maximum, value))


# Qwen3-VL embeddings have a wider within-shot cosine spread than CLIP presets
# (adjacent 1fps median ~0.83 vs ~0.90); 0.87 splits over half the shots into <=2 frames.
CLOUD_VL_BALANCED_SIMILARITY_THRESHOLD = 0.74
CLOUD_VL_BALANCED_EDGE_THRESHOLD = 0.72


def build_chunk_config(config=None) -> dict:
    cfg = _app_cfg(config)
    similarity = get_similarity_threshold(cfg)
    edge = get_chunk_edge_threshold(cfg)
    from src.core.chunk_policy import CHUNK_POLICY_BALANCED, detect_chunk_policy
    from src.core.cloud_vl_embedding import is_cloud_vl_active

    if is_cloud_vl_active(cfg) and detect_chunk_policy(cfg) == CHUNK_POLICY_BALANCED:
        similarity = CLOUD_VL_BALANCED_SIMILARITY_THRESHOLD
        edge = CLOUD_VL_BALANCED_EDGE_THRESHOLD
    return chunk_config_payload(
        similarity_threshold=similarity,
        chunk_edge_threshold=edge,
        min_chunk_size=get_min_chunk_size(cfg),
        min_chunk_duration=get_min_chunk_duration(cfg),
        max_chunk_duration=get_max_chunk_duration(cfg),
    )


def get_search_scope_mode(config=None) -> str:
    cfg = _app_cfg(config)
    mode = str(cfg.get("search_scope_mode", DEFAULT_CONFIG["search_scope_mode"]) or "").strip().lower()
    allowed = CONFIG_ENUMS["search_scope_mode"]
    return mode if mode in allowed else str(DEFAULT_CONFIG["search_scope_mode"])


def get_search_scope_library_paths(config=None) -> List[str]:
    cfg = _app_cfg(config)
    raw_paths = cfg.get("search_scope_library_paths", DEFAULT_CONFIG["search_scope_library_paths"])
    if not isinstance(raw_paths, list):
        return []
    paths = []
    for item in raw_paths:
        text = str(item or "").strip()
        if text:
            paths.append(canonicalize_library_path(text))
    return paths


def get_search_scope_video_paths(config=None) -> List[str]:
    from src.services.search_scope import normalize_scope_path

    cfg = _app_cfg(config)
    raw_paths = cfg.get("search_scope_video_paths", DEFAULT_CONFIG.get("search_scope_video_paths", []))
    if not isinstance(raw_paths, list):
        return []
    paths = []
    for item in raw_paths:
        text = str(item or "").strip()
        if text:
            paths.append(normalize_scope_path(text))
    return paths


def save_search_scope(mode, library_paths=None, config=None, *, video_paths=None) -> dict:
    cfg = dict(config or load_config())
    normalized_mode = str(mode or "").strip().lower()
    cfg["search_scope_mode"] = normalized_mode if normalized_mode in CONFIG_ENUMS["search_scope_mode"] else "all"
    if library_paths is not None:
        normalized_library_paths = []
        for item in library_paths or []:
            text = str(item or "").strip()
            if text:
                normalized_library_paths.append(canonicalize_library_path(text))
        cfg["search_scope_library_paths"] = normalized_library_paths
    if video_paths is not None:
        from src.services.search_scope import normalize_scope_path

        normalized_video_paths = []
        for item in video_paths or []:
            text = str(item or "").strip()
            if text:
                normalized_video_paths.append(normalize_scope_path(text))
        cfg["search_scope_video_paths"] = normalized_video_paths
        if normalized_video_paths:
            cfg["search_scope_library_paths"] = []
    save_config(cfg)
    return cfg


def get_dialogue_search_scope_mode(config=None) -> str:
    cfg = _app_cfg(config)
    mode = str(
        cfg.get("dialogue_search_scope_mode", DEFAULT_CONFIG["dialogue_search_scope_mode"]) or ""
    ).strip().lower()
    allowed = CONFIG_ENUMS["dialogue_search_scope_mode"]
    return mode if mode in allowed else str(DEFAULT_CONFIG["dialogue_search_scope_mode"])


def get_dialogue_search_scope_library_paths(config=None) -> List[str]:
    cfg = _app_cfg(config)
    raw_paths = cfg.get(
        "dialogue_search_scope_library_paths",
        DEFAULT_CONFIG["dialogue_search_scope_library_paths"],
    )
    if not isinstance(raw_paths, list):
        return []
    paths = []
    for item in raw_paths:
        text = str(item or "").strip()
        if text:
            paths.append(canonicalize_library_path(text))
    return paths


def get_dialogue_search_scope_video_paths(config=None) -> List[str]:
    from src.services.search_scope import normalize_scope_path

    cfg = _app_cfg(config)
    raw_paths = cfg.get(
        "dialogue_search_scope_video_paths",
        DEFAULT_CONFIG.get("dialogue_search_scope_video_paths", []),
    )
    if not isinstance(raw_paths, list):
        return []
    paths = []
    for item in raw_paths:
        text = str(item or "").strip()
        if text:
            paths.append(normalize_scope_path(text))
    return paths


def save_dialogue_search_scope(mode, library_paths=None, config=None, *, video_paths=None) -> dict:
    cfg = dict(config or load_config())
    normalized_mode = str(mode or "").strip().lower()
    cfg["dialogue_search_scope_mode"] = (
        normalized_mode if normalized_mode in CONFIG_ENUMS["dialogue_search_scope_mode"] else "all"
    )
    if library_paths is not None:
        normalized_library_paths = []
        for item in library_paths or []:
            text = str(item or "").strip()
            if text:
                normalized_library_paths.append(canonicalize_library_path(text))
        cfg["dialogue_search_scope_library_paths"] = normalized_library_paths
    if video_paths is not None:
        from src.services.search_scope import normalize_scope_path

        normalized_video_paths = []
        for item in video_paths or []:
            text = str(item or "").strip()
            if text:
                normalized_video_paths.append(normalize_scope_path(text))
        cfg["dialogue_search_scope_video_paths"] = normalized_video_paths
        if normalized_video_paths:
            cfg["dialogue_search_scope_library_paths"] = []
    save_config(cfg)
    return cfg
