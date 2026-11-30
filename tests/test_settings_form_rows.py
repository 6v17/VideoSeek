"""Settings booleans are switches, and form controls share one right edge."""

import unittest

from PySide6.QtWidgets import QApplication, QLabel, QWidget

from src.app.i18n import get_texts
from ui.widgets.settings.page import SettingsPage, ToggleSwitch


class SettingsFormRowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_switch_keeps_the_combo_value_api(self):
        switch = ToggleSwitch()
        switch.blockSignals(True)
        switch.addItem("off", False)
        switch.addItem("on", True)
        switch.setCurrentIndex(1)
        switch.blockSignals(False)
        self.assertTrue(switch.isChecked())
        self.assertIs(switch.currentData(), True)
        self.assertEqual(switch.findData(False), 0)
        switch.setChecked(False)
        self.assertEqual(switch.currentIndex(), 0)
        self.assertIs(switch.currentData(), False)

    def test_boolean_settings_are_switches_on_a_shared_edge(self):
        page = SettingsPage()
        page.configure_form_labels(get_texts("zh"))
        page.resize(960, 720)
        page.show()
        self.app.processEvents()
        switches = (
            page.input_lance_ann_enabled,
            page.input_frame_neighbor_rerank_enabled,
            page.input_experimental_hw_decode,
            page.input_gpu_probe_unknown_keep_gpu,
            page.input_auto_cleanup_missing_files,
            page.input_export_video_silent,
            page.input_cloud_vl_enabled,
        )
        for switch in switches:
            self.assertIsInstance(switch, ToggleSwitch)
        self.assertEqual(page.label_lance_ann_enabled.width(), 180)
        self.assertEqual(page.section_search_form.verticalSpacing(), 20)
        self.assertEqual(page.section_general_form.verticalSpacing(), 20)

        def right_edge(widget):
            origin = widget.mapTo(page, widget.rect().topLeft())
            return origin.x() + widget.width()

        edges = [
            right_edge(page.input_lance_ann_enabled),
            right_edge(page.input_preview_seconds),
            right_edge(page.btn_browse_data_root),
        ]
        self.assertGreater(edges[0], 0)
        self.assertTrue(all(abs(edge - edges[0]) <= 1 for edge in edges), edges)
        labels = [label for label in page.findChildren(QLabel) if label.property("settingLabel")]
        self.assertGreater(len(labels), 0)
        for label in labels:
            self.assertEqual(label.width(), 180)
        containers = [
            widget
            for widget in page.findChildren(QWidget)
            if widget.objectName() == "SettingRowContainer"
        ]
        self.assertGreater(len(containers), 0)
        for container in containers:
            self.assertEqual(container.height(), 56)
        page.hide()
