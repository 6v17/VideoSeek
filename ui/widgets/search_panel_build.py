"""Build the search card: query boxes, mode controls, and the filter row."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ui.widgets.button_roles import set_button_role


class SearchModeSegment(QFrame):
    """One track for the query modes. The selected piece is a segment, not its own button."""

    currentChanged = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("SearchModeSegment")
        self.setFixedHeight(32)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        row = QHBoxLayout(self)
        row.setContentsMargins(2, 2, 2, 2)
        row.setSpacing(0)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._buttons: list[QPushButton] = []
        self._index = -1
        self._group.idClicked.connect(self._select)

    def add_mode(self, text: str = "") -> None:
        button = QPushButton(text, self)
        set_button_role(button, "GhostButton", chrome="modeSegment")
        button.setCheckable(True)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setFixedHeight(26)
        index = len(self._buttons)
        self._buttons.append(button)
        self._group.addButton(button, index)
        self.layout().addWidget(button)

    def count(self) -> int:
        return len(self._buttons)

    def currentIndex(self) -> int:
        return self._index if self._index >= 0 else 0

    def setCurrentIndex(self, index: int) -> None:
        self._select(int(index))

    def setTabText(self, index: int, text: str) -> None:
        button = self._button_at(index)
        if button is not None:
            button.setText(str(text or ""))

    def tabText(self, index: int) -> str:
        button = self._button_at(index)
        return button.text() if button is not None else ""

    def setTabToolTip(self, index: int, tip: str) -> None:
        button = self._button_at(index)
        if button is not None:
            button.setToolTip(str(tip or ""))

    def tabBar(self):
        return None

    def _button_at(self, index: int) -> QPushButton | None:
        if 0 <= int(index) < len(self._buttons):
            return self._buttons[int(index)]
        return None

    def _select(self, index: int) -> None:
        button = self._button_at(index)
        if button is None or index == self._index:
            return
        self._index = int(index)
        if not button.isChecked():
            button.setChecked(True)
        self.currentChanged.emit(self._index)
from ui.widgets.layout import COMPONENT_SIZES, compute_search_panel_width
from ui.widgets.search_compose_form import SearchComposeFormWidget
from ui.widgets.search_presets_bar import SearchPresetsBar
from ui.widgets.search_query_widgets import (
    ImageQueryThumb,
    SearchScopeSelect,
    _ElidedHint,
    _ElidedPathLabel,
)
from ui.widgets.tag_search_form import TagSearchForm, _StripHint


class SearchPanelBuildMixin:
    """Creates the query inputs and lays the filter row into the card."""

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

        self.search_query_tabs = SearchModeSegment()
        for _name in ("image", "text", "compose", "gallery", "dialogue", "tags"):
            self.search_query_tabs.add_mode("")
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
        self.btn_filters = QPushButton("高级")
        set_button_role(self.btn_filters, "GhostButton", chrome="filterToggle")
        self.btn_filters.setCheckable(True)
        self.btn_filters.setChecked(False)
        self.btn_filters.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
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
        self.btn_filters.toggled.connect(self._sync_filter_icon)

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

