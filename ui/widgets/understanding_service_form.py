"""Vision (VLM) service fields used inside the understanding services dialog."""

from __future__ import annotations

from PySide6.QtWidgets import QLabel, QWidget

from ui.widgets.no_wheel import NoWheelSpinBox
from ui.widgets.understanding_form_common import (
    add_choice,
    add_text_line,
    configure_number_field,
    field_label,
    mount_service_form,
    note_label,
    status_label,
)


class UnderstandingServiceForm(QWidget):
    """Caption / VLM connection fields for the model-services dialog."""

    def __init__(self, parent=None):
        super().__init__(parent)
        inner, form = mount_service_form(self)

        self.hint_vlm_body = note_label()
        inner.insertWidget(0, self.hint_vlm_body)

        self.label_vlm_section = QLabel()
        self.label_vlm_section.setObjectName("CardHint")
        self.label_vlm_section.hide()

        self.label_vlm_provider_mode, self.input_vlm_provider_mode = add_choice(form)
        self.label_vlm_provider_preset, self.input_vlm_provider_preset = add_choice(form)

        self.hint_vlm_preset_summary = note_label()
        self.hint_vlm_preset_summary.hide()
        form.addRow(self.hint_vlm_preset_summary)

        self.label_remote_vlm_api_key, self.input_remote_vlm_api_key = add_text_line(
            form, placeholder="sk-…", password=True
        )
        self.label_remote_vlm_base_url, self.input_remote_vlm_base_url = add_text_line(
            form, placeholder="https://…/v1"
        )
        self.label_remote_vlm_model, self.input_remote_vlm_model = add_text_line(
            form, placeholder="vision-model-id"
        )

        self.label_caption_concurrency = field_label()
        self.input_caption_concurrency = NoWheelSpinBox()
        self.input_caption_concurrency.setObjectName("SearchModeSelect")
        self.input_caption_concurrency.setMinimum(1)
        self.input_caption_concurrency.setMaximum(4)
        configure_number_field(self.input_caption_concurrency)
        form.addRow(self.label_caption_concurrency, self.input_caption_concurrency)

        self.hint_understanding_status = status_label()
        inner.addWidget(self.hint_understanding_status)
        inner.addStretch(1)
