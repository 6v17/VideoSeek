"""Search page: query card, docked preview, and the result list."""

import os

from PySide6.QtCore import QEasingCurve, QPoint, QPropertyAnimation, QSize, QTimer, QVariantAnimation, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QStyle,
    QStyleOptionButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ui.widgets.button_roles import set_button_role
from ui.widgets.no_wheel import NoWheelSlider
from ui.widgets.image_gallery_page import ImageGalleryBoard
from ui.widgets.layout import COMPONENT_SIZES, layout_viewport_height, result_table_min_height
from ui.widgets.preview_panel import PreviewPanel
from ui.widgets.result_view import VIEW_GRID, ResultView
from ui.widgets.scaffold import PageScaffold, VSCard, make_runtime_banner
from ui.widgets.search_panel import SearchPanel

_DOCKED_PREVIEW_WIDTH = 470

# Panel fold / preview dock glide. Short enough to feel snappy, long enough
# to read as motion rather than a layout snap.
_COLLAPSE_TRANSITION_MS = 180

def _view_mode_ink(button: QPushButton) -> QColor:
    """Match the segment colors: muted, text on hover, accent when selected."""
    from PySide6.QtWidgets import QApplication

    from ui.widgets.styles import THEME_COLORS_DARK, THEME_COLORS_LIGHT

    app = QApplication.instance()
    dark = False
    if app is not None:
        dark = app.palette().color(app.palette().ColorRole.Window).lightness() < 128
    colors = THEME_COLORS_DARK if dark else THEME_COLORS_LIGHT
    if button.isChecked():
        key = "ACCENT"
    elif button.underMouse():
        key = "TEXT"
    else:
        key = "MUTED"
    return QColor(str(colors.get(key) or "#6b6b6b"))


def _paint_view_mode_glyph(painter: QPainter, rect, color: QColor, kind: str) -> None:
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(color)
    if kind == "grid":
        cell, gap = 5, 2
        span = cell * 2 + gap
        left = rect.center().x() - span // 2
        top = rect.center().y() - span // 2
        for row in range(2):
            for col in range(2):
                painter.drawRoundedRect(left + col * (cell + gap), top + row * (cell + gap), cell, cell, 1.2, 1.2)
    else:
        bar_w, bar_h, gap = 13, 2, 3
        span = bar_h * 3 + gap * 2
        left = rect.center().x() - bar_w // 2
        top = rect.center().y() - span // 2
        for index in range(3):
            painter.drawRoundedRect(left, top + index * (bar_h + gap), bar_w, bar_h, 1.0, 1.0)
    painter.restore()


class _ViewModeButton(QPushButton):
    """Icon-only list/grid toggle. The tooltip keeps the word."""

    def __init__(self, kind: str, parent=None):
        super().__init__(parent)
        self._kind = kind
        self.setFixedSize(28, 28)

    def paintEvent(self, event) -> None:  # noqa: N802
        del event
        painter = QPainter(self)
        option = QStyleOptionButton()
        self.initStyleOption(option)
        option.text = ""
        self.style().drawControl(QStyle.ControlElement.CE_PushButton, option, painter, self)
        _paint_view_mode_glyph(painter, option.rect, _view_mode_ink(self), self._kind)
        painter.end()


class _ElidedStatusLabel(QLabel):
    """Status chip sized to its text. Leftover toolbar width stays empty."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("StatusLabel")
        self.setWordWrap(False)
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(0)
        self._full = ""

    def _horizontal_inset(self) -> int:
        margins = self.contentsMargins()
        inset = int(margins.left() + margins.right())
        # Padding and the border land after the stylesheet is applied.
        return inset if inset >= 16 else 28

    def sizeHint(self):  # noqa: N802
        text = self._full or " "
        return QSize(self.fontMetrics().horizontalAdvance(text) + self._horizontal_inset() + 4, 28)

    def minimumSizeHint(self):  # noqa: N802
        return QSize(0, 28)

    def setText(self, text: str) -> None:  # noqa: N802
        self._full = str(text or "")
        self.setToolTip(self._full)
        self.updateGeometry()
        self._elide()
        host = self.parent()
        while host is not None and not hasattr(host, "fit_results_toolbar"):
            host = host.parent()
        if host is not None:
            host.fit_results_toolbar()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._elide()

    def _elide(self) -> None:
        width = max(0, int(self.width()) - self._horizontal_inset())
        if width <= 1:
            super().setText(self._full)
            return
        super().setText(self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideRight, width))


class SearchPage(QWidget):
    search_collapsed_changed = Signal(bool)
    preview_collapsed_changed = Signal(bool)
    results_scale_settled = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.scaffold = PageScaffold()
        self.scaffold.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        root.addWidget(self.scaffold, 1)
        self.header = self.scaffold.header
        self.header.subtitle.hide()
        self.scaffold.hide_title_card()
        page_body = self.scaffold.content_layout

        self.indexing_notice, self.indexing_notice_text = make_runtime_banner()
        self.indexing_notice.hide()

        self.lbl_status = _ElidedStatusLabel()

        self.search_panel = SearchPanel()
        self.query_card = self.search_panel
        self.lbl_active_model = self.search_panel.lbl_active_model
        self.lbl_cloud_embedding = self.search_panel.lbl_cloud_embedding
        self.lbl_text_model_hint = self.search_panel.lbl_text_model_hint
        self.lbl_dialogue_hint = self.search_panel.lbl_dialogue_hint
        self.lbl_tags_hint = self.search_panel.lbl_tags_hint
        self.search_query_tabs = self.search_panel.search_query_tabs
        self.img_label = self.search_panel.img_label
        self.text_search = self.search_panel.text_search
        self.text_query_field = self.search_panel.text_query_field
        self.condition_bar = self.search_panel.condition_bar
        self.dialogue_search = self.search_panel.dialogue_search
        self.tags_search = self.search_panel.tags_search
        self.search_mode = self.search_panel.search_mode
        self.search_mode_label = self.search_panel.search_mode_label
        self.text_search_enhance = self.search_panel.text_search_enhance
        self.text_search_enhance_label = self.search_panel.text_search_enhance_label
        self.image_search_mode = self.search_panel.image_search_mode
        self.image_search_mode_label = self.search_panel.image_search_mode_label
        self.image_search_mode_cluster = self.search_panel.image_search_mode_cluster
        self.dialogue_search_mode = self.search_panel.dialogue_search_mode
        self.dialogue_search_mode_label = self.search_panel.dialogue_search_mode_label
        self.dialogue_search_mode_cluster = self.search_panel.dialogue_search_mode_cluster
        self.text_granularity_cluster = self.search_panel.text_granularity_cluster
        self.search_granularity_cluster = self.search_panel.text_granularity_cluster
        self.search_mode_options_stack = self.search_panel.search_mode_options_stack
        self.btn_search = self.search_panel.btn_search
        self.btn_clear = self.search_panel.btn_clear
        self.btn_filters = self.search_panel.btn_filters
        self.score_input = self.search_panel.score_input
        self.score_label = self.search_panel.score_label
        self.score_cluster = self.search_panel.score_cluster
        self.result_grouping = self.search_panel.result_grouping
        self.result_grouping_label = self.search_panel.result_grouping_label
        self.result_grouping_cluster = self.search_panel.result_grouping_cluster
        self.search_scope_cluster = self.search_panel.search_scope_cluster
        self.search_scope_label = self.search_panel.search_scope_label
        self.search_scope_select = self.search_panel.search_scope_select
        self.skip_edges_cluster = self.search_panel.skip_edges_cluster
        self.skip_edges_label = self.search_panel.skip_edges_label
        self.btn_skip_edges = self.search_panel.btn_skip_edges
        self.options_block = self.search_panel.options_block
        self.options_title = self.search_panel.options_title
        self.mobile_row = self.search_panel.mobile_row
        self.compose_form = self.search_panel.compose_form
        self.btn_save_preset = self.search_panel.btn_save_preset
        self.search_presets_bar = self.search_panel.search_presets_bar
        self.btn_manage_presets = self.search_panel.btn_manage_presets

        # Search spans the page. Results and the preview column split the space under it.
        self.preview_panel = PreviewPanel(self)
        self.preview_panel.set_docked(True)
        self.preview_card = self.preview_panel
        self.preview_title = self.preview_panel.preview_title
        self.preview_host = self.preview_panel.preview_host
        self.preview_host_layout = self.preview_panel.preview_host_layout
        self.preview_placeholder = self.preview_panel.preview_placeholder
        self.expanded_chrome = self.preview_panel.expanded_chrome

        self.compare_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.compare_splitter.setObjectName("SearchCompareSplitter")
        self.compare_splitter.setChildrenCollapsible(False)
        self.compare_splitter.setHandleWidth(int(COMPONENT_SIZES["card_gap"]))
        self._compare_splitter = self.compare_splitter
        self._compare_row = self.compare_splitter
        self._compare_sizes_set = False
        self._page_body = page_body
        self._preview_layout_maximized = False
        self._workspace_sizes_before_preview_max = None
        self._search_collapsed = False
        self._preview_collapsed = False
        self._preview_width_before_collapse = _DOCKED_PREVIEW_WIDTH

        self.results_slot = QWidget()
        self.results_slot.setObjectName("SearchResultsSlot")
        self.results_slot.setMinimumHeight(160)
        self.results_slot.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.results_slot_layout = QVBoxLayout(self.results_slot)
        self.results_slot_layout.setContentsMargins(0, 0, 0, 0)
        self.results_slot_layout.setSpacing(0)

        self.results_card = VSCard()
        results_layout = self.results_card.content_layout
        self.results_title = QLabel()
        self.results_title.setObjectName("CardTitle")

        results_toolbar = QHBoxLayout()
        results_toolbar.setContentsMargins(0, 0, 0, 0)
        results_toolbar.setSpacing(10)
        results_toolbar.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        self.btn_export_tasks = QPushButton()
        self.btn_export_tasks.setObjectName("GhostButton")
        self.btn_shot_list = QPushButton()
        self.btn_shot_list.setObjectName("GhostButton")

        self.results_actions = QWidget()
        self.results_actions.setObjectName("SearchResultsActions")
        actions_layout = QHBoxLayout(self.results_actions)
        actions_layout.setContentsMargins(0, 0, 0, 0)
        actions_layout.setSpacing(6)

        self.results_view_segment = QFrame()
        self.results_view_segment.setObjectName("LibraryModeSegment")
        view_row = QHBoxLayout(self.results_view_segment)
        view_row.setContentsMargins(2, 2, 2, 2)
        view_row.setSpacing(2)
        self.btn_results_view_table = _ViewModeButton("list")
        set_button_role(self.btn_results_view_table, "GhostButton", chrome="viewIcon")
        self.btn_results_view_table.setCheckable(True)
        self.btn_results_view_table.setChecked(False)
        self.btn_results_view_table.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_results_view_grid = _ViewModeButton("grid")
        set_button_role(self.btn_results_view_grid, "GhostButton", chrome="viewIcon")
        self.btn_results_view_grid.setCheckable(True)
        self.btn_results_view_grid.setChecked(True)
        self.btn_results_view_grid.setCursor(Qt.CursorShape.PointingHandCursor)
        view_row.addWidget(self.btn_results_view_table)
        view_row.addWidget(self.btn_results_view_grid)
        self._results_view_group = QButtonGroup(self)
        self._results_view_group.setExclusive(True)
        self._results_view_group.addButton(self.btn_results_view_table, 0)
        self._results_view_group.addButton(self.btn_results_view_grid, 1)

        self.btn_results_overflow = QToolButton()
        self.btn_results_overflow.setObjectName("SidebarIconButton")
        self.btn_results_overflow.setText("…")
        self.btn_results_overflow.setToolTip("更多")
        self.btn_results_overflow.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_results_overflow.setFixedSize(28, 28)
        self.btn_results_overflow.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self._results_overflow_menu = QMenu(self.btn_results_overflow)
        self._results_overflow_menu.aboutToShow.connect(self._fill_results_overflow_menu)
        self.btn_results_overflow.clicked.connect(self._open_results_overflow)
        self.btn_results_overflow.hide()
        self._results_actions_compact = False

        actions_layout.addWidget(self.results_view_segment)
        actions_layout.addWidget(self.btn_shot_list)
        actions_layout.addWidget(self.btn_export_tasks)
        actions_layout.addWidget(self.btn_results_overflow)

        self.results_size_cluster = QWidget()
        self.results_size_cluster.setObjectName("SearchResultsSize")
        size_row = QHBoxLayout(self.results_size_cluster)
        size_row.setContentsMargins(0, 0, 0, 0)
        size_row.setSpacing(6)
        self.results_size_label = QLabel("大小")
        self.results_size_label.setObjectName("InlineFieldLabel")
        self.results_size_slider = NoWheelSlider(Qt.Orientation.Horizontal)
        self.results_size_slider.setObjectName("ResultSizeSlider")
        self.results_size_slider.setRange(70, 160)
        self.results_size_slider.setSingleStep(10)
        self.results_size_slider.setPageStep(10)
        self.results_size_slider.setValue(100)
        self.results_size_slider.setFixedHeight(28)
        self.results_size_slider.setFixedWidth(int(COMPONENT_SIZES["results_size_slider_width"]))
        self.results_size_slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.results_size_value = QLabel("100%")
        self.results_size_value.setObjectName("SearchScoreValue")
        self.results_size_value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.results_size_value.setFixedWidth(40)
        size_row.addWidget(self.results_size_label, 0)
        size_row.addWidget(self.results_size_slider, 0)
        size_row.addWidget(self.results_size_value, 0)

        self.btn_group_back = QPushButton()
        set_button_role(self.btn_group_back, "AccentGhostButton", chrome="statusReturn")
        self.btn_group_back.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_group_back.setFixedHeight(28)
        self.btn_group_back.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.btn_group_back.hide()
        self.results_size_cluster.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.results_actions.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.btn_stop_shot_list_export = QPushButton()
        self.btn_stop_shot_list_export.setObjectName("DangerGhostButton")
        self.btn_stop_shot_list_export.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_stop_shot_list_export.setVisible(False)
        self.apply_results_action_icons(True)
        results_toolbar.addWidget(self.btn_group_back, 0)
        results_toolbar.addWidget(self.lbl_status, 0, Qt.AlignmentFlag.AlignVCenter)
        results_toolbar.addWidget(self.btn_stop_shot_list_export, 0, Qt.AlignmentFlag.AlignVCenter)
        results_toolbar.addStretch(1)
        results_toolbar.addWidget(self.results_size_cluster, 0)
        results_toolbar.addWidget(self.results_actions, 0)

        self.result_view = ResultView(min_table_height=result_table_min_height())
        self.result_table = self.result_view.table
        results_layout.addWidget(self.results_title)
        results_layout.addLayout(results_toolbar)
        results_layout.setSpacing(8)
        results_layout.addWidget(self.result_view, 1)
        self.gallery_results = ResultView(min_table_height=result_table_min_height(), view_mode=VIEW_GRID)
        self.gallery_results.hide()
        self.gallery_results.set_display_scale(self.results_size_slider.value())
        results_layout.addWidget(self.gallery_results, 1)
        self._gallery_results_active = False
        self._group_back_before_gallery = False

        self.results_slot_layout.addWidget(self.results_card, 1)

        self.browse_stack = QStackedWidget()
        self.browse_stack.setObjectName("SearchBrowseStack")
        self.browse_stack.setMinimumWidth(int(COMPONENT_SIZES["results_column_min_width_floor"]))
        self.browse_stack.addWidget(self.results_slot)

        from ui.widgets.embedded_preview import EmbeddedPreviewLayer

        self.preview_layer = EmbeddedPreviewLayer(object_name="SearchPreviewLayer")
        self.btn_preview_back = self.preview_layer.btn_preview_back
        self.btn_preview_back.setText("返回结果")
        self.btn_preview_shot_list = self.preview_layer.btn_preview_shot_list
        self.btn_preview_export_tasks = self.preview_layer.btn_preview_export_tasks
        self.preview_layer_host = self.preview_layer.preview_layer_host
        self.preview_layer_host_layout = self.preview_layer.preview_layer_host_layout
        self.preview_detail = self.preview_layer.preview_detail
        self.preview_detail_title = self.preview_layer.preview_detail_title
        self.preview_detail_name = self.preview_layer.preview_detail_name
        self.preview_detail_body = self.preview_layer.preview_detail_body
        self.preview_strip_wrap = self.preview_layer.preview_strip_wrap
        self.preview_strip_label = self.preview_layer.preview_strip_label
        self.preview_strip_label.setText("同视频就近候选")
        self.preview_strip_label.setToolTip("双击播放")
        self.preview_strip = self.preview_layer.preview_strip
        self.preview_strip_host = self.preview_layer.preview_strip_host
        self.preview_strip_row = self.preview_layer.preview_strip_row
        self.browse_stack.addWidget(self.preview_layer)

        # Results stay in the left column. Search sits above both columns.
        self._original_column = QWidget()
        self._original_column.setObjectName("SearchOriginalColumn")
        self._original_column.setMinimumWidth(int(COMPONENT_SIZES["results_column_min_width"]))
        self._original_column.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        original_layout = QVBoxLayout(self._original_column)
        original_layout.setContentsMargins(0, 0, 0, 0)
        original_layout.setSpacing(0)
        original_layout.addWidget(self.browse_stack, 1)

        self.preview_column = QWidget()
        self.preview_column.setObjectName("SearchPreviewColumn")
        self.preview_column.setMinimumWidth(int(COMPONENT_SIZES["preview_column_min_width"]))
        self.preview_column.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        preview_column_layout = QVBoxLayout(self.preview_column)
        preview_column_layout.setContentsMargins(0, 0, 0, 0)
        preview_column_layout.setSpacing(0)
        self.btn_preview_restore = QToolButton()
        self.btn_preview_restore.setObjectName("SidebarIconButton")
        self.btn_preview_restore.setText("«")
        self.btn_preview_restore.setToolTip("展开预览")
        self.btn_preview_restore.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_preview_restore.setFixedSize(28, 48)
        self.btn_preview_restore.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_preview_restore.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.btn_preview_restore.hide()
        self.gallery_board = ImageGalleryBoard(self.preview_column)
        self.apply_results_action_icons(True)
        self.gallery_board.hide()
        preview_column_layout.addWidget(self.preview_panel, 1)
        preview_column_layout.addWidget(self.gallery_board, 1)
        preview_column_layout.addWidget(self.btn_preview_restore, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)

        self.compare_splitter.addWidget(self._original_column)
        self.compare_splitter.addWidget(self.preview_column)
        self.compare_splitter.setStretchFactor(0, 1)
        self.compare_splitter.setStretchFactor(1, 0)
        page_body.addWidget(self.indexing_notice)
        page_body.addWidget(self.search_panel, 0)
        page_body.addWidget(self.compare_splitter, 1)
        self._wire_workspace_chrome()
        self.workspace_splitter = None
        self._workspace_splitter = None

        self._viewport_budget_timer = QTimer(self)
        self._viewport_budget_timer.setSingleShot(True)
        self._viewport_budget_timer.setInterval(50)
        self._viewport_budget_timer.timeout.connect(self._apply_viewport_budget)
        self._prime_docked_preview()
        QTimer.singleShot(0, self._apply_viewport_budget)

    def _prime_docked_preview(self) -> None:
        """Lock the docked column and picture before the window is shown."""
        window = self.window()
        if window is None or window is self:
            return
        if int(window.width() or 0) < 800 or int(window.height() or 0) < 400:
            return
        sidebar = int(COMPONENT_SIZES["sidebar_width"])
        room = int(window.width()) - sidebar
        if room <= 200:
            return
        results_floor, results_pref, preview_floor, _preview_pref = self._column_width_bounds()
        preview_w = min(_DOCKED_PREVIEW_WIDTH, max(preview_floor, room - results_pref))
        if room - preview_w < results_floor:
            preview_w = max(preview_floor, room - results_floor)
        self.preview_column.setMinimumWidth(preview_w)
        self.preview_panel.setMinimumWidth(preview_w)
        self.preview_panel.lock_docked_picture(preview_w)
        results_w = max(results_floor, room - preview_w)
        self.compare_splitter.setSizes([results_w, preview_w])

    def _sync_docked_preview_face(self) -> None:
        """Pictures uses the still board. Every other search tab keeps the player."""
        board = getattr(self, "gallery_board", None)
        gallery = bool(getattr(self, "_gallery_results_active", False))
        hidden = bool(self._preview_collapsed) or bool(getattr(self, "_preview_column_yielded", False))
        self.preview_panel.setVisible((not gallery) and not hidden)
        if board is None:
            return
        board.setVisible(gallery and not hidden)
        if gallery and not hidden:
            QTimer.singleShot(0, board.refit)

    def set_gallery_results_active(self, active: bool) -> None:
        """Swap the video result table for the still grid while 找图 is the query tab."""
        active = bool(active)
        if active == getattr(self, "_gallery_results_active", False):
            return
        self._gallery_results_active = active
        if active:
            self._group_back_before_gallery = self.btn_group_back.isVisible()
            self.btn_group_back.hide()
        for widget in (
            self.result_view,
            self.results_view_segment,
            self.btn_shot_list,
            self.btn_export_tasks,
        ):
            widget.setVisible(not active)
        self.results_size_cluster.show()
        self.gallery_results.setVisible(active)
        if active:
            self.gallery_results.set_display_scale(self.results_size_slider.value())
        if not active and getattr(self, "_group_back_before_gallery", False):
            self.btn_group_back.show()
            self._group_back_before_gallery = False
        if active and self.browse_stack.currentWidget() is not self.results_slot:
            self.browse_stack.setCurrentWidget(self.results_slot)
        self._sync_docked_preview_face()
        self.fit_results_toolbar()
        board = getattr(self, "gallery_board", None)
        if active and board is not None and board.isVisible():
            QTimer.singleShot(0, board.refit)

    def set_group_return(self, label: str, tip: str = "") -> None:
        """Show a compact back chip in the results status row, or hide it."""
        text = str(label or "").strip()
        button = self.btn_group_back
        if not text:
            self._group_back_before_gallery = False
            button.hide()
            button.setToolTip("")
            self.fit_results_toolbar()
            return
        button.setText(text)
        button.setToolTip(str(tip or "").strip())
        if getattr(self, "_gallery_results_active", False):
            self._group_back_before_gallery = True
            button.hide()
            self.fit_results_toolbar()
            return
        button.show()
        self.fit_results_toolbar()

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        timer = getattr(self, "_viewport_budget_timer", None)
        if timer is not None:
            timer.start()

    def _viewport_height(self) -> int | None:
        return layout_viewport_height(self.window())

    def _apply_viewport_budget(self) -> None:
        vh = self._viewport_height()
        panel = getattr(self, "search_panel", None)
        if panel is not None and hasattr(panel, "apply_viewport_budget"):
            panel.apply_viewport_budget(vh)
        panel = getattr(self, "preview_panel", None)
        if panel is not None and hasattr(panel, "apply_viewport_budget"):
            panel.apply_viewport_budget(vh)
        splitter = getattr(self, "compare_splitter", None)
        if splitter is not None and not getattr(self, "_compare_sizes_set", False) and splitter.width() > 200:
            results_floor, results_pref, preview_floor, _preview_pref = self._column_width_bounds()
            room = int(splitter.width())
            if getattr(self, "_preview_collapsed", False):
                preview_w = 36
            else:
                preview_w = min(_DOCKED_PREVIEW_WIDTH, max(preview_floor, room - results_pref))
                if room - preview_w < results_floor:
                    preview_w = max(1, room - results_floor)
            splitter.setSizes([max(0, room - preview_w), preview_w])
            self._compare_sizes_set = True
        self.fit_results_toolbar()
        self._fit_compare_columns()
        view = getattr(self, "result_view", None)
        if view is not None and hasattr(view, "set_viewport_min_height"):
            view.set_viewport_min_height(result_table_min_height(viewport_height=vh))

    def _column_width_bounds(self) -> tuple[int, int, int, int]:
        sizes = COMPONENT_SIZES
        return (
            int(sizes["results_column_min_width_floor"]),
            int(sizes["results_column_min_width"]),
            int(sizes["preview_column_min_width_floor"]),
            int(sizes["preview_column_min_width"]),
        )

    def _action_label(self, button) -> str:
        text = str(button.text() or "").strip()
        if text:
            button.setProperty("actionLabel", text)
            return text
        stored = button.property("actionLabel")
        return str(stored or button.toolTip() or "")

    def _labeled_action_width(self, button) -> int:
        if str(button.text() or "").strip():
            return max(int(button.sizeHint().width()), int(button.width()) if button.isVisible() else 0)
        label = self._action_label(button)
        return int(button.fontMetrics().horizontalAdvance(label)) + 48

    def _results_actions_width(self, mode: str) -> int:
        if self._gallery_results_active:
            return 0
        spacing = 6
        segment = int(self.results_view_segment.sizeHint().width())
        if mode == "overflow":
            more = max(28, int(self.btn_results_overflow.sizeHint().width()))
            return segment + spacing + more
        if mode == "icons":
            return segment + spacing + 28 + spacing + 28
        shot = self._labeled_action_width(self.btn_shot_list)
        export = self._labeled_action_width(self.btn_export_tasks)
        return segment + spacing + shot + spacing + export

    def _set_results_actions_mode(self, mode: str) -> None:
        """labels, icons, or overflow. Icons keep 素材篮 / 导出任务 as glyphs."""
        from ui.widgets.button_roles import set_button_role
        from ui.widgets.styles import repolish_widget

        gallery = bool(self._gallery_results_active)
        self._results_actions_compact = mode == "overflow" and not gallery
        self.results_view_segment.setVisible(not gallery)
        self.btn_results_overflow.setVisible(self._results_actions_compact)
        icon_only = mode == "icons" and not gallery
        show = mode == "labels" and not gallery
        for button in (self.btn_shot_list, self.btn_export_tasks):
            label = self._action_label(button)
            button.setToolTip(label)
            button.setVisible(show or icon_only)
            if icon_only:
                button.setText("")
                set_button_role(button, "GhostButton", chrome="viewIcon")
                button.setFixedSize(28, 28)
            elif show:
                button.setText(label)
                set_button_role(button, "GhostButton", chrome="")
                button.setMinimumSize(0, 0)
                button.setMaximumSize(16777215, 16777215)
            repolish_widget(button)

    def _open_results_overflow(self) -> None:
        """Pop the folded actions. No menu arrow: the three dots are the whole control."""
        button = self.btn_results_overflow
        self._results_overflow_menu.exec(button.mapToGlobal(QPoint(0, button.height())))

    def _fill_results_overflow_menu(self) -> None:
        menu = self._results_overflow_menu
        menu.clear()
        for button in (self.btn_shot_list, self.btn_export_tasks):
            label = button.text() or button.toolTip() or " "
            action = menu.addAction(label)
            action.triggered.connect(lambda _checked=False, target=button: target.click())

    def apply_results_action_icons(self, is_dark: bool) -> None:
        from ui.widgets.search_action_icons import back_icon, basket_icon, copy_icon, stop_icon, tasks_icon
        from ui.widgets.styles import theme_color_map

        colors = theme_color_map(bool(is_dark))
        muted = colors["MUTED"]
        ink = colors["HEADLINE"]
        size = QSize(16, 16)
        self.btn_shot_list.setIcon(basket_icon(color=ink, disabled=muted))
        self.btn_shot_list.setIconSize(size)
        self.btn_export_tasks.setIcon(tasks_icon(color=ink, disabled=muted))
        self.btn_export_tasks.setIconSize(size)
        self.btn_stop_shot_list_export.setIcon(stop_icon(color=colors["DANGER"], disabled=muted))
        self.btn_stop_shot_list_export.setIconSize(size)
        self.btn_group_back.setIcon(back_icon(color=colors["ACCENT"], disabled=muted))
        self.btn_group_back.setIconSize(size)
        copy = getattr(getattr(self, "gallery_board", None), "btn_copy", None)
        if copy is not None:
            copy.setIcon(copy_icon(color=ink, disabled=muted))
            copy.setIconSize(size)

    def fit_results_toolbar(self) -> None:
        """Keep the status chip whole. Shrink the slider, then fold actions, before cutting its text."""
        card = getattr(self, "results_card", None)
        if card is None:
            return
        margins = card.content_layout.contentsMargins()
        width = int(card.contentsRect().width()) - margins.left() - margins.right()
        if width < 80:
            return
        slider_max = int(COMPONENT_SIZES["results_size_slider_width"])
        slider_min = int(COMPONENT_SIZES["results_size_slider_width_floor"])
        back_visible = self.btn_group_back.isVisible()
        back_w = int(self.btn_group_back.sizeHint().width()) if back_visible else 0
        stop_w = int(self.btn_stop_shot_list_export.sizeHint().width()) if self.btn_stop_shot_list_export.isVisible() else 0
        # Hidden widgets drop out of the row. The stretch keeps whatever is left.
        gaps = 40 if back_visible else 30
        if stop_w:
            gaps += 10
        label_w = int(self.results_size_label.sizeHint().width())
        value_w = max(int(self.results_size_value.sizeHint().width()), 36)
        cluster_fixed = label_w + 12 + value_w
        status_w = int(self.lbl_status.sizeHint().width())
        base = back_w + stop_w + gaps + cluster_fixed + status_w
        # Words stay only while the slider can keep its full width. A narrower card
        # drops 素材篮 / 导出任务 to icons before it cuts the status sentence.
        chosen = "overflow"
        actions_w = self._results_actions_width("overflow")
        slider = slider_min
        for mode in ("labels", "icons", "overflow"):
            candidate = self._results_actions_width(mode)
            room = width - base - candidate
            need = slider_max + 24 if mode == "labels" else slider_min
            if room >= need:
                chosen = mode
                actions_w = candidate
                slider = min(slider_max, room)
                break
        self.results_size_slider.setFixedWidth(slider)
        self._set_results_actions_mode(chosen)
        status_room = width - (back_w + stop_w + gaps + cluster_fixed + slider + actions_w)
        self.lbl_status.setMinimumWidth(status_w if status_room >= status_w else max(0, status_room))

    def _fit_compare_columns(self) -> None:
        """Let results and preview share whatever width the splitter actually has."""
        if getattr(self, "_compare_fitting", False):
            return
        if self._preview_collapsed or getattr(self, "_preview_column_yielded", False):
            return
        splitter = self.compare_splitter
        results_floor, results_pref, preview_floor, preview_pref = self._column_width_bounds()
        self._compare_fitting = True
        try:
            # Drop to the floor before measuring. A stale 360+320 minimum otherwise
            # reports a width the viewport does not actually have.
            self._original_column.setMinimumWidth(results_floor)
            self.preview_column.setMinimumWidth(preview_floor)
            self.preview_panel.setMinimumWidth(preview_floor)
            self.browse_stack.setMinimumWidth(results_floor)
            host = self.parentWidget()
            total = int(splitter.width())
            if host is not None and int(host.width()) > 80:
                total = min(total, int(host.width()))
            if total < 80:
                return
            available = max(0, total - int(splitter.handleWidth()))
            if available >= results_pref + preview_pref:
                results_min, preview_min = results_pref, preview_pref
            else:
                preview_min = min(preview_pref, max(preview_floor, available - results_pref))
                results_min = min(results_pref, max(results_floor, available - preview_min))
                if results_min + preview_min > available > 0:
                    preview_min = max(1, min(preview_floor, available // 3))
                    results_min = max(1, available - preview_min)
            self._original_column.setMinimumWidth(results_min)
            self.preview_column.setMinimumWidth(preview_min)
            self.preview_panel.setMinimumWidth(preview_min)
            self.browse_stack.setMinimumWidth(min(results_min, results_floor))
            sizes = splitter.sizes()
            if len(sizes) != 2:
                return
            results_w, preview_w = int(sizes[0]), int(sizes[1])
            toolbar_need = (
                (int(self.btn_group_back.sizeHint().width()) + 10 if self.btn_group_back.isVisible() else 0)
                + int(self.results_size_cluster.sizeHint().width())
                + int(self.results_actions.sizeHint().width())
                + 20
            )
            if results_w < toolbar_need and preview_w > preview_min:
                give = min(toolbar_need - results_w, preview_w - preview_min)
                if give > 0:
                    splitter.setSizes([results_w + give, preview_w - give])
            self.updateGeometry()
        finally:
            self._compare_fitting = False

    def adopt_preview_width(self) -> None:
        """After the page grows, bring a squeezed preview back up to the docked width."""
        if getattr(self, "_preview_collapsed", False):
            return
        if getattr(self, "_preview_column_yielded", False):
            return
        splitter = getattr(self, "compare_splitter", None)
        if splitter is None or splitter.width() <= 200:
            return
        sizes = splitter.sizes()
        if len(sizes) != 2:
            return
        preview_w = int(sizes[1])
        target = _DOCKED_PREVIEW_WIDTH
        if preview_w >= target:
            return
        _results_floor, results_min, _preview_floor, _preview_pref = self._column_width_bounds()
        column = getattr(self, "_original_column", None)
        if column is not None:
            results_min = int(column.minimumWidth())
        spare = int(sizes[0]) - results_min
        if spare <= 0:
            return
        give = min(target - preview_w, spare)
        splitter.setSizes([int(sizes[0]) - give, preview_w + give])

    def set_preview_maximized(self, maximized: bool) -> None:
        """Preview is a dialog now; do not hide the browse layout."""
        del maximized
        self._preview_layout_maximized = False

    def is_preview_maximized(self) -> bool:
        return False

    @property
    def search_collapsed(self) -> bool:
        return bool(self._search_collapsed)

    @property
    def preview_collapsed(self) -> bool:
        return bool(self._preview_collapsed)

    def _wire_workspace_chrome(self) -> None:
        self.search_panel.btn_collapse.clicked.connect(
            lambda: self.set_search_collapsed(not self._search_collapsed)
        )
        self.preview_panel.btn_collapse.clicked.connect(
            lambda: self.set_preview_collapsed(not self._preview_collapsed)
        )
        board = getattr(self, "gallery_board", None)
        if board is not None:
            board.btn_collapse.clicked.connect(lambda: self.set_preview_collapsed(not self._preview_collapsed))
        self.btn_preview_restore.clicked.connect(lambda: self.set_preview_collapsed(False))
        self.results_size_slider.valueChanged.connect(self._on_results_size_slider)
        self.results_size_slider.sliderReleased.connect(self._on_results_size_released)
        self.compare_splitter.splitterMoved.connect(lambda *_args: self._schedule_video_follow())

    def _schedule_video_follow(self) -> None:
        window = self.window()
        schedule = getattr(window, "_schedule_preview_video_frame", None)
        if callable(schedule):
            schedule()

    def _apply_search_collapse_label(self) -> None:
        button = self.search_panel.btn_collapse
        window = self.window()
        texts = getattr(window, "texts", None) or {}
        if self._search_collapsed:
            button.setText("«")
            button.setToolTip(str(texts.get("search_card_expand", "展开搜索栏")))
        else:
            button.setText("»")
            button.setToolTip(str(texts.get("search_card_collapse", "收起搜索栏")))

    def set_search_collapsed(self, collapsed: bool, *, emit: bool = True) -> None:
        """Fold the query body. The same button stays on the left of the card."""
        collapsed = bool(collapsed)
        self._search_collapsed = collapsed
        panel = self.search_panel
        from_h = int(panel.height())
        panel.set_query_collapsed(collapsed)
        self._apply_search_collapse_label()
        if self._motion_enabled():
            self._animate_height(panel, int(panel.height()), from_h=from_h)
        self._schedule_video_follow()
        if emit:
            self.search_collapsed_changed.emit(collapsed)

    def _motion_enabled(self) -> bool:
        """Panel motion is for on-screen sessions; tests stay frame-exact."""
        if os.environ.get("VIDEOSEEK_TEST_MODE"):
            return False
        app = QGuiApplication.instance()
        if app is None or str(app.platformName()).lower() == "offscreen":
            return False
        window = self.window()
        return bool(self.isVisible() and (window is None or window.isVisible()))

    def _animate_height(self, widget, target_h: int, *, from_h: int | None = None) -> QPropertyAnimation | None:
        """Slide a fixed-height card to its new height, then re-pin it."""
        start_h = int(widget.height()) if from_h is None else int(from_h)
        target_h = int(target_h)
        previous = getattr(self, "_height_animation", None)
        if previous is not None:
            try:
                previous.stop()
            except RuntimeError:
                pass  # DeleteWhenStopped already reclaimed it
            self._height_animation = None
        if start_h == target_h:
            return None
        widget.setMinimumHeight(0)
        anim = QPropertyAnimation(widget, b"maximumHeight", self)
        anim.setDuration(_COLLAPSE_TRANSITION_MS)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.setStartValue(start_h)
        anim.setEndValue(target_h)

        def _finish() -> None:
            widget.setFixedHeight(target_h)
            self._schedule_video_follow()

        anim.finished.connect(_finish)
        self._height_animation = anim
        anim.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)
        return anim

    def _animate_splitter(self, target_left: int, target_right: int, *, on_done=None) -> QVariantAnimation:
        """Move the compare splitter to new sizes over the transition window."""
        splitter = self.compare_splitter
        start = [int(v) for v in splitter.sizes()]
        if len(start) != 2:
            splitter.setSizes([int(target_left), int(target_right)])
            if on_done is not None:
                on_done()
            return None
        target_left, target_right = int(target_left), int(target_right)
        anim = QVariantAnimation(self)
        anim.setDuration(_COLLAPSE_TRANSITION_MS)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)

        def _step(value) -> None:
            t = float(value)
            left = round(start[0] + (target_left - start[0]) * t)
            right = round(start[1] + (target_right - start[1]) * t)
            splitter.setSizes([left, right])

        def _finish() -> None:
            splitter.setSizes([target_left, target_right])
            self._schedule_video_follow()
            if on_done is not None:
                on_done()

        anim.valueChanged.connect(_step)
        anim.finished.connect(_finish)
        self._splitter_animation = anim
        anim.start(QVariantAnimation.DeletionPolicy.DeleteWhenStopped)
        return anim

    def set_preview_collapsed(self, collapsed: bool, *, emit: bool = True) -> None:
        """Hide the player card and keep a restore tab on the right edge."""
        collapsed = bool(collapsed)
        self._preview_collapsed = collapsed
        splitter = self.compare_splitter
        column = self.preview_column
        animate = self._motion_enabled()
        previous = getattr(self, "_splitter_animation", None)
        if previous is not None:
            try:
                previous.stop()
            except RuntimeError:
                pass  # DeleteWhenStopped already reclaimed it
            self._splitter_animation = None
        if collapsed:
            sizes = splitter.sizes()
            if len(sizes) == 2 and int(sizes[1]) > 80:
                self._preview_width_before_collapse = int(sizes[1])
            self.preview_panel.hide()
            board = getattr(self, "gallery_board", None)
            if board is not None:
                board.hide()
            self.btn_preview_restore.show()
            column.setMinimumWidth(36)
            total = max(int(splitter.width()), sum(int(part) for part in sizes))
            if total > 80:
                if animate:
                    self._animate_splitter(
                        max(0, total - 36),
                        36,
                        on_done=lambda: column.setMaximumWidth(36),
                    )
                else:
                    column.setMaximumWidth(36)
                    splitter.setSizes([max(0, total - 36), 36])
            else:
                column.setMaximumWidth(36)
        else:
            self.btn_preview_restore.hide()
            _results_floor, _results_pref, preview_floor, _preview_pref = self._column_width_bounds()
            column.setMaximumWidth(16777215)
            self._sync_docked_preview_face()
            sizes = splitter.sizes()
            total = max(int(splitter.width()), sum(int(part) for part in sizes))
            target = max(preview_floor, int(self._preview_width_before_collapse or _DOCKED_PREVIEW_WIDTH))
            if total > preview_floor + _results_floor:
                target = min(target, total - _results_floor)
            if animate and total > target + 80:
                column.setMinimumWidth(36)
                self._animate_splitter(
                    max(0, total - target),
                    target,
                    on_done=lambda: self._finish_preview_expand(preview_floor),
                )
            else:
                column.setMinimumWidth(preview_floor)
                if total > target + 80:
                    splitter.setSizes([max(0, total - target), target])
                self._fit_compare_columns()
                fit = getattr(self.preview_panel, "_fit_host_aspect", None)
                if callable(fit):
                    QTimer.singleShot(0, fit)
        self._schedule_video_follow()
        if emit:
            self.preview_collapsed_changed.emit(collapsed)

    def _finish_preview_expand(self, preview_floor: int) -> None:
        column = self.preview_column
        column.setMinimumWidth(preview_floor)
        self._fit_compare_columns()
        fit = getattr(self.preview_panel, "_fit_host_aspect", None)
        if callable(fit):
            QTimer.singleShot(0, fit)

    def yield_preview_column(self, yielded: bool) -> None:
        """Give the docked column to the large preview. The info card width stays fixed."""
        yielded = bool(yielded)
        splitter = self.compare_splitter
        column = self.preview_column
        if yielded:
            if getattr(self, "_preview_column_yielded", False):
                self.preview_panel.hide()
                board = getattr(self, "gallery_board", None)
                if board is not None:
                    board.hide()
                self.btn_preview_restore.hide()
                return
            sizes = splitter.sizes()
            self._preview_column_yielded = True
            self._preview_column_width_before_yield = int(sizes[1]) if len(sizes) == 2 else 0
            self._preview_column_collapsed_before_yield = bool(self._preview_collapsed)
            self.preview_panel.hide()
            board = getattr(self, "gallery_board", None)
            if board is not None:
                board.hide()
            self.btn_preview_restore.hide()
            column.setMinimumWidth(0)
            column.setMaximumWidth(0)
            total = max(int(splitter.width()), sum(int(part) for part in sizes))
            splitter.setSizes([max(total, 1), 0])
            self._schedule_video_follow()
            return
        if not getattr(self, "_preview_column_yielded", False):
            self._sync_docked_preview_face()
            return
        self._preview_column_yielded = False
        if self._preview_column_collapsed_before_yield:
            self.set_preview_collapsed(True, emit=False)
            return
        _results_floor, _results_pref, preview_floor, _preview_pref = self._column_width_bounds()
        column.setMinimumWidth(preview_floor)
        column.setMaximumWidth(16777215)
        self.btn_preview_restore.hide()
        self._sync_docked_preview_face()
        width = int(getattr(self, "_preview_column_width_before_yield", 0) or 0)
        if width < preview_floor:
            width = _DOCKED_PREVIEW_WIDTH
        total = max(int(splitter.width()), width + int(self._original_column.minimumWidth()))
        splitter.setSizes([max(0, total - width), width])
        self._fit_compare_columns()
        self._schedule_video_follow()

    def set_results_display_scale(self, percent: int, *, emit: bool = True, snap: bool = False) -> None:
        from ui.widgets.result_grid import clamp_result_scale_percent

        percent = clamp_result_scale_percent(percent, snap=snap)
        slider = self.results_size_slider
        slider.blockSignals(True)
        slider.setValue(percent)
        slider.blockSignals(False)
        self.results_size_value.setText(f"{percent}%")
        self.result_view.set_display_scale(percent)
        gallery = getattr(self, "gallery_results", None)
        if gallery is not None:
            gallery.set_display_scale(percent)
        if emit:
            self.results_scale_settled.emit(percent)

    def _on_results_size_slider(self, value: int) -> None:
        # Dragging only resizes the cards. Saving and sharper thumbnails wait for release.
        dragging = self.results_size_slider.isSliderDown()
        self.set_results_display_scale(value, emit=not dragging, snap=not dragging)

    def _on_results_size_released(self) -> None:
        self.set_results_display_scale(self.results_size_slider.value(), emit=True, snap=True)


