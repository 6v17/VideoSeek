"""Language (LLM) service fields used inside the understanding services dialog."""

from __future__ import annotations

from PySide6.QtWidgets import QWidget

from ui.widgets.understanding_form_common import (
    add_choice,
    add_text_line,
    mount_service_form,
    note_label,
    status_label,
)


class UnderstandingLlmForm(QWidget):
    """Text LLM connection for recap / script jobs."""

    def __init__(self, parent=None):
        super().__init__(parent)
        inner, form = mount_service_form(self)

        self.hint_llm_body = note_label()
        inner.insertWidget(0, self.hint_llm_body)

        self.label_llm_provider_mode, self.input_llm_provider_mode = add_choice(form)
        self.label_llm_provider_preset, self.input_llm_provider_preset = add_choice(form)
        self.label_remote_llm_api_key, self.input_remote_llm_api_key = add_text_line(
            form, placeholder="sk-…", password=True
        )
        self.label_remote_llm_base_url, self.input_remote_llm_base_url = add_text_line(
            form, placeholder="https://…/v1"
        )
        self.label_remote_llm_model, self.input_remote_llm_model = add_text_line(
            form, placeholder="text-model-id"
        )

        self.hint_llm_preset_summary = note_label()
        self.hint_llm_preset_summary.hide()
        inner.addWidget(self.hint_llm_preset_summary)

        self.hint_llm_status = status_label()
        inner.addWidget(self.hint_llm_status)
        inner.addStretch(1)
