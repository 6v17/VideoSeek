"""Result table/grid host: populate helpers + async thumbnail cell updates."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget

from ui.widgets.button_roles import set_button_role

from ui.widgets.result_grid import RESULT_SCALE_DEFAULT, ResultGrid, clamp_result_scale_percent, grid_thumb_pixel_size
from ui.widgets.result_table import ResultTable
from ui.widgets.table_specs import LOCAL_SEARCH_TABLE_SPEC

THUMB_COLUMN = int(LOCAL_SEARCH_TABLE_SPEC.thumb_column or 1)

VIEW_TABLE = "table"
VIEW_GRID = "grid"
_EMPTY_CLUSTER_WIDTH = 420
_EMPTY_CLUSTER_PAD = 16


class _SearchEmptyCluster(QWidget):
    """The idle prompt. A short field, not a second card filling the results pane."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("SearchEmptyCluster")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setMaximumWidth(_EMPTY_CLUSTER_WIDTH + _EMPTY_CLUSTER_PAD * 2)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Maximum)


def table_display_metrics(scale_percent: int = RESULT_SCALE_DEFAULT) -> tuple[int, int]:
    """Row height and preview-column width for the list view at this size."""
    factor = clamp_result_scale_percent(scale_percent) / 100.0
    preview = next((col for col in LOCAL_SEARCH_TABLE_SPEC.columns if col.key == "preview"), None)
    row_h = max(72, int(round(int(LOCAL_SEARCH_TABLE_SPEC.row_height) * factor)))
    preview_w = max(140, int(round(int(getattr(preview, "width", None) or 220) * factor)))
    return row_h, preview_w


def shared_result_thumb_size(scale_percent: int = RESULT_SCALE_DEFAULT) -> tuple[int, int]:
    """One decode size for the list and the grid.

    The cache key includes pixel size. The two views used to ask for different
    sizes, so switching missed and decoded again. On a user machine that decode
    is an HTTP ffmpeg seek.
    """
    from ui.widgets.thumb_cell import screen_thumb_scale

    grid_w, grid_h = grid_thumb_pixel_size(scale_percent)
    row_h, preview_w = table_display_metrics(scale_percent)
    scale = screen_thumb_scale()
    table_w = int(round(int(preview_w) * scale))
    table_h = int(round(int(row_h) * scale))
    return max(int(grid_w), table_w), max(int(grid_h), table_h)


class ResultView(QWidget):
    """Wraps result table/grid; controllers call populate / set_thumbnail instead of setCellWidget."""

    view_mode_changed = Signal(str)
    example_clicked = Signal(str)

    def __init__(
        self,
        parent=None,
        *,
        table: ResultTable | None = None,
        min_table_height: int | None = None,
        view_mode: str = VIEW_TABLE,
    ):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._busy = False
        self._empty_message = ""
        self._mode = VIEW_GRID if str(view_mode or "").strip().lower() == VIEW_GRID else VIEW_TABLE
        self._scale_percent = RESULT_SCALE_DEFAULT

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.stack = QStackedWidget()
        self.stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        if min_table_height is not None:
            self.stack.setMinimumHeight(min_table_height)

        self.content_stack = QStackedWidget()
        self.table = table if table is not None else ResultTable()
        if min_table_height is not None:
            self.table.setMinimumHeight(min_table_height)
        self.grid = ResultGrid(min_height=min_table_height)
        self.content_stack.addWidget(self.table)
        self.content_stack.addWidget(self.grid)

        self.empty_panel = QWidget()
        empty_layout = QVBoxLayout(self.empty_panel)
        empty_layout.setContentsMargins(24, 32, 24, 32)
        empty_layout.setSpacing(0)
        self.empty_state = _SearchEmptyCluster()
        state_layout = QVBoxLayout(self.empty_state)
        state_layout.setContentsMargins(
            _EMPTY_CLUSTER_PAD, _EMPTY_CLUSTER_PAD, _EMPTY_CLUSTER_PAD, _EMPTY_CLUSTER_PAD
        )
        state_layout.setSpacing(0)
        self.empty_hint = QLabel()
        self.empty_hint.setObjectName("LibraryEmptyHint")
        self.empty_hint.setAlignment(Qt.AlignCenter)
        self.empty_hint.setWordWrap(True)
        self.empty_hint.setMaximumWidth(_EMPTY_CLUSTER_WIDTH)
        state_layout.addWidget(self.empty_hint)
        self.example_row = QWidget()
        self.example_layout = QHBoxLayout(self.example_row)
        self.example_layout.setContentsMargins(0, 8, 0, 0)
        self.example_layout.setSpacing(8)
        self.example_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._example_buttons: list[QPushButton] = []
        self.example_row.hide()
        state_layout.addWidget(self.example_row)
        # Center by alignment, not by addStretch() sandwiches: the wrapped hint
        # propagates heightForWidth up the chain, and a hfw widget squeezed
        # between stretches collapses to its font-minimum height, clipping the
        # text top/bottom even with surplus space.
        empty_layout.addWidget(self.empty_state, 0, Qt.AlignmentFlag.AlignCenter)

        self.stack.addWidget(self.content_stack)
        self.stack.addWidget(self.empty_panel)
        layout.addWidget(self.stack)
        self._apply_mode_widget()
        self._sync_empty_overlay()

    @property
    def result_table(self) -> ResultTable:
        return self.table

    @property
    def view_mode(self) -> str:
        return self._mode

    @property
    def display_scale_percent(self) -> int:
        return int(self._scale_percent)

    def set_display_scale(self, scale_percent: int) -> None:
        """Resize grid cards and table rows. Cached frames are drawn again at the new size."""
        self._scale_percent = clamp_result_scale_percent(scale_percent)
        self.grid.set_display_scale(self._scale_percent)
        self._apply_table_scale()
        # Thumb delegate paints from source pixmaps; force a redraw at the new cell size.
        self.table.viewport().update()

    def set_view_mode(self, mode: str, *, emit: bool = True) -> None:
        next_mode = VIEW_GRID if str(mode or "").strip().lower() == VIEW_GRID else VIEW_TABLE
        if next_mode == self._mode:
            self._apply_mode_widget()
            return
        self._mode = next_mode
        self._apply_mode_widget()
        self._sync_empty_overlay()
        if emit:
            self.view_mode_changed.emit(self._mode)

    def set_group_banner(self, title: str, back_text: str = "") -> None:
        """No-op. Grid drill-in returns from the status-row chip, not a bar above the list."""
        del title, back_text

    def set_viewport_min_height(self, height: int) -> None:
        """One floor for the stack. Child table/grid mins must not stack on top of it."""
        height = max(120, int(height))
        self.stack.setMinimumHeight(height)
        self.table.setMinimumHeight(0)
        self.grid.setMinimumHeight(0)

    def _apply_mode_widget(self) -> None:
        self.content_stack.setCurrentWidget(self.grid if self._mode == VIEW_GRID else self.table)

    def set_empty_message(self, text: str) -> None:
        self._empty_message = str(text or "").strip()
        self.empty_hint.setText(self._empty_message)
        self._fit_empty_cluster()

    def set_empty_examples(self, examples: list[str]) -> None:
        """Clickable sample queries shown under the idle empty line."""
        while self.example_layout.count():
            item = self.example_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._example_buttons.clear()
        labels = [str(item or "").strip() for item in examples or []]
        labels = [item for item in labels if item]
        for label in labels:
            button = QPushButton(label)
            set_button_role(button, "GhostButton", chrome="exampleChip")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _checked=False, value=label: self.example_clicked.emit(value))
            self.example_layout.addWidget(button)
            self._example_buttons.append(button)
        self.example_row.setVisible(bool(labels))
        self._fit_empty_cluster()

    def showEvent(self, event):  # noqa: N802 — Qt API
        super().showEvent(event)
        self._fit_empty_cluster()
        panel_layout = self.empty_panel.layout()
        if panel_layout is not None:
            panel_layout.activate()

    def _fit_empty_cluster(self) -> None:
        """Keep every example on the first line. A late width change was hiding the last chip."""
        for button in self._example_buttons:
            button.ensurePolished()
        self.empty_hint.ensurePolished()
        hint_w = self.empty_hint.sizeHint().width() if self.empty_hint.text() else 0
        row_w = self.example_row.sizeHint().width() if self._example_buttons else 0
        cluster = max(hint_w, row_w, 1)
        outer = _EMPTY_CLUSTER_WIDTH + _EMPTY_CLUSTER_PAD * 2
        self.empty_state.setMinimumWidth(min(cluster + _EMPTY_CLUSTER_PAD * 2, outer))
        self.empty_state.setMaximumWidth(outer)
        self.empty_state.updateGeometry()

    def set_busy(self, busy: bool) -> None:
        self._busy = bool(busy)
        self._sync_empty_overlay()

    def _has_results(self) -> bool:
        if self._mode == VIEW_GRID:
            return self.grid.count() > 0
        return self.table.rowCount() > 0

    def _sync_empty_overlay(self) -> None:
        if self._busy or self._has_results():
            self.stack.setCurrentWidget(self.content_stack)
            self._apply_mode_widget()
        else:
            if self._empty_message:
                self.empty_hint.setText(self._empty_message)
            self.stack.setCurrentWidget(self.empty_panel)

    def clear(self) -> None:
        self.table.clear_results()
        self.grid.clear()
        self._sync_empty_overlay()

    def _apply_table_scale(self) -> None:
        row_h, preview_w = table_display_metrics(self._scale_percent)
        header = self.table.verticalHeader()
        header.setDefaultSectionSize(row_h)
        self.table.apply_display_row_height(row_h)
        bar = self.table.verticalScrollBar()
        if bar is not None:
            bar.setSingleStep(row_h)
        column = int(
            LOCAL_SEARCH_TABLE_SPEC.thumb_column
            if LOCAL_SEARCH_TABLE_SPEC.thumb_column is not None
            else THUMB_COLUMN
        )
        self.table.setColumnWidth(column, preview_w)
        # Default section size covers new rows; touch existing ones for immediate feedback.
        for row in range(self.table.rowCount()):
            self.table.setRowHeight(row, row_h)
        sync = getattr(self.table, "_schedule_sync_action_editors", None)
        if callable(sync):
            sync()

    def populate_local(
        self,
        results,
        on_preview,
        on_locate,
        on_export,
        texts,
        on_deep_locate=None,
        on_add_to_shot_list=None,
        *,
        clip_score_mode: bool = False,
        low_confidence_score: float | None = None,
        rank_offset: int = 0,
        highlight_query: str = "",
        dialogue_match_mode: str = "",
    ) -> None:
        kwargs = dict(
            results=results,
            on_preview=on_preview,
            on_locate=on_locate,
            on_export=on_export,
            texts=texts,
            on_deep_locate=on_deep_locate,
            on_add_to_shot_list=on_add_to_shot_list,
            clip_score_mode=clip_score_mode,
            low_confidence_score=low_confidence_score,
            rank_offset=rank_offset,
            highlight_query=highlight_query,
            dialogue_match_mode=dialogue_match_mode,
        )
        if self._mode == VIEW_GRID:
            self.table.clear_results()
            self.grid.populate(**kwargs)
        else:
            self.grid.clear()
            self.table.populate_results(**kwargs)
            self._apply_table_scale()
        self._sync_empty_overlay()

    def append_local(
        self,
        results,
        on_preview,
        on_locate,
        on_export,
        texts,
        on_deep_locate=None,
        on_add_to_shot_list=None,
        *,
        clip_score_mode: bool = False,
        low_confidence_score: float | None = None,
        rank_offset: int = 0,
        highlight_query: str = "",
        dialogue_match_mode: str = "",
    ) -> None:
        kwargs = dict(
            results=results,
            on_preview=on_preview,
            on_locate=on_locate,
            on_export=on_export,
            texts=texts,
            on_deep_locate=on_deep_locate,
            on_add_to_shot_list=on_add_to_shot_list,
            clip_score_mode=clip_score_mode,
            low_confidence_score=low_confidence_score,
            rank_offset=rank_offset,
            highlight_query=highlight_query,
            dialogue_match_mode=dialogue_match_mode,
        )
        if self._mode == VIEW_GRID:
            self.grid.append(**kwargs)
        else:
            self.table.append_results(**kwargs)
            self._apply_table_scale()
        self._sync_empty_overlay()

    def set_thumbnail(self, row: int, pixmap, column: int | None = None) -> None:
        del column
        if self._mode == VIEW_GRID:
            self.grid.set_thumbnail(row, pixmap)
            return
        if pixmap is None or (isinstance(pixmap, QPixmap) and pixmap.isNull()):
            self.table.set_thumbnail(int(row), None)
        else:
            self.table.set_thumbnail(int(row), pixmap)

    def has_thumbnail(self, row: int) -> bool:
        """True when this hit already has a decoded preview frame."""
        row = int(row)
        if self._mode == VIEW_GRID:
            items = getattr(self.grid, "_items", None) or []
            if row < 0 or row >= len(items):
                return False
            pix = items[row].get("pixmap")
            return pix is not None and not (isinstance(pix, QPixmap) and pix.isNull())
        pix = self.table.thumbnail_pixmap(row)
        return pix is not None and not pix.isNull()
