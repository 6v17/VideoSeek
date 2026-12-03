from PySide6.QtCore import QByteArray, QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

_GITHUB_MARK_PATH = (
    "M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 "
    "0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13"
    "-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66"
    ".07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15"
    "-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27.68 0 "
    "1.36.09 2 .27 1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 "
    "1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 "
    "1.93-.01 2.2 0 .21.15.46.55.38A8.013 8.013 0 0016 8c0-4.42-3.58-8-8-8z"
)

# Simple Icons (MIT): https://simpleicons.org/
_BILIBILI_MARK_PATH = (
    "M17.813 4.653h.854c1.51.054 2.769.578 3.773 1.574 1.004.995 1.524 2.249 1.56 3.76v7.36"
    "c-.036 1.51-.556 2.769-1.56 3.773s-2.262 1.524-3.773 1.56H5.333c-1.51-.036-2.769-.556-3.773-1.56S.036 18.858 0 17.347v-7.36"
    "c.036-1.511.556-2.765 1.56-3.76 1.004-.996 2.262-1.52 3.773-1.574h.774l-1.174-1.12a1.234 1.234 0 0 1-.373-.906"
    "c0-.356.124-.658.373-.907l.027-.027c.267-.249.573-.373.92-.373.347 0 .653.124.92.373L9.653 4.44c.071.071.134.142.187.213"
    "h4.267a.836.836 0 0 1 .16-.213l2.853-2.747c.267-.249.573-.373.92-.373.347 0 .662.151.929.4.267.249.391.551.391.907 0 .355-.124.657-.373.906"
    "zM5.333 7.24c-.746.018-1.373.276-1.88.773-.506.498-.769 1.13-.786 1.894v7.52c.017.764.28 1.395.786 1.893.507.498 1.134.756 1.88.773h13.334"
    "c.746-.017 1.373-.275 1.88-.773.506-.498.769-1.129.786-1.893v-7.52c-.017-.765-.28-1.396-.786-1.894-.507-.497-1.134-.755-1.88-.773zM8 11.107c.373 0 .684.124.933.373.25.249.383.569.4.96"
    "v1.173c-.017.391-.15.711-.4.96-.249.25-.56.374-.933.374s-.684-.125-.933-.374c-.25-.249-.383-.569-.4-.96V12.44c0-.373.129-.689.386-.947.258-.257.574-.386.947-.386"
    "zm8 0c.373 0 .684.124.933.373.25.249.383.569.4.96v1.173c-.017.391-.15.711-.4.96-.249.25-.56.374-.933.374s-.684-.125-.933-.374c-.25-.249-.383-.569-.4-.96"
    "V12.44c.017-.391.15-.711.4-.96.249-.249.56-.373.933-.373Z"
)

_TENCENT_QQ_MARK_PATH = (
    "M21.395 15.035a39.548 39.548 0 0 0-.803-2.264l-1.079-2.695c.001-.032.014-.562.014-.836C19.526 4.632 17.351 0 12 0S4.474 4.632 4.474 9.241"
    "c0 .274.013.804.014.836l-1.08 2.695a38.97 38.97 0 0 0-.802 2.264c-1.021 3.283-.69 4.643-.438 4.673.54.065 2.103-2.472 2.103-2.472 0 1.469.756 3.387 2.394 4.771"
    "-.612.188-1.363.479-1.845.835-.434.32-.379.646-.301.778.343.578 5.883.369 7.482.189 1.6.18 7.14.389 7.483-.189.078-.132.132-.458-.301-.778-.483-.356-1.233-.646-1.846-.836"
    "1.637-1.384 2.393-3.302 2.393-4.771 0 0 1.563 2.537 2.103 2.472.251-.03.581-1.39-.438-4.673zM12.662 4.846c.039-1.052.659-1.878 1.385-1.846s1.281.912 1.242 1.964c-.039 1.051-.659 1.878-1.385 1.846"
    "s-1.282-.912-1.242-1.964zM9.954 3c.725-.033 1.345.794 1.384 1.846.04 1.052-.517 1.931-1.242 1.963-.726.033-1.346-.794-1.385-1.845C8.672 3.912 9.228 3.033 9.954 3zM7.421 8.294c.194-.43 2.147-.908 4.566-.908h.026"
    "c2.418 0 4.372.479 4.566.908a.14.14 0 0 1 .014.061c0 .031-.01.059-.026.083-.163.238-2.333 1.416-4.553 1.416h-.026c-2.221 0-4.39-1.178-4.553-1.416a.136.136 0 0 1-.014-.144zm10.422 8.622c-.22 3.676-2.403 5.987-5.774 6.021h-.137"
    "c-3.37-.033-5.554-2.345-5.773-6.021-.081-1.35.001-2.496.147-3.43.318.063.638.122.958.176v3.506s1.658.334 3.318.103v-3.225c.488.027.96.04 1.406.034h.025c1.678.021 3.714-.204 5.683-.594.146.934.227 2.08.147 3.43z"
    "M10.48 5.804c.313-.041.542-.409.508-.825-.033-.415-.314-.72-.629-.679-.313.04-.541.409-.508.824.034.417.315.72.629.68zM14.479 5.156c.078.037.221.042.289-.146.035-.095.025-.165-.009-.214-.023-.033-.133-.118-.371-.176"
    "-.904-.22-1.341.384-1.405.499-.04.072-.012.176.056.227.067.051.139.037.179-.006.58-.628 1.21-.208 1.261-.184z"
)


def sidebar_toolbar_icon_size() -> QSize:
    return QSize(20, 20)


def github_toolbar_icon_size() -> QSize:
    return sidebar_toolbar_icon_size()


def _icon_from_svg(svg: str, *, size: int = 20) -> QIcon:
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    renderer.render(painter)
    painter.end()
    return QIcon(pixmap)


def _toolbar_mark_color(*, is_dark: bool) -> str:
    return "#e6edf3" if is_dark else "#1f2328"


def github_toolbar_icon(*, is_dark: bool, size: int = 20) -> QIcon:
    color = _toolbar_mark_color(is_dark=is_dark)
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16">'
        f'<path fill="{color}" d="{_GITHUB_MARK_PATH}"/>'
        f"</svg>"
    )
    return _icon_from_svg(svg, size=size)


def bilibili_toolbar_icon(*, is_dark: bool, size: int = 20) -> QIcon:
    color = _toolbar_mark_color(is_dark=is_dark)
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
        f'<path fill="{color}" d="{_BILIBILI_MARK_PATH}"/>'
        f"</svg>"
    )
    return _icon_from_svg(svg, size=size)


def qq_toolbar_icon(*, is_dark: bool, size: int = 20) -> QIcon:
    color = _toolbar_mark_color(is_dark=is_dark)
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
        f'<path fill="{color}" d="{_TENCENT_QQ_MARK_PATH}"/>'
        f"</svg>"
    )
    return _icon_from_svg(svg, size=size)


def _pixmap_from_svg(svg: str, *, size: int) -> QPixmap:
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    renderer.render(painter)
    painter.end()
    return pixmap


_NAV_MARKS = {
    "search": '<circle cx="11" cy="11" r="6"/><path d="M15.8 15.8 20 20"/>',
    "library": '<rect x="4" y="6" width="16" height="12" rx="2"/><path d="M8 6v12M16 6v12"/>',
    "dialogue": '<rect x="3.5" y="6" width="17" height="11" rx="2"/><path d="M7 10.5h10M7 13.5h6"/>',
    "gallery": (
        '<rect x="4" y="5" width="16" height="14" rx="2"/>'
        '<circle cx="9" cy="10" r="1.2"/>'
        '<path d="m6.5 16 3.8-3.6 2.2 2 1.7-1.5 3.3 3.1"/>'
    ),
    "understanding": '<path d="M6 6h9.5A2.5 2.5 0 0 1 18 8.5V19H8.5A2.5 2.5 0 0 0 6 21z"/><path d="M6 6v15"/>',
    "clone": (
        '<rect x="8" y="9" width="12.4" height="10" rx="1.6"/>'
        '<rect x="3.6" y="4.6" width="12.4" height="10" rx="1.6"/>'
    ),
    "settings": (
        '<path d="M4 8h9M17 8h3M4 12h3M11 12h9M4 16h7M15 16h5"/>'
        '<circle cx="15" cy="8" r="1.7"/><circle cx="9" cy="12" r="1.7"/><circle cx="13" cy="16" r="1.7"/>'
    ),
}


def _nav_svg(body: str, color: str) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
        f'stroke="{color}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">{body}</svg>'
    )


def nav_page_icon(page_id: str, *, is_dark: bool, size: int = 18) -> QIcon:
    """Line icon for a sidebar page. Checked buttons use the accent pixmap."""
    body = _NAV_MARKS.get(str(page_id or "").strip()) or _NAV_MARKS["settings"]
    idle = "#e6edf3" if is_dark else "#1a1a1a"
    active = "#60a5fa" if is_dark else "#0078d4"
    icon = QIcon()
    icon.addPixmap(
        _pixmap_from_svg(_nav_svg(body, idle), size=size),
        QIcon.Mode.Normal,
        QIcon.State.Off,
    )
    icon.addPixmap(
        _pixmap_from_svg(_nav_svg(body, active), size=size),
        QIcon.Mode.Normal,
        QIcon.State.On,
    )
    return icon


def help_toolbar_icon(*, is_dark: bool, size: int = 20) -> QIcon:
    color = _toolbar_mark_color(is_dark=is_dark)
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
        f'<circle cx="12" cy="12" r="8.2" fill="none" stroke="{color}" stroke-width="1.6"/>'
        f'<path fill="none" stroke="{color}" stroke-width="1.6" stroke-linecap="round" '
        f'd="M9.5 9.3a2.6 2.6 0 1 1 3.3 2.4c-.7.4-1.2.9-1.2 1.7"/>'
        f'<circle cx="11.6" cy="16.5" r="0.9" fill="{color}"/>'
        f"</svg>"
    )
    return _icon_from_svg(svg, size=size)


def theme_toolbar_icon(*, is_dark: bool, size: int = 20) -> QIcon:
    """Sun while the app is dark (switch to light); moon while it is light."""
    color = _toolbar_mark_color(is_dark=is_dark)
    if is_dark:
        body = (
            f'<circle cx="12" cy="12" r="3.4" fill="none" stroke="{color}" stroke-width="1.6"/>'
            f'<path stroke="{color}" stroke-width="1.6" stroke-linecap="round" '
            f'd="M12 3.2v2.1M12 18.7v2.1M3.2 12h2.1M18.7 12h2.1'
            f'M5.6 5.6l1.5 1.5M16.9 16.9l1.5 1.5M18.4 5.6l-1.5 1.5M7.1 16.9l-1.5 1.5"/>'
        )
    else:
        body = (
            f'<path fill="{color}" d="M15.2 3.4a7.6 7.6 0 1 0 5.4 12.6A8.4 8.4 0 0 1 15.2 3.4z"/>'
        )
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">{body}</svg>'
    return _icon_from_svg(svg, size=size)


def donate_toolbar_icon(*, is_dark: bool, size: int = 20) -> QIcon:
    color = _toolbar_mark_color(is_dark=is_dark)
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
        f'<path fill="none" stroke="{color}" stroke-width="1.8" stroke-linejoin="round" '
        f'd="M12 21.2 10.6 19.9C5.5 15.3 2.2 12.3 2.2 8.6 2.2 5.6 4.5 3.4 7.4 3.4c1.7 0 3.3.8 4.6 2.1 1.3-1.3 2.9-2.1 4.6-2.1 2.9 0 5.2 2.2 5.2 5.2 0 3.7-3.3 6.7-8.4 11.3L12 21.2z"/>'
        f"</svg>"
    )
    return _icon_from_svg(svg, size=size)


def package_toolbar_icon(*, is_dark: bool, size: int = 32) -> QIcon:
    """Simple archive / package mark for the model-import drop zone."""
    stroke = "#e5e5e5" if is_dark else "#2b2b2b"
    fill = "#3a3a3a" if is_dark else "#f3f3f3"
    accent = "#60a5fa" if is_dark else "#0078d4"
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">'
        f'<path d="M3.5 7.5L12 3l8.5 4.5v9L12 21l-8.5-4.5v-9z" '
        f'stroke="{stroke}" stroke-width="1.6" fill="{fill}"/>'
        f'<path d="M3.5 7.5L12 12l8.5-4.5M12 12V21" stroke="{accent}" stroke-width="1.6"/>'
        f"</svg>"
    )
    return _icon_from_svg(svg, size=size)
