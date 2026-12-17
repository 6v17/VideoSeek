# AI 剪辑架构（长视频粗稿 · 规划待办）

> 状态：**规划中，未实现（backlog）**。维护者手绘架构存档，后续在现有「视频理解 → Recap」链路上迭代，不另起空壳页面。
> 可编辑源文件：[`assets/AI剪辑架构.excalidraw`](assets/AI剪辑架构.excalidraw)（Excalidraw JSON）。
> 当前已上线实现对照：[`video_understanding_ai_edit_flow.md`](video_understanding_ai_edit_flow.md)。

## 1. 架构总览

核心抽象：**长视频 = 连续的 chunk 分块（切分好的镜头，含时间区间）+ 稀疏分布的字幕证据（OCR 台词 + 时间区间 + 声线）+ 向量索引（自带语义搜索）+ 按需生成的 VLM 视觉描述**。

```mermaid
flowchart TD
    V[一个完整的长视频] -->|OCR 处理| SUB[零星分布字幕段落<br/>台词 + 时间区间信息]
    V -->|抽帧推理| IDX[连续 chunk 分块 + 向量索引<br/>候选分镜 · 自带语义搜索]
    IDX -.->|按需推理：先出大纲与文案后<br/>对单元时间窗及前后相邻范围抽帧| VLM[每个 chunk 附加 VLM 描述]

    SUB -->|投喂字幕数据| AI[AI]
    REQ[用户需求] --> AI
    AI --> OUTLINE[规划大纲]
    OUTLINE -->|用户文案 / 生成文案| SCRIPT[文案生成]
    SCRIPT -.-> TTS[TTS？（后置）]
    SCRIPT --> PICK{选镜}
    VLM -->|投喂视觉描述| PICK
    PICK -->|借用能力：语义搜索，补镜| IDX
    PICK --> CUT[粗稿]
```

## 2. 关键设计决策（讨论已对齐）

1. **VLM 按需推理，不全片预跑**
   - 先由字幕证据 + 压缩目录 + 用户需求产出**大纲与文案**；
   - 再对大纲单元时间窗（如 `t2`）**及前后相邻非本单元范围**（如 `t1尾 ~ t3头`，前后各扩 1~2 个 chunk）抽帧做 VLM 判断；
   - 结果按 chunk 落盘缓存，后续换候选/重跑选镜直接复用。
2. **解说文案先定主时钟，选镜负责核实与补镜**
   - 文案按语速（如 1.25×）估算每段所需画面时长；
   - 选镜在窗口内做 VLM 核实 + 语义搜索补镜，必要时微调单句文案；不静默截断解说、不偷偷给原片变速。
3. **Token 控制：先粗后细 + 按需取数**
   - 语义检索走本地向量索引（0 token）；
   - 大纲阶段只看 30~60s 合并的压缩目录；精写/选镜只拉大纲命中窗口内的完整 VLM 描述与台词。
4. **选镜去重**
   - 已入选 chunk 记录 `used_by`；按**同视频 + 时间区间重叠**判定重复（非仅 `chunk_id` 相等），候选池可保留并标注"已被使用"。
5. **每步产物落盘可恢复**
   - 大纲、文案、选镜候选、粗稿均为结构化 JSON；界面只是产物的查看/编辑器，单步可重跑，上游变更时下游标记可重跑。
6. **明确边界**
   - 单轨粗稿 + 字幕/音频投影，不做多轨 NLE；不内置编排提示词；不做参考片仿剪/结构克隆；ASR 已弃用，仅 OCR 字幕。

## 3. 与现有链路的差异（为什么要迭代）

现有 `recap_*` 链路（见 `video_understanding_ai_edit_flow.md`）为「全片理解 → 规划 → 选镜 → 字幕润色导出」。本架构在其上调整：

| 维度 | 现有 Recap 链路 | 本架构（待办） |
|---|---|---|
| VLM 视觉描述 | 整片 chunk 预生成 | 大纲/文案后按单元窗口 + 前后扩边**按需推理**并缓存 |
| 文案与画面关系 | 规划分配节拍预算后选镜贴合 | 文案先定主时钟，选镜看图核实 + 语义搜索补镜 |
| 长视频上下文 | 依赖全片证据包 | 压缩目录粗读 + 命中窗口精读，控制 token |
| 去重 | 复用率阈值 | chunk 记号 + 时间区间重叠去重 |
| 人工干预 | `plan_only` / 改 beats / `match` 续跑 | 每步 JSON 落盘可恢复，支持单步重跑 |

## 4. 实施 TODO（待办）

- [ ] **压缩目录接口**：按 30~60s 合并输出「时间码 + 一句话画面 + 有无台词」的粗摘要，供大纲阶段低 token 规划
- [ ] **区间详情接口**：按 `video_id + [t1, t2]` 拉取完整 VLM 描述、标签、OCR 台词与声线
- [ ] **按需 VLM 执行器**：大纲单元窗口 ± 前后 1~2 chunk 调度 VLM，写入 Evidence Bundle 复用缓存
- [ ] **结构化中间产物**：大纲（事件 + 时间窗）、文案（含 `speech_rate` 与 `target_sec` 估算）、选镜表（候选 + 依据 + `used_by` 去重）落盘与版本标记
- [ ] **选镜补镜与去重**：窗口内语义搜索补位 + 同片时间重叠检测
- [ ] **理解页 UI 接入**：在现有视频理解页承载大纲/文案/选镜确认与人工点选入轴，不新建空壳页面
- [ ] **无字幕视频兜底**：字幕覆盖率低时先按 30~60s 均匀抽 chunk 粗扫出大纲
- [ ] **TTS（后置评估）**：解说音频合成与音频轴对齐

## 5. 可复用的现有模块

| 能力 | 现有模块 |
|---|---|
| chunk 证据生成与缓存 | `src/services/understanding_service.py`（Evidence Bundle JSON） |
| OCR 字幕与声线 | `src/services/subtitle_index_service.py`、`src/storage/dialogue_transcript_store.py`、`src/services/speaker_cluster_service.py` |
| 向量语义搜索 | `src/services/search_service.py`、`src/storage/lance_store.py`、MCP `search` |
| Recap 规划 / 选镜 / 导出基线 | `src/services/recap_*.py`、`docs/video_understanding_ai_edit_flow.md` |
| 时间线导出 | `export_timeline`（FCPXML / 剪映 / Premiere XML，紧凑排列） |
