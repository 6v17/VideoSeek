import io
import json
import os
import queue
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

from src.web.mcp_server import (
    AgentApiUnreachable,
    AgentHttpClient,
    RequestCancelled,
    _CancelToken,
    _MSG_API_OFF,
    _MSG_HEALTH,
    _MSG_TIMEOUT,
    _MSG_TIMEOUT_REQ,
    _force_utf8_stdio,
    cursor_mcp_config,
    handle_message,
    recover_local_api,
    serve,
)


class FakeApi(AgentHttpClient):
    def __init__(self):
        super().__init__("http://127.0.0.1:8765")
        self.calls = []
        self.next_status = 200
        self.next_payload = {"ok": True}

    def request_json(
        self, method, path, *, query=None, body=None, timeout=60, recover=True, cancel_token=None
    ):
        self.calls.append(
            {
                "method": method,
                "path": path,
                "query": query,
                "body": body,
                "timeout": timeout,
                "recover": recover,
                "cancel_token": cancel_token,
            }
        )
        return self.next_status, self.next_payload


class _StdioHarness:
    def __init__(self, api):
        self.in_r, self.in_w = os.pipe()
        self.out_r, self.out_w = os.pipe()
        self.stdin = os.fdopen(self.in_r, "r", encoding="utf-8")
        self.stdout = os.fdopen(self.out_w, "w", encoding="utf-8")
        self.responses = queue.Queue()
        self.thread = threading.Thread(target=serve, args=(api, self.stdin, self.stdout), daemon=True)
        self.reader = threading.Thread(target=self._read_loop, daemon=True)

    def _read_loop(self):
        with os.fdopen(self.out_r, "r", encoding="utf-8") as stream:
            for line in stream:
                self.responses.put(json.loads(line))

    def start(self):
        self.reader.start()
        self.thread.start()

    def send(self, payload):
        os.write(self.in_w, (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))

    def next_response(self, timeout=2.0):
        return self.responses.get(timeout=timeout)

    def close(self):
        os.close(self.in_w)
        self.thread.join(timeout=4.0)
        self.stdin.close()
        self.stdout.close()
        self.reader.join(timeout=2.0)


class McpProtocolTests(unittest.TestCase):
    def test_initialize_lists_tools_and_resources(self):
        api = FakeApi()
        init = handle_message({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}, api)
        self.assertEqual(init["result"]["serverInfo"]["name"], "videoseek")
        self.assertIn("tools", init["result"]["capabilities"])
        self.assertIn("resources", init["result"]["capabilities"])
        self.assertIn("prompts", init["result"]["capabilities"])
        self.assertIn("videoseek://status", init["result"]["instructions"])

        tools = handle_message({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, api)
        names = [item["name"] for item in tools["result"]["tools"]]
        self.assertEqual(
            names,
            [
                "list_libraries",
                "sync_library",
                "search",
                "extract_frames",
                "export_clips",
                "export_timeline",
                "sync_status",
            ],
        )

        resources = handle_message({"jsonrpc": "2.0", "id": 3, "method": "resources/list"}, api)
        uris = [item["uri"] for item in resources["result"]["resources"]]
        self.assertEqual(uris, ["videoseek://status", "videoseek://presets"])
        search = next(item for item in tools["result"]["tools"] if item["name"] == "search")
        self.assertIn("不会并成一页", search["description"])
        query_fields = search["inputSchema"]["properties"]["queries"]["items"]["properties"]
        self.assertIn("query", query_fields)

    def test_initialize_negotiates_protocol_version(self):
        api = FakeApi()
        for requested, expected in (
            ("2024-11-05", "2024-11-05"),
            ("2025-06-18", "2025-06-18"),
            ("2025-11-25", "2025-06-18"),
            ("1999-01-01", "2025-06-18"),
        ):
            init = handle_message(
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": requested}},
                api,
            )
            self.assertEqual(init["result"]["protocolVersion"], expected)

    def test_tools_expose_titles_and_annotations(self):
        api = FakeApi()
        tools = handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, api)["result"]["tools"]
        by_name = {item["name"]: item for item in tools}
        for item in tools:
            self.assertTrue(item["title"])
            self.assertIn("readOnlyHint", item["annotations"])
            self.assertIn("destructiveHint", item["annotations"])
            self.assertIs(item["annotations"]["openWorldHint"], False)
        self.assertIs(by_name["search"]["annotations"]["readOnlyHint"], True)
        self.assertIs(by_name["extract_frames"]["annotations"]["readOnlyHint"], True)
        self.assertIs(by_name["sync_library"]["annotations"]["readOnlyHint"], False)
        self.assertIs(by_name["sync_library"]["annotations"]["destructiveHint"], False)
        self.assertIs(by_name["export_timeline"]["annotations"]["destructiveHint"], True)

    def test_quickstart_prompt_lists_and_renders_goal(self):
        api = FakeApi()
        listed = handle_message({"jsonrpc": "2.0", "id": 1, "method": "prompts/list"}, api)
        self.assertEqual([p["name"] for p in listed["result"]["prompts"]], ["videoseek_quickstart"])

        rendered = handle_message(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "prompts/get",
                "params": {"name": "videoseek_quickstart", "arguments": {"goal": "找雨夜镜头"}},
            },
            api,
        )
        message = rendered["result"]["messages"][0]
        self.assertEqual(message["role"], "user")
        self.assertIn("找雨夜镜头", message["content"]["text"])
        self.assertIn("videoseek://status", message["content"]["text"])
        self.assertEqual(api.calls, [])

        unknown = handle_message(
            {"jsonrpc": "2.0", "id": 3, "method": "prompts/get", "params": {"name": "missing"}}, api
        )
        self.assertEqual(unknown["error"]["code"], -32602)

    def test_notification_has_no_response(self):
        stdout = io.StringIO()
        serve(FakeApi(), io.StringIO('{"jsonrpc":"2.0","method":"notifications/initialized"}\n'), stdout)
        self.assertEqual(stdout.getvalue(), "")

    def test_cursor_config_launches_this_module(self):
        config = cursor_mcp_config()
        server = config["mcpServers"]["videoseek"]
        self.assertEqual(server["args"], ["-m", "src.web.mcp_server"])
        self.assertTrue(server["cwd"])
        self.assertEqual(server["env"]["PYTHONUTF8"], "1")
        self.assertEqual(server["env"]["PYTHONIOENCODING"], "utf-8")
        self.assertNotIn("Path", server["env"])
        if sys.platform == "win32":
            self.assertTrue(server["env"]["SystemRoot"])

    def test_packaged_cursor_config_calls_the_exe(self):
        with patch("src.infra.paths.is_standalone_app", return_value=True):
            with patch("src.infra.paths.get_app_install_dir", return_value="D:/VideoSeek"):
                server = cursor_mcp_config()["mcpServers"]["videoseek"]
        self.assertEqual(server["args"], ["--mcp-stdio"])
        self.assertNotIn("-m", server["args"])
        self.assertEqual(server["cwd"], "D:/VideoSeek")
        self.assertTrue(server["command"])
        self.assertEqual(server["env"]["PYTHONIOENCODING"], "utf-8")
        self.assertNotIn("Path", server["env"])

    def test_main_accepts_mcp_server_alias(self):
        import main as app_main

        source = Path(app_main.__file__).read_text(encoding="utf-8")
        self.assertIn('"--mcp-stdio" in sys.argv or "--mcp-server" in sys.argv', source)

    def test_windows_client_env_keeps_system_root_without_a_short_path(self):
        with patch.dict(os.environ, {"SystemRoot": r"D:\Win"}, clear=False):
            env = cursor_mcp_config()["mcpServers"]["videoseek"]["env"]
        if sys.platform == "win32":
            self.assertEqual(env["SystemRoot"], r"D:\Win")
        else:
            self.assertNotIn("SystemRoot", env)
        self.assertNotIn("Path", env)
        self.assertEqual(env["PYTHONUTF8"], "1")

        with patch.dict(os.environ, {"SystemRoot": ""}, clear=False):
            bare = cursor_mcp_config()["mcpServers"]["videoseek"]["env"]
        if sys.platform == "win32":
            self.assertEqual(bare["SystemRoot"], r"C:\Windows")

    def test_tool_list_is_utf8_when_stdout_locale_is_gbk(self):
        raw = io.BytesIO()
        stdout = io.TextIOWrapper(raw, encoding="gbk")
        serve(
            FakeApi(),
            io.StringIO('{"jsonrpc":"2.0","id":1,"method":"tools/list"}\n'),
            stdout,
        )
        parsed = json.loads(raw.getvalue().decode("utf-8"))
        description = parsed["result"]["tools"][0]["description"]
        self.assertIn("列出", description)
        self.assertNotIn("\ufffd", description)

    def test_force_utf8_stdio_reconfigures_pipes(self):
        stream = unittest.mock.Mock()
        with (
            patch.object(sys, "stdin", stream),
            patch.object(sys, "stdout", stream),
            patch.object(sys, "stderr", stream),
        ):
            _force_utf8_stdio()
        self.assertEqual(stream.reconfigure.call_count, 3)
        stream.reconfigure.assert_called_with(encoding="utf-8", newline="\n")

    def test_force_utf8_stdio_ignores_a_fixed_encoding(self):
        stream = unittest.mock.Mock()
        stream.reconfigure.side_effect = OSError("underlying stream is not seekable")
        with (
            patch.object(sys, "stdin", stream),
            patch.object(sys, "stdout", stream),
            patch.object(sys, "stderr", stream),
        ):
            _force_utf8_stdio()


class McpToolRoutingTests(unittest.TestCase):
    def _call(self, api, name, arguments):
        return handle_message(
            {
                "jsonrpc": "2.0",
                "id": 7,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            },
            api,
        )

    def test_search_one_query_posts_single_endpoint(self):
        api = FakeApi()
        api.next_payload = {"ok": True, "hits": []}
        result = self._call(api, "search", {"query": "雨夜", "search_kind": "visual"})
        self.assertNotIn("isError", result["result"])
        call = api.calls[0]
        self.assertEqual(call["method"], "POST")
        self.assertEqual(call["path"], "/api/v1/search")
        self.assertEqual(call["body"]["query"], "雨夜")
        self.assertIsNone(call["body"]["return_thumbs"])

    def test_search_forwards_thumbnail_request(self):
        api = FakeApi()
        api.next_payload = {"ok": True, "hits": []}
        self._call(api, "search", {"query": "雨夜", "return_thumbs": True, "thumb_max_edge": 320})
        body = api.calls[0]["body"]
        self.assertIs(body["return_thumbs"], True)
        self.assertEqual(body["thumb_max_edge"], 320)
        self.assertEqual(api.calls[0]["path"], "/api/v1/search")

    def test_search_queries_posts_batch_endpoint(self):
        api = FakeApi()
        self._call(api, "search", {"queries": [{"query": "a"}, {"query": "b"}]})
        self.assertEqual(api.calls[0]["path"], "/api/v1/search/batch")
        self.assertEqual(len(api.calls[0]["body"]["queries"]), 2)

    def test_list_videos_uses_query_string(self):
        api = FakeApi()
        self._call(
            api,
            "list_libraries",
            {"kind": "videos", "library_path": "D:/Videos", "ready_only": True},
        )
        call = api.calls[0]
        self.assertEqual(call["path"], "/api/v1/videos")
        self.assertEqual(call["query"]["library_path"], "D:/Videos")
        self.assertIs(call["query"]["ready_only"], True)

    def test_sync_add_posts_library_path(self):
        api = FakeApi()
        self._call(api, "sync_library", {"action": "add", "library_path": "D:/Videos"})
        self.assertEqual(api.calls[0]["path"], "/api/v1/libraries")
        self.assertEqual(api.calls[0]["body"], {"library_path": "D:/Videos"})

    def test_one_frame_and_many_frames_use_different_routes(self):
        api = FakeApi()
        self._call(api, "extract_frames", {"items": [{"video_path": "D:/a.mp4", "time_sec": 1.5}]})
        self.assertEqual(api.calls[0]["path"], "/api/v1/frames/extract")
        self._call(
            api,
            "extract_frames",
            {
                "items": [
                    {"video_path": "D:/a.mp4", "time_sec": 1},
                    {"video_path": "D:/a.mp4", "time_sec": 2},
                ]
            },
        )
        self.assertEqual(api.calls[1]["path"], "/api/v1/frames/extract/batch")

    def test_frame_image_is_lifted_out_of_the_text(self):
        api = FakeApi()
        api.next_payload = {
            "ok": True,
            "video_path": "D:/a.mp4",
            "mime": "image/jpeg",
            "image_base64": "abcd",
        }
        result = self._call(api, "extract_frames", {"items": [{"video_path": "D:/a.mp4", "time_sec": 1}]})
        text = result["result"]["content"][0]["text"]
        self.assertIn("[image 1]", text)
        self.assertNotIn("abcd", text)
        self.assertIn("D:/a.mp4", result["result"]["content"][1]["text"])
        self.assertEqual(result["result"]["content"][2]["type"], "image")
        self.assertEqual(result["result"]["content"][2]["data"], "abcd")

    def test_search_thumbs_leave_the_json_as_image_blocks(self):
        api = FakeApi()
        api.next_payload = {
            "ok": True,
            "hits": [
                {"rank": 1, "video_path": "D:/a.mp4", "thumb_base64": "aaaa", "thumb_time_sec": 1.0},
                {"rank": 2, "video_path": "D:/b.mp4", "thumb_base64": "bbbb", "thumb_time_sec": 2.0},
            ],
        }
        result = self._call(api, "search", {"query": "雨夜", "return_thumbs": True})
        text = result["result"]["content"][0]["text"]
        self.assertNotIn("aaaa", text)
        self.assertNotIn("bbbb", text)
        self.assertIn("[image 1]", text)
        self.assertIn("[image 2]", text)
        content = result["result"]["content"]
        images = [item for item in content if item["type"] == "image"]
        captions = [item["text"] for item in content if item["type"] == "text"][1:]
        self.assertEqual([item["data"] for item in images], ["aaaa", "bbbb"])
        self.assertEqual(images[0]["mimeType"], "image/jpeg")
        self.assertIn("rank=1", captions[0])
        self.assertIn("thumb_time_sec=1.0", captions[0])
        self.assertIn("D:/a.mp4", captions[0])
        self.assertIn("rank=2", captions[1])
        self.assertIn("D:/b.mp4", captions[1])

    def test_search_forwards_thumb_mode_strip_and_rejects_unknown(self):
        api = FakeApi()
        self._call(api, "search", {"query": "倒水", "return_thumbs": True, "thumb_mode": "strip"})
        self.assertEqual(api.calls[0]["body"]["thumb_mode"], "strip")
        self._call(
            api,
            "search",
            {"queries": [{"query": "倒水"}], "return_thumbs": True, "thumb_mode": "strip"},
        )
        self.assertEqual(api.calls[1]["body"]["thumb_mode"], "strip")
        bad = self._call(api, "search", {"query": "倒水", "thumb_mode": "grid"})
        self.assertTrue(bad["result"]["isError"])
        self.assertEqual(len(api.calls), 2)

    def test_manifest_and_timeline_use_different_routes(self):
        api = FakeApi()
        items = [{"video_path": "D:/a.mp4", "start_sec": 1, "end_sec": 3}]
        self._call(api, "export_timeline", {"output": "manifest", "items": items})
        self.assertEqual(api.calls[0]["path"], "/api/v1/export/manifest")
        self._call(api, "export_timeline", {"format": "jianying", "items": items})
        self.assertEqual(api.calls[1]["path"], "/api/v1/export/timeline")
        self.assertEqual(api.calls[1]["body"]["format"], "jianying")

    def test_http_error_is_a_tool_error(self):
        api = FakeApi()
        api.next_status = 409
        api.next_payload = {"ok": False, "error": {"code": "index_not_ready", "message": "not ready"}}
        result = self._call(api, "search", {"query": "雨"})
        self.assertTrue(result["result"]["isError"])
        self.assertIn("index_not_ready", result["result"]["content"][0]["text"])

    def test_unreachable_api_is_a_tool_error(self):
        class Down(FakeApi):
            def request_json(self, *args, **kwargs):
                from src.web.mcp_server import AgentApiUnreachable

                raise AgentApiUnreachable("连不上")

        result = self._call(Down(), "search", {"query": "雨"})
        self.assertTrue(result["result"]["isError"])
        self.assertIn("连不上", result["result"]["content"][0]["text"])

    def test_status_resource_keeps_a_short_snapshot(self):
        api = FakeApi()
        api.next_payload = {
            "ok": True,
            "api_version": "1",
            "index_ready": True,
            "dialogue_index_ready": False,
            "model": "qwen3-vl-embedding",
            "provider": "qwen3_vl_embedding_cloud",
            "embedding_space": "qwen3_vl_embedding_cloud_2048",
            "dimension": 2048,
            "capabilities": {"frame_search": True, "chunk_search": False, "export_clip": True},
            "max_batch_queries": 64,
            "max_batch_frame_extract": 16,
            "search_timeout_sec": 90,
            "ffmpeg": {"ffmpeg_path": "C:/ffmpeg/ffmpeg.exe"},
            "indexed_video_paths": ["D:/a.mp4"] * 40,
            "team": {"api_base_url": ""},
        }
        result = handle_message(
            {"jsonrpc": "2.0", "id": 4, "method": "resources/read", "params": {"uri": "videoseek://status"}},
            api,
        )
        self.assertEqual(api.calls[0]["path"], "/api/v1/health")
        body = json.loads(result["result"]["contents"][0]["text"])
        self.assertTrue(body["ready"])
        self.assertEqual(body["model"], "qwen3-vl-embedding")
        self.assertEqual(body["provider"], "qwen3_vl_embedding_cloud")
        self.assertEqual(body["embedding_space"], "qwen3_vl_embedding_cloud_2048")
        self.assertEqual(body["dimension"], 2048)
        self.assertTrue(body["frame_search_ready"])
        self.assertFalse(body["chunk_index_ready"])
        self.assertEqual(body["limits"]["batch_search"], 64)
        self.assertEqual(body["limits"]["frames_per_call"], 16)
        self.assertEqual(body["limits"]["timeout_sec"], 90)
        self.assertEqual(body["api_base_url"], api.base_url)
        self.assertNotIn("ffmpeg", body)
        self.assertNotIn("indexed_video_paths", body)

    def test_subtitle_sync_uses_subtitle_routes_and_visual_stays_put(self):
        api = FakeApi()
        self._call(api, "sync_library", {"action": "sync", "library_kind": "subtitle"})
        self._call(
            api,
            "sync_library",
            {"action": "add", "library_kind": "subtitle", "library_path": "D:/Videos"},
        )
        self._call(api, "sync_library", {"action": "refresh", "library_kind": "subtitle"})
        self._call(
            api,
            "sync_library",
            {"action": "include", "library_kind": "subtitle", "video_paths": ["D:/a.mp4"]},
        )
        self._call(api, "sync_library", {"action": "sync"})
        self.assertEqual(api.calls[0]["path"], "/api/v1/subtitle-libraries/sync")
        self.assertEqual(api.calls[1]["path"], "/api/v1/subtitle-libraries")
        self.assertEqual(api.calls[1]["body"], {"library_path": "D:/Videos"})
        self.assertEqual(api.calls[2]["path"], "/api/v1/subtitle-libraries/refresh")
        self.assertEqual(api.calls[3]["path"], "/api/v1/subtitle-libraries/include")
        self.assertEqual(api.calls[4]["path"], "/api/v1/index/sync")

    def test_sync_timeouts_match_accept_not_full_index(self):
        api = FakeApi()
        self._call(api, "sync_library", {"action": "sync"})
        self._call(api, "sync_library", {"action": "add", "library_path": "D:/Videos"})
        self._call(api, "sync_library", {"action": "refresh"})
        self.assertEqual(api.calls[0]["timeout"], 60)
        self.assertEqual(api.calls[1]["timeout"], 180)
        self.assertEqual(api.calls[2]["timeout"], 180)

    def test_timeline_engine_busy_tells_the_model_not_to_retry_blindly(self):
        api = FakeApi()
        api.next_status = 503
        api.next_payload = {"ok": False, "error": {"code": "engine_busy", "message": "timed out"}}
        items = [{"video_path": "D:/a.mp4", "start_sec": 1, "end_sec": 3}]
        result = self._call(api, "export_timeline", {"format": "jianying", "items": items})
        text = result["result"]["content"][0]["text"]
        self.assertTrue(result["result"]["isError"])
        self.assertIn("180", text)
        self.assertIn("manifest", text)

    def test_bool_query_uses_lowercase_true(self):
        captured = {}

        class _Response:
            status = 200

            def read(self):
                return b'{"ok": true}'

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

        def _urlopen(request, timeout=0):
            captured["url"] = request.full_url
            return _Response()

        with patch("src.web.mcp_server.urllib.request.urlopen", _urlopen):
            AgentHttpClient("http://127.0.0.1:8765").request_json(
                "GET",
                "/api/v1/videos",
                query={"ready_only": True},
            )
        self.assertIn("ready_only=true", captured["url"])

    def test_sync_status_reports_progress(self):
        api = FakeApi()
        api.next_payload = {
            "ok": True,
            "index_ready": True,
            "index_stale": False,
            "video_count": 12,
            "index_sync_in_progress": True,
            "index_sync_progress_current": 3,
            "index_sync_progress_total": 10,
            "index_sync_target_library_path": "D:/Videos",
            "index_sync_active_library_path": "D:/Videos/sub",
        }
        result = self._call(api, "sync_status", {})
        self.assertEqual(api.calls[0]["path"], "/api/v1/health")
        body = json.loads(result["result"]["content"][0]["text"])
        self.assertTrue(body["ready"])
        self.assertEqual(body["video_count"], 12)
        self.assertEqual(
            body["sync"],
            {
                "in_progress": True,
                "current": 3,
                "total": 10,
                "target_library_path": "D:/Videos",
                "active_library_path": "D:/Videos/sub",
            },
        )

    def test_status_resource_includes_sync_progress_and_tag_readiness(self):
        api = FakeApi()
        api.next_payload = {
            "ok": True,
            "index_ready": True,
            "index_stale": True,
            "video_count": 8,
            "tag_index_ready": True,
            "index_sync_in_progress": True,
            "index_sync_progress_current": 2,
            "index_sync_progress_total": 5,
        }
        result = handle_message(
            {"jsonrpc": "2.0", "id": 4, "method": "resources/read", "params": {"uri": "videoseek://status"}},
            api,
        )
        body = json.loads(result["result"]["contents"][0]["text"])
        self.assertTrue(body["index_stale"])
        self.assertTrue(body["tag_index_ready"])
        self.assertEqual(body["sync"]["in_progress"], True)
        self.assertEqual(body["sync"]["current"], 2)
        self.assertEqual(body["sync"]["total"], 5)

    def test_read_timeout_becomes_tool_error_instead_of_crashing(self):
        class _TimeoutResponse:
            status = 200

            def read(self):
                raise TimeoutError("timed out")

            def close(self):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

        client = AgentHttpClient("http://127.0.0.1:8765")
        with patch("src.web.mcp_server.urllib.request.urlopen", return_value=_TimeoutResponse()):
            with self.assertRaises(AgentApiUnreachable) as caught:
                client.request_json("POST", "/api/v1/search", body={"query": "雨"}, recover=False)
        self.assertEqual(str(caught.exception), _MSG_TIMEOUT_REQ)

        class _DownApi(FakeApi):
            def request_json(self, *args, **kwargs):
                return AgentHttpClient.request_json(self, *args, **kwargs)

        with patch("src.web.mcp_server.urllib.request.urlopen", return_value=_TimeoutResponse()):
            result = self._call(_DownApi(), "search", {"query": "雨"})
        self.assertTrue(result["result"]["isError"])
        self.assertIn(_MSG_TIMEOUT_REQ, result["result"]["content"][0]["text"])

    def test_connection_reset_becomes_tool_error(self):
        client = AgentHttpClient("http://127.0.0.1:8765")
        with patch(
            "src.web.mcp_server.urllib.request.urlopen",
            side_effect=ConnectionResetError(10054, "reset"),
        ):
            with self.assertRaises(AgentApiUnreachable) as caught:
                client.request_json("POST", "/api/v1/search", body={"query": "雨"}, recover=False)
        self.assertEqual(str(caught.exception), _MSG_HEALTH)


class McpConcurrencyTests(unittest.TestCase):
    def test_slow_search_does_not_block_ping(self):
        started = threading.Event()
        release = threading.Event()

        class SlowApi(FakeApi):
            def request_json(self, method, path, **kwargs):
                if path == "/api/v1/search":
                    started.set()
                    release.wait(timeout=3.0)
                return 200, {"ok": True, "hits": []}

        harness = _StdioHarness(SlowApi())
        harness.start()
        try:
            harness.send(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": "search", "arguments": {"query": "雨夜"}},
                }
            )
            self.assertTrue(started.wait(timeout=2.0))
            harness.send({"jsonrpc": "2.0", "id": 2, "method": "ping"})
            pong = harness.next_response(timeout=1.0)
            self.assertEqual(pong["id"], 2)
            self.assertEqual(pong["result"], {})
            self.assertTrue(harness.responses.empty())
            release.set()
            search_resp = harness.next_response(timeout=2.0)
            self.assertEqual(search_resp["id"], 1)
        finally:
            release.set()
            harness.close()

    def test_cancel_notification_aborts_http_read_and_suppresses_response(self):
        read_started = threading.Event()
        read_finished = threading.Event()
        closed = threading.Event()
        sock = unittest.mock.Mock()

        class _BlockingResponse:
            status = 200
            fp = type("Fp", (), {"raw": type("Raw", (), {"_sock": sock})()})()

            def read(self):
                read_started.set()
                try:
                    if not closed.wait(timeout=2.0):
                        raise AssertionError("cancel did not close the active response")
                    sock.shutdown.assert_called_with(2)
                    raise ConnectionResetError("aborted")
                finally:
                    read_finished.set()

            def close(self):
                closed.set()

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

        class _CancelApi(AgentHttpClient):
            def __init__(self):
                super().__init__("http://127.0.0.1:8765")

            def request_json(self, method, path, *, cancel_token=None, **kwargs):
                if path == "/api/v1/search":
                    return super().request_json(
                        method, path, cancel_token=cancel_token, recover=False, **kwargs
                    )
                return 200, {"ok": True}

        with patch("src.web.mcp_server.urllib.request.urlopen", return_value=_BlockingResponse()):
            harness = _StdioHarness(_CancelApi())
            harness.start()
            try:
                harness.send(
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "tools/call",
                        "params": {"name": "search", "arguments": {"query": "雨"}},
                    }
                )
                self.assertTrue(read_started.wait(timeout=2.0))
                harness.send(
                    {"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 1}}
                )
                harness.send({"jsonrpc": "2.0", "id": 2, "method": "ping"})
                pong = harness.next_response(timeout=2.0)
                self.assertEqual(pong["id"], 2)
                self.assertTrue(read_finished.wait(timeout=2.0))
                time.sleep(0.05)
                self.assertTrue(harness.responses.empty())
            finally:
                harness.close()

    def test_cancel_token_aborts_attached_response(self):
        sock = unittest.mock.Mock()
        response = unittest.mock.Mock()
        response.fp.raw._sock = sock
        token = _CancelToken()
        token.attach(response)
        token.cancel()
        sock.shutdown.assert_called_once_with(2)
        response.close.assert_called_once()
        with self.assertRaises(RequestCancelled):
            token.attach(unittest.mock.Mock())

    def test_invalid_id_and_unexpected_exception_keep_serve_alive(self):
        class BoomApi(FakeApi):
            def request_json(self, method, path, **kwargs):
                raise RuntimeError("boom")

        harness = _StdioHarness(BoomApi())
        harness.start()
        try:
            harness.send({"jsonrpc": "2.0", "id": [1], "method": "ping"})
            self.assertEqual(harness.next_response()["error"]["code"], -32600)
            harness.send(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {"name": "search", "arguments": {"query": "雨"}},
                }
            )
            self.assertEqual(harness.next_response()["error"]["code"], -32603)
            harness.send({"jsonrpc": "2.0", "id": 3, "method": "ping"})
            self.assertEqual(harness.next_response()["id"], 3)
        finally:
            harness.close()


class InstanceLockTests(unittest.TestCase):
    def test_dead_pid_is_ignored(self):
        from src.app.instance_lock import pid_alive, read_instance_lock

        self.assertTrue(pid_alive(os.getpid()))
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "agent_api.dev.lock")
            with open(path, "w", encoding="utf-8") as handle:
                json.dump({"pid": 424242, "port": 8765, "api_enabled": True}, handle)
            with patch("src.app.instance_lock.instance_lock_path", return_value=path):
                with patch("src.app.instance_lock.pid_alive", return_value=False):
                    self.assertIsNone(read_instance_lock())


class RecoverLocalApiTests(unittest.TestCase):
    def test_running_app_with_api_off_does_not_launch(self):
        client = AgentHttpClient("http://127.0.0.1:9")
        with patch(
            "src.app.instance_lock.read_instance_lock",
            return_value={"pid": 1, "api_enabled": False},
        ):
            with patch("src.web.mcp_server.subprocess.Popen") as popen:
                with patch(
                    "src.web.mcp_server.urllib.request.urlopen",
                    side_effect=urllib.error.URLError("refused"),
                ):
                    with self.assertRaises(AgentApiUnreachable) as caught:
                        client.request_json("GET", "/api/v1/health", timeout=1)
        popen.assert_not_called()
        self.assertIn("本机 Agent API", str(caught.exception))
        self.assertEqual(str(caught.exception), _MSG_API_OFF)

    def test_health_failure_is_not_a_closed_port(self):
        client = AgentHttpClient("http://127.0.0.1:8765")

        class _Response:
            status = 500

            def read(self):
                return b'{"ok": false}'

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

        with patch(
            "src.app.instance_lock.read_instance_lock",
            return_value={"pid": 1, "api_enabled": True},
        ):
            with patch("src.web.mcp_server.urllib.request.urlopen", return_value=_Response()):
                self.assertEqual(recover_local_api(client), _MSG_HEALTH)

    def test_launch_timeout_message(self):
        client = AgentHttpClient("http://127.0.0.1:9")
        with patch("src.app.instance_lock.read_instance_lock", return_value=None):
            with patch("src.web.mcp_server.subprocess.Popen", return_value=unittest.mock.Mock()):
                with patch("src.web.mcp_server._HEALTH_WAIT_SEC", 0):
                    with patch(
                        "src.web.mcp_server.urllib.request.urlopen",
                        side_effect=urllib.error.URLError("refused"),
                    ):
                        self.assertEqual(recover_local_api(client), _MSG_TIMEOUT)

    def test_parallel_callers_launch_once(self):
        calls = []

        def _slow(*_args, **_kwargs):
            calls.append(1)
            time.sleep(0.3)
            return "ready"

        barrier = threading.Barrier(2)
        results = []

        def _worker():
            barrier.wait(timeout=2)
            results.append(recover_local_api(AgentHttpClient("http://127.0.0.1:9")))

        with patch("src.app.instance_lock.read_instance_lock", return_value=None):
            with patch("src.web.mcp_server._launch_and_wait", side_effect=_slow):
                threads = [threading.Thread(target=_worker) for _ in range(2)]
                for thread in threads:
                    thread.start()
                for thread in threads:
                    thread.join(timeout=3)
        self.assertEqual(calls, [1])
        self.assertEqual(results, ["ready", "ready"])


if __name__ == "__main__":
    unittest.main()
