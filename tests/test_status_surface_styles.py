"""Status surfaces: neutral status chip and slim status progress bar."""

from __future__ import annotations

import os
import re
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from ui.widgets.scaffold import VSProgressStatusRow
from ui.widgets.styles import build_style, theme_color_map


def _rule_block(css: str, selector: str) -> str:
    match = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", css)
    return match.group(1) if match else ""


class StatusSurfaceStyleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_status_label_chip_is_neutral_in_both_themes(self):
        for is_dark in (True, False):
            colors = theme_color_map(is_dark)
            css = build_style(colors, font_scale=1.0)
            block = _rule_block(css, "#StatusLabel")
            self.assertIn(f"color: {colors['TEXT']};", block, is_dark)
            self.assertIn(f"background: {colors['BUTTON_SOFT']};", block, is_dark)
            self.assertIn("border: none;", block, is_dark)

    def test_status_progress_bar_is_slim_with_readable_percent(self):
        for is_dark in (True, False):
            colors = theme_color_map(is_dark)
            css = build_style(colors, font_scale=1.0)
            block = _rule_block(css, "QProgressBar#StatusProgressBar")
            self.assertIn("max-height: 14px;", block, is_dark)
            self.assertIn(f"color: {colors['TEXT']};", block, is_dark)
            self.assertIn(f"background: {colors['ACCENT']};", _rule_block(css, "QProgressBar#StatusProgressBar::chunk"), is_dark)

    def test_progress_row_bar_uses_the_slim_role(self):
        row = VSProgressStatusRow()
        self.assertEqual(row.progress_bar.objectName(), "StatusProgressBar")
        self.assertEqual(row.progress_bar.height() if row.progress_bar.isVisible() else 0, 0)
        self.assertLessEqual(row.progress_bar.minimumSizeHint().height(), 14)


if __name__ == "__main__":
    unittest.main()
