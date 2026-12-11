"""Regression: the preview transport must survive app stylesheet restyling.

Qt's style-sheet polish caches the C++ minimum size of the transport buttons at
first polish; re-applying the app stylesheet (theme toggle) releases that
constraint and the buttons snap to the raw text sizeHint (14px). The chrome
re-asserts its metrics once the restyle wave settles.
"""

from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from ui.playback.expanded_preview_chrome import ExpandedPreviewChrome
from ui.widgets.styles import build_style, theme_color_map


class PreviewTransportRestyleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_transport_buttons_keep_metrics_across_stylesheet_restyle(self):
        app = self.app
        app.setStyleSheet(build_style(theme_color_map(True), font_scale=1.0))
        chrome = ExpandedPreviewChrome()
        chrome.resize(720, 220)
        chrome.show()
        app.processEvents()
        try:
            for name in ("play_button", "set_start_button", "export_button"):
                self.assertEqual(getattr(chrome, name).height(), 34, name)

            app.setStyleSheet(build_style(theme_color_map(False), font_scale=1.0))
            app.processEvents()
            app.processEvents()

            for name in (
                "play_button",
                "replay_button",
                "maximize_button",
                "clear_segment_button",
                "collapse_button",
                "set_start_button",
                "set_end_button",
                "add_to_shot_list_button",
                "frame_export_button",
                "export_button",
            ):
                button = getattr(chrome, name)
                self.assertEqual(button.height(), 34, name)
                self.assertEqual(button.minimumHeight(), 34, name)
        finally:
            chrome.hide()
            app.setStyleSheet("")


if __name__ == "__main__":
    unittest.main()
