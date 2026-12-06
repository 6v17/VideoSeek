"""Line icons for the query-bar actions. Same 24px stroke as the sidebar."""

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

_SEARCH = '<circle cx="11" cy="11" r="6"/><path d="M15.8 15.8 20 20"/>'
_TRASH = (
    '<path d="M4.5 7h15"/>'
    '<path d="M9.2 7V5.6A1.4 1.4 0 0 1 10.6 4.2h2.8A1.4 1.4 0 0 1 14.8 5.6V7"/>'
    '<path d="M6.8 7.2 8 19.2a1.4 1.4 0 0 0 1.4 1.2h5.2a1.4 1.4 0 0 0 1.4-1.2l1.2-12"/>'
    '<path d="M10 10.2v6.2M14 10.2v6.2"/>'
)
_CHEVRON_DOWN = '<path d="M6.5 9.5 12 15 17.5 9.5"/>'
_CHEVRON_UP = '<path d="M6.5 14.5 12 9 17.5 14.5"/>'
_PENCIL = (
    '<path d="M13.4 5.4 18.6 10.6"/>'
    '<path d="M15.1 3.7a1.6 1.6 0 0 1 2.3 0l2.9 2.9a1.6 1.6 0 0 1 0 2.3L8.1 21.1 3.2 20.6 2.7 15.7Z"/>'
)


def _pixmap(body: str, color: str, size: int) -> QPixmap:
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
        f'stroke="{color}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
        f"{body}</svg>"
    )
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    renderer.render(painter)
    painter.end()
    return pixmap


def _icon(body: str, *, color: str, disabled: str, size: int = 16) -> QIcon:
    icon = QIcon()
    icon.addPixmap(_pixmap(body, color, size), QIcon.Mode.Normal, QIcon.State.Off)
    icon.addPixmap(_pixmap(body, disabled, size), QIcon.Mode.Disabled, QIcon.State.Off)
    return icon


def search_icon(*, color: str, disabled: str, size: int = 16) -> QIcon:
    return _icon(_SEARCH, color=color, disabled=disabled, size=size)


def trash_icon(*, color: str, disabled: str, size: int = 16) -> QIcon:
    return _icon(_TRASH, color=color, disabled=disabled, size=size)


def chevron_icon(*, up: bool, color: str, disabled: str, size: int = 16) -> QIcon:
    return _icon(_CHEVRON_UP if up else _CHEVRON_DOWN, color=color, disabled=disabled, size=size)


def pencil_icon(*, color: str, disabled: str, size: int = 16) -> QIcon:
    return _icon(_PENCIL, color=color, disabled=disabled, size=size)


_BASKET = (
    '<path d="M5.2 9.2h13.6l-1.1 8.6a1.4 1.4 0 0 1-1.4 1.2H7.7a1.4 1.4 0 0 1-1.4-1.2z"/>'
    '<path d="M8.6 9.2 10 5.4h4l1.4 3.8"/>'
)
_TASKS = (
    '<rect x="5.5" y="4" width="13" height="16" rx="1.6"/>'
    '<path d="M9 9h6M9 12.5h6M9 16h3.6"/>'
)
_STOP = '<rect x="6.2" y="6.2" width="11.6" height="11.6" rx="1.6"/>'
_ALERT = (
    '<path d="M12 4.2 20.4 19H3.6z"/>'
    '<path d="M12 9.6v4.4"/>'
)
_WRENCH = '<path d="M14.8 6.2a2.6 2.6 0 0 0-3.2 3.4L5.4 15.8l2.8 2.8 6.2-6.2a2.6 2.6 0 0 0 3.4-3.2L15 11.2 12.8 9z"/>'
_DOCUMENT = (
    '<path d="M7 4.2h6.2L18 9v10.2a1.4 1.4 0 0 1-1.4 1.4H7A1.4 1.4 0 0 1 5.6 19.2V5.6A1.4 1.4 0 0 1 7 4.2z"/>'
    '<path d="M13 4.4V9h4.8"/>'
)
_BACK = '<path d="M14.8 6.2 8.2 12l6.6 5.8"/>'
_NEXT = '<path d="M9.2 6.2 15.8 12 9.2 17.8"/>'
_BOOKMARK = '<path d="M7 4.2h10v15.2l-5-3.1-5 3.1z"/>'
_SLIDERS = (
    '<path d="M4 7h16M4 12h16M4 17h16"/>'
    '<circle cx="9" cy="7" r="1.7"/>'
    '<circle cx="15" cy="12" r="1.7"/>'
    '<circle cx="11" cy="17" r="1.7"/>'
)
_SPARK = '<path d="M12 3.4 13.5 9.2 19.6 12 13.5 14.8 12 20.6 10.5 14.8 4.4 12 10.5 9.2Z"/>'
_BATCH = (
    '<rect x="7.4" y="7.2" width="11.4" height="11" rx="1.4"/>'
    '<path d="M5.2 15.2V5.8A1.4 1.4 0 0 1 6.6 4.4H16"/>'
)
_SYNC = (
    '<path d="M19.2 8.4A7 7 0 0 0 7.2 6.6L5.4 8.4"/>'
    '<path d="M4.8 4.8v3.6h3.6"/>'
    '<path d="M4.8 15.6A7 7 0 0 0 16.8 17.4l1.8-1.8"/>'
    '<path d="M19.2 19.2v-3.6h-3.6"/>'
)
_COPY = (
    '<rect x="8.2" y="8" width="10.2" height="11.2" rx="1.4"/>'
    '<path d="M6.4 15.4V5.8A1.4 1.4 0 0 1 7.8 4.4H15"/>'
)


def basket_icon(*, color: str, disabled: str, size: int = 16) -> QIcon:
    return _icon(_BASKET, color=color, disabled=disabled, size=size)


def tasks_icon(*, color: str, disabled: str, size: int = 16) -> QIcon:
    return _icon(_TASKS, color=color, disabled=disabled, size=size)


def stop_icon(*, color: str, disabled: str, size: int = 16) -> QIcon:
    return _icon(_STOP, color=color, disabled=disabled, size=size)


def alert_icon(*, color: str, disabled: str, size: int = 16) -> QIcon:
    return _icon(_ALERT, color=color, disabled=disabled, size=size)


def wrench_icon(*, color: str, disabled: str, size: int = 16) -> QIcon:
    return _icon(_WRENCH, color=color, disabled=disabled, size=size)


def document_icon(*, color: str, disabled: str, size: int = 16) -> QIcon:
    return _icon(_DOCUMENT, color=color, disabled=disabled, size=size)


def back_icon(*, color: str, disabled: str, size: int = 16) -> QIcon:
    return _icon(_BACK, color=color, disabled=disabled, size=size)


def next_icon(*, color: str, disabled: str, size: int = 16) -> QIcon:
    return _icon(_NEXT, color=color, disabled=disabled, size=size)


def bookmark_icon(*, color: str, disabled: str, size: int = 16) -> QIcon:
    return _icon(_BOOKMARK, color=color, disabled=disabled, size=size)


def sliders_icon(*, color: str, disabled: str, size: int = 16) -> QIcon:
    return _icon(_SLIDERS, color=color, disabled=disabled, size=size)


def spark_icon(*, color: str, disabled: str, size: int = 16) -> QIcon:
    return _icon(_SPARK, color=color, disabled=disabled, size=size)


def batch_icon(*, color: str, disabled: str, size: int = 16) -> QIcon:
    return _icon(_BATCH, color=color, disabled=disabled, size=size)


def sync_icon(*, color: str, disabled: str, size: int = 16) -> QIcon:
    return _icon(_SYNC, color=color, disabled=disabled, size=size)


def copy_icon(*, color: str, disabled: str, size: int = 16) -> QIcon:
    return _icon(_COPY, color=color, disabled=disabled, size=size)
