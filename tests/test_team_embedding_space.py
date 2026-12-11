"""Tests for embedding-space guarding and team-search payload passthrough.

Covers the multi-entry audit fixes:
- Server rejects query_vector encoded in an incompatible embedding space.
- Team client sends its active embedding_space alongside query_vector.
- Frame-vector fetch stays inside the search slot (semaphore ordering).
- Frame vectors are JSON-rounded to 6 decimals.
- Team dialogue/tag searches surface the server's matched_by.
"""

from __future__ import annotations

import contextlib
import unittest
from unittest import mock

from src.web.agent_api.schemas import AgentSearchRequest
from src.web.agent_api.search import (
    _json_frame_vector,
    _merge_search_request,
    _resolve_agent_search_inputs,
)
from src.web.agent_api import search as agent_search
from src.web.agent_api._fastapi import HTTPException
from src.services.team_client_search import run_team_client_search, TeamApiError


_ACTIVE_SPEC = {"embedding_space": "clip_onnx_default", "dimension": 512, "metric": "ip"}


def _fake_post(captured, payload_extra=None):
    def _post(url, payload, timeout=120.0, token="", **_kwargs):
        captured["url"] = url
        captured["payload"] = payload
        body = {"ok": True, "hits": []}
        if payload_extra:
            body.update(payload_extra)
        return body

    return _post


class ResolveAgentSearchInputsEmbeddingSpaceTests(unittest.TestCase):
    def test_mismatched_embedding_space_rejected(self):
        body = AgentSearchRequest(
            query="compose",
            query_vector=[0.1] * 16,
            embedding_space="other_model_space",
        )
        with mock.patch.object(agent_search, "get_active_embedding_spec", return_value=dict(_ACTIVE_SPEC)):
            with self.assertRaises(HTTPException) as ctx:
                _resolve_agent_search_inputs(body, config={})
        exc = ctx.exception
        self.assertEqual(exc.status_code, 400)
        self.assertEqual(exc.detail["error"]["code"], "embedding_space_mismatch")
        self.assertIn("other_model_space", exc.detail["error"]["message"])

    def test_matching_embedding_space_accepted(self):
        body = AgentSearchRequest(
            query="compose",
            query_vector=[0.1] * 16,
            embedding_space="clip_onnx_default",
        )
        with mock.patch.object(agent_search, "get_active_embedding_spec", return_value=dict(_ACTIVE_SPEC)):
            resolved = _resolve_agent_search_inputs(body, config={})
        self.assertIsNotNone(resolved["query_vector"])
        self.assertTrue(resolved["is_text"])

    def test_query_vector_without_embedding_space_keeps_working(self):
        # Backward compat: older team clients do not send embedding_space.
        body = AgentSearchRequest(query="compose", query_vector=[0.1] * 16)
        resolved = _resolve_agent_search_inputs(body, config={})
        self.assertIsNotNone(resolved["query_vector"])

    def test_batch_merge_carries_embedding_space(self):
        item = AgentSearchRequest(
            query="compose",
            query_vector=[0.1] * 16,
            embedding_space="clip_onnx_default",
        )
        merged = _merge_search_request(item, AgentSearchRequest(query="x"))
        self.assertEqual(merged.embedding_space, "clip_onnx_default")
        self.assertEqual(list(merged.query_vector), item.query_vector)


class TeamClientPayloadEmbeddingSpaceTests(unittest.TestCase):
    def test_query_vector_sends_embedding_space(self):
        captured = {}
        vector = [0.25] * 512
        with mock.patch(
            "src.services.team_client_search._post_json",
            side_effect=_fake_post(captured),
        ):
            run_team_client_search(
                server_url="http://192.168.1.2:8765",
                query_data="compose",
                is_text=True,
                query_vector=vector,
                embedding_space="clip_onnx_default",
            )
        payload = captured["payload"]
        self.assertIn("query_vector", payload)
        self.assertEqual(payload.get("embedding_space"), "clip_onnx_default")

    def test_query_vector_without_space_omits_key(self):
        captured = {}
        with mock.patch(
            "src.services.team_client_search._post_json",
            side_effect=_fake_post(captured),
        ):
            run_team_client_search(
                server_url="http://192.168.1.2:8765",
                query_data="compose",
                is_text=True,
                query_vector=[0.25] * 512,
            )
        self.assertNotIn("embedding_space", captured["payload"])

    def test_dialogue_search_never_sends_vector_or_space(self):
        captured = {}
        matched_by_out: list = []
        with mock.patch(
            "src.services.team_client_search._post_json",
            side_effect=_fake_post(
                captured,
                payload_extra={"meta": {"dialogue_matched_by": "keyword_fuzzy"}},
            ),
        ):
            run_team_client_search(
                server_url="http://192.168.1.2:8765",
                query_data="台词",
                is_text=True,
                search_kind="dialogue",
                query_vector=[0.25] * 512,
                embedding_space="clip_onnx_default",
                collect_matched_by=matched_by_out,
            )
        payload = captured["payload"]
        self.assertEqual(payload.get("search_kind"), "dialogue")
        self.assertNotIn("query_vector", payload)
        self.assertNotIn("embedding_space", payload)
        self.assertEqual(matched_by_out, ["keyword_fuzzy"])

    def test_collect_matched_by_falls_back_to_empty_string(self):
        matched_by_out: list = []
        with mock.patch(
            "src.services.team_client_search._post_json",
            side_effect=_fake_post({}),
        ):
            run_team_client_search(
                server_url="http://192.168.1.2:8765",
                query_data="台词",
                is_text=True,
                search_kind="tags",
                collect_matched_by=matched_by_out,
            )
        self.assertEqual(matched_by_out, [""])


class TeamClientVectorFallbackTests(unittest.TestCase):
    """When the server rejects the client-encoded vector (incompatible model
    space), the client must retry once with the raw query so the server encodes
    it with its own model.

    Real servers answer with an HTTP 4xx, and _post_json raises TeamApiError on
    non-2xx — the ok:false body shape only exists behind proxies, so the first
    three tests exercise the exception path that actually happens in production.
    """

    def test_space_mismatch_http_error_retries_without_vector_text_query(self):
        calls = []

        def fake_post(url, payload, timeout=120.0, token="", **_kwargs):
            calls.append(dict(payload))
            if len(calls) == 1:
                raise TeamApiError(
                    "query_vector was encoded in embedding space 'a', but this server indexes 'b'",
                    code="embedding_space_mismatch",
                )
            return {"ok": True, "hits": []}

        with mock.patch("src.services.team_client_search._post_json", side_effect=fake_post):
            hits = run_team_client_search(
                server_url="http://192.168.1.2:8765",
                query_data="海边日落",
                is_text=True,
                query_vector=[0.25] * 512,
                embedding_space="other_space",
            )
        self.assertEqual(len(calls), 2)
        self.assertIn("query_vector", calls[0])
        self.assertNotIn("query_vector", calls[1])
        self.assertNotIn("embedding_space", calls[1])
        self.assertEqual(calls[1].get("query_type"), "text")
        self.assertEqual(calls[1].get("query"), "海边日落")
        self.assertEqual(hits, [])

    def test_space_mismatch_http_error_retries_with_raw_image(self):
        calls = []

        def fake_post(url, payload, timeout=120.0, token="", **_kwargs):
            calls.append(dict(payload))
            if len(calls) == 1:
                raise TeamApiError("spaces differ", code="embedding_space_mismatch")
            return {"ok": True, "hits": []}

        with mock.patch("src.services.team_client_search._post_json", side_effect=fake_post), \
            mock.patch(
                "src.services.team_client_search._encode_image_query",
                return_value={"query_type": "image", "image_base64": "xx", "image_mime": "image/png"},
            ) as encode_image:
            run_team_client_search(
                server_url="http://192.168.1.2:8765",
                query_data="D:/refs/a.png",
                is_text=False,
                query_vector=[0.25] * 512,
                embedding_space="other_space",
            )
        self.assertEqual(len(calls), 2)
        self.assertNotIn("query_vector", calls[1])
        encode_image.assert_called_once_with("D:/refs/a.png")
        self.assertEqual(calls[1].get("image_base64"), "xx")

    def test_legacy_server_dimension_mismatch_also_falls_back(self):
        calls = []

        def fake_post(url, payload, timeout=120.0, token="", **_kwargs):
            calls.append(dict(payload))
            if len(calls) == 1:
                raise TeamApiError(
                    "Search index dimension mismatch (query=512, index=768).",
                    code="query_failed",
                )
            return {"ok": True, "hits": []}

        with mock.patch("src.services.team_client_search._post_json", side_effect=fake_post):
            run_team_client_search(
                server_url="http://192.168.1.2:8765",
                query_data="海边日落",
                is_text=True,
                query_vector=[0.25] * 512,
            )
        self.assertEqual(len(calls), 2)
        self.assertNotIn("query_vector", calls[1])

    def test_ok_false_body_shape_also_falls_back(self):
        # Defense for proxies / foreign servers that answer 200 with ok:false.
        calls = []

        def fake_post(url, payload, timeout=120.0, token="", **_kwargs):
            calls.append(dict(payload))
            if len(calls) == 1:
                return {
                    "ok": False,
                    "error": {"code": "embedding_space_mismatch", "message": "spaces differ"},
                }
            return {"ok": True, "hits": []}

        with mock.patch("src.services.team_client_search._post_json", side_effect=fake_post):
            run_team_client_search(
                server_url="http://192.168.1.2:8765",
                query_data="海边日落",
                is_text=True,
                query_vector=[0.25] * 512,
                embedding_space="other_space",
            )
        self.assertEqual(len(calls), 2)
        self.assertNotIn("query_vector", calls[1])

    def test_team_api_error_keeps_server_code(self):
        err = TeamApiError("boom", code="Embedding_Space_Mismatch")
        self.assertEqual(err.code, "embedding_space_mismatch")
        self.assertIsInstance(err, RuntimeError)

    def test_no_vector_sent_no_retry(self):
        calls = []

        def fake_post(url, payload, timeout=120.0, token="", **_kwargs):
            calls.append(dict(payload))
            raise TeamApiError("x", code="embedding_space_mismatch")

        with mock.patch("src.services.team_client_search._post_json", side_effect=fake_post):
            with self.assertRaises(RuntimeError):
                run_team_client_search(
                    server_url="http://192.168.1.2:8765",
                    query_data="海边日落",
                    is_text=True,
                )
        self.assertEqual(len(calls), 1)

    def test_dialogue_search_never_retries(self):
        calls = []

        def fake_post(url, payload, timeout=120.0, token="", **_kwargs):
            calls.append(dict(payload))
            raise TeamApiError("x", code="embedding_space_mismatch")

        with mock.patch("src.services.team_client_search._post_json", side_effect=fake_post):
            with self.assertRaises(RuntimeError):
                run_team_client_search(
                    server_url="http://192.168.1.2:8765",
                    query_data="台词",
                    is_text=True,
                    search_kind="dialogue",
                    collect_matched_by=[],
                )
        self.assertEqual(len(calls), 1)

    def test_successful_first_response_does_not_retry(self):
        calls = []

        def fake_post(url, payload, timeout=120.0, token="", **_kwargs):
            calls.append(dict(payload))
            return {"ok": True, "hits": []}

        with mock.patch("src.services.team_client_search._post_json", side_effect=fake_post):
            run_team_client_search(
                server_url="http://192.168.1.2:8765",
                query_data="海边日落",
                is_text=True,
                query_vector=[0.25] * 512,
                embedding_space="clip_onnx_default",
            )
        self.assertEqual(len(calls), 1)


class FrameVectorFetchSlotOrderingTests(unittest.TestCase):
    """fetch_hit_frame_vectors must stay inside the search slot so it cannot
    pile onto ONNX/Lance work queued behind the semaphore."""

    @mock.patch("src.web.agent_api.search._index_snapshot")
    @mock.patch("src.web.agent_api.search.run_search")
    def test_frame_vector_fetch_happens_inside_search_slot(self, mock_run_search, mock_snapshot):
        from src.domain.search_hit import SearchHit

        events: list[str] = []

        @contextlib.contextmanager
        def recording_slot():
            events.append("slot_enter")
            yield
            events.append("slot_exit")

        def recording_fetch(hits, config):
            events.append("fetch_vectors")
            return {}

        mock_snapshot.return_value = {"index_ready": True, "global_index_state": "fresh"}
        mock_run_search.return_value = [SearchHit(1.0, 1.0, 0.9, "D:/clip.mp4")]
        body = AgentSearchRequest(
            query="compose",
            query_vector=[0.1] * 16,
            include_frame_vectors=True,
        )
        with mock.patch.object(agent_search, "acquire_search_slot", side_effect=recording_slot), \
            mock.patch(
                "src.services.search_result_groups.fetch_hit_frame_vectors",
                side_effect=recording_fetch,
            ):
            payload = agent_search.execute_agent_search(body)
        self.assertTrue(payload["ok"])
        self.assertEqual(events, ["slot_enter", "fetch_vectors", "slot_exit"])


class JsonFrameVectorTests(unittest.TestCase):
    def test_values_rounded_to_six_decimals(self):
        self.assertEqual(_json_frame_vector([0.123456789, 1.0]), [0.123457, 1.0])

    def test_none_and_empty_stay_none(self):
        self.assertIsNone(_json_frame_vector(None))
        self.assertIsNone(_json_frame_vector([]))

    def test_numpy_input_flattened(self):
        np = __import__("numpy")
        out = _json_frame_vector(np.array([[0.123456789, 0.5]], dtype=np.float32))
        self.assertEqual(out, [0.123457, 0.5])


if __name__ == "__main__":
    unittest.main()
