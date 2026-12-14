# VideoSeek 1.0.96：数据工作台（方案）

> 状态：方案优化定稿中（2026-12-14 评审修订）。开发排在 1.0.95 正式版发布之后启动。
> 历史：本文件由会话内草案修订而来，修订点见文末「修订记录」。

## 0. 一句话

把「素材 → 分析 → 稿件 → 时间轴」这条数据流做成可见、可干预的工作台；编排交给 agent，剪辑交给专业软件。

## 1. 定位与边界

| 做 | 不做 |
|---|---|
| 把视频变成**可查询的数据**（向量/台词/标签） | 教 agent 怎么编排 |
| 把数据**可靠地交出去**（MCP / Agent API） | 多轨时间轴 / 转场 / 特效 |
| 展示 agent 的**步骤与产物** | 模拟界面操作 / 动画演示 |
| **单轨**粗排 + 渲染预览 | 和平台对抗的格式转换（剪映草稿等） |

**判断标准：这句话是在告诉模型「有什么」，还是在教它「怎么做」？** 后者一律不进产品。

## 2. 模块

| # | 模块 | 内容 | 数据来源 |
|---|---|---|---|
| 1 | **素材检索** | 搜索框 + 结果块 + 预览图 | `search_controller` / search 服务 |
| 2 | **预览** | 播放选中片段 / 当前段 | VLC（已有，复用现有预览组件） |
| 3 | **文案** | 用户文案或 agent 生成的解说稿 | 新增（workbench script） |
| 4 | **分析** | VL 标签、OCR 台词、证据 | `evidence_tags_store` / `dialogue_transcript_store`（字幕库，RapidOCR；ASR 已弃用） |
| 5 | **时间轴** | **单轨**片段序列，`id`/入出点/候选 | 新增（数据驱动） |
| +6 | **步骤/状态** | agent 的任务步骤与进度 | 新增（事件流，见 §4） |

**关键调整：** 时间轴从「多轨」砍成单轨，字幕/音频作为**片段附属层**；新增**步骤面板**。

**布局：**

```
┌──────────────┬───────────────────────┐
│ 素材检索      │       预览             │
│ ──────────── │                       │
│ 分析          │                       │
├──────────────┴───────────────────────┤
│  时间轴（单轨）                        │
├──────────────┬───────────────────────┤
│ 步骤          │       文案             │
└──────────────┴───────────────────────┘
```

**窗口形态：** 主窗口内新增工作台**页面**（页面包 `ui/windows/workbench/` + 侧栏一项），不开独立顶级窗口；预览区复用现有 VLC 预览组件，不另起播放器；业务逻辑不进 `ui/windows/gui.py`。

**页面注册：** 1.0.96 走**内置页**路线——`ui/windows/gui.py` 的 `_BUILTIN_NAV_PAGE_ORDER` 增加一项（仅注册元数据，不是业务逻辑），页面工厂与业务全部在 `ui/windows/workbench/`。页面工厂单独成文件（`ui/windows/workbench/page.py`），注册处只负责调用——为后续迁移到插件注册表（`src/app/plugins.py` 的 `PluginRegistry.register_page`）留出可能。插件注册表机制可用但目前只有测试在调，内置页走那条路没有先例，故本版本不采用。

## 3. 数据模型

**时间单位：** 全模型统一用**秒**（float），与 search hits、`export_timeline` items、`extract_frames` 契约一致。帧号只是 UI 吸附/显示的派生值，需要时按各 `src` 的 fps 换算，不进数据模型。

**时间轴（Timeline）：**

```json
{
  "rev": 7,
  "segments": [ ... ]
}
```

- `rev`：单调递增版本号。`get` 返回，`put` 必须携带匹配值，不匹配返回 409（见 §4）。桌面 UI 的每次编辑同样递增 `rev`。

**段（Segment）：**

```json
{
  "id": 3,
  "src": "D:/lib/a.mp4",
  "in": 12.4,
  "out": 18.2,
  "at": 30.0,
  "label": "雨夜 · 特写",
  "candidates": [
    {"src": "D:/lib/a.mp4", "in": 12.4, "out": 18.2, "score": 0.42, "best": true},
    {"src": "D:/lib/b.mp4", "in": 51.0, "out": 56.8, "score": 0.39}
  ]
}
```

**规则：**

- `id` 必须在数据里（不能在 UI 临时生成）；单调分配，**删除后不重用的**，agent 引用已删 `id` 得到明确 `not_found`。
- `candidates` 为 **0..n**；`best` 唯一且指向当前生效候选。手动从搜索结果添加的段允许只有 1 个候选（此时「换候选」禁用）；**agent 排时间轴产出的段必须带 ≥2 候选**（agent 侧约束，写入 Agent 契约文档）。
- `at` 为该段在时间轴上的排布位置，由模型根据前序段时长推导，UI 拖拽后重算。
- `at` 是**派生值**：序列化时写入仅为可读性与调试，**反序列化时无条件按前序段时长重算**，内存模型是唯一权威。手改 JSON 不得改变排布；读到与重算不一致的 `at` 直接以重算值为准。
- 任何会改变时长的操作（删段、改入出点、切换候选）之后都必须调用 `recompute_offsets()` 重排后续段的 `at`。

**步骤事件：**

```json
{"step": "transcribe", "status": "running", "progress": 0.6}
{"step": "pick_shots", "status": "done", "result": {"count": 12}}
{"step": "compose",    "status": "failed", "error": "候选不足"}
```

**产物契约：**

| 步骤 | 输入 | 输出 |
|---|---|---|
| 转写 | 视频 | `[{start, end, text}]`（OCR 字幕） |
| 找镜头 | 查询 | `[{src, in, out, score, thumb}]` |
| 打标 | 片段 | `[{tag, confidence}]` |
| 写稿 | 素材 + 主题 | `[段落]` |
| 排时间轴 | 稿件 + 片段 | `[Segment]`（≥2 候选/段） |

**硬规则：每步产物可序列化，且能单独重跑。**

**持久化：** 时间轴 + 文案自动落盘 JSON 到应用数据目录（**不放进已索引的库目录**），进程内状态仍是唯一权威，文件仅用于恢复。这与「每步产物落盘可重跑」是同一个对策。

## 4. 对 agent 的接口

新增五个 MCP 工具（真身在 Agent API HTTP 层，MCP 只是 stdio 薄转发）：

| 新增 | 作用 | HTTP 路由（拟） |
|---|---|---|
| `get_timeline` | 返回 `{rev, segments}` | `GET /api/v1/workbench/timeline` |
| `put_timeline` | 写入时间轴；须带 `rev`，不匹配 409；`force=true` 可覆盖 | `PUT /api/v1/workbench/timeline` |
| `report_step` | 推送步骤事件（可多条），进进程内事件流 | `POST /api/v1/workbench/steps` |
| `get_script` | 读取当前文案 | `GET /api/v1/workbench/script` |
| `put_script` | 写入文案 | `PUT /api/v1/workbench/script` |

其余复用：`search` / `extract_frames` / `sync_status` / `export_timeline` / `videoseek_quickstart`

**并发语义：** 工作台是「用户 + agent」双写者，但**两者都在桌面进程内**。

- 写入路径只有一条：`workbench_service` 内的 `TimelineStore`。**所有写入（UI 编辑、agent `put_timeline`）必须在同一把锁内完成「校验 rev → 应用 → rev+1」三步**，杜绝 lost update。
- **agent 的 `put_timeline` 必须携带 `rev`**；与当前不一致时返回 409 + 当前 `rev`，agent 应 `get` 后合并重试；`force=true` 可跳过校验直接覆盖。
- **UI 编辑不校验 `rev`**：UI 是本进程权威，直接改并 `rev+1`。**这个不对称是刻意的**，必须写进 agent 契约——否则 agent 会误以为自己的 `rev` 长期有效。
- 落位：锁在 `src/services/workbench_service.py` 的 `TimelineStore` 内部；`src/web/agent_api/workbench.py` 只做参数校验与状态码映射，不持有状态。

`put_script` 同理。

**步骤事件流：** `report_step` → HTTP 层 → 桌面进程内发布/订阅 → 步骤面板订阅渲染。进程内 pub/sub 只是消费端，**入口必须是 MCP 工具**，否则 agent 流程下面板永远为空。

**导出（复用现有 `export_timeline`）：** Segment 直接映射为 items `{video_path, start_sec, end_sec}`。

**导出语义（契约）：** items **不含时间轴位置**。导出结果是「按 `at` 升序、**紧凑排列**的源片段序列」，**不复刻时间轴上的空隙**。工作台 UI 必须在导出前显式提示这一点（例如「导出为紧凑排列，空隙不保留」），`docs/for-agents.md` 的 `export_timeline` 条目同步写明，避免 agent 误以为导出会复刻布局。

> 给 items 增加可选 `gap_sec`（或 `at`）以保留空隙，需要改 `src/web/agent_api/timeline_export.py` 与 `src/services/fcpxml_export_service.py`（`_prepare_shot_list_timeline` 需支持显式 offset），动的是已发布通道，风险高于新页面——**1.0.96 不做，排到 1.0.97 单独评估**。

三个现有约束写进契约：

- 上限 `MAX_TIMELINE_CLIPS = 256`；超出报错不截断。
- 超时返回 `engine_busy`，减少段数或改 `output=manifest` 重试。
- 默认按起点 ±1s 去重——工作台里「同一镜头重复使用」会被静默删除，导出重复镜头时**必须传 `dedupe=false`**。

## 5. TODO（三期）

### P0 · 数据层（无 UI）

- [ ] `Segment`/`Timeline`/`StepEvent` 数据模型 + JSON 序列化（稳定 `id`、`rev`、`candidates`）
- [ ] 时间轴纯函数操作：插入/删除/移动/改入出点（`src/domain/timeline_ops.py`）
- [ ] `recompute_offsets()` 纯函数：按前序段时长重算全部 `at`（删段后后续前移、候选切换后时长变化）
- [ ] 撤销栈：数据层实现，**只接 UI 编辑**；agent 整盘 `put` 作为单个 undo 帧
- [ ] `candidates`：每段 0~n 候选 + `best`；agent 侧 ≥2 约束写入契约
- [ ] 步骤事件流：发布/订阅（进程内）+ `report_step` HTTP 入口
- [ ] 自动落盘（时间轴 + 文案 JSON，应用数据目录）
- [ ] `rev` 并发语义（409 / force）
- [ ] 单测

### P1 · 展示层（单轨，只读优先）

- [ ] 工作台页面包 + 侧栏入口（`ui/windows/workbench/`）
- [ ] 时间轴控件（QGraphicsView，单轨；scene 严格由数据模型驱动）
  - [ ] 片段块：缩略图 + 时长 + 编号
  - [ ] 点击选中 → 预览播该段
  - [ ] 拖拽移动 / 拖边界改入出点
  - [ ] **生命周期约束（实现要求）**：item → view 用弱引用（`weakref.ref`），不得让 scene item 强引用 view（成环会把析构推迟到 GC 阶段）；不得把 `destroyed` 信号连到本对象的绑定方法（self 环），资源释放走 `closeEvent`；控件必须在 `QApplication` 之前析构（测试里显式 `deleteLater()` + `processEvents()`）
- [ ] 步骤面板（订阅事件流）
- [ ] 素材检索面板（精简版）
- [ ] 分析面板（只读）

### P2 · agent 接入 + 交互

- [ ] MCP `get_timeline` / `put_timeline` / `report_step` / `get_script` / `put_script`
- [ ] 右键「换候选」（候选 <2 时禁用）
- [ ] 「让 agent 换这一段的候选」（带 `segment_id`）
- [ ] 文案面板编辑
- [ ] 渲染预览：**按 Segment 列表 concat 出一个预览 mp4**（复用 clip_export + ffmpeg）；整条连续播放维持不做

## 6. 明确不做

| 不做 | 理由 |
|---|---|
| 多轨时间轴 | 等于做剪辑软件 |
| 连续播放整条时间轴 | VLC 切媒体 + 精确 seek 最贵；用渲染代替 |
| 转场/特效/调色 | 专业软件地盘 |
| 剪映草稿生成（新增维护） | 对抗式维护；现有 `export_timeline` 保留为导出通道，编排交给 agent |
| agent 操作界面的可视化 | 用数据流展示，不做动画 |
| 内置编排流程提示词 | 会随模型变强而过时 |

## 7. 风险与对策

| 风险 | 对策 |
|---|---|
| 时间轴 UI 拖成无底洞 | P1 只做单轨+拖拽+改边界；吸附/多选/撤销 UI 后置（数据层撤销已在 P0） |
| 预览 ≠ 渲染 | 两边**共用同一套 Segment 数据** |
| agent 中途失败全盘重来 | 每步产物落盘可重跑；时间轴/文案自动落盘 |
| 用户与 agent 互相覆盖写入 | `rev` + 409 + `force`；桌面 UI 为本进程权威 |
| 步骤面板无数据 | `report_step` 作为事件唯一入口写进契约，agent 不发则面板显示「agent 未上报」 |
| 导出静默丢段 | 重复镜头导出走 `dedupe=false`；256 上限报错不截断 |
| 文案定位不清 | 第一版只当文本便签 |

## 8. 验收标准

```
1. 搜到片段 → 加入时间轴 → 有稳定编号
2. agent 通过 MCP 读写时间轴（rev 冲突返回 409，force 可覆盖）
3. agent 通过 report_step 上报的步骤在步骤面板可见
4. 右键能换候选（候选 <2 时禁用并提示）
5. 能导出（复用现有 export_timeline，重复镜头 dedupe=false）；导出结果段数与顺序与时间轴一致，UI 有「空隙不保留」的明确提示
6. 全过程在步骤面板可见；agent 未上报时有明确空态
```

**1.0.95 不含本方案**（= 条件式收窄 + MCP 增强 + 修复）。全部进 1.0.96。

## 9. 代码落位与文档义务（开工时对照）

| 方案件 | 落位 |
|---|---|
| 数据模型 + 序列化 | `src/domain/timeline.py` |
| 纯函数时间轴操作 | `src/domain/timeline_ops.py` |
| 撤销栈 / rev / 落盘 / 事件流 | `src/services/workbench_service.py` |
| HTTP 路由 | `src/web/agent_api/workbench.py`，注册进 `service.py` |
| MCP 薄工具 | `src/web/mcp_server.py` |
| 工作台页面 | `ui/windows/workbench/`（业务不进 `gui.py`） |
| 单测 | `tests/test_timeline_ops.py`、`tests/test_agent_api_workbench.py`，扩 `test_mcp_server.py` |

文档义务（AGENTS.md）：`src/app/i18n.py` 中英文两处；`docs/for-agents.md` 契约；`docs/ai/pipelines.md` 链路。

具体条目：

| 文档 | 需要补的内容 |
|---|---|
| `src/app/i18n.py` | 工作台页面名、面板标题、状态文案（中英各一套） |
| `docs/for-agents.md` | 5 个新工具的契约；`put_timeline` 的 `rev`/409/force 语义；**UI 编辑不校验 rev 的不对称**；**导出为紧凑排列、空隙不保留**；重复镜头需 `dedupe=false` |
| `docs/ai/pipelines.md` | `report_step` 作为步骤事件的唯一入口；agent 未上报时步骤面板显示空态 |

## 10. 已核对的代码事实

方案引用到的既有契约逐条核对过，均属实，开发时可直接依赖：

| 方案陈述 | 核实结果 |
|---|---|
| `MAX_TIMELINE_CLIPS = 256` | `src/web/agent_api/constants.py:22` |
| 超时返回 `engine_busy` | 503 已存在（`docs/for-agents.md:77`） |
| 导出默认按起点 ±1s 去重 | `export_timeline` 的 `dedupe` 默认 true，按 `video_path + 起点` 去重 |
| 时间单位统一用秒 | 与 search hits / `export_timeline` items / `extract_frames` 契约一致 |
| `src/domain/` 落位 | 已有 `search_hit.py`、`evidence_bundle.py`，新增 `timeline.py` 不违例 |
| 侧栏插页机制 | `src/app/plugins.py` 的 `register_page` + `resolve_nav_page_order` 可用，但目前只有测试在调，内置页无先例（见 §2） |
| `export_timeline` 无位置字段 | `src/web/mcp_server.py:343-347`；下游 `fcpxml_export_service._prepare_shot_list_timeline` 按数组顺序紧凑排列（见 §4） |

---

## 修订记录

**2026-12-14（评审修订）**，对照本轮评审意见，修订点：

13. **导出语义写进契约**：导出为「按 `at` 升序、紧凑排列」，**不复刻时间轴空隙**；UI 导出前须提示；保留空隙的 `gap_sec` 方案排到 1.0.97。
14. **`at` 定为派生值**：序列化写入仅供可读，**反序列化无条件重算**；新增 `recompute_offsets()` 纯函数。
15. **`rev` 并发补进程内串行化**：所有写入在同一把锁内完成「校验 → 应用 → rev+1」；**UI 不校验 rev 的不对称**写进 agent 契约。
16. **页面注册定稿为内置页路线**：只改 `_BUILTIN_NAV_PAGE_ORDER` 一行，页面工厂单独成文件，为迁移插件注册表留可能。
17. **P1 补 QGraphicsView 生命周期约束**：item→view 弱引用、不连 `destroyed` 到自身、控件先于 QApplication 析构。
18. **新增 §10 已核对的代码事实**，把本轮验证过的既有契约列成表。

**2026-12-13（对照会话草案）**，修订点：

1. **时间单位定死为秒**：草案规则写「帧号」但示例与全链路都是秒；帧号降为 UI 派生值。
2. **candidates 从「至少 2」改为 0..n**：手动添加只有 1 条候选是常态；≥2 保留为 agent 侧约束。
3. **补步骤事件入口**：新增 MCP `report_step` + HTTP 路由，否则 agent 流程面板为空。
4. **补文案入口**：新增 `get_script` / `put_script`（草案完全没提文案怎么进出）。
5. **补并发语义**：`rev` + 409 + `force`；`id` 删除后不重用的。
6. **补持久化**：时间轴 + 文案自动落盘（应用数据目录），对齐「产物落盘」对策。
7. **撤销范围明确**：P0 数据层实现、只接 UI 编辑；agent put 作为单个 undo 帧（草案与风险表互相矛盾）。
8. **窗口形态定稿**：主窗口新页面 + 侧栏项，复用现有 VLC 预览。
9. **P2 渲染预览给出定义**：concat 预览 mp4（clip_export + ffmpeg）。
10. **术语对齐现状**：「ASR/OCR 台词」→ OCR 字幕库（ASR 已弃用）。
11. **导出约束写进契约**：256 上限、engine_busy、`dedupe=false`。
12. **验收标准扩充**：rev 冲突、report_step 可见、候选禁用空态。
