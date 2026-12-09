import os
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

os.environ.setdefault("VIDEOSEEK_TEST_MODE", "1")

from src.services.indexing_runtime_status import (
    IndexSyncBusyError,
    clear_index_sync_running,
    get_index_sync_status,
    set_index_sync_running,
    try_acquire_index_sync,
)
from src.services.library_service import (
    list_library_video_entries,
    reconcile_ready_assets_with_lance,
)


class IndexSyncClaimTests(unittest.TestCase):
    def tearDown(self):
        clear_index_sync_running()

    def test_try_acquire_rejects_second_claim(self):
        self.assertTrue(try_acquire_index_sync("D:/lib_a"))
        self.assertFalse(try_acquire_index_sync("D:/lib_b"))
        self.assertTrue(get_index_sync_status()["index_sync_in_progress"])
        clear_index_sync_running()
        self.assertTrue(try_acquire_index_sync("D:/lib_b"))

    def test_set_index_sync_running_raises_when_busy(self):
        set_index_sync_running("D:/lib_a")
        with self.assertRaises(IndexSyncBusyError):
            set_index_sync_running("D:/lib_b")


class ReadyAssetReconcileTests(unittest.TestCase):
    def test_reconcile_demotes_ready_without_lance(self):
        meta = {
            "libraries": {
                "D:/videos": {
                    "files": {
                        "keep.mp4": {"vid": "vid_keep", "asset_state": "ready"},
                        "gone.mp4": {"vid": "vid_gone", "asset_state": "ready"},
                        "failed.mp4": {"vid": "vid_fail", "asset_state": "sync_failed"},
                    }
                }
            }
        }
        with patch(
            "src.services.library_service._lance_indexed_video_ids",
            return_value=frozenset({"vid_keep"}),
        ), patch(
            "src.services.library_service.get_local_model_asset_dirs",
            return_value={"base_dir": "D:/profile"},
        ), patch(
            "src.services.library_service._lance_video_has_vectors",
            return_value=False,
        ):
            demoted = reconcile_ready_assets_with_lance(meta, config={})
        self.assertEqual(demoted, 1)
        self.assertEqual(meta["libraries"]["D:/videos"]["files"]["keep.mp4"]["asset_state"], "ready")
        self.assertEqual(meta["libraries"]["D:/videos"]["files"]["gone.mp4"]["asset_state"], "missing_asset")
        self.assertEqual(meta["libraries"]["D:/videos"]["files"]["failed.mp4"]["asset_state"], "sync_failed")

    def test_reconcile_keeps_ready_when_bulk_ids_miss_but_lance_has_vectors(self):
        """Truncated get_lance_indexed_video_ids must not false-demote real Lance rows."""
        meta = {
            "libraries": {
                "D:/videos": {
                    "files": {
                        "keep.mp4": {"vid": "vid_keep", "asset_state": "ready"},
                        "hidden.mp4": {"vid": "vid_hidden", "asset_state": "ready"},
                    }
                }
            }
        }

        def _probe(video_id, *, config=None, profile_base_dir=""):
            return video_id == "vid_hidden"

        with patch(
            "src.services.library_service._lance_indexed_video_ids",
            return_value=frozenset({"vid_keep"}),
        ), patch(
            "src.services.library_service.get_local_model_asset_dirs",
            return_value={"base_dir": "D:/profile"},
        ), patch(
            "src.services.library_service._lance_video_has_vectors",
            side_effect=_probe,
        ):
            demoted = reconcile_ready_assets_with_lance(meta, config={})
        self.assertEqual(demoted, 0)
        self.assertEqual(meta["libraries"]["D:/videos"]["files"]["hidden.mp4"]["asset_state"], "ready")

    def test_reconcile_skips_when_lance_unavailable(self):
        meta = {
            "libraries": {
                "D:/videos": {
                    "files": {"a.mp4": {"vid": "vid_a", "asset_state": "ready"}},
                }
            }
        }
        with patch("src.services.library_service._lance_indexed_video_ids", return_value=None):
            self.assertEqual(reconcile_ready_assets_with_lance(meta, config={}), 0)
        self.assertEqual(meta["libraries"]["D:/videos"]["files"]["a.mp4"]["asset_state"], "ready")

    def test_lance_probe_failure_does_not_demote_ready(self):
        from src.services.library_service import _lance_video_has_vectors, reconcile_ready_assets_with_lance

        meta = {
            "libraries": {
                "D:/videos": {
                    "files": {"a.mp4": {"vid": "vid_a", "asset_state": "ready"}},
                }
            }
        }
        with (
            patch(
                "src.services.library_service._lance_indexed_video_ids",
                return_value=frozenset(),
            ),
            patch(
                "src.services.library_service.get_local_model_asset_dirs",
                return_value={"base_dir": "D:/profile"},
            ),
            patch(
                "src.storage.lance_search_index.lance_video_has_vectors",
                side_effect=RuntimeError("table locked"),
            ),
        ):
            self.assertTrue(_lance_video_has_vectors("vid_a", profile_base_dir="D:/profile"))
            self.assertEqual(reconcile_ready_assets_with_lance(meta, config={}), 0)
        self.assertEqual(meta["libraries"]["D:/videos"]["files"]["a.mp4"]["asset_state"], "ready")

    def test_list_library_video_entries_demotes_stale_ready(self):
        lib_root = os.path.abspath(os.path.join(tempfile.gettempdir(), "videoseek_list_ready_lib"))
        os.makedirs(lib_root, exist_ok=True)
        video_path = os.path.join(lib_root, "clip.mp4")
        if not os.path.isfile(video_path):
            with open(video_path, "wb") as handle:
                handle.write(b"fake")
        meta = {
            "libraries": {
                lib_root: {
                    "files": {
                        "clip.mp4": {"vid": "vid_missing_lance", "asset_state": "ready"},
                    }
                }
            }
        }
        with (
            patch("src.services.library_service.register_library_videos", return_value={"changed": False}),
            patch("src.services.library_service.load_model_metadata", return_value=meta),
            patch("src.services.library_service.load_config", return_value={}),
            patch(
                "src.services.library_service._lance_indexed_video_ids",
                return_value=frozenset(),
            ),
            patch(
                "src.services.library_service.get_local_model_asset_dirs",
                return_value={"base_dir": "D:/profile"},
            ),
            patch(
                "src.services.library_service._lance_video_has_vectors",
                return_value=False,
            ),
            patch("src.services.library_service.get_index_sync_status", return_value={"index_sync_in_progress": False}),
            patch("src.services.library_service.save_model_metadata") as save_meta,
        ):
            entries = list_library_video_entries(register=False)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["asset_state"], "missing_asset")
        self.assertEqual(meta["libraries"][lib_root]["files"]["clip.mp4"]["asset_state"], "missing_asset")
        save_meta.assert_called_once()


class LanceColumnScanTests(unittest.TestCase):
    def test_scan_all_column_values_uses_count_sized_search(self):
        try:
            from src.storage.lance_search_index import _scan_all_column_values
        except ImportError as exc:
            self.skipTest(f"optional deps missing: {exc}")

        class _Col:
            def __init__(self, values):
                self._values = values

            def to_pylist(self):
                return list(self._values)

        class _Arrow:
            def __init__(self, values):
                self.num_rows = len(values)
                self.column_names = ["video_id"]
                self._values = values

            def __getitem__(self, name):
                return _Col(self._values)

        class _Builder:
            def __init__(self, values):
                self._values = values
                self._limit = None

            def select(self, columns):
                return self

            def limit(self, n):
                self._limit = int(n)
                return self

            def to_arrow(self):
                if self._limit is None:
                    raise AssertionError("limit required")
                return _Arrow(self._values[: self._limit])

        class _Table:
            def __init__(self):
                self._values = ["vid_a", "vid_b", "vid_a"] * 10  # 30 rows

            def count_rows(self):
                return len(self._values)

            def search(self):
                return _Builder(self._values)

            def take_offsets(self, offsets):
                raise AssertionError("take_offsets should not run when count-sized search works")

        values = _scan_all_column_values(_Table(), "video_id")
        self.assertEqual(len(values), 30)
        self.assertEqual(set(values), {"vid_a", "vid_b"})


class LanceUpsertRestoreTests(unittest.TestCase):
    def setUp(self):
        from src.storage import lance_store

        lance_store._RECOVERED_UPSERT_PROFILES.clear()

    def tearDown(self):
        from src.storage import lance_store
        from src.storage.lance_search_index import _INDEXED_VIDEO_IDS_CACHE

        lance_store._RECOVERED_UPSERT_PROFILES.clear()
        _INDEXED_VIDEO_IDS_CACHE.clear()

    def test_upsert_restores_via_journal_when_append_fails(self):
        try:
            import lancedb  # noqa: F401
        except ImportError:
            self.skipTest("lancedb not installed")

        from src.storage.lance_search_index import get_lance_indexed_video_ids
        from src.storage.lance_store import (
            FRAMES_TABLE_NAME,
            upsert_profile_video_vectors_from_arrays,
        )

        vectors = np.random.randn(4, 8).astype(np.float32)
        timestamps = np.asarray([0.0, 1.0, 2.0, 3.0], dtype=np.float32)
        with tempfile.TemporaryDirectory() as tmp:
            profile_dir = os.path.join(tmp, "profile")
            os.makedirs(profile_dir, exist_ok=True)

            with patch(
                "src.storage.config_store.get_local_model_asset_dirs",
                return_value={"base_dir": profile_dir, "vector_dir": os.path.join(profile_dir, "vector")},
            ):
                first = upsert_profile_video_vectors_from_arrays(
                    "vid_restore",
                    vectors,
                    timestamps,
                    config={},
                    library_path=tmp,
                    video_path=os.path.join(tmp, "clip.mp4"),
                    chunks=[],
                )
                self.assertFalse(first.get("error"))
                self.assertIn("vid_restore", get_lance_indexed_video_ids(profile_dir))

                import src.storage.lance_store as lance_store

                real_append = lance_store._append_rows_to_table

                def _fail_frames_append(db, table_name, schema, rows):
                    if table_name == FRAMES_TABLE_NAME:
                        raise RuntimeError("simulated append failure")
                    return real_append(db, table_name, schema, rows)

                with patch.object(lance_store, "_append_rows_to_table", side_effect=_fail_frames_append):
                    failed = upsert_profile_video_vectors_from_arrays(
                        "vid_restore",
                        np.random.randn(2, 8).astype(np.float32),
                        np.asarray([0.0, 1.0], dtype=np.float32),
                        config={},
                        library_path=tmp,
                        video_path=os.path.join(tmp, "clip.mp4"),
                        chunks=[],
                    )
                self.assertTrue(failed.get("error"))
                from src.storage.lance_search_index import _INDEXED_VIDEO_IDS_CACHE

                _INDEXED_VIDEO_IDS_CACHE.clear()
                self.assertIn("vid_restore", get_lance_indexed_video_ids(profile_dir))

    def test_recover_interrupted_upsert_journal_after_process_kill(self):
        """Simulate kill after delete: journal remains; recovery restores other videos too."""
        try:
            import lancedb  # noqa: F401
        except ImportError:
            self.skipTest("lancedb not installed")

        from src.storage.lance_search_index import get_lance_indexed_video_ids
        from src.storage.lance_store import (
            FRAMES_TABLE_NAME,
            _delete_video_rows,
            _table_version,
            _write_upsert_journal,
            recover_interrupted_lance_upserts,
            upsert_profile_video_vectors_from_arrays,
        )
        from src.storage import lance_store

        with tempfile.TemporaryDirectory() as tmp:
            profile_dir = os.path.join(tmp, "profile")
            os.makedirs(profile_dir, exist_ok=True)
            dirs = {"base_dir": profile_dir, "vector_dir": os.path.join(profile_dir, "vector")}
            with patch("src.storage.config_store.get_local_model_asset_dirs", return_value=dirs):
                for vid, n in (("vid_keep", 3), ("vid_victim", 5)):
                    result = upsert_profile_video_vectors_from_arrays(
                        vid,
                        np.random.randn(n, 8).astype(np.float32),
                        np.arange(n, dtype=np.float32),
                        config={},
                        library_path=tmp,
                        video_path=os.path.join(tmp, f"{vid}.mp4"),
                        chunks=[],
                    )
                    self.assertFalse(result.get("error"), result)

                ids_before = get_lance_indexed_video_ids(profile_dir)
                self.assertEqual(ids_before, frozenset({"vid_keep", "vid_victim"}))

                # Simulate crash: journal written, delete done, process dies before append/clear.
                db = lance_store._connect_lance(profile_dir)
                pre_version = _table_version(db, FRAMES_TABLE_NAME)
                _write_upsert_journal(
                    profile_dir,
                    {
                        "video_id": "vid_victim",
                        "tables": [{"table": FRAMES_TABLE_NAME, "pre_version": pre_version}],
                    },
                )
                _delete_video_rows(db, FRAMES_TABLE_NAME, "vid_victim")
                from src.storage.lance_search_index import _INDEXED_VIDEO_IDS_CACHE

                _INDEXED_VIDEO_IDS_CACHE.clear()
                self.assertNotIn("vid_victim", get_lance_indexed_video_ids(profile_dir))
                self.assertIn("vid_keep", get_lance_indexed_video_ids(profile_dir))

                # New process: recover on connect/begin.
                lance_store._RECOVERED_UPSERT_PROFILES.clear()
                self.assertTrue(recover_interrupted_lance_upserts(profile_dir))
                _INDEXED_VIDEO_IDS_CACHE.clear()
                ids_after = get_lance_indexed_video_ids(profile_dir)
                self.assertEqual(ids_after, frozenset({"vid_keep", "vid_victim"}))
                self.assertFalse(os.path.isfile(lance_store._upsert_journal_path(profile_dir)))


class UpsertPathPreserveTests(unittest.TestCase):
    def test_upsert_refuses_empty_paths_when_location_read_fails(self):
        from src.storage.lance_store import upsert_profile_video_vectors_from_arrays

        vectors = np.random.randn(2, 8).astype(np.float32)
        timestamps = np.asarray([0.0, 1.0], dtype=np.float32)
        with tempfile.TemporaryDirectory() as tmp:
            profile_dir = os.path.join(tmp, "profile")
            os.makedirs(profile_dir, exist_ok=True)
            with patch(
                "src.storage.config_store.get_local_model_asset_dirs",
                return_value={"base_dir": profile_dir, "vector_dir": os.path.join(profile_dir, "vector")},
            ), patch(
                "src.storage.lance_store._read_stored_video_location",
                return_value=None,
            ):
                result = upsert_profile_video_vectors_from_arrays(
                    "vid_path",
                    vectors,
                    timestamps,
                    config={},
                    library_path="",
                    video_path="",
                    chunks=[],
                )
            self.assertIn("refusing path overwrite", str(result.get("error") or ""))


class UppercaseVideoPathNeighborTests(unittest.TestCase):
    def test_neighbor_fetch_matches_phone_style_filename_case(self):
        """Stored ``VID_001.mp4`` must still score when the hit path differs only by case."""
        try:
            import lancedb  # noqa: F401
        except ImportError:
            self.skipTest("lancedb not installed")

        from src.domain.search_hit import SearchHit
        from src.services.search_result_groups import fetch_hit_frame_vectors
        from src.storage.lance_search_index import LanceTableSearchIndex
        from src.storage.lance_store import (
            FRAMES_TABLE_NAME,
            _connect_lance,
            _list_table_names,
            upsert_profile_video_vectors_from_arrays,
        )

        vectors = np.eye(3, dtype=np.float32)
        timestamps = np.asarray([0.0, 1.0, 2.0], dtype=np.float32)
        with tempfile.TemporaryDirectory() as tmp:
            profile_dir = os.path.join(tmp, "profile")
            os.makedirs(profile_dir, exist_ok=True)
            stored_path = os.path.join(tmp, "VID_001.mp4")
            query_path = os.path.join(tmp, "vid_001.mp4")
            self.assertNotEqual(stored_path, query_path)
            # Keep the original filename casing in Lance, the way older indexes did,
            # so the neighbor read has to match case-insensitively.
            with patch(
                "src.storage.config_store.get_local_model_asset_dirs",
                return_value={"base_dir": profile_dir, "vector_dir": os.path.join(profile_dir, "vector")},
            ), patch(
                "src.storage.lance_store.canonicalize_video_path",
                side_effect=lambda path: os.path.normpath(str(path or "").strip()),
            ), patch(
                "src.storage.lance_store.normalize_lance_video_path_case",
                return_value={"ok": True, "updates": 0, "skipped": "test"},
            ):
                result = upsert_profile_video_vectors_from_arrays(
                    "vid_phone",
                    vectors,
                    timestamps,
                    config={},
                    library_path=tmp,
                    video_path=stored_path,
                    chunks=[],
                )
            self.assertFalse(result.get("error"), result)
            db = _connect_lance(profile_dir)
            self.assertIn(FRAMES_TABLE_NAME, _list_table_names(db))
            index = LanceTableSearchIndex(db.open_table(FRAMES_TABLE_NAME), config={"lance_ann_enabled": False})
            neighbors = index.fetch_neighbor_rows(
                video_path=query_path,
                center_sec=1.0,
                window_sec=0.5,
                video_id="vid_phone",
            )
            self.assertTrue(neighbors)
            grouped = index.fetch_neighbor_rows_grouped(
                [(query_path, 1.0, "vid_phone")],
                window_sec=0.5,
            )
            self.assertTrue(grouped[0])
            with patch(
                "src.services.search_assets.load_search_assets",
                return_value=(index, timestamps, [stored_path] * 3),
            ):
                found = fetch_hit_frame_vectors(
                    [SearchHit(1.0, 1.0, 0.9, query_path, video_id="vid_phone")],
                    {},
                )
            self.assertEqual(len(found), 1)
            self.assertIsNotNone(found[0])

    def test_neighbor_path_case_variants_across_move_and_copy(self):
        """Case variants (lower / original / upper / mixed) × moved / copied."""
        try:
            import lancedb  # noqa: F401
        except ImportError:
            self.skipTest("lancedb not installed")

        from src.storage.lance_search_index import LanceTableSearchIndex
        from src.storage.lance_store import (
            FRAMES_TABLE_NAME,
            _connect_lance,
            remap_lance_library_roots,
            upsert_profile_video_vectors_from_arrays,
        )

        # (label, stored filename, query filename)
        variants = [
            ("all_lower", "clip_001.mp4", "CLIP_001.MP4"),
            ("original", "Clip_001.mp4", "clip_001.mp4"),
            ("all_upper", "VID_001.MP4", "vid_001.mp4"),
            ("mixed", "MyTrip_01.Mov", "mytrip_01.mov"),
        ]
        vectors = np.eye(3, dtype=np.float32)
        timestamps = np.asarray([0.0, 1.0, 2.0], dtype=np.float32)

        for label, stored_name, query_name in variants:
            with self.subTest(case=label, scenario="moved"):
                with tempfile.TemporaryDirectory() as tmp:
                    profile_dir = os.path.join(tmp, "profile")
                    old_lib = os.path.join(tmp, "LibA")
                    new_lib = os.path.join(tmp, "LibB")
                    os.makedirs(profile_dir, exist_ok=True)
                    os.makedirs(old_lib, exist_ok=True)
                    os.makedirs(new_lib, exist_ok=True)
                    stored_path = os.path.join(old_lib, stored_name)
                    moved_query = os.path.join(new_lib, query_name)
                    with patch(
                        "src.storage.config_store.get_local_model_asset_dirs",
                        return_value={"base_dir": profile_dir, "vector_dir": os.path.join(profile_dir, "vector")},
                    ):
                        res = upsert_profile_video_vectors_from_arrays(
                            "vid_same",
                            vectors,
                            timestamps,
                            config={},
                            library_path=old_lib,
                            video_path=stored_path,
                            chunks=[],
                        )
                        self.assertFalse(res.get("error"), res)
                        remapped = remap_lance_library_roots(profile_dir, {old_lib: new_lib})
                        self.assertTrue(remapped.get("ok"), remapped)
                    db = _connect_lance(profile_dir)
                    index = LanceTableSearchIndex(db.open_table(FRAMES_TABLE_NAME), config={"lance_ann_enabled": False})
                    # Same video_id after move.
                    self.assertTrue(
                        index.fetch_neighbor_rows(
                            video_path=moved_query,
                            center_sec=1.0,
                            window_sec=0.5,
                            video_id="vid_same",
                        )
                    )
                    grouped = index.fetch_neighbor_rows_grouped([(moved_query, 1.0, "vid_same")], window_sec=0.5)
                    self.assertTrue(grouped[0])

            with self.subTest(case=label, scenario="copied"):
                with tempfile.TemporaryDirectory() as tmp:
                    profile_dir = os.path.join(tmp, "profile")
                    lib_dir = os.path.join(tmp, "LibCopy")
                    os.makedirs(profile_dir, exist_ok=True)
                    os.makedirs(lib_dir, exist_ok=True)
                    stored_path = os.path.join(lib_dir, stored_name)
                    query_path = os.path.join(lib_dir, query_name)
                    with patch(
                        "src.storage.config_store.get_local_model_asset_dirs",
                        return_value={"base_dir": profile_dir, "vector_dir": os.path.join(profile_dir, "vector")},
                    ):
                        res = upsert_profile_video_vectors_from_arrays(
                            "vid_original",
                            vectors,
                            timestamps,
                            config={},
                            library_path=lib_dir,
                            video_path=stored_path,
                            chunks=[],
                        )
                        self.assertFalse(res.get("error"), res)
                    db = _connect_lance(profile_dir)
                    index = LanceTableSearchIndex(db.open_table(FRAMES_TABLE_NAME), config={"lance_ann_enabled": False})
                    # Copied file gets a new mtime -> new video_id; path fallback must still recover vectors.
                    self.assertTrue(
                        index.fetch_neighbor_rows(
                            video_path=query_path,
                            center_sec=1.0,
                            window_sec=0.5,
                            video_id="vid_copied_new_mtime",
                        )
                    )
                    grouped = index.fetch_neighbor_rows_grouped(
                        [(query_path, 1.0, "vid_copied_new_mtime")],
                        window_sec=0.5,
                    )
                    self.assertTrue(grouped[0])


if __name__ == "__main__":
    unittest.main()
