import os
import sys
import tempfile
import types
import unittest
from unittest.mock import MagicMock, patch

try:
    import faiss as _real_faiss

    sys.modules["faiss"] = _real_faiss
except ImportError:
    sys.modules["faiss"] = types.SimpleNamespace()

import src.services  # noqa: F401
import src.storage  # noqa: F401

if "src.services.library_service" not in sys.modules:
    _fake_library_service = types.ModuleType("src.services.library_service")
    _fake_library_service.list_libraries = MagicMock(return_value={})
    # None = Lance unavailable → trust meta asset_state (see list_agent_videos).
    _fake_library_service._lance_indexed_video_ids = MagicMock(return_value=None)
    sys.modules["src.services.library_service"] = _fake_library_service
# Make ``src.services.library_service`` attribute-importable for unittest.mock.patch.
src.services.library_service = sys.modules["src.services.library_service"]
# Keep lazy imports used by agent_library_service from failing on the stub.
if not hasattr(src.services.library_service, "_lance_indexed_video_ids"):
    src.services.library_service._lance_indexed_video_ids = MagicMock(return_value=None)
if not hasattr(src.services.library_service, "list_libraries"):
    src.services.library_service.list_libraries = MagicMock(return_value={})

from types import SimpleNamespace

from src.services.clip_export_service import (
    execute_batch_export_clips,
    execute_export_clip,
    resolve_clip_window,
)
from src.utils import EXPORT_ENCODE_MODE_COPY, EXPORT_ENCODE_MODE_ORIGINAL, resolve_export_clip_window
from src.services.agent_library_service import list_agent_libraries, list_agent_library_videos, list_agent_videos


class AgentLibraryServiceTests(unittest.TestCase):
    @patch("src.services.agent_library_service.get_index_sync_status", return_value={"index_sync_in_progress": True, "index_sync_target_library_path": "D:/Anime"})
    @patch("src.storage.config_store.get_search_scope_mode", return_value="all")
    @patch("src.services.agent_library_service.get_search_index_schema_version", return_value=2)
    @patch("src.services.agent_library_service.list_library_search_index_summaries", return_value=[])
    @patch("src.services.agent_library_service.library_index_is_ready", return_value=False)
    @patch("src.storage.asset_store.load_model_metadata", return_value={})
    @patch("src.services.library_service.list_libraries")
    def test_list_agent_libraries(self, mock_list_libraries, *_mocks):
        mock_list_libraries.return_value = {
            "D:/Anime": {
                "index_state": "ready",
                "files": {
                    "ep01.mp4": {"vid": "v1", "asset_state": "ready"},
                    "ep02.mp4": {"vid": "v2", "asset_state": "missing_source"},
                },
            }
        }
        payload = list_agent_libraries()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["meta"]["count"], 1)
        lib = payload["libraries"][0]
        self.assertEqual(lib["library_path"], "D:/Anime")
        self.assertEqual(lib["display_name"], "Anime")
        self.assertEqual(lib["video_count_total"], 2)
        self.assertEqual(lib["video_count_indexed_ready"], 1)
        self.assertTrue(lib["sync_in_progress"])
        self.assertTrue(payload["meta"]["index_sync_in_progress"])

    @patch("src.services.library_service.list_libraries")
    def test_list_agent_library_videos_ready_only(self, mock_list_libraries):
        with tempfile.TemporaryDirectory() as lib_dir:
            ready_file = os.path.join(lib_dir, "keep.mp4")
            with open(ready_file, "wb") as handle:
                handle.write(b"0")
            mock_list_libraries.return_value = {
                lib_dir: {
                    "files": {
                        "keep.mp4": {"vid": "v1", "asset_state": "ready"},
                        "gone.mp4": {"vid": "v2", "asset_state": "ready"},
                    }
                }
            }
            payload = list_agent_library_videos(lib_dir, ready_only=True, limit=10, offset=0)
            self.assertTrue(payload["ok"])
            self.assertEqual(len(payload["videos"]), 1)
            self.assertEqual(payload["videos"][0]["video_path"], ready_file)

    @patch("src.services.library_service.list_libraries", return_value={})
    def test_list_agent_library_videos_unknown_library(self, _mock_libraries):
        with self.assertRaises(KeyError):
            list_agent_library_videos("D:/missing")

    @patch("src.services.library_service.list_libraries")
    def test_list_agent_videos_all_libraries(self, mock_list_libraries):
        with tempfile.TemporaryDirectory() as lib_a, tempfile.TemporaryDirectory() as lib_b:
            ready_a = os.path.join(lib_a, "a.mp4")
            ready_b = os.path.join(lib_b, "b.mp4")
            with open(ready_a, "wb") as handle:
                handle.write(b"0")
            with open(ready_b, "wb") as handle:
                handle.write(b"0")
            mock_list_libraries.return_value = {
                lib_a: {"files": {"a.mp4": {"vid": "v1", "asset_state": "ready"}}},
                lib_b: {"files": {"b.mp4": {"vid": "v2", "asset_state": "ready"}}},
            }
            payload = list_agent_videos(ready_only=True, limit=10, offset=0)
            self.assertTrue(payload["ok"])
            self.assertEqual(len(payload["videos"]), 2)
            self.assertEqual(payload["meta"]["libraries_scanned"], 2)
            self.assertNotIn("library_path", payload)
            paths = {row["video_path"] for row in payload["videos"]}
            self.assertEqual(paths, {ready_a, ready_b})
            for row in payload["videos"]:
                self.assertIn("library_path", row)
                self.assertIn("library_display_name", row)
                self.assertNotIn("has_evidence", row)

    @patch("src.services.library_service.list_libraries")
    def test_list_agent_videos_filter_q(self, mock_list_libraries):
        with tempfile.TemporaryDirectory() as lib_dir:
            ready_a = os.path.join(lib_dir, "ep01.mp4")
            ready_b = os.path.join(lib_dir, "ep03.mp4")
            with open(ready_a, "wb") as handle:
                handle.write(b"0")
            with open(ready_b, "wb") as handle:
                handle.write(b"0")
            mock_list_libraries.return_value = {
                lib_dir: {
                    "files": {
                        "ep01.mp4": {"vid": "v1", "asset_state": "ready"},
                        "ep03.mp4": {"vid": "v3", "asset_state": "ready"},
                    }
                }
            }
            payload = list_agent_videos(lib_dir, q="ep03", ready_only=True)
            self.assertEqual(len(payload["videos"]), 1)
            self.assertEqual(payload["videos"][0]["video_id"], "v3")

            payload = list_agent_videos(video_id="v1", ready_only=True)
            self.assertEqual(len(payload["videos"]), 1)
            self.assertEqual(payload["videos"][0]["video_path"], ready_a)

    @patch("src.services.library_service.list_libraries", return_value={})
    def test_list_agent_videos_unknown_video_id(self, _mock_libraries):
        with self.assertRaises(KeyError):
            list_agent_videos(video_id="missing")

    @patch("src.services.library_service.list_libraries")
    def test_list_agent_videos_pages_without_materializing_all(self, mock_list_libraries):
        with tempfile.TemporaryDirectory() as lib_dir:
            files = {}
            for index in range(5):
                name = f"v{index}.mp4"
                path = os.path.join(lib_dir, name)
                with open(path, "wb") as handle:
                    handle.write(b"0")
                files[name] = {"vid": f"id{index}", "asset_state": "ready"}
            mock_list_libraries.return_value = {lib_dir: {"files": files}}
            page = list_agent_videos(ready_only=True, limit=2, offset=2)
            self.assertEqual(page["meta"]["total_listed"], 5)
            self.assertEqual(page["meta"]["returned"], 2)
            self.assertEqual([row["video_id"] for row in page["videos"]], ["id2", "id3"])


class AgentClipServiceTests(unittest.TestCase):
    def test_resolve_clip_window_with_end(self):
        clip_start, clip_duration = resolve_clip_window(
            "D:/a.mp4",
            10.0,
            end_sec=15.0,
            encode_mode=EXPORT_ENCODE_MODE_ORIGINAL,
        )
        self.assertEqual(clip_start, 10.0)
        self.assertEqual(clip_duration, 5.0)

    def test_resolve_clip_window_copy_extends_range(self):
        config = {
            "preview_seconds": 6,
            "export_copy_extra_sec": 4,
            "export_copy_margin_sec": 2.0,
        }
        clip_start, clip_duration = resolve_clip_window(
            "D:/a.mp4",
            10.0,
            end_sec=15.0,
            config=config,
            encode_mode=EXPORT_ENCODE_MODE_COPY,
        )
        self.assertEqual(clip_start, 8.0)
        self.assertEqual(clip_duration, 9.0)

    def test_resolve_export_clip_window_copy_center_extra(self):
        config = {"preview_seconds": 6, "export_copy_extra_sec": 4, "export_copy_margin_sec": 2.0}
        clip_start, clip_duration = resolve_export_clip_window(
            "D:/a.mp4",
            10.0,
            config=config,
            encode_mode=EXPORT_ENCODE_MODE_COPY,
        )
        self.assertEqual(clip_duration, 10.0)

    @patch("src.services.clip_export_service.output_path_allowed", return_value=True)
    @patch("src.utils.has_ffmpeg", return_value=True)
    @patch("src.services.clip_export_service.export_original_clip")
    @patch("src.utils.get_video_duration_seconds", return_value=100.0)
    def test_execute_export_clip(self, _duration, mock_export, _ffmpeg, _allowed):
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "src.mp4")
            output = os.path.join(tmp, "out.mp4")
            with open(source, "wb") as handle:
                handle.write(b"0")
            mock_export.return_value = type("R", (), {"returncode": 0, "stderr": b""})()
            payload = execute_export_clip(
                video_path=source,
                start_sec=1.0,
                end_sec=4.0,
                output_path=output,
            )
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["output_path"], output)
            self.assertEqual(payload["encode_mode"], "copy")
            self.assertNotIn("actual_duration_sec", payload)
            mock_export.assert_called_once()
            self.assertEqual(mock_export.call_args.kwargs.get("encode_mode"), "copy")

    @patch("src.media.probe.get_video_duration_seconds", return_value=16.28)
    @patch("src.services.clip_export_service.output_path_allowed", return_value=True)
    @patch("src.utils.has_ffmpeg", return_value=True)
    @patch("src.services.clip_export_service.export_original_clip")
    @patch("src.utils.get_video_duration_seconds", return_value=100.0)
    def test_copy_export_reports_the_file_duration(self, _duration, mock_export, _ffmpeg, _allowed, _probe):
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "src.mp4")
            output = os.path.join(tmp, "out.mp4")
            with open(source, "wb") as handle:
                handle.write(b"0")
            with open(output, "wb") as handle:
                handle.write(b"x" * 64)
            mock_export.return_value = type("R", (), {"returncode": 0, "stderr": b""})()
            payload = execute_export_clip(
                video_path=source,
                start_sec=1300.0,
                end_sec=1306.0,
                output_path=output,
                encode_mode="copy",
                config={"export_copy_margin_sec": 2.0, "export_copy_extra_sec": 4},
            )
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["duration_sec"], 10.0)
        self.assertEqual(payload["actual_duration_sec"], 16.28)

    @patch("src.services.clip_export_service.output_path_allowed", return_value=True)
    @patch("src.utils.has_ffmpeg", return_value=True)
    @patch("src.services.clip_export_service.export_original_clip")
    @patch("src.services.clip_export_service.resolve_clip_window", return_value=(10.0, 6.0))
    def test_execute_agent_export_clip_frame_point(self, mock_window, mock_export, _ffmpeg, _allowed):
        mock_export.return_value = type("R", (), {"returncode": 0, "stderr": b""})()
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "src.mp4")
            output = os.path.join(tmp, "out.mp4")
            with open(source, "wb") as handle:
                handle.write(b"0")
            payload = execute_export_clip(
                video_path=source,
                start_sec=12.0,
                end_sec=12.0,
                output_path=output,
                encode_mode="copy",
            )
        self.assertTrue(payload["ok"])
        mock_window.assert_called_once()
        self.assertIsNone(mock_window.call_args.kwargs.get("end_sec"))

    @patch("src.services.clip_export_service.output_path_allowed", return_value=True)
    @patch("src.utils.has_ffmpeg", return_value=True)
    @patch("src.services.clip_export_service.execute_export_clip")
    def test_execute_batch_export_clips(self, mock_export, _ffmpeg, _allowed):
        mock_export.side_effect = lambda **kwargs: {
            "output_path": kwargs["output_path"],
            "client_request_id": kwargs.get("client_request_id"),
        }
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "src.mp4")
            with open(source, "wb") as handle:
                handle.write(b"0")
            body = SimpleNamespace(
                encode_mode="copy",
                silent=None,
                continue_on_error=True,
                items=[
                    SimpleNamespace(
                        client_request_id="a",
                        video_path=source,
                        start_sec=1.0,
                        end_sec=4.0,
                        output_path=os.path.join(tmp, "a.mp4"),
                        encode_mode=None,
                        silent=None,
                    ),
                    SimpleNamespace(
                        client_request_id="b",
                        video_path=source,
                        start_sec=5.0,
                        end_sec=8.0,
                        output_path=os.path.join(tmp, "b.mp4"),
                        encode_mode=None,
                        silent=None,
                    ),
                ],
            )
            payload = execute_batch_export_clips(body)
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["meta"]["succeeded"], 2)
            self.assertEqual(len(payload["results"]), 2)
            self.assertEqual(mock_export.call_count, 2)
            self.assertFalse(payload["meta"]["stopped"])

    @patch("src.services.clip_export_service.output_path_allowed", return_value=True)
    @patch("src.utils.has_ffmpeg", return_value=True)
    @patch("src.services.clip_export_service.execute_export_clip")
    def test_execute_batch_export_stops_before_remaining_clips(self, mock_export, _ffmpeg, _allowed):
        def side_effect(**kwargs):
            return {"ok": True, "output_path": kwargs["output_path"]}

        mock_export.side_effect = side_effect
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "src.mp4")
            with open(source, "wb") as handle:
                handle.write(b"0")
            items = [
                SimpleNamespace(
                    client_request_id="a",
                    video_path=source,
                    start_sec=1.0,
                    end_sec=4.0,
                    output_path=os.path.join(tmp, "a.mp4"),
                    encode_mode=None,
                    silent=None,
                ),
                SimpleNamespace(
                    client_request_id="b",
                    video_path=source,
                    start_sec=5.0,
                    end_sec=8.0,
                    output_path=os.path.join(tmp, "b.mp4"),
                    encode_mode=None,
                    silent=None,
                ),
            ]
            stopped = execute_batch_export_clips(
                SimpleNamespace(encode_mode="copy", silent=None, continue_on_error=True, items=items),
                should_stop=lambda: True,
            )
            self.assertFalse(stopped["ok"])
            self.assertTrue(stopped["meta"]["stopped"])
            self.assertEqual(stopped["meta"]["succeeded"], 0)
            self.assertEqual(mock_export.call_count, 0)

            mock_export.reset_mock()
            calls = {"n": 0}

            def stop_after_first():
                return calls["n"] >= 1

            def counting(**kwargs):
                calls["n"] += 1
                return {"ok": True, "output_path": kwargs["output_path"]}

            mock_export.side_effect = counting
            partial = execute_batch_export_clips(
                SimpleNamespace(encode_mode="copy", silent=None, continue_on_error=False, items=items),
                should_stop=stop_after_first,
            )
            self.assertTrue(partial["meta"]["stopped"])
            self.assertEqual(partial["meta"]["succeeded"], 1)
            self.assertEqual(mock_export.call_count, 1)

    @patch("src.services.clip_export_service.output_path_allowed", return_value=True)
    @patch("src.utils.has_ffmpeg", return_value=True)
    @patch("src.services.clip_export_service.execute_export_clip")
    def test_execute_agent_batch_export_clips_partial_failure(self, mock_export, _ffmpeg, _allowed):
        def side_effect(**kwargs):
            if kwargs.get("start_sec") == 5.0:
                raise ValueError("bad range")
            return {"ok": True, "output_path": kwargs["output_path"]}

        mock_export.side_effect = side_effect
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "src.mp4")
            with open(source, "wb") as handle:
                handle.write(b"0")
            body = SimpleNamespace(
                encode_mode=None,
                silent=None,
                continue_on_error=True,
                items=[
                    SimpleNamespace(
                        client_request_id=None,
                        video_path=source,
                        start_sec=1.0,
                        end_sec=4.0,
                        output_path=os.path.join(tmp, "a.mp4"),
                        encode_mode=None,
                        silent=None,
                    ),
                    SimpleNamespace(
                        client_request_id=None,
                        video_path=source,
                        start_sec=5.0,
                        end_sec=4.0,
                        output_path=os.path.join(tmp, "b.mp4"),
                        encode_mode=None,
                        silent=None,
                    ),
                ],
            )
            payload = execute_batch_export_clips(body)
            self.assertFalse(payload["ok"])
            self.assertEqual(payload["meta"]["succeeded"], 1)
            self.assertEqual(payload["meta"]["failed"], 1)
            self.assertFalse(payload["results"][1]["ok"])

    @patch("src.services.clip_export_service.output_path_allowed", return_value=False)
    def test_execute_agent_export_clip_rejects_library_output(self, _allowed):
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "src.mp4")
            with open(source, "wb") as handle:
                handle.write(b"0")
            with self.assertRaises(ValueError):
                execute_export_clip(
                    video_path=source,
                    start_sec=1.0,
                    end_sec=4.0,
                    output_path=os.path.join("D:/Lib", "out.mp4"),
                )


if __name__ == "__main__":
    unittest.main()
