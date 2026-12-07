"""Font scale collapse applied by build_style."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from ui.widgets.styles import build_style


class FontScaleTests(unittest.TestCase):
    def test_build_style_collapses_adjacent_font_sizes(self):
        with patch("src.infra.paths.get_resource_path", side_effect=lambda p: p):
            style = build_style(
                {
                    "WINDOW": "#fff",
                    "TEXT": "#000",
                    "HEADLINE": "#000",
                    "MUTED": "#666",
                    "ACCENT": "#0078d4",
                    "ACCENT_HOVER": "#106ebe",
                    "ACCENT_SOFT": "#e6f2fb",
                    "SUCCESS": "#0f7b3a",
                    "SUCCESS_HOVER": "#0b5a2b",
                    "SUCCESS_SOFT": "#e7f6ee",
                    "WARN": "#b54708",
                    "WARN_SOFT": "#fff4e5",
                    "DANGER": "#c42b1c",
                    "DANGER_SOFT": "#fde7e9",
                    "SIDEBAR": "#f3f3f3",
                    "PANEL": "#ffffff",
                    "FIELD": "#ffffff",
                    "HERO": "#fafafa",
                    "HERO_LINE": "#e5e5e5",
                    "LINE": "#e5e5e5",
                    "LINE_STRONG": "#c4c4c4",
                    "TRACK": "#ededed",
                    "SCROLL": "#c4c4c4",
                    "BUTTON_SOFT": "#f5f5f5",
                    "BUTTON_SOFT_HOVER": "#ebebeb",
                    "BUTTON_SOFT_PRESSED": "#d8d8d8",
                    "ACCENT_SOFT_HOVER": "#d0e7f8",
                    "DANGER_SOFT_HOVER": "#f8d0d4",
                    "SUCCESS_SOFT_HOVER": "#cfead9",
                    "VIDEO_BG": "#111",
                    "NOTICE_BG": "#e6f2fb",
                    "NOTICE_LINE": "#0078d4",
                    "INVERSE_TEXT": "#ffffff",
                }
            )
        self.assertNotIn("font-size: 11px", style)
        self.assertNotIn("font-size: 13px", style)
        self.assertNotIn("font-size: 15px", style)
        self.assertNotIn("font-size: 17px", style)
        self.assertNotIn("font-size: 20px", style)
        self.assertIn("font-size: 12px", style)
        self.assertIn("font-size: 14px", style)
        self.assertIn("font-size: 16px", style)
        self.assertIn("font-size: 18px", style)
        self.assertIn("font-size: 22px", style)
        self.assertNotIn("font-weight: 500", style)
        self.assertNotIn("font-weight: 650", style)
        self.assertNotIn("font-weight: 800", style)
        self.assertNotIn('"Segoe UI", "Microsoft YaHei UI"', style)
        self.assertIn('"Microsoft YaHei UI", "Segoe UI"', style)
        self.assertIn('font-family: Consolas, "Microsoft YaHei UI", monospace;', style)
        self.assertIn("#TopBarTitle {\n    color: #000;\n    font-size: 18px;", style)
        self.assertIn("#NavSidebar #GhostButton[chrome=\"nav\"] {\n    padding: 0 14px;\n    border: none;\n    border-radius: 10px;\n    background: transparent;\n    color: #000;\n    font-size: 14px;", style)
        self.assertIn("#SettingsPage QLabel[settingLabel=\"true\"] {\n    color: #000;\n    font-size: 14px;", style)
        self.assertIn(
            "#SettingsPage #CardTitle,\n#SettingsPage #SettingsSectionHeader #CardTitle {\n"
            "    font-family: \"Microsoft YaHei UI\", \"Segoe UI\";\n"
            "    font-size: 16px;",
            style,
        )
        self.assertNotIn("__FS_", style)
        self.assertNotIn("__RADIUS_", style)
        self.assertNotIn("__SPACE_", style)

    def test_font_scale_does_not_stack_on_the_device_pixel_ratio(self):
        from ui.widgets.styles import font_scale_for_screen

        class Screen:
            def __init__(self, dpi, dpr):
                self._dpi = dpi
                self._dpr = dpr

            def logicalDotsPerInch(self):
                return self._dpi

            def devicePixelRatio(self):
                return self._dpr

        self.assertEqual(font_scale_for_screen(Screen(96, 1.5)), 1.0)
        self.assertEqual(font_scale_for_screen(Screen(144, 1.5)), 1.0)
        self.assertEqual(font_scale_for_screen(Screen(144, 1.0)), 1.5)
        self.assertEqual(font_scale_for_screen(Screen(120, 1.0)), 1.25)

    def test_font_scale_125_uses_logical_steps(self):
        from ui.widgets.styles import THEME_COLORS_LIGHT, _font_size_tokens

        self.assertEqual(
            _font_size_tokens(1.25),
            {
                "FS_XS": "15px",
                "FS_SM": "18px",
                "FS_MD": "20px",
                "FS_LG": "22px",
                "FS_XL": "28px",
            },
        )
        with patch("src.infra.paths.get_resource_path", side_effect=lambda p: p):
            style = build_style(THEME_COLORS_LIGHT, font_scale=1.25)
        self.assertIn("font-size: 15px", style)
        self.assertIn("font-size: 28px", style)
        self.assertNotIn("__", style)


if __name__ == "__main__":
    unittest.main()
