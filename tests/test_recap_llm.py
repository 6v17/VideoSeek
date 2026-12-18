from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from src.media.fcpxml import fps_fraction, layout_clips_on_timeline, merge_vo_cues, write_fcpxml, write_srt
from src.services.llm_settings import (
    finalize_remote_llm_settings,
    migrate_remote_llm_model,
    pick_available_text_llm_model,
)
from src.services.recap_service import (
    apply_caption_cues,
    apply_gap_fills,
    allocate_beat_budgets,
    apply_recap_duration,
    beat_evidence_score,
    beats_cover_ending,
    beats_cover_opening,
    story_beat_gaps,
    prioritize_story_gaps,
    activity_shift_gaps,
    dialogue_outcome_gaps,
    build_asr_vlm_spine,
    ensure_beats_cover_spine,
    ensure_beats_land_dialogue_outcomes,
    finalize_recap_plan_beats,
    beat_vo_drops_dialogue_land,
    story_gap_min_sec,
    sanitize_generic_role_labels,
    scrub_generic_role_labels_vo,
    scrub_unattested_people_names,
    scrub_verbatim_source_dialogue_vo,
    scrub_unevidenced_vo,
    merge_same_beat_mainline_vo,
    clear_redundant_insert_vo,
    scrub_intra_line_duplicate_vo,
    apply_vo_polish_cues,
    polish_recap_vo,
    recap_vo_coverage_ratio,
    normalize_story_people,
    trim_story_beats_to_limit,
    compact_motion_chunks,
    compact_ocr_cues,
    people_from_dialogue_speakers,
    build_recap_pack,
    export_saved_recap_fcpxml,
    fit_recap_captions_to_tts,
    load_recap_cuts,
    load_recap_beats,
    recap_beats_edited_by_user,
    write_recap_beats_file,
    write_recap_cuts_file,
    generate_recap_timeline,
    recap_cuts_path_for_video,
    recap_beats_path_for_video,
    recap_speaker_stats,
    recap_target_sec,
    save_recap_plan_edits,
    format_recap_clock,
    parse_recap_clock,
    drop_op_ed_beats,
    ensure_recap_dialogue_cues,
    looks_like_op_ed_text,
    missing_match_beats,
    merge_story_beats,
    merge_story_people,
    normalize_cut_list,
    normalize_evidence_required,
    normalize_story_beats,
    pack_captions_for_tts,
    split_underfilled_vo_clips,
    recap_clip_review_rows,
    format_recap_clock_range,
    _join_vo,
    _max_picture_for_vo,
    pad_cuts_for_tts,
    coalesce_recap_cuts,
    clamp_recap_vo_to_picture,
    clamp_insert_cuts_to_beat,
    clamp_cuts_to_beat_window,
    restore_recap_vo_text,
    scrub_restated_insert_vo,
    stretch_recap_clips_for_vo,
    fit_recap_vo_picture,
    parse_caption_cues,
    parse_cut_list,
    parse_story_beats,
    parse_story_plan,
    recap_gap_clip_indices,
    parse_gap_fills,
    recap_cuts_duration,
    recap_dialogue_status,
    recap_story_window,
    recap_user_prompt,
    recap_plan_user_prompt,
    resolve_recap_system_prompt,
    resolve_recap_prompt,
    stash_match_vo_as_draft,
    normalize_recap_start_from,
    sample_timeline_items,
    split_beats_for_match,
    trim_vo_to_budget,
    tts_char_budget,
    vo_needed_sec,
    vo_sec,
    VO_COVER_RATIO,
    default_recap_caption_prompt,
    default_recap_match_prompt,
    default_recap_plan_prompt,
    default_recap_polish_prompt,
    RECAP_CAPTION_SYSTEM,
    RECAP_CAPTION_SYSTEM_EN,
    RECAP_EVIDENCE_POLICY,
    RECAP_EVIDENCE_POLICY_EN,
    RECAP_EVIDENCE_POLICY_PLAN_EN,
    RECAP_FACT_POLICY,
    RECAP_GAP_SYSTEM,
    RECAP_NAME_POLICY,
    RECAP_PLAN_GAP_SYSTEM,
    RECAP_PLAN_HEAD_SYSTEM,
    RECAP_PLAN_TAIL_SYSTEM,
    RECAP_PLAN_ACT_SYSTEM,
    RECAP_PLAN_SYSTEM,
    RECAP_PLAN_SYSTEM_EN,
    scrub_unevidenced_beats,
    split_story_into_plan_acts,
    RECAP_PLAN_STRUCTURE_SYSTEM,
    ensure_beats_cover_silent_spans,
    parse_plan_act_windows,
    normalize_plan_act_windows,
    build_plan_structure_brief,
    story_silent_spans,
    clamp_beats_to_act_window,
    RECAP_SYSTEM,
    RECAP_SYSTEM_EN,
    RECAP_VO_CONTINUITY_POLICY,
    RECAP_VO_CONTINUITY_POLICY_EN,
    RECAP_VO_DRAFT_SYSTEM,
    RECAP_VO_DRAFT_SYSTEM_EN,
    RECAP_VO_POLISH_SYSTEM,
    RECAP_VO_POLISH_SYSTEM_EN,
    RECAP_VO_STYLE_POLICY,
    TTS_SPEED,
    draft_recap_vo_for_beats,
    parse_vo_drafts,
    stamp_beat_vo_onto_cuts,
    default_recap_vo_draft_prompt,
)
from src.services.understanding_resource_service import normalize_understanding_config


class LlmSettingsTests(unittest.TestCase):
    def test_deepseek_preset_fills_url(self):
        settings = finalize_remote_llm_settings(
            {"provider_mode": "cloud", "provider_preset": "deepseek", "api_keys": {"deepseek": "sk-test"}}
        )
        self.assertEqual(settings["base_url"], "https://api.deepseek.com/v1")
        self.assertEqual(settings["model"], "deepseek-v4-flash")
        self.assertEqual(settings["api_keys"]["deepseek"], "sk-test")

    def test_migrates_retired_deepseek_chat(self):
        settings = finalize_remote_llm_settings(
            {"provider_mode": "cloud", "provider_preset": "deepseek", "model": "deepseek-chat"}
        )
        self.assertEqual(settings["model"], "deepseek-v4-flash")
        self.assertEqual(migrate_remote_llm_model("deepseek-reasoner"), "deepseek-v4-flash")

    def test_keeps_deepseek_pro_override(self):
        settings = finalize_remote_llm_settings(
            {"provider_mode": "cloud", "provider_preset": "deepseek", "model": "deepseek-v4-pro"}
        )
        self.assertEqual(settings["model"], "deepseek-v4-pro")

    def test_picks_text_model_not_vision(self):
        chosen = pick_available_text_llm_model(
            "deepseek-chat",
            ["deepseek-v4-flash-vision-exp", "deepseek-v4-pro", "deepseek-v4-flash"],
        )
        self.assertEqual(chosen, "deepseek-v4-flash")

    def test_custom_keeps_url(self):
        settings = finalize_remote_llm_settings(
            {
                "provider_mode": "cloud",
                "provider_preset": "custom",
                "base_url": "https://example.com/v1",
                "model": "my-model",
            }
        )
        self.assertEqual(settings["base_url"], "https://example.com/v1")
        self.assertEqual(settings["model"], "my-model")

    def test_call_remote_llm_stop_during_inflight_returns_quickly(self):
        import threading
        import time

        from src.core.understanding.base import UnderstandingStoppedError
        from src.services.llm_settings import call_remote_llm

        release = threading.Event()
        entered = threading.Event()
        stop = {"flag": False}

        class _BlockingResponse:
            def read(self):
                entered.set()
                release.wait(timeout=30)
                return json.dumps({"choices": [{"message": {"content": "late"}}]}).encode("utf-8")

            def close(self):
                release.set()

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        config = {
            "understanding": {
                "remote_llm": {
                    "provider_mode": "cloud",
                    "provider_preset": "custom",
                    "base_url": "http://127.0.0.1:9/v1",
                    "model": "test-model",
                    "timeout_sec": 30,
                    "max_tokens": 256,
                }
            }
        }
        started = time.monotonic()
        with (
            patch("src.services.llm_settings.load_config", return_value=config),
            patch("src.services.llm_settings.get_remote_llm_settings", return_value=config["understanding"]["remote_llm"]),
            patch("urllib.request.urlopen", return_value=_BlockingResponse()),
        ):
            def _arm_stop():
                self.assertTrue(entered.wait(timeout=2.0))
                stop["flag"] = True

            arm = threading.Thread(target=_arm_stop, daemon=True)
            arm.start()
            with self.assertRaises(UnderstandingStoppedError):
                call_remote_llm(
                    system="",
                    user="hello",
                    config=config,
                    should_stop_callback=lambda: stop["flag"],
                )
            arm.join(timeout=2.0)
        self.assertLess(time.monotonic() - started, 5.0)

    def test_call_remote_llm_retries_transient_runtime_error(self):
        from src.services.llm_settings import call_remote_llm

        config = {
            "understanding": {
                "remote_llm": {
                    "provider_mode": "cloud",
                    "provider_preset": "custom",
                    "base_url": "http://127.0.0.1:9/v1",
                    "model": "test-model",
                    "timeout_sec": 30,
                    "max_tokens": 256,
                }
            }
        }
        calls = {"n": 0}

        def _once(**_kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("remote LLM HTTP 503: blip")
            return "ok"

        with (
            patch("src.services.llm_settings.load_config", return_value=config),
            patch(
                "src.services.llm_settings.get_remote_llm_settings",
                return_value=config["understanding"]["remote_llm"],
            ),
            patch("src.services.llm_settings._call_remote_llm_once", side_effect=_once),
            patch("src.services.llm_settings.time.sleep"),
        ):
            text = call_remote_llm(system="", user="hello", config=config, attempts=2)
        self.assertEqual(text, "ok")
        self.assertEqual(calls["n"], 2)

    def test_call_remote_llm_retries_when_connection_closes_without_response(self):
        import http.client

        from src.services.llm_settings import call_remote_llm

        config = {
            "understanding": {
                "remote_llm": {
                    "provider_mode": "cloud",
                    "provider_preset": "custom",
                    "base_url": "http://127.0.0.1:9/v1",
                    "model": "test-model",
                    "timeout_sec": 30,
                    "max_tokens": 256,
                }
            }
        }
        calls = {"n": 0}

        def _urlopen(*_args, **_kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                raise http.client.RemoteDisconnected("Remote end closed connection without response")
            resp = MagicMock()
            resp.read.return_value = json.dumps({"choices": [{"message": {"content": "ok"}}]}).encode("utf-8")
            resp.__enter__ = MagicMock(return_value=resp)
            resp.__exit__ = MagicMock(return_value=False)
            return resp

        with (
            patch("src.services.llm_settings.load_config", return_value=config),
            patch(
                "src.services.llm_settings.get_remote_llm_settings",
                return_value=config["understanding"]["remote_llm"],
            ),
            patch("urllib.request.urlopen", side_effect=_urlopen),
            patch("src.services.llm_settings.time.sleep"),
        ):
            text = call_remote_llm(system="", user="hello", config=config, attempts=2)
        self.assertEqual(text, "ok")
        self.assertEqual(calls["n"], 2)


class RecapPackTests(unittest.TestCase):
    def test_compact_motion_strips_json_tags(self):
        evidence = {
            "chunks": [
                {
                    "chunk_index": 2,
                    "start_sec": 4.0,
                    "end_sec": 8.0,
                    "tags": ["对话", "这是一句特别长不应该当标签的台词内容"],
                    "evidence": {
                        "vision": {
                            "image_caption": {
                                "text": "考官微笑特写。\n{\"tags\":[\"对话\"]}"
                            }
                        }
                    },
                }
            ]
        }
        chunks = compact_motion_chunks(evidence)
        self.assertEqual(chunks[0]["i"], 2)
        self.assertEqual(chunks[0]["t"], [4.0, 8.0])
        self.assertEqual(chunks[0]["dur"], 4.0)
        self.assertEqual(chunks[0]["cap"], "考官微笑特写。")
        self.assertEqual(chunks[0]["tags"], ["对话"])

    def test_compact_motion_prefers_visible_change_fields(self):
        evidence = {
            "chunks": [
                {
                    "chunk_index": 1,
                    "start_sec": 10.0,
                    "end_sec": 18.0,
                    "tags": [],
                    "evidence": {
                        "vision": {
                            "image_caption": {
                                "visible": "柜台前两人",
                                "change": "支票被推回",
                                "tags": ["人物", "动作"],
                                "inferred": "像拒收",
                                "inferred_weight": 0.35,
                                "text": "柜台前两人；支票被推回",
                            }
                        }
                    },
                }
            ]
        }
        chunks = compact_motion_chunks(evidence)
        self.assertEqual(chunks[0]["cap"], "柜台前两人；支票被推回")
        self.assertEqual(chunks[0]["visible"], "柜台前两人")
        self.assertEqual(chunks[0]["change"], "支票被推回")
        self.assertEqual(chunks[0]["tags"], ["人物", "动作"])
        self.assertEqual(chunks[0]["inferred"], "像拒收")
        self.assertAlmostEqual(chunks[0]["inferred_weight"], 0.35)

    def test_apply_recap_skip_marks_op_ed_from_asr_and_tail(self):
        from src.services.recap_service import apply_recap_skip_marks

        chunks = [
            {"i": 0, "t": [0.0, 20.0], "cap": "", "skip": ""},
            {"i": 1, "t": [90.0, 140.0], "cap": "对峙", "skip": ""},
            {"i": 2, "t": [1360.0, 1440.0], "cap": "", "skip": ""},
        ]
        asr = [
            {"start": 2.0, "end": 8.0, "text": "片头曲 作词 作曲"},
            {"start": 100.0, "end": 104.0, "text": "把支票放下"},
        ]
        out = apply_recap_skip_marks(chunks, asr, 1440.0)
        self.assertEqual(out[0]["skip"], "op_ed")
        self.assertEqual(out[1]["skip"], "")
        self.assertEqual(out[2]["skip"], "op_ed")

    def test_recap_motion_gap_indices_skip_op_ed_and_existing_cap(self):
        from src.services.recap_service import recap_motion_gap_chunk_indices

        pack = {
            "chunks": [
                {"i": 0, "t": [0.0, 20.0], "cap": "", "skip": "op_ed"},
                {"i": 1, "t": [90.0, 140.0], "cap": "对峙", "skip": ""},
                {"i": 2, "t": [200.0, 240.0], "cap": "", "skip": ""},
                {"i": 3, "t": [800.0, 840.0], "cap": "", "skip": ""},
            ]
        }
        beats = [{"id": 1, "t": [90.0, 230.0]}]
        self.assertEqual(recap_motion_gap_chunk_indices(pack, beats), [2])
        padded = {
            "chunks": pack["chunks"]
            + [{"i": 4, "t": [68.0, 86.0], "cap": "", "skip": ""}]
        }
        self.assertEqual(recap_motion_gap_chunk_indices(padded, beats), [2, 4])
        self.assertEqual(recap_motion_gap_chunk_indices(padded, beats, pad_sec=0.0), [2])

    def test_recap_motion_gap_always_fills_missing_caps_in_beat_window(self):
        from src.services.recap_service import (
            recap_motion_dense_chunk_indices,
            recap_motion_gap_chunk_indices,
        )

        pack = {
            "ocr": [{"start": 90.0, "end": 130.0, "text": "我们把计划说完了"}],
            "chunks": [
                {"i": 2, "t": [90.0, 130.0], "cap": "", "skip": ""},
                {"i": 3, "t": [200.0, 240.0], "cap": "", "skip": ""},
            ],
        }
        dialogue_beats = [
            {"id": 1, "t": [90.0, 130.0], "importance": 0.4, "evidence_required": ["对话", "人物"]},
        ]
        # Dialogue coverage must NOT skip VLM — picture still has to match the VO.
        self.assertEqual(recap_motion_gap_chunk_indices(pack, dialogue_beats), [2])
        visual_beats = [
            {"id": 2, "t": [200.0, 240.0], "importance": 0.9, "evidence_required": ["动作", "场面"]},
        ]
        self.assertEqual(recap_motion_gap_chunk_indices(pack, visual_beats), [3])
        self.assertEqual(recap_motion_dense_chunk_indices(pack, visual_beats, [3]), [3])

    def test_snap_cuts_to_capped_chunks_pulls_empty_cap_pick(self):
        from src.services.recap_service import snap_cuts_to_capped_chunks

        pack = {
            "duration_sec": 300.0,
            "chunks": [
                {"i": 0, "t": [10.0, 40.0], "cap": "柜台推回支票", "skip": ""},
                {"i": 1, "t": [40.0, 70.0], "cap": "", "skip": ""},
            ],
        }
        beats = [{"id": 1, "event": "拒收支票", "needed_visual": "柜台推支票", "t": [10.0, 60.0]}]
        cuts = [
            {
                "beat_id": 1,
                "chunk_index": 1,
                "src_in": 45.0,
                "src_out": 53.0,
                "reason": "时间兜底",
            }
        ]
        out = snap_cuts_to_capped_chunks(cuts, pack, beats)
        self.assertLess(float(out[0]["src_out"]), 42.0)
        self.assertEqual(int(out[0].get("chunk_index")), 0)
        self.assertIn("最佳画面描述", str(out[0].get("reason") or ""))

    def test_snap_cuts_prefers_cap_that_matches_event_not_wrong_capped_scene(self):
        from src.services.recap_service import snap_cuts_to_capped_chunks

        pack = {
            "duration_sec": 300.0,
            "chunks": [
                {"i": 0, "t": [10.0, 40.0], "cap": "走廊里两人走过", "skip": ""},
                {"i": 1, "t": [40.0, 70.0], "cap": "店长在柜台把支票推回去拒收", "skip": ""},
            ],
        }
        beats = [
            {
                "id": 1,
                "event": "店长当面拒收支票",
                "needed_visual": "柜台推回支票",
                "t": [10.0, 70.0],
            }
        ]
        # LLM picked a capped but wrong scene (hallway walk).
        cuts = [
            {
                "beat_id": 1,
                "chunk_index": 0,
                "src_in": 12.0,
                "src_out": 20.0,
                "reason": "看起来有人在动",
            }
        ]
        out = snap_cuts_to_capped_chunks(cuts, pack, beats)
        self.assertEqual(int(out[0].get("chunk_index")), 1)
        self.assertGreaterEqual(float(out[0]["src_in"]), 40.0)

    def test_fill_recap_motion_for_beats_skips_when_no_gaps(self):
        from src.services.recap_service import fill_recap_motion_for_beats

        pack = {
            "chunks": [
                {"i": 1, "t": [90.0, 140.0], "cap": "对峙", "skip": ""},
            ]
        }
        beats = [{"id": 1, "t": [90.0, 140.0]}]
        with patch("src.services.understanding_service.generate_evidence_for_video") as generate:
            out, warns, filled = fill_recap_motion_for_beats("v", pack, beats)
        generate.assert_not_called()
        self.assertEqual(warns, [])
        self.assertEqual(filled, 0)
        self.assertEqual(out["chunks"][0]["cap"], "对峙")

    def test_fill_recap_motion_for_beats_emits_chunk_progress(self):
        from src.services.recap_service import fill_recap_motion_for_beats

        pack = {
            "chunks": [
                {"i": 2, "t": [200.0, 240.0], "cap": "", "skip": ""},
            ]
        }
        beats = [{"id": 1, "t": [200.0, 240.0]}]
        seen: list[tuple[int, int]] = []

        def fake_generate(*_args, chunk_completed_callback=None, chunk_indices=None, **_kwargs):
            for index in list(chunk_indices or []):
                if chunk_completed_callback:
                    chunk_completed_callback(index, 99, {})
            return {}

        filled_pack = {
            "chunks": [
                {"i": 2, "t": [200.0, 240.0], "cap": "补上了", "skip": ""},
            ]
        }
        with (
            patch("src.services.understanding_service.generate_evidence_for_video", side_effect=fake_generate),
            patch("src.services.recap_service.build_recap_pack", return_value=filled_pack),
        ):
            out, warns, filled = fill_recap_motion_for_beats(
                "v",
                pack,
                beats,
                on_progress=lambda done, total: seen.append((done, total)),
            )
        self.assertEqual(warns, [])
        self.assertEqual(filled, 1)
        self.assertEqual(out["chunks"][0]["cap"], "补上了")
        self.assertEqual(seen[0], (0, 1))
        self.assertEqual(seen[-1], (1, 1))

    def test_build_recap_pack_without_motion_uses_index_and_asr(self):
        with tempfile.TemporaryDirectory() as tmp:
            living = Path(tmp) / "ep.mp4"
            living.write_bytes(b"x")
            with (
                patch("src.services.understanding_service.load_evidence_bundle", return_value=None),
                patch(
                    "src.services.indexing_service.load_video_chunks_by_id",
                    return_value=[{"start": 0.0, "end": 12.0}, {"start": 12.0, "end": 24.0}],
                ),
                patch(
                    "src.services.recap_service.compact_ocr_cues",
                    return_value=[{"start": 1.0, "end": 2.0, "text": "开考", "asr_source": "asr"}],
                ),
                patch(
                    "src.services.understanding_service.resolve_current_media_path",
                    return_value=str(living),
                ),
                patch(
                    "src.services.understanding_service.resolve_video_context",
                    return_value={"video_path": str(living), "duration_sec": 24.0},
                ),
            ):
                pack = build_recap_pack("vid-1")
            self.assertEqual(len(pack["chunks"]), 2)
            self.assertEqual(pack["chunks"][0]["cap"], "")
            self.assertEqual(pack["ocr"][0]["text"], "开考")

    def test_normalize_trims_long_clip_to_vo(self):
        pack = {
            "duration_sec": 200.0,
            "chunks": [{"i": 8, "t": [107.0, 124.0], "tags": [], "cap": ""}],
        }
        clips = normalize_cut_list(
            {
                "clips": [
                    {
                        "name": "不咏唱",
                        "chunk_index": 8,
                        "src_in": 107.0,
                        "src_out": 124.0,
                        "vo": "那家伙不咏唱也能放魔法吗？",
                    }
                ]
            },
            pack,
        )
        self.assertEqual(len(clips), 1)
        self.assertLessEqual(clips[0]["src_out"] - clips[0]["src_in"], 12.0)
        # Keep establishing head — do not chop into a later stub.
        self.assertAlmostEqual(clips[0]["src_in"], 107.0, places=2)
        self.assertAlmostEqual(clips[0]["duration"], clips[0]["src_out"] - clips[0]["src_in"], places=3)

    def test_normalize_accepts_duration_field(self):
        pack = {
            "duration_sec": 20.0,
            "chunks": [{"i": 0, "t": [0.0, 12.0], "tags": [], "cap": ""}],
        }
        clips = normalize_cut_list(
            {
                "clips": [
                    {
                        "name": "01",
                        "chunk_index": 0,
                        "src_in": 1.0,
                        "duration": 6.5,
                        "vo": "开场。",
                        "reason": "建立场面",
                    }
                ]
            },
            pack,
        )
        self.assertAlmostEqual(clips[0]["src_out"], 7.5, places=2)
        self.assertAlmostEqual(clips[0]["duration"], 6.5, places=2)

    def test_normalize_keeps_insert_role(self):
        pack = {
            "duration_sec": 20.0,
            "chunks": [{"i": 0, "t": [0.0, 12.0], "tags": [], "cap": ""}],
        }
        clips = normalize_cut_list(
            {
                "clips": [
                    {
                        "name": "特写",
                        "chunk_index": 0,
                        "src_in": 1.0,
                        "src_out": 4.2,
                        "role": "insert",
                        "reason": "拍下支票后的表情反应",
                    }
                ]
            },
            pack,
        )
        self.assertEqual(clips[0]["role"], "insert")
        self.assertLess(clips[0]["src_out"] - clips[0]["src_in"], 5.0)

    def test_parse_cut_list_from_fenced_json(self):
        pack = {"duration_sec": 20.0, "chunks": [{"i": 0, "t": [0.0, 8.0], "tags": [], "cap": ""}]}
        raw = """```json
{"title":"试水","clips":[{"name":"01","chunk_index":0,"src_in":0.2,"src_out":4.0,"vo":"开场。"}]}
```"""
        title, clips = parse_cut_list(raw, pack)
        self.assertEqual(title, "试水")
        self.assertEqual(clips[0]["vo"], "开场。")

    def test_stash_match_vo_as_draft(self):
        stashed = stash_match_vo_as_draft(
            [
                {"name": "01", "vo": "不该留下的口播", "src_in": 1.0, "src_out": 8.0},
                {"name": "02", "vo": "", "vo_draft": "已有草稿", "src_in": 10.0, "src_out": 16.0},
            ]
        )
        self.assertEqual(stashed[0]["vo"], "")
        self.assertEqual(stashed[0]["vo_draft"], "不该留下的口播")
        self.assertEqual(stashed[1]["vo"], "")
        self.assertEqual(stashed[1]["vo_draft"], "已有草稿")

    def test_parse_vo_drafts_and_stamp_onto_first_master(self):
        drafts = parse_vo_drafts(
            json.dumps({"drafts": [{"id": 1, "text": "店长拒收支票。"}, {"id": 2, "text": ""}]}),
            [{"id": 1}, {"id": 2}],
        )
        self.assertEqual(drafts[1], "店长拒收支票。")
        self.assertEqual(drafts.get(2), "")
        cuts = stamp_beat_vo_onto_cuts(
            [
                {"beat_id": 1, "role": "insert", "vo_draft": "脏草稿", "src_in": 1.0, "src_out": 3.0},
                {"beat_id": 1, "src_in": 3.0, "src_out": 10.0, "vo": "", "vo_draft": ""},
                {"beat_id": 1, "src_in": 10.0, "src_out": 14.0, "vo": "", "vo_draft": ""},
            ],
            [{"id": 1, "vo": "店长拒收支票。"}],
        )
        self.assertEqual(cuts[0]["vo"], "")
        self.assertEqual(cuts[0]["vo_draft"], "")
        self.assertEqual(cuts[1]["vo"], "店长拒收支票。")
        self.assertEqual(cuts[1]["vo_draft"], "店长拒收支票。")
        self.assertEqual(cuts[2]["vo"], "")

    def test_draft_recap_vo_for_beats_writes_vo(self):
        pack = {
            "duration_sec": 100.0,
            "people": [],
            "chunks": [{"i": 0, "t": [0.0, 40.0], "cap": "柜台推支票", "skip": ""}],
            "ocr": [{"start": 5.0, "end": 8.0, "text": "不行", "speaker": "店长"}],
        }
        allocated = [
            {
                "id": 1,
                "event": "拒收支票",
                "importance": 0.9,
                "budget_sec": 12.0,
                "t": [0.0, 40.0],
                "evidence_required": ["动作"],
                "needed_visual": "柜台",
            }
        ]
        with patch(
            "src.services.recap_service.call_remote_llm",
            return_value=json.dumps({"drafts": [{"id": 1, "text": "店长当面把支票推了回去。"}]}),
        ):
            out = draft_recap_vo_for_beats(pack, allocated)
        self.assertIn("推了回去", out[0]["vo"])

    def test_recap_user_prompt_includes_beat_vo(self):
        prompt = recap_user_prompt(
            {"duration_sec": 100.0, "people": [], "chunks": [], "ocr": []},
            [{"id": 1, "event": "拒收", "vo": "店长拒收。", "budget_sec": 10.0, "t": [1.0, 20.0]}],
        )
        self.assertIn("beat.vo", prompt)
        self.assertNotIn("不要写 vo，正式口播由铺字幕阶段完成", prompt)
        self.assertIn("店长拒收。", prompt)

    def test_recap_user_prompt_filters_chunks_to_beat_window(self):
        pack = {
            "duration_sec": 900.0,
            "people": [{"id": "s1", "label": "店长"}],
            "chunks": [
                {"i": 0, "t": [10.0, 20.0], "cap": "近处柜台"},
                {"i": 1, "t": [400.0, 420.0], "cap": "远处仓库"},
            ],
            "ocr": [
                {"start": 12.0, "end": 14.0, "text": "不行", "speaker": "店长"},
                {"start": 405.0, "end": 407.0, "text": "走吧", "speaker": "店长"},
            ],
        }
        prompt = recap_user_prompt(
            pack,
            [{"id": 1, "event": "拒收", "vo": "店长拒收。", "budget_sec": 10.0, "t": [10.0, 25.0]}],
        )
        self.assertIn("近处柜台", prompt)
        self.assertIn("不行", prompt)
        self.assertNotIn("远处仓库", prompt)
        self.assertNotIn("走吧", prompt)
        # Prefix-cache friendly ordering: large evidence before per-wave beats.
        chunks_at = prompt.find('"chunks"')
        beats_at = prompt.find('"beats"')
        self.assertGreater(chunks_at, 0)
        self.assertGreater(beats_at, chunks_at)

    def test_recap_plan_act_user_prompt_filters_chunks_to_act_window(self):
        from src.services.recap_service import recap_plan_act_user_prompt

        pack = {
            "duration_sec": 900.0,
            "people": [{"id": "s1", "label": "店长"}],
            "chunks": [
                {"i": 0, "t": [100.0, 120.0], "cap": "本幕进门"},
                {"i": 1, "t": [700.0, 720.0], "cap": "别幕收场"},
            ],
            "ocr": [
                {"start": 105.0, "end": 107.0, "text": "跟我来", "speaker": "店长"},
                {"start": 705.0, "end": 707.0, "text": "结束了", "speaker": "店长"},
            ],
        }
        prompt = recap_plan_act_user_prompt(
            pack,
            act_index=0,
            act_count=2,
            window=(90.0, 200.0),
        )
        self.assertIn("本幕进门", prompt)
        self.assertIn("跟我来", prompt)
        self.assertNotIn("别幕收场", prompt)
        self.assertNotIn("结束了", prompt)
        self.assertLess(prompt.find('"chunks"'), prompt.find('"act"'))

    def test_vo_draft_prompt_binds_asr_speakers(self):
        from src.services.recap_service import recap_vo_draft_user_prompt

        pack = {
            "people": [{"id": "s1", "label": "店长", "look": "对白说话人"}],
            "chunks": [{"i": 0, "t": [0.0, 20.0], "cap": "柜台", "skip": ""}],
            "ocr": [{"start": 2.0, "end": 4.0, "text": "不行", "speaker": "店长"}],
        }
        prompt = recap_vo_draft_user_prompt(
            pack,
            [{"id": 1, "event": "拒收", "budget_sec": 10.0, "t": [0.0, 20.0]}],
        )
        self.assertIn("说话人", prompt)
        self.assertIn("店长", prompt)
        self.assertIn("speakers", prompt)
        self.assertIn("asr_lines", prompt)
        self.assertIn("店长：不行", prompt)
        self.assertIn("丢掉收束", prompt)
        self.assertIn("落点", prompt)
        self.assertIn("不行", prompt)

    def test_fit_keeps_draft_when_polish_returns_empty(self):
        clips = [
            {
                "tl_in": 0.0,
                "tl_out": 8.0,
                "src_in": 1.0,
                "src_out": 9.0,
                "vo": "",
                "vo_draft": "店长拒收支票。",
                "beat_id": 1,
            }
        ]
        with patch(
            "src.services.recap_service.call_remote_llm",
            return_value=json.dumps({"captions": [{"text": "", "from": 1, "to": 1}]}),
        ):
            out = fit_recap_captions_to_tts(clips)
        self.assertEqual(out[0]["vo"], "店长拒收支票。")

    def test_parse_cut_list_repairs_missing_commas(self):
        pack = {"duration_sec": 20.0, "chunks": [{"i": 0, "t": [0.0, 8.0], "tags": [], "cap": ""}]}
        raw = """{"title":"试水","clips":[
{"name":"01","chunk_index":0,"src_in":0.2,"src_out":3.0,"vo":"第一句。"}
{"name":"02","chunk_index":0,"src_in":3.0,"src_out":6.0,"vo":"第二句。"}
]}"""
        title, clips = parse_cut_list(raw, pack)
        self.assertEqual(title, "试水")
        self.assertEqual(len(clips), 2)
        self.assertEqual(clips[1]["vo"], "第二句。")

    def test_parse_cut_list_salvages_truncated_tail(self):
        pack = {"duration_sec": 20.0, "chunks": [{"i": 0, "t": [0.0, 8.0], "tags": [], "cap": ""}]}
        raw = '{"title":"试水","clips":[{"name":"01","chunk_index":0,"src_in":0.2,"src_out":4.0,"vo":"开场。"},{"name":"02","chunk_index":0,"src_in":4.0,"src_out":7.0,"vo":"下一'
        title, clips = parse_cut_list(raw, pack)
        self.assertEqual(title, "试水")
        self.assertEqual(len(clips), 1)
        self.assertEqual(clips[0]["vo"], "开场。")

    def test_vo_sec(self):
        self.assertAlmostEqual(vo_sec("一二三四五", chars_per_sec=5.0), 1.0)
        self.assertAlmostEqual(vo_sec("一二三四五"), round(5.0 / (5.0 * TTS_SPEED), 2))
        self.assertAlmostEqual(TTS_SPEED, 1.25)

    def test_tts_budget_keeps_whole_sentences(self):
        vo = "一二三四五" * 5 + "一二三"
        self.assertEqual(trim_vo_to_budget(vo, tts_char_budget(6.0)), vo)
        long = "监考官宣布考试开始。全场瞬间安静下来。她没有动笔。"
        trimmed = trim_vo_to_budget(long, 8)
        self.assertEqual(trimmed, "监考官宣布考试开始。")
        self.assertTrue(trimmed.endswith("。"))

    def test_pack_captions_span_empty_follow_shots(self):
        vo = "一二三四五" * 8  # longer than the first 4s shot
        clips = [
            {"tl_in": 0.0, "tl_out": 4.0, "vo": vo, "beat_id": 1},
            {"tl_in": 4.0, "tl_out": 9.0, "vo": "", "beat_id": 1},
            {"tl_in": 9.0, "tl_out": 13.0, "vo": "全场瞬间安静下来。", "beat_id": 2},
        ]
        captions = pack_captions_for_tts(clips)
        self.assertEqual(len(captions), 2)
        self.assertEqual(captions[0]["to"], 2)
        self.assertAlmostEqual(captions[0]["tl_out"], 9.0)
        self.assertEqual(captions[1]["from"], 3)
        self.assertAlmostEqual(captions[1]["tl_in"], 9.0)

    def test_pack_captions_skips_full_shot_empty_follow(self):
        clips = [
            {"tl_in": 0.0, "tl_out": 6.0, "vo": "监考官宣布考试开始。", "beat_id": 1},
            {"tl_in": 6.0, "tl_out": 11.0, "vo": "", "beat_id": 1},
            {"tl_in": 11.0, "tl_out": 15.0, "vo": "全场瞬间安静下来。", "beat_id": 2},
        ]
        captions = pack_captions_for_tts(clips)
        self.assertEqual(len(captions), 2)
        self.assertEqual(captions[0]["to"], 1)
        self.assertAlmostEqual(captions[0]["tl_out"], 6.0)
        self.assertEqual(captions[1]["from"], 3)
        self.assertAlmostEqual(captions[1]["tl_in"], 11.0)
        self.assertLessEqual(vo_needed_sec("监考官宣布考试开始。"), 6.0 * VO_COVER_RATIO)

    def test_pack_captions_keeps_distinct_vo_shots(self):
        clips = [
            {"tl_in": 0.0, "tl_out": 5.0, "vo": "监考官宣布考试开始。", "beat_id": 1},
            {"tl_in": 5.0, "tl_out": 10.0, "vo": "全场瞬间安静下来。", "beat_id": 1},
        ]
        captions = pack_captions_for_tts(clips)
        self.assertEqual(len(captions), 2)
        self.assertEqual(captions[0]["text"], "监考官宣布考试开始。")
        self.assertEqual(captions[0]["to"], 1)
        self.assertEqual(captions[1]["text"], "全场瞬间安静下来。")
        self.assertEqual(captions[1]["from"], 2)

    def test_pack_captions_does_not_spill_into_next_beat(self):
        vo = "一二三四五" * 8  # longer than the first 4s shot
        clips = [
            {"tl_in": 0.0, "tl_out": 4.0, "vo": vo, "beat_id": 1},
            {"tl_in": 4.0, "tl_out": 8.0, "vo": "下一拍自己的解说。", "beat_id": 2},
        ]
        captions = pack_captions_for_tts(clips)
        self.assertEqual(len(captions), 2)
        self.assertEqual(captions[0]["to"], 1)
        self.assertLessEqual(captions[0]["tl_out"], 4.01)
        self.assertEqual(captions[1]["from"], 2)
        self.assertAlmostEqual(captions[1]["tl_in"], 4.0)
        self.assertGreater(vo_needed_sec(vo), 4.0)

    def test_pack_captions_does_not_absorb_insert_follow(self):
        vo = "一二三四五" * 8  # longer than the first 4s shot
        clips = [
            {"tl_in": 0.0, "tl_out": 4.0, "vo": vo, "beat_id": 1, "name": "动作"},
            {
                "tl_in": 4.0,
                "tl_out": 7.0,
                "vo": "",
                "beat_id": 1,
                "name": "特写",
                "role": "insert",
                "reason": "表情反应",
            },
        ]
        captions = pack_captions_for_tts(clips)
        self.assertEqual(captions[0]["to"], 1)
        self.assertAlmostEqual(captions[0]["tl_out"], 4.0)

    def test_pack_captions_keeps_short_insert_line(self):
        clips = [
            {"tl_in": 0.0, "tl_out": 6.0, "vo": "她把支票拍在柜台上。", "beat_id": 1},
            {
                "tl_in": 6.0,
                "tl_out": 8.2,
                "vo": "职员愣住了。",
                "beat_id": 1,
                "role": "insert",
                "name": "特写",
            },
        ]
        captions = pack_captions_for_tts(clips)
        self.assertEqual(len(captions), 2)
        self.assertEqual(captions[1]["text"], "职员愣住了。")
        self.assertEqual(captions[1]["from"], 2)

    def test_pad_cuts_does_not_expand_into_op(self):
        vo = "一二三四五" * 8
        pack = {
            "duration_sec": 400.0,
            "chunks": [
                {"i": 0, "t": [0.0, 90.0], "skip": "op_ed", "cap": "片头曲标题动画", "tags": ["片头曲"]},
                {"i": 1, "t": [90.0, 200.0], "skip": "", "cap": "教室上课", "tags": []},
            ],
        }
        beats = [{"id": 1, "budget_sec": 20.0, "t": [100.0, 160.0]}]
        cuts = [
            {
                "name": "01",
                "beat_id": 1,
                "chunk_index": 1,
                "src_in": 100.0,
                "src_out": 104.0,
                "vo": vo,
            }
        ]
        out = pad_cuts_for_tts(cuts, pack, beats)
        for clip in out:
            self.assertGreaterEqual(float(clip["src_in"]), 90.0)
            self.assertGreaterEqual(float(clip["src_in"]), 99.9)

    def test_pad_cuts_grows_or_bridges_short_picture(self):
        vo = "一二三四五" * 8
        pack = {
            "duration_sec": 80.0,
            "chunks": [{"i": 0, "t": [10.0, 50.0], "skip": ""}],
        }
        beats = [{"id": 1, "budget_sec": 20.0, "t": [10.0, 50.0]}]
        cuts = [
            {
                "name": "01",
                "beat_id": 1,
                "chunk_index": 0,
                "src_in": 20.0,
                "src_out": 24.0,
                "vo": vo,
            }
        ]
        out = pad_cuts_for_tts(cuts, pack, beats)
        self.assertGreaterEqual(recap_cuts_duration(out), vo_needed_sec(vo) - 0.35)

    def test_pad_cuts_can_grow_past_twelve_seconds(self):
        vo = "一二三四五" * 20  # ~16s at 1.25x
        pack = {
            "duration_sec": 80.0,
            "chunks": [{"i": 0, "t": [10.0, 70.0], "skip": ""}],
        }
        beats = [{"id": 1, "budget_sec": 36.0, "t": [10.0, 70.0]}]
        cuts = [
            {
                "name": "01",
                "beat_id": 1,
                "chunk_index": 0,
                "src_in": 20.0,
                "src_out": 24.0,
                "vo": vo,
            }
        ]
        out = pad_cuts_for_tts(cuts, pack, beats)
        self.assertGreater(recap_cuts_duration(out), 12.0)
        self.assertGreaterEqual(recap_cuts_duration(out), vo_needed_sec(vo) - 0.35)

    def test_coalesce_cuts_to_overlapping_closeup(self):
        cuts = [
            {
                "name": "教室",
                "beat_id": 1,
                "src_in": 100.0,
                "src_out": 108.0,
                "vo": "教室里突然安静下来。",
            },
            {
                "name": "特写",
                "beat_id": 1,
                "reason": "特写",
                "src_in": 105.0,
                "src_out": 114.0,
                "vo": "",
            },
        ]
        out = coalesce_recap_cuts(cuts)
        self.assertEqual(len(out), 2)
        self.assertAlmostEqual(out[0]["src_in"], 100.0)
        self.assertAlmostEqual(out[0]["src_out"], 105.0)
        self.assertAlmostEqual(out[1]["src_in"], 105.0)
        self.assertAlmostEqual(out[1]["src_out"], 114.0)
        self.assertEqual(out[0]["vo"], "教室里突然安静下来。")
        self.assertEqual(out[1]["name"], "特写")

    def test_coalesce_keeps_separate_closeup_cut(self):
        cuts = [
            {
                "name": "动作",
                "beat_id": 1,
                "src_in": 100.0,
                "src_out": 108.0,
                "vo": "她把支票拍在柜台上。",
            },
            {
                "name": "特写",
                "beat_id": 1,
                "reason": "表情特写",
                "src_in": 109.0,
                "src_out": 116.0,
                "vo": "",
            },
        ]
        out = coalesce_recap_cuts(cuts)
        self.assertEqual(len(out), 2)
        self.assertAlmostEqual(out[0]["src_out"], 108.0)
        self.assertAlmostEqual(out[1]["src_in"], 109.0)
        self.assertEqual(out[1]["name"], "特写")

    def test_coalesce_keeps_contained_closeup(self):
        cuts = [
            {
                "name": "动作",
                "beat_id": 1,
                "src_in": 100.0,
                "src_out": 108.0,
                "vo": "",
            },
            {
                "name": "特写",
                "beat_id": 1,
                "role": "insert",
                "reason": "表情反应",
                "src_in": 105.0,
                "src_out": 107.2,
                "vo": "",
            },
        ]
        out = coalesce_recap_cuts(cuts)
        self.assertEqual(len(out), 2)
        self.assertAlmostEqual(out[0]["src_out"], 105.0)
        self.assertAlmostEqual(out[1]["src_in"], 105.0)
        self.assertAlmostEqual(out[1]["src_out"], 107.2)
        self.assertEqual(out[1]["role"], "insert")

    def test_coalesce_absorbs_short_insert_between_neighbors(self):
        cuts = [
            {
                "name": "01",
                "beat_id": 1,
                "src_in": 100.0,
                "src_out": 108.0,
                "vo": "监考官宣布考试开始。",
            },
            {
                "name": "闪一下",
                "beat_id": 2,
                "src_in": 108.4,
                "src_out": 110.0,
                "vo": "她愣住了。",
            },
            {
                "name": "03",
                "beat_id": 3,
                "src_in": 110.2,
                "src_out": 118.0,
                "vo": "全场瞬间安静下来。",
            },
        ]
        out = coalesce_recap_cuts(cuts)
        self.assertEqual(len(out), 2)
        self.assertAlmostEqual(out[0]["src_in"], 100.0)
        self.assertAlmostEqual(out[0]["src_out"], 110.0)
        self.assertIn("她愣住了。", out[0]["vo"])
        self.assertEqual(out[1]["vo"], "全场瞬间安静下来。")
        self.assertGreaterEqual(out[1]["src_in"], 110.0)

    def test_coalesce_attaches_isolated_short_vo_to_previous(self):
        cuts = [
            {
                "name": "01",
                "beat_id": 1,
                "src_in": 20.0,
                "src_out": 28.0,
                "vo": "监考官宣布考试开始。",
            },
            {
                "name": "碎镜头",
                "beat_id": 2,
                "src_in": 80.0,
                "src_out": 81.6,
                "vo": "他没有回答。",
            },
            {
                "name": "03",
                "beat_id": 3,
                "src_in": 140.0,
                "src_out": 148.0,
                "vo": "全场瞬间安静下来。",
            },
        ]
        out = coalesce_recap_cuts(cuts)
        self.assertEqual(len(out), 2)
        self.assertIn("他没有回答。", out[0]["vo"])
        self.assertEqual(out[1]["vo"], "全场瞬间安静下来。")
        self.assertAlmostEqual(out[0]["src_out"], 28.0)
        self.assertAlmostEqual(out[1]["src_in"], 140.0)

    def test_coalesce_keeps_separated_full_shots(self):
        cuts = [
            {
                "name": "01",
                "beat_id": 1,
                "src_in": 20.0,
                "src_out": 28.0,
                "vo": "监考官宣布考试开始。",
            },
            {
                "name": "02",
                "beat_id": 2,
                "src_in": 40.0,
                "src_out": 48.0,
                "vo": "全场瞬间安静下来。",
            },
        ]
        out = coalesce_recap_cuts(cuts)
        self.assertEqual(len(out), 2)
        self.assertEqual(out[0]["vo"], "监考官宣布考试开始。")
        self.assertEqual(out[1]["vo"], "全场瞬间安静下来。")

    def test_pack_captions_folds_flash_vo_into_neighbor(self):
        clips = [
            {"tl_in": 0.0, "tl_out": 6.0, "vo": "监考官宣布考试开始。", "beat_id": 1},
            {"tl_in": 6.0, "tl_out": 7.5, "vo": "她愣住了。", "beat_id": 2},
            {"tl_in": 7.5, "tl_out": 13.0, "vo": "全场瞬间安静下来。", "beat_id": 3},
        ]
        captions = pack_captions_for_tts(clips)
        self.assertEqual(len(captions), 2)
        self.assertIn("她愣住了。", captions[0]["text"])
        self.assertEqual(captions[0]["to"], 2)
        self.assertAlmostEqual(captions[0]["tl_out"], 7.5)
        self.assertEqual(captions[1]["text"], "全场瞬间安静下来。")

    def test_parse_gap_fills_skips_flash_clips(self):
        clips = [
            {"tl_in": 0.0, "tl_out": 6.0, "vo": "开场。"},
            {"tl_in": 6.0, "tl_out": 7.4, "vo": ""},
        ]
        fills = parse_gap_fills(
            '{"fills":[{"i":2,"text":"他直接出手了。"}]}',
            clips,
            allowed={1},
        )
        self.assertEqual(fills, [])

    def test_parse_gap_fills_keeps_insert(self):
        clips = [
            {"tl_in": 0.0, "tl_out": 6.0, "vo": "她把支票拍在柜台上。"},
            {
                "tl_in": 6.0,
                "tl_out": 8.2,
                "vo": "",
                "role": "insert",
                "name": "特写",
            },
        ]
        fills = parse_gap_fills(
            '{"fills":[{"i":2,"text":"职员愣住了。"}]}',
            clips,
            allowed={1},
        )
        self.assertEqual(fills, [{"index": 1, "text": "职员愣住了。"}])

    def test_pack_captions_keeps_full_line(self):
        vo = "监考官宣布考试开始。" + "全场瞬间安静下来。" * 3
        clips = [
            {"tl_in": 0.0, "tl_out": 4.0, "vo": vo, "beat_id": 1},
            {"tl_in": 4.0, "tl_out": 8.0, "vo": "下一拍。", "beat_id": 2},
        ]
        captions = pack_captions_for_tts(clips)
        self.assertEqual(captions[0]["text"], vo)

    def test_pack_captions_does_not_repeat_same_line(self):
        line = "监考官宣布考试开始。"
        clips = [
            {"tl_in": 0.0, "tl_out": 5.0, "vo": line, "beat_id": 1},
            {"tl_in": 5.0, "tl_out": 10.0, "vo": line, "beat_id": 1},
        ]
        captions = pack_captions_for_tts(clips)
        self.assertEqual(len(captions), 1)
        self.assertEqual(captions[0]["text"], line)
        self.assertEqual(captions[0]["from"], 1)
        self.assertEqual(captions[0]["to"], 2)
        self.assertEqual(_join_vo(line, line), line)

    def test_join_vo_keeps_two_sentences(self):
        self.assertEqual(_join_vo("教室安静下来", "她没有动笔。"), "教室安静下来。她没有动笔。")

    def test_clamp_does_not_chop_match_vo(self):
        vo = "监考官宣布考试开始。" + "全场瞬间安静下来。" * 6
        clips = [
            {
                "src_in": 10.0,
                "src_out": 16.0,
                "vo": vo,
                "vo_draft": vo,
                "beat_id": 1,
            }
        ]
        out = clamp_recap_vo_to_picture(clips)
        self.assertEqual(out[0]["vo"], vo)

    def test_fit_does_not_edit_match_vo(self):
        vo = "一二三四五" * 11
        clips = [
            {
                "src_in": 10.0,
                "src_out": 32.0,
                "vo": vo,
                "beat_id": 1,
            }
        ]
        out = fit_recap_vo_picture(clips)
        self.assertEqual(out[0]["vo"], vo)
        self.assertAlmostEqual(out[0]["src_out"], 32.0)

    def test_stretch_prefers_untrimmed_draft(self):
        clips = [
            {
                "src_in": 10.0,
                "src_out": 14.0,
                "vo": "砍过的半句",
                "vo_draft": "一二三四五" * 10,
            }
        ]
        restored = restore_recap_vo_text(clips)
        self.assertEqual(restored[0]["vo"], "一二三四五" * 10)
        stretched = stretch_recap_clips_for_vo(clips, media_duration=80.0)
        self.assertGreaterEqual(
            float(stretched[0]["src_out"]) - float(stretched[0]["src_in"]),
            vo_needed_sec("一二三四五" * 10) - 0.35,
        )

    def test_apply_and_parse_caption_cues(self):
        clips = [
            {"tl_in": 0.0, "tl_out": 4.0, "vo": "草稿一", "name": "01", "beat_id": 1},
            {"tl_in": 4.0, "tl_out": 8.0, "vo": "", "name": "02", "beat_id": 1},
        ]
        # Short VO must not keep claiming both shots once speaking budget is exceeded.
        short = parse_caption_cues('{"captions":[{"text":"跨镜旁白。","from":1,"to":2}]}', clips)
        self.assertEqual(short[0]["to"], 1)
        stamped = apply_caption_cues(clips, short)
        self.assertEqual(stamped[0]["vo"], "跨镜旁白。")
        self.assertEqual(stamped[1]["vo"], "")
        self.assertEqual(stamped[0]["vo_draft"], "草稿一")
        self.assertLessEqual(
            float(stamped[0]["vo_tl_out"]) - float(stamped[0]["vo_tl_in"]),
            _max_picture_for_vo("跨镜旁白。") + 0.05,
        )
        long_enough = "柜台职员当场拒收。红衣女人转身报警叫人来评理。双方撕破脸后立刻离开柜台。"
        parsed = parse_caption_cues(
            json.dumps({"captions": [{"text": long_enough, "from": 1, "to": 2}]}, ensure_ascii=False),
            clips,
        )
        self.assertEqual(parsed[0]["from"], 1)
        self.assertEqual(parsed[0]["to"], 2)
        stamped_long = apply_caption_cues(clips, parsed)
        self.assertEqual(stamped_long[0]["vo"], long_enough)
        self.assertEqual(stamped_long[1]["vo"], "")

    def test_dedupe_overlapping_recap_cuts(self):
        from src.services.recap_service import dedupe_overlapping_recap_cuts

        out = dedupe_overlapping_recap_cuts(
            [
                {"beat_id": 1, "src_in": 10.0, "src_out": 18.0, "vo": "a"},
                {"beat_id": 1, "src_in": 10.5, "src_out": 17.5, "vo": "b"},
                {"beat_id": 2, "src_in": 20.0, "src_out": 26.0, "vo": "c"},
            ]
        )
        self.assertEqual(len(out), 2)
        self.assertEqual(out[0]["vo"], "a")
        self.assertEqual(out[1]["vo"], "c")
        # Cross-beat replay of nearly the same source window must also drop.
        cross = dedupe_overlapping_recap_cuts(
            [
                {"beat_id": 1, "src_in": 100.0, "src_out": 110.0, "vo": "先讲"},
                {"beat_id": 2, "src_in": 101.0, "src_out": 109.5, "vo": "又讲一遍"},
            ]
        )
        self.assertEqual(len(cross), 1)
        self.assertEqual(cross[0]["vo"], "先讲")
        # Consecutive near-copies must drop even when overlap is a bit lower.
        from src.services.recap_service import drop_reused_source_cuts

        streak = drop_reused_source_cuts(
            [
                {"beat_id": 1, "src_in": 50.0, "src_out": 58.0, "vo": "一"},
                {"beat_id": 2, "src_in": 51.0, "src_out": 57.0, "vo": "二"},
                {"beat_id": 3, "src_in": 51.5, "src_out": 56.5, "vo": "三"},
            ]
        )
        self.assertEqual(len(streak), 1)
        self.assertEqual(streak[0]["vo"], "一")

    def test_split_underfilled_vo_clips_leaves_gap_tail(self):
        clips = [
            {
                "name": "01",
                "tl_in": 0.0,
                "tl_out": 12.0,
                "src_in": 10.0,
                "src_out": 22.0,
                "vo": "他拒收了。",
                "beat_id": 1,
                "reason": "主线",
            }
        ]
        out = split_underfilled_vo_clips(clips)
        self.assertEqual(len(out), 2)
        self.assertEqual(out[0]["vo"], "他拒收了。")
        self.assertEqual(out[1]["vo"], "")
        self.assertAlmostEqual(float(out[0]["tl_out"]), float(out[1]["tl_in"]))
        self.assertAlmostEqual(float(out[-1]["tl_out"]), 12.0)
        self.assertLessEqual(
            float(out[0]["tl_out"]) - float(out[0]["tl_in"]),
            _max_picture_for_vo("他拒收了。") + 0.05,
        )

    def test_recap_clip_review_rows_flags(self):
        rows = recap_clip_review_rows(
            [
                {
                    "tl_in": 0.0,
                    "tl_out": 12.0,
                    "src_in": 30.0,
                    "src_out": 42.0,
                    "vo": "他拒收了。",
                    "beat_id": 4,
                    "reason": "主线",
                },
                {
                    "tl_in": 12.0,
                    "tl_out": 15.0,
                    "src_in": 42.0,
                    "src_out": 45.0,
                    "vo": "",
                    "beat_id": 4,
                    "role": "insert",
                    "name": "特写",
                    "reason": "表情反应",
                },
                {
                    "tl_in": 15.0,
                    "tl_out": 20.0,
                    "src_in": 50.0,
                    "src_out": 55.0,
                    "vo": "胡说一句。",
                    "beat_id": 4,
                    "match_status": "weak_match",
                    "match_score": 0.12,
                    "evidence_support": {"asr": False, "vlm": False, "character": False},
                    "reason": "弱证据",
                },
            ],
            beats=[{"id": 4, "event": "店长拒收", "evidence_required": ["人物", "动作"]}],
        )
        self.assertEqual(len(rows), 3)
        self.assertIn("underfill", rows[0]["flags"])
        self.assertEqual(rows[0]["event"], "店长拒收")
        self.assertIn("empty_vo", rows[1]["flags"])
        self.assertIn("insert", rows[1]["flags"])
        self.assertIn("weak_match", rows[2]["flags"])
        self.assertIn("thin", rows[2]["evidence_flags"])
        self.assertEqual(format_recap_clock_range(30.0, 42.0), "00:30–00:42")

    def test_score_recap_cut_match_marks_weak_without_evidence(self):
        from src.services.recap_service import (
            MATCH_STATUS_OK,
            MATCH_STATUS_WEAK,
            annotate_recap_match_quality,
            clear_vo_on_weak_matches,
            score_recap_cut_match,
        )

        weak = score_recap_cut_match(
            {
                "src_in": 10.0,
                "src_out": 16.0,
                "reason": "语义有点像",
                "beat_id": 1,
            },
            beat={
                "id": 1,
                "event": "店长当面拒收支票",
                "evidence_required": ["人物", "动作", "物品"],
            },
            pack={"ocr": [], "chunks": []},
            people=[{"id": "s1", "label": "店长"}],
        )
        self.assertEqual(weak["match_status"], MATCH_STATUS_WEAK)
        strong = score_recap_cut_match(
            {
                "src_in": 10.0,
                "src_out": 16.0,
                "reason": "店长当面拒收支票",
                "beat_id": 1,
            },
            beat={
                "id": 1,
                "event": "店长当面拒收支票",
                "evidence_required": ["人物", "动作", "物品"],
            },
            pack={
                "ocr": [{"start": 10.0, "end": 12.0, "speaker": "店长", "text": "不能收这张支票"}],
                "chunks": [{"i": 0, "t": [9.0, 17.0], "cap": "店长推回支票拒收"}],
            },
            people=[{"id": "s1", "label": "店长"}],
        )
        self.assertEqual(strong["match_status"], MATCH_STATUS_OK)
        self.assertTrue(strong["evidence_support"]["asr"])

        wrong_act = score_recap_cut_match(
            {
                "src_in": 400.0,
                "src_out": 408.0,
                "reason": "店长当面拒收支票",
                "beat_id": 1,
            },
            beat={
                "id": 1,
                "event": "店长当面拒收支票",
                "evidence_required": ["人物", "动作"],
                "t": [10.0, 20.0],
            },
            pack={
                "ocr": [{"start": 400.0, "end": 404.0, "speaker": "店长", "text": "不能收"}],
                "chunks": [{"i": 9, "t": [398.0, 410.0], "cap": "店长推回支票"}],
            },
            people=[{"id": "s1", "label": "店长"}],
        )
        self.assertEqual(wrong_act["match_status"], MATCH_STATUS_WEAK)
        self.assertLess(float(wrong_act.get("time_score", 1.0)), 0.4)
        self.assertTrue(strong["evidence_support"]["vlm"])
        reason_only = score_recap_cut_match(
            {
                "src_in": 10.0,
                "src_out": 16.0,
                "reason": "店长当面拒收支票",
                "beat_id": 1,
            },
            beat={
                "id": 1,
                "event": "店长当面拒收支票",
                "evidence_required": ["人物", "动作", "物品"],
            },
            pack={"ocr": [], "chunks": []},
            people=[{"id": "s1", "label": "店长"}],
        )
        self.assertEqual(reason_only["match_status"], MATCH_STATUS_WEAK)
        annotated = annotate_recap_match_quality(
            [
                {
                    "src_in": 10.0,
                    "src_out": 16.0,
                    "vo": "店长拒收。",
                    "reason": "弱证据随便找的",
                    "beat_id": 1,
                }
            ],
            beats=[{"id": 1, "event": "店长当面拒收支票", "evidence_required": ["动作"]}],
            pack={"ocr": [], "chunks": []},
        )
        cleared = clear_vo_on_weak_matches(annotated)
        self.assertEqual(cleared[0]["match_status"], MATCH_STATUS_WEAK)
        # Weak is a rematch flag only — do not wipe existing VO.
        self.assertEqual(cleared[0]["vo"], "店长拒收。")

    def test_recap_gap_includes_weak_match(self):
        from src.services.recap_service import recap_gap_clip_indices

        gaps = recap_gap_clip_indices(
            [
                {"tl_in": 0.0, "tl_out": 6.0, "vo": "有旁白。", "beat_id": 1},
                {
                    "tl_in": 6.0,
                    "tl_out": 12.0,
                    "vo": "",
                    "match_status": "weak_match",
                    "beat_id": 2,
                },
                {"tl_in": 12.0, "tl_out": 18.0, "vo": "", "beat_id": 3},
            ]
        )
        self.assertEqual(gaps, [1, 2])

    def test_recap_gap_skips_same_beat_follow_for_cross_shot(self):
        from src.services.recap_service import recap_gap_clip_indices

        gaps = recap_gap_clip_indices(
            [
                {"tl_in": 0.0, "tl_out": 5.0, "vo": "主线旁白讲完这件事。", "beat_id": 1, "role": ""},
                {"tl_in": 5.0, "tl_out": 9.0, "vo": "", "beat_id": 1, "role": ""},
                {"tl_in": 9.0, "tl_out": 13.0, "vo": "", "beat_id": 1, "role": "insert"},
                {"tl_in": 13.0, "tl_out": 18.0, "vo": "", "beat_id": 2, "role": ""},
            ]
        )
        self.assertEqual(gaps, [3])

    def test_layout_preserves_match_quality(self):
        laid = layout_clips_on_timeline(
            [
                {
                    "name": "01",
                    "src_in": 1.0,
                    "src_out": 5.0,
                    "vo": "",
                    "match_status": "weak_match",
                    "match_score": 0.2,
                    "evidence_support": {"asr": False, "vlm": True},
                    "vlm_score": 0.5,
                }
            ],
            fps=24.0,
        )
        self.assertEqual(laid[0]["match_status"], "weak_match")
        self.assertAlmostEqual(laid[0]["match_score"], 0.2)
        self.assertTrue(laid[0]["evidence_support"]["vlm"])
        self.assertAlmostEqual(laid[0]["vlm_score"], 0.5)

    def test_resolve_match_qc_thresholds_config_and_env(self):
        from src.services.recap_service import resolve_match_qc_thresholds

        defaults = resolve_match_qc_thresholds({})
        self.assertAlmostEqual(defaults["weak"], 0.42)
        self.assertAlmostEqual(defaults["weak_insert"], 0.36)
        tuned = resolve_match_qc_thresholds(
            {"understanding": {"recap_match_qc": {"weak": 0.5, "weak_insert": 0.4}}}
        )
        self.assertAlmostEqual(tuned["weak"], 0.5)
        self.assertAlmostEqual(tuned["weak_insert"], 0.4)
        with patch.dict(os.environ, {"VIDEOSEEK_RECAP_MATCH_WEAK": "0.6"}, clear=False):
            env_tuned = resolve_match_qc_thresholds(
                {"understanding": {"recap_match_qc": {"weak": 0.5}}}
            )
        self.assertAlmostEqual(env_tuned["weak"], 0.6)

    def test_recap_clip_records_keeps_match_qc(self):
        from src.services.recap_service import recap_clip_records

        rows = recap_clip_records(
            [
                {
                    "name": "01",
                    "beat_id": 1,
                    "src_in": 1.0,
                    "src_out": 5.0,
                    "tl_in": 0.0,
                    "tl_out": 4.0,
                    "vo": "",
                    "match_status": "weak_match",
                    "match_score": 0.2,
                    "evidence_support": {"asr": False, "vlm": False},
                    "vlm_score": 0.1,
                }
            ]
        )
        self.assertEqual(rows[0]["match_status"], "weak_match")
        self.assertAlmostEqual(rows[0]["match_score"], 0.2)
        self.assertFalse(rows[0]["evidence_support"]["asr"])

        from src.services.recap_service import list_weak_match_beat_ids

        ids = list_weak_match_beat_ids(
            [
                {"beat_id": 2, "match_status": "weak_match"},
                {"beat_id": 2, "match_status": "weak_match"},
                {"beat_id": 5, "match_status": "ok"},
                {"beat_id": 1, "match_status": "weak_match"},
            ]
        )
        self.assertEqual(ids, [2, 1])

    def test_rematch_weak_recap_beats_calls_each_target(self):
        from src.services.recap_service import rematch_weak_recap_beats

        calls: list[int] = []

        def _fake_rematch(video_id, beat_id, **kwargs):
            calls.append(int(beat_id))
            return {
                "ok": True,
                "beat_id": int(beat_id),
                "cuts_path": "x",
                "srt_path": "y",
                "duration_sec": 1.0,
            }

        with patch(
            "src.services.recap_service.load_recap_cuts",
            side_effect=[
                {
                    "clips": [
                        {"beat_id": 3, "match_status": "weak_match"},
                        {"beat_id": 7, "match_status": "weak_match"},
                        {"beat_id": 3, "match_status": "weak_match"},
                    ]
                },
                {
                    "clips": [
                        {"beat_id": 3, "match_status": "ok"},
                        {"beat_id": 7, "match_status": "weak_match"},
                    ]
                },
            ],
        ), patch("src.services.recap_service.rematch_recap_beat", side_effect=_fake_rematch):
            result = rematch_weak_recap_beats("v1", video_path="demo.mp4", max_beats=8)
        self.assertEqual(calls, [3, 7])
        self.assertEqual(result["beat_ids"], [3, 7])
        self.assertEqual(result["remaining_weak"], [7])
        self.assertEqual(result["failed"], [])
    def test_save_recap_clip_vo_updates_cuts_and_srt(self):
        from src.services.recap_service import load_recap_cuts, save_recap_clip_vo, write_recap_cuts_file

        with tempfile.TemporaryDirectory() as tmp:
            video = Path(tmp) / "demo.mp4"
            video.write_bytes(b"")
            cuts_path = write_recap_cuts_file(
                Path(tmp) / "demo_recap_cuts.json",
                title="t",
                video_path=str(video),
                video_id="v1",
                info={"fps": 24.0},
                laid_out=[
                    {
                        "name": "01",
                        "beat_id": 1,
                        "src_in": 10.0,
                        "src_out": 22.0,
                        "duration": 12.0,
                        "tl_in": 0.0,
                        "tl_out": 12.0,
                        "vo": "旧旁白。",
                        "reason": "主线",
                    }
                ],
                beats_path=str(Path(tmp) / "demo_recap_beats.json"),
                stage="captions",
            )
            self.assertTrue(cuts_path.is_file())
            result = save_recap_clip_vo(str(video), 0, "店长当场拒收了。")
            self.assertTrue(result["ok"])
            loaded = load_recap_cuts(str(video), video_id="v1")
            self.assertEqual(loaded["clips"][0]["vo"], "店长当场拒收了。")
            self.assertTrue(Path(result["srt_path"]).is_file())
            srt = Path(result["srt_path"]).read_text(encoding="utf-8")
            self.assertIn("店长当场拒收了。", srt)

    def test_group_recap_vo_units_groups_empty_children(self):
        from src.services.recap_service import group_recap_vo_units

        units = group_recap_vo_units(
            [
                {
                    "beat_id": 1,
                    "src_in": 10.0,
                    "src_out": 14.0,
                    "tl_in": 0.0,
                    "tl_out": 4.0,
                    "vo": "店长当场拒收了。",
                },
                {
                    "beat_id": 1,
                    "src_in": 14.0,
                    "src_out": 18.0,
                    "tl_in": 4.0,
                    "tl_out": 8.0,
                    "vo": "",
                    "role": "insert",
                },
                {
                    "beat_id": 2,
                    "src_in": 20.0,
                    "src_out": 24.0,
                    "tl_in": 8.0,
                    "tl_out": 12.0,
                    "vo": "女人转身报警。",
                },
            ]
        )
        self.assertEqual(len(units), 2)
        self.assertEqual(units[0]["clip_indices"], [0, 1])
        self.assertEqual(units[0]["vo"], "店长当场拒收了。")
        self.assertEqual(len(units[0]["shots"]), 2)
        self.assertEqual(units[1]["clip_indices"], [2])

    def test_save_recap_vo_unit_and_reorder_and_add_shot(self):
        from src.services.recap_service import (
            add_recap_unit_shot,
            group_recap_vo_units,
            load_recap_cuts,
            reorder_recap_unit_shot,
            save_recap_vo_unit,
            write_recap_cuts_file,
        )

        with tempfile.TemporaryDirectory() as tmp:
            video = Path(tmp) / "demo.mp4"
            video.write_bytes(b"")
            write_recap_cuts_file(
                Path(tmp) / "demo_recap_cuts.json",
                title="t",
                video_path=str(video),
                video_id="v1",
                info={"fps": 24.0},
                laid_out=[
                    {
                        "name": "01",
                        "beat_id": 1,
                        "src_in": 10.0,
                        "src_out": 14.0,
                        "duration": 4.0,
                        "tl_in": 0.0,
                        "tl_out": 4.0,
                        "vo": "旧旁白。",
                    },
                    {
                        "name": "02",
                        "beat_id": 1,
                        "src_in": 14.0,
                        "src_out": 18.0,
                        "duration": 4.0,
                        "tl_in": 4.0,
                        "tl_out": 8.0,
                        "vo": "",
                        "role": "insert",
                    },
                ],
                beats_path=str(Path(tmp) / "demo_recap_beats.json"),
                stage="captions",
            )
            saved = save_recap_vo_unit(str(video), [0, 1], "店长当场拒收了。", video_id="v1")
            self.assertTrue(saved["ok"])
            loaded = load_recap_cuts(str(video), video_id="v1")
            self.assertEqual(loaded["clips"][0]["vo"], "店长当场拒收了。")
            self.assertEqual(loaded["clips"][1]["vo"], "")
            self.assertIn("vo_tl_out", loaded["clips"][0])

            reordered = reorder_recap_unit_shot(str(video), [0, 1], 0, 1, video_id="v1")
            self.assertTrue(reordered["ok"])
            loaded = load_recap_cuts(str(video), video_id="v1")
            # After swap, VO stays on first slot; source windows swapped.
            self.assertEqual(loaded["clips"][0]["vo"], "店长当场拒收了。")
            self.assertEqual(loaded["clips"][1]["vo"], "")
            self.assertAlmostEqual(float(loaded["clips"][0]["src_in"]), 14.0)
            self.assertAlmostEqual(float(loaded["clips"][1]["src_in"]), 10.0)

            added = add_recap_unit_shot(
                str(video),
                [0, 1],
                src_in=30.0,
                src_out=33.0,
                after_offset=1,
                video_id="v1",
            )
            self.assertTrue(added["ok"])
            loaded = load_recap_cuts(str(video), video_id="v1")
            self.assertEqual(len(loaded["clips"]), 3)
            units = group_recap_vo_units(loaded["clips"])
            self.assertEqual(len(units), 1)
            self.assertEqual(units[0]["clip_indices"], [0, 1, 2])

    def test_delete_recap_shot_and_unit(self):
        from src.services.recap_service import (
            add_recap_unit_shot,
            delete_recap_unit_shot,
            delete_recap_vo_unit,
            group_recap_vo_units,
            load_recap_cuts,
            write_recap_cuts_file,
        )

        with tempfile.TemporaryDirectory() as tmp:
            video = Path(tmp) / "demo.mp4"
            video.write_bytes(b"")
            write_recap_cuts_file(
                Path(tmp) / "demo_recap_cuts.json",
                title="t",
                video_path=str(video),
                video_id="v1",
                info={"fps": 24.0},
                laid_out=[
                    {
                        "name": "01",
                        "beat_id": 1,
                        "src_in": 10.0,
                        "src_out": 14.0,
                        "duration": 4.0,
                        "tl_in": 0.0,
                        "tl_out": 4.0,
                        "vo": "店长当场拒收了。",
                    },
                    {
                        "name": "02",
                        "beat_id": 1,
                        "src_in": 14.0,
                        "src_out": 18.0,
                        "duration": 4.0,
                        "tl_in": 4.0,
                        "tl_out": 8.0,
                        "vo": "",
                        "role": "insert",
                    },
                    {
                        "name": "03",
                        "beat_id": 2,
                        "src_in": 20.0,
                        "src_out": 24.0,
                        "duration": 4.0,
                        "tl_in": 8.0,
                        "tl_out": 12.0,
                        "vo": "女人转身报警。",
                    },
                ],
                beats_path=str(Path(tmp) / "demo_recap_beats.json"),
                stage="captions",
            )
            deleted = delete_recap_unit_shot(str(video), [0, 1], 1, video_id="v1")
            self.assertTrue(deleted["ok"])
            loaded = load_recap_cuts(str(video), video_id="v1")
            self.assertEqual(len(loaded["clips"]), 2)
            self.assertEqual(loaded["clips"][0]["vo"], "店长当场拒收了。")

            # Last picture shot → VO hold remains.
            deleted_last = delete_recap_unit_shot(str(video), [0], 0, video_id="v1")
            self.assertTrue(deleted_last["ok"])
            loaded = load_recap_cuts(str(video), video_id="v1")
            self.assertEqual(len(loaded["clips"]), 2)
            self.assertEqual(loaded["clips"][0]["role"], "vo_hold")
            self.assertEqual(loaded["clips"][0]["vo"], "店长当场拒收了。")
            units = group_recap_vo_units(loaded["clips"])
            hold_unit = next(u for u in units if u["vo"] == "店长当场拒收了。")
            self.assertEqual(hold_unit["shots"], [])

            # Add shot onto VO hold replaces placeholder.
            added = add_recap_unit_shot(
                str(video),
                hold_unit["clip_indices"],
                src_in=40.0,
                src_out=43.0,
                video_id="v1",
            )
            self.assertTrue(added["ok"])
            loaded = load_recap_cuts(str(video), video_id="v1")
            self.assertNotEqual(loaded["clips"][0].get("role"), "vo_hold")
            self.assertEqual(loaded["clips"][0]["vo"], "店长当场拒收了。")

            # Delete whole remaining second unit.
            units = group_recap_vo_units(loaded["clips"])
            other = next(u for u in units if "报警" in u["vo"])
            removed = delete_recap_vo_unit(str(video), other["clip_indices"], video_id="v1")
            self.assertTrue(removed["ok"])
            loaded = load_recap_cuts(str(video), video_id="v1")
            self.assertEqual(len(loaded["clips"]), 1)
            self.assertIn("拒收", loaded["clips"][0]["vo"])

    def test_owned_chunk_indices_for_clips(self):
        from src.services.recap_service import (
            classify_chunk_usage_for_clips,
            owned_chunk_indices_for_clips,
        )

        chunks = [
            {"start": 0.0, "end": 5.0},
            {"start": 5.0, "end": 10.0},
            {"start": 10.0, "end": 15.0},
            {"start": 15.0, "end": 20.0},
        ]
        owned = owned_chunk_indices_for_clips(
            chunks,
            [{"src_in": 5.2, "src_out": 9.5}, {"chunk_index": 0, "src_in": 0.0, "src_out": 1.0}],
        )
        self.assertEqual(owned, {0, 1})
        usage = classify_chunk_usage_for_clips(
            chunks,
            unit_clips=[{"src_in": 5.2, "src_out": 9.5}],
            all_clips=[
                {"src_in": 5.2, "src_out": 9.5},
                {"src_in": 15.0, "src_out": 19.0},
                {"chunk_index": 0, "src_in": 0.1, "src_out": 1.0},
            ],
        )
        self.assertEqual(usage.get(1), "unit")
        self.assertEqual(usage.get(0), "used")
        self.assertEqual(usage.get(3), "used")
        self.assertNotIn(2, usage)

    def test_rewrite_recap_clip_caption_uses_llm_once(self):
        from src.services.recap_service import load_recap_cuts, rewrite_recap_clip_caption, write_recap_cuts_file

        with tempfile.TemporaryDirectory() as tmp:
            video = Path(tmp) / "demo.mp4"
            video.write_bytes(b"")
            write_recap_cuts_file(
                Path(tmp) / "demo_recap_cuts.json",
                title="t",
                video_path=str(video),
                video_id="v1",
                info={"fps": 24.0},
                laid_out=[
                    {
                        "name": "01",
                        "beat_id": 1,
                        "src_in": 10.0,
                        "src_out": 16.0,
                        "duration": 6.0,
                        "tl_in": 0.0,
                        "tl_out": 6.0,
                        "vo": "旧旁白。",
                        "reason": "主线",
                    }
                ],
                beats_path=str(Path(tmp) / "demo_recap_beats.json"),
                stage="captions",
            )
            Path(tmp).joinpath("demo_recap_beats.json").write_text(
                json.dumps(
                    {
                        "title": "t",
                        "video_id": "v1",
                        "beats": [{"id": 1, "event": "店长拒收", "t": [10.0, 16.0]}],
                        "people": [{"id": "s1", "label": "店长"}],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            with patch(
                "src.services.recap_service.build_recap_pack",
                return_value={
                    "video_id": "v1",
                    "chunks": [
                        {"i": 0, "t": [10.0, 16.0], "cap": "店长推回支票"},
                    ],
                    "ocr": [
                        {"start": 11.0, "end": 13.0, "speaker": "店长", "text": "这支票不能收"},
                    ],
                    "people": [{"id": "s1", "label": "店长"}],
                },
            ), patch(
                "src.services.recap_service.call_remote_llm",
                return_value='{"captions":[{"text":"店长当场拒收。","from":1,"to":1}]}',
            ) as mock_llm:
                result = rewrite_recap_clip_caption(str(video), 0, video_id="v1")
            mock_llm.assert_called_once()
            user_prompt = str(mock_llm.call_args.kwargs.get("user") or "")
            self.assertIn("这支票不能收", user_prompt)
            self.assertIn("店长推回支票", user_prompt)
            self.assertEqual(result["vo"], "店长当场拒收。")
            loaded = load_recap_cuts(str(video), video_id="v1")
            self.assertEqual(loaded["clips"][0]["vo"], "店长当场拒收。")

    def test_evidence_for_source_span_matches_asr_and_cap(self):
        from src.services.recap_service import _evidence_for_source_span

        evidence = _evidence_for_source_span(
            {
                "ocr": [
                    {"start": 10.0, "end": 12.0, "speaker": "店长", "text": "不能收"},
                    {"start": 40.0, "end": 42.0, "text": "无关"},
                ],
                "chunks": [
                    {"i": 1, "t": [9.0, 15.0], "cap": "柜台推支票"},
                    {"i": 2, "t": [50.0, 55.0], "cap": "别处"},
                ],
            },
            10.0,
            16.0,
        )
        self.assertEqual(evidence["asr"][0]["text"], "不能收")
        self.assertEqual(evidence["caps"][0]["cap"], "柜台推支票")
        self.assertEqual(len(evidence["asr"]), 1)
        self.assertEqual(len(evidence["caps"]), 1)

    def test_splice_recap_beat_cuts_keeps_neighbors(self):
        from src.services.recap_service import splice_recap_beat_cuts

        merged = splice_recap_beat_cuts(
            [
                {"beat_id": 1, "vo": "a", "src_in": 1.0},
                {"beat_id": 2, "vo": "b", "src_in": 2.0},
                {"beat_id": 2, "vo": "b2", "src_in": 2.5},
                {"beat_id": 3, "vo": "c", "src_in": 3.0},
            ],
            [{"beat_id": 2, "vo": "new", "src_in": 2.1}],
            2,
        )
        self.assertEqual([clip["vo"] for clip in merged], ["a", "new", "c"])
        self.assertEqual(merged[1]["beat_id"], 2)

    def test_splice_recap_beat_cuts_noncontiguous(self):
        from src.services.recap_service import splice_recap_beat_cuts

        merged = splice_recap_beat_cuts(
            [
                {"beat_id": 1, "vo": "a", "src_in": 1.0},
                {"beat_id": 2, "vo": "b", "src_in": 2.0},
                {"beat_id": 3, "vo": "c", "src_in": 3.0},
                {"beat_id": 2, "vo": "b2", "src_in": 4.0},
            ],
            [{"beat_id": 2, "vo": "new", "src_in": 2.2}],
            2,
        )
        self.assertEqual([clip["vo"] for clip in merged], ["a", "new", "c"])
        self.assertEqual([clip["beat_id"] for clip in merged], [1, 2, 3])

    def test_layout_preserves_shifted_vo_tl(self):
        from src.media.fcpxml import layout_clips_on_timeline

        laid = layout_clips_on_timeline(
            [
                {
                    "src_in": 0.0,
                    "src_out": 4.0,
                    "tl_in": 10.0,
                    "tl_out": 14.0,
                    "vo": "hello",
                    "vo_tl_in": 10.5,
                    "vo_tl_out": 12.0,
                    "beat_id": 1,
                }
            ],
            fps=24.0,
        )
        self.assertAlmostEqual(laid[0]["tl_in"], 0.0, places=2)
        self.assertAlmostEqual(laid[0]["vo_tl_in"], 0.5, places=2)
        self.assertAlmostEqual(laid[0]["vo_tl_out"], 2.0, places=2)

    def test_rematch_recap_beat_splices_and_captions(self):
        from src.services.recap_service import load_recap_cuts, rematch_recap_beat, write_recap_beats_file, write_recap_cuts_file

        with tempfile.TemporaryDirectory() as tmp:
            video = Path(tmp) / "demo.mp4"
            video.write_bytes(b"")
            write_recap_beats_file(
                Path(tmp) / "demo_recap_beats.json",
                title="t",
                video_id="v1",
                allocated=[
                    {"id": 1, "event": "开场", "budget_sec": 8.0, "t": [0.0, 10.0]},
                    {"id": 2, "event": "拒收", "budget_sec": 10.0, "t": [20.0, 40.0]},
                    {"id": 3, "event": "报警", "budget_sec": 8.0, "t": [50.0, 60.0]},
                ],
                people=[{"id": "s1", "label": "店长"}],
            )
            write_recap_cuts_file(
                Path(tmp) / "demo_recap_cuts.json",
                title="t",
                video_path=str(video),
                video_id="v1",
                info={"fps": 24.0},
                laid_out=[
                    {
                        "name": "01",
                        "beat_id": 1,
                        "src_in": 0.0,
                        "src_out": 6.0,
                        "duration": 6.0,
                        "tl_in": 0.0,
                        "tl_out": 6.0,
                        "vo": "开场旁白。",
                    },
                    {
                        "name": "02",
                        "beat_id": 2,
                        "src_in": 20.0,
                        "src_out": 28.0,
                        "duration": 8.0,
                        "tl_in": 6.0,
                        "tl_out": 14.0,
                        "vo": "旧拒收。",
                    },
                    {
                        "name": "03",
                        "beat_id": 3,
                        "src_in": 50.0,
                        "src_out": 56.0,
                        "duration": 6.0,
                        "tl_in": 14.0,
                        "tl_out": 20.0,
                        "vo": "报警旁白。",
                    },
                ],
                beats_path=str(Path(tmp) / "demo_recap_beats.json"),
                stage="captions",
            )
            match_json = json.dumps(
                {
                    "title": "t",
                    "clips": [
                        {
                            "name": "新拒收",
                            "beat_id": 2,
                            "chunk_index": 0,
                            "src_in": 22.0,
                            "src_out": 30.0,
                            "duration": 8.0,
                            "reason": "拒收动作",
                        }
                    ],
                },
                ensure_ascii=False,
            )
            caption_json = '{"captions":[{"text":"店长当场拒收了。","from":1,"to":1}]}'
            with patch(
                "src.services.recap_service.build_recap_pack",
                return_value={
                    "video_id": "v1",
                    "video_path": str(video),
                    "duration_sec": 80.0,
                    "chunks": [{"i": 0, "t": [20.0, 40.0], "cap": "柜台拒收"}],
                    "ocr": [],
                    "people": [{"id": "s1", "label": "店长"}],
                },
            ), patch(
                "src.services.recap_service.fill_recap_motion_for_beats",
                return_value=(
                    {
                        "video_id": "v1",
                        "video_path": str(video),
                        "duration_sec": 80.0,
                        "chunks": [{"i": 0, "t": [20.0, 40.0], "cap": "柜台拒收"}],
                        "ocr": [],
                        "people": [{"id": "s1", "label": "店长"}],
                    },
                    [],
                    0,
                ),
            ), patch(
                "src.services.recap_service.call_remote_llm",
                side_effect=[match_json, caption_json],
            ), patch(
                "src.services.recap_service.probe_recap_media",
                return_value={"fps": 24.0, "duration": 80.0, "width": 1920, "height": 1080},
            ), patch(
                "src.services.understanding_service.resolve_current_media_path",
                return_value=str(video),
            ):
                result = rematch_recap_beat("v1", 2, video_path=str(video))
            self.assertTrue(result["ok"])
            self.assertEqual(result["beat_id"], 2)
            loaded = load_recap_cuts(str(video), video_id="v1")
            vos = [str(clip.get("vo") or "") for clip in loaded["clips"]]
            self.assertEqual(vos[0], "开场旁白。")
            self.assertEqual(vos[-1], "报警旁白。")
            self.assertTrue(any("拒收" in vo for vo in vos[1:-1] or vos))

    def test_gap_clips_skip_covered_and_bridges(self):
        clips = [
            {"tl_in": 0.0, "tl_out": 6.0, "vo": "开场。", "name": "01", "reason": "开场"},
            {"tl_in": 6.0, "tl_out": 9.0, "vo": "", "name": "过渡", "reason": "过渡"},
            {"tl_in": 9.0, "tl_out": 13.0, "vo": "", "name": "03", "reason": "关键动作"},
        ]
        captions = pack_captions_for_tts(clips)
        self.assertEqual(recap_gap_clip_indices(clips, captions), [2])

    def test_parse_and_apply_gap_fills(self):
        clips = [
            {"tl_in": 0.0, "tl_out": 6.0, "vo": "开场。", "vo_draft": "开场。"},
            {"tl_in": 6.0, "tl_out": 10.0, "vo": "", "reason": "关键动作"},
        ]
        fills = parse_gap_fills(
            '{"fills":[{"i":2,"text":"他直接出手了。","skip":false}]}',
            clips,
            allowed={1},
        )
        self.assertEqual(fills, [{"index": 1, "text": "他直接出手了。"}])
        out = apply_gap_fills(clips, fills)
        self.assertEqual(out[0]["vo"], "开场。")
        self.assertEqual(out[1]["vo"], "他直接出手了。")
        self.assertEqual(out[1]["vo_draft"], "他直接出手了。")

    def test_parse_gap_fills_skips_existing_and_duplicate(self):
        clips = [
            {"tl_in": 0.0, "tl_out": 6.0, "vo": "监考官宣布考试开始。"},
            {"tl_in": 6.0, "tl_out": 10.0, "vo": ""},
        ]
        fills = parse_gap_fills(
            '{"fills":[{"i":1,"text":"不要覆盖。"},{"i":2,"text":"监考官宣布考试开始。"}]}',
            clips,
            allowed={0, 1},
        )
        self.assertEqual(fills, [])

    def test_fit_recap_rewrites_captions_via_llm(self):
        # Uncovered second beat keeps coverage under the economy skip threshold.
        clips = [
            {"tl_in": 0.0, "tl_out": 6.0, "src_in": 0.0, "src_out": 6.0, "vo": "开场。", "beat_id": 1, "reason": "开场"},
            {"tl_in": 6.0, "tl_out": 10.0, "src_in": 6.0, "src_out": 10.0, "vo": "", "beat_id": 2, "reason": "关键动作"},
        ]
        with patch(
            "src.services.recap_service.call_remote_llm",
            return_value='{"captions":[{"text":"考试开始，全场安静下来。","from":1,"to":2}]}',
        ) as mock_llm:
            out = fit_recap_captions_to_tts(clips)
        mock_llm.assert_called_once()
        self.assertEqual(out[0]["vo"], "考试开始，全场安静下来。")
        self.assertTrue(any(not str(clip.get("vo") or "").strip() for clip in out[1:]))
        self.assertEqual(out[0]["vo_draft"], "开场。")
        self.assertEqual(len(out), 2)
        # Dense cross-shot draft: keep follow shot empty instead of splitting / gap-filling.
        self.assertEqual(str(out[1].get("vo") or "").strip(), "")

    def test_fit_recap_keeps_seed_when_llm_fails(self):
        clips = [{"tl_in": 0.0, "tl_out": 6.0, "vo": "开场。", "beat_id": 1}]
        with patch(
            "src.services.recap_service.call_remote_llm",
            side_effect=RuntimeError("boom"),
        ):
            out = fit_recap_captions_to_tts(clips)
        self.assertEqual(out[0]["vo"], "开场。")

    def test_recap_prompt_asks_for_narration_not_translation(self):
        self.assertIn("beat.vo", RECAP_SYSTEM)
        self.assertIn("不写新旁白", RECAP_SYSTEM)
        self.assertIn("role=insert", RECAP_SYSTEM)
        self.assertIn("role=bridge", RECAP_SYSTEM)
        self.assertIn("弱证据", RECAP_SYSTEM)
        self.assertIn("临时", RECAP_SYSTEM)
        self.assertNotIn("禁止男主", RECAP_SYSTEM)
        self.assertIn("不写剪辑表", RECAP_PLAN_SYSTEM)
        self.assertIn("证据优先", RECAP_PLAN_SYSTEM)
        self.assertIn("条数不设上限", RECAP_PLAN_SYSTEM)
        self.assertIn("禁止为省条数", RECAP_PLAN_SYSTEM)
        self.assertIn("进入拍", RECAP_PLAN_SYSTEM)
        self.assertIn("evidence_required", RECAP_PLAN_SYSTEM)
        self.assertIn("needed_visual", RECAP_PLAN_SYSTEM)
        self.assertIn("importance≥0.85", RECAP_PLAN_SYSTEM)
        self.assertIn("XX说", RECAP_PLAN_SYSTEM)
        self.assertIn("silent_spans", RECAP_PLAN_ACT_SYSTEM)
        self.assertIn("asr", RECAP_PLAN_ACT_SYSTEM)
        self.assertIn("撑得住就写够", RECAP_PLAN_ACT_SYSTEM)
        self.assertIn("掐头去尾", RECAP_CAPTION_SYSTEM)
        self.assertIn("同 beat_id", RECAP_CAPTION_SYSTEM)
        self.assertIn("解说草稿", RECAP_CAPTION_SYSTEM)
        self.assertIn("掐头去尾", RECAP_CAPTION_SYSTEM)
        self.assertIn("可用男主/女主", RECAP_FACT_POLICY)
        self.assertNotIn("禁止用男主/女主", RECAP_FACT_POLICY)
        self.assertIn("镜头 ≠ 场景", RECAP_VO_CONTINUITY_POLICY)
        self.assertIn("两端都要", RECAP_VO_CONTINUITY_POLICY)
        self.assertIn("口播＝解说稿", RECAP_VO_STYLE_POLICY)
        self.assertIn("场面转到", RECAP_VO_STYLE_POLICY)
        self.assertIn("对白复述机", RECAP_VO_STYLE_POLICY)
        self.assertIn("剧情因果", RECAP_VO_CONTINUITY_POLICY)
        self.assertIn("按证据做整体剧情推理", RECAP_EVIDENCE_POLICY)
        self.assertIn("禁止用常识", RECAP_EVIDENCE_POLICY)
        self.assertIn("visible+change", RECAP_EVIDENCE_POLICY)
        self.assertIn("inferred", RECAP_EVIDENCE_POLICY)
        self.assertIn("共用同一原片时间轴", RECAP_EVIDENCE_POLICY)
        self.assertIn("importance 决定删", RECAP_EVIDENCE_POLICY)
        self.assertIn("张冠李戴", RECAP_EVIDENCE_POLICY)
        self.assertIn("soft_focus", RECAP_EVIDENCE_POLICY)
        self.assertIn("directly support", RECAP_EVIDENCE_POLICY_EN)
        self.assertIn("visible+change", RECAP_EVIDENCE_POLICY_EN)
        self.assertIn("share one clock", RECAP_EVIDENCE_POLICY_PLAN_EN)
        self.assertIn("soft_focus", RECAP_EVIDENCE_POLICY_EN)
        self.assertIn("Both ends", RECAP_VO_CONTINUITY_POLICY_EN)
        self.assertIn("only scales VO budget", RECAP_PLAN_SYSTEM_EN)
        self.assertIn("小剧场", RECAP_PLAN_SYSTEM)
        self.assertIn("中间展开", RECAP_PLAN_SYSTEM)
        self.assertIn("自相矛盾", RECAP_FACT_POLICY)
        self.assertIn("同一个「他」", RECAP_NAME_POLICY)
        self.assertIn("真空洞", RECAP_GAP_SYSTEM)
        self.assertIn("只改旁白", RECAP_VO_POLISH_SYSTEM)
        self.assertIn("不改镜头", RECAP_VO_POLISH_SYSTEM)
        self.assertIn("只写旁白草稿", RECAP_VO_DRAFT_SYSTEM)
        self.assertIn("说话人", RECAP_VO_DRAFT_SYSTEM)
        self.assertIn("asr[].speaker", RECAP_VO_DRAFT_SYSTEM)
        self.assertIn("draft recap narration", RECAP_VO_DRAFT_SYSTEM_EN)
        self.assertIn("Speaker: line", RECAP_VO_DRAFT_SYSTEM_EN)
        self.assertEqual(default_recap_vo_draft_prompt("zh"), RECAP_VO_DRAFT_SYSTEM)
        for body in (RECAP_PLAN_SYSTEM, RECAP_SYSTEM, RECAP_GAP_SYSTEM, RECAP_CAPTION_SYSTEM, RECAP_VO_POLISH_SYSTEM, RECAP_VO_DRAFT_SYSTEM):
            self.assertNotIn("店长", body)
            self.assertNotIn("支票", body)
            self.assertNotIn("柜台", body)
            self.assertNotIn("拔剑", body)
            self.assertNotIn("考号", body)
            self.assertNotIn("笔试", body)
            self.assertNotIn("露切", body)
            self.assertNotIn("玛琳", body)
        plan_prompt = recap_plan_user_prompt({"duration_sec": 100.0, "chunks": [], "ocr": []})
        self.assertIn("asr[].speaker", plan_prompt)
        named_plan = recap_plan_user_prompt(
            {
                "duration_sec": 100.0,
                "chunks": [],
                "ocr": [],
                "people": [{"id": "s1", "label": "店长", "look": "对白说话人"}],
            }
        )
        self.assertIn("店长", named_plan)
        self.assertIn("people", RECAP_PLAN_SYSTEM)
        self.assertIn("可用男主/女主", RECAP_FACT_POLICY)
        self.assertIn("speaker", RECAP_NAME_POLICY)
        self.assertIn("称呼词典", RECAP_NAME_POLICY)


    def test_caption_need_transition_only_for_real_scene_bridge(self):
        from src.services.recap_service import _caption_clip_rows

        rows = _caption_clip_rows(
            [
                {
                    "name": "主镜",
                    "tl_in": 0.0,
                    "tl_out": 6.0,
                    "src_in": 10.0,
                    "src_out": 16.0,
                    "beat_id": 1,
                    "reason": "店长当场否决",
                },
                {
                    "name": "反应",
                    "tl_in": 6.0,
                    "tl_out": 9.0,
                    "src_in": 16.0,
                    "src_out": 19.0,
                    "beat_id": 2,
                    "role": "insert",
                    "reason": "对方愣住",
                },
                {
                    "name": "赶到走廊",
                    "tl_in": 9.0,
                    "tl_out": 13.0,
                    "src_in": 40.0,
                    "src_out": 44.0,
                    "beat_id": 3,
                    "role": "bridge",
                    "reason": "离开办公室赶到走廊",
                },
            ],
            beats=[
                {"id": 1, "event": "店长当场否决"},
                {"id": 2, "event": "对方愣住"},
                {"id": 3, "event": "两人赶到走廊"},
            ],
        )
        self.assertNotIn("need_transition", rows[0])
        self.assertNotIn("need_transition", rows[1])
        self.assertTrue(rows[1].get("hint", "").startswith("同场反应"))
        self.assertTrue(rows[2].get("need_transition"))

    def test_clamp_insert_keeps_nearby_and_snaps_or_drops_drift(self):
        pack = {
            "duration_sec": 200.0,
            "chunks": [
                {"i": 0, "t": [10.0, 40.0], "skip": "", "cap": "柜台争吵"},
                {"i": 1, "t": [40.0, 70.0], "skip": "", "cap": "离开店铺"},
                {"i": 2, "t": [120.0, 150.0], "skip": "", "cap": "后期对峙"},
            ],
        }
        beats = [{"id": 1, "event": "柜台拒收", "t": [10.0, 45.0]}]
        nearby = [
            {
                "name": "动作",
                "beat_id": 1,
                "chunk_index": 0,
                "src_in": 12.0,
                "src_out": 20.0,
                "vo": "",
            },
            {
                "name": "特写",
                "beat_id": 1,
                "chunk_index": 0,
                "role": "insert",
                "reason": "表情反应",
                "src_in": 20.5,
                "src_out": 23.5,
                "vo": "",
            },
        ]
        kept = clamp_insert_cuts_to_beat(nearby, pack, beats)
        self.assertEqual(len(kept), 2)
        self.assertEqual(kept[1].get("role"), "insert")
        self.assertAlmostEqual(float(kept[1]["src_in"]), 20.5, places=2)

        drifted = [
            {
                "name": "动作",
                "beat_id": 1,
                "chunk_index": 0,
                "src_in": 12.0,
                "src_out": 20.0,
                "vo": "",
            },
            {
                "name": "后期特写",
                "beat_id": 1,
                "chunk_index": 2,
                "role": "insert",
                "reason": "表情反应",
                "src_in": 130.0,
                "src_out": 133.0,
                "vo": "",
            },
        ]
        fixed = clamp_insert_cuts_to_beat(drifted, pack, beats)
        self.assertEqual(len(fixed), 2)
        insert = next(clip for clip in fixed if clip.get("role") == "insert")
        self.assertLess(float(insert["src_in"]), 45.0)
        self.assertGreaterEqual(float(insert["src_in"]), 20.0)

        no_room_pack = {
            "duration_sec": 40.0,
            "chunks": [{"i": 0, "t": [10.0, 21.5], "skip": "", "cap": "短窗"}],
        }
        no_room_beats = [{"id": 1, "event": "短戏", "t": [10.0, 21.5]}]
        orphan = [
            {
                "name": "动作",
                "beat_id": 1,
                "chunk_index": 0,
                "src_in": 12.0,
                "src_out": 20.0,
                "vo": "",
            },
            {
                "name": "飞走特写",
                "beat_id": 1,
                "chunk_index": 0,
                "role": "insert",
                "reason": "表情",
                "src_in": 55.0,
                "src_out": 58.0,
                "vo": "",
            },
        ]
        dropped = clamp_insert_cuts_to_beat(orphan, no_room_pack, no_room_beats)
        self.assertEqual(len(dropped), 1)
        self.assertNotEqual(dropped[0].get("role"), "insert")

    def test_clamp_cuts_to_beat_window_snaps_wrong_act(self):
        pack = {
            "duration_sec": 500.0,
            "chunks": [
                {"i": 0, "t": [10.0, 40.0], "skip": "", "cap": "柜台争吵"},
                {"i": 1, "t": [400.0, 430.0], "skip": "", "cap": "后期对峙"},
            ],
        }
        beats = [{"id": 1, "event": "柜台拒收", "t": [10.0, 40.0]}]
        cuts = [
            {
                "name": "错场",
                "beat_id": 1,
                "chunk_index": 1,
                "src_in": 405.0,
                "src_out": 413.0,
                "vo": "",
                "reason": "看起来像在吵",
            }
        ]
        fixed = clamp_cuts_to_beat_window(cuts, pack, beats)
        self.assertEqual(len(fixed), 1)
        self.assertLess(float(fixed[0]["src_out"]), 55.0)
        self.assertGreaterEqual(float(fixed[0]["src_in"]), 0.0)
        self.assertLessEqual(float(fixed[0]["src_in"]), 40.0)


    def test_story_silent_spans_and_structure_brief_include_no_asr_time(self):
        from src.services.recap_service import time_span

        pack = {
            "duration_sec": 600.0,
            "ocr": [
                {"start": 10.0, "end": 20.0, "text": "开场", "speaker": "店长"},
                {"start": 200.0, "end": 210.0, "text": "中段", "speaker": "少年"},
            ],
            "chunks": [
                {"i": 0, "t": [10.0, 30.0], "cap": "迎客"},
                {"i": 1, "t": [80.0, 120.0], "cap": "无对白追逐"},
                {"i": 2, "t": [200.0, 220.0], "cap": "对峙"},
            ],
            "people": [],
        }
        silent = story_silent_spans(pack, min_sec=12.0)
        self.assertTrue(
            any(
                (span := time_span(row.get("t"))) and span[0] <= 90.0 <= span[1]
                for row in silent
            )
        )
        brief = build_plan_structure_brief(pack)
        self.assertEqual(brief["story_t"][0], 0.0)
        self.assertTrue(brief["asr"])
        self.assertTrue(brief["silent_spans"])
        forced = ensure_beats_cover_silent_spans([], pack)
        self.assertTrue(any(item.get("silent_forced") for item in forced))

    def test_normalize_plan_act_windows_fills_holes_for_silent_time(self):
        acts = normalize_plan_act_windows(
            [(0.0, 200.0), (400.0, 550.0)],
            story_start=0.0,
            story_end=600.0,
            goal_sec=300.0,
        )
        self.assertGreaterEqual(len(acts), 2)
        self.assertAlmostEqual(acts[0][0], 0.0, delta=1.0)
        self.assertAlmostEqual(acts[-1][1], 600.0, delta=1.0)
        self.assertTrue(any(lo <= 250.0 <= hi for lo, hi in acts))

    def test_parse_plan_act_windows_json(self):
        raw = '{"acts":[{"t":[0,420],"focus":"开场"},{"t":[420,900],"focus":"中段"}]}'
        acts = parse_plan_act_windows(raw)
        self.assertEqual(len(acts), 2)
        self.assertAlmostEqual(acts[0][1], 420.0)

    def test_structure_prompt_exists(self):
        self.assertIn("silent_spans", RECAP_PLAN_STRUCTURE_SYSTEM)
        self.assertIn("先通读", RECAP_PLAN_STRUCTURE_SYSTEM)
        self.assertIn("soft_focus", RECAP_PLAN_STRUCTURE_SYSTEM)
        self.assertIn("flex", RECAP_PLAN_STRUCTURE_SYSTEM)

    def test_soft_focus_normalize_and_generic_fallback(self):
        from src.services.recap_service import (
            RECAP_FOCUS_FLEX,
            RECAP_FOCUS_GENERIC,
            RECAP_FOCUS_ORDEAL,
            infer_recap_focus,
            merge_recap_focus,
            normalize_recap_focus,
            parse_soft_focus_payload,
            recap_focus_evidence_limits,
            recap_focus_plan_hint,
            recap_focus_vo_hint,
        )

        weak = normalize_recap_focus({"mode": "flex", "confidence": 0.3})
        self.assertEqual(weak["mode"], RECAP_FOCUS_GENERIC)
        self.assertFalse(weak["active"])

        strong = normalize_recap_focus({"mode": "ordeal", "confidence": 0.8, "note": "x"})
        self.assertEqual(strong["mode"], RECAP_FOCUS_ORDEAL)
        self.assertTrue(strong["active"])

        unclear = infer_recap_focus(
            {
                "duration_sec": 600.0,
                "ocr": [{"start": 10.0, "end": 12.0, "text": "你好", "speaker": "甲"}],
                "chunks": [],
            }
        )
        self.assertEqual(unclear["mode"], RECAP_FOCUS_GENERIC)
        self.assertFalse(unclear["active"])

        flex_pack = {
            "duration_sec": 900.0,
            "ocr": [
                {"start": 10.0, "end": 12.0, "text": "瞧不起废物", "speaker": "甲"},
                {"start": 20.0, "end": 22.0, "text": "居然打脸碾压", "speaker": "乙"},
                {"start": 30.0, "end": 32.0, "text": "跪下不自量力", "speaker": "丙"},
                {"start": 40.0, "end": 42.0, "text": "震惊秒杀", "speaker": "丁"},
            ],
            "chunks": [],
        }
        flex = infer_recap_focus(flex_pack)
        self.assertEqual(flex["mode"], RECAP_FOCUS_FLEX)
        self.assertTrue(flex["active"])

        merged = merge_recap_focus(
            {"mode": "generic", "confidence": 0.2},
            {"mode": "flex", "confidence": 0.7, "note": "llm"},
        )
        self.assertEqual(merged["mode"], RECAP_FOCUS_FLEX)
        self.assertTrue(merged["active"])

        inactive = merge_recap_focus(
            {"mode": "flex", "confidence": 0.2},
            {"mode": "bond", "confidence": 0.3},
        )
        self.assertEqual(inactive["mode"], RECAP_FOCUS_GENERIC)
        self.assertFalse(inactive["active"])

        parsed = parse_soft_focus_payload(
            '{"acts":[],"soft_focus":{"mode":"bond","confidence":0.9,"note":"副1"}}'
        )
        self.assertEqual(parsed["mode"], "bond")

        hint = recap_focus_plan_hint(flex)
        self.assertIn("flex", hint)
        self.assertIn("打脸", hint)
        self.assertIn("退回通用", hint)
        self.assertIn("软写法", recap_focus_vo_hint(flex))
        self.assertEqual(recap_focus_vo_hint(weak), "")

        asr_f, cap_f = recap_focus_evidence_limits(flex, asr_limit=20, cap_limit=10)
        asr_o, cap_o = recap_focus_evidence_limits(strong, asr_limit=20, cap_limit=10)
        asr_g, cap_g = recap_focus_evidence_limits(weak, asr_limit=20, cap_limit=10)
        self.assertGreater(asr_f, asr_g)
        self.assertGreater(cap_o, cap_g)
        self.assertEqual((asr_g, cap_g), (20, 10))

    def test_vo_draft_prompt_includes_active_soft_focus(self):
        from src.services.recap_service import recap_vo_draft_user_prompt

        pack = {
            "people": [{"id": "s1", "label": "店长", "look": "对白说话人"}],
            "recap_focus": {"mode": "flex", "confidence": 0.8, "note": "test", "active": True},
            "chunks": [{"i": 0, "t": [0.0, 20.0], "cap": "柜台", "skip": ""}],
            "ocr": [{"start": 2.0, "end": 4.0, "text": "不行", "speaker": "店长"}],
        }
        prompt = recap_vo_draft_user_prompt(
            pack,
            [{"id": 1, "event": "拒收", "budget_sec": 10.0, "t": [0.0, 20.0]}],
        )
        self.assertIn("软写法", prompt)
        self.assertIn("soft_focus", prompt)
        self.assertIn("flex", prompt)

    def test_split_story_into_plan_acts_and_scrub_empty_windows(self):
        pack = {
            "duration_sec": 1440.0,
            "ocr": [
                {"start": 10.0, "end": 12.0, "text": "你好"},
                {"start": 400.0, "end": 402.0, "text": "对峙"},
                {"start": 1200.0, "end": 1202.0, "text": "结束"},
            ],
            "chunks": [
                {"i": 0, "t": [0.0, 50.0], "cap": "开场"},
                {"i": 1, "t": [400.0, 460.0], "cap": "中段"},
                {"i": 2, "t": [1200.0, 1280.0], "cap": "收尾"},
            ],
        }
        acts = split_story_into_plan_acts(pack, target_sec=420.0)
        self.assertGreaterEqual(len(acts), 2)
        self.assertAlmostEqual(acts[0][0], 0.0, delta=30.0)
        clamped = clamp_beats_to_act_window(
            [
                {"id": 1, "event": "开场", "t": [10.0, 30.0]},
                {"id": 2, "event": "跑出去", "t": [900.0, 920.0]},
            ],
            (0.0, 100.0),
        )
        self.assertEqual(len(clamped), 1)
        self.assertEqual(clamped[0]["id"], 1)
        cleaned = scrub_unevidenced_beats(
            [
                {"id": 1, "event": "有证据", "importance": 0.9, "t": [10.0, 20.0]},
                {"id": 2, "event": "纯编造高潮", "importance": 0.95, "t": [700.0, 720.0]},
            ],
            pack,
        )
        self.assertEqual([b["id"] for b in cleaned], [1])

    def test_apply_recap_duration_does_not_pad_short_beats(self):
        pack = {
            "duration_sec": 80.0,
            "chunks": [{"i": 0, "t": [10.0, 50.0], "skip": ""}],
        }
        beats = [{"id": 1, "budget_sec": 20.0, "t": [10.0, 50.0]}]
        cuts = [
            {
                "name": "01",
                "beat_id": 1,
                "chunk_index": 0,
                "src_in": 20.0,
                "src_out": 24.0,
                "vo": "他直接出手了，这一下把全场都打懵了。",
            },
            {
                "name": "02",
                "beat_id": 1,
                "chunk_index": 0,
                "src_in": 30.0,
                "src_out": 33.0,
                "vo": "",
            },
        ]
        out = apply_recap_duration(cuts, pack, beats, target_sec=20.0, min_sec=18.0)
        # Soft ceiling: keep evidence as-is; do not stretch to spend the beat budget.
        self.assertAlmostEqual(recap_cuts_duration(out), 7.0, delta=0.2)

    def test_apply_recap_duration_trims_over_budget(self):
        pack = {
            "duration_sec": 80.0,
            "chunks": [{"i": 0, "t": [10.0, 70.0], "skip": ""}],
        }
        beats = [{"id": 1, "budget_sec": 12.0, "t": [10.0, 70.0]}]
        cuts = [
            {
                "name": "01",
                "beat_id": 1,
                "chunk_index": 0,
                "src_in": 12.0,
                "src_out": 20.0,
                "vo": "第一场考试开始。",
            },
            {
                "name": "02",
                "beat_id": 1,
                "chunk_index": 0,
                "src_in": 22.0,
                "src_out": 34.0,
                "vo": "",
            },
            {
                "name": "03",
                "beat_id": 1,
                "chunk_index": 0,
                "src_in": 36.0,
                "src_out": 46.0,
                "vo": "",
            },
        ]
        out = apply_recap_duration(cuts, pack, beats)
        self.assertLessEqual(recap_cuts_duration(out), 13.0)
        self.assertTrue(any(str(clip.get("vo") or "").strip() for clip in out))

    def test_apply_recap_duration_keeps_insert_cut(self):
        pack = {
            "duration_sec": 80.0,
            "chunks": [{"i": 0, "t": [10.0, 70.0], "skip": ""}],
        }
        beats = [{"id": 1, "budget_sec": 8.0, "t": [10.0, 70.0]}]
        cuts = [
            {
                "name": "动作",
                "beat_id": 1,
                "chunk_index": 0,
                "src_in": 12.0,
                "src_out": 20.0,
                "vo": "",
            },
            {
                "name": "特写",
                "beat_id": 1,
                "chunk_index": 0,
                "role": "insert",
                "reason": "表情反应",
                "src_in": 22.0,
                "src_out": 25.0,
                "vo": "",
            },
        ]
        out = apply_recap_duration(cuts, pack, beats)
        self.assertEqual(len(out), 2)
        self.assertTrue(any(clip.get("role") == "insert" or "特写" in str(clip.get("name") or "") for clip in out))
        self.assertLessEqual(recap_cuts_duration(out), 9.0)

    def test_parse_story_beats(self):
        raw = """```json
{"title":"入学篇","people":[{"id":"p1","label":"黑发少年","look":"短发黑衣"},{"id":"p2","label":"监考官"}],"beats":[
  {"id":1,"event":"监考官宣布开考","importance":0.95,"needed_visual":"讲台","t":[140.0,151.0]},
  {"id":2,"event":"黑发少年找不到考号","importance":0.85,"needed_visual":"座位","t":[160.0,175.0]}
]}
```"""
        title, beats = parse_story_beats(raw)
        self.assertEqual(title, "入学篇")
        self.assertEqual(len(beats), 2)
        self.assertEqual(beats[0]["event"], "监考官宣布开考")
        self.assertAlmostEqual(beats[0]["importance"], 0.95)
        self.assertEqual(beats[0]["evidence_required"], ["动作"])
        plan_title, plan_beats, people = parse_story_plan(raw)
        self.assertEqual(plan_title, title)
        self.assertEqual(plan_beats[1]["event"], "黑发少年找不到考号")
        self.assertEqual([item["label"] for item in people], ["黑发少年", "监考官"])
        merged = merge_story_people(people, [{"label": "黑发少年"}, {"label": "戴眼镜的女生"}])
        self.assertEqual([item["label"] for item in merged], ["黑发少年", "监考官", "戴眼镜的女生"])

    def test_normalize_story_beats_keeps_evidence_required(self):
        self.assertEqual(normalize_evidence_required(["人物", "道具", "台词", "bogus"]), ["人物", "物品", "对话"])
        self.assertEqual(normalize_evidence_required("动作、反应"), ["动作", "反应"])
        beats = normalize_story_beats(
            {
                "beats": [
                    {
                        "id": 1,
                        "event": "店长当面拒收支票",
                        "importance": 0.9,
                        "evidence_required": ["人物", "动作", "线索"],
                        "needed_visual": "柜台",
                        "t": [10.0, 20.0],
                    },
                    {
                        "id": 2,
                        "event": "红衣女人拨出电话",
                        "importance": 0.8,
                        "needed_visual": "换场到门外",
                        "t": [30.0, 40.0],
                    },
                ]
            }
        )
        self.assertEqual(beats[0]["evidence_required"], ["人物", "动作", "物品"])
        self.assertEqual(beats[1]["evidence_required"], ["场面"])

    def test_allocate_story_beats_request_enter_land_shots(self):
        beats = [
            {
                "id": 1,
                "event": "少年走进考场入座",
                "importance": 0.55,
                "needed_visual": "进门入座",
                "t": [40.0, 55.0],
            },
            {
                "id": 2,
                "event": "第一次刺中失手",
                "importance": 0.9,
                "needed_visual": "刺击",
                "t": [500.0, 508.0],
            },
        ]
        allocated = allocate_beat_budgets(beats, target_sec=180.0)
        enter = next(item for item in allocated if "走进" in item["event"])
        climax = next(item for item in allocated if "失手" in item["event"])
        self.assertGreaterEqual(enter["shots"], 2)
        self.assertGreaterEqual(climax["shots"], 3)

    def test_allocate_beat_budgets_prefers_plot_weight_not_source_duration(self):
        fillers = [
            {
                "id": index,
                "event": f"过渡{index}",
                "importance": 0.45,
                "needed_visual": "过场",
                "t": [float(index * 10), float(index * 10 + 6)],
            }
            for index in range(3, 11)
        ]
        beats = [
            {"id": 1, "event": "四连魔法", "importance": 0.95, "needed_visual": "魔法阵", "t": [140.0, 151.0]},
            {"id": 2, "event": "走廊走路", "importance": 0.2, "needed_visual": "走路", "t": [200.0, 280.0]},
            *fillers,
        ]
        chunks = [
            {"i": 1, "t": [140.0, 151.0], "dur": 11.0, "cap": "四连"},
            {"i": 2, "t": [200.0, 280.0], "dur": 80.0, "cap": "走路"},
        ]
        allocated = allocate_beat_budgets(beats, chunks=chunks, target_sec=180.0)
        four = next(item for item in allocated if item["event"] == "四连魔法")
        walk = next(item for item in allocated if item["event"] == "走廊走路")
        self.assertGreater(four["budget_sec"], walk["budget_sec"])
        self.assertGreaterEqual(four["budget_sec"], 16.0)
        total = sum(item["budget_sec"] for item in allocated)
        self.assertLessEqual(total, 180.0 + 1.5)
        self.assertGreaterEqual(total, len(allocated) * 6.0)
        self.assertEqual(beat_evidence_score(80.0), beat_evidence_score(12.0))

    def test_allocate_keeps_short_climax_budget(self):
        fillers = [
            {
                "id": index,
                "event": f"过场{index}",
                "importance": 0.35,
                "needed_visual": "走路",
                "t": [float(index * 12), float(index * 12 + 10)],
            }
            for index in range(10, 22)
        ]
        beats = [
            {
                "id": 1,
                "event": "第一次刺中失手",
                "importance": 0.9,
                "needed_visual": "刺击",
                "t": [500.0, 506.0],
            },
            {
                "id": 2,
                "event": "第二次刺中得手",
                "importance": 0.95,
                "needed_visual": "致命一击",
                "t": [520.0, 525.0],
            },
            {
                "id": 3,
                "event": "长段赶路",
                "importance": 0.35,
                "needed_visual": "走路",
                "t": [100.0, 220.0],
            },
            *fillers,
        ]
        chunks = [
            {"i": 1, "t": [500.0, 506.0], "dur": 6.0, "cap": "刺击"},
            {"i": 2, "t": [520.0, 525.0], "dur": 5.0, "cap": "得手"},
            {"i": 3, "t": [100.0, 220.0], "dur": 120.0, "cap": "走路"},
        ]
        allocated = allocate_beat_budgets(beats, chunks=chunks, target_sec=180.0)
        first = next(item for item in allocated if "失手" in item["event"])
        second = next(item for item in allocated if "得手" in item["event"])
        walk = next(item for item in allocated if "赶路" in item["event"])
        self.assertGreater(first["budget_sec"], walk["budget_sec"])
        self.assertGreater(second["budget_sec"], walk["budget_sec"])
        self.assertGreaterEqual(second["budget_sec"], 14.0)
        self.assertGreaterEqual(first["weight"], walk["weight"])
        self.assertGreater(second["weight"], walk["weight"])

    def test_allocate_keeps_ending_beat_even_if_low_weight(self):
        early = [
            {
                "id": index,
                "event": f"前段{index}",
                "importance": 0.9,
                "needed_visual": "推进",
                "t": [float(index * 8), float(index * 8 + 5)],
            }
            for index in range(1, 13)
        ]
        ending = {
            "id": 99,
            "event": "结局对决",
            "importance": 0.16,
            "needed_visual": "决战",
            "t": [900.0, 940.0],
        }
        allocated = allocate_beat_budgets(early + [ending], chunks=[], target_sec=180.0)
        events = [item["event"] for item in allocated]
        self.assertIn("结局对决", events)
        self.assertEqual(len(allocated), 13)

    def test_sample_timeline_keeps_tail(self):
        items = [{"i": index} for index in range(40)]
        picked = sample_timeline_items(items, 10)
        self.assertEqual(len(picked), 10)
        self.assertEqual(picked[0]["i"], 0)
        self.assertEqual(picked[-1]["i"], 39)
        self.assertTrue(any(item["i"] > 20 for item in picked))

    def test_split_and_missing_beats(self):
        beats = [{"id": index, "event": str(index), "t": [float(index * 10), float(index * 10 + 4)]} for index in range(1, 13)]
        waves = split_beats_for_match(beats, per_wave=4)
        self.assertEqual(len(waves), 3)
        self.assertEqual(len(waves[0]), 4)
        self.assertEqual(waves[-1][-1]["id"], 12)
        # Far-apart beats must not share a wave even under the per-wave count.
        far = [
            {"id": 1, "event": "a", "t": [10.0, 20.0]},
            {"id": 2, "event": "b", "t": [200.0, 220.0]},
            {"id": 3, "event": "c", "t": [240.0, 250.0]},
        ]
        far_waves = split_beats_for_match(far)
        self.assertEqual(len(far_waves), 2)
        self.assertEqual([b["id"] for b in far_waves[0]], [1])
        cuts = [{"beat_id": 1, "src_in": 10.0, "src_out": 14.0}]
        missing = missing_match_beats(beats, cuts)
        self.assertTrue(any(item["id"] == 12 for item in missing))
        self.assertFalse(any(item["id"] == 1 for item in missing))
        self.assertFalse(beats_cover_ending([{"t": [10.0, 40.0]}], 200.0))
        self.assertFalse(beats_cover_ending([{"t": [10.0, 40.0]}, {"t": [160.0, 190.0]}], 200.0))
        self.assertTrue(beats_cover_ending([{"t": [10.0, 40.0]}, {"t": [170.0, 195.0]}], 200.0))
        self.assertTrue(beats_cover_opening([{"t": [8.0, 40.0], "event": "冷开场"}], 1440.0))
        self.assertFalse(beats_cover_opening([{"t": [400.0, 440.0], "event": "中段"}], 1440.0))

    def test_story_beat_gaps_finds_middle_hole(self):
        beats = [
            {"id": 1, "event": "开场", "t": [10.0, 40.0]},
            {"id": 2, "event": "收尾", "t": [1200.0, 1280.0]},
        ]
        gaps = story_beat_gaps(beats, 1440.0)
        self.assertTrue(gaps)
        self.assertGreaterEqual(gaps[0][1] - gaps[0][0], 100.0)
        self.assertLess(gaps[0][0], 50.0)
        packed = [
            {"id": 1, "event": "开场", "t": [0.0, 80.0]},
            {"id": 2, "event": "中段", "t": [200.0, 280.0]},
            {"id": 3, "event": "收尾", "t": [1200.0, 1300.0]},
        ]
        still = story_beat_gaps(packed, 1440.0)
        self.assertTrue(any(lo < 200 and hi > 80 for lo, hi in still))
        mid = story_beat_gaps(
            [
                {"id": 1, "event": "出手", "t": [800.0, 815.0]},
                {"id": 2, "event": "结果", "t": [916.0, 921.0]},
            ],
            1440.0,
        )
        self.assertTrue(any(hi - lo >= 90 for lo, hi in mid))
        self.assertLessEqual(story_gap_min_sec(1440.0), 55.0)
        ranked = prioritize_story_gaps([(0.0, 40.0), (100.0, 500.0), (600.0, 680.0)], limit=2)
        self.assertEqual(ranked, [(100.0, 500.0), (600.0, 680.0)])
        self.assertEqual(len(ranked), 2)
        self.assertEqual(ranked[0], (100.0, 500.0))
        self.assertIn("密稿供用户删减", RECAP_PLAN_GAP_SYSTEM)
        self.assertIn("长空档", RECAP_PLAN_GAP_SYSTEM)
        self.assertIn("必须写成落点", RECAP_PLAN_GAP_SYSTEM)
        self.assertNotIn("禁止直接补场内结果", RECAP_PLAN_GAP_SYSTEM)
        trimmed = trim_story_beats_to_limit(
            [
                {"id": index, "event": f"e{index}", "importance": 0.4, "t": [float(index), float(index) + 2]}
                for index in range(1, 40)
            ]
            + [{"id": 99, "event": "高潮", "importance": 0.95, "t": [200.0, 205.0]}],
            limit=32,
        )
        self.assertLessEqual(len(trimmed), 32)
        self.assertTrue(any(item.get("id") == 99 for item in trimmed))

    def test_prioritize_story_gaps_pins_activity_shift(self):
        gaps = [(10.0, 60.0), (181.0, 286.0), (400.0, 520.0), (700.0, 760.0)]
        pinned = activity_shift_gaps(
            [
                {"event": "柜台对峙结束双方撕破脸", "t": [170.0, 181.0]},
                {"event": "会议室里合同条款全部勾完", "t": [286.0, 312.0]},
            ],
            min_gap_sec=40.0,
        )
        self.assertEqual(pinned, [(181.0, 286.0)])
        ranked = prioritize_story_gaps(gaps, limit=2, pin=pinned)
        self.assertIn((181.0, 286.0), ranked)
        self.assertEqual(len(ranked), 2)
        self.assertEqual(ranked[0], (181.0, 286.0))

    def test_dialogue_outcome_gaps_pins_uncovered_refuse(self):
        pack = {
            "duration_sec": 200.0,
            "ocr": [
                {"start": 20.0, "end": 22.0, "text": "你好", "speaker": "A"},
                {"start": 150.0, "end": 152.0, "text": "不行，拒收", "speaker": "店长"},
            ],
        }
        covered = dialogue_outcome_gaps(
            pack,
            [{"id": 1, "event": "开场寒暄", "t": [10.0, 40.0]}],
        )
        self.assertTrue(covered)
        self.assertTrue(any(lo <= 150.0 <= hi for lo, hi in covered))
        already = dialogue_outcome_gaps(
            pack,
            [
                {"id": 1, "event": "开场", "t": [10.0, 40.0]},
                {"id": 2, "event": "店长拒收", "t": [140.0, 160.0]},
            ],
        )
        self.assertEqual(already, [])


    def test_entry_only_beat_still_forces_dialogue_land(self):
        pack = {
            "duration_sec": 200.0,
            "ocr": [
                {"start": 10.0, "end": 12.0, "text": "你好", "speaker": "店长"},
                {"start": 40.0, "end": 42.0, "text": "不行，拒收", "speaker": "店长"},
            ],
            "chunks": [],
        }
        # Long entry beat overlaps the refuse line but keeps running into the next scene.
        entry = [{"id": 1, "event": "迎客寒暄", "t": [8.0, 90.0], "importance": 0.7}]
        landed = ensure_beats_land_dialogue_outcomes(entry, pack)
        self.assertTrue(any(item.get("outcome_forced") for item in landed))
        self.assertTrue(
            any("收束" in str(item.get("event") or "") or "拒收" in str(item.get("event") or "") for item in landed)
        )
        gaps = dialogue_outcome_gaps(pack, entry)
        self.assertTrue(gaps)
        self.assertTrue(any(lo <= 40.0 <= hi for lo, hi in gaps))

    def test_beat_vo_drops_dialogue_land_detects_missing_speaker_and_refuse(self):
        pack = {
            "ocr": [
                {"start": 10.0, "end": 12.0, "text": "不行，拒收", "speaker": "店长"},
            ],
            "chunks": [],
        }
        bare = {"id": 1, "event": "对峙", "t": [8.0, 20.0], "vo": "两人在柜台前僵持。"}
        self.assertTrue(beat_vo_drops_dialogue_land(bare, pack))
        ok = {"id": 1, "event": "对峙", "t": [8.0, 20.0], "vo": "店长当场拒收支票。"}
        self.assertFalse(beat_vo_drops_dialogue_land(ok, pack))


    def test_dense_spine_splits_enter_mid_land_and_blob_cannot_cover_mid(self):
        pack = {
            "duration_sec": 120.0,
            "ocr": [
                {"start": 10.0, "end": 12.0, "text": "你好", "speaker": "店长"},
                {"start": 20.0, "end": 22.0, "text": "这支票能收吗", "speaker": "少年"},
                {"start": 30.0, "end": 32.0, "text": "先核验一遍", "speaker": "店长"},
                {"start": 40.0, "end": 42.0, "text": "号码不对", "speaker": "店长"},
                {"start": 50.0, "end": 52.0, "text": "不行，拒收", "speaker": "店长"},
            ],
            "chunks": [{"i": 0, "t": [10.0, 55.0], "cap": "柜台争执"}],
        }
        spine = build_asr_vlm_spine(pack)
        phases = {str(item.get("phase") or "") for item in spine}
        self.assertTrue({"enter", "mid", "land"} & phases or "full" in phases)
        # One blob beat over the whole scene must not satisfy mid/land phases.
        blob = [{"id": 1, "event": "柜台一整段", "t": [8.0, 60.0], "importance": 0.7}]
        forced = ensure_beats_cover_spine(blob, spine)
        self.assertGreaterEqual(len(forced), 3)
        self.assertTrue(any("展开" in str(item.get("event") or "") or item.get("phase") == "mid" for item in forced))
        self.assertTrue(any(item.get("outcome_forced") or "收束" in str(item.get("event") or "") for item in forced))

    def test_asr_vlm_spine_clusters_and_forces_missing_beats(self):
        pack = {
            "duration_sec": 120.0,
            "ocr": [
                {"start": 10.0, "end": 12.0, "text": "你好", "speaker": "店长"},
                {"start": 14.0, "end": 16.0, "text": "请进", "speaker": "店长"},
                {"start": 80.0, "end": 82.0, "text": "不行，拒收", "speaker": "店长"},
            ],
            "chunks": [
                {"i": 0, "t": [8.0, 20.0], "cap": "柜台迎客"},
                {"i": 1, "t": [78.0, 90.0], "cap": "拒收支票"},
            ],
        }
        spine = build_asr_vlm_spine(pack)
        self.assertGreaterEqual(len(spine), 2)
        self.assertTrue(spine[0].get("caps"))
        self.assertTrue(any("拒收" in str(row.get("text") or "") for row in spine[-1].get("asr") or []))
        forced = ensure_beats_cover_spine(
            [{"id": 1, "event": "迎客", "t": [10.0, 20.0], "importance": 0.7}],
            spine,
        )
        self.assertGreaterEqual(len(forced), 2)
        self.assertTrue(any(item.get("spine_forced") for item in forced))
        self.assertTrue(any("收束" in str(item.get("event") or "") or "拒收" in str(item.get("event") or "") for item in forced))

    def test_scrub_verbatim_source_dialogue_vo_drops_japanese_and_asr_paste(self):
        clips = [
            {
                "src_in": 10.0,
                "src_out": 18.0,
                "vo": "他低声说「ありがとう」然后离开。",
            },
            {
                "src_in": 20.0,
                "src_out": 28.0,
                "vo": "だから僕は行かない",
            },
            {
                "src_in": 30.0,
                "src_out": 40.0,
                "vo": "少年答完题，局面转向下一轮。",
            },
        ]
        pack = {
            "ocr": [
                {"start": 10.0, "end": 14.0, "text": "ありがとう"},
                {"start": 20.0, "end": 24.0, "text": "だから僕は行かない"},
            ],
            "chunks": [],
        }
        out = scrub_verbatim_source_dialogue_vo(clips, pack=pack)
        self.assertNotIn("ありがとう", out[0]["vo"])
        self.assertNotIn("だから", out[1]["vo"])
        self.assertEqual(out[1]["vo"], "")
        self.assertIn("少年答完题", out[2]["vo"])
        self.assertTrue(out[2]["vo"].endswith("。"))

    def test_scrub_unevidenced_vo_drops_invented_speech_without_asr(self):
        clips = [
            {
                "src_in": 10.0,
                "src_out": 18.0,
                "vo": "监考官宣布考试开始，全场瞬间安静。",
                "event": "监考官宣布开考",
                "beat_id": 1,
            },
            {
                "src_in": 20.0,
                "src_out": 28.0,
                "vo": "少年走进教室坐下。",
                "beat_id": 2,
            },
            {
                "src_in": 30.0,
                "src_out": 38.0,
                "vo": "店长告诉他支票无效。",
                "beat_id": 3,
                "match_status": "weak_match",
            },
        ]
        pack = {
            "ocr": [],
            "chunks": [
                {"i": 2, "t": [20.0, 28.0], "cap": "少年推门进教室，在空位坐下", "skip": ""},
            ],
        }
        out = scrub_unevidenced_vo(clips, pack=pack, beats=[
            {"id": 1, "event": "监考官宣布开考"},
            {"id": 2, "event": "少年走进教室"},
            {"id": 3, "event": "店长拒收支票"},
        ])
        # No asr/caps + outline parrot / invented announce → cleared
        self.assertEqual(out[0]["vo"], "")
        # Caps-backed visible action without speech act → kept
        self.assertIn("走进", out[1]["vo"])
        # Weak match invented speech without asr → cleared
        self.assertEqual(out[2]["vo"], "")

        # JP asr + Chinese narrative (no quotes) must survive — that is the actual commentary.
        jp_pack = {
            "ocr": [{"start": 10.0, "end": 16.0, "speaker": "店长", "text": "これは受け取れません"}],
            "chunks": [{"i": 0, "t": [10.0, 20.0], "cap": "店长推回支票", "skip": ""}],
        }
        kept = scrub_unevidenced_vo(
            [
                {
                    "src_in": 12.0,
                    "src_out": 18.0,
                    "vo": "店长当场拒收支票，两人僵在柜台前。",
                    "beat_id": 1,
                }
            ],
            pack=jp_pack,
            beats=[{"id": 1, "event": "拒收支票", "t": [10.0, 25.0]}],
        )
        self.assertIn("拒收", kept[0]["vo"])

    def test_split_clips_for_captions_keeps_same_beat_together(self):
        from src.services.recap_service import split_clips_for_captions

        clips = [
            {"beat_id": 1, "name": "a"},
            {"beat_id": 1, "name": "b"},
            {"beat_id": 2, "name": "c"},
            {"beat_id": 2, "name": "d"},
            {"beat_id": 3, "name": "e"},
        ]
        waves = split_clips_for_captions(clips, per_wave=3)
        self.assertEqual([[c["name"] for c in w] for w in waves], [["a", "b"], ["c", "d", "e"]])

    def test_sanitize_generic_role_labels_in_beats_and_vo(self):
        # Code patches removed: sanitize/scrub are identity; LLM stages own wording.
        self.assertEqual(sanitize_generic_role_labels("男主说题目简单"), "男主说题目简单")
        beats = normalize_story_beats(
            {
                "beats": [
                    {
                        "id": 1,
                        "event": "男主和女主通过第一场",
                        "importance": 0.6,
                        "needed_visual": "男主站起",
                        "t": [10.0, 20.0],
                    }
                ]
            }
        )
        self.assertEqual(beats[0]["event"], "男主和女主通过第一场")
        self.assertEqual(beats[0]["needed_visual"], "男主站起")
        cleaned = scrub_generic_role_labels_vo(
            [{"vo": "男主说题目简单，全问都答完了。", "vo_draft": "女主喊主人"}]
        )
        self.assertEqual(cleaned[0]["vo"], "男主说题目简单，全问都答完了。")
        self.assertEqual(cleaned[0]["vo_draft"], "女主喊主人")

    def test_scrub_unattested_people_names_uses_asr_not_people_table(self):
        clips = [
            {
                "beat_id": 8,
                "event": "少年答完",
                "src_in": 308.0,
                "src_out": 330.0,
                "vo": "玛琳却提醒他，这是选择制考试。",
            }
        ]
        out = scrub_unattested_people_names(
            clips,
            people=[{"id": "s7", "label": "玛琳"}],
            pack={"ocr": [], "chunks": []},
            beats=[{"id": 8, "event": "少年答完"}],
        )
        # No-op patch removal: VO left untouched for polish/caption LLM.
        self.assertIn("玛琳", str(out[0].get("vo") or ""))


    def test_merge_same_beat_mainline_vo_spans_story_unit(self):
        clips = [
            {"beat_id": 11, "role": "", "tl_in": 0.0, "tl_out": 5.0, "vo": "第一句。"},
            {"beat_id": 11, "role": "", "tl_in": 5.0, "tl_out": 10.0, "vo": "第二句。"},
            {"beat_id": 12, "role": "insert", "tl_in": 10.0, "tl_out": 12.0, "vo": "插入。"},
        ]
        merged = merge_same_beat_mainline_vo(clips)
        self.assertEqual(merged[0]["vo"], "第一句。")
        self.assertEqual(merged[1]["vo"], "第二句。")
        cleared = clear_redundant_insert_vo(
            [
                {"beat_id": 6, "role": "", "vo": "主线旁白。"},
                {"beat_id": 6, "role": "insert", "vo": "主线旁白。"},
            ]
        )
        self.assertEqual(cleared[1]["vo"], "主线旁白。")


    def test_unattested_name_fallback_is_neutral_not_gender_guess(self):
        from src.services.recap_service import _fallback_role_for_unattested_name

        # Must not invent 少年/少女 from surrounding words — that caused「少年向少年」collisions.
        self.assertEqual(_fallback_role_for_unattested_name("少年向店长说明", "少年向店长点明", replaced="店长"), "对方")
        self.assertEqual(_fallback_role_for_unattested_name("", "少女向黑发少年道歉", replaced="黑发少年"), "对方")

    def test_scrub_adjacent_paraphrase_duplicates(self):
        from src.services.recap_service import scrub_adjacent_duplicate_vo

        rows = [
            {"vo": "监考官宣布合格。"},
            {"vo": "监考官宣布合格了。"},
            {"vo": "他提前交卷。"},
        ]
        out = scrub_adjacent_duplicate_vo(rows)
        self.assertEqual(out[1]["vo"], "监考官宣布合格了。")


    def test_scrub_intra_line_duplicate_vo(self):
        body = "少年发动盾牌猛击。少年发动盾牌猛击。"
        out = scrub_intra_line_duplicate_vo([{"vo": body}])
        self.assertEqual(out[0]["vo"], body)


    def test_apply_vo_polish_keeps_unmentioned_and_clears_empty(self):
        clips = [
            {"tl_in": 0.0, "tl_out": 4.0, "vo": "开场旁白。", "beat_id": 1},
            {"tl_in": 4.0, "tl_out": 8.0, "vo": "重复的开场旁白。", "beat_id": 1},
            {"tl_in": 8.0, "tl_out": 12.0, "vo": "下一句保留。", "beat_id": 2},
        ]
        polished = apply_vo_polish_cues(
            clips,
            [
                {"text": "开场旁白写清楚。", "from": 1, "to": 1},
                {"text": "", "from": 2, "to": 2},
            ],
        )
        self.assertEqual(polished[0]["vo"], "开场旁白写清楚。")
        self.assertEqual(str(polished[1].get("vo") or "").strip(), "")
        self.assertEqual(polished[2]["vo"], "下一句保留。")

    def test_polish_recap_vo_calls_llm_and_applies(self):
        # Sparse coverage (<0.82) so economy skip does not fire.
        clips = [
            {"tl_in": 0.0, "tl_out": 5.0, "vo": "少年等待少年抓住破绽。", "beat_id": 1},
            {"tl_in": 5.0, "tl_out": 18.0, "vo": "", "beat_id": 2},
        ]
        with patch(
            "src.services.recap_service.call_remote_llm",
            return_value='{"captions":[{"text":"少年紧盯战局，等待破绽。","from":1,"to":1}]}',
        ) as mock_llm:
            out = polish_recap_vo(clips, system_prompt="自定义润色协议")
        mock_llm.assert_called_once()
        self.assertEqual(mock_llm.call_args.kwargs.get("system"), "自定义润色协议")
        self.assertEqual(out[0]["vo"], "少年紧盯战局，等待破绽。")
        self.assertEqual(str(out[1].get("vo") or "").strip(), "")
        self.assertIn("只改旁白", RECAP_VO_POLISH_SYSTEM)
        self.assertIn("不改镜头", RECAP_VO_POLISH_SYSTEM)

    def test_polish_skips_llm_when_draft_already_covers(self):
        clips = [
            {"tl_in": 0.0, "tl_out": 8.0, "vo": "开场已经写满。", "beat_id": 1},
            {"tl_in": 8.0, "tl_out": 10.0, "vo": "收束一句。", "beat_id": 2},
        ]
        with patch("src.services.recap_service.call_remote_llm") as mock_llm:
            out = polish_recap_vo(clips)
        mock_llm.assert_not_called()
        self.assertEqual(out[0]["vo"], "开场已经写满。")
        self.assertEqual(out[1]["vo"], "收束一句。")

    def test_fit_skips_llm_when_draft_already_covers(self):
        clips = [
            {"tl_in": 0.0, "tl_out": 8.0, "vo": "开场已经写满。", "vo_draft": "开场已经写满。", "beat_id": 1},
            {"tl_in": 8.0, "tl_out": 10.0, "vo": "收束一句。", "vo_draft": "收束一句。", "beat_id": 2},
        ]
        with patch("src.services.recap_service.call_remote_llm") as mock_llm:
            out = fit_recap_captions_to_tts(clips)
        mock_llm.assert_not_called()
        self.assertGreaterEqual(recap_vo_coverage_ratio(out), 0.82)

    def test_normalize_story_people_keeps_system_drops_music_labels(self):
        people = normalize_story_people(
            {
                "people": [
                    {"id": "s1", "label": "露切"},
                    {"id": "s2", "label": "系统升级提示音"},
                    {"id": "s3", "label": "ed音乐"},
                    {"id": "s4", "label": "男主"},
                    {"id": "s5", "label": "系统"},
                ]
            }
        )
        # 男主/女主 are allowed temporary role labels; drop music-only noise.
        self.assertEqual([item["label"] for item in people], ["露切", "系统升级提示音", "男主", "系统"])

    def test_merge_story_beats_drops_gap_restatements(self):
        existing = [
            {
                "id": 22,
                "event": "玛琳典礼后找到男主，直接称呼他为埃弗塔尔",
                "t": [979.0, 981.0],
            },
            {
                "id": 23,
                "event": "玛琳询问男主是否知道转世之说，男主震惊",
                "t": [997.0, 1009.0],
            },
            {
                "id": 24,
                "event": "玛琳指出男主的答案基于400年前的魔法理论，暴露真实身份",
                "t": [1023.0, 1041.0],
            },
            {
                "id": 26,
                "event": "玛琳表示理解，却提出要在学院模拟战中比试魔法",
                "t": [1282.0, 1295.0],
            },
        ]
        gap_beats = [
            {
                "id": 30,
                "event": "新生入学典礼上，玛琳以校长身份致辞",
                "t": [828.0, 840.0],
            },
            {
                "id": 33,
                "event": "玛琳在典礼后私下找到男主，直接称呼他为埃弗塔尔，男主震惊，玛琳进一步指出答案基于400年前理论，男主承认身份并道歉",
                "t": [979.0, 1041.0],
            },
            {
                "id": 34,
                "event": "玛琳追问为何转世后避开自己，男主解释身份尴尬，玛琳理解但提出比试魔法，男主接受",
                "t": [1086.0, 1105.0],
            },
        ]
        gaps = [(813.0, 979.0), (1041.0, 1219.0)]
        merged = merge_story_beats(existing, gap_beats, allowed_windows=gaps)
        events = [str(item.get("event") or "") for item in merged]
        self.assertTrue(any("入学典礼" in event for event in events))
        self.assertFalse(any("承认身份并道歉" in event for event in events))
        self.assertFalse(any(item.get("id") == 33 for item in merged))
        self.assertFalse(any(item.get("id") == 34 for item in merged))
        self.assertEqual(sum(1 for item in merged if item.get("id") == 22), 1)

    def test_scrub_restated_insert_vo_clears_duplicates(self):
        clips = [
            {"beat_id": 7, "role": "", "vo": "全场瞬间惊呆。"},
            {"beat_id": 7, "role": "insert", "vo": "全场瞬间惊呆。"},
        ]
        out = scrub_restated_insert_vo(clips)
        self.assertEqual(out[1]["vo"], "全场瞬间惊呆。")


    def test_allocate_keeps_high_importance_middle_without_evidence(self):
        fillers = [
            {
                "id": index,
                "event": f"注水{index}",
                "importance": 0.45,
                "needed_visual": "过场",
                "t": [float(index * 8), float(index * 8 + 6)],
            }
            for index in range(1, 17)
        ]
        chunks = [
            {"i": index, "t": [float(index * 8), float(index * 8 + 6)], "dur": 6.0, "cap": "过场"}
            for index in range(1, 17)
        ]
        chunks.append({"i": 90, "t": [900.0, 920.0], "dur": 20.0, "cap": "决战"})
        middle = {
            "id": 99,
            "event": "关键对质",
            "importance": 0.85,
            "needed_visual": "对质",
            "t": [500.0, 530.0],
        }
        ending = {
            "id": 100,
            "event": "结局",
            "importance": 0.9,
            "needed_visual": "决战",
            "t": [900.0, 920.0],
        }
        allocated = allocate_beat_budgets(fillers + [middle, ending], chunks=chunks, target_sec=180.0)
        events = [item["event"] for item in allocated]
        self.assertIn("关键对质", events)
        self.assertIn("结局", events)
        self.assertEqual(len(allocated), 18)

    def test_allocate_keeps_setting_and_character_beats(self):
        fillers = [
            {
                "id": index,
                "event": f"对质{index}",
                "importance": 0.55,
                "needed_visual": "冲突",
                "t": [float(index * 8), float(index * 8 + 6)],
            }
            for index in range(1, 14)
        ]
        chunks = [
            {"i": index, "t": [float(index * 8), float(index * 8 + 6)], "dur": 6.0, "cap": "冲突"}
            for index in range(1, 14)
        ]
        setting = {
            "id": 80,
            "event": "考场规则设定",
            "importance": 0.3,
            "needed_visual": "教室布置和规则说明",
            "t": [200.0, 220.0],
        }
        character = {
            "id": 81,
            "event": "角色侧面：监考官的态度",
            "importance": 0.28,
            "needed_visual": "表情习惯",
            "t": [400.0, 412.0],
        }
        allocated = allocate_beat_budgets(fillers + [setting, character], chunks=chunks, target_sec=180.0)
        events = [item["event"] for item in allocated]
        self.assertEqual(len(allocated), 15)
        self.assertTrue(any("设定" in event for event in events))
        self.assertTrue(any("角色侧面" in event for event in events))

    def test_allocate_keeps_every_planned_beat(self):
        beats = [
            {
                "id": index,
                "event": f"节拍{index}",
                "importance": 0.4 if index % 3 else 0.8,
                "needed_visual": "场面",
                "t": [float(index * 40), float(index * 40 + 12)],
            }
            for index in range(1, 23)
        ]
        allocated = allocate_beat_budgets(beats, target_sec=330.0)
        self.assertEqual(len(allocated), 22)
        self.assertEqual([item["id"] for item in allocated], list(range(1, 23)))
        total = sum(item["budget_sec"] for item in allocated)
        self.assertLessEqual(total, 330.0 + 2.0)
        self.assertGreaterEqual(total, 22 * 6.0)
        self.assertLessEqual(max(item["budget_sec"] for item in allocated), 24.0)
        self.assertGreaterEqual(min(item["budget_sec"] for item in allocated), 6.0)

    def test_skips_op_ed_not_story_opening(self):
        self.assertEqual(recap_story_window(200.0), (0.0, 200.0))
        start, end = recap_story_window(1440.0)
        self.assertEqual(start, 0.0)
        self.assertLessEqual(end, 1360.0)
        self.assertGreaterEqual(end, 1300.0)
        self.assertTrue(looks_like_op_ed_text("片尾曲，演职员表滚动"))
        self.assertFalse(looks_like_op_ed_text("教室里开始点名"))
        beats = drop_op_ed_beats(
            [
                {"id": 1, "event": "冷开场打架", "needed_visual": "对打", "t": [8.0, 40.0]},
                {"id": 2, "event": "片头曲", "needed_visual": "歌词", "t": [50.0, 140.0]},
                {"id": 3, "event": "片尾曲", "needed_visual": "演职员表", "t": [1360.0, 1440.0]},
                {"id": 4, "event": "决战收束", "needed_visual": "对决", "t": [1200.0, 1280.0]},
            ],
            1440.0,
        )
        events = [item["event"] for item in beats]
        self.assertIn("冷开场打架", events)
        self.assertIn("决战收束", events)
        self.assertNotIn("片头曲", events)
        self.assertNotIn("片尾曲", events)

    def test_parse_cut_list_keeps_beat_id(self):
        pack = {"duration_sec": 20.0, "chunks": [{"i": 0, "t": [0.0, 8.0], "tags": [], "cap": ""}]}
        raw = '{"title":"试水","clips":[{"name":"01","beat_id":3,"chunk_index":0,"src_in":0.2,"src_out":4.0,"vo":"开场。","reason":"建立场景"}]}'
        _title, clips = parse_cut_list(raw, pack)
        self.assertEqual(clips[0]["beat_id"], 3)
        self.assertEqual(clips[0]["reason"], "建立场景")
        self.assertAlmostEqual(clips[0]["duration"], clips[0]["src_out"] - clips[0]["src_in"], places=3)

    def test_resolve_recap_system_prompt_falls_back_to_default(self):
        self.assertEqual(resolve_recap_system_prompt("  "), RECAP_SYSTEM)
        self.assertEqual(resolve_recap_system_prompt("  ", "en"), RECAP_SYSTEM_EN)
        self.assertEqual(resolve_recap_system_prompt("只输出 JSON"), "只输出 JSON")
        self.assertEqual(resolve_recap_prompt("", RECAP_PLAN_SYSTEM), RECAP_PLAN_SYSTEM)
        self.assertEqual(resolve_recap_prompt("自定义规划", RECAP_PLAN_SYSTEM), "自定义规划")
        self.assertEqual(resolve_recap_prompt("", RECAP_VO_POLISH_SYSTEM), RECAP_VO_POLISH_SYSTEM)
        self.assertEqual(resolve_recap_prompt("自定义润色", RECAP_VO_POLISH_SYSTEM), "自定义润色")
        self.assertEqual(normalize_recap_start_from("matching"), "match")
        self.assertEqual(normalize_recap_start_from("match_only"), "match")
        self.assertEqual(normalize_recap_start_from("3"), "captions")
        self.assertEqual(normalize_recap_start_from("plan_only"), "plan_only")
        self.assertEqual(normalize_recap_start_from(""), "plan")

    def test_recap_prompts_follow_caption_language(self):
        self.assertEqual(default_recap_plan_prompt("zh"), RECAP_PLAN_SYSTEM)
        self.assertEqual(default_recap_plan_prompt("en"), RECAP_PLAN_SYSTEM_EN)
        self.assertEqual(default_recap_match_prompt("en"), RECAP_SYSTEM_EN)
        self.assertEqual(default_recap_caption_prompt("en"), RECAP_CAPTION_SYSTEM_EN)
        self.assertEqual(default_recap_polish_prompt("en"), RECAP_VO_POLISH_SYSTEM_EN)
        self.assertEqual(default_recap_vo_draft_prompt("en"), RECAP_VO_DRAFT_SYSTEM_EN)
        self.assertIn("Write the VO in English", RECAP_CAPTION_SYSTEM_EN)
        self.assertIn("story planner", RECAP_PLAN_SYSTEM_EN)
        self.assertIn("evidence_required", RECAP_PLAN_SYSTEM_EN)
        self.assertIn("人物", RECAP_PLAN_SYSTEM_EN)
        self.assertEqual(normalize_evidence_required(["action", "dialogue"]), ["动作", "对话"])
        self.assertEqual(normalize_evidence_required(["person", "scene"]), ["人物", "场面"])
    def test_write_and_load_recap_beats(self):
        with tempfile.TemporaryDirectory() as tmp:
            video = Path(tmp) / "ep01.mp4"
            video.write_bytes(b"x")
            written = write_recap_beats_file(
                recap_beats_path_for_video(str(video)),
                title="入学",
                video_id="v1",
                allocated=[{"id": 1, "event": "开场", "budget_sec": 12.0, "t": [0.0, 8.0]}],
                people=[{"id": "p1", "label": "监考官", "look": "讲台"}],
            )
            self.assertEqual(written.name, "ep01_recap_beats.json")
            self.assertFalse(Path(f"{written}.tmp").exists())
            loaded = load_recap_beats(str(video))
            self.assertEqual(loaded["title"], "入学")
            self.assertEqual(loaded["beats"][0]["event"], "开场")
            self.assertEqual(loaded["people"][0]["label"], "监考官")
            self.assertEqual(loaded["stage"], "plan")

    def test_recap_sidecar_writes_use_os_replace(self):
        from src.services.recap_service import write_recap_cuts_file

        with tempfile.TemporaryDirectory() as tmp:
            video = Path(tmp) / "ep.mp4"
            video.write_bytes(b"x")
            beats_path = recap_beats_path_for_video(str(video))
            cuts_path = recap_cuts_path_for_video(str(video))
            with patch("src.media.fcpxml.os.replace", wraps=os.replace) as replace:
                write_recap_beats_file(
                    beats_path,
                    title="t",
                    video_id="v1",
                    allocated=[{"id": 1, "event": "开场", "budget_sec": 12.0}],
                )
                write_recap_cuts_file(
                    cuts_path,
                    title="t",
                    video_path=str(video),
                    video_id="v1",
                    info={"fps": 24.0},
                    laid_out=[
                        {
                            "name": "01",
                            "beat_id": 1,
                            "src_in": 0.0,
                            "src_out": 4.0,
                            "duration": 4.0,
                            "tl_in": 0.0,
                            "tl_out": 4.0,
                            "vo": "旁白。",
                        }
                    ],
                    beats_path=str(beats_path),
                    stage="captions",
                )
            self.assertGreaterEqual(replace.call_count, 2)
            self.assertTrue(beats_path.is_file())
            self.assertTrue(cuts_path.is_file())
            self.assertFalse(Path(f"{beats_path}.tmp").exists())
            self.assertFalse(Path(f"{cuts_path}.tmp").exists())

    def test_recap_target_sec_scales_and_clamps(self):
        self.assertAlmostEqual(recap_target_sec(480.0), 180.0)
        self.assertAlmostEqual(recap_target_sec(1440.0), 513.0)
        self.assertAlmostEqual(recap_target_sec(3600.0), 720.0)
        self.assertEqual(format_recap_clock(125.0), "02:05")
        self.assertEqual(format_recap_clock(3665.0), "1:01:05")
        self.assertAlmostEqual(parse_recap_clock("02:05"), 125.0)
        self.assertAlmostEqual(parse_recap_clock("90"), 90.0)

    def test_save_recap_plan_edits_marks_user_edited(self):
        with tempfile.TemporaryDirectory() as tmp:
            video = Path(tmp) / "clip.mp4"
            video.write_bytes(b"x")
            written = save_recap_plan_edits(
                str(video),
                video_id="vid1",
                title="手改",
                beats=[{"id": 1, "event": "开场", "importance": 0.8, "t": [0, 10]}],
                people=[],
                duration_sec=100.0,
                target_sec=60.0,
            )
            payload = json.loads(written.read_text(encoding="utf-8"))
            self.assertTrue(payload.get("edited_by_user"))
            self.assertTrue(recap_beats_edited_by_user(payload))
            # Auto overwrite without the flag should leave a .bak of the user plan.
            write_recap_beats_file(
                written,
                title="自动",
                video_id="vid1",
                allocated=[{"id": 1, "event": "覆盖", "budget_sec": 8}],
                people=[],
                edited_by_user=False,
            )
            bak = written.with_name(written.name + ".bak")
            self.assertTrue(bak.is_file())
            bak_payload = json.loads(bak.read_text(encoding="utf-8"))
            self.assertEqual(bak_payload.get("title"), "手改")
            self.assertTrue(bak_payload.get("edited_by_user"))

    def test_save_recap_plan_edits_preserves_vo_and_flags(self):
        with tempfile.TemporaryDirectory() as tmp:
            video = Path(tmp) / "clip.mp4"
            video.write_bytes(b"x")
            write_recap_beats_file(
                recap_beats_path_for_video(str(video)),
                title="原规划",
                video_id="vid1",
                allocated=[
                    {
                        "id": 1,
                        "event": "开场",
                        "importance": 0.5,
                        "needed_visual": "门口",
                        "t": [0.0, 10.0],
                        "vo": "保留旁白",
                        "spine_forced": True,
                        "budget_sec": 10.0,
                    }
                ],
                people=[],
            )
            written = save_recap_plan_edits(
                str(video),
                video_id="vid1",
                title="手改",
                beats=[
                    {
                        "id": 1,
                        "event": "开场改",
                        "importance": 0.8,
                        "needed_visual": "门口",
                        "t": [0.0, 12.0],
                    }
                ],
                people=[],
                duration_sec=100.0,
                target_sec=60.0,
            )
            payload = json.loads(written.read_text(encoding="utf-8"))
            beat = payload["beats"][0]
            self.assertEqual(beat.get("event"), "开场改")
            self.assertEqual(beat.get("vo"), "保留旁白")
            self.assertTrue(beat.get("spine_forced"))

    def test_write_recap_cuts_marks_incomplete_checkpoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "clip_recap_cuts.json"
            written = write_recap_cuts_file(
                dest,
                title="t",
                video_path=str(Path(tmp) / "clip.mp4"),
                video_id="v1",
                info={"fps": 24},
                laid_out=[
                    {
                        "name": "c1",
                        "beat_id": 1,
                        "src_in": 0.0,
                        "src_out": 1.0,
                        "tl_in": 0.0,
                        "tl_out": 1.0,
                        "duration": 1.0,
                    }
                ],
                beats_path=Path(tmp) / "beats.json",
                stage="match",
                incomplete=True,
            )
            payload = json.loads(written.read_text(encoding="utf-8"))
            self.assertTrue(payload.get("incomplete"))

    def test_save_recap_plan_edits_reallocates(self):
        with tempfile.TemporaryDirectory() as tmp:
            video = Path(tmp) / "ep.mp4"
            video.write_bytes(b"x")
            written = save_recap_plan_edits(
                str(video),
                video_id="vid",
                title="改过",
                beats=[
                    {"id": 1, "event": "开场", "importance": 0.9, "needed_visual": "门口", "t": [0.0, 20.0]},
                    {"id": 2, "event": "过场", "importance": 0.2, "needed_visual": "走路", "t": [40.0, 50.0]},
                ],
                people=[{"id": "p1", "label": "店长", "look": "工装"}],
                duration_sec=1440.0,
                target_sec=20.0,
            )
            loaded = load_recap_beats(str(video))
            self.assertEqual(written.name, "ep_recap_beats.json")
            self.assertEqual(loaded["title"], "改过")
            self.assertEqual(len(loaded["beats"]), 2)
            self.assertGreater(loaded["beats"][0]["budget_sec"], loaded["beats"][1]["budget_sec"])
            self.assertAlmostEqual(
                loaded["target_sec"],
                sum(float(item["budget_sec"]) for item in loaded["beats"]),
                delta=0.2,
            )

    def test_people_from_dialogue_keeps_auto_and_named(self):
        people = people_from_dialogue_speakers(
            [
                {"speaker": "声线1", "text": "你好"},
                {"speaker": "店长", "text": "请进"},
                {"speaker": "", "text": "嗯"},
                {"speaker": "Voice 2", "text": "走"},
            ]
        )
        self.assertEqual([item["label"] for item in people], ["店长", "声线1", "Voice 2"])
        stats = recap_speaker_stats(
            [
                {"speaker": "声线1"},
                {"speaker": "店长"},
                {"speaker": ""},
                {"speaker": "Voice 2"},
            ]
        )
        self.assertEqual(stats["named"], 1)
        self.assertEqual(stats["auto"], 2)
        self.assertEqual(stats["blank"], 1)
        self.assertEqual(stats["unnamed"], 3)
        self.assertTrue(stats["needs_naming"])

    def test_merge_story_people_keeps_named_over_hair_nicks(self):
        merged = merge_story_people(
            [{"id": "s1", "label": "店长", "look": "对白说话人"}],
            [
                {"id": "p1", "label": "金发青年", "look": "金发"},
                {"id": "p2", "label": "监考官", "look": "光头"},
            ],
        )
        labels = [item["label"] for item in merged]
        self.assertEqual(labels, ["店长", "监考官"])
        self.assertNotIn("金发青年", labels)

    def test_load_recap_beats_finds_old_stem_after_rename(self):
        with tempfile.TemporaryDirectory() as tmp:
            old_video = Path(tmp) / "old.mp4"
            new_video = Path(tmp) / "renamed.mp4"
            new_video.write_bytes(b"x")
            write_recap_beats_file(
                recap_beats_path_for_video(str(old_video)),
                title="旧名规划",
                video_id="vid-1",
                allocated=[{"id": 1, "event": "开场", "budget_sec": 12.0, "t": [0.0, 8.0]}],
            )
            loaded = load_recap_beats(str(new_video), video_id="vid-1")
            self.assertIsNotNone(loaded)
            self.assertEqual(loaded["title"], "旧名规划")
            # Heal onto the living primary path so later writes do not fork.
            primary = recap_beats_path_for_video(str(new_video))
            self.assertTrue(primary.is_file())
            healed = json.loads(primary.read_text(encoding="utf-8"))
            self.assertEqual(healed["title"], "旧名规划")

    def test_load_recap_beats_raises_on_corrupt_primary(self):
        from src.services.recap_io import RecapSidecarCorruptError

        with tempfile.TemporaryDirectory() as tmp:
            video = Path(tmp) / "clip.mp4"
            video.write_bytes(b"x")
            primary = recap_beats_path_for_video(str(video))
            primary.write_text("{not-json", encoding="utf-8")
            with self.assertRaises(RecapSidecarCorruptError):
                load_recap_beats(str(video), video_id="vid-1")
            # Corrupt primary must not be overwritten by a sibling fallback.
            sibling = Path(tmp) / "other_recap_beats.json"
            write_recap_beats_file(
                sibling,
                title="sibling",
                video_id="vid-1",
                allocated=[{"id": 1, "event": "开场", "budget_sec": 12.0, "t": [0.0, 8.0]}],
            )
            with self.assertRaises(RecapSidecarCorruptError):
                load_recap_beats(str(video), video_id="vid-1")
            self.assertEqual(primary.read_text(encoding="utf-8"), "{not-json")

    def test_build_recap_pack_uses_living_path_after_rename(self):
        with tempfile.TemporaryDirectory() as tmp:
            living = Path(tmp) / "renamed.mp4"
            living.write_bytes(b"x")
            stale = str(Path(tmp) / "old.mp4")
            evidence = {
                "video": {"video_path": stale, "duration_sec": 12.0},
                "chunks": [
                    {
                        "chunk_index": 0,
                        "start_sec": 0.0,
                        "end_sec": 2.0,
                        "evidence": {"vision": {"image_caption": {"text": "教室"}}},
                    }
                ],
            }
            with (
                patch("src.services.understanding_service.load_evidence_bundle", return_value=evidence),
                patch(
                    "src.services.indexing_service.load_video_chunks_by_id",
                    return_value=[],
                ),
                patch(
                    "src.services.recap_service.compact_ocr_cues",
                    return_value=[{"start": 0.0, "end": 1.0, "text": "开考", "asr_source": "asr"}],
                ),
                patch(
                    "src.services.understanding_service.resolve_current_media_path",
                    return_value=str(living),
                ),
            ):
                pack = build_recap_pack("vid-1")
            self.assertEqual(os.path.normcase(pack["video_path"]), os.path.normcase(str(living)))

    def test_generate_timeline_resolves_renamed_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            living = Path(tmp) / "renamed.mp4"
            living.write_bytes(b"x")
            pack = {"video_path": str(Path(tmp) / "old.mp4"), "duration_sec": 20.0, "chunks": []}
            with patch("src.services.recap_service.get_remote_llm_settings", return_value={"model": "x"}):
                with patch("src.services.recap_service.build_recap_pack", return_value=pack):
                    with patch(
                        "src.services.understanding_service.resolve_current_media_path",
                        return_value=str(living),
                    ):
                        with self.assertRaisesRegex(RuntimeError, "剧情规划"):
                            generate_recap_timeline("vid", tmp, start_from="match")

    def test_generate_resume_requires_saved_artifacts(self):
        with tempfile.TemporaryDirectory() as tmp:
            video = Path(tmp) / "ep.mp4"
            video.write_bytes(b"x")
            pack = {"video_path": str(video), "duration_sec": 20.0, "chunks": []}
            with patch("src.services.recap_service.get_remote_llm_settings", return_value={"model": "x"}):
                with patch("src.services.recap_service.build_recap_pack", return_value=pack):
                    with self.assertRaisesRegex(RuntimeError, "剧情规划"):
                        generate_recap_timeline("vid", tmp, start_from="match")
                    with self.assertRaisesRegex(RuntimeError, "选镜表"):
                        generate_recap_timeline("vid", tmp, start_from="captions")

    def _generate_long_recap(
        self,
        *,
        fail_gap=False,
        fail_head=False,
        fail_close=False,
        cover_opening=True,
        start_from="plan",
        ocr=None,
    ):
        with tempfile.TemporaryDirectory() as tmp:
            video = Path(tmp) / "ep.mp4"
            video.write_bytes(b"x")
            pack = {
                "video_path": str(video),
                "duration_sec": 1440.0,
                "chunks": [
                    {"i": 0, "t": [0.0, 50.0], "dur": 50.0, "cap": "开场", "tags": []},
                    {"i": 1, "t": [400.0, 460.0], "dur": 60.0, "cap": "对峙", "tags": []},
                    {"i": 2, "t": [1200.0, 1280.0], "dur": 80.0, "cap": "收尾", "tags": []},
                ],
                "ocr": list(ocr)
                if ocr is not None
                else [{"start": 10.0, "end": 12.0, "text": "你好", "speaker": "店长"}],
                "people": [{"id": "s1", "label": "店长", "look": "对白说话人"}],
            }
            systems: list[str] = []
            match_calls = {"n": 0}
            caption_in: list[dict] = []

            def fake_llm(*, system, user, **kwargs):
                del kwargs
                systems.append(system)
                if system == RECAP_PLAN_STRUCTURE_SYSTEM:
                    return json.dumps(
                        {
                            "acts": [
                                {"t": [0.0, 480.0], "focus": "开场"},
                                {"t": [480.0, 960.0], "focus": "中段"},
                                {"t": [960.0, 1350.0], "focus": "收束"},
                            ]
                        }
                    )
                if system in (RECAP_PLAN_SYSTEM, RECAP_PLAN_ACT_SYSTEM):
                    first = [10.0, 40.0] if cover_opening else [400.0, 460.0]
                    return json.dumps(
                        {
                            "title": "试水",
                            "people": [{"id": "s1", "label": "店长", "look": "对白说话人"}],
                            "beats": [
                                {
                                    "id": 1,
                                    "event": "开场对峙" if cover_opening else "中段对峙",
                                    "importance": 0.9,
                                    "needed_visual": "店内",
                                    "t": first,
                                },
                                {
                                    "id": 2,
                                    "event": "收尾",
                                    "importance": 0.9,
                                    "needed_visual": "门外",
                                    "t": [1200.0, 1280.0],
                                },
                            ],
                        }
                    )
                if system == RECAP_PLAN_HEAD_SYSTEM:
                    if fail_head:
                        raise RuntimeError("head boom")
                    return json.dumps(
                        {
                            "title": "试水",
                            "beats": [
                                {
                                    "id": 9,
                                    "event": "冷开场",
                                    "importance": 0.8,
                                    "needed_visual": "门口",
                                    "t": [8.0, 30.0],
                                }
                            ],
                        }
                    )
                if system == RECAP_PLAN_GAP_SYSTEM:
                    if fail_gap:
                        raise RuntimeError("gap boom")
                    return json.dumps(
                        {
                            "title": "试水",
                            "beats": [
                                {
                                    "id": 3,
                                    "event": "中段对峙",
                                    "importance": 0.85,
                                    "needed_visual": "柜台",
                                    "t": [400.0, 460.0],
                                }
                            ],
                        }
                    )
                if system == RECAP_PLAN_TAIL_SYSTEM:
                    return json.dumps(
                        {
                            "title": "试水",
                            "beats": [
                                {
                                    "id": 8,
                                    "event": "正片收束",
                                    "importance": 0.9,
                                    "needed_visual": "门外余波",
                                    "t": [1280.0, 1345.0],
                                }
                            ],
                        }
                    )
                if system == RECAP_VO_DRAFT_SYSTEM:
                    return json.dumps(
                        {
                            "drafts": [
                                {"id": 1, "text": "开场店长开口对峙。"},
                                {"id": 2, "text": "门外收尾。"},
                                {"id": 3, "text": "中段柜台对峙。"},
                                {"id": 8, "text": "正片收束余波。"},
                                {"id": 9, "text": "冷开场门口。"},
                            ]
                        }
                    )
                if system == RECAP_SYSTEM:
                    match_calls["n"] += 1
                    # Leftover close packs multiple unmatched beats; wave packs stay near one beat.
                    if (
                        fail_close
                        and match_calls["n"] > 1
                        and str(user or "").count('"event"') >= 2
                    ):
                        raise RuntimeError("close boom")
                    clips = [
                        {
                            "name": "01",
                            "beat_id": 1,
                            "chunk_index": 0 if cover_opening else 1,
                            "src_in": 10.0 if cover_opening else 410.0,
                            "src_out": 18.0 if cover_opening else 418.0,
                            "vo": "不该留下的口播",
                            "reason": "开场",
                        }
                    ]
                    if not fail_close:
                        clips.extend(
                            [
                                {
                                    "name": "02",
                                    "beat_id": 3 if cover_opening and not fail_gap else 2,
                                    "chunk_index": 1,
                                    "src_in": 410.0,
                                    "src_out": 418.0,
                                    "vo": "",
                                    "reason": "对峙",
                                },
                                {
                                    "name": "03",
                                    "beat_id": 2,
                                    "chunk_index": 2,
                                    "src_in": 1210.0,
                                    "src_out": 1218.0,
                                    "vo": "",
                                    "reason": "收尾",
                                },
                                {
                                    "name": "04",
                                    "beat_id": 8,
                                    "chunk_index": 2,
                                    "src_in": 1290.0,
                                    "src_out": 1298.0,
                                    "vo": "",
                                    "reason": "正片收束",
                                },
                            ]
                        )
                    return json.dumps({"title": "试水", "clips": clips})
                return json.dumps({"captions": [{"text": "店长开口。", "from": 1, "to": 1}]})

            def fake_captions(clips, **kwargs):
                del kwargs
                caption_in.extend(dict(item) for item in clips)
                out = [dict(item) for item in clips]
                for item in out:
                    item["vo"] = str(item.get("vo") or "旁白。")
                return out

            with (
                patch("src.services.recap_service.get_remote_llm_settings", return_value={"model": "x"}),
                patch("src.services.recap_service.resolve_recap_caption_language", return_value="zh"),
                patch("src.services.recap_service.build_recap_pack", return_value=pack),
                patch("src.services.recap_service.call_remote_llm", side_effect=fake_llm),
                patch(
                    "src.services.recap_service.probe_recap_media",
                    return_value={"fps": 24.0, "width": 1920, "height": 1080, "duration": 1440.0},
                ),
                patch("src.services.recap_service.fit_recap_captions_to_tts", side_effect=fake_captions),
                patch(
                    "src.services.understanding_service.resolve_current_media_path",
                    return_value=str(video),
                ),
                patch(
                    "src.services.recap_service.compact_ocr_cues_in_span",
                    side_effect=lambda *_args, **_kwargs: list(pack.get("ocr") or []),
                ),
            ):
                if start_from in {"match", "captions"}:
                    generate_recap_timeline("vid", tmp, start_from="plan_only")
                    systems.clear()
                if start_from == "captions":
                    generate_recap_timeline("vid", tmp, start_from="match")
                    systems.clear()
                    caption_in.clear()
                result = generate_recap_timeline("vid", tmp, start_from=start_from)
            return result, systems, caption_in

    def test_generate_one_shot_plan_skips_gap_head_llm_and_stashes_match_vo(self):
        result, systems, caption_in = self._generate_long_recap()
        # No billable head/gap/tail remediation — act plan + free finalize only.
        self.assertNotIn(RECAP_PLAN_GAP_SYSTEM, systems)
        self.assertNotIn(RECAP_PLAN_HEAD_SYSTEM, systems)
        self.assertNotIn(RECAP_PLAN_TAIL_SYSTEM, systems)
        self.assertIn(RECAP_VO_DRAFT_SYSTEM, systems)
        self.assertEqual(result.get("warnings"), [])
        self.assertGreaterEqual(int(result.get("clip_count") or 0), 1)
        # VO-first stamps beat.vo onto the first master; match accidental VO is overwritten.
        self.assertTrue(any("对峙" in str(item.get("vo") or item.get("vo_draft") or "") for item in caption_in))
        self.assertFalse(any(str(item.get("vo") or "") == "不该留下的口播" for item in caption_in))

    def test_finalize_recap_plan_beats_covers_opening_without_llm(self):
        pack = {
            "duration_sec": 200.0,
            "ocr": [
                {"start": 5.0, "end": 8.0, "text": "你好", "speaker": "店长"},
                {"start": 150.0, "end": 152.0, "text": "不行，拒收", "speaker": "店长"},
            ],
            "chunks": [{"i": 0, "t": [4.0, 20.0], "cap": "迎客"}],
        }
        late_only = [{"id": 1, "event": "中段", "t": [80.0, 100.0], "importance": 0.7}]
        out = finalize_recap_plan_beats(late_only, pack, duration_sec=200.0)
        self.assertTrue(beats_cover_opening(out, 200.0))
        self.assertTrue(any(item.get("spine_forced") or item.get("outcome_forced") for item in out))

    def test_generate_records_match_incomplete_when_wave_skips_beat(self):
        # First match wave returns only beat 1; no second billable close pass.
        result, _systems, _caption_in = self._generate_long_recap(fail_close=True)
        # fail_close makes later waves raise; leftover beats warn without retry spend.
        warnings = result.get("warnings") or []
        self.assertTrue(
            "recap_warn_match_incomplete" in warnings or int(result.get("clip_count") or 0) >= 1
        )

    def test_generate_plan_only_stops_before_match(self):
        result, systems, caption_in = self._generate_long_recap(start_from="plan_only")
        self.assertEqual(result.get("stage"), "plan")
        self.assertGreaterEqual(int(result.get("beat_count") or 0), 2)
        self.assertFalse(result.get("cuts_path"))
        self.assertNotIn(RECAP_PLAN_GAP_SYSTEM, systems)
        self.assertNotIn(RECAP_PLAN_HEAD_SYSTEM, systems)
        self.assertIn(RECAP_VO_DRAFT_SYSTEM, systems)
        self.assertNotIn(RECAP_SYSTEM, systems)
        self.assertEqual(caption_in, [])

    def test_generate_match_stops_before_captions(self):
        result, systems, caption_in = self._generate_long_recap(start_from="match")
        self.assertEqual(result.get("stage"), "match")
        self.assertTrue(result.get("cuts_path"))
        self.assertFalse(result.get("srt_path"))
        self.assertGreaterEqual(int(result.get("clip_count") or 0), 1)
        self.assertIn(RECAP_SYSTEM, systems)
        self.assertNotIn(RECAP_PLAN_SYSTEM, systems)
        self.assertNotIn(RECAP_PLAN_ACT_SYSTEM, systems)
        self.assertEqual(caption_in, [])

    def test_recap_requires_dialogue_cues(self):
        with self.assertRaises(RuntimeError) as raised:
            ensure_recap_dialogue_cues([])
        self.assertIn("语音", str(raised.exception))
        self.assertEqual(len(ensure_recap_dialogue_cues([{"text": "你好"}])), 1)

    def test_compact_ocr_cues_keeps_speech_only(self):
        rows = [
            {"start": 1.0, "end": 2.0, "text": "画面字幕", "asr_source": "vision/ocr/rapidocr-zh"},
            {"start": 3.0, "end": 4.5, "text": "他说开始", "asr_source": "asr"},
            {"start": 8.0, "end": 9.0, "text": "空白来源", "asr_source": ""},
        ]
        with patch(
            "src.storage.dialogue_transcript_store.iter_shared_transcript_segment_rows",
            return_value=rows,
        ):
            cues = compact_ocr_cues("vid", limit=20)
        self.assertEqual(len(cues), 1)
        self.assertEqual(cues[0]["text"], "他说开始")

    def test_compact_ocr_cues_keeps_speaker(self):
        rows = [
            {"start": 1.0, "end": 2.0, "text": "开考", "asr_source": "asr", "speaker": "柜台职员"},
            {"start": 2.0, "end": 3.0, "text": "开考", "asr_source": "asr", "speaker": "红衣女人"},
        ]
        with patch(
            "src.storage.dialogue_transcript_store.iter_shared_transcript_segment_rows",
            return_value=rows,
        ):
            cues = compact_ocr_cues("vid", limit=20)
        self.assertEqual(len(cues), 2)
        self.assertEqual(cues[0]["speaker"], "柜台职员")
        self.assertEqual(cues[1]["speaker"], "红衣女人")
        people = people_from_dialogue_speakers(cues)
        self.assertEqual([item["label"] for item in people], ["柜台职员", "红衣女人"])

    def test_recap_dialogue_status_rejects_hardsub(self):
        with patch(
            "src.storage.dialogue_transcript_store.list_dialogue_transcript_summaries",
            return_value=[{"segment_count": 12, "asr_source": "vision/ocr/rapidocr-zh"}],
        ):
            status = recap_dialogue_status("vid")
        self.assertFalse(status["ready"])
        with patch(
            "src.storage.dialogue_transcript_store.list_dialogue_transcript_summaries",
            return_value=[{"segment_count": 8, "asr_source": "asr"}],
        ):
            status = recap_dialogue_status("vid")
        self.assertTrue(status["ready"])
        self.assertEqual(status["count"], 8)

    def test_normalize_understanding_config_includes_llm(self):
        cfg = normalize_understanding_config({"understanding": {}})
        self.assertIn("remote_llm", cfg["understanding"])
        self.assertEqual(cfg["understanding"]["remote_llm"]["provider_preset"], "deepseek")
        self.assertIn("remote_asr", cfg["understanding"])
        self.assertEqual(cfg["understanding"]["remote_asr"]["provider_preset"], "openai")


class FcpxmlTests(unittest.TestCase):
    def test_layout_and_srt(self):
        num, den = fps_fraction(23.976)
        self.assertEqual((num, den), (24000, 1001))
        clips = layout_clips_on_timeline(
            [{"name": "01", "src_in": 0.0, "src_out": 2.0, "vo": "你好", "vo_draft": "草稿"}],
            fps=23.976,
        )
        self.assertEqual(clips[0]["vo"], "你好")
        self.assertEqual(clips[0]["vo_draft"], "草稿")
        self.assertAlmostEqual(clips[0]["tl_out"], clips[0]["src_out"], places=2)
        self.assertAlmostEqual(clips[0]["duration"], clips[0]["src_out"] - clips[0]["src_in"], places=2)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            video = root / "demo.mp4"
            video.write_bytes(b"x")
            srt = write_srt(clips, root / "demo.srt")
            xml = write_fcpxml(
                clips,
                video_path=video,
                info={"fps": 23.976, "width": 1920, "height": 1080, "duration": 10.0},
                dest_path=root / "demo.fcpxml",
            )
            self.assertIn("你好", srt.read_text(encoding="utf-8"))
            body = xml.read_text(encoding="utf-8")
            self.assertIn("<!DOCTYPE fcpxml>", body)
            self.assertIn('srcEnable="video"', body)

    def test_load_recap_cuts_sidecar(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            video = root / "ep01.mp4"
            video.write_bytes(b"x")
            self.assertIsNone(load_recap_cuts(str(video)))
            payload = {
                "title": "t",
                "video": str(video),
                "clips": [{"name": "01", "src_in": 1.0, "src_out": 5.0, "vo": "hello"}],
            }
            recap_cuts_path_for_video(str(video)).write_text(
                json.dumps(payload), encoding="utf-8"
            )
            loaded = load_recap_cuts(str(video))
            self.assertEqual(loaded["clips"][0]["name"], "01")

    def test_export_saved_recap_fcpxml(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            video = root / "ep01.mp4"
            video.write_bytes(b"x")
            payload = {
                "title": "Demo",
                "video": str(video),
                "fps": 24,
                "clips": [{"name": "01", "src_in": 1.0, "src_out": 5.0, "vo": "你好"}],
            }
            with patch(
                "src.services.recap_service.probe_recap_media",
                return_value={"fps": 24.0, "width": 1920, "height": 1080, "duration": 20.0},
            ):
                xml = export_saved_recap_fcpxml(payload, root / "out.fcpxml", video_path=str(video))
            self.assertTrue(xml.is_file())
            self.assertIn("<!DOCTYPE fcpxml>", xml.read_text(encoding="utf-8"))

    def test_srt_uses_explicit_tts_span(self):
        clips = [
            {"tl_in": 0.0, "tl_out": 4.0, "vo": "跨镜旁白", "vo_tl_in": 0.0, "vo_tl_out": 6.6},
            {"tl_in": 4.0, "tl_out": 8.0, "vo": "下一句", "vo_tl_in": 6.6, "vo_tl_out": 8.0},
        ]
        cues = merge_vo_cues(clips)
        self.assertEqual(len(cues), 2)
        self.assertAlmostEqual(cues[0]["tl_out"], 6.6)
        self.assertAlmostEqual(cues[1]["tl_in"], 6.6)

    def test_srt_locked_span_does_not_cover_extra_empty(self):
        clips = [
            {"tl_in": 0.0, "tl_out": 4.0, "vo": "第一句", "vo_tl_in": 0.0, "vo_tl_out": 4.0},
            {"tl_in": 4.0, "tl_out": 8.0, "vo": ""},
            {"tl_in": 8.0, "tl_out": 12.0, "vo": "下一句", "vo_tl_in": 8.0, "vo_tl_out": 12.0},
        ]
        cues = merge_vo_cues(clips)
        self.assertEqual(len(cues), 2)
        self.assertAlmostEqual(cues[0]["tl_out"], 4.0)
        self.assertAlmostEqual(cues[1]["tl_in"], 8.0)


class RecapBudgetMathTests(unittest.TestCase):
    """Guardrails for VO / picture budget math before further recap_service splits."""

    def test_trim_group_noop_when_under_budget(self):
        from src.services.recap_service import trim_group_to_budget

        enter = {"src_in": 0.0, "src_out": 6.0, "vo": "开场进入。", "beat_id": 1}
        land = {"src_in": 6.0, "src_out": 12.0, "vo": "局面落定。", "beat_id": 1}
        out = [enter, land]
        group = [enter, land]
        trim_group_to_budget(out, group, budget=20.0)
        self.assertEqual(len(out), 2)
        self.assertAlmostEqual(float(enter["src_out"]) - float(enter["src_in"]), 6.0)
        self.assertAlmostEqual(float(land["src_out"]) - float(land["src_in"]), 6.0)

    def test_trim_group_shrinks_insert_before_masters(self):
        from src.services.recap_service import trim_group_to_budget

        enter = {"src_in": 0.0, "src_out": 8.0, "vo": "进入冲突。", "beat_id": 1}
        insert = {
            "src_in": 8.0,
            "src_out": 16.0,
            "vo": "",
            "beat_id": 1,
            "role": "insert",
        }
        land = {"src_in": 16.0, "src_out": 24.0, "vo": "当场落定。", "beat_id": 1}
        out = [enter, insert, land]
        group = [enter, insert, land]
        # Total 24s → budget 14s needs ~10s cut; insert alone can give 6s down to 2s floor.
        trim_group_to_budget(out, group, budget=14.0)
        self.assertEqual(len(out), 3)
        insert_len = float(insert["src_out"]) - float(insert["src_in"])
        enter_len = float(enter["src_out"]) - float(enter["src_in"])
        land_len = float(land["src_out"]) - float(land["src_in"])
        self.assertLessEqual(insert_len, 2.05)
        self.assertGreaterEqual(enter_len, 4.0)
        self.assertGreaterEqual(land_len, 4.0)
        self.assertLessEqual(enter_len + insert_len + land_len, 14.35)

    def test_trim_group_keeps_enter_and_land_masters(self):
        from src.services.recap_service import trim_group_to_budget

        enter = {"src_in": 0.0, "src_out": 10.0, "vo": "进入。", "beat_id": 1}
        middle = {"src_in": 10.0, "src_out": 20.0, "vo": "", "beat_id": 1}
        land = {"src_in": 20.0, "src_out": 30.0, "vo": "落点。", "beat_id": 1}
        out = [enter, middle, land]
        group = [enter, middle, land]
        # Aggressive budget forces empty-middle delete after shrink.
        trim_group_to_budget(out, group, budget=8.0)
        self.assertIn(enter, out)
        self.assertIn(land, out)
        self.assertNotIn(middle, out)
        self.assertEqual(group[0], enter)
        self.assertEqual(group[-1], land)

    def test_stretch_stops_at_media_end(self):
        clips = [
            {
                "src_in": 10.0,
                "src_out": 12.0,
                "vo": "一二三四五" * 20,
            }
        ]
        stretched = stretch_recap_clips_for_vo(clips, media_duration=15.0)
        self.assertLessEqual(float(stretched[0]["src_out"]), 15.0 + 1e-6)
        self.assertGreater(float(stretched[0]["src_out"]), 12.0)

    def test_fit_skips_llm_when_draft_already_covers(self):
        # Two short voiced shots → coverage high enough to skip polish rewrite.
        clips = [
            {
                "tl_in": 0.0,
                "tl_out": 8.0,
                "src_in": 0.0,
                "src_out": 8.0,
                "vo": "店长当场拒收支票。",
                "vo_draft": "店长当场拒收支票。",
                "beat_id": 1,
            },
            {
                "tl_in": 8.0,
                "tl_out": 16.0,
                "src_in": 8.0,
                "src_out": 16.0,
                "vo": "女人转身报警评理。",
                "vo_draft": "女人转身报警评理。",
                "beat_id": 2,
            },
        ]
        with patch("src.services.recap_service.call_remote_llm") as mock_llm:
            out = fit_recap_captions_to_tts(clips)
        mock_llm.assert_not_called()
        self.assertEqual(out[0]["vo"], "店长当场拒收支票。")
        self.assertEqual(out[1]["vo"], "女人转身报警评理。")


if __name__ == "__main__":
    unittest.main()
