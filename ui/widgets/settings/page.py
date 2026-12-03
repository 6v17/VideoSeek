"""Settings page — Phase 3 split from components.py."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, Qt, QTimer
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QSizePolicy,
    QWidget,
)

from src.app.logging_utils import display_home_path
from ui.widgets.layout import COMPONENT_SIZES
from ui.widgets.settings.form import SettingsFormMixin
from ui.widgets.settings.sections import SettingsSectionsMixin
from ui.widgets.settings.build import SettingsBuildMixin

from ui.widgets.settings.controls import (
    ElidedPathEdit as ElidedPathEdit,
    ToggleSwitch,
    _FIELD_WIDTH,
)

from ui.widgets.styles import repolish_widget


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

    def _build_setting_row(self, field):
        row = QWidget()
        row.setObjectName("SettingRow")
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        expanding = field.sizePolicy().horizontalPolicy() == QSizePolicy.Policy.Expanding
        if expanding:
            layout.addWidget(field, 1, Qt.AlignmentFlag.AlignVCenter)
        else:
            layout.addStretch(1)
            layout.addWidget(field, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return row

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

    def set_legacy_migration_action_visible(self, visible: bool) -> None:
        show_action = bool(visible)
        self.btn_migrate_legacy_index.setVisible(show_action)
        self.lbl_legacy_migration_status.setVisible(not show_action)

    def refresh_active_setting_detail(self):
        if self._active_setting_label is not None:
            for label, hint_label, extra_hint_labels in self._setting_detail_bindings:
                if label is self._active_setting_label:
                    self._activate_setting_detail(label, hint_label, extra_hint_labels)
                    return
        if self._setting_detail_bindings:
            label, hint_label, extra_hint_labels = self._setting_detail_bindings[0]
            self._activate_setting_detail(label, hint_label, extra_hint_labels)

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

    def _refresh_sampling_row_label(self, *_args) -> None:
        if self.get_sampling_fps_mode() == "dynamic":
            text = self.sampling_rules_summary.text().strip() or self.get_sampling_fps_rules_text()
        else:
            text = f"{self.input_fps.value():g} FPS"
        self.btn_open_sampling.setText(text)
        self.btn_open_sampling.setToolTip(text)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 — Qt API
        actions = getattr(self, "model_profile_actions", None)
        manage = getattr(self, "btn_manage_model_profile", None)
        if actions is not None and manage is not None and (
            watched is manage or watched is actions or actions.isAncestorOf(watched)
        ):
            kind = event.type()
            if kind in (QEvent.Type.Enter, QEvent.Type.HoverEnter, QEvent.Type.MouseMove):
                self._show_model_profile_actions()
            elif kind in (QEvent.Type.Leave, QEvent.Type.HoverLeave):
                QTimer.singleShot(0, self._hide_model_profile_actions_if_left)
        return super().eventFilter(watched, event)

    def _show_model_profile_actions(self) -> None:
        button = self.btn_manage_model_profile
        strip = self.model_profile_actions
        if not button.isVisible():
            return
        origin = button.mapTo(self, QPoint(0, 0))
        limit = max(button.width(), origin.x() - 6 - self._model_profile_strip_left(button))
        strip.setMinimumWidth(0)
        strip.setMaximumWidth(16777215)
        strip.setFixedWidth(limit)
        strip.relayout()
        width = max(26, min(limit, strip.content_width()))
        if strip.width() != width:
            strip.setFixedWidth(width)
            strip.relayout()
        height = max(strip.minimumHeight(), 26)
        strip.setFixedHeight(height)
        y = origin.y() + max(0, (button.height() - height) // 2)
        strip.move(origin.x() - 6 - strip.width(), y)
        strip.show()
        strip.raise_()

    def _model_profile_strip_left(self, button) -> int:
        host = button.parentWidget()
        while host is not None and host is not self:
            if str(host.objectName() or "") in {"PanelCard", "SubPanelCard", "Card"}:
                return host.mapTo(self, QPoint(8, 0)).x()
            host = host.parentWidget()
        return 8

    def _hide_model_profile_actions_if_left(self) -> None:
        button = self.btn_manage_model_profile
        strip = self.model_profile_actions
        if button.rect().contains(button.mapFromGlobal(QCursor.pos())):
            return
        if strip.rect().contains(strip.mapFromGlobal(QCursor.pos())):
            return
        strip.hide()

