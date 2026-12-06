"""Decode rate and queue math for the sidebar activity strip."""

import unittest

from src.app.indexing_progress import build_progress_token
from ui.widgets.sidebar_activity import (
    FrameRateTracker,
    format_frame_rate,
    format_search_seconds,
    queue_left,
)


class FrameRateTrackerTests(unittest.TestCase):
    def test_decode_samples_become_frames_per_second(self):
        tracker = FrameRateTracker()
        token_kwargs = dict(stage="decode", video_name="clip.mp4", file_index=1, file_total=4)
        first = build_progress_token(**token_kwargs, done=10, total=100)
        second = build_progress_token(**token_kwargs, done=20, total=100)
        self.assertEqual(queue_left(1, 4), 4)
        tracker.observe(stage="decode", file_index=1, done=10, now=1.0)
        rate = tracker.observe(stage="decode", file_index=1, done=20, now=1.5)
        self.assertAlmostEqual(rate, 20.0)
        self.assertIn("index_progress", first)
        self.assertIn("index_progress", second)
        self.assertEqual(format_frame_rate(rate), "20/s")

    def test_a_new_file_does_not_spike_the_rate(self):
        tracker = FrameRateTracker()
        tracker.observe(stage="decode", file_index=1, done=40, now=2.0)
        tracker.observe(stage="decode", file_index=1, done=50, now=3.0)
        rate = tracker.observe(stage="decode", file_index=2, done=5, now=3.1)
        self.assertAlmostEqual(rate, 10.0)

    def test_encode_progress_leaves_the_rate_alone(self):
        tracker = FrameRateTracker()
        tracker.observe(stage="decode", file_index=1, done=0, now=0.0)
        tracker.observe(stage="decode", file_index=1, done=8, now=1.0)
        rate = tracker.observe(stage="encode", file_index=1, done=80, now=1.2)
        self.assertAlmostEqual(rate, 8.0)
        self.assertEqual(format_frame_rate(0), "—")
        self.assertEqual(format_search_seconds(1.24, live=False), "1.2s")
        self.assertEqual(format_search_seconds(None, live=False), "—")


if __name__ == "__main__":
    unittest.main()
