<div align="center">

<img src="docs/logo.svg" alt="MossCode" width="112" />

# MossCode

**An open-source AI coding agent for your terminal and IDE**

[简体中文](README.md) | **English (Current)**

16K local-model guardrails · One-shot `/expert` cloud patches · Inline terminal UI · Headless `-p` scripting · PyCharm & Zed (ACP) · Repo map & exact diffs · Approval & OS sandboxing · Session rewind

[**Usage Guide**](docs/usage.en.md) · [**Keys & Commands**](docs/usage.en.md#keys-and-commands) · [**Command Sandbox**](docs/reference/sandbox.md) · [**IDE Integration (ACP)**](docs/reference/acp.md) · [**Evaluations**](docs/reference/evaluations.md) · [**Changelog**](CHANGELOG.md)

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
  <img src="docs/images/hero-dark.webp" width="100%" alt="MossCode showcase: read-only planning, diff approval, OS command sandbox, model switching and shortcuts" />
</picture>

<sub>Rendered frame by frame from this repository's real terminal UI (adapts to GitHub dark & light themes; 4-part loop: <code>/plan</code> read-only planning → diff preview & approval → permissions & OS sandbox → <code>/model</code> switching & shortcuts). Demo workspace is fictional; UI strings are shown in Chinese.</sub>

</div>

---

## What It Does

- **Local small models finish the repair loop; the cloud is asked once, only when stuck**: `--preset local-small` targets local 16K–48K-window models (Ollama / LM Studio / llama.cpp) with a 6-tool surface (~8.1 KiB schema) and a hard pre-send check that `input + output cap + 10% margin ≤ real window`. Long failure logs are reduced to failing test IDs, in-project stack frames, and assertion diffs, and the loop stops with `no_progress` instead of spinning when repairs stop changing anything ([local-small preset](docs/reference/tools.md#本机小窗口预设), in Chinese). Then `/expert` + `Ctrl+G` drafts redacted failure evidence (≤ 8 KiB, with a byte and cost preview before sending); the cloud's `SEARCH/REPLACE` patch is previewed as a word-level diff, then applied atomically, verified locally, or rolled back. Source and chat history are never uploaded automatically ([expert consultation](docs/reference/commands.md#单次咨询专家), in Chinese).
- **Works in your terminal, scripts, and IDE**: Chat interactively in an inline terminal UI that keeps native scrollback and text selection ([interface docs](docs/reference/interface.md)), run automation with [`moss -p`](docs/usage.en.md#headless-mode), or install `mosscode[acp]` to connect PyCharm, IntelliJ IDEA, and Zed ([ACP docs](docs/reference/acp.md)).
- **Reads your codebase before editing**: Maps repository structure by symbol relationships (`repo_map`), reads file outlines or individual functions, applies atomic multi-edits with syntax checks, and attaches files or line ranges via `@file` ([tools docs](docs/reference/tools.md)).
- **Plans first, rolls back cleanly**: Use `/plan` for read-only investigation and plan approval before changing files, `/goal` to keep iterating until a condition is met, `/worktree` for isolated Git worktrees, and `Esc Esc` or `/rewind` to restore both files and chat history ([sessions docs](docs/reference/sessions.md)).
- **Clear approvals and native OS sandboxing**: File edits show a colorized diff preview before applying, and `Shift+Tab` switches permission modes on the fly ([permissions docs](docs/reference/permissions.md)). Passing `--sandbox` uses native OS isolation (Windows MXC / Linux bubblewrap / macOS Seatbelt) to confine writes to your project, mask sensitive folders like `~/.ssh`, and control network domains ([sandbox docs](docs/reference/sandbox.md)).
- **Zero-config startup with your existing API keys**: Supports Anthropic Messages, OpenAI Responses, and OpenAI Chat Completions ([providers docs](docs/reference/providers.md)). If a standard API key environment variable is already set, `moss` starts right away; otherwise the built-in setup wizard can reuse an existing Claude Code / Codex config, discover local Ollama / LM Studio / llama.cpp servers, or save keys to your OS keyring; `moss doctor --tool-check` sends one tool round-trip to check your backend's tool template and context settings.
- **Built for long sessions and extensions**: Automatically compacts long conversations, keeps searchable cross-session [memory notes](docs/reference/memory.md), and supports [MCP tools](docs/reference/mcp.md), [Skills](docs/reference/skills.md), and [Hooks](docs/reference/hooks.md).

---

## Visual Tour

### 1. Permission Modes & Native Command Sandbox

Press `Shift+Tab` to cycle between Default, Accept Edits, and Plan mode. When started with `--sandbox`, `/sandbox` shows active read/write/network boundaries and runs model commands inside OS isolation.

<p align="center">
  <img src="docs/images/safety-sandbox.webp" width="100%" alt="Permission mode switching and /sandbox boundaries" />
</p>

### 2. Model Switching, `@file` Mentions & `!cmd` Shortcuts

Type `/` for command hints, open `/model` (`Alt+M`) to search and switch providers or local models without losing conversation history, type `@` to attach files, or run `!cmd` directly in your shell without a model round-trip.

<p align="center">
  <img src="docs/images/workflow-showcase.webp" width="100%" alt="/model search picker, @file completion, and !cmd execution" />
</p>

### 3. Interface Snapshots

<table width="100%">
  <tr>
    <th width="50%">Read-Only Planning & Review (<code>/plan</code>)</th>
    <th width="50%">Pre-Edit Diff Preview & Approval</th>
  </tr>
  <tr>
    <td width="50%" valign="top"><img src="docs/images/tui-plan.png" width="100%" alt="Plan review panel" /></td>
    <td width="50%" valign="top"><img src="docs/images/tui-approval.png" width="100%" alt="Diff preview and approval card" /></td>
  </tr>
  <tr>
    <th width="50%">Inline Edit Diff & Status Bar</th>
    <th width="50%">Multi-Provider Model Picker (<code>/model</code>)</th>
  </tr>
  <tr>
    <td width="50%" valign="top"><img src="docs/images/tui-diff.png" width="100%" alt="Inline diff and status bar" /></td>
    <td width="50%" valign="top"><img src="docs/images/tui-model.png" width="100%" alt="Searchable model picker" /></td>
  </tr>
</table>

| Workflow | Command | Description |
| :--- | :--- | :--- |
| **Interactive coding** | `moss` | Launch the inline terminal UI |
| **One-shot start** | `moss "summarize the core modules"` | Start and send an initial prompt immediately |
| **Resume work** | `moss -c` / `moss --resume` | Continue the latest session in this folder or pick one |
| **Local small model** | `moss --preset local-small` | 6-tool guardrails and pre-send window gate for 16K–48K loopback models |
| **Tool-call check** | `moss doctor --tool-check` | One tool round-trip with llama.cpp / Ollama / LM Studio fix hints |
| **Sandboxed run** | `moss --sandbox` | Restrict command writes, reads, and network via OS sandbox |
| **Headless / CI** | `moss -p "run tests and summarize failures"` | Non-interactive output (`text` / `json` / `stream-json`) |
| **IDE integration** | `moss acp` | Start the ACP server for PyCharm, IntelliJ IDEA, or Zed (`mosscode[acp]`) |

---

## Install

Requires Python 3.12+. Install from PyPI with [uv](https://docs.astral.sh/uv/):

```bash
uv tool install mosscode
```

To use `moss acp` in JetBrains IDEs or Zed, include the `acp` optional extra:

```bash
uv tool install "mosscode[acp]"
```

Or install the latest development snapshot from GitHub: `uv tool install git+https://github.com/yzd05/mosscode.git`. Start inside any project directory:

```bash
cd /path/to/project
moss
```

Run `moss doctor` (or `moss doctor --ping` / `--tool-check`) to verify your installation, config, model connectivity, and local tool-calling support. See [installation details](docs/usage.en.md#installation-details) for upgrading and platform notes.

---

## Configure

If a standard API key environment variable is already set (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `DEEPSEEK_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`, etc., with optional `MOSSCODE_MODEL`), **no config file is required** — run `moss` directly.

Otherwise, the first run opens an interactive setup wizard (also reachable anytime via `/connect` or `moss setup --add`):

- Follow an existing local Claude Code or Codex setup automatically;
- Auto-detect running local Ollama, LM Studio, or llama.cpp servers;
- Store credentials in your OS keyring by default (`moss key set`) and inspect active settings with `moss config`.

Minimal `~/.mosscode/config.yaml` if configuring by hand (see [config.example.yaml](config.example.yaml) and [configuration](docs/usage.en.md#configuration)):

```yaml
providers:
  - name: deepseek
    preset: deepseek
    model: deepseek-chat
    api_key_env: DEEPSEEK_API_KEY
```

---

## Use

Type `/help` inside MossCode for all commands and keybindings. Common daily shortcuts:

| Input / Shortcut | Action |
| :--- | :--- |
| `/plan [task]` | Investigate read-only and submit a plan for approval before editing |
| `/model` or `Alt+M` | Search and hot-switch models while keeping conversation history |
| [`/expert`](docs/reference/commands.md#单次咨询专家) | When the local model is stuck: `Ctrl+G` drafts redacted failure evidence, preview bytes and cost, send once, review the word-level diff, then `Ctrl+A` apply, `Ctrl+T` verify locally, `Ctrl+Z` roll back, or `Ctrl+L` hand back to the local model |
| `/thinking` | Adjust reasoning effort (`off` / `low` / `medium` / `high`) |
| `/rewind` or `Esc Esc` | Pick an earlier turn and roll back files, chat, or both |
| `/goal [condition]` | Define a completion check so MossCode keeps working until met |
| `/worktree` | Create or manage isolated Git worktrees |
| `/sandbox` | Inspect active OS command sandbox boundaries |
| `Shift+Tab` | Cycle permission mode (Default / Accept Edits / Plan) |
| `@file` / `@file#L10-30` | Attach a file or specific line range to your message |
| `!cmd` | Run a shell command directly without calling the model |

See [keys and commands](docs/usage.en.md#keys-and-commands) for the full list.

---

## Architecture

All numbers below come from the frozen **Terminal-Bench 2.1** benchmark (Harbor 0.26.0, standard 1× timeouts, `repeat=1`, `max_retries=0`), always over the full 89 tasks, unfavorable results included. They all use **200K-window cloud models** and measure the agent runtime itself. `local-small` and `/expert` are so far validated by offline mechanism tests and a single live acceptance run; controlled local-model and edge-cloud comparisons are in progress and will be added to [evaluations](docs/reference/evaluations.md).

**Same model, head to head with Terminus 2** (`openai/gpt-6.1-terra`, full 89 tasks each):

| Metric | MossCode v2 (`a2c29fa`) | Terminus 2 (`2.0.0`) |
| :--- | :--- | :--- |
| Full-89 strict pass | 64 / 89 (71.9%) | **76 / 89 (85.4%)** |
| Unseen Holdout-77 | 54 / 77 (70.1%) | **65 / 77 (84.4%)** |
| Actual API spend | ~`$15` (incl. ~`$7` from one runaway sub-agent) | **`$5.51`** |

- Terminus 2 leads by 12 tasks. Auditing all 15 tasks Terminus 2 passed and MossCode failed, 10 trace back to three generic MossCode defects: headless prompts that made the model restrict itself, OpenAI in-stream `server_error` not retried, and sub-agents without turn or token caps. The fixed v3 (`d3550f2`) re-ran those 10 under identical conditions and went from **0/10 to 8/10**; the targeted re-test is reported separately and never folded back into the full-suite score. v3 spent `$2.13` on those 10 tasks versus `$1.03` for Terminus 2, the gap coming from structured tool definitions sent on every request and sub-agent cache writes. See [same-model comparison and v3 re-test](docs/reference/evaluations.md#同模型-22-横向对照与-v3-根因闭环验收) (in Chinese).

**Two DeepSeek full-suite runs with root-cause fixes** (`deepseek-flash` / `DeepSeek-V4.1-Flash-1017`):

| Run | Full-89 Pass Rate | Unseen Holdout-77 | MossCode Harness/Runtime Failures | Mean Setup Time | KV Cache Hit |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Full v1** (`1b3e4c0` · 16K output) | **66 / 89 (74.2%)** | 57 / 77 (74.0%) | 8 / 89 (6 errors + 2 daemon hangs) | 29.4s | 97.3% |
| **Full v2** (`a2c29fa` · 64K output + POSIX fix) | **65 / 89 (73.0%)** | **58 / 77 (75.3%)** | **0 / 89 (0.0%)** | **9.9s (-66.3%)** | **97.5%** |

- Union coverage across both single-trial runs is **76 / 89 (85.4%)** at ~`$0.03`/task estimated off-peak cost. v2 fixed thinking truncation under the 16K output cap (all 4 affected tasks now pass) and POSIX detached-daemon pipe deadlocks (**5.8×–7.8×** faster on 2 tasks), taking harness failures from 8 to 0. Single-trial standard error is about ±4.6 pp, so the pass-rate difference between runs is within noise. See [evaluations](docs/reference/evaluations.md#全量-89-题评测与闭环归因) (in Chinese) for methodology, the 16-category breakdown, and notes on upstream Debian 11 verifier 404s.

<details>
<summary><strong>Layered architecture & running from source (click to expand)</strong></summary>

The terminal UI (`tui.py`), headless CLI (`cli.py`), and IDE server (`acp/`) share a single session and execution core with a strictly one-way dependency graph checked by tests:

```mermaid
flowchart TB
    L3["L3 Surfaces: tui.py · tui_expert.py (Terminal) · cli.py (-p Headless) · acp/ (IDE Server)"]
    L2["L2 Capabilities: tools/ · failure_evidence.py · expert.py · repomap.py · permissions.py · sandbox/ · memory/ · mcp_client.py · skills/ · hooks/ · agents/ · worktree/"]
    L1["L1 Agent Core: conversation.py · agent.py · compaction.py · session.py"]
    L0["L0 Protocol & Foundation: providers.py · messages.py · context.py (pre-send window budget) · catalog.py · redaction.py"]
    L3 --> L2 --> L1 --> L0
```

Run and test from source (2,000+ offline unit and integration tests; no API key required):

```bash
uv venv --python 3.12
uv pip install -e ".[dev]"
python -m pytest -q
ruff check && ruff format --check
```

</details>

### Documentation

- **Guides**: [Usage Guide](docs/usage.en.md) · [CLI](docs/reference/cli.md) · [Interface](docs/reference/interface.md) · [Providers](docs/reference/providers.md) · [Tools](docs/reference/tools.md) · [Permissions](docs/reference/permissions.md) · [Sandbox](docs/reference/sandbox.md)
- **Extensions & Workflows**: [ACP IDE Integration](docs/reference/acp.md) · [Sessions & Rewind](docs/reference/sessions.md) · [Memory](docs/reference/memory.md) · [MCP](docs/reference/mcp.md) · [Skills](docs/reference/skills.md) · [Hooks](docs/reference/hooks.md) · [Sub-Agents](docs/reference/subagents.md) · [Worktrees](docs/reference/worktree.md)
- **Project**: [Evaluations](docs/reference/evaluations.md) · [Contributing](CONTRIBUTING.md) · [AGENTS.md](AGENTS.md) · [Roadmap](ROADMAP.md) · [Changelog](CHANGELOG.md) · [Security](SECURITY.md) · [MIT License](LICENSE)
