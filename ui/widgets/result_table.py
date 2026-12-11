"""Virtualized local-search results: QTableView + SearchResultTableModel + delegates.

Off-screen rows do not host action QPushButtons; editors open only for the
viewport (±1 row). Thumbnails are painted by SearchResultThumbDelegate.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QCursor, QGuiApplication, QIcon, QPixmap, QWheelEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QMenu,
    QPushButton,
    QTableView,
    QWidget,
)

from ui.views.table_views import _build_result_actions, _configure_table_action_button, _fallback_text

from ui.widgets.button_roles import name_table_corner_button, set_button_role
from ui.widgets.search_action_icons import (
    basket_icon,
    export_icon,
    folder_icon,
    play_icon,
    target_icon,
)
from ui.widgets.search_result_delegates import (
    SearchResultActionsDelegate,
    SearchResultPlainDelegate,
    SearchResultScoreDelegate,
    SearchResultThumbDelegate,
    SearchResultVideoDelegate,
    group_badge_chip_rect,
)
from ui.widgets.search_result_table_model import (
    GroupMetaRole,
    HitPayloadRole,
    SearchResultTableModel,
    ThumbRole,
)
from ui.widgets.result_grid import scaled_icon_button
from ui.widgets.table_scroll import apply_table_wheel
from ui.widgets.table_specs import LOCAL_SEARCH_TABLE_SPEC, LocalSearchCol

_HOVER_COMMANDS = ("preview", "locate", "deep_locate", "export", "add")
_ROW_ICON_SIZE = 16
_ROW_BUTTON_SIZE = 26
_ROW_ICON_SOURCE = 32
_ROW_HOVER_ICONS: dict[tuple[str, bool], QIcon] = {}


def row_action_size(row_h: int) -> tuple[int, int]:
    """List hover buttons. 26px with a 16px glyph on the 100% row."""
    side, icon = scaled_icon_button(
        _ROW_BUTTON_SIZE,
        _ROW_ICON_SIZE,
        row_h,
        int(LOCAL_SEARCH_TABLE_SPEC.row_height),
    )
    side = min(side, max(_ROW_BUTTON_SIZE, int(row_h) - 12))
    icon = min(icon, max(_ROW_ICON_SIZE, side - 6))
    return side, icon


def _row_hover_icon(command_id: str) -> QIcon:
    """Stroke icon in the current theme. Cached per action and light/dark."""
    app = QApplication.instance()
    dark = True
    if app is not None and app.property("videoseek_is_dark") is not None:
        dark = bool(app.property("videoseek_is_dark"))
    key = (command_id, dark)
    cached = _ROW_HOVER_ICONS.get(key)
    if cached is not None:
        return cached
    from ui.widgets.styles import theme_color_map

    colors = theme_color_map(dark)
    kwargs = {
        "color": colors["TEXT"],
        "disabled": colors["MUTED"],
        "active": colors["HEADLINE"],
        "size": _ROW_ICON_SOURCE,
    }
    makers = {
        "preview": play_icon,
        "locate": folder_icon,
        "deep_locate": target_icon,
        "export": export_icon,
        "add": basket_icon,
    }
    icon = makers[command_id](**kwargs)
    _ROW_HOVER_ICONS[key] = icon
    return icon


class _RowHoverActions(QFrame):
    """One row of actions, opening to the left of the action column."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("ResultRowHoverActions")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._inner = QWidget(self)
        self._inner.setAutoFillBackground(False)
        layout = QHBoxLayout(self._inner)
        layout.setContentsMargins(4, 3, 4, 3)
        layout.setSpacing(6)
        self._anchor_right = 0
        self._anchor_y = 0
        self._full_width = 1
        self._button_side = _ROW_BUTTON_SIZE
        self._icon_side = _ROW_ICON_SIZE
        self.hide()

    def set_metrics(self, button_side: int, icon_side: int) -> None:
        self._button_side = max(16, int(button_side))
        self._icon_side = max(10, min(int(icon_side), self._button_side - 6))
        self._apply_button_metrics()

    def _apply_button_metrics(self) -> None:
        layout = self._inner.layout()
        buttons: list[QPushButton] = []
        for index in range(layout.count()):
            widget = layout.itemAt(index).widget()
            if isinstance(widget, QPushButton):
                buttons.append(widget)
        if not buttons:
            return
        for button in buttons:
            button.setFixedSize(self._button_side, self._button_side)
            button.setIconSize(QSize(self._icon_side, self._icon_side))
        margins = layout.contentsMargins()
        width = margins.left() + margins.right()
        for index, button in enumerate(buttons):
            width += button.width()
            if index:
                width += layout.spacing()
        height = self._button_side + margins.top() + margins.bottom()
        self._full_width = max(36, width)
        self._inner.setFixedSize(self._full_width, height)
        if self.isVisible():
            self._apply_width(self._full_width)

    def set_commands(self, commands: list[tuple[str, str, str, object]]) -> None:
        layout = self._inner.layout()
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        created: list[QPushButton] = []
        for command_id, label, tip, callback in commands:
            button = _configure_table_action_button(QPushButton())
            set_button_role(button, "GhostButton", chrome="rowHover")
            button.setProperty("rowAction", command_id)
            button.setIcon(_row_hover_icon(command_id))
            button.setIconSize(QSize(self._icon_side, self._icon_side))
            shown = str(tip or "").strip() or label
            button.setToolTip(shown)
            button.setAccessibleName(shown)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFixedSize(self._button_side, self._button_side)
            button.clicked.connect(lambda _checked=False, callback=callback: callback())
            layout.addWidget(button)
            created.append(button)
        margins = layout.contentsMargins()
        width = margins.left() + margins.right()
        for index, button in enumerate(created):
            width += button.width()
            if index:
                width += layout.spacing()
        height = self._button_side + margins.top() + margins.bottom()
        self._full_width = max(36, width)
        self.setMinimumSize(0, 0)
        self.setMaximumSize(16777215, 16777215)
        self._inner.setFixedSize(self._full_width, height)
        self.setMouseTracking(True)
        self._inner.setMouseTracking(True)
        for button in created:
            button.setMouseTracking(True)
            button.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def content_height(self) -> int:
        return max(26, self._inner.height())

    def snap_open(self, right: int, y: int) -> None:
        self._anchor_right = int(right)
        self._anchor_y = int(y)
        self._apply_width(self._full_width)
        self.show()

    def slide_open(self, right: int, y: int) -> None:
        self.snap_open(right, y)

    def slide_closed(self) -> None:
        self.hide()
        self._apply_width(0)

    def move_anchor(self, right: int, y: int) -> None:
        self._anchor_right = int(right)
        self._anchor_y = int(y)
        self._apply_width(self._full_width if self.isVisible() else 0)

    def finish_slide(self) -> None:
        return

    def _apply_width(self, value) -> None:
        width = max(0, int(value))
        height = self.content_height()
        self._inner.setGeometry(0, 0, self._full_width, height)
        self.setGeometry(self._anchor_right - width, self._anchor_y, width, height)


class ResultTable(QTableView):
    """Local vector search results (7 columns, preview column) — virtualized."""

    group_toggle_requested = Signal(int)

    # Screens of decoded thumbnails to keep around the viewport. Same policy
    # as ResultGrid: refillable from the LRU thumb cache, so scrolled-past
    # rows must not pin one ~40 KB pixmap each for the session.
    _THUMB_RETAIN_SCREENS = 2

    def __init__(self, parent=None):
        super().__init__(parent)
        self.spec = LOCAL_SEARCH_TABLE_SPEC
        self._display_row_height = int(self.spec.row_height)
        self._open_action_rows: set[int] = set()
        self._sync_actions_scheduled = False
        self._pending_restore: tuple[int, int | None] | None = None
        self.hover_row = -1
        self._hover_viewport_pos: QPoint | None = None
        self._hover_bar = _RowHoverActions(self.viewport())
        self._hover_bar.installEventFilter(self)
        self.apply_display_row_height(self._display_row_height)

        self.result_model = SearchResultTableModel(self)
        self.setModel(self.result_model)

        self._thumb_delegate = SearchResultThumbDelegate(self)
        self._video_delegate = SearchResultVideoDelegate(self)
        self._actions_delegate = SearchResultActionsDelegate(self)
        self.setItemDelegateForColumn(int(LocalSearchCol.PREVIEW), self._thumb_delegate)
        self.setItemDelegateForColumn(int(LocalSearchCol.VIDEO), self._video_delegate)
        self.setItemDelegateForColumn(int(LocalSearchCol.ACTIONS), self._actions_delegate)
        self._score_delegate = SearchResultScoreDelegate(self)
        self.setItemDelegateForColumn(int(LocalSearchCol.SCORE), self._score_delegate)
        self._thumb_delegate.group_toggle_requested.connect(self.group_toggle_requested)
        self._plain_delegate = SearchResultPlainDelegate(self)
        self.setItemDelegate(self._plain_delegate)
        # Loading placeholders breathe between two neutral tones until thumbs land.
        # The timer stops itself once no visible row is waiting for a thumbnail.
        self._thumb_shimmer_timer = QTimer(self)
        self._thumb_shimmer_timer.setInterval(650)
        self._thumb_shimmer_timer.timeout.connect(self._toggle_thumb_shimmer)
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self.viewport().setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.viewport().setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.viewport().customContextMenuRequested.connect(self._on_viewport_context_menu)

        self._apply_spec()
        self.verticalScrollBar().valueChanged.connect(self._on_vertical_scroll)
        # Geometry changes (resize / scale) also change which rows are visible.
        self.verticalHeader().sectionResized.connect(lambda *_: self._schedule_sync_action_editors())

    def _apply_spec(self) -> None:
        spec = self.spec
        self.setObjectName(spec.object_name)
        name_table_corner_button(self)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(spec.row_height)
        self.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.setAlternatingRowColors(False)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setShowGrid(False)
        self.setMinimumWidth(0)
        if spec.scroll_per_pixel:
            self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
            self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        step = max(12, int(spec.row_height or 24))
        self.verticalScrollBar().setSingleStep(step)
        self.horizontalHeader().setStretchLastSection(False)

        header = self.horizontalHeader()
        for index, column in enumerate(spec.columns):
            if column.resize == "stretch":
                header.setSectionResizeMode(index, QHeaderView.ResizeMode.Stretch)
            else:
                header.setSectionResizeMode(index, QHeaderView.ResizeMode.Fixed)
                if column.width is not None:
                    self.setColumnWidth(index, column.width)

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        hint = super().minimumSizeHint()
        return QSize(0, hint.height())

    def apply_header_labels(self, texts: dict) -> None:
        key = self.spec.texts_header_key
        if not key:
            return
        labels = texts.get(key)
        if labels:
            self.result_model.set_headers(list(labels))

    # --- QTableWidget-compatible helpers used by SearchController / ResultView ---

    def rowCount(self) -> int:  # noqa: N802
        return int(self.result_model.rowCount())

    def setRowCount(self, rows: int) -> None:  # noqa: N802
        if int(rows) <= 0:
            self.clear_results()

    def clear_results(self) -> None:
        self._thumb_shimmer_timer.stop()
        self._thumb_delegate._shimmer_phase_b = False
        self._set_hover_row(-1)
        self._close_all_action_editors()
        self.result_model.clear_rows()

    def _start_thumb_shimmer(self) -> None:
        if not self._thumb_shimmer_timer.isActive():
            self._thumb_shimmer_timer.start()

    def _toggle_thumb_shimmer(self) -> None:
        model = self.result_model
        if model is None or model.rowCount() == 0:
            self._thumb_shimmer_timer.stop()
            return
        first, last = self._visible_row_span()
        preview_col = int(LocalSearchCol.PREVIEW)
        lo = max(0, int(first) - 2)
        hi = min(int(model.rowCount()) - 1, int(last) + 2)
        pending = any(
            model.data(model.index(row, preview_col), ThumbRole) is None
            for row in range(lo, hi + 1)
        )
        if not pending:
            self._thumb_shimmer_timer.stop()
            return
        self._thumb_delegate._shimmer_phase_b = not self._thumb_delegate._shimmer_phase_b
        self.viewport().update()

    def set_thumbnail(self, row: int, pixmap) -> None:
        self.result_model.set_thumbnail(int(row), pixmap)

    def hit_payload(self, row: int) -> dict | None:
        """Hit dict for one row. Replaces the old ``QTableWidgetItem`` UserRole payload."""
        index = self.result_model.index(int(row), int(LocalSearchCol.ORDER))
        if not index.isValid():
            return None
        payload = self.result_model.data(index, HitPayloadRole)
        return dict(payload) if isinstance(payload, dict) else None

    def thumbnail_pixmap(self, row: int) -> QPixmap | None:
        index = self.result_model.index(int(row), int(LocalSearchCol.PREVIEW))
        if not index.isValid():
            return None
        thumb = self.result_model.data(index, ThumbRole)
        if isinstance(thumb, QPixmap) and not thumb.isNull():
            return thumb
        return None

    def row_is_fully_visible(self, row: int) -> bool:
        index = self.result_model.index(int(row), int(LocalSearchCol.ORDER))
        if not index.isValid():
            return False
        rect = self.visualRect(index)
        if rect.height() <= 0:
            return False
        view = self.viewport().rect()
        return rect.top() >= view.top() and rect.bottom() <= view.bottom()

    def scroll_to_row(self, row: int) -> None:
        """Move the list only when this row is outside the viewport."""
        if self.row_is_fully_visible(row):
            return
        index = self.result_model.index(int(row), int(LocalSearchCol.ORDER))
        if index.isValid():
            self.scrollTo(index, QAbstractItemView.ScrollHint.EnsureVisible)

    def reveal_row(self, row: int) -> None:
        """Mark the playing row. A row already on screen stays where it is."""
        row = int(row)
        if row < 0 or row >= self.result_model.rowCount():
            return
        visible = self.row_is_fully_visible(row)
        bar = self.verticalScrollBar()
        parked = int(bar.value())
        self.selectRow(row)
        if visible:
            if int(bar.value()) != parked:
                bar.setValue(parked)
            return
        self.scroll_to_row(row)

    def populate_results(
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
        self._close_all_action_editors()
        display_texts = texts
        if clip_score_mode:
            display_texts = dict(texts)
            headers = list(texts.get("result_headers") or [])
            if len(headers) > int(LocalSearchCol.SCORE):
                headers[int(LocalSearchCol.SCORE)] = texts.get(
                    "result_header_clip_score", headers[int(LocalSearchCol.SCORE)]
                )
                display_texts["result_headers"] = headers
        self.apply_header_labels(display_texts)
        self.result_model.set_action_handlers(
            on_preview=on_preview,
            on_locate=on_locate,
            on_export=on_export,
            on_deep_locate=on_deep_locate,
            on_add_to_shot_list=on_add_to_shot_list,
        )
        self._pending_restore = None
        self.result_model.set_hits(
            results,
            texts=texts,
            rank_offset=rank_offset,
            clip_score_mode=clip_score_mode,
            low_confidence_score=low_confidence_score,
            highlight_query=highlight_query,
            dialogue_match_mode=dialogue_match_mode,
        )
        self._schedule_sync_action_editors()
        self._start_thumb_shimmer()
        QTimer.singleShot(0, self._consume_pending_restore)

    def _consume_pending_restore(self) -> None:
        pending = self._pending_restore
        self._pending_restore = None
        if not pending:
            return
        scroll, index = pending
        QTimer.singleShot(0, lambda s=int(scroll), i=index: self.restore_viewport(s, i))

    def restore_viewport(self, scroll_value: int, selected_index: int | None = None) -> None:
        """Put the list back where it was, and mark the row the user opened."""
        bar = self.verticalScrollBar()
        bar.setValue(max(0, int(scroll_value)))
        if selected_index is None:
            return
        row = int(selected_index)
        if row < 0 or row >= self.result_model.rowCount():
            return
        self.selectRow(row)
        index = self.result_model.index(row, int(LocalSearchCol.VIDEO))
        self.scrollTo(index, QAbstractItemView.ScrollHint.EnsureVisible)

    def append_results(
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
        self.result_model.set_action_handlers(
            on_preview=on_preview,
            on_locate=on_locate,
            on_export=on_export,
            on_deep_locate=on_deep_locate,
            on_add_to_shot_list=on_add_to_shot_list,
        )
        self.result_model.append_hits(
            results,
            texts=texts,
            rank_offset=rank_offset,
            clip_score_mode=clip_score_mode,
            low_confidence_score=low_confidence_score,
            highlight_query=highlight_query,
            dialogue_match_mode=dialogue_match_mode,
        )
        self._schedule_sync_action_editors()
        self._start_thumb_shimmer()

    def viewportEvent(self, event) -> bool:  # noqa: N802
        # Hover must be read here. mouseMoveEvent coordinates are not viewport
        # coordinates, so a vertical move in the action column never hit the lane.
        kind = event.type()
        if kind in {QEvent.Type.MouseMove, QEvent.Type.HoverMove}:
            local = event.position().toPoint() if hasattr(event, "position") else event.pos()
            self._hover_viewport_pos = QPoint(local)
            self._update_hover_from_pos(local)
        elif kind == QEvent.Type.Leave:
            QTimer.singleShot(0, self._clear_hover_if_pointer_left)
        return super().viewportEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        super().mouseMoveEvent(event)
        pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
        index = self.indexAt(pos)
        hand = False
        if index.isValid() and index.column() == int(LocalSearchCol.PREVIEW):
            meta = index.data(GroupMetaRole) or {}
            if isinstance(meta, dict) and meta.get("show_badge") and meta.get("badge"):
                chip = group_badge_chip_rect(self.visualRect(index), str(meta.get("badge") or ""), self.fontMetrics())
                hand = chip.contains(pos)
        if hand or self.hover_row >= 0:
            self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            self.viewport().unsetCursor()

    def leaveEvent(self, event) -> None:  # noqa: N802
        super().leaveEvent(event)
        # Moving onto the hover bar is a child of the viewport, which also sends Leave.
        QTimer.singleShot(0, self._clear_hover_if_pointer_left)

    def _pointer_inside_row_chrome(self) -> bool:
        viewport = self.viewport()
        if viewport is None:
            return False
        pos = viewport.mapFromGlobal(QCursor.pos())
        if viewport.rect().contains(pos):
            return True
        bar = self._hover_bar
        if bar is not None and bar.isVisible():
            return bar.rect().contains(bar.mapFromGlobal(QCursor.pos()))
        return False

    def _clear_hover_if_pointer_left(self) -> None:
        if self._pointer_inside_row_chrome():
            return
        self._hover_viewport_pos = None
        self._set_hover_row(-1)

    def _pos_in_viewport(self, widget: QWidget, local: QPoint) -> QPoint | None:
        """Viewport position without QWidget.mapTo, which warns if the parent chain broke."""
        viewport = self.viewport()
        if viewport is None or widget is None:
            return None
        pos = QPoint(local)
        current = widget
        for _step in range(12):
            if current is viewport:
                return pos
            parent = current.parentWidget()
            if parent is None:
                return None
            pos += current.pos()
            current = parent
        return None

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        if event.type() in {QEvent.Type.MouseMove, QEvent.Type.HoverMove, QEvent.Type.Enter}:
            if hasattr(event, "position"):
                local = event.position().toPoint()
            else:
                local = event.pos() if hasattr(event, "pos") else QPoint(0, 0)
            pos = self._pos_in_viewport(watched, local)
            if pos is not None:
                self._hover_viewport_pos = pos
                self._update_hover_from_pos(pos)
        return super().eventFilter(watched, event)

    def _on_vertical_scroll(self, *_args) -> None:
        self._schedule_sync_action_editors()
        # Keep the open strip on the same row. Retargeting under a still
        # pointer rebuilds buttons on every pixel and feels like the list stutters.
        self._place_hover_bar()
        # Scrolling back to evicted rows re-arms the loading placeholder breath.
        self._start_thumb_shimmer()

    def _row_for_action_lane(self, viewport_pos: QPoint) -> int:
        """Follow the pointer up and down the action column, and across the open strip."""
        viewport = self.viewport()
        if viewport is None or viewport_pos.y() < 0 or viewport_pos.y() >= viewport.height():
            return -1
        action_col = int(LocalSearchCol.ACTIONS)
        action_left = self.columnViewportPosition(action_col)
        action_right = action_left + self.columnWidth(action_col)
        lane_left = action_left
        if self._hover_bar.isVisible() and self._hover_bar.width() > 24:
            lane_left = min(lane_left, self._hover_bar.x())
        if viewport_pos.x() < lane_left or viewport_pos.x() > action_right:
            return -1
        # rowAt follows a vertical move. indexAt misses once a sliver of the
        # strip sits on the row and steals the cell under the cursor.
        row = self.rowAt(viewport_pos.y())
        return row if row >= 0 else -1

    def _update_hover_from_pos(self, viewport_pos: QPoint) -> None:
        self._set_hover_row(self._row_for_action_lane(viewport_pos))

    def _set_hover_row(self, row: int) -> None:
        row = int(row)
        if row == self.hover_row:
            return
        was_open = self.hover_row >= 0 and self._hover_bar.isVisible()
        self.hover_row = row
        viewport = self.viewport()
        if viewport is not None:
            viewport.update()
        if row < 0:
            self._hover_bar.slide_closed()
            return
        self._rebuild_hover_bar()
        if was_open:
            anchor = self._hover_bar_anchor()
            if anchor is not None:
                self._hover_bar.snap_open(*anchor)
                return
        self._slide_hover_bar_open()

    def _on_viewport_context_menu(self, pos: QPoint) -> None:
        index = self.indexAt(pos)
        if not index.isValid():
            return
        self._popup_row_menu(index.row(), self.viewport().mapToGlobal(pos))

    def _row_commands(self, row: int) -> list[tuple[str, str, str, str, object]]:
        """id, menu label, hover-bar label, tip, callback."""
        ent = self.result_model.row_dict(int(row)) or {}
        handlers = self.result_model.action_handlers()
        texts = dict(self.result_model.texts or {})
        path = str(ent.get("video_path") or "").strip()
        start = float(ent.get("start_sec") or 0.0)
        end = float(ent.get("end_sec") or 0.0)
        preview_sec = ent.get("preview_sec")
        play_at = start if preview_sec is None else float(preview_sec)
        score = float(ent.get("score") or 0.0)
        kind = str(ent.get("match_kind") or "frame")
        commands: list[tuple[str, str, str, str, object]] = []

        def add(command_id: str, menu_label: str, bar_label: str, tip: str, callback) -> None:
            commands.append((command_id, menu_label, bar_label, tip, callback))

        if path and handlers.get("on_preview"):
            add(
                "preview",
                _fallback_text(texts, "preview", "预览", "Preview"),
                _fallback_text(texts, "preview", "预览", "Preview"),
                _fallback_text(texts, "preview_tip", "播放当前片段", "Play the selected clip"),
                lambda path=path, play_at=play_at, end=end: handlers["on_preview"](path, play_at, end),
            )
        if path and handlers.get("on_locate"):
            add(
                "locate",
                _fallback_text(texts, "result_menu_locate", "定位到文件夹", "Show in folder"),
                _fallback_text(texts, "locate", "定位", "Locate"),
                _fallback_text(texts, "locate_tip", "在资源管理器中定位文件", "Show the file in Explorer"),
                lambda path=path: handlers["on_locate"](path),
            )
        if path and kind == "video" and handlers.get("on_deep_locate"):
            label = _fallback_text(texts, "result_track", "追踪", "Track")
            add(
                "deep_locate",
                label,
                label,
                _fallback_text(texts, "deep_locate_tip", "", ""),
                lambda path=path, start=start, score=score: handlers["on_deep_locate"](path, start, score),
            )
        if path and handlers.get("on_export"):
            add(
                "export",
                _fallback_text(texts, "result_menu_export", "导出片段", "Export clip"),
                _fallback_text(texts, "export_clip", "导出", "Export"),
                _fallback_text(texts, "export_clip_tip", "导出片段", "Export clip"),
                lambda path=path, start=start, end=end: handlers["on_export"](path, start, end),
            )
        if path and handlers.get("on_add_to_shot_list"):
            add(
                "add",
                _fallback_text(texts, "result_menu_add", "加入素材篮", "Add to shot list"),
                _fallback_text(texts, "shot_list_add", "加入", "Add"),
                _fallback_text(texts, "shot_list_add_tip", "加入素材篮", "Add to shot list"),
                lambda path=path, start=start, end=end, score=score, kind=kind: handlers["on_add_to_shot_list"](
                    path, start, end, score, kind
                ),
            )
        timecode = str(ent.get("range_text") or "").strip()
        if timecode:
            label = _fallback_text(texts, "result_menu_copy_time", "复制时间码", "Copy timecode")
            add(
                "copy_time",
                label,
                label,
                "",
                lambda timecode=timecode: QGuiApplication.clipboard().setText(timecode),
            )
        return commands

    def row_menu_entries(self, row: int) -> list[tuple[str, object]]:
        """Labels and callbacks for a right-click anywhere on the row."""
        return [(menu_label, callback) for _command_id, menu_label, _bar_label, _tip, callback in self._row_commands(row)]

    def _rebuild_hover_bar(self) -> None:
        row = self.hover_row
        if row < 0:
            self._hover_bar.set_commands([])
            return
        commands = [
            (command_id, bar_label, tip, callback)
            for command_id, _menu_label, bar_label, tip, callback in self._row_commands(row)
            if command_id in _HOVER_COMMANDS
        ]
        self._hover_bar.set_commands(commands)
        viewport = self.viewport()
        if viewport is not None and self._hover_bar.parentWidget() is not viewport:
            self._hover_bar.setParent(viewport)
        self._hover_bar.installEventFilter(self)
        for button in self._hover_bar.findChildren(QPushButton):
            button.installEventFilter(self)

    def _hover_bar_anchor(self) -> tuple[int, int] | None:
        row = self.hover_row
        if row < 0:
            return None
        actions = self.visualRect(self.result_model.index(row, int(LocalSearchCol.ACTIONS)))
        row_rect = self.visualRect(self.result_model.index(row, int(LocalSearchCol.ORDER)))
        if not actions.isValid() or actions.width() <= 0 or not row_rect.isValid():
            return None
        height = self._hover_bar.content_height()
        y = row_rect.top() + max(0, (row_rect.height() - height) // 2)
        return actions.left() - 4, y

    def _slide_hover_bar_open(self) -> None:
        anchor = self._hover_bar_anchor()
        if anchor is None:
            self._hover_bar.slide_closed()
            return
        self._hover_bar.slide_open(*anchor)

    def _place_hover_bar(self) -> None:
        if self.hover_row < 0 or not self._hover_bar.isVisible():
            return
        anchor = self._hover_bar_anchor()
        if anchor is None:
            self._hover_bar.slide_closed()
            return
        self._hover_bar.move_anchor(*anchor)

    def _popup_row_menu(self, row: int, global_pos) -> None:
        entries = self.row_menu_entries(row)
        if not entries:
            return
        if 0 <= int(row) < self.result_model.rowCount():
            self.selectRow(int(row))
        menu = QMenu(self)
        chosen_for = []
        for label, callback in entries:
            chosen_for.append((menu.addAction(label), callback))
        chosen = menu.exec(global_pos)
        if chosen is None:
            return
        for action, callback in chosen_for:
            if chosen is action:
                callback()
                return

    def _arm_row_menu(self, widget: QWidget, row: int) -> None:
        targets = [widget, *widget.findChildren(QWidget)]
        for host in targets:
            host.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            host.installEventFilter(self)
            host.customContextMenuRequested.connect(
                lambda pos, row=row, host=host: self._popup_row_menu(row, host.mapToGlobal(pos))
            )

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802
        if not apply_table_wheel(self, event):
            super().wheelEvent(event)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._schedule_sync_action_editors()
        self._place_hover_bar()

    # --- visible action editors ----------------------------------------

    def apply_display_row_height(self, row_h: int) -> None:
        self._display_row_height = max(1, int(row_h))
        side, icon = row_action_size(self._display_row_height)
        bar = getattr(self, "_hover_bar", None)
        if bar is not None:
            bar.set_metrics(side, icon)
            self._place_hover_bar()

    def _schedule_sync_action_editors(self, *_args) -> None:
        if self._sync_actions_scheduled:
            return
        self._sync_actions_scheduled = True
        QTimer.singleShot(0, self._sync_action_editors)

    def _visible_row_span(self) -> tuple[int, int]:
        count = self.result_model.rowCount()
        if count <= 0:
            return 0, -1
        top = self.rowAt(0)
        bottom = self.rowAt(max(0, self.viewport().height() - 1))
        if top < 0:
            top = 0
        if bottom < 0:
            bottom = min(count - 1, top + 8)
        first = max(0, top - 1)
        last = min(count - 1, bottom + 1)
        return first, last

    def _evict_offscreen_thumbs(self, first: int, last: int) -> None:
        """Drop decoded thumbnails far outside the visible row window."""
        count = self.result_model.rowCount()
        if count <= 0:
            return
        window = max(1, int(last) - int(first) + 1)
        margin = window * self._THUMB_RETAIN_SCREENS
        keep_lo = max(0, int(first) - margin)
        keep_hi = min(count - 1, int(last) + margin)
        self.result_model.evict_thumbs_outside(keep_lo, keep_hi)

    def _make_action_widget(self, row: int):
        ent = self.result_model.row_dict(row) or {}
        handlers = self.result_model.action_handlers()
        texts = dict(self.result_model.texts or {})
        on_preview = handlers.get("on_preview") or (lambda *_a, **_k: None)
        on_locate = handlers.get("on_locate") or (lambda *_a, **_k: None)
        on_export = handlers.get("on_export") or (lambda *_a, **_k: None)
        return _build_result_actions(
            ent.get("video_path") or "",
            float(ent.get("start_sec") or 0.0),
            float(ent.get("end_sec") or 0.0),
            on_preview,
            on_locate,
            on_export,
            texts,
            match_kind=str(ent.get("match_kind") or "frame"),
            on_deep_locate=handlers.get("on_deep_locate"),
            on_add_to_shot_list=handlers.get("on_add_to_shot_list"),
            anchor_score=float(ent.get("score") or 0.0),
            preview_sec=ent.get("preview_sec"),
        )

    def _sync_action_editors(self) -> None:
        """Attach real action buttons only for viewport rows (setIndexWidget)."""
        self._sync_actions_scheduled = False
        count = self.result_model.rowCount()
        if count <= 0:
            self._close_all_action_editors()
            return
        first, last = self._visible_row_span()
        if last < first:
            self._close_all_action_editors()
            return
        wanted = set(range(first, last + 1))
        self._evict_offscreen_thumbs(first, last)
        for row in list(self._open_action_rows):
            if row not in wanted or row >= count:
                index = self.result_model.index(row, int(LocalSearchCol.ACTIONS))
                if index.isValid():
                    self.setIndexWidget(index, None)
                self._open_action_rows.discard(row)
        for row in sorted(wanted):
            if row in self._open_action_rows:
                continue
            index = self.result_model.index(row, int(LocalSearchCol.ACTIONS))
            if not index.isValid():
                continue
            widget = self._make_action_widget(row)
            if widget is None:
                continue
            self._arm_row_menu(widget, row)
            self.setIndexWidget(index, widget)
            self._open_action_rows.add(row)

    def _close_all_action_editors(self) -> None:
        for row in list(self._open_action_rows):
            index = self.result_model.index(row, int(LocalSearchCol.ACTIONS))
            if index.isValid():
                self.setIndexWidget(index, None)
        self._open_action_rows.clear()
