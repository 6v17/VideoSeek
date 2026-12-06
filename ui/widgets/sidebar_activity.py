"""Sidebar footer activity: decode rate, search time, and the index queue.

Numbers come from progress tokens and the search clock. The widget only paints them.
"""

from __future__ import annotations

import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from src.app.indexing_progress import parse_progress_token
from ui.widgets.styles import repolish_widget


def queue_left(file_index: int, file_total: int) -> int:
    """Files still in this index run, including the one being processed."""
    total = max(0, int(file_total or 0))
    if total <= 0:
        return 0
    index = max(1, int(file_index or 1))
    return max(0, total - index + 1)


class FrameRateTracker:
    """Frames per second from decode-stage progress on one file."""

    def __init__(self) -> None:
        self.rate = 0.0
        self._file_index: int | None = None
        self._last_done: int | None = None
        self._last_at: float | None = None

    def observe(self, *, stage: str, file_index: int, done: int, now: float) -> float:
        if str(stage or "").strip().lower() != "decode":
            return self.rate
        file_index = int(file_index or 0)
        done = max(0, int(done or 0))
        now = float(now)
        if self._file_index != file_index or self._last_at is None:
            self._file_index = file_index
            self._last_done = done
            self._last_at = now
            return self.rate
        elapsed = now - float(self._last_at)
        delta = done - int(self._last_done or 0)
        self._last_done = done
        self._last_at = now
        if elapsed >= 0.2 and delta > 0:
            self.rate = delta / elapsed
        return self.rate

    def clear(self) -> None:
        self.rate = 0.0
        self._file_index = None
        self._last_done = None
        self._last_at = None


def format_frame_rate(rate: float) -> str:
    if rate <= 0:
        return "—"
    if rate >= 10:
        return f"{rate:.0f}/s"
    return f"{rate:.1f}/s"


def format_search_seconds(elapsed: float | None, *, live: bool) -> str:
    if elapsed is None or (float(elapsed) <= 0 and not live):
        return "—"
    return f"{max(0.0, float(elapsed)):.1f}s"


def format_queue(count: int) -> str:
    return str(max(0, int(count or 0)))


def _mark_live(label: QLabel, live: bool) -> None:
    state = "live" if live else ""
    if str(label.property("state") or "") == state:
        return
    label.setProperty("state", state)
    repolish_widget(label)


class SidebarActivity(QWidget):
    """Three readings above the sidebar footer. Idle shows dashes and a zero queue."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("SidebarActivity")
        self._rate = FrameRateTracker()
        self._search_started = 0.0
        self._search_live = False
        self._labels = {
            "frames": "抽帧",
            "search": "检索",
            "queue": "队列",
        }

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 4, 12, 0)
        layout.setSpacing(2)
        self.value_frames = self._add_row(layout, "frames")
        self.value_search = self._add_row(layout, "search")
        self.value_queue = self._add_row(layout, "queue")
        self._paint_rate(0.0, live=False)
        self._paint_search(None, live=False)
        self._paint_queue(0)

        self._search_timer = QTimer(self)
        self._search_timer.setInterval(200)
        self._search_timer.timeout.connect(self._tick_search)

    def _add_row(self, layout: QVBoxLayout, key: str) -> QLabel:
        row = QWidget(self)
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(8)
        caption = QLabel(self._labels[key], row)
        caption.setObjectName("SidebarActivityLabel")
        value = QLabel("—", row)
        value.setObjectName("SidebarActivityValue")
        value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        row_layout.addWidget(caption, 1)
        row_layout.addWidget(value, 0)
        layout.addWidget(row)
        setattr(self, f"label_{key}", caption)
        return value

    def apply_labels(self, texts: dict) -> None:
        frames = str(texts.get("sidebar_activity_frames") or "抽帧")
        search = str(texts.get("sidebar_activity_search") or "检索")
        queue = str(texts.get("sidebar_activity_queue") or "队列")
        self.label_frames.setText(frames)
        self.label_search.setText(search)
        self.label_queue.setText(queue)

    def note_index(self, text: str, *, now: float | None = None) -> None:
        payload = parse_progress_token(text)
        if not payload:
            return
        moment = time.monotonic() if now is None else float(now)
        rate = self._rate.observe(
            stage=str(payload.get("stage") or ""),
            file_index=int(payload.get("file_index") or 0),
            done=int(payload.get("done") or 0),
            now=moment,
        )
        decoding = str(payload.get("stage") or "").strip().lower() == "decode"
        self._paint_rate(rate, live=decoding and rate > 0)
        self._paint_queue(queue_left(int(payload.get("file_index") or 0), int(payload.get("file_total") or 0)))

    def note_index_idle(self) -> None:
        self._rate.clear()
        self._paint_rate(0.0, live=False)
        self._paint_queue(0)

    def begin_search(self, started_at: float) -> None:
        self._search_started = float(started_at or 0.0)
        self._search_live = self._search_started > 0
        self._paint_search(0.0 if self._search_live else None, live=self._search_live)
        if self._search_live:
            self._search_timer.start()
        else:
            self._search_timer.stop()

    def end_search(self, elapsed: float | None = None) -> None:
        self._search_timer.stop()
        self._search_live = False
        if elapsed is None and self._search_started > 0:
            elapsed = max(0.0, time.time() - self._search_started)
        self._paint_search(elapsed, live=False)

    def _tick_search(self) -> None:
        if not self._search_live or self._search_started <= 0:
            self._search_timer.stop()
            return
        self._paint_search(max(0.0, time.time() - self._search_started), live=True)

    def _paint_rate(self, rate: float, *, live: bool) -> None:
        self.value_frames.setText(format_frame_rate(rate))
        _mark_live(self.value_frames, live)

    def _paint_search(self, elapsed: float | None, *, live: bool) -> None:
        self.value_search.setText(format_search_seconds(elapsed, live=live))
        _mark_live(self.value_search, live)

    def _paint_queue(self, count: int) -> None:
        waiting = max(0, int(count or 0))
        self.value_queue.setText(format_queue(waiting))
        _mark_live(self.value_queue, waiting > 0)
