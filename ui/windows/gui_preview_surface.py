"""Native preview windows for the docked search player."""

from PySide6.QtCore import QEvent, QPoint, Qt, QTimer
from PySide6.QtGui import QWheelEvent
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import QFrame, QSizePolicy, QStackedWidget, QWidget

from ui.widgets.preview_panel import scroll_ancestor_vertically as _scroll_ancestor_vertically


class PreviewSurfaceGuiMixin:
    """Parks unused video windows and keeps the VLC picture on the preview well.

    Mixed into ``ui.windows.preview.PreviewGuiMixin``.
    """

    def _sync_docked_native_surfaces(self) -> None:
        """Hide native preview windows that are not the picture being shown.

        A hidden native host stays on top of the placeholder and keeps the first
        paint of the transport, so startup shows a second control bar in the picture.
        """
        self._park_qt_video_surface()
        host = getattr(self, "preview_video_host", None)
        stack = getattr(self, "preview_surface_stack", None)
        if host is None:
            return
        page = getattr(self, "search_page", None)
        collapsed = bool(getattr(page, "preview_collapsed", False))
        showing = stack is not None and stack.currentWidget() is host and not collapsed
        if showing:
            host.setMinimumSize(0, 0)
            host.setMaximumSize(16777215, 16777215)
            host.show()
            return
        host.hide()
        host.setFixedSize(1, 1)
        try:
            hwnd = int(host.internalWinId() or 0)
        except Exception:
            hwnd = 0
        if not hwnd:
            return
        try:
            import ctypes

            user32 = ctypes.windll.user32
            user32.ShowWindow(hwnd, 0)
            user32.SetWindowPos(hwnd, 0, -32000, -32000, 1, 1, 0x0004 | 0x0010 | 0x0080)
        except Exception:
            return

    def _queue_pinned_page_height(self, height: int) -> None:
        """Apply the search page height once, after a maximize animation settles."""
        self._pending_pinned_height = int(height)
        timer = getattr(self, "_pinned_height_timer", None)
        if timer is None:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(40)
            timer.timeout.connect(self._apply_pinned_page_height)
            self._pinned_height_timer = timer
        timer.start()

    def _apply_pinned_page_height(self) -> None:
        page = getattr(self, "_pinned_scroll_page", None)
        height = int(getattr(self, "_pending_pinned_height", 0) or 0)
        if page is None or height <= 80 or page.height() == height:
            return
        page.setFixedHeight(height)

    def _schedule_preview_video_frame(self) -> None:
        """Coalesce layout shifts so the VLC picture follows the preview well."""
        timer = getattr(self, "_preview_frame_timer", None)
        if timer is None:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(0)
            timer.timeout.connect(self._sync_preview_video_frame)
            self._preview_frame_timer = timer
        timer.start()

    def _sync_preview_video_frame(self) -> None:
        """Place the native video window on the preview well.

        VLC's child is parented to the top-level window. A layout change that
        only moves the card does not resize that window, so the picture stays
        where it was on screen.
        """
        if getattr(self, "_preview_layout_frozen", False):
            return
        if getattr(self, "_search_preview_embedded", False):
            return
        host = getattr(self, "preview_video_host", None)
        stack = getattr(self, "preview_surface_stack", None)
        page = getattr(self, "search_page", None)
        if host is None or stack is None or stack.currentWidget() is not host:
            return
        if page is not None and getattr(page, "preview_collapsed", False):
            return
        if not host.isVisible() or host.width() < 2 or host.height() < 2:
            return
        if getattr(self, "_preview_frame_syncing", False):
            return
        try:
            hwnd = int(host.internalWinId() or 0)
        except Exception:
            return
        if not hwnd:
            return
        ratio = float(host.devicePixelRatioF() or 1.0)
        origin = host.mapTo(self, QPoint(0, 0))
        x = int(round(origin.x() * ratio))
        y = int(round(origin.y() * ratio))
        width = max(1, int(round(host.width() * ratio)))
        height = max(1, int(round(host.height() * ratio)))
        try:
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.windll.user32
            rect = wintypes.RECT()
            if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                parent = user32.GetParent(hwnd) or hwnd
                user32.MapWindowPoints(None, parent, ctypes.byref(rect), 2)
                if (
                    rect.left == x
                    and rect.top == y
                    and rect.right - rect.left == width
                    and rect.bottom - rect.top == height
                ):
                    return
            flags = 0x0004 | 0x0010  # SWP_NOZORDER | SWP_NOACTIVATE
            self._preview_frame_syncing = True
            user32.SetWindowPos(hwnd, 0, x, y, width, height, flags)
        except Exception:
            return
        finally:
            self._preview_frame_syncing = False

    def _attach_qt_video_surface(self) -> None:
        """Put the Qt video widget back on the preview stack for the fallback player."""
        video = getattr(self, "video_widget", None)
        stack = getattr(self, "preview_surface_stack", None)
        if video is None or stack is None:
            return
        dont_show = getattr(Qt.WidgetAttribute, "WA_DontShowOnScreen", None)
        if dont_show is not None:
            video.setAttribute(dont_show, False)
        video.setMinimumSize(0, 0)
        video.setMaximumSize(16777215, 16777215)
        if stack.indexOf(video) < 0:
            stack.addWidget(video)

    def _park_qt_video_surface(self) -> None:
        """Keep the unused Qt video window off the picture and the transport.

        Its native window is parented to the top-level window. Left inside the
        preview stack, a hidden surface still paints a faded copy of the controls.
        """
        if getattr(self, "_qt_video_parking_guard", False):
            return
        video = getattr(self, "video_widget", None)
        if video is None:
            return
        stack = getattr(self, "preview_surface_stack", None)
        showing = stack is not None and stack.currentWidget() is video
        if showing:
            self._attach_qt_video_surface()
            return
        self._qt_video_parking_guard = True
        try:
            if stack is not None and stack.indexOf(video) >= 0:
                stack.removeWidget(video)
            parking = getattr(self, "_qt_video_parking", None)
            if parking is not None and video.parentWidget() is not parking:
                video.setParent(parking)
            dont_show = getattr(Qt.WidgetAttribute, "WA_DontShowOnScreen", None)
            if dont_show is not None:
                video.setAttribute(dont_show, True)
            video.hide()
            video.setFixedSize(1, 1)
            try:
                import ctypes

                hwnd = int(video.winId() or 0)
                if hwnd:
                    user32 = ctypes.windll.user32
                    user32.ShowWindow(hwnd, 0)
                    user32.SetWindowPos(hwnd, 0, -32000, -32000, 1, 1, 0x0004 | 0x0010 | 0x0080)
            except Exception:
                pass
        finally:
            self._qt_video_parking_guard = False
        panel = getattr(getattr(self, "search_page", None), "preview_panel", None)
        if panel is not None:
            panel.update()

    def _install_docked_preview_surface(self):
        """Mount the placeholder and the native video host in the search preview."""
        self.search_page.preview_placeholder.setMinimumHeight(0)
        self.search_page.preview_placeholder.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        # Kept off the preview tree. A native QVideoWidget parented to the top-level
        # window paints a stale second copy of the transport over the VLC picture.
        self._qt_video_parking = QWidget(self)
        self._qt_video_parking.setFixedSize(1, 1)
        self._qt_video_parking.move(-40, -40)
        self._qt_video_parking.hide()
        self.video_widget = QVideoWidget(self._qt_video_parking)
        self.video_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.video_widget.setAttribute(Qt.WA_NativeWindow, True)
        # QVideoWidget is nested under QScrollArea / #PanelCard; without this, Qt may
        # promote ancestors to QWidgetWindow and log: "must be a top level window."
        dont_native_ancestors = getattr(
            Qt.WidgetAttribute, "WA_DontCreateNativeAncestors", None
        )
        if dont_native_ancestors is not None:
            self.video_widget.setAttribute(dont_native_ancestors, True)
        dont_show = getattr(Qt.WidgetAttribute, "WA_DontShowOnScreen", None)
        if dont_show is not None:
            self.video_widget.setAttribute(dont_show, True)
        self.video_widget.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.video_widget.installEventFilter(self)
        from ui.playback.preview_dialog import _PreviewVideoHost

        # Same host as the large preview. QVideoWidget's native window covers the
        # transport buttons that sit under the picture.
        self.preview_video_host = _PreviewVideoHost(self.search_page.preview_host)
        self.preview_video_host.setObjectName("PreviewVideoSurface")
        self.preview_video_host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.preview_video_host.installEventFilter(self)
        self.search_page.btn_manage_presets.installEventFilter(self)
        self.preview_surface_stack = QStackedWidget(self.search_page.preview_host)
        self.preview_surface_stack.setFrameShape(QFrame.Shape.NoFrame)
        self.search_page.preview_host_layout.removeWidget(self.search_page.preview_placeholder)
        self.preview_surface_stack.addWidget(self.search_page.preview_placeholder)
        self.preview_surface_stack.addWidget(self.preview_video_host)
        self.search_page.preview_host_layout.addWidget(self.preview_surface_stack, 1)
        self.preview_surface_stack.setCurrentWidget(self.search_page.preview_placeholder)
        self.preview_surface_stack.currentChanged.connect(lambda _index: self._sync_docked_native_surfaces())
        self._sync_docked_native_surfaces()

    def _bind_preview_player(self):
        """Attach the Qt media player to the docked video surface."""
        self.media_player = QMediaPlayer()
        self.audio_output = QAudioOutput()
        self.audio_output.setVolume(1.0)
        self.media_player.setAudioOutput(self.audio_output)
        self.media_player.setVideoOutput(self.video_widget)
        self._sync_docked_native_surfaces()

    def _on_preview_surface_event(self, watched, event) -> None:
        """Park a stray Qt video window and keep the pinned search page sized."""
        if watched is getattr(self, "video_widget", None) and event.type() in (
            QEvent.Type.Resize,
            QEvent.Type.Show,
            QEvent.Type.Move,
        ):
            stack = getattr(self, "preview_surface_stack", None)
            if stack is None or stack.currentWidget() is not watched:
                if event.type() != QEvent.Type.Resize or watched.width() > 2 or watched.height() > 2:
                    self._park_qt_video_surface()
        if (
            event.type() == QEvent.Type.Resize
            and watched is getattr(self, "_pinned_scroll_viewport", None)
        ):
            self._queue_pinned_page_height(int(watched.height()))

    def _scroll_native_preview(self, watched, event):
        """Let the page scroll when the pointer is over the native video window.

        Returns True or False when this event belongs to the preview surface.
        Returns None for every other event so the window filter can keep going.
        """
        if event.type() != QEvent.Type.Wheel or not isinstance(event, QWheelEvent):
            return None
        if watched in (
            getattr(self, "video_widget", None),
            getattr(self, "preview_video_host", None),
        ) or watched is getattr(getattr(self, "search_page", None), "btn_manage_presets", None):
            if _scroll_ancestor_vertically(watched, event):
                return True
            event.ignore()
            return False
        return None
