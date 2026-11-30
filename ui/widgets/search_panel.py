"""Local search panel with image/text query tabs and shared scope + mobile upload."""


from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QTabWidget,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ui.widgets.button_roles import set_button_role
from ui.widgets.layout import (
    COMPONENT_SIZES,
    compute_search_panel_width,
)
from ui.widgets.scaffold import VSCard
from ui.widgets.search_compose_form import SearchComposeFormWidget
from ui.widgets.search_presets_bar import SearchPresetsBar
from ui.widgets.styles import repolish_widget
from ui.widgets.tag_search_form import TagSearchForm, _StripHint

from ui.widgets.search_query_widgets import (
    ImageQueryThumb,
    SearchScopeSelect,
    _ElidedHint,
    _ElidedPathLabel,
)



class SearchPanel(VSCard):
    TAB_IMAGE = 0
    TAB_TEXT = 1
    TAB_COMPOSE = 2
    TAB_DIALOGUE = 3

    def __init__(self, parent=None):
        card_margin = int(COMPONENT_SIZES.get("search_panel_card_margin", 8))
        card_margin_v = int(COMPONENT_SIZES.get("search_panel_card_margin_v", 4))
        row_spacing = int(COMPONENT_SIZES.get("search_panel_block_gap", 4))
        super().__init__(
            parent,
            margins=(card_margin, card_margin_v, card_margin, card_margin_v),
            spacing=row_spacing,
        )
        layout = self.content_layout
        layout.setSpacing(row_spacing)

        self._sp_combo_width = int(COMPONENT_SIZES.get("search_option_combo_width", 96))
        self._sp_scope_select_width = int(COMPONENT_SIZES.get("search_scope_select_width", 120))
        self._sp_field_label_width = int(COMPONENT_SIZES.get("search_field_label_width", 96))
        self._sp_field_gap = int(COMPONENT_SIZES.get("search_field_gap", 4))
        self._sp_group_gap = int(COMPONENT_SIZES.get("search_controls_group_gap", 12))
        self._sp_group1_width = self._sp_field_label_width + self._sp_field_gap + self._sp_scope_select_width
        self._sp_combo_policy = QSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

        self._init_search_query_inputs()
        self._init_search_mode_controls()
        self._assemble_search_filters_and_layout(layout)

    @staticmethod
    def _configure_field_label(label: QLabel) -> None:
        # Size to text; do not lock a fixed px width (EN "Search scope" needs ~90px).
        label.setMinimumWidth(0)
        label.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

    @staticmethod
    def _configure_field_group(container: QWidget, *, width: int) -> None:
        container.setMinimumWidth(width)
        container.setSizePolicy(
            QSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        )

    def _init_search_query_inputs(self):
        self.img_label = ImageQueryThumb()
        self.lbl_image_path = _ElidedPathLabel()
        self.img_label._path_label = self.lbl_image_path
        self._image_query_slot = QWidget()
        image_slot_row = QHBoxLayout(self._image_query_slot)
        image_slot_row.setContentsMargins(0, 0, 0, 0)
        image_slot_row.setSpacing(8)
        image_slot_row.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        image_slot_row.addWidget(self.img_label, 1)
        image_slot_row.addWidget(self.lbl_image_path, 1)

        self.text_search = QTextEdit()
        self.text_search.setObjectName("SearchInput")
        self.text_search.setFixedHeight(32)
        self.text_search.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.text_search.setAcceptRichText(False)

        self.lbl_active_model = _ElidedHint()
        self.lbl_cloud_embedding = QLabel()
        self.lbl_cloud_embedding.setObjectName("StatusHint")
        self.lbl_cloud_embedding.setProperty("state", "warn")
        self.lbl_cloud_embedding.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.lbl_cloud_embedding.setFixedHeight(20)
        self.lbl_cloud_embedding.hide()

        self.lbl_text_model_hint = _StripHint(self, self.text_search)
        self.lbl_text_model_hint.setObjectName("StatusHint")

        self.dialogue_search = QTextEdit()
        self.dialogue_search.setObjectName("SearchInput")
        self.dialogue_search.setFixedHeight(32)
        self.dialogue_search.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.dialogue_search.setAcceptRichText(False)

        self.lbl_dialogue_hint = _StripHint(self, self.dialogue_search)
        self.lbl_dialogue_hint.setObjectName("StatusHint")

        self.tags_form = TagSearchForm()
        self.tags_search = self.tags_form.tags_search
        self.tag_suggest_chosen = self.tags_form.suggestion_activated
        self.tag_search_activate = self.tags_form.activate_search
        self.tag_selection_changed = self.tags_form.selection_changed

        self.lbl_tags_hint = self.tags_form.hint_label



    def _init_search_mode_controls(self):
        self._sp_mode_combo_width = max(self._sp_combo_width, int(COMPONENT_SIZES.get("search_image_mode_combo_width", 108)))
        self._sp_mode_cluster_width = self._sp_field_label_width + self._sp_field_gap + self._sp_mode_combo_width
        # Stack/cluster slightly taller than the combo so QStackedWidget does not clip borders.
        self._sp_options_row_height = int(COMPONENT_SIZES.get("search_image_options_row_height", 36))
        # Leave ~4px vertical slack in the row so the 1px bottom border is not clipped.
        self._sp_options_combo_height = max(28, self._sp_options_row_height - 4)

        self.search_mode_label = QLabel()
        self.search_mode_label.setObjectName("InlineFieldLabel")
        self._configure_field_label(self.search_mode_label)
        self.search_mode = QComboBox()
        self.search_mode.setObjectName("SearchModeSelect")
        self.search_mode.setFixedWidth(self._sp_mode_combo_width)
        self.search_mode.setFixedHeight(self._sp_options_combo_height)
        self.search_mode.setSizePolicy(self._sp_combo_policy)

        self.text_search_enhance_label = QLabel()
        self.text_search_enhance_label.setObjectName("InlineFieldLabel")
        self._configure_field_label(self.text_search_enhance_label)
        self._sp_enhance_combo_width = max(64, min(72, self._sp_mode_combo_width - 28))
        self.text_search_enhance = QComboBox()
        self.text_search_enhance.setObjectName("SearchModeSelect")
        self.text_search_enhance.setFixedWidth(self._sp_enhance_combo_width)
        self.text_search_enhance.setFixedHeight(self._sp_options_combo_height)
        self.text_search_enhance.setSizePolicy(self._sp_combo_policy)

        self.text_granularity_cluster = QWidget()
        text_granularity_row = QHBoxLayout(self.text_granularity_cluster)
        text_granularity_row.setContentsMargins(0, 2, 0, 2)
        text_granularity_row.setSpacing(self._sp_field_gap)
        text_granularity_row.addWidget(self.search_mode_label, 0)
        text_granularity_row.addWidget(self.search_mode, 0)
        text_granularity_row.addSpacing(self._sp_group_gap)
        text_granularity_row.addWidget(self.text_search_enhance_label, 0)
        text_granularity_row.addWidget(self.text_search_enhance, 0)
        text_granularity_row.addStretch(1)
        text_options_width = (
            self._sp_field_label_width
            + self._sp_field_gap
            + self._sp_mode_combo_width
            + self._sp_group_gap
            + self._sp_field_label_width
            + self._sp_field_gap
            + self._sp_enhance_combo_width
        )
        self._text_options_width_with_enhance = text_options_width
        self._text_options_width_mode_only = self._sp_mode_cluster_width
        self._configure_field_group(self.text_granularity_cluster, width=text_options_width)
        self.text_granularity_cluster.setFixedHeight(self._sp_options_row_height)
        self.search_granularity_cluster = self.text_granularity_cluster

        self.image_search_mode_label = QLabel()
        self.image_search_mode_label.setObjectName("InlineFieldLabel")
        self._configure_field_label(self.image_search_mode_label)
        self.image_search_mode = QComboBox()
        self.image_search_mode.setObjectName("SearchModeSelect")
        self.image_search_mode.setFixedWidth(self._sp_mode_combo_width)
        self.image_search_mode.setFixedHeight(self._sp_options_combo_height)
        self.image_search_mode.setSizePolicy(self._sp_combo_policy)
        self.image_search_mode_cluster = QWidget()
        image_mode_row = QHBoxLayout(self.image_search_mode_cluster)
        image_mode_row.setContentsMargins(0, 2, 0, 2)
        image_mode_row.setSpacing(self._sp_field_gap)
        image_mode_row.addWidget(self.image_search_mode_label, 0)
        image_mode_row.addWidget(self.image_search_mode, 0)
        image_mode_row.addStretch(1)
        self._configure_field_group(
            self.image_search_mode_cluster,
            width=self._sp_mode_cluster_width,
        )
        self.image_search_mode_cluster.setFixedHeight(self._sp_options_row_height)

        self.search_mode_options_stack = QStackedWidget()
        self.search_mode_options_stack.setObjectName("SearchModeOptionsStack")
        self.search_mode_options_stack.setFixedHeight(self._sp_options_row_height)
        self.search_mode_options_stack.setSizePolicy(
            QSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        )
        self.dialogue_search_mode_label = QLabel()
        self.dialogue_search_mode_label.setObjectName("InlineFieldLabel")
        self._configure_field_label(self.dialogue_search_mode_label)
        self.dialogue_search_mode = QComboBox()
        self.dialogue_search_mode.setObjectName("SearchModeSelect")
        self.dialogue_search_mode.setFixedWidth(self._sp_mode_combo_width)
        self.dialogue_search_mode.setFixedHeight(self._sp_options_combo_height)
        self.dialogue_search_mode.setSizePolicy(self._sp_combo_policy)
        self.dialogue_search_mode_cluster = QWidget()
        dialogue_mode_row = QHBoxLayout(self.dialogue_search_mode_cluster)
        dialogue_mode_row.setContentsMargins(0, 2, 0, 2)
        dialogue_mode_row.setSpacing(self._sp_field_gap)
        dialogue_mode_row.addWidget(self.dialogue_search_mode_label, 0)
        dialogue_mode_row.addWidget(self.dialogue_search_mode, 0)
        dialogue_mode_row.addStretch(1)
        self._configure_field_group(self.dialogue_search_mode_cluster, width=self._sp_mode_cluster_width)
        self.dialogue_search_mode_cluster.setFixedHeight(self._sp_options_row_height)

        self.search_mode_options_stack.addWidget(self.text_granularity_cluster)
        self.search_mode_options_stack.addWidget(self.image_search_mode_cluster)
        self.search_mode_options_placeholder = QWidget()
        self.search_mode_options_stack.addWidget(self.search_mode_options_placeholder)
        self.search_mode_options_stack.addWidget(self.dialogue_search_mode_cluster)

        self.compose_form = SearchComposeFormWidget(fill_text=True, inline_bar=True)
        self.gallery_form = SearchComposeFormWidget(fill_text=True, inline_bar=True)

        self.query_stack = QStackedWidget()
        self.query_stack.setObjectName("SearchQueryStack")
        self.query_stack.setFixedHeight(34)
        self.query_stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        for editor in (
            self._image_query_slot,
            self.text_search,
            self.compose_form,
            self.gallery_form,
            self.dialogue_search,
            self.tags_form,
        ):
            self.query_stack.addWidget(editor)

        self.search_query_tabs = QTabWidget()
        self.search_query_tabs.setObjectName("SearchQueryTabs")
        self.search_query_tabs.setProperty("barOnly", True)
        self.search_query_tabs.setDocumentMode(True)
        self.search_query_tabs.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        tab_bar = self.search_query_tabs.tabBar()
        tab_bar.setUsesScrollButtons(False)
        tab_bar.setExpanding(False)
        tab_bar.setDrawBase(False)
        tab_bar.setFixedHeight(32)
        for _name in ("image", "text", "compose", "gallery", "dialogue", "tags"):
            placeholder = QWidget()
            placeholder.setMaximumHeight(0)
            self.search_query_tabs.addTab(placeholder, "")
        self.search_query_tabs.setFixedHeight(32)
        self.search_query_tabs.currentChanged.connect(self.query_stack.setCurrentIndex)
        # Text is the landing tab. Image search stays one click away.
        self.search_query_tabs.setCurrentIndex(1)


    def _assemble_search_filters_and_layout(self, layout):
        self.search_scope_label = QLabel()
        self.search_scope_label.setObjectName("InlineFieldLabel")
        self._configure_field_label(self.search_scope_label)
        self.search_scope_select = SearchScopeSelect()
        self.search_scope_select.setFixedWidth(self._sp_scope_select_width)
        self.search_scope_select.setFixedHeight(self._sp_options_combo_height)
        self.search_scope_select.setSizePolicy(self._sp_combo_policy)
        self.search_scope_cluster = QWidget()
        scope_row = QHBoxLayout(self.search_scope_cluster)
        scope_row.setContentsMargins(0, 2, 0, 2)
        scope_row.setSpacing(self._sp_field_gap)
        scope_row.addWidget(self.search_scope_label, 0)
        scope_row.addWidget(self.search_scope_select, 0)
        scope_row.addStretch(1)
        self._configure_field_group(self.search_scope_cluster, width=self._sp_group1_width)
        self.search_scope_cluster.setFixedHeight(self._sp_options_row_height)

        self.skip_edges_label = QLabel()
        self.skip_edges_label.setObjectName("InlineFieldLabel")
        self._configure_field_label(self.skip_edges_label)
        self.btn_skip_edges = SearchScopeSelect()
        self.btn_skip_edges.setFixedWidth(self._sp_scope_select_width)
        self.btn_skip_edges.setFixedHeight(self._sp_options_combo_height)
        self.btn_skip_edges.setSizePolicy(self._sp_combo_policy)
        self.skip_edges_cluster = QWidget()
        skip_edges_row = QHBoxLayout(self.skip_edges_cluster)
        skip_edges_row.setContentsMargins(0, 2, 0, 2)
        skip_edges_row.setSpacing(self._sp_field_gap)
        skip_edges_row.addWidget(self.skip_edges_label, 0)
        skip_edges_row.addWidget(self.btn_skip_edges, 0)
        skip_edges_row.addStretch(1)
        self._configure_field_group(self.skip_edges_cluster, width=self._sp_group1_width)
        self.skip_edges_cluster.setFixedHeight(self._sp_options_row_height)

        self.options_block = self.search_scope_cluster
        self.options_title = self.search_scope_label

        self.mobile_row = QWidget()
        self.mobile_row.hide()

        self._filter_row_height = self._sp_options_row_height
        self.options_row = QWidget()
        self.options_row.setObjectName("SearchOptionsRow")
        options_row_layout = QHBoxLayout(self.options_row)
        options_row_layout.setContentsMargins(0, 0, 0, 0)
        options_row_layout.setSpacing(self._sp_group_gap)
        options_row_layout.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        options_row_layout.addWidget(self.search_scope_cluster, 0)
        options_row_layout.addWidget(self.skip_edges_cluster, 0)
        options_row_layout.addWidget(self.search_mode_options_stack, 0)

        from ui.widgets.components import NoWheelSlider

        self._score_defaults = {
            "image": 12,
            "image_chunk": 12,
            "text": 8,
            "compose": 8,
            "dialogue": 0,
        }
        self._score_values = dict(self._score_defaults)
        self._score_kind = "image"
        self.score_label = QLabel()
        self.score_label.setObjectName("InlineFieldLabel")
        self._configure_field_label(self.score_label)
        self.score_input = NoWheelSlider(Qt.Orientation.Horizontal)
        self.score_input.setObjectName("SearchScoreSlider")
        self.score_input.setRange(0, 100)
        self.score_input.setSingleStep(1)
        self.score_input.setPageStep(5)
        self.score_input.setValue(self._score_defaults["image"])
        self.score_input.setFixedWidth(148)
        self.score_input.setFixedHeight(self._sp_options_combo_height)
        self.score_value = QLabel("12%")
        self.score_value.setObjectName("SearchScoreValue")
        self.score_value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.score_value.setFixedWidth(40)
        self.score_input.valueChanged.connect(self._remember_score)
        self.score_cluster = QWidget()
        self.score_cluster.setObjectName("SearchScoreCluster")
        score_row = QHBoxLayout(self.score_cluster)
        score_row.setContentsMargins(0, 2, 0, 2)
        score_row.setSpacing(self._sp_field_gap)
        score_row.addWidget(self.score_label, 0)
        score_row.addWidget(self.score_input, 0)
        score_row.addWidget(self.score_value, 0)
        score_row.addStretch(1)
        self.score_cluster.setFixedHeight(self._sp_options_row_height)

        self.result_grouping_label = QLabel()
        self.result_grouping_label.setObjectName("InlineFieldLabel")
        self._configure_field_label(self.result_grouping_label)
        self.result_grouping = QComboBox()
        self.result_grouping.setObjectName("SearchGroupingSelect")
        self.result_grouping.setFixedWidth(96)
        self.result_grouping.setFixedHeight(self._sp_options_combo_height)
        self.result_grouping_cluster = QWidget()
        self.result_grouping_cluster.setObjectName("SearchGroupingCluster")
        grouping_row = QHBoxLayout(self.result_grouping_cluster)
        grouping_row.setContentsMargins(0, 2, 0, 2)
        grouping_row.setSpacing(self._sp_field_gap)
        grouping_row.addWidget(self.result_grouping_label, 0)
        grouping_row.addWidget(self.result_grouping, 0)
        self.result_grouping_cluster.setFixedHeight(self._sp_options_row_height)

        options_row_layout.addWidget(self.score_cluster, 0)
        options_row_layout.addWidget(self.result_grouping_cluster, 0)

        self.options_row.setFixedHeight(self._sp_options_row_height)
        self.options_row.setSizePolicy(
            QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        )

        self.filters_panel = QWidget()
        filters_layout = QVBoxLayout(self.filters_panel)
        filters_layout.setContentsMargins(0, 0, 0, 0)
        filters_layout.setSpacing(0)
        filters_layout.addWidget(self.options_row)

        self.btn_search = QPushButton()
        self.btn_search.setObjectName("PrimaryButton")
        self.btn_search.setFixedHeight(32)
        self.btn_save_preset = QPushButton()
        self.btn_save_preset.setObjectName("GhostButton")
        self.btn_save_preset.setFixedHeight(32)
        self.btn_clear = QPushButton()
        set_button_role(self.btn_clear, "GhostButton")
        self.btn_clear.setFixedHeight(32)
        self.btn_filters = QPushButton("高级参数")
        set_button_role(self.btn_filters, "GhostButton", chrome="filterToggle")
        self.btn_filters.setCheckable(True)
        self.btn_filters.setChecked(False)
        self.btn_filters.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_filters.setFixedHeight(32)
        self.btn_filters.setToolTip("搜索范围、跳过时段、搜索模式，以及当前搜索的最低相关度")
        self.lbl_filter_summary = QLabel()
        self.lbl_filter_summary.setObjectName("SearchFilterSummary")
        self.lbl_filter_summary.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.lbl_filter_summary.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.lbl_filter_summary.hide()
        self._filter_summary = ""
        options_row_layout.addStretch(1)
        self.filters_panel.hide()
        self.btn_filters.toggled.connect(self._on_filters_toggled)

        tab_row = QHBoxLayout()
        tab_row.setContentsMargins(0, 0, 0, 0)
        tab_row.setSpacing(8)
        self.btn_collapse = QToolButton()
        self.btn_collapse.setObjectName("SidebarIconButton")
        self.btn_collapse.setText("»")
        self.btn_collapse.setToolTip("收起搜索栏")
        self.btn_collapse.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_collapse.setFixedSize(28, 28)
        self.btn_collapse.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_collapse.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self._header_pad = QWidget()
        self._header_pad.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        tab_row.addWidget(self.search_query_tabs, 0)
        tab_row.addWidget(self.lbl_active_model, 0)
        tab_row.addWidget(self.lbl_cloud_embedding, 0)
        tab_row.addWidget(self._header_pad, 1)
        tab_row.addWidget(self.btn_collapse, 0, Qt.AlignmentFlag.AlignVCenter)

        query_row = QHBoxLayout()
        query_row.setContentsMargins(0, 0, 0, 0)
        query_row.setSpacing(8)
        query_row.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        self._query_row = query_row
        query_row.addWidget(self.query_stack, 1)
        query_row.addWidget(self.btn_search, 0)
        query_row.addWidget(self.btn_clear, 0)
        query_row.addWidget(self.btn_filters, 0)
        query_row.addWidget(self.lbl_filter_summary, 0)
        query_row.addStretch(0)
        self.search_query_tabs.currentChanged.connect(self._sync_query_anchor)

        self.compose_presets_row = QWidget()
        self.compose_presets_row.setObjectName("ComposePresetRow")
        preset_row = QHBoxLayout(self.compose_presets_row)
        preset_row.setContentsMargins(0, 0, 0, 0)
        preset_row.setSpacing(8)
        self.search_presets_bar = SearchPresetsBar()
        self.btn_manage_presets = QPushButton()
        set_button_role(self.btn_manage_presets, "GhostButton", chrome="presetManage")
        self.btn_manage_presets.setFixedHeight(32)
        self.btn_manage_presets.setCursor(Qt.CursorShape.PointingHandCursor)
        preset_row.addWidget(self.search_presets_bar, 1)
        preset_row.addWidget(self.btn_save_preset, 0)
        preset_row.addWidget(self.btn_manage_presets, 0)
        self.compose_presets_row.setFixedHeight(32)
        self._compose_presets_open = False
        self.compose_presets_row.hide()
        self.search_query_tabs.currentChanged.connect(self._sync_compose_preset_row)

        self.search_body = QWidget()
        self.search_body.setObjectName("SearchPanelBody")
        body_layout = QVBoxLayout(self.search_body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(self.content_layout.spacing())
        body_layout.addLayout(query_row, 0)
        body_layout.addWidget(self.compose_presets_row, 0)
        body_layout.addWidget(self.filters_panel, 0)
        self._query_collapsed = False

        layout.addLayout(tab_row, 0)
        layout.addWidget(self.search_body, 0)

        default_width = compute_search_panel_width()
        self._width_ceiling = default_width
        self._default_width = default_width
        self.setMinimumWidth(0)
        self.setMaximumWidth(16777215)
        # One short bar. Vertical padding is tighter than the side margins.
        self._default_height = int(COMPONENT_SIZES.get("search_panel_open_height", 100))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._sync_card_height()
        self._apply_query_box_height()
        self._field_label_pad = 4
        self._field_gap = self._sp_field_gap
        self._scope_select_width = self._sp_scope_select_width
        self._mode_combo_width = self._sp_mode_combo_width
        self._enhance_combo_width = self._sp_enhance_combo_width
        self._group_gap = self._sp_group_gap
        self._viewport_budget_height: int | None = None
        self._sync_query_anchor()


    def apply_viewport_budget(self, viewport_height: int | None) -> None:
        """Keep the query bar at one fixed strip. Results own the leftover height."""
        del viewport_height
        self._sync_card_height()

    def _on_filters_toggled(self, opened: bool) -> None:
        self.filters_panel.setVisible(bool(opened))
        self._sync_card_height()
        self._apply_filter_summary_visibility()

    def set_score_thresholds(self, **scores: float) -> None:
        for kind, score in scores.items():
            if kind not in self._score_values:
                continue
            self._score_values[kind] = max(0, min(100, int(round(float(score) * 100))))
        self.show_score_kind(self._score_kind)

    def show_score_kind(self, kind: str | None) -> None:
        """Show the floor for the active mode. Tag search has no similarity percent."""
        normalized = str(kind or "").strip().lower()
        if normalized not in self._score_values:
            normalized = ""
        self._score_kind = normalized or None
        self.score_cluster.setVisible(self._score_kind is not None)
        if self._score_kind is None:
            return
        percent = int(self._score_values[self._score_kind])
        self._set_score_readout(percent)
        if self.score_input.value() == percent:
            return
        self.score_input.blockSignals(True)
        self.score_input.setValue(percent)
        self.score_input.blockSignals(False)

    def _set_score_readout(self, value: int) -> None:
        self.score_value.setText(f"{int(value)}%")

    def _remember_score(self, value: int) -> None:
        self._set_score_readout(value)
        if self._score_kind:
            self._score_values[self._score_kind] = int(value)

    def score_threshold(self, kind: str) -> float:
        normalized = str(kind or "").strip().lower()
        if normalized == self._score_kind:
            percent = int(self.score_input.value())
        else:
            percent = int(self._score_values.get(normalized, self._score_defaults.get(normalized, 0)))
        return max(0.0, min(1.0, percent / 100.0))

    def _compose_tab_active(self) -> bool:
        stack = getattr(self, "query_stack", None)
        form = getattr(self, "compose_form", None)
        return stack is not None and form is not None and stack.currentWidget() is form

    def _sync_compose_preset_row(self, *_args) -> None:
        row = getattr(self, "compose_presets_row", None)
        if row is None:
            return
        visible = self._compose_tab_active()
        self._compose_presets_open = visible
        row.setVisible(visible)
        save = getattr(self, "btn_save_preset", None)
        if save is not None:
            save.setVisible(visible)
        self._sync_card_height()

    def set_query_collapsed(self, collapsed: bool) -> None:
        """Keep the same收起 button on the left. Only the query body folds away."""
        collapsed = bool(collapsed)
        self._query_collapsed = collapsed
        body = getattr(self, "search_body", None)
        if body is not None:
            body.setVisible(not collapsed)
        tabs = getattr(self, "search_query_tabs", None)
        if tabs is not None:
            tabs.setVisible(not collapsed)
        hint = getattr(self, "lbl_active_model", None)
        if hint is not None:
            hint.setVisible(not collapsed)
        self._sync_card_height()

    def _sync_card_height(self) -> None:
        """Open bar stays at the compact strip height. A folded card is only the header button."""
        if getattr(self, "_query_collapsed", False):
            margins = self.content_layout.contentsMargins()
            self.setFixedHeight(margins.top() + margins.bottom() + 28)
            return
        extra = 0
        spacing = int(self.content_layout.spacing())
        if getattr(self, "_compose_presets_open", False):
            row = getattr(self, "compose_presets_row", None)
            row_h = 32 if row is None else int(row.height() or row.sizeHint().height() or 32)
            extra += row_h + spacing
        if self.btn_filters.isChecked():
            extra += int(self._filter_row_height) + spacing
        self.setFixedHeight(int(self._default_height or 116) + extra)

    def resizeEvent(self, event) -> None:  # noqa: N802 — Qt API
        super().resizeEvent(event)
        self._sync_query_anchor()

    def _query_field_width(self) -> int:
        """Every query field takes about 55% of the bar so the actions sit against it."""
        margins = self.content_layout.contentsMargins()
        inner = max(0, self.width() - margins.left() - margins.right())
        if inner < 160:
            inner = 160
        target = int(inner * 0.55)
        floor = 160
        ceiling = max(floor, inner - 240)
        return max(floor, min(target, ceiling))

    def _sync_query_anchor(self) -> None:
        """Keep every query field the same width, with spare space after the buttons."""
        lay = getattr(self, "_query_row", None)
        if lay is None:
            return
        stack_index = lay.indexOf(self.query_stack)
        tail = lay.count() - 1
        if stack_index < 0 or tail <= stack_index:
            return
        preferred = self._query_field_width()
        reserved = lay.spacing() * max(0, lay.count() - 1)
        for index in range(lay.count()):
            item = lay.itemAt(index)
            widget = item.widget() if item is not None else None
            if widget is None or widget is self.query_stack or not widget.isVisible():
                continue
            reserved += max(widget.sizeHint().width(), widget.minimumSizeHint().width())
        margins = self.content_layout.contentsMargins()
        inner = max(0, self.width() - margins.left() - margins.right())
        room = max(120, inner - reserved) if inner else preferred
        width = min(preferred, room)
        self.query_stack.setMinimumWidth(0)
        self.query_stack.setMaximumWidth(max(120, width))
        lay.setStretch(stack_index, 10)
        lay.setStretch(tail, 1)

    def set_filter_summary(self, text: str) -> None:
        """Quiet reminder of filters that are not at their default."""
        full = " ".join(str(text or "").split())
        self._filter_summary = full
        self.lbl_filter_summary.setToolTip(full)
        if full:
            shown = self.lbl_filter_summary.fontMetrics().elidedText(
                full,
                Qt.TextElideMode.ElideRight,
                260,
            )
            self.lbl_filter_summary.setText(shown)
        else:
            self.lbl_filter_summary.clear()
        self.btn_filters.setProperty("active", bool(full))
        repolish_widget(self.btn_filters)
        self._apply_filter_summary_visibility()

    def _apply_filter_summary_visibility(self) -> None:
        self.lbl_filter_summary.setVisible(bool(self._filter_summary) and not self.btn_filters.isChecked())

    def _apply_query_box_height(self) -> None:
        """Give the query field two text lines without growing the card."""
        card = int(self._default_height or COMPONENT_SIZES.get("search_panel_open_height", 100))
        margins = self.content_layout.contentsMargins()
        margin_v = int(margins.top() + margins.bottom())
        spacing = int(self.content_layout.spacing())
        tabs = self.search_query_tabs.height() or 32
        # Panel border sits outside the layout.
        available = card - margin_v - spacing - int(tabs) - 2
        line = max(16, self.fontMetrics().lineSpacing())
        two_lines = line * 2 + 14
        # Use the card's leftover height so the field is at least two lines tall.
        height = available if available >= two_lines else max(36, available)
        self.query_stack.setFixedHeight(height)
        for editor in (self.text_search, self.dialogue_search):
            editor.setFixedHeight(height)
            editor.document().setDocumentMargin(2)
            editor.setLineWrapMode(QTextEdit.LineWrapMode.WidgetWidth)
            editor.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            editor.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tags_form.apply_bar_height(height)
        self.compose_form.apply_inline_height(height)
        self.gallery_form.apply_inline_height(height)
        self.img_label.apply_bar_height(height)
        self.lbl_image_path.setFixedHeight(min(32, height))

    def relayout_inline_fields(self) -> None:
        """Hug each label to its text and size dropdowns to their copy."""
        labels = [
            getattr(self, name, None)
            for name in (
                "search_scope_label",
                "skip_edges_label",
                "search_mode_label",
                "text_search_enhance_label",
                "image_search_mode_label",
                "dialogue_search_mode_label",
                "score_label",
                "result_grouping_label",
            )
        ]
        labeled = [label for label in labels if isinstance(label, QLabel)]
        if not labeled:
            return
        pad = int(getattr(self, "_field_label_pad", 4))
        label_widths = {}
        for label in labeled:
            text = str(label.text() or "").strip()
            if not text:
                label.setMinimumWidth(0)
                label.setMaximumWidth(16777215)
                label_widths[label] = 0
                continue
            width = int(label.fontMetrics().horizontalAdvance(text)) + pad + 6
            label.setMinimumWidth(width)
            label.setMaximumWidth(width)
            label_widths[label] = width

        field_gap = int(getattr(self, "_field_gap", 4))
        group_gap = int(getattr(self, "_group_gap", 8))
        scope_w = self._fit_combo_width(self.search_scope_select, floor=56, cap=120)
        skip_w = self._fit_combo_width(getattr(self, "btn_skip_edges", None), floor=56, cap=120)
        mode_w = self._fit_combo_width(self.search_mode, floor=56, cap=120)
        image_mode_w = self._fit_combo_width(self.image_search_mode, floor=56, cap=120)
        dialogue_mode_w = self._fit_combo_width(self.dialogue_search_mode, floor=56, cap=120)
        enhance_w = self._fit_combo_width(self.text_search_enhance, floor=48, cap=84)

        def _cluster_width(label, control_width) -> int:
            return int(label_widths.get(label, 0)) + field_gap + int(control_width)

        if hasattr(self, "search_scope_cluster"):
            self.search_scope_cluster.setMinimumWidth(
                _cluster_width(self.search_scope_label, scope_w)
            )
        if hasattr(self, "skip_edges_cluster"):
            self.skip_edges_cluster.setMinimumWidth(
                _cluster_width(self.skip_edges_label, skip_w)
            )
        if hasattr(self, "image_search_mode_cluster"):
            self.image_search_mode_cluster.setMinimumWidth(
                _cluster_width(self.image_search_mode_label, image_mode_w)
            )
        if hasattr(self, "dialogue_search_mode_cluster"):
            self.dialogue_search_mode_cluster.setMinimumWidth(
                _cluster_width(self.dialogue_search_mode_label, dialogue_mode_w)
            )
        if hasattr(self, "score_cluster"):
            readout = int(self.score_value.width() or 40)
            slider_w = int(self.score_input.width() or 148)
            self.score_cluster.setMinimumWidth(
                _cluster_width(self.score_label, slider_w + field_gap + readout)
            )
        if hasattr(self, "text_granularity_cluster"):
            mode_only = _cluster_width(self.search_mode_label, mode_w)
            enhance = getattr(self, "text_search_enhance", None)
            enhance_label = getattr(self, "text_search_enhance_label", None)
            show_enhance = (
                enhance is not None
                and enhance.isVisible()
                and enhance_label is not None
                and enhance_label.isVisible()
            )
            with_enhance = mode_only + group_gap + _cluster_width(enhance_label, enhance_w)
            self._text_options_width_with_enhance = with_enhance
            self._text_options_width_mode_only = mode_only
            self.text_granularity_cluster.setMinimumWidth(with_enhance if show_enhance else mode_only)

        row1 = _cluster_width(self.search_scope_label, scope_w)
        skip_label = getattr(self, "skip_edges_label", None)
        row2 = _cluster_width(skip_label, skip_w) + group_gap + int(
            getattr(self, "_text_options_width_with_enhance", 0) or 0
        )
        card_margin = int(COMPONENT_SIZES.get("search_panel_card_margin", 8)) * 2
        fitted = max(row1, row2) + card_margin
        ceiling = int(getattr(self, "_width_ceiling", fitted) or fitted)
        # A little wider than the tight fit, and never narrower than the original panel.
        self._default_width = max(fitted + 36, ceiling)
        # Preferred width only. A hard minimum pushes the card past the window edge.
        self.setMinimumWidth(0)

    def _fit_combo_width(self, combo, *, floor: int, cap: int) -> int:
        if combo is None:
            return int(floor)
        longest = 0
        fm = combo.fontMetrics()
        for index in range(combo.count()):
            longest = max(longest, int(fm.horizontalAdvance(combo.itemText(index))))
        if longest <= 0:
            longest = int(fm.horizontalAdvance(combo.currentText() or ""))
        # Horizontal padding only. These combos have no drop-down arrow.
        width = max(int(floor), min(int(cap), longest + 20))
        combo.setFixedWidth(width)
        return width

    def sizeHint(self):

        height = int(self.minimumHeight() or self._default_height)
        return QSize(max(int(self._default_width), 1), height)

    def text_query(self) -> str:
        return self.text_search.toPlainText().strip()

    def set_text_query(self, text: str) -> None:
        self.text_search.setPlainText(str(text or ""))

    def clear_text_query(self) -> None:
        self.text_search.clear()

    def dialogue_query(self) -> str:
        return self.dialogue_search.toPlainText().strip()

    def set_dialogue_query(self, text: str) -> None:
        self.dialogue_search.setPlainText(str(text or ""))

    def clear_dialogue_query(self) -> None:
        self.dialogue_search.clear()

    def tags_query(self) -> str:
        form = getattr(self, "tags_form", None)
        if form is not None:
            terms = form.search_terms()
            if terms:
                return " · ".join(terms)
            return form.filter_text()
        return self.tags_search.text().strip() if hasattr(self.tags_search, "text") else ""

    def tag_search_terms(self) -> list[str]:
        form = getattr(self, "tags_form", None)
        if form is not None:
            return form.search_terms()
        query = self.tags_query()
        return [query] if query else []

    def set_tags_query(self, text: str) -> None:
        form = getattr(self, "tags_form", None)
        value = str(text or "").strip()
        if form is None:
            if hasattr(self.tags_search, "setText"):
                self.tags_search.blockSignals(True)
                self.tags_search.setText(value)
                self.tags_search.blockSignals(False)
            return
        form._suppress_selection_signal = True
        try:
            form.clear(emit=False)
            if not value:
                return
            if " · " in value:
                for part in value.split(" · "):
                    form.add_tag(part.strip(), clear_filter=False, emit=False)
                form.set_filter_text("")
            else:
                form.add_tag(value, clear_filter=True, emit=False)
        finally:
            form._suppress_selection_signal = False

    def clear_tags_query(self) -> None:
        form = getattr(self, "tags_form", None)
        if form is not None:
            form.clear()
            return
        if hasattr(self.tags_search, "clear"):
            self.tags_search.blockSignals(True)
            self.tags_search.clear()
            self.tags_search.blockSignals(False)

    def show_tag_suggestions(self, tags: list[str]) -> None:
        form = getattr(self, "tags_form", None)
        if form is not None:
            form.set_suggestions(list(tags or []))

    def hide_tag_suggestions(self) -> None:
        # Inline list stays visible; clear only when idle with no chips/filter.
        form = getattr(self, "tags_form", None)
        if form is not None and not form.filter_text() and not form.selected_tags():
            form.set_suggestions([])
