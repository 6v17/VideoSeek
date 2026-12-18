"""Timeline bridge protocol and VLC clock sync, with Qt only (no WebEngine, no VLC)."""

import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from PySide6.QtCore import QObject  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from src.domain.edit_project import EditProject, SubtitleCue, TimelineClip  # noqa: E402
from src.services.edit_project_service import EditSession  # noqa: E402
from ui.timeline.playback_sync import TimelinePlaybackSync, bind_timeline  # noqa: E402
from ui.timeline.timeline_bridge import TimelineBridge  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _project(clips=None, cues=None):
    clips = clips or (TimelineClip(id="v1", source="a.mp4", tl_in=0.0, src_in=0.0, src_out=100.0),)
    cues = cues or (
        SubtitleCue(id=1, start=10.0, end=14.0, text="line 1"),
        SubtitleCue(id=2, start=20.0, end=24.0, text="line 2"),
    )
    return EditProject(clips=tuple(clips), cues=tuple(cues), next_cue_id=3)


class _Sink(QObject):
    def __init__(self, signal):
        super().__init__()
        self.messages: list[dict] = []
        signal.connect(self._on_message)

    def _on_message(self, raw: str):
        self.messages.append(json.loads(raw))

    def of_type(self, kind):
        return [message for message in self.messages if message.get("type") == kind]

    def wait_reply(self, request_id):
        return [message for message in self.messages if message.get("type") == "reply" and message.get("id") == request_id]


class _FakePlayer:
    """Just the VlcPreviewPlayer surface the clock uses. ``drift`` keeps set_time from landing."""

    def __init__(self, length_ms=100_000, *, drift=False):
        self.length_ms = length_ms
        self.time_ms = 0
        self.playing = False
        self.drift = drift
        self.calls: list[tuple] = []

    def is_available(self):
        return True

    def play(self, path, start_sec, stop_sec=None):
        self.calls.append(("play", path, start_sec, stop_sec))
        self.time_ms = 0 if self.drift else int(round(start_sec * 1000.0))
        self.playing = True
        return True

    def set_time(self, ms, unlock=False):
        self.calls.append(("set_time", ms))
        if not self.drift:
            self.time_ms = int(ms)
        return int(ms)

    def get_time(self):
        return self.time_ms

    def is_playing(self):
        return self.playing

    def pause(self):
        self.playing = False

    def resume(self):
        self.playing = True
        return True


def _cut_list():
    # a 0-10 | b 10-15 | c 15-20 | d 20-22 (b and c continue in the source; d does not).
    return (
        TimelineClip("a", "a.mp4", 0.0, 10.0, 20.0),
        TimelineClip("b", "a.mp4", 10.0, 40.0, 45.0),
        TimelineClip("c", "a.mp4", 15.0, 45.0, 50.0),
        TimelineClip("d", "a.mp4", 20.0, 10.0, 12.0),
    )


class _PlayheadLog(QObject):
    def __init__(self, sync):
        super().__init__()
        self.rows: list[tuple[float, bool]] = []
        sync.playhead.connect(self._on_playhead)

    def _on_playhead(self, timeline_sec, playing):
        self.rows.append((timeline_sec, playing))


def _started(player, timeline_sec):
    """A clock that has opened the cut list and seen its seek land (pending cleared)."""
    sync = TimelinePlaybackSync(player)
    log = _PlayheadLog(sync)
    sync.start(_project(_cut_list()), timeline_sec)
    sync._tick()
    log.rows.clear()
    return sync, log


# ---- bridge protocol ----


def test_ready_pushes_hello_and_state(app):
    bridge = TimelineBridge(EditSession(_project()))
    sink = _Sink(bridge.message_ready)
    bridge.post_message(json.dumps({"type": "ready"}))
    assert [message["type"] for message in sink.messages] == ["hello", "state"]
    assert sink.messages[0]["protocol"] == 1
    state = sink.messages[1]
    assert (state["revision"], state["duration"], len(state["cues"])) == (0, 100.0, 2)


def test_echo_answers_the_same_id(app):
    bridge = TimelineBridge(EditSession(_project()))
    sink = _Sink(bridge.message_ready)
    bridge.post_message('{"type": "echo", "id": 9}')
    bridge.post_message('{"type": "echo_request", "id": 10}')
    bridge.post_message('{"type": "reply", "id": 11, "ok": true, "result": {"ms": 1}}')
    # Only the page's echo is answered; requests and their replies pass through.
    assert sink.messages == [
        {"type": "echo_reply", "id": 9},
        {"type": "error", "code": "unknown_type", "detail": "echo_request"},
    ]


def test_commit_is_acknowledged_then_state_follows(app):
    session = EditSession(_project())
    bridge = TimelineBridge(session)
    sink = _Sink(bridge.message_ready)
    bridge.post_message(json.dumps({"type": "commit", "op_id": "op1", "base_revision": 0, "kind": "set_text", "cue_id": 1, "text": "changed"}))
    assert [message["type"] for message in sink.messages] == ["ack", "state"]
    ack = sink.messages[0]
    assert (ack["op_id"], ack["ok"], ack["revision"], ack["cue_ids"]) == ("op1", True, 1, [1])
    assert sink.messages[1]["cues"][0]["text"] == "changed"


def test_rejected_commit_gets_an_ack_and_no_state(app):
    session = EditSession(_project())
    session.commit({"kind": "set_text", "cue_id": 1, "text": "first"})
    bridge = TimelineBridge(session)
    sink = _Sink(bridge.message_ready)
    bridge.post_message(json.dumps({"type": "commit", "op_id": "late", "base_revision": 0, "kind": "set_text", "cue_id": 1, "text": "stale"}))
    bridge.post_message(json.dumps({"type": "commit", "op_id": "bad", "base_revision": 1, "kind": "set_text", "cue_id": 99, "text": "x"}))
    assert [message["type"] for message in sink.messages] == ["ack", "ack"]
    assert (sink.messages[0]["ok"], sink.messages[0]["code"]) == (False, "stale_revision")
    assert (sink.messages[1]["ok"], sink.messages[1]["code"]) == (False, "not_found")
    assert session.project.cues[0].text == "first"


def test_undo_redo_preview_and_transport(app):
    session = EditSession(_project())
    bridge = TimelineBridge(session)
    sink = _Sink(bridge.message_ready)
    seeks: list[float] = []
    plays: list[bool] = []
    bridge.seek_requested.connect(seeks.append)
    bridge.play_requested.connect(plays.append)

    bridge.post_message(json.dumps({"type": "preview", "seq": 4, "cue_id": 1, "start": 12.04, "end": 16.04, "snap_sec": 0.1, "anchors": [12.0]}))
    bridge.post_message(json.dumps({"type": "commit", "op_id": "a", "base_revision": 0, "kind": "set_text", "cue_id": 2, "text": "edited"}))
    bridge.post_message(json.dumps({"type": "undo", "op_id": "u"}))
    bridge.post_message(json.dumps({"type": "redo", "op_id": "r"}))
    bridge.post_message('{"type": "seek", "t": 33.5}')
    bridge.post_message('{"type": "seek", "t": "nan"}')
    bridge.post_message('{"type": "set_playing", "playing": true}')

    preview = sink.of_type("preview_result")[0]
    assert (preview["ok"], preview["start"], preview["snapped"]) == (True, 12.0, 12.0)
    undos = [message for message in sink.of_type("ack") if message["kind"] in ("undo", "redo")]
    assert [(message["kind"], message["ok"], message["revision"]) for message in undos] == [("undo", True, 2), ("redo", True, 3)]
    assert seeks == [33.5]
    assert plays == [True]
    # A preview never changes state: the move is not in any pushed state.
    assert all(state["cues"][0]["start"] == 10.0 for state in sink.of_type("state"))


def test_bad_input_never_raises(app):
    bridge = TimelineBridge(EditSession(_project()))
    sink = _Sink(bridge.message_ready)
    for raw in ("not json", "[1, 2]", "null", '{"type": "seek", "t": null}', json.dumps({"type": "frobnicate"})):
        bridge.post_message(raw)
    bridge.post_message(json.dumps({"type": "commit", "kind": "delete", "cue_ids": "oops"}))
    assert sink.of_type("error") == [{"type": "error", "code": "unknown_type", "detail": "frobnicate"}]
    assert sink.of_type("ack")[0]["ok"] is False


def test_request_and_playhead_dedupe(app):
    bridge = TimelineBridge(EditSession(_project()))
    sink = _Sink(bridge.message_ready)
    bridge.set_playhead(1.0004, True)
    bridge.set_playhead(1.0004, True)
    bridge.set_playhead(1.0004, False)
    request_id = bridge.request("latency", {"count": 5})
    assert sink.of_type("playhead") == [
        {"type": "playhead", "t": 1.0, "playing": True},
        {"type": "playhead", "t": 1.0, "playing": False},
    ]
    assert sink.of_type("request") == [{"type": "request", "id": request_id, "kind": "latency", "params": {"count": 5}}]


# ---- playback clock ----


def test_start_opens_the_media_at_the_timeline_position(app):
    player = _FakePlayer()
    sync = TimelinePlaybackSync(player)
    sync.start(_project(_cut_list()), 12.0)
    assert player.calls == [("play", "a.mp4", 42.0, None)]
    assert sync.timeline_sec == 12.0
    sync.stop()


def test_tick_maps_the_player_clock_onto_the_timeline(app):
    player = _FakePlayer()
    sync, log = _started(player, 12.0)
    player.time_ms = 43_500
    sync._tick()
    assert log.rows == [(13.5, True)]


def test_boundary_inside_one_source_span_just_rolls(app):
    player = _FakePlayer()
    sync, log = _started(player, 12.0)
    cuts: list[tuple] = []
    sync.cut_requested.connect(lambda *args: cuts.append(args))
    player.time_ms = 45_200
    sync._tick()
    assert log.rows == [(15.2, True)]
    assert cuts == []
    assert all(call[0] == "play" for call in player.calls)


def test_boundary_across_a_cut_jumps_the_player(app):
    player = _FakePlayer()
    sync, log = _started(player, 12.0)
    cuts: list[tuple] = []
    sync.cut_requested.connect(lambda *args: cuts.append(args))
    player.time_ms = 50_050
    sync._tick()
    assert cuts == [(20.0, 10.0, "a.mp4")]
    assert ("set_time", 10_000) in player.calls
    assert log.rows[-1] == (20.0, True)
    player.time_ms = 10_400
    sync._tick()
    assert log.rows[-1] == (20.4, True)


def test_end_holds_the_playhead_until_a_seek(app):
    player = _FakePlayer()
    sync, log = _started(player, 21.0)
    player.time_ms = 12_100
    sync._tick()
    player.playing = False
    player.time_ms = 0  # VLC reports 0 after the media ends
    sync._tick()
    assert log.rows == [(22.0, True), (22.0, False)]
    # Resuming from the end restarts from the first frame.
    sync.set_playing(True)
    assert log.rows[-1] == (22.0, False)
    assert sync.timeline_sec == 22.0
    sync._tick()
    assert log.rows[-1] == (0.0, True)


def test_pending_seek_keeps_the_playhead_on_target(app):
    player = _FakePlayer(drift=True)
    sync = TimelinePlaybackSync(player)
    log = _PlayheadLog(sync)
    sync.start(_project(_cut_list()), 12.0)
    sync.seek(3.0)
    player.time_ms = 42_000  # the player has not moved yet
    sync._tick()
    assert log.rows == [(3.0, True)]


def test_bind_timeline_carries_transport_both_ways(app):
    bridge = TimelineBridge(EditSession(_project(_cut_list())))
    player = _FakePlayer()
    sync = TimelinePlaybackSync(player)
    bind_timeline(bridge, sync)
    sink = _Sink(bridge.message_ready)
    sync.start(_project(_cut_list()), 0.0)
    sync._tick()
    sink.messages.clear()
    bridge.post_message('{"type": "seek", "t": 13.0}')
    assert ("set_time", 43_000) in player.calls
    player.time_ms = 43_500
    sync._tick()
    assert sink.of_type("playhead") == [{"type": "playhead", "t": 13.5, "playing": True}]
    bridge.post_message('{"type": "set_playing", "playing": false}')
    assert player.playing is False


def test_timeline_uses_the_scrub_seek_when_the_player_has_one(app):
    class _ScrubPlayer(_FakePlayer):
        def __init__(self):
            super().__init__()
            self.scrubs: list[tuple] = []

        def set_time_scrub(self, ms, unlock=False):
            self.scrubs.append((ms, unlock))
            self.time_ms = int(ms)
            return int(ms)

    player = _ScrubPlayer()
    sync = TimelinePlaybackSync(player)
    sync.start(_project(_cut_list()), 12.0)
    assert player.calls == [("play", "a.mp4", 42.0, None)]
    sync.seek(13.0)
    # Same source: the scrub path takes it, and the plain seek is not touched.
    assert player.scrubs == [(43_000, True)]
    assert player.calls == [("play", "a.mp4", 42.0, None)]
    assert player.time_ms == 43_000
    sync.stop()


def test_seek_outside_the_timeline_is_ignored(app):
    player = _FakePlayer()
    sync = TimelinePlaybackSync(player)
    sync.start(_project(_cut_list()), 0.0)
    assert sync.seek(99.0) is None
    assert ("set_time", 0) not in player.calls


class _Clock:
    """Monotonic milliseconds, moved by the test."""

    def __init__(self):
        self.ms = 0.0

    def __call__(self):
        return self.ms


def _running(clock, _ticks=()):
    player = _FakePlayer()
    sync = TimelinePlaybackSync(player, now_ms=clock)
    log = _PlayheadLog(sync)
    sync.start(_project(_cut_list()), 12.0)
    sync._tick()
    return player, sync, log


def test_playhead_runs_between_libvlc_readings(app):
    # libvlc reports a new time only every ~250 ms: the playhead must not step at 4 Hz.
    clock = _Clock()
    player, sync, log = _running(clock)
    for offset in (50, 100, 150):
        clock.ms = float(offset)
        sync._tick()
    player.time_ms = 0  # a reopen reports 0 for a moment
    clock.ms = 200.0
    sync._tick()
    assert [row[0] for row in log.rows] == [12.0, 12.05, 12.1, 12.15, 12.2]


def test_a_small_drift_is_absorbed_instead_of_stepping_back(app):
    clock = _Clock()
    player, sync, log = _running(clock)
    clock.ms = 250.0
    player.time_ms = 42_240  # the estimate ran on to 42.250; the reading is 10 ms behind it
    sync._tick()
    clock.ms = 375.0
    sync._tick()
    clock.ms = 500.0
    sync._tick()
    assert [row[0] for row in log.rows] == [12.0, 12.25, 12.37, 12.49]


def test_extrapolation_is_capped_and_a_real_jump_snaps(app):
    clock = _Clock()
    player, sync, log = _running(clock)
    clock.ms = 5000.0  # no fresh reading for 5 s
    sync._tick()
    assert log.rows[-1] == (12.6, True)
    player.time_ms = 43_900  # the reading jumped ahead: take it as is
    sync._tick()
    assert log.rows[-1] == (13.9, True)


def test_a_short_backward_seek_lands_on_its_target(app):
    clock = _Clock()
    player, sync, log = _running(clock)
    clock.ms = 100.0
    sync.seek(11.9)  # only 100 ms back: it must land there, not glide
    sync._tick()
    assert log.rows[-1] == (11.9, True)
