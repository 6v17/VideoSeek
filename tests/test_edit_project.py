"""Edit project model and clock mapping (pure, headless)."""

import pytest

from src.domain.edit_project import (
    EditProject,
    SubtitleCue,
    TimelineClip,
    TimelineClock,
    clip_at,
    pack_clips_on_timeline,
    timeline_to_source,
)


def _clip(clip_id, src_in, src_out, source="a.mp4"):
    return TimelineClip(id=clip_id, source=source, tl_in=0.0, src_in=src_in, src_out=src_out)


@pytest.fixture
def clips():
    # Timeline: a 0-10 | b 10-15 | c 15-20 | d 20-22. b and c continue in the source
    # (45 follows 45); d reuses the opening of a and does not continue after c.
    return pack_clips_on_timeline([_clip("a", 10, 20), _clip("b", 40, 45), _clip("c", 45, 50), _clip("d", 10, 12)])


def test_pack_derives_positions_from_shot_order():
    packed = pack_clips_on_timeline([_clip("a", 10, 20, "x.mp4"), _clip("b", 40, 45), _clip("c", 5, 6, "y.mp4")])
    assert [(clip.id, clip.tl_in, clip.tl_out) for clip in packed] == [
        ("a", 0.0, 10.0),
        ("b", 10.0, 15.0),
        ("c", 15.0, 16.0),
    ]


def test_clip_at_and_timeline_to_source(clips):
    assert clip_at(clips, 12.0).id == "b"
    assert timeline_to_source(clips, 12.0) == ("a.mp4", 42.0)
    # Past the last frame there is no shot.
    assert clip_at(clips, 22.0) is None
    assert timeline_to_source(clips, 22.0) is None


def test_from_dict_repacks_a_hand_edited_position():
    project = EditProject.from_dict(
        {
            "clips": [
                {"id": "a", "source": "a.mp4", "tl_in": 0.0, "src_in": 10.0, "src_out": 20.0},
                {"id": "b", "source": "a.mp4", "tl_in": 900.0, "src_in": 40.0, "src_out": 45.0},
            ],
            "cues": [{"id": 4, "start": 1.0, "end": 2.0, "text": "x"}, {"id": 2, "start": 0.5, "end": 0.9, "text": "y"}],
            "next_cue_id": 1,
        }
    )
    assert [(clip.id, clip.tl_in) for clip in project.clips] == [("a", 0.0), ("b", 10.0)]
    assert [cue.id for cue in project.cues] == [2, 4]
    # Never below the highest id still alive: a deleted cue's id must not come back.
    assert project.next_cue_id == 5
    assert project.duration == 15.0


def test_clock_follows_the_player_within_a_shot(clips):
    clock = TimelineClock(clips)
    assert clock.seek(12.0) == (clips[1], 42.0)
    assert clock.step(43.5).timeline_sec == 13.5
    assert clock.step(43.5).seek_to is None


def test_clock_rolls_into_a_shot_that_continues_in_the_source(clips):
    clock = TimelineClock(clips)
    clock.seek(12.0)
    step = clock.step(45.2)
    assert step.timeline_sec == 15.2
    assert step.seek_to is None
    assert clock.active_clip.id == "c"


def test_clock_asks_for_a_seek_when_the_source_jumps(clips):
    clock = TimelineClock(clips)
    clock.seek(12.0)
    step = clock.step(50.05)
    assert step.timeline_sec == 20.0
    assert step.seek_to == 20.0
    assert clock.active_clip.id == "c"
    assert clock.seek(step.seek_to) == (clips[3], 10.0)


def test_clock_reports_the_end(clips):
    clock = TimelineClock(clips)
    clock.seek(21.0)
    assert clock.step(11.5).ended is False
    ended = clock.step(12.1)
    assert (ended.timeline_sec, ended.ended, ended.seek_to) == (22.0, True, None)


def test_clock_tracks_the_active_shot_when_a_range_is_reused(clips):
    clock = TimelineClock(clips)
    # Timeline 21 sits in shot d (source 10-12 again), not in shot a.
    assert clock.seek(21.0) == (clips[3], 11.0)
    assert clock.step(11.5).timeline_sec == 21.5


def test_clock_holds_before_a_seek_lands(clips):
    clock = TimelineClock(clips)
    assert clock.step(5.0).timeline_sec == 0.0
    clock.seek(12.0)
    # The player still reports an old, earlier clock: hold at the shot start.
    assert clock.step(0.5).timeline_sec == 10.0


def test_clock_without_shots_ends_immediately():
    clock = TimelineClock()
    assert clock.seek(0.0) is None
    assert clock.step(0.0).ended is True


def test_clock_is_reanchored_when_the_shot_list_changes(clips):
    clock = TimelineClock(clips)
    clock.seek(13.0)
    clock.set_clips(clips[:1])
    assert clock.active_clip is None
    assert clock.step(13.0).timeline_sec == 0.0


def test_shots_meet_exactly_where_durations_leave_float_tails():
    # 11.3 - 7.3 is 4.000000000000001 in binary. The next shot must still start
    # where this one ends, or the clock finds the old shot at the boundary and
    # jumps in a loop.
    clips = pack_clips_on_timeline([_clip("a", 7.3, 11.3), _clip("b", 151.7, 155.7), _clip("c", 300.4, 304.4)])
    assert [clip.tl_in for clip in clips] == [0.0, 4.0, 8.0]
    assert clips[0].tl_out == 4.0
    assert clip_at(clips, 4.0).id == "b"
    clock = TimelineClock(clips)
    clock.seek(0.0)
    step = clock.step(11.3)
    assert (step.timeline_sec, step.seek_to) == (4.0, 4.0)
    assert clock.seek(step.seek_to) == (clips[1], 151.7)
