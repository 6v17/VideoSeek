"""Shared dialogue transcripts — OCR/ASR text, independent of CLIP profiles.

Product hard-subtitle search reads this SQLite store. Per-profile Lance
``dialogue_segments`` is legacy / deferred semantic only and is not written
by the OCR indexing path.
"""

from __future__ import annotations

import os
import re
import sqlite3
import threading
import time
import unicodedata
from contextlib import contextmanager
from typing import Any, Iterator

from src.app.config import get_data_storage_paths
from src.app.logging_utils import get_logger
from src.storage.video_identity import canonicalize_library_path

logger = get_logger("dialogue_transcript_store")

_SCHEMA_VERSION = 2
_IN_CHUNK = 400
_WRITE_LOCK = threading.RLock()
_SCHEMA_READY: set[str] = set()

# Split like BT keyword search: whitespace + punctuation/symbols (keep CJK/letters).
_TOKEN_SPLIT_RE = re.compile(r"[\s\W_]+", flags=re.UNICODE)


def get_dialogue_store_dir(*, config=None) -> str:
    data_dir = get_data_storage_paths(config=config)["data_dir"]
    return os.path.normpath(os.path.join(data_dir, "dialogue"))


def get_dialogue_transcripts_dir(*, config=None) -> str:
    """Legacy directory path (JSON era). Prefer ``get_dialogue_transcripts_db_path``."""
    return os.path.join(get_dialogue_store_dir(config=config), "transcripts")


def get_dialogue_transcripts_db_path(*, config=None) -> str:
    return os.path.join(get_dialogue_store_dir(config=config), "transcripts.db")


def transcript_path(video_id: str, *, config=None) -> str:
    """Compatibility shim: returns the shared SQLite DB path."""
    _ = video_id
    return get_dialogue_transcripts_db_path(config=config)


@contextmanager
def _db(*, config=None):
    """Short-lived connection so Windows can delete temp DBs in tests."""
    db_path = get_dialogue_transcripts_db_path(config=config)
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=30.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        norm = os.path.normpath(db_path)
        with _WRITE_LOCK:
            if norm not in _SCHEMA_READY or not _schema_tables_ready(conn):
                _ensure_schema(conn)
                _SCHEMA_READY.add(norm)
        yield conn
    finally:
        conn.close()


def _schema_tables_ready(conn: sqlite3.Connection) -> bool:
    """False when the file was deleted and SQLite created a new empty database."""
    try:
        row = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='transcripts' LIMIT 1"
        ).fetchone()
        return row is not None
    except sqlite3.Error:
        return False


def _ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS meta (
          key TEXT PRIMARY KEY NOT NULL,
          value TEXT NOT NULL DEFAULT ''
        );

        CREATE TABLE IF NOT EXISTS transcripts (
          video_id TEXT PRIMARY KEY NOT NULL,
          library_path TEXT NOT NULL DEFAULT '',
          video_path TEXT NOT NULL DEFAULT '',
          asr_source TEXT NOT NULL DEFAULT '',
          segment_count INTEGER NOT NULL DEFAULT 0,
          updated_at REAL NOT NULL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS segments (
          video_id TEXT NOT NULL,
          seg_index INTEGER NOT NULL,
          start_sec REAL NOT NULL DEFAULT 0,
          end_sec REAL NOT NULL DEFAULT 0,
          text TEXT NOT NULL DEFAULT '',
          text_cf TEXT NOT NULL DEFAULT '',
          language TEXT NOT NULL DEFAULT '',
          asr_source TEXT NOT NULL DEFAULT '',
          speaker TEXT NOT NULL DEFAULT '',
          PRIMARY KEY (video_id, seg_index),
          FOREIGN KEY (video_id) REFERENCES transcripts(video_id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_segments_video_id ON segments(video_id);
        """
    )
    columns = {
        str(item[1])
        for item in conn.execute("PRAGMA table_info(segments)").fetchall()
    }
    if "speaker" not in columns:
        conn.execute(
            "ALTER TABLE segments ADD COLUMN speaker TEXT NOT NULL DEFAULT ''"
        )
    row = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
    if row is None:
        conn.execute(
            "INSERT INTO meta(key, value) VALUES ('schema_version', ?)",
            (str(_SCHEMA_VERSION),),
        )
    elif str(row["value"] or "") != str(_SCHEMA_VERSION):
        conn.execute(
            "UPDATE meta SET value = ? WHERE key = 'schema_version'",
            (str(_SCHEMA_VERSION),),
        )
    conn.commit()


def dialogue_db_cache_token(*, config=None) -> tuple[str, float, int]:
    """``(db_path, mtime, transcript_count)`` for lightweight cache invalidation."""
    db_path = os.path.normpath(get_dialogue_transcripts_db_path(config=config))
    try:
        mtime = float(os.path.getmtime(db_path)) if os.path.isfile(db_path) else 0.0
    except OSError:
        mtime = 0.0
    count = 0
    if mtime > 0:
        try:
            with _db(config=config) as conn:
                count = int(conn.execute("SELECT COUNT(*) FROM transcripts").fetchone()[0])
        except sqlite3.Error:
            count = 0
    return db_path, mtime, count


_AUTO_SPEAKER_RE = re.compile(r"^(声线|voice)\s*\d+$", flags=re.IGNORECASE)


def normalize_dialogue_speaker(value: Any) -> str:
    return str(value or "").strip()[:40]


def is_auto_speaker_label(value: Any) -> bool:
    """True for clustered placeholders like 声线1 / Voice 2 (safe to re-cluster)."""
    return bool(_AUTO_SPEAKER_RE.match(normalize_dialogue_speaker(value)))


def _normalize_segments(
    segments: list[dict[str, Any]] | None,
    *,
    asr_source: str = "",
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for item in segments or []:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text", "") or "").strip()
        if not text:
            continue
        row_asr = str(item.get("asr_source", "") or asr_source or "").strip()
        rows.append(
            {
                "start": float(item.get("start", 0.0) or 0.0),
                "end": float(item.get("end", 0.0) or 0.0),
                "text": text,
                "language": str(item.get("language", "") or "").strip(),
                "asr_source": row_asr,
                "speaker": normalize_dialogue_speaker(item.get("speaker")),
            }
        )
    return rows


def inherit_segment_speakers(
    previous: list[dict[str, Any]] | None,
    new_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Copy speaker labels onto overlapping re-extracted ASR rows."""
    labeled: list[dict[str, Any]] = []
    for item in previous or []:
        speaker = normalize_dialogue_speaker(item.get("speaker"))
        if not speaker:
            continue
        labeled.append(
            {
                "start": float(item.get("start", 0.0) or 0.0),
                "end": float(item.get("end", 0.0) or 0.0),
                "speaker": speaker,
            }
        )
    if not labeled:
        return new_rows
    used: set[int] = set()
    for row in new_rows:
        if normalize_dialogue_speaker(row.get("speaker")):
            continue
        start = float(row.get("start", 0.0) or 0.0)
        end = float(row.get("end", start) or start)
        duration = max(0.05, end - start)
        best_index = -1
        best_overlap = 0.0
        for index, old in enumerate(labeled):
            if index in used:
                continue
            overlap = max(0.0, min(end, float(old["end"])) - max(start, float(old["start"])))
            if overlap > best_overlap:
                best_overlap = overlap
                best_index = index
        if best_index < 0:
            continue
        old_duration = max(0.05, float(labeled[best_index]["end"]) - float(labeled[best_index]["start"]))
        if best_overlap >= 0.35 * min(duration, old_duration) or best_overlap >= 0.45:
            row["speaker"] = labeled[best_index]["speaker"]
            used.add(best_index)
    return new_rows


def save_dialogue_transcript(
    video_id: str,
    segments: list[dict[str, Any]],
    *,
    library_path: str = "",
    video_path: str = "",
    asr_source: str = "",
    config=None,
) -> dict[str, Any]:
    """Persist shared transcript for one video (overwrites previous)."""
    video_id = str(video_id or "").strip()
    if not video_id:
        return {"ok": False, "error": "missing video_id", "segment_count": 0}

    rows = _normalize_segments(segments, asr_source=asr_source)
    lib = canonicalize_library_path(library_path) if library_path else ""
    media = os.path.normpath(str(video_path or ""))
    source = str(asr_source or (rows[0].get("asr_source") if rows else "") or "").strip()
    updated_at = time.time()
    db_path = get_dialogue_transcripts_db_path(config=config)

    with _WRITE_LOCK:
        with _db(config=config) as conn:
            try:
                conn.execute("BEGIN")
                previous = conn.execute(
                    """
                    SELECT start_sec, end_sec, speaker
                    FROM segments
                    WHERE video_id = ?
                    ORDER BY seg_index
                    """,
                    (video_id,),
                ).fetchall()
                rows = inherit_segment_speakers(
                    [
                        {
                            "start": float(item["start_sec"] or 0.0),
                            "end": float(item["end_sec"] or 0.0),
                            "speaker": item["speaker"],
                        }
                        for item in previous
                    ],
                    rows,
                )
                conn.execute(
                    """
                    INSERT INTO transcripts(
                      video_id, library_path, video_path, asr_source, segment_count, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(video_id) DO UPDATE SET
                      library_path=excluded.library_path,
                      video_path=excluded.video_path,
                      asr_source=excluded.asr_source,
                      segment_count=excluded.segment_count,
                      updated_at=excluded.updated_at
                    """,
                    (video_id, lib, media, source, len(rows), updated_at),
                )
                conn.execute("DELETE FROM segments WHERE video_id = ?", (video_id,))
                if rows:
                    conn.executemany(
                        """
                        INSERT INTO segments(
                          video_id, seg_index, start_sec, end_sec, text, text_cf, language, asr_source, speaker
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        [
                            (
                                video_id,
                                index,
                                float(item["start"]),
                                float(item["end"]),
                                item["text"],
                                item["text"].casefold(),
                                item["language"],
                                item["asr_source"],
                                item["speaker"],
                            )
                            for index, item in enumerate(rows)
                        ],
                    )
                conn.commit()
            except Exception:
                conn.rollback()
                raise

    return {"ok": True, "path": db_path, "segment_count": len(rows)}


def update_dialogue_segment_speaker(
    video_id: str,
    seg_index: int,
    speaker: str,
    *,
    config=None,
) -> bool:
    """Set the speaker label on one saved cue. Empty string clears it."""
    video_id = str(video_id or "").strip()
    if not video_id:
        return False
    try:
        index = int(seg_index)
    except (TypeError, ValueError):
        return False
    label = normalize_dialogue_speaker(speaker)
    with _WRITE_LOCK:
        with _db(config=config) as conn:
            cur = conn.execute(
                """
                UPDATE segments
                SET speaker = ?
                WHERE video_id = ? AND seg_index = ?
                """,
                (label, video_id, index),
            )
            if cur.rowcount <= 0:
                conn.rollback()
                return False
            conn.execute(
                "UPDATE transcripts SET updated_at = ? WHERE video_id = ?",
                (time.time(), video_id),
            )
            conn.commit()
            return True


def update_dialogue_segment(
    video_id: str,
    seg_index: int,
    *,
    start: float | None = None,
    end: float | None = None,
    text: str | None = None,
    speaker: str | None = None,
    config=None,
) -> bool:
    """Update time, text, and/or speaker on one saved cue."""
    video_id = str(video_id or "").strip()
    if not video_id:
        return False
    try:
        index = int(seg_index)
    except (TypeError, ValueError):
        return False
    next_text = None if text is None else str(text or "").strip()
    if text is not None and not next_text:
        return False
    has_time = start is not None or end is not None
    if text is None and speaker is None and not has_time:
        return False
    with _WRITE_LOCK:
        with _db(config=config) as conn:
            row = conn.execute(
                """
                SELECT start_sec, end_sec
                FROM segments
                WHERE video_id = ? AND seg_index = ?
                """,
                (video_id, index),
            ).fetchone()
            if row is None:
                return False
            next_start = float(row["start_sec"] or 0.0) if start is None else max(0.0, float(start))
            next_end = float(row["end_sec"] or 0.0) if end is None else max(0.0, float(end))
            if next_end <= next_start:
                next_end = next_start + 0.2
            assignments: list[str] = []
            values: list[Any] = []
            if has_time:
                assignments.extend(["start_sec = ?", "end_sec = ?"])
                values.extend([next_start, next_end])
            if next_text is not None:
                assignments.extend(["text = ?", "text_cf = ?"])
                values.extend([next_text, next_text.casefold()])
            if speaker is not None:
                assignments.append("speaker = ?")
                values.append(normalize_dialogue_speaker(speaker))
            values.extend([video_id, index])
            cur = conn.execute(
                f"""
                UPDATE segments
                SET {", ".join(assignments)}
                WHERE video_id = ? AND seg_index = ?
                """,
                tuple(values),
            )
            if cur.rowcount <= 0:
                conn.rollback()
                return False
            conn.execute(
                "UPDATE transcripts SET updated_at = ? WHERE video_id = ?",
                (time.time(), video_id),
            )
            conn.commit()
            return True


def delete_dialogue_segment(
    video_id: str,
    seg_index: int,
    *,
    config=None,
) -> bool:
    """Remove one saved cue. Other cues keep their seg_index."""
    video_id = str(video_id or "").strip()
    if not video_id:
        return False
    try:
        index = int(seg_index)
    except (TypeError, ValueError):
        return False
    with _WRITE_LOCK:
        with _db(config=config) as conn:
            cur = conn.execute(
                "DELETE FROM segments WHERE video_id = ? AND seg_index = ?",
                (video_id, index),
            )
            if cur.rowcount <= 0:
                conn.rollback()
                return False
            remaining = conn.execute(
                "SELECT COUNT(*) AS n FROM segments WHERE video_id = ?",
                (video_id,),
            ).fetchone()
            conn.execute(
                """
                UPDATE transcripts
                SET segment_count = ?, updated_at = ?
                WHERE video_id = ?
                """,
                (int(remaining["n"] or 0), time.time(), video_id),
            )
            conn.commit()
            return True


def update_dialogue_segment_speakers(
    video_id: str,
    assignments: dict[int, str],
    *,
    config=None,
) -> int:
    """Set speaker labels for many cues. Empty string clears a label."""
    video_id = str(video_id or "").strip()
    if not video_id or not assignments:
        return 0
    rows: list[tuple[str, str, int]] = []
    for raw_index, raw_label in assignments.items():
        try:
            index = int(raw_index)
        except (TypeError, ValueError):
            continue
        rows.append((normalize_dialogue_speaker(raw_label), video_id, index))
    if not rows:
        return 0
    with _WRITE_LOCK:
        with _db(config=config) as conn:
            updated = int(len(rows))
            conn.executemany(
                """
                UPDATE segments
                SET speaker = ?
                WHERE video_id = ? AND seg_index = ?
                """,
                rows,
            )
            if updated > 0:
                conn.execute(
                    "UPDATE transcripts SET updated_at = ? WHERE video_id = ?",
                    (time.time(), video_id),
                )
            conn.commit()
            return updated


def update_dialogue_transcript_location(
    video_id: str,
    *,
    video_path: str = "",
    library_path: str = "",
    config=None,
) -> bool:
    """Point a saved transcript at the current media path after a rename/move."""
    video_id = str(video_id or "").strip()
    media = os.path.normpath(str(video_path or "").strip())
    if not video_id or not media:
        return False
    lib = canonicalize_library_path(library_path) if library_path else ""
    with _WRITE_LOCK:
        with _db(config=config) as conn:
            row = conn.execute(
                "SELECT video_path, library_path FROM transcripts WHERE video_id = ?",
                (video_id,),
            ).fetchone()
            if row is None:
                return False
            old_media = os.path.normpath(str(row["video_path"] or ""))
            old_lib = str(row["library_path"] or "").strip()
            same_media = os.path.normcase(old_media) == os.path.normcase(media)
            same_lib = (not lib) or (
                canonicalize_library_path(old_lib) == lib if old_lib else False
            )
            if same_media and same_lib:
                return False
            next_lib = lib or old_lib
            conn.execute(
                """
                UPDATE transcripts
                SET video_path = ?, library_path = ?, updated_at = ?
                WHERE video_id = ?
                """,
                (media, next_lib, time.time(), video_id),
            )
            conn.commit()
            return True


def rename_dialogue_speakers(
    video_id: str,
    old_speaker: str,
    new_speaker: str,
    *,
    config=None,
) -> int:
    """Rename every cue with ``old_speaker`` to ``new_speaker``. Returns rows changed."""
    video_id = str(video_id or "").strip()
    source = normalize_dialogue_speaker(old_speaker)
    target = normalize_dialogue_speaker(new_speaker)
    if not video_id or not source or source == target:
        return 0
    with _WRITE_LOCK:
        with _db(config=config) as conn:
            cur = conn.execute(
                """
                UPDATE segments
                SET speaker = ?
                WHERE video_id = ? AND speaker = ?
                """,
                (target, video_id, source),
            )
            updated = int(cur.rowcount or 0)
            if updated > 0:
                conn.execute(
                    "UPDATE transcripts SET updated_at = ? WHERE video_id = ?",
                    (time.time(), video_id),
                )
            conn.commit()
            return updated


def clear_dialogue_speakers(
    video_id: str,
    *,
    auto_only: bool = False,
    config=None,
) -> int:
    """Clear speaker labels on one video. Returns rows changed.

    When ``auto_only`` is True, only clustered placeholders like 声线1 / Voice 2 are cleared.
    """
    video_id = str(video_id or "").strip()
    if not video_id:
        return 0
    with _WRITE_LOCK:
        with _db(config=config) as conn:
            if auto_only:
                rows = conn.execute(
                    """
                    SELECT seg_index, speaker
                    FROM segments
                    WHERE video_id = ? AND IFNULL(speaker, '') != ''
                    """,
                    (video_id,),
                ).fetchall()
                targets = [
                    int(row["seg_index"])
                    for row in rows
                    if is_auto_speaker_label(row["speaker"])
                ]
                if not targets:
                    return 0
                placeholders = ",".join("?" for _ in targets)
                cur = conn.execute(
                    f"""
                    UPDATE segments
                    SET speaker = ''
                    WHERE video_id = ? AND seg_index IN ({placeholders})
                    """,
                    (video_id, *targets),
                )
            else:
                cur = conn.execute(
                    """
                    UPDATE segments
                    SET speaker = ''
                    WHERE video_id = ? AND IFNULL(speaker, '') != ''
                    """,
                    (video_id,),
                )
            updated = int(cur.rowcount or 0)
            if updated > 0:
                conn.execute(
                    "UPDATE transcripts SET updated_at = ? WHERE video_id = ?",
                    (time.time(), video_id),
                )
            conn.commit()
            return updated


def _payload_from_rows(
    meta: sqlite3.Row | None,
    segment_rows: list[sqlite3.Row],
) -> dict[str, Any] | None:
    if meta is None:
        return None
    segments = [
        {
            "seg_index": int(row["seg_index"] if "seg_index" in row.keys() else index),
            "start": float(row["start_sec"] or 0.0),
            "end": float(row["end_sec"] or 0.0),
            "text": str(row["text"] or ""),
            "language": str(row["language"] or ""),
            "asr_source": str(row["asr_source"] or ""),
            "speaker": normalize_dialogue_speaker(row["speaker"] if "speaker" in row.keys() else ""),
        }
        for index, row in enumerate(segment_rows)
    ]
    return {
        "video_id": str(meta["video_id"] or ""),
        "library_path": str(meta["library_path"] or ""),
        "video_path": str(meta["video_path"] or ""),
        "asr_source": str(meta["asr_source"] or ""),
        "segment_count": int(meta["segment_count"] or len(segments) or 0),
        "segments": segments,
    }


def load_dialogue_transcript(video_id: str, *, config=None) -> dict[str, Any] | None:
    video_id = str(video_id or "").strip()
    if not video_id:
        return None
    try:
        with _db(config=config) as conn:
            meta = conn.execute(
                "SELECT * FROM transcripts WHERE video_id = ?",
                (video_id,),
            ).fetchone()
            if meta is None:
                return None
            segment_rows = conn.execute(
                """
                SELECT seg_index, start_sec, end_sec, text, language, asr_source, speaker
                FROM segments
                WHERE video_id = ?
                ORDER BY seg_index
                """,
                (video_id,),
            ).fetchall()
            return _payload_from_rows(meta, list(segment_rows))
    except sqlite3.Error as exc:
        logger.warning("Unreadable dialogue transcript %s: %s", video_id, exc)
        return None


def delete_dialogue_transcript(video_id: str, *, config=None) -> bool:
    video_id = str(video_id or "").strip()
    if not video_id:
        return False
    with _WRITE_LOCK:
        with _db(config=config) as conn:
            cur = conn.execute("DELETE FROM transcripts WHERE video_id = ?", (video_id,))
            conn.commit()
            return cur.rowcount > 0


def rekey_dialogue_transcript_video_id(
    old_video_id: str,
    new_video_id: str,
    *,
    config=None,
) -> bool:
    """Move a transcript row (+segments) from old_video_id to new_video_id.

    Returns True when a row was relocated. No-op (False) when source missing,
    ids equal/blank, or the destination id already has a transcript.
    """
    old_id = str(old_video_id or "").strip()
    new_id = str(new_video_id or "").strip()
    if not old_id or not new_id or old_id == new_id:
        return False
    payload = load_dialogue_transcript(old_id, config=config)
    if payload is None:
        return False
    if load_dialogue_transcript(new_id, config=config) is not None:
        logger.warning(
            "Skip dialogue rekey %s -> %s: destination transcript already exists",
            old_id,
            new_id,
        )
        return False
    saved = save_dialogue_transcript(
        new_id,
        list(payload.get("segments") or []),
        library_path=str(payload.get("library_path") or ""),
        video_path=str(payload.get("video_path") or ""),
        asr_source=str(payload.get("asr_source") or ""),
        config=config,
    )
    if not saved.get("ok"):
        logger.warning(
            "Failed dialogue rekey %s -> %s: %s",
            old_id,
            new_id,
            saved.get("error"),
        )
        return False
    delete_dialogue_transcript(old_id, config=config)
    return True


def has_any_dialogue_transcript(*, config=None) -> bool:
    try:
        with _db(config=config) as conn:
            row = conn.execute("SELECT 1 FROM transcripts LIMIT 1").fetchone()
            return row is not None
    except sqlite3.Error:
        return False


def list_transcript_library_paths(*, config=None) -> list[str]:
    """Distinct non-empty library_path values recorded on shared transcripts."""
    paths: list[str] = []
    seen: set[str] = set()
    try:
        with _db(config=config) as conn:
            rows = conn.execute(
                """
                SELECT DISTINCT library_path
                FROM transcripts
                WHERE library_path IS NOT NULL AND TRIM(library_path) != ''
                ORDER BY library_path
                """
            ).fetchall()
    except sqlite3.Error:
        return []
    for row in rows:
        raw = str(row["library_path"] or "").strip()
        if not raw:
            continue
        key = canonicalize_library_path(raw)
        if not key or key in seen:
            continue
        seen.add(key)
        paths.append(key)
    return paths


def remap_transcript_library_roots(
    remaps: dict[str, str],
    *,
    config=None,
    video_ids_by_root: dict[str, list[str]] | None = None,
) -> dict:
    """Rewrite transcript ``library_path`` / ``video_path`` for PC-migrate remaps.

    ``remaps`` keys should be ``canonicalize_library_path`` results.
    """
    from src.storage.video_identity import rewrite_path_under_library_root

    if not remaps:
        return {"ok": True, "rows": 0}
    normalized = {
        canonicalize_library_path(old): os.path.normpath(
            os.path.abspath(os.path.expanduser(str(new or "").strip()))
        )
        for old, new in dict(remaps).items()
        if str(old or "").strip() and str(new or "").strip()
    }
    if not normalized:
        return {"ok": True, "rows": 0}
    id_to_new: dict[str, tuple[str, str]] = {}
    for old_key, vids in dict(video_ids_by_root or {}).items():
        old_canon = canonicalize_library_path(old_key)
        new_abs = normalized.get(old_canon)
        if not old_canon or not new_abs:
            continue
        for raw_id in vids or []:
            vid = str(raw_id or "").strip()
            if vid:
                id_to_new[vid] = (old_canon, new_abs)
    updated = 0
    with _WRITE_LOCK:
        with _db(config=config) as conn:
            rows = conn.execute(
                """
                SELECT video_id, video_path, library_path
                FROM transcripts
                WHERE library_path IS NOT NULL AND TRIM(library_path) != ''
                """
            ).fetchall()
            now = time.time()
            for row in rows:
                stored_lib = str(row["library_path"] or "").strip()
                if not stored_lib:
                    continue
                old_canon = canonicalize_library_path(stored_lib)
                new_abs = normalized.get(old_canon)
                video_id = str(row["video_id"] or "").strip()
                if not new_abs and video_id in id_to_new:
                    old_canon, new_abs = id_to_new[video_id]
                if not new_abs:
                    continue
                new_stored = canonicalize_library_path(new_abs)
                old_media = str(row["video_path"] or "").strip()
                new_media = rewrite_path_under_library_root(old_media, old_canon, new_abs)
                if new_media is None:
                    new_media = old_media
                conn.execute(
                    """
                    UPDATE transcripts
                    SET video_path = ?, library_path = ?, updated_at = ?
                    WHERE video_id = ?
                    """,
                    (os.path.normpath(new_media) if new_media else "", new_stored, now, video_id),
                )
                updated += 1
            conn.commit()
    return {"ok": True, "rows": updated}


def canonical_library_paths(library_path: str = "", library_paths=None) -> list[str]:
    """Canonical library roots from a single path and/or a list. Order kept."""
    ordered: list[str] = []
    seen: set[str] = set()
    raw_items = list(library_paths or [])
    if library_path:
        raw_items.append(library_path)
    for raw in raw_items:
        lib = canonicalize_library_path(str(raw or ""))
        if lib and lib not in seen:
            seen.add(lib)
            ordered.append(lib)
    return ordered


def _chunked(values: list[str], size: int = _IN_CHUNK) -> Iterator[list[str]]:
    for index in range(0, len(values), size):
        yield values[index : index + size]


def load_dialogue_transcript_info(video_id: str, *, config=None) -> dict[str, Any] | None:
    """Transcript metadata plus coverage. Does not load cue text."""
    video_id = str(video_id or "").strip()
    if not video_id:
        return None
    with _db(config=config) as conn:
        meta = conn.execute(
            """
            SELECT video_id, library_path, video_path, asr_source, segment_count, updated_at
            FROM transcripts
            WHERE video_id = ?
            """,
            (video_id,),
        ).fetchone()
        if meta is None:
            return None
        span = conn.execute(
            """
            SELECT MIN(start_sec) AS start_sec, MAX(end_sec) AS end_sec
            FROM segments
            WHERE video_id = ?
            """,
            (video_id,),
        ).fetchone()
        languages = [
            str(row["language"] or "").strip()
            for row in conn.execute(
                """
                SELECT DISTINCT language
                FROM segments
                WHERE video_id = ? AND language != ''
                ORDER BY language
                """,
                (video_id,),
            ).fetchall()
            if str(row["language"] or "").strip()
        ]
    start = None if span is None else span["start_sec"]
    end = None if span is None else span["end_sec"]
    return {
        "video_id": str(meta["video_id"] or ""),
        "library_path": str(meta["library_path"] or ""),
        "video_path": str(meta["video_path"] or ""),
        "asr_source": str(meta["asr_source"] or ""),
        "segment_count": int(meta["segment_count"] or 0),
        "updated_at": float(meta["updated_at"] or 0.0),
        "start_sec": None if start is None else float(start),
        "end_sec": None if end is None else float(end),
        "languages": languages,
    }


def list_dialogue_transcript_summaries(
    *,
    config=None,
    video_ids: list[str] | set[str] | None = None,
) -> list[dict[str, Any]]:
    """List transcript metadata without loading segment payloads."""
    want: list[str] | None = None
    if video_ids is not None:
        want = sorted({str(v).strip() for v in video_ids if str(v or "").strip()})
        if not want:
            return []

    records: list[dict[str, Any]] = []
    with _db(config=config) as conn:
        if want is None:
            source_rows = conn.execute(
                """
                SELECT video_id, library_path, video_path, asr_source, segment_count
                FROM transcripts
                ORDER BY video_id
                """
            ).fetchall()
        else:
            source_rows = []
            for chunk in _chunked(want):
                placeholders = ",".join("?" * len(chunk))
                source_rows.extend(
                    conn.execute(
                        f"""
                        SELECT video_id, library_path, video_path, asr_source, segment_count
                        FROM transcripts
                        WHERE video_id IN ({placeholders})
                        ORDER BY video_id
                        """,
                        chunk,
                    ).fetchall()
                )

        for row in source_rows:
            records.append(
                {
                    "video_id": str(row["video_id"] or ""),
                    "library_path": str(row["library_path"] or ""),
                    "video_path": str(row["video_path"] or ""),
                    "asr_source": str(row["asr_source"] or ""),
                    "segment_count": int(row["segment_count"] or 0),
                }
            )
    return records


def list_dialogue_transcript_records(
    *,
    config=None,
    video_ids: list[str] | set[str] | None = None,
    include_segments: bool = True,
) -> list[dict[str, Any]]:
    """List shared transcript payloads.

    Prefer ``list_dialogue_transcript_summaries`` for UI/stats. Full records with
    segments are only needed when callers must inspect cue text.
    """
    if not include_segments:
        return list_dialogue_transcript_summaries(config=config, video_ids=video_ids)

    summaries = list_dialogue_transcript_summaries(config=config, video_ids=video_ids)
    records: list[dict[str, Any]] = []
    for summary in summaries:
        payload = load_dialogue_transcript(str(summary.get("video_id") or ""), config=config)
        if payload:
            records.append(payload)
    return records


def iter_shared_transcript_segment_rows(
    *,
    config=None,
    video_id: str = "",
    video_ids: list[str] | set[str] | None = None,
    library_path: str = "",
):
    """Yield flat segment rows for one video, selected ids, or all videos."""
    want_video = str(video_id or "").strip()
    want_ids = None
    if video_ids is not None:
        want_ids = {str(v).strip() for v in video_ids if str(v or "").strip()}
        if not want_ids:
            return
    want_lib = canonicalize_library_path(library_path) if library_path else ""

    if want_video:
        targets = [want_video]
    elif want_ids is not None:
        targets = sorted(want_ids)
    else:
        targets = [
            str(item.get("video_id") or "").strip()
            for item in list_dialogue_transcript_summaries(config=config)
            if str(item.get("video_id") or "").strip()
        ]

    with _db(config=config) as conn:
        for vid in targets:
            if not vid:
                continue
            if want_ids is not None and vid not in want_ids:
                continue
            meta = conn.execute(
                "SELECT video_id, library_path, video_path, asr_source FROM transcripts WHERE video_id = ?",
                (vid,),
            ).fetchone()
            if meta is None:
                continue
            row_lib = canonicalize_library_path(str(meta["library_path"] or ""))
            if want_lib and row_lib != want_lib:
                continue
            media = str(meta["video_path"] or "")
            default_asr = str(meta["asr_source"] or "")
            segment_rows = conn.execute(
                """
                SELECT start_sec, end_sec, text, language, asr_source, speaker
                FROM segments
                WHERE video_id = ?
                ORDER BY start_sec, end_sec, seg_index
                """,
                (vid,),
            ).fetchall()
            for item in segment_rows:
                text = str(item["text"] or "").strip()
                if not text:
                    continue
                yield {
                    "video_id": vid,
                    "library_path": str(meta["library_path"] or ""),
                    "video_path": media,
                    "start": float(item["start_sec"] or 0.0),
                    "end": float(item["end_sec"] or 0.0),
                    "text": text,
                    "language": str(item["language"] or "").strip(),
                    "asr_source": str(item["asr_source"] or default_asr).strip(),
                    "speaker": normalize_dialogue_speaker(item["speaker"]),
                }


def normalize_dialogue_query(query: str) -> str:
    """Casefold + trim; keep inner spaces for multi-token English queries."""
    return str(query or "").strip().casefold()


def _nfkc_casefold(text: str) -> str:
    return unicodedata.normalize("NFKC", str(text or "")).casefold()


nfkc_casefold = _nfkc_casefold


def _strip_noise(text: str) -> str:
    """Remove spaces/punct so BT-style titles still match (``a.b_c`` ↔ ``abc``)."""
    return _TOKEN_SPLIT_RE.sub("", _nfkc_casefold(text))


def _dialogue_query_compact(needle: str) -> str:
    """Punctuation-free blob used to build single-char scatter keys."""
    return _strip_noise(needle)


def build_dialogue_scatter_keys(query: str) -> list[str]:
    """Unique single-char scatter points (order ignored)."""
    compact = _dialogue_query_compact(query)
    keys: list[str] = []
    seen: set[str] = set()
    for ch in compact:
        if not ch or ch in seen:
            continue
        seen.add(ch)
        keys.append(ch)
    return keys


def _scatter_hit_count(hay: str, hay_compact: str, keys: list[str]) -> tuple[int, int]:
    hits = 0
    for key in keys:
        if key in hay or key in hay_compact:
            hits += 1
    return hits, len(keys)


def _longest_query_subfield_len(hay: str, hay_compact: str, compact: str) -> int:
    """Longest contiguous query span that appears in the subtitle."""
    n = len(compact)
    if n == 0:
        return 0
    if compact in hay or compact in hay_compact:
        return n
    for length in range(n - 1, 0, -1):
        for index in range(0, n - length + 1):
            span = compact[index : index + length]
            if span in hay or span in hay_compact:
                return length
    return 0


def _fuzzy_dialogue_rank(text: str, query: str) -> tuple[int, float]:
    """(longest complete query subfield length, unordered scatter hit rate)."""
    needle = normalize_dialogue_query(query)
    if not needle:
        return 0, 0.0
    hay = _nfkc_casefold(text)
    if not hay:
        return 0, 0.0
    keys = build_dialogue_scatter_keys(needle)
    if not keys:
        return 0, 0.0
    hay_compact = _strip_noise(hay)
    compact = _dialogue_query_compact(needle)
    hits, total = _scatter_hit_count(hay, hay_compact, keys)
    scatter = float(hits / float(total)) if total else 0.0
    return _longest_query_subfield_len(hay, hay_compact, compact), scatter


def fuzzy_dialogue_match_score(text: str, query: str) -> float:
    """Unordered single-char hit rate (tie-break after complete subfields)."""
    return _fuzzy_dialogue_rank(text, query)[1]


def fuzzy_dialogue_accepts(score: float, query: str) -> bool:
    """Max freedom: any scatter landing counts."""
    return bool(build_dialogue_scatter_keys(query)) and score > 0.0


def _fuzzy_probe_needles(query: str) -> list[str]:
    """SQL OR prefilter = the same single-char scatter keys."""
    keys = build_dialogue_scatter_keys(query)
    return keys[:80]


def _fuzzy_candidate_cap(max_hits: int | None) -> int:
    """Upper bound on fuzzy SQL candidates before in-process ranking."""
    if max_hits is None:
        return 500
    return max(500, min(8000, int(max_hits) * 100))


def iter_matching_transcript_segment_rows(
    query: str,
    *,
    config=None,
    video_id: str = "",
    video_ids: list[str] | set[str] | None = None,
    library_path: str = "",
    library_paths=None,
    limit: int | None = None,
    match_mode: str = "exact",
):
    """Yield segment rows matching ``query``.

    ``match_mode``:
    - ``exact`` / ``segment`` / ``keyword``: contiguous casefolded substring (SQL INSTR)
    - ``fuzzy``: complete query subfields first, then unordered scatter hit-rate
    """
    needle = normalize_dialogue_query(query)
    if not needle:
        return

    mode = str(match_mode or "exact").strip().lower()
    if mode in {"fuzzy", "tolerant", "approx"}:
        mode = "fuzzy"
    else:
        mode = "exact"

    want_video = str(video_id or "").strip()
    want_ids: list[str] | None = None
    if video_ids is not None:
        want_ids = sorted({str(v).strip() for v in video_ids if str(v or "").strip()})
        if not want_ids:
            return
    want_libs = canonical_library_paths(library_path, library_paths)
    want_lib_set = set(want_libs)
    max_hits = int(limit) if limit is not None else None

    select_cols = """
        SELECT
          t.video_id AS video_id,
          t.library_path AS library_path,
          t.video_path AS video_path,
          s.start_sec AS start_sec,
          s.end_sec AS end_sec,
          s.text AS text,
          s.language AS language,
          COALESCE(NULLIF(s.asr_source, ''), t.asr_source) AS asr_source,
          s.speaker AS speaker,
          s.text_cf AS text_cf
        FROM segments s
        JOIN transcripts t ON t.video_id = s.video_id
    """

    def _row_dict(row: sqlite3.Row, *, score: float) -> dict[str, Any]:
        return {
            "video_id": str(row["video_id"] or ""),
            "library_path": str(row["library_path"] or ""),
            "video_path": str(row["video_path"] or ""),
            "start": float(row["start_sec"] or 0.0),
            "end": float(row["end_sec"] or 0.0),
            "text": str(row["text"] or "").strip(),
            "language": str(row["language"] or "").strip(),
            "asr_source": str(row["asr_source"] or "").strip(),
            "speaker": normalize_dialogue_speaker(row["speaker"] if "speaker" in row.keys() else ""),
            "score": float(score),
            "match_mode": mode,
        }

    with _db(config=config) as conn:
        if mode == "exact":
            yielded = 0
            base_select = select_cols + " WHERE instr(s.text_cf, ?) > 0"
            if len(want_libs) == 1:
                # Push library scope into SQL so LIMIT cannot exhaust on other libs first.
                base_select += " AND t.library_path = ?"
            elif want_libs:
                placeholders = ",".join("?" * len(want_libs))
                base_select += f" AND t.library_path IN ({placeholders})"

            def _emit_exact(sql: str, params: list[Any]) -> Iterator[dict[str, Any]]:
                nonlocal yielded
                for row in conn.execute(sql, params):
                    if want_lib_set:
                        row_lib = canonicalize_library_path(str(row["library_path"] or ""))
                        if row_lib not in want_lib_set:
                            continue
                    text = str(row["text"] or "").strip()
                    if not text:
                        continue
                    yield _row_dict(row, score=1.0)
                    yielded += 1
                    if max_hits is not None and yielded >= max_hits:
                        return

            order_limit = " ORDER BY t.video_id, s.start_sec, s.end_sec, s.seg_index"
            if max_hits is not None:
                order_limit += f" LIMIT {max(1, max_hits - yielded)}"

            def _exact_params(*extra: Any) -> list[Any]:
                params: list[Any] = [needle]
                params.extend(want_libs)
                params.extend(extra)
                return params

            if want_video:
                sql = base_select + " AND t.video_id = ?" + order_limit
                yield from _emit_exact(sql, _exact_params(want_video))
                return

            if want_ids is not None:
                for chunk in _chunked(want_ids):
                    if max_hits is not None and yielded >= max_hits:
                        return
                    placeholders = ",".join("?" * len(chunk))
                    sql = (
                        base_select
                        + f" AND t.video_id IN ({placeholders})"
                        + " ORDER BY t.video_id, s.start_sec, s.end_sec, s.seg_index"
                    )
                    params = _exact_params(*chunk)
                    if max_hits is not None:
                        sql += f" LIMIT {max(1, max_hits - yielded)}"
                    yield from _emit_exact(sql, params)
                return

            sql = base_select + order_limit
            yield from _emit_exact(sql, _exact_params())
            return

        # Fuzzy: OR any scatter char; complete subfields first, then hit rate.
        # Candidate fetch is per-video so ORDER BY video_id + LIMIT cannot starve later ids.
        probes = _fuzzy_probe_needles(needle)
        if not probes:
            return
        candidate_cap = _fuzzy_candidate_cap(max_hits)

        or_parts = ["instr(s.text_cf, ?) > 0" for _ in probes]
        where_params: list[Any] = list(probes)
        where_sql = "(" + " OR ".join(or_parts) + ")"
        if len(want_libs) == 1:
            where_sql = f"({where_sql}) AND t.library_path = ?"
            where_params = [*where_params, want_libs[0]]
        elif want_libs:
            placeholders = ",".join("?" * len(want_libs))
            where_sql = f"({where_sql}) AND t.library_path IN ({placeholders})"
            where_params = [*where_params, *want_libs]
        scored: list[tuple[int, dict[str, Any]]] = []
        seen_keys: set[tuple[str, float, float, str]] = set()

        def _collect(sql: str, params: list[Any]) -> None:
            for row in conn.execute(sql, params):
                if want_lib_set:
                    row_lib = canonicalize_library_path(str(row["library_path"] or ""))
                    if row_lib not in want_lib_set:
                        continue
                text = str(row["text"] or "").strip()
                if not text:
                    continue
                text_cf = str(row["text_cf"] or "").strip() or text.casefold()
                subfield_len, score = _fuzzy_dialogue_rank(text_cf, needle)
                if not fuzzy_dialogue_accepts(score, needle):
                    continue
                key = (
                    str(row["video_id"] or ""),
                    round(float(row["start_sec"] or 0.0), 3),
                    round(float(row["end_sec"] or 0.0), 3),
                    text,
                )
                if key in seen_keys:
                    continue
                seen_keys.add(key)
                scored.append((subfield_len, _row_dict(row, score=score)))

        within_video_order = " ORDER BY s.start_sec, s.end_sec, s.seg_index"

        if want_video:
            target_ids = [want_video]
        elif want_ids is not None:
            target_ids = list(want_ids)
        else:
            id_sql = (
                "SELECT DISTINCT t.video_id AS video_id"
                " FROM segments s"
                " JOIN transcripts t ON t.video_id = s.video_id"
                f" WHERE {where_sql}"
            )
            target_ids = [
                str(row["video_id"] or "").strip()
                for row in conn.execute(id_sql, list(where_params))
                if str(row["video_id"] or "").strip()
            ]

        if not target_ids:
            return

        per_video = max(8, candidate_cap // max(1, len(target_ids)))
        # Hard ceiling per video so a single chatty video cannot dominate.
        per_video = min(per_video, candidate_cap)

        for vid in target_ids:
            params = [*where_params, vid]
            sql = (
                select_cols
                + " WHERE "
                + where_sql
                + " AND t.video_id = ?"
                + within_video_order
                + f" LIMIT {per_video}"
            )
            _collect(sql, params)

        scored.sort(
            key=lambda item: (
                -int(item[0] or 0),
                -float(item[1].get("score") or 0.0),
                str(item[1].get("video_id") or ""),
                float(item[1].get("start") or 0.0),
            )
        )
        if max_hits is not None:
            scored = scored[: max(1, max_hits)]
        yield from (item[1] for item in scored)


def list_shared_transcript_segments(
    video_id: str = "",
    *,
    config=None,
    video_ids: list[str] | set[str] | None = None,
    library_path: str = "",
) -> list[dict[str, Any]]:
    """Flat segment rows for one video, selected ids, or all videos."""
    rows = list(
        iter_shared_transcript_segment_rows(
            config=config,
            video_id=video_id,
            video_ids=video_ids,
            library_path=library_path,
        )
    )
    rows.sort(key=lambda item: (item["video_id"], item["start"], item["end"]))
    return rows


def ensure_shared_transcripts(*, config=None) -> int:
    """Ensure the shared SQLite transcript store exists (no Lance import)."""
    os.makedirs(get_dialogue_store_dir(config=config), exist_ok=True)
    with _db(config=config):
        pass
    return 0
