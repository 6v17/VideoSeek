"""Line icons for the understanding dialogue step. Same 16px stroke as the library bar."""

from PySide6.QtCore import QSize
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QPushButton

from ui.widgets.search_action_icons import (
    _icon,
    back_icon,
    batch_icon,
    document_icon,
    next_icon,
    sliders_icon,
    spark_icon,
    stop_icon,
    sync_icon,
    trash_icon,
)

_ICON_SIZE = QSize(16, 16)

_SCAN = (
    '<path d="M4 8V5.6A1.6 1.6 0 0 1 5.6 4H8"/>'
    '<path d="M16 4h2.4A1.6 1.6 0 0 1 20 5.6V8"/>'
    '<path d="M20 16v2.4a1.6 1.6 0 0 1-1.6 1.6H16"/>'
    '<path d="M8 20H5.6A1.6 1.6 0 0 1 4 18.4V16"/>'
    '<path d="M7 12h10"/>'
)
_IMPORT = (
    '<path d="M12 3.8v9"/>'
    '<path d="m8.2 9.2 3.8 3.8 3.8-3.8"/>'
    '<path d="M5 18.8h14"/>'
)
_PEOPLE = (
    '<circle cx="9" cy="8.6" r="2.1"/>'
    '<circle cx="15.6" cy="9.2" r="1.7"/>'
    '<path d="M4.6 17.4c.7-2.3 2.4-3.5 4.4-3.5s3.7 1.2 4.4 3.5"/>'
    '<path d="M13.4 14.4c1.3-.4 2.5.1 3.3 1.2.6.8 1 1.6 1.2 2.4"/>'
)
_PENCIL = (
    '<path d="M14.2 4.6 19.4 9.8"/>'
    '<path d="M4.4 19.6 5.8 13.8 16.2 3.4a1.6 1.6 0 0 1 2.3 2.3L8.1 16.1 4.4 19.6z"/>'
)
_RESET = (
    '<path d="M19.4 12a7.2 7.2 0 1 1-2.2-5.2"/>'
    '<path d="M16.4 3.2v3.6h-3.6"/>'
)
_EXPORT = (
    '<path d="M12 16.4V6.6"/>'
    '<path d="m8.2 10.2 3.8-3.8 3.8 3.8"/>'
    '<path d="M5 18.8h14"/>'
)
_CAPTIONS = (
    '<rect x="3.5" y="5.2" width="17" height="13.2" rx="1.8"/>'
    '<path d="M7 15h3.4M13 15h4M7 11.2h2.4"/>'
)
_MIC = (
    '<path d="M12 4.2a2.3 2.3 0 0 1 2.3 2.3v5a2.3 2.3 0 0 1-4.6 0v-5A2.3 2.3 0 0 1 12 4.2z"/>'
    '<path d="M7.2 11.2a4.8 4.8 0 0 0 9.6 0"/>'
    '<path d="M12 16v3.2M9.2 19.2h5.6"/>'
)


def _button(page, name: str) -> QPushButton | None:
    widget = getattr(page, name, None)
    return widget if isinstance(widget, QPushButton) else None


def _set(button: QPushButton | None, icon: QIcon) -> None:
    if button is None:
        return
    button.setIcon(icon)
    button.setIconSize(_ICON_SIZE)


def _bind_mode(button: QPushButton | None, page) -> None:
    if button is None or getattr(button, "_understanding_icon_bound", False):
        return
    button._understanding_icon_bound = True

    def _refresh(_checked: bool = False, host=page) -> None:
        apply_understanding_dialogue_icons(
            host,
            is_dark=bool(getattr(host, "_understanding_icon_dark", True)),
        )

    button.toggled.connect(_refresh)


def apply_understanding_dialogue_icons(page, *, is_dark: bool) -> None:
    """Icon plus the existing label on the extract-lines toolbar."""
    if page is None:
        return
    from ui.widgets.styles import theme_color_map

    page._understanding_icon_dark = bool(is_dark)
    colors = theme_color_map(bool(is_dark))
    muted = colors["MUTED"]
    headline = colors["HEADLINE"]
    accent = colors["ACCENT"]
    ocr = _button(page, "btn_dialogue_mode_ocr")
    asr = _button(page, "btn_dialogue_mode_asr")
    _set(
        ocr,
        _icon(
            _CAPTIONS,
            color=accent if ocr is not None and ocr.isChecked() else headline,
            disabled=muted,
        ),
    )
    _set(
        asr,
        _icon(
            _MIC,
            color=accent if asr is not None and asr.isChecked() else headline,
            disabled=muted,
        ),
    )
    _bind_mode(ocr, page)
    _bind_mode(asr, page)
    _set(
        _button(page, "btn_extract_asr"),
        _icon(_SCAN, color=colors["INVERSE_TEXT"], disabled=muted),
    )
    _set(
        _button(page, "btn_reload_dialogue_from_library"),
        _icon(_IMPORT, color=headline, disabled=muted),
    )
    _set(
        _button(page, "btn_cluster_speakers"),
        _icon(_PEOPLE, color=accent, disabled=muted),
    )
    _set(
        _button(page, "btn_rename_speakers"),
        _icon(_PENCIL, color=headline, disabled=muted),
    )
    _set(
        _button(page, "btn_reset_speakers"),
        _icon(_RESET, color=colors["DANGER"], disabled=muted),
    )
    _set(
        _button(page, "btn_delete_selected_dialogue"),
        trash_icon(color=colors["DANGER"], disabled=muted),
    )
    _set(
        _button(page, "btn_export_dialogue_json"),
        _icon(_EXPORT, color=headline, disabled=muted),
    )
    _set(_button(page, "btn_stop_asr"), stop_icon(color=colors["DANGER"], disabled=muted))
    on_fill = colors["INVERSE_TEXT"]
    success = colors["SUCCESS"]
    _set(_button(page, "btn_generate_evidence"), spark_icon(color=on_fill, disabled=muted))
    _set(_button(page, "btn_generate_batch"), batch_icon(color=accent, disabled=muted))
    _set(_button(page, "btn_project_tags"), sync_icon(color=success, disabled=muted))
    _set(_button(page, "btn_export_video_json"), _icon(_EXPORT, color=headline, disabled=muted))
    _set(_button(page, "btn_evidence_details"), document_icon(color=headline, disabled=muted))
    _set(_button(page, "btn_stop"), stop_icon(color=colors["DANGER"], disabled=muted))
    _set(_button(page, "btn_wizard_prev"), back_icon(color=headline, disabled=muted))
    _set(_button(page, "btn_wizard_next"), next_icon(color=on_fill, disabled=muted))
    _set(_button(page, "btn_understanding_setup"), sliders_icon(color=headline, disabled=muted))
    _set(_button(page, "btn_open_subtitle_library"), _icon(_CAPTIONS, color=headline, disabled=muted))
    _set(_button(page, "btn_export_recap"), spark_icon(color=on_fill, disabled=muted))
    _set(_button(page, "btn_edit_recap_beats"), _icon(_PENCIL, color=headline, disabled=muted))
    _set(_button(page, "btn_recap_jianying"), _icon(_CAPTIONS, color=success, disabled=muted))
    _set(_button(page, "btn_recap_fcpxml"), _icon(_EXPORT, color=accent, disabled=muted))
