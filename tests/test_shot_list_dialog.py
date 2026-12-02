import os
import unittest

os.environ.setdefault("VIDEOSEEK_TEST_MODE", "1")


class ShotListDialogChromeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication

        if QApplication.instance() is None:
            cls._app = QApplication([])

    def test_footer_keeps_export_menu_without_preview_locate_buttons(self):
        from src.services.shot_list_service import ShotListItem, ShotListStore
        from ui.dialogs.shot_list_dialog import ShotListDialog

        store = ShotListStore()
        store.replace_items(
            [
                ShotListItem(
                    id="a",
                    video_path="D:/a.mp4",
                    start_sec=1.0,
                    end_sec=2.0,
                    score=0.9,
                    match_kind="clip",
                    source_query="q",
                )
            ]
        )
        dialog = ShotListDialog(store=store, language="zh", is_dark=True)
        self.addCleanup(dialog.deleteLater)

        self.assertTrue(hasattr(dialog, "btn_export"))
        self.assertIsNone(dialog.btn_export.menu())
        self.assertTrue(dialog.btn_export.text().endswith("▾"))
        self.assertFalse(hasattr(dialog, "btn_preview"))
        self.assertFalse(hasattr(dialog, "btn_locate"))
        self.assertFalse(hasattr(dialog, "btn_export_manifest"))
        self.assertEqual(dialog._export_menu.actions()[0].text(), "导出清单")
        self.assertTrue(dialog.btn_export.isEnabled())

    def test_preview_closes_the_basket_before_playback(self):
        from src.services.shot_list_service import ShotListItem, ShotListStore
        from ui.dialogs.shot_list_dialog import ShotListDialog

        store = ShotListStore()
        store.replace_items(
            [
                ShotListItem(
                    id="a",
                    video_path="D:/a.mp4",
                    start_sec=1.0,
                    end_sec=2.0,
                    score=0.9,
                    match_kind="clip",
                    source_query="q",
                )
            ]
        )
        order = []
        dialog = ShotListDialog(
            store=store,
            language="zh",
            is_dark=True,
            on_preview=lambda *args: order.append(("preview", args)),
        )
        self.addCleanup(dialog.deleteLater)
        dialog.accept = lambda: order.append("close")
        dialog.table.selectRow(0)
        dialog._preview_selected()
        self.assertEqual(order[0], "close")
        self.assertEqual(order[1][0], "preview")
        self.assertEqual(order[1][1], ("D:/a.mp4", 1.0, 2.0))

    def test_export_stop_stays_hidden_until_a_batch_is_running(self):
        from src.services.shot_list_service import ShotListStore
        from ui.dialogs.shot_list_dialog import ShotListDialog

        stopped = []
        dialog = ShotListDialog(
            store=ShotListStore(),
            language="zh",
            is_dark=True,
            on_stop_export=lambda: stopped.append("stop"),
        )
        self.addCleanup(dialog.deleteLater)
        dialog.show()
        self.assertFalse(dialog.btn_stop_export.isVisible())
        dialog.set_export_stop_visible(True)
        self.assertTrue(dialog.btn_stop_export.isVisible())
        self.assertTrue(dialog.btn_stop_export.isEnabled())
        dialog.btn_stop_export.click()
        self.assertEqual(stopped, ["stop"])
        dialog.set_export_stop_visible(True, enabled=False)
        self.assertFalse(dialog.btn_stop_export.isEnabled())
        dialog.set_export_stop_visible(False)
        self.assertFalse(dialog.btn_stop_export.isVisible())


if __name__ == "__main__":
    unittest.main()
