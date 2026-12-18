"""Standalone proof of concept: VLC preview above the web timeline editor.

Not wired into the app. It loads the React timeline in a QWebEngineView through
a QWebChannel, drives one VlcPreviewPlayer from it, and with ``--self-test``
measures what decides whether this approach ships: Qt/JS round-trip latency,
canvas frame cost with 1000 cues, playhead sync and seek accuracy against VLC,
cut switching on a two-clock timeline, and layout in a splitter with the native
VLC surface.

    python scripts/poc_web_timeline.py                # interactive window
    python scripts/poc_web_timeline.py --self-test    # measure, write a report, exit
    python scripts/poc_web_timeline.py --self-test --mode dual
"""

from __future__ import annotations

import argparse
import contextlib
import ctypes
import json
import os
import random
import statistics
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path
from typing import Any, Callable, Iterator

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

# Importing QtWebEngineWidgets prepares Chromium: it has to happen before QApplication.
from ui.timeline import web_timeline_view as web_view  # noqa: E402

from PySide6.QtCore import QPoint, QRect, QTimer, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QSplitter, QVBoxLayout, QWidget  # noqa: E402

from src.domain.edit_project import (
    EditProject,
    SubtitleCue,
    TimelineClip,
    pack_clips_on_timeline,
    timeline_to_source,
)  # noqa: E402
from src.infra.ffmpeg_paths import get_ffmpeg_path  # noqa: E402
from src.infra.paths import get_resource_path  # noqa: E402
from src.media.mp4_sync import previous_sync_seconds  # noqa: E402
from src.services.edit_project_service import EditSession  # noqa: E402
from ui.playback.preview_dialog import _PreviewVideoHost  # noqa: E402
from ui.playback.vlc_player import VlcPreviewPlayer  # noqa: E402
from ui.timeline.playback_sync import TimelinePlaybackSync, bind_timeline  # noqa: E402
from ui.timeline.timeline_bridge import TimelineBridge  # noqa: E402

# The whole scenario must finish inside this; the window closes either way.
SCENARIO_BUDGET_SEC = 160
DUAL_BUDGET_SEC = 210

_LINES = (
    "你怎么看这件事",
    "我觉得还得再等等",
    "前面的路口右转",
    "别急，让我想一想",
    "这集的作画真的很稳",
    "原来如此，怪不得",
    "那边好像有人在等我们",
    "先把东西放下再说",
    "今天就到这里吧",
    "你确定要现在去吗",
)
_SPEAKERS = ("", "", "", "阿远", "小满", "旁白")


def _stats(values: list[float]) -> dict[str, Any]:
    if not values:
        return {"count": 0}
    ordered = sorted(values)
    return {
        "count": len(ordered),
        "min": round(ordered[0], 3),
        "p50": round(ordered[len(ordered) // 2], 3),
        "p95": round(ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))], 3),
        "max": round(ordered[-1], 3),
        "mean": round(statistics.fmean(ordered), 3),
    }


def ensure_test_video(path: Path, duration_sec: float) -> Path:
    """Synthetic counter video (no audio) so the PoC needs none of the user's media."""
    if path.is_file() and path.stat().st_size > 10_000:
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f"{path.stem}.part.mp4")
    command = [
        get_ffmpeg_path(),
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"testsrc2=size=640x360:rate=30:duration={duration_sec:.0f}",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-crf",
        "26",
        "-g",
        "60",
        "-pix_fmt",
        "yuv420p",
        str(partial),
    ]
    print(f"generating test video ({duration_sec:.0f}s) ...", flush=True)
    subprocess.run(command, check=True, capture_output=True)
    os.replace(partial, path)
    return path


def build_cues(count: int, duration_sec: float, seed: int = 7) -> list[SubtitleCue]:
    rng = random.Random(seed)
    cues: list[SubtitleCue] = []
    clock = 0.4
    while len(cues) < count and clock < duration_sec - 1.5:
        length = rng.uniform(0.5, 1.3)
        cues.append(
            SubtitleCue(
                id=len(cues) + 1,
                start=round(clock, 3),
                end=round(min(clock + length, duration_sec), 3),
                text=rng.choice(_LINES),
                speaker=rng.choice(_SPEAKERS),
            )
        )
        # A few cues overlap the next one so the lane stacking is exercised.
        clock += length + (rng.uniform(-0.4, 0.0) if rng.random() < 0.08 else rng.uniform(0.02, 0.35))
    return cues


def build_single_project(video: str, duration_sec: float, cue_count: int) -> EditProject:
    cues = build_cues(cue_count, duration_sec)
    return EditProject(
        clips=(TimelineClip(id="v1", source=video, tl_in=0.0, src_in=0.0, src_out=duration_sec),),
        cues=tuple(cues),
        next_cue_id=len(cues) + 1,
    )


def build_dual_project(video: str, shot_sec: float = 4.0) -> EditProject:
    """Recap-like cut list: shots jump around one source file, packed on the timeline.

    Every cut lands between keyframes (the test video has one every 2 s), the
    way real cuts do.
    """
    offsets = (7.3, 151.7, 300.4, 449.2, 63.1, 211.9, 362.5, 513.8)
    clips = pack_clips_on_timeline(
        [
            TimelineClip(id=f"v{index + 1}", source=video, tl_in=0.0, src_in=start, src_out=start + shot_sec)
            for index, start in enumerate(offsets)
        ]
    )
    cues = build_cues(28, shot_sec * len(clips), seed=11)
    return EditProject(clips=clips, cues=tuple(cues), next_cue_id=len(cues) + 1)


class _PoCWindow(QWidget):
    """Native VLC surface on top, WebEngine timeline below. They never overlap."""

    def __init__(self, bridge: TimelineBridge, sync: TimelinePlaybackSync, *, asset_dir: str, passive: bool):
        super().__init__(None, Qt.WindowType.Window)
        if passive:
            # Measurements only: the window shows without taking the user's keyboard focus.
            self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setWindowTitle("VideoSeek · Web 时间轴 PoC")
        self.resize(1400, 900)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        self.splitter = QSplitter(Qt.Orientation.Vertical)
        root.addWidget(self.splitter)
        stage = QWidget()
        stage_layout = QVBoxLayout(stage)
        stage_layout.setContentsMargins(0, 0, 0, 0)
        stage_layout.setSpacing(0)
        self.video_host = _PreviewVideoHost()
        self.caption = QLabel("—")
        self.caption.setObjectName("PocCaption")
        self.caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.caption.setFixedHeight(46)
        stage_layout.addWidget(self.video_host, 1)
        stage_layout.addWidget(self.caption, 0)
        self.timeline = web_view.WebTimelineView(bridge, asset_dir=asset_dir, parent=self)
        self.splitter.addWidget(stage)
        self.splitter.addWidget(self.timeline)
        self.splitter.setCollapsible(0, False)
        self.splitter.setCollapsible(1, False)
        self.splitter.setStretchFactor(0, 58)
        self.splitter.setStretchFactor(1, 42)
        self.splitter.setSizes([520, 380])

        self.player = VlcPreviewPlayer(self.video_host)
        self.bridge = bridge
        self.sync = sync
        sync.playhead.connect(self._on_playhead)
        self.console: list[str] = []
        self.timeline.console_message.connect(self._on_console)

    def _on_console(self, level, message, line, source):
        self.console.append(f"level={level} {source}:{line} {message}")

    def _on_playhead(self, timeline_sec: float, playing: bool) -> None:
        project = self.bridge.session.project
        hit = next((cue for cue in project.cues if cue.start <= timeline_sec < cue.end), None)
        text = f"{hit.speaker}：{hit.text}" if hit and hit.speaker else (hit.text if hit else "—")
        if text != self.caption.text():
            self.caption.setText(text)

    def closeEvent(self, event) -> None:  # noqa: N802 — Qt API
        self.sync.stop()
        self.sync.playhead.disconnect(self._on_playhead)
        self.player.shutdown(fast=True)
        self.timeline.shutdown()
        event.accept()


class _SelfTest:
    """Runs a scripted scenario written as one generator.

    Each ``yield self.wait_for(...)`` / ``self.expect(...)`` / ``self.pause(...)``
    / ``self.wait_until(...)`` suspends the script until something arrives. A
    timeout resumes it with ``None`` instead, so one slow step cannot hang it.
    """

    def __init__(self, window: _PoCWindow, report: dict[str, Any], shots_dir: Path, *, budget_sec: float = SCENARIO_BUDGET_SEC):
        self.window = window
        self.bridge = window.bridge
        self.sync = window.sync
        self.report = report
        self.budget_sec = budget_sec
        self.shots_dir = shots_dir
        self.shots: list[str] = []
        self._timer = QTimer(window)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._on_timeout)
        self._poll = QTimer(window)
        self._poll.setInterval(25)
        self._poll.timeout.connect(self._on_poll)
        self._probe = QTimer(window)
        self._probe.setTimerType(Qt.TimerType.PreciseTimer)
        self._probe.setInterval(5)
        self._probe.timeout.connect(self._on_probe)
        self._check: Callable[[dict | None], bool] | None = None
        self._gen = None
        self._running = False
        self._on_done: Callable[[dict[str, Any]], None] | None = None
        self._probe_records: list[dict[str, Any]] = []
        self._started = time.perf_counter()
        self._deadline = QTimer(window)
        self._deadline.setSingleShot(True)
        self._deadline.timeout.connect(lambda: self.abort("scenario exceeded its time budget"))
        print(f"self-test: a window will show for up to {budget_sec:.0f}s without taking focus", flush=True)

    # ---- plumbing ----

    def step(self, name: str) -> None:
        print(f"[{time.perf_counter() - self._started:6.1f}s] {name}", flush=True)

    def start(self, on_done: Callable[[dict[str, Any]], None]) -> None:
        self._on_done = on_done
        self.bridge.message_received.connect(self.on_message)
        self._gen = self._scenario()
        self._deadline.start(int(self.budget_sec * 1000))
        self._resume(None)

    def wait_for(self, check: Callable[[dict | None], bool], timeout_ms: int) -> object:
        self._check = check
        self._timer.start(int(timeout_ms))
        return object()

    def pause(self, ms: int) -> object:
        return self.wait_for(lambda _message: False, ms)

    def wait_until(self, condition: Callable[[], bool], timeout_ms: int) -> object:
        self._check = lambda _message: bool(condition())
        self._poll.start()
        self._timer.start(int(timeout_ms))
        return object()

    def expect(self, request_id: int, timeout_ms: int = 30_000) -> object:
        return self.wait_for(
            lambda message: bool(message) and message.get("type") == "reply" and message.get("id") == request_id,
            timeout_ms,
        )

    def ask(self, kind: str, params: dict | None = None, timeout_ms: int = 30_000) -> object:
        return self.expect(self.bridge.request(kind, params), timeout_ms)

    def on_message(self, message: dict) -> None:
        check = self._check
        if not self._running and check is not None and check(message):
            self._resume(message)

    def _on_poll(self) -> None:
        check = self._check
        if not self._running and check is not None and check(None):
            self._resume(True)

    def _on_timeout(self) -> None:
        if not self._running:
            self._resume(None)

    def _resume(self, value) -> None:
        if self._running or self._gen is None:
            return
        self._timer.stop()
        self._poll.stop()
        self._check = None
        self._running = True
        try:
            self._gen.send(value)
        except StopIteration:
            self._finish(None)
        except Exception:
            self._finish(traceback.format_exc())
        finally:
            self._running = False

    def abort(self, reason: str) -> None:
        """Watchdog: stop waiting and report."""
        self._finish(reason)

    def _finish(self, error: str | None) -> None:
        self._deadline.stop()
        self._timer.stop()
        self._poll.stop()
        self._probe.stop()
        self._gen = None
        self.report["error"] = error
        self.report["ok"] = error is None
        self.report["console"] = self.window.console[-40:]
        if self._on_done is not None:
            self._on_done(self.report)

    # ---- helpers ----

    def shot(self, name: str) -> None:
        window = self.window
        window.repaint()
        frame = window.frameGeometry()
        pixmap = window.screen().grabWindow(0, frame.x(), frame.y(), frame.width(), frame.height())
        target = self.shots_dir / f"{name}.png"
        target.parent.mkdir(parents=True, exist_ok=True)
        pixmap.save(str(target))
        self.shots.append(str(target))

    # ---- the scenario ----

    def _scenario(self):
        report = self.report
        bridge = self.bridge
        sync = self.sync
        player = self.window.player

        self.step("waiting for the page")
        ready = yield self.wait_for(lambda message: bool(message) and message.get("type") == "ready", 15_000)
        report["page"]["ready"] = ready is not None
        if ready is None:
            return
        yield self.pause(800)
        self.step("page info + first screenshot")
        info = yield self.ask("info")
        if not (info and info.get("ok")):
            report["page"]["info_error"] = info
            return
        report["page"].update(info.get("result") or {})
        self.shot("01_loaded")

        # 1. Qt <-> JS round trips, both directions. Three silent round trips in a
        #    row end the loop instead of waiting out every iteration.
        self.step("latency (200 round trips each way)")
        samples: list[float] = []
        misses = 0
        for index in range(200):
            started = time.perf_counter()
            bridge.send({"type": "echo_request", "id": index})
            answer = yield self.wait_for(
                lambda message, index=index: bool(message) and message.get("type") == "echo" and message.get("id") == index,
                3_000,
            )
            if answer is None:
                misses += 1
                if misses >= 3:
                    break
                continue
            misses = 0
            samples.append((time.perf_counter() - started) * 1000.0)
        report["latency"]["py_to_js_to_py_ms"] = _stats(samples)
        latency = yield self.ask("latency", {"count": 200}, 60_000)
        report["latency"]["js_to_py_to_js_ms"] = latency.get("result") if latency and latency.get("ok") else latency

        # 2. Full 1000-cue state: serialize, send, parse, apply.
        self.step("state apply (20 full states)")
        yield self.ask("state_apply_start")
        dump_ms: list[float] = []
        for _ in range(20):
            started = time.perf_counter()
            bridge.push_state()
            dump_ms.append((time.perf_counter() - started) * 1000.0)
            yield self.pause(40)
        applied = yield self.ask("state_apply_stop")
        report["state"] = {
            "cues": len(bridge.session.project.cues),
            "bytes": len(json.dumps(bridge.session.state_payload(), ensure_ascii=False, separators=(",", ":"))),
            "py_dump_ms": _stats(dump_ms),
            "js": applied.get("result") if applied and applied.get("ok") else applied,
        }

        # 3. Canvas cost: whole timeline in view, then a zoomed drag.
        self.step("canvas benchmarks")
        report["bench"]["drag_fit"] = yield self.ask("bench_drag", {"frames": 300, "px_per_sec": 0}, 120_000)
        report["bench"]["zoom"] = yield self.ask("bench_zoom", {"frames": 120}, 120_000)
        report["bench"]["drag_zoomed_60px_s"] = yield self.ask("bench_drag", {"frames": 300, "px_per_sec": 60}, 120_000)

        # 4. Edits through the real protocol, undo/redo, stale write.
        self.step("edit protocol")
        before = bridge.session.project
        protocol = yield self.ask("protocol", timeout_ms=60_000)
        report["protocol"] = protocol.get("result") if protocol and protocol.get("ok") else protocol
        report["protocol"]["python_checks"] = _verify_protocol(bridge.session, before, protocol.get("result") or {})

        # 5. Everything that needs VLC: delivery, seeks, cut switching, the picture.
        if player.is_available():
            yield from self._player_checks()
        else:
            report["playback"] = {"opened": False, "reason": "VLC unavailable"}

        # 6. Layout: resize the window and the splitter, then look at both surfaces.
        self.step("resize + layout screenshot")
        yield self.ask("set_zoom", {"px_per_sec": 40, "scroll_sec": max(0.0, sync.timeline_sec - 5.0)})
        yield self.ask("select", {"cue_id": 5})
        yield self.pause(300)
        for width, height, top in ((1000, 640, 200), (1600, 980, 640), (1400, 900, 520)):
            self.window.resize(width, height)
            self.window.splitter.setSizes([top, max(200, height - top - 12)])
            yield self.pause(700)
        self.shot("03_resized")
        host = self.window.video_host
        web = self.window.timeline
        host_rect = QRect(host.mapToGlobal(QPoint(0, 0)), host.size())
        web_rect = QRect(web.mapToGlobal(QPoint(0, 0)), web.size())
        report["layout"] = {
            "dpr": self.window.screen().devicePixelRatio(),
            "screen": [self.window.screen().size().width(), self.window.screen().size().height()],
            "window": [self.window.width(), self.window.height()],
            "video_host_px": [host.width(), host.height()],
            "web_view_px": [web.width(), web.height()],
            "surfaces_overlap": host_rect.intersects(web_rect),
        }

    def _player_checks(self) -> Iterator[object]:
        """Delivery of playhead messages, seek accuracy, cut switching, picture check."""
        report = self.report
        bridge, sync = self.bridge, self.sync
        player = self.window.player
        raw = _RawSeekPlayer(player)
        clips = bridge.session.project.clips
        dual = report["mode"] == "dual"
        emitted: list[str] = []

        def _count(message: str) -> None:
            if '"type":"playhead"' in message:
                emitted.append(message)

        # (a) The same 100 messages with the page idle and with VLC decoding.
        #     Only the flood goes out; the clock's own playheads stay off the bridge.
        sync.playhead.disconnect(bridge.set_playhead)
        bridge.message_ready.connect(_count)
        for state in ("idle", "playing"):
            self.step(f"delivery flood ({state})")
            sync.set_playing(state == "playing")
            if state == "playing":
                yield self.wait_until(lambda: player.is_playing() and player.get_time() > 1000, 20_000)
            yield self.ask("playhead_stats_start")
            emitted.clear()
            yield from self.flood(100, 10)
            yield self.pause(1500)
            delivered = yield self.ask("playhead_stats_stop")
            frames = yield self.ask("frame_rate", {"ms": 500})
            report["delivery"][state] = _delivery(emitted, delivered, frames)
        sync.playhead.connect(bridge.set_playhead)

        # (b) What the real clock manages on its own.
        self.step("playback")
        samples: list[tuple[float, float, bool]] = []

        def _track(timeline_sec: float, playing: bool) -> None:
            samples.append((time.perf_counter(), timeline_sec, playing))

        anchor = 1.0 if dual else 30.0
        sync.playhead.connect(_track)
        yield self.ask("playhead_stats_start")
        sync.seek(anchor)
        sync.set_playing(True)
        yield self.wait_until(lambda: player.is_playing() and sync.timeline_sec > anchor + 1.0, 20_000)
        samples.clear()
        emitted.clear()
        yield self.pause(5_000)
        delivered = yield self.ask("playhead_stats_stop")
        sync.playhead.disconnect(_track)
        bridge.message_ready.disconnect(_count)
        gaps = [(samples[index][0] - samples[index - 1][0]) * 1000.0 for index in range(1, len(samples))]
        steps = [samples[index][1] - samples[index - 1][1] for index in range(1, len(samples))]
        report["playback"] = {
            "opened": len(samples) > 10,
            "playhead_samples": len(samples),
            "python_rate_hz": round(len(samples) / (samples[-1][0] - samples[0][0]), 1) if len(samples) > 1 else 0.0,
            "python_tick_ms": _stats(gaps),
            "backwards": sum(1 for step in steps if step < -1e-6),
            "wall_vs_timeline_drift_ms": round(
                ((samples[-1][0] - samples[0][0]) - (samples[-1][1] - samples[0][1])) * 1000.0, 1
            )
            if len(samples) > 1
            else None,
            **_delivery(emitted, delivered, None),
        }

        # (c) Seeks as the ruler sends them. "app" is what the preview does
        #     today; "raw" is a straight libvlc seek, which is what scrubbing needs.
        self.step("seek accuracy")
        points = _seek_points(bridge.session.project.duration, 6 if dual else 12)
        modes = ("app_playing", "raw_playing") if dual else ("app_playing", "app_paused", "raw_playing", "raw_paused")

        def _app(timeline_sec: float) -> None:
            sync.seek(timeline_sec)

        def _app_paused(timeline_sec: float) -> None:
            sync.seek(timeline_sec)
            player.pause()  # reopening the media starts it playing

        def _raw(timeline_sec: float) -> None:
            target = timeline_to_source(clips, timeline_sec)
            if target is not None:
                raw.set_time(int(round(target[1] * 1000.0)), unlock=True)

        with _counting_reopens(player) as reloads:
            for mode in modes:
                self.step(f"seek {mode}")
                raw_path = mode.startswith("raw_")
                paused = mode.endswith("_paused")
                # The app path reopens the media on most seeks: it needs longer to land at all.
                settle_ms = 1500 if mode.startswith("app_") else 400
                sync.set_player(raw if raw_path else player)
                sync.set_playing(not paused)
                yield self.pause(500)
                self._probe.start()
                records = yield from self._sweep(
                    _raw if raw_path else _app_paused if paused else _app, points, settle_ms, reloads
                )
                self._probe.stop()
                report["seek"]["modes"][mode] = _seek_summary(records)
            report["seek"]["points"] = len(points)
            sync.set_player(player)

            # (d) Cut switching on a recap-like timeline: every boundary is a jump
            #     inside the source, through both seek paths.
            if dual:
                self.step("cut switching")
                for mode in ("app", "raw"):
                    cuts: list[dict[str, Any]] = []
                    reloads.update(restart=0, earlier=0)

                    def _on_cut(timeline_sec: float, source_sec: float, _source: str, cuts=cuts) -> None:
                        cuts.append(
                            {
                                "timeline_sec": timeline_sec,
                                "target_ms": int(round(source_sec * 1000.0)),
                                "before_ms": max(0, player.get_time()),
                                "sent": time.perf_counter(),
                                "until": time.perf_counter() + 3.5,
                                "jump_at": None,
                                "jump_error_ms": None,
                                "landed_at": None,
                            }
                        )

                    sync.set_player(raw if mode == "raw" else player)
                    sync.cut_requested.connect(_on_cut)
                    self._probe_records = cuts
                    self._probe.start()
                    yield self.ask("playhead_stats_start")
                    sync.seek(0.0)
                    sync.set_playing(True)
                    yield self.wait_until(lambda: player.is_playing() and sync.timeline_sec > 1.0, 20_000)
                    yield self.wait_until(lambda: len(cuts) >= 6, 70_000)
                    yield self.pause(2500)  # a reopen can take that long to land
                    delivery = yield self.ask("playhead_stats_stop")
                    self._probe.stop()
                    sync.cut_requested.disconnect(_on_cut)
                    sync.set_playing(False)
                    report["cut_switch"][mode] = {
                        "cuts": len(cuts),
                        **_seek_summary(cuts),
                        "media_reloads": reloads["restart"] + reloads["earlier"],
                        "js_delivery": delivery.get("result") if delivery and delivery.get("ok") else delivery,
                    }
                    yield self.pause(800)
                sync.set_player(player)
                self.shot("02_dual_cuts")

        # (e) What is on screen after a raw seek while paused, against the
        #     decoded frames around the target.
        self.step("picture check")
        sync.set_player(raw)
        sync.set_playing(False)
        yield from self._picture_checks(points[:4])
        sync.set_player(player)

    def _sweep(
        self, seek: Callable[[float], None], points: list[float], settle_ms: int, reloads: dict[str, int]
    ) -> Iterator[object]:
        """Issue ``seek`` for every point while the probe watches the clock. Returns the records."""
        video = self.bridge.session.project.clips[0].source
        records: list[dict[str, Any]] = []
        self._probe_records = records
        seek(points[0])  # warm-up, discarded: the first reopen pays for setup
        yield self.pause(settle_ms * 2)
        for point in points:
            target = timeline_to_source(self.bridge.session.project.clips, point)
            if target is None:
                continue
            keyframe = previous_sync_seconds(video, target[1], load=False)
            records.append(
                {
                    "timeline_sec": point,
                    "target_ms": int(round(target[1] * 1000.0)),
                    "keyframe_ms": None if keyframe is None else int(round(keyframe * 1000.0)),
                    "before_ms": max(0, self.window.player.get_time()),
                    "sent": time.perf_counter(),
                    "until": time.perf_counter() + settle_ms / 1000.0,
                    "jump_at": None,
                    "jump_error_ms": None,
                    "landed_at": None,
                    "trace": [],
                }
            )
            before_reload = dict(reloads)
            seek(point)
            yield self.pause(settle_ms)
            record = records[-1]
            record["settled_error_ms"] = self.window.player.get_time() - record["target_ms"]
            record["reloads"] = sum(reloads[name] - before_reload[name] for name in reloads)
            record["origin_ms"] = int(round(float(getattr(self.window.player, "_media_origin_sec", 0.0) or 0.0) * 1000.0))
        return records

    def _picture_checks(self, points: list[float]) -> Iterator[object]:
        """Raw-seek while paused, then grab what the video output shows."""
        raw = _RawSeekPlayer(self.window.player)
        video = self.bridge.session.project.clips[0].source
        fps = _video_fps(video)
        pictures: list[dict[str, Any]] = []
        for index, point in enumerate(points):
            target = timeline_to_source(self.bridge.session.project.clips, point)
            if target is None:
                continue
            frame = int(round(target[1] * fps))
            snapshot = self.shots_dir / f"frame_{index}.png"
            if snapshot.exists():
                snapshot.unlink()
            # Mid-frame: the frame requested is the one on screen at that time.
            raw.set_time(int(round((frame + 0.5) / fps * 1000.0)), unlock=True)
            yield self.pause(700)
            requested = self.window.player.capture_displayed_frame(str(snapshot))
            yield self.wait_until(lambda: snapshot.exists(), 3000)
            yield self.pause(200)
            check: dict[str, Any]
            try:
                check = _picture_check(video, snapshot, frame, fps)
            except Exception as exc:  # e.g. no ffmpeg next to a packaged build
                check = {"snapshot": False, "error": repr(exc)}
            pictures.append(
                {
                    "source_sec": round(target[1], 3),
                    "frame": frame,
                    "captured": bool(requested and snapshot.is_file()),
                    **check,
                }
            )
        self.report["picture"] = pictures

    def flood(self, count: int, interval_ms: int = 10) -> Iterator[object]:
        """Send ``count`` distinct playhead messages at a fixed spacing, straight to the bridge."""
        sent = [0]
        timer = QTimer(self.window)
        timer.setTimerType(Qt.TimerType.PreciseTimer)
        timer.setInterval(interval_ms)

        def _send() -> None:
            self.bridge.set_playhead(100.0 + sent[0] * 0.04, True)
            sent[0] += 1
            if sent[0] >= count:
                timer.stop()

        timer.timeout.connect(_send)
        timer.start()
        try:
            yield self.wait_until(lambda: sent[0] >= count, 10_000)
        finally:
            timer.stop()
            timer.deleteLater()

    def _on_probe(self) -> None:
        """Watch the raw VLC clock: where a seek first shows up, and when it is on target.

        A landing is a jump of more than 1.5 s from the clock before the seek:
        playback itself moves far less inside one settle window.
        """
        player = self.window.player
        if not player.is_available():
            return
        now = time.perf_counter()
        current = player.get_time()
        newest = self._probe_records[-1] if self._probe_records else None
        if newest is not None and "trace" in newest:
            # Clock readings after the latest seek, with their distance from the target.
            trace = newest["trace"]
            if len(trace) < 12 and (not trace or trace[-1][1] != current):
                trace.append([round((now - newest["sent"]) * 1000.0), current])
        if current <= 0:
            return  # a reopen reports 0 for a moment
        for record in self._probe_records:
            if (record["jump_at"] is not None and record["landed_at"] is not None) or now > record["until"]:
                continue
            if record["jump_at"] is None and abs(current - record["before_ms"]) > 1500:
                record["jump_at"] = now
                record["jump_error_ms"] = current - record["target_ms"]
            if record["landed_at"] is None and abs(current - record["target_ms"]) <= 50:
                record["landed_at"] = now


class _RawSeekPlayer:
    """Diagnostic only: the seek a timeline scrub would need.

    ``set_time`` goes straight to libvlc, without reopening the media on the
    previous keyframe as ``VlcPreviewPlayer.set_time`` does. Everything else is
    the real player, so the clock and the picture path are unchanged. It
    reaches into a private attribute: it stays in this PoC and never in the app.
    """

    def __init__(self, inner):
        self._inner = inner

    def set_time(self, ms, unlock=False):
        if unlock:
            self._inner.unlock_full_playback()
        target = max(0, int(ms))
        core = getattr(self._inner, "_player", None)
        if core is not None:
            core.set_time(target)
        return target

    def __getattr__(self, name):
        return getattr(self._inner, name)


@contextlib.contextmanager
def _counting_reopens(player):
    """Diagnostic: count the media reloads VlcPreviewPlayer performs to serve a seek.

    Shadows two private methods on the instance for the duration. PoC only.
    """
    counts = {"restart": 0, "earlier": 0}
    originals = {}
    for name, key in (("_restart_from_ms", "restart"), ("_reopen_earlier_than_origin", "earlier")):
        originals[name] = getattr(player, name)

        def wrapped(*args, _original=originals[name], _key=key, **kwargs):
            counts[_key] += 1
            return _original(*args, **kwargs)

        setattr(player, name, wrapped)
    try:
        yield counts
    finally:
        for name in originals:
            delattr(player, name)


def _delivery(emitted: list[str], delivered: dict | None, frames: dict | None) -> dict[str, Any]:
    """What the page received for what Python sent."""
    received = delivered.get("result") if delivered and delivered.get("ok") else delivered
    return {
        "sent": len(emitted),
        "received": received.get("count") if isinstance(received, dict) else None,
        "js": received,
        "frame_rate": frames.get("result") if frames and frames.get("ok") else frames,
    }


def _seek_summary(records: list[dict[str, Any]]) -> dict[str, Any]:
    """How long seeks took and where they showed up. Errors are signed: negative is early."""
    jumps = [record for record in records if record["jump_at"] is not None]
    lands = [record for record in records if record["landed_at"] is not None]
    rests = [record for record in records if record.get("settled_error_ms") is not None]
    return {
        "seeks": len(records),
        "first_frame_ms": _stats([(record["jump_at"] - record["sent"]) * 1000.0 for record in jumps]),
        "first_frame_error_ms": _stats([float(record["jump_error_ms"]) for record in jumps]),
        "on_target": len(lands),
        "on_target_ms": _stats([(record["landed_at"] - record["sent"]) * 1000.0 for record in lands]),
        "rest_error_ms": _stats([float(record["settled_error_ms"]) for record in rests]),
        # Only the app path reloads the media to serve a seek.
        "media_reloads": sum(record.get("reloads", 0) for record in records),
        "first_seeks": [
            {
                key: record.get(key)
                for key in ("target_ms", "keyframe_ms", "before_ms", "reloads", "origin_ms", "settled_error_ms", "trace")
            }
            for record in records[:4]
        ],
    }


def _seek_points(duration: float, count: int, seed: int = 3) -> list[float]:
    """Seek targets spread over the timeline, far enough apart that a landing is unmistakable."""
    spacing = max(1.0, (duration - 10.0) / count)
    slots = [5.0 + index * spacing for index in range(count)]
    rng = random.Random(seed)
    rng.shuffle(slots)
    return [round(slot + rng.random(), 2) for slot in slots]


def _video_fps(video: str) -> float:
    import cv2

    return float(cv2.VideoCapture(video).get(cv2.CAP_PROP_FPS) or 30.0)


def _picture_check(video: str, snapshot: Path, frame: int, fps: float) -> dict[str, Any]:
    """Match the captured picture against the 11 decoded frames around the target.

    ``offset_frames`` is where the picture sits relative to the first frame at
    or after the seek time: 0 is exact, negative is early.
    """
    import cv2
    import numpy as np

    captured = cv2.imread(str(snapshot))
    if captured is None:
        return {"snapshot": False}
    radius = 5
    # Half a frame early is unambiguous: the first decoded frame is then frame - radius.
    start = max(0.0, (frame - radius - 0.5) / fps)
    probe = cv2.VideoCapture(video)
    width = int(probe.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(probe.get(cv2.CAP_PROP_FRAME_HEIGHT))
    probe.release()
    raw = subprocess.run(
        [
            get_ffmpeg_path(),
            "-hide_banner",
            "-loglevel",
            "error",
            "-ss",
            f"{start:.6f}",
            "-i",
            video,
            "-frames:v",
            str(radius * 2 + 1),
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "pipe:1",
        ],
        capture_output=True,
        timeout=30,
        check=False,
    ).stdout
    frame_bytes = width * height * 3
    count = len(raw) // frame_bytes
    if count == 0:
        return {"snapshot": True, "reference_frames": 0}
    gray = np.frombuffer(raw[: count * frame_bytes], dtype=np.uint8).reshape(count, height, width, 3).mean(axis=3)
    picture = cv2.cvtColor(captured, cv2.COLOR_BGR2RGB).mean(axis=2)
    if picture.shape != gray.shape[1:]:
        gray = np.stack([cv2.resize(item, picture.shape[::-1]) for item in gray])
    diffs = np.abs(gray - picture).mean(axis=(1, 2))
    best = int(np.argmin(diffs))
    return {
        "snapshot": True,
        "reference_frames": count,
        "offset_frames": best - radius,
        "diff_at_best": round(float(diffs[best]), 2),
        "diff_at_target": round(float(diffs[radius]), 2) if radius < count else None,
    }


def _verify_protocol(session: EditSession, before: EditProject, reply: dict[str, Any]) -> dict[str, Any]:
    """Compare what Python ended up with against what the scripted edits should produce.

    The page moved a cue, retyped it, split another, deleted a third, had a
    stale write rejected, then undid twice (the delete, the split) and redid
    once (the split).
    """
    steps = reply.get("steps") or {}
    ids = reply.get("ids") or {}
    cues = {cue.id: cue for cue in session.project.cues}
    old = {cue.id: cue for cue in before.cues}
    first, second, victim = ids.get("first"), ids.get("second"), ids.get("victim")
    mid = float(ids.get("mid") or 0.0)
    undo = steps.get("undo") or []
    tails = [cue for cue in session.project.cues if cue.start == round(mid, 3)]
    acks = [steps.get("move"), steps.get("text"), steps.get("split"), steps.get("delete"), *undo, steps.get("redo")]
    return {
        "acks_ok": all(bool(step.get("ok")) for step in acks if isinstance(step, dict)),
        "stale_write_rejected": isinstance(steps.get("stale"), dict)
        and not steps["stale"].get("ok")
        and steps["stale"].get("code") == "stale_revision",
        "move_kept": first in cues and cues[first].start == round(old[first].start + 1.0, 3),
        "text_kept": first in cues and cues[first].text == "时间轴 PoC：改过的台词",
        "split_back_after_redo": len(tails) == 1 and second in cues and cues[second].end == round(mid, 3),
        "delete_undone": victim in cues,
        "cue_count_plus_one": len(session.project.cues) == len(before.cues) + 1,
        "revision_is_7": session.revision == 7,
        "can_undo_can_redo": (session.can_undo, session.can_redo),
    }


class _MemoryCounters(ctypes.Structure):
    _fields_ = [
        ("cb", ctypes.c_ulong),
        ("PageFaultCount", ctypes.c_ulong),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
        ("PrivateUsage", ctypes.c_size_t),
    ]


def _memory_mb() -> dict[str, Any]:
    """Main process working set and private bytes."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.POINTER(_MemoryCounters), ctypes.c_ulong]
    counters = _MemoryCounters()
    counters.cb = ctypes.sizeof(_MemoryCounters)
    psapi.GetProcessMemoryInfo(kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb)
    return {"main_working_set_mb": round(counters.WorkingSetSize / 1048576, 1), "main_private_mb": round(counters.PrivateUsage / 1048576, 1)}


def _webengine_processes() -> dict[int, int]:
    """PID -> working set in bytes of every QtWebEngineProcess helper on the machine."""
    try:
        output = subprocess.run(
            ["tasklist", "/fi", "IMAGENAME eq QtWebEngineProcess.exe", "/fo", "csv", "/nh"],
            capture_output=True,
            timeout=20,
            check=False,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    found: dict[int, int] = {}
    for line in output.decode("mbcs", errors="ignore").splitlines():
        # "QtWebEngineProcess.exe","1234","Console","1","123,456 K"
        columns = [column.strip('"') for column in line.split('","')]
        if len(columns) >= 5 and columns[1].isdigit():
            kib = "".join(character for character in columns[4] if character.isdigit())
            found[int(columns[1])] = int(kib) * 1024 if kib else 0
    return found


def _child_processes() -> list[dict[str, Any]]:
    """Direct children of this process, with the Chromium role from their command line."""
    script = (
        "Get-CimInstance Win32_Process | Where-Object { $_.ParentProcessId -eq PID } | "
        "ForEach-Object { '{0}|{1}|{2}|{3}' -f $_.Name, $_.ProcessId, $_.WorkingSetSize, $_.CommandLine }"
    ).replace("PID", str(os.getpid()))
    try:
        output = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            timeout=30,
            check=False,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    found: list[dict[str, Any]] = []
    for line in output.decode("mbcs", errors="ignore").splitlines():
        name, _, rest = line.partition("|")
        pid, _, rest = rest.partition("|")
        working_set, _, command = rest.partition("|")
        role = command.split("--type=", 1)[1].split()[0] if "--type=" in command else ""
        found.append(
            {"name": name, "pid": pid, "mb": round(int(working_set) / 1048576, 1) if working_set.isdigit() else None, "role": role}
        )
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description="Web timeline editor proof of concept (standalone, not part of the app).")
    parser.add_argument("--self-test", action="store_true", help="run the measurement scenario, write a report, exit")
    parser.add_argument("--mode", choices=("single", "dual"), default="single", help="one full-length shot, or a recap-like cut list")
    parser.add_argument("--video", default="", help="use this video instead of a generated one")
    parser.add_argument("--duration", type=float, default=1200.0, help="length of the generated test video in seconds")
    parser.add_argument("--cues", type=int, default=1000, help="subtitle cues in single mode")
    parser.add_argument("--no-vlc", action="store_true", help="skip the player (layout and protocol only)")
    parser.add_argument("--report", default="", help="report JSON path (default dist/poc_timeline/report_<mode>.json)")
    args = parser.parse_args()

    if sys.platform == "win32":
        # Never leave a "python.exe has stopped working" dialog on the user's desktop.
        ctypes.windll.kernel32.SetErrorMode(0x8003)
    web_view.register_web_scheme()
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_DontCreateNativeWidgetSiblings, True)
    app = QApplication(sys.argv)

    asset_dir = get_resource_path("resources/web_editor")
    if not os.path.isfile(os.path.join(asset_dir, "index.html")):
        print(f"web editor is not built: {asset_dir} (run `npm run build` in web_editor/)")
        return 2

    if args.video:
        video = str(Path(args.video).resolve())
        duration = args.duration
    else:
        video = str(ensure_test_video(Path(tempfile.gettempdir()) / "videoseek_poc_timeline" / f"test_{args.duration:.0f}s.mp4", args.duration))
        duration = args.duration
    project = build_dual_project(video) if args.mode == "dual" else build_single_project(video, duration, args.cues)
    if timeline_to_source(project.clips, project.duration / 2.0) is None:
        # A fixture whose shots do not tile the timeline measures nothing.
        print(f"bad {args.mode} fixture: no shot at the middle of a {project.duration:.1f}s timeline")
        return 2
    session = EditSession(project)
    bridge = TimelineBridge(session)
    sync = TimelinePlaybackSync(None)
    # Before the page exists: Chromium's helper processes start with it.
    baseline = _webengine_processes() if args.self_test else {}
    window = _PoCWindow(bridge, sync, asset_dir=asset_dir, passive=args.self_test)

    out_dir = _REPO_ROOT / "dist" / "poc_timeline"
    if not args.self_test:
        window.show()
        if not args.no_vlc:
            bind_timeline(bridge, sync)
            sync.set_player(window.player)
            sync.start(session.project, 0.0)
        print("PoC window open. Wheel scrolls, Ctrl+wheel zooms, drag a cue, double-click to edit, Ctrl+Z undo.")
        return app.exec()

    report: dict[str, Any] = {
        "mode": args.mode,
        "ok": False,
        "env": {
            "pyside6": __import__("PySide6").__version__,
            "python": sys.version.split()[0],
            "qt_platform": app.platformName(),
            "web_asset_dir": asset_dir,
        },
        "page": {},
        "latency": {},
        "state": {},
        "bench": {},
        "protocol": {},
        "delivery": {},
        "seek": {"modes": {}},
        "cut_switch": {},
        "picture": [],
        "layout": {},
    }
    harness = _SelfTest(
        window, report, out_dir / f"shots_{args.mode}", budget_sec=DUAL_BUDGET_SEC if args.mode == "dual" else SCENARIO_BUDGET_SEC
    )

    def _done(result: dict[str, Any]) -> None:
        result["shots"] = list(harness.shots)
        helpers = {pid: size for pid, size in _webengine_processes().items() if pid not in baseline}
        result["memory"] = {
            **_memory_mb(),
            "webengine_processes": len(helpers),
            "webengine_working_set_mb": round(sum(helpers.values()) / 1048576, 1),
            "children": _child_processes(),
        }
        result["exit_code"] = 0 if result.get("ok") and result.get("page", {}).get("ready") else 1
        target = Path(args.report) if args.report else out_dir / f"report_{args.mode}.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        shown = {key: result[key] for key in ("ok", "latency", "bench", "delivery", "playback", "seek", "cut_switch", "picture", "memory", "error") if key in result}
        shown["protocol"] = result.get("protocol", {}).get("python_checks")
        print(json.dumps(shown, ensure_ascii=False, indent=2))
        print(f"report: {target}")
        window.close()
        app.exit(result["exit_code"])

    harness.start(_done)
    window.show()
    if not args.no_vlc:
        bind_timeline(bridge, sync)
        sync.set_player(window.player)
        sync.start(session.project, 0.0)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
