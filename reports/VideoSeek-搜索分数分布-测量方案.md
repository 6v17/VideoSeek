# VideoSeek 搜索分数分布：测量方案与现状记录

版本：2026-12-09
适用范围：文搜（visual）· 条件式收窄 · 阈值与窗口决策
数据来源：本机 8 视频 / 4,897 帧索引库
文档性质：技术备忘。观测与结论分开陈述，样本局限在 §5 单独标注。

---

## 摘要

三个结论，按确定程度排列：

1. **确定缺陷**：增强路线的候选选择器把 `query` 自身当作 diversity 基线，导致近义副路被系统性丢弃。修复为一个初始化赋值（§1）。
2. **测量缺口**：现有全部关于"分数分布"的结论都建立在 4,897 帧上，不足以支撑阈值与窗口的产品决策。需要一份在大库上可复现的测量（§2、§3）。
3. **暂缓项**：centering、阈值默认值、条件层切法三项，在缺少评测集或大库数据前不具备实施条件（§4）。

---

## 1. 确定缺陷：副路选择器的 diversity 基线

### 1.1 现象

增强路线的副路数量长期为 0~1，`text_enhance` 开启后与关闭的检索结果接近，RRF 融合实际退化为单路。

实测（本机库）：

| 查询 | 候选数 | 候选与原句的余弦 | 现行逻辑入选 |
|---|---|---|---|
| 手指按键 | 5 | 0.965 ~ 0.988 | **0** |
| 汽车行驶 | 7 | 0.946 ~ 0.991 | 1 |
| 跑步 | 2 | 0.979 / 0.908 | 1 |

### 1.2 成因

`src/services/text_search_enhance.py:323`

```python
picked_vecs = [query_vec]
for sim, phrase, vec in scored:
    if any(_cosine(vec, other) >= DIVERSITY_COSINE_MAX for other in picked_vecs):
        continue
    routes.append(phrase)
    picked_vecs.append(vec)
```

`DIVERSITY_COSINE_MAX = 0.92` 的设计意图是限制**候选之间**的相互重复。但基线列表以 `query_vec` 为初始元素，判定式因此同时约束了"候选与候选"和"候选与原句"两种关系。

中文短语经同一文本编码器编码后，余弦普遍落在 0.95~0.99 区间，全部高于 0.92。于是**与原句语义最接近的改写（本应是质量最高的副路）被当作"不够 diverse"排除**。

`MIN_ROUTE_COSINE = 0.18` 的下限并未参与拦截——该阈值是上一轮关于此模块的主要怀疑对象，实测证明其不构成瓶颈。

### 1.3 修复

```python
picked_vecs = []
```

基线从空列表开始，多样性判定仅作用于已入选候选之间；相关性下限仍由 `MIN_ROUTE_COSINE` 承担。

### 1.4 验收口径

| 查询 | 修复后应保留 |
|---|---|
| 手指按键 | ≥ 1 |
| 汽车行驶 | ≥ 2 |
| 跑步 | 2（奔跑、run） |

此修复同时是所有后续分布测量的前置条件：未修复时采集到的分布反映的是被截断的融合路径。

---

## 2. 测量方案

### 2.1 目的

判定"分数分布在更大规模库上是否仍然平坦"，并据此决定三个待定项：`search_min_score_*` 默认值、`SEARCH_WINDOW_INITIAL`、条件层的切分方式。

### 2.2 脚本

落点建议：`scripts/diag_score_distribution.py`。只读，不修改产品逻辑。

```python
"""Score distribution probe for the visual text-search path."""

from __future__ import annotations

import json
import sys

import numpy as np

from src.services.search_service import run_search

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
```

调用方式：

```
python scripts/diag_score_distribution.py
python scripts/diag_score_distribution.py "查询甲" "查询乙"
```

### 2.3 指标定义

| 指标 | 定义 | 用途 |
|---|---|---|
| `median` | 窗口内分数的中位数 | 判断分布整体位置 |
| `below_0.08` | 低于当前默认阈值的条数占比 | 判断默认值是否匹配分布 |
| `median_adjacent_gap` | 排序后相邻分数差的中位数 | 衡量分布密度 |
| `max_gap` / `max_gap_rank` | 最大相邻差及其名次 | 判断是否存在真实断层 |
| `max_gap_sigmas` | 最大间隙与 MAD 的比值 | 判断间隙是否显著 |
| `rank_300/600/1000` | 指定名次的分数 | 判断窗口边界是否切在断层上 |

---

## 3. 判定表

| 测量结果 | 结论 | 对应决策 |
|---|---|---|
| `median` 仍落在 0.04~0.10 | 平坦分布为模型性质，非小库特例 | `search_min_score_text` 默认值需下调 |
| `median` 明显高于 0.10 | 小库构成导致 | 默认值维持不动 |
| `below_0.08` 占比 > 70% | 0.08 阈值会剔除大部分结果 | 默认值下调至 0.02~0.03 区间 |
| `max_gap_rank` 恒定落在 1~5 | 断层只存在于头部 | 间隙切分不可用，分位数为可行解 |
| `max_gap_rank` 落在中段且 `max_gap_sigmas` 显著 | 存在真实断层 | 间隙切分进入候选方案 |
| `rank_300/600/1000` 平滑下降 | 窗口边界不切在断层上 | `SEARCH_WINDOW_INITIAL` 维持 |
| 上述三点之间存在明显台阶 | 窗口截断了真实边界 | 窗口大小需动态化 |

---

## 4. 暂不建议实施的三项

### 4.1 centering（帧向量均值中心化）

**观测：会改变排序，但不等价于"拉开分布"。**

| 查询 | Spearman（原始 vs 中心化） | 前 100 名重合 |
|---|---|---|
| 室内 | 0.4433 | 50% |
| 一个人走路 | 0.7048 | 15% |
| 灯光闪烁 | 0.2421 | 43% |

极差由 0.11 扩大至 0.47，但同时 `min_score` 默认值、τ 分位、0.08~0.12 这批经验值全部失去基准。中心化结果还依赖库的内容构成，跨库与团队模式下不可比。

**缺评测集，无法判定换序后的优劣。** 在大库与画面级标注可用之前，不进入实施。

### 4.2 `search_min_score_*` 默认值

当前默认 `search_min_score_text = 0.08`。本机实测该值会剔除 74~99% 的结果（"室内"仅剩 4 条）。该结论基于 4,897 帧，不足以支撑默认值变更。

### 4.3 条件层的切分方式

本机测量：相邻差中位 1.2e-5，最大间隙位于第 1 名（约 0.0078），MAD 的 818 倍。即**显著间隙只存在于头部**，70 分位附近无任何显著间隙。

在此分布下，间隙切分会退化为"在第 1 名处切分"。是否成立取决于大库的 `max_gap_rank`。

---

## 5. 现有观测数据及其局限

以下数据采集自本机索引库（8 视频 / 4,897 帧 / 686 chunks），**属该库的统计量，不代表 CLIP 的普遍性质**。

```
帧间余弦中位                0.3589
帧间余弦均值                0.3854
帧向量均值范数              0.6271     （随机方向参考值 0.0361）
帧与均值余弦中位            0.4065
分数区间                    0.0497 ~ 0.1008
相邻差中位                  0.000012
```

分数分布（`top_k = 300`）：

| 查询 | 条数 | 最低 | 中位 | 最高 | < 0.08 |
|---|---|---|---|---|---|
| 室内 | 300 | 0.0497 | 0.0558 | 0.1008 | 296（99%） |
| 跑步 | 300 | 0.0623 | 0.0683 | 0.0831 | 295（98%） |
| 一个人走路 | 300 | 0.0710 | 0.0761 | 0.1038 | 221（74%） |

**局限**：8 个视频的语义覆盖极窄，任一查询的真实匹配可能仅 1~3 条。上述"分布平坦""间隙只在头部""0.3ⁿ 衰减"等结论均可能随库规模变化而失效。**大库复测是这些结论成立与否的唯一依据。**

---

## 6. 2026-12-09 实施与实测记录

### 6.1 已实施改动

1. **副路 diversity 基线修复**：`src/services/text_search_enhance.py` 中 `picked_vecs` 改为从空列表 `[]` 初始化，并补充回归单测 `tests/test_text_search_enhance.py`。真模型（`fgclip2_onnx / fgclip2_base`）验收全部达标：
   - `手指按键` → 副路 1 条（`指按键`）
   - `汽车行驶` → 副路 2 条（`车行驶`、`car`）
   - `跑步` → 副路 2 条（`奔跑`、`run`）
2. **只读测量脚本**：落地 `scripts/diag_score_distribution.py`。
3. **文搜默认阈值下调**：`src/app/config.py` 中 `search_min_score_text` 默认值由 `0.08` 调整为 `0.03`（仅影响新用户/未保存配置，用户可在设置界面自行调节）。

### 6.2 实测结果（`top_k = 1200`，修复副路后）

| 查询 | median | max | `< 0.08` 占比 | `max_gap_rank` | `R100 → R300 → R600 → R1000` |
|---|---:|---:|---:|---:|---|
| 一个人走路 | 0.0726 | 0.1384 | 80.4% | 9 | 0.0881 → 0.0780 → 0.0726 → 0.0679 |
| 女孩微笑 | 0.0525 | 0.1367 | 96.8% | 1 | 0.0672 → 0.0584 → 0.0525 → 0.0461 |
| 汽车行驶 | 0.0450 | 0.1482 | 93.8% | 46 | 0.0730 → 0.0536 → 0.0450 → 0.0390 |
| 灯光闪烁 | 0.0869 | 0.1369 | 12.2% | 7 | 0.1040 → 0.0942 → 0.0869 → 0.0807 |
| 手指按键 | 0.0580 | 0.1216 | 92.8% | 1 | 0.0785 → 0.0661 → 0.0580 → 0.0518 |
| 室内 | 0.0518 | 0.0990 | 97.6% | 1 | 0.0702 → 0.0589 → 0.0519 → 0.0465 |
| 夜景 | 0.0655 | 0.1086 | 85.2% | 4 | 0.0847 → 0.0747 → 0.0655 → 0.0587 |
| 户外 | 0.0485 | 0.1065 | 94.4% | 2 | 0.0746 → 0.0611 → 0.0485 → 0.0395 |
| 人物 | 0.0644 | 0.0923 | 96.6% | 1 | 0.0754 → 0.0687 → 0.0644 → 0.0611 |
| 风景 | 0.0512 | 0.1132 | 89.9% | 1 | 0.0821 → 0.0617 → 0.0512 → 0.0427 |

### 6.3 对应 §3 判定结论

- **`search_min_score_text`**：10/10 中位数落在 `0.045~0.087`，9/10 的 `< 0.08` 占比达 80%~98% → 已下调默认值为 `0.03`。
- **条件层切分方式**：9/10 的 `max_gap_rank` 落在 1~9，中段无稳定断层 → 维持现有分位数切分。
- **`SEARCH_WINDOW_INITIAL`**：`R100 → R300 → R600 → R1000` 全部平滑下降 → 维持不变。
- **centering**：仍缺画面级评测集 → 继续暂缓。

### 6.4 增强路线下游修复与 A/B 实测

修复副路 diversity 基线后，A/B 实测暴露出两个下游问题，均已修复：

1. **RRF 分数尺度塌缩**：原 `top_cosine * (rrf / top_rrf)` 会把有副路查询的中位数从 `0.045~0.087` 压到 `0.008~0.013`（导致 `0.03` 阈值误杀 80%+ 结果）。改为按 RRF 名次保序映射到主路自身降序 cosine 分布（严格非增，确保 `condition_layers` 等下游按 score 重排不破坏 RRF 顺序）。
2. **中文切词产残缺子串**：原 `_CJK_STOP` 误含方位/场景实义字（如 `户外 → 户`），且全滑窗 n-gram 产生跨边界碎片（`孩微笑`、`车行驶`、`灯光闪`、`指按键`、`一个`）。改为仅按虚词分段 + 词表整词匹配 + 4 字对称二分 + 常见量词头剥离。
3. **`MIN_ROUTE_COSINE = 0.18`**：实测近义/跨语言副路在 `0.886~0.991`，保留作异常兜底不改动。

修复后 A/B 实测（`top_k = 1200`，`mono=True` 表示严格非增）：

| 查询 | OFF 中位 | ON 中位 | ON `< 0.03` | ON 实际副路 |
|---|---:|---:|---:|---|
| 一个人走路 | 0.0726 | 0.0732 | 0 | `走路` |
| 女孩微笑 | 0.0525 | 0.0487 | 0 | `女孩`, `微笑` |
| 汽车行驶 | 0.0450 | 0.0450 | 0 | `行驶`, `car` |
| 灯光闪烁 | 0.0869 | 0.0864 | 0 | `灯光` |
| 手指按键 | 0.0580 | 0.0580 | 0 | `按键` |
| 跑步 | 0.0596 | 0.0596 | 0 | `奔跑`, `run` |
| 户外 / 室内 / 夜景 / 人物 / 风景 | 0.048~0.065 | 0.048~0.065 | 0 | *(无副路)* |

`text_search_enhance_enabled` 暂维持默认关闭（多路查询耗时约为单路的 2~3 倍），用户手动开启后不再出现分数塌缩与残字副路。

---

## 附录：相关位置

| 事项 | 位置 |
|---|---|
| diversity 判定 | `src/services/text_search_enhance.py:323` |
| 阈值常量 | `src/services/text_search_enhance.py:25-26` |
| 条件层分位切分 | `ui/controllers/condition_layers.py:177` |
| 默认阈值 | `src/app/config.py:110-114` |
| 配置迁移（旧 0.2 → 分模式默认） | `src/app/config.py:601-610` |
| 窗口常量 | `src/storage/config_store.py:311` |
