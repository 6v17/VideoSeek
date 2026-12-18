"""Keeps one VlcPreviewPlayer on the timeline clock.

Reads the player clock on a timer, maps it through ``TimelineClock`` and
publishes the playhead. Transport requests arrive as timeline seconds and are
translated into the shot + source time the player needs. When the next shot
does not continue in the source (a recap cut list jumps around one file), the
clock asks for a seek instead of pretending the clock is continuous.
"""

from __future__ import annotations

import time
from typing import Callable

from PySide6.QtCore import QObject, Qt, QTimer, Signal

from src.app.logging_utils import get_logger
from src.domain.edit_project import ClockStep, EditProject, TimelineClock
from ui.playback.preview_keyboard import resolve_display_time_ms

logger = get_logger("timeline_playback")

PLAYHEAD_INTERVAL_MS = 33
# libvlc refreshes the time it reports only about every 250 ms. Between readings
# the clock runs forward from the last one, and is held if none comes for a while.
READING_INTERVAL_MS = 250.0
MAX_EXTRAPOLATE_MS = 600.0
# A reading this close to the running estimate is absorbed smoothly; a larger
# gap is a seek or a stall, and snaps.
DRIFT_SMOOTH_MS = 250.0


class TimelinePlaybackSync(QObject):
    playhead = Signal(float, bool)  # timeline seconds, playing
    cut_requested = Signal(float, float, str)  # timeline seconds, source seconds, source

    def __init__(self, player, parent=None, *, now_ms: Callable[[], float] | None = None):
        super().__init__(parent)
        self._player = player
        self._now_ms = now_ms or (lambda: time.perf_counter() * 1000.0)
        self._clock = TimelineClock()
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.setInterval(PLAYHEAD_INTERVAL_MS)
        self._timer.timeout.connect(self._tick)
        self._pending_seek_ms: int | None = None
        self._source = ""
        self._duration_sec = 0.0
        self._timeline_sec = 0.0
        self._at_end = False
        self._anchor_ms = -1  # last libvlc reading, -1 until one is trusted
        self._anchor_at_ms = 0.0
        self._drift_ms = 0.0

    def set_player(self, player) -> None:
        """Bind the VlcPreviewPlayer this clock reads and seeks."""
        self._player = player
        self._source = ""
        self._resync()

    @property
    def player(self):
        return self._player

    @property
    def timeline_sec(self) -> float:
        """Last playhead position published on the timeline clock."""
        return self._timeline_sec

    def start(self, project: EditProject, timeline_sec: float = 0.0) -> None:
        """Bind a project, open the media at a timeline position, start the playhead timer."""
        self._clock.set_clips(project.clips)
        self._duration_sec = project.duration
        self._source = ""
        self.seek(timeline_sec)
        self._timer.start()

    def stop(self) -> None:
        self._timer.stop()

    def seek(self, timeline_sec: float) -> int | None:
        """Land the player on a timeline position. Returns the source ms asked for."""
        timeline_sec = max(0.0, float(timeline_sec))
        target = self._clock.seek(timeline_sec)
        if target is None:
            return None
        clip, source_sec = target
        was_at_end, self._at_end = self._at_end, False
        self._timeline_sec = timeline_sec
        self._pending_seek_ms = int(round(source_sec * 1000.0))
        self._resync()
        if clip.source != self._source or was_at_end:
            self._source = clip.source
            self._player.play(clip.source, source_sec, None)
            return self._pending_seek_ms
        self._pending_seek_ms = self._seek_player(self._pending_seek_ms)
        return self._pending_seek_ms

    def set_playing(self, playing: bool) -> bool:
        if not playing:
            self._player.pause()
            self._resync()
            return True
        if self._at_end:
            # Resuming at the end restarts the media, so the clock restarts too.
            self._at_end = False
            self._clock.seek(0.0)
        if self._player.is_playing() or self._player.resume():
            self._resync()
            return True
        return self.seek(self._timeline_sec) is not None

    def _jump(self, timeline_sec: float) -> None:
        """Cross into a shot that does not continue in the source."""
        target = self._clock.seek(timeline_sec)
        if target is None:
            return
        clip, source_sec = target
        self._timeline_sec = timeline_sec
        self.cut_requested.emit(timeline_sec, source_sec, clip.source)
        self._pending_seek_ms = int(round(source_sec * 1000.0))
        self._resync()
        if clip.source != self._source:
            self._source = clip.source
            self._player.play(clip.source, source_sec, None)
            return
        self._pending_seek_ms = self._seek_player(self._pending_seek_ms)

    def _seek_player(self, target_ms: int) -> int:
        """Scrub seek when the player has one; the plain seek otherwise."""
        scrub = getattr(self._player, "set_time_scrub", None)
        landed = (
            scrub(target_ms, unlock=True)
            if callable(scrub)
            else self._player.set_time(target_ms, unlock=True)
        )
        return max(0, landed) if isinstance(landed, int) else target_ms

    def _resync(self) -> None:
        """Take the next player reading as is: a seek, pause or resume just happened."""
        self._anchor_ms = -1
        self._drift_ms = 0.0

    def _elapsed_ms(self, now_ms: float) -> float:
        return max(0.0, min(now_ms - self._anchor_at_ms, MAX_EXTRAPOLATE_MS))

    def _sample_ms(self, playing: bool) -> int:
        """Player clock, kept moving between libvlc's coarse readings.

        Read straight, the clock would make the playhead jump four times a
        second. So it runs forward from the last reading and re-anchors when
        the next one arrives. A small difference there is absorbed over the
        following interval rather than stepped, so the playhead never backs up.
        """
        reading_ms = int(self._player.get_time())
        if reading_ms < 0 or (reading_ms == 0 and self._anchor_ms > 0):
            reading_ms = self._anchor_ms  # nothing to go by yet (a reopen): run on
        now_ms = self._now_ms()
        if reading_ms != self._anchor_ms or not playing:
            fresh = self._anchor_ms >= 0
            elapsed = self._elapsed_ms(now_ms) if playing and fresh else 0.0
            drift = float(reading_ms - self._anchor_ms) - elapsed if fresh else 0.0
            self._drift_ms = drift if abs(drift) <= DRIFT_SMOOTH_MS else 0.0
            self._anchor_ms, self._anchor_at_ms = reading_ms, now_ms
        elapsed = self._elapsed_ms(now_ms) if playing and self._anchor_ms >= 0 else 0.0
        estimate = self._anchor_ms + elapsed
        if playing and self._drift_ms:
            estimate -= self._drift_ms * max(0.0, 1.0 - elapsed / READING_INTERVAL_MS)
        return int(round(estimate))

    def _tick(self) -> None:
        player = self._player
        if player is None or not player.is_available():
            return
        playing = bool(player.is_playing())
        current_ms, self._pending_seek_ms = resolve_display_time_ms(self._sample_ms(playing), self._pending_seek_ms)
        if self._at_end:
            if not playing:
                self.playhead.emit(self._duration_sec, False)
                return
            # A resume after the end restarts the media from its first frame.
            self._at_end = False
            self._clock.seek(0.0)
            self._resync()
            current_ms = 0
        step = self._clock.step(current_ms / 1000.0)
        if step.seek_to is not None:
            if playing:
                self._jump(step.seek_to)
                step = ClockStep(self._timeline_sec, seek_to=step.seek_to)
        elif step.ended:
            self._at_end = True
            step = ClockStep(self._duration_sec, ended=True)
        self._timeline_sec = step.timeline_sec
        self.playhead.emit(step.timeline_sec, playing)


def bind_timeline(bridge, sync: "TimelinePlaybackSync") -> None:
    """Wire transport requests one way and the playhead the other."""
    bridge.seek_requested.connect(sync.seek)
    bridge.play_requested.connect(sync.set_playing)
    sync.playhead.connect(bridge.set_playhead)
