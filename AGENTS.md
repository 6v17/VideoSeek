# AGENTS.md — VideoSeek 协作守则（给所有 AI 编程助手）

> 适用于 Kimi、Cursor、Claude、Codex 等任何在本仓库内改代码的 AI。开工前先读完本文件。
> 更详细的架构/链路规则见 `docs/ai/agents.md`（本地文件，已被 `.gitignore` 忽略）与 `docs/ai/pipelines.md`。

## 0. 仓库与环境

- 唯一产品仓库：`D:\PycharmProjects\VideoSeek`（`github.com/6v17/VideoSeek`）。不存在 VideoSeek-Pro、OSS-first 合并流程，不要建议或执行。扩展功能走插件：插件是独立的包或仓库，只通过 `src/app/plugins.py` 的钩子接入，不与本仓库互相合并（接口见 `docs/architecture.md`「插件」一节）。
- 操作系统：Windows，Shell 为 PowerShell。命令串联用 `;`，不要用 `&&`。
- Python 解释器：`C:\Users\LiuWei\.conda\envs\VideoSeek\python.exe`（conda 环境 `VideoSeek`）。
- 分支：`master` 是受保护主线，人工把关。

## 1. 绝对禁止（Hard Rules）

以下操作**未经用户明确指令一律不做**：

1. **不得 `git push`**（任何分支，包括 `master`）。
2. **不得合并 PR**（`gh pr merge`），不得直接 `git merge` 到 `master`。
3. **不得 `git push --force`、`git reset --hard`、`git clean -fd`、`git checkout -- <file>`**（会丢未提交改动）。
4. **不得删除分支、tag、远程分支**。
5. **不得修改或提交以下内容**：
   - 用户本地配置：`config.json`、任何 `*.local.*`、用户目录下的配置。
   - 数据与索引：`data/`、`lance/`、`model_assets/`、`*.lance`、库/视频/缓存文件。
   - 模型文件：`*.onnx`、`*.bin`、`*.safetensors`、`*.pt`。
   - 密钥与凭据：`.env`、API Key、Token、`remote_links*.txt` 中的真实地址。
   - `.gitignore` 本身（如需忽略新文件，先问用户）。
6. **不得修改远端版本号、更新清单地址、远程库地址**。
7. **不得重写架构**，不得大范围重构抽帧 / embedding / 索引 / 搜索主链路。
8. **不得把业务逻辑塞回 `ui/windows/gui.py`**。
9. **不得扩展 legacy FAISS / npy 写入或搜索路径**（主线是 Lance-only）。
10. **不得跨包 import `_private` 符号**。
11. **不得把时间轴编辑器的代码加回本仓库**（草稿模型、网页时间轴、剧情数据流及其测试）；这类功能以插件形式存在，本仓库只提供钩子。

## 2. 工作流程（必须遵守）

### 2.1 开工前

1. `git status` 和 `git branch --show-current` 确认当前状态。
2. 若在 `master` 上：**先建新分支**，例如 `git switch -c kimi/<简短主题>`。不要直接在 `master` 上改。
3. 先读入口与所属链路文件，再动手。

### 2.2 改动中

- 最小补丁，只修需求相关的文件。
- 不顺手改无关代码、格式、注释。
- 新增功能链或改变执行顺序/持久化结构时，同步更新 `docs/ai/pipelines.md`（或说明不需要的原因）。

### 2.3 完成前（必做）

1. `git diff --stat` 与 `git diff` 自查，确认没有误改上面"禁止"清单里的文件。
2. 对改动的 Python 文件做语法校验：
   ```powershell
   C:\Users\LiuWei\.conda\envs\VideoSeek\python.exe -m py_compile <改动的文件>
   ```
3. 运行相关测试，例如：
   ```powershell
   C:\Users\LiuWei\.conda\envs\VideoSeek\python.exe -m unittest tests.test_text_search_enhance
   C:\Users\LiuWei\.conda\envs\VideoSeek\python.exe -m pytest tests/ -q
   ```
   涉及 embedding / 索引链时，按 `docs/ai/agents.md` 的要求跑更完整的测试。
4. 测试没过，不要 commit。

### 2.4 提交

- 只在用户要求时 `git commit`。
- 每个改动单独一个 commit，信息一行，格式 `fix:` / `feat:` / `ui:` / `tests:` / `docs:` / `copy:` / `bench:` 之一。
- 提交前用 `git add <具体文件>`，不要 `git add -A` / `git add .`。
- **不推送**。推送由用户自己决定。

## 3. 回复格式

每次完成任务后的回复固定包含：

1. **变更范围**：改了哪些文件，每个文件改了什么。
2. **验证结果**：跑了哪些命令，结果如何。
3. **剩余问题**：未验证的部分、已知风险、需要用户决定的事项。

不确定的地方直接问，不要猜。

## 4. 代码与产品要点（速查）

- **检索主链**：抽帧 → embedding → Lance 索引 → 搜索。入口与所属文件见 `docs/ai/agents.md`「Ownership」一节。
- **引擎入口**：统一走 `get_engine()`、`get_active_embedding_spec()`、`search_assets` / `lance_store`，不要复制业务逻辑。
- **文搜增强**：`src/services/text_search_enhance.py`。默认关闭（`text_search_enhance_enabled`）。修改时注意：
  - RRF 分数必须保持 cosine 尺度（`search_min_score_text` 按此过滤）。
  - 副路需保持 `顺序 = RRF 排序` 的单调性。
- **搜索阈值默认**：`src/app/config.py` 的 `DEFAULT_CONFIG`，不要在没有实测数据时修改。
- **i18n 文案**：`src/app/i18n.py`，中英文两处都要改（zh 在前，en 在后）。
- **UI 测试**：Qt 相关用 offscreen 的 `unittest`，不要靠手动点浏览器验证。
- **插件**：钩子在 `src/app/plugins.py`，接口见 `docs/architecture.md`「插件」一节；核心不 import 任何插件。改了钩子签名或插件用到的内部接口时，同级目录若有 `videoseek-plugin-*` 插件仓，把它们的测试也跑一遍（见 `docs/ai/agents.md`「插件」）。
- **报告目录**：`reports/` 下是分析报告，修改时只补充，不删除已有结论。

## 5. 仓库里的文档索引

| 文件 | 用途 |
|---|---|
| `docs/ai/agents.md` | 详细的协作规则、Ownership、高风险文件清单（本地文件） |
| `docs/ai/pipelines.md` | 各链路的输入输出与流程 |
| `docs/architecture.md` | 整体架构 |
| `docs/for-agents.md` | 对外 Agent API 契约 |
| `docs/planned_features.md` | 尚未实现的规划功能（不要当作已有功能实现） |
| `docs/video_understanding_ai_edit_flow.md` | 视频理解 → AI 剪辑（Recap）流程图 |
| `reports/` | 分析与方案报告 |
