import unittest

from PySide6.QtWidgets import QApplication

from ui.widgets.sidebar_icons import (
    bilibili_toolbar_icon,
    donate_toolbar_icon,
    github_toolbar_icon,
    nav_page_icon,
    qq_toolbar_icon,
    theme_toolbar_icon,
)


class SidebarIconsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._app = QApplication.instance() or QApplication([])

    def test_brand_icons_render(self):
        for factory in (
            lambda: github_toolbar_icon(is_dark=True),
            lambda: github_toolbar_icon(is_dark=False),
            lambda: bilibili_toolbar_icon(is_dark=True),
            lambda: bilibili_toolbar_icon(is_dark=False),
            lambda: qq_toolbar_icon(is_dark=True),
            lambda: qq_toolbar_icon(is_dark=False),
            lambda: theme_toolbar_icon(is_dark=True),
            lambda: theme_toolbar_icon(is_dark=False),
            lambda: donate_toolbar_icon(is_dark=True),
            lambda: donate_toolbar_icon(is_dark=False),
        ):
            icon = factory()
            pixmap = icon.pixmap(20, 20)
            self.assertFalse(pixmap.isNull())
            self.assertGreater(pixmap.width(), 0)
            self.assertGreater(pixmap.height(), 0)

    def test_clone_nav_icon_is_not_the_settings_mark(self):
        clone = nav_page_icon("clone", is_dark=True)
        settings = nav_page_icon("settings", is_dark=True)
        unknown = nav_page_icon("not-a-page", is_dark=True)
        clone_image = clone.pixmap(18, 18).toImage()
        ink = 0
        for y in range(clone_image.height()):
            for x in range(clone_image.width()):
                if clone_image.pixelColor(x, y).alpha() > 0:
                    ink += 1
        self.assertGreater(ink, 20)
        self.assertNotEqual(clone.pixmap(18, 18).toImage(), settings.pixmap(18, 18).toImage())
        self.assertEqual(unknown.pixmap(18, 18).toImage(), settings.pixmap(18, 18).toImage())


if __name__ == "__main__":
    unittest.main()
