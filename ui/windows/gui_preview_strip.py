"""Same-video preview candidates and the clip detail card."""

from __future__ import annotations

import os

from PySide6.QtCore import QSize, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from src.app.logging_utils import get_logger
from src.app.path_display import readable_media_location, video_display_name
from src.domain.search_hit import coerce_search_hit
from src.utils import format_timecode_range, format_timecode_seconds
from ui.views.table_views import result_mode_label as _result_mode_label
from ui.widgets.styles import repolish_widget

logger = get_logger("gui_preview")


class _NearbyCandidateButton(QPushButton):
    def __init__(self, on_activate):
        super().__init__()
        self._on_activate = on_activate

    def mouseDoubleClickEvent(self, event):  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and callable(self._on_activate):
            self._on_activate()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class _NearbyCandidateTile(QWidget):
    """Same-video candidate. Double-click plays; a single click does not."""

    def __init__(self, on_activate):
        super().__init__()
        self._on_activate = on_activate
        self._hit_path = ""
        self._hit_start = 0.0
        self.setFixedSize(112, 84)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(2)
        self.thumb = _NearbyCandidateButton(on_activate)
        self.thumb.setObjectName("SearchPreviewStripThumb")
        self.thumb.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.thumb.setFixedSize(112, 64)
        self.caption = QLabel()
        self.caption.setObjectName("SearchPreviewStripCaption")
        self.caption.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter)
        column.addWidget(self.thumb)
        column.addWidget(self.caption)

    def mouseDoubleClickEvent(self, event):  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and callable(self._on_activate):
            self._on_activate()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class _SameVideoThumbLoader(QThread):
    """Decode one video's candidate frames with a single open file, in time order."""

    thumb_ready = Signal(int, str, float, object)

    def __init__(self, generation: int, jobs: list):
        super().__init__()
        self.generation = int(generation)
        self.jobs = list(jobs)
        self._running = True

    def stop(self) -> None:
        self._running = False

    def run(self) -> None:
        from src.app.config import load_config
        from src.media.thumbnail import (
            ffmpeg_capture_frame as _ffmpeg_capture_frame,
            is_blank_preview_frame,
            load_cv2 as _cv2,
            nudge_off_blank_frame,
            preview_max_drift_sec,
            read_captured_frame,
        )
        from ui.thumb_cache import get_thumb_cache

        if not self._running:
            return
        config = load_config()
        thumb_width = int(config.get("thumb_width", 130) or 130)
        thumb_height = int(config.get("thumb_height", 75) or 75)
        cache = get_thumb_cache()
        grouped: dict[str, list] = {}
        for path, start, end in self.jobs:
            grouped.setdefault(str(path), []).append((float(start), float(end)))

        cv2 = _cv2()
        for path, spans in grouped.items():
            if not self._running or self.isInterruptionRequested():
                return
            spans.sort(key=lambda item: _thumb_sample_time(item[0], item[1]))
            if str(path).lower().startswith(("http://", "https://")):
                from src.media.thumbnail import get_single_thumbnail

                for start, end in spans:
                    if not self._running or self.isInterruptionRequested():
                        return
                    sample = _thumb_sample_time(start, end)
                    frame = get_single_thumbnail(
                        path,
                        sample,
                        max_drift_sec=preview_max_drift_sec(start, end),
                        segment_start=float(start),
                        segment_end=float(end),
                    )
                    if frame is None:
                        continue
                    image = _scaled_thumb_image(cv2, frame, thumb_width, thumb_height)
                    if image is None:
                        continue
                    cache.put(cache.make_key(path, sample, thumb_width, thumb_height), image)
                    self.thumb_ready.emit(self.generation, path, float(start), image)
                continue
            capture = cv2.VideoCapture(path)
            try:
                opened = capture.isOpened()
                for start, end in spans:
                    if not self._running or self.isInterruptionRequested():
                        return
                    sample = _thumb_sample_time(start, end)
                    frame = None
                    landed = None
                    if opened:
                        frame, landed = read_captured_frame(capture, cv2, sample)
                    drift = preview_max_drift_sec(start, end)
                    # Keep the fast keyframe when it is already near the clip middle.
                    if (
                        frame is not None
                        and drift is not None
                        and landed is not None
                        and abs(float(landed) - sample) > drift
                    ):
                        frame = None
                    elif frame is not None and drift is not None:
                        frame = nudge_off_blank_frame(
                            capture,
                            cv2,
                            frame,
                            sample,
                            start_sec=float(start),
                            end_sec=float(end),
                        )
                    elif frame is not None and drift is None and is_blank_preview_frame(frame):
                        frame = None
                    if frame is None:
                        frame = _ffmpeg_capture_frame(path, sample, timeout_sec=3.0)
                    if frame is None:
                        continue
                    image = _scaled_thumb_image(cv2, frame, thumb_width, thumb_height)
                    if image is None:
                        continue
                    cache.put(cache.make_key(path, sample, thumb_width, thumb_height), image)
                    self.thumb_ready.emit(self.generation, path, float(start), image)
            finally:
                capture.release()



def _thumb_sample_time(start: float, end: float) -> float:
    from src.media.thumbnail import preview_sample_time

    return preview_sample_time(start, end)


def _scaled_thumb_image(cv2, frame, width: int, height: int):
    from PySide6.QtGui import QImage

    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    frame_h, frame_w, _ = rgb.shape
    image = QImage(rgb.data, frame_w, frame_h, frame_w * 3, QImage.Format.Format_RGB888).copy()
    return image.scaled(
        int(width),
        int(height),
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.FastTransformation,
    )


class PreviewStripMixin:
    """Candidate strip, thumbnails, and clip details.

    Mixed into ``ui.windows.preview.PreviewGuiMixin``.
    """

    def _preview_strip_signature_matches(self, page, signature) -> bool:
        if getattr(page, "_strip_signature", None) != signature:
            return False
        row = getattr(page, "preview_strip_row", None)
        return row is not None and row.count() > 0

    def _focus_preview_strip_selection(self, page, current_path: str, current_start: float) -> bool:
        """Move the highlight. Keep the tiles that are already on the strip."""
        if not self._select_search_preview_strip_hit(current_path, current_start):
            return False
        row = page.preview_strip_row
        for index in range(row.count()):
            item = row.itemAt(index)
            tile = item.widget() if item is not None else None
            thumb = getattr(tile, "thumb", None)
            if thumb is not None and bool(thumb.property("selected")):
                page.preview_strip.ensureWidgetVisible(tile)
                break
        return True

    def _fill_search_preview_context(self, current_path: str, current_start: float) -> None:
        self._fill_search_preview_strip(current_path, current_start)
        if self._preview_chrome() is getattr(self, "search_page", None):
            self._fill_search_preview_detail(current_path, current_start)

    def _fill_dialogue_preview_strip(self, current_path: str, current_start: float) -> None:
        """Same embedded player. The strip lists this video's dialogue lines."""
        page = self._preview_chrome()
        if page is None:
            return
        self._sync_preview_layer_chrome()
        from src.app.config import load_config
        from src.services.understanding_dialogue import list_understanding_dialogue_cues

        video_id = str(getattr(self, "_preview_dialogue_video_id", "") or "")
        cues = (
            list_understanding_dialogue_cues(video_id, video_path=current_path, config=load_config())
            if video_id
            else []
        )
        signature = (
            "dialogue",
            video_id,
            tuple(
                (
                    round(float(cue.get("start") or 0.0), 3),
                    round(float(cue.get("end") or 0.0), 3),
                    str(cue.get("text") or ""),
                )
                for cue in cues
            ),
        )
        if self._preview_strip_signature_matches(page, signature):
            self._focus_preview_strip_selection(page, current_path, current_start)
            return
        row = page.preview_strip_row
        while row.count():
            item = row.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        page.preview_strip_wrap.setVisible(bool(cues))
        path = str(current_path or "")
        nearest = sorted(
            cues,
            key=lambda cue: abs(float(cue.get("start") or 0.0) - float(current_start or 0.0)),
        )
        thumb_starts = {round(float(cue.get("start") or 0.0), 3) for cue in nearest[:36]}
        selected_button = None
        pixmaps = self._page_preview_pixmaps()
        thumb_size = self._candidate_thumb_size()
        missing = []
        for cue in cues:
            start = float(cue.get("start") or 0.0)
            end = float(cue.get("end") or start)
            text = str(cue.get("text") or "").strip()
            pix = self._pixmap_for_hit(pixmaps, path, start)
            if pix is None or pix.isNull():
                pix = self._cached_candidate_thumb(path, start, end, thumb_size)
            if (pix is None or pix.isNull()) and round(start, 3) in thumb_starts:
                missing.append((path, start, end))
                pix = None

            def activate(p=path, s=start, e=end):
                self._switch_search_preview(p, s, e)

            tile = _NearbyCandidateTile(activate)
            tile._hit_path = path
            tile._hit_start = start
            tile.caption.setText(format_timecode_seconds(start))
            tile.thumb.setToolTip(f"{format_timecode_range(start, end)}\n{text}")
            if pix is not None and not pix.isNull():
                tile.thumb.setIcon(QIcon(pix))
                tile.thumb.setIconSize(QSize(108, 60))
            selected = self._same_preview_hit(path, start, current_path, current_start)
            tile.thumb.setProperty("selected", selected)
            repolish_widget(tile.thumb)
            row.addWidget(tile, 0)
            if selected:
                selected_button = tile
        host = page.preview_strip_host
        width = max(host.width(), 8 + len(cues) * 120)
        host.setMinimumWidth(width)
        host.resize(width, 86)
        if selected_button is not None:
            page.preview_strip.ensureWidgetVisible(selected_button)
        page._strip_signature = signature
        self._start_same_video_thumb_loader(missing)

    def _fill_chunk_preview_strip(self, current_path: str, current_start: float) -> None:
        """Same embedded player. The strip lists this video's understanding chunks."""
        page = self._preview_chrome()
        if page is None:
            return
        self._sync_preview_layer_chrome()
        chunks = list(getattr(self, "understanding_index_chunks", []) or [])
        payloads = dict(getattr(self, "understanding_chunk_payloads", {}) or {})
        signature = (
            "chunks",
            self._norm_media_path(current_path),
            tuple(
                (
                    round(float(chunk.get("start") or 0.0), 3),
                    round(float(chunk.get("end") or 0.0), 3),
                    str((payloads.get(index) or {}).get("visible") or (payloads.get(index) or {}).get("change") or ""),
                )
                for index, chunk in enumerate(chunks)
            ),
        )
        if self._preview_strip_signature_matches(page, signature):
            self._focus_preview_strip_selection(page, current_path, current_start)
            return
        row = page.preview_strip_row
        while row.count():
            item = row.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        page.preview_strip_wrap.setVisible(bool(chunks))
        path = str(current_path or "")
        nearest = sorted(
            range(len(chunks)),
            key=lambda index: abs(float(chunks[index].get("start") or 0.0) - float(current_start or 0.0)),
        )
        thumb_starts = {
            round(float(chunks[index].get("start") or 0.0), 3) for index in nearest[:36]
        }
        selected_button = None
        pixmaps = self._page_preview_pixmaps()
        thumb_size = self._candidate_thumb_size()
        missing = []
        for index, chunk in enumerate(chunks):
            start = float(chunk.get("start") or 0.0)
            end = float(chunk.get("end") or start)
            if end <= start:
                end = start + 0.1
            payload = dict(payloads.get(index) or {})
            text = str(payload.get("visible") or payload.get("change") or "").strip()
            pix = self._pixmap_for_hit(pixmaps, path, start)
            if pix is None or pix.isNull():
                pix = self._cached_candidate_thumb(path, start, end, thumb_size)
            if (pix is None or pix.isNull()) and round(start, 3) in thumb_starts:
                missing.append((path, start, end))
                pix = None

            def activate(p=path, s=start, e=end):
                self._switch_search_preview(p, s, e)

            tile = _NearbyCandidateTile(activate)
            tile._hit_path = path
            tile._hit_start = start
            tile.caption.setText(str(index + 1))
            tip = format_timecode_range(start, end)
            if text:
                tip = f"{tip}\n{text}"
            tile.thumb.setToolTip(tip)
            if pix is not None and not pix.isNull():
                tile.thumb.setIcon(QIcon(pix))
                tile.thumb.setIconSize(QSize(108, 60))
            selected = self._same_preview_hit(path, start, current_path, current_start)
            tile.thumb.setProperty("selected", selected)
            repolish_widget(tile.thumb)
            row.addWidget(tile, 0)
            if selected:
                selected_button = tile
        host = page.preview_strip_host
        width = max(host.width(), 8 + len(chunks) * 120)
        host.setMinimumWidth(width)
        host.resize(width, 86)
        if selected_button is not None:
            page.preview_strip.ensureWidgetVisible(selected_button)
        page._strip_signature = signature
        self._start_same_video_thumb_loader(missing)

    def _fill_search_preview_strip(self, current_path: str, current_start: float) -> None:
        if str(getattr(self, "_preview_strip_kind", "") or "") == "dialogue":
            self._fill_dialogue_preview_strip(current_path, current_start)
            return
        if str(getattr(self, "_preview_strip_kind", "") or "") == "chunks":
            self._fill_chunk_preview_strip(current_path, current_start)
            return
        page = self._preview_chrome()
        if page is None:
            return
        hits = self._same_video_candidates(current_path)
        signature = (
            "search",
            tuple(
                (
                    self._norm_media_path(path),
                    round(float(start), 3),
                    round(float(end), 3),
                )
                for path, start, end, _score, _kind, _text in hits
            ),
        )
        if self._preview_strip_signature_matches(page, signature):
            self._focus_preview_strip_selection(page, current_path, current_start)
            return
        row = page.preview_strip_row
        while row.count():
            item = row.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        page.preview_strip_wrap.setVisible(True)
        selected_button = None
        pixmaps = self._page_preview_pixmaps()
        thumb_size = self._candidate_thumb_size()
        missing = []
        for path, start, end, score, _kind, _text in hits:
            pix = self._pixmap_for_hit(pixmaps, path, start)
            if pix is None or pix.isNull():
                pix = self._cached_candidate_thumb(path, start, end, thumb_size)
            if pix is None or pix.isNull():
                missing.append((path, start, end))
                pix = None

            def activate(p=path, s=start, e=end):
                self._switch_search_preview(p, s, e)

            tile = _NearbyCandidateTile(activate)
            tile._hit_path = path
            tile._hit_start = float(start)
            tile.caption.setText(format_timecode_seconds(float(start)))
            tile.thumb.setToolTip(
                f"{format_timecode_range(start, end)}\n{int(float(score) * 100)}%"
            )
            if pix is not None and not pix.isNull():
                tile.thumb.setIcon(QIcon(pix))
                tile.thumb.setIconSize(QSize(108, 60))
            selected = self._same_preview_hit(path, start, current_path, current_start)
            tile.thumb.setProperty("selected", selected)
            repolish_widget(tile.thumb)
            row.addWidget(tile, 0)
            if selected:
                selected_button = tile
        host = page.preview_strip_host
        width = max(host.width(), 8 + len(hits) * 120)
        host.setMinimumWidth(width)
        host.resize(width, 86)
        if selected_button is not None:
            page.preview_strip.ensureWidgetVisible(selected_button)
        page._strip_signature = signature
        self._start_same_video_thumb_loader(missing)

    def _select_search_preview_strip_hit(self, current_path: str, current_start: float) -> bool:
        """Highlight the playing candidate without rebuilding the strip."""
        page = self._preview_chrome()
        if page is None:
            return False
        row = page.preview_strip_row
        found = False
        for index in range(row.count()):
            item = row.itemAt(index)
            tile = item.widget() if item is not None else None
            if tile is None or not hasattr(tile, "thumb"):
                continue
            selected = self._same_preview_hit(
                getattr(tile, "_hit_path", ""),
                getattr(tile, "_hit_start", 0.0),
                current_path,
                current_start,
            )
            found = found or selected
            if bool(tile.thumb.property("selected")) == selected:
                continue
            tile.thumb.setProperty("selected", selected)
            repolish_widget(tile.thumb)
        return found

    def _candidate_thumb_size(self) -> tuple[int, int]:
        cached = getattr(self, "_candidate_thumb_size_cached", None)
        if cached is not None:
            return cached
        from src.app.config import load_config

        config = load_config()
        size = (
            int(config.get("thumb_width", 130) or 130),
            int(config.get("thumb_height", 75) or 75),
        )
        self._candidate_thumb_size_cached = size
        return size

    def _cached_candidate_thumb(self, path: str, start: float, end: float, thumb_size=None):
        from ui.thumb_cache import get_thumb_cache

        if thumb_size is None:
            thumb_size = self._candidate_thumb_size()
        width, height = thumb_size
        cache = get_thumb_cache()
        key = cache.make_key(
            path,
            _thumb_sample_time(start, end),
            width,
            height,
        )
        image = cache.get(key)
        if image is None:
            return None
        from PySide6.QtGui import QImage

        if isinstance(image, QImage):
            if image.isNull():
                return None
            return QPixmap.fromImage(image)
        if isinstance(image, QPixmap):
            return None if image.isNull() else image
        return None

    def _start_same_video_thumb_loader(self, jobs: list) -> None:
        previous = getattr(self, "_same_video_thumb_thread", None)
        if previous is not None:
            previous.stop()
            try:
                previous.thumb_ready.disconnect(self._on_same_video_thumb)
            except (RuntimeError, TypeError):
                pass
        if not jobs:
            self._same_video_thumb_thread = None
            return
        self._strip_thumb_generation = int(getattr(self, "_strip_thumb_generation", 0) or 0) + 1
        thread = _SameVideoThumbLoader(self._strip_thumb_generation, jobs)
        thread.thumb_ready.connect(self._on_same_video_thumb)
        self._same_video_thumb_thread = thread
        thread.start()

    def _on_same_video_thumb(self, generation: int, path: str, start: float, image) -> None:
        if int(generation) != int(getattr(self, "_strip_thumb_generation", 0) or 0):
            return
        page = self._preview_chrome()
        if page is None or image is None:
            return
        from PySide6.QtGui import QImage

        pixmap = QPixmap.fromImage(image) if isinstance(image, QImage) else image
        if pixmap is None or getattr(pixmap, "isNull", lambda: True)():
            return
        strip = page.preview_strip_row
        for index in range(strip.count()):
            tile = strip.itemAt(index).widget()
            if tile is None:
                continue
            if not self._same_preview_hit(getattr(tile, "_hit_path", ""), getattr(tile, "_hit_start", 0.0), path, start):
                continue
            thumb = getattr(tile, "thumb", None)
            if thumb is None:
                continue
            thumb.setIcon(QIcon(pixmap))
            thumb.setIconSize(QSize(108, 60))
            thumb.setText("")
            return

    def _fill_search_preview_detail(self, current_path: str, current_start: float) -> None:
        page = getattr(self, "search_page", None)
        if page is None:
            return
        hit = self._candidate_hit(current_path, current_start)
        path = str(current_path or "")
        start = float(current_start or 0.0)
        end = start
        score = 0.0
        kind = "frame"
        matched = ""
        if hit is not None:
            path = str(hit.video_path or path)
            start = float(hit.start_sec)
            end = float(hit.end_sec)
            score = float(hit.score)
            kind = str(hit.match_kind or "frame")
            matched = str(hit.matched_text or "").strip()
        texts = dict(getattr(self, "texts", None) or {})
        texts.setdefault("result_mode_frame", "帧级")
        texts.setdefault("result_mode_chunk", "片段")
        texts.setdefault("result_mode_video", "视频")
        texts.setdefault("result_mode_dialogue", "字幕")
        texts.setdefault("result_mode_tags", "标签")
        lines = []
        lines.append(f"{texts.get('search_preview_detail_hit', '命中')}  {format_timecode_range(start, end)}")
        lines.append(f"{texts.get('search_preview_detail_score', '相似度')}  {int(score * 100)}%")
        lines.append(
            f"{texts.get('search_preview_detail_kind', '类型')}  {_result_mode_label(start, end, texts, match_kind=kind)}"
        )
        size_text = self._file_size_text(path)
        if size_text:
            lines.append(f"{texts.get('search_preview_detail_size', '大小')}  {size_text}")
        duration_text = self._playing_duration_text()
        if duration_text:
            lines.append(f"{texts.get('search_preview_detail_duration', '时长')}  {duration_text}")
        if matched:
            lines.append(f"{texts.get('search_preview_detail_match', '匹配')}  {matched}")
        body = "\n".join(lines)
        name = video_display_name(path) if path else ""
        self._write_preview_detail(name, readable_media_location(path), body)
        token = (path, round(float(start), 3))
        self._preview_detail_token = token
        if duration_text:
            return
        QTimer.singleShot(700, lambda marker=token: self._refresh_preview_detail_duration(marker, 1))

    def _clear_preview_detail(self) -> None:
        """Drop the card under the player. A later duration refresh must not refill it."""
        self._preview_detail_token = None
        self._write_preview_detail("", "", "")

    def _write_preview_detail(self, name: str, path: str, body: str) -> None:
        page = getattr(self, "search_page", None)
        panel = getattr(page, "preview_panel", None) if page is not None else None
        pairs = (
            (getattr(page, "preview_detail_name", None), getattr(page, "preview_detail_body", None)),
            (getattr(panel, "detail_name", None), getattr(panel, "detail_body", None)),
        )
        for name_label, body_label in pairs:
            if name_label is None or body_label is None:
                continue
            name_label.setText(name)
            name_label.setToolTip(path)
            body_label.setText(body)

    def _refresh_preview_detail_duration(self, token, attempt: int) -> None:
        if token != getattr(self, "_preview_detail_token", None):
            return
        if self._playing_duration_text():
            self._fill_search_preview_detail(token[0], token[1])
            return
        if attempt >= 4:
            return
        QTimer.singleShot(700, lambda marker=token, n=attempt + 1: self._refresh_preview_detail_duration(marker, n))

    def _playing_duration_text(self) -> str:
        dialog = getattr(self, "_preview_dialog", None)
        player = getattr(dialog, "player", None)
        if player is None or not hasattr(player, "get_length"):
            return ""
        try:
            length_ms = int(player.get_length() or 0)
        except Exception as exc:
            from src.app.logging_utils import note_swallowed

            note_swallowed(exc, "ui/windows/gui_preview_strip.py:playing_duration")
            return ""
        if length_ms <= 0:
            return ""
        return format_timecode_seconds(length_ms / 1000.0)

    def _file_size_text(self, path: str) -> str:
        try:
            size = os.path.getsize(path)
        except OSError:
            return ""
        value = float(size)
        unit = "B"
        for unit in ("B", "KB", "MB", "GB"):
            if value < 1024.0 or unit == "GB":
                break
            value /= 1024.0
        if unit == "B":
            return f"{int(value)} {unit}"
        return f"{value:.1f} {unit}"

    def _update_search_preview_strip_thumb(self, row: int, pixmap) -> None:
        if not getattr(self, "_search_preview_embedded", False):
            return
        page = getattr(self, "search_page", None)
        if page is None or pixmap is None or pixmap.isNull():
            return
        identity = self._page_hit_identity(row)
        if identity is None:
            return
        path, start = identity
        strip = page.preview_strip_row
        for index in range(strip.count()):
            tile = strip.itemAt(index).widget()
            if tile is None:
                continue
            if not self._same_preview_hit(getattr(tile, "_hit_path", ""), getattr(tile, "_hit_start", 0.0), path, start):
                continue
            thumb = getattr(tile, "thumb", None)
            if thumb is None:
                continue
            thumb.setIcon(QIcon(pixmap))
            thumb.setIconSize(QSize(108, 60))
            thumb.setText("")
            return

    def _same_video_candidates(self, current_path: str) -> list:
        hits = []
        for raw in self._preview_candidate_rows():
            try:
                hit = coerce_search_hit(raw)
            except TypeError:
                continue
            path = str(hit.video_path or "").strip()
            if not path or not self._paths_match(path, current_path):
                continue
            hits.append(
                (
                    path,
                    float(hit.start_sec),
                    float(hit.end_sec),
                    float(hit.score),
                    str(hit.match_kind or "frame"),
                    str(hit.matched_text or ""),
                )
            )
        hits.sort(key=lambda item: (item[1], item[2]))
        return hits

    def _candidate_hit(self, current_path: str, current_start: float):
        best = None
        best_gap = None
        for raw in self._preview_candidate_rows():
            try:
                hit = coerce_search_hit(raw)
            except TypeError:
                continue
            if not self._paths_match(hit.video_path, current_path):
                continue
            gap = abs(float(hit.start_sec) - float(current_start))
            if best_gap is None or gap < best_gap:
                best = hit
                best_gap = gap
        if best is not None and best_gap is not None and best_gap < 0.05:
            return best
        return best if best_gap is not None and best_gap < 0.05 else None

    def _preview_candidate_rows(self) -> list:
        controller = getattr(self, "search_controller", None)
        rows = list(getattr(controller, "_all_results", []) or [])
        if rows:
            return rows
        page_rows = []
        view = getattr(getattr(self, "search_page", None), "result_view", None)
        grid = getattr(view, "grid", None) if view is not None and getattr(view, "view_mode", "") == "grid" else None
        for item in list(getattr(grid, "_items", []) or []):
            hit = coerce_search_hit(item.get("hit"))
            path = str(hit.video_path or "").strip()
            if not path:
                continue
            page_rows.append(
                (
                    float(hit.start_sec),
                    float(hit.end_sec),
                    float(hit.score),
                    path,
                    str(getattr(hit, "match_kind", "frame") or "frame"),
                )
            )
        if page_rows:
            return page_rows
        table = getattr(self, "result_table", None)
        if table is None:
            return []
        for index in range(table.rowCount()):
            payload = self._table_hit_payload(table, index)
            if payload is None:
                continue
            path = str(payload.get("video_path") or "").strip()
            if not path:
                continue
            page_rows.append(
                (
                    float(payload.get("start_sec") or 0.0),
                    float(payload.get("end_sec") or 0.0),
                    float(payload.get("score") or 0.0),
                    path,
                    str(payload.get("match_kind") or "frame"),
                )
            )
        return page_rows

    def _page_preview_pixmaps(self) -> dict:
        found = {}
        view = getattr(getattr(self, "search_page", None), "result_view", None)
        grid = getattr(view, "grid", None) if view is not None and getattr(view, "view_mode", "") == "grid" else None
        if grid is not None:
            for index in range(int(grid.count())):
                card = grid.card_at(index) if hasattr(grid, "card_at") else None
                if card is None:
                    continue
                path = str(getattr(card, "_video_path", "") or "").strip()
                thumb = getattr(card, "thumb_label", None)
                pix = thumb.pixmap() if thumb is not None else None
                if path and pix is not None and not pix.isNull():
                    found[(self._norm_media_path(path), round(float(card._start_sec), 3))] = pix
            return found
        table = getattr(self, "result_table", None)
        if table is None:
            return found
        for index in range(table.rowCount()):
            payload = self._table_hit_payload(table, index)
            if payload is None:
                continue
            path = str(payload.get("video_path") or "").strip()
            pix = self._table_result_thumb(table, index)
            if path and pix is not None and not pix.isNull():
                found[(self._norm_media_path(path), round(float(payload.get("start_sec") or 0.0), 3))] = pix
        return found

    def _pixmap_for_hit(self, pixmaps: dict, path: str, start: float):
        key = (self._norm_media_path(path), round(float(start), 3))
        if key in pixmaps:
            return pixmaps[key]
        for (candidate_path, candidate_start), pix in pixmaps.items():
            if candidate_path == key[0] and abs(candidate_start - key[1]) < 0.05:
                return pix
        return None

    def _table_hit_payload(self, table, row: int) -> dict | None:
        if table is None or not hasattr(table, "hit_payload"):
            return None
        try:
            count = int(table.rowCount())
            index = int(row)
        except (TypeError, ValueError):
            return None
        if index < 0 or index >= count:
            return None
        payload = table.hit_payload(index)
        return payload if isinstance(payload, dict) else None

    def _page_hit_identity(self, row: int):
        view = getattr(getattr(self, "search_page", None), "result_view", None)
        if view is not None and getattr(view, "view_mode", "") == "grid":
            grid = getattr(view, "grid", None)
            if grid is None:
                return None
            card = grid.card_at(int(row)) if hasattr(grid, "card_at") else None
            if card is not None:
                path = str(getattr(card, "_video_path", "") or "").strip()
                if path:
                    return path, float(card._start_sec)
            items = getattr(grid, "_items", None) or []
            if 0 <= int(row) < len(items):
                hit = coerce_search_hit(items[int(row)].get("hit"))
                path = str(hit.video_path or "").strip()
                if path:
                    return path, float(hit.start_sec)
            return None
        payload = self._table_hit_payload(getattr(self, "result_table", None), row)
        if payload is None:
            return None
        path = str(payload.get("video_path") or "").strip()
        if not path:
            return None
        return path, float(payload.get("start_sec") or 0.0)

    def _same_preview_hit(self, left_path, left_start, right_path, right_start) -> bool:
        return self._norm_media_path(left_path) == self._norm_media_path(right_path) and abs(
            float(left_start) - float(right_start)
        ) < 0.05

    def _paths_match(self, left, right) -> bool:
        left_text = str(left or "").strip()
        right_text = str(right or "").strip()
        if not left_text or not right_text:
            return False
        left_norm = self._norm_media_path(left_text)
        right_norm = self._norm_media_path(right_text)
        if left_norm and left_norm == right_norm:
            return True
        if left_norm and right_norm and (left_norm.endswith(right_norm) or right_norm.endswith(left_norm)):
            return True
        try:
            return os.path.samefile(left_text, right_text)
        except OSError:
            return False

    def _norm_media_path(self, path) -> str:
        text = str(path or "").strip()
        if not text:
            return ""
        try:
            text = os.path.abspath(text)
        except (OSError, ValueError):
            pass
        return os.path.normcase(os.path.normpath(text))

    def _table_result_thumb(self, table, row: int):
        getter = getattr(table, "thumbnail_pixmap", None)
        if callable(getter):
            return getter(int(row))
        cell_widget = getattr(table, "cellWidget", None)
        if not callable(cell_widget):
            return None
        for column in range(table.columnCount()):
            cell = cell_widget(row, column)
            pix = cell.pixmap() if cell is not None and hasattr(cell, "pixmap") else None
            if pix is not None and not pix.isNull():
                return pix
        return None

    def _switch_search_preview(self, path: str, start: float, end: float) -> None:
        dialog = getattr(self, "_preview_dialog", None)
        if dialog is None:
            return
        start = float(start or 0.0)
        end = float(end) if end is not None else start
        play_start, play_end = self._preview_playback_bounds(path, start, end)
        dialog.load_preview(path, play_start, play_end, suggested_sec=start)
        self._fill_search_preview_detail(path, start)
        if not self._select_search_preview_strip_hit(path, start):
            self._fill_search_preview_strip(path, start)

