"""Model package import shows a separate busy dialog, not the file picker."""

import unittest

from PySide6.QtWidgets import QApplication, QWidget

from ui.windows.gui_model_packages import ModelPackagesGuiMixin


class _Host(QWidget, ModelPackagesGuiMixin):
    def __init__(self):
        QWidget.__init__(self)
        self.texts = {"model_import_in_progress": "正在导入模型包"}
        self._model_import_busy = None


class ModelImportBusyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_zip_progress_keeps_the_file_name(self):
        host = _Host()
        self.assertEqual(
            host._import_progress_detail("Importing chinese-clip.zip"),
            "chinese-clip.zip",
        )
        self.assertEqual(host._import_progress_detail("Scanning model directory"), "Scanning model directory")

    def test_progress_opens_an_indeterminate_busy_dialog(self):
        host = _Host()
        host._on_model_package_import_progress(0, "Importing chinese-clip.zip")
        dialog = host._model_import_busy
        self.assertIsNotNone(dialog)
        self.assertEqual(dialog.windowTitle(), "正在导入模型包")
        self.assertEqual(dialog.progress_bar.maximum(), 0)
        self.assertFalse(dialog.progress_bar.isTextVisible())
        host._on_model_package_import_progress(40, "Importing other.zip")
        self.assertIs(host._model_import_busy, dialog)
        host._close_model_import_busy()
        self.assertIsNone(host._model_import_busy)
        self.assertFalse(dialog.isVisible())


if __name__ == "__main__":
    unittest.main()
