"""search_assets messaging when Lance is missing."""

from __future__ import annotations

import tempfile
import unittest
from unittest.mock import patch

from src.services import search_assets


class SearchAssetsMissingLanceTests(unittest.TestCase):
    def setUp(self):
        search_assets.invalidate_search_asset_caches()

    @patch("src.services.search_assets.logger")
    @patch("src.storage.video_id_migration.legacy_npy_vectors_present", return_value=True)
    @patch("src.services.search_assets.lance_search_is_ready", return_value=False)
    @patch("src.services.search_assets.get_local_model_asset_dirs", return_value={"base_dir": "D:/profile"})
    def test_load_search_assets_errors_when_legacy_npy_present(
        self,
        _mock_dirs,
        _mock_ready,
        _mock_legacy,
        mock_logger,
    ):
        result = search_assets.load_search_assets({})

        self.assertEqual(result, (None, None, None))
        mock_logger.error.assert_called()
        message = str(mock_logger.error.call_args.args[0])
        self.assertIn("legacy npy", message.lower())

    @patch("src.services.search_assets.logger")
    @patch("src.storage.video_id_migration.legacy_npy_vectors_present", return_value=False)
    @patch("src.services.search_assets.lance_search_is_ready", return_value=False)
    @patch("src.services.search_assets.get_local_model_asset_dirs", return_value={"base_dir": "D:/profile"})
    def test_load_search_assets_warns_when_no_legacy_npy(
        self,
        _mock_dirs,
        _mock_ready,
        _mock_legacy,
        mock_logger,
    ):
        result = search_assets.load_search_assets({})

        self.assertEqual(result, (None, None, None))
        mock_logger.warning.assert_called()
        mock_logger.error.assert_not_called()

    def test_frame_asset_cache_hits_without_import_state_file(self):
        sentinel = object()
        with tempfile.TemporaryDirectory() as temp_dir:
            with (
                patch("src.services.search_assets.lance_search_is_ready", return_value=True),
                patch(
                    "src.services.search_assets.get_local_model_asset_dirs",
                    return_value={"base_dir": temp_dir},
                ),
                patch(
                    "src.services.search_assets.load_lance_frame_search_assets",
                    return_value=(sentinel, None, None),
                ) as load_assets,
            ):
                first = search_assets.load_search_assets({})
                second = search_assets.load_search_assets({})

        self.assertIs(first[0], sentinel)
        self.assertIs(second[0], sentinel)
        self.assertEqual(load_assets.call_count, 1)


class LibraryAssetCacheTests(unittest.TestCase):
    def setUp(self):
        search_assets.invalidate_search_asset_caches()

    def _frame_key(self, base_dir, library_path="", table_name="frames"):
        return (base_dir, library_path, table_name)

    def _load_distinct_frame_assets(self, count):
        """Load ``count`` distinct libraries, returning the loader mock."""
        with (
            patch(
                "src.services.search_assets.get_local_model_asset_dirs",
                return_value={"base_dir": "D:/profile"},
            ),
            patch(
                "src.services.search_assets.lance_cache_key_for_profile",
                side_effect=self._frame_key,
            ),
            patch(
                "src.services.search_assets.load_lance_frame_search_assets",
                side_effect=lambda *args, **kwargs: (object(), None, None),
            ) as load_assets,
        ):
            for index in range(count):
                search_assets.load_library_frame_search_assets(f"D:/lib{index}", {})
        return load_assets

    def test_library_frame_cache_is_bounded_and_evicts_oldest(self):
        load_assets = self._load_distinct_frame_assets(6)

        self.assertEqual(load_assets.call_count, 6)
        self.assertEqual(len(search_assets._LIBRARY_FRAME_ASSET_CACHE), 4)
        cache = search_assets._LIBRARY_FRAME_ASSET_CACHE
        # The two least-recently-used libraries were evicted, recent ones kept.
        self.assertNotIn(self._frame_key("D:/profile", search_assets.canonicalize_library_path("D:/lib0")), cache)
        self.assertNotIn(self._frame_key("D:/profile", search_assets.canonicalize_library_path("D:/lib1")), cache)
        self.assertIn(self._frame_key("D:/profile", search_assets.canonicalize_library_path("D:/lib5")), cache)

    def test_library_frame_cache_returns_cached_value_on_repeat(self):
        sentinel = object()
        with (
            patch(
                "src.services.search_assets.get_local_model_asset_dirs",
                return_value={"base_dir": "D:/profile"},
            ),
            patch(
                "src.services.search_assets.lance_cache_key_for_profile",
                side_effect=self._frame_key,
            ),
            patch(
                "src.services.search_assets.load_lance_frame_search_assets",
                return_value=(sentinel, None, None),
            ) as load_assets,
        ):
            first = search_assets.load_library_frame_search_assets("D:/lib-a", {})
            second = search_assets.load_library_frame_search_assets("D:/lib-a", {})

        self.assertEqual(load_assets.call_count, 1)
        self.assertIs(first[0], second[0])

    def test_invalidate_clears_library_caches(self):
        self._load_distinct_frame_assets(2)

        self.assertEqual(len(search_assets._LIBRARY_FRAME_ASSET_CACHE), 2)
        search_assets.invalidate_search_asset_caches()
        self.assertEqual(len(search_assets._LIBRARY_FRAME_ASSET_CACHE), 0)
        self.assertEqual(len(search_assets._LIBRARY_CHUNK_ASSET_CACHE), 0)

    def test_library_chunk_cache_is_bounded(self):
        def _loader(*args, **kwargs):
            return (object(), None, None)

        with (
            patch(
                "src.services.search_assets.get_local_model_asset_dirs",
                return_value={"base_dir": "D:/profile"},
            ),
            patch(
                "src.services.search_assets.lance_cache_key_for_profile",
                side_effect=lambda base_dir, library_path="", table_name="chunks": (
                    base_dir,
                    library_path,
                    table_name,
                ),
            ),
            patch(
                "src.services.search_assets.load_lance_chunk_search_assets",
                side_effect=_loader,
            ) as load_assets,
        ):
            for index in range(6):
                search_assets.load_library_chunk_search_assets(f"D:/lib{index}", {})

        self.assertEqual(load_assets.call_count, 6)
        self.assertEqual(len(search_assets._LIBRARY_CHUNK_ASSET_CACHE), 4)


if __name__ == "__main__":
    unittest.main()
