"""Dialog for reviewing and reordering the in-session shot list."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHeaderView,
    QMenu,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
)

from src.app.i18n import get_texts
from src.app.path_display import video_display_name
from src.services.shot_list_service import ShotListStore
from src.services.search_locate import format_clip_score_percent
from ui.dialogs.shell import VSDialogShell
from ui.views.table_views import format_time_range as _format_time_range
from ui.widgets.button_roles import bind_popup_menu
from ui.widgets.scaffold import VSCard


class ShotListDialog(VSDialogShell):
    def __init__(
        self,
        parent=None,
        *,
        store: ShotListStore,
        language: str = "zh",
        is_dark: bool = True,
        on_preview=None,
        on_locate=None,
        on_export_manifest=None,
        on_export_fcpxml=None,
        on_export_jianying=None,
        on_batch_export=None,
        on_stop_export=None,
        ffmpeg_available: bool = True,
        jianying_available: bool = True,
    ):
        self.store = store
        self.texts = get_texts(language)
        self.on_preview = on_preview
        self.on_locate = on_locate
        self.on_export_manifest = on_export_manifest
        self.on_export_fcpxml = on_export_fcpxml
        self.on_export_jianying = on_export_jianying
        self.on_batch_export = on_batch_export
        self.on_stop_export = on_stop_export
        self.ffmpeg_available = bool(ffmpeg_available)
        self.jianying_available = bool(jianying_available)
        self._selected_item_id = ""

        super().__init__(
            parent,
            title=self.texts.get("shot_list_title", "Shot list"),
            body="",
            minimum_width=860,
            outer_margins=(14, 14, 14, 14),
            card_margins=(18, 16, 18, 14),
            card_spacing=12,
        )
        self.setMinimumSize(860, 520)
        self.resize(980, 620)
        self.subtitle = self.body_label

        card = VSCard(margins=(14, 12, 14, 12), spacing=10)
        card_layout = card.content_layout

        self.table = QTableWidget(0, 5)
        self.table.setObjectName("ResultTable")
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._show_row_menu)
        self.table.itemSelectionChanged.connect(self._sync_selection)
        self.table.cellDoubleClicked.connect(self._handle_double_click)
        headers = self.texts.get(
            "shot_list_headers",
            ["#", "Video", "Range", "Score", "Source query"],
        )
        self.table.setHorizontalHeaderLabels(headers)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Fixed)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        header.setSectionResizeMode(2, QHeaderView.Fixed)
        header.setSectionResizeMode(3, QHeaderView.Fixed)
        header.setSectionResizeMode(4, QHeaderView.Stretch)
        self.table.setColumnWidth(0, 46)
        self.table.setColumnWidth(2, 108)
        self.table.setColumnWidth(3, 74)
        card_layout.addWidget(self.table)
        self.content_layout.addWidget(card, 1)

        self.clear_footer(keep_stretch=False)

        self.btn_move_up = QPushButton(self.texts.get("shot_list_move_up", "Move up"))
        self.btn_move_down = QPushButton(self.texts.get("shot_list_move_down", "Move down"))
        self.btn_remove = QPushButton(self.texts.get("shot_list_remove", "Remove"))
        self.btn_clear = QPushButton(self.texts.get("shot_list_clear", "Clear all"))
        self.btn_move_up.setObjectName("GhostButton")
        self.btn_move_down.setObjectName("GhostButton")
        self.btn_remove.setObjectName("DangerGhostButton")
        self.btn_clear.setObjectName("DangerGhostButton")
        for button in (self.btn_move_up, self.btn_move_down, self.btn_remove, self.btn_clear):
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.setAutoDefault(False)
            button.setDefault(False)
            self.footer_layout.addWidget(button)

        self.btn_export = QPushButton(self.texts.get("shot_list_export", "Export"))
        self.btn_export.setObjectName("GhostButton")
        self.btn_export.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_export.setAutoDefault(False)
        self.btn_export.setDefault(False)
        self._export_menu = QMenu(self.btn_export)
        self._action_export_manifest = self._export_menu.addAction(
            self.texts.get("shot_list_export_manifest", "Export manifest")
        )
        self._action_export_fcpxml = self._export_menu.addAction(
            self.texts.get("shot_list_export_fcpxml", "导出剪辑 XML")
        )
        self._action_export_fcpxml.setToolTip(
            self.texts.get(
                "shot_list_export_fcpxml_tip",
                "默认导出 Premiere / 达芬奇可用的 FCP7 XML（*.xml）；也可选 FCPXML 给达芬奇。需本地视频文件。",
            )
        )
        self._action_export_jianying = self._export_menu.addAction(
            self.texts.get("shot_list_export_jianying", "导出剪映草稿")
        )
        self._action_export_jianying.setToolTip(
            self.texts.get(
                "shot_list_export_jianying_tip",
                "新建一份 VideoSeek 剪映草稿，按素材篮顺序铺到时间线。帧命中会展开为约 6 秒，便于在剪映里拉长缩短。",
            )
        )
        self._action_batch_export = self._export_menu.addAction(
            self.texts.get("shot_list_batch_export", "Batch export clips")
        )
        if not self.ffmpeg_available:
            self._action_batch_export.setToolTip(
                self.texts.get("shot_list_batch_export_ffmpeg_required", "FFmpeg is required for clip export.")
            )
        if not self.jianying_available:
            self._action_export_jianying.setToolTip(
                self.texts.get(
                    "shot_list_export_jianying_missing",
                    "未安装 pyJianYingDraft。请在 VideoSeek 环境执行：pip install pyJianYingDraft",
                )
            )
        bind_popup_menu(self.btn_export, self._export_menu)
        self.footer_layout.addWidget(self.btn_export)

        self.footer_layout.addStretch(1)
        self.btn_stop_export = QPushButton(self.texts.get("stop", "停止"))
        self.btn_stop_export.setObjectName("DangerGhostButton")
        self.btn_stop_export.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_stop_export.setVisible(False)
        self.footer_layout.addWidget(self.btn_stop_export)
        self.btn_close = QPushButton(self.texts.get("close", "Close"))
        self.btn_close.setObjectName("PrimaryButton")
        self.footer_layout.addWidget(self.btn_close)

        self.btn_move_up.clicked.connect(self._move_up)
        self.btn_move_down.clicked.connect(self._move_down)
        self.btn_remove.clicked.connect(self._remove_selected)
        self.btn_clear.clicked.connect(self._clear_all)
        self._action_export_manifest.triggered.connect(self._export_manifest)
        self._action_export_fcpxml.triggered.connect(self._export_fcpxml)
        self._action_export_jianying.triggered.connect(self._export_jianying)
        self._action_batch_export.triggered.connect(self._batch_export)
        self.btn_stop_export.clicked.connect(self._stop_export)
        self.btn_close.clicked.connect(self.accept)

        self._reload_table()

    def _reload_table(self) -> None:
        items = self.store.list_items()
        self.set_body(
            self.texts.get(
                "shot_list_subtitle",
                "{count} clips collected · double-click to preview",
            ).format(count=len(items))
        )
        self.table.setRowCount(0)
        for row, item in enumerate(items):
            self.table.insertRow(row)
            order_item = QTableWidgetItem(str(row + 1))
            order_item.setTextAlignment(Qt.AlignCenter)
            order_item.setData(Qt.UserRole, item.id)
            self.table.setItem(row, 0, order_item)

            video_item = QTableWidgetItem(video_display_name(item.video_path) or item.video_path)
            video_item.setToolTip(item.video_path)
            self.table.setItem(row, 1, video_item)

            range_item = QTableWidgetItem(
                _format_time_range(item.start_sec, item.end_sec, self.texts, match_kind=item.match_kind)
            )
            range_item.setTextAlignment(Qt.AlignCenter)
            self.table.setItem(row, 2, range_item)

            score_text = "—"
            if item.score is not None:
                score_text = format_clip_score_percent(float(item.score))
            score_item = QTableWidgetItem(score_text)
            score_item.setTextAlignment(Qt.AlignCenter)
            self.table.setItem(row, 3, score_item)

            query_item = QTableWidgetItem(item.source_query or "—")
            query_item.setToolTip(item.source_query or "")
            self.table.setItem(row, 4, query_item)

        if items:
            self.table.selectRow(0)
        self._sync_selection()

    def _sync_selection(self) -> None:
        row = self.table.currentRow()
        if row < 0:
            self._selected_item_id = ""
        else:
            item = self.table.item(row, 0)
            self._selected_item_id = str(item.data(Qt.UserRole) if item is not None else "")
        has_selection = bool(self._selected_item_id)
        has_items = self.store.count() > 0
        for button in (self.btn_move_up, self.btn_move_down, self.btn_remove):
            button.setEnabled(has_selection)
        self.btn_clear.setEnabled(has_items)
        self.btn_export.setEnabled(has_items)
        self._action_export_manifest.setEnabled(has_items)
        self._action_export_fcpxml.setEnabled(has_items)
        self._action_export_jianying.setEnabled(has_items and self.jianying_available)
        self._action_batch_export.setEnabled(has_items and self.ffmpeg_available)

    def _show_row_menu(self, pos) -> None:
        index = self.table.indexAt(pos)
        if index.isValid():
            self.table.selectRow(index.row())
        if not self._selected_item_id:
            return
        menu = QMenu(self)
        action_preview = None
        action_locate = None
        if self.on_preview is not None:
            action_preview = menu.addAction(self.texts.get("preview", "Preview"))
        if self.on_locate is not None:
            action_locate = menu.addAction(self.texts.get("locate", "Locate"))
        if menu.isEmpty():
            return
        chosen = menu.exec(self.table.viewport().mapToGlobal(pos))
        if chosen is None:
            return
        if chosen is action_preview:
            self._preview_selected()
        elif chosen is action_locate:
            self._locate_selected()

    def _export_manifest(self) -> None:
        if self.on_export_manifest is not None:
            self.on_export_manifest()

    def _export_fcpxml(self) -> None:
        if self.on_export_fcpxml is not None:
            self.on_export_fcpxml()

    def _export_jianying(self) -> None:
        if self.on_export_jianying is not None:
            self.on_export_jianying()

    def set_export_stop_visible(self, visible: bool, *, enabled: bool = True) -> None:
        self.btn_stop_export.setVisible(bool(visible))
        self.btn_stop_export.setEnabled(bool(visible and enabled))

    def _stop_export(self) -> None:
        if self.on_stop_export is not None:
            self.on_stop_export()

    def _batch_export(self) -> None:
        if self.on_batch_export is not None:
            self.on_batch_export()

    def _selected_item(self):
        if not self._selected_item_id:
            return None
        return self.store.get(self._selected_item_id)

    def _move_up(self) -> None:
        if not self._selected_item_id:
            return
        if self.store.move_up(self._selected_item_id):
            self._reload_table()
            self._select_item_id(self._selected_item_id)

    def _move_down(self) -> None:
        if not self._selected_item_id:
            return
        if self.store.move_down(self._selected_item_id):
            self._reload_table()
            self._select_item_id(self._selected_item_id)

    def _remove_selected(self) -> None:
        if not self._selected_item_id:
            return
        self.store.remove(self._selected_item_id)
        self._reload_table()

    def _clear_all(self) -> None:
        self.store.clear()
        self._reload_table()

    def _preview_selected(self) -> None:
        item = self._selected_item()
        if item is None or self.on_preview is None:
            return
        path, start, end = item.video_path, item.start_sec, item.end_sec
        # The basket is modal. Playback while it is still up opens a floating
        # window behind the dialog, so the click looks like it did nothing.
        self.accept()
        self.on_preview(path, start, end)

    def _locate_selected(self) -> None:
        item = self._selected_item()
        if item is None or self.on_locate is None:
            return
        self.on_locate(item.video_path)

    def _handle_double_click(self, row: int, _column: int) -> None:
        if row < 0:
            return
        self.table.selectRow(row)
        self._preview_selected()

    def _select_item_id(self, item_id: str) -> None:
        target = str(item_id or "").strip()
        for row in range(self.table.rowCount()):
            cell = self.table.item(row, 0)
            if cell is not None and str(cell.data(Qt.UserRole)) == target:
                self.table.selectRow(row)
                return
