"""Tests for shared NLE timeline export builders (FCP7 / EDL / FCPXML / JSON)."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from unittest.mock import patch

from src.services import nle_timeline_export as nle
from src.services.nle_timeline_export import (
    _TemporalFallback,
    _file_id,
    _snap_packed_timeline_clips,
    build_clone_match_edl,
    build_clone_match_export_payload,
    build_clone_match_fcpxml,
    build_clone_match_fcp7_xml,
    filter_segments_for_export_mode,
    list_clone_export_mode_ids,
    normalize_segments_for_export,
    resolve_clone_export_mode,
    seconds_to_frames,
    seconds_to_timecode,
    write_clone_match_edl,
    write_clone_match_fcpxml,
    write_clone_match_fcp7_xml,
    write_clone_match_json,
)

_SEG = {
    "source_video_path": "D:/media/a.mp4",
    "query_start": 10.0,
    "query_end": 12.0,
    "source_start": 100.0,
    "source_end": 102.0,
    "score": 0.9,
    "track": 3,
    "layer": "strong",
}


def _segment(**overrides):
    row = dict(_SEG)
    row.update(overrides)
    return row


class ExportModeTests(unittest.TestCase):
    def test_mode_ids_listed_in_trust_order(self):
        self.assertEqual(list_clone_export_mode_ids(), ["strict", "balanced", "coverage"])

    def test_resolve_defaults_to_balanced(self):
        self.assertEqual(resolve_clone_export_mode(None), "balanced")
        self.assertEqual(resolve_clone_export_mode(""), "balanced")
        self.assertEqual(resolve_clone_export_mode("bogus"), "balanced")

    def test_resolve_is_case_insensitive(self):
        self.assertEqual(resolve_clone_export_mode(" STRICT "), "strict")

    def test_filter_untagged_rows_count_as_strong(self):
        kept = filter_segments_for_export_mode([{"source_video_path": "D:/a.mp4"}], "strict")
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0]["track"], 3)
        self.assertEqual(kept[0]["layer"], "strong")

    def test_filter_applies_mode_floor(self):
        segments = [_segment(track=3), _segment(track=2, source_video_path="D:/b.mp4"), _segment(track=1, source_video_path="D:/c.mp4")]
        self.assertEqual(len(filter_segments_for_export_mode(segments, "strict")), 1)
        self.assertEqual(len(filter_segments_for_export_mode(segments, "balanced")), 2)
        self.assertEqual(len(filter_segments_for_export_mode(segments, "coverage")), 3)

    def test_filter_nonpositive_track_treated_as_legacy_strong(self):
        kept = filter_segments_for_export_mode([_segment(track=0)], "strict")
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0]["track"], 3)


class TimecodeTests(unittest.TestCase):
    def test_zero(self):
        self.assertEqual(seconds_to_timecode(0.0), "00:00:00:00")

    def test_one_hour_one_minute_one_second(self):
        self.assertEqual(seconds_to_timecode(3661.0), "01:01:01:00")

    def test_frames_component(self):
        self.assertEqual(seconds_to_timecode(1.5, fps=24.0), "00:00:01:12")

    def test_drop_frame_separator(self):
        self.assertEqual(seconds_to_timecode(1.0, fps=30.0, drop_frame=True), "00:00:01;00")

    def test_negative_clamps_to_zero(self):
        self.assertEqual(seconds_to_timecode(-5.0), "00:00:00:00")

    def test_seconds_to_frames(self):
        self.assertEqual(seconds_to_frames(1.5, fps=24.0), 36)
        self.assertEqual(seconds_to_frames(-1.0), 0)


class NormalizeSegmentsTests(unittest.TestCase):
    def setUp(self):
        # Pin the fallback temporal helpers so packing/gap-close are identity ops.
        self._patch = patch.object(nle, "_temporal_match", return_value=_TemporalFallback())
        self._patch.start()
        self.addCleanup(self._patch.stop)

    def test_drops_rows_without_source_path(self):
        kept = normalize_segments_for_export([{"query_start": 0.0, "query_end": 1.0}, _segment()])
        self.assertEqual(len(kept), 1)

    def test_point_hit_padded_to_minimum_duration(self):
        kept = normalize_segments_for_export([_segment(query_start=5.0, query_end=5.0, source_start=50.0, source_end=50.0)], min_duration_sec=0.5)
        self.assertAlmostEqual(kept[0]["query_end"] - kept[0]["query_start"], 0.5)
        self.assertAlmostEqual(kept[0]["source_end"] - kept[0]["source_start"], 0.5)

    def test_source_path_normalized(self):
        kept = normalize_segments_for_export([_segment(source_video_path="D:/media//a.mp4")])
        self.assertEqual(kept[0]["source_video_path"], os.path.normpath("D:/media//a.mp4"))

    def test_no_dedupe_sorts_track_desc_then_start_asc(self):
        segments = [
            _segment(query_start=20.0, query_end=21.0, track=1),
            _segment(query_start=5.0, query_end=6.0, track=3),
            _segment(query_start=1.0, query_end=2.0, track=3),
        ]
        kept = normalize_segments_for_export(segments, dedupe_overlaps=False)
        self.assertEqual([row["track"] for row in kept], [3, 3, 1])
        self.assertEqual([row["query_start"] for row in kept[:2]], [1.0, 5.0])

    def test_multi_track_rows_keep_layering(self):
        segments = [
            _segment(query_start=0.0, query_end=1.0, track=1),
            _segment(query_start=0.5, query_end=1.5, track=3),
        ]
        kept = normalize_segments_for_export(segments)
        self.assertEqual({row["track"] for row in kept}, {1, 3})
        self.assertEqual(kept[0]["track"], 3)


class SnapTimelineClipsTests(unittest.TestCase):
    def test_empty_input(self):
        self.assertEqual(_snap_packed_timeline_clips([]), [])

    def test_closes_frame_seam_within_snap_distance(self):
        clips = [
            {"start": 0, "end": 100, "in": 0},
            {"start": 101, "end": 200, "in": 50},
        ]
        kept = _snap_packed_timeline_clips(clips, max_snap_frames=2)
        self.assertEqual(kept[0]["end"], 101)
        self.assertEqual(kept[0]["duration"], 101)
        self.assertEqual(kept[0]["out"], kept[0]["in"] + kept[0]["duration"])
        self.assertEqual(kept[1]["end"], 200)

    def test_does_not_close_gap_beyond_snap_distance(self):
        clips = [
            {"start": 0, "end": 100, "in": 0},
            {"start": 105, "end": 200, "in": 0},
        ]
        kept = _snap_packed_timeline_clips(clips, max_snap_frames=2)
        self.assertEqual(kept[0]["end"], 100)

    def test_zero_snap_disables_snapping_but_keeps_sort_order(self):
        # snap<=0 returns early: sorted, ends untouched. (Zero-duration clips are
        # only dropped on the snapping path; production always snaps with margin.)
        clips = [
            {"start": 50, "end": 60, "in": 5},
            {"start": 10, "end": 40, "in": 0},
        ]
        kept = _snap_packed_timeline_clips(clips, max_snap_frames=0)
        self.assertEqual([c["start"] for c in kept], [10, 50])
        self.assertEqual(kept[0]["end"], 40)

    def test_overlap_trims_current_clip(self):
        clips = [
            {"start": 0, "end": 120, "in": 0},
            {"start": 100, "end": 200, "in": 0},
        ]
        kept = _snap_packed_timeline_clips(clips, max_snap_frames=3)
        self.assertEqual(kept[0]["end"], 100)


class EdlBuildTests(unittest.TestCase):
    def setUp(self):
        self._patch = patch.object(nle, "_temporal_match", return_value=_TemporalFallback())
        self._patch.start()
        self.addCleanup(self._patch.stop)

    def test_header_and_event_numbering(self):
        edl = build_clone_match_edl(title="Demo", segments=[_segment(), _segment(query_start=20.0, query_end=22.0)])
        self.assertTrue(edl.startswith("TITLE: Demo\nFCM: NON-DROP FRAME"))
        self.assertIn("001  AX", edl)
        self.assertIn("002  AX", edl)
        self.assertIn("* FROM CLIP NAME: a.mp4", edl)
        self.assertIn("* SOURCE FILE:", edl)

    def test_default_title_when_blank(self):
        edl = build_clone_match_edl(title="   ", segments=[_segment()])
        self.assertTrue(edl.startswith("TITLE: VideoSeek Clone Match"))

    def test_export_mode_filters_low_tracks(self):
        segments = [_segment(track=3), _segment(track=1, source_video_path="D:/media/b.mp4")]
        edl = build_clone_match_edl(title="T", segments=segments, export_mode="strict")
        self.assertNotIn("b.mp4", edl)


class ExportPayloadTests(unittest.TestCase):
    def setUp(self):
        self._patch = patch.object(nle, "_temporal_match", return_value=_TemporalFallback())
        self._patch.start()
        self.addCleanup(self._patch.stop)

    def test_payload_shape_and_indices(self):
        payload = build_clone_match_export_payload(
            query_path="D:/q.mp4",
            library_path="D:/lib",
            segments=[_segment(), _segment(query_start=30.0, query_end=31.0, source_start=300.0, source_end=301.0, track=2, layer="soft")],
        )
        self.assertEqual(payload["format"], "videoseek_clone_match_v1")
        self.assertEqual(payload["export_mode"], "balanced")
        self.assertEqual(payload["segment_count"], 2)
        self.assertEqual([row["index"] for row in payload["segments"]], [1, 2])
        self.assertEqual(payload["segments"][0]["source_name"], "a.mp4")
        self.assertIn("query_timecode_in", payload["segments"][0])
        self.assertIn("coverage", payload)
        self.assertIn("track_stats", payload)

    def test_segments_without_source_dropped(self):
        payload = build_clone_match_export_payload(
            query_path="D:/q.mp4",
            library_path="D:/lib",
            segments=[{"query_start": 0.0, "query_end": 1.0}, _segment()],
        )
        self.assertEqual(payload["segment_count"], 1)

    def test_strict_mode_drops_soft_track(self):
        payload = build_clone_match_export_payload(
            query_path="D:/q.mp4",
            library_path="D:/lib",
            segments=[_segment(track=3), _segment(track=2, source_video_path="D:/media/b.mp4")],
            export_mode="strict",
        )
        self.assertEqual(payload["segment_count"], 1)

    def test_file_id_is_stable(self):
        self.assertEqual(_file_id("D:/media/a.mp4"), _file_id("D:/media/a.mp4"))
        self.assertNotEqual(_file_id("D:/media/a.mp4"), _file_id("D:/media/b.mp4"))


class XmlBuildTests(unittest.TestCase):
    def setUp(self):
        self._patch = patch.object(nle, "_temporal_match", return_value=_TemporalFallback())
        self._patch.start()
        self.addCleanup(self._patch.stop)
        self._probe = patch(
            "src.services.nle_timeline_export._probe_media",
            return_value={"width": 1920, "height": 1080, "duration": 600.0, "fps": 24.0},
        )
        self._probe.start()
        self.addCleanup(self._probe.stop)

    def _segments(self):
        return [
            _segment(),
            _segment(query_start=20.0, query_end=22.0, source_start=200.0, source_end=202.0, track=2, layer="soft"),
        ]

    def test_fcp7_multi_track_structure(self):
        xml = build_clone_match_fcp7_xml(title="Demo", segments=self._segments(), timeline_fps=24.0)
        self.assertIn('<xmeml version="5">', xml)
        self.assertIn("<name>Demo</name>", xml)
        # One shared video <file> declaration for the single source, plus one
        # self-closing ref; each of the 2 video tracks gets a stereo audio pair,
        # each channel with its own <file>.
        import re

        video_refs = re.findall(r'<file id="file-[0-9a-f]+"(/?)>', xml)
        self.assertEqual(len(video_refs), 2)
        audio_decls = re.findall(r'<file id="file-[0-9a-f]+-a\d+-\d+">', xml)
        self.assertEqual(len(audio_decls), 4)
        # Two video tracks (V2, V3), each with a stereo audio pair.
        self.assertEqual(xml.count("<track>"), 2 + 4)
        self.assertIn('clipitem id="clipitem-1"', xml)
        self.assertIn("<link>", xml)
        self.assertIn("<linkclipref>audio-clipitem-1</linkclipref>", xml)

    def test_fcp7_default_title(self):
        xml = build_clone_match_fcp7_xml(title="", segments=self._segments())
        self.assertIn("<name>VideoSeek Clone Match</name>", xml)

    def test_fcpxml_lane_offsets(self):
        xml = build_clone_match_fcpxml(title="Demo", segments=self._segments(), timeline_fps=24.0)
        self.assertIn('<fcpxml version="', xml)
        self.assertEqual(xml.count("<asset-clip"), 2)
        # Track 2 sits on lane 1; track 3 (spine) has no lane attribute.
        self.assertIn('lane="1"', xml)
        self.assertIn('offset="10s"', xml.replace("240/24s", "10s"))

    def test_fcpxml_declares_asset_per_unique_source(self):
        xml = build_clone_match_fcpxml(title="T", segments=self._segments())
        self.assertEqual(xml.count("<asset id="), 1)


class WriteHelpersTests(unittest.TestCase):
    def test_write_json_appends_extension_and_roundtrips(self):
        payload = {"ok": True, "items": [1, 2]}
        with tempfile.TemporaryDirectory() as temp_dir:
            out = write_clone_match_json(os.path.join(temp_dir, "report"), payload)
            self.assertTrue(out.endswith(".json"))
            with open(out, encoding="utf-8") as handle:
                self.assertEqual(json.load(handle), payload)

    def test_write_edl_appends_extension(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            out = write_clone_match_edl(os.path.join(temp_dir, "timeline"), "TITLE: T\n")
            self.assertTrue(out.endswith(".edl"))
            with open(out, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "TITLE: T\n")

    def test_write_fcp7_appends_extension(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            out = write_clone_match_fcp7_xml(os.path.join(temp_dir, "seq"), "<xmeml/>")
            self.assertTrue(out.endswith(".xml"))

    def test_write_fcpxml_appends_extension(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            out = write_clone_match_fcpxml(os.path.join(temp_dir, "seq"), "<fcpxml/>")
            self.assertTrue(out.endswith(".fcpxml"))


if __name__ == "__main__":
    unittest.main()
