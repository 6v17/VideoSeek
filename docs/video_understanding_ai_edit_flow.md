# 视频理解与 AI 剪辑（Recap）流程图

> 本文档用于快速回顾 VideoSeek「视频理解 → 解说剪辑（Recap）」的端到端链路、断点续跑入口与对应模块。
> 下一版规划（按需 VLM、文案主时钟、长视频粗稿，未实现）：[`ai_edit_architecture.md`](ai_edit_architecture.md)。

## 1. 端到端总览

```mermaid
flowchart TD
    V[原片视频 + 本地索引元数据] --> U1

    subgraph S0["阶段 0 · 视频理解证据（understanding_service.py）"]
        U1[视觉/运动/分块证据\nunderstanding_service.py]
        U2[台词/硬字幕线索\nunderstanding_dialogue.py]
        U3[标签与证据落盘\nEvidence Bundle JSON]
        U1 --> U3
        U2 --> U3
    end

    U3 --> P0[打包解说素材包\nrecap_pack.py · build_recap_pack\nrecap_spine.py / recap_motion.py]

    P0 --> S1_IN{start_from 入口}

    subgraph S1["阶段 1 · 剧情规划与解说词草稿（plan / plan_only）"]
        PL1[结构与分幕规划\nrecap_plan_pipeline.py\nrecap_plan_acts.py]
        PL2[补漏 / 合并 / 覆盖校验 / 归一化\nrecap_plan_gaps.py · recap_plan_merge.py\nrecap_plan_cover.py · recap_plan_normalize.py]
        PL3[节拍时长预算分配\nrecap_focus.py · allocate_beat_budgets]
        PL4[按节拍生成解说词草稿\nrecap_vo_draft.py · recap_vo_budget.py]
        PL5[(落盘 *_recap_beats.json\nrecap_io.py)]
        PL1 --> PL2 --> PL3 --> PL4 --> PL5
    end

    subgraph S2["阶段 2 · 多波次选镜与剪辑点对齐（match）"]
        M1[按节拍多波次画面匹配\nrecap_match.py · recap_match_waves.py]
        M2[弱匹配镜头重配\nrecap_rematch.py]
        M3[选镜构建 / 前后留白 / 时长贴合\nrecap_cut_build.py · recap_cut_pad.py\nrecap_cut_fit.py · recap_cuts.py]
        M4[(落盘 *_recap_cuts.json\nrecap_io.py)]
        M1 --> M2 --> M3 --> M4
    end

    subgraph S3["阶段 3 · 字幕润色、语速对齐与导出（captions）"]
        C1[按镜头生成/润色解说字幕\nrecap_captions.py · recap_caption_prompt.py\nrecap_vo_pipeline.py · recap_vo_edit.py]
        C2[口语清洗 / 字幕切分 / 时钟对齐\nrecap_vo_scrub.py · recap_vo_units.py\nrecap_vo_post.py · recap_clock.py]
        C3[时间线排布与导出\nsrc/media/fcpxml.py]
        OUT1[FCPXML 工程文件]
        OUT2[SRT 解说字幕文件]
        C1 --> C2 --> C3
        C3 --> OUT1
        C3 --> OUT2
    end

    S1_IN -->|plan / plan_only| PL1
    S1_IN -->|match\n读取 *_recap_beats.json| PL3
    S1_IN -->|captions\n读取 *_recap_cuts.json| C1

    PL5 -->|plan 模式继续| M1
    PL5 -.->|plan_only 模式在此结束| END_PLAN([仅输出剧情规划])
    M4 --> C1
```

## 2. 断点续跑入口（`generate_recap_timeline(..., start_from=...)`）

| `start_from` | 起点 | 依赖产物 | 说明 |
|---|---|---|---|
| `plan_only` | 阶段 1 | Evidence Bundle | 只跑剧情规划 + 解说词草稿，落盘 `*_recap_beats.json` 后停止，便于人工改稿 |
| `plan`（默认） | 阶段 1 | Evidence Bundle | 全流程跑完：规划 → 选镜 → 字幕润色 → FCPXML + SRT |
| `match` | 阶段 2 | `*_recap_beats.json` | 复用已保存（或人工编辑过）的剧情规划，重算预算/草稿并重新选镜与导出 |
| `captions` | 阶段 3 | `*_recap_cuts.json` | 复用已保存的选镜表，只重跑字幕润色、清洗与导出 |

## 3. 核心模块速查

| 层级 | 文件 | 职责 |
|---|---|---|
| 总编排入口 | `src/services/recap_service.py` | `generate_recap_timeline` 主控，串联三阶段与进度/停止回调 |
| 理解证据 | `src/services/understanding_service.py` | 抽块推理、断点续跑并写入 Evidence Bundle JSON |
| 常量与 Prompt | `src/services/recap_constants.py`、`src/services/recap_prompts.py` | 时长/语速/复用率阈值，以及各阶段中英文 System/User Prompt |
| LLM JSON 解析 | `src/services/recap_llm_json.py`、`src/services/recap_runtime.py` | 远程 LLM 调用、容错解析与运行时辅助 |
| 中间产物读写 | `src/services/recap_io.py` | `*_recap_beats.json`、`*_recap_cuts.json` 读写与路径解析 |
| 导出 | `src/media/fcpxml.py` | `layout_clips_on_timeline` 与 `write_srt` |
