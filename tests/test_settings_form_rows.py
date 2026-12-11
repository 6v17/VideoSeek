"""Settings booleans are switches, and form controls share one right edge."""

import unittest

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QStyle,
    QStyleOptionButton,
    QWidget,
)

from src.app.i18n import get_texts
from ui.widgets.layout import COMPONENT_SIZES
from ui.widgets.settings.page import SettingsPage, ToggleSwitch
from ui.widgets.styles import LIGHT_STYLE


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

    def test_switch_click_lands_on_the_drawn_track(self):
        previous = self.app.styleSheet()
        self.app.setStyleSheet(LIGHT_STYLE)
        switch = ToggleSwitch()
        switch.addItem("off", False)
        switch.addItem("on", True)
        switch.setCurrentIndex(0)
        switch.show()
        self.app.processEvents()
        option = QStyleOptionButton()
        switch.initStyleOption(option)
        indicator = switch.style().subElementRect(QStyle.SubElement.SE_CheckBoxIndicator, option, switch)
        self.assertGreaterEqual(indicator.width(), switch.width() - 2)
        self.assertGreaterEqual(indicator.height(), switch.height() - 2)
        try:
            QTest.mouseClick(switch, Qt.MouseButton.LeftButton, pos=QPoint(switch.width() - 8, switch.height() // 2))
            self.assertTrue(switch.isChecked())
            self.assertIs(switch.currentData(), True)
        finally:
            switch.hide()
            switch.deleteLater()
            self.app.setStyleSheet(previous)

    def test_boolean_settings_are_switches_on_a_shared_edge(self):
        previous = self.app.styleSheet()
        self.app.setStyleSheet(LIGHT_STYLE)
        page = SettingsPage()
        page.configure_form_labels(get_texts("zh"))
        page.resize(980, 720)
        page.show()
        self.app.processEvents()
        narrow = page.settings_columns
        self.assertTrue(narrow.right_column.isVisible())
        self.assertLessEqual(abs(narrow.left_column.width() - narrow.right_column.width()), 1)
        page.resize(1400, 720)
        self.app.processEvents()
        self.assertTrue(page.settings_columns.right_column.isVisible())
        self.assertLessEqual(
            abs(page.settings_columns.left_column.width() - page.settings_columns.right_column.width()),
            1,
        )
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
        self.assertLessEqual(page.label_lance_ann_enabled.width(), 180)
        self.assertGreaterEqual(page.label_lance_ann_enabled.width(), 96)
        page.resize(1032, 720)
        self.app.processEvents()
        self.assertTrue(page.settings_columns.right_column.isVisible())
        self.assertGreaterEqual(page.btn_open_sampling.width(), 160)
        self.assertGreaterEqual(
            page.btn_open_sampling.width(),
            page.btn_open_sampling.sizeHint().width(),
        )
        batch = page.label_embedding_batch_size
        self.assertGreaterEqual(batch.width(), 88)
        self.assertLessEqual(batch.fontMetrics().horizontalAdvance(batch.text()), batch.width())
        page._show_model_profile_actions()
        self.app.processEvents()
        overflow = page.model_profile_actions.findChild(QPushButton, "SettingsActionOverflow")
        manage_left = page.btn_manage_model_profile.mapTo(page, QPoint(0, 0)).x()
        for button in (
            page.btn_rediscover_models,
            page.btn_download_runtime_resources,
            page.btn_remove_model_profile,
        ):
            if button.isHidden():
                continue
            button_right = button.mapTo(page, button.rect().topLeft()).x() + button.width()
            self.assertLess(button_right, manage_left)
        if overflow is not None and overflow.isVisible():
            overflow_right = overflow.mapTo(page, overflow.rect().topLeft()).x() + overflow.width()
            self.assertLess(overflow_right, manage_left)
            self.assertGreater(len(overflow.menu().actions()), 0)
        page._hide_model_profile_actions()
        self.app.processEvents()
        page.resize(1400, 720)
        self.app.processEvents()
        self.assertEqual(page.section_search_form.verticalSpacing(), 20)
        self.assertEqual(page.section_general_form.verticalSpacing(), 20)
        self.assertFalse(page.drill_chunk.dialog.isVisible())
        self.assertFalse(hasattr(page, "drill_runtime"))
        self.assertFalse(hasattr(page, "drill_storage"))
        self.assertFalse(hasattr(page, "pc_migrate_dialog"))
        self.assertEqual(page.drill_chunk.chevron.text(), "›")
        self.assertEqual(page.drill_chunk.label.text(), "片段参数")
        page.input_similarity_threshold.setValue(0.87)
        page.input_min_chunk_size.setValue(2)
        page.input_min_chunk_duration.setValue(0.0)
        page._refresh_drill_summaries()
        self.assertEqual(page.drill_chunk.value_text(), "均衡（推荐）")
        self.assertEqual(page.input_close_window_action.width(), 200)
        self.assertEqual(page.input_preview_seconds.width(), 200)
        self.assertEqual(page.input_data_root.width(), 200)
        self.assertEqual(page.input_cloud_vl_api_key.width(), 200)
        columns = page.settings_columns
        self.assertTrue(columns.right_column.isVisible())
        self.assertLess(columns.left_column.geometry().x(), columns.right_column.geometry().x())

        def right_edge(widget):
            origin = widget.mapTo(page, widget.rect().topLeft())
            return origin.x() + widget.width()

        left_edges = [
            right_edge(page.input_lance_ann_enabled),
            right_edge(page.input_preview_seconds),
            right_edge(page.input_close_window_action),
        ]
        right_edges = [
            right_edge(page.input_data_root),
            right_edge(page.input_ffmpeg_path),
            right_edge(page.input_model_dir),
            right_edge(page.btn_open_sampling),
        ]
        self.assertGreater(left_edges[0], 0)
        self.assertTrue(all(abs(edge - left_edges[0]) <= 1 for edge in left_edges), left_edges)
        self.assertTrue(all(abs(edge - right_edges[0]) <= 1 for edge in right_edges), right_edges)
        page.lbl_status.setText(
            "设置已保存，当前修改会立即用于后续搜索。\n\n已切换当前模型。请先在当前模型下全库索引更新后再检索。"
        )
        self.app.processEvents()
        self.assertFalse(page.lbl_status.wordWrap())
        self.assertNotIn("\n", QLabel.text(page.lbl_status))
        self.assertIn("已切换当前模型", page.lbl_status.toolTip())
        self.assertLess(abs(page.lbl_status.y() - page.btn_save.y()), 8)
        self.assertFalse(hasattr(page, "sampling_dialog"))
        self.assertIs(page.input_sampling_fps_mode.parentWidget(), page)
        self.assertTrue(page.input_sampling_fps_mode.isHidden())
        self.assertFalse(hasattr(page, "chunk_advanced_dialog"))
        self.assertFalse(hasattr(page, "chunk_advanced_body"))
        self.assertFalse(page.input_similarity_threshold.isVisible())
        page.drill_chunk.open_dialog()
        self.app.processEvents()
        self.assertTrue(page.drill_chunk.dialog.isVisible())
        self.assertEqual(page.drill_chunk.dialog.windowTitle(), "片段参数")
        self.assertEqual(page.drill_chunk.chevron.text(), "›")
        chunk_fields = (
            page.input_similarity_threshold,
            page.input_min_chunk_size,
            page.input_min_chunk_duration,
        )
        for field in chunk_fields:
            self.assertTrue(field.isVisible())
            self.assertIs(field.window(), page.drill_chunk.dialog)
        page.drill_chunk.close_dialog()
        self.app.processEvents()
        self.assertFalse(page.drill_chunk.dialog.isVisible())
        self.assertFalse(page.input_similarity_threshold.isVisible())
        page.set_sampling_fps_mode("dynamic")
        page.set_sampling_fps_rules_text("0-10m=2; 10m-=1")
        self.app.processEvents()
        self.assertIn("0-10m=2", page.btn_open_sampling.text())
        self.assertEqual(page.btn_open_sampling.width(), 200)
        self.assertEqual(page.btn_save.sizePolicy().horizontalPolicy(), QSizePolicy.Policy.Maximum)
        for button in (
            page.btn_browse_data_root,
            page.btn_browse_ffmpeg_path,
            page.btn_browse_model_dir,
        ):
            self.assertTrue(button.isHidden())
        self.assertEqual(page.btn_migrate_model_dir.width(), 200)
        self.assertLessEqual(abs(right_edge(page.btn_migrate_model_dir) - right_edges[0]), 1)
        self.assertTrue(page.lbl_legacy_migration_status.isVisible())
        self.assertTrue(page.btn_migrate_legacy_index.isHidden())
        page.set_legacy_migration_action_visible(True)
        self.assertTrue(page.btn_migrate_legacy_index.isVisible())
        self.assertFalse(page.lbl_legacy_migration_status.isVisible())
        page.set_legacy_migration_action_visible(False)
        self.assertFalse(hasattr(page, "btn_open_pc_migrate"))
        self.assertTrue(page.btn_export_pc_migrate.isVisible())
        self.assertTrue(page.btn_import_pc_migrate.isVisible())
        self.assertEqual(page.btn_export_pc_migrate.text(), "导出迁移包")
        self.assertEqual(page.btn_import_pc_migrate.text(), "导入迁移包")
        for button in (
            page.btn_open_sampling,
            page.btn_migrate_model_dir,
            page.btn_export_pc_migrate,
            page.btn_import_pc_migrate,
            page.btn_migrate_legacy_index,
            page.btn_show_runtime_diagnostics,
            page.btn_export_logs,
            page.btn_refresh_search_telemetry,
            page.btn_rediscover_models,
            page.btn_download_runtime_resources,
            page.btn_remove_model_profile,
            page.btn_cleanup_old_data_root,
            page.btn_cleanup_old_model_dir,
            page.btn_copy_agent_api_url,
            page.btn_copy_team_share_url,
            page.btn_save,
            page.btn_reset,
            page.btn_mobile_qr,
        ):
            self.assertFalse(button.icon().isNull(), button.text() or button.objectName())
        self.assertLessEqual(abs(right_edge(page.btn_import_pc_migrate) - right_edges[0]), 1)
        self.assertEqual(page.label_auto_cleanup_missing_files.text(), "向量清理")
        self.assertEqual(page.label_close_window_action.text(), "退出软件")
        self.assertEqual(page.label_lance_ann_enabled.text(), "ANN索引")
        self.assertEqual(page.label_frame_neighbor_rerank_enabled.text(), "邻域重排")
        self.assertEqual(page.label_embedding_batch_size.text(), "Embedding 批")
        self.assertEqual(page.label_indexing_video_workers.text(), "并发建索")
        self.assertEqual(page.label_experimental_hw_decode.text(), "GPU解码")
        self.assertEqual(page.label_gpu_probe_unknown_keep_gpu.text(), "强制 GPU")
        self.assertEqual(page.label_legacy_migration.text(), "遗留索引")
        self.assertEqual(page.input_inference_ep.itemText(0), "自动")
        self.assertEqual(page.input_inference_ep.itemText(1), "CUDA")
        self.assertFalse(hasattr(page, "model_profile_dialog"))
        self.assertFalse(page.model_profile_actions.isVisible())
        self.assertIs(page.btn_rediscover_models.parentWidget(), page.model_profile_actions)
        self.assertFalse(page.btn_manage_model_profile.is_expanded())
        page.configure_form_labels(get_texts("en"))
        self.app.processEvents()
        page._show_model_profile_actions()
        self.app.processEvents()
        self.assertTrue(page.model_profile_actions.isVisible())
        self.assertTrue(page.btn_manage_model_profile.is_expanded())
        remove_right = page.btn_remove_model_profile.mapTo(
            page, page.btn_remove_model_profile.rect().topLeft()
        ).x() + page.btn_remove_model_profile.width()
        manage_left = page.btn_manage_model_profile.mapTo(
            page, page.btn_manage_model_profile.rect().topLeft()
        ).x()
        combo_top = page.input_active_model_profile.mapTo(page, QPoint(0, 0)).y()
        combo_bottom = combo_top + page.input_active_model_profile.height()
        action_mid = page.btn_rediscover_models.mapTo(
            page, QPoint(0, page.btn_rediscover_models.height() // 2)
        ).y()
        self.assertEqual(page.btn_rediscover_models.width(), page.btn_rediscover_models.sizeHint().width())
        self.assertEqual(page.btn_remove_model_profile.width(), page.btn_remove_model_profile.sizeHint().width())
        self.assertGreater(action_mid, combo_top)
        self.assertLess(action_mid, combo_bottom)
        self.assertLess(remove_right, manage_left)
        self.assertLessEqual(
            abs(right_edge(page.input_active_model_profile) - right_edge(page.input_inference_ep)),
            1,
        )
        self.assertEqual(page.btn_manage_model_profile.width(), 32)
        gap_before = manage_left - remove_right
        bar = page.scroll.verticalScrollBar()
        bar.setValue(min(120, bar.maximum()))
        self.app.processEvents()
        self.assertGreater(bar.value(), 0)
        remove_after = page.btn_remove_model_profile.mapTo(
            page, page.btn_remove_model_profile.rect().topLeft()
        ).x() + page.btn_remove_model_profile.width()
        manage_after = page.btn_manage_model_profile.mapTo(
            page, page.btn_manage_model_profile.rect().topLeft()
        ).x()
        self.assertEqual(manage_after - remove_after, gap_before)
        self.assertTrue(page.search_telemetry_body_widget.isVisible())
        user_path = r"C:\Users\liuwe\AppData\Local\VideoSeek\ffmpeg.exe"
        page.input_ffmpeg_path.setText(user_path)
        page.set_runtime_status_texts("backend", f"当前使用：{user_path}", "")
        self.app.processEvents()
        painted = QLineEdit.text(page.input_ffmpeg_path)
        self.assertNotIn("liuwe", painted)
        self.assertTrue(painted.startswith("~"))
        self.assertEqual(page.input_ffmpeg_path.text(), user_path)
        self.assertNotIn("liuwe", page.runtime_status_ffmpeg.text())
        self.assertIn("liuwe", page.runtime_status_ffmpeg.toolTip())
        self.assertFalse(page.runtime_status_ffmpeg.wordWrap())
        labels = [label for label in page.findChildren(QLabel) if label.property("settingLabel")]
        self.assertGreater(len(labels), 0)
        for label in labels:
            self.assertEqual(label.width(), labels[0].width())
            self.assertLessEqual(label.width(), 180)
            self.assertGreaterEqual(label.width(), 96)
        containers = [
            widget
            for widget in page.findChildren(QWidget)
            if widget.objectName() == "SettingRowContainer"
        ]
        self.assertGreater(len(containers), 0)
        for container in containers:
            if not container.isVisible():
                continue
            self.assertGreaterEqual(container.height(), 56)
        page.hide()
        self.app.setStyleSheet(previous)

    def test_model_profile_actions_use_the_button_height(self):
        previous = self.app.styleSheet()
        self.app.setStyleSheet(LIGHT_STYLE)
        page = SettingsPage()
        page.configure_form_labels(get_texts("zh"))
        page.resize(980, 720)
        page.show()
        try:
            self.app.processEvents()
            page._show_model_profile_actions()
            self.app.processEvents()
            self.assertGreaterEqual(
                page.btn_rediscover_models.height(),
                int(COMPONENT_SIZES["text_button_height"]),
            )
            self.assertLessEqual(page.btn_rediscover_models.height(), 40)
            self.assertEqual(page.btn_rediscover_models.property("chrome"), "settingsRow")
            self.assertGreaterEqual(
                page.model_profile_actions.height(),
                int(COMPONENT_SIZES["text_button_height"]),
            )
            page._hide_model_profile_actions()
            self.assertFalse(page.btn_manage_model_profile.is_expanded())
            page.btn_manage_model_profile.click()
            self.assertTrue(page.model_profile_actions.isVisible())
            self.assertTrue(page.btn_manage_model_profile.is_expanded())
            page.btn_manage_model_profile.click()
            self.assertFalse(page.model_profile_actions.isVisible())
        finally:
            page.hide()
            page.deleteLater()
            self.app.setStyleSheet(previous)

    def test_share_mode_actions_stay_on_the_combo_row(self):
        previous = self.app.styleSheet()
        self.app.setStyleSheet(LIGHT_STYLE)
        page = SettingsPage()
        page.configure_form_labels(get_texts("zh"))
        page.resize(1400, 800)
        page.show()
        try:
            self.app.processEvents()

            def right_edge(widget):
                origin = widget.mapTo(page, widget.rect().topLeft())
                return origin.x() + widget.width()

            self.assertFalse(hasattr(page, "team_share_dialog"))
            self.assertFalse(hasattr(page, "btn_open_team_share"))
            page.set_share_mode_actions("off")
            self.assertFalse(page.btn_share_mode_actions.isVisible())
            self.assertFalse(page.share_mode_actions.isVisible())
            page.set_share_mode_actions("agent")
            self.assertTrue(page.btn_share_mode_actions.isVisible())
            self.assertFalse(page.share_mode_actions.isVisible())
            self.assertEqual(page.btn_copy_agent_api_url.text(), "地址")
            self.assertEqual(page.btn_copy_agent_starter.text(), "说明")
            self.assertEqual(page.btn_copy_mcp_config.text(), "MCP")
            self.assertEqual(page.btn_copy_agent_api_url.toolTip(), "复制接口地址")
            self.assertEqual(page.btn_edit_team_client_url.text(), "")
            self.assertFalse(page.btn_edit_team_client_url.icon().isNull())
            self.assertEqual(page.btn_edit_team_client_url.toolTip(), "编辑服务地址")
            self.assertEqual(
                page.btn_edit_team_client_url.width(),
                page.btn_edit_team_client_url.height(),
            )
            self.assertGreaterEqual(
                page.btn_edit_team_client_url.height(),
                int(COMPONENT_SIZES["text_button_height"]),
            )
            page._show_share_mode_actions()
            self.app.processEvents()
            self.assertTrue(page.share_agent_panel.isVisible())
            self.assertFalse(page.share_server_panel.isVisible())
            self.assertIs(page.btn_copy_mcp_config.parentWidget(), page.share_agent_panel)
            combo_top = page.input_team_mode.mapTo(page, QPoint(0, 0)).y()
            combo_bottom = combo_top + page.input_team_mode.height()
            action_mid = page.btn_copy_agent_api_url.mapTo(
                page, QPoint(0, page.btn_copy_agent_api_url.height() // 2)
            ).y()
            self.assertEqual(
                page.btn_copy_agent_api_url.width(),
                page.btn_copy_agent_api_url.sizeHint().width(),
            )
            self.assertGreaterEqual(
                page.btn_copy_agent_api_url.height(),
                int(COMPONENT_SIZES["text_button_height"]),
            )
            self.assertLessEqual(page.btn_copy_agent_api_url.height(), 40)
            self.assertGreater(action_mid, combo_top)
            self.assertLess(action_mid, combo_bottom)
            self.assertLess(right_edge(page.btn_copy_mcp_config), right_edge(page.input_team_mode))
            self.assertEqual(page.btn_share_mode_actions.width(), 32)
            self.assertLessEqual(
                abs(right_edge(page.input_team_mode) - right_edge(page.input_close_window_action)),
                1,
            )
            mcp_right = page.btn_copy_mcp_config.mapTo(
                page, page.btn_copy_mcp_config.rect().topLeft()
            ).x() + page.btn_copy_mcp_config.width()
            disclosure_left = page.btn_share_mode_actions.mapTo(
                page, page.btn_share_mode_actions.rect().topLeft()
            ).x()
            gap_before = disclosure_left - mcp_right
            bar = page.scroll.verticalScrollBar()
            bar.setValue(min(80, bar.maximum()))
            self.app.processEvents()
            mcp_after = page.btn_copy_mcp_config.mapTo(
                page, page.btn_copy_mcp_config.rect().topLeft()
            ).x() + page.btn_copy_mcp_config.width()
            disclosure_after = page.btn_share_mode_actions.mapTo(
                page, page.btn_share_mode_actions.rect().topLeft()
            ).x()
            self.assertEqual(disclosure_after - mcp_after, gap_before)
            page.btn_share_mode_actions.click()
            self.assertFalse(page.share_mode_actions.isVisible())
            page.set_share_mode_actions("server")
            page._show_share_mode_actions()
            self.app.processEvents()
            self.assertTrue(page.share_server_panel.isVisible())
            self.assertFalse(page.share_agent_panel.isVisible())
            self.assertIs(page.input_team_share_url.parentWidget(), page.share_server_panel)
            self.assertLessEqual(
                abs(right_edge(page.input_team_mode) - right_edge(page.input_close_window_action)),
                1,
            )
        finally:
            page.hide()
            page.deleteLater()
            self.app.setStyleSheet(previous)


class SettingsSectionHeaderTests(unittest.TestCase):
    """Section headers must not duplicate the row labels inside them."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_fast_image_search_section_header_differs_from_row_label(self):
        page = SettingsPage()
        try:
            for lang in ("zh", "en"):
                page.configure_form_labels(get_texts(lang))
                header = page.section_fast_image_search_title.text()
                row = page.label_frame_neighbor_rerank_enabled.text()
                self.assertNotEqual(header, row, lang)
                self.assertTrue(header.strip(), lang)
        finally:
            page.hide()
            page.deleteLater()
