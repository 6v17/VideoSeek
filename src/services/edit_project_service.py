"""In-memory authority for one timeline editing session.

Every edit is validated, applied, and stamped with a new revision here, and
nowhere else. A commit must quote the revision it was based on; a stale quote is
rejected so a slow message cannot overwrite newer work. Undo/redo is a stack of
cue snapshots. Nothing is written to disk: persistence adapters save a snapshot
when the user leaves review mode.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Mapping

from src.domain.edit_project import MIN_CUE_SEC, EditProject, SubtitleCue, to_seconds

COMMAND_KINDS = ("set_range", "set_text", "set_speaker", "delete", "split", "insert")

REJECT_STALE = "stale_revision"
REJECT_NOT_FOUND = "not_found"
REJECT_INVALID = "invalid_command"


class _Rejected(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(detail or code)
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class EditResult:
    ok: bool
    revision: int
    code: str = ""
    detail: str = ""
    cue_ids: tuple[int, ...] = ()


def _cue(project: EditProject, cue_id: Any) -> SubtitleCue:
    try:
        wanted = int(cue_id)
    except (TypeError, ValueError) as exc:
        raise _Rejected(REJECT_NOT_FOUND, "cue id must be an integer") from exc
    for cue in project.cues:
        if cue.id == wanted:
            return cue
    raise _Rejected(REJECT_NOT_FOUND, f"cue {wanted} does not exist")


def _validated_range(project: EditProject, start: float, end: float) -> tuple[float, float]:
    if start < 0.0 or end > project.duration + 1e-6 or end - start < MIN_CUE_SEC - 1e-9:
        raise _Rejected(
            REJECT_INVALID,
            f"range {start:.3f}-{end:.3f}s outside 0-{project.duration:.3f}s or shorter than {MIN_CUE_SEC}s",
        )
    return round(start, 3), round(end, 3)


def clamp_cue_range(duration: float, start: float, end: float) -> tuple[float, float]:
    """Keep a dragged cue on the timeline, preserving its length."""
    span = max(end - start, MIN_CUE_SEC)
    if duration <= 0.0:
        return 0.0, 0.0
    if start < 0.0:
        start, end = 0.0, span
    if end > duration:
        end, start = duration, max(0.0, duration - span)
    if end - start < MIN_CUE_SEC:
        end = start + MIN_CUE_SEC
    return round(start, 3), round(end, 3)


def _apply_command(project: EditProject, kind: str, command: Mapping[str, Any]) -> tuple[tuple[SubtitleCue, ...], int, tuple[int, ...]]:
    """Pure edit: returns new cues, the next free id, and the ids it touched."""
    if kind == "set_range":
        cue = _cue(project, command.get("cue_id"))
        start, end = _validated_range(project, to_seconds(command.get("start"), "start"), to_seconds(command.get("end"), "end"))
        return tuple(replace(cue, start=start, end=end) if item.id == cue.id else item for item in project.cues), project.next_cue_id, (cue.id,)

    if kind in ("set_text", "set_speaker"):
        cue = _cue(project, command.get("cue_id"))
        field = "text" if kind == "set_text" else "speaker"
        value = str(command.get(field) or "")
        return tuple(replace(cue, **{field: value}) if item.id == cue.id else item for item in project.cues), project.next_cue_id, (cue.id,)

    if kind == "delete":
        wanted = command.get("cue_ids")
        if wanted is None:
            wanted = [command.get("cue_id")]
        ids: set[int] = set()
        for raw in wanted or []:
            try:
                ids.add(int(raw))
            except (TypeError, ValueError) as exc:
                raise _Rejected(REJECT_NOT_FOUND, "cue ids must be integers") from exc
        removed = tuple(cue.id for cue in project.cues if cue.id in ids)
        if not removed:
            raise _Rejected(REJECT_NOT_FOUND, "none of the cues exist")
        return tuple(cue for cue in project.cues if cue.id not in ids), project.next_cue_id, removed

    if kind == "split":
        cue = _cue(project, command.get("cue_id"))
        at = to_seconds(command.get("at"), "at")
        if not cue.start + MIN_CUE_SEC <= at <= cue.end - MIN_CUE_SEC:
            raise _Rejected(REJECT_INVALID, f"split point {at:.3f}s is not inside cue {cue.id}")
        try:
            index = int(command.get("text_index", len(cue.text)))
        except (TypeError, ValueError):
            index = len(cue.text)
        index = max(0, min(index, len(cue.text)))
        head = replace(cue, end=round(at, 3), text=cue.text[:index])
        tail = SubtitleCue(
            id=project.next_cue_id,
            start=round(at, 3),
            end=cue.end,
            text=cue.text[index:],
            speaker=cue.speaker,
        )
        return tuple(head if item.id == cue.id else item for item in project.cues) + (tail,), project.next_cue_id + 1, (cue.id, tail.id)

    if kind == "insert":
        start, end = _validated_range(project, to_seconds(command.get("start"), "start"), to_seconds(command.get("end"), "end"))
        cue = SubtitleCue(
            id=project.next_cue_id,
            start=start,
            end=end,
            text=str(command.get("text") or ""),
            speaker=str(command.get("speaker") or ""),
        )
        return project.cues + (cue,), project.next_cue_id + 1, (cue.id,)

    raise _Rejected(REJECT_INVALID, f"unknown command kind {kind!r}")


class EditSession:
    def __init__(self, project: EditProject | None = None, *, history_limit: int = 200):
        self._project = project or EditProject()
        self._revision = 0
        self._undo: list[tuple[tuple[SubtitleCue, ...], int]] = []
        self._redo: list[tuple[tuple[SubtitleCue, ...], int]] = []
        self._history_limit = max(1, int(history_limit))

    @property
    def project(self) -> EditProject:
        return self._project

    @property
    def revision(self) -> int:
        return self._revision

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    def state_payload(self) -> dict[str, Any]:
        """Full authoritative state for the web editor."""
        return {
            "type": "state",
            "revision": self._revision,
            "duration": self._project.duration,
            "clips": [clip.to_dict() for clip in self._project.clips],
            "cues": [cue.to_dict() for cue in self._project.cues],
            "undo": self.can_undo,
            "redo": self.can_redo,
        }

    def preview(self, command: Mapping[str, Any]) -> dict[str, Any]:
        """Validate a drag without touching state. Snaps the dragged edges to anchors."""
        seq = command.get("seq")
        try:
            cue = _cue(self._project, command.get("cue_id"))
            start = to_seconds(command.get("start"), "start")
            end = to_seconds(command.get("end"), "end")
        except (ValueError, _Rejected) as exc:
            return {"ok": False, "seq": seq, "code": getattr(exc, "code", REJECT_INVALID)}

        duration = self._project.duration
        try:
            tolerance = max(0.0, float(command.get("snap_sec") or 0.0))
        except (TypeError, ValueError):
            tolerance = 0.0
        anchors: list[float] = []
        for raw in command.get("anchors") or []:
            try:
                anchors.append(float(raw))
            except (TypeError, ValueError):
                continue
        snapped = None
        if tolerance > 0.0:
            for anchor in sorted(anchors, key=lambda value: abs(value - start)):
                if abs(anchor - start) <= tolerance:
                    start, snapped = anchor, anchor
                    break
            for anchor in sorted(anchors, key=lambda value: abs(value - end)):
                if abs(anchor - end) <= tolerance and anchor - start >= MIN_CUE_SEC:
                    end, snapped = anchor, anchor
                    break
        if end - start < MIN_CUE_SEC:
            end = start + MIN_CUE_SEC
        start, end = clamp_cue_range(duration, start, end)
        return {"ok": True, "seq": seq, "cue_id": cue.id, "start": start, "end": end, "snapped": snapped}

    def commit(self, command: Mapping[str, Any]) -> EditResult:
        kind = str(command.get("kind") or "").strip()
        if kind not in COMMAND_KINDS:
            return EditResult(False, self._revision, REJECT_INVALID, f"unknown command kind {kind!r}")
        base = command.get("base_revision")
        if base is not None:
            try:
                base_value = int(base)
            except (TypeError, ValueError):
                return EditResult(False, self._revision, REJECT_INVALID, "base_revision must be an integer")
            if base_value != self._revision:
                return EditResult(False, self._revision, REJECT_STALE, f"based on revision {base_value}, now {self._revision}")
        try:
            cues, next_id, touched = _apply_command(self._project, kind, command)
        except (ValueError, _Rejected) as exc:
            detail = getattr(exc, "detail", "") or (exc.args[0] if exc.args else "")
            return EditResult(False, self._revision, getattr(exc, "code", REJECT_INVALID), str(detail))
        if cues == self._project.cues:
            return EditResult(True, self._revision, cue_ids=touched)
        self._undo.append((self._project.cues, self._project.next_cue_id))
        del self._undo[: -self._history_limit]
        self._redo.clear()
        self._project = self._project.with_cues(cues, next_id)
        self._revision += 1
        return EditResult(True, self._revision, cue_ids=touched)

    def undo(self) -> EditResult:
        return self._restore(self._undo, self._redo)

    def redo(self) -> EditResult:
        return self._restore(self._redo, self._undo)

    def _restore(self, source: list, target: list) -> EditResult:
        if not source:
            return EditResult(False, self._revision, "nothing_to_do", "undo" if source is self._undo else "redo")
        cues, next_id = source.pop()
        target.append((self._project.cues, self._project.next_cue_id))
        before = {cue.id: cue for cue in self._project.cues}
        self._project = self._project.with_cues(cues, next_id)
        self._revision += 1
        touched = tuple(
            cue.id
            for cue in self._project.cues
            if cue.id not in before or before[cue.id] != cue
        )
        return EditResult(True, self._revision, cue_ids=touched)
