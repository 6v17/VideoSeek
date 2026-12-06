import os
import sys
import unittest

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from ui.widgets.library_video_tree import LibraryGroupedVideoTree, expanded_library_list_height


class LibraryOfflineShellCheckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._app = QApplication.instance() or QApplication(sys.argv)

    def test_expanded_empty_offline_shell_stays_checkable_for_remove(self):
        tree = LibraryGroupedVideoTree()
        missing = os.path.normpath("E:/gone-library")
        tree.refresh_from_entries(
            [],
            library_paths=[missing],
            expanded_lib_paths=[missing],
        )
        self.assertEqual(len(tree._blocks), 1)
        block = tree._blocks[0]
        self.assertEqual(block.entries, [])
        self.assertTrue(block.populated)
        self.assertIsNotNone(block.lib_cb)

        block.lib_cb.setCheckState(Qt.CheckState.Checked)

        self.assertEqual(block.lib_cb.checkState(), Qt.CheckState.Checked)
        self.assertTrue(block.default_on)
        self.assertEqual(
            [os.path.normpath(p) for p in tree.collect_checked_library_paths()],
            [missing],
        )

        block.lib_cb.setCheckState(Qt.CheckState.Unchecked)
        self.assertEqual(block.lib_cb.checkState(), Qt.CheckState.Unchecked)
        self.assertFalse(block.default_on)
        self.assertEqual(tree.collect_checked_library_paths(), [])
        self.assertEqual(block.view.height(), 0)


class LibraryExpandHeightTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._app = QApplication.instance() or QApplication(sys.argv)

    def test_short_list_uses_its_rows_and_long_list_stops_at_the_viewport(self):
        self.assertEqual(
            expanded_library_list_height(
                content_height=60,
                viewport_height=500,
                header_height=36,
            ),
            60,
        )
        self.assertEqual(
            expanded_library_list_height(
                content_height=3000,
                viewport_height=500,
                header_height=36,
                body_margin=4,
            ),
            460,
        )
        self.assertEqual(
            expanded_library_list_height(
                content_height=90,
                viewport_height=0,
                header_height=36,
            ),
            90,
        )
        self.assertEqual(
            expanded_library_list_height(
                content_height=30000,
                viewport_height=0,
                header_height=36,
            ),
            480,
        )

    def test_two_videos_expand_to_their_rows_not_a_fixed_stub(self):
        tree = LibraryGroupedVideoTree()
        lib = os.path.normpath("D:/videos")
        tree.refresh_from_entries(
            [
                {"library_path": lib, "video_id": "a", "video_rel_path": "a.mp4", "source_exists": True},
                {"library_path": lib, "video_id": "b", "video_rel_path": "b.mp4", "source_exists": True},
            ],
            library_paths=[lib],
            expanded_lib_paths=[lib],
        )
        view = tree._blocks[0].view
        self.assertEqual(view.model().rowCount(), 2)
        self.assertEqual(view.height(), 2 * view.verticalHeader().defaultSectionSize())
        self.assertNotEqual(view.height(), 280)

    def test_collapsed_check_survives_for_sync_and_long_list_stays_capped(self):
        tree = LibraryGroupedVideoTree()
        lib = os.path.normpath("D:/videos")
        entries = [
            {
                "library_path": lib,
                "video_id": f"v{i}",
                "video_rel_path": f"clip_{i:04d}.mp4",
                "source_exists": True,
            }
            for i in range(40)
        ]
        tree.resize(800, 360)
        tree.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        tree.show()
        tree.refresh_from_entries(entries, library_paths=[lib])
        block = tree._blocks[0]
        block.lib_cb.setCheckState(Qt.CheckState.Checked)
        self.assertFalse(block.expanded)
        self.assertEqual(set(tree.collect_checked_video_ids()), {f"v{i}" for i in range(40)})

        tree._set_block_expanded(block, True)
        self.assertLess(block.view.height(), 40 * block.view.verticalHeader().defaultSectionSize())
        block.model.setData(
            block.model.index(0, 0),
            Qt.CheckState.Unchecked,
            Qt.ItemDataRole.CheckStateRole,
        )
        tree._set_block_expanded(block, False)
        self.assertFalse(block.expanded)
        self.assertNotIn("v0", tree.collect_checked_video_ids())
        self.assertIn("v1", tree.collect_checked_video_ids())

        block.model._checked.clear()
        self.assertIn("v1", tree.collect_checked_video_ids())
        bar = block.view.verticalScrollBar()
        bar.setValue(min(200, bar.maximum()))
        kept = bar.value()
        tree.resize(780, 340)
        self.assertEqual(block.view.verticalScrollBar().value(), kept)
        tree.hide()
        focus = QApplication.focusWidget()
        if focus is not None:
            focus.clearFocus()
        tree.close()
        QApplication.processEvents()
        tree.deleteLater()
        QApplication.processEvents()

    def test_collapse_keeps_the_header_from_jumping_down(self):
        from PySide6.QtTest import QTest

        from ui.widgets.library_video_tree import viewport_anchor_y
        from ui.widgets.styles import LIGHT_STYLE

        tree = LibraryGroupedVideoTree()
        tree.setStyleSheet(LIGHT_STYLE)
        entries = []
        libs = []
        for index in range(6):
            lib = os.path.normpath(f"D:/lib{index}")
            libs.append(lib)
            for row in range(30):
                entries.append(
                    {
                        "library_path": lib,
                        "video_id": f"{index}-{row}",
                        "video_rel_path": f"clip_{row:03d}.mp4",
                        "source_exists": True,
                    }
                )
        tree.resize(900, 560)
        tree.move(-2600, -2400)
        tree.show()
        QTest.qWait(30)
        tree.refresh_from_entries(entries, library_paths=libs)
        QTest.qWait(30)
        block = tree._blocks[3]
        tree._set_block_expanded(block, True)
        QTest.qWait(80)
        outer = tree._scroll.verticalScrollBar()
        self.assertGreater(outer.maximum(), 0)
        outer.setValue(min(140, outer.maximum()))
        QTest.qWait(20)
        before = viewport_anchor_y(tree._scroll, block.card)
        self.assertIsNotNone(before)

        tree._set_block_expanded(block, False)
        QTest.qWait(40)

        after = viewport_anchor_y(tree._scroll, block.card)
        self.assertFalse(block.body.isVisible())
        self.assertLess(block.card.height(), 80)
        self.assertIsNotNone(after)
        self.assertAlmostEqual(after, before, delta=2)

        outer.setValue(0)
        QTest.qWait(20)
        self.assertEqual(tree._list_host.minimumHeight(), 0)
        tree.hide()
        focus = QApplication.focusWidget()
        if focus is not None:
            focus.clearFocus()
        tree.close()
        QApplication.processEvents()
        tree.deleteLater()
        QApplication.processEvents()


class LibraryEnglishColumnTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._app = QApplication.instance() or QApplication(sys.argv)

    def test_english_status_and_action_columns_fit_their_labels(self):
        from ui.widgets.library_video_tree import _ClickLabel

        tree = LibraryGroupedVideoTree()
        tree.set_action_texts(
            open_text="Open",
            header_video="Video",
            header_count="Count",
            header_status="Status",
            header_action="Action",
            status_template="{ready}/{total} extracted",
        )
        action_needed = tree._header_action_label.fontMetrics().horizontalAdvance("Action")
        status_needed = tree._header_status_label.fontMetrics().horizontalAdvance("999/999 extracted")
        self.assertGreaterEqual(tree._header_action_label.width(), action_needed)
        self.assertGreaterEqual(tree._header_status_label.width(), status_needed)

        title = _ClickLabel("进击的巨人第3季-很长的库名-不应该把功能列挤出窗口")
        self.assertLessEqual(title.minimumSizeHint().width(), 64)

    def test_thousands_of_videos_widen_the_count_badge(self):
        tree = LibraryGroupedVideoTree()
        lib = os.path.normpath("D:/lib")
        tree.refresh_from_entries(
            [{"library_path": lib, "video_id": "a", "source_exists": True}],
            library_paths=[lib],
        )
        narrow = tree._count_col_w
        tree.refresh_from_entries(
            [
                {"library_path": lib, "video_id": str(index), "source_exists": True}
                for index in range(10000)
            ],
            library_paths=[lib],
        )
        self.assertGreater(tree._count_col_w, narrow)
        label = tree._blocks[0].count_label
        text_w = label.fontMetrics().horizontalAdvance("10000")
        self.assertGreaterEqual(label.width(), text_w + 18)
        self.assertEqual(label.text(), "10000")


class SubtitleAdvancedRowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._app = QApplication.instance() or QApplication(sys.argv)

    def test_sample_controls_stay_hidden_until_advanced_is_opened(self):
        from ui.widgets.dialogue_library_page import DialogueLibraryPage

        page = DialogueLibraryPage()
        self.assertTrue(page.subtitle_sample_advanced_row.isHidden())
        self.assertFalse(page.btn_subtitle_sample_advanced.isChecked())
        self.assertIs(page.btn_import_subtitle_srt.parentWidget(), page.subtitle_sample_advanced_row)
        self.assertIs(page.btn_export_dialogue.parentWidget(), page.subtitle_sample_advanced_row)
        self.assertFalse(page.btn_import_subtitle_srt.isVisibleTo(page))
        self.assertFalse(page.btn_export_dialogue.isVisibleTo(page))
        self.assertIs(
            page.subtitle_video_tree.find_bar.parentWidget(),
            page.btn_subtitle_sample_advanced.parentWidget(),
        )

        page.btn_subtitle_sample_advanced.setChecked(True)

        self.assertFalse(page.subtitle_sample_advanced_row.isHidden())
        self.assertTrue(page.btn_import_subtitle_srt.isVisibleTo(page))
        self.assertTrue(page.btn_export_dialogue.isVisibleTo(page))
        page.deleteLater()


class LibraryToolbarIconTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._app = QApplication.instance() or QApplication(sys.argv)

    def test_standing_actions_keep_their_words_and_gain_icons(self):
        from ui.widgets.dialogue_library_page import DialogueLibraryPage
        from ui.widgets.image_gallery_page import ImageGalleryPage
        from ui.widgets.library_action_icons import apply_library_toolbar_icons
        from ui.widgets.library_page import LibraryPage

        visual = LibraryPage()
        dialogue = DialogueLibraryPage()
        gallery = ImageGalleryPage()
        for page in (visual, dialogue, gallery):
            apply_library_toolbar_icons(page, is_dark=False)

        self.assertFalse(visual.btn_add_lib.icon().isNull())
        self.assertFalse(visual.btn_remove_lib.icon().isNull())
        self.assertFalse(visual.btn_sync_db.icon().isNull())
        self.assertFalse(visual.btn_stop_index.icon().isNull())
        self.assertFalse(visual.btn_index_issues.icon().isNull())
        self.assertFalse(visual.btn_fix_missing_vectors.icon().isNull())
        self.assertFalse(visual.btn_cleanup_missing.icon().isNull())
        self.assertFalse(visual.btn_remove_selected_videos.icon().isNull())
        self.assertFalse(visual.btn_vector_details.icon().isNull())
        self.assertFalse(dialogue.btn_add_lib.icon().isNull())
        self.assertFalse(dialogue.btn_build_dialogue_index.icon().isNull())
        self.assertFalse(dialogue.btn_reembed_dialogue.icon().isNull())
        self.assertFalse(dialogue.btn_clear_dialogue.icon().isNull())
        self.assertFalse(dialogue.btn_import_subtitle_srt.icon().isNull())
        self.assertFalse(dialogue.btn_export_dialogue.icon().isNull())
        self.assertFalse(dialogue.btn_stop_dialogue_index.icon().isNull())
        closed = dialogue.btn_subtitle_sample_advanced.icon().cacheKey()
        dialogue.btn_subtitle_sample_advanced.setChecked(True)
        self.assertNotEqual(dialogue.btn_subtitle_sample_advanced.icon().cacheKey(), closed)
        self.assertFalse(gallery.btn_add_folder.icon().isNull())
        self.assertFalse(gallery.btn_remove_folder.icon().isNull())
        self.assertFalse(gallery.btn_sync.icon().isNull())
        gallery.set_busy(True)
        self.assertTrue(gallery.btn_sync.icon().isNull())
        gallery.set_busy(False)
        self.assertFalse(gallery.btn_sync.icon().isNull())
        for page in (visual, dialogue, gallery):
            page.deleteLater()


class LibraryToolbarFlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._app = QApplication.instance() or QApplication(sys.argv)

    def test_narrow_toolbar_wraps_instead_of_growing_wider(self):
        from PySide6.QtWidgets import QPushButton, QWidget

        from ui.widgets.flow_layout import FlowLayout

        host = QWidget()
        layout = FlowLayout(host, spacing=8)
        for label in ("Remove selected videos", "Re-extract subtitles"):
            button = QPushButton(label)
            button.setMinimumWidth(180)
            layout.addWidget(button)
        self.assertLess(layout.minimumSize().width(), 300)
        self.assertGreater(layout.heightForWidth(300), layout.heightForWidth(800))


class SearchScopeExpandHeightTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._app = QApplication.instance() or QApplication(sys.argv)

    def test_two_videos_expand_to_their_rows_not_a_fixed_stub(self):
        from ui.widgets.video_scope_tree import VideoScopeTreeWidget

        tree = VideoScopeTreeWidget()
        lib = os.path.normpath("D:/videos")
        entries = [
            {
                "library_path": lib,
                "video_rel_path": "a.mp4",
                "source_exists": True,
                "asset_state": "ready",
            },
            {
                "library_path": lib,
                "video_rel_path": "b.mp4",
                "source_exists": True,
                "asset_state": "ready",
            },
        ]
        tree.refresh_from_entries(entries, expanded_lib_paths=[lib])
        view = tree._blocks[0].view
        self.assertEqual(view.model().rowCount(), 2)
        self.assertEqual(view.height(), 2 * view.verticalHeader().defaultSectionSize())
        self.assertNotEqual(view.height(), 280)

        tree.refresh_from_entries(entries, expanded_lib_paths=[])
        collapsed = tree._blocks[0]
        self.assertFalse(collapsed.expanded)
        self.assertEqual(collapsed.view.height(), 0)
        tree._set_block_expanded(collapsed, True)
        self.assertEqual(
            collapsed.view.height(),
            2 * collapsed.view.verticalHeader().defaultSectionSize(),
        )
        tree.deleteLater()


if __name__ == "__main__":
    unittest.main()
