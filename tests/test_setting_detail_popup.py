"""Settings detail popups follow the app theme, not the system tooltip color."""

from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QLabel, QWidget

from ui.widgets.setting_fields import SettingDetailPopup


class SettingDetailPopupThemeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _sample(self, is_dark: bool):
        previous = self.app.property("videoseek_is_dark")
        self.app.setProperty("videoseek_is_dark", is_dark)
        host = QWidget()
        label = QLabel("ANN索引", host)
        label.move(8, 8)
        host.resize(240, 80)
        host.show()
        popup = SettingDetailPopup()
        try:
            popup.show_for_label(label, "ANN索引", "库很大且全库搜偏慢时再开。")
            self.app.processEvents()
            image = popup.grab().toImage()
            return image.pixelColor(image.width() - 16, 12)
        finally:
            popup.hide()
            popup.deleteLater()
            host.hide()
            host.deleteLater()
            self.app.setProperty("videoseek_is_dark", previous)

    def test_light_theme_popup_is_a_light_panel(self):
        color = self._sample(False)
        self.assertGreater(color.green(), 200, color.name())
        self.assertGreater(color.red(), 200, color.name())

    def test_dark_theme_popup_stays_dark(self):
        color = self._sample(True)
        self.assertLess(color.green(), 80, color.name())
