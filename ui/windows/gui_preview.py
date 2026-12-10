"""Play a search or understanding clip in the docked or floating preview."""

from __future__ import annotations

import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QApplication,
    QScrollArea,
    QSizePolicy,
)

from src.app.logging_utils import get_logger
from ui.controllers.preview_controller import PreviewController
from ui.widgets.styles import repolish_widget
from ui.playback.preview_dialog import PreviewDialog

logger = get_logger("gui_preview")

_FLOATING_PREVIEW_SIZE = (1000, 660)
_FLOATING_PREVIEW_MIN = (720, 480)
# Windowed large preview fills the screen minus a thin margin; 全屏 uses showFullScreen.
_FLOATING_PREVIEW_SCREEN_MARGIN = 8


def floating_preview_top_left(
    dialog_width: int,
    dialog_height: int,
    frame_x: int,
    frame_y: int,
    frame_width: int,
    frame_height: int,
) -> tuple[int, int]:
    """Screen position that centers a floating preview on the main window."""
    x = int(frame_x + max(0, (int(frame_width) - int(dialog_width)) // 2))
    y = int(frame_y + max(0, (int(frame_height) - int(dialog_height)) // 2))
    return x, y


def floating_preview_size_for(window=None) -> tuple[int, int]:
    """Nearly the full screen the main window sits on — not a fixed 1000×660 box."""
    screen = None
    try:
        if window is not None:
            screen = window.screen()
    except Exception:
        screen = None
    if screen is None:
        screen = QGuiApplication.primaryScreen()
    if screen is None:
        return _FLOATING_PREVIEW_SIZE
    geo = screen.availableGeometry()
    width = max(_FLOATING_PREVIEW_MIN[0], int(geo.width()) - _FLOATING_PREVIEW_SCREEN_MARGIN)
    height = max(_FLOATING_PREVIEW_MIN[1], int(geo.height()) - _FLOATING_PREVIEW_SCREEN_MARGIN)
    return width, height


class PreviewActionsMixin:
    """Docked playback, the fullscreen layer, and the floating preview.

    Mixed into ``ui.windows.preview.PreviewGuiMixin``.
    """

    def handle_play(self, path, sec, end_sec=None):
        """Open the on-demand preview. Search results play in the fixed player."""
        start = float(sec or 0.0)
        end = float(end_sec) if end_sec is not None else start

        def set_status(message: str) -> None:
            self.search_page.lbl_status.setText(message)

        if self._search_preview_layer_available():
            self._play_fixed_search_preview(path, start, end, set_status)
            return
        self.open_floating_preview_dialog(
            path,
            start,
            end,
            suggested_sec=start,
            on_status=set_status,
        )

    def _play_fixed_search_preview(self, path, start, end, set_status) -> bool:
        """Play in the side column on the fixed player. The embedded preview stays separate."""
        if getattr(self, "_search_preview_embedded", False):
            self._leave_search_preview_layer()
        self._set_docked_preview_visible(True)
        try:
            played = bool(self.preview_controller.play(path, start, end))
        except Exception as exc:
            logger.exception("Fixed preview failed: %s", exc)
            set_status(self.texts.get("preview_failed", "Preview failed"))
            return False
        if not played:
            set_status(self.texts.get("preview_failed", "Preview failed"))
            return False
        ctx = self.preview_controller.get_current_preview_context() or {}
        self._sync_preview_chrome(
            path,
            float(ctx.get("start_sec", start)),
            float(ctx.get("end_sec", end)),
            float(ctx.get("suggested_sec", start)),
        )
        self._fill_search_preview_detail(path, float(ctx.get("suggested_sec", start)))
        self._reveal_playing_result(path, start)
        return True

    def _reveal_current_playing_result(self) -> None:
        ctx = {}
        controller = getattr(self, "preview_controller", None)
        if controller is not None and hasattr(controller, "get_current_preview_context"):
            ctx = controller.get_current_preview_context() or {}
        path = str(ctx.get("video_path") or "").strip()
        if not path:
            return
        suggested = ctx.get("suggested_sec")
        start = float(suggested if suggested is not None else ctx.get("start_sec") or 0.0)
        self._reveal_playing_result(path, start)

    def _set_docked_preview_visible(self, visible: bool) -> None:
        page = getattr(self, "search_page", None)
        if page is None or not hasattr(page, "yield_preview_column"):
            panel = getattr(page, "preview_panel", None)
            if panel is not None:
                panel.setVisible(bool(visible))
            return
        page.yield_preview_column(not bool(visible))

    def _reveal_playing_result(self, path, start) -> None:
        page = getattr(self, "search_page", None)
        view = getattr(page, "result_view", None)
        if view is None:
            return
        if getattr(view, "view_mode", "") == "grid":
            grid = getattr(view, "grid", None)
            if grid is not None and hasattr(grid, "select_match"):
                grid.select_match(path, start)
            return
        table = getattr(view, "table", None)
        if table is None:
            return
        target = str(path or "").strip().replace("/", "\\").lower()
        for row in range(table.rowCount()):
            payload = self._table_hit_payload(table, row)
            if payload is None:
                continue
            row_path = str(payload.get("video_path") or "").strip().replace("/", "\\").lower()
            if row_path != target:
                continue
            try:
                delta = abs(float(payload.get("start_sec") or 0.0) - float(start or 0.0))
            except (TypeError, ValueError):
                continue
            if delta > 0.5:
                continue
            reveal = getattr(table, "reveal_row", None)
            if callable(reveal):
                reveal(row)
            else:
                table.selectRow(row)
            return

    def _sync_docked_preview_button(self) -> None:
        """Docked and large preview share one label set. Do not invent a second caption."""
        chrome = getattr(getattr(self, "search_page", None), "expanded_chrome", None)
        apply = getattr(chrome, "_apply_maximize_button", None)
        if callable(apply):
            apply()

    def _open_result_table_preview(self, row_or_index, _column: int = 0) -> None:
        if hasattr(row_or_index, "isValid"):
            if not row_or_index.isValid():
                return
            row = int(row_or_index.row())
        else:
            row = int(row_or_index)
        table = getattr(self, "result_table", None)
        payload = self._table_hit_payload(table, row)
        if payload is None:
            return
        path = str(payload.get("video_path") or "").strip()
        if not path:
            return
        self.handle_play(
            path,
            payload.get("preview_sec", payload.get("start_sec")),
            payload.get("end_sec"),
        )

    def _preview_playback_bounds(self, video_path, start_sec, end_sec) -> tuple[float, float]:
        """Point hits (frame search) play ``preview_seconds`` around the hit.

        A real range, such as a subtitle or chunk, stays that range.
        """
        start = float(start_sec or 0.0)
        end = None if end_sec is None else float(end_sec)
        controller = getattr(self, "preview_controller", None)
        if controller is not None and hasattr(controller, "resolve_clip_window"):
            clip_start, clip_duration = controller.resolve_clip_window(
                video_path, start, end_sec=end
            )
        else:
            from src.app.config import load_config
            from src.media.export_clip import resolve_base_clip_window as _resolve_base_clip_window

            clip_start, clip_duration = _resolve_base_clip_window(
                video_path,
                start,
                end_sec=end,
                config=load_config(),
            )
        clip_end = float(clip_start) + float(clip_duration)
        if clip_end <= clip_start:
            clip_end = clip_start + 0.1
        return float(clip_start), clip_end

    def _search_preview_layer_available(self) -> bool:
        if QApplication.activeModalWidget() is not None:
            return False
        page = getattr(self, "search_page", None)
        if page is None or not hasattr(page, "browse_stack"):
            return False
        if not hasattr(self, "_is_current_page"):
            return False
        return bool(self._is_current_page("search"))

    def _preview_chrome(self):
        """Widget that currently owns the embedded player host and strip."""
        surface = getattr(self, "_preview_surface", None)
        if surface is not None:
            return surface
        return getattr(self, "search_page", None)

    def _enter_search_preview_layer(
        self,
        video_path,
        start_sec,
        end_sec,
        *,
        suggested_sec=None,
        on_status=None,
    ) -> bool:
        if not getattr(self, "_preview_back_wired", False):
            self.search_page.btn_preview_back.clicked.connect(self._leave_search_preview_layer)
            self._preview_back_wired = True
        self._preview_surface = self.search_page
        return self.open_floating_preview_dialog(
            video_path,
            start_sec,
            end_sec,
            suggested_sec=suggested_sec,
            on_status=on_status,
            embedded=True,
        )

    def _enter_understanding_preview_layer(
        self,
        video_path,
        start_sec,
        end_sec,
        *,
        suggested_sec=None,
        on_status=None,
    ) -> bool:
        """Play on the understanding page's own copy of the embedded preview."""
        page = getattr(self, "understanding_page", None)
        layer = getattr(page, "embedded_preview", None) if page is not None else None
        if page is None or layer is None:
            return False
        if not getattr(self, "_understanding_preview_back_wired", False):
            layer.btn_preview_back.clicked.connect(self._leave_understanding_embedded_preview)
            self._understanding_preview_back_wired = True
        page._embedded_preview_dismiss = self._leave_understanding_embedded_preview
        self._preview_surface = layer
        self._preview_return_page = ""
        page.show_embedded_preview()
        scroller = getattr(self, "_understanding_outer_scroll", None)
        scroll = scroller() if callable(scroller) else None
        bar = scroll.verticalScrollBar() if scroll is not None else None
        if bar is not None:
            bar.setValue(0)
        return self.open_floating_preview_dialog(
            video_path,
            start_sec,
            end_sec,
            suggested_sec=suggested_sec,
            on_status=on_status,
            embedded=True,
        )

    def _pause_embedded_preview(self) -> None:
        """Leave the in-page player mounted. Only stop the picture from playing."""
        dialog = getattr(self, "_preview_dialog", None)
        if dialog is None or getattr(dialog, "_closing", False):
            return
        player = getattr(dialog, "player", None)
        if player is None or not hasattr(player, "is_playing"):
            return
        try:
            if player.is_playing():
                player.pause()
                button = getattr(dialog, "play_button", None)
                if button is not None and hasattr(button, "set_glyph"):
                    button.set_glyph("play")
                    button.setToolTip(self.texts.get("preview_dialog_play_tip", "播放（空格）"))
                elif button is not None:
                    button.setText(self.texts.get("preview_dialog_play", "Play"))
        except Exception as exc:
            logger.debug("Pause embedded preview on page leave skipped: %s", exc)

    def _restore_embedded_preview_surface(self) -> None:
        """Show the same in-page player again after another page hid its parent."""
        if not getattr(self, "_search_preview_embedded", False):
            return
        dialog = getattr(self, "_preview_dialog", None)
        if dialog is None:
            return
        if getattr(dialog, "_closing", False):
            dialog._closing = False
            dialog._close_requested = False
            for name in (
                "play_button",
                "slider",
                "set_start_button",
                "set_end_button",
                "clear_segment_button",
                "fullscreen_button",
                "export_button",
                "frame_export_button",
            ):
                widget = getattr(dialog, name, None)
                if widget is not None:
                    widget.setEnabled(True)
            if hasattr(dialog, "_sync_add_to_shot_list_button"):
                dialog._sync_add_to_shot_list_button()
            timer = getattr(dialog, "update_timer", None)
            if timer is not None:
                timer.start()
        self._present_embedded_preview(dialog)
        self._rebind_preview_output(dialog)
        player = getattr(dialog, "player", None)
        if player is not None and hasattr(player, "rebind_output_window"):
            QTimer.singleShot(80, player.rebind_output_window)

    def _restore_understanding_preview_surface(self) -> None:
        if not getattr(self, "_understanding_preview_embedded", False):
            return
        page = getattr(self, "understanding_page", None)
        layer = getattr(page, "embedded_preview", None) if page is not None else None
        dialog = getattr(self, "_preview_dialog", None)
        if page is None or layer is None or dialog is None:
            return
        if getattr(dialog, "_closing", False):
            dialog._closing = False
            dialog._close_requested = False
        self._preview_surface = layer
        page.show_embedded_preview()
        self._present_embedded_preview(dialog)
        self._rebind_preview_output(dialog)

    def _detach_understanding_embedded_host(self, dialog) -> None:
        page = getattr(self, "understanding_page", None)
        layer = getattr(page, "embedded_preview", None) if page is not None else None
        layout = getattr(layer, "preview_layer_host_layout", None)
        if layout is not None and dialog is not None and layout.indexOf(dialog) >= 0:
            layout.removeWidget(dialog)
        if page is not None:
            page.hide_embedded_preview()
        self._understanding_preview_embedded = False

    def _leave_understanding_embedded_preview(self) -> None:
        self._understanding_preview_embedded = False
        self._preview_strip_kind = ""
        if getattr(self, "_preview_surface", None) is getattr(
            getattr(self, "understanding_page", None), "embedded_preview", None
        ):
            self._preview_surface = None
        dialog = getattr(self, "_preview_dialog", None)
        if dialog is not None:
            dialog._on_embedded_escape = None
            player = getattr(dialog, "player", None)
            try:
                if player is not None and hasattr(player, "pause"):
                    player.pause()
            except Exception as exc:
                logger.debug("Pause understanding preview skipped: %s", exc)
            dialog.hide()
        page = getattr(self, "understanding_page", None)
        if page is not None:
            page.hide_embedded_preview()
        thread = getattr(self, "_same_video_thumb_thread", None)
        if thread is not None:
            thread.stop()

    def _detach_search_preview_host(self, dialog) -> None:
        page = getattr(self, "search_page", None)
        layout = getattr(page, "preview_layer_host_layout", None)
        if layout is not None and dialog is not None and layout.indexOf(dialog) >= 0:
            layout.removeWidget(dialog)
        if not getattr(self, "_search_preview_embedded", False):
            return
        self._begin_preview_layout_transition(dialog)
        try:
            self._search_preview_embedded = False
            self._apply_search_preview_app_fill(False)
            stack = getattr(page, "browse_stack", None)
            if stack is not None:
                stack.setCurrentIndex(0)
            self._set_docked_preview_visible(True)
        finally:
            self._end_preview_layout_transition(dialog, show_video=False)

    def _detach_understanding_preview_host(self, dialog) -> None:
        page = getattr(self, "understanding_page", None)
        layout = getattr(page, "chunk_preview_host_layout", None)
        if layout is not None and dialog is not None and layout.indexOf(dialog) >= 0:
            layout.removeWidget(dialog)
            removed = True
        else:
            removed = False
        wrap = getattr(page, "chunk_preview_wrap", None)
        if wrap is not None and (removed or not wrap.isVisible()):
            wrap.setVisible(False)
        if dialog is not None and getattr(dialog, "_on_embedded_escape", None) is self._leave_understanding_preview:
            dialog._on_embedded_escape = None
        if removed:
            self._understanding_preview_embedded = False

    def _leave_search_preview_layer(self) -> None:
        return_page = str(getattr(self, "_preview_return_page", "") or "")
        self._preview_return_page = ""
        self._preview_strip_kind = ""
        dialog = getattr(self, "_preview_dialog", None)
        self._begin_preview_layout_transition(dialog)
        try:
            self._search_preview_embedded = False
            if dialog is not None:
                dialog._on_embedded_escape = None
            self._apply_search_preview_app_fill(False)
            page = getattr(self, "search_page", None)
            stack = getattr(page, "browse_stack", None)
            if stack is not None:
                stack.setCurrentIndex(0)
            self._set_docked_preview_visible(True)
            self._reveal_current_playing_result()
            if dialog is not None:
                player = getattr(dialog, "player", None)
                try:
                    if player is not None and hasattr(player, "pause"):
                        player.pause()
                except Exception as exc:
                    logger.debug("Pause in-page preview skipped: %s", exc)
                dialog.hide()
            thread = getattr(self, "_same_video_thumb_thread", None)
            if thread is not None:
                thread.stop()
            self._restore_docked_preview_after_layer()
            self._sync_preview_layer_chrome()
        finally:
            self._end_preview_layout_transition(dialog, show_video=False)
        if return_page and return_page != "search" and hasattr(self, "switch_page"):
            self.switch_page(return_page)

    def _restore_docked_preview_after_layer(self) -> None:
        """Show the same paused clip in the result-list player after large preview."""
        controller = getattr(self, "preview_controller", None)
        if controller is None:
            return
        show_surface = getattr(controller, "_set_preview_surface_idle", None)
        if callable(show_surface):
            show_surface(False)
        player = getattr(controller, "vlc_player", None)
        page = getattr(self, "search_page", None)
        chrome = getattr(page, "expanded_chrome", None)
        ctx = {}
        if hasattr(controller, "get_current_preview_context"):
            ctx = controller.get_current_preview_context() or {}
        path = str(ctx.get("video_path") or "").strip()
        chrome_path = str(getattr(chrome, "video_path", "") or "").strip() if chrome is not None else ""
        if chrome is not None and path and not chrome_path:
            start = float(ctx.get("start_sec") or 0.0)
            end = float(ctx.get("end_sec") or 0.0)
            suggested = float(ctx.get("suggested_sec") if ctx.get("suggested_sec") is not None else start)
            self._sync_preview_chrome(path, start, end, suggested)
            self._fill_search_preview_detail(path, suggested)
        elif chrome is not None and player is not None:
            chrome.bind_player(player)
            if getattr(chrome, "_playback_ready", False) and not chrome.update_timer.isActive():
                chrome.update_timer.start()
            if hasattr(chrome, "_sync_ui"):
                chrome._sync_ui()
            chrome.replay_button.setEnabled(bool(chrome_path or path))
        if player is not None:
            self._schedule_player_rebind(player)

    def _apply_search_preview_app_fill(self, active: bool) -> None:
        """Hide shell chrome so the in-page player can fill the software UI."""
        page = getattr(self, "search_page", None)
        active = bool(active)
        if active:
            if getattr(self, "_search_preview_app_fill", False):
                return
            self._search_preview_app_fill = True
            self._preview_fill_sidebar_was_hidden = bool(getattr(self, "_sidebar_hidden", False))
            if not self._preview_fill_sidebar_was_hidden and hasattr(self, "_set_sidebar_hidden"):
                self._set_sidebar_hidden(True)
            panel = getattr(page, "search_panel", None)
            if panel is not None:
                panel.setVisible(False)
            header = getattr(page, "header", None)
            top_bar = getattr(self, "top_bar", None)
            if top_bar is not None:
                top_bar.setVisible(False)
            elif header is not None:
                header.setVisible(False)
            restore = getattr(self, "btn_sidebar_restore", None)
            if restore is not None:
                restore.hide()
            banner = getattr(self, "runtime_banner", None)
            if banner is not None:
                self._preview_fill_banner_was_visible = banner.isVisible()
                banner.hide()
            return
        if not getattr(self, "_search_preview_app_fill", False):
            return
        self._search_preview_app_fill = False
        panel = getattr(page, "search_panel", None)
        if panel is not None:
            panel.setVisible(True)
        header = getattr(page, "header", None)
        top_bar = getattr(self, "top_bar", None)
        if top_bar is not None:
            top_bar.setVisible(True)
        elif header is not None:
            header.setVisible(True)
        banner = getattr(self, "runtime_banner", None)
        if banner is not None and getattr(self, "_preview_fill_banner_was_visible", False):
            banner.show()
        if not getattr(self, "_preview_fill_sidebar_was_hidden", False) and hasattr(
            self, "_set_sidebar_hidden"
        ):
            self._set_sidebar_hidden(False)
        elif getattr(self, "_preview_fill_sidebar_was_hidden", False):
            restore = getattr(self, "btn_sidebar_restore", None)
            if restore is not None:
                restore.show()
                place = getattr(self, "_place_sidebar_restore", None)
                if callable(place):
                    place()

    def _sync_preview_layer_chrome(self) -> None:
        page = self._preview_chrome()
        if page is None:
            return
        kind = str(getattr(self, "_preview_strip_kind", "") or "")
        dialogue = kind == "dialogue"
        chunks = kind == "chunks"
        if hasattr(page, "btn_preview_back"):
            if dialogue or chunks:
                page.btn_preview_back.setText(
                    self.texts.get("understanding_preview_back", "Back to understanding")
                )
            else:
                page.btn_preview_back.setText(self.texts.get("search_preview_back", "返回结果"))
        label = getattr(page, "preview_strip_label", None)
        if label is None:
            return
        if dialogue:
            label.setText(self.texts.get("understanding_preview_strip", "本片对白"))
            label.setToolTip(self.texts.get("understanding_preview_strip_tip", "双击播放这一句"))
        elif chunks:
            label.setText(self.texts.get("understanding_chunk_preview_strip", "本片片段"))
            label.setToolTip(self.texts.get("understanding_chunk_preview_strip_tip", "双击播放这一段"))
        else:
            label.setText(self.texts.get("search_preview_strip", "同视频就近候选"))
            label.setToolTip(self.texts.get("search_preview_strip_tip", "双击播放"))

    def _begin_preview_layout_transition(self, dialog=None) -> None:
        """Hide the native picture while chrome changes, so VLC does not stretch mid-layout."""
        self._preview_layout_frozen = True
        video = getattr(dialog, "video_host", None) if dialog is not None else None
        if video is not None:
            video.hide()
        freeze = getattr(self, "setUpdatesEnabled", None)
        if callable(freeze):
            freeze(False)

    def _end_preview_layout_transition(self, dialog=None, *, show_video: bool = True) -> None:
        page = getattr(self, "search_page", None)
        update = getattr(page, "updateGeometry", None)
        if callable(update):
            update()
        root = getattr(self, "centralWidget", lambda: None)()
        layout = root.layout() if root is not None else None
        if layout is not None:
            layout.activate()
        # Rebind the native output while Qt updates are still frozen, so the
        # first full repaint after thaw already shows the video in place
        # instead of an empty surface followed by a native rebind flash.
        self._preview_layout_frozen = False
        video = getattr(dialog, "video_host", None) if dialog is not None else None
        if show_video and video is not None and dialog is not None and dialog.isVisible():
            video.show()
        if show_video and dialog is not None:
            self._rebind_preview_output(dialog)
        elif dialog is None:
            player = getattr(getattr(self, "preview_controller", None), "vlc_player", None)
            if player is not None:
                self._schedule_player_rebind(player)
        thaw = getattr(self, "setUpdatesEnabled", None)
        if callable(thaw):
            thaw(True)

    def _park_docked_preview_surface(self) -> None:
        """Take the docked VLC hwnd off-screen before the column yields."""
        stack = getattr(self, "preview_surface_stack", None)
        placeholder = getattr(getattr(self, "search_page", None), "preview_placeholder", None)
        if stack is not None and placeholder is not None:
            stack.setCurrentWidget(placeholder)
        sync = getattr(self, "_sync_docked_native_surfaces", None)
        if callable(sync):
            sync()

    def _mount_embedded_preview_dialog(self, dialog, host, layout) -> None:
        already = (
            dialog.parentWidget() is host
            and layout.indexOf(dialog) >= 0
            and not dialog.isWindow()
        )
        if not already:
            dialog.hide()
            dialog.setWindowFlags(Qt.WindowType.Widget)
            dialog.setParent(host)
            dialog.setMinimumSize(0, 0)
            dialog.setMaximumSize(16777215, 16777215)
            dialog.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
            if hasattr(dialog, "video_host"):
                dialog.video_host.setMinimumHeight(0)
                dialog.video_host.setMaximumHeight(16777215)
                dialog.video_host.setSizePolicy(
                    QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
                )
            if layout.indexOf(dialog) < 0:
                layout.addWidget(dialog, 1)
            dialog.show()
        elif not dialog.isVisible():
            dialog.show()
        dialog.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        if hasattr(dialog, "video_host"):
            dialog.video_host.setMinimumHeight(0)
            dialog.video_host.setMaximumHeight(16777215)
            dialog.video_host.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
            )
            if getattr(self, "_preview_layout_frozen", False):
                dialog.video_host.hide()

    def _present_embedded_preview(self, dialog) -> None:
        self._detach_understanding_preview_host(dialog)
        surface = self._preview_chrome()
        search = getattr(self, "search_page", None)
        on_understanding = surface is not None and surface is not search
        if on_understanding:
            self._detach_search_preview_host(dialog)
        else:
            self._detach_understanding_embedded_host(dialog)
        if surface is None:
            self._present_floating_preview(dialog)
            return
        host = surface.preview_layer_host
        layout = surface.preview_layer_host_layout
        self._set_preview_fullscreen_button(dialog, visible=False)
        if on_understanding:
            self._mount_embedded_preview_dialog(dialog, host, layout)
            self._rebind_preview_output(dialog)
            dialog._on_embedded_escape = self._leave_understanding_embedded_preview
            self._understanding_preview_embedded = True
            self._search_preview_embedded = False
            page = getattr(self, "understanding_page", None)
            if page is not None:
                page.show_embedded_preview()
            stack = getattr(search, "browse_stack", None)
            if stack is not None:
                stack.setCurrentIndex(0)
            return
        self._begin_preview_layout_transition(dialog)
        try:
            self._park_docked_preview_surface()
            self._apply_search_preview_app_fill(True)
            self._set_docked_preview_visible(False)
            search.browse_stack.setCurrentWidget(search.preview_layer)
            self._mount_embedded_preview_dialog(dialog, host, layout)
            dialog._on_embedded_escape = self._leave_search_preview_layer
            self._search_preview_embedded = True
            self._understanding_preview_embedded = False
        finally:
            self._end_preview_layout_transition(dialog)

    def _present_understanding_preview(self, dialog) -> None:
        page = getattr(self, "understanding_page", None)
        host = getattr(page, "chunk_preview_host", None)
        layout = getattr(page, "chunk_preview_host_layout", None)
        wrap = getattr(page, "chunk_preview_wrap", None)
        if page is None or host is None or layout is None or wrap is None:
            self._present_floating_preview(dialog)
            return
        self._detach_search_preview_host(dialog)
        already = (
            dialog.parentWidget() is host
            and layout.indexOf(dialog) >= 0
            and not dialog.isWindow()
        )
        if not already:
            dialog.hide()
            dialog.setWindowFlags(Qt.WindowType.Widget)
            dialog.setParent(host)
            dialog.setMinimumSize(0, 0)
            dialog.setMaximumHeight(420)
            dialog.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
            if hasattr(dialog, "video_host"):
                dialog.video_host.setMinimumHeight(0)
                dialog.video_host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
            if layout.indexOf(dialog) < 0:
                layout.addWidget(dialog, 1)
            dialog.show()
            self._rebind_preview_output(dialog)
        elif not dialog.isVisible():
            dialog.show()
            self._rebind_preview_output(dialog)
        wrap.setVisible(True)
        self._set_preview_fullscreen_button(dialog, visible=False)
        dialog._on_embedded_escape = self._leave_understanding_preview
        self._understanding_preview_embedded = True
        self._search_preview_embedded = False
        QTimer.singleShot(0, self._reveal_understanding_chunk_preview)

    def _reveal_understanding_chunk_preview(self) -> None:
        page = getattr(self, "understanding_page", None)
        wrap = getattr(page, "chunk_preview_wrap", None)
        if wrap is None or not wrap.isVisible():
            return
        scroll = wrap.parentWidget()
        while scroll is not None and not isinstance(scroll, QScrollArea):
            scroll = scroll.parentWidget()
        if isinstance(scroll, QScrollArea):
            scroll.ensureWidgetVisible(wrap, 0, 24)

    def _leave_understanding_preview(self) -> None:
        self._understanding_preview_embedded = False
        dialog = getattr(self, "_preview_dialog", None)
        if dialog is not None:
            dialog._on_embedded_escape = None
            player = getattr(dialog, "player", None)
            try:
                if player is not None and hasattr(player, "pause"):
                    player.pause()
            except Exception as exc:
                logger.debug("Pause understanding preview skipped: %s", exc)
            dialog.hide()
        page = getattr(self, "understanding_page", None)
        wrap = getattr(page, "chunk_preview_wrap", None)
        if wrap is not None:
            wrap.setVisible(False)

    def _present_floating_preview(self, dialog) -> None:
        self._detach_understanding_preview_host(dialog)
        page = getattr(self, "search_page", None)
        layout = getattr(page, "preview_layer_host_layout", None)
        embedded = layout is not None and layout.indexOf(dialog) >= 0
        if embedded or not dialog.isWindow():
            if embedded:
                layout.removeWidget(dialog)
            dialog.hide()
            dialog.setParent(
                self,
                Qt.WindowType.Dialog
                | Qt.WindowType.WindowTitleHint
                | Qt.WindowType.WindowSystemMenuHint
                | Qt.WindowType.WindowCloseButtonHint
                | Qt.WindowType.WindowMinMaxButtonsHint,
            )
        self._restore_floating_preview_chrome(dialog)
        self._search_preview_embedded = False
        dialog._on_embedded_escape = None
        stack = getattr(page, "browse_stack", None)
        if stack is not None:
            stack.setCurrentIndex(0)
        self._set_docked_preview_visible(True)
        self._set_preview_fullscreen_button(dialog, visible=True)
        self._attach_preview_dialog_host(dialog)
        # setParent/setWindowFlags recreates the native window at (0, 0).
        # Place it after that, and again after show(), or Windows keeps the origin.
        self._center_floating_preview(dialog)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        self._center_floating_preview(dialog)
        # First open and the embedded→window switch both need a post-show hwnd.
        # Binding before the window exists leaves a white surface and a top-left popup.
        self._rebind_preview_output(dialog)

    def _restore_floating_preview_chrome(self, dialog) -> None:
        dialog.setMaximumSize(16777215, 16777215)
        dialog.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        dialog.setMinimumSize(*_FLOATING_PREVIEW_MIN)
        if not dialog.isFullScreen():
            dialog.resize(*floating_preview_size_for(self))
        if hasattr(dialog, "video_host"):
            dialog.video_host.setMinimumHeight(480)
            dialog.video_host.setMaximumHeight(16777215)
            dialog.video_host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def _center_floating_preview(self, dialog) -> None:
        anchor = self.frameGeometry()
        if anchor.width() < 2 or anchor.height() < 2:
            screen = QGuiApplication.primaryScreen()
            anchor = screen.availableGeometry() if screen is not None else None
        if anchor is None or anchor.width() < 2 or anchor.height() < 2:
            return
        x, y = floating_preview_top_left(
            dialog.width(),
            dialog.height(),
            anchor.x(),
            anchor.y(),
            anchor.width(),
            anchor.height(),
        )
        dialog.move(x, y)

    def _schedule_player_rebind(self, player, *, delay_ms: int = 80) -> None:
        """Rebind native output now and once more, cancelling stale rebinds."""
        if player is None or not hasattr(player, "rebind_output_window"):
            return
        schedule = getattr(player, "_schedule_rebind", None)
        if callable(schedule):
            schedule(delay_ms=delay_ms)
            return
        QTimer.singleShot(0, player.rebind_output_window)
        if delay_ms > 0:
            QTimer.singleShot(int(delay_ms), player.rebind_output_window)

    def _rebind_preview_output(self, dialog) -> None:
        if getattr(self, "_preview_layout_frozen", False):
            return
        player = getattr(dialog, "player", None)
        if player is None or not hasattr(player, "rebind_output_window"):
            return
        self._schedule_player_rebind(player)

    def _set_preview_fullscreen_button(self, dialog, *, visible: bool) -> None:
        button = getattr(dialog, "fullscreen_button", None)
        if button is not None:
            button.setVisible(visible)

    def _wire_layered_preview(self, dialog) -> None:
        if getattr(dialog, "_layer_dismiss_wired", False):
            return
        dialog.dismissed.connect(self._on_embedded_preview_dismissed)
        dialog._layer_dismiss_wired = True

    def _on_embedded_preview_dismissed(self) -> None:
        if getattr(self, "_understanding_preview_embedded", False):
            self._leave_understanding_embedded_preview()
            return
        if not getattr(self, "_search_preview_embedded", False):
            return
        self._leave_search_preview_layer()

    def open_segment_preview_dialog(
        self,
        video_path,
        start_sec,
        end_sec,
        *,
        suggested_sec=None,
        on_status=None,
    ) -> bool:
        """Open the on-demand preview dialog. Name kept for call sites."""
        return self.open_floating_preview_dialog(
            video_path,
            start_sec,
            end_sec,
            suggested_sec=suggested_sec,
            on_status=on_status,
        )

    def open_floating_preview_dialog(
        self,
        video_path,
        start_sec,
        end_sec,
        *,
        suggested_sec=None,
        caption_text=None,
        on_status=None,
        embedded=False,
        understanding=False,
    ) -> bool:
        """Open a floating PreviewDialog without leaving the current page."""

        def set_status(message: str) -> None:
            if callable(on_status):
                on_status(message)

        video_path = str(video_path or "").strip()
        if not video_path:
            return False

        now = time.monotonic()
        if self._preview_dialog_opening or now < self._preview_dialog_cooldown_until:
            set_status(
                self.texts.get(
                    "preview_dialog_busy",
                    "Preview is still switching. Try again in a moment.",
                )
            )
            return False

        hit_start = float(start_sec or 0.0)
        hit_end = float(end_sec) if end_sec is not None else hit_start
        suggested = float(
            suggested_sec if suggested_sec is not None else (hit_start + max(hit_end, hit_start)) / 2.0
        )
        start_sec, end_sec = self._preview_playback_bounds(video_path, hit_start, hit_end)
        caption = str(caption_text or "").strip() or None

        self._preview_dialog_opening = True
        self._preview_dialog_cooldown_until = now + 0.35
        try:
            # Soft-pause main preview. Floating dialog uses a second MediaPlayer on the
            # same libvlc Instance — never steal the main HWND (that caused black video).
            try:
                if hasattr(self, "_collapse_preview_maximize"):
                    self._collapse_preview_maximize()
                self.preview_controller.suspend_for_dialog()
                # The in-page player stays bound to this clip. Embedded large
                # preview returns to the result list; wiping the chrome there
                # left replay disabled and the detail card empty.
                if not embedded and hasattr(self, "_reset_preview_chrome"):
                    self._reset_preview_chrome()
            except Exception as exc:
                logger.debug("Pause main preview before floating dialog skipped: %s", exc)

            shared_instance = self.preview_controller.ensure_vlc_instance()
            # Ensure main player exists on the shared instance before dialog borrows it.
            self.preview_controller._ensure_vlc_player()
            dialog = getattr(self, "_preview_dialog", None)
            if dialog is not None:
                self._clear_floating_preview_stay_on_top()
            if dialog is None:
                dialog = PreviewDialog(
                    self,
                    video_path,
                    start_sec,
                    end_sec,
                    self.texts,
                    suggested_sec=suggested,
                    caption_text=caption,
                    shared_instance=shared_instance,
                )
                dialog.export_requested.connect(self._queue_preview_export)
                dialog.export_status_changed.connect(self._handle_preview_export_status)
                dialog.destroyed.connect(self._forget_preview_dialog)
                self._preview_dialog = dialog
            else:
                dialog.texts = self.texts
                self._migrate_floating_preview_off_shared_player(dialog, shared_instance)
                dialog.load_preview(
                    video_path,
                    start_sec,
                    end_sec,
                    suggested_sec=suggested,
                    caption_text=caption,
                )
            self._wire_preview_dialog_shot_list(dialog)
            self._wire_layered_preview(dialog)
            if understanding:
                self._present_understanding_preview(dialog)
            elif embedded:
                self._present_embedded_preview(dialog)
                self._fill_search_preview_context(video_path, suggested)
            else:
                self._present_floating_preview(dialog)
            return True
        except Exception as exc:
            logger.exception("Floating preview dialog failed: %s", exc)
            set_status(self.texts.get("preview_failed", "Preview failed"))
            return False
        finally:
            QTimer.singleShot(350, self._release_preview_dialog_gate)

    def _forget_preview_dialog(self, *_args) -> None:
        self._preview_dialog = None

    def _attach_preview_dialog_host(self, dialog) -> None:
        """Keep the preview above a modal shot list without trapping it behind that dialog."""
        host = QApplication.activeModalWidget()
        if host is None or host is dialog:
            host = self
        if dialog.parentWidget() is host:
            return
        dialog.setParent(host, dialog.windowFlags())

    def _wire_preview_dialog_shot_list(self, dialog) -> None:
        if getattr(dialog, "_shot_list_wired", False):
            return
        dialog.add_to_shot_list_requested.connect(self._add_preview_clip_to_shot_list)
        dialog._shot_list_wired = True

    def _clear_floating_preview_stay_on_top(self) -> None:
        """Drop any stuck WindowStaysOnTopHint from older modal+preview stacking."""
        from PySide6.QtCore import Qt

        self._preview_force_on_top = False
        dialog = getattr(self, "_preview_dialog", None)
        if dialog is None:
            return
        flag = Qt.WindowType.WindowStaysOnTopHint
        if not bool(dialog.windowFlags() & flag):
            return
        dialog.setWindowFlag(flag, False)
        if dialog.isVisible():
            dialog.show()

    def _migrate_floating_preview_off_shared_player(self, dialog, shared_instance) -> None:
        """Drop legacy one-player host hopping if this dialog was created before the fix."""
        main_player = getattr(getattr(self, "preview_controller", None), "vlc_player", None)
        legacy_shared = getattr(dialog, "_shared_player", None)
        if legacy_shared is not None:
            # Do not shutdown — that object is (or was) the main search preview player.
            if dialog.player is legacy_shared or dialog.player is main_player:
                dialog.player = None
            dialog._shared_player = None
            dialog._owns_player = True
            dialog._on_release_shared_player = None
            if hasattr(dialog, "video_host") and hasattr(dialog.video_host, "set_player"):
                try:
                    dialog.video_host.set_player(None)
                except Exception as exc:
                    logger.debug("Clear legacy floating host player skipped: %s", exc)
        dialog._shared_instance = shared_instance

    def _restore_shared_preview_player_host(self, player=None) -> None:
        """Legacy no-op keeper: floating preview no longer steals the main HWND."""
        shared = player or getattr(getattr(self, "preview_controller", None), "vlc_player", None)
        host = getattr(self, "video_widget", None)
        if shared is None or host is None:
            return
        try:
            if hasattr(shared, "set_host_widget"):
                shared.set_host_widget(host, force=True)
            shared.suspend()
        except Exception as exc:
            logger.debug("Restore shared preview host skipped: %s", exc)

    def _ensure_preview_chrome(self):
        chrome = self.search_page.expanded_chrome
        if getattr(self, "_expanded_chrome_wired", False):
            chrome.apply_texts(self.texts)
            self._sync_docked_preview_button()
            return
        chrome.apply_texts(self.texts)
        chrome.export_requested.connect(self._queue_preview_export)
        chrome.export_status_changed.connect(self._handle_preview_export_status)
        chrome.add_to_shot_list_requested.connect(self._add_preview_clip_to_shot_list)
        chrome.maximize_toggled.connect(self._on_preview_maximize_toggled)
        self._expanded_chrome_wired = True
        self._sync_docked_preview_button()

    def _add_preview_clip_to_shot_list(self, video_path, start_sec, end_sec, match_kind="clip"):
        if not hasattr(self, "add_hit_to_shot_list"):
            return
        self.add_hit_to_shot_list(
            video_path,
            start_sec,
            end_sec,
            score=None,
            match_kind=str(match_kind or "clip"),
        )

    def _sync_preview_chrome(self, video_path, start_sec, end_sec, suggested_sec):
        self._ensure_preview_chrome()
        chrome = self.search_page.expanded_chrome
        player = self.preview_controller._ensure_vlc_player()
        chrome.bind_player(player)
        chrome.attach_clip(video_path, start_sec, end_sec, suggested_sec=suggested_sec)
        chrome.show_chrome()
        chrome.claim_keyboard_focus()
        if player is not None and player.is_available():
            self._schedule_player_rebind(player)

    def _reset_preview_chrome(self):
        chrome = getattr(getattr(self, "search_page", None), "expanded_chrome", None)
        if chrome is not None:
            chrome.reset()
        self._clear_preview_detail()

    def _on_preview_maximize_toggled(self, maximized: bool):
        """Docked 全屏 stays inside the app and fills the software UI."""
        panel = getattr(self.search_page, "preview_panel", None)
        if panel is not None and getattr(panel, "_docked", False):
            chrome = self.search_page.expanded_chrome
            chrome.set_maximized_state(False)
            self._sync_docked_preview_button()
            if not maximized:
                return
            ctx = self.preview_controller.get_current_preview_context() or {}
            video_path = str(ctx.get("video_path") or "").strip()
            if not video_path:
                return
            self._preview_strip_kind = ""
            self._preview_return_page = ""
            self._preview_surface = self.search_page
            self._enter_search_preview_layer(
                video_path,
                float(ctx.get("start_sec") or 0.0),
                float(ctx.get("end_sec") or 0.0),
                suggested_sec=ctx.get("suggested_sec"),
            )
            return
        self.search_page.set_preview_maximized(bool(maximized))
        player = getattr(self.preview_controller, "vlc_player", None)
        if player is not None and player.is_available():
            self._schedule_player_rebind(player)

    def _collapse_preview_maximize(self):
        if self.search_page.is_preview_maximized():
            self.search_page.set_preview_maximized(False)
            player = getattr(self.preview_controller, "vlc_player", None)
            if player is not None and player.is_available():
                QTimer.singleShot(0, player.rebind_output_window)

    def _release_preview_dialog_gate(self):
        self._preview_dialog_opening = False

    def _update_preview_action_button_styles(self):
        has_export_tasks = bool(self._preview_export_tasks)
        for btn in (self.search_page.btn_export_tasks,):
            self._set_button_object_name(
                btn,
                "AccentGhostButton" if has_export_tasks else "GhostButton",
            )
        self._sync_preview_layer_actions()
        # Wire before the search-tab handler so the player leaves first.
        if not getattr(self, "_gallery_preview_tab_wired", False):
            tabs = getattr(getattr(self, "search_page", None), "search_query_tabs", None)
            if tabs is not None:
                tabs.currentChanged.connect(self._release_preview_on_gallery_tab)
                self._gallery_preview_tab_wired = True

    def _search_gallery_tab_selected(self) -> bool:
        page = getattr(self, "search_page", None)
        panel = getattr(page, "search_panel", None)
        stack = getattr(panel, "query_stack", None)
        form = getattr(panel, "gallery_form", None)
        if stack is None or form is None:
            return False
        return stack.currentWidget() is form

    def _release_preview_on_gallery_tab(self, _index: int = 0) -> None:
        if not self._search_gallery_tab_selected():
            return
        if getattr(self, "_search_preview_embedded", False):
            self._leave_search_preview_layer()

    def _sync_preview_layer_actions(self) -> None:
        page = getattr(self, "search_page", None)
        if page is None:
            return
        pairs = (
            (getattr(page, "btn_shot_list", None), getattr(page, "btn_preview_shot_list", None)),
            (getattr(page, "btn_export_tasks", None), getattr(page, "btn_preview_export_tasks", None)),
        )
        for source, mirror in pairs:
            if source is None or mirror is None:
                continue
            mirror.setText(source.text())
            mirror.setToolTip(source.toolTip())
            self._set_button_object_name(mirror, source.objectName())

    @staticmethod
    def _set_button_object_name(button, object_name):
        if button.objectName() == object_name:
            return
        button.setObjectName(object_name)
        repolish_widget(button)
        button.update()

    def _bind_preview_controller(self):
        """Create the preview controller."""
        self.preview_controller = PreviewController(self)

    def _wire_result_table_preview(self):
        """Open a preview when a search result row is double-clicked."""
        self.result_table = self.search_page.result_table
        self.result_table.doubleClicked.connect(self._open_result_table_preview)
