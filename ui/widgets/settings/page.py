"""Settings page — Phase 3 split from components.py."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ui.widgets.components import (
    ClickableLabel,
    NoWheelComboBox,
    NoWheelDoubleSpinBox,
    NoWheelSpinBox,
    SettingDetailPopup,
    fallback_text as _fallback_text,
)
from ui.widgets.button_roles import set_button_role
from ui.widgets.layout import COMPONENT_SIZES
from ui.widgets.scaffold import PageScaffold, VSCard
from ui.widgets.settings.form import SettingsFormMixin
from ui.widgets.styles import repolish_widget, theme_color_map


class _SettingsStatusLabel(QLabel):
    """One line beside Save. Long messages elide; the tooltip keeps the full text."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("SettingsActionStatus")
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setWordWrap(False)
        self.setMinimumWidth(0)
        self._full = ""
        self.hide()

    def _line_height(self) -> int:
        # Match the save button. A fixed 22px clips the glyphs once the font scales up.
        return max(self.fontMetrics().height() + 4, int(COMPONENT_SIZES["text_button_height"]))

    def sizeHint(self) -> QSize:  # noqa: N802 — Qt API
        return QSize(160, self._line_height())

    def minimumSizeHint(self) -> QSize:  # noqa: N802 — Qt API
        return QSize(0, self._line_height())

    def changeEvent(self, event) -> None:  # noqa: N802 — Qt API
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self.updateGeometry()
            self._elide()

    def setText(self, text: str) -> None:  # noqa: N802 — Qt API
        self._full = str(text or "")
        self.setToolTip(self._full)
        self.setVisible(bool(self._full))
        self.updateGeometry()
        self._elide()

    def text(self) -> str:  # noqa: N802 — Qt API
        return self._full

    def resizeEvent(self, event) -> None:  # noqa: N802 — Qt API
        super().resizeEvent(event)
        self._elide()

    def _elide(self) -> None:
        width = max(0, int(self.width()) - 8)
        if width <= 1:
            super().setText(self._full)
            return
        shown = self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideRight, width)
        super().setText(shown)


class ElidedPathEdit(QLineEdit):
    """Show a long path with a middle ellipsis. ``text()`` stays the full path."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._full = ""
        self._applying = False
        self.textChanged.connect(self._remember_edit)

    def setText(self, text: str) -> None:  # noqa: N802
        new = "" if text is None else str(text)
        changed = new != self._full
        self._full = new
        self.setToolTip(self._full)
        self._applying = True
        self.blockSignals(True)
        if self.hasFocus():
            super().setText(self._full)
        else:
            self._paint_elided()
        self.blockSignals(False)
        self._applying = False
        if changed:
            self.textChanged.emit(self._full)

    def text(self) -> str:  # noqa: N802
        if self.hasFocus():
            return super().text()
        return self._full

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if not self.hasFocus():
            self._paint_elided()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if not self.hasFocus():
            self._paint_elided()

    def focusInEvent(self, event) -> None:  # noqa: N802
        self._applying = True
        self.blockSignals(True)
        super().setText(self._full)
        self.blockSignals(False)
        self._applying = False
        super().focusInEvent(event)

    def focusOutEvent(self, event) -> None:  # noqa: N802
        self._full = super().text()
        self.setToolTip(self._full)
        super().focusOutEvent(event)
        self._paint_elided()

    def _remember_edit(self, value: str) -> None:
        if self._applying or not self.hasFocus():
            return
        self._full = value
        self.setToolTip(self._full)

    def _paint_elided(self) -> None:
        width = max(48, self.contentsRect().width() - 8)
        shown = self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideMiddle, width)
        if super().text() == shown:
            return
        self._applying = True
        self.blockSignals(True)
        super().setText(shown)
        self.blockSignals(False)
        self._applying = False


class _ViewportWidthScrollArea(QScrollArea):
    """Vertical-only scroll: pin content width to the viewport.

    Otherwise a tall settings form's horizontal sizeHint can exceed the viewport;
    with the horizontal bar disabled, right-edge controls (Diagnostics / Refresh)
    get clipped even when a right margin is present.
    """

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._pin_content_width()

    def showEvent(self, event):
        super().showEvent(event)
        self._pin_content_width()

    def _pin_content_width(self) -> None:
        content = self.widget()
        if content is None:
            return
        width = int(self.viewport().width())
        if width <= 0:
            return
        if content.minimumWidth() != 0:
            content.setMinimumWidth(0)
        if content.width() != width:
            content.setFixedWidth(width)


# One width for every text box and dropdown. Long option text stays inside the box.
_FIELD_WIDTH = 200


class _SettingsColumns(QWidget):
    """Two card columns on a wide settings page; one column when the page is narrow."""

    _SPLIT_AT = 880

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("SettingsColumns")
        self._left_cards: list[QWidget] = []
        self._right_cards: list[QWidget] = []
        self._order: list[QWidget] = []
        self._wide = True
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(int(COMPONENT_SIZES["card_gap"]))
        self.left_column = QWidget()
        self.right_column = QWidget()
        self.left_column.setObjectName("SettingsColumn")
        self.right_column.setObjectName("SettingsColumn")
        self._left_layout = QVBoxLayout(self.left_column)
        self._right_layout = QVBoxLayout(self.right_column)
        for layout in (self._left_layout, self._right_layout):
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(int(COMPONENT_SIZES["card_gap"]))
            layout.addStretch(1)
        root.addWidget(self.left_column, 1)
        root.addWidget(self.right_column, 1)

    def set_columns(self, left: list[QWidget], right: list[QWidget], order: list[QWidget]) -> None:
        self._left_cards = list(left)
        self._right_cards = list(right)
        self._order = list(order)
        self._apply(self._wide)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        wide = self.width() >= self._SPLIT_AT
        if wide != self._wide:
            self._wide = wide
            self._apply(wide)

    def _apply(self, wide: bool) -> None:
        self._take_cards()
        if wide:
            self.right_column.show()
            self._place(self._left_layout, self._left_cards)
            self._place(self._right_layout, self._right_cards)
            return
        self.right_column.hide()
        self._place(self._left_layout, self._order)

    def _take_cards(self) -> None:
        for layout in (self._left_layout, self._right_layout):
            while layout.count() > 1:
                item = layout.takeAt(0)
                widget = item.widget() if item is not None else None
                if widget is not None:
                    widget.setParent(self)

    def _place(self, layout: QVBoxLayout, cards: list[QWidget]) -> None:
        for card in cards:
            layout.insertWidget(layout.count() - 1, card)


def _compact_action_button(button: QPushButton) -> None:
    """Keep a settings action at its text width instead of stretching with the row."""
    button.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    button.setMinimumHeight(COMPONENT_SIZES["text_button_height"])


class ToggleSwitch(QCheckBox):
    """On/off switch that still speaks the combo API the settings form already uses."""

    currentIndexChanged = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("ToggleSwitch")
        self.setText("")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(44, 24)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._items: list[tuple[str, object]] = []
        self._index = -1
        self.toggled.connect(self._on_toggled)

    def addItem(self, text: str, userData=None) -> None:  # noqa: N802 — combo API
        self._items.append((str(text or ""), userData))

    def clear(self) -> None:  # noqa: N802 — combo API
        self._items.clear()
        self._index = -1

    def count(self) -> int:
        return len(self._items)

    def findData(self, data) -> int:  # noqa: N802 — combo API
        for index, (_text, item) in enumerate(self._items):
            if type(item) is bool or type(data) is bool:
                if type(item) is bool and type(data) is bool and item is data:
                    return index
                continue
            if item == data:
                return index
        return -1

    def currentIndex(self) -> int:  # noqa: N802 — combo API
        return self._index

    def currentData(self):  # noqa: N802 — combo API
        if 0 <= self._index < len(self._items):
            return self._items[self._index][1]
        return None

    def setCurrentIndex(self, index: int) -> None:  # noqa: N802 — combo API
        index = int(index)
        if not 0 <= index < len(self._items):
            return
        changed = index != self._index
        self._index = index
        checked = bool(self._items[index][1])
        if self.isChecked() != checked:
            blocked = self.signalsBlocked()
            self.blockSignals(True)
            self.setChecked(checked)
            self.blockSignals(blocked)
        self.update()
        if changed and not self.signalsBlocked():
            self.currentIndexChanged.emit(self._index)

    def _on_toggled(self, checked: bool) -> None:
        target = -1
        for index, (_text, data) in enumerate(self._items):
            if type(data) is bool and data is bool(checked):
                target = index
                break
        if target < 0 or target == self._index:
            self.update()
            return
        self._index = target
        self.currentIndexChanged.emit(target)

    def paintEvent(self, event) -> None:  # noqa: N802
        del event
        dark = True
        app = QApplication.instance()
        if app is not None and app.property("videoseek_is_dark") is not None:
            dark = bool(app.property("videoseek_is_dark"))
        else:
            window = self.window()
            if window is not None and hasattr(window, "is_dark_mode"):
                dark = bool(window.is_dark_mode)
        colors = theme_color_map(dark)
        track = QColor(str(colors["ACCENT"] if self.isChecked() else colors["LINE_STRONG"]))
        knob = QColor(str(colors["INVERSE_TEXT"]))
        if not self.isEnabled():
            track = QColor(str(colors["MUTED"]))
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        bounds = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        painter.setBrush(track)
        painter.drawRoundedRect(bounds, bounds.height() / 2, bounds.height() / 2)
        diameter = bounds.height() - 4
        x = bounds.right() - diameter - 2 if self.isChecked() else bounds.left() + 2
        painter.setBrush(knob)
        painter.drawEllipse(QRectF(x, bounds.top() + 2, diameter, diameter))
        painter.end()


class SettingsPage(QWidget, SettingsFormMixin):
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

    def _init_settings_shell(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.scaffold = PageScaffold()
        root.addWidget(self.scaffold)
        self.header = self.scaffold.header
        self.scaffold.hide_title_card()
        shell_layout = self.scaffold.content_layout

        self.scroll = _ViewportWidthScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        shell_layout.addWidget(self.scroll, 1)

        self.scroll_content = QWidget()
        self.scroll_content.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        self.scroll.setWidget(self.scroll_content)
        content_layout = QVBoxLayout(self.scroll_content)
        # Small gutter between card edge and the always-on scrollbar track.
        content_layout.setContentsMargins(0, 0, 10, 0)
        content_layout.setSpacing(int(COMPONENT_SIZES["card_gap"]))
        return content_layout, shell_layout

    def _init_settings_status_headers(self):
        self.general_title = QLabel()
        self.general_title.setObjectName("CardTitle")

        self.runtime_status_title = QLabel()
        self.runtime_status_title.setObjectName("CardTitle")
        self.runtime_status_header = QWidget()
        runtime_status_header_layout = QHBoxLayout(self.runtime_status_header)
        self.runtime_status_header.setObjectName("SettingsSectionHeader")
        self.runtime_status_header.setProperty("sectionRole", "lead")
        runtime_status_header_layout.setContentsMargins(16, 10, 16, 10)
        runtime_status_header_layout.setSpacing(8)
        self.runtime_status_backend = QLabel()
        self.runtime_status_backend.setObjectName("StatusHint")
        self.runtime_status_backend.setWordWrap(True)
        self.runtime_status_backend.setTextFormat(Qt.RichText)
        self.runtime_status_backend.setTextInteractionFlags(Qt.TextBrowserInteraction)
        self.runtime_status_backend.setOpenExternalLinks(True)
        self.btn_show_runtime_diagnostics = QPushButton()
        self.btn_show_runtime_diagnostics.setObjectName("AccentGhostButton")
        self.btn_show_runtime_diagnostics.setMinimumHeight(COMPONENT_SIZES["text_button_height"])
        self.btn_show_runtime_diagnostics.setSizePolicy(
            QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed
        )
        self.btn_export_logs = QPushButton()
        self.btn_export_logs.setObjectName("AccentGhostButton")
        self.btn_export_logs.setMinimumHeight(COMPONENT_SIZES["text_button_height"])
        self.btn_export_logs.setSizePolicy(
            QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed
        )
        self.runtime_status_ffmpeg = QLabel()
        self.runtime_status_ffmpeg.setObjectName("StatusHint")
        self.runtime_status_ffmpeg.setWordWrap(True)
        self.runtime_status_data = QLabel()
        self.runtime_status_data.setObjectName("StatusHint")
        self.runtime_status_data.setWordWrap(True)
        self.runtime_status_title.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred
        )
        runtime_status_header_layout.addWidget(self.runtime_status_title, 1)
        runtime_status_header_layout.addWidget(self.btn_show_runtime_diagnostics, 0)
        runtime_status_header_layout.addWidget(self.btn_export_logs, 0)

        self.search_telemetry_title = QLabel()
        self.search_telemetry_title.setObjectName("CardTitle")
        self.btn_search_telemetry_collapse = QToolButton()
        self.btn_search_telemetry_collapse.setObjectName("VideoScopeCollapseBtn")
        self.btn_search_telemetry_collapse.setAutoRaise(True)
        self.btn_search_telemetry_collapse.setCursor(Qt.CursorShape.PointingHandCursor)
        self.search_telemetry_header = QWidget(self)
        search_telemetry_header_layout = QHBoxLayout(self.search_telemetry_header)
        self.search_telemetry_header.setObjectName("SettingsSectionHeader")
        self.search_telemetry_header.setProperty("sectionRole", "lead")
        search_telemetry_header_layout.setContentsMargins(16, 10, 16, 10)
        search_telemetry_header_layout.setSpacing(8)
        self.btn_refresh_search_telemetry = QPushButton(self)
        self.btn_refresh_search_telemetry.setObjectName("AccentGhostButton")
        self.btn_refresh_search_telemetry.setMinimumHeight(COMPONENT_SIZES["text_button_height"])
        self.btn_refresh_search_telemetry.setSizePolicy(
            QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed
        )
        self.search_telemetry_body = QLabel()
        self.search_telemetry_body.setObjectName("StatusHint")
        self.search_telemetry_body.setWordWrap(True)
        self.search_telemetry_body.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.search_telemetry_file = QLabel()
        self.search_telemetry_file.setObjectName("StatusHint")
        self.search_telemetry_file.setWordWrap(True)
        self.search_telemetry_file.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.search_telemetry_body_widget = QWidget(self)
        search_telemetry_body_layout = QVBoxLayout(self.search_telemetry_body_widget)
        search_telemetry_body_layout.setContentsMargins(16, 10, 16, 14)
        search_telemetry_body_layout.setSpacing(8)
        search_telemetry_body_layout.addWidget(self.search_telemetry_body)
        search_telemetry_body_layout.addWidget(self.search_telemetry_file)
        self.search_telemetry_title.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred
        )
        search_telemetry_header_layout.addWidget(self.btn_search_telemetry_collapse, 0)
        search_telemetry_header_layout.addWidget(self.search_telemetry_title, 1)
        search_telemetry_header_layout.addWidget(self.btn_refresh_search_telemetry, 0)
        self.btn_search_telemetry_collapse.clicked.connect(self._toggle_search_telemetry_panel)
        self._search_telemetry_expanded = True
        self.search_telemetry_body_widget.hide()
        self.btn_refresh_search_telemetry.hide()

    def _init_settings_input_widgets(self):
        self.input_fps = NoWheelDoubleSpinBox()
        self.input_fps.setRange(0.01, 24.0)
        self.input_fps.setDecimals(2)
        self.input_fps.setSingleStep(0.1)
        self.input_sampling_fps_mode = NoWheelComboBox()
        self.input_sampling_fps_rules = QLineEdit(self)
        self.input_lance_ann_enabled = ToggleSwitch()
        self.input_frame_neighbor_rerank_enabled = ToggleSwitch()
        self.input_frame_neighbor_rerank_top_n = NoWheelSpinBox()
        self.input_frame_neighbor_rerank_top_n.setRange(1, 100)
        self.input_frame_neighbor_rerank_window = NoWheelSpinBox()
        self.input_frame_neighbor_rerank_window.setRange(1, 12)
        self.input_image_pixel_rerank_top_n = NoWheelSpinBox()
        self.input_image_pixel_rerank_top_n.setRange(1, 100)
        self.input_image_pixel_rerank_probe_mode = NoWheelComboBox()
        self.input_image_pixel_rerank_time_window_sec = NoWheelDoubleSpinBox()
        self.input_image_pixel_rerank_time_window_sec.setRange(0.5, 10.0)
        self.input_image_pixel_rerank_time_window_sec.setSingleStep(0.5)
        self.input_image_pixel_rerank_time_window_sec.setDecimals(1)
        self.input_image_pixel_rerank_probe_step_sec = NoWheelDoubleSpinBox()
        self.input_image_pixel_rerank_probe_step_sec.setRange(0.25, 0.5)
        self.input_image_pixel_rerank_probe_step_sec.setSingleStep(0.05)
        self.input_image_pixel_rerank_probe_step_sec.setDecimals(2)
        self.input_image_search_fetch_multiplier = NoWheelSpinBox()
        self.input_image_search_fetch_multiplier.setRange(1, 8)
        self.input_preview_seconds = NoWheelSpinBox()
        self.input_preview_seconds.setRange(2, 20)
        self.input_thumb_width = NoWheelSpinBox()
        self.input_thumb_width.setRange(80, 480)
        self.input_thumb_height = NoWheelSpinBox()
        self.input_thumb_height.setRange(45, 320)
        self.input_embedding_batch_size = NoWheelSpinBox()
        self.input_embedding_batch_size.setRange(1, 64)
        self.input_indexing_video_workers = NoWheelSpinBox()
        self.input_indexing_video_workers.setRange(1, 2)
        self.input_chunk_policy = NoWheelComboBox()
        self.input_similarity_threshold = NoWheelDoubleSpinBox()
        self.input_similarity_threshold.setRange(0.1, 1.0)
        self.input_similarity_threshold.setSingleStep(0.01)
        self.input_similarity_threshold.setDecimals(2)
        self.input_min_chunk_size = NoWheelSpinBox()
        self.input_min_chunk_size.setRange(1, 50)
        self.input_min_chunk_duration = NoWheelDoubleSpinBox()
        self.input_min_chunk_duration.setRange(0.0, 30.0)
        self.input_min_chunk_duration.setSingleStep(0.5)
        self.input_min_chunk_duration.setDecimals(1)
        self.input_prefer_gpu = NoWheelComboBox()
        self.input_inference_ep = NoWheelComboBox()
        self.input_experimental_hw_decode = ToggleSwitch()
        self.input_gpu_probe_unknown_keep_gpu = ToggleSwitch()
        self.input_auto_cleanup_missing_files = ToggleSwitch()
        self.input_close_window_action = NoWheelComboBox()
        # Hidden legacy toggle: kept in sync from the unified share-mode combo.
        self.input_agent_api_enabled = ToggleSwitch(self)
        self.input_agent_api_enabled.hide()
        self.lbl_agent_api_status = QLabel(self)
        self.lbl_agent_api_status.hide()
        self.btn_copy_agent_api_url = QPushButton()
        self.btn_copy_agent_api_url.setObjectName("AccentGhostButton")
        self.btn_copy_agent_api_url.setMinimumHeight(COMPONENT_SIZES["text_button_height"])
        self.btn_copy_agent_starter = QPushButton()
        self.btn_copy_agent_starter.setObjectName("SuccessGhostButton")
        self.btn_copy_agent_starter.setMinimumHeight(COMPONENT_SIZES["text_button_height"])
        self.btn_copy_mcp_config = QPushButton()
        self.btn_copy_mcp_config.setObjectName("AccentGhostButton")
        self.btn_copy_mcp_config.setMinimumHeight(COMPONENT_SIZES["text_button_height"])
        self.input_agent_api_bundle = QWidget(self)
        self.input_agent_api_bundle.hide()
        self.input_team_mode = NoWheelComboBox()
        self.input_team_server_url = QLineEdit()
        self.input_team_server_url.setPlaceholderText("http://192.168.1.10:8765")
        # URL is collected via dialog when choosing 用户机; keep the field as hidden storage.
        self.input_team_server_url.hide()
        self.lbl_team_status = QLabel()
        self.lbl_team_status.setObjectName("StatusHint")
        self.lbl_team_status.setWordWrap(True)
        # Status text used to sit under the combo; keep the label for code paths but hide it.
        self.lbl_team_status.hide()
        # Mode-specific chrome (shown after the combo based on selection).
        self.share_agent_panel = QWidget()
        agent_panel_layout = QHBoxLayout(self.share_agent_panel)
        agent_panel_layout.setContentsMargins(0, 0, 0, 0)
        agent_panel_layout.setSpacing(6)
        agent_panel_layout.addWidget(self.btn_copy_agent_api_url, 0)
        agent_panel_layout.addWidget(self.btn_copy_agent_starter, 0)
        agent_panel_layout.addWidget(self.btn_copy_mcp_config, 0)
        self.share_server_panel = QWidget()
        server_panel_layout = QHBoxLayout(self.share_server_panel)
        server_panel_layout.setContentsMargins(0, 0, 0, 0)
        server_panel_layout.setSpacing(6)
        self.input_team_share_url = QLineEdit()
        self.input_team_share_url.setReadOnly(True)
        self.input_team_share_url.setPlaceholderText("http://192.168.1.5:8765")
        self.input_team_share_url.setFixedWidth(_FIELD_WIDTH)
        self.input_team_share_url.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.input_team_share_url.textChanged.connect(self.input_team_share_url.setToolTip)
        self.btn_copy_team_share_url = QPushButton()
        self.btn_copy_team_share_url.setObjectName("AccentGhostButton")
        self.btn_copy_team_share_url.setMinimumHeight(COMPONENT_SIZES["text_button_height"])
        server_panel_layout.addStretch(1)
        server_panel_layout.addWidget(self.btn_copy_team_share_url, 0)
        server_panel_layout.addWidget(self.input_team_share_url, 0)
        self.share_client_panel = QWidget()
        client_panel_layout = QHBoxLayout(self.share_client_panel)
        client_panel_layout.setContentsMargins(0, 0, 0, 0)
        client_panel_layout.setSpacing(6)
        self.lbl_team_client_url = QLabel()
        self.lbl_team_client_url.setObjectName("StatusHint")
        self.lbl_team_client_url.setWordWrap(False)
        self.lbl_team_client_url.setMinimumWidth(120)
        self.btn_edit_team_client_url = QPushButton()
        self.btn_edit_team_client_url.setObjectName("AccentGhostButton")
        self.btn_edit_team_client_url.setMinimumHeight(COMPONENT_SIZES["text_button_height"])
        client_panel_layout.addWidget(self.lbl_team_client_url, 1)
        client_panel_layout.addWidget(self.btn_edit_team_client_url, 0)
        self.input_team_bundle = QWidget()
        team_bundle_layout = QVBoxLayout(self.input_team_bundle)
        team_bundle_layout.setContentsMargins(0, 0, 0, 0)
        team_bundle_layout.setSpacing(6)
        team_bundle_layout.addWidget(self.input_team_server_url, 0)
        self.share_mode_row = QWidget()
        share_mode_row_layout = QHBoxLayout(self.share_mode_row)
        share_mode_row_layout.setContentsMargins(0, 0, 0, 0)
        share_mode_row_layout.setSpacing(8)
        share_mode_row_layout.addStretch(1)
        share_mode_row_layout.addWidget(self.share_agent_panel, 0)
        share_mode_row_layout.addWidget(self.share_client_panel, 0)
        share_mode_row_layout.addWidget(self.input_team_mode, 0)
        team_bundle_layout.addWidget(self.share_mode_row, 0)
        self.mobile_bridge_row = QWidget()
        mobile_bridge_layout = QHBoxLayout(self.mobile_bridge_row)
        mobile_bridge_layout.setContentsMargins(0, 0, 0, 0)
        mobile_bridge_layout.setSpacing(8)
        self.btn_mobile_toggle = QPushButton()
        set_button_role(self.btn_mobile_toggle, "GhostButton", chrome="mobileToggle")
        self.btn_mobile_toggle.setCursor(Qt.PointingHandCursor)
        self.btn_mobile_toggle.setCheckable(True)
        self.btn_mobile_toggle.setFixedSize(52, 28)
        self.btn_mobile_qr = QPushButton()
        set_button_role(self.btn_mobile_qr, "AccentGhostButton", chrome="mobileQr")
        self.btn_mobile_qr.setProperty("placement", "settings")
        self.btn_mobile_qr.setProperty("qrState", "visible")
        self.btn_mobile_qr.setEnabled(False)
        self.btn_mobile_qr.setFixedHeight(32)
        mobile_bridge_layout.addWidget(self.btn_mobile_toggle, 0)
        mobile_bridge_layout.addWidget(self.btn_mobile_qr, 0)
        mobile_bridge_layout.addStretch(1)
        # Server URL on its own row so http://host:port is never clipped by the combo.
        team_bundle_layout.addWidget(self.share_server_panel, 0)
        self.share_agent_panel.hide()
        self.share_server_panel.hide()
        self.share_client_panel.hide()
        self.input_export_video_silent = ToggleSwitch()
        self.input_active_model_profile = NoWheelComboBox()
        self.input_cloud_vl_enabled = ToggleSwitch()
        self.input_cloud_vl_api_key = QLineEdit()
        self.input_cloud_vl_api_key.setEchoMode(QLineEdit.Password)
        self.input_cloud_vl_dimension = NoWheelComboBox()
        self.btn_rediscover_models = QPushButton()
        self.btn_download_runtime_resources = QPushButton()
        self.btn_remove_model_profile = QPushButton()
        self.input_data_root = ElidedPathEdit()
        self.btn_browse_data_root = QPushButton()
        self.input_ffmpeg_path = ElidedPathEdit()
        self.btn_browse_ffmpeg_path = QPushButton()
        self.input_model_dir = ElidedPathEdit()
        self.btn_browse_model_dir = QPushButton()
        self.btn_migrate_model_dir = QPushButton()
        self.label_legacy_migration = ClickableLabel()
        self.btn_migrate_legacy_index = QPushButton()
        self.lbl_legacy_migration_status = QLabel()
        self.hint_legacy_migration = QLabel()
        self.label_pc_migrate = ClickableLabel()
        self.btn_export_pc_migrate = QPushButton()
        self.btn_import_pc_migrate = QPushButton()
        self.hint_pc_migrate = QLabel()

    def _init_settings_labels_and_hints(self):
        self.section_search_title = QLabel()
        self.section_fast_image_search_title = QLabel()
        self.section_precise_search_title = QLabel()
        self.section_preview_title = QLabel()
        self.section_indexing_title = QLabel()
        self.section_model_gpu_title = QLabel()
        self.section_paths_title = QLabel()
        self.label_fps = ClickableLabel()
        self.label_lance_ann_enabled = ClickableLabel()
        self.label_frame_neighbor_rerank_enabled = ClickableLabel()
        self.label_frame_neighbor_rerank_top_n = ClickableLabel()
        self.label_frame_neighbor_rerank_window = ClickableLabel()
        self.label_image_pixel_rerank_top_n = ClickableLabel()
        self.label_image_pixel_rerank_probe_mode = ClickableLabel()
        self.label_image_pixel_rerank_time_window_sec = ClickableLabel()
        self.label_image_pixel_rerank_probe_step_sec = ClickableLabel()
        self.label_image_search_fetch_multiplier = ClickableLabel()
        self.label_preview_seconds = ClickableLabel()
        self.label_thumb_width = ClickableLabel()
        self.label_thumb_height = ClickableLabel()
        self.label_export_video_silent = ClickableLabel()
        self.label_embedding_batch_size = ClickableLabel()
        self.label_indexing_video_workers = ClickableLabel()
        self.label_chunk_policy = ClickableLabel()
        self.label_similarity_threshold = ClickableLabel()
        self.label_min_chunk_size = ClickableLabel()
        self.label_min_chunk_duration = ClickableLabel()
        self.label_prefer_gpu = ClickableLabel()
        self.label_inference_ep = ClickableLabel()
        self.label_experimental_hw_decode = ClickableLabel()
        self.label_gpu_probe_unknown_keep_gpu = ClickableLabel()
        self.label_auto_cleanup_missing_files = ClickableLabel()
        self.label_close_window_action = ClickableLabel()
        self.label_agent_api_enabled = ClickableLabel()
        self.label_team_mode = ClickableLabel()
        self.label_mobile_bridge = ClickableLabel()
        self.label_active_model_profile = ClickableLabel()
        self.label_cloud_vl_enabled = ClickableLabel()
        self.label_cloud_vl_api_key = ClickableLabel()
        self.label_cloud_vl_dimension = ClickableLabel()
        self.label_data_root = ClickableLabel()
        self.label_ffmpeg_path = ClickableLabel()
        self.label_model_dir = ClickableLabel()
        self.hint_fps = QLabel()
        self.hint_sampling_fps_mode = QLabel()
        self.hint_sampling_fps_rules = QLabel()
        self.hint_sampling_fps_preview = QLabel()
        self.sampling_rules_summary = QLabel()
        self.btn_edit_sampling_rules = QPushButton()
        self.hint_lance_ann_enabled = QLabel()
        self.hint_frame_neighbor_rerank_enabled = QLabel()
        self.hint_frame_neighbor_rerank_top_n = QLabel()
        self.hint_frame_neighbor_rerank_window = QLabel()
        self.hint_image_pixel_rerank_top_n = QLabel()
        self.hint_image_pixel_rerank_probe_mode = QLabel()
        self.hint_image_pixel_rerank_time_window_sec = QLabel()
        self.hint_image_pixel_rerank_probe_step_sec = QLabel()
        self.hint_image_search_fetch_multiplier = QLabel()
        self.hint_preview_seconds = QLabel()
        self.hint_thumb_width = QLabel()
        self.hint_thumb_height = QLabel()
        self.hint_export_video_silent = QLabel()
        self.hint_embedding_batch_size = QLabel()
        self.hint_indexing_video_workers = QLabel()
        self.hint_chunk_policy = QLabel()
        self.btn_toggle_chunk_advanced = QPushButton()
        set_button_role(self.btn_toggle_chunk_advanced, "AccentGhostButton", chrome="linkUtility")
        self.btn_toggle_chunk_advanced.setFlat(True)
        self.btn_toggle_chunk_advanced.setCursor(Qt.PointingHandCursor)
        self.input_chunk_policy_bundle = QWidget()
        self.chunk_advanced_body = QFrame()
        self.chunk_advanced_body.setObjectName("SubPanelCard")
        self._chunk_advanced_expanded = False
        self.hint_similarity_threshold = QLabel()
        self.hint_min_chunk_size = QLabel()
        self.hint_min_chunk_duration = QLabel()
        self.hint_prefer_gpu = QLabel()
        self.hint_inference_ep = QLabel()
        self.hint_experimental_hw_decode = QLabel()
        self.hint_gpu_probe_unknown_keep_gpu = QLabel()
        self.hint_auto_cleanup_missing_files = QLabel()
        self.hint_close_window_action = QLabel()
        self.hint_agent_api_enabled = QLabel()
        self.hint_team_mode = QLabel()
        self.hint_mobile_bridge = QLabel()
        self.hint_active_model_profile = QLabel()
        self.hint_cloud_vl_enabled = QLabel()
        self.hint_cloud_vl_api_key = QLabel()
        self.hint_cloud_vl_dimension = QLabel()
        for hint_label in (
            self.hint_cloud_vl_enabled,
            self.hint_cloud_vl_api_key,
            self.hint_cloud_vl_dimension,
        ):
            hint_label.setWordWrap(True)
        self.hint_data_root = QLabel()
        self.hint_ffmpeg_path = QLabel()
        self.hint_ffmpeg_active = QLabel()
        self.hint_inference_backend = QLabel()
        self.hint_gpu_runtime = QLabel()
        self.hint_model_dir = QLabel()
        self.sampling_rule_rows = []
        self._setting_detail_bindings = []
        self._active_setting_label = None
        self._chunk_policy_syncing = False
        self.detail_popup = SettingDetailPopup(is_dark=True)
        QApplication.instance().installEventFilter(self.detail_popup)

    def _init_settings_control_layout(self):
        sm = COMPONENT_SIZES["settings_input_width"]
        md = COMPONENT_SIZES["field_width_md"]
        self._configure_setting_input(self.input_fps, width=sm)
        self._configure_setting_input(self.input_sampling_fps_mode, width=sm)
        self._configure_setting_input(self.input_lance_ann_enabled, width=md)
        self._configure_setting_input(
            self.input_frame_neighbor_rerank_enabled,
            width=md,
        )
        self._configure_setting_input(
            self.input_frame_neighbor_rerank_top_n,
            width=sm,
        )
        self._configure_setting_input(
            self.input_frame_neighbor_rerank_window,
            width=sm,
        )
        self._configure_setting_input(
            self.input_image_pixel_rerank_top_n,
            width=sm,
        )
        self._configure_setting_input(
            self.input_image_pixel_rerank_probe_mode,
            width=md,
        )
        self._configure_setting_input(
            self.input_image_pixel_rerank_time_window_sec,
            width=sm,
        )
        self._configure_setting_input(
            self.input_image_pixel_rerank_probe_step_sec,
            width=sm,
        )
        self._configure_setting_input(
            self.input_image_search_fetch_multiplier,
            width=sm,
        )
        self._configure_setting_input(self.input_preview_seconds, width=sm)
        self._configure_setting_input(self.input_thumb_width, width=sm)
        self._configure_setting_input(self.input_thumb_height, width=sm)
        self._configure_setting_input(self.input_embedding_batch_size, width=sm)
        self._configure_setting_input(self.input_indexing_video_workers, width=sm)
        self._configure_setting_input(
            self.input_chunk_policy,
            width=md,
        )
        self._configure_setting_input(self.input_similarity_threshold, width=sm)
        self._configure_setting_input(self.input_min_chunk_size, width=sm)
        self._configure_setting_input(self.input_min_chunk_duration, width=sm)
        self._configure_setting_input(self.input_prefer_gpu, width=md)
        self._configure_setting_input(self.input_inference_ep, width=md)
        self._configure_setting_input(self.input_experimental_hw_decode, width=md)
        self._configure_setting_input(self.input_gpu_probe_unknown_keep_gpu, width=md)
        self._configure_setting_input(self.input_auto_cleanup_missing_files, width=md)
        self._configure_setting_input(self.input_close_window_action, width=md)
        self._configure_setting_input(self.input_agent_api_enabled, width=md)
        self._configure_setting_input(self.input_team_mode, width=md)
        self._configure_setting_input(self.input_export_video_silent, width=md)
        self._configure_setting_input(self.input_active_model_profile, width=md)
        self._configure_setting_input(self.input_cloud_vl_enabled, width=md)
        self._configure_setting_input(
            self.input_cloud_vl_api_key,
            width=COMPONENT_SIZES["settings_path_input_width"],
            expanding=True,
        )
        self._configure_setting_input(self.input_cloud_vl_dimension, width=sm)
        self.btn_download_runtime_resources.setObjectName("AccentGhostButton")
        self.btn_download_runtime_resources.setMinimumHeight(COMPONENT_SIZES["text_button_height"])
        self.btn_rediscover_models.setObjectName("AccentGhostButton")
        self.btn_rediscover_models.setMinimumHeight(COMPONENT_SIZES["text_button_height"])
        self.btn_remove_model_profile.setObjectName("DangerGhostButton")
        self.btn_remove_model_profile.setMinimumHeight(COMPONENT_SIZES["text_button_height"])
        self._configure_setting_input(self.input_data_root, width=COMPONENT_SIZES["settings_path_input_width"], expanding=True)
        self._configure_setting_input(self.input_ffmpeg_path, width=COMPONENT_SIZES["settings_path_input_width"], expanding=True)
        self._configure_setting_input(self.input_model_dir, width=COMPONENT_SIZES["settings_path_input_width"], expanding=True)
        self.btn_browse_data_root.setObjectName("AccentGhostButton")
        self.btn_browse_ffmpeg_path.setObjectName("AccentGhostButton")
        self.btn_browse_model_dir.setObjectName("SuccessGhostButton")
        self.btn_migrate_model_dir.setObjectName("AccentGhostButton")
        self.btn_migrate_legacy_index.setObjectName("AccentGhostButton")
        for button in (
            self.btn_browse_data_root,
            self.btn_browse_ffmpeg_path,
            self.btn_browse_model_dir,
            self.btn_migrate_model_dir,
            self.btn_migrate_legacy_index,
            self.btn_download_runtime_resources,
            self.btn_rediscover_models,
            self.btn_remove_model_profile,
        ):
            _compact_action_button(button)
        self.lbl_legacy_migration_status.setObjectName("StatusHint")
        self.lbl_legacy_migration_status.setWordWrap(True)
        self.btn_export_pc_migrate.setObjectName("AccentGhostButton")
        self.btn_import_pc_migrate.setObjectName("AccentGhostButton")
        _compact_action_button(self.btn_export_pc_migrate)
        _compact_action_button(self.btn_import_pc_migrate)
        self.hint_pc_migrate.setObjectName("StatusHint")
        self.hint_pc_migrate.setWordWrap(True)

        self.input_data_root_bundle = QWidget()
        self.input_data_root_bundle.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        input_data_root_bundle_layout = QHBoxLayout(self.input_data_root_bundle)
        input_data_root_bundle_layout.setContentsMargins(0, 0, 0, 0)
        input_data_root_bundle_layout.setSpacing(8)
        input_data_root_bundle_layout.addStretch(1)
        input_data_root_bundle_layout.addWidget(self.btn_browse_data_root, 0)
        input_data_root_bundle_layout.addWidget(self.input_data_root, 0)

        self.input_ffmpeg_path_bundle = QWidget()
        self.input_ffmpeg_path_bundle.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        input_ffmpeg_path_bundle_layout = QHBoxLayout(self.input_ffmpeg_path_bundle)
        input_ffmpeg_path_bundle_layout.setContentsMargins(0, 0, 0, 0)
        input_ffmpeg_path_bundle_layout.setSpacing(8)
        input_ffmpeg_path_bundle_layout.addStretch(1)
        input_ffmpeg_path_bundle_layout.addWidget(self.btn_browse_ffmpeg_path, 0)
        input_ffmpeg_path_bundle_layout.addWidget(self.input_ffmpeg_path, 0)

        self.input_model_dir_bundle = QWidget()
        self.input_model_dir_bundle.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )
        input_model_dir_bundle_layout = QVBoxLayout(self.input_model_dir_bundle)
        input_model_dir_bundle_layout.setContentsMargins(0, 0, 0, 0)
        input_model_dir_bundle_layout.setSpacing(8)
        self.model_dir_buttons_row = QWidget()
        model_dir_buttons_layout = QHBoxLayout(self.model_dir_buttons_row)
        model_dir_buttons_layout.setContentsMargins(0, 0, 0, 0)
        model_dir_buttons_layout.setSpacing(8)
        model_dir_buttons_layout.addStretch(1)
        model_dir_buttons_layout.addWidget(self.btn_browse_model_dir, 0)
        model_dir_buttons_layout.addWidget(self.btn_migrate_model_dir, 0)
        model_dir_path_row = QHBoxLayout()
        model_dir_path_row.setContentsMargins(0, 0, 0, 0)
        model_dir_path_row.addStretch(1)
        model_dir_path_row.addWidget(self.input_model_dir, 0)
        input_model_dir_bundle_layout.addLayout(model_dir_path_row)
        input_model_dir_bundle_layout.addWidget(self.model_dir_buttons_row, 0)

        self.input_legacy_migration_bundle = QWidget()
        self.input_legacy_migration_bundle.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        legacy_migration_bundle_layout = QHBoxLayout(self.input_legacy_migration_bundle)
        legacy_migration_bundle_layout.setContentsMargins(0, 0, 0, 0)
        legacy_migration_bundle_layout.setSpacing(8)
        legacy_migration_bundle_layout.addWidget(self.btn_migrate_legacy_index, 0)
        legacy_migration_bundle_layout.addWidget(self.lbl_legacy_migration_status, 1)

        self.input_pc_migrate_bundle = QWidget()
        self.input_pc_migrate_bundle.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        pc_migrate_bundle_layout = QHBoxLayout(self.input_pc_migrate_bundle)
        pc_migrate_bundle_layout.setContentsMargins(0, 0, 0, 0)
        pc_migrate_bundle_layout.setSpacing(8)
        pc_migrate_bundle_layout.addStretch(1)
        pc_migrate_bundle_layout.addWidget(self.btn_export_pc_migrate, 0)
        pc_migrate_bundle_layout.addWidget(self.btn_import_pc_migrate, 0)

        self.input_active_model_profile_bundle = QWidget()
        self.input_active_model_profile_bundle.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        active_model_profile_bundle_layout = QHBoxLayout(self.input_active_model_profile_bundle)
        active_model_profile_bundle_layout.setContentsMargins(0, 0, 0, 0)
        active_model_profile_bundle_layout.setSpacing(8)
        self.btn_manage_model_profile = QPushButton()
        self.btn_manage_model_profile.setObjectName("AccentGhostButton")
        _compact_action_button(self.btn_manage_model_profile)
        self.model_profile_dialog = QDialog(self)
        self.model_profile_dialog.setObjectName("ModelProfileDialog")
        self.model_profile_dialog.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        self.model_profile_dialog.hide()
        self.model_profile_dialog.setMinimumWidth(220)
        model_profile_dialog_layout = QVBoxLayout(self.model_profile_dialog)
        model_profile_dialog_layout.setContentsMargins(16, 16, 16, 16)
        model_profile_dialog_layout.setSpacing(8)
        for button in (
            self.btn_rediscover_models,
            self.btn_download_runtime_resources,
            self.btn_remove_model_profile,
        ):
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            model_profile_dialog_layout.addWidget(button)
        self.btn_manage_model_profile.clicked.connect(self._open_model_profile_actions)
        active_model_profile_bundle_layout.addStretch(1)
        active_model_profile_bundle_layout.addWidget(self.btn_manage_model_profile, 0)
        active_model_profile_bundle_layout.addWidget(self.input_active_model_profile, 0)

        for hint_label in (
            self.hint_sampling_fps_mode,
            self.hint_sampling_fps_rules,
            self.hint_sampling_fps_preview,
        ):
            hint_label.setObjectName("StatusHint")
            hint_label.setWordWrap(True)
        self.sampling_rules_summary.setObjectName("StatusHint")
        self.sampling_rules_summary.setWordWrap(False)

        self.input_sampling_bundle = QWidget()
        self.input_sampling_bundle.setObjectName("SamplingBundle")
        self.input_sampling_bundle.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        sampling_bundle_layout = QVBoxLayout(self.input_sampling_bundle)
        sampling_bundle_layout.setContentsMargins(0, 0, 0, 0)
        sampling_bundle_layout.setSpacing(8)
        for field in (self.input_sampling_fps_mode, self.input_fps):
            field_row = QHBoxLayout()
            field_row.setContentsMargins(0, 0, 0, 0)
            field_row.addStretch(1)
            field_row.addWidget(field, 0)
            sampling_bundle_layout.addLayout(field_row)
        self.btn_edit_sampling_rules.setObjectName("AccentGhostButton")
        _compact_action_button(self.btn_edit_sampling_rules)
        self.sampling_rules_summary.setWordWrap(True)
        self.sampling_rules_summary.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        dynamic_row = QHBoxLayout()
        dynamic_row.setContentsMargins(0, 0, 0, 0)
        dynamic_row.setSpacing(8)
        dynamic_row.addWidget(self.sampling_rules_summary, 1)
        dynamic_row.addWidget(self.btn_edit_sampling_rules, 0)
        sampling_bundle_layout.addLayout(dynamic_row)
        self.input_sampling_fps_rules.hide()

        self.input_chunk_policy_bundle.setObjectName("ChunkPolicyBundle")
        self.input_chunk_policy_bundle.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        chunk_policy_bundle_layout = QHBoxLayout(self.input_chunk_policy_bundle)
        chunk_policy_bundle_layout.setContentsMargins(0, 0, 0, 0)
        chunk_policy_bundle_layout.setSpacing(10)
        chunk_policy_bundle_layout.addStretch(1)
        _compact_action_button(self.btn_toggle_chunk_advanced)
        chunk_policy_bundle_layout.addWidget(self.btn_toggle_chunk_advanced, 0, Qt.AlignRight | Qt.AlignVCenter)
        chunk_policy_bundle_layout.addWidget(self.input_chunk_policy, 0)

    def _init_settings_section_forms(self):
        self.section_search_card, self.section_search_form = self._create_settings_section(self.section_search_title)
        self.section_fast_image_search_card, self.section_fast_image_search_form = self._create_settings_section(
            self.section_fast_image_search_title
        )
        self.section_precise_search_card, self.section_precise_search_form = self._create_settings_section(
            self.section_precise_search_title
        )
        self.section_preview_card, self.section_preview_form = self._create_settings_section(self.section_preview_title)
        for card in (
            self.section_fast_image_search_card,
            self.section_precise_search_card,
            self.section_preview_card,
        ):
            self.set_settings_section_role(card, "follow")
        self.section_indexing_card, self.section_indexing_form = self._create_settings_section(self.section_indexing_title)
        self.chunk_advanced_form = QGridLayout(self.chunk_advanced_body)
        self.chunk_advanced_form.setContentsMargins(16, 8, 16, 12)
        self.chunk_advanced_form.setHorizontalSpacing(16)
        self.chunk_advanced_form.setVerticalSpacing(20)
        self.chunk_advanced_form.setColumnMinimumWidth(0, 180)
        self.chunk_advanced_form.setColumnStretch(0, 0)
        self.chunk_advanced_form.setColumnStretch(1, 1)
        self.section_model_gpu_card, self.section_model_gpu_form = self._create_settings_section(self.section_model_gpu_title)
        self.section_paths_card, self.section_paths_form = self._create_settings_section(self.section_paths_title)
        self.section_general_form_host = QWidget()
        self.section_general_form = QGridLayout(self.section_general_form_host)
        self.section_general_form.setContentsMargins(16, 8, 16, 12)
        self.section_general_form.setHorizontalSpacing(16)
        self.section_general_form.setVerticalSpacing(20)
        self.section_general_form.setColumnMinimumWidth(0, 180)
        self.section_general_form.setColumnStretch(0, 0)
        self.section_general_form.setColumnStretch(1, 1)
        self._add_setting_row(
            self.section_search_form,
            0,
            self.label_lance_ann_enabled,
            self.input_lance_ann_enabled,
            self.hint_lance_ann_enabled,
        )
        self._add_setting_row(
            self.section_fast_image_search_form,
            0,
            self.label_frame_neighbor_rerank_enabled,
            self.input_frame_neighbor_rerank_enabled,
            self.hint_frame_neighbor_rerank_enabled,
        )
        self.frame_neighbor_rerank_top_n_row = self._add_setting_row(
            self.section_fast_image_search_form,
            1,
            self.label_frame_neighbor_rerank_top_n,
            self.input_frame_neighbor_rerank_top_n,
            self.hint_frame_neighbor_rerank_top_n,
        )
        self.frame_neighbor_rerank_window_row = self._add_setting_row(
            self.section_fast_image_search_form,
            2,
            self.label_frame_neighbor_rerank_window,
            self.input_frame_neighbor_rerank_window,
            self.hint_frame_neighbor_rerank_window,
        )
        self._add_setting_row(
            self.section_precise_search_form,
            0,
            self.label_image_search_fetch_multiplier,
            self.input_image_search_fetch_multiplier,
            self.hint_image_search_fetch_multiplier,
        )
        self._add_setting_row(
            self.section_precise_search_form,
            1,
            self.label_image_pixel_rerank_top_n,
            self.input_image_pixel_rerank_top_n,
            self.hint_image_pixel_rerank_top_n,
        )
        self._add_setting_row(
            self.section_precise_search_form,
            2,
            self.label_image_pixel_rerank_probe_mode,
            self.input_image_pixel_rerank_probe_mode,
            self.hint_image_pixel_rerank_probe_mode,
        )
        self.image_pixel_rerank_time_window_row = self._add_setting_row(
            self.section_precise_search_form,
            3,
            self.label_image_pixel_rerank_time_window_sec,
            self.input_image_pixel_rerank_time_window_sec,
            self.hint_image_pixel_rerank_time_window_sec,
        )
        self.image_pixel_rerank_probe_step_row = self._add_setting_row(
            self.section_precise_search_form,
            4,
            self.label_image_pixel_rerank_probe_step_sec,
            self.input_image_pixel_rerank_probe_step_sec,
            self.hint_image_pixel_rerank_probe_step_sec,
        )

        self._add_setting_row(self.section_preview_form, 0, self.label_preview_seconds, self.input_preview_seconds, self.hint_preview_seconds)
        self._add_setting_row(self.section_preview_form, 1, self.label_thumb_width, self.input_thumb_width, self.hint_thumb_width)
        self._add_setting_row(self.section_preview_form, 2, self.label_thumb_height, self.input_thumb_height, self.hint_thumb_height)
        self._add_setting_row(
            self.section_preview_form,
            3,
            self.label_export_video_silent,
            self.input_export_video_silent,
            self.hint_export_video_silent,
        )

        self._add_setting_row(
            self.section_indexing_form,
            0,
            self.label_fps,
            self.input_sampling_bundle,
            self.hint_fps,
            show_help=False,
        )
        self._add_setting_row(
            self.section_indexing_form,
            1,
            self.label_embedding_batch_size,
            self.input_embedding_batch_size,
            self.hint_embedding_batch_size,
        )
        self._add_setting_row(
            self.section_indexing_form,
            2,
            self.label_indexing_video_workers,
            self.input_indexing_video_workers,
            self.hint_indexing_video_workers,
        )
        self._configure_setting_input(
            self.input_chunk_policy,
            width=COMPONENT_SIZES["field_width_md"],
        )
        self._add_setting_row(
            self.section_indexing_form,
            3,
            self.label_chunk_policy,
            self.input_chunk_policy_bundle,
            self.hint_chunk_policy,
        )
        self.section_indexing_form.addWidget(self.chunk_advanced_body, 4, 0, 1, 2)
        self._add_setting_row(
            self.chunk_advanced_form,
            0,
            self.label_similarity_threshold,
            self.input_similarity_threshold,
            self.hint_similarity_threshold,
        )
        self._add_setting_row(
            self.chunk_advanced_form,
            1,
            self.label_min_chunk_size,
            self.input_min_chunk_size,
            self.hint_min_chunk_size,
        )
        self._add_setting_row(
            self.chunk_advanced_form,
            2,
            self.label_min_chunk_duration,
            self.input_min_chunk_duration,
            self.hint_min_chunk_duration,
        )
        self._add_setting_row(
            self.section_general_form,
            0,
            self.label_auto_cleanup_missing_files,
            self.input_auto_cleanup_missing_files,
            self.hint_auto_cleanup_missing_files,
        )
        self._add_setting_row(
            self.section_general_form,
            1,
            self.label_close_window_action,
            self.input_close_window_action,
            self.hint_close_window_action,
        )
        # Agent API + team roles are one share-mode dropdown (see input_team_mode).
        self.label_agent_api_enabled.hide()
        self.hint_agent_api_enabled.hide()
        self._add_setting_row(
            self.section_general_form,
            2,
            self.label_team_mode,
            self.input_team_bundle,
            self.hint_team_mode,
        )
        self._add_setting_row(
            self.section_general_form,
            3,
            self.label_mobile_bridge,
            self.mobile_bridge_row,
            self.hint_mobile_bridge,
        )
        self._add_setting_row(
            self.section_model_gpu_form,
            0,
            self.label_prefer_gpu,
            self.input_prefer_gpu,
            self.hint_prefer_gpu,
        )
        self._add_setting_row(
            self.section_model_gpu_form,
            1,
            self.label_inference_ep,
            self.input_inference_ep,
            self.hint_inference_ep,
        )
        self._add_setting_row(
            self.section_model_gpu_form,
            2,
            self.label_experimental_hw_decode,
            self.input_experimental_hw_decode,
            self.hint_experimental_hw_decode,
        )
        self._add_setting_row(
            self.section_model_gpu_form,
            3,
            self.label_gpu_probe_unknown_keep_gpu,
            self.input_gpu_probe_unknown_keep_gpu,
            self.hint_gpu_probe_unknown_keep_gpu,
        )
        self._add_setting_row(
            self.section_model_gpu_form,
            4,
            self.label_active_model_profile,
            self.input_active_model_profile_bundle,
            self.hint_active_model_profile,
        )
        self._add_setting_row(
            self.section_model_gpu_form,
            5,
            self.label_cloud_vl_enabled,
            self.input_cloud_vl_enabled,
            self.hint_cloud_vl_enabled,
        )
        self._add_setting_row(
            self.section_model_gpu_form,
            6,
            self.label_cloud_vl_api_key,
            self.input_cloud_vl_api_key,
            self.hint_cloud_vl_api_key,
        )
        self._add_setting_row(
            self.section_model_gpu_form,
            7,
            self.label_cloud_vl_dimension,
            self.input_cloud_vl_dimension,
            self.hint_cloud_vl_dimension,
        )
        self._add_setting_row(
            self.section_paths_form,
            0,
            self.label_data_root,
            self.input_data_root_bundle,
            self.hint_data_root,
        )
        self._add_setting_row(
            self.section_paths_form,
            1,
            self.label_ffmpeg_path,
            self.input_ffmpeg_path_bundle,
            self.hint_ffmpeg_path,
        )
        self._add_setting_row(
            self.section_paths_form,
            2,
            self.label_model_dir,
            self.input_model_dir_bundle,
            self.hint_model_dir,
        )
        self._add_setting_row(
            self.section_paths_form,
            3,
            self.label_legacy_migration,
            self.input_legacy_migration_bundle,
            self.hint_legacy_migration,
        )
        self._add_setting_row(
            self.section_paths_form,
            4,
            self.label_pc_migrate,
            self.input_pc_migrate_bundle,
            self.hint_pc_migrate,
        )

    def _settings_card(self):
        return VSCard(margins=(0, 0, 0, 0), spacing=0)

    def _assemble_settings_page(self, content_layout, shell_layout):
        general_header = QWidget()
        general_header.setObjectName("SettingsSectionHeader")
        general_header.setProperty("sectionRole", "lead")
        general_header_layout = QHBoxLayout(general_header)
        general_header_layout.setContentsMargins(16, 10, 16, 10)
        general_header_layout.setSpacing(8)
        general_header_layout.addWidget(self.general_title, 1)

        self.card_general = self._settings_card()
        self.card_general.content_layout.addWidget(general_header)
        self.card_general.content_layout.addWidget(self.section_general_form_host)

        self.card_search_preview = self._settings_card()
        search_preview_host = QWidget()
        search_preview_layout = QVBoxLayout(search_preview_host)
        search_preview_layout.setContentsMargins(0, 0, 0, 0)
        search_preview_layout.setSpacing(0)
        search_preview_layout.addWidget(self.section_search_card)
        search_preview_layout.addWidget(self.section_fast_image_search_card)
        search_preview_layout.addWidget(self.section_precise_search_card)
        search_preview_layout.addWidget(self.section_preview_card)
        self.card_search_preview.content_layout.addWidget(search_preview_host)

        self.card_indexing = self._settings_card()
        indexing_host = QWidget()
        indexing_layout = QVBoxLayout(indexing_host)
        indexing_layout.setContentsMargins(0, 0, 0, 0)
        indexing_layout.setSpacing(0)
        indexing_layout.addWidget(self.section_indexing_card)
        self.card_indexing.content_layout.addWidget(indexing_host)

        self.card_model_gpu = self._settings_card()
        model_gpu_host = QWidget()
        model_gpu_layout = QVBoxLayout(model_gpu_host)
        model_gpu_layout.setContentsMargins(0, 0, 0, 0)
        model_gpu_layout.setSpacing(0)
        model_gpu_layout.addWidget(self.section_model_gpu_card)
        self.card_model_gpu.content_layout.addWidget(model_gpu_host)

        self.card_paths = self._settings_card()
        self.card_paths.content_layout.addWidget(self.section_paths_card)

        runtime_body = QWidget()
        runtime_body_layout = QVBoxLayout(runtime_body)
        runtime_body_layout.setContentsMargins(16, 10, 16, 14)
        runtime_body_layout.setSpacing(6)
        runtime_body_layout.addWidget(self.runtime_status_backend)
        runtime_body_layout.addWidget(self.runtime_status_ffmpeg)
        runtime_body_layout.addWidget(self.runtime_status_data)
        self.card_runtime_status = self._settings_card()
        self.card_runtime_status.content_layout.addWidget(self.runtime_status_header)
        self.card_runtime_status.content_layout.addWidget(runtime_body)

        self.card_search_telemetry = self._settings_card()
        self.card_search_telemetry.content_layout.addWidget(self.search_telemetry_header)
        self.card_search_telemetry.content_layout.addWidget(self.search_telemetry_body_widget)
        self._set_search_telemetry_expanded(True)

        self.settings_columns = _SettingsColumns()
        self.settings_columns.set_columns(
            [self.card_runtime_status, self.card_general, self.card_search_preview],
            [self.card_indexing, self.card_model_gpu, self.card_paths, self.card_search_telemetry],
            [
                self.card_runtime_status,
                self.card_search_telemetry,
                self.card_general,
                self.card_search_preview,
                self.card_indexing,
                self.card_model_gpu,
                self.card_paths,
            ],
        )
        content_layout.addWidget(self.settings_columns)
        content_layout.addStretch()

        self.action_card = VSCard(margins=(18, 14, 18, 14))
        action_card_layout = self.action_card.content_layout

        action_primary_row = QHBoxLayout()
        action_primary_row.setSpacing(8)
        self.btn_save = QPushButton()
        self.btn_save.setObjectName("PrimaryButton")
        self.btn_reset = QPushButton()
        self.btn_reset.setObjectName("GhostButton")
        _compact_action_button(self.btn_save)
        _compact_action_button(self.btn_reset)
        self.lbl_status = _SettingsStatusLabel()
        action_primary_row.addWidget(self.btn_save)
        action_primary_row.addWidget(self.btn_reset)
        action_primary_row.addWidget(self.lbl_status, 1)
        action_card_layout.addLayout(action_primary_row)

        action_cleanup_row = QHBoxLayout()
        action_cleanup_row.setSpacing(8)
        self.btn_cleanup_old_data_root = QPushButton()
        self.btn_cleanup_old_data_root.setObjectName("DangerGhostButton")
        self.btn_cleanup_old_data_root.hide()
        self.btn_cleanup_old_model_dir = QPushButton()
        self.btn_cleanup_old_model_dir.setObjectName("DangerGhostButton")
        self.btn_cleanup_old_model_dir.hide()
        _compact_action_button(self.btn_cleanup_old_data_root)
        _compact_action_button(self.btn_cleanup_old_model_dir)
        action_cleanup_row.addWidget(self.btn_cleanup_old_data_root)
        action_cleanup_row.addWidget(self.btn_cleanup_old_model_dir)
        action_cleanup_row.addStretch()
        action_card_layout.addLayout(action_cleanup_row)
        shell_layout.addWidget(self.action_card, 0)
        self.input_sampling_fps_mode.currentIndexChanged.connect(self._handle_sampling_mode_changed)
        self.input_frame_neighbor_rerank_enabled.currentIndexChanged.connect(
            self._handle_frame_neighbor_rerank_enabled_changed
        )
        self.input_image_pixel_rerank_probe_mode.currentIndexChanged.connect(
            self._handle_image_pixel_probe_mode_changed
        )
        self._update_sampling_mode_visibility()
        self._update_frame_neighbor_rerank_visibility()
        self._update_image_pixel_probe_mode_visibility()
        self.btn_toggle_chunk_advanced.clicked.connect(self._toggle_chunk_advanced_panel)
        self.set_chunk_advanced_expanded(False)

    def _handle_sampling_mode_changed(self, *_args):
        self._update_sampling_mode_visibility()

    def _handle_frame_neighbor_rerank_enabled_changed(self, *_args):
        self._update_frame_neighbor_rerank_visibility()

    def _update_sampling_mode_visibility(self):
        is_dynamic = self.get_sampling_fps_mode() == "dynamic"
        self.input_fps.setVisible(not is_dynamic)
        self.btn_edit_sampling_rules.setVisible(is_dynamic)
        self.sampling_rules_summary.setVisible(is_dynamic)
        self.hint_fps.setVisible(False)
        self.hint_sampling_fps_mode.setVisible(False)
        self.hint_sampling_fps_rules.setVisible(False)
        self.hint_sampling_fps_preview.setVisible(False)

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
            return
        parts = []
        for chunk in normalized.split(";"):
            item = chunk.strip()
            if item:
                parts.append(item)
        self.sampling_rules_summary.setText(" | ".join(parts[:3]) + (" ..." if len(parts) > 3 else ""))

    def is_chunk_policy_syncing(self) -> bool:
        return bool(self._chunk_policy_syncing)

    def set_chunk_advanced_expanded(self, expanded: bool) -> None:
        self._chunk_advanced_expanded = bool(expanded)
        self._refresh_chunk_advanced_visibility()

    def sync_chunk_advanced_visibility(self) -> None:
        if self.get_chunk_policy_id() == "custom":
            self.set_chunk_advanced_expanded(True)
        else:
            self._refresh_chunk_advanced_visibility()

    def _toggle_chunk_advanced_panel(self) -> None:
        self.set_chunk_advanced_expanded(not self._chunk_advanced_expanded)

    def _refresh_chunk_advanced_visibility(self) -> None:
        visible = self._chunk_advanced_expanded
        self.chunk_advanced_body.setVisible(visible)
        texts = getattr(self, "_current_texts", {}) or {}
        if visible:
            self.btn_toggle_chunk_advanced.setText(
                texts.get("setting_chunk_advanced_collapse", "收起")
            )
        else:
            self.btn_toggle_chunk_advanced.setText(
                texts.get("setting_chunk_advanced_expand", "微调")
            )

    def get_chunk_policy_id(self) -> str:
        return str(self.input_chunk_policy.currentData() or "balanced")

    def set_chunk_policy_id(self, policy_id: str) -> None:
        normalized = str(policy_id or "balanced")
        index = self.input_chunk_policy.findData(normalized)
        self.input_chunk_policy.setCurrentIndex(0 if index < 0 else index)

    def apply_chunk_policy_values(self, values: dict) -> None:
        self._chunk_policy_syncing = True
        try:
            if "similarity_threshold" in values:
                self.input_similarity_threshold.setValue(float(values["similarity_threshold"]))
            if "min_chunk_size" in values:
                self.input_min_chunk_size.setValue(int(values["min_chunk_size"]))
            if "min_chunk_duration" in values:
                self.input_min_chunk_duration.setValue(float(values["min_chunk_duration"]))
        finally:
            self._chunk_policy_syncing = False

    def configure_form_labels(self, texts):
        self._current_texts = texts
        self.section_search_title.setText(_fallback_text(texts, "settings_section_search", "检索", "Search"))
        self.section_fast_image_search_title.setText(
            _fallback_text(texts, "settings_section_fast_image_search", "快速图搜", "Fast image search")
        )
        self.section_precise_search_title.setText(
            _fallback_text(texts, "settings_section_precise_search", "图搜精搜", "Precise image search")
        )
        self.section_preview_title.setText(_fallback_text(texts, "settings_section_preview", "预览与缩略图", "Preview"))
        self.section_indexing_title.setText(
            _fallback_text(texts, "settings_section_indexing", "视频索引", "Indexing")
        )
        self.section_model_gpu_title.setText(
            _fallback_text(texts, "settings_section_model_gpu", "模型与 GPU", "Model & GPU")
        )
        self.section_paths_title.setText(
            _fallback_text(texts, "settings_section_paths", "路径管理", "Paths")
        )
        self.runtime_status_title.setText(_fallback_text(texts, "settings_runtime_status", "当前运行状态", "Runtime"))
        self.search_telemetry_title.setText(
            _fallback_text(texts, "search_telemetry_panel_title", "截图搜索诊断", "Screenshot Search Stats")
        )
        self.btn_refresh_search_telemetry.setText(
            texts.get("search_telemetry_panel_refresh", "Refresh")
        )
        self.label_fps.setText(texts["setting_fps"])
        current_mode = self.get_sampling_fps_mode()
        self.input_sampling_fps_mode.blockSignals(True)
        self.input_sampling_fps_mode.clear()
        self.input_sampling_fps_mode.addItem(texts["setting_sampling_fps_mode_fixed"], "fixed")
        self.input_sampling_fps_mode.addItem(texts["setting_sampling_fps_mode_dynamic"], "dynamic")
        restore_index = self.input_sampling_fps_mode.findData(current_mode)
        self.input_sampling_fps_mode.setCurrentIndex(0 if restore_index < 0 else restore_index)
        self.input_sampling_fps_mode.blockSignals(False)
        self.input_sampling_fps_rules.setPlaceholderText(texts["setting_sampling_fps_rules_placeholder"])
        self.btn_edit_sampling_rules.setText(texts["setting_sampling_fps_rules_edit"])
        self.refresh_sampling_rules_summary()
        self.label_lance_ann_enabled.setText(texts["setting_lance_ann_enabled"])
        current_lance_ann = self.input_lance_ann_enabled.currentData()
        self.input_lance_ann_enabled.blockSignals(True)
        self.input_lance_ann_enabled.clear()
        self.input_lance_ann_enabled.addItem(texts["setting_lance_ann_enabled_option_off"], False)
        self.input_lance_ann_enabled.addItem(texts["setting_lance_ann_enabled_option_on"], True)
        restore_ann = self.input_lance_ann_enabled.findData(current_lance_ann)
        self.input_lance_ann_enabled.setCurrentIndex(0 if restore_ann < 0 else restore_ann)
        self.input_lance_ann_enabled.blockSignals(False)
        self.label_frame_neighbor_rerank_enabled.setText(texts["setting_frame_neighbor_rerank_enabled"])
        self.label_frame_neighbor_rerank_top_n.setText(texts["setting_frame_neighbor_rerank_top_n"])
        self.label_frame_neighbor_rerank_window.setText(texts["setting_frame_neighbor_rerank_window"])
        self.label_image_pixel_rerank_top_n.setText(texts["setting_image_pixel_rerank_top_n"])
        self.label_image_pixel_rerank_probe_mode.setText(texts["setting_image_pixel_rerank_probe_mode"])
        self.label_image_pixel_rerank_time_window_sec.setText(texts["setting_image_pixel_rerank_time_window_sec"])
        self.label_image_pixel_rerank_probe_step_sec.setText(texts["setting_image_pixel_rerank_probe_step_sec"])
        self.label_image_search_fetch_multiplier.setText(texts["setting_image_search_fetch_multiplier"])
        self.label_preview_seconds.setText(texts["setting_preview_seconds"])
        self.label_thumb_width.setText(texts["setting_thumb_width"])
        self.label_thumb_height.setText(texts["setting_thumb_height"])
        self.label_export_video_silent.setText(texts["setting_export_video_silent"])
        self.label_embedding_batch_size.setText(texts["setting_embedding_batch_size"])
        self.label_indexing_video_workers.setText(texts["setting_indexing_video_workers"])
        self.label_chunk_policy.setText(texts["setting_chunk_policy"])
        self.label_similarity_threshold.setText(texts["setting_similarity_threshold"])
        self.label_min_chunk_size.setText(texts["setting_min_chunk_size"])
        self.label_min_chunk_duration.setText(texts["setting_min_chunk_duration"])
        self.label_prefer_gpu.setText(texts["setting_prefer_gpu"])
        self.label_inference_ep.setText(texts["setting_inference_ep"])
        self.label_experimental_hw_decode.setText(texts["setting_experimental_hw_decode"])
        self.label_gpu_probe_unknown_keep_gpu.setText(texts["setting_gpu_probe_unknown_keep_gpu"])
        self.label_auto_cleanup_missing_files.setText(texts["setting_auto_cleanup_missing_files"])
        self.label_close_window_action.setText(texts["setting_close_window_action"])
        self.label_agent_api_enabled.setText(texts["setting_agent_api_enabled"])
        self.label_team_mode.setText(
            texts.get(
                "setting_share_mode",
                texts.get("setting_team_mode", "搜索接口"),
            )
        )
        current_team_mode = self.input_team_mode.currentData()
        self.input_team_mode.blockSignals(True)
        self.input_team_mode.clear()
        self.input_team_mode.addItem(
            texts.get("setting_team_mode_off", "关闭"), "off"
        )
        self.input_team_mode.addItem(
            texts.get("setting_team_mode_agent", "本机 Agent API"), "agent"
        )
        self.input_team_mode.addItem(
            texts.get("setting_team_mode_server", "本机作为服务机"), "server"
        )
        self.input_team_mode.addItem(
            texts.get("setting_team_mode_client", "本机作为用户机"), "client"
        )
        restore_team = self.input_team_mode.findData(current_team_mode)
        self.input_team_mode.setCurrentIndex(0 if restore_team < 0 else restore_team)
        self.input_team_mode.blockSignals(False)
        self.btn_copy_agent_api_url.setText(texts["setting_agent_api_copy_url"])
        self.btn_copy_agent_starter.setText(texts["setting_agent_api_copy_starter"])
        self.btn_copy_mcp_config.setText(texts["setting_agent_api_copy_mcp"])
        self.btn_copy_team_share_url.setText(
            texts.get("setting_agent_api_copy_url", texts.get("copy", "复制"))
        )
        self.btn_edit_team_client_url.setText(
            texts.get("setting_team_edit_client_url", "编辑服务地址")
        )
        self.label_mobile_bridge.setText(texts.get("mobile_bridge_toggle_label", "手机上传"))
        self.btn_mobile_qr.setText(texts.get("mobile_bridge_qr", "二维码"))
        self.hint_mobile_bridge.setText(texts.get("mobile_bridge_settings_hint", ""))
        self.mobile_bridge_row.setToolTip(texts.get("mobile_bridge_settings_hint", ""))
        current_agent_api_enabled = self.input_agent_api_enabled.currentData()
        self.input_agent_api_enabled.blockSignals(True)
        self.input_agent_api_enabled.clear()
        self.input_agent_api_enabled.addItem(texts["setting_agent_api_enabled_option_off"], False)
        self.input_agent_api_enabled.addItem(texts["setting_agent_api_enabled_option_on"], True)
        restore_index = self.input_agent_api_enabled.findData(current_agent_api_enabled)
        self.input_agent_api_enabled.setCurrentIndex(0 if restore_index < 0 else restore_index)
        self.input_agent_api_enabled.blockSignals(False)
        self.label_active_model_profile.setText(
            _fallback_text(texts, "setting_active_model_profile", "当前模型", "Active Model")
        )
        self.btn_manage_model_profile.setText(
            texts.get("setting_model_profile_manage", "管理")
        )
        self.model_profile_dialog.setWindowTitle(
            _fallback_text(texts, "setting_active_model_profile", "当前模型", "Active Model")
        )
        current_chunk_policy = self.input_chunk_policy.currentData()
        self.input_chunk_policy.blockSignals(True)
        self.input_chunk_policy.clear()
        self.input_chunk_policy.addItem(texts["setting_chunk_policy_balanced"], "balanced")
        self.input_chunk_policy.addItem(texts["setting_chunk_policy_sensitive"], "sensitive")
        self.input_chunk_policy.addItem(texts["setting_chunk_policy_stable"], "stable")
        self.input_chunk_policy.addItem(texts["setting_chunk_policy_custom"], "custom")
        restore_index = self.input_chunk_policy.findData(current_chunk_policy)
        self.input_chunk_policy.setCurrentIndex(0 if restore_index < 0 else restore_index)
        self.input_chunk_policy.blockSignals(False)
        current_prefer_gpu = self.input_prefer_gpu.currentData()
        self.input_prefer_gpu.blockSignals(True)
        self.input_prefer_gpu.clear()
        self.input_prefer_gpu.addItem(texts["setting_prefer_gpu_option_gpu"], True)
        self.input_prefer_gpu.addItem(texts["setting_prefer_gpu_option_cpu"], False)
        restore_index = self.input_prefer_gpu.findData(current_prefer_gpu)
        self.input_prefer_gpu.setCurrentIndex(0 if restore_index < 0 else restore_index)
        self.input_prefer_gpu.blockSignals(False)
        current_inference_ep = self.input_inference_ep.currentData()
        self.input_inference_ep.blockSignals(True)
        self.input_inference_ep.clear()
        self.input_inference_ep.addItem(texts["setting_inference_ep_option_auto"], "auto")
        self.input_inference_ep.addItem(texts["setting_inference_ep_option_cuda"], "cuda")
        self.input_inference_ep.addItem(texts["setting_inference_ep_option_dml"], "dml")
        self.input_inference_ep.addItem(texts["setting_inference_ep_option_cpu"], "cpu")
        restore_ep = self.input_inference_ep.findData(current_inference_ep)
        self.input_inference_ep.setCurrentIndex(0 if restore_ep < 0 else restore_ep)
        self.input_inference_ep.blockSignals(False)
        current_experimental_hw_decode = self.input_experimental_hw_decode.currentData()
        self.input_experimental_hw_decode.blockSignals(True)
        self.input_experimental_hw_decode.clear()
        self.input_experimental_hw_decode.addItem(texts["setting_experimental_hw_decode_option_off"], False)
        self.input_experimental_hw_decode.addItem(texts["setting_experimental_hw_decode_option_on"], True)
        restore_hw_index = self.input_experimental_hw_decode.findData(current_experimental_hw_decode)
        self.input_experimental_hw_decode.setCurrentIndex(0 if restore_hw_index < 0 else restore_hw_index)
        self.input_experimental_hw_decode.blockSignals(False)
        current_gpu_probe_unknown_keep_gpu = self.input_gpu_probe_unknown_keep_gpu.currentData()
        self.input_gpu_probe_unknown_keep_gpu.blockSignals(True)
        self.input_gpu_probe_unknown_keep_gpu.clear()
        self.input_gpu_probe_unknown_keep_gpu.addItem(texts["setting_gpu_probe_unknown_keep_gpu_option_off"], False)
        self.input_gpu_probe_unknown_keep_gpu.addItem(texts["setting_gpu_probe_unknown_keep_gpu_option_on"], True)
        restore_index = self.input_gpu_probe_unknown_keep_gpu.findData(current_gpu_probe_unknown_keep_gpu)
        self.input_gpu_probe_unknown_keep_gpu.setCurrentIndex(0 if restore_index < 0 else restore_index)
        self.input_gpu_probe_unknown_keep_gpu.blockSignals(False)
        current_auto_cleanup_missing_files = self.input_auto_cleanup_missing_files.currentData()
        self.input_auto_cleanup_missing_files.blockSignals(True)
        self.input_auto_cleanup_missing_files.clear()
        self.input_auto_cleanup_missing_files.addItem(texts["setting_auto_cleanup_missing_files_option_off"], False)
        self.input_auto_cleanup_missing_files.addItem(texts["setting_auto_cleanup_missing_files_option_on"], True)
        restore_index = self.input_auto_cleanup_missing_files.findData(current_auto_cleanup_missing_files)
        self.input_auto_cleanup_missing_files.setCurrentIndex(0 if restore_index < 0 else restore_index)
        self.input_auto_cleanup_missing_files.blockSignals(False)
        current_close_window_action = self.input_close_window_action.currentData()
        self.input_close_window_action.blockSignals(True)
        self.input_close_window_action.clear()
        self.input_close_window_action.addItem(texts["setting_close_window_action_exit"], "exit")
        self.input_close_window_action.addItem(texts["setting_close_window_action_tray"], "tray")
        restore_index = self.input_close_window_action.findData(current_close_window_action)
        self.input_close_window_action.setCurrentIndex(0 if restore_index < 0 else restore_index)
        self.input_close_window_action.blockSignals(False)
        current_export_video_silent = self.input_export_video_silent.currentData()
        self.input_export_video_silent.blockSignals(True)
        self.input_export_video_silent.clear()
        self.input_export_video_silent.addItem(texts["setting_export_video_silent_option_off"], False)
        self.input_export_video_silent.addItem(texts["setting_export_video_silent_option_on"], True)
        restore_index = self.input_export_video_silent.findData(current_export_video_silent)
        self.input_export_video_silent.setCurrentIndex(0 if restore_index < 0 else restore_index)
        self.input_export_video_silent.blockSignals(False)
        current_neighbor_rerank_enabled = self.input_frame_neighbor_rerank_enabled.currentData()
        self.input_frame_neighbor_rerank_enabled.blockSignals(True)
        self.input_frame_neighbor_rerank_enabled.clear()
        self.input_frame_neighbor_rerank_enabled.addItem(texts["setting_frame_neighbor_rerank_enabled_option_off"], False)
        self.input_frame_neighbor_rerank_enabled.addItem(texts["setting_frame_neighbor_rerank_enabled_option_on"], True)
        restore_index = self.input_frame_neighbor_rerank_enabled.findData(current_neighbor_rerank_enabled)
        self.input_frame_neighbor_rerank_enabled.setCurrentIndex(0 if restore_index < 0 else restore_index)
        self.input_frame_neighbor_rerank_enabled.blockSignals(False)
        current_image_pixel_probe_mode = self.input_image_pixel_rerank_probe_mode.currentData()
        self.input_image_pixel_rerank_probe_mode.blockSignals(True)
        self.input_image_pixel_rerank_probe_mode.clear()
        self.input_image_pixel_rerank_probe_mode.addItem(texts["setting_image_pixel_rerank_probe_mode_index"], "index")
        self.input_image_pixel_rerank_probe_mode.addItem(texts["setting_image_pixel_rerank_probe_mode_fixed"], "fixed")
        restore_index = self.input_image_pixel_rerank_probe_mode.findData(current_image_pixel_probe_mode)
        self.input_image_pixel_rerank_probe_mode.setCurrentIndex(0 if restore_index < 0 else restore_index)
        self.input_image_pixel_rerank_probe_mode.blockSignals(False)
        self.label_data_root.setText(texts["setting_data_root"])
        self.btn_browse_data_root.setText(texts["browse_data_root"])
        self.btn_browse_ffmpeg_path.setText(texts["browse_file"])
        self.btn_browse_model_dir.setText(texts["browse_folder"])
        self.btn_migrate_model_dir.setText(texts["migrate_model_root"])
        self.label_legacy_migration.setText(
            texts.get("setting_legacy_migration", "遗留索引")
        )
        self.btn_migrate_legacy_index.setText(
            texts.get("legacy_migration_run", "迁移遗留索引")
        )
        self.hint_legacy_migration.setText(
            texts.get(
                "setting_legacy_migration_hint",
                "将旧版 npy/faiss 导入 Lance（无需整库重算）。新用户一般无需操作。",
            )
        )
        self.lbl_legacy_migration_status.setText(
            texts.get("legacy_migration_status_ready", "当前已是最新结构。")
        )
        self.label_pc_migrate.setText(
            texts.get("setting_pc_migrate", "换机迁移")
        )
        self.btn_export_pc_migrate.setText(
            texts.get("pc_migrate_export", "导出迁移包")
        )
        self.btn_import_pc_migrate.setText(
            texts.get("pc_migrate_import", "导入迁移包")
        )
        self.hint_pc_migrate.setText(
            texts.get(
                "setting_pc_migrate_hint",
                "把应用数据目录导出到U盘/网盘，再到新电脑导入。不含模型；导入后可重绑视频库路径。",
            )
        )
        self.btn_download_runtime_resources.setText(texts.get("import_runtime_resources", texts["download_models"]))
        self.btn_rediscover_models.setText(
            texts.get("model_rediscover", texts.get("model_scan_model_dir", "重新探测模型"))
        )
        self.btn_rediscover_models.setToolTip(
            texts.get(
                "model_rediscover_hint",
                "扫描模型目录，把磁盘上已有的完整模型包重新登记到切换列表。",
            )
        )
        self.btn_remove_model_profile.setText(
            texts.get("remove_model_profile", "Remove Current Model")
        )
        self.btn_cleanup_old_data_root.setText(texts["cleanup_old_data_root"])
        self.btn_cleanup_old_model_dir.setText(texts["cleanup_old_model_dir"])
        self.label_ffmpeg_path.setText(texts["setting_ffmpeg_path"])
        self.label_model_dir.setText(texts["setting_model_dir"])
        self.hint_fps.setText(texts["setting_fps_hint"])
        self.hint_sampling_fps_mode.setText(texts["setting_sampling_fps_mode_hint"])
        self.hint_sampling_fps_rules.setText(texts["setting_sampling_fps_rules_hint"])
        self.hint_sampling_fps_preview.setText(texts["setting_sampling_fps_preview"])
        self.hint_lance_ann_enabled.setText(texts["setting_lance_ann_enabled_hint"])
        self.hint_frame_neighbor_rerank_enabled.setText(texts["setting_frame_neighbor_rerank_enabled_hint"])
        self.hint_frame_neighbor_rerank_top_n.setText(texts["setting_frame_neighbor_rerank_top_n_hint"])
        self.hint_frame_neighbor_rerank_window.setText(texts["setting_frame_neighbor_rerank_window_hint"])
        self.hint_image_pixel_rerank_top_n.setText(texts["setting_image_pixel_rerank_top_n_hint"])
        self.hint_image_pixel_rerank_probe_mode.setText(texts["setting_image_pixel_rerank_probe_mode_hint"])
        self.hint_image_pixel_rerank_time_window_sec.setText(texts["setting_image_pixel_rerank_time_window_sec_hint"])
        self.hint_image_pixel_rerank_probe_step_sec.setText(texts["setting_image_pixel_rerank_probe_step_sec_hint"])
        self.hint_image_search_fetch_multiplier.setText(texts["setting_image_search_fetch_multiplier_hint"])
        self.hint_preview_seconds.setText(texts["setting_preview_seconds_hint"])
        self.hint_thumb_width.setText(texts["setting_thumb_width_hint"])
        self.hint_thumb_height.setText(texts["setting_thumb_height_hint"])
        self.hint_export_video_silent.setText(texts["setting_export_video_silent_hint"])
        self.hint_embedding_batch_size.setText(texts["setting_embedding_batch_size_hint"])
        self.hint_indexing_video_workers.setText(texts["setting_indexing_video_workers_hint"])
        self.hint_chunk_policy.setText(texts["setting_chunk_policy_hint"])
        self._refresh_chunk_advanced_visibility()
        self.hint_similarity_threshold.setText(texts["setting_similarity_threshold_hint"])
        self.hint_min_chunk_size.setText(texts["setting_min_chunk_size_hint"])
        self.hint_min_chunk_duration.setText(texts["setting_min_chunk_duration_hint"])
        self.hint_prefer_gpu.setText(texts["setting_prefer_gpu_hint"])
        self.hint_inference_ep.setText(texts["setting_inference_ep_hint"])
        self.hint_experimental_hw_decode.setText(texts["setting_experimental_hw_decode_hint"])
        self.hint_gpu_probe_unknown_keep_gpu.setText(texts["setting_gpu_probe_unknown_keep_gpu_hint"])
        self.hint_auto_cleanup_missing_files.setText(texts["setting_auto_cleanup_missing_files_hint"])
        self.hint_close_window_action.setText(texts["setting_close_window_action_hint"])
        self.hint_agent_api_enabled.setText(texts["setting_agent_api_enabled_hint"])
        self.hint_team_mode.setText(
            texts.get(
                "setting_share_mode_hint",
                texts.get(
                    "setting_team_mode_hint",
                    "关闭 / 本机 Agent API / 服务机 / 用户机。选用户机会弹出地址框；保存设置后才生效。",
                ),
            )
        )
        self.hint_active_model_profile.setText(
            _fallback_text(
                texts,
                "setting_active_model_profile_hint",
                "切换后将使用该模型独立的数据目录与模型资源目录。",
                "Switching changes both model resources and model-scoped data paths.",
            )
        )
        self.label_cloud_vl_enabled.setText(
            _fallback_text(texts, "setting_cloud_vl_enabled", "云嵌入备选", "Cloud embedding")
        )
        self.label_cloud_vl_api_key.setText(
            _fallback_text(texts, "setting_cloud_vl_api_key", "云嵌入 API Key", "Cloud embedding API key")
        )
        self.label_cloud_vl_dimension.setText(
            _fallback_text(texts, "setting_cloud_vl_dimension", "云嵌入维度", "Cloud embedding dimension")
        )
        self.hint_cloud_vl_enabled.setText(
            texts.get(
                "setting_cloud_vl_enabled_hint",
                "开启后，抽出的每一帧会以 JPEG 上传到你配置的云端计算向量。素材不再只留在本机。",
            )
        )
        self.hint_cloud_vl_api_key.setText(
            texts.get(
                "setting_cloud_vl_api_key_hint",
                "北京地域的 DashScope Key。留空则沿用理解设置里通义千问视觉的 Key。",
            )
        )
        self.input_cloud_vl_api_key.setPlaceholderText(
            texts.get("setting_cloud_vl_api_key_placeholder", "留空则沿用通义千问视觉 Key")
        )
        self.hint_cloud_vl_dimension.setText(
            texts.get(
                "setting_cloud_vl_dimension_hint",
                "写入该档案的向量维度，默认 2048。更改后是另一套空索引，需要重新同步。",
            )
        )
        current_cloud_enabled = self.input_cloud_vl_enabled.currentData()
        self.input_cloud_vl_enabled.blockSignals(True)
        self.input_cloud_vl_enabled.clear()
        self.input_cloud_vl_enabled.addItem(
            texts.get("setting_cloud_vl_enabled_option_off", "关闭"), False
        )
        self.input_cloud_vl_enabled.addItem(
            texts.get("setting_cloud_vl_enabled_option_on", "开启"), True
        )
        restore_cloud = self.input_cloud_vl_enabled.findData(current_cloud_enabled)
        self.input_cloud_vl_enabled.setCurrentIndex(0 if restore_cloud < 0 else restore_cloud)
        self.input_cloud_vl_enabled.blockSignals(False)
        current_cloud_dim = self.input_cloud_vl_dimension.currentData()
        self.input_cloud_vl_dimension.blockSignals(True)
        self.input_cloud_vl_dimension.clear()
        for dimension in (256, 512, 768, 1024, 1536, 2048, 2560):
            self.input_cloud_vl_dimension.addItem(str(dimension), dimension)
        restore_dim = self.input_cloud_vl_dimension.findData(current_cloud_dim)
        default_dim = self.input_cloud_vl_dimension.findData(2048)
        if restore_dim >= 0:
            self.input_cloud_vl_dimension.setCurrentIndex(restore_dim)
        elif default_dim >= 0:
            self.input_cloud_vl_dimension.setCurrentIndex(default_dim)
        self.input_cloud_vl_dimension.blockSignals(False)
        self.hint_data_root.setText(texts["setting_data_root_hint"])
        self.hint_ffmpeg_path.setText(texts["setting_ffmpeg_path_hint"])
        self.hint_ffmpeg_active.setText(texts["setting_ffmpeg_active"].format(path=texts["setting_ffmpeg_unknown"]))
        self.hint_inference_backend.setText(
            texts["setting_inference_backend"].format(backend=texts["setting_inference_uninitialized"])
        )
        self.hint_inference_backend.setProperty("state", "neutral")
        self.btn_show_runtime_diagnostics.setText(texts.get("setting_show_runtime_diagnostics", "Diagnostics"))
        self.btn_export_logs.setText(texts.get("setting_export_logs", "Export logs"))
        self.hint_gpu_runtime.setText(texts["setting_gpu_runtime_link_only"])
        self.hint_gpu_runtime.setOpenExternalLinks(True)
        self.hint_gpu_runtime.setTextFormat(Qt.RichText)
        self.hint_gpu_runtime.setTextInteractionFlags(Qt.TextBrowserInteraction)
        self.hint_gpu_runtime.setVisible(False)
        self.hint_model_dir.setText(texts["setting_model_dir_hint"])
        self.hint_legacy_migration.setText(
            texts.get(
                "setting_legacy_migration_hint",
                "将旧版 npy/faiss 导入 Lance（无需整库重算）。新用户一般无需操作。",
            )
        )
        self._update_sampling_mode_visibility()
        self._update_frame_neighbor_rerank_visibility()
        self._update_image_pixel_probe_mode_visibility()
        for label in [
            self.label_fps,
            self.label_lance_ann_enabled,
            self.label_frame_neighbor_rerank_enabled,
            self.label_frame_neighbor_rerank_top_n,
            self.label_frame_neighbor_rerank_window,
            self.label_image_pixel_rerank_top_n,
            self.label_image_pixel_rerank_probe_mode,
            self.label_image_pixel_rerank_time_window_sec,
            self.label_image_pixel_rerank_probe_step_sec,
            self.label_image_search_fetch_multiplier,
            self.label_preview_seconds,
            self.label_thumb_width,
            self.label_thumb_height,
            self.label_export_video_silent,
            self.label_embedding_batch_size,
            self.label_indexing_video_workers,
            self.label_chunk_policy,
            self.label_similarity_threshold,
            self.label_min_chunk_size,
            self.label_min_chunk_duration,
            self.label_prefer_gpu,
            self.label_inference_ep,
            self.label_experimental_hw_decode,
            self.label_gpu_probe_unknown_keep_gpu,
            self.label_auto_cleanup_missing_files,
            self.label_close_window_action,
            self.label_agent_api_enabled,
            self.label_team_mode,
            self.label_mobile_bridge,
            self.label_active_model_profile,
            self.label_data_root,
            self.label_ffmpeg_path,
            self.label_model_dir,
            self.label_legacy_migration,
            self.label_pc_migrate,
        ]:
            self._configure_setting_label(label)
            label.setProperty("detailActive", False)
            repolish_widget(label)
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
        self.runtime_status_ffmpeg.setText(ffmpeg_text or "")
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

    def _open_model_profile_actions(self) -> None:
        dialog = self.model_profile_dialog
        dialog.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, False)
        dialog.adjustSize()
        anchor = self.btn_manage_model_profile.mapToGlobal(self.btn_manage_model_profile.rect().bottomRight())
        dialog.move(anchor.x() - dialog.width(), anchor.y() + 6)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

