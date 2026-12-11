"""Search button stop mode and preview export failure details."""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from PySide6.QtWidgets import QApplication, QPushButton

from ui.windows.search.chrome import SearchChromeMixin
from ui.windows.gui_preview_export import PreviewExportMixin, _export_failure_detail

if QApplication.instance() is None:
    QApplication([])


class _ChromeWindow(SearchChromeMixin):
    def __init__(self, texts):
        self.texts = texts
        self.search_page = SimpleNamespace(btn_search=QPushButton())


class SearchStopModeTests(unittest.TestCase):
    def test_stop_mode_switches_text_and_stays_clickable(self):
        win = _ChromeWindow({"search": "搜索", "stop_search": "停止"})
        win.set_search_enabled(False)
        win.set_search_stop_mode()
        self.assertEqual(win.search_page.btn_search.text(), "停止")
        self.assertTrue(win.search_page.btn_search.isEnabled())

    def test_enable_restores_search_text(self):
        win = _ChromeWindow({"search": "搜索", "stop_search": "停止"})
        win.set_search_stop_mode()
        win.set_search_enabled(True)
        self.assertEqual(win.search_page.btn_search.text(), "搜索")
        self.assertTrue(win.search_page.btn_search.isEnabled())

    def test_missing_texts_fall_back_to_english(self):
        win = _ChromeWindow({})
        win.set_search_stop_mode()
        self.assertEqual(win.search_page.btn_search.text(), "Stop")
        win.set_search_enabled(True)
        self.assertEqual(win.search_page.btn_search.text(), "Search")


class ExportFailureDetailTests(unittest.TestCase):
    def test_stderr_tail_captured_and_bounded(self):
        result = SimpleNamespace(returncode=1, stderr="x" * 500, stdout="")
        detail = _export_failure_detail(result)
        self.assertEqual(len(detail), 240)
        self.assertTrue(detail.endswith("x" * 240))

    def test_exception_message_captured(self):
        self.assertEqual(_export_failure_detail(RuntimeError("boom")), "boom")

    def test_returncode_fallback_when_stderr_empty(self):
        result = SimpleNamespace(returncode=23, stderr="", stdout="")
        self.assertIn("23", _export_failure_detail(result))


def _make_export_mixin():
    mixin = PreviewExportMixin()
    status_texts = []
    mixin.texts = {"export_clip_failed": "导出片段失败。", "export_clip_success": "OK {path}"}
    mixin.search_page = SimpleNamespace(
        lbl_status=SimpleNamespace(setText=status_texts.append)
    )
    mixin._preview_export_active = {7: {"id": 7, "status": "running"}}
    return mixin, status_texts


class PreviewExportResultHandlerTests(unittest.TestCase):
    def test_failed_task_stores_error_detail(self):
        mixin, status_texts = _make_export_mixin()
        result = SimpleNamespace(returncode=1, stderr="codec error", stdout="")
        mixin._handle_preview_export_result(7, result, "D:/out.mp4")
        task = mixin._preview_export_active[7]
        self.assertEqual(task["status"], "failed")
        self.assertEqual(task["error_detail"], "codec error")
        self.assertEqual(status_texts, ["导出片段失败。"])

    def test_success_clears_previous_error_detail(self):
        mixin, status_texts = _make_export_mixin()
        mixin._preview_export_active[7]["error_detail"] = "old error"
        result = SimpleNamespace(returncode=0, stderr="", stdout="")
        mixin._handle_preview_export_result(7, result, "D:/out.mp4")
        task = mixin._preview_export_active[7]
        self.assertEqual(task["status"], "succeeded")
        self.assertNotIn("error_detail", task)
        self.assertEqual(status_texts, ["OK D:/out.mp4"])

    def test_unknown_task_id_is_ignored(self):
        mixin, status_texts = _make_export_mixin()
        mixin._handle_preview_export_result(99, RuntimeError("x"), "D:/out.mp4")
        self.assertEqual(status_texts, [])
        self.assertEqual(mixin._preview_export_active[7]["status"], "running")


if __name__ == "__main__":
    unittest.main()
