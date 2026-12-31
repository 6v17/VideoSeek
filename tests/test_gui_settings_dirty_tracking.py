"""Settings dirty tracking: cloud embedding controls enable the Save button."""

from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from src.app.i18n import get_texts
from ui.widgets.settings.page import SettingsPage
from ui.windows.gui_settings import SettingsActionsMixin


class _DirtyHost(SettingsActionsMixin):
    def __init__(self, page: SettingsPage):
        self.settings_page = page
        self._settings_loading = False
        self._settings_dirty_tracking_bound = False
        self._settings_dirty = False


class GuiSettingsCloudDirtyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        page = SettingsPage()
        page.configure_form_labels(get_texts("zh"))
        self.page = page
        self.host = _DirtyHost(page)
        self.host._bind_settings_dirty_tracking()
        self.host._set_settings_dirty(False)

    def _dirty(self) -> bool:
        return self.host._settings_dirty and self.page.btn_save.isEnabled()

    def test_cloud_embedding_switch_marks_settings_dirty(self):
        enabled = self.page.input_cloud_vl_enabled
        off_index = enabled.findData(False)
        on_index = enabled.findData(True)
        self.assertGreaterEqual(off_index, 0)
        self.assertGreaterEqual(on_index, 0)
        before = bool(enabled.currentData())
        target = off_index if before else on_index
        enabled.setCurrentIndex(target)
        self.assertTrue(self._dirty())

    def test_cloud_embedding_api_key_and_dimension_mark_settings_dirty(self):
        self.page.input_cloud_vl_api_key.setText("sk-test")
        self.assertTrue(self._dirty())

        self.host._set_settings_dirty(False)
        dimension = self.page.input_cloud_vl_dimension
        current = dimension.currentData()
        target = next(
            dimension.itemData(index)
            for index in range(dimension.count())
            if dimension.itemData(index) != current
        )
        dimension.setCurrentIndex(dimension.findData(target))
        self.assertTrue(self._dirty())


if __name__ == "__main__":
    unittest.main()
