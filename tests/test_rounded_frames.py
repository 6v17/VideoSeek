"""Rounded controls keep the curve instead of a leftover square edge."""

from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QRect, Qt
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

    def test_tooltip_stays_a_rectangle(self):
        key = QStyleFactory.keys()[0] if QStyleFactory.keys() else "Fusion"
        style = RoundedFrameStyle(key)
        option = QStyleOption()
        option.rect = QRect(0, 0, 80, 40)
        data = QStyleHintReturnMask()
        value = style.styleHint(QStyle.StyleHint.SH_ToolTip_Mask, option, None, data)
        self.assertEqual(value, 0)

    def test_polish_drops_the_native_button_frame(self):
        key = QStyleFactory.keys()[0] if QStyleFactory.keys() else "Fusion"
        style = RoundedFrameStyle(key)
        button = QPushButton()
        style.polish(button)
        self.assertTrue(button.isFlat())

    def test_combo_popup_selection_is_a_soft_row(self):
        from PySide6.QtWidgets import QComboBox

        from ui.widgets.rounded_windows import _ComboPopupDelegate

        key = QStyleFactory.keys()[0] if QStyleFactory.keys() else "Fusion"
        style = RoundedFrameStyle(key)
        box = QComboBox()
        box.addItems(["按帧", "按片段", "自动"])
        box.resize(220, 32)
        self.app.setProperty("videoseek_is_dark", True)
        style.polish(box)
        self.assertIsInstance(box.view().itemDelegate(), _ComboPopupDelegate)
        previous = self.app.styleSheet()
        try:
            self.app.setStyleSheet(DARK_STYLE)
            box.show()
            box.showPopup()
            self.app.processEvents()
            image = box.view().grab().toImage()
            self.assertGreater(image.width(), 40)
            self.assertGreater(image.height(), 40)
            color = image.pixelColor(image.width() // 2, 16)
            accent = QColor("#60a5fa")
            distance = abs(color.red() - accent.red()) + abs(color.green() - accent.green()) + abs(color.blue() - accent.blue())
            self.assertGreater(distance, 80, color.name())
        finally:
            box.hidePopup()
            box.hide()
            box.deleteLater()
            self.app.setStyleSheet(previous)

    def test_combo_corner_blends_instead_of_a_black_stair(self):
        from PySide6.QtWidgets import QComboBox

        from ui.widgets.rounded_windows import RoundedFrameStyle
        from ui.widgets.styles import LIGHT_STYLE

        # Pin Fusion. keys()[0] is windows11 on some machines and Fusion on others.
        style = RoundedFrameStyle("Fusion")
        host = QWidget()
        host.setObjectName("ContentArea")
        host.resize(220, 80)
        host.setAutoFillBackground(True)
        palette = host.palette()
        palette.setColor(QPalette.ColorRole.Window, QColor("#ff00ff"))
        host.setPalette(palette)
        box = QComboBox(host)
        box.addItems(["全部视频", "片段检索"])
        box.setFixedSize(160, 34)
        box.move(24, 20)
        previous = self.app.styleSheet()
        try:
            self.app.setStyleSheet(LIGHT_STYLE)
            style.polish(box)
            host.show()
            self.app.processEvents()
            self.assertTrue(box.mask().isEmpty())
            image = host.grab().toImage()
            corner = image.pixelColor(24, 20)
            # (40, 16) sits on the stroke of「部」. The blank to the right is the field fill.
            field = image.pixelColor(24 + 140, 20 + 16)
            # Square face: the corner is painted, not a transparent curve or a black stair.
            self.assertEqual(corner.alpha(), 255, corner.name())
            self.assertGreater(int(corner.red()) + int(corner.green()) + int(corner.blue()), 80, corner.name())
            self.assertGreater(field.green(), 180, field.name())
            self.assertLess(abs(int(field.red()) - int(field.blue())), 40, field.name())
        finally:
            host.hide()
            host.deleteLater()
            self.app.setStyleSheet(previous)

    def test_painted_popup_is_a_solid_rectangle(self):
        from ui.widgets.rounded_windows import RoundedPopupFrame

        self.app.setProperty("videoseek_is_dark", True)
        popup = RoundedPopupFrame(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint)
        popup.resize(96, 56)
        popup.show()
        try:
            self.app.processEvents()
            self.assertTrue(popup.mask().isEmpty())
            image = popup.grab().toImage()
            corner = image.pixelColor(0, 0)
            center = image.pixelColor(48, 28)
            self.assertEqual(corner.alpha(), 255, corner.name())
            self.assertGreater(center.alpha(), 200, center.name())
        finally:
            popup.hide()
            popup.deleteLater()

    def test_windows11_combo_popup_does_not_warn_about_point_size(self):
        from PySide6.QtCore import qInstallMessageHandler
        from PySide6.QtWidgets import QComboBox

        hits: list[str] = []

        def handler(_mode, _ctx, msg):
            if "setPointSize" in str(msg):
                hits.append(str(msg))

        style_key = str(self.app.style().objectName() or "Fusion")
        if style_key not in QStyleFactory.keys():
            style_key = "Fusion"
        previous_sheet = self.app.styleSheet()
        page = QWidget()
        page.setObjectName("SettingsPage")
        box = QComboBox(page)
        box.addItems(["自动", "CUDA"])
        qInstallMessageHandler(handler)
        try:
            self.app.setStyle(RoundedFrameStyle("windows11"))
            self.app.setStyleSheet(DARK_STYLE)
            page.show()
            self.app.processEvents()
            box.showPopup()
            self.app.processEvents()
            self.assertEqual(hits, [])
        finally:
            qInstallMessageHandler(None)
            box.hidePopup()
            page.hide()
            page.deleteLater()
            self.app.setStyleSheet(previous_sheet)
            self.app.setStyle(RoundedFrameStyle(style_key))

    def test_rounded_region_excludes_the_corner_pixel(self):
        region = rounded_region(QRect(0, 0, 80, 40), 8)
        self.assertFalse(region.contains(QPoint(0, 0)))
        self.assertTrue(region.contains(QPoint(40, 20)))
