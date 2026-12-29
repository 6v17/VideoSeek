"""Tests for team client scope payload wiring."""

from __future__ import annotations

import unittest
from unittest import mock

from src.services.team_client_search import run_team_client_search


class TeamClientScopeTests(unittest.TestCase):
    def test_search_sends_video_scope(self):
        captured = {}

        def fake_post(url, payload, timeout=120.0, token="", **_kwargs):
            captured["url"] = url
            captured["payload"] = payload
            return {
                "ok": True,
                "hits": [
                    {
                        "play_url": "http://192.168.1.2:18080/videos/lib1/a.mp4",
                        "start_sec": 1.0,
                        "end_sec": 2.0,
                        "score": 0.5,
                    }
                ],
            }

        with mock.patch("src.services.team_client_search._post_json", side_effect=fake_post):
            hits = run_team_client_search(
                server_url="http://192.168.1.2:8765",
                query_data="巨人",
                is_text=True,
                scope_video_paths=[r"e:\media\a.mp4"],
            )
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].video_path, "http://192.168.1.2:18080/videos/lib1/a.mp4")
        scope = captured["payload"].get("scope") or {}
        self.assertEqual(scope.get("video_paths"), [r"e:\media\a.mp4"])
        self.assertNotIn("library_paths", scope)

    def test_search_sends_library_scope_when_no_videos(self):
        captured = {}

        def fake_post(url, payload, timeout=120.0, token="", **_kwargs):
            captured["payload"] = payload
            return {"ok": True, "hits": []}

        with mock.patch("src.services.team_client_search._post_json", side_effect=fake_post):
            run_team_client_search(
                server_url="http://192.168.1.2:8765",
                query_data="巨人",
                is_text=True,
                scope_library_paths=[r"e:\media"],
            )
        scope = captured["payload"].get("scope") or {}
        self.assertEqual(scope.get("library_paths"), [r"e:\media"])

    def test_search_sends_video_discovery_enabled(self):
        captured = {}

        def fake_post(url, payload, timeout=120.0, token="", **_kwargs):
            captured["payload"] = payload
            return {"ok": True, "hits": []}

        with mock.patch("src.services.team_client_search._post_json", side_effect=fake_post):
            with mock.patch(
                "src.services.team_client_search._encode_image_query",
                return_value={"query_type": "image", "image_base64": "xx", "image_mime": "image/png"},
            ):
                run_team_client_search(
                    server_url="http://192.168.1.2:8765",
                    query_data="D:/q.png",
                    is_text=False,
                    search_mode="frame",
                    search_precision_mode="fast",
                    video_discovery_enabled=True,
                )
        self.assertTrue(captured["payload"].get("video_discovery_enabled"))
        self.assertEqual(captured["payload"].get("search_mode"), "frame")
        self.assertEqual(captured["payload"].get("search_precision_mode"), "fast")

    def test_search_sends_preview_anchor_sec_for_deep_locate(self):
        captured = {}

        def fake_post(url, payload, timeout=120.0, token="", **_kwargs):
            captured["payload"] = payload
            return {"ok": True, "hits": []}

        with mock.patch("src.services.team_client_search._post_json", side_effect=fake_post):
            with mock.patch(
                "src.services.team_client_search._encode_image_query",
                return_value={"query_type": "image", "image_base64": "xx", "image_mime": "image/png"},
            ):
                run_team_client_search(
                    server_url="http://192.168.1.2:8765",
                    query_data="D:/q.png",
                    is_text=False,
                    search_mode="frame",
                    search_precision_mode="precise",
                    scope_video_paths=["http://192.168.1.2:18080/videos/lib1/a.mp4"],
                    preview_anchor_sec=64.5,
                    locate_anchor_score=0.82,
                    locate_score_margin=0.11,
                )
        self.assertEqual(captured["payload"].get("preview_anchor_sec"), 64.5)
        self.assertEqual(captured["payload"].get("locate_anchor_score"), 0.82)
        self.assertEqual(captured["payload"].get("locate_score_margin"), 0.11)
        scope = captured["payload"].get("scope") or {}
        self.assertEqual(
            scope.get("video_paths"),
            ["http://192.168.1.2:18080/videos/lib1/a.mp4"],
        )

    def test_search_sends_query_vector_for_compose(self):
        captured = {}

        def fake_post(url, payload, timeout=120.0, token="", **_kwargs):
            captured["payload"] = payload
            return {"ok": True, "hits": []}

        vector = [0.1] * 32
        with mock.patch("src.services.team_client_search._post_json", side_effect=fake_post):
            run_team_client_search(
                server_url="http://192.168.1.2:8765",
                query_data="D:/refs/a.png",
                is_text=False,
                search_mode="frame",
                search_precision_mode="fast",
                query_vector=vector,
            )
        payload = captured["payload"]
        self.assertEqual(payload.get("query_type"), "image_path")
        self.assertEqual(payload.get("query"), "a.png")
        self.assertNotIn("image_base64", payload)
        sent = payload.get("query_vector") or []
        self.assertEqual(len(sent), 32)
        self.assertTrue(all(abs(float(v) - 0.1) < 1e-6 for v in sent))

    def test_search_sends_dialogue_match_mode(self):
        captured = {}

        def fake_post(url, payload, timeout=120.0, token="", **_kwargs):
            captured["payload"] = payload
            return {"ok": True, "hits": []}

        with mock.patch("src.services.team_client_search._post_json", side_effect=fake_post):
            run_team_client_search(
                server_url="http://192.168.1.2:8765",
                query_data="你好",
                is_text=True,
                search_kind="dialogue",
                search_mode="fuzzy",
                match_mode="fuzzy",
            )
        payload = captured["payload"]
        self.assertEqual(payload.get("search_kind"), "dialogue")
        self.assertEqual(payload.get("match_mode"), "fuzzy")
        self.assertNotIn("mode", payload)

    def test_search_sends_text_enhance_for_visual_text(self):
        captured = {}

        def fake_post(url, payload, timeout=120.0, token="", **_kwargs):
            captured["payload"] = payload
            return {"ok": True, "hits": []}

        with mock.patch("src.services.team_client_search._post_json", side_effect=fake_post):
            run_team_client_search(
                server_url="http://192.168.1.2:8765",
                query_data="红衣女人",
                is_text=True,
                search_mode="chunk",
                text_enhance=True,
            )
        payload = captured["payload"]
        self.assertTrue(payload.get("text_enhance"))
        self.assertEqual(payload.get("mode"), "chunk")
        self.assertNotIn("search_kind", payload)

    def test_search_omits_text_enhance_for_dialogue(self):
        captured = {}

        def fake_post(url, payload, timeout=120.0, token="", **_kwargs):
            captured["payload"] = payload
            return {"ok": True, "hits": []}

        with mock.patch("src.services.team_client_search._post_json", side_effect=fake_post):
            run_team_client_search(
                server_url="http://192.168.1.2:8765",
                query_data="你好",
                is_text=True,
                search_kind="dialogue",
                match_mode="exact",
                text_enhance=True,
            )
        self.assertNotIn("text_enhance", captured["payload"])

    def test_visual_search_keeps_server_frame_vectors_with_hits(self):
        captured = {}

        def fake_post(url, payload, timeout=120.0, token="", **_kwargs):
            captured["payload"] = payload
            return {
                "ok": True,
                "hits": [
                    {"video_path": "a.mp4", "start_sec": 1, "end_sec": 1, "score": 0.9, "frame_vector": [0.1, 0.2]},
                    {"video_path": "", "start_sec": 2, "end_sec": 2, "score": 0.8, "frame_vector": [0.3, 0.4]},
                    {"video_path": "b.mp4", "start_sec": 3, "end_sec": 3, "score": 0.4},
                ],
            }

        vectors = []
        with mock.patch("src.services.team_client_search._post_json", side_effect=fake_post):
            hits = run_team_client_search(
                server_url="http://192.168.1.2:8765",
                query_data="蓝发",
                is_text=True,
                collect_frame_vectors=vectors,
            )
        self.assertTrue(captured["payload"].get("include_frame_vectors"))
        self.assertEqual([hit.video_path for hit in hits], ["a.mp4", "b.mp4"])
        self.assertEqual(vectors, [[0.1, 0.2], None])


if __name__ == "__main__":
    unittest.main()
