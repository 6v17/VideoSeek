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
