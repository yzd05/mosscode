<div align="center">

<img src="docs/logo.svg" alt="MossCode" width="112" />

# MossCode

**跑在终端和编辑器里的开源 AI 编程助手**

**简体中文（当前）** | [English](README.en.md)

本机 16K 小模型护栏 · `/expert` 单次云端补丁 · 终端内联界面 · 无界面脚本模式 · PyCharm / Zed 编辑器集成 · 代码地图与精准 Diff · 权限确认与系统沙箱 · 会话回退

[**使用指南**](docs/usage.md) · [**按键与命令**](docs/usage.md#按键与命令) · [**命令沙箱**](docs/reference/sandbox.md) · [**编辑器集成 (ACP)**](docs/reference/acp.md) · [**评测记录**](docs/reference/evaluations.md) · [**更新日志**](CHANGELOG.md)

<p>
  <a href="https://pypi.org/project/mosscode/"><img src="https://img.shields.io/pypi/v/mosscode?style=flat-square&label=PyPI&color=006dad" alt="PyPI" /></a>
  <a href="https://github.com/yzd05/mosscode/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/yzd05/mosscode/ci.yml?branch=main&style=flat-square&label=CI" alt="CI" /></a>
  <img src="https://img.shields.io/badge/Python-3.12%2B-3776ab?style=flat-square" alt="Python 3.12+" />
  <img src="https://img.shields.io/badge/Platform-Windows%20%7C%20Linux%20%7C%20macOS-64748b?style=flat-square" alt="Platform" />
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-brightgreen?style=flat-square" alt="MIT License" /></a>
</p>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/hero-dark.webp" />
  <source media="(prefers-color-scheme: light)" srcset="docs/images/hero-light.webp" />
  <img src="docs/images/hero-dark.webp" width="100%" alt="MossCode 三幕演示：本机 16K 小窗口护栏与早停、/expert 单次脱敏补丁与本机复验、改前审批与系统沙箱及模型热切" />
</picture>

<sub>以上动画由本仓库真实终端界面离线逐帧生成（自动跟随 GitHub 深色 / 浅色模式，三幕循环：本机 16K 护栏与无进展早停 → <code>/expert</code> ≤8 KiB 单次补丁与本机复验 → 改前审批、系统沙箱与 <code>/model</code> 热切）。演示项目为虚构示例。</sub>

</div>

---

## 主要功能

- **本机小模型跑修复闭环，卡住时只向云端求助一次**：`--preset local-small` 面向 16K–48K 窗口的本机模型（Ollama / LM Studio / llama.cpp），只保留 6 个工具（Schema 约 8.1 KiB），每次发送前按「输入 + 输出上限 + 10% 余量 ≤ 实际窗口」硬性校验；长报错先提取失败测试、项目内栈帧与断言差异，连续无实质进展时以 `no_progress` 停止而不是空转（[本机小窗口预设](docs/reference/tools.md#本机小窗口预设)）。这时输入 `/expert`，按 `Ctrl+G` 生成脱敏失败证据（最多 8 KiB，发送前预览字节与费用），云端返回的 `SEARCH/REPLACE` 补丁先做词级 Diff 预演，再由本机原子应用、复验或一键回滚，源码与会话不会自动上传（[单次咨询专家](docs/reference/commands.md#单次咨询专家)）。
- **终端、脚本、编辑器都能用**：在终端里以内联方式交互，保留原生滚动历史和鼠标选中（[界面说明](docs/reference/interface.md)）；自动化与批处理可用 [`moss -p` 无界面模式](docs/usage.md#无界面模式)；安装可选扩展 `mosscode[acp]` 后，还能直接接入 PyCharm、IntelliJ IDEA 与 Zed（[ACP 说明](docs/reference/acp.md)）。
- **先看懂代码，再精准修改**：能按依赖关系梳理整个仓库的代码结构（`repo_map`），支持按类或函数名精准读取片段、多处原子替换并顺带检查语法；输入 `@文件` 即可附上指定文件或代码行（[工具说明](docs/reference/tools.md)）。
- **先给方案再动手，改错了随时退回**：用 `/plan` 让助手只读排查并列出修改计划，确认后再开始改；长任务可以用 `/goal` 设定完成条件自动推进，或用 `/worktree` 开独立 Git 工作树做改动；改乱了按 `Esc Esc` 或 `/rewind` 可把文件和对话一起回退（[会话与回退](docs/reference/sessions.md)）。
- **改前有确认，命令可进系统沙箱**：修改文件和运行命令默认都会弹出预览（含彩色 Diff）等待你确认，按 `Shift+Tab` 可随时切换权限档位（[权限说明](docs/reference/permissions.md)）；开启 `--sandbox` 后，由操作系统把命令写入限制在当前项目内，屏蔽 `~/.ssh` 等凭据目录并按域名控制联网（[沙箱说明](docs/reference/sandbox.md)）。
- **配好环境变量就能直接用**：支持 Anthropic、OpenAI Responses 与 Chat Completions 三种常见接口（[模型服务商](docs/reference/providers.md)）；只要本机已有常见 API 密钥环境变量，无需配置文件就能启动，也可以通过向导复用已有的 Claude Code / Codex 配置，或连接本机 Ollama / LM Studio / llama.cpp；`moss doctor --tool-check` 会向当前模型发一次单工具往返，检查推理后端的工具模板与上下文配置。
- **长对话自动整理，支持按需扩展**：对话变长时自动折叠和整理上下文，支持跨会话记住项目习惯与笔记（[记忆说明](docs/reference/memory.md)），并可按需接入外部 [MCP 工具](docs/reference/mcp.md)、[Skills](docs/reference/skills.md) 与 [Hooks](docs/reference/hooks.md)。

---

## 功能演示

### 1. 权限切换与系统命令沙箱

按 `Shift+Tab` 可在「默认权限 → 接受编辑 → 计划模式」之间即时切换。加上 `--sandbox` 启动后，可用 `/sandbox` 查看当前生效的目录读写与联网边界，命令在操作系统沙箱内运行，不影响项目外的文件和凭据。

<p align="center">
  <img src="docs/images/safety-sandbox.webp" width="100%" alt="权限档位切换与 /sandbox 命令沙箱演示" />
</p>

### 2. 模型搜索切换、文件引用与直接跑命令

输入 `/` 查看命令提示，运行 `/model`（或按 `Alt+M`）实时搜索并热切换不同服务商与本地模型，对话历史不会丢失；输入 `@` 模糊检索并附加项目文件，输入 `!命令` 可不经过模型直接在当前终端执行命令。

<p align="center">
  <img src="docs/images/workflow-showcase.webp" width="100%" alt="/model 实时搜索切换、@文件引用与 !命令直跑演示" />
</p>

### 3. 界面一览

<table width="100%">
  <tr>
    <th width="50%">只读规划与方案审阅（<code>/plan</code>）</th>
    <th width="50%">改前彩色 Diff 与分级授权</th>
  </tr>
  <tr>
    <td width="50%" valign="top"><img src="docs/images/tui-plan.png" width="100%" alt="只读规划与方案审阅界面" /></td>
    <td width="50%" valign="top"><img src="docs/images/tui-approval.png" width="100%" alt="改前彩色 Diff 与分级授权界面" /></td>
  </tr>
  <tr>
    <th width="50%">单次专家补丁预演与本机复验（<code>/expert</code>）</th>
    <th width="50%">多服务商与本地模型切换（<code>/model</code>）</th>
  </tr>
  <tr>
    <td width="50%" valign="top"><img src="docs/images/tui-expert.png" width="100%" alt="单次专家补丁预演与本机复验界面" /></td>
    <td width="50%" valign="top"><img src="docs/images/tui-model.png" width="100%" alt="多服务商模型选择界面" /></td>
  </tr>
</table>

| 常见场景 | 命令示例 | 说明 |
| :--- | :--- | :--- |
| **日常交互开发** | `moss` | 启动内联终端界面，保留原生滚动与复制 |
| **直接下达任务** | `moss "梳理这个项目的核心模块"` | 启动并立刻发送首条指令 |
| **恢复上次进度** | `moss -c` / `moss --resume` | 续接当前目录最近的会话，或从列表选择 |
| **本机小模型** | `moss --preset local-small` | 16K–48K 回环模型使用 6 工具护栏与发包前窗口门禁 |
| **检查工具调用** | `moss doctor --tool-check` | 单工具往返探测，给出 llama.cpp / Ollama / LM Studio 修复建议 |
| **开启系统沙箱** | `moss --sandbox` | 由 Windows MXC / Linux bwrap / macOS Seatbelt 限制命令边界 |
| **脚本与自动化** | `moss -p "运行测试并总结失败原因"` | 无界面模式，支持 `text` / `json` / `stream-json` 输出 |
| **接入 IDE 编辑器** | `moss acp` | 通过 ACP 协议接入 PyCharm、IntelliJ IDEA 或 Zed（需安装 `mosscode[acp]`） |

---

## 安装

需要 Python 3.12 或更高版本，推荐使用 [uv](https://docs.astral.sh/uv/) 从 PyPI 安装：

```bash
uv tool install mosscode
```

如果需要在 PyCharm、IntelliJ IDEA 或 Zed 中使用 `moss acp`，一并安装 `acp` 可选扩展：

```bash
uv tool install "mosscode[acp]"
```

也可以直接从 GitHub 安装最新开发版：`uv tool install git+https://github.com/yzd05/mosscode.git`。装好后进入任意项目目录即可启动：

```bash
cd /path/to/project
moss
```

运行 `moss doctor`（或 `moss doctor --ping`、`--tool-check`）可以检查环境、配置、模型连通性与本机工具调用兼容性。更多升级与平台说明见[安装细节](docs/usage.md#安装细节)。

---

## 配置

如果你已经设置了常见 API 密钥环境变量（`ANTHROPIC_API_KEY`、`OPENAI_API_KEY`、`DEEPSEEK_API_KEY`、`GEMINI_API_KEY`、`OPENROUTER_API_KEY` 等，可选 `MOSSCODE_MODEL` 指定模型），**不需要写配置文件**，运行 `moss` 即可开始使用。

没有环境变量时，首次运行 `moss` 会进入交互式向导（之后随时可在会话里输入 `/connect` 或运行 `moss setup --add` 添加服务）：

- 支持直接复用本机已有的 Claude Code / Codex 配置；
- 支持自动发现本机运行的 Ollama / LM Studio / llama.cpp；
- 密钥默认存进系统凭据管理器（`moss key set`），用 `moss config` 查看当前生效的配置概要。

如果你更习惯手动编辑 `~/.mosscode/config.yaml`，最小配置如下（完整字段见 [config.example.yaml](config.example.yaml) 与[配置说明](docs/usage.md#配置)）：

```yaml
providers:
  - name: deepseek
    preset: deepseek
    model: deepseek-chat
    api_key_env: DEEPSEEK_API_KEY
```

---

## 使用

在交互界面中输入 `/help` 可以随时查看全部命令和快捷键，日常最常用的有：

| 输入 / 按键 | 作用 |
| :--- | :--- |
| `/plan [任务]` | 只读排查代码并提交计划，你批准后再动手修改 |
| `/model` 或 `Alt+M` | 搜索并切换模型服务，保留当前对话上下文 |
| [`/expert`](docs/reference/commands.md#单次咨询专家) | 本机模型卡住时：`Ctrl+G` 填入脱敏失败证据，预览字节与费用后单次发送，词级 Diff 预演后 `Ctrl+A` 应用、`Ctrl+T` 本机复验、`Ctrl+Z` 回滚或 `Ctrl+L` 交回本机继续 |
| `/thinking` | 调节思考强度（`off` / `low` / `medium` / `high`） |
| `/rewind` 或 `Esc Esc` | 选一条历史消息，把文件和对话一起退回到当时 |
| `/goal [条件]` | 设好验收条件，助手每轮完成后自查，未达成则继续推进 |
| `/worktree` | 创建或管理独立的 Git 工作树，不干扰当前分支 |
| `/sandbox` | 查看当前系统命令沙箱的读写和联网限制 |
| `Shift+Tab` | 切换权限档位（默认权限 / 接受编辑 / 计划模式） |
| `@文件` / `@文件#L10-30` | 模糊搜索并把文件内容或指定行段附进消息 |
| `!命令` | 不经过模型，直接在当前项目目录执行命令 |

完整按键表与命令参数见[按键与命令](docs/usage.md#按键与命令)。

---

## 架构

终端交互界面（`tui.py`）、无界面脚本入口（`cli.py -p`）与 IDE 服务端（`acp/`）共用同一套会话和循环核心。全仓 131 个源码模块划分为严格自上而下的四层单向依赖，由 `tests/test_layers.py` 在每次测试中做 AST 静态检查（0 反向依赖、例外白名单为空），其中 `L0` 与 `L1` 全部 17 个核心协议和运行时模块同时纳入 `mypy` 静态类型门禁：

```mermaid
flowchart TB
    L3["L3 交互与服务入口：tui.py · tui_expert.py · cli.py (-p) · doctor.py · acp/"]
    L2["L2 会话策略与能力层：conversation.py · session.py · agent_policies.py · failure_evidence.py · expert.py · repomap.py · permissions.py · sandbox/ · memory.py · mcp_client.py · skills/ · hooks/ · agents/ · tools/ · worktree/"]
    L1["L1 纯运行时执行核心：agent.py · compaction.py · tool_budget.py · tool_core.py · tool_execution.py"]
    L0["L0 协议与上下文基础层：providers.py · messages.py · context.py · catalog.py · limits.py · paths.py · redaction.py · serialization.py · usage.py"]
    L3 --> L2 --> L1 --> L0
```

**系统沙箱与运行面边界**（系统命令沙箱默认关闭，传入 `--sandbox` 或配置 `sandbox.mode: on` 开启，详见[命令沙箱](docs/reference/sandbox.md)）：

- **完整读写 + 域名代理隔离**：Linux `bubblewrap`（含 seccomp 套接字拦截）、macOS `Seatbelt`（`sandbox-exec`）与 Windows `MXC`（需安装微软 `wxc-exec.exe`）；当启用沙箱但指定后端不可用时，命令一律失败关闭（`sandbox_unavailable`），不会静默降级为无沙箱裸跑。
- **Windows 免安装回退档（受限令牌）**：本机未安装 `wxc-exec.exe` 且 `sandbox.backend: auto` 时，自动回退到 Windows 受限令牌（状态栏标注 `沙箱·部分`）——仅在内核层限制写入路径与保护 `.git/hooks`，读取与联网仍保留常规权限审批。
- **运行面分工**：`--preset local-small`（`16,000–48,999` 窗口）与交互式 `/expert` 面向终端开发与本地调试，`moss acp` 编辑器服务端面向常规云端或大窗口模型。

从源码运行与测试（2,100+ 项离线单元与集成测试，不读取本机密钥、不发起外网请求）：

```bash
uv venv --python 3.12
uv pip install -e ".[dev]"
python -m pytest -q
ruff check && ruff format --check && mypy
```

### 评测与适用边界

评测分为**消费级 8 GiB 显卡本机 / 边云协同受控矩阵**与 **Terminal-Bench 2.1 云端全量基准**两部分，均锁定版本快照并如实报告正负结果。618 次本机与边云实验的脱敏逐题原始记录已随仓附在 [evals/results/local_matrix_v041.json.gz](evals/results/local_matrix_v041.json.gz)，运行 `python scripts/summarize_local_matrix.py` 即可离线复算全部指标（完整方法与实验档案见[评测记录](docs/reference/evaluations.md)）。

**1. 消费级 8 GiB 显卡本机 16K 护栏与 `/expert` 边云协同实测**（RTX 4060 Laptop 8 GiB · Windows 平衡电源模式 · `llama.cpp b13435` `Q4_K_M` · 25 道未见正式题 × 3 随机种子 = 每组 75 次隔离评测，排除 `dev-*`，评测脚本见 [scripts/run_evals.py](scripts/run_evals.py) 与 [evals/tasks/](evals/tasks/)）：

| 实验组 | `T1–T4` 带复现集多数解题（12 题） | 全集多数解题（25 题） | 单次严格通过（75 次） | 加载显存 / 单题均耗 | 非回环外发均值/题 | 三轮云端总花费 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **`A0_deepseek`**（128K `standard` 全云端） | **12 / 12 (100.0%)** | **25 / 25 (100.0%)** | **74 / 75 (98.7%)** | — / `6.5s` | `156.1 KB` | `$0.1569` |
| **`L0_4b`**（`Qwen3-4B` · 49K `standard`） | 4 / 12 (33.3%) | 7 / 25 (28.0%) | 18 / 75 (24.0%) | `7.5 GiB` / `62.9s` | **`0 B`** | **`$0`** |
| **`L1_4b`**（`Qwen3-4B` · 16K `local-small`） | 4 / 12 (33.3%) | 5 / 25 (20.0%) | 18 / 75 (24.0%) | **`5.0 GiB` / `34.9s`** | **`0 B`** | **`$0`** |
| **`L1_self_4b`**（16K + 同模型自顾问对照） | 5 / 12 (41.7%) | 6 / 25 (24.0%) | 14 / 75 (18.7%) | `5.2 GiB` / `59.5s` | **`0 B`** | **`$0`** |
| **`L2_4b`**（16K + 单次 `≤ 8 KiB` `/expert`） | **11 / 12 (91.7%)** | **12 / 25 (48.0%)** | **36 / 75 (48.0%)** | `5.2 GiB` / `48.1s` | **`1.51 KB` (-99.0%)** | **`$0.0401` (-74.4%)** |
| **`L2_8b`**（`Qwen3-8B` 16K + 单次 `/expert`） | **10 / 12 (83.3%)** | **11 / 25 (44.0%)** | **32 / 75 (42.7%)** | `7.3 GiB` / `42.7s` | **`1.59 KB` (-99.0%)** | **`$0.0408` (-74.0%)** |

- **有效增益**：525 次本地主循环尝试实现 **`0` 次上下文窗口溢出**；`16K local-small` 与强开 `49K standard` 单次通过率持平（`18/75`），但显存占用降低约 `2.5 GiB`、平均耗时缩短 `44.5%`（`Qwen3-8B` 在 49K 下则因显存溢出与 `40,960` 训练窗口上限无法按 `standard` 运行）。`L2_4b` 显著优于纯端侧 `L1_4b`（精确配对 `p = 0.0009`）与同模型自顾问 `L1_self_4b`（`p < 0.0001`），外发流量减少 **99.0%**、云端总费用减少 **74.4%**（每次严格通过均摊云端成本 `$0.00112` vs 全云端 `$0.00212`）；`no_progress` 熔断在 7 次触发中省下 `175.6s` 与 `90K` Token 且误杀率为 `0/7`。
- **真实边界**：在未配置 `visible_check` 的 13 道 `T0` 微任务上，本机小模型写错后自信正常结束，零泄漏规则不会向云端求助，导致全集 25 题多数解题率为 `48.0%`（远低于全云端 `A0` 的 `100.0%`）——**`local-small + /expert` 依赖本机测试或报错信号驱动修复，在缺乏本地验证反馈的生成任务上不能替代全会话云端模型**；此外评测器在失败后会自动触发单次救援，而真实 TUI 中由开发者按 `Ctrl+G` 审阅确认后发送（详表见[边云受控评测](docs/reference/evaluations.md#本机小窗口与边云协同受控评测)）。

**2. Terminal-Bench 2.1 云端全量基准**（Harbor 0.26.0，200K 窗口云端模型，标准 1× 时限、`repeat=1`、`max_retries=0`，全量 89 题为分母）：

- **同一模型横向对照 Terminus 2**（`openai/gpt-6.1-terra` OpenAI Responses，配置见 [job.openai-responses.yaml](evals/harbor/job.openai-responses.yaml)）：

| 指标 | MossCode v2（`a2c29fa`） | Terminus 2（`2.0.0`） |
| :--- | :--- | :--- |
| Full-89 严格零异常通过 | 64 / 89 (71.9%) | **76 / 89 (85.4%)** |
| Holdout-77 未见集 | 54 / 77 (70.1%) | **65 / 77 (84.4%)** |
| 实际 API 花费 | 约 `$15`（含一题未设上限子 Agent 约 `$7`） | **`$5.51`** |

  逐题审计 Terminus 2 通过而 MossCode 未通过的 15 道题，其中 10 道直接来自 MossCode 自身的 3 处通用缺陷：无头模式提示词让模型主动自我设限（6 题）、OpenAI 流内 `server_error` 未自动重试（3 题）、子 Agent 缺少默认轮数与 Token 熔断上限（1 题）。修复后的 v3（`d3550f2`）在同条件下独立复验这 10 题，严格通过数从 **0/10 提升至 8/10**（按评估规范单独报告，不回填改写原 Full-89 总分）；v3 在这 10 题上精确花费 `$2.13`（Terminus 2 同题为 `$1.03`），体现了结构化多工具 Schema 与子 Agent 写缓存相对裸 `tmux` 单循环的固有 Token 开销。详见[同模型对照与 v3 复验](docs/reference/evaluations.md#同模型-22-横向对照与-v3-根因闭环验收)。

- **DeepSeek 两轮全量 89 题演进**（`deepseek-flash` / `DeepSeek-V4.1-Flash-1017`）：

| 评测批次 | Full-89 通过率 | Holdout-77 未见集 | 自身 Harness/Runtime 故障 | 容器初始化均值 | KV 缓存命中率 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **全量 v1**（`1b3e4c0` · 16K 输出） | **66 / 89 (74.2%)** | 57 / 77 (74.0%) | 8 / 89（6 报错 + 2 守护进程挂起） | 29.4s | 97.3% |
| **全量 v2**（`a2c29fa` · 64K 输出 + POSIX 修复） | **65 / 89 (73.0%)** | **58 / 77 (75.3%)** | **0 / 89 (0.0%)** | **9.9s (-66.3%)** | **97.5%** |

  两轮并集覆盖 **76 / 89（85.4%）**，均摊离峰估算成本约 `$0.03`/题；v2 消除了 16K 输出上限引发的思考截断（4 题全转通过）与 POSIX 守护进程管道死锁（2 题提速 **5.8×–7.8×**），自身故障从 8 题清零（单次采样二项标准误约 ±4.6 pp）。完整数据见[全量 89 题评测与闭环归因](docs/reference/evaluations.md#全量-89-题评测与闭环归因)。

### 相关文档

- **使用与配置**：[使用指南](docs/usage.md) · [命令行](docs/reference/cli.md) · [终端界面](docs/reference/interface.md) · [模型服务商](docs/reference/providers.md) · [工具说明](docs/reference/tools.md) · [权限控制](docs/reference/permissions.md) · [命令沙箱](docs/reference/sandbox.md)
- **进阶与扩展**：[编辑器集成 (ACP)](docs/reference/acp.md) · [会话与回退](docs/reference/sessions.md) · [记忆笔记](docs/reference/memory.md) · [MCP 工具](docs/reference/mcp.md) · [Skills](docs/reference/skills.md) · [Hooks](docs/reference/hooks.md) · [子 Agent](docs/reference/subagents.md) · [Git 工作树](docs/reference/worktree.md)
- **项目与社区**：[评测记录](docs/reference/evaluations.md) · [参与贡献](CONTRIBUTING.md) · [开发说明 (AGENTS.md)](AGENTS.md) · [路线图](ROADMAP.md) · [更新日志](CHANGELOG.md) · [安全策略](SECURITY.md) · [MIT License](LICENSE)
