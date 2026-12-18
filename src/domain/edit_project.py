"""Edit project model and clock mapping for the timeline editor.

Two clocks. The timeline clock is a position in the final cut; the source clock
is a position inside one source media file. Picture clips map a source range
onto the timeline (packed in shot order, no gaps kept); subtitle cues live on
the timeline clock only. Pure data and math: no Qt, VLC, or file I/O here.
"""

from __future__ import annotations

import bisect
import math
from dataclasses import dataclass, replace
from typing import Any, Mapping, Sequence

# Shortest cue the editor accepts: one frame at 25 fps.
MIN_CUE_SEC = 0.04
# Source ranges this close count as one continuous span across neighbouring clips.
CONTIGUOUS_SEC = 0.001
# Timeline positions are rounded to this. 11.3 - 7.3 is not 4.0 in binary, and an
# unrounded tail made the next shot start a hair after the previous one ended,
# which left no shot at the boundary.
POSITION_DECIMALS = 6


def to_seconds(value: Any, label: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} must be a number") from exc
    if not math.isfinite(number):
        raise ValueError(f"{label} must be finite")
    return number


@dataclass(frozen=True)
class TimelineClip:
    """One picture shot: ``source[src_in:src_out]`` placed at ``tl_in``.

    Playback speed is always 1.0, so the timeline end is derived, never stored.
    """

    id: str
    source: str
    tl_in: float
    src_in: float
    src_out: float

    @property
    def tl_out(self) -> float:
        return round(self.tl_in + (self.src_out - self.src_in), POSITION_DECIMALS)

    @property
    def duration(self) -> float:
        return self.src_out - self.src_in

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "source": self.source,
            "tl_in": self.tl_in,
            "tl_out": self.tl_out,
            "src_in": self.src_in,
            "src_out": self.src_out,
        }

    @classmethod
    def from_dict(cls, item: Mapping[str, Any]) -> "TimelineClip":
        clip = cls(
            id=str(item.get("id") or ""),
            source=str(item.get("source") or ""),
            tl_in=to_seconds(item.get("tl_in"), "tl_in"),
            src_in=to_seconds(item.get("src_in"), "src_in"),
            src_out=to_seconds(item.get("src_out"), "src_out"),
        )
        if clip.src_out <= clip.src_in:
            raise ValueError("clip source range must be positive")
        return clip


def pack_clips_on_timeline(clips: Sequence[TimelineClip]) -> tuple[TimelineClip, ...]:
    """Place shots end to end. Positions are derived from shot order."""
    packed: list[TimelineClip] = []
    cursor = 0.0
    for clip in clips:
        placed = replace(clip, tl_in=cursor)
        packed.append(placed)
        cursor = placed.tl_out
    return tuple(packed)


@dataclass(frozen=True)
class SubtitleCue:
    id: int
    start: float
    end: float
    text: str
    speaker: str = ""

    @property
    def duration(self) -> float:
        return self.end - self.start

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "start": self.start,
            "end": self.end,
            "text": self.text,
            "speaker": self.speaker,
        }

    @classmethod
    def from_dict(cls, item: Mapping[str, Any]) -> "SubtitleCue":
        start = to_seconds(item.get("start"), "start")
        end = to_seconds(item.get("end"), "end")
        return cls(
            id=int(item.get("id")),
            start=start,
            end=max(start, end),
            text=str(item.get("text") or ""),
            speaker=str(item.get("speaker") or ""),
        )


@dataclass(frozen=True)
class EditProject:
    """Everything the timeline editor shows. ``clips`` are packed, ``cues`` sorted by start."""

    clips: tuple[TimelineClip, ...] = ()
    cues: tuple[SubtitleCue, ...] = ()
    # Ids are handed out in order and never reused, so a deleted cue cannot be
    # confused with a later one by an in-flight message.
    next_cue_id: int = 1

    @property
    def duration(self) -> float:
        return self.clips[-1].tl_out if self.clips else 0.0

    def with_cues(self, cues: Sequence[SubtitleCue], next_cue_id: int) -> "EditProject":
        return EditProject(
            clips=self.clips,
            cues=tuple(sorted(cues, key=lambda cue: (cue.start, cue.id))),
            next_cue_id=max(int(next_cue_id), 1),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "clips": [clip.to_dict() for clip in self.clips],
            "cues": [cue.to_dict() for cue in self.cues],
            "next_cue_id": self.next_cue_id,
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "EditProject":
        clips = sorted(
            (TimelineClip.from_dict(item) for item in payload.get("clips") or []),
            key=lambda clip: (clip.tl_in, clip.src_in),
        )
        cues = tuple(
            sorted(
                (SubtitleCue.from_dict(item) for item in payload.get("cues") or []),
                key=lambda cue: (cue.start, cue.id),
            )
        )
        highest = max((cue.id for cue in cues), default=0)
        try:
            next_id = int(payload.get("next_cue_id") or 1)
        except (TypeError, ValueError):
            next_id = 1
        # A hand-edited tl_in never wins over the layout: repack from shot order.
        return cls(
            clips=pack_clips_on_timeline(clips),
            cues=cues,
            next_cue_id=max(next_id, highest + 1, 1),
        )


def clip_at(clips: Sequence[TimelineClip], timeline_sec: float) -> TimelineClip | None:
    """Shot under a timeline position, or None in the gaps / past the end."""
    starts = [clip.tl_in for clip in clips]
    index = bisect.bisect_right(starts, timeline_sec) - 1
    if index < 0:
        return None
    clip = clips[index]
    return clip if timeline_sec < clip.tl_out else None


def timeline_to_source(clips: Sequence[TimelineClip], timeline_sec: float) -> tuple[str, float] | None:
    """Source media and source time under a timeline position."""
    clip = clip_at(clips, timeline_sec)
    if clip is None:
        return None
    return clip.source, clip.src_in + (timeline_sec - clip.tl_in)


@dataclass(frozen=True)
class ClockStep:
    """One reading of the player clock, mapped onto the timeline."""

    timeline_sec: float
    # Timeline position the player must jump to next, when the shots do not
    # continue in the source. None means the clock can simply keep running.
    seek_to: float | None = None
    ended: bool = False


class TimelineClock:
    """Maps the player's source clock onto the timeline while media plays.

    The same source range can sit on the timeline twice, so a source time is
    ambiguous without knowing which shot is active. ``seek`` picks the shot a
    timeline position belongs to; ``step`` follows the player clock from there.
    """

    def __init__(self, clips: Sequence[TimelineClip] | None = None):
        self.set_clips(clips or ())

    def set_clips(self, clips: Sequence[TimelineClip]) -> None:
        self._clips: tuple[TimelineClip, ...] = tuple(sorted(clips, key=lambda clip: clip.tl_in))
        self._active = -1

    @property
    def active_clip(self) -> TimelineClip | None:
        if 0 <= self._active < len(self._clips):
            return self._clips[self._active]
        return None

    def seek(self, timeline_sec: float) -> tuple[TimelineClip, float] | None:
        """Shot to play for a timeline position, and the source time to land on."""
        index = self._index_at(timeline_sec)
        if index < 0:
            return None
        self._active = index
        clip = self._clips[index]
        return clip, round(clip.src_in + (timeline_sec - clip.tl_in), 3)

    def _index_at(self, timeline_sec: float) -> int:
        starts = [clip.tl_in for clip in self._clips]
        index = bisect.bisect_right(starts, timeline_sec) - 1
        if index < 0 or timeline_sec >= self._clips[index].tl_out:
            return -1
        return index

    def step(self, source_sec: float) -> ClockStep:
        clips = self._clips
        index = self._active
        if index < 0 or index >= len(clips):
            return ClockStep(0.0, ended=not clips)
        clip = clips[index]
        if source_sec < clip.src_in:
            # Clock is still behind a pending seek; hold the playhead at the shot start.
            return ClockStep(round(clip.tl_in, 3))
        while source_sec >= clip.src_out:
            following = index + 1
            if following >= len(clips):
                return ClockStep(round(clip.tl_out, 3), ended=True)
            nxt = clips[following]
            if nxt.source != clip.source or abs(nxt.src_in - clip.src_out) > CONTIGUOUS_SEC:
                return ClockStep(round(clip.tl_out, 3), seek_to=round(nxt.tl_in, 3))
            index, clip = following, nxt
            self._active = index
        self._active = index
        # Millisecond readings: the playhead should not jitter on float tails.
        return ClockStep(round(clip.tl_in + (source_sec - clip.src_in), 3))
