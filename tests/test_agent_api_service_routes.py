"""End-to-end route tests for AgentApiService (host/auth middleware + endpoint error mapping)."""

from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from src.web.agent_api._fastapi import _IMPORT_ERROR

if _IMPORT_ERROR is not None:
    raise unittest.SkipTest(f"FastAPI runtime unavailable: {_IMPORT_ERROR}")

from fastapi.testclient import TestClient  # noqa: E402

from src.web.agent_api.errors import IndexNotReadyError, SearchEngineBusyError  # noqa: E402
from src.web.agent_api.service import (  # noqa: E402
    AgentApiService,
    _parse_host_header,
    host_header_allowed,
)


class HostHeaderParsingTests(unittest.TestCase):
    def test_ipv6_bracket_with_port(self):
        self.assertEqual(_parse_host_header("[::1]:8080"), ("::1", 8080))

    def test_bare_ipv6_bracket(self):
        self.assertEqual(_parse_host_header("[2001:db8::1]"), ("2001:db8::1", None))

    def test_unclosed_bracket_rejected(self):
        self.assertEqual(_parse_host_header("[::1"), ("", None))

    def test_name_with_port(self):
        self.assertEqual(_parse_host_header("Example.COM:8000"), ("example.com", 8000))

    def test_bare_name(self):
        self.assertEqual(_parse_host_header("example.com"), ("example.com", None))

    def test_empty(self):
        self.assertEqual(_parse_host_header(""), ("", None))

    def test_loopback_ip_allowed(self):
        self.assertTrue(host_header_allowed("127.0.0.1:8000", "127.0.0.1", 8000))

    def test_localhost_name_allowed(self):
        self.assertTrue(host_header_allowed("localhost:8000", "127.0.0.1", 8000))

    def test_foreign_name_rejected(self):
        self.assertFalse(host_header_allowed("evil.example:8000", "127.0.0.1", 8000))

    def test_port_mismatch_rejected(self):
        self.assertFalse(host_header_allowed("127.0.0.1:9000", "127.0.0.1", 8000))

    def test_wildcard_bind_accepts_ip_literal(self):
        self.assertTrue(host_header_allowed("192.168.1.5:8000", "0.0.0.0", 8000))

    def test_wildcard_bind_rejects_dns_name(self):
        self.assertFalse(host_header_allowed("evil.example:8000", "0.0.0.0", 8000))

    def test_explicit_bind_matches_own_name(self):
        self.assertTrue(host_header_allowed("myserver:8000", "myserver", 8000))

    def test_testserver_allowed_only_in_test_mode(self):
        with patch.dict(os.environ, {"VIDEOSEEK_TEST_MODE": "1"}):
            self.assertTrue(host_header_allowed("testserver", "127.0.0.1", 8000))
        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(host_header_allowed("testserver", "127.0.0.1", 8000))


class AgentApiServiceRouteTests(unittest.TestCase):
    """Route-level tests via FastAPI TestClient; the uvicorn server is never started."""

    def setUp(self):
        self.service = AgentApiService(host="127.0.0.1", port=8000)
        self.client = TestClient(self.service.app, base_url="http://127.0.0.1:8000")

    def test_health_route_returns_payload(self):
        with patch(
            "src.web.agent_api.service.build_health_payload",
            return_value={"ok": True, "index_ready": True},
        ):
            response = self.client.get("/api/v1/health")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["ok"])

    def test_foreign_host_header_rejected_before_routes(self):
        with patch("src.web.agent_api.service.build_health_payload") as health:
            response = self.client.get("/api/v1/health", headers={"Host": "evil.example"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["code"], "invalid_host")
        health.assert_not_called()

    def test_search_success_injects_meta(self):
        with patch(
            "src.web.agent_api.service.execute_agent_search",
            return_value={"ok": True, "hits": []},
        ) as run_search:
            response = self.client.post("/api/v1/search", json={"query": "boy", "top_k": 3})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertTrue(body["ok"])
        self.assertIn("elapsed_ms", body["meta"])
        self.assertIn("search_timeout_sec", body["meta"])
        self.assertEqual(run_search.call_args.args[0].query, "boy")

    def test_search_value_error_maps_to_400(self):
        with patch(
            "src.web.agent_api.service.execute_agent_search",
            side_effect=ValueError("bad scope"),
        ):
            response = self.client.post("/api/v1/search", json={"query": "boy"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["code"], "invalid_request")

    def test_search_index_not_ready_maps_to_409(self):
        with patch(
            "src.web.agent_api.service.execute_agent_search",
            side_effect=IndexNotReadyError("sync first"),
        ):
            response = self.client.post("/api/v1/search", json={"query": "boy"})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"]["code"], "index_not_ready")

    def test_search_engine_busy_maps_to_503(self):
        with patch(
            "src.web.agent_api.service.execute_agent_search",
            side_effect=SearchEngineBusyError("busy"),
        ):
            response = self.client.post("/api/v1/search", json={"query": "boy"})
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"]["code"], "engine_busy")

    def test_search_runtime_error_maps_to_422(self):
        with patch(
            "src.web.agent_api.service.execute_agent_search",
            side_effect=RuntimeError("model missing"),
        ):
            response = self.client.post("/api/v1/search", json={"query": "boy"})
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["error"]["code"], "query_failed")

    def test_search_validation_error_maps_to_400(self):
        response = self.client.post("/api/v1/search", json={"query": "boy", "top_k": "not-a-number"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["code"], "invalid_request")

    def test_search_http_exception_passes_through_with_status_and_code(self):
        """Deliberate 4xx from search internals must not be downgraded to 422."""
        from src.web.agent_api._fastapi import HTTPException

        exc = HTTPException(
            status_code=400,
            detail={
                "api_version": "v1",
                "ok": False,
                "error": {"code": "embedding_space_mismatch", "message": "spaces differ"},
            },
        )
        with patch("src.web.agent_api.service.execute_agent_search", side_effect=exc):
            response = self.client.post(
                "/api/v1/search",
                json={"query_vector": [0.1] * 16, "query": "compose"},
            )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["code"], "embedding_space_mismatch")

    def test_search_embedding_space_mismatch_guard_end_to_end(self):
        """The vector-space guard raises HTTPException inside the real search
        path; the route must deliver it as 400 with the right code."""
        with patch(
            "src.web.agent_api.search.get_active_embedding_spec",
            return_value={"embedding_space": "server_space", "dimension": 768, "metric": "ip"},
        ):
            response = self.client.post(
                "/api/v1/search",
                json={
                    "query": "compose",
                    "query_vector": [0.1] * 16,
                    "embedding_space": "client_space",
                },
            )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["code"], "embedding_space_mismatch")

    def test_search_batch_item_falls_back_when_vector_rejected(self):
        """A batch item whose client-encoded vector is rejected is retried raw,
        not recorded as a failure."""
        from src.web.agent_api import search as search_mod
        from src.web.agent_api._fastapi import HTTPException

        calls = []

        def fake_execute(body):
            calls.append(body)
            if len(calls) == 1:
                raise HTTPException(
                    status_code=400,
                    detail={
                        "api_version": "v1",
                        "ok": False,
                        "error": {"code": "embedding_space_mismatch", "message": "spaces differ"},
                    },
                )
            return {"ok": True, "hits": [], "meta": {}}

        with patch.object(search_mod, "execute_agent_search", side_effect=fake_execute), \
            patch(
                "src.web.agent_api.search._index_snapshot",
                return_value={"index_ready": True, "global_index_state": "fresh"},
            ), \
            patch("src.web.agent_api.search._search_index_ready_for_request", return_value=True):
            response = self.client.post(
                "/api/v1/search/batch",
                json={
                    "queries": [
                        {
                            "query": "海边日落",
                            "query_vector": [0.1] * 16,
                            "embedding_space": "client_space",
                        }
                    ]
                },
            )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["meta"]["succeeded"], 1)
        self.assertEqual(body["meta"]["failed"], 0)
        self.assertTrue(body["results"][0]["ok"])
        self.assertEqual(len(calls), 2)
        self.assertIsNotNone(calls[0].query_vector)
        self.assertIsNone(calls[1].query_vector)
        self.assertIsNone(calls[1].embedding_space)

    def test_videos_key_error_maps_to_404(self):
        with patch(
            "src.web.agent_api.service.list_agent_videos",
            side_effect=KeyError("unknown library"),
        ):
            response = self.client.get("/api/v1/videos", params={"library_path": "D:/missing"})
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["error"]["code"], "invalid_request")

    def test_videos_value_error_maps_to_400(self):
        with patch(
            "src.web.agent_api.service.list_agent_videos",
            side_effect=ValueError("limit out of range"),
        ):
            response = self.client.get("/api/v1/videos", params={"limit": -1})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["code"], "invalid_request")

    def test_add_library_rejection_maps_to_status(self):
        from src.services.agent_index_sync import AgentIndexSyncRejected

        with patch(
            "src.services.agent_index_sync.execute_agent_add_library",
            side_effect=AgentIndexSyncRejected(409, "indexing", "indexing in progress"),
        ):
            response = self.client.post("/api/v1/libraries", json={"library_path": "D:/lib"})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"]["code"], "indexing")

    def test_export_clip_queue_busy_maps_to_503(self):
        with (
            patch(
                "src.web.agent_api.export_ops.resolve_export_clip_output_path",
                return_value="D:/out/a.mp4",
            ),
            patch(
                "src.web.agent_api.service.execute_export_clip",
                side_effect=RuntimeError("export queue is busy"),
            ),
        ):
            response = self.client.post(
                "/api/v1/export/clip",
                json={"video_path": "D:/a.mp4", "start_sec": 1.0, "end_sec": 2.0},
            )
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"]["code"], "engine_busy")

    def test_export_clip_success_injects_meta(self):
        with (
            patch(
                "src.web.agent_api.export_ops.resolve_export_clip_output_path",
                return_value="D:/out/a.mp4",
            ),
            patch(
                "src.web.agent_api.service.execute_export_clip",
                return_value={"ok": True, "output_path": "D:/out/a.mp4"},
            ),
        ):
            response = self.client.post(
                "/api/v1/export/clip",
                json={
                    "video_path": "D:/a.mp4",
                    "start_sec": 1.0,
                    "end_sec": 2.0,
                    "output_dir": "D:/out",
                },
            )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertTrue(body["ok"])
        self.assertIn("elapsed_ms", body["meta"])

    def test_export_clips_batch_success_injects_meta(self):
        with patch(
            "src.web.agent_api.service.execute_batch_export_clips",
            return_value={"ok": True, "results": []},
        ):
            response = self.client.post(
                "/api/v1/export/clips/batch",
                json={
                    "items": [
                        {
                            "video_path": "D:/a.mp4",
                            "start_sec": 1.0,
                            "end_sec": 2.0,
                            "output_path": "D:/out/a_1_2.mp4",
                        }
                    ],
                    "encode_mode": "copy",
                },
            )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertTrue(body["ok"])
        self.assertIn("elapsed_ms", body["meta"])
        self.assertIn("batch_timeout_sec", body["meta"])


class AgentApiAuthMiddlewareTests(unittest.TestCase):
    def setUp(self):
        self.service = AgentApiService(host="0.0.0.0", port=8123, access_token="secret-token")
        self.client = TestClient(self.service.app, base_url="http://127.0.0.1:8123")

    def _health_patch(self):
        return patch(
            "src.web.agent_api.service.build_health_payload",
            return_value={"ok": True},
        )

    def test_missing_token_rejected(self):
        with self._health_patch():
            response = self.client.get("/api/v1/health")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["error"]["code"], "unauthorized")

    def test_wrong_token_rejected(self):
        with self._health_patch():
            response = self.client.get("/api/v1/health", params={"token": "wrong"})
        self.assertEqual(response.status_code, 401)

    def test_query_token_accepted(self):
        with self._health_patch():
            response = self.client.get("/api/v1/health", params={"token": "secret-token"})
        self.assertEqual(response.status_code, 200)

    def test_custom_header_token_accepted(self):
        with self._health_patch():
            response = self.client.get(
                "/api/v1/health",
                headers={"x-videoseek-token": "secret-token"},
            )
        self.assertEqual(response.status_code, 200)

    def test_bearer_token_accepted(self):
        with self._health_patch():
            response = self.client.get(
                "/api/v1/health",
                headers={"Authorization": "Bearer secret-token"},
            )
        self.assertEqual(response.status_code, 200)

    def test_loopback_bind_skips_auth_middleware(self):
        service = AgentApiService(host="127.0.0.1", port=8001)
        self.assertFalse(service.require_auth)
        client = TestClient(service.app, base_url="http://127.0.0.1:8001")
        with patch(
            "src.web.agent_api.service.build_health_payload",
            return_value={"ok": True},
        ):
            response = client.get("/api/v1/health")
        self.assertEqual(response.status_code, 200)


class AgentApiLifecycleTests(unittest.TestCase):
    def test_lan_bind_without_token_generates_one(self):
        service = AgentApiService(host="192.168.1.10", port=8000)
        self.assertTrue(service.require_auth)
        self.assertTrue(service.access_token)

    def test_get_base_url(self):
        service = AgentApiService(host="127.0.0.1", port=8000)
        self.assertEqual(service.get_base_url(), "http://127.0.0.1:8000")

    def test_stop_without_start_is_noop(self):
        service = AgentApiService(host="127.0.0.1", port=8000)
        self.assertFalse(service.is_running())
        service.stop()
        self.assertFalse(service.is_running())


if __name__ == "__main__":
    unittest.main()
