"""ResultGrid viewport card pool: off-screen hits stay data-only."""

from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QApplication

from src.domain.search_hit import SearchHit
from ui.widgets.result_grid import ResultGrid, ResultGridCard


def _texts():
    return {
        "thumb_loading": "...",
        "preview": "Preview",
        "preview_tip": "",
        "locate": "Locate",
        "locate_tip": "",
        "export_clip": "Export",
        "export_clip_tip": "",
        "shot_list_add": "Add",
        "shot_list_add_tip": "",
        "deep_locate": "Find shot",
        "deep_locate_tip": "",
        "result_mode_frame": "Frame",
        "time_preview_label": "Preview ~{time}",
        "result_grid_hover_play": "Double-click to play",
    }


def _hits(n: int = 50):
    return [
        SearchHit(float(i), float(i) + 1.0, 0.9 - i * 0.001, rf"D:\videos\clip_{i}.mp4", match_kind="frame")
        for i in range(n)
    ]


def _noop(*_a, **_k):
    return None


class ResultGridVirtualizeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _show_grid(self, n: int = 200, width: int = 900, height: int = 420) -> ResultGrid:
        grid = ResultGrid()
        grid.resize(width, height)
        grid.show()
        self.app.processEvents()
        grid.populate(_hits(n), _noop, _noop, _noop, _texts())
        self.app.processEvents()
        grid._reflow(force=True)
        self.app.processEvents()
        return grid

    def test_prewarm_pool_is_reused_by_first_populate(self):
        grid = ResultGrid()
        grid.resize(900, 420)
        grid.show()
        self.app.processEvents()
        self.app.processEvents()
        self.assertGreaterEqual(len(grid._cards), ResultGrid._POOL_PREWARM)
        warmed = {id(card) for card in grid._cards}
        grid.populate(_hits(12), _noop, _noop, _noop, _texts())
        self.app.processEvents()
        self.assertTrue(warmed.issubset({id(card) for card in grid._cards}))
        self.assertLess(len(grid._cards), 30)
        grid.hide()

    def test_populate_many_creates_pool_not_n_cards(self):
        grid = self._show_grid(200)
        self.assertEqual(grid.count(), 200)
        live = [c for c in grid._cards if c.isVisible()]
        self.assertGreater(len(live), 0)
        self.assertLess(len(grid._cards), 200)
        self.assertLessEqual(len(live), 40)
        # Every live card is a ResultGridCard bound to a logical index.
        for card in live:
            self.assertIsInstance(card, ResultGridCard)
            self.assertIsInstance(card._logical_index, int)
        grid.hide()

    def test_grid_defers_action_buttons_until_hover(self):
        grid = self._show_grid(30, height=500)
        self.app.processEvents()
        bound = [c for c in grid._cards if c.isVisible() and c._logical_index is not None]
        self.assertGreater(len(bound), 0)
        card = bound[0]
        self.assertFalse(card._actions_ready)
        self.assertEqual(card._overlay_buttons, [])
        card._show_overlay_now()
        self.assertTrue(card._actions_ready)
        self.assertGreater(len(card._overlay_buttons), 0)
        grid.hide()

    def test_pixel_scroll_inside_the_window_does_not_rebind(self):
        grid = self._show_grid(80, height=360)
        before = {
            id(c): c._logical_index
            for c in grid._cards
            if c.isVisible() and c._logical_index is not None
        }
        self.assertGreater(len(before), 0)
        span = grid._visible_span
        bar = grid.verticalScrollBar()
        self.assertGreater(bar.maximum(), 8)
        bar.setValue(min(8, bar.maximum()))
        self.app.processEvents()
        after = {
            id(c): c._logical_index
            for c in grid._cards
            if c.isVisible() and c._logical_index is not None
        }
        self.assertEqual(grid._visible_span, span)
        self.assertEqual(after, before)
        grid.hide()

    def test_scroll_rebinds_different_logical_indices(self):
        grid = self._show_grid(120, height=360)
        before = {
            id(c): c._logical_index
            for c in grid._cards
            if c.isVisible() and c._logical_index is not None
        }
        self.assertGreater(len(before), 0)
        bar = grid.verticalScrollBar()
        self.assertGreater(bar.maximum(), 0)
        bar.setValue(bar.maximum())
        self.app.processEvents()
        grid._sync_visible(force_rebind=True)
        self.app.processEvents()
        after = {
            c._logical_index
            for c in grid._cards
            if c.isVisible() and c._logical_index is not None
        }
        self.assertGreater(len(after), 0)
        # Bottom of a tall list should bind high indices.
        self.assertGreater(max(after), max(before.values()))
        grid.hide()

    def test_recycle_does_not_keep_previous_frame(self):
        grid = self._show_grid(80, height=320)
        pix = QPixmap(40, 24)
        pix.fill(Qt.GlobalColor.red)
        grid.set_thumbnail(0, pix)
        card0 = grid.card_at(0)
        self.assertIsNotNone(card0)
        self.assertIsNotNone(card0._source_pixmap)
        bar = grid.verticalScrollBar()
        bar.setValue(bar.maximum())
        self.app.processEvents()
        grid._sync_visible(force_rebind=True)
        self.app.processEvents()
        stale = 0
        for card in grid._cards:
            if not card.isVisible() or card._logical_index is None:
                continue
            if grid._items[card._logical_index].get("pixmap") is not None:
                continue
            if card._source_pixmap is not None:
                stale += 1
        self.assertEqual(stale, 0)
        grid.hide()

    def test_set_thumbnail_offscreen_then_onscreen(self):
        grid = self._show_grid(80, height=320)
        pix = QPixmap(40, 24)
        pix.fill(Qt.GlobalColor.green)
        # Last hit is off-screen after populate at top.
        last = grid.count() - 1
        self.assertIsNone(grid.card_at(last))
        grid.set_thumbnail(last, pix)
        self.assertIsNotNone(grid._items[last]["pixmap"])
        # Scroll to bottom; recycled card should paint cached pixmap.
        bar = grid.verticalScrollBar()
        bar.setValue(bar.maximum())
        self.app.processEvents()
        grid._sync_visible(force_rebind=True)
        self.app.processEvents()
        card = grid.card_at(last)
        self.assertIsNotNone(card)
        self.assertIsNotNone(card._source_pixmap)
        self.assertFalse(card._source_pixmap.isNull())
        grid.hide()

    def test_append_preserves_scroll(self):
        grid = self._show_grid(60, height=360)
        bar = grid.verticalScrollBar()
        bar.setValue(min(200, bar.maximum()))
        self.app.processEvents()
        pos = int(bar.value())
        grid.append(_hits(40), _noop, _noop, _noop, _texts(), rank_offset=60)
        self.app.processEvents()
        grid._restore_scroll(pos)
        self.app.processEvents()
        self.assertEqual(grid.count(), 100)
        self.assertEqual(int(bar.value()), pos)
        grid.hide()

    def test_select_match_across_recycle(self):
        grid = self._show_grid(50, height=360)
        target = r"D:\videos\clip_40.mp4"
        self.assertTrue(grid.select_match(target, 40.0))
        self.assertEqual(grid._selected_index, 40)
        card = grid.card_at(40)
        self.assertIsNotNone(card)
        self.assertTrue(bool(card.property("selected")))
        # Another card must not stay selected.
        for other in grid._cards:
            if other is card or not other.isVisible():
                continue
            self.assertFalse(bool(other.property("selected")))
        grid.hide()

    def test_offscreen_pixmaps_are_evicted_on_scroll(self):
        """Rows the user scrolled far past must not pin decoded thumbnails."""
        grid = self._show_grid(300, height=320)
        pix = QPixmap(40, 24)
        pix.fill(Qt.GlobalColor.blue)
        # Simulate a full scroll-through: every row got its pixmap decoded.
        for i in range(grid.count()):
            grid.set_thumbnail(i, pix)
        bar = grid.verticalScrollBar()
        self.assertGreater(bar.maximum(), 0)
        bar.setValue(bar.maximum())
        self.app.processEvents()
        grid._sync_visible(force_rebind=True)
        self.app.processEvents()
        first, last = grid._visible_span
        window = last - first + 1
        margin = window * ResultGrid._PIXMAP_RETAIN_SCREENS
        keep_lo = max(0, first - margin)
        keep_hi = min(grid.count() - 1, last + margin)
        kept = 0
        for i, item in enumerate(grid._items):
            if item.get("pixmap") is None:
                continue
            kept += 1
            self.assertTrue(
                keep_lo <= i <= keep_hi,
                f"row {i} retained its pixmap outside the retention window",
            )
        self.assertGreater(kept, 0)
        self.assertLess(kept, grid.count())
        grid.hide()

    def test_near_window_pixmaps_survive_scroll(self):
        """Rows just outside the window keep their pixmap to avoid refills."""
        grid = self._show_grid(300, height=320)
        pix = QPixmap(40, 24)
        pix.fill(Qt.GlobalColor.blue)
        for i in range(grid.count()):
            grid.set_thumbnail(i, pix)
        bar = grid.verticalScrollBar()
        bar.setValue(bar.maximum())
        self.app.processEvents()
        grid._sync_visible(force_rebind=True)
        self.app.processEvents()
        first, last = grid._visible_span
        window = last - first + 1
        margin = window * ResultGrid._PIXMAP_RETAIN_SCREENS
        # One row inside the retention ring but outside the visible window.
        ring_row = max(0, first - 1)
        self.assertGreaterEqual(ring_row, max(0, first - margin))
        self.assertLess(ring_row, first)
        self.assertIsNotNone(grid._items[ring_row].get("pixmap"))
        # Rows inside the visible window are untouched.
        for i in range(first, last + 1):
            self.assertIsNotNone(grid._items[i].get("pixmap"))
        grid.hide()

    def test_overlay_compact_after_show_overlay_now(self):
        """Chrome scale pattern: call _show_overlay_now before compact asserts."""
        grid = self._show_grid(8, width=1200, height=700)
        grid.set_display_scale(160)
        self.app.processEvents()
        card = next(c for c in grid._cards if c.isVisible())
        card._show_overlay_now()
        card.apply_slot(168, 96)
        self.assertEqual(
            [button.property("gridAction") for button in card._overlay_buttons],
            ["preview", "locate", "export"],
        )
        self.assertTrue(all(button.text() == "" for button in card._overlay_buttons))
        self.assertEqual(card.thumb_wrap.toolTip(), "Double-click to play")
        self.assertLess(card.action_buttons.width(), card.thumb_wrap.width() - 16)
        self.assertGreaterEqual(card.action_buttons.geometry().right(), card.thumb_wrap.width() - 12)
        card.apply_slot(280, 160)
        self.assertGreaterEqual(card.action_buttons.geometry().right(), card.thumb_wrap.width() - 12)
        self.assertEqual(card._overlay_buttons[0].objectName(), "GhostButton")
        grid.hide()

    def test_loading_placeholder_shimmer_lifecycle(self):
        """A bound card breathes until the frame lands; unbind stops the timer."""
        grid = self._show_grid(6)
        card = next(c for c in grid._cards if c.isVisible() and c._logical_index is not None)
        self.assertTrue(card._shimmer_timer.isActive())
        self.assertEqual(card.thumb_label.property("shimmer"), "a")
        card._toggle_shimmer()
        self.assertEqual(card.thumb_label.property("shimmer"), "b")
        card._toggle_shimmer()
        self.assertEqual(card.thumb_label.property("shimmer"), "a")
        pix = QPixmap(40, 24)
        pix.fill(Qt.GlobalColor.red)
        card.set_thumbnail(pix)
        self.assertFalse(card._shimmer_timer.isActive())
        self.assertFalse(bool(card.thumb_label.property("shimmer")))
        grid.hide()

    def test_shimmer_stops_when_unbound(self):
        grid = self._show_grid(80, height=320)
        card = next(c for c in grid._cards if c.isVisible() and c._logical_index is not None)
        self.assertTrue(card._shimmer_timer.isActive())
        grid._unbind_card(card)
        self.assertFalse(card._shimmer_timer.isActive())
        grid.hide()

    def test_hover_property_drives_card_border(self):
        grid = self._show_grid(6)
        card = next(c for c in grid._cards if c.isVisible() and c._logical_index is not None)
        self.assertFalse(bool(card.property("hovered")))
        card._set_hovered(True)
        self.assertTrue(bool(card.property("hovered")))
        card._set_hovered(True)  # no-op, no repolish storm
        card._set_hovered(False)
        self.assertFalse(bool(card.property("hovered")))
        grid.hide()


if __name__ == "__main__":
    unittest.main()
