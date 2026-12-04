"""Create the settings shell, fields, and the cards stacked on the page."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ui.widgets.button_roles import set_button_role
from ui.widgets.components import (
    ClickableLabel,
    NoWheelComboBox,
    NoWheelDoubleSpinBox,
    NoWheelSpinBox,
    SettingDetailPopup,
)
from ui.widgets.layout import COMPONENT_SIZES
from ui.widgets.scaffold import PageScaffold, VSCard
from ui.widgets.settings.controls import (
    ElidedPathEdit,
    ModelProfileDisclosure,
    ToggleSwitch,
    _FIELD_WIDTH,
    _SettingsColumns,
    _SettingsStatusLabel,
    _ViewportWidthScrollArea,
    _compact_action_button,
)


class SettingsBuildMixin:
    """Builds the scroll shell, every input, and the cards on the page."""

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
        self.scroll.setObjectName("PageScroll")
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
        self.runtime_status_ffmpeg.setWordWrap(False)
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
        # Mode actions sit on this row, left of the circle disclosure.
        self.input_team_server_url.setParent(self)
        for copy_button in (
            self.btn_copy_agent_api_url,
            self.btn_copy_agent_starter,
            self.btn_copy_mcp_config,
        ):
            _compact_action_button(copy_button)
        set_button_role(self.btn_copy_agent_api_url, "AccentGhostButton")
        set_button_role(self.btn_copy_agent_starter, "SuccessGhostButton")
        set_button_role(self.btn_copy_mcp_config, "AccentGhostButton")
        self.share_agent_panel = QWidget()
        self.share_agent_panel.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        agent_panel_layout = QHBoxLayout(self.share_agent_panel)
        agent_panel_layout.setContentsMargins(0, 0, 0, 0)
        agent_panel_layout.setSpacing(8)
        agent_panel_layout.addWidget(self.btn_copy_agent_api_url)
        agent_panel_layout.addWidget(self.btn_copy_agent_starter)
        agent_panel_layout.addWidget(self.btn_copy_mcp_config)
        self.share_server_panel = QWidget()
        self.share_server_panel.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        server_panel_layout = QHBoxLayout(self.share_server_panel)
        server_panel_layout.setContentsMargins(0, 0, 0, 0)
        server_panel_layout.setSpacing(8)
        self.input_team_share_url = QLineEdit()
        self.input_team_share_url.setReadOnly(True)
        self.input_team_share_url.setPlaceholderText("http://192.168.1.5:8765")
        self.input_team_share_url.setMinimumWidth(0)
        self.input_team_share_url.setMaximumWidth(_FIELD_WIDTH)
        self.input_team_share_url.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed
        )
        self.input_team_share_url.textChanged.connect(self.input_team_share_url.setToolTip)
        self.btn_copy_team_share_url = QPushButton()
        set_button_role(self.btn_copy_team_share_url, "AccentGhostButton")
        _compact_action_button(self.btn_copy_team_share_url)
        server_panel_layout.addWidget(self.btn_copy_team_share_url, 0)
        server_panel_layout.addWidget(self.input_team_share_url, 0)
        self.share_client_panel = QWidget()
        self.share_client_panel.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        client_panel_layout = QHBoxLayout(self.share_client_panel)
        client_panel_layout.setContentsMargins(0, 0, 0, 0)
        client_panel_layout.setSpacing(8)
        self.lbl_team_client_url = QLabel()
        self.lbl_team_client_url.setObjectName("StatusHint")
        self.lbl_team_client_url.setWordWrap(False)
        self.lbl_team_client_url.setMinimumWidth(0)
        self.lbl_team_client_url.setMaximumWidth(180)
        self.lbl_team_client_url.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed
        )
        self.btn_edit_team_client_url = QPushButton()
        set_button_role(self.btn_edit_team_client_url, "AccentGhostButton", chrome="icon")
        _compact_action_button(self.btn_edit_team_client_url)
        client_panel_layout.addWidget(self.lbl_team_client_url, 0)
        client_panel_layout.addWidget(self.btn_edit_team_client_url, 0)
        self.share_mode_actions = QWidget()
        self.share_mode_actions.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        share_mode_actions_layout = QHBoxLayout(self.share_mode_actions)
        share_mode_actions_layout.setContentsMargins(0, 0, 0, 0)
        share_mode_actions_layout.setSpacing(8)
        share_mode_actions_layout.addWidget(self.share_agent_panel)
        share_mode_actions_layout.addWidget(self.share_server_panel)
        share_mode_actions_layout.addWidget(self.share_client_panel)
        self.share_mode_actions.hide()
        self.btn_share_mode_actions = ModelProfileDisclosure()
        self.btn_share_mode_actions.clicked.connect(self._toggle_share_mode_actions)
        self.btn_share_mode_actions.hide()
        self.input_team_bundle = QWidget()
        self.input_team_bundle.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        team_bundle_layout = QHBoxLayout(self.input_team_bundle)
        team_bundle_layout.setContentsMargins(0, 0, 0, 0)
        team_bundle_layout.setSpacing(8)
        team_field = QWidget()
        team_field.setFixedWidth(_FIELD_WIDTH)
        team_field.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        team_field_layout = QHBoxLayout(team_field)
        team_field_layout.setContentsMargins(0, 0, 0, 0)
        team_field_layout.setSpacing(8)
        team_field_layout.addWidget(self.btn_share_mode_actions, 0, Qt.AlignmentFlag.AlignVCenter)
        team_field_layout.addWidget(self.input_team_mode, 1)
        team_bundle_layout.addStretch(1)
        team_bundle_layout.addWidget(self.share_mode_actions, 0, Qt.AlignmentFlag.AlignVCenter)
        team_bundle_layout.addWidget(team_field, 0, Qt.AlignmentFlag.AlignVCenter)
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
        self.label_model_migrate = ClickableLabel()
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
        self.hint_model_migrate = QLabel()
        self.sampling_rule_rows = []
        self._setting_detail_bindings = []
        self._active_setting_label = None
        self.detail_popup = SettingDetailPopup()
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
        self.input_team_mode.setMinimumWidth(0)
        self.input_team_mode.setMaximumWidth(16777215)
        self.input_team_mode.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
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
        self.btn_browse_model_dir.setObjectName("AccentGhostButton")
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
        self.lbl_legacy_migration_status.setWordWrap(False)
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
        input_data_root_bundle_layout.addWidget(self.input_data_root, 0)
        self.btn_browse_data_root.hide()
        self.btn_browse_data_root.setParent(self)
        self.input_data_root.attach_browse(self.btn_browse_data_root.click)

        self.input_ffmpeg_path_bundle = QWidget()
        self.input_ffmpeg_path_bundle.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        input_ffmpeg_path_bundle_layout = QHBoxLayout(self.input_ffmpeg_path_bundle)
        input_ffmpeg_path_bundle_layout.setContentsMargins(0, 0, 0, 0)
        input_ffmpeg_path_bundle_layout.setSpacing(8)
        input_ffmpeg_path_bundle_layout.addStretch(1)
        input_ffmpeg_path_bundle_layout.addWidget(self.input_ffmpeg_path, 0)
        self.btn_browse_ffmpeg_path.hide()
        self.btn_browse_ffmpeg_path.setParent(self)
        self.input_ffmpeg_path.attach_browse(self.btn_browse_ffmpeg_path.click)

        self.input_model_dir_bundle = QWidget()
        self.input_model_dir_bundle.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        input_model_dir_bundle_layout = QHBoxLayout(self.input_model_dir_bundle)
        input_model_dir_bundle_layout.setContentsMargins(0, 0, 0, 0)
        input_model_dir_bundle_layout.setSpacing(8)
        input_model_dir_bundle_layout.addStretch(1)
        input_model_dir_bundle_layout.addWidget(self.input_model_dir, 0)
        self.btn_browse_model_dir.hide()
        self.btn_browse_model_dir.setParent(self)
        self.input_model_dir.attach_browse(self.btn_browse_model_dir.click)

        self.btn_migrate_model_dir.setFixedWidth(_FIELD_WIDTH)
        self.input_model_migrate_bundle = QWidget()
        self.input_model_migrate_bundle.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        model_migrate_bundle_layout = QHBoxLayout(self.input_model_migrate_bundle)
        model_migrate_bundle_layout.setContentsMargins(0, 0, 0, 0)
        model_migrate_bundle_layout.setSpacing(8)
        model_migrate_bundle_layout.addStretch(1)
        model_migrate_bundle_layout.addWidget(self.btn_migrate_model_dir, 0)

        self.input_legacy_migration_bundle = QWidget()
        self.input_legacy_migration_bundle.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        legacy_migration_bundle_layout = QHBoxLayout(self.input_legacy_migration_bundle)
        legacy_migration_bundle_layout.setContentsMargins(0, 0, 0, 0)
        legacy_migration_bundle_layout.setSpacing(8)
        legacy_migration_bundle_layout.addStretch(1)
        self.lbl_legacy_migration_status.setFixedWidth(_FIELD_WIDTH)
        self.btn_migrate_legacy_index.setFixedWidth(_FIELD_WIDTH)
        self.btn_migrate_legacy_index.hide()
        legacy_migration_bundle_layout.addWidget(self.lbl_legacy_migration_status, 0)
        legacy_migration_bundle_layout.addWidget(self.btn_migrate_legacy_index, 0)

        self.input_pc_migrate_bundle = QWidget()
        self.input_pc_migrate_bundle.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        pc_migrate_bundle_layout = QHBoxLayout(self.input_pc_migrate_bundle)
        pc_migrate_bundle_layout.setContentsMargins(0, 0, 0, 0)
        pc_migrate_bundle_layout.setSpacing(8)
        self.btn_open_pc_migrate = QPushButton()
        self.btn_open_pc_migrate.setObjectName("AccentGhostButton")
        self.btn_open_pc_migrate.setFixedWidth(_FIELD_WIDTH)
        self.btn_open_pc_migrate.setCursor(Qt.CursorShape.PointingHandCursor)
        pc_migrate_bundle_layout.addStretch(1)
        pc_migrate_bundle_layout.addWidget(self.btn_open_pc_migrate, 0)
        self.pc_migrate_dialog = self._make_settings_dialog("PcMigrateDialog")
        pc_migrate_dialog_layout = QVBoxLayout(self.pc_migrate_dialog)
        pc_migrate_dialog_layout.setContentsMargins(16, 16, 16, 16)
        pc_migrate_dialog_layout.setSpacing(8)
        pc_migrate_dialog_layout.addWidget(self.btn_export_pc_migrate)
        pc_migrate_dialog_layout.addWidget(self.btn_import_pc_migrate)
        self.btn_open_pc_migrate.clicked.connect(
            lambda: self._show_anchored_dialog(self.pc_migrate_dialog, self.btn_open_pc_migrate)
        )
        self.btn_export_pc_migrate.clicked.connect(self.pc_migrate_dialog.hide)
        self.btn_import_pc_migrate.clicked.connect(self.pc_migrate_dialog.hide)

        self.input_active_model_profile_bundle = QWidget()
        self.input_active_model_profile_bundle.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        active_model_profile_bundle_layout = QHBoxLayout(self.input_active_model_profile_bundle)
        active_model_profile_bundle_layout.setContentsMargins(0, 0, 0, 0)
        active_model_profile_bundle_layout.setSpacing(8)
        self.input_active_model_profile.setMinimumWidth(0)
        self.input_active_model_profile.setMaximumWidth(16777215)
        self.input_active_model_profile.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self.btn_manage_model_profile = ModelProfileDisclosure()
        set_button_role(self.btn_rediscover_models, "GhostButton")
        set_button_role(self.btn_download_runtime_resources, "GhostButton")
        set_button_role(self.btn_remove_model_profile, "DangerGhostButton")
        self.model_profile_actions = QWidget()
        self.model_profile_actions.setSizePolicy(
            QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed
        )
        model_profile_actions_layout = QHBoxLayout(self.model_profile_actions)
        model_profile_actions_layout.setContentsMargins(0, 0, 0, 0)
        model_profile_actions_layout.setSpacing(8)
        for action_button in (
            self.btn_rediscover_models,
            self.btn_download_runtime_resources,
            self.btn_remove_model_profile,
        ):
            model_profile_actions_layout.addWidget(action_button)
        self.model_profile_actions.hide()
        self.btn_manage_model_profile.clicked.connect(self._toggle_model_profile_actions)
        model_field = QWidget()
        model_field.setFixedWidth(_FIELD_WIDTH)
        model_field.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        model_field_layout = QHBoxLayout(model_field)
        model_field_layout.setContentsMargins(0, 0, 0, 0)
        model_field_layout.setSpacing(8)
        model_field_layout.addWidget(self.btn_manage_model_profile, 0, Qt.AlignmentFlag.AlignVCenter)
        model_field_layout.addWidget(self.input_active_model_profile, 1)
        active_model_profile_bundle_layout.addStretch(1)
        active_model_profile_bundle_layout.addWidget(
            self.model_profile_actions, 0, Qt.AlignmentFlag.AlignVCenter
        )
        active_model_profile_bundle_layout.addWidget(model_field, 0, Qt.AlignmentFlag.AlignVCenter)

        for hint_label in (
            self.hint_sampling_fps_mode,
            self.hint_sampling_fps_rules,
            self.hint_sampling_fps_preview,
        ):
            hint_label.setObjectName("StatusHint")
            hint_label.setWordWrap(True)
        self.sampling_rules_summary.setObjectName("StatusHint")
        self.sampling_rules_summary.setWordWrap(False)

        for field in (self.input_sampling_fps_mode, self.input_fps, self.sampling_rules_summary):
            field.setParent(self)
            field.hide()
        self.btn_edit_sampling_rules.setParent(self)
        self.btn_edit_sampling_rules.setObjectName("AccentGhostButton")
        self.btn_edit_sampling_rules.hide()
        self.input_sampling_fps_rules.hide()
        self.btn_open_sampling = QPushButton()
        self.btn_open_sampling.setObjectName("AccentGhostButton")
        self.btn_open_sampling.setFixedWidth(_FIELD_WIDTH)
        self.btn_open_sampling.setCursor(Qt.CursorShape.PointingHandCursor)
        self.input_sampling_bundle = QWidget()
        self.input_sampling_bundle.setObjectName("SamplingBundle")
        self.input_sampling_bundle.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        sampling_bundle_layout = QHBoxLayout(self.input_sampling_bundle)
        sampling_bundle_layout.setContentsMargins(0, 0, 0, 0)
        sampling_bundle_layout.addStretch(1)
        sampling_bundle_layout.addWidget(self.btn_open_sampling, 0)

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
        self.input_fps.valueChanged.connect(self._refresh_sampling_row_label)
        self.input_frame_neighbor_rerank_enabled.currentIndexChanged.connect(
            self._handle_frame_neighbor_rerank_enabled_changed
        )
        self.input_image_pixel_rerank_probe_mode.currentIndexChanged.connect(
            self._handle_image_pixel_probe_mode_changed
        )
        self._update_sampling_mode_visibility()
        self._update_frame_neighbor_rerank_visibility()
        self._update_image_pixel_probe_mode_visibility()
