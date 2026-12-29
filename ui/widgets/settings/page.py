"""Settings page — Phase 3 split from components.py."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QGridLayout,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from src.app.logging_utils import display_home_path
from ui.widgets.layout import COMPONENT_SIZES
from ui.widgets.settings.form import SettingsFormMixin
from ui.widgets.settings.sections import SettingsSectionsMixin
from ui.widgets.settings.build import SettingsBuildMixin

from ui.widgets.settings.controls import (
    ElidedPathEdit as ElidedPathEdit,
    SettingsDrillRow,
    ToggleSwitch,
    _FIELD_WIDTH,
)

from ui.widgets.search_action_icons import pencil_icon
from ui.widgets.setting_fields import setting_popup_is_dark
from ui.widgets.styles import repolish_widget, theme_color_map


class SettingsPage(QWidget, SettingsFormMixin, SettingsSectionsMixin, SettingsBuildMixin):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("SettingsPage")
        content_layout, shell_layout = self._init_settings_shell()
        self._init_settings_status_headers()
        self._init_settings_input_widgets()
        self._init_settings_labels_and_hints()
        self._init_settings_control_layout()
        self._init_settings_section_forms()
        self._assemble_settings_page(content_layout, shell_layout)
        self.apply_share_edit_icon()
        self._init_plugin_drills()

    def _init_plugin_drills(self) -> None:
        """Rows plugins registered: on the model card, after the built-in rows."""
        from src.app.plugins import get_registry

        self._plugin_drills = []
        specs = list(get_registry().settings_drills)
        if not specs:
            return
        layout = QVBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        self.section_model_gpu_form.addLayout(layout, 8, 0, 1, 2)
        for spec in specs:
            row = SettingsDrillRow(on_click=lambda row, spec=spec: spec.on_click(row))
            layout.addWidget(row)
            self._plugin_drills.append((spec, row))
        self.apply_plugin_drill_texts(getattr(self, "_current_texts", None) or {})

    def apply_plugin_drill_texts(self, texts) -> None:
        for spec, row in getattr(self, "_plugin_drills", []):
            row.set_label(texts.get(spec.label_key) or spec.label_key)
            row.label.setToolTip(str(texts.get(spec.tooltip_key) or ""))

    def refresh_plugin_drills(self) -> None:
        """Show each plugin row's current value."""
        from src.app.logging_utils import note_swallowed

        for spec, row in getattr(self, "_plugin_drills", []):
            try:
                value = spec.summary_fn()
            except Exception as exc:
                note_swallowed(exc, "ui/widgets/settings/page.py:plugin_drill")
                value = ""
            row.set_value(str(value or ""))

    def _configure_setting_label(self, label):
        label.setFixedWidth(180)
        label.setMinimumHeight(0)
        label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        label.setWordWrap(True)
        label.setProperty("settingLabel", True)

    def _configure_setting_input(self, widget, width, expanding=False):
        del width, expanding
        if isinstance(widget, ToggleSwitch):
            widget.setFixedSize(44, 24)
            widget.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            widget.setProperty("settingField", True)
            return
        widget.setFixedWidth(_FIELD_WIDTH)
        widget.setMinimumHeight(COMPONENT_SIZES["form_field_height"])
        widget.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        widget.setProperty("settingField", True)
        if isinstance(widget, QComboBox):
            widget.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            widget.setMinimumContentsLength(1)
            widget.currentTextChanged.connect(widget.setToolTip)

    def _create_settings_section(self, title_label):
        card, form = SettingsFormMixin._create_settings_section(self, title_label)
        form.setVerticalSpacing(20)
        form.setColumnMinimumWidth(0, 180)
        return card, form

    def _add_setting_row(
        self,
        grid,
        row,
        label,
        field,
        hint_label,
        *extra_hint_labels,
        show_help=True,
        label_vcenter=True,
    ):
        row_container = SettingsFormMixin._add_setting_row(
            self,
            grid,
            row,
            label,
            field,
            hint_label,
            *extra_hint_labels,
            show_help=show_help,
            label_vcenter=label_vcenter,
        )
        row_container.setMinimumHeight(56)
        layout = row_container.layout()
        if isinstance(layout, QGridLayout):
            layout.setColumnMinimumWidth(0, 180)
        return row_container

    def _handle_sampling_mode_changed(self, *_args):
        self._update_sampling_mode_visibility()

    def _handle_frame_neighbor_rerank_enabled_changed(self, *_args):
        self._update_frame_neighbor_rerank_visibility()

    def _update_sampling_mode_visibility(self):
        self.input_fps.hide()
        self.input_sampling_fps_mode.hide()
        self.btn_edit_sampling_rules.hide()
        self.sampling_rules_summary.hide()
        self.hint_fps.setVisible(False)
        self.hint_sampling_fps_mode.setVisible(False)
        self.hint_sampling_fps_rules.setVisible(False)
        self.hint_sampling_fps_preview.setVisible(False)
        self._refresh_sampling_row_label()

    def _handle_image_pixel_probe_mode_changed(self, *_args):
        self._update_image_pixel_probe_mode_visibility()

    def _update_image_pixel_probe_mode_visibility(self):
        is_fixed = str(self.input_image_pixel_rerank_probe_mode.currentData() or "index") == "fixed"
        if hasattr(self, "image_pixel_rerank_time_window_row"):
            self.image_pixel_rerank_time_window_row.setVisible(is_fixed)
        if hasattr(self, "image_pixel_rerank_probe_step_row"):
            self.image_pixel_rerank_probe_step_row.setVisible(is_fixed)

    def _update_frame_neighbor_rerank_visibility(self):
        enabled = bool(self.input_frame_neighbor_rerank_enabled.currentData())
        if hasattr(self, "frame_neighbor_rerank_top_n_row"):
            self.frame_neighbor_rerank_top_n_row.setVisible(enabled)
        if hasattr(self, "frame_neighbor_rerank_window_row"):
            self.frame_neighbor_rerank_window_row.setVisible(enabled)

    def get_sampling_fps_mode(self):
        return str(self.input_sampling_fps_mode.currentData() or "fixed")

    def set_sampling_fps_mode(self, mode):
        normalized_mode = str(mode or "fixed")
        index = self.input_sampling_fps_mode.findData(normalized_mode)
        self.input_sampling_fps_mode.setCurrentIndex(0 if index < 0 else index)
        self._update_sampling_mode_visibility()

    def set_sampling_fps_rules_text(self, rules_text):
        self.input_sampling_fps_rules.setText(str(rules_text or "").strip())
        self.refresh_sampling_rules_summary()

    def get_sampling_fps_rules_text(self):
        return self.input_sampling_fps_rules.text().strip()

    def set_sampling_rules_error_state(self, has_error):
        self.sampling_rules_summary.setProperty("state", "error" if has_error else "neutral")
        repolish_widget(self.sampling_rules_summary)

    def refresh_sampling_rules_summary(self):
        normalized = self.get_sampling_fps_rules_text()
        if not normalized:
            self.sampling_rules_summary.setText("")
            self.sampling_rules_summary.setToolTip("")
            self._refresh_sampling_row_label()
            return
        parts = []
        for chunk in normalized.split(";"):
            item = chunk.strip()
            if item:
                parts.append(item)
        summary = " | ".join(parts[:3]) + (" ..." if len(parts) > 3 else "")
        self.sampling_rules_summary.setText(summary)
        self.sampling_rules_summary.setToolTip(summary)
        self._refresh_sampling_row_label()

    def refresh_active_setting_detail(self):
        self._sync_setting_hint_tooltips()

    def set_runtime_status_texts(self, backend_text, ffmpeg_text, data_text=""):
        self.runtime_status_backend.setText(backend_text or "")
        shown_ffmpeg = display_home_path(ffmpeg_text or "")
        self.runtime_status_ffmpeg.setText(shown_ffmpeg)
        self.runtime_status_ffmpeg.setToolTip(ffmpeg_text or "")
        self.runtime_status_data.setText(data_text or "")

    def set_search_telemetry_panel(self, body_text, *, file_path="", updated_at=""):
        self.search_telemetry_body.setText(body_text or "")
        if file_path:
            suffix = f" ({updated_at})" if updated_at else ""
            self.search_telemetry_file.setText(f"{file_path}{suffix}")
        else:
            self.search_telemetry_file.setText("")

    def _set_search_telemetry_expanded(self, expanded: bool) -> None:
        self._search_telemetry_expanded = bool(expanded)
        self.search_telemetry_body_widget.setVisible(self._search_telemetry_expanded)
        self.btn_refresh_search_telemetry.setVisible(self._search_telemetry_expanded)
        self.btn_search_telemetry_collapse.setArrowType(
            Qt.ArrowType.DownArrow if self._search_telemetry_expanded else Qt.ArrowType.RightArrow
        )

    def _toggle_search_telemetry_panel(self) -> None:
        self._set_search_telemetry_expanded(not self._search_telemetry_expanded)

    def _make_settings_dialog(self, object_name: str) -> QDialog:
        dialog = QDialog(self)
        dialog.setObjectName(object_name)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        dialog.hide()
        dialog.setMinimumWidth(280)
        return dialog

    def _show_anchored_dialog(self, dialog: QDialog, anchor: QWidget) -> None:
        dialog.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, False)
        dialog.adjustSize()
        if anchor is not None and anchor.isVisible():
            origin = anchor.mapToGlobal(anchor.rect().bottomRight())
            dialog.move(max(0, origin.x() - dialog.width()), origin.y() + 6)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def _refresh_drill_summaries(self, *_args) -> None:
        if not hasattr(self, "drill_chunk"):
            return
        texts = getattr(self, "_current_texts", None) or {}
        self.drill_chunk.set_value(self._chunk_policy_value_text(texts))

    def _chunk_policy_value_text(self, texts) -> str:
        from src.core.chunk_policy import CHUNK_POLICY_PRESETS

        threshold = float(self.input_similarity_threshold.value())
        size = int(self.input_min_chunk_size.value())
        duration = float(self.input_min_chunk_duration.value())
        labels = (
            ("balanced", "setting_chunk_policy_balanced"),
            ("sensitive", "setting_chunk_policy_sensitive"),
            ("stable", "setting_chunk_policy_stable"),
        )
        for policy_id, key in labels:
            preset = CHUNK_POLICY_PRESETS[policy_id]
            if (
                abs(threshold - float(preset["similarity_threshold"])) <= 1e-6
                and size == int(preset["min_chunk_size"])
                and abs(duration - float(preset["min_chunk_duration"])) <= 1e-6
            ):
                return str(texts.get(key) or policy_id)
        return str(texts.get("setting_chunk_policy_custom") or "自定义")

    def _refresh_sampling_row_label(self, *_args) -> None:
        if self.get_sampling_fps_mode() == "dynamic":
            text = self.sampling_rules_summary.text().strip() or self.get_sampling_fps_rules_text()
        else:
            text = f"{self.input_fps.value():g} FPS"
        self.btn_open_sampling.setText(text)
        self.btn_open_sampling.setToolTip(text)

    def apply_share_edit_icon(self, *, is_dark: bool | None = None) -> None:
        button = getattr(self, "btn_edit_team_client_url", None)
        if button is None:
            return
        if is_dark is None:
            is_dark = setting_popup_is_dark(self)
        colors = theme_color_map(bool(is_dark))
        side = int(COMPONENT_SIZES["text_button_height"])
        button.setFixedSize(side, side)
        button.setIcon(pencil_icon(color=str(colors["ACCENT"]), disabled=str(colors["MUTED"])))
        button.setIconSize(QSize(16, 16))
        from ui.widgets.settings_action_icons import apply_settings_action_icons

        apply_settings_action_icons(self, is_dark=bool(is_dark))

    def set_share_mode_actions(self, mode: str) -> None:
        mode = str(mode or "off")
        self.share_agent_panel.setVisible(mode == "agent")
        self.share_server_panel.setVisible(mode == "server")
        self.share_client_panel.setVisible(mode == "client")
        self.input_team_bundle.set_disclosure_visible(mode != "off")
        self.settings_columns.fit_labels()

    def _toggle_share_mode_actions(self) -> None:
        self._set_share_mode_actions_expanded(not self.share_mode_actions.isVisible())

    def _show_share_mode_actions(self) -> None:
        self._set_share_mode_actions_expanded(True)

    def _hide_share_mode_actions(self) -> None:
        self._set_share_mode_actions_expanded(False)

    def _set_share_mode_actions_expanded(self, expanded: bool) -> None:
        self.input_team_bundle.set_expanded(expanded)

    def _toggle_model_profile_actions(self) -> None:
        self._set_model_profile_actions_expanded(not self.model_profile_actions.isVisible())

    def _show_model_profile_actions(self) -> None:
        self._set_model_profile_actions_expanded(True)

    def _hide_model_profile_actions(self) -> None:
        self._set_model_profile_actions_expanded(False)

    def _set_model_profile_actions_expanded(self, expanded: bool) -> None:
        self.input_active_model_profile_bundle.set_expanded(expanded)

