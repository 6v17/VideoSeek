"""Shared helpers for understanding VLM / LLM / ASR service forms."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFormLayout,
    QFrame,
    QLabel,
    QLineEdit,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ui.widgets.components import NoWheelComboBox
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


def note_label() -> QLabel:
    label = QLabel()
    label.setObjectName("CardHint")
    label.setProperty("role", "note")
    label.setWordWrap(True)
    return label


def status_label() -> QLabel:
    label = QLabel()
    label.setObjectName("StatusHint")
    label.setWordWrap(True)
    label.setProperty("state", "neutral")
    return label


def mount_service_form(host: QWidget) -> tuple[QVBoxLayout, QFormLayout]:
    """Scroll and form shared by the VLM, LLM, and ASR service pages."""
    root = QVBoxLayout(host)
    root.setContentsMargins(0, 0, 0, 0)
    root.setSpacing(10)

    scroll = QScrollArea()
    scroll.setObjectName("DialogScroll")
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

    inner = QWidget()
    inner_layout = QVBoxLayout(inner)
    inner_layout.setContentsMargins(0, 0, 4, 0)
    inner_layout.setSpacing(10)

    form_host = QWidget()
    config_form = QFormLayout(form_host)
    config_form.setContentsMargins(0, 0, 0, 0)
    config_form.setHorizontalSpacing(12)
    config_form.setVerticalSpacing(10)
    config_form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    config_form.setFormAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
    config_form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
    config_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.DontWrapRows)
    inner_layout.addWidget(form_host)

    scroll.setWidget(inner)
    root.addWidget(scroll, 1)
    return inner_layout, config_form


def add_choice(form: QFormLayout) -> tuple[QLabel, NoWheelComboBox]:
    label = field_label()
    combo = NoWheelComboBox()
    combo.setObjectName("SearchModeSelect")
    configure_choice_field(combo)
    form.addRow(label, combo)
    return label, combo


def add_text_line(form: QFormLayout, *, placeholder: str = "", password: bool = False) -> tuple[QLabel, QLineEdit]:
    label = field_label()
    edit = QLineEdit()
    edit.setObjectName("SearchInput")
    if password:
        edit.setEchoMode(QLineEdit.EchoMode.Password)
    if placeholder:
        edit.setPlaceholderText(placeholder)
    configure_expanding_line(edit)
    form.addRow(label, edit)
    return label, edit


def set_status_hint(label: QLabel | None, text: str, *, state: str = "neutral") -> None:
    if label is None:
        return
    label.setText(str(text or ""))
    label.setVisible(bool(str(text or "").strip()))
    label.setProperty("state", str(state or "neutral"))
    repolish_widget(label)
