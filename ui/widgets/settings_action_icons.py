"""Line icons for the settings actions that were text-only."""

from PySide6.QtCore import QSize
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QPushButton

from ui.widgets.search_action_icons import _icon, trash_icon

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
_PULSE = '<path d="M3 12h3.2l2.2-5.2 3.6 10.4 2.2-5.2H21"/>'
_REFRESH = (
    '<path d="M19.2 8.4A7 7 0 0 0 7.2 6.6L5.4 8.4"/>'
    '<path d="M4.8 4.8v3.6h3.6"/>'
    '<path d="M4.8 15.6A7 7 0 0 0 16.8 17.4l1.8-1.8"/>'
    '<path d="M19.2 19.2v-3.6h-3.6"/>'
)
_SCAN = (
    '<path d="M4 8V5.6A1.6 1.6 0 0 1 5.6 4H8"/>'
    '<path d="M16 4h2.4A1.6 1.6 0 0 1 20 5.6V8"/>'
    '<path d="M20 16v2.4a1.6 1.6 0 0 1-1.6 1.6H16"/>'
    '<path d="M8 20H5.6A1.6 1.6 0 0 1 4 18.4V16"/>'
    '<path d="M7 12h10"/>'
)
_COPY = (
    '<rect x="8.2" y="8" width="10.2" height="11.2" rx="1.4"/>'
    '<path d="M6.4 15.4V5.8A1.4 1.4 0 0 1 7.8 4.4H15"/>'
)
_ERASER = (
    '<path d="M4.2 15.6 12.6 7.2a1.8 1.8 0 0 1 2.6 0l1.8 1.8a1.8 1.8 0 0 1 0 2.6l-8.4 8.4"/>'
    '<path d="M3.6 19.6h7.6"/>'
    '<path d="m8.2 12 5.2 5.2"/>'
)
_CHECK = '<path d="M5 12.5 9.6 17.2 19 7"/>'
_UNDO = (
    '<path d="M4.6 12a7.4 7.4 0 1 0 2.1-5.2"/>'
    '<path d="M4.2 4.2v4.4h4.4"/>'
)
_QR = (
    '<rect x="4" y="4" width="6.2" height="6.2" rx="1"/>'
    '<rect x="13.8" y="4" width="6.2" height="6.2" rx="1"/>'
    '<rect x="4" y="13.8" width="6.2" height="6.2" rx="1"/>'
    '<rect x="14.6" y="14.6" width="4.6" height="4.6" rx="0.8"/>'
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
    danger = colors["DANGER"]
    muted = colors["MUTED"]
    ink = colors["HEADLINE"]
    on_accent = colors["INVERSE_TEXT"]
    _set(_button(page, "btn_open_sampling"), _icon(_FRAMES, color=accent, disabled=muted))
    _set(_button(page, "btn_migrate_model_dir"), _icon(_MOVE_FOLDER, color=accent, disabled=muted))
    _set(_button(page, "btn_export_pc_migrate"), _icon(_EXPORT, color=accent, disabled=muted))
    _set(_button(page, "btn_import_pc_migrate"), _icon(_IMPORT, color=accent, disabled=muted))
    _set(_button(page, "btn_migrate_legacy_index"), _icon(_LAYERS, color=accent, disabled=muted))
    _set(_button(page, "btn_show_runtime_diagnostics"), _icon(_PULSE, color=accent, disabled=muted))
    _set(_button(page, "btn_export_logs"), _icon(_EXPORT, color=accent, disabled=muted))
    _set(_button(page, "btn_refresh_search_telemetry"), _icon(_REFRESH, color=accent, disabled=muted))
    _set(_button(page, "btn_rediscover_models"), _icon(_SCAN, color=accent, disabled=muted))
    _set(_button(page, "btn_download_runtime_resources"), _icon(_IMPORT, color=accent, disabled=muted))
    _set(_button(page, "btn_remove_model_profile"), trash_icon(color=danger, disabled=muted))
    _set(_button(page, "btn_cleanup_old_data_root"), _icon(_ERASER, color=danger, disabled=muted))
    _set(_button(page, "btn_cleanup_old_model_dir"), _icon(_ERASER, color=danger, disabled=muted))
    copy = _icon(_COPY, color=accent, disabled=muted)
    for name in (
        "btn_copy_agent_api_url",
        "btn_copy_agent_starter",
        "btn_copy_mcp_config",
        "btn_copy_team_share_url",
    ):
        _set(_button(page, name), copy)
    _set(_button(page, "btn_save"), _icon(_CHECK, color=on_accent, disabled=muted))
    _set(_button(page, "btn_reset"), _icon(_UNDO, color=ink, disabled=muted))
    _set(_button(page, "btn_mobile_qr"), _icon(_QR, color=accent, disabled=muted))
