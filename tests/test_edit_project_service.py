"""EditSession: one write path, revisions, undo/redo (pure, headless)."""

import pytest

from src.domain.edit_project import MIN_CUE_SEC, EditProject, SubtitleCue, TimelineClip
from src.services.edit_project_service import EditSession, clamp_cue_range


@pytest.fixture
def session():
    clips = (TimelineClip(id="v1", source="a.mp4", tl_in=0.0, src_in=0.0, src_out=100.0),)
    cues = tuple(SubtitleCue(id=index, start=index * 10.0, end=index * 10.0 + 4.0, text=f"line {index}") for index in range(1, 6))
    return EditSession(EditProject(clips=clips, cues=cues, next_cue_id=6))


def _cue(session, cue_id):
    return next(cue for cue in session.project.cues if cue.id == cue_id)


def test_commit_applies_and_bumps_revision(session):
    result = session.commit({"kind": "set_range", "cue_id": 1, "start": 12.5, "end": 16.5, "base_revision": 0})
    assert (result.ok, result.revision, result.cue_ids) == (True, 1, (1,))
    assert (_cue(session, 1).start, _cue(session, 1).end) == (12.5, 16.5)
    assert session.state_payload()["revision"] == 1


def test_invalid_range_changes_nothing(session):
    for command in (
        {"kind": "set_range", "cue_id": 1, "start": 20.0, "end": 16.0},
        {"kind": "set_range", "cue_id": 1, "start": -1.0, "end": 3.0},
        {"kind": "set_range", "cue_id": 1, "start": 99.0, "end": 100.5},
        {"kind": "set_range", "cue_id": 1, "start": 10.0, "end": 10.0 + MIN_CUE_SEC / 2},
        {"kind": "set_range", "cue_id": 1, "start": "abc", "end": 3.0},
    ):
        result = session.commit(command)
        assert not result.ok
        assert result.code == "invalid_command"
    assert session.revision == 0
    assert (_cue(session, 1).start, _cue(session, 1).end) == (10.0, 14.0)


def test_stale_base_revision_is_rejected(session):
    session.commit({"kind": "set_text", "cue_id": 1, "text": "new"})
    stale = session.commit({"kind": "set_text", "cue_id": 1, "text": "late", "base_revision": 0})
    assert (stale.ok, stale.code, stale.revision) == (False, "stale_revision", 1)
    assert _cue(session, 1).text == "new"


def test_unknown_cue_is_not_found(session):
    assert session.commit({"kind": "set_text", "cue_id": 99, "text": "x"}).code == "not_found"
    assert session.commit({"kind": "delete", "cue_ids": [99]}).code == "not_found"
    assert session.commit({"kind": "nonsense"}).code == "invalid_command"


def test_a_no_op_commit_does_not_add_history(session):
    result = session.commit({"kind": "set_range", "cue_id": 1, "start": 10.0, "end": 14.0})
    assert result.ok
    assert (session.revision, session.can_undo) == (0, False)


def test_cues_stay_sorted_by_start(session):
    session.commit({"kind": "set_range", "cue_id": 1, "start": 45.0, "end": 49.0})
    assert [cue.id for cue in session.project.cues] == [2, 3, 4, 1, 5]


def test_undo_redo_and_redo_cleared_by_a_new_edit(session):
    session.commit({"kind": "set_text", "cue_id": 1, "text": "first"})
    session.commit({"kind": "set_text", "cue_id": 2, "text": "second"})
    assert (session.revision, session.can_undo, session.can_redo) == (2, True, False)

    undone = session.undo()
    assert (undone.ok, undone.revision, _cue(session, 2).text, _cue(session, 1).text) == (True, 3, "line 2", "first")
    redone = session.redo()
    assert (redone.ok, redone.revision, _cue(session, 2).text) == (True, 4, "second")

    session.undo()
    session.commit({"kind": "set_text", "cue_id": 3, "text": "third"})
    assert session.can_redo is False
    # Two edits are still in history (the earlier undo/redo pair moved one to redo, which was cleared).
    assert session.undo().ok and session.undo().ok
    assert (_cue(session, 1).text, _cue(session, 3).text) == ("line 1", "line 3")
    assert (session.undo().ok, session.undo().code) == (False, "nothing_to_do")
    assert session.redo().ok


def test_history_is_bounded():
    clips = (TimelineClip(id="v1", source="a.mp4", tl_in=0.0, src_in=0.0, src_out=100.0),)
    session = EditSession(EditProject(clips=clips, cues=(SubtitleCue(1, 1.0, 3.0, "a"),)), history_limit=3)
    for index in range(6):
        session.commit({"kind": "set_text", "cue_id": 1, "text": f"v{index}"})
    for _ in range(3):
        assert session.undo().ok
    assert not session.undo().ok


def test_split_allocates_a_fresh_id_and_undo_does_not_hand_it_back(session):
    # Cue 2 is 20-24s: 22s is inside it, so the split lands.
    first = session.commit({"kind": "split", "cue_id": 2, "at": 22.0, "text_index": 2})
    assert (first.ok, first.cue_ids) == (True, (2, 6))
    assert (_cue(session, 2).end, _cue(session, 2).text) == (22.0, "li")
    assert (_cue(session, 6).start, _cue(session, 6).end, _cue(session, 6).text) == (22.0, 24.0, "ne 2")

    session.undo()
    assert session.project.next_cue_id == 6
    assert session.undo().ok is False
    session.commit({"kind": "insert", "start": 60.0, "end": 62.0, "text": "added"})
    assert _cue(session, 6).text == "added"
    session.commit({"kind": "split", "cue_id": 3, "at": 32.0})
    assert _cue(session, 7).start == 32.0


def test_redo_on_a_fresh_session_has_nothing_to_do():
    assert EditSession().redo().code == "nothing_to_do"


def test_split_point_must_be_inside_the_cue(session):
    for at in (10.0, 10.0 + MIN_CUE_SEC / 2, 14.0, 20.0):
        assert not session.commit({"kind": "split", "cue_id": 1, "at": at}).ok


def test_delete_removes_only_named_cues(session):
    result = session.commit({"kind": "delete", "cue_ids": [2, 4]})
    assert (result.ok, result.cue_ids) == (True, (2, 4))
    assert [cue.id for cue in session.project.cues] == [1, 3, 5]


def test_empty_text_keeps_the_cue(session):
    assert session.commit({"kind": "set_text", "cue_id": 1, "text": ""}).ok
    assert _cue(session, 1).text == ""


def test_set_speaker(session):
    assert session.commit({"kind": "set_speaker", "cue_id": 1, "speaker": "阿远"}).ok
    assert _cue(session, 1).speaker == "阿远"


def test_state_payload_shape(session):
    payload = session.state_payload()
    assert payload["type"] == "state"
    assert (payload["duration"], payload["undo"], payload["redo"]) == (100.0, False, False)
    assert payload["clips"][0]["tl_out"] == 100.0
    assert payload["cues"][0] == {"id": 1, "start": 10.0, "end": 14.0, "text": "line 1", "speaker": ""}


def test_preview_validates_and_snaps_without_touching_state(session):
    before = session.project
    preview = session.preview({"cue_id": 1, "start": 12.04, "end": 16.04, "snap_sec": 0.1, "anchors": [30.0, 12.0], "seq": 3})
    assert preview == {"ok": True, "seq": 3, "cue_id": 1, "start": 12.0, "end": 16.04, "snapped": 12.0}
    assert session.project is before
    assert session.revision == 0


def test_preview_clamps_a_drag_back_onto_the_timeline(session):
    preview = session.preview({"cue_id": 1, "start": 98.0, "end": 102.0, "seq": 1})
    assert (preview["start"], preview["end"]) == (96.0, 100.0)
    preview = session.preview({"cue_id": 1, "start": -2.0, "end": 2.0, "seq": 2})
    assert (preview["start"], preview["end"]) == (0.0, 4.0)


def test_preview_for_a_missing_cue(session):
    assert session.preview({"cue_id": 99, "start": 1.0, "end": 2.0, "seq": 1}) == {"ok": False, "seq": 1, "code": "not_found"}


@pytest.mark.parametrize(
    ("start", "end", "expected"),
    [
        (1.0, 5.0, (1.0, 5.0)),
        (-3.0, 1.0, (0.0, 4.0)),
        (98.0, 101.0, (97.0, 100.0)),
        (5.0, 5.01, pytest.approx((5.0, 5.04))),
    ],
)
def test_clamp_cue_range(start, end, expected):
    assert clamp_cue_range(100.0, start, end) == expected
