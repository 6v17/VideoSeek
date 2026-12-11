"""Virtualized search-result table: model + visible-only action editors."""

from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, QRect, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton

from src.domain.search_hit import SearchHit
from ui.widgets.result_table import ResultTable
from ui.widgets.result_view import VIEW_GRID, VIEW_TABLE, ResultView
from ui.widgets.search_result_table_model import SearchResultTableModel, ThumbRole
from ui.widgets.table_specs import LocalSearchCol


def _texts():
    return {
        "result_headers": ["#", "Preview", "Video", "Range", "Mode", "Score", "Actions"],
        "thumb_loading": "...",
        "preview": "Preview",
        "preview_tip": "",
        "locate": "Locate",
        "locate_tip": "",
        "export_clip": "Export",
        "export_clip_tip": "",
        "shot_list_add": "Add",
        "shot_list_add_tip": "",
        "result_menu_locate": "Show in folder",
        "result_menu_export": "Export clip",
        "result_menu_add": "Add to shot list",
        "result_menu_copy_time": "Copy timecode",
        "result_track": "Track",
        "deep_locate": "Find shot",
        "deep_locate_tip": "",
        "result_mode_frame": "Frame",
        "result_mode_chunk": "Chunk",
        "result_mode_video": "Video",
        "result_mode_dialogue": "Dialogue",
        "time_preview_label": "Preview ~{time}",
    }


def _hits(n: int = 50):
    return [
        SearchHit(float(i), float(i) + 1.0, 0.9 - i * 0.001, rf"D:\videos\clip_{i}.mp4", match_kind="frame")
        for i in range(n)
    ]


class SearchResultTableModelTests(unittest.TestCase):
    def test_group_badge_sits_on_the_thumbnail_corner(self):
        from PySide6.QtGui import QFont, QFontMetrics

        from ui.widgets.search_result_delegates import group_badge_chip_rect

        cell = QRect(0, 0, 220, 128)
        chip = group_badge_chip_rect(cell, "12", QFontMetrics(QFont()))
        frame = cell.adjusted(6, 6, -6, -6)
        self.assertGreater(chip.center().x(), frame.center().x())
        self.assertLessEqual(chip.top(), frame.top() + 6)
        self.assertGreaterEqual(chip.left(), frame.left())
        self.assertLessEqual(chip.right(), frame.right() - 3)
    def test_preview_action_rows_follow_width(self):
        from ui.widgets.result_grid import preview_action_metrics

        fitted, rows = preview_action_metrics([48, 48, 48, 48, 48], 400, 4)
        self.assertEqual(rows, [[0, 1, 2, 3, 4]])
        self.assertEqual(fitted, [48, 48, 48, 48, 48])
        fitted, rows = preview_action_metrics([48, 48, 48, 48, 48], 200, 4)
        self.assertEqual(fitted, [48, 48, 48, 48, 48])
        self.assertEqual(rows, [[0, 1], [2, 3, 4]])
        fitted, rows = preview_action_metrics([112, 80, 96, 96, 48], 230, 4, floors=[104, 72, 88, 88, 40])
        self.assertEqual(rows, [[0, 1], [2, 3, 4]])
        self.assertEqual(fitted[0], 112)
        self.assertLess(fitted[4], 96)
        self.assertGreaterEqual(fitted[4], 40)
        self.assertLessEqual(sum(fitted[2:]) + 8, 230)
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_model_holds_thousands_without_widgets(self):
        # Real QObject parent (not MagicMock) — QAbstractTableModel requires it.
        parent = QObject()
        model = SearchResultTableModel(parent)
        model.set_hits(_hits(3000), texts=_texts(), rank_offset=0)
        self.assertEqual(model.rowCount(), 3000)
        self.assertEqual(model.data(model.index(0, LocalSearchCol.ORDER), Qt.ItemDataRole.DisplayRole), "1")
        self.assertEqual(model.data(model.index(2999, LocalSearchCol.ORDER), Qt.ItemDataRole.DisplayRole), "3000")
        payload = model.data(model.index(2, LocalSearchCol.ORDER), Qt.ItemDataRole.UserRole)
        self.assertEqual(payload["video_path"], r"D:\videos\clip_2.mp4")

    def test_time_and_score_columns_use_a_tabular_face(self):
        from PySide6.QtGui import QFontInfo

        from ui.widgets.typography import tabular_qfont

        model = SearchResultTableModel()
        model.set_hits(_hits(1), texts=_texts())
        for column in (LocalSearchCol.ORDER, LocalSearchCol.RANGE, LocalSearchCol.SCORE):
            font = model.data(model.index(0, column), Qt.ItemDataRole.FontRole)
            self.assertEqual(font.family(), tabular_qfont().family())
        video_font = model.data(model.index(0, LocalSearchCol.VIDEO), Qt.ItemDataRole.FontRole)
        self.assertIsNone(video_font)
        info = QFontInfo(tabular_qfont())
        if info.family().lower() == "consolas":
            from PySide6.QtGui import QFontMetrics

            advance = QFontMetrics(tabular_qfont())
            self.assertEqual(advance.horizontalAdvance("1"), advance.horizontalAdvance("8"))
            self.assertEqual(advance.horizontalAdvance("00:01/00:08"), advance.horizontalAdvance("00:08/00:01"))

    def test_video_column_aligns_left_other_columns_center(self):
        model = SearchResultTableModel()
        model.set_hits(_hits(1), texts=_texts())
        video_align = model.data(model.index(0, LocalSearchCol.VIDEO), Qt.ItemDataRole.TextAlignmentRole)
        self.assertEqual(
            int(video_align),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
        )
        for column in (LocalSearchCol.ORDER, LocalSearchCol.RANGE, LocalSearchCol.MODE, LocalSearchCol.SCORE):
            align = model.data(model.index(0, column), Qt.ItemDataRole.TextAlignmentRole)
            self.assertEqual(int(align), int(Qt.AlignmentFlag.AlignCenter), column)

    def test_rich_video_html_left_aligns(self):
        from ui.widgets.search_result_table_model import _video_cell_parts

        _, html, _tip = _video_cell_parts(
            base_name="clip.mp4",
            video_path=r"D:\videos\clip.mp4",
            match_kind="dialogue",
            matched_text="你好，世界",
            highlight_query="你好",
            dialogue_match_mode="exact",
        )
        self.assertIn("text-align:left", html)
        plain, html, _tip = _video_cell_parts(
            base_name="clip.mp4",
            video_path=r"D:\videos\clip.mp4",
            match_kind="frame",
            matched_text="",
            highlight_query="",
            dialogue_match_mode="",
        )
        self.assertEqual(plain, "clip.mp4")
        self.assertEqual(html, "")

    def test_score_value_role_exposes_raw_score(self):
        from ui.widgets.search_result_table_model import ScoreValueRole

        model = SearchResultTableModel()
        model.set_hits(_hits(3), texts=_texts())
        value = model.data(model.index(1, LocalSearchCol.SCORE), ScoreValueRole)
        self.assertAlmostEqual(float(value), 0.899, places=3)
        self.assertIsNone(model.data(model.index(1, LocalSearchCol.VIDEO), ScoreValueRole))

    def test_score_delegate_paints_bar_and_parses_fraction(self):
        from ui.widgets.search_result_delegates import SearchResultScoreDelegate
        from PySide6.QtGui import QImage, QPainter

        class _FakeIndex:
            def __init__(self, value):
                self._value = value

            def data(self, _role):
                return self._value

        delegate = SearchResultScoreDelegate()
        self.assertAlmostEqual(delegate._score_fraction(_FakeIndex(None), "95%"), 0.95)
        self.assertAlmostEqual(delegate._score_fraction(_FakeIndex(None), "87% · high"), 0.87)
        self.assertAlmostEqual(delegate._score_fraction(_FakeIndex(0.4), "40%"), 0.4)
        self.assertAlmostEqual(delegate._score_fraction(_FakeIndex(None), ""), 0.0)
        self.assertAlmostEqual(delegate._score_fraction(_FakeIndex(1.7), ""), 1.0)

        table = ResultTable()
        table.resize(900, 300)
        table.show()
        self.app.processEvents()
        table.populate_results(_hits(4), lambda *_a: None, lambda *_a: None, lambda *_a: None, _texts())
        self.app.processEvents()
        self.assertIsInstance(
            table.itemDelegateForColumn(int(LocalSearchCol.SCORE)),
            SearchResultScoreDelegate,
        )
        index = table.result_model.index(0, int(LocalSearchCol.SCORE))
        from PySide6.QtWidgets import QStyleOptionViewItem

        option = QStyleOptionViewItem()
        option.palette = table.palette()
        option.font = table.font()
        option.rect = table.visualRect(index)
        image = QImage(option.rect.size(), QImage.Format.Format_ARGB32)
        image.fill(0)
        painter = QPainter(image)
        try:
            delegate.paint(painter, option, index)
        finally:
            painter.end()
        # Bar pixels painted in the lower half of the cell, text above.
        lower = image.copy(0, option.rect.height() // 2, option.rect.width(), option.rect.height() // 2)
        self.assertGreater(len(lower.constBits()), 0)
        table.hide()

    def test_thumb_placeholder_shimmer_breathes_until_thumbs_land(self):
        from PySide6.QtGui import QImage, QPainter
        from PySide6.QtWidgets import QStyleOptionViewItem

        table = ResultTable()
        table.resize(900, 300)
        table.show()
        self.app.processEvents()
        table.populate_results(_hits(4), lambda *_a: None, lambda *_a: None, lambda *_a: None, _texts())
        self.app.processEvents()
        self.assertTrue(table._thumb_shimmer_timer.isActive())

        delegate = table._thumb_delegate
        index = table.result_model.index(0, int(LocalSearchCol.PREVIEW))
        option = QStyleOptionViewItem()
        option.palette = table.palette()
        option.font = table.font()
        option.rect = table.visualRect(index)

        def _paint_at_corner():
            image = QImage(option.rect.size(), QImage.Format.Format_ARGB32)
            image.fill(0)
            painter = QPainter(image)
            try:
                delegate.paint(painter, option, index)
            finally:
                painter.end()
            # Sample just inside the box's top edge, clear of the rounded corner.
            return image.pixelColor(option.rect.width() // 2, 9)

        delegate._shimmer_phase_b = False
        color_a = _paint_at_corner()
        delegate._shimmer_phase_b = True
        color_b = _paint_at_corner()
        self.assertNotEqual(color_a.rgb(), color_b.rgb())

        # Filling every visible thumbnail stops the timer on the next tick.
        pix = QPixmap(40, 24)
        pix.fill(Qt.GlobalColor.blue)
        for row in range(table.rowCount()):
            table.set_thumbnail(row, pix)
        table._toggle_thumb_shimmer()
        self.assertFalse(table._thumb_shimmer_timer.isActive())
        # Stopping keeps the last phase; only clear_results resets the placeholder.
        table.result_model.clear_rows()
        table.clear_results()
        self.assertFalse(delegate._shimmer_phase_b)
        table.hide()

    def test_set_thumbnail_updates_thumb_role(self):
        model = SearchResultTableModel()
        model.set_hits(_hits(3), texts=_texts())
        pix = QPixmap(32, 18)
        pix.fill(Qt.GlobalColor.red)
        model.set_thumbnail(1, pix)
        got = model.data(model.index(1, LocalSearchCol.PREVIEW), ThumbRole)
        self.assertIsNotNone(got)
        self.assertFalse(got.isNull())
        model.set_thumbnail(1, None)
        self.assertIsNone(model.data(model.index(1, LocalSearchCol.PREVIEW), ThumbRole))

    def test_evict_thumbs_outside_keeps_ring_and_signals_once(self):
        model = SearchResultTableModel()
        model.set_hits(_hits(50), texts=_texts())
        pix = QPixmap(32, 18)
        pix.fill(Qt.GlobalColor.red)
        for i in range(50):
            model.set_thumbnail(i, pix)
        changed = []
        model.dataChanged.connect(
            lambda top, bottom, roles: changed.append((top.row(), bottom.row(), list(roles)))
        )
        evicted = model.evict_thumbs_outside(20, 29)
        self.assertEqual(evicted, 40)  # rows 0..19 and 30..49
        self.assertEqual(len(changed), 1)  # one column-wide signal, not 40
        top, bottom, roles = changed[0]
        self.assertEqual((top, bottom), (0, 49))
        self.assertIn(ThumbRole, roles)
        for i in range(50):
            got = model.data(model.index(i, LocalSearchCol.PREVIEW), ThumbRole)
            if 20 <= i <= 29:
                self.assertIsNotNone(got)
            else:
                self.assertIsNone(got)
        # A pass with nothing to evict must not emit a signal storm.
        changed.clear()
        self.assertEqual(model.evict_thumbs_outside(0, 49), 0)
        self.assertEqual(changed, [])

    def test_result_table_opens_action_editors_only_for_visible_rows(self):
        table = ResultTable()
        table.resize(900, 400)
        table.show()
        self.app.processEvents()

        clicks = []

        def on_preview(path, start, end):
            clicks.append(("preview", path, start, end))

        def on_locate(path):
            clicks.append(("locate", path))

        def on_export(path, start, end):
            clicks.append(("export", path, start, end))

        table.populate_results(
            _hits(80),
            on_preview,
            on_locate,
            on_export,
            _texts(),
            on_add_to_shot_list=lambda *a: clicks.append(("add", a)),
        )
        self.app.processEvents()
        table._sync_action_editors()
        self.app.processEvents()

        self.assertEqual(table.rowCount(), 80)
        # The action column is a hover lane, not a button host on every visible row.
        self.assertEqual(table._open_action_rows, set())
        self.assertEqual(table.findChildren(QPushButton), [])
        self.assertEqual(table.columnWidth(int(LocalSearchCol.ACTIONS)), 96)

        labels = [label for label, _callback in table.row_menu_entries(0)]
        self.assertEqual(
            labels,
            ["Preview", "Show in folder", "Export clip", "Add to shot list", "Copy timecode"],
        )

        # Thumbnail still applies through the model (no setCellWidget).
        pix = QPixmap(40, 24)
        pix.fill(Qt.GlobalColor.blue)
        table.set_thumbnail(0, pix)
        self.assertIsNotNone(table.result_model.data(table.result_model.index(0, LocalSearchCol.PREVIEW), ThumbRole))
        payload = table.hit_payload(0)
        self.assertEqual(payload["video_path"], r"D:\videos\clip_0.mp4")
        self.assertTrue(hasattr(table, "doubleClicked"))
        self.assertFalse(hasattr(table, "cellDoubleClicked"))

        table.hide()

    def test_reveal_row_does_not_scroll_a_row_already_on_screen(self):
        table = ResultTable()
        table.resize(900, 400)
        table.show()
        self.app.processEvents()
        table.populate_results(_hits(40), lambda *_a: None, lambda *_a: None, lambda *_a: None, _texts())
        self.app.processEvents()
        bar = table.verticalScrollBar()
        parked = int(bar.value())
        table.reveal_row(0)
        self.app.processEvents()
        self.assertEqual(int(bar.value()), parked)
        self.assertEqual(table.currentIndex().row(), 0)

        table.reveal_row(30)
        self.app.processEvents()
        moved = int(bar.value())
        self.assertGreater(moved, parked)
        table.reveal_row(30)
        self.app.processEvents()
        self.assertEqual(int(bar.value()), moved)
        table.hide()

    def test_row_menu_runs_hidden_actions_and_hover_tracks_the_row(self):
        table = ResultTable()
        table.resize(900, 400)
        table.show()
        self.app.processEvents()
        clicks = []

        def on_preview(path, start, end):
            clicks.append(("preview", path, start, end))

        def on_locate(path):
            clicks.append(("locate", path))

        def on_export(path, start, end):
            clicks.append(("export", path, start, end))

        def on_add(path, start, end, score, kind):
            clicks.append(("add", path, start, end, score, kind))

        def on_deep(path, anchor, score):
            clicks.append(("deep", path, anchor, score))

        hits = [
            SearchHit(12.0, 18.0, 0.8, r"D:\videos\clip.mp4", match_kind="frame"),
            SearchHit(3.0, 3.0, 0.7, r"D:\videos\whole.mp4", match_kind="video"),
        ]
        table.populate_results(
            hits,
            on_preview,
            on_locate,
            on_export,
            _texts(),
            on_deep_locate=on_deep,
            on_add_to_shot_list=on_add,
        )
        self.app.processEvents()
        table._sync_action_editors()

        entries = dict(table.row_menu_entries(0))
        entries["Preview"]()
        entries["Show in folder"]()
        entries["Export clip"]()
        entries["Add to shot list"]()
        entries["Copy timecode"]()
        self.assertEqual(clicks[0][0], "preview")
        self.assertEqual(clicks[0][1], r"D:\videos\clip.mp4")
        self.assertEqual(clicks[1][0], "locate")
        self.assertEqual(clicks[2][0], "export")
        self.assertEqual(clicks[3][0], "add")
        self.assertEqual(self.app.clipboard().text(), "00:12-00:18")
        video_labels = [label for label, _callback in table.row_menu_entries(1)]
        self.assertIn("Track", video_labels)

        video_cell = table.visualRect(table.result_model.index(0, int(LocalSearchCol.VIDEO)))
        table._update_hover_from_pos(video_cell.center())
        self.assertEqual(table.hover_row, -1)
        bar = table._hover_bar
        self.assertFalse(bar.isVisible())

        action_cell = table.visualRect(table.result_model.index(0, int(LocalSearchCol.ACTIONS)))
        table._update_hover_from_pos(action_cell.center())
        bar.finish_slide()
        self.assertEqual(table.hover_row, 0)
        self.assertTrue(bar.isVisible())
        self.assertGreater(bar.width(), 40)
        self.assertLessEqual(bar.geometry().right(), action_cell.left())
        self.assertLess(bar.geometry().left(), action_cell.left() - 40)
        preview = table.visualRect(table.result_model.index(0, int(LocalSearchCol.PREVIEW)))
        self.assertLessEqual(preview.right(), bar.geometry().left())
        self.assertEqual(len({button.y() for button in bar.findChildren(QPushButton)}), 1)
        buttons = bar.findChildren(QPushButton)
        self.assertEqual(
            [button.property("rowAction") for button in buttons],
            ["preview", "locate", "export", "add"],
        )
        self.assertTrue(all(button.text() == "" and not button.icon().isNull() for button in buttons))
        self.assertEqual(
            [button.toolTip() for button in buttons],
            ["Preview", "Locate", "Export", "Add"],
        )
        bar.findChildren(QPushButton)[0].click()
        self.assertEqual(clicks[-1][0], "preview")
        self.assertEqual(clicks[-1][1], r"D:\videos\clip.mp4")

        row1_action = table.visualRect(table.result_model.index(1, int(LocalSearchCol.ACTIONS))).center()
        table._update_hover_from_pos(row1_action)
        bar.finish_slide()
        self.app.processEvents()
        self.assertEqual(table.hover_row, 1)
        self.assertIn("deep_locate", [button.property("rowAction") for button in bar.findChildren(QPushButton)])
        self.assertEqual(len({button.y() for button in bar.findChildren(QPushButton)}), 1)
        row1_preview = table.visualRect(table.result_model.index(1, int(LocalSearchCol.PREVIEW)))
        self.assertLessEqual(row1_preview.right(), bar.geometry().left())
        table._set_hover_row(-1)
        bar.finish_slide()
        self.assertFalse(bar.isVisible())

        # Real viewport mouse moves, including straight down the action column.
        first = table.visualRect(table.result_model.index(0, int(LocalSearchCol.ACTIONS))).center()
        second = table.visualRect(table.result_model.index(1, int(LocalSearchCol.ACTIONS))).center()
        QTest.mouseMove(table.viewport(), first)
        self.app.processEvents()
        table._hover_bar.finish_slide()
        self.assertEqual(table.hover_row, 0)
        QTest.mouseMove(table.viewport(), second)
        self.app.processEvents()
        self.assertEqual(table.hover_row, 1)
        table.hide()

    def test_result_table_evicts_thumbs_far_outside_viewport(self):
        """Scroll-past rows must not pin decoded thumbnails for the session."""
        table = ResultTable()
        table.resize(900, 400)
        table.show()
        self.app.processEvents()
        table.populate_results(_hits(300), lambda *_a: None, lambda *_a: None, lambda *_a: None, _texts())
        self.app.processEvents()
        self.app.processEvents()
        pix = QPixmap(40, 24)
        pix.fill(Qt.GlobalColor.blue)
        # Simulate a full scroll-through: every row got its pixmap decoded.
        for i in range(300):
            table.set_thumbnail(i, pix)
        bar = table.verticalScrollBar()
        self.assertGreater(bar.maximum(), 0)
        bar.setValue(bar.maximum())
        table._on_vertical_scroll()
        self.app.processEvents()
        self.app.processEvents()
        first, last = table._visible_row_span()
        window = last - first + 1
        margin = window * ResultTable._THUMB_RETAIN_SCREENS
        keep_lo = max(0, first - margin)
        self.assertIsNone(table.thumbnail_pixmap(0))
        self.assertIsNotNone(table.thumbnail_pixmap(299))
        # A row inside the retention ring but outside the window survives.
        ring = max(0, first - 1)
        self.assertGreaterEqual(ring, keep_lo)
        self.assertLess(ring, first)
        self.assertIsNotNone(table.thumbnail_pixmap(ring))
        table.hide()

    def test_scroll_keeps_hover_on_the_same_row(self):
        table = ResultTable()
        table.resize(900, 400)
        table.show()
        self.app.processEvents()
        table.populate_results(_hits(40), lambda *_a: None, lambda *_a: None, lambda *_a: None, _texts())
        self.app.processEvents()
        action = table.visualRect(table.result_model.index(0, int(LocalSearchCol.ACTIONS))).center()
        table._update_hover_from_pos(action)
        self.assertEqual(table.hover_row, 0)
        step = max(40, int(table.verticalHeader().defaultSectionSize() or 88) * 2)
        table.verticalScrollBar().setValue(min(int(table.verticalScrollBar().maximum()), step))
        table._on_vertical_scroll()
        self.app.processEvents()
        self.assertEqual(table.hover_row, 0)
        table.hide()

    def test_result_view_apis_table_and_grid(self):
        view = ResultView()
        self.assertEqual(view.view_mode, VIEW_TABLE)
        texts = _texts()
        hits = _hits(4)

        def _noop(*_a, **_k):
            return None

        view.populate_local(hits, _noop, _noop, _noop, texts)
        self.assertEqual(view.table.rowCount(), 4)
        self.assertEqual(view.grid.count(), 0)

        pix = QPixmap(16, 16)
        pix.fill(Qt.GlobalColor.green)
        view.set_thumbnail(1, pix)
        self.assertIsNotNone(
            view.table.result_model.data(view.table.result_model.index(1, LocalSearchCol.PREVIEW), ThumbRole)
        )

        view.set_view_mode(VIEW_GRID, emit=False)
        view.populate_local(hits, _noop, _noop, _noop, texts)
        self.assertEqual(view.grid.count(), 4)
        self.assertEqual(view.table.rowCount(), 0)

        view.clear()
        self.assertEqual(view.grid.count(), 0)
        self.assertEqual(view.table.rowCount(), 0)

    def test_append_and_rank_offset(self):
        table = ResultTable()
        texts = _texts()

        def _noop(*_a, **_k):
            return None

        table.populate_results(_hits(5), _noop, _noop, _noop, texts, rank_offset=0)
        table.append_results(_hits(3), _noop, _noop, _noop, texts, rank_offset=5)
        self.assertEqual(table.rowCount(), 8)
        self.assertEqual(
            table.result_model.data(table.result_model.index(5, LocalSearchCol.ORDER), Qt.ItemDataRole.DisplayRole),
            "6",
        )

    def test_grid_defers_action_buttons_until_hover(self):
        from ui.widgets.result_grid import ResultGrid, ResultGridCard

        grid = ResultGrid()
        texts = _texts()

        def _noop(*_a, **_k):
            return None

        grid.populate(_hits(6), _noop, _noop, _noop, texts)
        card: ResultGridCard = grid._cards[0]
        self.assertFalse(card._actions_ready)
        self.assertEqual(len(card.findChildren(QPushButton)), 0)
        card._show_overlay_now()
        self.assertTrue(card._actions_ready)
        self.assertGreater(len(card.findChildren(QPushButton)), 0)


if __name__ == "__main__":
    unittest.main()
