"""About dialog body fits its content instead of leaving a tall empty box."""

import unittest

from PySide6.QtWidgets import QApplication

from ui.dialogs.about import AboutDialog


class AboutDialogBodyFitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_body_height_tracks_document_height(self):
        dialog = AboutDialog(is_dark=False, language="zh")
        try:
            dialog.show()
            self.app.processEvents()
            body = dialog._body
            doc = body.document()
            doc.setTextWidth(max(body.viewport().width(), 200))
            expected = int(doc.size().height()) + int(doc.documentMargin() * 2) + 24
            self.assertEqual(body.height(), expected)
            self.assertLessEqual(body.height(), expected)
            self.assertGreater(body.height(), 0)
        finally:
            dialog.hide()
            dialog.deleteLater()


if __name__ == "__main__":
    unittest.main()
