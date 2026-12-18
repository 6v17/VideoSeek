"""QWebEngineView host for the web timeline editor.

The page is served from the ``videoseek-web://`` URL scheme out of a local
asset directory, so no local HTTP server is needed. Qt's own ``qwebchannel.js``
is served same-origin from the Qt resources.
"""

from __future__ import annotations

import os

from PySide6.QtCore import QBuffer, QEvent, QCoreApplication, QFile, QIODevice, QUrl, Signal
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import (
    QWebEnginePage,
    QWebEngineUrlRequestJob,
    QWebEngineUrlScheme,
    QWebEngineUrlSchemeHandler,
)
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QVBoxLayout, QWidget

from src.app.logging_utils import get_logger

logger = get_logger("web_timeline_view")

WEB_SCHEME = b"videoseek-web"
WEB_EDITOR_URL = "videoseek-web://editor/index.html"
# Qt ships the WebChannel client inside its resources; no vendored copy needed.
WEB_CHANNEL_RESOURCE = ":/qtwebchannel/qwebchannel.js"

_CONTENT_TYPES = {
    ".html": b"text/html; charset=utf-8",
    ".js": b"text/javascript; charset=utf-8",
    ".mjs": b"text/javascript; charset=utf-8",
    ".css": b"text/css; charset=utf-8",
    ".json": b"application/json",
    ".svg": b"image/svg+xml",
    ".png": b"image/png",
    ".ico": b"image/x-icon",
    ".woff": b"font/woff",
    ".woff2": b"font/woff2",
    ".map": b"application/json",
}

_registered = False


def register_web_scheme() -> None:
    """Register the asset scheme. Call once, before the QApplication exists."""
    global _registered
    if _registered:
        return
    scheme = QWebEngineUrlScheme(WEB_SCHEME)
    scheme.setSyntax(QWebEngineUrlScheme.Syntax.Host)
    scheme.setFlags(
        QWebEngineUrlScheme.Flag.SecureScheme
        | QWebEngineUrlScheme.Flag.LocalScheme
        | QWebEngineUrlScheme.Flag.ContentSecurityPolicyIgnored
        | QWebEngineUrlScheme.Flag.CorsEnabled
        | QWebEngineUrlScheme.Flag.FetchApiAllowed
    )
    QWebEngineUrlScheme.registerScheme(scheme)
    _registered = True


class _WebAssetSchemeHandler(QWebEngineUrlSchemeHandler):
    """Serves files under one directory, plus the WebChannel client script."""

    def __init__(self, asset_dir: str, parent=None):
        super().__init__(parent)
        self._root = os.path.normcase(os.path.abspath(asset_dir))

    def requestStarted(self, job: QWebEngineUrlRequestJob) -> None:  # noqa: N802 — Qt API
        path = job.requestUrl().path()
        if path == "/qwebchannel.js":
            self._reply(job, WEB_CHANNEL_RESOURCE)
            return
        relative = path.lstrip("/").replace("\\", "/")
        target = os.path.normcase(os.path.abspath(os.path.join(self._root, *relative.split("/"))))
        if not target.startswith(self._root + os.sep) or not os.path.isfile(target):
            job.fail(QWebEngineUrlRequestJob.Error.UrlNotFound)
            return
        self._reply(job, target)

    def _reply(self, job: QWebEngineUrlRequestJob, path: str) -> None:
        source = QFile(path)
        if not source.open(QIODevice.OpenModeFlag.ReadOnly):
            job.fail(QWebEngineUrlRequestJob.Error.UrlNotFound)
            return
        data = source.readAll()
        source.close()
        buffer = QBuffer()
        buffer.setData(data)
        buffer.open(QIODevice.OpenModeFlag.ReadOnly)
        # The request owns the buffer from here, however long it lives.
        buffer.setParent(job)
        job.reply(_CONTENT_TYPES.get(os.path.splitext(path)[1].lower(), b"application/octet-stream"), buffer)


class _TimelinePage(QWebEnginePage):
    """Forwards the page console as a signal so Python can log page errors."""

    console_message = Signal(int, str, int, str)

    def javaScriptConsoleMessage(self, level, message, line_number, source_id) -> None:  # noqa: N802 — Qt API
        self.console_message.emit(int(level), str(message), int(line_number), str(source_id))


class WebTimelineView(QWidget):
    """A QWebEngineView bound to one ``TimelineBridge`` through a QWebChannel."""

    def __init__(self, bridge, *, asset_dir: str, url: str = WEB_EDITOR_URL, parent=None):
        super().__init__(parent)
        self.setObjectName("WebTimelineView")
        self._url = url
        self._handler = _WebAssetSchemeHandler(asset_dir, self)
        self._view = QWebEngineView(self)
        self._view.loadFinished.connect(self._on_load_finished)
        self._page = _TimelinePage(self._view)
        self._view.setPage(self._page)
        page = self._page
        self.console_message = self._page.console_message
        page.profile().installUrlSchemeHandler(WEB_SCHEME, self._handler)
        self._channel = QWebChannel(page)
        self._channel.registerObject("bridge", bridge)
        page.setWebChannel(self._channel)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._view, 1)
        self.reload()

    @property
    def page(self):
        return self._page

    @property
    def view(self):
        return self._view

    def reload(self) -> None:
        self._view.load(QUrl(self._url))

    def _on_load_finished(self, ok: bool) -> None:
        if not ok:
            logger.warning("web timeline page failed to load: %s", self._url)

    def shutdown(self) -> None:
        """Drop the page before its profile goes away, or Qt warns and may crash on exit."""
        view, self._view = self._view, None
        page, self._page = self._page, None
        if page is not None:
            page.setWebChannel(None)
            page.deleteLater()
        self._channel = None
        if view is not None:
            view.deleteLater()
        # Delete now rather than at exit: the profile is torn down after the loop ends.
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
