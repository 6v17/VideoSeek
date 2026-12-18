import os
import sys

from PySide6.QtCore import QObject, Qt, QTimer, Signal

from src.app.logging_utils import get_logger
from src.utils import get_resource_path

logger = get_logger("vlc_player")


def qt_alive(obj) -> bool:
    """False once Qt has deleted the C++ object behind a Python wrapper."""
    if obj is None:
        return False
    try:
        from shiboken6 import isValid
    except ImportError:
        return True
    try:
        return bool(isValid(obj))
    except Exception as exc:
        from src.app.logging_utils import note_swallowed

        note_swallowed(exc, "ui/playback/vlc_player.py:qt_alive")
        return False


def _log_vlc_warning(action: str, exc: BaseException | None = None) -> None:
    if exc is not None:
        logger.warning("VLC %s failed: %s", action, exc, exc_info=True)
    else:
        logger.warning("VLC %s failed", action)


def _log_vlc_debug(action: str, exc: BaseException | None = None) -> None:
    if exc is not None:
        logger.debug("VLC %s: %s", action, exc, exc_info=True)
    else:
        logger.debug("VLC %s skipped", action)


def _prepare_vlc_runtime():
    vlc_dir = get_resource_path("vlc_lib")
    if not os.path.isdir(vlc_dir):
        return None, None

    plugins_dir = os.path.join(vlc_dir, "plugins")
    os.environ["PATH"] = vlc_dir + os.pathsep + os.environ.get("PATH", "")
    if os.path.isdir(plugins_dir):
        os.environ["VLC_PLUGIN_PATH"] = plugins_dir
    if sys.platform == "win32" and hasattr(os, "add_dll_directory"):
        try:
            os.add_dll_directory(vlc_dir)
        except OSError as exc:
            _log_vlc_debug("add_dll_directory", exc)
    if sys.platform == "win32":
        os.environ["PYTHON_VLC_LIB_PATH"] = os.path.join(vlc_dir, "libvlc.dll")
    else:
        # Bundled Windows DLLs must not override host libvlc discovery.
        os.environ.pop("PYTHON_VLC_LIB_PATH", None)

    try:
        import vlc
    except ImportError:
        return None, None
    return vlc, vlc_dir


def is_http_media_url(video_path: str) -> bool:
    text = str(video_path or "").strip().lower()
    return text.startswith("http://") or text.startswith("https://")


def normalize_http_media_url(video_path: str) -> str:
    """Percent-encode HTTP path segments ([ ] spaces, etc.) without double-encoding."""
    text = str(video_path or "").strip()
    if not is_http_media_url(text):
        return text
    from urllib.parse import quote, unquote, urlsplit, urlunsplit

    parts = urlsplit(text)
    path = "/".join(quote(unquote(seg), safe="") for seg in parts.path.split("/"))
    return urlunsplit((parts.scheme, parts.netloc, path, parts.query, parts.fragment))


# Back-compat alias used inside this module.
_is_http_media_url = is_http_media_url


def _vlc_embed_instance_args():
    # network-caching helps HTTP team play_url. Do not pass --http-caching:
    # modern libvlc removed it and may warn/misbehave.
    args = [
        "--quiet",
        "--no-video-title-show",
        # Recap SRT uses cut-timeline clocks; never auto-attach sidecars to source preview.
        "--no-sub-autodetect-file",
        "--network-caching=800",
    ]
    if sys.platform.startswith("linux"):
        args.append("--no-xlib")
    return args


# Default preview window is 6s. Early clips open from 0 + seek; deep seeks may use :start-time.
_LOCAL_START_TIME_MIN_SEC = 6.0
# Extra room behind a backward reopen so the next few left-arrow steps stay seekable.
_EARLIER_SEEK_SLACK_SEC = 12.0


def _sync_test_mode() -> bool:
    return str(os.environ.get("VIDEOSEEK_TEST_MODE", "") or "").strip() in {"1", "true", "True", "yes"}


def _format_start_time(start_sec: float) -> str:
    """VLC ``:start-time`` text.

    Three decimals match a whole millisecond. A sync sample that falls between
    milliseconds must not be rounded up: 8.341667 would become 8.342 and the
    hardware decoder would miss the keyframe.
    """
    start = max(0.0, float(start_sec or 0.0))
    millis = round(start * 1000.0)
    if abs(start * 1000.0 - millis) <= 0.05:
        return f"{millis / 1000.0:.3f}"
    return f"{start:.6f}".rstrip("0").rstrip(".") or "0.000"


def _open_sec_on_sync(video_path: str, start_sec: float) -> float:
    """Move a local open back to the previous keyframe.

    ``:start-time`` between keyframes makes the hardware decoder show a broken
    picture until the next sync sample. Fragmented MP4 uses the ffmpeg demuxer
    so the clock does not jump, and it still has to open on a sync sample.
    """
    try:
        from src.media.mp4_sync import previous_sync_seconds

        # Cache only. play() fills the index off the UI thread before opening.
        sync = previous_sync_seconds(video_path, start_sec, load=False)
    except Exception as exc:
        _log_vlc_debug("read previous keyframe", exc)
        return start_sec
    if sync is None:
        return start_sec
    return max(0.0, float(sync))


def _sync_open_ms(video_path: str, target_ms: int) -> int:
    """Keyframe at or just before ``target_ms``. Same value when the file has no index."""
    target_ms = max(0, int(target_ms))
    if not video_path or _is_http_media_url(video_path):
        return target_ms
    sync = _open_sec_on_sync(video_path, target_ms / 1000.0)
    return int(round(sync * 1000))


def _is_fragmented_mp4(video_path: str) -> bool:
    try:
        from src.media.mp4_sync import is_fragmented_mp4

        return bool(is_fragmented_mp4(video_path, load=False))
    except Exception as exc:
        _log_vlc_debug("detect fragmented mp4", exc)
        return False


def _http_mp4_url(video_path: str) -> bool:
    """True for a team play URL whose path is an MP4-family file."""
    from urllib.parse import urlsplit

    path = urlsplit(str(video_path or "")).path.lower()
    return path.endswith((".mp4", ".m4v", ".mov"))


def _build_vlc_media_options(video_path: str, start_sec: float) -> list[str]:
    """Media options for preview.

    HTTP avoids ``:start-time`` (slow linear demux). Local deep seeks may use it;
    early positions open from file start and seek — near-zero ``:start-time`` is
    flaky, and same-file reuse must be able to rewind to 0 after a clip ends.
    """
    options: list[str] = []
    if _is_http_media_url(video_path):
        options.append(":network-caching=800")
        # Client playback is this URL, then a seek to the hit. VLC's own MP4
        # demuxer lands between keyframes and the picture stays broken on a
        # long GOP. The ffmpeg demuxer is the one that stays intact locally.
        if _http_mp4_url(video_path):
            options.append(":demux=avformat")
        return options
    # VLC's MP4 demuxer, after a mid-file start on a fragmented file, plays for
    # about seven seconds and then resets the clock near zero. The ffmpeg
    # demuxer keeps the clock. The open time itself still has to be a keyframe;
    # avformat does not walk back to one, and a long GOP then stays broken.
    if _is_fragmented_mp4(video_path):
        options.append(":demux=avformat")
    start = max(0.0, float(start_sec or 0.0))
    if start >= _LOCAL_START_TIME_MIN_SEC:
        options.append(f":start-time={_format_start_time(start)}")
    return options


def create_vlc_preview_instance():
    """One libvlc Instance for multiple MediaPlayers (e.g. remix compare). Returns None if VLC is unavailable."""
    vlc_module, _ = _prepare_vlc_runtime()
    if vlc_module is None:
        return None
    try:
        return vlc_module.Instance(_vlc_embed_instance_args())
    except Exception as exc:
        from src.app.logging_utils import note_swallowed
        note_swallowed(exc, 'ui/playback/vlc_player.py:117')
        _log_vlc_warning("create preview instance", exc)
        return None


def warmup_vlc_runtime():
    vlc_module, _vlc_dir = _prepare_vlc_runtime()
    if vlc_module is None:
        return False

    args = _vlc_embed_instance_args()

    instance = None
    player = None
    try:
        instance = vlc_module.Instance(args)
        player = instance.media_player_new()
        return player is not None
    except Exception as exc:
        from src.app.logging_utils import note_swallowed
        note_swallowed(exc, 'ui/playback/vlc_player.py:135')
        _log_vlc_warning("warmup runtime", exc)
        return False
    finally:
        if player is not None:
            try:
                player.release()
            except Exception as exc:
                _log_vlc_debug("release warmup player", exc)
        if instance is not None:
            try:
                instance.release()
            except Exception as exc:
                _log_vlc_debug("release warmup instance", exc)


class _Mp4SyncBridge(QObject):
    """Marshal a worker-thread index callback onto the player thread."""

    ready = Signal(str)
    opened = Signal(str)
    open_failed = Signal(str)


class VlcPreviewPlayer:
    def __init__(self, host_widget, *, shared_instance=None):
        self.host_widget = host_widget
        self.host_widget.setAttribute(Qt.WA_NativeWindow, True)
        self._timer = QTimer(self.host_widget)
        self._timer.setInterval(100)
        self._timer.timeout.connect(self._handle_timeout)
        self._stop_at_ms = -1
        self._locked_stop_at_ms = -1
        self._user_unlocked = False
        self._owns_instance = shared_instance is None
        self._instance = None
        self._player = None
        self._current_media = None
        self._released = False
        self._current_video_path = ""
        self._loaded_video_path = ""
        self._media_origin_sec = 0.0
        self._pending_seek_ms = None
        self._pending_seek_applied_ms = None
        self._play_busy = False
        self._session_active = False
        self._rebind_gen = 0
        self._bound_output_signature = None
        self._pending_sync_play = None
        self._waiting_for_sync_index = False
        self._sync_bridge = _Mp4SyncBridge(self.host_widget)
        self._sync_bridge.ready.connect(self._on_sync_index_ready)
        if shared_instance is not None:
            self._instance = shared_instance
            try:
                self._player = self._instance.media_player_new()
            except Exception as exc:
                _log_vlc_warning("create media player", exc)
                self._player = None
        else:
            self._initialize()

    def is_available(self):
        return self._player is not None and not self._released

    def play(self, video_path, start_sec, stop_sec=None):
        if not self.is_available():
            return False
        if getattr(self, "_play_busy", False):
            return False
        # Starting libvlc before the embed host exists opens a separate
        # "VLC (Direct3D11 output)" window that the app cannot close.
        self._waiting_for_sync_index = False
        if not self._host_output_ready():
            self._queued_play = (video_path, start_sec, stop_sec)
            self._bind_retry_left = 40
            QTimer.singleShot(80, self._flush_queued_play)
            return True
        self._queued_play = None
        if not self._sync_index_ready_for_play(video_path, start_sec, stop_sec):
            self._waiting_for_sync_index = True
            return True
        self._play_busy = True
        try:
            return self._play_impl(video_path, start_sec, stop_sec=stop_sec)
        finally:
            self._play_busy = False

    def _sync_index_ready_for_play(self, video_path, start_sec, stop_sec) -> bool:
        """True when play() may open now. A cold index is filled off this thread."""
        next_path = self._canonical_play_path(video_path)
        if _is_http_media_url(next_path):
            return True
        from src.media.mp4_sync import ensure_sync_index, schedule_sync_index, sync_index_ready

        if sync_index_ready(next_path):
            self._pending_sync_play = None
            return True
        self._pending_sync_play = (next_path, video_path, start_sec, stop_sec)
        if _sync_test_mode():
            ensure_sync_index(next_path)
            self._pending_sync_play = None
            return True
        schedule_sync_index(next_path, self._sync_bridge.ready.emit)
        return False

    def cancel_pending_open(self) -> None:
        """Drop a play that has not opened yet. A newer preview takes its place."""
        self._pending_sync_play = None
        self._queued_play = None
        self._waiting_for_sync_index = False

    def _on_sync_index_ready(self, path: str) -> None:
        pending = self._pending_sync_play
        if self._released or not pending or pending[0] != path:
            return
        _path, video_path, start_sec, stop_sec = pending
        self._pending_sync_play = None
        if self.play(video_path, start_sec, stop_sec):
            self._sync_bridge.opened.emit(path)
        else:
            self._sync_bridge.open_failed.emit(path)

    def _flush_queued_play(self) -> None:
        queued = getattr(self, "_queued_play", None)
        if not queued or self._released:
            return
        if not self._host_output_ready():
            left = int(getattr(self, "_bind_retry_left", 0) or 0)
            if left <= 0:
                self._queued_play = None
                return
            self._bind_retry_left = left - 1
            QTimer.singleShot(80, self._flush_queued_play)
            return
        self._queued_play = None
        self.play(queued[0], queued[1], queued[2])

    def _canonical_play_path(self, video_path: str) -> str:
        text = normalize_http_media_url(os.fspath(video_path))
        if _is_http_media_url(text):
            return text
        return os.path.normcase(os.path.normpath(text))

    def _can_seek_loaded_media(self, video_path: str, start_sec: float) -> bool:
        if (
            self._current_media is None
            or self._player is None
            or self._released
            or not self._loaded_video_path
        ):
            return False
        if video_path != self._loaded_video_path:
            return False
        if _is_http_media_url(video_path):
            return True
        origin = float(getattr(self, "_media_origin_sec", 0.0) or 0.0)
        return float(start_sec) + 0.05 >= origin

    def _apply_clip_window(self, stop_sec):
        self._stop_at_ms = -1 if stop_sec is None else int(float(stop_sec) * 1000)
        self._locked_stop_at_ms = self._stop_at_ms
        self._user_unlocked = False
        self._pending_seek_ms = None
        self._pending_seek_applied_ms = None

    def _finish_play_start(self, *, start_sec: float, seek_after_open: bool) -> bool:
        try:
            result = self._player.play()
        except Exception as exc:
            from src.app.logging_utils import note_swallowed
            note_swallowed(exc, 'ui/playback/vlc_player.py:227')
            self._stop_at_ms = -1
            self._locked_stop_at_ms = -1
            _log_vlc_warning("start playback", exc)
            return False
        if result == -1:
            self._stop_at_ms = -1
            self._locked_stop_at_ms = -1
            return False
        self._unmute()
        # One immediate + one delayed rebind is enough; stacking many timers under
        # rapid enlarge-preview clicks made the UI feel frozen.
        self._schedule_rebind(delay_ms=80)
        if seek_after_open:
            # Include 0: reused media is often paused at the previous clip end.
            self._pending_seek_ms = int(max(0.0, float(start_sec)) * 1000)
            self._schedule_pending_seek()
        if self._stop_at_ms > 0:
            self._timer.start()
        self._session_active = True
        return True

    def _play_loaded_media(self, start_sec: float, stop_sec) -> bool:
        """Seek an already-open file instead of media_new (same path, later clip)."""
        self._reset_for_replay()
        if not self.is_available():
            return False
        self._current_video_path = self._loaded_video_path
        self._apply_clip_window(stop_sec)
        self.rebind_output_window()
        return self._finish_play_start(start_sec=start_sec, seek_after_open=True)

    def _play_impl(self, video_path, start_sec, stop_sec=None):
        if not self.is_available():
            return False

        next_path = self._canonical_play_path(video_path)
        start_sec = max(0.0, float(start_sec))
        stop_sec = None if stop_sec is None else max(start_sec, float(stop_sec))
        remote = _is_http_media_url(next_path)
        target_sec = start_sec
        # Local files, including fragmented ones, open on the previous keyframe
        # so the hardware decoder has a reference frame, then seek to the hit.
        open_sec = target_sec if remote else _open_sec_on_sync(next_path, target_sec)
        if open_sec + 0.05 >= target_sec and self._can_seek_loaded_media(next_path, open_sec):
            return self._play_loaded_media(open_sec, stop_sec)

        self._current_video_path = next_path
        self._loaded_video_path = next_path
        use_start_time = (not remote) and open_sec >= _LOCAL_START_TIME_MIN_SEC
        # Media opened with :start-time cannot reliably seek earlier than that origin.
        self._media_origin_sec = open_sec if use_start_time else 0.0

        self._reset_for_replay()
        if not self.is_available():
            return False
        # Keep hwnd bound across media swaps; clearing to None first can spawn a
        # standalone "VLC (Direct3D11 output)" window on the second play.
        self.rebind_output_window()
        try:
            options = _build_vlc_media_options(next_path, open_sec if use_start_time else 0.0)
            media = self._instance.media_new(next_path, *options)
            self._set_media(media)
            self.rebind_output_window()
        except Exception as exc:
            from src.app.logging_utils import note_swallowed
            note_swallowed(exc, 'ui/playback/vlc_player.py:287')
            _log_vlc_warning("prepare media playback", exc)
            return False
        self._apply_clip_window(stop_sec)
        # Same order as a backward reopen. :start-time stays on the sync sample.
        # set_time runs after play() so libvlc can roll forward to the hit.
        land_on_target = (target_sec - open_sec) > 0.15
        seek_after_open = remote or (not use_start_time) or land_on_target
        shown_sec = target_sec if seek_after_open else open_sec
        return self._finish_play_start(
            start_sec=shown_sec,
            seek_after_open=seek_after_open,
        )

    def release_native_output(self):
        """Detach libvlc from the host HWND so QMediaPlayer can use the same widget."""
        self.suspend()
        self._detach_output_window()

    def _schedule_pending_seek(self, attempt: int = 0) -> None:
        if self._released or self._player is None or self._pending_seek_ms is None:
            return
        target_ms = int(self._pending_seek_ms)
        try:
            length_ms = int(self._player.get_length() or 0)
            playing = bool(self._player.is_playing())
            current = int(self._player.get_time() or -1)
            # Later polls only. The first pass must still set_time, including a
            # rewind to 0 when the clock is already there after a clip ends.
            if attempt > 0 and current >= 0 and abs(current - target_ms) <= 1500:
                self._pending_seek_ms = None
                return
            ready = playing or length_ms > 0 or attempt >= 4
            issued = getattr(self, "_pending_seek_applied_ms", None)
            # One set_time per target. Calling it again while the clock is still
            # on the old (later) frame aborts the backward seek, so the picture
            # jumps back and forth until the retries give up.
            if ready and issued != target_ms:
                self._player.set_time(target_ms)
                self._pending_seek_applied_ms = target_ms
        except Exception as exc:
            _log_vlc_debug("pending http seek", exc)
        if attempt >= 8:
            self._pending_seek_ms = None
            return
        QTimer.singleShot(120, lambda: self._schedule_pending_seek(attempt + 1))

    def stop(self):
        """Hard stop. Prefer ``suspend()`` / ``clear_session()`` from UI paths to avoid hangs."""
        self.clear_session()

    def suspend(self):
        """Pause without detaching the embed hwnd.

        Mute only while this player is actually playing. On Windows, libvlc mute
        is the process audio session: muting an already-paused sibling silences
        the other MediaPlayer (the in-page preview) that is still running.
        """
        if self._released or self._player is None:
            return
        self._pending_sync_play = None
        self._timer.stop()
        self._stop_at_ms = -1
        self._locked_stop_at_ms = -1
        self._pending_seek_ms = None
        self._pending_seek_applied_ms = None
        try:
            if bool(self._player.is_playing()):
                self._player.audio_set_mute(True)
        except Exception as exc:
            _log_vlc_debug("mute on suspend", exc)
        self._set_paused(True)

    def restore_audio(self) -> None:
        """Clear a process-wide libvlc mute left by another player on this instance."""
        self._unmute()

    def clear_session(self):
        """End the current clip so UI cannot resume it; avoids native stop()/set_media(None).

        Keeps the last Media loaded so the next play of the same file can seek
        instead of reopening. Callers should hide the video surface to drop the
        leftover frame.
        """
        self.suspend()
        self._current_video_path = ""
        self._session_active = False
        self._user_unlocked = False

    def shutdown(self, fast=False):
        """Stop playback and release libvlc resources.

        ``fast=True`` skips native ``stop()`` / ``release()`` which can block the UI
        thread on Windows. Prefer ``suspend()`` when merely hiding a dialog.
        """
        if self._released:
            return
        self._released = True
        self._bound_output_signature = None
        self._pending_sync_play = None
        self._timer.stop()
        self._stop_at_ms = -1
        self._locked_stop_at_ms = -1
        self._user_unlocked = False
        self._pending_seek_ms = None
        self._pending_seek_applied_ms = None
        self._current_video_path = ""
        self._loaded_video_path = ""
        self._media_origin_sec = 0.0
        if self._player is not None:
            try:
                self._player.audio_set_mute(True)
            except Exception as exc:
                _log_vlc_debug("mute before shutdown", exc)
            self._set_paused(True)
            if fast:
                # Keep hwnd attached; only drop media. Detaching while alive spawns D3D popup.
                try:
                    self._player.set_media(None)
                except Exception as exc:
                    _log_vlc_debug("fast clear media", exc)
                old = self._current_media
                self._current_media = None
                self._release_media_object(old)
                self._player = None
                self._instance = None
                return
            try:
                self._player.stop()
            except Exception as exc:
                _log_vlc_debug("stop before shutdown", exc)
            self._clear_media()
            self._detach_output_window()
            try:
                self._player.release()
            except Exception as exc:
                _log_vlc_debug("release player", exc)
            self._player = None
        if self._owns_instance and self._instance is not None:
            try:
                self._instance.release()
            except Exception as exc:
                _log_vlc_debug("release instance", exc)
        self._instance = None

    def _initialize(self):
        vlc_module, vlc_dir = _prepare_vlc_runtime()
        if vlc_module is None:
            return

        args = _vlc_embed_instance_args()

        try:
            self._instance = vlc_module.Instance(args)
            self._player = self._instance.media_player_new()
        except Exception as exc:
            _log_vlc_warning("initialize player", exc)
            self._instance = None
            self._player = None

    def get_time(self):
        if self._player is None or self._released:
            return -1
        return int(self._player.get_time())

    def get_length(self):
        if self._player is None or self._released:
            return -1
        return int(self._player.get_length())

    def is_playing(self):
        if self._player is None or self._released or not self._session_active:
            return False
        return bool(self._player.is_playing())

    def pause(self):
        if self._player is None or self._released:
            return
        self._set_paused(True)

    def capture_displayed_frame(self, output_path: str) -> bool:
        """Write the picture currently on screen. The file appears shortly after this returns."""
        if self._player is None or self._released:
            return False
        dest = os.path.abspath(str(output_path or "").strip())
        if not dest:
            return False
        try:
            result = self._player.video_take_snapshot(0, dest, 0, 0)
        except Exception as exc:
            _log_vlc_debug("snapshot", exc)
            return False
        return result in (0, None)

    def _set_paused(self, paused: bool) -> None:
        """Force pause/resume. Prefer this over ``pause()``, which toggles in libvlc."""
        if self._player is None or self._released:
            return
        try:
            self._player.set_pause(1 if paused else 0)
            return
        except Exception as exc:
            _log_vlc_debug("set_pause", exc)
        # Fallback: only toggle when needed.
        try:
            playing = bool(self._player.is_playing())
            if paused and playing:
                self._player.pause()
            elif (not paused) and (not playing):
                self._player.pause()
        except Exception as exc:
            _log_vlc_debug("pause toggle fallback", exc)

    def resume(self):
        if self._player is None or self._released or not self._session_active:
            return False
        # Only recreate media at EOF / invalid clock. Do NOT restart merely because
        # set_time() left a pending seek — that snaps early clips back to 0 under
        # rapid keyboard / slider seeks.
        if self._should_restart_media():
            restart_ms = self._pending_seek_ms
            if restart_ms is None:
                restart_ms = 0
            if self._restart_from_ms(restart_ms):
                return True
        pending = self._pending_seek_ms
        if pending is not None:
            try:
                self._player.set_time(int(pending))
            except Exception as exc:
                _log_vlc_debug("resume apply pending seek", exc)
        result = self._player.play()
        if result == -1:
            return False
        self._unmute()
        self._pending_seek_ms = None
        if self._stop_at_ms > 0:
            self._timer.start()
        return True

    def _unmute(self) -> None:
        if self._player is None or self._released:
            return
        try:
            self._player.audio_set_mute(False)
        except Exception as exc:
            _log_vlc_debug("unmute", exc)

    def unlock_full_playback(self):
        if self._released:
            return
        self._user_unlocked = True
        self._stop_at_ms = -1
        self._timer.stop()

    def set_time(self, ms, unlock=False):
        if self._player is None or self._released:
            return None
        if unlock:
            self.unlock_full_playback()
        target_ms = max(0, int(ms))
        # set_time between keyframes makes the hardware decoder show a broken picture.
        # Reopen on the previous one instead. Files without a sync index are unchanged.
        sync_ms = _sync_open_ms(self._current_video_path, target_ms)
        if sync_ms + 150 < target_ms and self._restart_from_ms(sync_ms):
            return sync_ms
        self._pending_seek_ms = target_ms
        origin_sec = float(getattr(self, "_media_origin_sec", 0.0) or 0.0)
        # Media opened with :start-time cannot seek earlier than that origin.
        # libvlc then bounces between the origin and the earlier target.
        if origin_sec > 0.05 and (target_ms / 1000.0) + 0.05 < origin_sec:
            if self._reopen_earlier_than_origin(target_ms):
                return target_ms
        self._pending_seek_applied_ms = target_ms
        try:
            self._player.set_time(target_ms)
        except Exception as exc:
            _log_vlc_debug("set playback time", exc)
        return target_ms

    def set_time_scrub(self, ms, unlock=False):
        """Seek without reopening the media, for timeline scrubbing and cut switching.

        ``set_time`` reopens on the previous keyframe so a one-shot preview
        jump never shows a broken picture, but that costs about half a second
        per seek and lands on the keyframe. Dragging a playhead issues many
        seeks a second and needs the frame at the exact position: measured on
        this player, a direct seek lands within milliseconds and the paused
        picture is the exact target frame (docs/ai/pipelines.md, Pipeline 7).
        Mid-GOP seeks can still artifact on decoders that need the reopen
        protection; if that shows up, scrub previews should use decoded
        thumbnails instead. The plain preview path keeps ``set_time``.
        """
        if self._player is None or self._released:
            return None
        if unlock:
            self.unlock_full_playback()
        target_ms = max(0, int(ms))
        self._pending_seek_ms = target_ms
        self._pending_seek_applied_ms = target_ms
        try:
            self._player.set_time(target_ms)
        except Exception as exc:
            _log_vlc_debug("scrub seek", exc)
        return target_ms

    def _reopen_earlier_than_origin(self, target_ms: int) -> bool:
        """Reload so a backward seek is not clamped by ``:start-time``."""
        if (
            self._player is None
            or self._released
            or not self._session_active
            or self._instance is None
            or not self._current_video_path
        ):
            return False
        try:
            was_playing = bool(self._player.is_playing())
        except Exception:
            was_playing = True
        target_sec = max(0.0, float(target_ms) / 1000.0)
        open_sec = max(0.0, target_sec - _EARLIER_SEEK_SLACK_SEC)
        remote = _is_http_media_url(self._current_video_path)
        # Same rule as a forward open: :start-time has to land on a sync sample.
        if not remote:
            open_sec = _open_sec_on_sync(self._current_video_path, open_sec)
        use_start_time = (not remote) and open_sec >= _LOCAL_START_TIME_MIN_SEC
        try:
            options = _build_vlc_media_options(
                self._current_video_path,
                open_sec if use_start_time else 0.0,
            )
            media = self._instance.media_new(self._current_video_path, *options)
            self.rebind_output_window()
            self._set_media(media)
            self.rebind_output_window()
            result = self._player.play()
        except Exception as exc:
            _log_vlc_warning("reopen before start-time", exc)
            return False
        if result == -1:
            return False
        self._unmute()
        self._schedule_rebind(delay_ms=80)
        self._media_origin_sec = open_sec if use_start_time else 0.0
        self._loaded_video_path = self._current_video_path
        self._pending_seek_applied_ms = None
        self._pending_seek_ms = int(target_sec * 1000)
        self._schedule_pending_seek()
        if not was_playing:
            self._set_paused(True)
        return True

    def has_locked_window(self):
        return not self._released and self._locked_stop_at_ms > 0 and not self._user_unlocked

    def set_host_widget(self, host_widget, *, force: bool = False) -> None:
        """Move the embed surface to another native host (one player, many surfaces)."""
        if host_widget is None:
            return
        if host_widget is self.host_widget:
            # Same surface: only rebind hwnd. Never suspend/mute — dialog slider
            # paths call ensure_player often and must not silence playback.
            if force:
                self._schedule_rebind(delay_ms=80)
            return
        self.suspend()
        previous = self.host_widget
        if previous is not None and hasattr(previous, "set_player"):
            try:
                previous.set_player(None)
            except Exception as exc:
                _log_vlc_debug("clear previous host player", exc)
        self.host_widget = host_widget
        self.host_widget.setAttribute(Qt.WA_NativeWindow, True)
        if hasattr(self.host_widget, "set_player"):
            try:
                self.host_widget.set_player(self)
            except Exception as exc:
                _log_vlc_debug("attach host player", exc)
        # Keep the QTimer alive on a living QObject; re-parent to the new host.
        try:
            if self._timer is not None:
                self._timer.setParent(self.host_widget)
        except Exception as exc:
            _log_vlc_debug("reparent playback timer", exc)
        self._schedule_rebind(delay_ms=80)

    def _schedule_rebind(self, *, delay_ms: int = 0) -> None:
        """Rebind hwnd now and optionally once more; cancel stale delayed rebinds."""
        self._rebind_gen = int(getattr(self, "_rebind_gen", 0) or 0) + 1
        token = self._rebind_gen
        self.rebind_output_window()
        if delay_ms <= 0:
            return

        def _delayed():
            if token != getattr(self, "_rebind_gen", 0):
                return
            self.rebind_output_window()

        QTimer.singleShot(int(delay_ms), _delayed)

    def rebind_output_window(self):
        """Re-attach libvlc output after host resize / fullscreen toggles."""
        # Fresh attempts after show/reparent. A hidden or 0-size host must not bind:
        # set_hwnd on that window opens a "VLC (Direct3D11 output)" popup at (0, 0)
        # and later players on the same instance stay white while audio continues.
        self._bind_retry_left = 8
        self._bind_output_window()

    def _host_output_ready(self) -> bool:
        host = self.host_widget
        if not qt_alive(host):
            return False
        try:
            visible = host.isVisible()
        except Exception:
            visible = True
        if visible is False:
            return False
        try:
            width = host.width()
            height = host.height()
        except Exception:
            return True
        # MagicMock sizes are not ints. Only a real 0-size widget must wait.
        if not isinstance(width, int) or not isinstance(height, int):
            return True
        return width >= 2 and height >= 2

    def _bind_output_window(self):
        if self._player is None or self._released:
            return
        if not qt_alive(self.host_widget):
            self._bind_retry_left = 0
            return
        if not self._host_output_ready():
            left = int(getattr(self, "_bind_retry_left", 0) or 0)
            if left <= 0:
                return
            self._bind_retry_left = left - 1
            # A newer _schedule_rebind supersedes this retry chain; without the
            # generation check a stale retry could set_hwnd again after the
            # fresh bind and flash the output once more.
            gen = int(getattr(self, "_rebind_gen", 0) or 0)

            def _retry(gen=gen, bind=self._bind_output_window):
                if gen != int(getattr(self, "_rebind_gen", 0) or 0):
                    return
                bind()

            QTimer.singleShot(80, _retry)
            return
        self._bind_retry_left = 0
        try:
            # Force native window creation before reading winId.
            self.host_widget.setAttribute(Qt.WA_NativeWindow, True)
            window_id = int(self.host_widget.winId())
        except Exception as exc:
            from src.app.logging_utils import note_swallowed
            note_swallowed(exc, 'ui/playback/vlc_player.py:576')
            _log_vlc_debug("read host window id", exc)
            return
        try:
            width = self.host_widget.width()
            height = self.host_widget.height()
        except Exception:
            width = height = None
        if isinstance(width, int) and isinstance(height, int):
            signature = (int(window_id), int(width), int(height))
            if getattr(self, "_bound_output_signature", None) == signature:
                # The vout is already attached to this handle at this size;
                # re-calling set_hwnd rebuilds the output and flashes once.
                return
        else:
            signature = None
        try:
            if sys.platform == "win32":
                self._player.set_hwnd(window_id)
            elif sys.platform == "darwin":
                self._player.set_nsobject(window_id)
            else:
                self._player.set_xwindow(window_id)
        except Exception as exc:
            _log_vlc_debug("bind output window", exc)
        else:
            self._bound_output_signature = signature

    def _detach_output_window(self):
        if self._player is None:
            return
        self._bound_output_signature = None
        try:
            if sys.platform == "win32":
                self._player.set_hwnd(0)
            elif sys.platform == "darwin":
                self._player.set_nsobject(0)
            else:
                self._player.set_xwindow(0)
        except Exception as exc:
            _log_vlc_debug("detach output window", exc)

    def _release_media_object(self, media) -> None:
        if media is None:
            return
        try:
            media.release()
        except Exception as exc:
            _log_vlc_debug("release media", exc)

    def _clear_media(self) -> None:
        if self._player is not None:
            try:
                self._player.set_media(None)
            except Exception as exc:
                _log_vlc_debug("clear player media", exc)
        old = self._current_media
        self._current_media = None
        self._release_media_object(old)

    def _set_media(self, media) -> None:
        old = self._current_media
        self._current_media = media
        try:
            self._player.set_media(media)
        except Exception:
            self._current_media = old
            self._release_media_object(media)
            raise
        self._release_media_object(old)

    def _handle_timeout(self):
        if self._player is None or self._released or self._stop_at_ms <= 0:
            return
        if self._player.get_time() >= self._stop_at_ms:
            self._pause_at_stop_time()

    def _reset_for_replay(self):
        if self._released:
            return
        self._timer.stop()
        self._stop_at_ms = -1
        self._locked_stop_at_ms = -1
        self._user_unlocked = False
        self._pending_seek_ms = None
        self._pending_seek_applied_ms = None
        if self._player is None:
            return
        self._set_paused(True)
        # Intentionally do not set_media(None) here. On Windows that often tears down
        # the embedded Direct3D11 vout and opens a separate "VLC (Direct3D11 output)"
        # window on the next play(). The following _set_media() replaces media in place.

    def _pause_at_stop_time(self):
        stop_at_ms = self._stop_at_ms
        self._timer.stop()
        self._stop_at_ms = -1
        if self._player is None or self._released:
            return
        try:
            if stop_at_ms > 0:
                self._player.set_time(stop_at_ms)
        except Exception as exc:
            _log_vlc_debug("seek to stop time", exc)
        self._set_paused(True)

    def _should_restart_media(self):
        if not self._current_video_path:
            return False
        length_ms = self.get_length()
        current_ms = self.get_time()
        if current_ms < 0:
            return True
        return length_ms > 0 and current_ms >= max(0, length_ms - 250)

    def _restart_from_ms(self, target_ms):
        if (
            self._player is None
            or self._released
            or not self._session_active
            or self._instance is None
            or not self._current_video_path
        ):
            return False
        start_sec = max(0.0, float(target_ms) / 1000.0)
        remote = _is_http_media_url(self._current_video_path)
        if not remote:
            start_sec = _open_sec_on_sync(self._current_video_path, start_sec)
        use_start_time = (not remote) and start_sec >= _LOCAL_START_TIME_MIN_SEC
        try:
            options = _build_vlc_media_options(self._current_video_path, start_sec)
            media = self._instance.media_new(self._current_video_path, *options)
            self.rebind_output_window()
            self._set_media(media)
            self.rebind_output_window()
            result = self._player.play()
        except Exception as exc:
            from src.app.logging_utils import note_swallowed
            note_swallowed(exc, 'ui/playback/vlc_player.py:693')
            _log_vlc_warning("prepare media playback", exc)
            return False
        if result == -1:
            return False
        self._unmute()
        self._schedule_rebind(delay_ms=80)
        self._media_origin_sec = start_sec if use_start_time else 0.0
        self._loaded_video_path = self._current_video_path
        if remote or not use_start_time:
            self._pending_seek_applied_ms = None
            self._pending_seek_ms = int(start_sec * 1000)
            self._schedule_pending_seek()
        else:
            self._pending_seek_ms = None
            self._pending_seek_applied_ms = None
        if self._stop_at_ms > 0:
            self._timer.start()
        return True
