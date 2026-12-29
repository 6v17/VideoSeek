"""Service hooks a plugin can register: API routes, export formats, MCP tools, health, style, UI rows."""

from __future__ import annotations

import asyncio
import os
import threading
import time
import unittest

from src.app.plugins import get_registry, reset_registry_for_tests
from src.web.agent_api._fastapi import _IMPORT_ERROR

if _IMPORT_ERROR is not None:
    raise unittest.SkipTest(f"FastAPI runtime unavailable: {_IMPORT_ERROR}")

from fastapi.testclient import TestClient  # noqa: E402

from src.web.agent_api.errors import ApiRequestRejected  # noqa: E402
from src.web.agent_api.health import build_health_payload  # noqa: E402
from src.web.agent_api.service import AgentApiService  # noqa: E402
from src.web import mcp_server as mcp  # noqa: E402


class PluginApiRouteTests(unittest.TestCase):
    def setUp(self):
        reset_registry_for_tests()

    def tearDown(self):
        reset_registry_for_tests()

    def _client(self):
        service = AgentApiService(host="127.0.0.1", port=8000)
        return TestClient(service.app, base_url="http://127.0.0.1:8000")

    def test_route_gets_the_body_and_path_parameters(self):
        def echo(body=None, widget_id=None):
            return {"ok": True, "echo": body, "widget_id": widget_id}

        get_registry().register_api_route("post", "/api/v1/widgets/echo", echo)
        get_registry().register_api_route("GET", "/api/v1/widgets/{widget_id}", echo)
        client = self._client()

        response = client.post("/api/v1/widgets/echo", json={"a": 1})
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["echo"], {"a": 1})
        self.assertIsNone(payload["widget_id"])
        self.assertIn("elapsed_ms", payload["meta"])

        response = client.get("/api/v1/widgets/w-7")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["widget_id"], "w-7")
        self.assertIsNone(payload["echo"])

    def test_refusal_keeps_its_status_code_and_details(self):
        def refuse(body=None):
            raise ApiRequestRejected(409, "revision_conflict", "stale revision", expected=3)

        get_registry().register_api_route("POST", "/api/v1/widgets/refuse", refuse)
        response = self._client().post("/api/v1/widgets/refuse", json={})
        self.assertEqual(response.status_code, 409)
        error = response.json()["error"]
        self.assertEqual(error["code"], "revision_conflict")
        self.assertEqual(error["message"], "stale revision")
        self.assertEqual(error["expected"], 3)
        self.assertFalse(response.json()["ok"])

    def test_errors_map_to_this_envelope(self):
        def bad_value(body=None):
            raise ValueError("nope")

        def broken(body=None):
            raise RuntimeError("boom")

        get_registry().register_api_route("POST", "/api/v1/widgets/bad", bad_value)
        get_registry().register_api_route("POST", "/api/v1/widgets/broken", broken)
        client = self._client()

        response = client.post("/api/v1/widgets/bad", json={})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["code"], "invalid_request")

        response = client.post("/api/v1/widgets/broken", json={})
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json()["error"]["code"], "failed")

        response = client.post(
            "/api/v1/widgets/bad", content=b"{not json", headers={"Content-Type": "application/json"}
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["code"], "invalid_request")

    def test_timeout_answers_engine_busy(self):
        def slow(body=None):
            time.sleep(0.4)
            return {"ok": True}

        get_registry().register_api_route("POST", "/api/v1/widgets/slow", slow, timeout_sec=0.05)
        response = self._client().post("/api/v1/widgets/slow", json={})
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"]["code"], "engine_busy")
        self.assertIn("0.05 seconds", response.json()["error"]["message"])

    def test_timeout_sets_the_stop_flag_so_work_can_end(self):
        seen = {}

        def render(should_stop=None):
            seen["should_stop"] = callable(should_stop)
            for _ in range(40):
                if should_stop and should_stop():
                    seen["stopped"] = True
                    return {"ok": True}
                time.sleep(0.02)
            return {"ok": True}

        get_registry().register_export_format("mp4", render, timeout_sec=900)
        service = AgentApiService(host="127.0.0.1", port=8000)
        stop = threading.Event()
        with self.assertRaises(Exception) as raised:
            asyncio.run(service.run_local_work(render, timeout=0.05, stop=stop, should_stop=stop.is_set))
        self.assertEqual(raised.exception.status_code, 503)
        self.assertEqual(raised.exception.detail["error"]["code"], "engine_busy")
        self.assertTrue(stop.is_set())
        self.assertEqual(seen, {"should_stop": True, "stopped": True})

    def test_loopback_only_unless_the_plugin_says_otherwise(self):
        get_registry().register_api_route("GET", "/api/v1/widgets/local", lambda **kwargs: {"ok": True})
        get_registry().register_api_route(
            "GET", "/api/v1/widgets/open", lambda **kwargs: {"ok": True}, local_only=False
        )
        service = AgentApiService(host="0.0.0.0", port=8123, access_token="secret-token")
        client = TestClient(service.app, base_url="http://127.0.0.1:8123")
        headers = {"x-videoseek-token": "secret-token"}

        response = client.get("/api/v1/widgets/local", headers=headers)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["error"]["code"], "local_only")

        response = client.get("/api/v1/widgets/open", headers=headers)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["ok"])

    def test_a_cancellable_route_gets_a_stop_flag(self):
        seen = {}

        def render(draft_id, body=None, should_stop=None):
            seen["draft_id"] = draft_id
            seen["should_stop"] = callable(should_stop)
            return {"ok": True}

        get_registry().register_api_route("POST", "/api/v1/drafts/{draft_id}/render", render, cancellable=True)
        response = self._client().post("/api/v1/drafts/d-1/render", json={})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(seen, {"draft_id": "d-1", "should_stop": True})

    def test_export_format_takes_over_its_format_only(self):
        seen = {}

        def render(request, should_stop=None):
            seen["format"] = request.format
            seen["should_stop"] = callable(should_stop)
            return {"ok": True, "rendered": request.format}

        get_registry().register_export_format("mp4", render, timeout_sec=900, aliases=("video", "render"))
        client = self._client()
        item = {"video_path": "a.mp4", "start_sec": 0, "end_sec": 1}

        response = client.post("/api/v1/export/timeline", json={"format": "mp4", "items": [item]})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(seen, {"format": "mp4", "should_stop": True})
        self.assertEqual(response.json()["rendered"], "mp4")

        # An alias reaches the same work.
        response = client.post("/api/v1/export/timeline", json={"format": "video", "items": [item]})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(seen["format"], "video")

        # Formats nobody registered still go to the built-in exporter (and its errors).
        response = client.post("/api/v1/export/timeline", json={"format": "gif", "items": [item]})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["code"], "invalid_request")


class PluginMcpTests(unittest.TestCase):
    def setUp(self):
        reset_registry_for_tests()

    def tearDown(self):
        reset_registry_for_tests()

    def test_tools_list_adds_plugin_tools_and_export_formats(self):
        def handler(arguments, api, *, cancel_token=None):
            return 200, {"ok": True}

        get_registry().register_export_format("mp4", lambda request, should_stop=None: {}, timeout_sec=900, description="renders the cut")
        get_registry().register_mcp_tool({"name": "drafts", "inputSchema": {"type": "object"}}, handler)
        get_registry().register_mcp_instructions("drafts: edit the cut.")
        get_registry().register_mcp_instructions("   ")

        tools = mcp._tools_payload()
        names = [tool["name"] for tool in tools]
        self.assertIn("drafts", names)
        self.assertGreater(names.index("drafts"), names.index("sync_status"))
        export = next(tool for tool in tools if tool["name"] == "export_timeline")
        self.assertEqual(export["inputSchema"]["properties"]["format"]["enum"], ["jianying", "fcpxml", "fcp7_xml", "mp4"])
        self.assertIn("mp4：renders the cut", export["inputSchema"]["properties"]["format"]["description"])
        # The built-in table is not modified in place.
        builtin = next(tool for tool in mcp._TOOLS if tool["name"] == "export_timeline")
        self.assertEqual(builtin["inputSchema"]["properties"]["format"]["enum"], ["jianying", "fcpxml", "fcp7_xml"])
        self.assertEqual(mcp._plugin_instructions(), "\ndrafts: edit the cut.")

    def test_plugin_tool_is_dispatched_with_the_same_call_shape(self):
        calls = []

        def handler(arguments, api, *, cancel_token=None):
            calls.append((dict(arguments), api, cancel_token))
            return 207, {"ok": True, "echo": arguments.get("a")}

        get_registry().register_mcp_tool({"name": "drafts", "inputSchema": {}}, handler)
        api = object()
        status, payload = mcp._invoke_tool("drafts", {"a": 1}, api)
        self.assertEqual((status, payload), (207, {"ok": True, "echo": 1}))
        self.assertEqual(calls, [({"a": 1}, api, None)])
        with self.assertRaises(ValueError):
            mcp._invoke_tool("nope", {}, api)

    def test_export_timeline_forwards_a_plugin_format_with_its_timeout(self):
        class Api:
            def __init__(self):
                self.calls = []

            def request_json(self, method, path, *, body=None, timeout=None, cancel_token=None):
                self.calls.append((method, path, dict(body or {}), timeout))
                return 200, {"ok": True, "format": body["format"]}

        get_registry().register_export_format(
            "mp4", lambda request, should_stop=None: {}, timeout_sec=900, aliases=("video",)
        )
        api = Api()
        items = [{"video_path": "a.mp4", "start_sec": 0, "end_sec": 1}]
        status, _payload = mcp._invoke_tool("export_timeline", {"format": "mp4", "items": items}, api)
        self.assertEqual(status, 200)
        status, _payload = mcp._invoke_tool("export_timeline", {"format": "video", "items": items}, api)
        self.assertEqual(status, 200)
        self.assertEqual([(call[2]["format"], call[3]) for call in api.calls], [("mp4", 920.0), ("video", 920.0)])
        self.assertEqual(api.calls[0][:3], ("POST", "/api/v1/export/timeline", {
            "format": "mp4",
            "project": None,
            "write_path": None,
            "output_dir": None,
            "drafts_dir": None,
            "draft_name": None,
            "items": items,
        }))

        with self.assertRaises(ValueError) as raised:
            mcp._invoke_tool("export_timeline", {"format": "gif", "items": items}, api)
        self.assertIn("mp4", str(raised.exception))

    def test_engine_busy_is_public_for_plugin_tools(self):
        self.assertTrue(mcp.engine_busy(503, {"error": {"code": "engine_busy"}}))
        self.assertFalse(mcp.engine_busy(200, {"error": {"code": "engine_busy"}}))
        self.assertFalse(mcp.engine_busy(503, {}))

    def test_initialize_and_quickstart_carry_plugin_instructions(self):
        get_registry().register_mcp_instructions("drafts: edit the cut.")
        initialized = mcp.handle_message(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
            object(),
        )
        self.assertTrue(initialized["result"]["instructions"].endswith("\ndrafts: edit the cut."))
        quickstart = mcp.handle_message(
            {"jsonrpc": "2.0", "id": 2, "method": "prompts/get", "params": {"name": "videoseek_quickstart"}},
            object(),
        )
        text = quickstart["result"]["messages"][0]["content"]["text"]
        self.assertIn("drafts: edit the cut.", text)
        listed = mcp.handle_message({"jsonrpc": "2.0", "id": 3, "method": "tools/list", "params": {}}, object())
        self.assertEqual([tool["name"] for tool in listed["result"]["tools"]], [tool["name"] for tool in mcp._TOOLS])


class PluginHealthTests(unittest.TestCase):
    def setUp(self):
        reset_registry_for_tests()

    def tearDown(self):
        reset_registry_for_tests()

    def test_health_carries_plugin_capabilities_and_limits(self):
        get_registry().register_health_provider(
            lambda: {
                "capabilities": {"draft_edit": True, "text_search": False},
                "limits": {"draft_schema_version": 22, "max_batch_queries": 1},
            }
        )
        payload = build_health_payload()
        self.assertTrue(payload["capabilities"]["draft_edit"])
        self.assertTrue(payload["capabilities"]["text_search"])  # the built-in key wins
        self.assertEqual(payload["draft_schema_version"], 22)
        self.assertNotEqual(payload["max_batch_queries"], 1)


class PluginStyleTests(unittest.TestCase):
    def setUp(self):
        reset_registry_for_tests()

    def tearDown(self):
        reset_registry_for_tests()

    def test_build_style_appends_plugin_qss_and_resolves_its_tokens(self):
        from ui.widgets.styles import THEME_COLORS_DARK, build_style

        get_registry().register_style(lambda colors: "QLabel#Plugin { color: __ACCENT__; padding: __SPACE_2__; }")
        get_registry().register_style(lambda colors: (_ for _ in ()).throw(RuntimeError("bad style")))
        style = build_style(THEME_COLORS_DARK)
        self.assertIn("QLabel#Plugin", style)
        rule = style.split("QLabel#Plugin", 1)[1][:80]
        # Theme colors and spacing tokens both resolve for plugin rules.
        self.assertIn("color: %s;" % THEME_COLORS_DARK["ACCENT"], rule)
        self.assertIn("padding:", rule)
        self.assertNotIn("__", rule)


class PluginSettingsDrillTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        reset_registry_for_tests()

    def tearDown(self):
        reset_registry_for_tests()

    def test_registered_drill_is_a_row_that_opens_the_plugin_dialog(self):
        from ui.widgets.settings import SettingsPage

        clicks = []
        get_registry().register_settings_drill(
            "plugin_drill_label", "plugin_drill_tip", lambda row: clicks.append(row), lambda: "preset / model"
        )
        page = SettingsPage()
        try:
            self.assertEqual(len(page._plugin_drills), 1)
            spec, row = page._plugin_drills[0]
            self.assertEqual(spec.label_key, "plugin_drill_label")

            page.apply_plugin_drill_texts({"plugin_drill_label": "插件行", "plugin_drill_tip": "点开配置"})
            self.assertEqual(row.label.text(), "插件行")
            self.assertEqual(row.label.toolTip(), "点开配置")

            page.refresh_plugin_drills()
            self.assertEqual(row.value_text(), "preset / model")

            from PySide6.QtCore import Qt
            from PySide6.QtTest import QTest

            row.show()
            QTest.mouseClick(row.header, Qt.MouseButton.LeftButton)
            self.assertEqual(clicks, [row])
        finally:
            page.hide()
            page.deleteLater()

    def test_a_drill_whose_summary_fails_shows_nothing(self):
        from ui.widgets.settings import SettingsPage

        get_registry().register_settings_drill(
            "plugin_drill_label", "plugin_drill_tip", lambda row: None, lambda: (_ for _ in ()).throw(RuntimeError("x"))
        )
        page = SettingsPage()
        try:
            page.refresh_plugin_drills()
            self.assertEqual(page._plugin_drills[0][1].value_text(), "")
        finally:
            page.hide()
            page.deleteLater()

    def test_without_drills_the_page_is_untouched(self):
        from ui.widgets.settings import SettingsPage

        page = SettingsPage()
        try:
            self.assertEqual(page._plugin_drills, [])
            page.apply_plugin_drill_texts({})
            page.refresh_plugin_drills()
        finally:
            page.hide()
            page.deleteLater()


class PluginHiddenPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        reset_registry_for_tests()

    def tearDown(self):
        reset_registry_for_tests()

    def _window(self):
        from PySide6.QtWidgets import QMainWindow, QStackedWidget, QWidget
        from ui.windows.gui_navigation import NavigationGuiMixin

        class Button:
            """Records setVisible: ``None`` means nobody touched it."""

            def __init__(self):
                self.visible = None

            def setVisible(self, visible):
                self.visible = bool(visible)

        class Sidebar:
            def __init__(self):
                self.buttons = {name: Button() for name in ("search", "understanding", "settings")}
                self.current = None

            def nav_button(self, page_id):
                return self.buttons.get(page_id)

            def set_current_page(self, name):
                self.current = name

        class Harness(NavigationGuiMixin, QMainWindow):
            # Page-specific refreshes live in other mixins; the stack is what matters here.
            def _refresh_agent_api_status(self):
                pass

            def refresh_search_telemetry_panel(self):
                pass

            def _deferred_understanding_page_refresh(self):
                pass

        class PreviewController:
            def stop_preview(self):
                pass

        window = Harness()
        window.preview_controller = PreviewController()
        window.pages = QStackedWidget()
        for _ in range(3):
            window.pages.addWidget(QWidget())
        window.sidebar = Sidebar()
        window._nav_page_order = ["search", "understanding", "settings"]
        window._plugin_page_specs = {}
        return window

    def test_hidden_page_loses_its_button_and_redirects_to_search(self):
        window = self._window()
        try:
            get_registry().hide_pages("understanding")
            window.refresh_plugin_nav_visibility()
            self.assertIs(window.sidebar.buttons["understanding"].visible, False)
            self.assertIsNone(window.sidebar.buttons["search"].visible)

            # Sitting on the page when it gets hidden lands on search too.
            window.pages.setCurrentIndex(1)
            window.refresh_plugin_nav_visibility()
            self.assertEqual(window.pages.currentIndex(), 0)

            window.switch_page("understanding")
            self.assertEqual(window.pages.currentIndex(), 0)
            self.assertEqual(window.sidebar.current, "search")

            window.switch_page("settings")
            self.assertEqual(window.pages.currentIndex(), 2)
        finally:
            window.close()

    def test_pages_stay_visible_without_a_plugin(self):
        window = self._window()
        try:
            window.refresh_plugin_nav_visibility()
            self.assertIsNone(window.sidebar.buttons["understanding"].visible)
            window.switch_page("understanding")
            self.assertEqual(window.pages.currentIndex(), 1)
            self.assertEqual(window.sidebar.current, "understanding")
        finally:
            window.close()


if __name__ == "__main__":
    unittest.main()
