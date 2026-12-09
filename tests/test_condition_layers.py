"""Condition narrowing keeps its cut on the fetched window, not a new library search."""

from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PySide6.QtWidgets import QApplication, QLabel

from src.domain.search_hit import SearchHit
from ui.controllers.condition_layers import (
    TAU_DEFAULT,
    TAU_STRICT,
    TAU_WIDE,
    ConditionLayer,
    ConditionSession,
    keep_mask,
    make_cache_key,
    select_indices,
)
from ui.widgets.condition_bar import ConditionBar
from ui.widgets.search_page import SearchPage


def _hits(n: int) -> list[SearchHit]:
    return [SearchHit(float(i), float(i) + 1.0, float(i), f"v{i}.mp4") for i in range(n)]


def _vectors(n: int, dim: int = 4) -> list[list[float]]:
    rows = []
    for i in range(n):
        row = [0.0] * dim
        row[i % dim] = 1.0
        rows.append(row)
    return rows


class ConditionLayerTests(unittest.TestCase):
    def test_default_tightness_keeps_the_upper_thirty_percent(self):
        mask = keep_mask(np.arange(100, dtype=float), 0.70)
        self.assertEqual(int(mask.sum()), 30)

    def test_layer_order_does_not_change_who_stays(self):
        hits = _hits(10)
        anchor = np.arange(10, dtype=float)
        left = np.arange(10, dtype=float)
        right = np.array([0, 1, 2, 3, 4, 9, 8, 7, 6, 5], dtype=float)
        forward = ConditionSession(
            cache_key=("a",),
            hits=hits,
            raw=[],
            matrix=np.eye(10),
            layers=[
                ConditionLayer("人物", anchor),
                ConditionLayer("室内", left),
                ConditionLayer("夜景", right),
            ],
            global_tau=TAU_WIDE,
        )
        backward = ConditionSession(
            cache_key=("a",),
            hits=hits,
            raw=[],
            matrix=np.eye(10),
            layers=[
                ConditionLayer("人物", anchor),
                ConditionLayer("夜景", right),
                ConditionLayer("室内", left),
            ],
            global_tau=TAU_WIDE,
        )
        kept_forward, diagnosis_forward = select_indices(forward)
        kept_backward, _diagnosis_backward = select_indices(backward)
        self.assertIsNone(diagnosis_forward)
        self.assertEqual(set(kept_forward), {5, 6, 7, 8, 9})
        self.assertEqual(set(kept_forward), set(kept_backward))

    def test_first_search_keeps_the_whole_window(self):
        hits = _hits(10)
        session = ConditionSession(
            cache_key=("a",),
            hits=hits,
            raw=[],
            matrix=np.eye(10),
            layers=[ConditionLayer("人物", np.arange(10, dtype=float))],
        )
        indexes, diagnosis = select_indices(session)
        self.assertIsNone(diagnosis)
        self.assertEqual(indexes, [9, 8, 7, 6, 5, 4, 3, 2, 1, 0])

    def test_narrowing_sorts_by_the_latest_condition(self):
        hits = _hits(10)
        anchor = np.arange(10, dtype=float)
        other = np.arange(10, dtype=float)[::-1]
        session = ConditionSession(
            cache_key=("a",),
            hits=hits,
            raw=[],
            matrix=np.eye(10),
            layers=[
                ConditionLayer("人物", anchor),
                ConditionLayer("走路", other),
            ],
            global_tau=TAU_WIDE,
        )
        indexes, diagnosis = select_indices(session)
        self.assertIsNone(diagnosis)
        self.assertEqual(indexes, [0, 1, 2, 3, 4])

    def test_override_is_per_layer_and_clearable(self):
        hits = _hits(10)
        session = ConditionSession(
            cache_key=("a",),
            hits=hits,
            raw=[],
            matrix=np.eye(10),
            layers=[
                ConditionLayer("人物", np.arange(10, dtype=float)),
                ConditionLayer("室内", np.array([0, 0, 0, 0, 0, 0, 0, 0, 0, 10], dtype=float)),
                ConditionLayer("夜景", np.array([10, 0, 0, 0, 0, 6, 6, 6, 6, 6], dtype=float)),
            ],
            global_tau=TAU_STRICT,
        )
        strict_indexes, strict_diagnosis = select_indices(session)
        session.layers[2].tau = TAU_WIDE
        wide_indexes, wide_diagnosis = select_indices(session)
        self.assertIsNotNone(strict_diagnosis)
        self.assertGreater(len(wide_indexes), len(strict_indexes))
        self.assertIsNone(wide_diagnosis)
        session.layers[2].tau = None
        again, again_diagnosis = select_indices(session)
        self.assertEqual(again, strict_indexes)
        self.assertIsNotNone(again_diagnosis)

    def test_removing_a_layer_drops_only_that_cut(self):
        hits = _hits(10)
        scores = np.arange(10, dtype=float)
        session = ConditionSession(
            cache_key=("a",),
            hits=hits,
            raw=[],
            matrix=np.eye(10),
            layers=[
                ConditionLayer("人物", scores.copy()),
                ConditionLayer("室内", scores.copy()),
                ConditionLayer("夜景", scores[::-1].copy()),
            ],
        )
        _empty, diagnosis = select_indices(session)
        self.assertIsNotNone(diagnosis)
        del session.layers[2]
        indexes, after = select_indices(session)
        self.assertIsNone(after)
        self.assertEqual(indexes, [9, 8, 7])
        del session.layers[1]
        restored, restored_diagnosis = select_indices(session)
        self.assertIsNone(restored_diagnosis)
        self.assertEqual(restored, [9, 8, 7, 6, 5, 4, 3, 2, 1, 0])

    def test_chips_can_be_removed_in_any_order(self):
        hits = _hits(10)
        scores = np.arange(10, dtype=float)
        session = ConditionSession(
            cache_key=("a",),
            hits=hits,
            raw=[],
            matrix=np.eye(10),
            sort_scores=scores.copy(),
            layers=[
                ConditionLayer("人物", scores.copy(), anchor=True),
                ConditionLayer("室内", scores.copy()),
                ConditionLayer("夜景", scores[::-1].copy()),
            ],
        )
        del session.layers[1]
        indexes, diagnosis = select_indices(session)
        self.assertIsNone(diagnosis)
        self.assertEqual(indexes, [0, 1, 2])

        session.layers = [
            ConditionLayer("室内", scores.copy()),
            ConditionLayer("夜景", scores[::-1].copy()),
        ]
        indexes, diagnosis = select_indices(session)
        self.assertEqual(indexes, [])
        self.assertEqual((diagnosis.left, diagnosis.right), (0, 1))
        del session.layers[1]
        indexes, diagnosis = select_indices(session)
        self.assertIsNone(diagnosis)
        self.assertEqual(indexes, [9, 8, 7])

    def test_one_narrow_that_keeps_nobody_names_that_condition(self):
        hits = _hits(4)
        session = ConditionSession(
            cache_key=("a",),
            hits=hits,
            raw=[],
            matrix=np.eye(4),
            sort_scores=np.arange(4, dtype=float),
            layers=[
                ConditionLayer("人物", np.arange(4, dtype=float), anchor=True),
                ConditionLayer("夜景", np.full(4, np.nan)),
            ],
        )
        indexes, diagnosis = select_indices(session)
        self.assertEqual(indexes, [])
        self.assertIsNotNone(diagnosis)
        self.assertEqual((diagnosis.left, diagnosis.right), (1, None))

    def test_extend_scores_new_rows_with_the_stored_query(self):
        hits = _hits(2)
        vectors = [[1.0, 0.0], [0.0, 1.0]]
        session = ConditionSession.open(
            cache_key=("lib",),
            hits=hits,
            vectors=vectors,
            anchor_text="室内",
        )
        self.assertIsNotNone(session)
        session.add_layer("夜景", [0.0, 1.0])
        added = session.extend(
            [SearchHit(3.0, 4.0, 0.4, "extra.mp4")],
            [[0.0, 1.0]],
        )
        self.assertEqual(added, 1)
        self.assertEqual(len(session.hits), 3)
        self.assertEqual(len(session.layers[1].scores), 3)
        self.assertAlmostEqual(float(session.layers[1].scores[-1]), 1.0, places=5)

    def test_cache_key_includes_mode_and_enhance(self):
        base = dict(
            libraries=["b", "a"],
            anchor_query="室内",
            model_profile="clip",
            mode="chunk",
            search_kind="visual",
            text_enhance=False,
        )
        left = make_cache_key(**base)
        right = make_cache_key(**{**base, "text_enhance": True})
        other_mode = make_cache_key(**{**base, "mode": "frame"})
        self.assertNotEqual(left, right)
        self.assertNotEqual(left, other_mode)
        self.assertEqual(left[0], ("a", "b"))

    def test_drop_narrowing_layers_keeps_the_anchor(self):
        hits = _hits(4)
        scores = np.arange(4, dtype=float)
        session = ConditionSession(
            cache_key=("a",),
            hits=hits,
            raw=[],
            matrix=np.eye(4),
            sort_scores=scores.copy(),
            layers=[
                ConditionLayer("人物", scores.copy(), anchor=True),
                ConditionLayer("室内", scores.copy()),
                ConditionLayer("夜景", scores[::-1].copy()),
            ],
        )
        session.drop_narrowing_layers()
        self.assertEqual([layer.text for layer in session.layers], ["人物"])
        self.assertTrue(session.layers[0].anchor)
        self.assertIsNone(session.diagnosis)


class ConditionBarTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_conditions_sit_inside_the_text_field(self):
        page = SearchPage()
        self.assertTrue(page.condition_bar.leading.isHidden())
        self.assertTrue(page.text_query_field.isAncestorOf(page.condition_bar.leading))
        page.condition_bar.set_state(
            layers=[{"text": "室内", "override": "", "resolved": TAU_DEFAULT}],
            global_tau=TAU_DEFAULT,
            diagnosis=None,
        )
        self.assertFalse(page.condition_bar.leading.isHidden())
        self.assertTrue(page.condition_bar.isHidden())
        page.text_query_field.set_placeholder("输入你想找的画面描述...")
        self.assertEqual(page.text_search.placeholderText(), "")
        page.condition_bar.set_state(layers=[], global_tau=TAU_DEFAULT, diagnosis=None)
        self.assertEqual(page.text_search.placeholderText(), "输入你想找的画面描述...")
        page.condition_bar.set_state(
            layers=[
                {"text": "人物", "override": "", "resolved": TAU_DEFAULT, "anchor": True},
                {"text": "室内", "override": "", "resolved": TAU_DEFAULT, "anchor": False},
            ],
            global_tau=TAU_DEFAULT,
            diagnosis=None,
        )
        self.assertEqual(page.condition_bar._chips[0].property("anchor"), "true")
        self.assertEqual(page.condition_bar._chips[1].property("anchor"), "false")

    def test_stale_settings_mark_the_anchor_and_fill_the_placeholder(self):
        page = SearchPage()
        page.condition_bar.set_texts(
            {
                "condition_settings_stale": "设置已变更，下次搜索将只保留主搜索词",
                "condition_settings_stale_mark": "⚠",
            }
        )
        page.text_query_field.set_placeholder("输入你想找的画面描述...")
        page.condition_bar.set_state(
            layers=[
                {"text": "人物", "override": "", "resolved": TAU_DEFAULT, "anchor": True},
                {"text": "室内", "override": "", "resolved": TAU_DEFAULT, "anchor": False},
            ],
            global_tau=TAU_DEFAULT,
            diagnosis=None,
            settings_stale=True,
        )
        self.assertEqual(page.condition_bar._chips[0].property("stale"), "true")
        marks = page.condition_bar._chips[0].findChildren(QLabel, "ConditionChipMark")
        self.assertEqual([item.text() for item in marks], ["⚠"])
        self.assertEqual(page.text_search.placeholderText(), "设置已变更，下次搜索将只保留主搜索词")
        page.condition_bar.set_state(
            layers=[
                {"text": "人物", "override": "", "resolved": TAU_DEFAULT, "anchor": True},
            ],
            global_tau=TAU_DEFAULT,
            diagnosis=None,
            settings_stale=False,
        )
        self.assertEqual(page.condition_bar._chips[0].property("stale"), "false")
        self.assertEqual(page.text_search.placeholderText(), "")

    def test_override_is_marked_and_removal_is_signaled(self):
        bar = ConditionBar()
        bar.set_texts(
            {
                "condition_tau_wide": "宽一点",
                "condition_tau_default": "默认",
                "condition_tau_strict": "严一点",
                "condition_tau_wide_short": "宽",
                "condition_tau_default_short": "默认",
                "condition_tau_strict_short": "严",
                "condition_restore": "恢复默认",
                "condition_relax": "放宽「{name}」到 50%",
                "condition_remove_tip": "去掉这个条件",
                "condition_override_clear": "清除这项的覆盖",
            }
        )
        removed = []
        bar.remove_requested.connect(removed.append)
        bar.set_state(
            layers=[
                {"text": "室内", "override": "", "resolved": TAU_DEFAULT},
                {"text": "夜景", "override": TAU_WIDE, "resolved": TAU_WIDE},
            ],
            global_tau=TAU_DEFAULT,
            diagnosis={"left": 0, "right": 1},
        )
        self.assertTrue(bar.isVisible())
        self.assertEqual(len(bar._chips), 2)
        self.assertEqual(bar._chips[0].property("override"), "false")
        self.assertEqual(bar._chips[1].property("override"), "true")
        self.assertTrue(bar.btn_restore.isVisible())
        self.assertEqual(len(bar._relax_buttons), 2)
        bar._chips[0].remove_requested.emit(0)
        self.assertEqual(removed, [0])
