<div align="center">

<img src="docs/logo.svg" alt="MossCode" width="112" />

# MossCode

**跑在终端和编辑器里的开源 AI 编程助手**

**简体中文（当前）** | [English](README.en.md)

终端内联界面 · 无界面脚本模式 · PyCharm / Zed 编辑器集成 · 代码地图与精准 Diff · 权限确认与系统沙箱 · 会话回退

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
  <img src="docs/images/hero-dark.webp" width="100%" alt="MossCode 四幕演示：只读规划、改前 Diff 确认、权限与系统沙箱、模型切换与快捷操作" />
</picture>

<sub>以上动画由本仓库真实终端界面离线逐帧生成（自动跟随 GitHub 深色 / 浅色模式，四幕循环：<code>/plan</code> 只读规划 → 改前 Diff 确认 → 权限与系统沙箱 → <code>/model</code> 切换与快捷操作）。演示项目为虚构示例。</sub>

</div>

---

## 主要功能

- **终端、脚本、编辑器都能用**：在终端里以内联方式交互，保留原生滚动历史和鼠标选中（[界面说明](docs/reference/interface.md)）；自动化与批处理可用 [`moss -p` 无界面模式](docs/usage.md#无界面模式)；安装可选扩展 `mosscode[acp]` 后，还能直接接入 PyCharm、IntelliJ IDEA 与 Zed（[ACP 说明](docs/reference/acp.md)）。
- **先看懂代码，再精准修改**：能按依赖关系梳理整个仓库的代码结构（`repo_map`），支持按类或函数名精准读取片段、多处原子替换并顺带检查语法；输入 `@文件` 即可附上指定文件或代码行（[工具说明](docs/reference/tools.md)）。
- **先给方案再动手，改错了随时退回**：用 `/plan` 让助手只读排查并列出修改计划，确认后再开始改；长任务可以用 `/goal` 设定完成条件自动推进，或用 `/worktree` 开独立 Git 工作树做改动；改乱了按 `Esc Esc` 或 `/rewind` 可把文件和对话一起回退（[会话与回退](docs/reference/sessions.md)）。
- **改前有确认，命令可进系统沙箱**：修改文件和运行命令默认都会弹出预览（含彩色 Diff）等待你确认，按 `Shift+Tab` 可随时切换权限档位（[权限说明](docs/reference/permissions.md)）；开启 `--sandbox` 后，由操作系统把命令写入限制在当前项目内，屏蔽 `~/.ssh` 等凭据目录并按域名控制联网（[沙箱说明](docs/reference/sandbox.md)）。
- **配好环境变量就能直接用**：支持 Anthropic、OpenAI Responses 与 Chat Completions 三种常见接口（[模型服务商](docs/reference/providers.md)）；只要本机已有常见 API 密钥环境变量，无需配置文件就能启动，也可以通过向导复用已有的 Claude Code / Codex 配置，或连接本机 Ollama / LM Studio / llama.cpp（16K–48K 本机小模型可启用 `--preset local-small` 护栏模式并配合 `/expert` 按需单次求助云端）。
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
    <th width="50%">精准修改结果与上下文状态栏</th>
    <th width="50%">多服务商与本地模型切换（<code>/model</code>）</th>
  </tr>
  <tr>
    <td width="50%" valign="top"><img src="docs/images/tui-diff.png" width="100%" alt="精准修改 Diff 与状态栏" /></td>
    <td width="50%" valign="top"><img src="docs/images/tui-model.png" width="100%" alt="多服务商模型选择界面" /></td>
  </tr>
</table>

| 常见场景 | 命令示例 | 说明 |
| :--- | :--- | :--- |
| **日常交互开发** | `moss` | 启动内联终端界面，保留原生滚动与复制 |
| **直接下达任务** | `moss "梳理这个项目的核心模块"` | 启动并立刻发送首条指令 |
| **恢复上次进度** | `moss -c` / `moss --resume` | 续接当前目录最近的会话，或从列表选择 |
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
| [`/expert`](docs/reference/commands.md#单次咨询专家) | 使用本机模型时，预览并确认一次咨询，再决定是否交给本机继续 |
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

在冻结的 **Terminal-Bench 2.1**（Harbor 0.26.0，官方 `deepseek-flash` / `DeepSeek-V4.1-Flash-1017`，标准 1× 时限、`repeat=1`、`max_retries=0`，全量 89 题作分母）评测中，MossCode 完成了两轮全量基线与根因闭环验证：

| 评测批次 | Full-89 通过率 | Holdout-77 未见集 | 自身 Harness/Runtime 故障 | 容器初始化均值 | KV 缓存命中率 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **全量 v1**（`1b3e4c0` · 16K） | **66 / 89 (74.2%)** | 57 / 77 (74.0%) | 8 / 89（6 报错 + 2 守护进程挂起） | 29.4s | 97.3% |
| **全量 v2**（`a2c29fa` · 64K + POSIX 修复） | **65 / 89 (73.0%)** | **58 / 77 (75.3%)**（严格 +2.6pp） | **0 / 89 (0.0%)** | **9.9s (-66.3%)** | **97.5%** |

- 两轮并集覆盖 **76 / 89（85.4%）**，均摊离峰估算成本约 `$0.03`/题；v2 针对 16K 思考截断（4 题 4/4 翻盘）与 POSIX 后台守护进程管道死锁（2 题提速 **5.8×–7.8×** 并零异常通过）完成闭环修复（前期冻结 12 题同条件对照中 MossCode 9/12 对比 Terminus 2 的 7/12）。完整实验条件、16 类任务分布与上游镜像 404 / 采样波动说明见[评测与版本对照](docs/reference/evaluations.md#全量-89-题评测与闭环归因)。

<details>
<summary><strong>架构分层、源码结构与本地开发测试（点击展开）</strong></summary>

终端界面（`tui.py`）、无界面命令行（`cli.py`）与编辑器服务（`acp/`）共用同一套会话和循环核心，依赖关系严格自上而下单向流动，并由静态测试守卫：

```mermaid
flowchart TB
    L3["L3 交互入口：tui.py（终端） · cli.py（-p 无界面） · acp/（编辑器服务）"]
    L2["L2 能力与扩展：tools/ · repomap.py · permissions.py · sandbox/ · memory/ · mcp_client.py · skills/ · hooks/ · agents/ · worktree/"]
    L1["L1 会话与执行核心：conversation.py · agent.py · compaction.py · session.py"]
    L0["L0 协议与基础层：providers.py · messages.py · catalog.py · redaction.py"]
    L3 --> L2 --> L1 --> L0
```

从源码运行与测试（全部 2,000+ 项单元和集成测试均在离线模拟环境下运行，不消耗 API 密钥）：

```bash
uv venv --python 3.12
uv pip install -e ".[dev]"
python -m pytest -q
ruff check && ruff format --check
```

</details>

### 相关文档

- **使用与配置**：[使用指南](docs/usage.md) · [命令行](docs/reference/cli.md) · [终端界面](docs/reference/interface.md) · [模型服务商](docs/reference/providers.md) · [工具说明](docs/reference/tools.md) · [权限控制](docs/reference/permissions.md) · [命令沙箱](docs/reference/sandbox.md)
- **进阶与扩展**：[编辑器集成 (ACP)](docs/reference/acp.md) · [会话与回退](docs/reference/sessions.md) · [记忆笔记](docs/reference/memory.md) · [MCP 工具](docs/reference/mcp.md) · [Skills](docs/reference/skills.md) · [Hooks](docs/reference/hooks.md) · [子 Agent](docs/reference/subagents.md) · [Git 工作树](docs/reference/worktree.md)
- **项目与社区**：[评测记录](docs/reference/evaluations.md) · [参与贡献](CONTRIBUTING.md) · [开发说明 (AGENTS.md)](AGENTS.md) · [路线图](ROADMAP.md) · [更新日志](CHANGELOG.md) · [安全策略](SECURITY.md) · [MIT License](LICENSE)
