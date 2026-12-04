"""Shared helpers for understanding VLM / LLM / ASR service forms."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QLineEdit, QSizePolicy

from ui.widgets.layout import COMPONENT_SIZES
from ui.widgets.styles import repolish_widget


def field_label(text: str = "") -> QLabel:
    label = QLabel(text)
    label.setObjectName("CardHint")
    label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    label.setFixedWidth(COMPONENT_SIZES.get("understanding_form_label_width", 96))
    return label


def mark_form_field(widget) -> None:
    """Use the shared form-field height. Search-toolbar controls do not call this."""
    widget.setProperty("formField", True)
    widget.setMinimumHeight(int(COMPONENT_SIZES["form_field_height"]))
    repolish_widget(widget)


def configure_choice_field(widget) -> None:
    """One width for provider / preset combos on the understanding forms."""
    width = int(COMPONENT_SIZES["field_width_md"])
    widget.setMinimumWidth(width)
    widget.setMaximumWidth(width)
    widget.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    mark_form_field(widget)


def configure_number_field(widget) -> None:
    """One width for small numeric fields, shared with settings."""
    width = int(COMPONENT_SIZES["settings_input_width"])
    widget.setMinimumWidth(width)
    widget.setMaximumWidth(width)
    widget.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    mark_form_field(widget)


def configure_expanding_line(field: QLineEdit, *, min_width: int | None = None) -> None:
    """Let URL / key / model fields grow with the dialog instead of a fixed narrow box."""
    if min_width is None:
        min_width = int(COMPONENT_SIZES["field_width_md"])
    field.setMinimumWidth(int(min_width))
    field.setMaximumWidth(16777215)
    field.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    mark_form_field(field)


def set_status_hint(label: QLabel | None, text: str, *, state: str = "neutral") -> None:
    if label is None:
        return
    label.setText(str(text or ""))
    label.setVisible(bool(str(text or "").strip()))
    label.setProperty("state", str(state or "neutral"))
    repolish_widget(label)
