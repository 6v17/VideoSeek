import unittest
from unittest.mock import MagicMock, patch

import numpy as np

from src.core.understanding.base import UnderstandingStoppedError
from src.core.understanding.pipeline import (
    UnderstandingPipeline,
    format_motion_vlm_context,
    resolve_chunk_sample,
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
        ],
        "optional_components": [],
    },
    "pipeline": [
        {
            "step": "object_detection",
            "component": "vision/object_detection/legacy-detector",
            "enabled": True,
        },
        {
            "step": "image_caption",
            "component": "vision/image_caption/qwen3-vl-remote",
            "enabled": True,
        },
    ],
    "defaults": {"keyframe_strategy": "midpoint"},
}


class UnderstandingPipelineStopTests(unittest.TestCase):
    def test_enabled_steps_skips_object_detection(self):
        pipeline = UnderstandingPipeline(PROFILE_MANIFEST)
        steps = [str(item.get("step") or "") for item in pipeline.enabled_steps()]
        self.assertNotIn("object_detection", steps)
        self.assertIn("image_caption", steps)

    def test_motion_wrap_rejects_unstructured_prose(self):
        pipeline = UnderstandingPipeline(PROFILE_MANIFEST, output_mode="motion")
        long_cot = (
            "我们需要回答 JSON。需要分析抽帧。左帧13.6 右17.4。画面是沙漠/沙丘，"
            "远处似乎有人影但不确定，需要进一步观察光线与构图，判断是否属于同一场景，"
            "再决定 change 字段如何填写，避免编造不存在的动作。\n{\"visible\":\"沙漠"
        )
        wrapped = pipeline._wrap_step_result(
            "vision/image_caption/qwen3-vl-remote",
            "image_caption",
            {"text": long_cot},
        )
        self.assertTrue(wrapped["parse_failed"])
        self.assertEqual(wrapped["text"], "")
        self.assertEqual(wrapped["visible"], "")

        from src.services.understanding_service import chunk_payload_has_evidence

        poisoned = {"tags": [], "evidence": {"vision": {"image_caption": wrapped}}}
        self.assertFalse(chunk_payload_has_evidence(poisoned))

        valid = pipeline._wrap_step_result(
            "vision/image_caption/qwen3-vl-remote",
            "image_caption",
            {"text": '{"visible":"两人查成绩","change":"对视一眼"}'},
        )
        self.assertNotIn("parse_failed", valid)
        self.assertEqual(valid["text"], "两人查成绩；对视一眼")

        short_prose = pipeline._wrap_step_result(
            "vision/image_caption/qwen3-vl-remote",
            "image_caption",
            {"text": "the figure raises a hand"},
        )
        self.assertNotIn("parse_failed", short_prose)
        self.assertEqual(short_prose["text"], "the figure raises a hand")

    def test_provenance_records_remote_vlm_model(self):
        from src.services.understanding_service import _assemble_evidence_payload

        pipeline = UnderstandingPipeline(PROFILE_MANIFEST)
        cfg = {
            "understanding": {
                "remote_vlm": {
                    "base_url": "https://api.deepseek.com/v1",
                    "model": "deepseek-vl-real",
                }
            }
        }
        payload = _assemble_evidence_payload(
            video_context={"video_id": "v1", "video_path": "D:/a.mp4"},
            profile_id="vision_baseline_v1",
            pipeline=pipeline,
            chunk_payloads=[],
            config=cfg,
            generation_status="in_progress",
            chunk_total=2,
        )
        self.assertEqual(payload["provenance"]["remote_vlm_model"], "deepseek-vl-real")

    def test_run_video_chunks_honors_stop_between_chunks(self):
        frame = np.zeros((120, 160, 3), dtype=np.uint8)
        pipeline = UnderstandingPipeline(PROFILE_MANIFEST)
        chunks = [{"start": 0.0, "end": 4.0}, {"start": 4.0, "end": 8.0}]
        calls = {"count": 0}

        def should_stop():
            calls["count"] += 1
            return calls["count"] > 1

        with (
            patch("src.core.understanding.pipeline.get_single_thumbnail", return_value=frame),
            patch.object(pipeline, "_get_component", return_value=MagicMock(infer=MagicMock(return_value={"text": "x"}))),
        ):
            with self.assertRaises(UnderstandingStoppedError):
                pipeline.run_video_chunks(
                    video_path="D:/Videos/demo.mp4",
                    chunks=chunks,
                    should_stop_callback=should_stop,
                )

    def test_run_chunk_skips_uninstalled_optional_components(self):
        frame = np.zeros((120, 160, 3), dtype=np.uint8)
        pipeline = UnderstandingPipeline(PROFILE_MANIFEST)
        chunks = [{"start": 0.0, "end": 4.0}]

        def _installed(component_id, _model_dir=None):
            return component_id == "vision/image_caption/qwen3-vl-remote"

        caption_component = MagicMock(infer=MagicMock(return_value={"text": "a desk scene"}))

        with (
            patch("src.core.understanding.pipeline.get_single_thumbnail", return_value=frame),
            patch("src.core.understanding.pipeline.is_component_installed", side_effect=_installed),
            patch.object(pipeline, "_get_component", return_value=caption_component) as get_component,
        ):
            results = pipeline.run_video_chunks(
                video_path="D:/Videos/demo.mp4",
                chunks=chunks,
            )

        self.assertEqual(len(results), 1)
        self.assertNotIn("object_detection", results[0]["evidence"]["vision"])
        self.assertEqual(results[0]["evidence"]["vision"]["image_caption"]["text"], "a desk scene")
        get_component.assert_called_once()


class UnderstandingKeyframeSampleTests(unittest.TestCase):
    def test_midpoint_sample(self):
        sample = resolve_chunk_sample(0.0, 10.0, strategy="midpoint")
        self.assertEqual(sample["strategy"], "midpoint")
        self.assertEqual(sample["timestamps_sec"], [5.0])
        self.assertAlmostEqual(sample["timestamp_sec"], 5.0)

    def test_interior_pair_avoids_chunk_edges(self):
        sample = resolve_chunk_sample(10.0, 20.0, strategy="interior_pair")
        self.assertEqual(sample["strategy"], "interior_pair")
        self.assertEqual(len(sample["timestamps_sec"]), 2)
        first, last = sample["timestamps_sec"]
        self.assertAlmostEqual(first, 11.2)
        self.assertAlmostEqual(last, 18.8)
        self.assertGreater(first, 10.0)
        self.assertLess(last, 20.0)

    def test_interior_quad_samples_four_times(self):
        sample = resolve_chunk_sample(0.0, 10.0, strategy="interior_quad")
        self.assertEqual(sample["strategy"], "interior_quad")
        self.assertEqual(len(sample["timestamps_sec"]), 4)
        self.assertAlmostEqual(sample["timestamps_sec"][0], 1.2)
        self.assertAlmostEqual(sample["timestamps_sec"][-1], 8.8)

    def test_interior_quad_short_span_falls_back_to_pair(self):
        sample = resolve_chunk_sample(0.0, 1.5, strategy="interior_quad")
        self.assertEqual(sample["strategy"], "interior_pair")
        self.assertEqual(len(sample["timestamps_sec"]), 2)

    def test_interior_pair_spreads_short_shot(self):
        sample = resolve_chunk_sample(0.0, 1.5, strategy="interior_pair")
        first, last = sample["timestamps_sec"]
        self.assertAlmostEqual(first, 0.18)
        self.assertAlmostEqual(last, 1.32)
        self.assertGreater(last - first, 1.0)

    def test_interior_pair_short_chunk_single_frame(self):
        sample = resolve_chunk_sample(1.0, 1.2, strategy="interior_pair")
        self.assertEqual(len(sample["timestamps_sec"]), 1)
        self.assertAlmostEqual(sample["timestamp_sec"], 1.1)

    def test_midpoint_neighbors_stay_close_to_the_middle(self):
        sample = resolve_chunk_sample(0.0, 10.0, strategy="midpoint_neighbors")
        self.assertEqual(sample["strategy"], "midpoint_neighbors")
        self.assertEqual(sample["timestamp_sec"], 5.0)
        self.assertEqual(sample["timestamps_sec"], [4.6, 5.0, 5.4])

    def test_midpoint_neighbors_short_chunk_single_frame(self):
        sample = resolve_chunk_sample(1.0, 1.2, strategy="midpoint_neighbors")
        self.assertEqual(sample["timestamps_sec"], [1.1])

    def test_motion_mode_stitches_start_and_end_frames(self):
        left = np.zeros((40, 60, 3), dtype=np.uint8)
        middle = np.full((40, 60, 3), 128, dtype=np.uint8)
        right = np.full((40, 60, 3), 255, dtype=np.uint8)
        pipeline = UnderstandingPipeline(PROFILE_MANIFEST, output_mode="motion")
        chunks = [{"start": 0.0, "end": 8.0}]
        caption_component = MagicMock(infer=MagicMock(return_value={"text": "the figure raises a hand"}))

        with (
            patch("src.core.understanding.pipeline.get_single_thumbnail", side_effect=[left, middle, right]),
            patch("src.core.understanding.pipeline.is_component_installed", return_value=True),
            patch.object(pipeline, "_get_component", return_value=caption_component),
        ):
            results = pipeline.run_video_chunks(video_path="D:/Videos/demo.mp4", chunks=chunks)

        self.assertEqual(results[0]["sample"]["strategy"], "midpoint_neighbors")
        self.assertEqual(results[0]["sample"]["timestamps_sec"], [3.6, 4.0, 4.4])
        stitched = caption_component.infer.call_args[0][0]
        self.assertEqual(stitched.shape[1], 180)
        self.assertGreater(stitched.shape[0], 40)
        suffix = caption_component.infer.call_args.kwargs.get("prompt_suffix") or ""
        self.assertIn("间隔", suffix)
        self.assertIn("中点", suffix)
        self.assertEqual(results[0]["evidence"]["vision"]["image_caption"]["text"], "the figure raises a hand")
        self.assertEqual(pipeline.keyframe_strategy, "midpoint_neighbors")

    def test_motion_context_includes_order_and_gap(self):
        text = format_motion_vlm_context(
            chunk_start_sec=10.0,
            chunk_end_sec=20.0,
            timestamps_sec=[13.3, 16.7],
            language="zh",
        )
        self.assertIn("13.3s", text)
        self.assertIn("16.7s", text)
        self.assertIn("3.4", text)
        self.assertIn("10.0", text)
        en = format_motion_vlm_context(
            chunk_start_sec=10.0,
            chunk_end_sec=20.0,
            timestamps_sec=[13.3, 16.7],
            language="en",
        )
        self.assertIn("earlier", en)
        self.assertIn("3.4s apart", en)
