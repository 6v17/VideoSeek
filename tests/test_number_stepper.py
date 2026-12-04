import os
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from ui.widgets.no_wheel import NoWheelDoubleSpinBox, NoWheelSpinBox


class NumberStepperTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._app = QApplication.instance() or QApplication(sys.argv)

    def tearDown(self):
        focus = QApplication.focusWidget()
        if focus is not None:
            focus.clearFocus()
        active = QApplication.activeWindow()
        if active is not None:
            active.close()
        self._app.processEvents()

    def test_side_buttons_are_full_height_and_step(self):
        box = NoWheelSpinBox()
        self.addCleanup(box.close)
        self.addCleanup(box.deleteLater)
        box.setRange(1, 2)
        box.setValue(2)
        box.setFixedSize(200, 32)
        box.show()
        self._app.processEvents()

        self.assertGreaterEqual(box._step_down.height(), 28)
        self.assertGreaterEqual(box._step_down.width(), 28)
        self.assertGreaterEqual(box._step_up.height(), 28)
        self.assertFalse(box._step_up.isEnabled())
        self.assertTrue(box._step_down.isEnabled())
        self.assertIs(box.childAt(box._step_down.geometry().center()), box._step_down)

        box._step_down.click()
        self.assertEqual(box.value(), 1)
        self.assertTrue(box._step_up.isEnabled())
        self.assertFalse(box._step_down.isEnabled())

    def test_double_step_uses_the_single_step(self):
        box = NoWheelDoubleSpinBox()
        self.addCleanup(box.close)
        self.addCleanup(box.deleteLater)
        box.setRange(0.1, 6.0)
        box.setDecimals(1)
        box.setSingleStep(0.1)
        box.setValue(1.2)
        box.setFixedSize(110, 32)
        box.show()
        self._app.processEvents()

        box._step_down.click()
        self.assertAlmostEqual(box.value(), 1.1, places=3)
        self.assertGreaterEqual(box._step_down.width(), 22)


if __name__ == "__main__":
    unittest.main()
