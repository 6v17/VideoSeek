import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.services import vlm_shot_cache


def _row(src_in, src_out, visible, change="", **extra):
    return {"src_in": src_in, "src_out": src_out, "visible": visible, "change": change, **extra}


def _entries(rows, fingerprint="fp", stamp="stamp"):
    result = {}
    for row in rows:
        fp = row.get("fingerprint", fingerprint)
        st = row.get("source_stamp", stamp)
        result[vlm_shot_cache._entry_key(row["src_in"], row["src_out"], fp, st)] = {
            **row,
            "fingerprint": fp,
            "source_stamp": st,
            "updated_at": 1.0,
        }
    return result


class VlmShotCacheLookupTests(unittest.TestCase):
    def test_exact_range_is_preferred(self):
        entries = _entries([_row(0.0, 10.0, "走进房间")])
        hit = vlm_shot_cache.lookup(entries, 0.0, 10.0, "fp", stamp="stamp")
        assert hit == {"visible": "走进房间", "change": "", "match": "exact"}

    def test_recut_shot_reuses_the_nearest_cached_range(self):
        entries = _entries([_row(0.0, 10.0, "走进房间", "站到坐")])
        hit = vlm_shot_cache.lookup(entries, 0.3, 9.8, "fp", stamp="stamp")
        assert hit["visible"] == "走进房间"
        assert hit["change"] == "站到坐"
        assert hit["match"] == "range"
        assert (hit["cached_src_in"], hit["cached_src_out"]) == (0.0, 10.0)

    def test_different_picture_is_not_reused(self):
        # 2.0-10.0 against 0.0-10.0 overlaps 80%; one frame less drops below the floor.
        entries = _entries([_row(0.0, 10.0, "走进房间"), _row(12.0, 30.0, "开车")])
        assert vlm_shot_cache.lookup(entries, 2.0, 10.0, "fp", stamp="stamp")["match"] == "range"
        assert vlm_shot_cache.lookup(entries, 2.01, 10.0, "fp", stamp="stamp") is None
        assert vlm_shot_cache.lookup(entries, 11.0, 13.0, "fp", stamp="stamp") is None

    def test_best_candidate_wins_and_other_settings_miss(self):
        entries = _entries(
            [
                _row(0.0, 8.0, "旧切法"),
                _row(0.2, 10.1, "新切法"),
                _row(0.0, 10.0, "别的模型", fingerprint="other"),
                _row(0.0, 10.0, "换过的文件", source_stamp="replaced"),
            ]
        )
        hit = vlm_shot_cache.lookup(entries, 0.2, 10.0, "fp", stamp="stamp")
        assert hit["visible"] == "新切法"
        assert vlm_shot_cache.lookup(entries, 0.0, 10.0, "missing", stamp="stamp") is None
        assert vlm_shot_cache.lookup(entries, 0.0, 10.0, "fp", stamp="new_stamp") is None

    def test_degenerate_ranges_miss(self):
        entries = _entries([_row(0.0, 10.0, "走进房间")])
        assert vlm_shot_cache.lookup(entries, 5.0, 5.0, "fp", stamp="stamp") is None
        assert vlm_shot_cache.lookup({}, 0.0, 10.0, "fp", stamp="stamp") is None
        assert vlm_shot_cache.lookup(entries, 0.0, 10.0, "", stamp="stamp") is None


class VlmShotCacheStoreTests(unittest.TestCase):
    def test_stored_notes_round_trip_through_the_video_file(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / "ep01.mp4"
            source.write_bytes(b"video")
            config = {"data_root": temp_dir}
            stamp = vlm_shot_cache.source_stamp(str(source))

            vlm_shot_cache.store_entries(
                "vid1",
                str(source),
                [_row(0.0, 2.0, "画面一", "变化一"), _row(2.0, 4.0, "画面二")],
                "fp",
                stamp=stamp,
                config=config,
            )

            entries = vlm_shot_cache.load_entries("vid1", config=config)
            hit = vlm_shot_cache.lookup(entries, 0.2, 1.9, "fp", stamp=stamp)
            assert hit == {
                "visible": "画面一",
                "change": "变化一",
                "match": "range",
                "cached_src_in": 0.0,
                "cached_src_out": 2.0,
            }
            assert vlm_shot_cache.lookup(entries, 2.0, 4.0, "fp", stamp=stamp) == {
                "visible": "画面二",
                "change": "",
                "match": "exact",
            }
            cache_file = Path(vlm_shot_cache.cache_path("vid1", config=config))
            assert cache_file.parent.name == "shots"
            assert cache_file.name == "vid1.json"
            assert cache_file.is_file()

    def test_cache_file_keeps_only_the_newest_notes_under_the_cap(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / "ep01.mp4"
            source.write_bytes(b"video")
            config = {"data_root": temp_dir}
            stamp = vlm_shot_cache.source_stamp(str(source))
            with patch.object(vlm_shot_cache, "MAX_ENTRIES_PER_VIDEO", 3):
                with patch.object(vlm_shot_cache.time, "time", return_value=100.0):
                    vlm_shot_cache.store_entries(
                        "vid1", str(source), [_row(0.0, 1.0, "A"), _row(1.0, 2.0, "B")], "fp", stamp=stamp, config=config
                    )
                with patch.object(vlm_shot_cache.time, "time", return_value=200.0):
                    vlm_shot_cache.store_entries(
                        "vid1", str(source), [_row(2.0, 3.0, "C"), _row(3.0, 4.0, "D")], "fp", stamp=stamp, config=config
                    )

            entries = vlm_shot_cache.load_entries("vid1", config=config)
            notes = {row["visible"] for row in entries.values()}
            assert notes == {"A", "C", "D"}


if __name__ == "__main__":
    unittest.main()
