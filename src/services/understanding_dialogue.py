"""Working copy of dialogue cues, kept apart from the subtitle library.

The subtitle library stays untouched. If that library already has cues for the
video, the first visit copies them here. Later OCR, ASR, edits, and deletes
write only this copy. The library changes when the user exports SRT and
imports it there. The draft editor does not read this copy.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any, Mapping

_SAFE_ID_RE = re.compile(r"[^\w.\-]+", flags=re.UNICODE)


def working_copy_path(video_id: str, *, config=None) -> str:
    from src.storage.dialogue_transcript_store import get_dialogue_store_dir

    vid = str(video_id or "").strip()
    name = _SAFE_ID_RE.sub("_", vid).strip("._") or "video"
    folder = os.path.join(get_dialogue_store_dir(config=config), "understanding")
    return os.path.normpath(os.path.join(folder, f"{name}.json"))


def load_working_copy(video_id: str, *, config=None) -> dict[str, Any] | None:
    path = working_copy_path(video_id, config=config)
    if not os.path.isfile(path):
        return None
    try:
        payload = json.loads(open(path, encoding="utf-8").read())
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    if str(payload.get("video_id") or "").strip() != str(video_id or "").strip():
        return None
    cues = payload.get("cues")
    if not isinstance(cues, list):
        return None
    payload["cues"] = [row for row in (_normalize_cue(item, index, "") for index, item in enumerate(cues)) if row]
    return payload


def working_copy_is_user_protected(payload: Mapping[str, Any] | None) -> bool:
    """True when the page copy was hand-edited and ASR/OCR must not clobber it."""
    if not isinstance(payload, Mapping):
        return False
    if bool(payload.get("edited_by_user")):
        return True
    return str(payload.get("origin") or "").strip().lower() == "local"


def save_working_copy(
    video_id: str,
    cues: list[Mapping[str, Any]] | None,
    *,
    origin: str,
    video_path: str = "",
    library_path: str = "",
    asr_source: str = "",
    edited_by_user: bool = False,
    clips: list[Mapping[str, Any]] | None = None,
    config=None,
) -> dict[str, Any]:
    vid = str(video_id or "").strip()
    source = str(asr_source or "").strip()
    rows = [
        row
        for index, item in enumerate(list(cues or []))
        if (row := _normalize_cue(item, index, source))
    ]
    if not source and rows:
        source = str(rows[0].get("asr_source") or "").strip()
    payload = {
        "video_id": vid,
        "origin": str(origin or "").strip() or "local",
        "asr_source": source,
        "video_path": str(video_path or "").strip(),
        "library_path": str(library_path or "").strip(),
        "cues": rows,
    }
    kept_clips = _normalize_clips(clips) if clips is not None else _existing_clips(vid, config=config)
    if kept_clips:
        payload["clips"] = kept_clips
    if edited_by_user:
        payload["edited_by_user"] = True
    path = working_copy_path(vid, config=config)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temp = path + ".tmp"
    with open(temp, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    os.replace(temp, path)
    return payload


def replace_working_copy_from_extraction(
    video_id: str,
    cues: list[Mapping[str, Any]] | None,
    *,
    origin: str,
    video_path: str = "",
    library_path: str = "",
    asr_source: str = "",
    force_overwrite: bool = False,
    config=None,
) -> dict[str, Any]:
    """ASR/OCR write path. Skips when the page copy is user-protected unless forced."""
    existing = load_working_copy(video_id, config=config)
    if working_copy_is_user_protected(existing) and not force_overwrite:
        return {**(existing or {}), "skipped_protected": True, "present": True}
    return save_working_copy(
        video_id,
        cues,
        origin=origin,
        video_path=video_path,
        library_path=library_path,
        asr_source=asr_source,
        edited_by_user=False,
        config=config,
    )


def replace_working_copy_from_library(
    video_id: str,
    *,
    video_path: str = "",
    library_path: str = "",
    config=None,
) -> dict[str, Any]:
    """Overwrite the page copy from the subtitle library (SRT import / OCR index)."""
    vid = str(video_id or "").strip()
    if not vid:
        return {"present": False, "cues": [], "origin": "", "video_id": "", "library_empty": True}
    from src.storage.dialogue_transcript_store import load_dialogue_transcript

    record = load_dialogue_transcript(vid, config=config) or {}
    segments = list(record.get("segments") or [])
    if not segments:
        return {
            "present": False,
            "cues": [],
            "origin": "",
            "video_id": vid,
            "library_empty": True,
        }
    saved = save_working_copy(
        vid,
        segments,
        origin="library",
        video_path=str(record.get("video_path") or video_path or ""),
        library_path=str(record.get("library_path") or library_path or ""),
        asr_source=str(record.get("asr_source") or ""),
        edited_by_user=False,
        config=config,
    )
    return {**saved, "present": True, "library_empty": False}


def ensure_working_copy(
    video_id: str,
    *,
    video_path: str = "",
    library_path: str = "",
    config=None,
) -> dict[str, Any]:
    """Return the page copy. Copy library cues once when this page has none yet."""
    vid = str(video_id or "").strip()
    existing = load_working_copy(vid, config=config) if vid else None
    if existing is not None:
        return {**existing, "present": True}
    if not vid:
        return {"present": False, "cues": [], "origin": "", "video_id": ""}
    from src.storage.dialogue_transcript_store import load_dialogue_transcript

    record = load_dialogue_transcript(vid, config=config) or {}
    segments = list(record.get("segments") or [])
    if not segments:
        return {"present": False, "cues": [], "origin": "", "video_id": vid}
    saved = save_working_copy(
        vid,
        segments,
        origin="library",
        video_path=str(record.get("video_path") or video_path or ""),
        library_path=str(record.get("library_path") or library_path or ""),
        asr_source=str(record.get("asr_source") or ""),
        config=config,
    )
    return {**saved, "present": True}


def _seg_index(value, fallback: int = -1) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return fallback


def update_working_cue(
    video_id: str,
    seg_index: int,
    *,
    start: float,
    end: float,
    text: str,
    speaker: str = "",
    config=None,
) -> bool:
    payload = load_working_copy(video_id, config=config)
    if payload is None:
        return False
    target = _seg_index(seg_index)
    if target < 0:
        return False
    found = False
    updated: list[dict[str, Any]] = []
    for row in payload.get("cues") or []:
        item = dict(row)
        if _seg_index(item.get("seg_index")) == target:
            item["start"] = float(start)
            item["end"] = float(end)
            item["text"] = str(text or "")
            item["speaker"] = str(speaker or "")
            found = True
        updated.append(item)
    if not found:
        return False
    save_working_copy(
        video_id,
        updated,
        origin=str(payload.get("origin") or "local"),
        video_path=str(payload.get("video_path") or ""),
        library_path=str(payload.get("library_path") or ""),
        asr_source=str(payload.get("asr_source") or ""),
        edited_by_user=True,
        config=config,
    )
    return True


def delete_working_cue(video_id: str, seg_index: int, *, config=None) -> bool:
    return delete_working_cues(video_id, [seg_index], config=config) > 0


def delete_working_cues(video_id: str, seg_indices, *, config=None) -> int:
    """Remove one or more working cues in a single save. Returns how many were dropped."""
    payload = load_working_copy(video_id, config=config)
    if payload is None:
        return 0
    targets = {
        index
        for index in (_seg_index(raw) for raw in (seg_indices or []))
        if index >= 0
    }
    if not targets:
        return 0
    cues = list(payload.get("cues") or [])
    kept = [row for row in cues if _seg_index(row.get("seg_index")) not in targets]
    removed = len(cues) - len(kept)
    if removed <= 0:
        return 0
    save_working_copy(
        video_id,
        kept,
        origin=str(payload.get("origin") or "local"),
        video_path=str(payload.get("video_path") or ""),
        library_path=str(payload.get("library_path") or ""),
        asr_source=str(payload.get("asr_source") or ""),
        edited_by_user=True,
        config=config,
    )
    return removed


def update_working_speaker(
    video_id: str,
    seg_index: int,
    speaker: str,
    *,
    config=None,
) -> bool:
    payload = load_working_copy(video_id, config=config)
    if payload is None:
        return False
    target = _seg_index(seg_index)
    if target < 0:
        return False
    from src.storage.dialogue_transcript_store import normalize_dialogue_speaker

    label = normalize_dialogue_speaker(speaker)
    found = False
    updated: list[dict[str, Any]] = []
    for row in payload.get("cues") or []:
        item = dict(row)
        if _seg_index(item.get("seg_index")) == target:
            item["speaker"] = label
            found = True
        updated.append(item)
    if not found:
        return False
    save_working_copy(
        video_id,
        updated,
        origin=str(payload.get("origin") or "local"),
        video_path=str(payload.get("video_path") or ""),
        library_path=str(payload.get("library_path") or ""),
        asr_source=str(payload.get("asr_source") or ""),
        edited_by_user=True,
        config=config,
    )
    return True


def apply_speaker_assignments(
    video_id: str,
    assignments: Mapping[int, str],
    *,
    config=None,
) -> int:
    payload = load_working_copy(video_id, config=config)
    if payload is None or not assignments:
        return 0
    from src.storage.dialogue_transcript_store import normalize_dialogue_speaker

    wanted = {int(key): normalize_dialogue_speaker(value) for key, value in assignments.items()}
    changed = 0
    updated: list[dict[str, Any]] = []
    for row in payload.get("cues") or []:
        item = dict(row)
        label = wanted.get(_seg_index(item.get("seg_index")))
        if label is not None and label != str(item.get("speaker") or ""):
            item["speaker"] = label
            changed += 1
        updated.append(item)
    if changed:
        save_working_copy(
            video_id,
            updated,
            origin=str(payload.get("origin") or "local"),
            video_path=str(payload.get("video_path") or ""),
            library_path=str(payload.get("library_path") or ""),
            asr_source=str(payload.get("asr_source") or ""),
            edited_by_user=True,
            config=config,
        )
    return changed


def rename_working_speakers(
    video_id: str,
    old_speaker: str,
    new_speaker: str,
    *,
    seg_index: int | None = None,
    config=None,
) -> int:
    """Rename speaker labels on the understanding working copy.

    - Auto labels (声线N / Voice N): rename every matching cue (batch).
    - Manual names: correction mode — only ``seg_index`` is changed, so fixing one
      mislabeled line does not rewrite every other cue that shares the name.
    """
    from src.storage.dialogue_transcript_store import (
        is_auto_speaker_label,
        normalize_dialogue_speaker,
    )

    source = normalize_dialogue_speaker(old_speaker)
    target = normalize_dialogue_speaker(new_speaker)
    payload = load_working_copy(video_id, config=config)
    if payload is None or not source or not target or source == target:
        return 0
    cue_only = not is_auto_speaker_label(source)
    if cue_only:
        try:
            only_index = int(seg_index) if seg_index is not None else -1
        except (TypeError, ValueError):
            only_index = -1
        if only_index < 0:
            return 0
    else:
        only_index = -1
    changed = 0
    updated: list[dict[str, Any]] = []
    for row in payload.get("cues") or []:
        item = dict(row)
        speaker = str(item.get("speaker") or "")
        if speaker != source:
            updated.append(item)
            continue
        if cue_only:
            try:
                row_index = int(item.get("seg_index"))
            except (TypeError, ValueError):
                row_index = -1
            if row_index != only_index:
                updated.append(item)
                continue
        item["speaker"] = target
        changed += 1
        updated.append(item)
    if changed:
        save_working_copy(
            video_id,
            updated,
            origin=str(payload.get("origin") or "local"),
            video_path=str(payload.get("video_path") or ""),
            library_path=str(payload.get("library_path") or ""),
            asr_source=str(payload.get("asr_source") or ""),
            edited_by_user=True,
            config=config,
        )
    return changed


def clear_working_speakers(video_id: str, *, config=None) -> int:
    payload = load_working_copy(video_id, config=config)
    if payload is None:
        return 0
    changed = 0
    updated: list[dict[str, Any]] = []
    for row in payload.get("cues") or []:
        item = dict(row)
        if str(item.get("speaker") or "").strip():
            item["speaker"] = ""
            changed += 1
        updated.append(item)
    if changed:
        save_working_copy(
            video_id,
            updated,
            origin=str(payload.get("origin") or "local"),
            video_path=str(payload.get("video_path") or ""),
            library_path=str(payload.get("library_path") or ""),
            asr_source=str(payload.get("asr_source") or ""),
            edited_by_user=True,
            config=config,
        )
    return changed


def list_understanding_dialogue_cues(
    video_id: str,
    *,
    video_path: str = "",
    library_path: str = "",
    config=None,
) -> list[dict[str, Any]]:
    payload = ensure_working_copy(
        video_id,
        video_path=video_path,
        library_path=library_path,
        config=config,
    )
    return list(payload.get("cues") or [])


def _existing_clips(video_id: str, *, config=None) -> list[dict[str, Any]]:
    """Clips already on disk. Cue-only writes must not drop a saved cut list."""
    path = working_copy_path(video_id, config=config)
    if not os.path.isfile(path):
        return []
    try:
        payload = json.loads(open(path, encoding="utf-8").read())
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return []
    if not isinstance(payload, dict):
        return []
    if str(payload.get("video_id") or "").strip() != str(video_id or "").strip():
        return []
    return _normalize_clips(payload.get("clips"))


def _normalize_clips(items: Any) -> list[dict[str, Any]]:
    if not isinstance(items, list):
        return []
    rows: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, Mapping):
            continue
        try:
            src_in = float(item.get("src_in"))
            src_out = float(item.get("src_out"))
            tl_in = float(item.get("tl_in") or 0.0)
        except (TypeError, ValueError):
            continue
        if src_out <= src_in:
            continue
        rows.append(
            {
                "id": str(item.get("id") or ""),
                "source": str(item.get("source") or ""),
                "tl_in": tl_in,
                "src_in": src_in,
                "src_out": src_out,
            }
        )
    return rows


def _normalize_cue(item: Mapping[str, Any] | None, index: int, default_source: str) -> dict[str, Any] | None:
    if not isinstance(item, Mapping):
        return None
    # Keep empty text: clearing a line must not delete the cue (use delete_working_cue).
    text = str(item.get("text") or "").strip()
    try:
        start = float(item.get("start") or 0.0)
    except (TypeError, ValueError):
        start = 0.0
    try:
        end = float(item.get("end") or start)
    except (TypeError, ValueError):
        end = start
    if end < start:
        end = start
    try:
        seg_index = int(item.get("seg_index", index))
    except (TypeError, ValueError):
        seg_index = index
    from src.storage.dialogue_transcript_store import normalize_dialogue_speaker

    return {
        "seg_index": seg_index,
        "start": start,
        "end": end,
        "text": text,
        "language": str(item.get("language") or "").strip(),
        "asr_source": str(item.get("asr_source") or default_source or "").strip(),
        "speaker": normalize_dialogue_speaker(item.get("speaker")),
    }


def rekey_working_copy_video_id(
    old_video_id: str,
    new_video_id: str,
    *,
    config=None,
) -> bool:
    """Move the understanding working-copy JSON when vector video_id changes.

    Returns True when a file was relocated. No-op when source missing, ids
    equal/blank, or the destination path already exists.
    """
    old_id = str(old_video_id or "").strip()
    new_id = str(new_video_id or "").strip()
    if not old_id or not new_id or old_id == new_id:
        return False
    src = working_copy_path(old_id, config=config)
    dst = working_copy_path(new_id, config=config)
    if not os.path.isfile(src):
        return False
    if os.path.isfile(dst):
        return False
    try:
        payload = json.loads(open(src, encoding="utf-8").read())
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return False
    if not isinstance(payload, dict):
        return False
    cues = payload.get("cues")
    if not isinstance(cues, list):
        cues = []
    save_working_copy(
        new_id,
        cues,
        origin=str(payload.get("origin") or "local"),
        video_path=str(payload.get("video_path") or ""),
        library_path=str(payload.get("library_path") or ""),
        asr_source=str(payload.get("asr_source") or ""),
        edited_by_user=bool(payload.get("edited_by_user")),
        clips=payload.get("clips") if isinstance(payload.get("clips"), list) else None,
        config=config,
    )
    try:
        os.remove(src)
    except OSError:
        pass
    return True
