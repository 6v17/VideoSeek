"""Compatibility facade — prefer ``src.infra`` / ``src.media`` / ``src.storage`` modules."""

from __future__ import annotations

import gc
import os
import subprocess
import sys
import time

from src.app.logging_utils import get_logger
from src.infra.ffmpeg_paths import (
    get_configured_ffmpeg_target_path as get_configured_ffmpeg_target_path,
    get_default_ffmpeg_path as get_default_ffmpeg_path,
    get_ffmpeg_path as get_ffmpeg_path,
    get_ffmpeg_status_text as get_ffmpeg_status_text,
    get_ffprobe_path as get_ffprobe_path,
    has_ffmpeg as has_ffmpeg,
    resolve_ffmpeg_path_info as resolve_ffmpeg_path_info,
    sync_ffmpeg_path_to_config as sync_ffmpeg_path_to_config,
)
from src.infra.model_paths import (
    ensure_model_files as ensure_model_files,
    get_configured_model_dir as get_configured_model_dir,
    get_missing_model_files as get_missing_model_files,
    get_model_path as get_model_path,
    resolve_model_dir_info as resolve_model_dir_info,
    sync_model_dir_to_config as sync_model_dir_to_config,
)
from src.infra.paths import (
    ensure_folder_exists as ensure_folder_exists,
    get_app_data_dir as get_app_data_dir,
    get_app_install_dir as get_app_install_dir,
    get_default_model_dir as get_default_model_dir,
    get_resource_path as get_resource_path,
    resolve_resource_path as resolve_resource_path,
)
from src.media.sampling_fps import (
    ensure_sampling_fps_rules_open_tail as ensure_sampling_fps_rules_open_tail,
    normalize_sampling_fps_mode as normalize_sampling_fps_mode,
    normalize_sampling_fps_rules_text as normalize_sampling_fps_rules_text,
    parse_sampling_fps_rules as parse_sampling_fps_rules,
    resolve_sampling_fps as resolve_sampling_fps,
    validate_sampling_fps_rules as validate_sampling_fps_rules,
    validate_sampling_fps_rules_full_coverage as validate_sampling_fps_rules_full_coverage,
    uniform_sampling_fps as uniform_sampling_fps,
)
from src.storage.meta_io import load_meta as load_meta, save_meta as save_meta
from src.storage.video_identity import (
    canonicalize_library_path as canonicalize_library_path,
    canonicalize_library_rel_path as canonicalize_library_rel_path,
    get_legacy_video_hash as get_legacy_video_hash,
    get_video_hash as get_video_hash,
)

logger = get_logger("utils")

# Clip encode mode labels — keep as plain constants so UI imports do not load OpenCV.
EXPORT_ENCODE_MODE_ORIGINAL = "original"
EXPORT_ENCODE_MODE_COPY = "copy"

# Heavy OpenCV / FFmpeg clip helpers — load on first attribute access so UI import
# does not pay cv2 cost before the main window appears.
_LAZY_MEDIA_EXPORT = {
    "build_export_original_clip_command",
    "build_preview_cache_path",
    "build_seekable_preview_proxy_path",
    "create_preview_clip",
    "ensure_seekable_preview_proxy",
    "estimate_export_copy_duration_sec",
    "export_original_clip",
    "normalize_export_encode_mode",
    "resolve_export_clip_window",
    "start_export_original_clip_process",
}
_LAZY_MEDIA_PROBE = {
    "get_video_duration_seconds",
    "get_video_stream_info",
    "has_readable_video_stream",
}
_LAZY_MEDIA_THUMB = {"get_single_thumbnail"}


def __getattr__(name: str):
    if name in _LAZY_MEDIA_EXPORT:
        from src.media import export_clip as _export_clip

        value = getattr(_export_clip, name)
        globals()[name] = value
        return value
    if name in _LAZY_MEDIA_PROBE:
        from src.media import probe as _probe

        value = getattr(_probe, name)
        globals()[name] = value
        return value
    if name in _LAZY_MEDIA_THUMB:
        from src.media.thumbnail import get_single_thumbnail as _get_single_thumbnail

        globals()["get_single_thumbnail"] = _get_single_thumbnail
        return _get_single_thumbnail
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__():
    return sorted(
        set(globals())
        | _LAZY_MEDIA_EXPORT
        | _LAZY_MEDIA_PROBE
        | _LAZY_MEDIA_THUMB
    )


def format_timecode_seconds(seconds) -> str:
    """MM:SS, or H:MM:SS when one hour or more (integer seconds, floor)."""
    total = max(0, int(float(seconds)))
    h = total // 3600
    m = (total % 3600) // 60
    s = total % 60
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def format_timecode_range(start_sec, end_sec, *, min_range_sec: float = 0.2) -> str:
    """Format one timecode or a start–end range for display."""
    start_text = format_timecode_seconds(start_sec)
    end_text = format_timecode_seconds(end_sec)
    if abs(float(end_sec) - float(start_sec)) < float(min_range_sec):
        return start_text
    return f"{start_text}–{end_text}"


def measure_time(message=""):
    def decorator(func):
        def wrapper(*args, **kwargs):
            started = time.time()
            result = func(*args, **kwargs)
            logger.info("%s %s took %.2fs", message, func.__name__, time.time() - started)
            return result

        return wrapper

    return decorator


def free_memory():
    gc.collect()
    logger.debug("Memory cleanup completed")


def libx264_param():
    # Retained intentionally until ffmpeg codec selection is fully inlined.
    return "libx264"


def is_windows_admin() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception as _swallowed:
        from src.app.logging_utils import note_swallowed
        note_swallowed(_swallowed, 'src/utils.py:163')
        return False


def open_in_explorer(video_path):
    path = os.fspath(video_path)
    if not str(path or "").strip():
        logger.warning("File does not exist: %s", video_path)
        return False
    if not os.path.exists(path):
        logger.warning("File does not exist: %s", video_path)
        return False

    path = os.path.normpath(os.path.abspath(path))

    if sys.platform == "win32":
        try:
            subprocess.run(["explorer", "/select,", path], check=False)
        except Exception as exc:
            logger.warning("Windows locate failed: %s", exc)
            os.startfile(os.path.dirname(path))
    elif sys.platform == "darwin":
        subprocess.run(["open", "-R", path], check=False)
    else:
        subprocess.run(["xdg-open", os.path.dirname(path)], check=False)
    return True


def open_folder_in_explorer(folder_path):
    if not os.path.exists(folder_path):
        logger.warning("Folder does not exist: %s", folder_path)
        return

    path = os.path.normpath(os.path.abspath(folder_path))

    if sys.platform == "win32":
        try:
            os.startfile(path)
        except OSError as exc:
            logger.warning("Windows folder open failed: %s", exc)
    elif sys.platform == "darwin":
        subprocess.run(["open", path], check=False)
    else:
        subprocess.run(["xdg-open", path], check=False)
