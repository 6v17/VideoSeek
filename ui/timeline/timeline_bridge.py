"""JSON message bridge between the web timeline and the Python edit session.

One slot takes a JSON string from the page and one signal sends a JSON string
back. The bridge owns the protocol only: edits go to ``EditSession``, transport
keys go out as signals, and nothing here knows about VLC or WebEngine.
"""

from __future__ import annotations

import json
import time
from typing import Any, Mapping

from PySide6.QtCore import QObject, Signal, Slot

from src.app.logging_utils import get_logger
from src.services.edit_project_service import EditResult, EditSession

logger = get_logger("timeline_bridge")

PROTOCOL_VERSION = 1


class TimelineBridge(QObject):
    message_ready = Signal(str)  # -> web editor, one JSON string per message
    message_received = Signal(dict)  # every decoded inbound message (harness / logging)
    seek_requested = Signal(float)  # timeline seconds
    play_requested = Signal(bool)  # wanted playing state

    def __init__(self, session: EditSession, parent=None):
        super().__init__(parent)
        self._session = session
        self._next_request_id = 1
        self._last_playhead: tuple[float, bool] | None = None
        # Wall time the last inbound message spent in Python (harness reads it).
        self.last_handle_sec = 0.0

    @property
    def session(self) -> EditSession:
        return self._session

    # ---- inbound (web -> Python) ----

    @Slot(str)
    def post_message(self, raw: str) -> None:
        try:
            payload = json.loads(raw)
        except (TypeError, ValueError):
            logger.debug("timeline bridge dropped a malformed message")
            return
        if not isinstance(payload, dict):
            return
        self.message_received.emit(payload)
        started = time.perf_counter()
        try:
            self.handle(payload)
        except Exception:
            logger.exception("timeline bridge failed to handle %r", payload.get("type"))
        self.last_handle_sec = time.perf_counter() - started

    def handle(self, message: Mapping[str, Any]) -> None:
        kind = str(message.get("type") or "").strip()
        if kind == "ready":
            self.send({"type": "hello", "protocol": PROTOCOL_VERSION})
            self.push_state()
        elif kind == "request_state":
            self.push_state()
        elif kind == "echo":
            self.send({"type": "echo_reply", "id": message.get("id")})
        elif kind == "reply":
            pass  # answered to whoever sent the request
        elif kind == "seek":
            self._emit_seek(message)
        elif kind == "set_playing":
            self.play_requested.emit(bool(message.get("playing")))
        elif kind == "preview":
            self.send({"type": "preview_result", **self._session.preview(message)})
        elif kind == "commit":
            result = self._session.commit(message)
            self._send_result("commit", message.get("op_id"), result)
            if result.ok:
                self.push_state()
        elif kind in ("undo", "redo"):
            self._send_result(kind, message.get("op_id"), getattr(self._session, kind)())
            self.push_state()
        elif kind == "log":
            logger.info("web timeline: %s", message.get("message"))
        else:
            self.send({"type": "error", "code": "unknown_type", "detail": kind})

    # ---- outbound (Python -> web) ----

    def send(self, payload: Mapping[str, Any]) -> None:
        try:
            self.message_ready.emit(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
        except (TypeError, ValueError) as exc:
            logger.warning("timeline bridge could not encode %r: %s", payload.get("type"), exc)

    def push_state(self) -> None:
        self.send(self._session.state_payload())

    def set_playhead(self, timeline_sec: float, playing: bool) -> None:
        """Publish the playhead; repeated identical readings are not sent."""
        current = (round(float(timeline_sec), 3), bool(playing))
        if current == self._last_playhead:
            return
        self._last_playhead = current
        self.send({"type": "playhead", "t": current[0], "playing": current[1]})

    def request(self, kind: str, params: Mapping[str, Any] | None = None) -> int:
        """Ask the page to run something and reply with the same id."""
        request_id = self._next_request_id
        self._next_request_id += 1
        self.send({"type": "request", "id": request_id, "kind": kind, "params": dict(params or {})})
        return request_id

    # ---- helpers ----

    def _emit_seek(self, message: Mapping[str, Any]) -> None:
        try:
            timeline_sec = float(message.get("t"))
        except (TypeError, ValueError):
            return
        if timeline_sec != timeline_sec or timeline_sec < 0.0:
            return
        self.seek_requested.emit(timeline_sec)

    def _send_result(self, kind: str, op_id: Any, result: EditResult) -> None:
        self.send(
            {
                "type": "ack",
                "kind": kind,
                "op_id": op_id,
                "ok": result.ok,
                "revision": result.revision,
                "code": result.code,
                "detail": result.detail,
                "cue_ids": list(result.cue_ids),
            }
        )
