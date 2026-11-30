"""Window chrome: one top bar, no per-page title cards, full-row nav selection."""

import unittest

from PySide6.QtWidgets import QApplication, QHBoxLayout, QVBoxLayout, QWidget

from ui.widgets.components import LibraryPage, NavigationSidebar, SearchPage
from ui.widgets.dialogue_library_page import DialogueLibraryPage
from ui.widgets.image_gallery_page import ImageGalleryPage
from ui.widgets.scaffold import TopBar, make_runtime_inline_tip
from ui.widgets.settings.page import SettingsPage
from ui.widgets.understanding_page import UnderstandingEvidencePage


class ShellTopBarTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_pages_keep_titles_off_the_content_card(self):
        pages = (
            SearchPage(),
            LibraryPage(),
            DialogueLibraryPage(),
            ImageGalleryPage(),
            UnderstandingEvidencePage(),
            SettingsPage(),
        )
        for page in pages:
            self.assertTrue(page.header.isHidden(), type(page).__name__)
            page.header.title.setText(type(page).__name__)
            page.header.subtitle.setText("desc")
            page.header.subtitle.show()
            page.hide()

    def test_top_bar_is_46px_and_mirrors_the_page_heading(self):
        bar = TopBar()
        self.assertEqual(bar.objectName(), "TopBar")
        self.assertEqual(bar.height(), 46)
        bar.set_heading("搜索工作区", "副标题", "测试功能", "tip")
        self.assertEqual(bar.title.text(), "搜索工作区")
        self.assertTrue(bar.subtitle.isHidden())
        self.assertEqual(bar.badge.text(), "测试功能")
        self.assertFalse(bar.badge.isHidden())
        bar.set_heading("媒体库", "")
        self.assertTrue(bar.subtitle.isHidden())
        self.assertTrue(bar.badge.isHidden())
        tip, _label, _action = make_runtime_inline_tip(bar)
        bar.place_status_tip(tip)
        self.assertIs(tip.parentWidget(), bar)
        self.assertGreaterEqual(bar.layout().indexOf(tip), 0)
        self.assertLess(bar.layout().indexOf(tip), bar.layout().indexOf(bar.btn_help))

    def test_nav_selection_fills_the_sidebar_row(self):
        bar = NavigationSidebar()
        bar.resize(248, 720)
        bar.show()
        self.app.processEvents()
        selected = bar.btn_page_search
        self.assertTrue(selected.isChecked())
        self.assertGreater(selected.width(), bar.width() - 40)
        self.assertLess(selected.width(), bar.width())
        self.assertFalse(hasattr(bar, "btn_theme"))
        self.assertFalse(hasattr(bar, "btn_github"))
        self.assertEqual(bar._footer_icon_buttons, (bar.btn_donate, bar.btn_bilibili, bar.btn_qq))
        bar.hide()

    def test_shell_still_fits_1366x680(self):
        window = QWidget()
        window.resize(1366, 680)
        root = QVBoxLayout(window)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        body = QWidget()
        row = QHBoxLayout(body)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        sidebar = NavigationSidebar()
        column = QWidget()
        column_layout = QVBoxLayout(column)
        column_layout.setContentsMargins(0, 0, 0, 0)
        column_layout.setSpacing(0)
        top = TopBar()
        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(12, 12, 12, 12)
        content_layout.setSpacing(8)
        content_layout.addWidget(SearchPage(), 1)
        column_layout.addWidget(top)
        column_layout.addWidget(content, 1)
        row.addWidget(sidebar)
        row.addWidget(column, 1)
        root.addWidget(body, 1)
        window.show()
        self.app.processEvents()
        self.assertEqual(top.height(), 46)
        self.assertEqual(sidebar.brand_header.height(), top.height())
        self.assertEqual(sidebar.brand_header.mapTo(window, sidebar.brand_header.rect().topLeft()).y(), top.mapTo(window, top.rect().topLeft()).y())
        self.assertGreaterEqual(top.mapTo(window, top.rect().topLeft()).x(), sidebar.width())
        self.assertLessEqual(window.minimumSizeHint().width(), 1366)
        self.assertLessEqual(window.minimumSizeHint().height(), 680)
        self.assertEqual(window.height(), 680)
        window.hide()
