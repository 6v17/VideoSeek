"""Line icons for the three library toolbars. Same 16px stroke as the search bar."""

from PySide6.QtCore import QByteArray, QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QPushButton

from ui.widgets.search_action_icons import chevron_icon, trash_icon

_ICON_SIZE = QSize(16, 16)

_FOLDER_PLUS = (
    '<path d="M3.6 8.2V6.7A1.4 1.4 0 0 1 5 5.3h3l1.5 1.6H19a1.4 1.4 0 0 1 1.4 1.4v8.4A1.4 1.4 0 0 1 19 18.1H5a1.4 1.4 0 0 1-1.4-1.4z"/>'
    '<path d="M12 10.1v4.2M9.9 12.2h4.2"/>'
)
_SYNC = (
    '<path d="M19.6 8.2A7.2 7.2 0 0 0 7 6.4L5.2 8.2"/>'
    '<path d="M4.6 4.6v3.6h3.6"/>'
    '<path d="M4.4 15.8A7.2 7.2 0 0 0 17 17.6l1.8-1.8"/>'
    '<path d="M19.4 19.4v-3.6h-3.6"/>'
)
_CAPTIONS = (
    '<rect x="3.5" y="5.2" width="17" height="13.2" rx="1.8"/>'
    '<path d="M7 15h3.4M13 15h4M7 11.2h2.4"/>'
)
_SPARK = '<path d="M12 3.2 13.6 9.4 19.8 12 13.6 14.6 12 20.8 10.4 14.6 4.2 12 10.4 9.4Z"/>'
_ERASER = (
    '<path d="M4.2 15.6 12.6 7.2a1.8 1.8 0 0 1 2.6 0l1.8 1.8a1.8 1.8 0 0 1 0 2.6l-8.4 8.4"/>'
    '<path d="M3.6 19.6h7.6"/>'
    '<path d="m8.2 12 5.2 5.2"/>'
)
_IMPORT = (
    '<path d="M12 3.8v9"/>'
    '<path d="m8.2 9.2 3.8 3.8 3.8-3.8"/>'
    '<path d="M5 18.8h14"/>'
)
_EXPORT = (
    '<path d="M12 16.4V6.6"/>'
    '<path d="m8.2 10.2 3.8-3.8 3.8 3.8"/>'
    '<path d="M5 18.8h14"/>'
)


def _pixmap(body: str, color: str, size: int) -> QPixmap:
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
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


def _button(page, name: str) -> QPushButton | None:
    widget = getattr(page, name, None)
    return widget if isinstance(widget, QPushButton) else None


def _set(button: QPushButton | None, icon: QIcon) -> None:
    if button is None:
        return
    button.setIcon(icon)
    button.setIconSize(_ICON_SIZE)


def apply_library_toolbar_icons(page, *, is_dark: bool) -> None:
    """Icon plus the existing label. Refresh stays drawn by LibraryIconButton."""
    if page is None:
        return
    from ui.widgets.styles import theme_color_map

    colors = theme_color_map(bool(is_dark))
    page._library_icon_dark = bool(is_dark)
    muted = colors["MUTED"]
    headline = colors["HEADLINE"]
    _set(
        _button(page, "btn_add_lib") or _button(page, "btn_add_folder"),
        _icon(_FOLDER_PLUS, color=colors["SUCCESS"], disabled=muted),
    )
    _set(
        _button(page, "btn_remove_lib") or _button(page, "btn_remove_folder"),
        trash_icon(color=colors["DANGER"], disabled=muted),
    )
    _set(
        _button(page, "btn_sync_db"),
        _icon(_SYNC, color=colors["INVERSE_TEXT"], disabled=muted),
    )
    sync = _button(page, "btn_sync")
    if sync is not None:
        if getattr(page, "_busy", False):
            sync.setIcon(QIcon())
        else:
            _set(sync, _icon(_SYNC, color=colors["INVERSE_TEXT"], disabled=muted))
    _set(
        _button(page, "btn_build_dialogue_index"),
        _icon(_CAPTIONS, color=colors["INVERSE_TEXT"], disabled=muted),
    )
    _set(
        _button(page, "btn_reembed_dialogue"),
        _icon(_SPARK, color=headline, disabled=muted),
    )
    _set(
        _button(page, "btn_clear_dialogue"),
        _icon(_ERASER, color=headline, disabled=muted),
    )
    _set(
        _button(page, "btn_import_subtitle_srt"),
        _icon(_IMPORT, color=headline, disabled=muted),
    )
    _set(
        _button(page, "btn_export_dialogue"),
        _icon(_EXPORT, color=headline, disabled=muted),
    )
    advanced = _button(page, "btn_subtitle_sample_advanced")
    if advanced is not None:
        opened = bool(advanced.isChecked())
        _set(
            advanced,
            chevron_icon(
                up=opened,
                color=colors["ACCENT"] if opened else headline,
                disabled=muted,
            ),
        )
        if not getattr(advanced, "_library_advanced_icon_bound", False):
            advanced._library_advanced_icon_bound = True

            def _refresh(_checked: bool = False, host=page) -> None:
                apply_library_toolbar_icons(host, is_dark=bool(getattr(host, "_library_icon_dark", True)))

            advanced.toggled.connect(_refresh)
