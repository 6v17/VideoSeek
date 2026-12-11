"""Transport / segment chrome for in-place expanded preview (single shared VLC player)."""

from __future__ import annotations

import os

from PySide6.QtCore import QEvent, Qt, QTimer, Signal
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from src.app.logging_utils import get_logger
from src.app.path_display import video_display_name
from src.utils import format_timecode_seconds
from ui.playback.preview_glyphs import PreviewGlyphButton
from ui.playback.preview_keyboard import (
    PreviewTransportKeyFilter,
    clamp_seek_ms,
    resolve_display_time_ms,
    resolve_seek_base_ms,
)
from ui.widgets.layout import COMPONENT_SIZES
from ui.widgets.styles import repolish_widget
from ui.widgets.typography import tabular_qfont

logger = get_logger("expanded_preview_chrome")

# Text actions share one width in both languages. Switching language must not
# resize In/Out/Add/Frame/Export (Chinese labels are two characters; English is not).
_TRANSPORT_TEXT_KEYS = (
    ("collapse_button", "preview_collapse", "收起"),
    ("set_start_button", "preview_dialog_set_start", "起点"),
    ("set_end_button", "preview_dialog_set_end", "终点"),
    ("add_to_shot_list_button", "preview_dialog_add_to_shot_list", "加入"),
    ("frame_export_button", "preview_frame_export", "存帧"),
    ("export_button", "preview_dialog_export", "导出"),
)


class ExpandedPreviewChrome(QWidget):
    """Controls for the main-window preview when enlarged. Does not own a VLC player."""

    export_requested = Signal(str, float, float, str, str)
    export_status_changed = Signal(str, str)
    add_to_shot_list_requested = Signal(str, float, float, str)
    collapse_requested = Signal()
    maximize_toggled = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("PreviewTransport")
        self.texts = {}
        self.player = None
        self.video_path = ""
        self.start_sec = 0.0
        self.end_sec = 0.0
        self.suggested_sec = 0.0
        self._slider_dragging = False
        self._pending_ui_seek_ms = None
        self._known_total_ms = 0
        self._duration_cache = {}
        self._playback_ready = False
        self._segment_line_override = None
        self.segment_start_sec = None
        self.segment_end_sec = None
        self._maximized = False

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)

        transport = QHBoxLayout()
        transport.setSpacing(6)
        transport.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        self.play_button = PreviewGlyphButton("play")
        self.replay_button = PreviewGlyphButton("replay")
        self.maximize_button = PreviewGlyphButton("fullscreen")
        self.collapse_button = QPushButton()
        self.collapse_button.setObjectName("GhostButton")

        segment_fields = QWidget()
        segment_fields.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        seg_outer = QVBoxLayout(segment_fields)
        seg_outer.setContentsMargins(0, 0, 0, 0)
        seg_outer.setSpacing(3)
        self.segment_queue_hint = QLabel("")
        self.segment_queue_hint.setObjectName("PreviewSegmentQueueHint")
        self.segment_queue_hint.setAlignment(Qt.AlignHCenter | Qt.AlignBottom)
        self.segment_queue_hint.setWordWrap(False)
        self.segment_queue_hint.setVisible(False)
        self.segment_queue_hint.setMaximumWidth(280)
        seg_layout = QHBoxLayout()
        seg_layout.setContentsMargins(0, 0, 0, 0)
        seg_layout.setSpacing(6)
        dash = QLabel("—")
        dash.setObjectName("Hint")
        self.label_segment_start = QLabel("—")
        self.label_segment_start.setObjectName("DialogMetaLabel")
        self.label_segment_start.setProperty("tabular", True)
        self.label_segment_start.setFont(tabular_qfont())
        self.label_segment_start.setAlignment(Qt.AlignCenter)
        self.label_segment_start.setMinimumWidth(self.label_segment_start.fontMetrics().horizontalAdvance("0:00:00"))
        self.label_segment_end = QLabel("—")
        self.label_segment_end.setObjectName("DialogMetaLabel")
        self.label_segment_end.setProperty("tabular", True)
        self.label_segment_end.setFont(tabular_qfont())
        self.label_segment_end.setAlignment(Qt.AlignCenter)
        self.label_segment_end.setMinimumWidth(self.label_segment_end.fontMetrics().horizontalAdvance("0:00:00"))
        seg_layout.addWidget(self.label_segment_start)
        seg_layout.addWidget(dash, 0, Qt.AlignVCenter)
        seg_layout.addWidget(self.label_segment_end)
        seg_outer.addWidget(self.segment_queue_hint)
        seg_outer.addLayout(seg_layout)

        self.time_label = QLabel("00:00/00:00")
        self.time_label.setObjectName("PreviewTimeLabel")
        self.time_label.setAlignment(Qt.AlignCenter)
        self.time_label.setFont(tabular_qfont())
        # Hold the hour form so 1→8 and crossing 60 minutes do not shove the transport.
        self.time_label.setMinimumWidth(self.time_label.fontMetrics().horizontalAdvance("0:00:00/0:00:00") + 8)
        transport.addWidget(self.play_button, 0, Qt.AlignVCenter)
        transport.addWidget(self.replay_button, 0, Qt.AlignVCenter)
        transport.addWidget(self.collapse_button, 0, Qt.AlignVCenter)
        transport.addStretch(1)
        transport.addWidget(segment_fields, 0, Qt.AlignVCenter)
        transport.addStretch(1)
        transport.addWidget(self.time_label, 0, Qt.AlignVCenter)
        transport.addWidget(self.maximize_button, 0, Qt.AlignVCenter)
        root.addLayout(transport)

        self.slider = QSlider(Qt.Horizontal)
        self.slider.setObjectName("PreviewTransportSlider")
        self.slider.setRange(0, 1000)
        self.slider.setFixedHeight(16)
        self.slider.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        root.addWidget(self.slider)

        segment_row = QHBoxLayout()
        segment_row.setSpacing(6)
        segment_row.setContentsMargins(0, 0, 0, 0)
        segment_row.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        self.set_start_button = QPushButton()
        self.set_start_button.setObjectName("GhostButton")
        self.set_end_button = QPushButton()
        self.set_end_button.setObjectName("GhostButton")
        self.clear_segment_button = PreviewGlyphButton("clear")
        self.add_to_shot_list_button = QPushButton()
        self.add_to_shot_list_button.setObjectName("AccentGhostButton")
        self.add_to_shot_list_button.setEnabled(False)
        self.export_button = QPushButton()
        self.export_button.setObjectName("PrimaryButton")
        self.export_button.setEnabled(False)
        self.frame_export_button = QPushButton()
        self.frame_export_button.setObjectName("GhostButton")
        self.frame_export_button.setEnabled(False)
        self._frame_export_thread = None
        for widget in (
            self.set_start_button,
            self.set_end_button,
            self.clear_segment_button,
        ):
            segment_row.addWidget(widget, 0, Qt.AlignVCenter)
        segment_row.addStretch(1)
        for widget in (
            self.add_to_shot_list_button,
            self.frame_export_button,
            self.export_button,
        ):
            segment_row.addWidget(widget, 0, Qt.AlignVCenter)
        root.addLayout(segment_row)

        self.update_timer = QTimer(self)
        self.update_timer.setInterval(120)
        self.update_timer.timeout.connect(self._sync_ui)

        self.play_button.clicked.connect(self._toggle_play)
        self.replay_button.clicked.connect(self._replay_clip)
        self.maximize_button.clicked.connect(self._toggle_maximize)
        self.collapse_button.clicked.connect(self.collapse_requested.emit)
        self.set_start_button.clicked.connect(self._mark_start)
        self.set_end_button.clicked.connect(self._mark_end)
        self.clear_segment_button.clicked.connect(self._clear_segment)
        self.add_to_shot_list_button.clicked.connect(self._add_to_shot_list)
        self.export_button.clicked.connect(self._export_segment)
        self.frame_export_button.clicked.connect(self._export_current_frame)
        self.slider.sliderPressed.connect(self._on_slider_pressed)
        self.slider.sliderReleased.connect(self._on_slider_released)

        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._transport_key_filter = None
        self._metrics_resync_pending = False
        self._install_transport_keyboard()

        self.reset()
        self.setVisible(False)
        self._sync_transport_metrics()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._sync_transport_metrics()

    def changeEvent(self, event) -> None:  # noqa: N802
        super().changeEvent(event)
        if event.type() == QEvent.Type.StyleChange and not self._metrics_resync_pending:
            # Re-applying the app stylesheet re-polishes every widget; Qt releases
            # the C++ fixed sizes of the transport buttons and they snap to the raw
            # sizeHint. Children are re-polished after this widget's changeEvent,
            # so the re-sync must run once the restyle wave has settled.
            self._metrics_resync_pending = True
            QTimer.singleShot(0, self._resync_transport_metrics)

    def _resync_transport_metrics(self) -> None:
        self._metrics_resync_pending = False
        self._sync_transport_metrics()

    def _sync_transport_metrics(self) -> None:
        """Icon and text actions share the main text-button height so borders are not clipped."""
        height = int(COMPONENT_SIZES["text_button_height"])
        for button in (
            self.play_button,
            self.replay_button,
            self.maximize_button,
            self.clear_segment_button,
        ):
            button.setFixedSize(height, height)
        text_buttons = [getattr(self, name) for name, _key, _fallback in _TRANSPORT_TEXT_KEYS]
        for button in text_buttons:
            button.setFixedHeight(height)
        width = self._shared_transport_button_width()
        for button in text_buttons:
            if button.minimumWidth() == width and button.maximumWidth() == width:
                continue
            button.setFixedWidth(width)

    def _transport_width_scratch(self) -> QPushButton:
        scratch = getattr(self, "_transport_width_probe", None)
        if scratch is None:
            # Not in the layout. Measuring here must not resize the buttons on screen.
            scratch = QPushButton(self)
            scratch.setObjectName("PreviewTransportWidthProbe")
            scratch.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            scratch.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
            scratch.hide()
            self._transport_width_probe = scratch
        return scratch

    def _shared_transport_button_width(self) -> int:
        """Widest zh or en label, measured on a hidden probe so the live row never shrinks."""
        from src.app.i18n import TEXTS

        scratch = self._transport_width_scratch()
        width = int(COMPONENT_SIZES["text_button_height"])
        seen: set[tuple[str, str]] = set()
        for attr, key, fallback in _TRANSPORT_TEXT_KEYS:
            button = getattr(self, attr)
            role = str(button.objectName() or "GhostButton")
            for lang in ("zh", "en"):
                text = str((TEXTS.get(lang) or {}).get(key) or fallback)
                token = (role, text)
                if not text or token in seen:
                    continue
                seen.add(token)
                if scratch.objectName() != role:
                    scratch.setObjectName(role)
                    repolish_widget(scratch)
                scratch.setFont(button.font())
                scratch.setText(text)
                hint = scratch.sizeHint()
                width = max(width, hint.width(), scratch.minimumSizeHint().width())
        return width

    def _install_transport_keyboard(self) -> None:
        if self._transport_key_filter is not None:
            return
        app = QApplication.instance()
        if app is None:
            return
        self._transport_key_filter = PreviewTransportKeyFilter(
            self,
            is_active=self._keyboard_transport_active,
            on_toggle=self._toggle_play,
            on_seek=self._nudge_seek,
            on_replay=self._replay_clip,
            parent=self,
        )
        app.installEventFilter(self._transport_key_filter)

    def _keyboard_transport_active(self) -> bool:
        host = self.parentWidget()
        if host is not None and (
            getattr(host, "_closing", False) or getattr(host, "_close_requested", False)
        ):
            return False
        if not self.isVisible() or not str(self.video_path or "").strip():
            return False
        player = self.player
        return player is not None and player.is_available()

    def claim_keyboard_focus(self) -> None:
        """Take focus after starting preview so Space is not left on result buttons."""
        self.setFocus(Qt.FocusReason.OtherFocusReason)

    def apply_texts(self, texts: dict):
        self.texts = texts or {}
        self.setUpdatesEnabled(False)
        try:
            self._apply_texts_body()
        finally:
            self.setUpdatesEnabled(True)

    def _apply_texts_body(self) -> None:
        self.replay_button.setToolTip(self.texts.get("preview_dialog_replay_tip", "从命中片段重播（R）"))
        self._apply_maximize_button()
        self._refresh_play_button()
        self.collapse_button.setText(self.texts.get("preview_collapse", "收起"))
        self.collapse_button.setToolTip(self.texts.get("preview_card_collapse", "收起预览"))
        self.set_start_button.setText(self.texts.get("preview_dialog_set_start", "起点"))
        self.set_start_button.setToolTip(self.texts.get("preview_dialog_set_start_tip", "设为起点"))
        self.set_end_button.setText(self.texts.get("preview_dialog_set_end", "终点"))
        self.set_end_button.setToolTip(self.texts.get("preview_dialog_set_end_tip", "设为终点"))
        self.clear_segment_button.setToolTip(self.texts.get("preview_dialog_clear_segment_tip", "清除选区"))
        self.add_to_shot_list_button.setText(
            self.texts.get(
                "preview_dialog_add_to_shot_list",
                self.texts.get("shot_list_add", "加入"),
            )
        )
        self.add_to_shot_list_button.setToolTip(
            self.texts.get("shot_list_add_tip", "加入素材篮，稍后统一查看或导出")
        )
        self.export_button.setText(self.texts.get("preview_dialog_export", "导出"))
        self.export_button.setToolTip(self.texts.get("preview_dialog_export_tip", "导出选区"))
        self.frame_export_button.setText(self.texts.get("preview_frame_export", "存帧"))
        self.frame_export_button.setToolTip(
            self.texts.get("preview_frame_export_tip", "保存当前画面，并复制到剪贴板")
        )
        self._sync_transport_metrics()

    def bind_player(self, player):
        self.player = player

    def attach_clip(self, video_path, start_sec, end_sec, suggested_sec=None, *, restart=False):
        """Bind chrome to the current clip. Does not create a player or call play()."""
        self.video_path = str(video_path)
        self.start_sec = float(start_sec)
        self.end_sec = float(end_sec)
        self.suggested_sec = float(suggested_sec if suggested_sec is not None else start_sec)
        self._known_total_ms = int(self._duration_cache.get(self.video_path, 0) or 0)
        self._pending_ui_seek_ms = None
        self._slider_dragging = False
        self.segment_start_sec = None
        self.segment_end_sec = None
        self._segment_line_override = None
        self._playback_ready = self.player is not None and self.player.is_available()
        self.slider.setValue(0)
        self.play_button.setEnabled(True)
        self.replay_button.setEnabled(True)
        self.slider.setEnabled(True)
        self.set_start_button.setEnabled(True)
        self.set_end_button.setEnabled(True)
        self.clear_segment_button.setEnabled(True)
        self.maximize_button.setEnabled(True)
        self.add_to_shot_list_button.setEnabled(bool(self.video_path))
        self._update_segment_ui()
        if self._playback_ready:
            self.update_timer.start()
            self._sync_ui()
        else:
            self.update_timer.stop()
        _ = restart  # play is owned by PreviewController

    def show_chrome(self):
        self.setVisible(True)
        if self._playback_ready:
            self.update_timer.start()
            self._sync_ui()

    def hide_chrome(self):
        self.update_timer.stop()
        self.setVisible(False)
        if self._maximized:
            self._maximized = False
            self.maximize_toggled.emit(False)
            self._apply_maximize_button()

    def set_maximized_state(self, maximized: bool):
        self._maximized = bool(maximized)
        self._apply_maximize_button()

    def _apply_maximize_button(self) -> None:
        if self._maximized:
            self.maximize_button.set_glyph("exit_fullscreen")
            self.maximize_button.setToolTip(
                self.texts.get("preview_dialog_exit_fullscreen_tip", "退出全屏")
            )
            return
        self.maximize_button.set_glyph("fullscreen")
        self.maximize_button.setToolTip(self.texts.get("preview_dialog_fullscreen_tip", "全屏"))

    def _toggle_maximize(self):
        self._maximized = not self._maximized
        self.set_maximized_state(self._maximized)
        self.maximize_toggled.emit(self._maximized)

    def _toggle_play(self):
        """Space / 播放: pause, resume, or continue past the clip. Never replay."""
        player = self.player
        if player is None or not player.is_available():
            return
        if player.is_playing():
            player.pause()
            self._refresh_play_button()
            return
        if self._at_locked_clip_end(player):
            self._unlock_full_playback()
            self._refresh_play_button()
            return
        if player.resume():
            self._refresh_play_button()

    def _replay_clip(self):
        """R / 重播: play the hit window again, then stop at the clip end."""
        player = self.player
        if player is None or not player.is_available():
            return
        path = self._loaded_clip_path(player)
        if not path:
            return
        end_ms = int(max(0.0, float(self.end_sec or 0.0)) * 1000)
        if not player.play(path, self.start_sec, stop_sec=self.end_sec if end_ms else None):
            return
        self._refresh_play_button()

    def _at_locked_clip_end(self, player) -> bool:
        if player is None or not player.has_locked_window():
            return False
        end_ms = int(max(0.0, float(self.end_sec or 0.0)) * 1000)
        current = player.get_time()
        if current >= 0 and end_ms > 0 and current < end_ms - 400:
            return False
        return True

    def _loaded_clip_path(self, player) -> str:
        return str(
            getattr(player, "_loaded_video_path", "")
            or getattr(player, "_current_video_path", "")
            or self.video_path
            or ""
        )

    def _refresh_play_button(self) -> None:
        player = self.player
        playing = False
        if player is not None:
            try:
                playing = bool(player.is_playing())
            except Exception:
                playing = False
        if playing:
            self.play_button.set_glyph("pause")
            self.play_button.setToolTip(self.texts.get("preview_dialog_pause_tip", "暂停（空格）"))
            return
        if self._at_locked_clip_end(player):
            self.play_button.set_glyph("continue")
            self.play_button.setToolTip(
                self.texts.get("preview_dialog_continue_tip", "从当前位置继续播放（空格）")
            )
            return
        self.play_button.set_glyph("play")
        self.play_button.setToolTip(self.texts.get("preview_dialog_play_tip", "播放（空格）"))

    def _nudge_seek(self, delta_ms: int) -> None:
        player = self.player
        if player is None or not player.is_available():
            return
        try:
            from src.services.search_telemetry import mark_playback_user_adjusted

            mark_playback_user_adjusted()
        except Exception as exc:
            logger.debug("Expanded preview seek-nudge telemetry skipped: %s", exc)
        total_ms = self._effective_total_ms(player)
        current_ms = resolve_seek_base_ms(player.get_time(), self._pending_ui_seek_ms)
        new_time = clamp_seek_ms(current_ms, delta_ms, total_ms)
        if player.has_locked_window():
            player.unlock_full_playback()
        landed = player.set_time(new_time, unlock=True)
        self._pending_ui_seek_ms = new_time if not isinstance(landed, int) else landed
        self._sync_ui()

    def _unlock_full_playback(self):
        try:
            from src.services.search_telemetry import mark_playback_user_adjusted

            mark_playback_user_adjusted()
        except Exception as exc:
            logger.debug("Expanded preview user-adjust telemetry skipped: %s", exc)
        player = self.player
        if player is None:
            return
        player.unlock_full_playback()
        player.resume()
        self._refresh_play_button()

    def _on_slider_pressed(self):
        self._slider_dragging = True
        player = self.player
        if player is not None and player.has_locked_window():
            player.unlock_full_playback()

    def _on_slider_released(self):
        try:
            from src.services.search_telemetry import mark_playback_user_adjusted

            mark_playback_user_adjusted()
        except Exception as exc:
            logger.debug("Expanded preview slider telemetry skipped: %s", exc)
        player = self.player
        if player is None:
            self._slider_dragging = False
            return
        length = self._effective_total_ms(player)
        if length > 0:
            new_time = int((self.slider.value() / 1000.0) * length)
            landed = player.set_time(new_time, unlock=True)
            self._pending_ui_seek_ms = new_time if not isinstance(landed, int) else landed
            player.resume()
            self._refresh_play_button()
        self._slider_dragging = False
        # Keep Space bound to transport after scrubbing (do not leave focus on the slider).
        self.claim_keyboard_focus()

    def _sync_ui(self):
        player = self.player
        if player is None or not player.is_available():
            return
        current_ms = max(0, player.get_time())
        total_ms = self._effective_total_ms(player)
        current_ms = self._resolve_display_time_ms(current_ms)

        if not self._slider_dragging and total_ms > 0:
            self.slider.blockSignals(True)
            self.slider.setValue(int((current_ms / total_ms) * 1000))
            self.slider.blockSignals(False)

        self.time_label.setText(f"{_format_ms(current_ms)}/{_format_ms(total_ms)}")
        self._refresh_play_button()
        self.update()

    def _effective_total_ms(self, player):
        total_ms = max(0, player.get_length())
        if total_ms > 0:
            self._known_total_ms = total_ms
            if self.video_path:
                self._duration_cache[self.video_path] = total_ms
            return total_ms
        return self._known_total_ms

    def _resolve_display_time_ms(self, current_ms):
        display_ms, pending = resolve_display_time_ms(current_ms, self._pending_ui_seek_ms)
        self._pending_ui_seek_ms = pending
        return display_ms

    def reset(self):
        """Clear chrome after stop/clear — keep widget layout, drop active clip UI."""
        self.update_timer.stop()
        self.player = None
        self.video_path = ""
        self.start_sec = 0.0
        self.end_sec = 0.0
        self.suggested_sec = 0.0
        self._playback_ready = False
        self._segment_line_override = None
        self.segment_start_sec = None
        self.segment_end_sec = None
        self._pending_ui_seek_ms = None
        self._slider_dragging = False
        self._known_total_ms = 0
        self.slider.setValue(0)
        self.time_label.setText("00:00/00:00")
        self.play_button.set_glyph("play")
        self.play_button.setToolTip(self.texts.get("preview_dialog_play_tip", "播放（空格）"))
        self.play_button.setEnabled(False)
        self.replay_button.setEnabled(False)
        self.slider.setEnabled(False)
        self.set_start_button.setEnabled(False)
        self.set_end_button.setEnabled(False)
        self.clear_segment_button.setEnabled(False)
        self.maximize_button.setEnabled(False)
        self.add_to_shot_list_button.setEnabled(False)
        self.export_button.setEnabled(False)
        self.frame_export_button.setEnabled(False)
        self._refresh_segment_bounds_labels()
        self._refresh_segment_queue_hint()

    def _refresh_segment_queue_hint(self):
        text = (self._segment_line_override or "").strip()
        if not text:
            self.segment_queue_hint.clear()
            self.segment_queue_hint.setToolTip("")
            self.segment_queue_hint.setVisible(False)
            return
        hint = self.segment_queue_hint
        max_w = hint.maximumWidth()
        fm = QFontMetrics(hint.font())
        elided = fm.elidedText(text, Qt.TextElideMode.ElideRight, max_w)
        hint.setText(elided)
        hint.setToolTip(text if elided != text else "")
        hint.setVisible(True)

    def _refresh_segment_bounds_labels(self):
        self.label_segment_start.setText(_format_segment_display_sec(self.segment_start_sec))
        self.label_segment_end.setText(_format_segment_display_sec(self.segment_end_sec))

    def _mark_start(self):
        self._segment_line_override = None
        t = self._current_time_seconds()
        if self.segment_end_sec is not None and t > float(self.segment_end_sec):
            self.segment_end_sec = None
        self.segment_start_sec = t
        self._update_segment_ui()

    def _mark_end(self):
        self._segment_line_override = None
        t = self._current_time_seconds()
        if self.segment_start_sec is not None and t < float(self.segment_start_sec):
            self.segment_start_sec = None
        self.segment_end_sec = t
        self._update_segment_ui()

    def _clear_segment(self):
        self._segment_line_override = None
        self.segment_start_sec = None
        self.segment_end_sec = None
        self._update_segment_ui()

    def _add_to_shot_list(self):
        path = str(self.video_path or "").strip()
        if not path:
            return
        segment = self._normalized_segment()
        if segment is not None:
            start_sec, end_sec = segment
            match_kind = "clip"
        else:
            start_sec = float(self.start_sec or 0.0)
            end_sec = float(self.end_sec if self.end_sec is not None else start_sec)
            if end_sec < start_sec:
                start_sec, end_sec = end_sec, start_sec
            # Preview window already has an in/out → treat as segment; else keep frame.
            match_kind = "clip" if abs(end_sec - start_sec) > 0.05 else "frame"
        self.add_to_shot_list_requested.emit(path, start_sec, end_sec, match_kind)

    def _export_segment(self):
        segment = self._normalized_segment()
        if segment is None:
            return
        start_sec, end_sec = segment
        segment_duration = max(0.1, float(end_sec) - float(start_sec))
        encode_mode = None
        parent = self
        while parent is not None and not hasattr(parent, "_prompt_export_encode_mode"):
            parent = parent.parentWidget()
        if parent is not None:
            encode_mode = parent._prompt_export_encode_mode(segment_duration_sec=segment_duration)
        else:
            from ui.dialogs.export_clip_mode_dialog import prompt_export_encode_mode

            encode_mode = prompt_export_encode_mode(
                self.texts,
                parent=self,
                segment_duration_sec=segment_duration,
            )
        if encode_mode is None:
            return
        base_name = os.path.splitext(video_display_name(self.video_path))[0] or "clip"
        suggested_name = f"{base_name}_segment_{int(start_sec):06d}.mp4"
        from src.services.clip_export_service import export_save_dialog_start, remember_export_path

        save_path, _ = QFileDialog.getSaveFileName(
            self,
            self.texts.get("export_clip_title", "Export Preview Clip"),
            export_save_dialog_start(suggested_name),
            self.texts.get("export_clip_filter", "Video Files (*.mp4 *.mkv *.mov)"),
        )
        if not save_path:
            return
        from ui.dialogs.export_outside_prompt import confirm_outside_library_export

        if not confirm_outside_library_export(self, save_path, self.texts):
            return
        remember_export_path(save_path)

        queued_text = self.texts.get("preview_dialog_export_queued", "Export added to queue.")
        self._segment_line_override = queued_text
        self._refresh_segment_queue_hint()
        self.export_status_changed.emit("queued", queued_text)
        self.export_requested.emit(self.video_path, start_sec, end_sec, save_path, encode_mode)

    def _export_current_frame(self):
        path = str(self.video_path or "").strip()
        if not path:
            return
        thread = self._frame_export_thread
        if thread is not None and thread.isRunning():
            return
        from ui.playback.frame_export import (
            FrameExportThread,
            begin_displayed_frame_capture,
            prompt_frame_save_path,
        )

        time_sec = self._freeze_playhead_seconds()
        save_path = prompt_frame_save_path(
            self,
            video_path=path,
            time_sec=time_sec,
            texts=self.texts,
        )
        if not save_path:
            return
        self.frame_export_button.setEnabled(False)
        self.export_status_changed.emit(
            "running",
            self.texts.get("preview_frame_exporting", "存帧…"),
        )
        snapshot_path = begin_displayed_frame_capture(self.player, save_path)
        worker = FrameExportThread(path, time_sec, save_path, self, snapshot_path=snapshot_path)
        worker.succeeded.connect(self._on_frame_export_done)
        worker.failed.connect(self._on_frame_export_failed)
        self._frame_export_thread = worker
        worker.start()

    def _on_frame_export_done(self, save_path: str):
        from ui.playback.frame_export import copy_still_to_clipboard

        copied = copy_still_to_clipboard(save_path)
        text_key = "preview_frame_export_done_copied" if copied else "preview_frame_export_done"
        fallback = "已存帧并复制" if copied else "已存帧"
        self.export_status_changed.emit("succeeded", self.texts.get(text_key, fallback))
        self.frame_export_button.setEnabled(bool(self.video_path))

    def _on_frame_export_failed(self):
        self.export_status_changed.emit(
            "failed",
            self.texts.get("preview_frame_export_failed", "存帧失败"),
        )
        self.frame_export_button.setEnabled(bool(self.video_path))

    def _update_segment_ui(self):
        if self.segment_start_sec is not None and self.segment_end_sec is not None:
            if float(self.segment_end_sec) < float(self.segment_start_sec):
                self.segment_start_sec, self.segment_end_sec = self.segment_end_sec, self.segment_start_sec
        segment = self._normalized_segment()
        self.export_button.setEnabled(segment is not None)
        self.add_to_shot_list_button.setEnabled(bool(self.video_path))
        busy = self._frame_export_thread is not None and self._frame_export_thread.isRunning()
        self.frame_export_button.setEnabled(bool(self.video_path) and not busy)
        self._refresh_segment_bounds_labels()
        self._refresh_segment_queue_hint()
        self.update()

    def _normalized_segment(self):
        if self.segment_start_sec is None or self.segment_end_sec is None:
            return None
        start_sec = float(self.segment_start_sec)
        end_sec = float(self.segment_end_sec)
        if end_sec < start_sec:
            start_sec, end_sec = end_sec, start_sec
        if end_sec - start_sec <= 0.1:
            return None
        return start_sec, end_sec

    def _current_time_seconds(self):
        player = self.player
        if player is None:
            return 0.0
        return max(0.0, player.get_time() / 1000.0)

    def _freeze_playhead_seconds(self) -> float:
        """Pause on the frame the user is looking at, then return that time."""
        player = self.player
        if player is not None and player.is_available() and player.is_playing():
            player.pause()
            self._refresh_play_button()
        current_ms = 0
        if player is not None:
            current_ms = max(0, int(player.get_time()))
        return self._resolve_display_time_ms(current_ms) / 1000.0


def _format_segment_display_sec(value):
    if value is None:
        return "—"
    return format_timecode_seconds(value)


def _format_ms(ms):
    return format_timecode_seconds(max(0, int(ms)) / 1000.0)
