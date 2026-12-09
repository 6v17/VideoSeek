import json
import os
import tempfile
import threading

from src.app.app_meta import get_app_meta
from src.app.logging_utils import get_logger
from src.infra.paths import get_app_data_dir, get_default_model_dir, get_resource_path
from src.media.sampling_fps import normalize_sampling_fps_mode, normalize_sampling_fps_rules_text
from src.services.search_skip_ranges import (
    migrate_legacy_skip_edges_to_ranges,
    normalize_search_skip_ranges_text,
    try_parse_search_skip_ranges,
    validate_search_skip_ranges,
)

logger = get_logger("config")
_CONFIG_WRITE_LOCK = threading.Lock()
_LAST_STARTUP_MIGRATION_SUMMARY = None
STORAGE_DIR_NAME = "data"

APP_DATA_DIR = get_app_data_dir()
DATA_DIR = os.path.join(APP_DATA_DIR, STORAGE_DIR_NAME)
CONFIG_FILE = os.path.join(APP_DATA_DIR, "config.json")
# Captured once. Tests may patch CONFIG_FILE; this stays the real user file.
_USER_CONFIG_FILE = CONFIG_FILE
_ISOLATED_TEST_CONFIG_FILE = ""
LEGACY_CONFIG_FILE = get_resource_path("config.json")
# Oldest portable layout kept paths under <install_dir>/data/; we only rewrite config, never copy that tree.
LEGACY_INSTALL_DIR = os.path.dirname(LEGACY_CONFIG_FILE)


def _storage_dir_has_user_files(data_dir):
    """True when a data directory exists and contains at least one file."""
    if not os.path.isdir(data_dir):
        return False
    try:
        for _root, _dirs, files in os.walk(data_dir):
            if files:
                return True
    except OSError:
        return False
    return False


def build_data_storage_paths(data_root, storage_dir_name=STORAGE_DIR_NAME):
    normalized_root = os.path.normpath(str(data_root or APP_DATA_DIR))
    storage_dir = os.path.join(normalized_root, storage_dir_name)
    return {
        "meta_file": os.path.join(storage_dir, "meta.json"),
        "vector_dir": os.path.join(storage_dir, "vector"),
        "index_dir": os.path.join(storage_dir, "index"),
        "cross_index_file": os.path.join(storage_dir, "global", "cross_video_index.faiss"),
        "cross_vector_file": os.path.join(storage_dir, "global", "cross_video_vectors.npy"),
        "cross_chunk_index_file": os.path.join(storage_dir, "global", "cross_chunk_index.faiss"),
        "cross_chunk_vector_file": os.path.join(storage_dir, "global", "cross_chunk_vectors.npy"),
    }

DEFAULT_UNDERSTANDING_CONFIG = {
    "active_profile": "vision_baseline_v1",
    "profiles": [
        {
            "id": "vision_baseline_v1",
            "display_name": "视觉基础版",
            "profile_dir": "vision_baseline_v1",
            "enabled": True,
        }
    ],
    "remote_vlm": {
        "provider_mode": "local",
        "provider_preset": "lm_studio",
        "base_url": "http://127.0.0.1:1234/v1",
        "model": "qwen3-vl-8b-instruct",
        "api_keys": {},
        "caption_language": "zh",
        "use_custom_prompts": False,
        "custom_caption_prompt": "",
        "prompt": (
            "用一至两句中文描述这一视频帧画面，说明可见的人物、物体、动作与场景，不要输出分析过程。"
        ),
        "timeout_sec": 120,
        "max_tokens": 128,
        "concurrency": 2,
    },
    "remote_llm": {
        "provider_mode": "cloud",
        "provider_preset": "deepseek",
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-v4-flash",
        "api_keys": {},
        "timeout_sec": 180,
        "max_tokens": 4096,
    },
    "remote_asr": {
        "provider_mode": "cloud",
        "provider_preset": "openai",
        "base_url": "https://api.openai.com/v1",
        "model": "whisper-1",
        "api_keys": {},
        "timeout_sec": 120,
        "language": "",
    },
}

DEFAULT_CONFIG = {
    "fps": 1,
    "sampling_fps_mode": "dynamic",
    "sampling_fps_rules": "0-10m=2; 10m-=1",
    "search_top_k": 100,
    "search_min_score_image": 0.12,
    "search_min_score_image_chunk": 0.12,
    "search_min_score_text": 0.03,
    "search_min_score_compose": 0.08,
    "search_min_score_dialogue": 0.0,
    "text_search_enhance_enabled": False,
    "search_result_grouping_enabled": True,
    "search_result_grouping_sensitivity": "standard",
    "search_skip_edges_enabled": False,
    "search_skip_ranges": "",
    "search_skip_intro_sec": 0,
    "search_skip_outro_sec": 0,
    "frame_neighbor_rerank_enabled": True,
    "frame_neighbor_rerank_top_n": 10,
    "frame_neighbor_rerank_window": 2,
    "frame_neighbor_rerank_window_sec": 4.0,
    "image_pixel_rerank_enabled": True,
    "image_pixel_rerank_top_n": 20,
    "image_pixel_rerank_min_similarity": 0.58,
    "image_pixel_rerank_time_window_sec": 2.0,
    "image_pixel_rerank_probe_mode": "index",
    "image_pixel_rerank_probe_step_sec": 0.5,
    "image_search_fetch_multiplier": 3,
    "preview_seconds": 6,
    "preview_width": 640,
    "preview_height": 360,
    "preview_encode_preset": "ultrafast",
    "preview_encode_tune": "zerolatency",
    "preview_encode_crf": 32,
    "preview_encode_audio_bitrate": "128k",
    "export_encode_preset": "fast",
    "export_encode_crf": 18,
    "export_encode_audio_bitrate": "192k",
    "thumb_width": 130,
    "thumb_height": 75,
    "search_results_view_mode": "grid",
    "search_results_display_scale": 100,
    "search_query_collapsed": False,
    "search_preview_collapsed": False,
    "prefer_gpu": True,
    "inference_ep": "auto",
    "experimental_hw_decode": False,
    "gpu_probe_unknown_keep_gpu": False,
    "embedding_batch_size": 16,
    "indexing_video_workers": 2,
    "lance_ann_enabled": False,
    "lance_ann_min_rows": 2000,
    "lance_ann_refine_multiplier": 4,
    "close_window_action": "exit",
    "chunk_policy": "balanced",
    "similarity_threshold": 0.87,
    "chunk_edge_threshold": 0.85,
    "min_chunk_size": 2,
    "min_chunk_duration": 0.0,
    "max_chunk_duration": 90.0,
    "search_mode": "chunk",
    "image_search_mode": "frame",
    "search_precision_mode": "fast",
    "search_video_discovery_enabled": False,
    "search_scope_mode": "all",
    "search_scope_library_paths": [],
    "search_scope_video_paths": [],
    "dialogue_search_scope_mode": "all",
    "dialogue_search_scope_library_paths": [],
    "dialogue_search_scope_video_paths": [],
    "ffmpeg_path": "",
    "model_dir": get_default_model_dir(),
    "data_root": APP_DATA_DIR,
    **build_data_storage_paths(APP_DATA_DIR),
    "auto_cleanup_missing_files": False,
    "subtitle_sample_interval_sec": 1.2,
    "subtitle_sample_strategy": "timeline",
    "subtitle_ocr_batch_size": 6,
    "export_video_silent": False,
    "export_encode_mode": "original",
    "export_copy_extra_sec": 4,
    "export_copy_margin_sec": 2.0,
    "jianying_drafts_dir": "",
    "export_last_dir": "",
    "export_remembered_dirs": [],
    "agent_api_enabled": False,
    "agent_export_allowed_roots": [],
    "agent_api_search_timeout_fast_sec": 90,
    "agent_api_search_timeout_precise_sec": 180,
    "agent_api_batch_timeout_sec": 1200,
    "agent_api_default_image_precision": "fast",
    "agent_api_max_concurrent_searches": 10,
    "agent_api_search_queue_wait_sec": 12,
    "team_mode": "off",
    "team_api_port": 8765,
    "team_nginx_port": 18080,
    "team_server_url": "",
    "search_telemetry_enabled": True,
    "locate_clip_bias_auto_tune_enabled": False,
    "show_debug_test_buttons": False,
    "theme": "dark",
    "language": "zh",
    "update_notice_dismissed_version": "",
    "free_notice_seen": False,
    "understanding": DEFAULT_UNDERSTANDING_CONFIG,
    "cloud_vl_embedding": {
        "enabled": False,
        "api_key": "",
        "base_url": (
            "https://dashscope.aliyuncs.com/api/v1/services/embeddings/"
            "multimodal-embedding/multimodal-embedding"
        ),
        "model": "qwen3-vl-embedding",
        "dimension": 2048,
    },
}

CONFIG_BOUNDS = {
    "fps": (0.01, 24.0),
    "search_top_k": (1, 300),
    "search_min_score_image": (0.0, 1.0),
    "search_min_score_image_chunk": (0.0, 1.0),
    "search_min_score_text": (0.0, 1.0),
    "search_min_score_compose": (0.0, 1.0),
    "search_min_score_dialogue": (0.0, 1.0),
    "search_skip_intro_sec": (0, 600),
    "search_skip_outro_sec": (0, 600),
    "frame_neighbor_rerank_top_n": (1, 100),
    "frame_neighbor_rerank_window": (1, 12),
    "image_pixel_rerank_top_n": (1, 100),
    "image_pixel_rerank_min_similarity": (0.0, 1.0),
    "image_pixel_rerank_time_window_sec": (0.5, 10.0),
    "image_pixel_rerank_probe_step_sec": (0.25, 0.5),
    "image_search_fetch_multiplier": (1, 8),
    "export_copy_extra_sec": (0.0, 30.0),
    "export_copy_margin_sec": (0.0, 10.0),
    "agent_api_search_timeout_fast_sec": (30, 600),
    "agent_api_search_timeout_precise_sec": (30, 900),
    "agent_api_batch_timeout_sec": (60, 7200),
    "agent_api_max_concurrent_searches": (1, 32),
    "agent_api_search_queue_wait_sec": (0, 60),
    "team_api_port": (1024, 65535),
    "team_nginx_port": (1024, 65535),
    "preview_seconds": (2, 20),
    "preview_width": (160, 1920),
    "preview_height": (90, 1080),
    "preview_encode_crf": (0, 51),
    "export_encode_crf": (0, 51),
    "thumb_width": (80, 480),
    "thumb_height": (45, 320),
    "search_results_display_scale": (70, 160),
    "embedding_batch_size": (1, 64),
    "indexing_video_workers": (1, 2),
    "lance_ann_min_rows": (500, 100000),
    "lance_ann_refine_multiplier": (2, 16),
    "similarity_threshold": (0.1, 1.0),
    "chunk_edge_threshold": (0.1, 1.0),
    "min_chunk_size": (1, 50),
    "min_chunk_duration": (0.0, 30.0),
    "max_chunk_duration": (0.0, 600.0),
    "subtitle_sample_interval_sec": (0.1, 6.0),
    "subtitle_ocr_batch_size": (1, 6),
}

CONFIG_INT_KEYS = {
    "search_top_k",
    "search_skip_intro_sec",
    "search_skip_outro_sec",
    "frame_neighbor_rerank_top_n",
    "frame_neighbor_rerank_window",
    "image_pixel_rerank_top_n",
    "image_search_fetch_multiplier",
    "preview_seconds",
    "preview_width",
    "preview_height",
    "preview_encode_crf",
    "export_encode_crf",
    "thumb_width",
    "thumb_height",
    "search_results_display_scale",
    "embedding_batch_size",
    "indexing_video_workers",
    "lance_ann_min_rows",
    "lance_ann_refine_multiplier",
    "min_chunk_size",
    "subtitle_ocr_batch_size",
    "team_api_port",
    "team_nginx_port",
    "agent_api_max_concurrent_searches",
    "agent_api_search_queue_wait_sec",
}

CONFIG_ENUMS = {
    "chunk_policy": {"balanced", "sensitive", "stable", "custom"},
    "search_mode": {"frame", "chunk"},
    "image_search_mode": {"chunk", "frame", "video_discovery", "precise"},
    "search_precision_mode": {"fast", "precise"},
    "image_pixel_rerank_probe_mode": {"index", "fixed"},
    "agent_api_default_image_precision": {"fast", "precise"},
    "team_mode": {"off", "server", "client"},
    "export_encode_mode": {"copy", "original"},
    "search_scope_mode": {"all", "selected"},
    "dialogue_search_scope_mode": {"all", "selected"},
    "search_results_view_mode": {"table", "grid"},
    "search_result_grouping_sensitivity": {"loose", "standard", "strict"},
    "theme": {"dark", "light"},
    "language": {"zh", "en"},
    "close_window_action": {"exit", "tray"},
    "subtitle_sample_strategy": {"timeline", "vad"},
    "inference_ep": {"auto", "cuda", "dml", "cpu"},
}

PATH_KEYS = {
    "meta_file",
    "vector_dir",
    "index_dir",
    "cross_index_file",
    "cross_vector_file",
    "cross_chunk_index_file",
    "cross_chunk_vector_file",
}

DERIVED_DATA_PATH_KEYS = {
    "data_dir",
    "global_dir",
    "remote_dir",
    "preview_cache_dir",
    "mobile_upload_dir",
    "remote_build_cache_dir",
    "link_cache_dir",
    "downloads_dir",
    "remote_build_report_file",
}

OBSOLETE_CHUNK_CONFIG_KEYS = (
    "chunk_split_confirm_frames",
    "chunk_similarity_mode",
    "chunk_segmentation_strategy",
    "chunk_merge_adjacent_threshold",
    "chunk_delta_ema_alpha",
    "chunk_delta_high_threshold",
    "chunk_delta_low_threshold",
    "chunk_delta_rise_frames",
    "chunk_delta_stable_frames",
)

LEGACY_DEFAULT_CONFIG = {
    **DEFAULT_CONFIG,
    **build_data_storage_paths(LEGACY_INSTALL_DIR),
}

def get_app_version():
    return str(get_app_meta().get("version", "1.0.0"))


def _ensure_parent_dir(path):
    parent = os.path.dirname(path)
    if parent and not os.path.exists(parent):
        os.makedirs(parent, exist_ok=True)


def _load_json(path):
    with open(path, "r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def _normalize_path_value(value, base_dir):
    if not isinstance(value, str) or not value.strip():
        return value
    normalized = value.strip().replace("/", os.sep)
    if os.path.isabs(normalized):
        return os.path.normpath(normalized)
    return os.path.normpath(os.path.join(base_dir, normalized))


def _apply_default_values(config):
    for key, value in DEFAULT_CONFIG.items():
        config.setdefault(key, value)
    return config


def _normalize_data_root(config, config_base_dir):
    normalized = dict(config)
    normalized["data_root"] = _normalize_path_value(normalized.get("data_root", DEFAULT_CONFIG["data_root"]), config_base_dir)
    return normalized


def _normalize_storage_paths(config, config_base_dir):
    normalized = dict(config)
    for key in PATH_KEYS:
        normalized[key] = _normalize_path_value(normalized.get(key, DEFAULT_CONFIG[key]), config_base_dir)
    return normalized


def _derived_storage_paths_from_layout(storage_paths: dict) -> dict:
    """Paths under ``<data_root>/data/`` derived from ``meta_file`` (same layout as ``get_data_storage_paths``).

    Keeps preview/mobile/link caches aligned with the active data tree when ``data_root`` changes
    (e.g. data-root migration) so config does not retain a stale ``preview_cache_dir``.
    """
    data_dir = os.path.dirname(storage_paths["meta_file"])
    return {
        "data_dir": data_dir,
        "global_dir": os.path.join(data_dir, "global"),
        "remote_dir": os.path.join(data_dir, "remote"),
        "preview_cache_dir": os.path.join(data_dir, "cache"),
        "mobile_upload_dir": os.path.join(data_dir, "mobile_uploads"),
        "remote_build_cache_dir": os.path.join(data_dir, "remote_build_cache"),
        "link_cache_dir": os.path.join(data_dir, "link_cache"),
        "downloads_dir": os.path.join(data_dir, "downloads"),
        "remote_build_report_file": os.path.join(data_dir, "remote", "build_report.json"),
    }


def _apply_data_root_storage_paths(config):
    normalized = dict(config)
    data_root = str(normalized.get("data_root", "") or "").strip()
    if not data_root:
        return normalized
    storage_paths = build_data_storage_paths(data_root)
    normalized.update(storage_paths)
    normalized.update(_derived_storage_paths_from_layout(storage_paths))
    return normalized


def _infer_data_root_from_storage_paths(config):
    meta_file = str(config.get("meta_file", "") or "").strip()
    if not meta_file:
        return ""
    meta_dir = os.path.dirname(os.path.normpath(meta_file))
    if os.path.basename(meta_dir).lower() != STORAGE_DIR_NAME:
        return ""
    candidate_root = os.path.dirname(meta_dir)
    expected_paths = build_data_storage_paths(candidate_root)
    for key in PATH_KEYS:
        actual = os.path.normpath(str(config.get(key, "") or ""))
        expected = os.path.normpath(expected_paths[key])
        if actual != expected:
            return ""
    return os.path.normpath(candidate_root)


def _sanitize_runtime_resource_paths(config, is_legacy_config=False):
    sanitized = dict(config)

    model_dir = str(sanitized.get("model_dir", "") or "").strip()
    if not model_dir:
        sanitized["model_dir"] = get_default_model_dir()
    elif is_legacy_config and os.path.isabs(model_dir) and not os.path.exists(model_dir):
        sanitized["model_dir"] = get_default_model_dir()

    ffmpeg_path = str(sanitized.get("ffmpeg_path", "") or "").strip()
    if is_legacy_config and ffmpeg_path and os.path.isabs(ffmpeg_path) and not os.path.exists(ffmpeg_path):
        sanitized["ffmpeg_path"] = ""

    return sanitized


def _sanitize_sampling_settings(config):
    sanitized = dict(config)
    for obsolete_key in ("dynamic_fps_reference_duration", "dynamic_fps_min", "dynamic_fps_max"):
        sanitized.pop(obsolete_key, None)

    try:
        fps_value = float(sanitized.get("fps", DEFAULT_CONFIG["fps"]))
        sanitized["fps"] = fps_value if fps_value >= 0.01 else DEFAULT_CONFIG["fps"]
    except (TypeError, ValueError):
        sanitized["fps"] = DEFAULT_CONFIG["fps"]
    sanitized["sampling_fps_mode"] = normalize_sampling_fps_mode(
        sanitized.get("sampling_fps_mode", DEFAULT_CONFIG["sampling_fps_mode"])
    )
    sanitized["sampling_fps_rules"] = normalize_sampling_fps_rules_text(
        sanitized.get("sampling_fps_rules", DEFAULT_CONFIG["sampling_fps_rules"])
    )
    legacy_sampling_rules = "0-10m=2; 10m-60m=1; 60m-=0.5"
    if sanitized["sampling_fps_rules"] == legacy_sampling_rules:
        sanitized["sampling_fps_rules"] = DEFAULT_CONFIG["sampling_fps_rules"]
    return sanitized


def _coerce_bounded_value(raw_value, default_value, minimum, maximum, as_int=False):
    try:
        value = float(raw_value)
    except (TypeError, ValueError):
        value = float(default_value)
    value = min(maximum, max(minimum, value))
    return int(round(value)) if as_int else float(value)


def _coerce_bool(raw_value, default_value):
    if isinstance(raw_value, bool):
        return raw_value
    if raw_value is None:
        return bool(default_value)
    if isinstance(raw_value, str):
        normalized = raw_value.strip().lower()
        if normalized in {"1", "true", "yes", "on"}:
            return True
        if normalized in {"0", "false", "no", "off", ""}:
            return False
        return bool(default_value)
    if isinstance(raw_value, (int, float)):
        return bool(raw_value)
    return bool(raw_value)


def _sanitize_understanding_settings(config):
    sanitized = dict(config)
    raw_understanding = sanitized.get("understanding")
    if not isinstance(raw_understanding, dict):
        raw_understanding = {}

    profiles = raw_understanding.get("profiles")
    if not isinstance(profiles, list) or not profiles:
        profiles = [dict(item) for item in DEFAULT_UNDERSTANDING_CONFIG["profiles"]]

    normalized_profiles = []
    seen_ids = set()
    for item in profiles:
        if not isinstance(item, dict):
            continue
        profile_id = str(item.get("id", "") or "").strip()
        if not profile_id or profile_id in seen_ids:
            continue
        profile_dir = str(item.get("profile_dir", "") or profile_id).strip() or profile_id
        normalized_profiles.append(
            {
                "id": profile_id,
                "display_name": str(item.get("display_name", "") or profile_id).strip() or profile_id,
                "profile_dir": profile_dir,
                "enabled": _coerce_bool(item.get("enabled", True), True),
            }
        )
        seen_ids.add(profile_id)

    if not normalized_profiles:
        normalized_profiles = [dict(item) for item in DEFAULT_UNDERSTANDING_CONFIG["profiles"]]

    active_profile = str(raw_understanding.get("active_profile", "") or "").strip()
    if not active_profile or not any(item["id"] == active_profile for item in normalized_profiles):
        active_profile = normalized_profiles[0]["id"]

    raw_remote_vlm = raw_understanding.get("remote_vlm")
    if not isinstance(raw_remote_vlm, dict):
        raw_remote_vlm = {}
    from src.services.understanding_resource_service import finalize_remote_vlm_settings

    remote_vlm = finalize_remote_vlm_settings(raw_remote_vlm)
    from src.services.llm_settings import finalize_remote_llm_settings

    raw_remote_llm = raw_understanding.get("remote_llm")
    remote_llm = finalize_remote_llm_settings(raw_remote_llm if isinstance(raw_remote_llm, dict) else {})
    from src.services.asr_settings import finalize_remote_asr_settings

    raw_remote_asr = raw_understanding.get("remote_asr")
    remote_asr = finalize_remote_asr_settings(raw_remote_asr if isinstance(raw_remote_asr, dict) else {})

    sanitized["understanding"] = {
        "active_profile": active_profile,
        "profiles": normalized_profiles,
        "remote_vlm": remote_vlm,
        "remote_llm": remote_llm,
        "remote_asr": remote_asr,
    }
    return sanitized


def _sanitize_chunk_settings(config):
    """Drop retired chunk keys from config.json."""
    sanitized = dict(config)
    changed = False

    for key in OBSOLETE_CHUNK_CONFIG_KEYS:
        if key in sanitized:
            sanitized.pop(key, None)
            changed = True

    return sanitized, changed


def _sanitize_general_settings(config):
    sanitized = dict(config)

    for key, (minimum, maximum) in CONFIG_BOUNDS.items():
        sanitized[key] = _coerce_bounded_value(
            sanitized.get(key, DEFAULT_CONFIG[key]),
            DEFAULT_CONFIG[key],
            minimum,
            maximum,
            as_int=key in CONFIG_INT_KEYS,
        )

    # Legacy default (20) cannot fill multiple 20-item pages; bump once for pagination UX.
    if int(sanitized.get("search_top_k", DEFAULT_CONFIG["search_top_k"])) == 20:
        sanitized["search_top_k"] = DEFAULT_CONFIG["search_top_k"]

    # The first score control used one 20% floor for every mode. Split that into
    # the per-mode defaults when none of the three has been changed yet.
    score_keys = (
        "search_min_score_image",
        "search_min_score_text",
        "search_min_score_compose",
    )
    if all(abs(float(sanitized.get(key, 0.2)) - 0.2) < 1e-6 for key in score_keys):
        for key in score_keys:
            sanitized[key] = DEFAULT_CONFIG[key]
    sanitized.pop("search_min_score", None)
    sanitized.pop("search_min_score_video_discovery", None)
    sanitized.pop("search_min_score_precise", None)
    sanitized.pop("search_min_score_relative", None)

    for key, allowed_values in CONFIG_ENUMS.items():
        value = str(sanitized.get(key, DEFAULT_CONFIG[key]) or "").strip().lower()
        sanitized[key] = value if value in allowed_values else DEFAULT_CONFIG[key]

    # Team role is session-only; never restore server/client across restarts.
    sanitized["team_mode"] = "off"

    # Removed setting: strip from older config.json on load/save.
    sanitized.pop("ffmpeg_hwaccel", None)
    sanitized.pop("remote_max_frames", None)
    sanitized.pop("vector_search_backend", None)

    sanitized["prefer_gpu"] = _coerce_bool(
        sanitized.get("prefer_gpu", DEFAULT_CONFIG["prefer_gpu"]),
        DEFAULT_CONFIG["prefer_gpu"],
    )
    sanitized["lance_ann_enabled"] = _coerce_bool(
        sanitized.get("lance_ann_enabled", DEFAULT_CONFIG["lance_ann_enabled"]),
        DEFAULT_CONFIG["lance_ann_enabled"],
    )
    sanitized["text_search_enhance_enabled"] = _coerce_bool(
        sanitized.get(
            "text_search_enhance_enabled",
            DEFAULT_CONFIG["text_search_enhance_enabled"],
        ),
        DEFAULT_CONFIG["text_search_enhance_enabled"],
    )
    sanitized["search_result_grouping_enabled"] = _coerce_bool(
        sanitized.get(
            "search_result_grouping_enabled",
            DEFAULT_CONFIG["search_result_grouping_enabled"],
        ),
        DEFAULT_CONFIG["search_result_grouping_enabled"],
    )
    sanitized["search_skip_edges_enabled"] = _coerce_bool(
        sanitized.get(
            "search_skip_edges_enabled",
            DEFAULT_CONFIG["search_skip_edges_enabled"],
        ),
        DEFAULT_CONFIG["search_skip_edges_enabled"],
    )
    ranges_text = normalize_search_skip_ranges_text(
        sanitized.get("search_skip_ranges", DEFAULT_CONFIG["search_skip_ranges"])
    )
    if not ranges_text and sanitized["search_skip_edges_enabled"]:
        ranges_text = migrate_legacy_skip_edges_to_ranges(
            sanitized.get("search_skip_intro_sec", 0),
            sanitized.get("search_skip_outro_sec", 0),
        )
    valid, _detail = validate_search_skip_ranges(ranges_text)
    if not valid:
        logger.warning("Ignoring invalid search_skip_ranges: %s", ranges_text)
        ranges_text = ""
    sanitized["search_skip_ranges"] = ranges_text
    sanitized["search_skip_edges_enabled"] = bool(try_parse_search_skip_ranges(ranges_text))
    sanitized["experimental_hw_decode"] = _coerce_bool(
        sanitized.get("experimental_hw_decode", DEFAULT_CONFIG["experimental_hw_decode"]),
        DEFAULT_CONFIG["experimental_hw_decode"],
    )
    sanitized["gpu_probe_unknown_keep_gpu"] = _coerce_bool(
        sanitized.get("gpu_probe_unknown_keep_gpu", DEFAULT_CONFIG["gpu_probe_unknown_keep_gpu"]),
        DEFAULT_CONFIG["gpu_probe_unknown_keep_gpu"],
    )
    sanitized["auto_cleanup_missing_files"] = _coerce_bool(
        sanitized.get("auto_cleanup_missing_files", DEFAULT_CONFIG["auto_cleanup_missing_files"]),
        DEFAULT_CONFIG["auto_cleanup_missing_files"],
    )
    sanitized["export_video_silent"] = _coerce_bool(
        sanitized.get("export_video_silent", DEFAULT_CONFIG["export_video_silent"]),
        DEFAULT_CONFIG["export_video_silent"],
    )
    for obsolete_download_key in (
        "download_default_dir",
        "download_cookie_file",
        "download_cookie_mode",
        "download_cookie_browser",
        "download_mode",
        "download_target_library",
        "download_auto_index",
        "download_quality",
    ):
        sanitized.pop(obsolete_download_key, None)
    export_mode = str(sanitized.get("export_encode_mode", DEFAULT_CONFIG["export_encode_mode"]) or "").strip().lower()
    if export_mode not in CONFIG_ENUMS["export_encode_mode"]:
        export_mode = DEFAULT_CONFIG["export_encode_mode"]
    sanitized["export_encode_mode"] = export_mode
    sanitized["show_debug_test_buttons"] = _coerce_bool(
        sanitized.get("show_debug_test_buttons", DEFAULT_CONFIG["show_debug_test_buttons"]),
        DEFAULT_CONFIG["show_debug_test_buttons"],
    )
    sanitized["free_notice_seen"] = _coerce_bool(
        sanitized.get("free_notice_seen", DEFAULT_CONFIG["free_notice_seen"]),
        DEFAULT_CONFIG["free_notice_seen"],
    )
    sanitized["search_query_collapsed"] = _coerce_bool(
        sanitized.get("search_query_collapsed", DEFAULT_CONFIG["search_query_collapsed"]),
        DEFAULT_CONFIG["search_query_collapsed"],
    )
    sanitized["search_preview_collapsed"] = _coerce_bool(
        sanitized.get("search_preview_collapsed", DEFAULT_CONFIG["search_preview_collapsed"]),
        DEFAULT_CONFIG["search_preview_collapsed"],
    )
    sanitized["team_server_url"] = str(sanitized.get("team_server_url", "") or "").strip()
    sanitized["export_last_dir"] = str(sanitized.get("export_last_dir", "") or "").strip()
    sanitized["search_video_discovery_enabled"] = _coerce_bool(
        sanitized.get(
            "search_video_discovery_enabled",
            DEFAULT_CONFIG["search_video_discovery_enabled"],
        ),
        DEFAULT_CONFIG["search_video_discovery_enabled"],
    )
    raw_scope_paths = sanitized.get("search_scope_library_paths", DEFAULT_CONFIG["search_scope_library_paths"])
    if not isinstance(raw_scope_paths, list):
        raw_scope_paths = DEFAULT_CONFIG["search_scope_library_paths"]
    sanitized["search_scope_library_paths"] = [
        str(item or "").strip() for item in raw_scope_paths if str(item or "").strip()
    ]
    from src.services.cloud_vl_profile import sync_cloud_vl_profile

    return sync_cloud_vl_profile(sanitized)


def _should_migrate_to_user_data(config):
    for key in PATH_KEYS:
        value = os.path.normpath(str(config.get(key, "") or ""))
        if value == os.path.normpath(LEGACY_DEFAULT_CONFIG[key]):
            return True
    return False


def _apply_legacy_storage_path_defaults(config):
    migrated = dict(config)
    for key in PATH_KEYS:
        if os.path.normpath(str(migrated.get(key, "") or "")) == os.path.normpath(LEGACY_DEFAULT_CONFIG[key]):
            migrated[key] = DEFAULT_CONFIG[key]
    migrated["data_root"] = DEFAULT_CONFIG["data_root"]
    return migrated


def _migrate_legacy_storage_if_needed(config):
    """Rewrite oldest install-relative data/ paths to the user profile. Install-dir data/ is not copied."""
    migrated = dict(config)
    if not _should_migrate_to_user_data(migrated):
        return migrated

    logger.info(
        "Rewriting legacy install-relative storage paths to user profile %s (install-dir data/ is not migrated)",
        DATA_DIR,
    )
    return _apply_legacy_storage_path_defaults(migrated)


def _test_mode_enabled() -> bool:
    return str(os.environ.get("VIDEOSEEK_TEST_MODE", "") or "").strip().lower() in {"1", "true", "yes"}


def _isolated_test_config_file() -> str:
    """Temp config used when a test would otherwise read or write the developer config."""
    global _ISOLATED_TEST_CONFIG_FILE
    if not _ISOLATED_TEST_CONFIG_FILE:
        folder = tempfile.mkdtemp(prefix="videoseek-test-config-")
        _ISOLATED_TEST_CONFIG_FILE = os.path.join(folder, "config.json")
    return _ISOLATED_TEST_CONFIG_FILE


def _keep_tests_off_user_config(path: str) -> str:
    """A stubbed os.path.exists must not make load_config rewrite the real config.json."""
    if not _test_mode_enabled():
        return path
    if os.path.normpath(str(path or "")) == os.path.normpath(_USER_CONFIG_FILE):
        return _isolated_test_config_file()
    return path


def _config_file_override():
    """Optional config path for tests. Empty means the normal user config file."""
    raw = os.environ.get("VIDEOSEEK_CONFIG_PATH", "").strip()
    if not raw:
        return ""
    return os.path.normpath(os.path.expanduser(raw))


def _active_config_file():
    return _keep_tests_off_user_config(_config_file_override() or CONFIG_FILE)


def _resolve_config_path():
    override = _config_file_override()
    if override:
        return _keep_tests_off_user_config(override)
    if os.path.exists(CONFIG_FILE):
        return _keep_tests_off_user_config(CONFIG_FILE)
    legacy_data_dir = os.path.join(LEGACY_INSTALL_DIR, STORAGE_DIR_NAME)
    if os.path.exists(LEGACY_CONFIG_FILE) and _storage_dir_has_user_files(legacy_data_dir):
        return _keep_tests_off_user_config(LEGACY_CONFIG_FILE)
    return _keep_tests_off_user_config(CONFIG_FILE)


def load_config():
    config_path = _resolve_config_path()
    if os.path.exists(config_path):
        raw_config = _load_json(config_path)
        from src.services.team_paths import normalize_team_mode

        # Wipe legacy persisted server/client so startup never auto-enables team mode.
        had_persisted_team_role = normalize_team_mode(raw_config.get("team_mode", "off")) in {
            "server",
            "client",
        }
        should_persist_new_defaults = any(key not in raw_config for key in DEFAULT_CONFIG)
        has_explicit_data_root = bool(str(raw_config.get("data_root", "") or "").strip())
        has_explicit_storage_paths = any(key in raw_config for key in PATH_KEYS)
        if has_explicit_storage_paths and not has_explicit_data_root:
            staged = dict(raw_config)
            staged["data_root"] = ""
            staged = _normalize_storage_paths(staged, os.path.dirname(config_path))
            inferred_data_root = _infer_data_root_from_storage_paths(staged)
            if inferred_data_root:
                staged["data_root"] = inferred_data_root
                staged = _apply_data_root_storage_paths(staged)
            else:
                staged["data_root"] = os.path.dirname(config_path)
                staged = _apply_data_root_storage_paths(staged)
            for key in (*PATH_KEYS, "data_root"):
                raw_config[key] = staged[key]
        config = _apply_default_values(raw_config)
        if has_explicit_data_root:
            config = _normalize_data_root(config, os.path.dirname(config_path))
            config = _apply_data_root_storage_paths(config)
        elif has_explicit_storage_paths:
            config["data_root"] = ""
            config = _normalize_storage_paths(config, os.path.dirname(config_path))
            inferred_data_root = _infer_data_root_from_storage_paths(config)
            if inferred_data_root:
                config["data_root"] = inferred_data_root
                config = _apply_data_root_storage_paths(config)
        else:
            config["data_root"] = os.path.dirname(config_path)
            config = _apply_data_root_storage_paths(config)
        config = _sanitize_runtime_resource_paths(
            config,
            is_legacy_config=os.path.normpath(config_path) == os.path.normpath(LEGACY_CONFIG_FILE),
        )
        config = _sanitize_sampling_settings(config)
        config = _sanitize_understanding_settings(config)
        config, chunk_migrated = _sanitize_chunk_settings(config)
        config = _sanitize_general_settings(config)
        config = _migrate_legacy_storage_if_needed(config)
        if (
            should_persist_new_defaults
            or chunk_migrated
            or had_persisted_team_role
            or os.path.normpath(config_path) != os.path.normpath(_active_config_file())
        ):
            save_config(config)
        return config

    logger.info("Config file %s not found, using default values", config_path)
    config = DEFAULT_CONFIG.copy()
    config["data_root"] = os.path.dirname(_active_config_file())
    config = _apply_data_root_storage_paths(config)
    config = _migrate_legacy_storage_if_needed(config)
    save_config(config)
    return config


def save_config(config):
    raw_config = dict(config)
    has_explicit_data_root = bool(str(raw_config.get("data_root", "") or "").strip())
    has_explicit_storage_paths = any(key in raw_config for key in PATH_KEYS)
    config = _sanitize_understanding_settings(_sanitize_sampling_settings(_apply_default_values(raw_config)))
    config, _chunk_migrated = _sanitize_chunk_settings(config)
    config_base_dir = os.path.dirname(_active_config_file())
    if has_explicit_data_root:
        config = _normalize_data_root(config, config_base_dir)
        config = _apply_data_root_storage_paths(config)
    elif has_explicit_storage_paths:
        config["data_root"] = ""
        config = _normalize_storage_paths(config, config_base_dir)
        inferred_data_root = _infer_data_root_from_storage_paths(config)
        if inferred_data_root:
            config["data_root"] = inferred_data_root
            config = _apply_data_root_storage_paths(config)
    else:
        config["data_root"] = config_base_dir
        config = _apply_data_root_storage_paths(config)
    config = _sanitize_general_settings(config)
    target = _active_config_file()
    _ensure_parent_dir(target)
    _write_config_file(target, config)


def _write_config_file(target, config):
    """Write config JSON via a temp file so a crash cannot truncate config.json."""
    from src.storage.meta_io import commit_temp_file

    folder = os.path.dirname(os.path.abspath(target)) or "."
    fd, temp_path = tempfile.mkstemp(prefix=".tmp_config_", suffix=".json", dir=folder)
    os.close(fd)
    try:
        with open(temp_path, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(config, handle, indent=4, ensure_ascii=False)
            handle.flush()
            try:
                os.fsync(handle.fileno())
            except OSError:
                pass
        with _CONFIG_WRITE_LOCK:
            commit_temp_file(temp_path, target)
        temp_path = ""
    finally:
        if temp_path and os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except OSError:
                pass


def get_configured_data_root(config=None):
    normalized = dict(config or load_config())
    data_root = str(normalized.get("data_root", "") or "").strip()
    if data_root:
        return os.path.normpath(data_root)

    inferred_data_root = _infer_data_root_from_storage_paths(normalized)
    if inferred_data_root:
        return inferred_data_root

    meta_file = str(normalized.get("meta_file", "") or "").strip()
    if meta_file:
        meta_dir = os.path.dirname(os.path.normpath(meta_file))
        if os.path.basename(meta_dir).lower() == STORAGE_DIR_NAME:
            return os.path.normpath(os.path.dirname(meta_dir))
    return os.path.normpath(APP_DATA_DIR)


def get_data_storage_paths(config=None):
    data_root = get_configured_data_root(config)
    storage_paths = build_data_storage_paths(data_root)
    storage_paths.update(_derived_storage_paths_from_layout(storage_paths))
    return storage_paths


def pop_migration_notice():
    """No notice: install-dir data is rewritten in config and is not moved."""
    return None


def should_report_startup_migration_summary(result):
    if not isinstance(result, dict):
        return False
    if bool(result.get("search_index_upgraded")):
        return True
    if int(result.get("lance_videos_imported", 0) or 0) > 0:
        return True
    if int(result.get("lance_legacy_removed", 0) or 0) > 0:
        return True
    if int(result.get("lance_videos_failed", 0) or 0) > 0:
        return True
    if int(result.get("migrated_video_ids", 0) or 0) > 0:
        return True
    if int(result.get("failed_video_ids", 0) or 0) > 0:
        return True
    if bool(result.get("pending_legacy")):
        return True
    if not bool(result.get("migrated")):
        return False
    schema_keys = (
        "migrated_local_asset_files",
        "migrated_local_payloads",
        "migrated_global_payloads",
        "migrated_remote_payloads",
    )
    return any(int(result.get(key, 0) or 0) > 0 for key in schema_keys) or bool(str(result.get("backup_dir", "") or "").strip())


def set_startup_migration_summary(result):
    global _LAST_STARTUP_MIGRATION_SUMMARY
    with _CONFIG_WRITE_LOCK:
        if not should_report_startup_migration_summary(result):
            _LAST_STARTUP_MIGRATION_SUMMARY = None
            return
        _LAST_STARTUP_MIGRATION_SUMMARY = dict(result)


def pop_startup_migration_summary():
    global _LAST_STARTUP_MIGRATION_SUMMARY
    with _CONFIG_WRITE_LOCK:
        summary = _LAST_STARTUP_MIGRATION_SUMMARY
        _LAST_STARTUP_MIGRATION_SUMMARY = None
        return summary
