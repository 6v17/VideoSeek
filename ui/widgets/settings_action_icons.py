"""Line icons for the settings actions that were text-only."""

from PySide6.QtCore import QSize
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QPushButton

from ui.widgets.search_action_icons import _icon

_ICON_SIZE = QSize(16, 16)

# One film strip. Separate bars read as digits next to the FPS number.
_FRAMES = (
    '<rect x="3.5" y="6.2" width="17" height="11.6" rx="1.4"/>'
    '<path d="M9 6.2v11.6"/>'
    '<path d="M15 6.2v11.6"/>'
)
# Folder leaving through a door: move the model directory.
_MOVE_FOLDER = (
    '<path d="M3 8.4V6.8A1.2 1.2 0 0 1 4.2 5.6h3.1l1.3 1.4H13"/>'
    '<path d="M3 8.4h9.4v7.4a1.2 1.2 0 0 1-1.2 1.2H4.2A1.2 1.2 0 0 1 3 15.8z"/>'
    '<path d="M14.6 12h5.2"/>'
    '<path d="m17.2 9.4 2.6 2.6-2.6 2.6"/>'
)
_EXPORT = (
    '<path d="M12 16.4V6.6"/>'
    '<path d="m8.2 10.2 3.8-3.8 3.8 3.8"/>'
    '<path d="M5 18.8h14"/>'
)
_IMPORT = (
    '<path d="M12 3.8v9"/>'
    '<path d="m8.2 9.2 3.8 3.8 3.8-3.8"/>'
    '<path d="M5 18.8h14"/>'
)
# Stacked index layers for the one-time legacy migration.
_LAYERS = (
    '<path d="M12 4.4 19.2 8 12 11.6 4.8 8z"/>'
    '<path d="m4.8 12 7.2 3.6L19.2 12"/>'
    '<path d="m4.8 16 7.2 3.6 7.2-3.6"/>'
)


def _button(page, name: str) -> QPushButton | None:
    widget = getattr(page, name, None)
    return widget if isinstance(widget, QPushButton) else None


def _set(button: QPushButton | None, icon: QIcon) -> None:
    if button is None:
        return
    button.setIcon(icon)
    button.setIconSize(_ICON_SIZE)


def apply_settings_action_icons(page, *, is_dark: bool) -> None:
    """Icon beside the label. Colors follow the accent ghost buttons."""
    if page is None:
        return
    from ui.widgets.styles import theme_color_map

    colors = theme_color_map(bool(is_dark))
    accent = colors["ACCENT"]
    muted = colors["MUTED"]
    _set(_button(page, "btn_open_sampling"), _icon(_FRAMES, color=accent, disabled=muted))
    _set(_button(page, "btn_migrate_model_dir"), _icon(_MOVE_FOLDER, color=accent, disabled=muted))
    _set(_button(page, "btn_export_pc_migrate"), _icon(_EXPORT, color=accent, disabled=muted))
    _set(_button(page, "btn_import_pc_migrate"), _icon(_IMPORT, color=accent, disabled=muted))
    _set(_button(page, "btn_migrate_legacy_index"), _icon(_LAYERS, color=accent, disabled=muted))
