"""The understanding services actions bar sits inside the workflow card, not on the window."""

from __future__ import annotations

import os
import re
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from ui.widgets.styles import build_style, theme_color_map


def _rule_block(css: str, selector: str) -> str:
    match = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", css)
    return match.group(1) if match else ""


class UnderstandingServicesStyleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_services_actions_bar_keeps_the_card_background(self):
        for is_dark in (True, False):
            colors = theme_color_map(is_dark)
            css = build_style(colors, font_scale=1.0)
            self.assertIn("background: transparent;", _rule_block(css, "#UnderstandingServicesActions"), is_dark)
            self.assertIn(f"background: {colors['WINDOW']};", _rule_block(css, "#UnderstandingWizardNav"), is_dark)


if __name__ == "__main__":
    unittest.main()
