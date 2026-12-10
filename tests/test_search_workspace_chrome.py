"""Search card, preview card, and result size can be folded or resized."""

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QPropertyAnimation
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFrame, QPushButton, QScrollArea

from src.app.indexing_progress import build_progress_token
from src.domain.search_hit import SearchHit
from ui.widgets.components import LibraryPage, NavigationSidebar, SearchPage
from ui.widgets.dialogue_library_page import DialogueLibraryPage
from ui.widgets.image_gallery_page import ImageGalleryPage
from ui.widgets.layout import COMPONENT_SIZES
from ui.widgets.result_grid import grid_column_plan, grid_metrics, grid_thumb_pixel_size
from ui.widgets.result_view import VIEW_TABLE, ResultView, shared_result_thumb_size, table_display_metrics
from ui.widgets.thumb_cell import screen_thumb_scale


def _hits():
    return [
        SearchHit(1.0, 2.0, 0.9, rf"D:\videos\clip_{index}.mp4", match_kind="frame")
        for index in range(4)
    ]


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
        "result_mode_frame": "Frame",
        "result_mode_chunk": "Chunk",
        "result_grid_hover_play": "Double-click to play",
        "result_grid_hover_open": "Double-click to open",
    }


class SearchWorkspaceChromeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_clear_drops_the_preview_detail_card(self):
        from ui.windows.gui_preview_strip import PreviewStripMixin

        page = SearchPage()
        panel = page.preview_panel
        panel.detail_name.setText("遭到流放的转生重骑士凭借游戏知识大开无双-06.mp4")
        panel.detail_body.setText("命中  00:13:45\n相似度  86%")
        host = PreviewStripMixin()
        host.search_page = page
        host._preview_detail_token = ("clip.mp4", 825.0)

        host._clear_preview_detail()

        self.assertEqual(panel.detail_name.text(), "")
        self.assertEqual(panel.detail_body.text(), "")
        self.assertEqual(panel.detail_name.toolTip(), "")
        self.assertIsNone(host._preview_detail_token)

    def test_return_from_large_preview_keeps_the_clip(self):
        from types import SimpleNamespace

        from ui.windows.gui_preview import PreviewActionsMixin

        page = SearchPage()
        chrome = page.expanded_chrome
        chrome.reset()
        self.assertFalse(chrome.replay_button.isEnabled())
        calls = []
        host = PreviewActionsMixin()
        host.search_page = page
        host._sync_preview_chrome = lambda *args: calls.append(("chrome", args))
        host._fill_search_preview_detail = lambda *args: calls.append(("detail", args))
        host.preview_controller = SimpleNamespace(
            vlc_player=None,
            get_current_preview_context=lambda: {
                "video_path": r"D:\videos\clip.mp4",
                "start_sec": 12.0,
                "end_sec": 18.0,
                "suggested_sec": 13.0,
            },
            _set_preview_surface_idle=lambda idle: calls.append(("idle", idle)),
        )

        host._restore_docked_preview_after_layer()

        self.assertEqual(calls[0], ("idle", False))
        self.assertEqual(calls[1][0], "chrome")
        self.assertEqual(calls[1][1][0], r"D:\videos\clip.mp4")
        self.assertEqual(calls[1][1][1:], (12.0, 18.0, 13.0))
        self.assertEqual(calls[2][0], "detail")

    def test_search_and_preview_cards_collapse_like_the_sidebar(self):
        page = SearchPage()
        page.resize(1400, 800)
        page.show()
        self.app.processEvents()

        self.assertTrue(page.search_panel.isVisible())
        self.assertTrue(page.search_panel.search_body.isVisible())
        self.assertEqual(page.search_panel.btn_collapse.objectName(), "SidebarIconButton")
        self.assertEqual(page.preview_panel.btn_collapse.objectName(), "SidebarIconButton")
        self.assertTrue(page.preview_panel.isVisible())
        self.assertFalse(page.btn_preview_restore.isVisible())

        button = page.search_panel.btn_collapse
        before = button.mapTo(page, QPoint(button.width(), 0))
        page.set_search_collapsed(True, emit=False)
        self.app.processEvents()
        after = button.mapTo(page, QPoint(button.width(), 0))
        self.assertTrue(page.search_collapsed)
        self.assertTrue(page.search_panel.isVisible())
        self.assertFalse(page.search_panel.search_body.isVisible())
        self.assertTrue(button.isVisible())
        self.assertEqual(button.text(), "«")
        self.assertAlmostEqual(before.x(), after.x(), delta=4)

        page.set_search_collapsed(False, emit=False)
        self.app.processEvents()
        self.assertTrue(page.search_panel.search_body.isVisible())
        self.assertEqual(button.text(), "»")

        page.set_preview_collapsed(True, emit=False)
        self.app.processEvents()
        self.assertTrue(page.preview_collapsed)
        self.assertFalse(page.preview_panel.isVisible())
        self.assertTrue(page.btn_preview_restore.isVisible())
        self.assertLessEqual(page.preview_column.maximumWidth(), 36)
        self.assertLessEqual(page.compare_splitter.sizes()[1], 48)

        page.set_preview_collapsed(False, emit=False)
        self.app.processEvents()
        self.assertTrue(page.preview_panel.isVisible())
        self.assertFalse(page.btn_preview_restore.isVisible())
        self.assertGreaterEqual(page.preview_column.maximumWidth(), 320)

        page.compare_splitter.setSizes([900, 470])
        self.app.processEvents()
        page.yield_preview_column(True)
        self.app.processEvents()
        self.assertFalse(page.preview_panel.isVisible())
        self.assertLessEqual(page.compare_splitter.sizes()[1], 16)
        self.assertEqual(page.preview_detail.minimumWidth(), 280)
        self.assertEqual(page.preview_detail.maximumWidth(), 280)
        page.yield_preview_column(False)
        self.app.processEvents()
        self.assertTrue(page.preview_panel.isVisible())
        self.assertGreaterEqual(page.compare_splitter.sizes()[1], 320)
        page.hide()

    def _pump_until_idle(self, page):
        for _ in range(300):
            running = False
            for anim in (
                getattr(page, "_splitter_animation", None),
                getattr(page, "_height_animation", None),
            ):
                if anim is None:
                    continue
                try:
                    if anim.state() == QPropertyAnimation.State.Running:
                        running = True
                        break
                except RuntimeError:
                    continue  # DeleteWhenStopped already reclaimed it
            if not running:
                break
            QTest.qWait(10)
        self.app.processEvents()

    def test_preview_collapse_animates_and_lands_on_the_same_end_state(self):
        page = SearchPage()
        page.resize(1400, 800)
        page.show()
        self.app.processEvents()
        page._motion_enabled = lambda: True  # offscreen would otherwise stay frame-exact

        page.set_preview_collapsed(True, emit=False)
        self.assertIsNotNone(page._splitter_animation)
        self._pump_until_idle(page)
        self.assertTrue(page.preview_collapsed)
        self.assertFalse(page.preview_panel.isVisible())
        self.assertTrue(page.btn_preview_restore.isVisible())
        self.assertLessEqual(page.preview_column.maximumWidth(), 36)
        self.assertLessEqual(page.compare_splitter.sizes()[1], 48)

        page.set_preview_collapsed(False, emit=False)
        self.assertIsNotNone(page._splitter_animation)
        self._pump_until_idle(page)
        self.assertFalse(page.preview_collapsed)
        self.assertTrue(page.preview_panel.isVisible())
        self.assertFalse(page.btn_preview_restore.isVisible())
        self.assertGreaterEqual(page.preview_column.maximumWidth(), 320)
        page.hide()

    def test_search_collapse_animates_and_lands_on_the_same_end_state(self):
        page = SearchPage()
        page.resize(1400, 800)
        page.show()
        self.app.processEvents()
        page._motion_enabled = lambda: True
        expanded_h = int(page.search_panel.height())

        page.set_search_collapsed(True, emit=False)
        self.assertIsNotNone(page._height_animation)
        self._pump_until_idle(page)
        self.assertTrue(page.search_collapsed)
        self.assertFalse(page.search_panel.search_body.isVisible())
        self.assertLess(int(page.search_panel.height()), expanded_h)
        # The finish hook re-pins the fixed height.
        self.assertEqual(page.search_panel.maximumHeight(), page.search_panel.minimumHeight())

        page.set_search_collapsed(False, emit=False)
        self._pump_until_idle(page)
        self.assertTrue(page.search_panel.search_body.isVisible())
        self.assertGreaterEqual(int(page.search_panel.height()), expanded_h - 2)
        page.hide()

    def test_gallery_tab_swaps_the_player_for_the_still_board(self):
        from PySide6.QtGui import QImage

        page = SearchPage()
        page.resize(1400, 800)
        page.show()
        self.app.processEvents()
        self.assertTrue(page.preview_panel.isVisible())
        self.assertFalse(page.gallery_board.isVisible())

        page.set_gallery_results_active(True)
        self.app.processEvents()
        self.assertFalse(page.preview_panel.isVisible())
        self.assertTrue(page.gallery_board.isVisible())
        self.assertFalse(page.result_view.isVisible())
        self.assertTrue(page.gallery_results.isVisible())
        self.assertTrue(page.results_size_cluster.isVisible())
        self.assertFalse(hasattr(page, "btn_open_gallery"))
        self.assertFalse(page.gallery_board.btn_copy.isEnabled())
        empty_ratio = page.gallery_board.well.height() / max(1, page.gallery_board.well.width())
        self.assertGreater(page.gallery_board.well.height(), 160)
        self.assertAlmostEqual(empty_ratio, 9 / 16, delta=0.08)
        self.assertGreater(page.gallery_board.height(), page.gallery_board.well.height() + 40)
        page.set_results_display_scale(140, emit=False, snap=True)
        self.assertEqual(page.gallery_results.display_scale_percent, 140)
        self.assertEqual(page.result_view.display_scale_percent, 140)
        from src.domain.search_hit import SearchHit

        page.gallery_results.populate_local(
            [SearchHit(0.0, 0.0, 0.82, r"D:\photos\nest\still.jpg", match_kind="image")],
            lambda *_args: None,
            lambda *_args: None,
            None,
            {"thumb_loading": "…"},
        )
        self.app.processEvents()
        card = page.gallery_results.grid._bound.get(0)
        self.assertIsNotNone(card)
        self.assertEqual(card.title_label.text(), "still.jpg")
        self.assertEqual(card._meta_full, "82%")
        self.assertNotIn("00:", card._meta_full)
        located = []
        opened = []
        card._on_locate = lambda path: located.append(path)
        card._on_export = lambda path, _start, _end: opened.append(path)
        card._rebuild_action_buttons(
            {"preview": "预览", "locate": "定位", "gallery_open": "打开原图", "locate_tip": "在资源管理器中定位文件"}
        )
        self.assertEqual(
            [button.property("gridAction") for button in card._overlay_buttons],
            ["preview", "locate", "open"],
        )
        self.assertTrue(all(button.text() == "" and not button.icon().isNull() for button in card._overlay_buttons))
        self.assertEqual(card.thumb_wrap.toolTip(), "双击打开")
        by_action = {button.property("gridAction"): button for button in card._overlay_buttons}
        by_action["locate"].click()
        by_action["open"].click()
        self.assertEqual(located, [r"D:\photos\nest\still.jpg"])
        self.assertEqual(opened, [r"D:\photos\nest\still.jpg"])

        image = QImage(12, 8, QImage.Format.Format_RGB32)
        image.fill(0)
        page.gallery_board.show_still(
            image,
            r"D:\photos\nest\still.jpg",
            0.842,
            {
                "gallery_board_title": "展板",
                "gallery_info_location": "位置",
                "gallery_info_dimensions": "尺寸",
                "gallery_info_bytes": "大小",
                "gallery_info_modified": "修改时间",
                "gallery_info_score": "相似度",
                "gallery_file_missing": "missing",
                "gallery_preview_empty": "empty",
                "details_copy_selected": "复制路径",
                "copied": "已复制",
            },
        )
        self.app.processEvents()
        board = page.gallery_board
        self.assertEqual(board.name_label.text(), "still.jpg")
        self.assertIn("still.jpg", board._rows["location"][1].text())
        self.assertEqual(board._rows["score"][1].text(), "0.842")
        self.assertTrue(board.info_wrap.isVisible())
        self.assertFalse(board.image_label.pixmap().isNull())
        self.assertLess(board.well.geometry().bottom(), board.info_wrap.geometry().top())
        shown_ratio = board.well.height() / max(1, board.well.width())
        self.assertAlmostEqual(shown_ratio, 9 / 16, delta=0.08)
        self.assertGreater(board.height(), board.well.height() + board.info_wrap.height())
        self.assertTrue(board.btn_copy.isEnabled())
        board.btn_copy.click()
        self.assertEqual(QApplication.clipboard().text(), r"D:\photos\nest\still.jpg")
        self.assertEqual(board.btn_copy.text(), "已复制")

        page.set_preview_collapsed(True, emit=False)
        self.app.processEvents()
        self.assertFalse(page.gallery_board.isVisible())
        self.assertFalse(page.preview_panel.isVisible())
        page.set_preview_collapsed(False, emit=False)
        self.app.processEvents()
        self.assertTrue(page.gallery_board.isVisible())
        self.assertFalse(page.preview_panel.isVisible())

        page.set_gallery_results_active(False)
        self.app.processEvents()
        self.assertTrue(page.preview_panel.isVisible())
        self.assertFalse(page.gallery_board.isVisible())
        page.hide()

    def test_list_and_grid_share_one_thumb_decode_size(self):
        scale = screen_thumb_scale()
        for percent in (100, 160):
            shared_w, shared_h = shared_result_thumb_size(percent)
            grid_w, grid_h = grid_thumb_pixel_size(percent)
            row_h, preview_w = table_display_metrics(percent)
            table_w = int(round(preview_w * scale))
            table_h = int(round(row_h * scale))
            self.assertGreaterEqual(shared_w, grid_w)
            self.assertGreaterEqual(shared_h, grid_h)
            self.assertGreaterEqual(shared_w, table_w)
            self.assertGreaterEqual(shared_h, table_h)

    def test_result_size_scales_grid_cards_and_table_rows(self):
        default_pref, _default_min, _default_thumb = grid_metrics(100)
        wide_pref, _wide_min, _wide_thumb = grid_metrics(160)
        self.assertEqual(default_pref, 240)
        self.assertGreater(wide_pref, default_pref)

        _cols, card_w, _thumb = grid_column_plan(1200, 160)
        self.assertGreaterEqual(card_w, 360)

        row_h, preview_w = table_display_metrics(160)
        self.assertGreater(row_h, 128)
        self.assertGreater(preview_w, 220)

        view = ResultView(view_mode=VIEW_TABLE)

        def _noop(*_args, **_kwargs):
            return None

        view.populate_local(_hits(), _noop, _noop, _noop, _texts())
        view.set_display_scale(160)
        self.assertEqual(view.table.rowHeight(0), row_h)
        self.assertEqual(view.display_scale_percent, 160)
        from ui.widgets.result_grid import overlay_button_size
        from ui.widgets.result_table import row_action_size

        grown = row_action_size(row_h)[0]
        self.assertGreater(grown, 26)
        small_row, _small_preview = table_display_metrics(70)
        self.assertEqual(row_action_size(small_row)[0], 26)
        self.assertEqual(overlay_button_size(grid_metrics(70)[2])[0], 24)
        view.table.resize(900, 500)
        view.table.show()
        self.app.processEvents()
        action_cell = view.table.visualRect(view.table.result_model.index(0, 6))
        view.table._update_hover_from_pos(action_cell.center())
        view.table._hover_bar.finish_slide()
        hover_buttons = view.table._hover_bar.findChildren(QPushButton)
        self.assertTrue(hover_buttons)
        self.assertTrue(all(button.width() == grown for button in hover_buttons))
        view.table.hide()

        view.set_view_mode("grid", emit=False)
        view.populate_local(_hits(), _noop, _noop, _noop, _texts())
        view.grid.resize(1200, 700)
        view.grid.show()
        self.app.processEvents()
        view.set_display_scale(160)
        self.app.processEvents()
        card = view.grid.card_at(0) or next(c for c in view.grid._cards if c.isVisible())
        self.assertGreaterEqual(card.width(), 300)
        view.grid.hide()
        card._show_overlay_now()
        card.apply_slot(168, 96)
        self.assertEqual(
            [button.property("gridAction") for button in card._overlay_buttons],
            ["preview", "locate", "export"],
        )
        from ui.widgets.result_grid import overlay_button_size

        fitted = overlay_button_size(card.thumb_wrap.height())[0]
        self.assertTrue(all(button.text() == "" and button.width() == fitted for button in card._overlay_buttons))
        self.assertLess(fitted, overlay_button_size(160)[0])
        self.assertEqual(len({button.y() for button in card._overlay_buttons}), 1)
        self.assertEqual(card.thumb_wrap.toolTip(), "Double-click to play")
        cluster = card.action_buttons.geometry()
        self.assertLess(cluster.width(), card.thumb_wrap.width() - 40)
        self.assertGreaterEqual(cluster.right(), card.thumb_wrap.width() - 12)
        self.assertGreaterEqual(cluster.bottom(), card.thumb_wrap.height() - 12)
        self.assertGreater(cluster.top(), card.rank_label.geometry().bottom())
        card.apply_slot(280, 160)
        cluster = card.action_buttons.geometry()
        self.assertEqual(len({button.y() for button in card._overlay_buttons}), 1)
        self.assertLess(cluster.width(), card.thumb_wrap.width() // 2)
        self.assertGreaterEqual(cluster.right(), card.thumb_wrap.width() - 12)
        self.assertGreaterEqual(cluster.bottom(), card.thumb_wrap.height() - 12)

    def test_grid_overlay_leads_with_preview_and_keeps_the_label_whole(self):
        from ui.widgets.result_grid import ResultGridCard

        added = []
        located = []
        previewed = []
        card = ResultGridCard()
        card._match_kind = "frame"
        card._video_path = r"D:\videos\clip.mp4"
        card._start_sec = 1.0
        card._end_sec = 2.0
        card._score = 0.5
        card._on_preview = lambda *args: previewed.append(args)
        card._on_locate = lambda path: located.append(path)
        card._on_export = lambda *_args: None
        card._on_add_to_shot_list = lambda *args: added.append(args)
        card.resize(240, 220)
        card.thumb_wrap.setFixedHeight(168)
        card.show()
        self.app.processEvents()
        card._rebuild_action_buttons(
            {
                "preview": "预览",
                "locate": "定位",
                "export_clip": "导出",
                "shot_list_add": "加入",
                "results_more_actions": "更多",
            }
        )
        self.assertEqual(
            [button.property("gridAction") for button in card._overlay_buttons],
            ["preview", "locate", "export", "add"],
        )
        self.assertTrue(all(button.objectName() == "GhostButton" for button in card._overlay_buttons))
        self.assertTrue(all(button.text() == "" and not button.icon().isNull() for button in card._overlay_buttons))
        self.assertEqual(
            [button.toolTip() for button in card._overlay_buttons],
            ["预览", "定位", "导出", "加入"],
        )
        self.assertEqual(card.toolTip(), "双击播放")
        by_action = {button.property("gridAction"): button for button in card._overlay_buttons}
        by_action["preview"].click()
        by_action["locate"].click()
        by_action["add"].click()
        self.assertEqual(len(previewed), 1)
        self.assertEqual(located, [r"D:\videos\clip.mp4"])
        self.assertEqual(len(added), 1)
        from ui.widgets.result_grid import overlay_button_size

        card.apply_slot(240, 168)
        cluster = card.action_buttons.geometry()
        self.assertEqual(card._overlay_buttons[0].width(), overlay_button_size(168)[0])
        self.assertLessEqual(cluster.width(), card.thumb_wrap.width() - 16)
        self.assertGreaterEqual(cluster.right(), card.thumb_wrap.width() - 12)
        self.assertGreaterEqual(cluster.bottom(), card.thumb_wrap.height() - 12)
        card.hide()
        card.deleteLater()
        self.app.processEvents()

    def test_card_gaps_use_one_compact_gutter(self):
        gap = int(COMPONENT_SIZES["card_gap"])
        self.assertEqual(gap, 16)

        def _show(widget):
            widget.resize(1100, 700)
            widget.show()
            self.app.processEvents()
            return widget

        def _vgap(top, bottom):
            top_edge = top.mapToGlobal(top.rect().topLeft()).y() + top.height()
            bottom_edge = bottom.mapToGlobal(bottom.rect().topLeft()).y()
            return bottom_edge - top_edge

        def _hgap(left, right):
            left_edge = left.mapToGlobal(left.rect().topLeft()).x() + left.width()
            right_edge = right.mapToGlobal(right.rect().topLeft()).x()
            return right_edge - left_edge

        page = _show(SearchPage())
        self.assertEqual(_hgap(page.results_card, page.preview_panel), gap)
        library = _show(LibraryPage())
        dialogue = _show(DialogueLibraryPage())
        gallery = _show(ImageGalleryPage())
        self.assertFalse(hasattr(library, "shared_toolbar_card"))
        self.assertFalse(hasattr(dialogue, "shared_toolbar_card"))
        self.assertFalse(hasattr(gallery, "shared_toolbar_card"))
        self.assertEqual(library.btn_add_lib.parent().objectName(), "LibraryToolbarFlow")
        self.assertEqual(dialogue.btn_add_lib.parent().objectName(), "LibraryToolbarFlow")
        self.assertEqual(gallery.btn_add_folder.parent().objectName(), "LibraryToolbarFlow")
        for widget in (page, library, dialogue, gallery):
            widget.hide()

    def test_query_actions_use_a_short_label_and_an_icon(self):
        from src.app.i18n import get_texts

        page = SearchPage()
        texts = get_texts("zh")
        page.btn_search.setText(texts["search"])
        page.btn_clear.setText(texts["clear"])
        page.btn_filters.setText(texts["search_filters_toggle"])
        page.search_panel.apply_query_action_icons(True)
        self.assertEqual(page.btn_search.text(), "搜索")
        self.assertEqual(page.btn_clear.text(), "清空")
        self.assertEqual(page.btn_filters.text(), "高级")
        self.assertFalse(page.btn_search.icon().isNull())
        self.assertFalse(page.btn_clear.icon().isNull())
        self.assertFalse(page.btn_filters.icon().isNull())
        self.assertEqual(page.btn_filters.layoutDirection(), Qt.LayoutDirection.RightToLeft)
        closed = page.btn_filters.icon().pixmap(16, 16).toImage()
        page.btn_filters.setChecked(True)
        opened = page.btn_filters.icon().pixmap(16, 16).toImage()
        self.assertNotEqual(closed, opened)
        self.assertEqual(get_texts("en")["search"], "Search")
        self.assertEqual(get_texts("en")["clear"], "Clear")
        self.assertEqual(get_texts("en")["search_filters_toggle"], "Advanced")
        page.hide()

    def test_filter_dropdowns_fit_their_label(self):
        from PySide6.QtWidgets import QStyle, QStyleOptionComboBox

        from ui.widgets.styles import LIGHT_STYLE

        page = SearchPage()
        page.search_mode.addItem("片段检索", "chunk")
        page.search_mode.addItem("帧级检索", "frame")
        page.search_mode.setCurrentIndex(0)
        page.text_search_enhance.addItem("关闭", False)
        page.text_search_enhance.addItem("开启", True)
        page.search_scope_select.set_display_text("全部视频")
        page.btn_skip_edges.set_display_text("不过滤")
        previous = self.app.styleSheet()
        self.app.setStyleSheet(LIGHT_STYLE)
        self.app.processEvents()
        try:
            page.search_panel.relayout_inline_fields()
            self.app.processEvents()
            for combo, text in (
                (page.search_mode, "片段检索"),
                (page.text_search_enhance, "关闭"),
                (page.search_scope_select, "全部视频"),
                (page.btn_skip_edges, "不过滤"),
            ):
                option = QStyleOptionComboBox()
                combo.initStyleOption(option)
                field = combo.style().subControlRect(
                    QStyle.ComplexControl.CC_ComboBox,
                    option,
                    QStyle.SubControl.SC_ComboBoxEditField,
                    combo,
                )
                needed = combo.fontMetrics().horizontalAdvance(text)
                self.assertGreaterEqual(field.width() - 12, needed, f"{text} in {field.width()}px")
        finally:
            page.hide()
            self.app.setStyleSheet(previous)

    def test_nav_rules_keep_clone_with_understanding(self):
        bar = NavigationSidebar()
        clone = bar.register_nav_page("clone", "克隆", insert_after="understanding")
        names = []
        layout = bar._nav_list_layout
        for index in range(layout.count()):
            widget = layout.itemAt(index).widget()
            if widget is None:
                continue
            if widget is clone:
                names.append("clone")
                continue
            if widget.objectName() == "NavRule":
                names.append("rule")
                continue
            for page_id, button in bar._nav_buttons.items():
                if button is widget:
                    names.append(page_id)
                    break
        self.assertEqual(
            names,
            [
                "search",
                "library",
                "dialogue",
                "gallery",
                "rule",
                "understanding",
                "clone",
                "rule",
                "settings",
            ],
        )
        bar.hide()

    def test_sidebar_drops_hero_when_the_column_is_short(self):
        bar = NavigationSidebar()
        self.assertIs(bar.btn_about.parentWidget(), bar.footer_meta_row)
        self.assertIs(bar.btn_language.parentWidget(), bar.footer_meta_row)
        self.assertEqual(bar.btn_about.property("chrome"), "sidebarFooterGhost")
        self.assertEqual(bar.btn_language.property("chrome"), "sidebarFooterGhost")
        bar.resize(248, 900)
        bar.show()
        self.app.processEvents()
        bar.fit_to_height()
        self.assertFalse(bar.hero_card.isVisible())
        self.assertFalse(bar._brand_host.isVisible())
        self.assertTrue(bar.footer_icon_row.isVisible())
        self.assertTrue(bar.activity.isVisible())
        self.assertEqual(bar.activity.value_queue.text(), "0")
        decoding = dict(stage="decode", video_name="clip.mp4", file_index=2, file_total=5)
        bar.activity.note_index(build_progress_token(**decoding, done=10, total=40), now=1.0)
        bar.activity.note_index(build_progress_token(**decoding, done=30, total=40), now=2.0)
        self.assertEqual(bar.activity.value_frames.text(), "20/s")
        self.assertEqual(bar.activity.value_queue.text(), "4")
        bar.activity.note_index_idle()
        self.assertEqual(bar.activity.value_frames.text(), "—")
        self.assertEqual(bar.activity.value_queue.text(), "0")
        self.assertFalse(bar.btn_sidebar_more.isVisible())

        bar.resize(248, 460)
        self.app.processEvents()
        bar.fit_to_height()
        self.assertFalse(bar.hero_card.isVisible())
        self.assertLessEqual(bar._sidebar_needed_height(), bar.height() + 2)
        bar.hide()

    def test_results_toolbar_shrinks_then_folds_labels(self):
        page = SearchPage()
        page.btn_shot_list.setText("素材篮")
        page.btn_export_tasks.setText("导出任务")
        page.resize(1200, 700)
        page.show()
        self.app.processEvents()
        page.results_card.resize(860, 240)
        self.app.processEvents()
        page.fit_results_toolbar()
        self.assertFalse(page.btn_shot_list.icon().isNull())
        self.assertFalse(page.btn_export_tasks.icon().isNull())
        self.assertFalse(page.gallery_board.btn_copy.icon().isNull())
        self.assertFalse(page.btn_results_overflow.isVisible())
        self.assertTrue(page.btn_shot_list.isVisible())
        self.assertEqual(page.results_size_slider.width(), 112)

        page.results_card.resize(280, 240)
        self.app.processEvents()
        page.fit_results_toolbar()
        self.assertTrue(page.btn_results_overflow.isVisible())
        self.assertFalse(page.btn_shot_list.isVisible())
        self.assertFalse(page.btn_export_tasks.isVisible())
        self.assertLessEqual(page.results_size_slider.width(), 64)
        page._fill_results_overflow_menu()
        labels = [action.text() for action in page._results_overflow_menu.actions()]
        self.assertIn("素材篮", labels)
        self.assertIn("导出任务", labels)
        page.hide()

    def test_results_status_keeps_its_full_text(self):
        page = SearchPage()
        page.btn_shot_list.setText("素材篮")
        page.btn_export_tasks.setText("导出任务")
        page.resize(1100, 760)
        page.show()
        self.app.processEvents()
        page.results_card.resize(640, 240)
        self.app.processEvents()
        full = "完成 12.34s · 10000 条"
        page.lbl_status.setText(full)
        self.app.processEvents()
        self.assertEqual(page.lbl_status.text(), full)
        self.assertGreaterEqual(page.lbl_status.width(), page.lbl_status.sizeHint().width())
        self.assertTrue(page.btn_shot_list.isVisible())
        self.assertEqual(page.btn_shot_list.text(), "")
        self.assertEqual(page.btn_shot_list.toolTip(), "素材篮")
        self.assertEqual(page.btn_export_tasks.toolTip(), "导出任务")
        self.assertFalse(page.btn_results_overflow.isVisible())
        page.hide()

    def test_compare_columns_share_a_narrow_splitter(self):
        page = SearchPage()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(page)
        scroll.resize(520, 480)
        scroll.show()
        self.app.processEvents()
        page._fit_compare_columns()
        results_min = page._original_column.minimumWidth()
        preview_min = page.preview_column.minimumWidth()
        self.assertLess(results_min, 360)
        self.assertLess(preview_min, 320)
        self.assertLessEqual(results_min + preview_min, scroll.viewport().width())
        scroll.hide()


if __name__ == "__main__":
    unittest.main()
