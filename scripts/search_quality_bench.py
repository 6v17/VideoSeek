"""Search quality benchmark for the real retrieval pipeline.

Measures top-1/3/10 hit rate at two levels -- raw frame hits and the grouped
view the user actually sees -- and reports the score distribution so the score
floor can be picked from data instead of guessed.

Read-only: it never writes to the profile or the index.

Usage
-----
    python scripts/search_quality_bench.py --template queries.json
    python scripts/search_quality_bench.py --queries queries.json
    python scripts/search_quality_bench.py --queries q.json --mode raw --no-group

Queries file
------------
    {
      "tolerance_sec": 4.0,
      "cases": [
        {"query": "雨天的街道", "video": "ep01.mp4", "target_sec": 90},
        {"query": "一只猫在草地上跑", "target_sec": null}
      ]
    }

``target_sec: null`` marks a query that must NOT match anything; its top score
is what the threshold has to stay above.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time

TOLERANCE_DEFAULT = 4.0

_TEMPLATE = {
    "tolerance_sec": 4.0,
    "cases": [
        {"query": "雨天的街道", "video": "ep01.mp4", "target_sec": 90},
        {"query": "穿红衣服的人", "video": "ep01.mp4", "target_sec": 412},
        {"query": "桌上的面包", "video": "ep02.mp4", "target_sec": 810},
        {"query": "一只猫在草地上奔跑", "target_sec": None},
    ],
}


def _bootstrap_path() -> None:
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if root not in sys.path:
        sys.path.insert(0, root)


def _load_queries(path: str) -> tuple[float, list[dict]]:
    with open(path, "r", encoding="utf-8") as handle:
        payload = json.load(handle)
    tolerance = float(payload.get("tolerance_sec", TOLERANCE_DEFAULT) or TOLERANCE_DEFAULT)
    cases = [c for c in (payload.get("cases") or []) if str(c.get("query") or "").strip()]
    if not cases:
        raise SystemExit("queries file has no usable cases")
    return tolerance, cases


def _video_matches(hit_path: str, want: str) -> bool:
    if not want:
        return True
    left = str(hit_path or "").replace("\\", "/").lower()
    right = str(want).replace("\\", "/").lower()
    return left.endswith(right) or right in left


def _rank(entries: list[tuple[float, str]], target: float | None, tolerance: float,
          want_video: str) -> int | None:
    """1-based rank of the first entry that is close enough to the target."""
    if target is None:
        return None
    for index, (time_sec, path) in enumerate(entries, 1):
        if not _video_matches(path, want_video):
            continue
        if abs(float(time_sec) - float(target)) <= tolerance:
            return index
    return None


def _nearest(entries: list[tuple[float, str]], target: float | None,
             want_video: str) -> float | None:
    if target is None:
        return None
    pool = [t for t, p in entries if _video_matches(p, want_video)]
    if not pool:
        return None
    return min(pool, key=lambda t: abs(float(t) - float(target)))


def _grouped_entries(groups) -> list[tuple[float, str]]:
    """One entry per group: the representative row the user actually sees."""
    rows: list[tuple[float, str]] = []
    for group in groups:
        lead = getattr(group, "representative", None)
        if lead is None:
            members = list(getattr(group, "members", ()) or ())
            if not members:
                continue
            lead = max(members, key=lambda h: float(getattr(h, "score", 0.0) or 0.0))
        rows.append((float(getattr(lead, "start_sec", 0.0) or 0.0),
                     str(getattr(lead, "video_path", "") or "")))
    return rows


def _group_gap(groups) -> float | None:
    """Top1-top2 gap across group representatives (same input the UI hint uses)."""
    scores: list[float] = []
    for group in groups:
        lead = getattr(group, "representative", None)
        if lead is None:
            continue
        try:
            scores.append(float(getattr(lead, "score", 0.0) or 0.0))
        except (TypeError, ValueError):
            continue
    if len(scores) < 2:
        return None
    scores.sort(reverse=True)
    return scores[0] - scores[1]


def _group_hits(hits, cfg, enabled: bool, sensitivity: str):
    from src.services.search_result_groups import (
        fetch_hit_frame_vectors,
        group_search_hits,
    )

    vectors = None
    if enabled:
        try:
            vectors = fetch_hit_frame_vectors(hits, cfg)
        except Exception as exc:  # noqa: BLE001 - grouping degrades, benchmark continues
            print("  [warn] grouping vectors unavailable: %s" % exc)
            vectors = None
    return group_search_hits(hits, vectors, enabled=enabled, sensitivity=sensitivity)


def _run_pipeline(cfg, query: str, top_k: int):
    from src.services.search_service import run_mixed_query_search

    started = time.perf_counter()
    hits = run_mixed_query_search(query=query, top_k=top_k)
    return list(hits or []), (time.perf_counter() - started) * 1000.0


def _run_raw(cfg, query: str, top_k: int):
    import lancedb
    import numpy as np

    import src.storage.lance_store as ls
    from src.core import clip_embedding as ce
    from src.domain.search_hit import SearchHit
    from src.storage.config_store import get_local_model_asset_dirs

    base = get_local_model_asset_dirs(config=cfg)["base_dir"]
    ce.prepare_inference_runtime(prefer_gpu=True)
    db = lancedb.connect(ls.get_lance_dir(base))
    table = db.open_table(getattr(ls, "FRAMES_TABLE_NAME", "frames"))
    vector = np.asarray(ce.get_text_embedding(query), dtype=np.float32).reshape(-1)
    vector = vector / max(float(np.linalg.norm(vector)), 1e-8)

    started = time.perf_counter()
    rows = table.search(vector).limit(top_k).to_list()
    elapsed = (time.perf_counter() - started) * 1000.0
    hits = [
        SearchHit(
            start_sec=float(r.get("timestamp", 0.0) or 0.0),
            end_sec=float(r.get("timestamp", 0.0) or 0.0),
            score=1.0 - float(r.get("_distance", 2.0) or 2.0) / 2.0,
            video_path=str(r.get("video_path", "") or ""),
            match_kind="frame",
            video_id=str(r.get("video_id", "") or ""),
            matched_text="",
        )
        for r in rows
    ]
    return hits, elapsed


def _suggest_floor(matched: list[float], no_answer: list[float]) -> str:
    if not matched or not no_answer:
        return "命中与无答案样本不全，无法给出建议阈值"
    worst_match = min(matched)
    best_no_answer = max(no_answer)
    if best_no_answer >= worst_match:
        return ("样本重叠（无答案最高 %.3f >= 命中最低 %.3f）—— "
                "单一阈值分不开，需要精排或改写查询"
                % (best_no_answer, worst_match))
    middle = (best_no_answer + worst_match) / 2.0
    return ("建议阈值 %.2f ~ %.2f 之间（取 %.2f）；无答案最高 %.3f，命中最低 %.3f"
            % (best_no_answer, worst_match, middle, best_no_answer, worst_match))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="VideoSeek search quality benchmark")
    parser.add_argument("--queries", help="queries json file")
    parser.add_argument("--template", metavar="PATH",
                        help="write an example queries file to PATH and exit")
    parser.add_argument("--top-k", type=int, default=20)
    parser.add_argument("--mode", choices=("app", "raw"), default="app",
                        help="app = real pipeline (chunk/rerank/group); raw = frames table only")
    parser.add_argument("--sensitivity", default="standard",
                        choices=("off", "loose", "standard", "strict"))
    parser.add_argument("--no-group", action="store_true", help="skip grouped ranking")
    parser.add_argument("--json-out", help="also write the raw numbers as json")
    args = parser.parse_args(argv)

    if args.template:
        with open(args.template, "w", encoding="utf-8") as handle:
            json.dump(_TEMPLATE, handle, ensure_ascii=False, indent=2)
        print("example queries written to %s" % args.template)
        return 0

    if not args.queries:
        parser.error("--queries is required (or use --template to create one)")

    _bootstrap_path()
    tolerance, cases = _load_queries(args.queries)

    from src.app.config import load_config

    cfg = load_config()
    grouped_on = not args.no_group and args.sensitivity != "off"

    print("queries=%d  top_k=%d  tolerance=%.1fs  mode=%s  group=%s(%s)"
          % (len(cases), args.top_k, tolerance, args.mode,
             "on" if grouped_on else "off", args.sensitivity))
    print()

    frame_hits: list[int | None] = []
    group_hits: list[int | None] = []
    answerable: list[bool] = []
    matched_scores: list[float] = []
    no_answer_scores: list[float] = []
    no_answer_counts: list[int] = []
    matched_gaps: list[float] = []
    no_answer_gaps: list[float] = []
    latencies: list[float] = []
    detail: list[dict] = []

    # First call pays for loading Lance assets and the inference engine; keep it
    # out of the latency numbers so the median reflects steady state.
    warmup = str(cases[0].get("query") or "").strip()
    if warmup:
        try:
            if args.mode == "raw":
                _run_raw(cfg, warmup, 1)
            else:
                _run_pipeline(cfg, warmup, 1)
            print("warmup done (excluded from latency)")
            print()
        except Exception as exc:  # noqa: BLE001 - warmup is best effort
            print("warmup skipped: %s" % exc)
            print()

    for case in cases:
        query = str(case["query"]).strip()
        target = case.get("target_sec")
        target = None if target is None else float(target)
        want_video = str(case.get("video") or "").strip()

        try:
            if args.mode == "raw":
                hits, elapsed = _run_raw(cfg, query, args.top_k)
            else:
                hits, elapsed = _run_pipeline(cfg, query, args.top_k)
        except Exception as exc:  # noqa: BLE001 - keep the run going
            print('  "%s"  [error] %s: %s' % (query, type(exc).__name__, str(exc)[:120]))
            detail.append({"query": query, "error": str(exc)})
            continue

        latencies.append(elapsed)
        entries = [(float(getattr(h, "start_sec", 0.0) or 0.0),
                    str(getattr(h, "video_path", "") or "")) for h in hits]
        frame_rank = _rank(entries, target, tolerance, want_video)

        grouped_entries: list[tuple[float, str]] = []
        groups: list = []
        gap_value: float | None = None
        if grouped_on:
            try:
                groups = _group_hits(hits, cfg, True, args.sensitivity)
                grouped_entries = _grouped_entries(groups)
                gap_value = _group_gap(groups)
            except Exception as exc:  # noqa: BLE001
                print("  [warn] grouping failed: %s" % exc)
        group_rank = _rank(grouped_entries, target, tolerance, want_video)

        frame_hits.append(frame_rank)
        if grouped_on:
            group_hits.append(group_rank)

        top_score = float(getattr(hits[0], "score", 0.0) or 0.0) if hits else 0.0
        answerable.append(target is not None)
        if target is None:
            no_answer_scores.append(top_score)
            no_answer_counts.append(len(hits))
            if gap_value is not None:
                no_answer_gaps.append(gap_value)
        else:
            # A matched case feeds both lists: its top score is what a floor must
            # stay below, and its gap is the "found it" signal. These are two
            # separate facts, so neither may gate the other.
            if frame_rank:
                matched_scores.append(top_score)
            if gap_value is not None:
                matched_gaps.append(gap_value)

        nearest = _nearest(entries, target, want_video)
        label = "无答案" if target is None else ("第%d" % frame_rank if frame_rank else "未命中")
        gap_text = ('gap=%.3f' % gap_value) if gap_value is not None else 'gap=  -  '
        print('  %-24s %-8s top1=%.3f  %s  n=%-3d %5.0fms'
              % (query[:24], label, top_score, gap_text, len(hits), elapsed))
        if target is not None:
            print("       目标 %7.1fs  最近 %s  top5=%s"
                  % (target,
                     ("%.1fs" % nearest) if nearest is not None else "-",
                     " ".join("%.0f" % t for t, _ in entries[:5]) or "(空)"))
        detail.append({
            "query": query,
            "target_sec": target,
            "video": want_video,
            "frame_rank": frame_rank,
            "group_rank": group_rank,
            "top1_score": round(top_score, 4),
            "latency_ms": round(elapsed, 1),
            "top5": [round(t, 1) for t, _ in entries[:5]],
        })

    def summarize(title: str, ranks: list[int | None]) -> None:
        if not ranks:
            return
        # Recall is only meaningful over queries the library can answer. Counting
        # no-answer queries here would fold coverage into recall and understate it.
        scored = [r for r, known in zip(ranks, answerable) if known]
        if not scored:
            return
        total = len(scored)
        parts = []
        for k in (1, 3, 10):
            hit = sum(1 for r in scored if r and r <= k)
            parts.append("top-%d %2d/%d %3.0f%%" % (k, hit, total, 100 * hit / total))
        print()
        print("%s（仅计有答案的 %d 条）: %s" % (title, total, "   ".join(parts)))

    print()
    summarize("帧级召回", frame_hits)
    summarize("聚组召回（用户实际看到的）", group_hits if grouped_on or args.mode == "raw" else [])

    if latencies:
        print()
        print("单次查询耗时: 中位 %.0fms  最慢 %.0fms"
              % (statistics.median(latencies), max(latencies)))

    print()
    print("分数分布：")
    if matched_scores:
        print("  命中 top1: %.3f ~ %.3f（中位 %.3f）"
              % (min(matched_scores), max(matched_scores), statistics.median(matched_scores)))
    if no_answer_scores:
        print("  无答案 top1: %.3f ~ %.3f（中位 %.3f）"
              % (min(no_answer_scores), max(no_answer_scores),
                 statistics.median(no_answer_scores)))
    print("  " + _suggest_floor(matched_scores, no_answer_scores))

    # Calibrates VISUAL_FLAT_TOP_GAP: a real match should pull its group ahead.
    if matched_gaps and no_answer_gaps:
        print("  top1-top2 间距: 命中 %.3f~%.3f（中位 %.3f）  无答案 %.3f~%.3f（中位 %.3f）"
              % (min(matched_gaps), max(matched_gaps), statistics.median(matched_gaps),
                 min(no_answer_gaps), max(no_answer_gaps),
                 statistics.median(no_answer_gaps)))
        if max(no_answer_gaps) < min(matched_gaps):
            print("  → 间距可分：建议阈值 %.3f ~ %.3f"
                  % (max(no_answer_gaps), min(matched_gaps)))
        else:
            print("  → 间距重叠：这个特征在这些样本上分不开")
    if no_answer_counts:
        print("  无答案查询返回条数: %s（相对阈值砍尾部的效果看这里）"
              % ", ".join(str(c) for c in no_answer_counts))

    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as handle:
            json.dump({"detail": detail, "tolerance_sec": tolerance,
                       "mode": args.mode}, handle, ensure_ascii=False, indent=2)
        print()
        print("raw numbers written to %s" % args.json_out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
