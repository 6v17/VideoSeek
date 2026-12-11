import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from src.domain.search_hit import SearchHit
from ui.widgets.result_view import VIEW_GRID, VIEW_TABLE, ResultView

_APP = None


def _ensure_app():
    global _APP
    app = QApplication.instance()
    if app is None:
        _APP = QApplication([])
    return QApplication.instance()


class ResultViewModeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _ensure_app()

    def test_idle_empty_state_stays_a_centered_cluster(self):
        def _show(message, examples):
            view = ResultView()
            view.set_empty_message(message)
            view.set_empty_examples(examples)
            view.resize(598, 582)
            view.show()
            _ensure_app().processEvents()
            return view

        view = _show("点一个例子，或自己写一句。", ["雨天的街道", "海边日落", "一个人在走路"])
        view.setStyleSheet("QPushButton { padding: 4px 14px; min-height: 28px; font-weight: 600; }")
        view._fit_empty_cluster()
        view.empty_panel.layout().activate()
        _ensure_app().processEvents()
        state = view.empty_state
        panel = view.empty_panel
        self.assertEqual(state.objectName(), "SearchEmptyCluster")
        self.assertTrue(state.testAttribute(Qt.WidgetAttribute.WA_StyledBackground))
        self.assertLessEqual(state.width(), 452)
        self.assertGreater(panel.width() - state.width(), 100)
        self.assertLess(state.height(), panel.height() // 2)
        self.assertLess(abs(state.geometry().center().x() - panel.rect().center().x()), 8)
        tops = []
        for button in view._example_buttons:
            self.assertGreaterEqual(button.width(), button.fontMetrics().horizontalAdvance(button.text()))
            self.assertLessEqual(button.mapTo(state, button.rect().bottomRight()).y(), state.height())
            tops.append(button.geometry().top())
        self.assertEqual(len(set(tops)), 1)
        view.deleteLater()

        view = _show("Try an example, or write your own.", ["a rainy street", "sunset at the beach", "a person walking"])
        state = view.empty_state
        self.assertLessEqual(state.width(), 452)
        self.assertLess(state.height(), view.empty_panel.height() // 2)
        self.assertEqual(len(view._example_buttons), 3)
        for button in view._example_buttons:
            self.assertTrue(button.isVisible())
            self.assertLessEqual(button.mapTo(state, button.rect().bottomRight()).y(), state.height())
        view.deleteLater()
        _ensure_app().processEvents()

    def test_empty_hint_not_vertically_clipped_at_short_viewport(self):
        for height in (140, 260, 500):
            view = ResultView(view_mode=VIEW_GRID)
            view.set_empty_message("没有找到相近的图片。")
            view.resize(860, height)
            view.show()
            _ensure_app().processEvents()
            _ensure_app().processEvents()
            hint = view.empty_hint
            natural = hint.sizeHint().height()
            self.assertGreaterEqual(hint.height(), natural, f"hint squeezed at viewport h={height}")
            self.assertGreaterEqual(hint.height(), hint.fontMetrics().height())
            view.hide()
            view.deleteLater()
        _ensure_app().processEvents()

    def test_default_table_mode_and_grid_populate(self):
        view = ResultView()
        self.assertEqual(view.view_mode, VIEW_TABLE)
        texts = {
            "result_headers": ["#", "Preview", "Video", "Range", "Mode", "Score", "Actions"],
            "thumb_loading": "...",
            "preview": "Preview",
            "preview_tip": "",
            "locate": "Locate",
            "locate_tip": "",
            "export_clip": "Export",
            "export_clip_tip": "",
            "result_mode_frame": "Frame",
            "result_mode_chunk": "Chunk",
        }
        hits = [
            SearchHit(1.0, 2.0, 0.91, r"D:\videos\a.mp4", match_kind="frame"),
            SearchHit(3.0, 5.0, 0.8, r"D:\videos\b.mp4", match_kind="chunk"),
        ]

        def _noop(*_args, **_kwargs):
            return None

        view.populate_local(hits, _noop, _noop, _noop, texts)
        self.assertEqual(view.table.rowCount(), 2)
        self.assertEqual(view.grid.count(), 0)

        view.set_view_mode(VIEW_GRID, emit=False)
        view.populate_local(hits, _noop, _noop, _noop, texts)
        self.assertEqual(view.view_mode, VIEW_GRID)
        self.assertEqual(view.grid.count(), 2)
        self.assertEqual(view.table.rowCount(), 0)

        view.clear()
        self.assertEqual(view.grid.count(), 0)
        self.assertEqual(view.table.rowCount(), 0)

    def test_rank_badge_fits_four_digits(self):
        from ui.widgets.result_grid import ResultGridCard

        card = ResultGridCard()
        hit = SearchHit(1.0, 2.0, 0.18, "a.mp4")
        texts = {"thumb_loading": "...", "time_preview_label": "Preview ~{time}"}
        card.bind(rank=9, hit=hit, texts=texts, on_preview=lambda *args: None)
        narrow = card.rank_label.width()
        card.bind(rank=4010, hit=hit, texts=texts, on_preview=lambda *args: None)
        self.assertEqual(card.rank_label.text(), "4010")
        self.assertGreater(card.rank_label.width(), narrow)
        self.assertGreaterEqual(
            card.rank_label.width(),
            card.rank_label.fontMetrics().horizontalAdvance("4010"),
        )

    def test_grid_card_elides_title_and_opens_preview_on_double_click(self):
        from PySide6.QtCore import QEvent, QPointF, Qt
        from PySide6.QtGui import QMouseEvent

        from ui.widgets.result_grid import ResultGridCard

        card = ResultGridCard()
        opened = []
        long_name = (
            "very_long_video_file_name_for_elide_check_"
            "abcdefghijklmnop_qrstuvwxyz_0123456789_extra_tail.mp4"
        )
        hit = SearchHit(12.0, 12.0, 0.88, rf"D:\videos\{long_name}", match_kind="video")
        texts = {
            "thumb_loading": "...",
            "time_preview_label": "Preview ~{time}",
        }
        card.bind(
            rank=1,
            hit=hit,
            texts=texts,
            on_preview=lambda *args: opened.append(args),
        )
        card.title_label.setFixedWidth(160)
        card._refresh_title_elide()

        shown = card.title_label.text()
        self.assertNotEqual(shown, long_name)
        self.assertLess(len(shown), len(long_name))
        self.assertTrue("…" in shown or "..." in shown)
        self.assertTrue(card.title_label.toolTip().endswith(long_name))
        self.assertFalse(hasattr(card, "actions_host"))

        local = QPointF(card.rect().center())
        press = QMouseEvent(
            QEvent.Type.MouseButtonPress,
            local,
            local,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        selected = []
        card._on_select = lambda item: selected.append(item)
        card.mousePressEvent(press)
        self.assertEqual(selected, [card])
        self.assertEqual(opened, [])

        dbl = QMouseEvent(
            QEvent.Type.MouseButtonDblClick,
            local,
            local,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        card.mouseDoubleClickEvent(dbl)
        self.assertEqual(len(opened), 1)
        self.assertEqual(opened[0][0], hit.video_path)

    def test_grid_cards_stay_large_enough_to_recognize(self):
        from ui.widgets.result_grid import ResultGrid, _CARD_SPACING, _CARD_WIDTH, _GRID_BOTTOM_PAD, _THUMB_HEIGHT

        usable = 1100 - 16
        cols = max(1, (usable + _CARD_SPACING) // (_CARD_WIDTH + _CARD_SPACING))
        self.assertGreaterEqual(cols, 4)
        self.assertLessEqual(cols, 5)
        self.assertGreaterEqual(_THUMB_HEIGHT, 160)

        grid = ResultGrid()
        texts = {"thumb_loading": "...", "result_mode_frame": "Frame"}
        hits = [
            SearchHit(1.0, 2.0, 0.9, rf"D:\videos\clip_{i}.mp4", match_kind="frame")
            for i in range(6)
        ]

        def _noop(*_a, **_k):
            return None

        grid.resize(1100, 800)
        grid.show()
        QApplication.instance().processEvents()
        grid.populate(hits, _noop, _noop, _noop, texts)
        QApplication.instance().processEvents()
        grid._sync_host_height()
        card0 = grid.card_at(0) or next(c for c in grid._cards if c.isVisible())
        self.assertEqual(card0.width(), _CARD_WIDTH)
        from ui.widgets.result_grid import grid_column_plan

        wide_cols, wide_card, _thumb_h = grid_column_plan(980)
        self.assertGreaterEqual(wide_cols, 3)
        self.assertGreaterEqual(wide_card, 232)
        self.assertLessEqual(wide_card, _CARD_WIDTH)
        pair_cols, pair_card, _pair_thumb = grid_column_plan(476 + 16)
        self.assertEqual(pair_cols, 2)
        self.assertGreaterEqual(pair_card, 232)
        self.assertLessEqual(pair_card, _CARD_WIDTH)
        narrow_cols, _narrow_card, _narrow_thumb = grid_column_plan(400 + 16)
        self.assertEqual(narrow_cols, 1)
        self.assertFalse(hasattr(card0, "actions_host"))
        self.assertGreater(grid._host.minimumHeight(), _GRID_BOTTOM_PAD)
        grid.hide()

    def test_select_match_marks_the_playing_card(self):
        from ui.widgets.result_grid import ResultGrid

        grid = ResultGrid()
        texts = {"thumb_loading": "...", "result_mode_frame": "Frame"}
        hits = [
            SearchHit(1.0, 2.0, 0.9, r"D:\videos\a.mp4", match_kind="frame"),
            SearchHit(8.0, 9.0, 0.8, r"D:\videos\b.mp4", match_kind="frame"),
        ]

        def _noop(*_a, **_k):
            return None

        grid.resize(800, 600)
        grid.show()
        QApplication.instance().processEvents()
        grid.populate(hits, _noop, _noop, _noop, texts)
        QApplication.instance().processEvents()
        self.assertTrue(grid.select_match(r"D:\videos\b.mp4", 8.0))
        self.assertEqual(grid._selected_index, 1)
        card1 = grid.card_at(1)
        card0 = grid.card_at(0)
        self.assertIsNotNone(card1)
        self.assertTrue(card1.property("selected"))
        if card0 is not None:
            self.assertFalse(card0.property("selected"))
        grid.hide()


if __name__ == "__main__":
    unittest.main()
