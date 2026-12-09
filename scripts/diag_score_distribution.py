"""Score distribution probe for the visual text-search path."""

from __future__ import annotations

import json
import os
import sys

import numpy as np

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from src.services.search_service import run_search  # noqa: E402

QUERIES = [
    "一个人走路", "女孩微笑", "汽车行驶", "灯光闪烁", "手指按键",
    "室内", "夜景", "户外", "人物", "风景",
]


def probe_one(query: str, top_k: int = 1200) -> dict:
    hits = list(run_search(query_data=query, is_text=True, top_k=top_k))
    scores = np.array([float(h.score) for h in hits], dtype=np.float64)
    if scores.size == 0:
        return {"query": query, "n": 0}
    ordered = np.sort(scores)[::-1]
    gaps = ordered[:-1] - ordered[1:]
    median_gap = float(np.median(gaps)) if gaps.size else 0.0
    mad = float(np.median(np.abs(gaps - median_gap))) or 1e-12
    peak = int(np.argmax(gaps)) if gaps.size else 0

    def at(rank: int) -> float | None:
        return float(ordered[rank - 1]) if ordered.size >= rank else None

    return {
        "query": query,
        "n": int(scores.size),
        "min": float(scores.min()),
        "median": float(np.median(scores)),
        "max": float(scores.max()),
        "p75": float(np.percentile(scores, 75)),
        "below_0.08": int((scores < 0.08).sum()),
        "median_adjacent_gap": median_gap,
        "max_gap": float(gaps.max()) if gaps.size else 0.0,
        "max_gap_rank": peak + 1,
        "max_gap_sigmas": float(gaps.max() / mad) if gaps.size else 0.0,
        "rank_100": at(100),
        "rank_300": at(300),
        "rank_600": at(600),
        "rank_1000": at(1000),
    }


def main(argv: list[str]) -> int:
    queries = argv[1:] or QUERIES
    rows = [probe_one(q) for q in queries]
    for row in rows:
        if not row.get("n"):
            print("%-16s 0" % row["query"])
            continue
        print("%-16s n=%-5d med=%.4f max=%.4f <0.08=%-5d gap_med=%.6f peak=%.5f@%-4d R300=%s" % (
            row["query"], row["n"], row["median"], row["max"], row["below_0.08"],
            row["median_adjacent_gap"], row["max_gap"], row["max_gap_rank"],
            ("%.4f" % row["rank_300"]) if row["rank_300"] else "-"))
    with open("score_distribution.json", "w", encoding="utf-8") as handle:
        json.dump(rows, handle, ensure_ascii=False, indent=2)
    print("written: score_distribution.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
