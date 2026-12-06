import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from src.services.agent_index_sync import AgentIndexSyncRejected
from src.services.agent_subtitle_sync import (
    execute_agent_add_subtitle_library,
    execute_agent_include_subtitle_videos,
    execute_agent_subtitle_refresh,
    execute_agent_subtitle_sync,
    register_agent_subtitle_refresh_handler,
    register_agent_subtitle_sync_handler,
    unregister_agent_subtitle_refresh_handler,
    unregister_agent_subtitle_sync_handler,
)


class AgentSubtitleSyncServiceTests(unittest.TestCase):
    def tearDown(self):
        unregister_agent_subtitle_sync_handler(getattr(self, "_handler", None))
        unregister_agent_subtitle_refresh_handler(getattr(self, "_refresh", None))

    def test_unknown_library_is_rejected(self):
        with patch("src.services.subtitle_library_service.list_subtitle_libraries", return_value={"D:/Anime": {}}):
            with patch("src.services.team_mode_service.is_team_client_mode", return_value=False):
                with self.assertRaises(AgentIndexSyncRejected) as caught:
                    execute_agent_subtitle_sync("D:/Other")
        self.assertEqual(caught.exception.status_code, 400)
        self.assertEqual(caught.exception.code, "unknown_library")

    def test_syncs_the_matching_library(self):
        seen = {}

        def handler(paths, video_ids=None, video_paths=None):
            seen["paths"] = list(paths)
            seen["video_ids"] = video_ids
            seen["video_paths"] = video_paths
            return {"accepted": True, "reason": "started", "library_paths": list(paths)}

        self._handler = handler
        register_agent_subtitle_sync_handler(handler)
        with patch("src.services.subtitle_library_service.list_subtitle_libraries", return_value={"D:/Anime": {}}):
            with patch("src.services.team_mode_service.is_team_client_mode", return_value=False):
                payload = execute_agent_subtitle_sync("d:/anime")
        self.assertTrue(payload["accepted"])
        self.assertEqual(payload["library_kind"], "subtitle")
        self.assertEqual(seen["paths"], ["D:/Anime"])
        self.assertIsNone(seen["video_ids"])

    def test_unknown_video_is_rejected(self):
        with patch("src.services.subtitle_library_service.list_subtitle_libraries", return_value={"D:/Anime": {}}):
            with patch(
                "src.services.subtitle_library_service.list_subtitle_library_video_entries",
                return_value=[],
            ):
                with patch("src.services.team_mode_service.is_team_client_mode", return_value=False):
                    with self.assertRaises(AgentIndexSyncRejected) as caught:
                        execute_agent_subtitle_sync(video_ids=["missing"])
        self.assertEqual(caught.exception.code, "unknown_video")

    def test_desktop_unavailable_without_a_window(self):
        with patch("src.services.subtitle_library_service.list_subtitle_libraries", return_value={"D:/Anime": {}}):
            with patch("src.services.team_mode_service.is_team_client_mode", return_value=False):
                with self.assertRaises(AgentIndexSyncRejected) as caught:
                    execute_agent_subtitle_sync(None)
        self.assertEqual(caught.exception.code, "desktop_unavailable")

    def test_refresh_hands_the_library_to_the_desktop(self):
        seen = {}

        def handler(paths):
            seen["paths"] = list(paths)
            return {"accepted": True, "reason": "started", "library_paths": list(paths)}

        self._refresh = handler
        register_agent_subtitle_refresh_handler(handler)
        with patch("src.services.subtitle_library_service.list_subtitle_libraries", return_value={"D:/Anime": {}}):
            with patch("src.services.team_mode_service.is_team_client_mode", return_value=False):
                payload = execute_agent_subtitle_refresh("D:/Anime")
        self.assertTrue(payload["accepted"])
        self.assertEqual(payload["library_kind"], "subtitle")
        self.assertEqual(seen["paths"], ["D:/Anime"])

    def test_add_rejects_a_path_that_is_not_a_folder(self):
        with patch("src.services.team_mode_service.is_team_client_mode", return_value=False):
            with self.assertRaises(AgentIndexSyncRejected) as caught:
                execute_agent_add_subtitle_library("D:/missing-folder")
        self.assertEqual(caught.exception.code, "invalid_library_path")

    def test_include_rejects_a_missing_file_without_starting_extract(self):
        with patch("src.services.subtitle_library_service.list_subtitle_libraries", return_value={}):
            with patch(
                "src.services.subtitle_library_service.list_subtitle_library_video_entries",
                return_value=[],
            ):
                with patch("src.services.team_mode_service.is_team_client_mode", return_value=False):
                    payload = execute_agent_include_subtitle_videos(["D:/missing-file.mp4"])
        self.assertFalse(payload["accepted"])
        self.assertEqual(payload["reason"], "rejected")
        self.assertEqual(payload["library_kind"], "subtitle")
        self.assertEqual(payload["rejected"][0]["reason"], "invalid_video_path")


class AgentSubtitleSyncRouteTests(unittest.TestCase):
    def test_route_returns_503_when_desktop_is_not_registered(self):
        from src.web.agent_api import AgentApiService

        client = TestClient(AgentApiService(host="127.0.0.1", port=8765).app)
        with patch("src.services.subtitle_library_service.list_subtitle_libraries", return_value={"D:/Anime": {}}):
            with patch("src.services.team_mode_service.is_team_client_mode", return_value=False):
                response = client.post("/api/v1/subtitle-libraries/sync", json={})
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"]["code"], "desktop_unavailable")
