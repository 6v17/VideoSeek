import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np

from src.core.understanding.pipeline import UnderstandingPipeline
from src.domain.evidence_bundle import validate_evidence_bundle
from src.services.understanding_service import (
    CaptionConcurrencyController,
    build_evidence_bundle_payload,
    chunk_payload_has_evidence,
    generate_evidence_for_video,
    resolve_video_context,
    write_evidence_bundle,
)


PROFILE_MANIFEST = {
    "kind": "understanding_profile",
    "manifest_version": 1,
    "id": "vision_baseline_v1",
    "display_name": "视觉基础版",
    "install_relpath": "profiles/vision_baseline_v1",
    "requires": {
        "components": [
            "vision/image_caption/qwen3-vl-remote",
        ]
    },
    "pipeline": [
        {
            "step": "image_caption",
            "component": "vision/image_caption/qwen3-vl-remote",
            "enabled": True,
        },
    ],
    "defaults": {"keyframe_strategy": "midpoint"},
}


class UnderstandingPipelineTests(unittest.TestCase):
    def test_run_chunk_uses_shared_keyframe_for_all_steps(self):
        frame = np.zeros((120, 160, 3), dtype=np.uint8)
        fake_caption = MagicMock()
        fake_caption.infer.return_value = {"text": "a person standing"}

        pipeline = UnderstandingPipeline(PROFILE_MANIFEST, output_mode="tags")
        with (
            patch("src.core.understanding.pipeline.get_single_thumbnail", return_value=frame) as mock_thumb,
            patch("src.core.understanding.pipeline.is_component_installed", return_value=True),
            patch.object(pipeline, "_get_component", return_value=fake_caption),
        ):
            result = pipeline.run_chunk(
                video_path="D:/Videos/demo.mp4",
                chunk={"start": 0.0, "end": 4.0},
                chunk_index=0,
            )

        mock_thumb.assert_called_once_with("D:/Videos/demo.mp4", 2.0)
        self.assertAlmostEqual(result["sample"]["timestamp_sec"], 2.0)
        self.assertEqual(result["sample"]["strategy"], "midpoint")
        self.assertNotIn("object_detection", result["evidence"]["vision"])
        self.assertEqual(result["evidence"]["vision"]["image_caption"]["text"], "a person standing")
        fake_caption.infer.assert_called_once()


    def test_run_video_chunks_invokes_chunk_callback(self):
        pipeline = UnderstandingPipeline(PROFILE_MANIFEST)
        seen = []

        def _fake_run_chunk(**kwargs):
            return {
                "chunk_index": kwargs["chunk_index"],
                "start_sec": float(kwargs["chunk"].get("start", 0.0)),
                "end_sec": float(kwargs["chunk"].get("end", 0.0)),
                "sample": {"timestamp_sec": 1.0, "strategy": "midpoint"},
                "evidence": {"vision": {}, "audio": {}},
            }

        chunks = [{"start": 0.0, "end": 2.0}, {"start": 2.0, "end": 4.0}]
        with patch.object(pipeline, "run_chunk", side_effect=_fake_run_chunk):
            results = pipeline.run_video_chunks(
                video_path="D:/Videos/demo.mp4",
                chunks=chunks,
                chunk_completed_callback=lambda index, total, payload: seen.append((index, total)),
            )

        self.assertEqual(len(results), 2)
        self.assertEqual(seen, [(0, 2), (1, 2)])


class UnderstandingServiceTests(unittest.TestCase):
    def test_resolve_video_context_from_meta(self):
        meta = {
            "libraries": {
                "D:/Videos/AnimeS1": {
                    "files": {
                        "ep01.mp4": {"vid": "abc123", "asset_state": "ready"},
                    }
                }
            }
        }
        config = {"meta_file": "D:/VideoSeek/data/meta.json"}
        with (
            patch("src.services.understanding_service.load_model_metadata", return_value=meta),
            patch("src.services.understanding_service.os.path.isfile", return_value=True),
        ):
            context = resolve_video_context("abc123", config=config, probe_duration=False)

        self.assertEqual(context["video_id"], "abc123")
        self.assertEqual(context["video_path"], os.path.normpath("D:/Videos/AnimeS1/ep01.mp4"))
        self.assertEqual(context["video_rel_path"], "ep01.mp4")
        self.assertEqual(context["library_path"], os.path.normpath("D:/Videos/AnimeS1"))

    def test_resolve_video_context_prefers_existing_file_after_rename(self):
        meta = {
            "libraries": {
                "D:/Videos/AnimeS1": {
                    "files": {
                        "old.mp4": {"vid": "abc123", "asset_state": "ready"},
                        "renamed.mp4": {"vid": "abc123", "asset_state": "ready"},
                    }
                }
            }
        }
        living = os.path.normpath("D:/Videos/AnimeS1/renamed.mp4")
        missing = os.path.normpath("D:/Videos/AnimeS1/old.mp4")

        def fake_isfile(path):
            return os.path.normcase(os.path.normpath(path)) == os.path.normcase(living)

        with (
            patch("src.services.understanding_service.load_model_metadata", return_value=meta),
            patch("src.services.understanding_service.os.path.isfile", side_effect=fake_isfile),
        ):
            context = resolve_video_context("abc123", config={"meta_file": "x"}, probe_duration=False)

        self.assertEqual(context["video_path"], living)
        self.assertEqual(context["video_rel_path"], "renamed.mp4")
        self.assertTrue(context["source_exists"])
        self.assertNotEqual(context["video_path"], missing)

    def test_resolve_current_media_path_skips_missing_stored_file(self):
        from src.services.understanding_service import resolve_current_media_path

        with tempfile.TemporaryDirectory() as tmp:
            living = os.path.join(tmp, "new.mp4")
            Path(living).write_bytes(b"x")
            stale = os.path.join(tmp, "old.mp4")
            with patch(
                "src.services.understanding_service.resolve_video_context",
                return_value={"video_path": living, "source_exists": True},
            ):
                resolved = resolve_current_media_path("vid", stored=stale)
            self.assertEqual(os.path.normcase(resolved), os.path.normcase(living))

    def test_collapse_duplicate_ready_video_entries_drops_missing_path(self):
        from src.services.understanding_service import _collapse_duplicate_ready_video_entries

        with tempfile.TemporaryDirectory() as tmp:
            living = os.path.join(tmp, "new.mp4")
            Path(living).write_bytes(b"x")
            entries = [
                {
                    "library_path": tmp,
                    "video_rel_path": "old.mp4",
                    "video_id": "vid",
                    "video_path": os.path.join(tmp, "old.mp4"),
                },
                {
                    "library_path": tmp,
                    "video_rel_path": "new.mp4",
                    "video_id": "vid",
                    "video_path": living,
                },
            ]
            collapsed = _collapse_duplicate_ready_video_entries(entries)
        self.assertEqual(len(collapsed), 1)
        self.assertEqual(collapsed[0]["video_rel_path"], "new.mp4")

    def test_build_and_write_evidence_bundle(self):
        video_context = {
            "video_id": "abc123",
            "video_path": "D:/Videos/AnimeS1/ep01.mp4",
            "video_rel_path": "ep01.mp4",
            "library_path": "D:/Videos/AnimeS1",
            "duration_sec": 10.0,
            "source_exists": True,
        }
        chunks = [{"start": 0.0, "end": 5.0}, {"start": 5.0, "end": 10.0}]
        fake_pipeline = MagicMock()
        fake_pipeline.run_video_chunks.return_value = [
            {
                "chunk_index": 0,
                "start_sec": 0.0,
                "end_sec": 5.0,
                "sample": {"timestamp_sec": 2.5, "strategy": "midpoint"},
                "evidence": {"vision": {}, "audio": {}},
            }
        ]
        fake_pipeline.component_map.return_value = {
            "image_caption": "vision/image_caption/qwen3-vl-remote",
        }
        fake_pipeline.keyframe_strategy = "midpoint"
        fake_pipeline.close = MagicMock()

        config = {
            "models": {
                "active_profile": "clip_onnx_default",
                "profiles": [
                    {
                        "id": "clip_onnx_default",
                        "provider": "clip_onnx",
                        "runtime": {"model_variant": "vit-base-patch32"},
                    }
                ],
            }
        }

        with (
            patch("src.services.understanding_service.UnderstandingPipeline", return_value=fake_pipeline),
            patch(
                "src.services.understanding_service.get_active_embedding_spec",
                return_value={"model_id": "clip_onnx_default", "provider": "clip_onnx"},
            ),
            patch(
                "src.services.understanding_service.get_active_model_profile",
                return_value={
                    "id": "clip_onnx_default",
                    "provider": "clip_onnx",
                    "runtime": {"model_variant": "vit-base-patch32"},
                },
            ),
        ):
            payload = build_evidence_bundle_payload(
                video_context=video_context,
                chunks=chunks,
                profile_manifest=PROFILE_MANIFEST,
                profile_id="vision_baseline_v1",
                config=config,
            )

        bundle = validate_evidence_bundle(payload)
        self.assertEqual(bundle.video.video_id, "abc123")
        self.assertEqual(bundle.provenance.understanding_profile_id, "vision_baseline_v1")
        self.assertEqual(len(bundle.chunks), 1)
        self.assertIsNone(bundle.summary)

        with tempfile.TemporaryDirectory() as temp_dir:
            evidence_path = os.path.join(temp_dir, "data", "evidence", "tags", "abc123.json")
            with patch(
                "src.services.understanding_service.get_evidence_path",
                return_value=evidence_path,
            ):
                written_path = write_evidence_bundle(
                    "abc123", payload, config={"data_root": temp_dir}, mode="tags"
                )
            self.assertEqual(written_path, evidence_path)
            self.assertTrue(os.path.isfile(evidence_path))
            loaded = json.loads(Path(evidence_path).read_text(encoding="utf-8"))
            validate_evidence_bundle(loaded)
            self.assertEqual(loaded["provenance"].get("understanding_mode"), "tags")

    def test_list_local_evidence_details_reads_provenance(self):
        from src.services.understanding_service import list_local_evidence_details

        evidence_payload = {
            "schema_version": 1,
            "video": {
                "video_id": "vid001",
                "video_path": "D:/lib/a.mp4",
                "video_rel_path": "a.mp4",
                "library_path": "D:/lib",
                "source_exists": True,
            },
            "provenance": {
                "understanding_profile_id": "vision_baseline_v1",
                "components": {
                    "image_caption": "vision/image_caption/qwen3-vl-remote",
                },
                "chunk_source": {
                    "search_profile_id": "clip_default",
                    "search_provider": "clip_onnx",
                    "search_variant": "vit-base-patch32",
                },
                "keyframe_strategy": "midpoint",
                "generated_at": "2026-06-23T12:00:00Z",
            },
            "chunks": [{"chunk_index": 0, "start_sec": 0.0, "end_sec": 1.0, "sample": {"timestamp_sec": 0.5, "strategy": "midpoint"}, "evidence": {"vision": {}, "audio": {}}}],
        }
        vector_detail = {
            "entries": [
                {
                    "library_path": "D:/lib",
                    "video_rel_path": "a.mp4",
                    "video_id": "vid001",
                    "source_exists": True,
                    "asset_state": "ready",
                },
                {
                    "library_path": "D:/lib",
                    "video_rel_path": "b.mp4",
                    "video_id": "vid002",
                    "source_exists": True,
                    "asset_state": "ready",
                },
            ]
        }

        with tempfile.TemporaryDirectory() as temp_dir:
            evidence_dir = os.path.join(temp_dir, "data", "evidence", "tags")
            os.makedirs(evidence_dir, exist_ok=True)
            evidence_path = os.path.join(evidence_dir, "vid001.json")
            Path(evidence_path).write_text(json.dumps(evidence_payload), encoding="utf-8")
            with patch("src.services.library_service.list_local_vector_details", return_value=vector_detail), patch(
                "src.services.understanding_service.get_evidence_tags_dir",
                return_value=evidence_dir,
            ), patch(
                "src.services.understanding_service.get_evidence_summaries_dir",
                return_value=os.path.join(temp_dir, "data", "evidence", "summaries"),
            ), patch(
                "src.services.understanding_service.get_evidence_videos_dir",
                return_value=os.path.join(temp_dir, "data", "evidence", "videos"),
            ), patch(
                "src.services.understanding_service.get_evidence_root",
                return_value=os.path.join(temp_dir, "data", "evidence"),
            ):
                detail = list_local_evidence_details(config={"data_root": temp_dir})

        self.assertEqual(detail["total_entries"], 1)
        self.assertEqual(detail["evidence_count"], 1)
        entry = detail["entries"][0]
        self.assertEqual(entry["caption_model"], "qwen3-vl-remote")
        self.assertEqual(entry["other_models"], "")
        self.assertEqual(entry["clip_model"], "vit-base-patch32")
        self.assertEqual(entry["chunk_count"], 1)
        self.assertEqual(entry["evidence_state"], "ready")
        self.assertEqual(entry["evidence_store"], "tags")

    def test_delete_and_clear_evidence_files(self):
        from src.services.understanding_service import clear_all_evidence, delete_evidence_for_video

        with tempfile.TemporaryDirectory() as temp_dir:
            tags_dir = os.path.join(temp_dir, "data", "evidence", "tags")
            summaries_dir = os.path.join(temp_dir, "data", "evidence", "summaries")
            motion_dir = os.path.join(temp_dir, "data", "evidence", "motion")
            videos_dir = os.path.join(temp_dir, "data", "evidence", "videos")
            os.makedirs(tags_dir, exist_ok=True)
            os.makedirs(summaries_dir, exist_ok=True)
            os.makedirs(motion_dir, exist_ok=True)
            os.makedirs(videos_dir, exist_ok=True)
            first_path = os.path.join(tags_dir, "vid001.json")
            first_tmp = f"{first_path}.tmp"
            second_path = os.path.join(summaries_dir, "vid002.json")
            motion_path = os.path.join(motion_dir, "vid003.json")
            Path(first_path).write_text("{}", encoding="utf-8")
            Path(first_tmp).write_text("{}", encoding="utf-8")
            Path(second_path).write_text("{}", encoding="utf-8")
            Path(motion_path).write_text("{}", encoding="utf-8")
            config = {"data_root": temp_dir}
            with patch(
                "src.services.understanding_service.iter_evidence_candidate_paths",
                side_effect=lambda video_id, config=None, mode=None: [
                    os.path.join(tags_dir, f"{video_id}.json"),
                    os.path.join(summaries_dir, f"{video_id}.json"),
                    os.path.join(motion_dir, f"{video_id}.json"),
                    os.path.join(videos_dir, f"{video_id}.json"),
                ],
            ), patch(
                "src.services.understanding_service.get_evidence_tags_dir",
                return_value=tags_dir,
            ), patch(
                "src.services.understanding_service.get_evidence_summaries_dir",
                return_value=summaries_dir,
            ), patch(
                "src.services.understanding_service.get_evidence_motion_dir",
                return_value=motion_dir,
            ), patch(
                "src.services.understanding_service.get_evidence_videos_dir",
                return_value=videos_dir,
            ), patch(
                "src.services.understanding_service.get_evidence_root",
                return_value=os.path.dirname(tags_dir),
            ):
                self.assertTrue(delete_evidence_for_video("vid001", config=config))
                self.assertFalse(os.path.isfile(first_path))
                self.assertFalse(os.path.isfile(first_tmp))
                cleared = clear_all_evidence(config=config)
            self.assertEqual(cleared["deleted_count"], 2)
            self.assertFalse(os.path.isfile(second_path))
            self.assertFalse(os.path.isfile(motion_path))

    def test_generate_evidence_for_video_checkpoints_and_resumes(self):
        video_context = {
            "video_id": "abc123",
            "video_path": "D:/Videos/AnimeS1/ep01.mp4",
            "video_rel_path": "ep01.mp4",
            "library_path": "D:/Videos/AnimeS1",
            "duration_sec": 4.0,
            "source_exists": True,
        }
        chunks = [{"start": 0.0, "end": 2.0}, {"start": 2.0, "end": 4.0}]
        saved_chunk = {
            "chunk_index": 0,
            "start_sec": 0.0,
            "end_sec": 2.0,
            "sample": {"timestamp_sec": 1.0, "strategy": "midpoint"},
            "evidence": {
                "vision": {
                    "image_caption": {"source": "vision/image_caption/qwen3-vl-remote", "text": "saved segment"},
                },
                "audio": {},
            },
        }
        generated_chunk = {
            "chunk_index": 1,
            "start_sec": 2.0,
            "end_sec": 4.0,
            "sample": {"timestamp_sec": 3.0, "strategy": "midpoint"},
            "evidence": {
                "vision": {
                    "image_caption": {"source": "vision/image_caption/qwen3-vl-remote", "text": "new segment"},
                },
                "audio": {},
            },
        }
        fake_pipeline = MagicMock()
        fake_pipeline.run_chunk.return_value = generated_chunk
        fake_pipeline.component_map.return_value = {
            "image_caption": "vision/image_caption/qwen3-vl-remote",
        }
        fake_pipeline.keyframe_strategy = "midpoint"
        fake_pipeline.close = MagicMock()

        config = {
            "data_root": "D:/VideoSeek/data",
            "models": {
                "active_profile": "clip_onnx_default",
                "profiles": [
                    {
                        "id": "clip_onnx_default",
                        "provider": "clip_onnx",
                        "runtime": {"model_variant": "vit-base-patch32"},
                    }
                ],
            },
        }
        existing_bundle = {
            "schema_version": 1,
            "video": video_context,
            "provenance": {
                "understanding_profile_id": "vision_baseline_v1",
                "components": fake_pipeline.component_map.return_value,
                "chunk_source": {
                    "search_profile_id": "clip_onnx_default",
                    "search_provider": "clip_onnx",
                    "search_variant": "vit-base-patch32",
                },
                "keyframe_strategy": "midpoint",
                "generated_at": "2026-06-26T10:00:00Z",
            },
            "chunks": [saved_chunk],
        }

        with tempfile.TemporaryDirectory() as temp_dir:
            evidence_path = os.path.join(temp_dir, "data", "evidence", "videos", "abc123.json")
            os.makedirs(os.path.dirname(evidence_path), exist_ok=True)
            config["data_root"] = temp_dir
            written_paths: list[str] = []

            def _capture_write(path, payload):
                os.makedirs(os.path.dirname(path), exist_ok=True)
                Path(path).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
                written_paths.append(str(path))

            with (
                patch(
                    "src.services.understanding_service.get_understanding_resource_status",
                    return_value={"understanding_ready": True, "missing_components": []},
                ),
                patch("src.services.understanding_service.resolve_video_context", return_value=video_context),
                patch("src.services.indexing_service.load_video_chunks_by_id", return_value=chunks),
                patch(
                    "src.services.understanding_service.get_active_understanding_profile",
                    return_value={"id": "vision_baseline_v1", "manifest": PROFILE_MANIFEST},
                ),
                patch("src.services.understanding_service.UnderstandingPipeline", return_value=fake_pipeline),
                patch("src.services.understanding_service.load_evidence_bundle", return_value=existing_bundle),
                patch("src.services.understanding_service.get_evidence_path", return_value=evidence_path),
                patch(
                    "src.services.understanding_service.get_active_embedding_spec",
                    return_value={"model_id": "clip_onnx_default", "provider": "clip_onnx"},
                ),
                patch(
                    "src.services.understanding_service.get_active_model_profile",
                    return_value={
                        "id": "clip_onnx_default",
                        "provider": "clip_onnx",
                        "runtime": {"model_variant": "vit-base-patch32"},
                    },
                ),
                patch("src.services.understanding_service._atomic_write_json", side_effect=_capture_write),
            ):
                result = generate_evidence_for_video("abc123", config=config)

            self.assertFalse(result.get("stopped"))
            self.assertEqual(result.get("chunk_count"), 2)
            self.assertEqual(result.get("resumed_from"), 1)
            fake_pipeline.run_chunk.assert_called_once()
            self.assertTrue(written_paths)
            loaded = json.loads(Path(written_paths[-1]).read_text(encoding="utf-8"))
            self.assertEqual(loaded["provenance"]["generation_status"], "completed")
            self.assertEqual(len(loaded["chunks"]), 2)
            self.assertTrue(chunk_payload_has_evidence(loaded["chunks"][0]))
            self.assertNotIn("summary", loaded)

    def test_generate_evidence_force_refreshes_one_chunk_and_keeps_the_other(self):
        video_context = {
            "video_id": "abc123",
            "video_path": "D:/Videos/AnimeS1/ep01.mp4",
            "video_rel_path": "ep01.mp4",
            "library_path": "D:/Videos/AnimeS1",
            "duration_sec": 4.0,
            "source_exists": True,
        }
        chunks = [{"start": 0.0, "end": 2.0}, {"start": 2.0, "end": 4.0}]

        def chunk_payload(index, start, end, text):
            return {
                "chunk_index": index,
                "start_sec": start,
                "end_sec": end,
                "sample": {"timestamp_sec": (start + end) / 2.0, "strategy": "midpoint"},
                "evidence": {
                    "vision": {
                        "image_caption": {"source": "vision/image_caption/qwen3-vl-remote", "text": text},
                    },
                    "audio": {},
                },
            }

        saved_chunk_0 = chunk_payload(0, 0.0, 2.0, "old zero")
        saved_chunk_1 = chunk_payload(1, 2.0, 4.0, "old one")
        refreshed_chunk_0 = chunk_payload(0, 0.0, 2.0, "new zero")
        fake_pipeline = MagicMock()
        fake_pipeline.run_chunk.side_effect = lambda **kwargs: refreshed_chunk_0
        fake_pipeline.component_map.return_value = {
            "image_caption": "vision/image_caption/qwen3-vl-remote",
        }
        fake_pipeline.keyframe_strategy = "midpoint"
        fake_pipeline.close = MagicMock()
        config = {
            "data_root": "D:/VideoSeek/data",
            "understanding": {"remote_vlm": {"understanding_mode": "motion"}},
            "models": {
                "active_profile": "clip_onnx_default",
                "profiles": [
                    {
                        "id": "clip_onnx_default",
                        "provider": "clip_onnx",
                        "runtime": {"model_variant": "vit-base-patch32"},
                    }
                ],
            },
        }
        existing_bundle = {
            "schema_version": 1,
            "video": video_context,
            "provenance": {
                "understanding_profile_id": "vision_baseline_v1",
                "components": fake_pipeline.component_map.return_value,
                "chunk_source": {
                    "search_profile_id": "clip_onnx_default",
                    "search_provider": "clip_onnx",
                    "search_variant": "vit-base-patch32",
                },
                "keyframe_strategy": "midpoint",
                "generated_at": "2026-06-26T10:00:00Z",
                "generation_status": "completed",
                "chunk_total": 2,
                "chunks_completed": 2,
            },
            "chunks": [saved_chunk_0, saved_chunk_1],
        }
        with tempfile.TemporaryDirectory() as temp_dir:
            config["data_root"] = temp_dir
            evidence_path = os.path.join(temp_dir, "data", "evidence", "motion", "abc123.json")
            written: list[dict] = []

            def _capture_write(path, payload):
                os.makedirs(os.path.dirname(path), exist_ok=True)
                Path(path).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
                written.append(payload)

            with (
                patch(
                    "src.services.understanding_service.get_understanding_resource_status",
                    return_value={"understanding_ready": True, "missing_components": []},
                ),
                patch("src.services.understanding_service.resolve_video_context", return_value=video_context),
                patch("src.services.indexing_service.load_video_chunks_by_id", return_value=chunks),
                patch(
                    "src.services.understanding_service.get_active_understanding_profile",
                    return_value={"id": "vision_baseline_v1", "manifest": PROFILE_MANIFEST},
                ),
                patch("src.services.understanding_service.UnderstandingPipeline", return_value=fake_pipeline),
                patch("src.services.understanding_service.load_evidence_bundle", return_value=existing_bundle),
                patch("src.services.understanding_service.get_evidence_path", return_value=evidence_path),
                patch(
                    "src.services.understanding_service.get_active_embedding_spec",
                    return_value={"model_id": "clip_onnx_default", "provider": "clip_onnx"},
                ),
                patch(
                    "src.services.understanding_service.get_active_model_profile",
                    return_value={
                        "id": "clip_onnx_default",
                        "provider": "clip_onnx",
                        "runtime": {"model_variant": "vit-base-patch32"},
                    },
                ),
                patch("src.services.understanding_service._atomic_write_json", side_effect=_capture_write),
            ):
                result = generate_evidence_for_video(
                    "abc123",
                    config=config,
                    mode="motion",
                    chunk_indices=[0],
                    force_chunk_indices=[0],
                )

            self.assertFalse(result.get("stopped"))
            self.assertEqual(result.get("chunk_count"), 1)
            self.assertEqual(result.get("resumed_from"), 1)
            fake_pipeline.run_chunk.assert_called_once()
            self.assertEqual(fake_pipeline.run_chunk.call_args.kwargs["chunk_index"], 0)
            loaded = written[-1]
            self.assertEqual(loaded["provenance"]["generation_status"], "completed")
            self.assertEqual(
                [chunk["evidence"]["vision"]["image_caption"]["text"] for chunk in loaded["chunks"]],
                ["new zero", "old one"],
            )

    def test_evidence_exists_requires_completed_status(self):
        from src.services.understanding_service import evidence_exists_for_video

        with tempfile.TemporaryDirectory() as tmp:
            evidence_dir = Path(tmp) / "evidence" / "tags"
            evidence_dir.mkdir(parents=True)
            path = evidence_dir / "vid.json"
            path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "video": {"video_id": "vid", "video_path": "a.mp4"},
                        "provenance": {
                            "generation_status": "in_progress",
                            "chunk_total": 10,
                            "chunks_completed": 3,
                        },
                        "chunks": [{"chunk_index": 0}],
                    }
                ),
                encoding="utf-8",
            )
            config = {"data_root": tmp}
            with patch(
                "src.services.understanding_service.get_evidence_path",
                return_value=str(path),
            ):
                self.assertFalse(evidence_exists_for_video("vid", config=config, mode="tags"))
            path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "video": {"video_id": "vid", "video_path": "a.mp4"},
                        "provenance": {
                            "generation_status": "completed",
                            "chunk_total": 1,
                            "chunks_completed": 1,
                        },
                        "chunks": [{"chunk_index": 0}],
                    }
                ),
                encoding="utf-8",
            )
            with patch(
                "src.services.understanding_service.get_evidence_path",
                return_value=str(path),
            ):
                self.assertTrue(evidence_exists_for_video("vid", config=config, mode="tags"))

    def test_empty_image_caption_is_omitted_not_invalid(self):
        payload = {
            "schema_version": 1,
            "video": {
                "video_id": "v1",
                "video_path": "a.mp4",
                "video_rel_path": "a.mp4",
                "library_path": "/lib",
                "duration_sec": 1.0,
                "source_exists": True,
            },
            "provenance": {
                "understanding_profile_id": "p",
                "components": {},
                "chunk_source": {
                    "search_profile_id": "c",
                    "search_provider": "clip",
                    "search_variant": "vit",
                },
                "keyframe_strategy": "midpoint",
                "generated_at": "2026-01-01T00:00:00Z",
            },
            "chunks": [
                {
                    "chunk_index": 0,
                    "start_sec": 0.0,
                    "end_sec": 1.0,
                    "sample": {
                        "strategy": "midpoint",
                        "timestamp_sec": 0.5,
                        "timestamps_sec": [0.5],
                    },
                    "tags": [],
                    "evidence": {
                        "vision": {
                            "image_caption": {"source": "remote", "text": ""},
                        },
                        "audio": {},
                    },
                }
            ],
        }
        bundle = validate_evidence_bundle(payload)
        self.assertIsNone(bundle.chunks[0].evidence.vision.image_caption)


class CaptionConcurrencyControllerTests(unittest.TestCase):
    def test_increases_after_fast_success_streak(self):
        controller = CaptionConcurrencyController(4, timeout_sec=120.0)
        self.assertEqual(controller.active_limit(), 2)
        controller.note_success(5.0)
        self.assertEqual(controller.active_limit(), 2)
        controller.note_success(5.0)
        self.assertEqual(controller.active_limit(), 3)

    def test_decreases_on_slow_or_failed_chunks(self):
        controller = CaptionConcurrencyController(4, timeout_sec=100.0)
        controller.note_success(80.0)
        self.assertEqual(controller.active_limit(), 1)
        controller.current_concurrency = 3
        controller.note_failure()
        self.assertEqual(controller.active_limit(), 2)

    def test_cloud_mode_does_not_penalize_slow_success(self):
        controller = CaptionConcurrencyController(
            4,
            timeout_sec=100.0,
            penalize_slow_success=False,
            start_concurrency=3,
        )
        self.assertEqual(controller.active_limit(), 3)
        controller.note_success(85.0)
        self.assertEqual(controller.active_limit(), 3)
        controller.note_empty_result()
        self.assertEqual(controller.active_limit(), 2)


class EmptyChunkRetryTests(unittest.TestCase):
    def test_empty_chunk_is_retried_and_not_checkpointed_until_evidence(self):
        from src.services.understanding_service import _run_pending_chunks

        video_context = {
            "video_id": "vid_empty",
            "video_path": "D:/Videos/demo.mp4",
            "video_rel_path": "demo.mp4",
            "library_path": "D:/Videos",
            "duration_sec": 4.0,
            "source_exists": True,
        }
        chunks = [{"start": 0.0, "end": 2.0}, {"start": 2.0, "end": 4.0}]
        empty = {
            "chunk_index": 0,
            "start_sec": 0.0,
            "end_sec": 2.0,
            "sample": {"timestamp_sec": 1.0, "strategy": "midpoint"},
            "tags": [],
            "evidence": {"vision": {}, "audio": {}},
        }
        good = {
            "chunk_index": 0,
            "start_sec": 0.0,
            "end_sec": 2.0,
            "sample": {"timestamp_sec": 1.0, "strategy": "midpoint"},
            "tags": ["person"],
            "evidence": {
                "vision": {
                    "image_caption": {
                        "source": "vision/image_caption/qwen3-vl-remote",
                        "text": "a person",
                    }
                },
                "audio": {},
            },
        }
        calls = {"n": 0}

        def _fake_run_chunk(**kwargs):
            calls["n"] += 1
            if calls["n"] < 3:
                return dict(empty)
            return dict(good)

        fake_pipeline = MagicMock()
        fake_pipeline.component_map.return_value = {
            "image_caption": "vision/image_caption/qwen3-vl-remote",
        }
        fake_pipeline.keyframe_strategy = "midpoint"
        completed: dict = {}
        config = {
            "understanding": {"remote_vlm": {"concurrency": 1, "understanding_mode": "tags"}},
        }

        with (
            patch(
                "src.services.understanding_service.get_remote_vlm_concurrency",
                return_value=1,
            ),
            patch(
                "src.services.understanding_service.get_remote_vlm_settings",
                return_value={"timeout_sec": 30, "concurrency": 1},
            ),
            patch(
                "src.services.understanding_service._run_single_chunk",
                side_effect=_fake_run_chunk,
            ),
            patch(
                "src.services.understanding_service._checkpoint_evidence_bundle",
                return_value="/tmp/evidence.json",
            ) as checkpoint_mock,
        ):
            _run_pending_chunks(
                video_id="vid_empty",
                video_context=video_context,
                chunks=chunks,
                profile_manifest=PROFILE_MANIFEST,
                profile_id="vision_baseline_v1",
                checkpoint_pipeline=fake_pipeline,
                config=config,
                model_dir=None,
                completed=completed,
                total=1,
                generated_at="2026-09-27T00:00:00Z",
                only_indices={0},
            )

        self.assertEqual(calls["n"], 3)
        self.assertIn(0, completed)
        self.assertTrue(chunk_payload_has_evidence(completed[0]))
        self.assertEqual(checkpoint_mock.call_count, 1)

    def test_empty_chunk_exhausted_retries_stays_out_of_completed(self):
        from src.services.understanding_service import _run_pending_chunks

        video_context = {
            "video_id": "vid_empty2",
            "video_path": "D:/Videos/demo.mp4",
            "video_rel_path": "demo.mp4",
            "library_path": "D:/Videos",
            "duration_sec": 2.0,
            "source_exists": True,
        }
        chunks = [{"start": 0.0, "end": 2.0}]
        empty = {
            "chunk_index": 0,
            "start_sec": 0.0,
            "end_sec": 2.0,
            "sample": {"timestamp_sec": 1.0, "strategy": "midpoint"},
            "tags": [],
            "evidence": {"vision": {}, "audio": {}},
        }
        fake_pipeline = MagicMock()
        fake_pipeline.component_map.return_value = {}
        fake_pipeline.keyframe_strategy = "midpoint"
        completed: dict = {}

        with (
            patch(
                "src.services.understanding_service.get_remote_vlm_concurrency",
                return_value=1,
            ),
            patch(
                "src.services.understanding_service.get_remote_vlm_settings",
                return_value={"timeout_sec": 30},
            ),
            patch(
                "src.services.understanding_service._run_single_chunk",
                return_value=empty,
            ),
            patch(
                "src.services.understanding_service._checkpoint_evidence_bundle",
                return_value="",
            ) as checkpoint_mock,
        ):
            _run_pending_chunks(
                video_id="vid_empty2",
                video_context=video_context,
                chunks=chunks,
                profile_manifest=PROFILE_MANIFEST,
                profile_id="vision_baseline_v1",
                checkpoint_pipeline=fake_pipeline,
                config={"understanding": {"remote_vlm": {"concurrency": 1}}},
                model_dir=None,
                completed=completed,
                total=1,
                generated_at="2026-09-27T00:00:00Z",
            )

        self.assertEqual(completed, {})
        checkpoint_mock.assert_not_called()


def test_generate_evidence_reuses_source_vlm_cache_without_calling_pipeline():
    from src.services import vlm_shot_cache

    with tempfile.TemporaryDirectory() as temp_dir:
        root = Path(temp_dir)
        solution = root / "ep01.mp4"
        solution.write_bytes(b"video")
        config = {
            "data_root": temp_dir,
            "understanding": {"remote_vlm": {"understanding_mode": "motion"}},
        }
        video_context = {
            "video_id": "cachevid",
            "video_path": str(solution),
            "video_rel_path": "ep01.mp4",
            "library_path": str(root),
            "duration_sec": 4.0,
            "source_exists": True,
        }
        chunks = [{"start": 0.0, "end": 2.0}, {"start": 2.0, "end": 4.0}]
        with patch(
            "src.services.understanding_resource_service.get_active_understanding_profile",
            return_value={"id": "vision_baseline_v1", "manifest": PROFILE_MANIFEST},
        ):
            fingerprint = vlm_shot_cache.vlm_fingerprint(config)
        vlm_shot_cache.store_entries(
            "cachevid",
            str(solution),
            [
                {"src_in": 0.0, "src_out": 2.0, "visible": "缓存画面一", "change": "缓存变化一"},
                {"src_in": 2.0, "src_out": 4.0, "visible": "缓存画面二", "change": "缓存变化二"},
            ],
            fingerprint,
            stamp=vlm_shot_cache.source_stamp(str(solution)),
            config=config,
        )
        fake_pipeline = MagicMock()
        fake_pipeline.run_chunk.return_value = {}
        fake_pipeline.component_map.return_value = {"image_caption": "vision/image_caption/qwen3-vl-remote"}
        fake_pipeline.keyframe_strategy = "midpoint"
        fake_pipeline.close = MagicMock()
        evidence_path = root / "evidence.json"
        with (
            patch(
                "src.services.understanding_service.get_understanding_resource_status",
                return_value={"understanding_ready": True, "missing_components": []},
            ),
            patch("src.services.understanding_service.resolve_video_context", return_value=video_context),
            patch("src.services.indexing_service.load_video_chunks_by_id", return_value=chunks),
            patch(
                "src.services.understanding_service.get_active_understanding_profile",
                return_value={"id": "vision_baseline_v1", "manifest": PROFILE_MANIFEST},
            ),
            patch(
                "src.services.understanding_resource_service.get_active_understanding_profile",
                return_value={"id": "vision_baseline_v1", "manifest": PROFILE_MANIFEST},
            ),
            patch("src.services.understanding_service.UnderstandingPipeline", return_value=fake_pipeline),
            patch("src.services.understanding_service.load_evidence_bundle", return_value={}),
            patch("src.services.understanding_service.get_evidence_path", return_value=str(evidence_path)),
            patch(
                "src.services.understanding_service.get_active_embedding_spec",
                return_value={"model_id": "clip_onnx_default", "provider": "clip_onnx"},
            ),
            patch(
                "src.services.understanding_service.get_active_model_profile",
                return_value={
                    "id": "clip_onnx_default",
                    "provider": "clip_onnx",
                    "runtime": {"model_variant": "vit-base-patch32"},
                },
            ),
        ):
            result = generate_evidence_for_video("cachevid", config=config, mode="motion")

        assert result.get("stopped") is False
        fake_pipeline.run_chunk.assert_not_called()
        loaded = json.loads(evidence_path.read_text(encoding="utf-8"))
        captions = [chunk["evidence"]["vision"]["image_caption"] for chunk in loaded["chunks"]]
        assert [(item["visible"], item["change"]) for item in captions] == [
            ("缓存画面一", "缓存变化一"),
            ("缓存画面二", "缓存变化二"),
        ]


def test_generate_evidence_reruns_dense_chunks_and_refreshes_the_cache():
    """A climax window keeps its four-frame call; a cached single-frame note must not replace it."""
    from src.services import vlm_shot_cache

    with tempfile.TemporaryDirectory() as temp_dir:
        root = Path(temp_dir)
        solution = root / "ep01.mp4"
        solution.write_bytes(b"video")
        config = {
            "data_root": temp_dir,
            "understanding": {"remote_vlm": {"understanding_mode": "motion"}},
        }
        video_context = {
            "video_id": "cachevid",
            "video_path": str(solution),
            "video_rel_path": "ep01.mp4",
            "library_path": str(root),
            "duration_sec": 4.0,
            "source_exists": True,
        }
        chunks = [{"start": 0.0, "end": 2.0}, {"start": 2.0, "end": 4.0}]
        with patch(
            "src.services.understanding_resource_service.get_active_understanding_profile",
            return_value={"id": "vision_baseline_v1", "manifest": PROFILE_MANIFEST},
        ):
            fingerprint = vlm_shot_cache.vlm_fingerprint(config)
        stamp = vlm_shot_cache.source_stamp(str(solution))
        vlm_shot_cache.store_entries(
            "cachevid",
            str(solution),
            [{"src_in": 2.0, "src_out": 4.0, "visible": "单帧画面二", "change": "单帧变化二"}],
            fingerprint,
            stamp=stamp,
            config=config,
        )
        dense_chunk = {
            "chunk_index": 1,
            "start_sec": 2.0,
            "end_sec": 4.0,
            "sample": {"timestamp_sec": 3.0, "strategy": "interior_quad"},
            "evidence": {
                "vision": {
                    "image_caption": {
                        "source": "vision/image_caption/qwen3-vl-remote",
                        "text": "四帧画面二",
                        "visible": "四帧画面二",
                        "change": "四帧变化二",
                    },
                },
                "audio": {},
            },
        }
        fake_pipeline = MagicMock()
        fake_pipeline.run_chunk.return_value = dense_chunk
        fake_pipeline.component_map.return_value = {"image_caption": "vision/image_caption/qwen3-vl-remote"}
        fake_pipeline.keyframe_strategy = "midpoint"
        fake_pipeline.close = MagicMock()
        evidence_path = root / "evidence.json"
        with (
            patch(
                "src.services.understanding_service.get_understanding_resource_status",
                return_value={"understanding_ready": True, "missing_components": []},
            ),
            patch("src.services.understanding_service.resolve_video_context", return_value=video_context),
            patch("src.services.indexing_service.load_video_chunks_by_id", return_value=chunks),
            patch(
                "src.services.understanding_service.get_active_understanding_profile",
                return_value={"id": "vision_baseline_v1", "manifest": PROFILE_MANIFEST},
            ),
            patch(
                "src.services.understanding_resource_service.get_active_understanding_profile",
                return_value={"id": "vision_baseline_v1", "manifest": PROFILE_MANIFEST},
            ),
            patch("src.services.understanding_service.UnderstandingPipeline", return_value=fake_pipeline),
            patch("src.services.understanding_service.load_evidence_bundle", return_value={}),
            patch("src.services.understanding_service.get_evidence_path", return_value=str(evidence_path)),
            patch(
                "src.services.understanding_service.get_active_embedding_spec",
                return_value={"model_id": "clip_onnx_default", "provider": "clip_onnx"},
            ),
            patch(
                "src.services.understanding_service.get_active_model_profile",
                return_value={
                    "id": "clip_onnx_default",
                    "provider": "clip_onnx",
                    "runtime": {"model_variant": "vit-base-patch32"},
                },
            ),
        ):
            result = generate_evidence_for_video(
                "cachevid",
                config=config,
                mode="motion",
                chunk_indices=[1],
                dense_chunk_indices=[1],
            )

        assert result.get("stopped") is False
        fake_pipeline.run_chunk.assert_called_once()
        assert fake_pipeline.run_chunk.call_args.kwargs["sample_strategy"] == "interior_quad"
        hit = vlm_shot_cache.lookup(
            vlm_shot_cache.load_entries("cachevid", config=config),
            2.0,
            4.0,
            fingerprint,
            stamp=stamp,
        )
        assert (hit["visible"], hit["change"]) == ("四帧画面二", "四帧变化二")


if __name__ == "__main__":
    unittest.main()
