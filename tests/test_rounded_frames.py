"""Rounded controls keep the curve instead of a leftover square edge."""

from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QRect
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QPushButton,
    QStyle,
    QStyleFactory,
    QStyleHintReturnMask,
    QStyleOption,
    QWidget,
)

from ui.widgets.rounded_windows import RoundedFrameStyle, rounded_region
from ui.widgets.styles import DARK_STYLE


class RoundedFrameTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_pill_radius_follows_the_curve(self):
        previous = self.app.styleSheet()
        host = QWidget()
        host.setObjectName("ContentArea")
        host.resize(120, 50)
        host.setAutoFillBackground(True)
        palette = host.palette()
        palette.setColor(QPalette.ColorRole.Window, QColor("#ff00ff"))
        host.setPalette(palette)
        chip = QFrame(host)
        chip.setObjectName("PresetChip")
        chip.setFixedSize(90, 26)
        chip.move(8, 8)
        try:
            self.app.setStyleSheet(DARK_STYLE)
            host.show()
            self.app.processEvents()
            image = host.grab().toImage()
            corner = image.pixelColor(8, 8)
            edge = image.pixelColor(8 + 45, 8)
            outside = image.pixelColor(2, 2)
            self.assertNotEqual(corner.rgb(), edge.rgb())
            self.assertEqual(corner.rgb(), outside.rgb())
        finally:
            host.hide()
            host.deleteLater()
            self.app.setStyleSheet(previous)

    def test_tooltip_mask_drops_the_square_corner(self):
        key = QStyleFactory.keys()[0] if QStyleFactory.keys() else "Fusion"
        style = RoundedFrameStyle(key)
        option = QStyleOption()
        option.rect = QRect(0, 0, 80, 40)
        data = QStyleHintReturnMask()
        value = style.styleHint(QStyle.StyleHint.SH_ToolTip_Mask, option, None, data)
        self.assertEqual(value, 1)
        self.assertFalse(data.region.contains(QPoint(0, 0)))
        self.assertTrue(data.region.contains(QPoint(40, 20)))

    def test_polish_drops_the_native_button_frame(self):
        key = QStyleFactory.keys()[0] if QStyleFactory.keys() else "Fusion"
        style = RoundedFrameStyle(key)
        button = QPushButton()
        style.polish(button)
        self.assertTrue(button.isFlat())

    def test_rounded_region_excludes_the_corner_pixel(self):
        region = rounded_region(QRect(0, 0, 80, 40), 8)
        self.assertFalse(region.contains(QPoint(0, 0)))
        self.assertTrue(region.contains(QPoint(40, 20)))
