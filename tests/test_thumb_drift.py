"""Thumbnail drift budget: scored/point frames must land near the matched frame."""

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from src.domain.search_hit import SearchHit
from ui.workers import _thumb_max_drift_sec


class ThumbMaxDriftTests(unittest.TestCase):
    def test_chunk_peak_frame_gets_tight_tolerance(self):
        hit = SearchHit(10.0, 18.0, 0.9, "ep.mp4", match_kind="chunk", peak_sec=16.0)
        self.assertEqual(_thumb_max_drift_sec(hit), 0.15)

    def test_zero_peak_second_is_still_a_scored_frame(self):
        hit = SearchHit(0.0, 6.0, 0.9, "ep.mp4", match_kind="chunk", peak_sec=0.0)
        self.assertEqual(_thumb_max_drift_sec(hit), 0.15)

    def test_point_frame_hit_gets_small_tolerance(self):
        hit = SearchHit(42.0, 42.0, 0.9, "ep.mp4", match_kind="frame")
        self.assertEqual(_thumb_max_drift_sec(hit), 0.3)

    def test_span_midpoint_keeps_proportional_budget(self):
        hit = SearchHit(0.0, 20.0, 0.8, "ep.mp4", match_kind="chunk")
        self.assertEqual(_thumb_max_drift_sec(hit), 7.0)

    def test_short_span_keeps_the_floor(self):
        hit = SearchHit(1.0, 2.0, 0.8, "ep.mp4", match_kind="frame")
        self.assertEqual(_thumb_max_drift_sec(hit), 1.5)


if __name__ == "__main__":
    unittest.main()
