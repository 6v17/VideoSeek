"""Export mode uses a real radio button, not a painted circle."""

from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QRadioButton, QStyle, QStyleOptionButton

from ui.dialogs.export_clip_mode_dialog import ExportClipModeDialog
from ui.widgets.styles import LIGHT_STYLE


class ExportModeRadioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_option_circle_is_the_radio_indicator(self):
        previous = self.app.styleSheet()
        self.app.setStyleSheet(LIGHT_STYLE)
        dialog = ExportClipModeDialog({"export_clip_mode_copy": "Fast", "export_clip_mode_original": "Precise"})
        radio = dialog._original_option.findChild(QRadioButton)
        dialog.show()
        self.app.processEvents()
        try:
            self.assertIsInstance(radio, QRadioButton)
            option = QStyleOptionButton()
            radio.initStyleOption(option)
            indicator = radio.style().subElementRect(QStyle.SubElement.SE_CheckBoxIndicator, option, radio)
            self.assertGreaterEqual(indicator.width(), 16)
            self.assertGreaterEqual(indicator.height(), 16)
            QTest.mouseClick(radio, Qt.MouseButton.LeftButton, pos=QPoint(indicator.center()))
            self.app.processEvents()
            self.assertTrue(radio.isChecked())
            self.assertEqual(dialog.selected_mode(), "original")
        finally:
            dialog.close()
            dialog.deleteLater()
            self.app.setStyleSheet(previous)
