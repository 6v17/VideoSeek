import base64
import os
import tempfile
import unittest
from unittest.mock import patch

import src.storage.config_store as config_store_module
from src.domain.search_hit import SearchHit
from src.services.search_scope import resolve_explicit_scope_library_paths
from src.services.search_request_service import default_agent_image_precision_mode
from src.web.agent_api import (
    AgentBatchSearchRequest,
    AgentSearchRequest,
    AgentSearchScope,
    _agent_timeout_settings,
    _batch_requests_precise_mode,
    _hits_to_payload,
    _resolve_batch_timeout_sec,
    _resolve_search_timeout_sec,
    api_error_payload,
    build_health_payload,
    execute_agent_batch_search,
    execute_agent_search,
    get_agent_search_preset,
    list_agent_search_presets,
    _clamp_top_k,
    _expand_image_folder,
    _filter_hits,
)


class AgentApiHelperTests(unittest.TestCase):
    def test_api_error_payload_shape(self):
        payload = api_error_payload("index_not_ready", "sync first")
        self.assertEqual(payload["api_version"], "1")
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["error"]["code"], "index_not_ready")

    def test_hits_to_payload_stable_fields(self):
        payload = _hits_to_payload(
            [SearchHit(1.0, 2.0, 0.9, "D:/a.mp4"), SearchHit(3.0, 3.0, 0.5, "D:/b.mp4")],
            mode="chunk",
            expand_frame_hits=False,
            pad_before_sec=3.0,
            pad_after_sec=3.0,
        )
        self.assertEqual(payload[0]["rank"], 1)
        self.assertEqual(payload[0]["start_sec"], 1.0)
        self.assertEqual(payload[0]["end_sec"], 2.0)
        self.assertEqual(payload[0]["video_path"], "D:/a.mp4")
        self.assertIn("score", payload[0])
        self.assertNotIn("frame_vector", payload[0])

    def test_hits_to_payload_includes_frame_vectors_when_asked(self):
        payload = _hits_to_payload(
            [SearchHit(1.0, 1.0, 0.9, "D:/a.mp4"), SearchHit(2.0, 2.0, 0.4, "D:/b.mp4")],
            mode="frame",
            expand_frame_hits=False,
            pad_before_sec=0.0,
            pad_after_sec=0.0,
            frame_vectors=[[0.2, 0.3], None],
        )
        self.assertEqual(payload[0]["frame_vector"], [0.2, 0.3])
        self.assertIsNone(payload[1]["frame_vector"])

    @patch("src.web.agent_api.search.resolve_hit_source_path", return_value="D:/resolved/clip.mp4")
    def test_hits_to_payload_fills_empty_video_path(self, _mock_resolve):
        payload = _hits_to_payload(
            [
                SearchHit(
                    12.0,
                    15.0,
                    1.0,
                    "",
                    match_kind="dialogue",
                    video_id="vid1",
                    matched_text="hello",
                )
            ],
            mode="dialogue",
            expand_frame_hits=False,
            pad_before_sec=0.0,
            pad_after_sec=0.0,
        )
        self.assertEqual(payload[0]["video_path"], "D:/resolved/clip.mp4")
        self.assertEqual(payload[0]["video_id"], "vid1")
        self.assertEqual(payload[0]["matched_text"], "hello")

    def test_normalize_agent_search_query_fields_image_path_alias(self):
        from src.web.agent_api.search import _normalize_agent_search_query_fields

        query, query_type = _normalize_agent_search_query_fields(
            AgentSearchRequest(image_path="D:/shot.png")
        )
        self.assertEqual(query, "D:/shot.png")
        self.assertEqual(query_type, "image_path")

    def test_team_play_urls_stay_off_when_the_mode_check_fails(self):
        from src.web.agent_api.search import _resolve_team_play_urls

        body = AgentSearchRequest(query="hello")
        with patch("src.services.team_mode_service.is_team_server_mode", side_effect=RuntimeError("mode")):
            with patch("src.app.logging_utils.note_swallowed") as noted:
                enabled = _resolve_team_play_urls(body, {})
        self.assertFalse(enabled)
        self.assertEqual(noted.call_args.args[1], "src/web/agent_api/search.py:team_play_urls")

    def test_explicit_team_play_urls_skip_the_mode_check(self):
        from src.web.agent_api.search import _resolve_team_play_urls

        body = AgentSearchRequest(query="hello", team_play_urls=True)
        with patch("src.services.team_mode_service.is_team_server_mode", side_effect=AssertionError("unchecked")):
            self.assertTrue(_resolve_team_play_urls(body, {}))

    def test_resolve_export_clip_output_path_from_dir(self):
        from src.web.agent_api.export_ops import resolve_export_clip_output_path

        with tempfile.TemporaryDirectory() as tmp:
            with patch("src.web.agent_api.export_ops.output_path_allowed", return_value=True):
                out = resolve_export_clip_output_path(
                    output_dir=tmp,
                    video_path="D:/lib/ep01.mp4",
                    start_sec=12.5,
                    end_sec=20.0,
                )
            self.assertTrue(out.startswith(tmp))
            self.assertTrue(out.endswith("ep01_12s_20s.mp4"))

    def test_filter_hits_min_score(self):
        hits = [
            SearchHit(0.0, 1.0, 0.2, "a.mp4"),
            SearchHit(1.0, 2.0, 0.8, "b.mp4"),
        ]
        filtered = _filter_hits(hits, 0.5)
        self.assertEqual(len(filtered), 1)
        self.assertEqual(filtered[0].video_path, "b.mp4")

    def test_clamp_top_k(self):
        from src.storage.config_store import SEARCH_TOP_K_MAX

        with patch("src.web.agent_api.search.get_search_top_k", return_value=20):
            self.assertEqual(_clamp_top_k(None), 20)
            self.assertEqual(_clamp_top_k(3), 3)
            self.assertEqual(_clamp_top_k(999), 999)
            self.assertEqual(_clamp_top_k(10**9), SEARCH_TOP_K_MAX)
            self.assertEqual(_clamp_top_k("bad"), 20)

    @patch.object(config_store_module, "get_search_scope_video_paths", return_value=[])
    @patch.object(config_store_module, "get_search_scope_library_paths", return_value=["D:/saved_lib"])
    @patch.object(config_store_module, "get_search_scope_mode", return_value="selected")
    def test_resolve_scope_library_paths_use_saved_scope(self, _mock_mode, _mock_paths, _mock_videos):
        scope = AgentSearchScope(use_saved_scope=True)
        resolved = resolve_explicit_scope_library_paths(scope)
        self.assertEqual(resolved, ["D:/saved_lib"])

    def test_resolve_scope_library_paths_explicit_wins(self):
        scope = AgentSearchScope(
            library_paths=["D:/explicit"],
            use_saved_scope=True,
        )
        resolved = resolve_explicit_scope_library_paths(scope)
        self.assertEqual(resolved, ["D:/explicit"])

    @patch("src.web.agent_api.health.load_config")
    def test_agent_timeout_settings_from_config(self, mock_load_config):
        mock_load_config.return_value = {
            "agent_api_search_timeout_fast_sec": 75,
            "agent_api_search_timeout_precise_sec": 240,
            "agent_api_batch_timeout_sec": 900,
        }
        timeouts = _agent_timeout_settings()
        self.assertEqual(timeouts["search_timeout_fast_sec"], 75.0)
        self.assertEqual(timeouts["search_timeout_precise_sec"], 240.0)
        self.assertEqual(timeouts["batch_timeout_sec"], 900.0)

    @patch("src.services.search_request_service.load_config")
    def test_default_image_precision_mode(self, mock_load_config):
        mock_load_config.return_value = {"agent_api_default_image_precision": "precise"}
        self.assertEqual(default_agent_image_precision_mode(), "precise")

    @patch("src.web.agent_api.search.load_config")
    @patch("src.web.agent_api.search.os.path.isfile", return_value=True)
    def test_resolve_search_timeout_precise(self, _mock_isfile, mock_load_config):
        mock_load_config.return_value = {
            "agent_api_search_timeout_fast_sec": 90,
            "agent_api_search_timeout_precise_sec": 200,
        }
        body = AgentSearchRequest(
            query="D:/ref.png",
            query_type="image_path",
            search_precision_mode="precise",
        )
        self.assertEqual(_resolve_search_timeout_sec(body), 200.0)

    @patch("src.web.agent_api.search.load_config")
    @patch("src.web.agent_api.search.os.path.isfile", return_value=True)
    def test_preview_anchor_uses_precise_timeout(self, _mock_isfile, mock_load_config):
        mock_load_config.return_value = {
            "agent_api_search_timeout_fast_sec": 90,
            "agent_api_search_timeout_precise_sec": 200,
        }
        body = AgentSearchRequest(
            query="D:/ref.png",
            query_type="image_path",
            search_precision_mode="fast",
            preview_anchor_sec=12.5,
        )
        self.assertEqual(_resolve_search_timeout_sec(body), 200.0)

    @patch("src.web.agent_api.search.load_config")
    def test_base64_timeout_does_not_write_a_temp_file(self, mock_load_config):
        mock_load_config.return_value = {
            "agent_api_search_timeout_fast_sec": 90,
            "agent_api_search_timeout_precise_sec": 200,
            "agent_api_default_image_precision": "precise",
        }
        body = AgentSearchRequest(
            image_base64=base64.b64encode(b"png").decode("ascii"),
            image_mime="image/png",
            search_precision_mode="precise",
        )
        with patch("tempfile.mkstemp", wraps=tempfile.mkstemp) as mkstemp:
            timeout = _resolve_search_timeout_sec(body)
        self.assertEqual(timeout, 200.0)
        self.assertFalse(any(call.kwargs.get("prefix") == "team_query_" for call in mkstemp.call_args_list))

    def test_base64_image_is_written_once_and_removed(self):
        from src.web.agent_api.search import (
            _discard_materialized_agent_image,
            _normalize_agent_search_query_fields,
        )

        body = AgentSearchRequest(image_base64=base64.b64encode(b"png").decode("ascii"), image_mime="image/png")
        with tempfile.TemporaryDirectory() as cache_dir:
            with patch("src.app.config.get_data_storage_paths", return_value={"mobile_upload_dir": cache_dir}):
                first, kind = _normalize_agent_search_query_fields(body)
                second, _kind = _normalize_agent_search_query_fields(body)
            self.assertEqual(kind, "image_path")
            self.assertEqual(first, second)
            self.assertTrue(os.path.isfile(first))
            _discard_materialized_agent_image(body)
            self.assertFalse(os.path.isfile(first))

    @patch("src.web.agent_api.search.load_config")
    def test_resolve_batch_timeout_scales_with_query_count(self, mock_load_config):
        mock_load_config.return_value = {
            "agent_api_search_timeout_fast_sec": 90,
            "agent_api_search_timeout_precise_sec": 180,
            "agent_api_batch_timeout_sec": 1200,
        }
        body = AgentBatchSearchRequest(
            queries=[
                AgentSearchRequest(query="a", query_type="text"),
                AgentSearchRequest(query="b", query_type="text"),
            ],
        )
        timeout = _resolve_batch_timeout_sec(body)
        self.assertGreaterEqual(timeout, 1200.0)
        self.assertFalse(_batch_requests_precise_mode(body))

    @patch("src.web.agent_api.search.load_config")
    @patch("src.web.agent_api.search.os.path.isfile", return_value=True)
    def test_batch_precise_mode_detected(self, _mock_isfile, mock_load_config):
        mock_load_config.return_value = {
            "agent_api_search_timeout_fast_sec": 90,
            "agent_api_search_timeout_precise_sec": 180,
            "agent_api_batch_timeout_sec": 1200,
        }
        body = AgentBatchSearchRequest(
            queries=[
                AgentSearchRequest(
                    query="D:/ref.png",
                    query_type="image_path",
                    search_precision_mode="precise",
                ),
            ],
        )
        self.assertTrue(_batch_requests_precise_mode(body))
        timeout = _resolve_batch_timeout_sec(body)
        self.assertGreaterEqual(timeout, 180.0)

    @patch("src.web.agent_api.search.load_config")
    def test_batch_preview_anchor_uses_precise_timeout(self, mock_load_config):
        mock_load_config.return_value = {
            "agent_api_search_timeout_fast_sec": 90,
            "agent_api_search_timeout_precise_sec": 180,
            "agent_api_batch_timeout_sec": 1200,
        }
        body = AgentBatchSearchRequest(
            queries=[
                AgentSearchRequest(query="still", preview_anchor_sec=4.0),
            ],
        )
        self.assertTrue(_batch_requests_precise_mode(body))
        timeout = _resolve_batch_timeout_sec(body)
        self.assertGreaterEqual(timeout, 180.0)

    def test_batch_merge_keeps_item_image_and_explicit_padding(self):
        from src.web.agent_api.search import _merge_search_request

        item = AgentSearchRequest(
            query_type="image_path",
            image_base64="abc",
            query_vector=[0.1, 0.2],
            expand_frame_hits=False,
            pad_before_sec=1.0,
        )
        batch = AgentBatchSearchRequest(
            expand_frame_hits=True,
            pad_before_sec=3.0,
            pad_after_sec=3.0,
        )
        merged = _merge_search_request(item, batch)
        self.assertEqual(merged.image_base64, "abc")
        self.assertEqual(list(merged.query_vector), [0.1, 0.2])
        self.assertFalse(merged.expand_frame_hits)
        self.assertEqual(merged.pad_before_sec, 1.0)
        self.assertEqual(merged.pad_after_sec, 3.0)

    def test_batch_line_inherits_page_size_and_thumbs(self):
        from src.web.agent_api.search import _merge_search_request

        merged = _merge_search_request(
            AgentSearchRequest(query="他们说那是被神抛弃的孩子"),
            AgentBatchSearchRequest(top_k=2, return_thumbs=True, thumb_limit=2, thumb_max_edge=160),
        )
        self.assertEqual(merged.query, "他们说那是被神抛弃的孩子")
        self.assertEqual(merged.top_k, 2)
        self.assertIs(merged.return_thumbs, True)
        self.assertEqual(merged.thumb_limit, 2)
        self.assertEqual(merged.thumb_max_edge, 160)

    @patch("src.web.agent_api.health._index_snapshot")
    def test_build_health_payload_includes_timeout_fields(self, mock_snapshot):
        mock_snapshot.return_value = {
            "index_ready": True,
            "index_stale": False,
            "global_index_state": "fresh",
            "vector_count": 10,
            "indexed_video_paths": 1,
            "frame_vector_count": 10,
            "chunk_vector_count": 0,
            "search_index_schema_version": 1,
            "library_indexes_upgrade_needed": False,
            "library_index_count": 0,
            "library_indexes_ready": 0,
            "library_indexes_stale": 0,
        }
        payload = build_health_payload()
        self.assertEqual(payload["search_timeout_sec"], 90)
        self.assertEqual(payload["search_timeout_precise_sec"], 180)
        self.assertEqual(payload["agent_api_default_image_precision"], "fast")
        self.assertEqual(payload["batch_timeout_sec"], 1200)


class AgentStarterApiTests(unittest.TestCase):
    @patch("src.web.agent_api.health._index_snapshot")
    def test_build_agent_starter_payload(self, mock_snapshot):
        mock_snapshot.return_value = {
            "index_ready": True,
            "index_stale": False,
            "global_index_state": "fresh",
            "vector_count": 10,
            "indexed_video_paths": 1,
            "frame_vector_count": 10,
            "chunk_vector_count": 0,
            "search_index_schema_version": 1,
            "library_indexes_upgrade_needed": False,
            "library_index_count": 0,
            "library_indexes_ready": 0,
            "library_indexes_stale": 0,
        }
        from src.services.agent_starter_service import build_agent_starter_payload

        health = build_health_payload()
        payload = build_agent_starter_payload("http://127.0.0.1:8765", health, locale="zh")
        self.assertTrue(payload["ok"])
        self.assertIn("starter_text", payload)
        self.assertIn("/api/v1/libraries", payload["starter_text"])
        self.assertIn("search_presets", payload["starter_text"])
        self.assertIn("/api/v1/agent-doc", payload["starter_text"])
        self.assertLess(payload["meta"]["line_count"], 145)


class AgentDocApiTests(unittest.TestCase):
    def _sample_doc_payload(self):
        return {
            "api_version": "1",
            "ok": True,
            "content": "# Agent doc\n",
            "full_doc_rel": "docs/for-agents.md",
            "full_doc_path": "D:/Release/main.dist/docs/for-agents.md",
            "meta": {"line_count": 2, "byte_size": 12, "doc_on_disk": True},
        }

    @patch("src.web.agent_api.service.build_agent_doc_payload")
    def test_agent_doc_json(self, mock_build):
        mock_build.return_value = self._sample_doc_payload()
        from fastapi.testclient import TestClient
        from src.web.agent_api import AgentApiService

        client = TestClient(AgentApiService(host="127.0.0.1", port=8765).app)
        response = client.get("/api/v1/agent-doc")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["ok"])
        self.assertIn("# Agent doc", payload["content"])

    @patch("src.web.agent_api.service.build_agent_doc_payload")
    def test_agent_doc_text(self, mock_build):
        mock_build.return_value = self._sample_doc_payload()
        from fastapi.testclient import TestClient
        from src.web.agent_api import AgentApiService

        client = TestClient(AgentApiService(host="127.0.0.1", port=8765).app)
        response = client.get("/api/v1/agent-doc", params={"format": "text"})
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/markdown", response.headers.get("content-type", ""))
        self.assertIn("# Agent doc", response.text)
        self.assertIn(
            "D:/Release/main.dist/docs/for-agents.md",
            response.headers.get("X-VideoSeek-Doc-Path", ""),
        )

    @patch("src.web.agent_api.service.build_agent_doc_payload")
    def test_agent_doc_not_found(self, mock_build):
        mock_build.side_effect = FileNotFoundError("docs/for-agents.md")
        from fastapi.testclient import TestClient
        from src.web.agent_api import AgentApiService

        client = TestClient(AgentApiService(host="127.0.0.1", port=8765).app)
        response = client.get("/api/v1/agent-doc")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["error"]["code"], "doc_not_found")


class AgentApiSearchTests(unittest.TestCase):
    @patch("src.web.agent_api.search._index_snapshot")
    @patch("src.web.agent_api.search.run_search")
    def test_execute_agent_search_text_frame(self, mock_run_search, mock_snapshot):
        mock_snapshot.return_value = {
            "index_ready": True,
            "global_index_state": "fresh",
        }
        mock_run_search.return_value = [SearchHit(10.0, 10.0, 0.7, "D:/clip.mp4")]
        body = AgentSearchRequest(
            query="足球进球",
            query_type="text",
            top_k=5,
            mode="frame",
            client_request_id="beat-01",
        )
        payload = execute_agent_search(body)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["query"], "足球进球")
        self.assertEqual(payload["mode"], "frame")
        self.assertEqual(payload["client_request_id"], "beat-01")
        self.assertEqual(len(payload["hits"]), 1)
        self.assertEqual(payload["meta"]["score_spread"]["compared_rank"], 1)
        self.assertAlmostEqual(payload["meta"]["score_spread"]["gap"], 0.0)
        self.assertNotIn("duplicate_of_rank", payload["hits"][0])
        self.assertNotIn("frame_vector", payload["hits"][0])
        self.assertNotIn("thumb_base64", payload["hits"][0])
        self.assertNotIn("thumbs_attached", payload["meta"])
        mock_run_search.assert_called_once()

    @patch("src.web.agent_api.search._get_video_duration_cached", return_value=None)
    @patch("src.services.search_result_groups.fetch_hit_frame_vectors")
    @patch("src.web.agent_api.search._index_snapshot")
    @patch("src.web.agent_api.search.run_search")
    def test_search_reports_score_gap_and_repeated_shots(
        self, mock_run_search, mock_snapshot, mock_vectors, _duration
    ):
        import numpy as np

        mock_snapshot.return_value = {
            "index_ready": True,
            "global_index_state": "fresh",
        }
        mock_run_search.return_value = [
            SearchHit(1.0, 1.0, 0.50, "D:/ep1.mp4", video_id="aaa"),
            SearchHit(2.0, 2.0, 0.49, "D:/ep2.mp4", video_id="bbb"),
            SearchHit(3.0, 3.0, 0.20, "D:/other.mp4", video_id="ccc"),
            SearchHit(4.0, 4.0, 0.19, "D:/d.mp4", video_id="ddd"),
            SearchHit(5.0, 5.0, 0.18, "D:/e.mp4", video_id="eee"),
        ]
        mock_vectors.return_value = [
            np.array([1.0, 0.0], dtype=np.float32),
            np.array([1.0, 0.0], dtype=np.float32),
            np.array([0.0, 1.0], dtype=np.float32),
            np.array([0.0, 1.0], dtype=np.float32),
            np.array([0.0, 1.0], dtype=np.float32),
        ]
        payload = execute_agent_search(AgentSearchRequest(query="ending", top_k=5, mode="frame"))
        self.assertEqual(payload["meta"]["input"], 5)
        self.assertEqual(payload["meta"]["kept"], 2)
        self.assertEqual(payload["meta"]["dropped"], 3)
        self.assertTrue(payload["meta"]["dedupe"])
        self.assertEqual(len(payload["hits"]), 2)
        self.assertEqual(payload["hits"][0]["same_shot_count"], 2)
        self.assertEqual(payload["hits"][1]["same_shot_count"], 3)
        self.assertNotIn("duplicate_of_rank", payload["hits"][0])
        self.assertNotIn("frame_vector", payload["hits"][0])
        # Flatness is judged on the raw page, not the collapsed one.
        spread = payload["meta"]["score_spread"]
        self.assertEqual(spread["compared_rank"], 5)
        self.assertAlmostEqual(spread["top1"], 0.50)
        self.assertAlmostEqual(spread["gap"], 0.32)

        raw = execute_agent_search(
            AgentSearchRequest(query="ending", top_k=5, mode="frame", dedupe=False)
        )
        self.assertEqual(len(raw["hits"]), 5)
        self.assertEqual(raw["meta"]["dropped"], 0)
        self.assertFalse(raw["meta"]["dedupe"])
        self.assertEqual(raw["hits"][1]["duplicate_of_rank"], 1)
        self.assertEqual(raw["hits"][1]["duplicate_of"], "aaa")
        self.assertEqual(raw["hits"][4]["duplicate_of_rank"], 3)

    def test_chunk_ranges_are_labeled_chunk(self):
        from src.services.search_chunk_pipeline import _chunk_hit_from_range
        from src.services.search_frame_query import _search_lance_chunk_results

        aggregated = _chunk_hit_from_range(SearchHit(1.2, 1.2, 0.4, "D:/a.mp4"), 1.0, 2.0)
        self.assertEqual(aggregated.match_kind, "chunk")
        self.assertAlmostEqual(aggregated.end_sec - aggregated.start_sec, 1.0)

        class _Row:
            start = 1.0
            end = 2.0
            score = 0.3
            video_path = "D:/a.mp4"
            video_id = "abc"

        class _Index:
            def search_rows(self, _vector, _top_k):
                return [_Row()]

        labeled = _search_lance_chunk_results(_Index(), None, 1)
        self.assertEqual(labeled[0].match_kind, "chunk")

    def test_omitted_search_mode_is_chunk(self):
        from src.web.agent_api.health import _normalize_mode

        self.assertEqual(_normalize_mode(None), "chunk")
        self.assertEqual(_normalize_mode(""), "chunk")
        self.assertEqual(_normalize_mode("frame"), "frame")

    def test_search_thumb_edge_stays_small(self):
        from src.web.agent_api.frames import clamp_search_thumb_edge, clamp_search_thumb_limit

        self.assertEqual(clamp_search_thumb_edge(None), 320)
        self.assertEqual(clamp_search_thumb_edge(160), 160)
        self.assertEqual(clamp_search_thumb_edge(900), 640)
        self.assertEqual(clamp_search_thumb_edge(10), 64)
        self.assertEqual(clamp_search_thumb_limit(None), 4)
        self.assertEqual(clamp_search_thumb_limit(16), 16)
        self.assertEqual(clamp_search_thumb_limit(40), 16)
        with self.assertRaises(ValueError):
            clamp_search_thumb_edge("no")

    @patch("src.media.thumbnail.get_single_thumbnail")
    def test_encode_search_thumb_shrinks_the_frame(self, mock_grab):
        import numpy as np

        from src.web.agent_api.frames import encode_search_thumb

        mock_grab.return_value = np.zeros((720, 1280, 3), dtype=np.uint8)
        encoded = encode_search_thumb("D:/a.mp4", 4.25, 320)
        mock_grab.assert_called_once_with("D:/a.mp4", 4.25)
        self.assertEqual(encoded["thumb_width"], 320)
        self.assertEqual(encoded["thumb_height"], 180)
        self.assertEqual(encoded["thumb_time_sec"], 4.25)
        self.assertTrue(encoded["thumb_base64"])

    def test_search_thumb_mode_and_strip_sample_times(self):
        from src.web.agent_api.frames import normalize_search_thumb_mode, strip_sample_times

        self.assertEqual(normalize_search_thumb_mode(None), "single")
        self.assertEqual(normalize_search_thumb_mode(" STRIP "), "strip")
        with self.assertRaises(ValueError):
            normalize_search_thumb_mode("grid")

        self.assertEqual(
            strip_sample_times(10.0, 16.0, 13.0),
            [("start", 10.05), ("peak", 13.0), ("end", 15.95)],
        )
        self.assertEqual(
            strip_sample_times(10.0, 16.0, 10.1),
            [("peak", 10.1), ("end", 15.95)],
        )
        self.assertEqual(
            strip_sample_times(10.0, 16.0, 15.9),
            [("start", 10.05), ("peak", 15.9)],
        )
        self.assertEqual(strip_sample_times(10.0, 10.2, 10.1), [("peak", 10.1)])
        self.assertEqual(
            strip_sample_times(0.0, 6.0, 3.0, duration_sec=6.0),
            [("start", 0.05), ("peak", 3.0), ("end", 5.75)],
        )

    @patch("src.media.thumbnail.get_single_thumbnail")
    @patch("src.media.thumbnail.read_captured_frame")
    @patch("cv2.VideoCapture")
    def test_encode_search_thumb_strip_composes_three_panels(
        self, mock_capture_cls, mock_read, mock_grab
    ):
        import base64

        import cv2
        import numpy as np

        from src.web.agent_api.frames import encode_search_thumb_strip

        capture = mock_capture_cls.return_value
        capture.isOpened.return_value = True
        colors = [
            np.full((720, 1280, 3), (0, 0, 255), dtype=np.uint8),
            np.full((720, 1280, 3), (0, 255, 0), dtype=np.uint8),
            np.full((720, 1280, 3), (255, 0, 0), dtype=np.uint8),
        ]
        mock_read.side_effect = [(frame, 0.0) for frame in colors]
        encoded = encode_search_thumb_strip(
            "D:/a.mp4", [("start", 10.0), ("peak", 13.0), ("end", 16.0)], 320
        )
        capture.release.assert_called_once()
        mock_grab.assert_not_called()
        self.assertEqual(encoded["thumb_width"], 960)
        self.assertEqual(encoded["thumb_height"], 208)
        self.assertEqual(encoded["thumb_time_sec"], 13.0)
        self.assertEqual(encoded["thumb_times_sec"], [10.0, 13.0, 16.0])
        image = cv2.imdecode(np.frombuffer(base64.b64decode(encoded["thumb_base64"]), np.uint8), cv2.IMREAD_COLOR)
        for x, expected_bgr in ((160, (0, 0, 255)), (480, (0, 255, 0)), (800, (255, 0, 0))):
            pixel = image[118, x].tolist()
            for actual, expected in zip(pixel, expected_bgr):
                self.assertAlmostEqual(actual, expected, delta=20)

    @patch("src.web.agent_api.search._get_video_duration_cached", return_value=None)
    @patch("src.services.search_result_groups.fetch_hit_frame_vectors", return_value=[None, None])
    @patch("src.web.agent_api.frames.encode_search_thumb")
    @patch("src.web.agent_api.frames.encode_search_thumb_strip")
    @patch("src.web.agent_api.search._index_snapshot")
    @patch("src.web.agent_api.search.run_search")
    def test_return_thumbs_strip_uses_chunk_window_and_point_fallback(
        self, mock_run_search, mock_snapshot, mock_strip, mock_single, _vectors, _duration
    ):
        mock_snapshot.return_value = {"index_ready": True, "global_index_state": "fresh"}
        mock_run_search.return_value = [
            SearchHit(1.0, 6.0, 0.60, "D:/ep1.mp4", match_kind="chunk", video_id="aaa", peak_sec=3.0),
            SearchHit(8.0, 8.0, 0.30, "D:/ep2.mp4", match_kind="frame", video_id="bbb"),
        ]
        mock_strip.return_value = {"thumb_base64": "strip", "thumb_width": 960, "thumb_height": 208}
        mock_single.return_value = {"thumb_base64": "single", "thumb_width": 320, "thumb_height": 180}
        payload = execute_agent_search(
            AgentSearchRequest(
                query="pour", top_k=2, mode="chunk", return_thumbs=True, thumb_mode="strip"
            )
        )
        self.assertEqual(payload["meta"]["thumb_mode"], "strip")
        self.assertEqual(payload["meta"]["thumbs_attached"], 2)
        self.assertEqual(mock_strip.call_count, 1)
        path, times, edge = mock_strip.call_args.args
        self.assertEqual(path, "D:/ep1.mp4")
        self.assertEqual(edge, 320)
        self.assertEqual([label for label, _t in times], ["start", "peak", "end"])
        self.assertEqual([t for _label, t in times], [1.05, 3.0, 5.95])
        mock_single.assert_called_once_with("D:/ep2.mp4", 8.0, 320)

        from src.web.agent_api.search import _merge_search_request

        merged = _merge_search_request(
            AgentSearchRequest(query="pour"),
            AgentBatchSearchRequest(return_thumbs=True, thumb_mode="strip"),
        )
        self.assertEqual(merged.thumb_mode, "strip")


    @patch("src.web.agent_api.search._get_video_duration_cached", return_value=None)
    @patch("src.services.search_result_groups.fetch_hit_frame_vectors")
    @patch("src.web.agent_api.frames.encode_search_thumb")
    @patch("src.web.agent_api.search._index_snapshot")
    @patch("src.web.agent_api.search.run_search")
    def test_return_thumbs_uses_the_scoring_frame_and_skips_repeats(
        self, mock_run_search, mock_snapshot, mock_encode, mock_vectors, _duration
    ):
        import numpy as np

        mock_snapshot.return_value = {"index_ready": True, "global_index_state": "fresh"}
        mock_run_search.return_value = [
            SearchHit(1.0, 6.0, 0.50, "D:/ep1.mp4", match_kind="chunk", video_id="aaa", peak_sec=4.0),
            SearchHit(2.0, 7.0, 0.49, "D:/ep2.mp4", match_kind="chunk", video_id="bbb", peak_sec=5.0),
            SearchHit(8.0, 8.0, 0.20, "D:/other.mp4", video_id="ccc"),
        ]
        mock_vectors.return_value = [
            np.array([1.0, 0.0], dtype=np.float32),
            np.array([1.0, 0.0], dtype=np.float32),
            np.array([0.0, 1.0], dtype=np.float32),
        ]
        mock_encode.side_effect = lambda path, time_sec, edge: {
            "thumb_base64": "aa",
            "thumb_width": edge,
            "thumb_height": 180,
            "thumb_time_sec": time_sec,
        }
        payload = execute_agent_search(
            AgentSearchRequest(query="ending", top_k=3, mode="frame", return_thumbs=True)
        )
        self.assertEqual(payload["meta"]["thumbs_attached"], 2)
        self.assertEqual(payload["meta"]["thumbs_omitted"], 0)
        self.assertEqual(payload["meta"]["thumb_max_edge"], 320)
        self.assertEqual(payload["meta"]["thumb_limit"], 4)
        self.assertEqual(payload["meta"]["kept"], 2)
        self.assertEqual(len(payload["hits"]), 2)
        self.assertEqual(payload["hits"][0]["thumb_time_sec"], 4.0)
        self.assertEqual(payload["hits"][1]["thumb_time_sec"], 8.0)
        self.assertEqual(mock_encode.call_args_list[0].args, ("D:/ep1.mp4", 4.0, 320))
        self.assertEqual(mock_encode.call_args_list[1].args, ("D:/other.mp4", 8.0, 320))

        marked = execute_agent_search(
            AgentSearchRequest(
                query="ending", top_k=3, mode="frame", return_thumbs=True, dedupe=False
            )
        )
        self.assertEqual(marked["hits"][1]["duplicate_of_rank"], 1)
        self.assertNotIn("thumb_base64", marked["hits"][1])

    @patch("src.web.agent_api.search._get_video_duration_cached", return_value=None)
    @patch("src.services.search_result_groups.fetch_hit_frame_vectors", return_value=[None] * 17)
    @patch("src.web.agent_api.frames.encode_search_thumb")
    @patch("src.web.agent_api.search._index_snapshot")
    @patch("src.web.agent_api.search.run_search")
    def test_return_thumbs_stops_after_sixteen(
        self, mock_run_search, mock_snapshot, mock_encode, _vectors, _duration
    ):
        mock_snapshot.return_value = {"index_ready": True, "global_index_state": "fresh"}
        mock_run_search.return_value = [
            SearchHit(float(index), float(index), 0.5, f"D:/v{index}.mp4") for index in range(17)
        ]
        mock_encode.return_value = {
            "thumb_base64": "aa",
            "thumb_width": 320,
            "thumb_height": 180,
            "thumb_time_sec": 0.0,
        }
        payload = execute_agent_search(
            AgentSearchRequest(query="crowd", top_k=17, mode="frame", return_thumbs=True)
        )
        self.assertEqual(payload["meta"]["thumbs_attached"], 4)
        self.assertEqual(payload["meta"]["thumb_limit"], 4)
        self.assertEqual(payload["meta"]["thumbs_omitted"], 13)
        self.assertNotIn("thumb_base64", payload["hits"][4])
        self.assertEqual(mock_encode.call_count, 4)

        payload = execute_agent_search(
            AgentSearchRequest(
                query="crowd", top_k=17, mode="frame", return_thumbs=True, thumb_limit=16
            )
        )
        self.assertEqual(payload["meta"]["thumbs_attached"], 16)
        self.assertEqual(payload["meta"]["thumbs_omitted"], 1)

    @patch("src.web.agent_api.search._index_snapshot")
    @patch("src.web.agent_api.search.run_search")
    def test_execute_agent_search_chunk_mode(self, mock_run_search, mock_snapshot):
        mock_snapshot.return_value = {
            "index_ready": True,
            "global_index_state": "fresh",
        }
        mock_run_search.return_value = [SearchHit(1.0, 4.0, 0.6, "D:/clip.mp4")]
        body = AgentSearchRequest(query="product close-up", mode="chunk")
        payload = execute_agent_search(body)
        self.assertEqual(payload["mode"], "chunk")
        self.assertEqual(payload["hits"][0]["end_sec"], 4.0)
        self.assertAlmostEqual(payload["hits"][0]["chunk_len"], 3.0)
        mock_run_search.assert_called_once()
        kwargs = mock_run_search.call_args.kwargs
        self.assertEqual(kwargs.get("search_mode"), "chunk")

    @patch("src.web.agent_api.search._text_enhance_applied", return_value=True)
    @patch("src.web.agent_api.search._index_snapshot")
    @patch("src.web.agent_api.search.run_search")
    def test_execute_agent_search_passes_text_enhance(
        self, mock_run_search, mock_snapshot, _mock_applied
    ):
        mock_snapshot.return_value = {
            "index_ready": True,
            "global_index_state": "fresh",
        }
        mock_run_search.return_value = [SearchHit(1.0, 1.0, 0.5, "D:/clip.mp4")]
        body = AgentSearchRequest(
            query="红衣女人",
            query_type="text",
            mode="chunk",
            text_enhance=True,
        )
        payload = execute_agent_search(body)
        kwargs = mock_run_search.call_args.kwargs
        self.assertEqual(kwargs.get("search_mode"), "chunk")
        self.assertTrue(kwargs.get("text_enhance"))
        self.assertTrue(payload["meta"]["text_enhance"])
        self.assertTrue(payload["meta"]["text_enhance_applied"])

    @patch("src.web.agent_api.search._text_enhance_applied", return_value=False)
    @patch("src.web.agent_api.search._index_snapshot")
    @patch("src.web.agent_api.search.run_search")
    def test_execute_agent_search_text_enhance_false(
        self, mock_run_search, mock_snapshot, _mock_applied
    ):
        mock_snapshot.return_value = {
            "index_ready": True,
            "global_index_state": "fresh",
        }
        mock_run_search.return_value = []
        body = AgentSearchRequest(query="cat", mode="frame", text_enhance=False)
        payload = execute_agent_search(body)
        self.assertFalse(mock_run_search.call_args.kwargs.get("text_enhance"))
        self.assertFalse(payload["meta"]["text_enhance"])
        self.assertFalse(payload["meta"]["text_enhance_applied"])


class AgentApiHealthTests(unittest.TestCase):
    @patch("src.web.agent_api.health.get_search_scope_mode", return_value="all")
    @patch("src.web.agent_api.health._build_ffmpeg_info")
    @patch("src.web.agent_api.health._index_snapshot")
    @patch("src.web.agent_api.health.get_active_embedding_spec")
    @patch("src.services.library_service.list_libraries")
    @patch("src.web.agent_api.health.get_search_mode")
    def test_build_health_payload(self, mock_mode, mock_libraries, mock_spec, mock_snapshot, mock_ffmpeg, _mock_scope_mode):
        mock_mode.return_value = "frame"
        mock_libraries.return_value = {"D:/lib": {"files": {"a": {}, "b": {}}}}
        mock_spec.return_value = {
            "model_id": "clip_onnx_default",
            "provider": "clip_onnx",
            "embedding_space": "clip_onnx_default",
            "dimension": 512,
            "metric": "ip",
        }
        mock_snapshot.return_value = {
            "index_ready": True,
            "index_stale": False,
            "global_index_state": "fresh",
            "vector_count": 100,
            "indexed_video_paths": 3,
            "frame_index_ready": True,
            "chunk_index_ready": True,
            "frame_vector_count": 80,
            "chunk_vector_count": 20,
            "search_index_schema_version": 2,
            "library_indexes_upgrade_needed": False,
            "library_index_count": 2,
            "library_indexes_ready": 2,
            "library_indexes_stale": 0,
        }
        mock_ffmpeg.return_value = {
            "ffmpeg_available": True,
            "ffmpeg_path": "D:/VideoSeek/bin/ffmpeg.exe",
            "ffmpeg_source": "managed",
        }
        payload = build_health_payload()
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["index_ready"])
        self.assertEqual(payload["video_count"], 2)
        self.assertEqual(payload["dimension"], 512)
        self.assertIn("index_id", payload)
        self.assertTrue(payload["capabilities"]["text_search"])
        self.assertTrue(payload["capabilities"]["chunk_search"])
        self.assertTrue(payload["capabilities"]["search_presets"])
        self.assertTrue(payload["capabilities"]["local_ffmpeg_clip"])
        self.assertNotIn("video_evidence", payload["capabilities"])
        self.assertNotIn("video_evidence_ready", payload["capabilities"])
        self.assertNotIn("understanding_ready", payload)
        self.assertEqual(payload["ffmpeg"]["ffmpeg_path"], "D:/VideoSeek/bin/ffmpeg.exe")
        self.assertEqual(payload["search_index_schema_version"], 2)
        self.assertEqual(payload["library_indexes_ready"], 2)
        self.assertEqual(payload["dialogue_match_modes"], ["exact", "fuzzy"])
        self.assertIn("text_search_enhance_enabled", payload)
        self.assertIn("search_skip_ranges", payload)
        self.assertTrue(payload["capabilities"]["frame_extract"])
        self.assertTrue(payload["capabilities"]["batch_frame_extract"])
        self.assertTrue(payload["capabilities"]["timeline_export"])
        self.assertTrue(payload["capabilities"]["nle_xml_export"])
        self.assertIn("jianying_draft", payload["capabilities"])


class AgentApiEvidenceRouteTests(unittest.TestCase):
    def test_video_evidence_routes_removed(self):
        from fastapi.testclient import TestClient
        from src.web.agent_api import AgentApiService

        client = TestClient(AgentApiService(host="127.0.0.1", port=8765).app)
        self.assertEqual(client.get("/api/v1/videos/evidence").status_code, 404)
        self.assertEqual(client.get("/api/v1/videos/evidence/status").status_code, 404)


class AgentApiBatchTests(unittest.TestCase):
    @patch("src.web.agent_api.search.execute_agent_search")
    @patch("src.web.agent_api.search._index_snapshot")
    def test_execute_agent_batch_search_mixed(self, mock_snapshot, mock_search):
        mock_snapshot.return_value = {"index_ready": True, "global_index_state": "fresh"}
        mock_search.side_effect = [
            {
                "api_version": "1",
                "ok": True,
                "query": "D:/a.png",
                "query_type": "image_path",
                "mode": "chunk",
                "client_request_id": "a",
                "hits": [],
                "meta": {},
            },
            ValueError("bad"),
        ]
        body = AgentBatchSearchRequest(
            queries=[
                AgentSearchRequest(query="D:/a.png", query_type="image_path", client_request_id="a"),
                AgentSearchRequest(query="bad", query_type="text", client_request_id="b"),
            ],
            mode="chunk",
            continue_on_error=True,
        )
        payload = execute_agent_batch_search(body)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["meta"]["succeeded"], 1)
        self.assertEqual(payload["meta"]["failed"], 1)
        self.assertEqual(len(payload["results"]), 2)

    @patch("src.web.agent_api.search.execute_agent_search")
    @patch("src.web.agent_api.search._index_snapshot")
    def test_batch_keeps_each_line(self, mock_snapshot, mock_search):
        mock_snapshot.return_value = {"index_ready": True, "global_index_state": "fresh"}
        mock_search.side_effect = [
            {"ok": True, "query": "第一句", "hits": [{"rank": 1}], "meta": {}},
            {"ok": True, "query": "第二句", "hits": [{"rank": 1}, {"rank": 2}], "meta": {}},
        ]
        payload = execute_agent_batch_search(
            AgentBatchSearchRequest(
                queries=[
                    AgentSearchRequest(query="第一句"),
                    AgentSearchRequest(query="第二句"),
                ],
                top_k=2,
                return_thumbs=True,
            )
        )
        self.assertEqual([item["query"] for item in payload["results"]], ["第一句", "第二句"])
        self.assertEqual(len(payload["results"][1]["hits"]), 2)
        self.assertEqual(mock_search.call_args_list[0].args[0].top_k, 2)
        self.assertIs(mock_search.call_args_list[0].args[0].return_thumbs, True)

    @patch("src.web.agent_api.search.execute_agent_search")
    @patch("src.web.agent_api.search._index_snapshot")
    def test_batch_keeps_shared_shot_per_query_and_sums_dedupe(self, mock_snapshot, mock_search):
        mock_snapshot.return_value = {"index_ready": True, "global_index_state": "fresh"}
        shared = {
            "rank": 1,
            "video_path": "D:/gate.mp4",
            "start_sec": 12.0,
            "clip_window": {"raw_start_sec": 12.0, "raw_end_sec": 18.0},
        }
        mock_search.side_effect = [
            {
                "ok": True,
                "query": "雨中城门",
                "hits": [shared],
                "meta": {"input": 1, "kept": 1, "dropped": 0, "dedupe": True},
            },
            {
                "ok": True,
                "query": "柱廊",
                "hits": [
                    dict(shared),
                    {
                        "rank": 2,
                        "video_path": "D:/hall.mp4",
                        "start_sec": 4.0,
                        "clip_window": {"raw_start_sec": 4.0, "raw_end_sec": 9.0},
                    },
                ],
                "meta": {"input": 2, "kept": 2, "dropped": 0, "dedupe": True},
            },
        ]
        payload = execute_agent_batch_search(
            AgentBatchSearchRequest(
                queries=[
                    AgentSearchRequest(query="雨中城门"),
                    AgentSearchRequest(query="柱廊"),
                ]
            )
        )
        self.assertEqual(len(payload["results"][0]["hits"]), 1)
        self.assertEqual(len(payload["results"][1]["hits"]), 2)
        self.assertEqual(payload["results"][1]["meta"]["input"], 2)
        self.assertEqual(payload["results"][1]["meta"]["kept"], 2)
        self.assertEqual(payload["results"][1]["meta"]["dropped"], 0)
        self.assertEqual(payload["meta"]["input"], 3)
        self.assertEqual(payload["meta"]["kept"], 3)
        self.assertEqual(payload["meta"]["dropped"], 0)
        self.assertEqual(payload["meta"]["dedupe_scope"], "query")

    @patch("src.web.agent_api.search.execute_agent_search")
    @patch("src.web.agent_api.search._index_snapshot")
    def test_batch_does_not_starve_query_whose_only_hit_appeared_earlier(
        self, mock_snapshot, mock_search
    ):
        mock_snapshot.return_value = {"index_ready": True, "global_index_state": "fresh"}
        shot = {
            "rank": 1,
            "video_path": "D:/ep1.mp4",
            "start_sec": 10.0,
            "end_sec": 14.0,
            "score": 0.0847,
            "clip_window": {"raw_start_sec": 10.0, "raw_end_sec": 14.0},
        }
        mock_search.side_effect = [
            {
                "ok": True,
                "query": "倒地的男人",
                "hits": [shot],
                "meta": {"input": 1, "kept": 1, "dropped": 0, "dedupe": True},
            },
            {
                "ok": True,
                "query": "一个人倒在地上",
                "hits": [dict(shot)],
                "meta": {"input": 1, "kept": 1, "dropped": 0, "dedupe": True},
            },
        ]
        payload = execute_agent_batch_search(
            AgentBatchSearchRequest(
                queries=[
                    AgentSearchRequest(query="倒地的男人"),
                    AgentSearchRequest(query="一个人倒在地上"),
                ]
            )
        )
        second = payload["results"][1]
        self.assertEqual(len(second["hits"]), 1)
        self.assertEqual(second["meta"]["kept"], 1)
        self.assertEqual(second["meta"]["dropped"], 0)

        from src.services.manifest_export_service import execute_export_manifest

        manifest = execute_export_manifest(sources=payload["results"], keep_per_source=1, dedupe=True)
        self.assertEqual(len(manifest["manifest"]["items"]), 1)
        self.assertEqual(manifest["meta"]["input"], 2)
        self.assertEqual(manifest["meta"]["kept"], 1)
        self.assertEqual(manifest["meta"]["dropped"], 1)

    @patch("src.web.agent_api.search.execute_agent_search")
    @patch("src.web.agent_api.search._index_snapshot")
    def test_batch_keeps_adjacent_chunks_within_same_query(self, mock_snapshot, mock_search):
        mock_snapshot.return_value = {"index_ready": True, "global_index_state": "fresh"}
        mock_search.return_value = {
            "ok": True,
            "query": "一个人倒在地上",
            "hits": [
                {
                    "rank": 1,
                    "video_path": "D:/ep1.mp4",
                    "start_sec": 10.0,
                    "score": 0.0847,
                    "clip_window": {"raw_start_sec": 10.0, "raw_end_sec": 14.0},
                },
                {
                    "rank": 2,
                    "video_path": "D:/ep1.mp4",
                    "start_sec": 10.6,
                    "score": 0.0786,
                    "clip_window": {"raw_start_sec": 10.6, "raw_end_sec": 15.0},
                },
            ],
            "meta": {"input": 2, "kept": 2, "dropped": 0, "dedupe": True},
        }
        payload = execute_agent_batch_search(
            AgentBatchSearchRequest(queries=[AgentSearchRequest(query="一个人倒在地上")])
        )
        self.assertEqual(len(payload["results"][0]["hits"]), 2)
        self.assertEqual(payload["results"][0]["meta"]["kept"], 2)
        self.assertEqual(payload["meta"]["dropped"], 0)

    @patch("src.web.agent_api.search.execute_agent_search")
    @patch("src.web.agent_api.search._index_snapshot")
    def test_execute_agent_batch_search_raises_without_continue(self, mock_snapshot, mock_search):
        mock_snapshot.return_value = {"index_ready": True, "global_index_state": "fresh"}
        mock_search.side_effect = RuntimeError("boom")
        body = AgentBatchSearchRequest(
            queries=[AgentSearchRequest(query="x", query_type="text")],
            mode="chunk",
            continue_on_error=False,
        )
        with self.assertRaises(RuntimeError):
            execute_agent_batch_search(body)

    def test_expand_image_folder_sorted(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            open(os.path.join(tmp, "b.png"), "wb").close()
            open(os.path.join(tmp, "a.jpg"), "wb").close()
            open(os.path.join(tmp, "skip.txt"), "w", encoding="utf-8").close()
            items = _expand_image_folder(tmp)
            self.assertEqual(len(items), 2)
            self.assertEqual(items[0].client_request_id, "a.jpg")
            self.assertEqual(items[1].client_request_id, "b.png")


class AgentApiPresetTests(unittest.TestCase):
    @patch("src.services.search_preset_service.list_presets")
    def test_list_agent_search_presets(self, mock_list_presets):
        mock_list_presets.return_value = [
            {
                "id": "p1",
                "name": "Night City",
                "query": "anime night",
                "ref_files": [],
            }
        ]
        payload = list_agent_search_presets()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["meta"]["count"], 1)
        self.assertEqual(payload["presets"][0]["id"], "p1")
        self.assertEqual(payload["presets"][0]["reference_image_count"], 0)

    @patch("src.services.search_preset_service.get_preset")
    def test_get_agent_search_preset_not_found(self, mock_get_preset):
        mock_get_preset.return_value = None
        with self.assertRaises(KeyError):
            get_agent_search_preset("missing")

    @patch("src.services.search_scope.resolve_default_active_search_scope", return_value=(None, ["D:/saved_lib"]))
    @patch("src.web.agent_api.search._index_snapshot")
    @patch("src.web.agent_api.search.run_search")
    def test_execute_agent_search_uses_active_scope_by_default(
        self,
        mock_run_search,
        mock_snapshot,
        _mock_default_scope,
    ):
        mock_snapshot.return_value = {"index_ready": True, "global_index_state": "fresh"}
        mock_run_search.return_value = [SearchHit(1.0, 1.0, 0.9, "D:/clip.mp4")]
        body = AgentSearchRequest(query="goal", mode="frame")
        payload = execute_agent_search(body)
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["meta"]["scope_applied"])
        self.assertIn("search_skip_ranges", payload["meta"])
        self.assertIsInstance(payload["meta"]["search_skip_edges_applied"], bool)
        kwargs = mock_run_search.call_args.kwargs
        self.assertEqual(kwargs.get("scope_library_paths"), ["D:/saved_lib"])
        self.assertIsNone(kwargs.get("scope_video_paths"))

    @patch("src.services.search_scope.resolve_default_active_search_scope", return_value=(["D:/scoped.mp4"], None))
    @patch("src.web.agent_api.search._index_snapshot")
    @patch("src.web.agent_api.search.run_search")
    def test_execute_agent_search_uses_active_video_scope(
        self,
        mock_run_search,
        mock_snapshot,
        _mock_default_scope,
    ):
        mock_snapshot.return_value = {"index_ready": True, "global_index_state": "fresh"}
        mock_run_search.return_value = [SearchHit(1.0, 1.0, 0.9, "D:/scoped.mp4")]
        body = AgentSearchRequest(query="goal", mode="frame")
        execute_agent_search(body)
        kwargs = mock_run_search.call_args.kwargs
        self.assertEqual(kwargs.get("scope_video_paths"), ["D:/scoped.mp4"])
        self.assertIsNone(kwargs.get("scope_library_paths"))

    @patch("src.web.agent_api.search._index_snapshot")
    @patch("src.web.agent_api.search.run_search")
    def test_execute_agent_search_passes_search_precision_mode(self, mock_run_search, mock_snapshot):
        mock_snapshot.return_value = {"index_ready": True, "global_index_state": "fresh"}
        mock_run_search.return_value = [SearchHit(1.0, 1.0, 0.9, "D:/clip.mp4")]
        with patch("src.web.agent_api.search.os.path.isfile", return_value=True):
            body = AgentSearchRequest(
                query="D:/ref.png",
                query_type="image_path",
                search_precision_mode="precise",
                mode="frame",
            )
            payload = execute_agent_search(body)
        self.assertEqual(payload["meta"]["search_precision_mode"], "precise")
        kwargs = mock_run_search.call_args.kwargs
        self.assertEqual(kwargs.get("search_precision_mode"), "precise")

    @patch("src.web.agent_api.search._index_snapshot")
    @patch("src.web.agent_api.search.run_search")
    def test_execute_agent_search_passes_video_discovery_enabled(self, mock_run_search, mock_snapshot):
        mock_snapshot.return_value = {"index_ready": True, "global_index_state": "fresh"}
        mock_run_search.return_value = [SearchHit(1.0, 1.0, 0.9, "D:/clip.mp4")]
        with patch("src.web.agent_api.search.os.path.isfile", return_value=True):
            body = AgentSearchRequest(
                query="D:/ref.png",
                query_type="image_path",
                search_precision_mode="fast",
                mode="frame",
                video_discovery_enabled=True,
            )
            payload = execute_agent_search(body)
        self.assertTrue(payload["meta"].get("video_discovery_enabled"))
        kwargs = mock_run_search.call_args.kwargs
        self.assertTrue(kwargs.get("video_discovery_enabled"))

    @patch("src.services.search_scope.resolve_default_active_search_scope", return_value=(None, ["D:/lib"]))
    @patch("src.services.search_preset_service.build_preset_search_plan")
    @patch("src.web.agent_api.search._index_snapshot")
    @patch("src.web.agent_api.search.run_search")
    def test_execute_agent_search_by_preset_id(
        self,
        mock_run_search,
        mock_snapshot,
        mock_build_plan,
        _mock_default_scope,
    ):
        import numpy as np

        mock_snapshot.return_value = {"index_ready": True, "global_index_state": "fresh"}
        mock_run_search.return_value = [SearchHit(10.0, 10.0, 0.7, "D:/clip.mp4")]
        mock_build_plan.return_value = {
            "preset": {"id": "p1", "name": "Night City", "query": "anime night"},
            "query_vector": np.array([[0.1, 0.2]], dtype=np.float32),
            "search_mode": "frame",
            "top_k": 12,
            "min_score": None,
            "is_text": True,
            "has_image": False,
            "query_data": "anime night",
            "scope_video_paths": None,
            "pixel_query_data": None,
        }
        body = AgentSearchRequest(preset_id="p1", mode="frame")
        payload = execute_agent_search(body)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["preset_id"], "p1")
        self.assertEqual(payload["preset_name"], "Night City")
        self.assertEqual(payload["query"], "Night City")
        kwargs = mock_run_search.call_args.kwargs
        self.assertIsNotNone(kwargs.get("query_vector"))
        self.assertEqual(kwargs.get("scope_library_paths"), ["D:/lib"])

    @patch("src.services.search_preset_service.build_preset_search_plan")
    @patch("src.web.agent_api.search._index_snapshot")
    @patch("src.web.agent_api.search.run_search")
    def test_execute_agent_search_preset_uses_video_scope_and_pixel_query(
        self,
        mock_run_search,
        mock_snapshot,
        mock_build_plan,
    ):
        import numpy as np

        mock_snapshot.return_value = {"index_ready": True, "global_index_state": "fresh"}
        mock_run_search.return_value = [SearchHit(10.0, 10.0, 0.7, "D:/clip.mp4")]
        mock_build_plan.return_value = {
            "preset": {"id": "p2", "name": "Ref Shot", "query": ""},
            "query_vector": np.array([[0.1, 0.2]], dtype=np.float32),
            "search_mode": "frame",
            "top_k": 8,
            "min_score": None,
            "is_text": False,
            "has_image": True,
            "query_data": "D:/ref.png",
            "scope_video_paths": ["D:/clip.mp4"],
            "pixel_query_data": "D:/ref.png",
        }
        body = AgentSearchRequest(preset_id="p2", mode="frame", search_precision_mode="precise")
        payload = execute_agent_search(body)
        self.assertTrue(payload["ok"])
        kwargs = mock_run_search.call_args.kwargs
        self.assertEqual(kwargs.get("scope_video_paths"), ["D:/clip.mp4"])
        self.assertIsNone(kwargs.get("scope_library_paths"))
        self.assertEqual(kwargs.get("pixel_query_data"), "D:/ref.png")
        self.assertEqual(kwargs.get("search_precision_mode"), "precise")

    def test_execute_agent_search_rejects_query_and_preset(self):
        body = AgentSearchRequest(query="test", preset_id="p1")
        with self.assertRaises(ValueError):
            execute_agent_search(body)

    def test_preview_anchor_sec_requires_single_video_scope(self):
        body = AgentSearchRequest(
            query="D:/crop.png",
            query_type="image_path",
            preview_anchor_sec=64.0,
            scope=AgentSearchScope(video_paths=["D:/a.mp4", "D:/b.mp4"]),
        )
        with patch("src.web.agent_api.search._resolve_agent_search_inputs") as mock_resolve:
            mock_resolve.return_value = {
                "has_image": True,
                "scope_video_paths": ["D:/a.mp4", "D:/b.mp4"],
                "mode": "frame",
                "top_k": 3,
                "min_score": None,
                "search_precision_mode": "fast",
                "query_data": "D:/crop.png",
                "query_vector": None,
                "pixel_query_data": None,
                "query_label": "crop",
                "query_type": "image_path",
                "is_text": False,
                "preset_id": None,
                "preset": None,
                "scope_library_paths": None,
            }
            with self.assertRaises(ValueError):
                execute_agent_search(body)

    @patch("src.web.agent_api.search.run_search")
    @patch("src.web.agent_api.search._resolve_agent_search_inputs")
    @patch("src.web.agent_api.search._search_index_ready_for_request", return_value=True)
    @patch("src.web.agent_api.search._index_snapshot")
    def test_preview_anchor_sec_forces_precise_locate(
        self,
        mock_snapshot,
        _mock_ready,
        mock_resolve,
        mock_run_search,
    ):
        mock_snapshot.return_value = {
            "index_ready": True,
            "global_index_state": "fresh",
            "library_indexes_upgrade_needed": False,
            "search_index_schema_version": 2,
        }
        mock_resolve.return_value = {
            "has_image": True,
            "scope_video_paths": ["D:/clip.mp4"],
            "mode": "frame",
            "top_k": 1,
            "min_score": None,
            "search_precision_mode": "fast",
            "query_data": "D:/crop.png",
            "query_vector": None,
            "pixel_query_data": "D:/crop.png",
            "query_label": "crop",
            "query_type": "image_path",
            "is_text": False,
            "preset_id": None,
            "preset": None,
            "scope_library_paths": None,
        }
        mock_run_search.return_value = [SearchHit(64.0, 64.0, 0.88, "D:/clip.mp4")]
        body = AgentSearchRequest(
            query="D:/crop.png",
            query_type="image_path",
            preview_anchor_sec=64.0,
            locate_anchor_score=0.82,
            locate_score_margin=0.11,
            scope=AgentSearchScope(video_paths=["D:/clip.mp4"]),
            top_k=1,
        )
        payload = execute_agent_search(body)
        self.assertTrue(payload["ok"])
        kwargs = mock_run_search.call_args.kwargs
        self.assertEqual(kwargs.get("preview_anchor_sec"), 64.0)
        self.assertEqual(kwargs.get("locate_anchor_score"), 0.82)
        self.assertEqual(kwargs.get("locate_score_margin"), 0.11)
        self.assertEqual(kwargs.get("search_precision_mode"), "precise")
        self.assertTrue(payload["meta"].get("crop_locate"))

    def test_get_agent_search_telemetry_shape(self):
        with patch("src.services.search_telemetry.is_telemetry_enabled", return_value=True):
            with patch("src.services.search_telemetry.reload_telemetry_state", return_value={}):
                with patch(
                    "src.services.search_telemetry.get_telemetry_summary",
                    return_value={"crop_locate": {"total": 0}},
                ):
                    with patch(
                        "src.services.search_telemetry.format_telemetry_panel",
                        return_value="Anchor 保留率\n—",
                    ):
                        with patch(
                            "src.services.search_telemetry.get_telemetry_file_path",
                            return_value="C:/tmp/search_telemetry.json",
                        ):
                            from src.web.agent_api import get_agent_search_telemetry

                            payload = get_agent_search_telemetry(locale="zh")
        self.assertTrue(payload["ok"])
        self.assertIn("summary", payload)
        self.assertIn("panel_text", payload)
        self.assertEqual(payload["file_path"], "C:/tmp/search_telemetry.json")


class AgentApiHostHeaderTests(unittest.TestCase):
    def test_host_header_allows_this_server_only(self):
        from src.web.agent_api.service import host_header_allowed

        self.assertTrue(host_header_allowed("127.0.0.1:8765", "127.0.0.1", 8765))
        self.assertTrue(host_header_allowed("localhost", "127.0.0.1", 8765))
        self.assertTrue(host_header_allowed("[::1]:8765", "127.0.0.1", 8765))
        self.assertFalse(host_header_allowed("evil.example", "127.0.0.1", 8765))
        self.assertFalse(host_header_allowed("127.0.0.1:80", "127.0.0.1", 8765))
        self.assertFalse(host_header_allowed("evil.example:8765", "0.0.0.0", 8765))
        self.assertTrue(host_header_allowed("192.168.1.5:8765", "0.0.0.0", 8765))
        self.assertTrue(host_header_allowed("192.168.1.5:8765", "192.168.1.5", 8765))
        self.assertFalse(host_header_allowed("10.0.0.8:8765", "192.168.1.5", 8765))
        saved = os.environ.pop("VIDEOSEEK_TEST_MODE", None)
        try:
            self.assertFalse(host_header_allowed("testserver", "127.0.0.1", 8765))
        finally:
            if saved is not None:
                os.environ["VIDEOSEEK_TEST_MODE"] = saved
        self.assertTrue(host_header_allowed("testserver", "127.0.0.1", 8765))

    def test_request_with_a_foreign_host_is_rejected(self):
        from fastapi.testclient import TestClient
        from src.web.agent_api import AgentApiService

        app = AgentApiService(host="127.0.0.1", port=8765).app
        client = TestClient(app)
        rejected = client.get("/nope", headers={"Host": "evil.example"})
        self.assertEqual(rejected.status_code, 400)
        self.assertEqual(rejected.json()["error"]["code"], "invalid_host")
        allowed = client.get("/nope", headers={"Host": "127.0.0.1:8765"})
        self.assertEqual(allowed.status_code, 404)

    def test_lan_bind_accepts_an_ip_and_still_requires_the_token(self):
        from fastapi.testclient import TestClient
        from src.web.agent_api import AgentApiService

        app = AgentApiService(host="0.0.0.0", port=8765, access_token="team-token").app
        client = TestClient(app)
        foreign = client.get("/nope", headers={"Host": "evil.example", "Authorization": "Bearer team-token"})
        self.assertEqual(foreign.status_code, 400)
        missing = client.get("/nope", headers={"Host": "192.168.1.5:8765"})
        self.assertEqual(missing.status_code, 401)
        present = client.get(
            "/nope",
            headers={"Host": "192.168.1.5:8765", "Authorization": "Bearer team-token"},
        )
        self.assertEqual(present.status_code, 404)


if __name__ == "__main__":
    unittest.main()
