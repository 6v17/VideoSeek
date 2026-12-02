"""Preview / export clip ffmpeg command builders and runners."""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import threading
import time
import uuid

from src.infra.ffmpeg_paths import get_ffmpeg_path
from src.infra.paths import ensure_folder_exists, get_app_data_dir
from src.media.probe import get_video_duration_seconds

EXPORT_ENCODE_MODE_ORIGINAL = "original"
EXPORT_ENCODE_MODE_COPY = "copy"
_EXPORT_ENCODE_MODES = {EXPORT_ENCODE_MODE_ORIGINAL, EXPORT_ENCODE_MODE_COPY}
# Reject empty or truncated encodes. A real fallback clip is tens of kilobytes.
_PREVIEW_CLIP_MIN_BYTES = 1024


def _path_exists(path) -> bool:
    """Local alias so tests can stub export paths without replacing os.path.exists."""
    return os.path.exists(path)


def create_preview_clip(input_path, start_sec, output_path, duration_sec=None):
    from src.app.config import load_config

    output_path = os.fspath(output_path)
    if preview_clip_cache_is_ready(output_path):
        return subprocess.CompletedProcess(args=[], returncode=0)

    ffmpeg = get_ffmpeg_path()
    config = load_config()
    preview_seconds = float(config.get("preview_seconds", 6))
    preview_width = config.get("preview_width", 640)
    preview_height = config.get("preview_height", 360)
    encode = _preview_encode_settings(config)

    input_path = os.fspath(input_path)
    start_sec = max(0.0, float(start_sec))
    clip_duration = preview_seconds if duration_sec is None else max(0.1, float(duration_sec))

    fast_seek = max(0.0, start_sec - 1.0)
    precise_seek = start_sec - fast_seek

    cmd = [
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-ss",
        f"{fast_seek:.3f}",
        "-i",
        input_path,
        "-ss",
        f"{precise_seek:.3f}",
        "-t",
        f"{clip_duration:.3f}",
        "-s",
        f"{preview_width}x{preview_height}",
        "-c:v",
        "libx264",
        "-preset",
        encode["preset"],
        "-tune",
        encode["tune"],
        "-crf",
        encode["crf"],
        "-c:a",
        "aac",
        "-b:a",
        encode["audio_bitrate"],
        "-movflags",
        "+faststart",
    ]
    # ffmpeg picks the muxer from the suffix. ".part" is not a format it knows.
    tmp_path = f"{output_path}.{uuid.uuid4().hex}.part.mp4"
    cmd.append(tmp_path)

    startupinfo = None
    if sys.platform == "win32":
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startupinfo.wShowWindow = 0

    try:
        result = subprocess.run(cmd, startupinfo=startupinfo, capture_output=True)
    except Exception:
        _remove_quiet(tmp_path)
        raise
    if result.returncode != 0 or not preview_clip_cache_is_ready(tmp_path):
        _remove_quiet(tmp_path)
        if result.returncode == 0:
            return subprocess.CompletedProcess(args=cmd, returncode=1)
        return result
    try:
        os.replace(tmp_path, output_path)
    except OSError:
        _remove_quiet(tmp_path)
        return subprocess.CompletedProcess(args=cmd, returncode=1)
    return result


def _resolve_base_clip_window(
    video_path,
    start_sec,
    end_sec=None,
    *,
    config=None,
    skip_duration_probe: bool = False,
):
    """Centered preview window or explicit [start_sec, end_sec] — no export padding."""
    from src.app.config import load_config

    cfg = config or load_config()
    start_sec = float(start_sec)
    # Team play_url: remote ffprobe/OpenCV on the UI thread can stall for seconds.
    video_duration = None if skip_duration_probe else get_video_duration_seconds(video_path)
    if video_duration is not None:
        video_duration = max(0.0, float(video_duration))

    if end_sec is not None and float(end_sec) > start_sec + 1e-3:
        clip_start = max(0.0, start_sec)
        clip_end = float(end_sec)
        if video_duration is not None:
            clip_end = min(clip_end, video_duration)
        clip_duration = max(0.1, clip_end - clip_start)
        return clip_start, clip_duration

    preview_seconds = float(cfg.get("preview_seconds", 6))
    clip_duration = max(0.1, preview_seconds)
    half = clip_duration / 2.0
    center = max(0.0, start_sec)
    if video_duration is not None:
        center = min(center, video_duration)

    clip_start = center - half
    clip_end = center + half
    if clip_start < 0.0:
        clip_end -= clip_start
        clip_start = 0.0
    if video_duration is not None and clip_end > video_duration:
        shift = clip_end - video_duration
        clip_start = max(0.0, clip_start - shift)
        clip_end = video_duration
    clip_duration = max(0.1, clip_end - clip_start)
    return clip_start, clip_duration


resolve_base_clip_window = _resolve_base_clip_window


def estimate_export_copy_duration_sec(config=None, *, explicit_range_sec=None) -> float:
    """Approximate clip length shown in the fast-export dialog."""
    from src.app.config import load_config

    cfg = config or load_config()
    margin = float(cfg.get("export_copy_margin_sec", 2.0))
    extra = float(cfg.get("export_copy_extra_sec", 4))
    if explicit_range_sec is not None:
        return max(0.1, float(explicit_range_sec) + margin * 2.0)
    preview_seconds = float(cfg.get("preview_seconds", 6))
    return max(0.1, preview_seconds + extra)


def resolve_export_clip_window(
    video_path,
    start_sec,
    end_sec=None,
    *,
    encode_mode=None,
    config=None,
):
    """Export window; fast (copy) mode adds padding to reduce keyframe cut misses."""
    from src.app.config import load_config

    cfg = config or load_config()
    clip_start, clip_duration = _resolve_base_clip_window(
        video_path,
        start_sec,
        end_sec=end_sec,
        config=cfg,
    )
    if normalize_export_encode_mode(encode_mode) != EXPORT_ENCODE_MODE_COPY:
        return clip_start, clip_duration

    margin = float(cfg.get("export_copy_margin_sec", 2.0))
    extra = float(cfg.get("export_copy_extra_sec", 4))
    has_explicit_range = end_sec is not None and float(end_sec) > float(start_sec) + 1e-3
    pad = margin if has_explicit_range else extra / 2.0

    video_duration = get_video_duration_seconds(video_path)
    if video_duration is not None:
        video_duration = max(0.0, float(video_duration))

    clip_end = clip_start + clip_duration
    new_start = max(0.0, clip_start - pad)
    new_end = clip_end + pad
    if video_duration is not None:
        new_end = min(new_end, video_duration)
    if video_duration is not None and new_end > video_duration:
        shift = new_end - video_duration
        new_start = max(0.0, new_start - shift)
        new_end = video_duration
    if new_start < 0.0:
        new_end -= new_start
        new_start = 0.0
    if video_duration is not None and new_end > video_duration:
        shift = new_end - video_duration
        new_start = max(0.0, new_start - shift)
        new_end = video_duration
    clip_duration = max(0.1, new_end - new_start)
    return new_start, clip_duration


def normalize_export_encode_mode(mode) -> str:
    normalized = str(mode or "").strip().lower()
    if normalized in {"copy", "stream_copy", "stream-copy"}:
        return EXPORT_ENCODE_MODE_COPY
    return EXPORT_ENCODE_MODE_ORIGINAL


class ExportCancelled(Exception):
    """FFmpeg was killed because the caller asked to stop."""


def export_original_clip(
    input_path,
    start_sec,
    duration_sec,
    output_path,
    *,
    silent=False,
    encode_mode=None,
    should_stop=None,
):
    cmd = build_export_original_clip_command(
        input_path,
        start_sec,
        duration_sec,
        output_path,
        silent=silent,
        encode_mode=encode_mode,
    )
    if should_stop is None:
        return subprocess.run(cmd, startupinfo=_build_hidden_startupinfo(), capture_output=True)
    process = subprocess.Popen(
        cmd,
        startupinfo=_build_hidden_startupinfo(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    stderr_chunks: list[bytes] = []
    stdout_chunks: list[bytes] = []

    def _drain(pipe, chunks: list[bytes]) -> None:
        if pipe is None:
            return
        chunks.append(pipe.read() or b"")

    readers = (
        threading.Thread(target=_drain, args=(process.stderr, stderr_chunks), daemon=True),
        threading.Thread(target=_drain, args=(process.stdout, stdout_chunks), daemon=True),
    )
    for reader in readers:
        reader.start()
    cancelled = False
    try:
        while process.poll() is None:
            if should_stop():
                cancelled = True
                process.kill()
                break
            time.sleep(0.2)
    finally:
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
        for reader in readers:
            reader.join(timeout=2)
    if cancelled:
        raise ExportCancelled()
    stderr = b"".join(stderr_chunks)
    return subprocess.CompletedProcess(cmd, int(process.returncode or 0), b"", stderr)


def start_export_original_clip_process(
    input_path,
    start_sec,
    duration_sec,
    output_path,
    *,
    silent=False,
    encode_mode=None,
):
    cmd = build_export_original_clip_command(
        input_path,
        start_sec,
        duration_sec,
        output_path,
        silent=silent,
        encode_mode=encode_mode,
    )
    return subprocess.Popen(
        cmd,
        startupinfo=_build_hidden_startupinfo(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


def build_export_original_clip_command(
    input_path,
    start_sec,
    duration_sec,
    output_path,
    *,
    silent=False,
    encode_mode=None,
    config=None,
):
    from src.app.config import load_config

    ffmpeg = get_ffmpeg_path()
    cfg = config or load_config()
    encode = _export_encode_settings(cfg)
    # MPEG-PS input -ss is coarse; reuse the seekable MP4 proxy when needed.
    input_path = ensure_seekable_preview_proxy(os.fspath(input_path))
    output_path = os.fspath(output_path)
    start_sec = max(0.0, float(start_sec))
    duration_sec = max(0.1, float(duration_sec))
    silent = bool(silent)
    encode_mode = normalize_export_encode_mode(encode_mode)

    ensure_folder_exists(output_path)
    if _path_exists(output_path):
        try:
            os.remove(output_path)
        except OSError:
            pass

    cmd = [
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-ss",
        f"{start_sec:.3f}",
        "-i",
        input_path,
        "-t",
        f"{duration_sec:.3f}",
        "-map",
        "0:v:0",
    ]
    if encode_mode == EXPORT_ENCODE_MODE_COPY:
        if silent:
            cmd.append("-an")
        else:
            cmd.extend(["-map", "0:a?"])
        cmd.extend(
            [
                "-c",
                "copy",
                "-avoid_negative_ts",
                "make_zero",
                "-movflags",
                "+faststart",
                output_path,
            ]
        )
        return cmd

    cmd.extend(
        [
            "-c:v",
            "libx264",
            "-preset",
            encode["preset"],
            "-crf",
            encode["crf"],
            "-pix_fmt",
            "yuv420p",
        ]
    )
    if silent:
        cmd.extend(["-an", "-movflags", "+faststart", output_path])
    else:
        cmd.extend(
            [
                "-map",
                "0:a?",
                "-c:a",
                "aac",
                "-b:a",
                encode["audio_bitrate"],
                "-movflags",
                "+faststart",
                output_path,
            ]
        )
    return cmd


def _preview_encode_settings(config):
    return {
        "preset": str(config.get("preview_encode_preset", "ultrafast")),
        "tune": str(config.get("preview_encode_tune", "zerolatency")),
        "crf": str(int(config.get("preview_encode_crf", 32))),
        "audio_bitrate": str(config.get("preview_encode_audio_bitrate", "128k")),
    }


def _export_encode_settings(config):
    return {
        "preset": str(config.get("export_encode_preset", "fast")),
        "crf": str(int(config.get("export_encode_crf", 18))),
        "audio_bitrate": str(config.get("export_encode_audio_bitrate", "192k")),
    }


def _build_hidden_startupinfo():
    startupinfo = None
    if sys.platform == "win32":
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startupinfo.wShowWindow = 0
    return startupinfo


def preview_clip_cache_is_ready(output_path: str) -> bool:
    """True when a fallback clip is already encoded and safe to play again."""
    try:
        return os.path.isfile(output_path) and os.path.getsize(output_path) >= _PREVIEW_CLIP_MIN_BYTES
    except OSError:
        return False


def _remove_quiet(path: str) -> None:
    try:
        if path and _path_exists(path):
            os.remove(path)
    except OSError:
        pass


def _preview_source_fingerprint(video_path: str) -> str:
    path = os.fspath(video_path)
    try:
        st = os.stat(path)
    except OSError:
        return path
    return f"{path}|{int(st.st_mtime)}|{int(st.st_size)}"


def _preview_encode_fingerprint(config) -> str:
    encode = _preview_encode_settings(config)
    width = int(config.get("preview_width", 640))
    height = int(config.get("preview_height", 360))
    return (
        f"{width}x{height}|{encode['preset']}|{encode['tune']}|"
        f"{encode['crf']}|{encode['audio_bitrate']}"
    )


def build_preview_cache_path(video_path, start_sec, duration_sec=None):
    """Stable fallback-clip path. Replaced source bytes or encode settings miss the cache."""
    from src.app.config import get_data_storage_paths, load_config

    config = load_config()
    cache_dir = get_data_storage_paths().get("preview_cache_dir", "")
    if not cache_dir:
        cache_dir = os.path.join(get_app_data_dir(), "cache")
    clip_dir = os.path.join(cache_dir, "preview_clips")
    os.makedirs(clip_dir, exist_ok=True)
    if duration_sec is None:
        duration = float(config.get("preview_seconds", 6))
    else:
        duration = max(0.1, float(duration_sec))
    key = "|".join(
        (
            _preview_source_fingerprint(video_path),
            f"{max(0.0, float(start_sec)):.3f}",
            f"{duration:.3f}",
            _preview_encode_fingerprint(config),
        )
    )
    filename = f"preview_{hashlib.sha1(key.encode('utf-8', errors='replace')).hexdigest()[:20]}.mp4"
    return os.path.join(clip_dir, filename)


def build_seekable_preview_proxy_path(video_path: str) -> str:
    """Stable cache path for a full-file seekable remux of MPEG program streams."""
    from src.app.config import get_data_storage_paths

    path = os.fspath(video_path)
    cache_dir = get_data_storage_paths().get("preview_cache_dir", "")
    if not cache_dir:
        cache_dir = os.path.join(get_app_data_dir(), "cache")
    proxy_dir = os.path.join(cache_dir, "seek_proxy")
    os.makedirs(proxy_dir, exist_ok=True)
    try:
        st = os.stat(path)
        fingerprint = f"{path}|{int(st.st_mtime)}|{int(st.st_size)}"
    except OSError:
        fingerprint = path
    digest = hashlib.sha1(fingerprint.encode("utf-8", errors="replace")).hexdigest()[:20]
    return os.path.join(proxy_dir, f"proxy_{digest}.mp4")


def get_seekable_preview_proxy_if_ready(video_path: str) -> str | None:
    """Return a playable path without running ffmpeg, or None if remux is required.

    Fast path for UI callers: mp4 / HTTP / missing file / already-cached mpg proxy
    return immediately. ``None`` means ``ensure_seekable_preview_proxy`` must run
    off the UI thread.
    """
    from src.media.formats import needs_seekable_preview_proxy

    path = os.fspath(video_path)
    if not path or not needs_seekable_preview_proxy(path):
        return path
    lower = path.strip().lower()
    if lower.startswith("http://") or lower.startswith("https://"):
        return path
    if not os.path.isfile(path):
        return path

    proxy_path = build_seekable_preview_proxy_path(path)
    try:
        src_size = int(os.path.getsize(path))
    except OSError:
        return path
    if os.path.isfile(proxy_path):
        try:
            # Copied MP4 is usually within a few percent of the source size.
            if os.path.getsize(proxy_path) >= max(1024, int(src_size * 0.5)):
                return proxy_path
        except OSError:
            pass
    return None


def ensure_seekable_preview_proxy(video_path: str) -> str:
    """Return a seek-friendly local path for preview players.

    ``.mpg`` / ``.mpeg`` often seek tens of seconds early under VLC ``:start-time``.
    Stream-copy once into MP4 (faststart) so subsequent seeks land correctly.
    """
    ready = get_seekable_preview_proxy_if_ready(video_path)
    if ready is not None:
        return ready

    path = os.fspath(video_path)
    proxy_path = build_seekable_preview_proxy_path(path)
    if os.path.isfile(proxy_path):
        try:
            os.remove(proxy_path)
        except OSError:
            pass

    ffmpeg = get_ffmpeg_path()
    if not ffmpeg:
        return path

    cmd = [
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        path,
        "-c",
        "copy",
        "-movflags",
        "+faststart",
        proxy_path,
    ]
    try:
        result = subprocess.run(cmd, startupinfo=_build_hidden_startupinfo(), capture_output=True)
    except Exception:
        return path
    if result.returncode != 0 or not os.path.isfile(proxy_path):
        try:
            if _path_exists(proxy_path):
                os.remove(proxy_path)
        except OSError:
            pass
        return path
    return proxy_path
