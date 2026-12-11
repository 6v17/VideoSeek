# UI 视觉走查记录 — 2026-12-10/11

双主题（深/浅）离屏渲染走查 + 修复流水。供后续回溯，不改写本文档已有结论。

## 走查方法

- 渲染脚本在 `.kimi_ui_shots/`（未入库）：`snap.py`（搜索页/表格/网格/侧栏/库页）、`snap_pages.py`（设置/字幕库/图库/理解页）、`snap_dialogs.py`（13 个对话框 + 右键菜单）、`snap_main.py`（真 MainWindow 六页面整窗）、`snap_status.py`（状态条候选）。
- `QT_QPA_PLATFORM=windows` 渲染，截图前必须显式应用主题 + zh 文案，否则是伪影。
- 裸 grab 页面/对话框时透明背景渲染成白色：理解页向导条「发白」即此类伪影，真机窗口内正常，**不要**当 bug 修。
- 字幕库/图库空 body、赞赏码/二维码空白、按钮无文字，均为渲染脚本没打文案/运行时加载，非 bug。

## 已修复并推送（分支 kimi/table-score-polish）

| 提交 | 内容 |
|---|---|
| `dbe89a5` | 表格视频列左对齐 + ElideMiddle；相似度列迷你分数条；缩略图呼吸微光；预览传输条主题切换尺寸修复 |
| `6b4d914` | 搜索结果状态块中性灰底；状态行进度条收细 14px 圆角，百分比 `__TEXT__` 双主题可读（初版 `__INVERSE_TEXT__` 浅色主题不可见，渲染对比后改正） |
| `781447c` | 设置页「快速图搜」节标题与「邻域重排」开关去重（中英 i18n + 防回归测试） |
| `eb96126` | About 对话框简介框按内容收紧（showEvent 一次性量高），长文仍可滚动 |

测试：`tests/test_status_surface_styles.py`、`tests/test_about_dialog_body_fit.py`、`tests/test_settings_form_rows.py` 新增防回归用例；每轮全量 pytest 通过（2167 passed 收官）。

## 走查确认无需处理

- 搜索结果表格/网格/侧栏/库页：分数条、shimmer、左对齐、工具栏语义色（绿=添加 蓝=主操作 黄=清理失效 红=删除）均正常。
- 13 个对话框 + 右键菜单 × 双主题：样式、对比度、按钮层级全部正常。
- 主窗口六页面整窗 × 双主题：布局协调。图库「pictures」两行是分组节点 + 子文件夹节点，非重复渲染。
- 托盘菜单走全局 QSS（同右键菜单规则），「停止索引」仅任务运行时出现。
- 无启动画面（splash）实现，启动即主窗口。

## 已知渲染坑（复用脚本前先看）

1. `QProgressBar` 条内百分比文字：Qt 只在条中心画一次，文字颜色必须同时可读于轨道和填充块——`__TEXT__` 两主题都满足，`__INVERSE_TEXT__` 浅色主题不可见。
2. `QTextBrowser` sizeHint 有下限，短内容会撑出死空间；按 `document().size().height() + 2×margin + 24px` 收紧可靠（余量小于 ~20px 会触发滚动条）。
3. 独立 grab 裸 widget 背景全黑/全白，必须包 `VSCard(variant="panel")` 或放进真窗口。

## 留作备选的观感项（设计使然，不建议动）

- 理解页步骤一表单下方留白偏大：步骤卡片跨五步共享，后续步骤会用满。
- 侧栏底部「抽帧/检索/队列」空值显示「-」：运行中即有数值。
- 设置页 FPS 芯片「0-10m=2 | 10m-=1」字样压缩：是采样规则摘要，点开为规则编辑器。

## 换行标签布局塌陷排查（2026-12-11 追加）

- 现象：自动换行 QLabel 被 stretch 挤到字体最小高度、文字上下被裁。判定成立的条件比直觉窄。
- 已验证的安全形态：单个尾部 stretch（高随 heightForWidth 走，不裁）、全项目带布局级对齐的 stretch 三明治（LibraryEmptyState，库页空态截图确认正常）。
- 唯一确认的坏形态：非对齐 hfw 部件被两个 stretch 竖直夹住且自身有宽度上限（搜索结果空态簇，result_view.py 已改 AlignCenter 居中修复，见 CHANGELOG Fixed）。
- 全仓扫描结论：addStretch × wordWrap 交叉比对后，除上述一处外无其他真三明治；table_views 空态、预设管理空态、理解服务表单、图库信息卡、路径重绑、内嵌预览详情均为单个尾部 stretch，实测 height == heightForWidth，无需处理。不要把「对齐加固」当惯例顺手加——无收益且扰动布局时机。
- 复测脚本：`.kimi_ui_shots/probe_hfw_truth.py` / `probe_sandwich_truth.py`（判据必须用 heightForWidth(实际宽度)，sizeHint 是理想窄宽高度，直接比会误报）。
