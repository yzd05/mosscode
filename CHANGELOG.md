# 更新日志

这里记录每个版本的用户可见变化。格式参照 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，版本号遵循[语义化版本](https://semver.org/lang/zh-CN/)；1.0 之前，次版本号的变化可能包含不兼容的改动，会在条目中注明。

## [Unreleased]

## [0.4.2] - 2026-12-23

### 新增

- **随仓 618 次脱敏实验数据包、离线统计复算脚本与英文评测复现摘要**：新增 [evals/results/local_matrix_v041.json.gz](evals/results/local_matrix_v041.json.gz)（收录 9 组 × 3 随机种子共 618 次试验的脱敏原始记录与显存采样）及零外部依赖复算脚本 [scripts/summarize_local_matrix.py](scripts/summarize_local_matrix.py)，无需 API 密钥或 GPU 即可离线重算全部多数表决、分层通过率、Bootstrap 95% 置信区间、精确配对 McNemar/符号检验 `p` 值与 `no_progress` 消融统计；新增英文评测与复现说明 [docs/evaluations.en.md](docs/evaluations.en.md)，并补齐 Harbor 同模型对照配置 `evals/harbor/job.openai-responses.yaml` 与官方 30 分钟写缓存四字段单价快照 `evals/harbor/prices.gpt-6.1-terra.json`（对缺失缓存明细的外部对照 Agent 严格区分原生估计与快照重算，支持 `--allow-native-cost` 保守预算预留）。
- **核心协议与运行时静态类型门禁（`mypy`）**：将 `L0`（12 个基础协议/消息/上下文模块）与 `L1`（5 个纯运行时核心模块）共 17 个核心源码文件纳入 `mypy` 静态类型检查并接入本地与 GitHub Actions CI `lint` 门禁。

### 修复

- **多文件 `/expert` 补丁并发编辑冲突保护、取消信号透传与 JSON 严格类型比对**：新增跨平台 `WriteGuard`（Windows `ReplaceFileW`、Linux `renameat2(RENAME_EXCHANGE)`、macOS `renamex_np(RENAME_SWAP)` + 路径锁与原始字节/inode 即时复核），在 `apply_patch`、`rollback_patch` 及失败逆序补偿全阶段防止覆盖并发外部 UTF-8 或二进制编辑，并在二次恢复异常或外部冲突时返回 `partial_write_unrecovered` / `partial_rollback_unrecovered` 及脏文件列表且在 `ExpertScreen` 中持续提示；修复 `file_io()` 等待工作线程后吞掉 `asyncio.CancelledError` 的问题并在写入/复验取消时自动回滚补丁；修复 JSON 补丁语义校验中 Python `True == 1` / `False == 0` 导致布尔与数值类型修改被误判为 `no_change` 的问题。
- **本机回环窗口 `48,999 → 49,000` 阈值断崖、`16K–48K` 全窗口向后兼容与 `local-small` 上界校验**：本机回环模型（`local=True`）的输出预留、默认输出上限、摘要输出预算与压缩余量改为跨 `49,000` 单调平滑过渡直至收敛到云端标准常量，同时完整保留 `16,000–48,999` 全部整数窗口原有的压缩阈值上下限兼容；`validate_runtime_preset` 对 `context_window ≥ 49,000` 的 `local-small` 配置给出改用 `standard` 预设的明确错误提示。
- **离线评测器 `scripts/run_evals.py` 复验隔离、统一超时与统计口径加固**：自动 `visible_check` 与专家补丁复验改为通过受限 `confined=True` 子进程环境执行，完整继承隔离 `HOME`/`TMP` 与离线 `sitecustomize.py` 套接字守卫；整次尝试（主循环、公开复验、单次救援与交回阶段）共享同一单调 `deadline`；交回阶段通过 `RunBudget` 与底层 HTTP 钩子双重强制请求数硬上限；`_snippet_mentions` 默认关闭 `task.allowed_paths` 任务元数据提示（改为从栈帧、本地导入与会话工具历史定位，需元数据提示时显式传 `--use-allowed-paths-hint`）；`summarize()` 的 `outbound_bytes` 过滤本机回环自顾问流量、对未知云端专家费用保持缺失状态（不静默归零），且默认 Markdown 报告主展示 `strict_passed`。
- **Harbor 公开适配器与发版 CI 全矩阵触发条件同步**：`evals/harbor/mosscode_agent.py` 同步支持 `OPENAI_RESPONSES` 协议、宿主机静态 `uv` 二进制与 CA 证书包离线上传，`evals/harbor/results.py` 支持四字段 `cache_write` 计费与 `strict_passed` 统计并将适配器离线单测纳入默认 CI；修复 `.github/workflows/ci.yml` 与 `release.yml` 在 Tag 推送触发 `workflow_call` 时误入分支精简矩阵的问题，确保发版前强制跑满三平台 × 双 Python 版本及无 `ripgrep` 回退测试；修正双语 README 首页架构图与 `tests/test_layers.py` 的 `L1`/`L2` 模块归属。

## [0.4.1] - 2026-12-22

### 新增

- **离线隔离端云协同评测器（`scripts/run_evals.py`）、28 题分层任务集（`evals/tasks/`）与 8 GiB 显卡受控矩阵报告**：公开离线进程与套接字双重隔离评测框架 `isolated-v3`（支持单次 `≤ 8 KiB` `/expert` 结构化补丁救援、AST 有效变更校验、本机 `visible_check` 复验与失败自动回滚、同模型自顾问 `L1-self` 对照、`--disable-no-progress` 早停消融、非回环外发 HTTP 字节精确计量及零隐藏测试泄漏守卫）以及覆盖 `T0`–`T4`（长测试日志、千行单文件、跨模块调用链、Python 语义陷阱）与开发校准集的 28 道本地编码任务；在 [评估与版本对照](docs/reference/evaluations.md#本机小窗口与边云协同受控评测) 与双语 README 中完整披露 RTX 4060 Laptop（8 GiB）上 9 组 × 3 随机种子（618 次试验）的正负实测数据与三幕式终端演示动画。

### 修复

- **16K 小窗口多轮大文件读取压缩、发送前紧急清理与 `/expert` 交回体积收敛**：`compact_mode` 摘要提示省略 `<analysis>` 草稿开销以适配 1,024 Token 摘要输出上限，并在消耗服务端 `context_overflow` 重试预算前先在本地完成工具结果缩减与旧消息裁剪；当自动压缩后或新轮次跟进输入仍超出 `send_input_limit` 时，自动对历史工具大输出执行零请求持久化清理；`advice_handoff` 与 `applied_handoff` 在交回本机小窗口会话前自动剥离已供云端专家阅读的 `@file` 展开源码块并对长输出做有界截断，消除 16K 会话在长报错交回阶段的窗口溢出；`expand_draft_mentions` 在同一字节预算下支持最多展开 6 处代码引用片段；`atomic_write` 在原子改写 `.py` 源码后自动清理同目录 `__pycache__` 下对应的 `.pyc` 缓存，消除同一整秒内等字节长度修改在快速复验时加载陈旧字节码的问题。

## [0.4.0] - 2026-12-17

### 新增

- **本机 16K/32K 小窗口护栏预设（`--preset local-small`）、工具往返自检与 `/expert` 边云结构化补丁闭环**：新增面向 `16K`–`48K` 本机回环模型（新增 `preset: llamacpp` 并支持 `/connect` 自动发现 Ollama / LM Studio / `llama.cpp`）的 `preset: local-small` 6 工具精简护栏模式（交互 TUI 与 `-p` 共用，`read_file` 默认 250 行分页、固定约 8.1 KiB 工具 Schema）、组装后发包前硬窗口预算门禁（如 `16,384 / 2,048` 下单次输入硬上限 `12,697` Token）、缺失 `output_tokens` 时的保守 `mixed` 计量与独立压缩摘要输出预算；新增超长失败命令日志的确定性失败证据提取（项目内栈帧、断言差异与有界 Python AST 调用链）、`edit_file` 零匹配结构化诊断（行号前缀、非等量缩进、空行/换行差异与最近锚点 `offset` 提示）以及连续无实质进展时的 `no_progress` 有界停止；新增 `moss doctor --tool-check` 单工具往返探测与启动参数修复提示；交互终端在 `no_progress` 停止后可直接衔接 `/expert`，按 `Ctrl+G` 一键填入脱敏失败证据草稿与本机复验命令，经 `≤ 8 KiB` 载荷费用预览确认后对云端返回的 `SEARCH/REPLACE` 补丁执行词级高亮 Diff 预演与无效修改拦截、`Ctrl+A` 原子应用、`Ctrl+T` 本机复验、`Ctrl+Z` 一键回滚及 `Ctrl+L` 交回本机继续。见 [本机小窗口预设](docs/reference/tools.md#本机小窗口预设)、[单次咨询专家](docs/reference/commands.md#单次咨询专家)。

- **极简 `/model` 选择器与内置思考强度调节**：`/model` 列表去除窗口、视觉、推理等技术标签，仅保留简洁的模型名与服务商标注；高亮支持思考强度的模型时，面板内直接展示可视思考强度条，按 `←` / `→` 即可实时调节并在切换模型时一并生效。
- **双层柔底词级 Diff、计划导轨与数字键快捷审批**：改前审批预览与改后行内 Diff 均升级为深浅主题自适应柔和行底 + 词级变更高亮；`PlanEntry` 采用连续左侧导轨排版；审批卡片为各选项增加 `1`–`5` 编号并支持直接按数字键一键确认。
- **状态栏思考强度自动展示与缓存命中分级着色**：当所选模型支持思考强度调节（`/thinking`）时，状态栏自动显示当前生效的思考强度（如 `思考 high` 或 `思考 默认`），不支持思考强度的模型保持隐藏；主对话实时缓存命中率按健康度着色（`≥ 80%` 绿色、首轮 0% 提示 `缓存预热`、次轮后 `< 50%` 琥珀色提醒）。见 [终端界面](docs/reference/interface.md#运行状态行与状态栏)。
- **标准环境变量零配置启动与提示缓存优化**：无 `config.yaml` 时自动按优先级识别 `ANTHROPIC_API_KEY`、`OPENAI_API_KEY`、`DEEPSEEK_API_KEY`、`GEMINI_API_KEY`、`OPENROUTER_API_KEY` 等标准环境变量直接启动（支持 `MOSSCODE_MODEL` 指定默认模型，`moss config`、`moss doctor`、`moss acp` 同步生效）；OpenAI Responses 与 OpenRouter / OpenAI Chat Completions 自动传递稳定的会话级 `prompt_cache_key` 以提升多轮缓存命中率。见 [模型提供商](docs/reference/providers.md#协议与兼容服务)、[命令行](docs/reference/cli.md#配置查找)。
- **Terminal-Bench 2.1 2×2 全量对照与 v3 根因闭环验收文档**：在 [评估与版本对照](docs/reference/evaluations.md#全量-89-题评测与闭环归因) 中记录两轮 DeepSeek 全量 89 题（v1 / v2，8 题定向闭环）、同模型 `openai/gpt-6.1-terra` 下 MossCode v2 与 Terminus 2 的全量 89 题横向对照（共 356 次试验）、同口径真实账单核查及 MossCode v3 针对 10 道 Harness 根因题的独立闭环复验（`0/10 → 8/10`）。

### 变更

- **长命令前台等待与后台通知效率优化**：将省略 `timeout` 的前台命令默认自动转后台阈值由 30 秒调整为 60 秒，并在模型显式传入前台 `timeout` 时尊重同步等待语义（仍支持用户随时 `Ctrl+B` 转入后台）；优化后台任务启动提示，引导主对话在无独立工作时直接结束本轮以零额外调用接收 `<task-notification>`，避免反复 `task_output` 轮询；未启用 `web_search` 时 `web_fetch` 不再向模型提示不存在的搜索工具。
- **全链路启动与核心热路径性能优化**：对 CLI 入口、模型目录、Token 估算与上下文计量、密钥脱敏、AST 代码结构地图与文件遍历、记忆检索、会话列表及流式 Markdown 渲染进行了系统性加速——通过延迟加载 `asyncio` / `argparse` / `yaml` / `httpx` / `rich` / `pathspec` / `filelock`、直读 `.dist-info/METADATA` 版本与按需物化模型目录降低冷启动与轻量命令耗时；为 `Message` Token 估算、工具 JSON Schema、Agent 固定前缀、`MemoryStore`（按文件时间戳自动失效）与会话转录元信息（单趟扫描 + 持久化缓存）引入缓存，`moss -c` 恢复最近会话免读完整转录；为 `repo_map` 引入持久化 SQLite AST 符号缓存、`TreeCursor` 遍历、`os.scandir` + 合并正则 `.gitignore` 裁剪与 `math.sumprod` 稀疏 PageRank；优化 `SecretRedactor` 前缀分桶匹配、`web_fetch` 按块分页、`StreamingMarkdown` 增量定型与共享 `MarkdownIt` 解析器及 TUI 流式状态节流，保持原有行为与安全边界不变。
- **聚焦核心编码引擎与架构精简（不兼容变更）**：围绕 Agent Loop、工具精准度、上下文压缩、记忆与原生系统沙箱收束外围模块——移除重型多 Agent 团队与定时巡检（`teams`、`/team`、`/swarm`、`/loop`、协调者模式，保留定义式/Fork 子 Agent 与 `/worktree` 隔离）；移除插件包管理器（`moss plugin`、`/plugins`、`--trust-project-plugins`）与 MCP 资源/提示词次级表面（`list_mcp_resources`、`read_mcp_resource`、`@server:uri`、`/mcp__…`，保留核心 MCP 工具与传输）；移除本地 Web 配置面板（`moss config --web`、`/config`）、CLI 订阅子进程代理（`cli-claude`、`cli-codex`、`cli-gemini`）与浏览器 OAuth 登录（`moss login`、Copilot 设备码、OpenRouter PKCE，保留三大标准 API 协议、`follow: claude-code|codex`、本机免密钥、`moss config` 只读概要与终端 `/connect`、`/model`）；系统提示不再重复罗列已在 API `tools` 载荷中发送的工具清单，确保 `plan` / `normal` 模式切换不破坏前缀缓存；将 `agent-client-protocol` 移入可选扩展 `mosscode[acp]`（未安装时运行 `moss acp` 给出明确安装指引）。旧配置文件中的已下线预设、协议或认证字段均返回中文迁移提示。

### 修复

- 修复无头 `-p` 模式下系统提示与文件工具描述未区分交互状态与工具作用域（导致 `bypassPermissions` 下处理工作目录外系统任务时模型自我设限或等待不存在的用户确认）、OpenAI Responses 与 Chat Completions 流内 `server_error` / `rate_limit_exceeded` 事件未触发自动重试，以及 `general` / `Fork` 子 Agent 缺少默认轮数与 Token 失控上限和 `-p --output-format stream-json` 在运行期及 `SIGTERM` 取消时漏记子 Agent 用量统计的问题。
- 修复 `PlanEntry` 与恢复会话消息中的 Markdown 行内代码未应用 `MARKDOWN_THEME`，导致浅色与深色终端背景上均出现纯黑底色块的问题。
- 修复终端缩放或设置外部 `COLUMNS` 环境变量时历史滚动区重排宽度失真，以及工具与思考混合轮次历史转录偶发漏渲染的问题。
- 修复 Linux `bubblewrap` 与 macOS `Seatbelt` 沙箱在嵌套 `deny_read` 与符号链接路径下的遮蔽顺序问题，以及凭据管理器后端运行期异常时的前置健康检测。
- 修复 `config.yaml` 中未加引号的 `sandbox.mode: on` / `off` 被 YAML 解析为布尔值导致启动报错的问题，以及内置 `/test` 探测脚本对根目录裸 `test_*.py` / `*_test.py` 文件未识别的问题。
- 修复长对话中连续读取多张较大图片时，单次请求图片 Base64 总大小超过上游 API 请求体限制导致连接中断的问题（增加单次请求 8 MiB 图片编码总量上限，保留最新连续图片并将更早图片转为文本占位符）。
- 修复 OpenAI 兼容网关（如 OpenRouter、vLLM 等）通过 `delta.reasoning` 返回流式思考内容时，Chat Completions 适配器未捕获思考文本且多轮工具调用丢失推理上下文的问题。
- 修复 `execute_command` 在 Linux/macOS 下启动脱离进程组的守护进程（如 `nginx`、`setsid`、`-daemonize`）且子进程仍持有 stdout/stderr 管道时，主进程退出后无限等待 EOF 以及超时/取消清理死锁的问题；同步区分无界面 `-p` 模式下的后台命令与常驻守护进程使用指引。

## [0.3.2] - 2026-11-20

### 新增

- **合规官方 CLI 代理后端（`cli-claude` / `cli-codex` / `cli-gemini`）**：新增 `preset: claude-cli`、`codex-cli`、`gemini-cli` 与 `auth_type: cli`，通过官方无头 JSON 流式子进程复用用户已登录的 Claude Code、Codex 与 Gemini CLI 订阅（从不读取第三方私有 OAuth 令牌，限制白名单可执行程序与严格模型 ID 校验，禁用外部 CLI 自带写工具并通过每轮随机 Nonce 桥接 MossCode 工具循环、权限、沙箱与 `/swarm` 团队成员），并在 `/connect`、`moss config --web`、`moss setup`、`moss doctor` 与 `follow` 提示中提供自动检测与引导。
- **浏览器一键登录（`moss login`）与本地临时 Web 配置面板（`moss config --web`）**：新增 `AuthProvider` 认证抽象，支持 **OpenRouter OAuth 2.0 PKCE（S256）** 与 **GitHub Copilot 设备码登录（RFC 8628）**（支持 `preset: copilot` / `auth_type: github-copilot`，会话令牌在距过期不足或等于 120 秒时，于下次使用时自动刷新，并集成至终端 `/connect` 向导；凭据管理器不可用时 fail-closed 不默认降级明文）；新增仅绑定 `127.0.0.1` 的带一次性启动令牌、端口源隔离会话令牌与 Host / Origin / CSP 保护的本地可视化配置页 `moss config --web`。
- **TUI 模型接入向导（`/connect`）与可搜索模型选择器（`/model` / `Alt+M`）**：新增交互式 `/connect`（别名 `/setup`）面板，自动探测本机运行中的 Ollama / LM Studio、检测外部工具配置或通过厂商预设/自定义端点接入，支持掩码密钥录入、在线 `/models` 探测、原子写盘（无损保留原 YAML 注释）与热重载立即切换；`/model` 升级为带实时模糊搜索、收藏置顶（`Ctrl+F`）、最近使用（MRU）、一键设为全局默认（`Ctrl+D`）和快捷跳转添加服务（`Ctrl+N`）的统一选择器。
- **更多厂商预设与本机免密钥模型**：新增 `gemini`、`ollama`、`lmstudio` 内置预设；支持 `auth_type: none` 免密钥模式，并严格限定仅本机回环地址（`localhost` / `127.0.0.1` / `::1`）生效（fail-closed）。

### 变更

- **冷启动按需导入优化**：将 Textual TUI、`mcp` SDK 与 `httpx` 从 CLI 启动热路径延迟加载，无界面 `-p` 与轻量命令冷启动显著提速且不拖入界面或网络重依赖。
- **四层架构解耦**：按 `L0`–`L3` 层次拆分核心、运行时与界面模块，实现零上行依赖边并由静态 AST 门禁持续守卫。

### 修复

- 修复会话级 `/loop` 多个待触发任务并存时可能出现的调度饥饿问题，改为严格 FIFO 派发。
- 修复 Agent 团队 `read_board` 游标推进与整合者空闲竞态问题。

## [0.3.1] - 2026-11-18

### 新增

- **代码结构地图与符号级读取**：新增只读工具 `repo_map`（支持 Python、JS/TS/TSX、Go、Rust、Java、C/C++、Bash 代码结构概览，遵守 `.gitignore` 与分层权限规则）；`read_file` 新增 `outline`（查看类与函数大纲及行号区间）与 `symbol`（按符号名精准读取定义代码段）。见 [工具与 Agent Loop](docs/reference/tools.md#代码结构地图与符号读取)。
- **会话级定时巡检（`/loop`）**：新增 `/loop [间隔] <提示词> | list | stop <id|all>` 斜杠命令，支持在会话空闲时按周期触发提示词或斜杠命令，统一接入 `/tasks` 与状态栏管理。见 [命令](docs/reference/commands.md)。
- **多 Agent 团队升级与 `/swarm` 命令**：新增 `/swarm [status|on|off|<任务>]` 动态协调模式，支持团队共享黑板（`post_board`、`read_board`）、成员间 `@` 点对点交接、只读审查角色（`verifier`）、成员异常退出任务回收与停滞巡检（默认活跃成员上限提升至 6），并在 ACP 编辑器服务中开放团队与 `/swarm` 支持；后台子 Agent 与 `Fork` 支持向 TUI 和 ACP 主界面冒泡权限审批并在停止时自动撤卡。见 [子 Agent](docs/reference/subagents.md#权限)。
- **完整 MCP 资源、提示词与分帧兼容**：新增 `list_mcp_resources`、`read_mcp_resource` 工具与 `@server:uri` 内联资源引用（支持文本与图片资源）；MCP 提示词自动注册为 `/mcp__<server>__<prompt>` 斜杠命令并在 TUI、`-p` 与 ACP 同步可用；stdio 传输自动兼容换行 JSON 与 `Content-Length` 分帧。见 [MCP 外部工具](docs/reference/mcp.md)。
- **记忆检索、Skill 管理与上下文体验增强**：`memory` 工具新增 `search`、`read`、`list` 动作与 `pinned: true` 常驻标记，支持 Git 多工作树共享仓库项目记忆；已激活 Skill 总预算提升至 64 KiB，支持自动淘汰、按需卸载（`/skills unload`）及随 `/rewind` 同步恢复；`/status` 新增上下文数字来源说明，并增强 Chat Completions 对严格推理服务端模板的兼容性。见 [记忆笔记](docs/reference/memory.md)、[Skill](docs/reference/skills.md#调用方式)、[上下文管理](docs/reference/context.md#来源标注)。

## [0.3.0] - 2026-11-17

首个 GitHub 与 PyPI 公开发布版本（`0.1.x`–`0.2.x` 为私有孵化阶段，未公开发包）。

### 新增

- **编辑器集成（ACP）**：新增 Agent Client Protocol 服务端入口 `moss acp`（兼容 `uvx mosscode acp`）与 ACP Registry 清单（`registry/mosscode/agent.json`、`icon.svg`），支持 stdio JSON-RPC 2.0、Terminal Auth 与 `-32000` 认证门禁、多目录并发会话隔离、`session/load` 历史重放、`modes` 与 `configOptions` 联动、结构化文件 Diff（含批量编辑）与行号定位、Todo/`plan` 同步、客户端 `mcpServers`、Slash 命令（含 `/rename` 与 `/model <提供商>/<模型>`）及审批桥接，沿用原生命令沙箱与项目信任边界。见 [ACP 编辑器集成](docs/reference/acp.md)。
- **原生系统级命令沙箱**：支持在 `config.yaml` 中设 `sandbox.mode: on` 或用 `--sandbox` / `--no-sandbox` 开启系统隔离（Windows 使用微软 MXC 或受限令牌，Linux 使用 bubblewrap + seccomp，macOS 使用 Seatbelt）。默认只允许写项目目录和私有临时目录，遮蔽 `~/.ssh` 等凭据目录，保护 `.mosscode`、`.git/hooks`、`.git/config`；联网统一经回环代理按 `WebFetch(domain:…)` 规则授权，支持 `sandbox.network: none` 完全断网。新增 `/sandbox` 与 `moss sandbox cleanup`。见 [命令沙箱](docs/reference/sandbox.md)。
- **文件编辑容错、批量替换与语法诊断**：`edit_file` 支持混合 CRLF/LF 行尾保留、忽略行尾空白与统一缩进偏移回退匹配；新增 `edits` 参数支持单文件多处原子替换（任一处匹配失败整批不写盘）；编辑 `.py`、`.json`、`.sh`/`.bash` 新引入语法错误时自动在工具结果中附带诊断提示。见 [工具与 Agent Loop](docs/reference/tools.md)。
- **执行控制与后台命令**：新增后台命令（`execute_command` 的 `run_in_background`、`Ctrl+B` 前台转后台，以及主对话前台超过 30 秒自动转后台 `command_auto_background`），配套 `task_output`、`task_stop` 与 `/tasks`，后台命令失败且输出较长时同时返回首尾输出；子进程默认注入 `GIT_TERMINAL_PROMPT=0`、`GIT_EDITOR=true`、`PAGER=cat` 等非交互变量；工具分批执行期间收到用户排队新消息时，自动跳过未开始的后续工具批次优先响应（Steering）；新增重复调用检测（连续 3 轮相同调用提醒、5 轮停止）。
- **模型配置与快速切换**：支持 `follow: claude-code` / `codex` 自动跟随外部工具配置，内置 DeepSeek、Kimi、GLM、通义千问、OpenRouter、Anthropic、OpenAI 厂商预设；随包附带 LiteLLM 模型目录快照（自动补全上下文窗口、输出上限、图片能力与费用估算，提供 `moss models [关键词|update]`）；`/model` 支持 `/model <提供商>/<模型>`、`:<模型>` 与同厂商模型目录直接切换；`moss setup --add` 支持无损保留原文件注释追加 Provider；`moss doctor --ping` 支持在线连通性探测；支持系统凭据管理器（`moss key set|delete`）与全链路密钥脱敏保护。见 [模型提供商](docs/reference/providers.md)。
- **会话管理、回退与长任务**：新增检查点与 `/rewind`（文件与对话回退，支持双击 `Esc` 打开）、`/fork [标题]` 会话分支派生、`/rename <标题>` 会话重命名、`/resume [ID|关键词]` 模糊筛选恢复；新增任务清单 `todo_write`（`/todo`）、结构化提问面板 `ask_user`、自主目标循环 `/goal <条件>`、跨会话共享调用预算 `run_budget`（`requests` / `tokens`）以及完成前确定性验收 Hook `pre_finish`。见 [会话存档与恢复](docs/reference/sessions.md)、[命令](docs/reference/commands.md)。
- **上下文分层压缩与恢复增强**：自动压缩前优先清理旧工具结果，不足时先将最早的一段对话折叠为摘要（`context_collapse`，保留会话历史原貌与 `/rewind` 回退点）；新增空回复与思考截断自动重发恢复、正文达输出上限自动续写（最多 3 次）；记忆更新后注入旧内容失效提醒且定义式子 Agent 同步共享记忆索引。见 [上下文管理](docs/reference/context.md)。
- **多模态、终端交互与插件生态**：支持 `@` 文件/行段引用（`glob`、`grep` 与 `@` 默认跳过 `.mosscode/worktrees` 和 `.claude/worktrees`）、`!命令` / `!!命令` 直跑、剪贴板/拖拽图片输入与 `read_file` 读图、`/thinking` 思考强度调节、`Ctrl+O` 展开思考内容与完整工具输出/Diff、运行状态行显示最近 5 次工具成败标记；新增 `web_fetch` 与 `web_search`（Tavily）；支持 Agent Skills 共享目录（`~/.agents/skills/`、`.agents/skills/`）、内置 `/init` Skill，以及用户级与项目级插件管理（`moss plugin`，兼容 Claude Code 插件格式）。
- **基准评估与文档体系**：新增锁定 Harbor 0.26.0 / Terminal-Bench 2.1 的公开基准评估适配器、安装预检、预算控制与逐题版本对比脚本，`-p` JSON 追加统计完整性字段 `accounting`（见 [评估与版本对照](docs/reference/evaluations.md)）；补充中英文 README 与 [使用指南](docs/usage.md)、[路线图](ROADMAP.md) 及发版 Wheel 冒烟验收。

### 变更

- 团队状态文件改用操作系统级文件锁（`filelock`），持有进程异常退出后立即释放。
- 危险命令与显式 `deny` 规则升级为基于 `tree-sitter-bash` AST 拆分子命令检查，防止通过引号、转义、`$(…)` 或子 Shell 绕过。
- Skill 名称对齐 Agent Skills 规范：允许数字开头，不再接受 `-` 结尾或含连续 `--` 的名称（不兼容变更）；非致命规范提示改在 `/skills` 中展示。
- 状态栏精简为“上下文 约 X / Y（N%）”与“缓存命中 N%”，详细 Token 与费用归入 `/status`。
- 无 `ripgrep` 时的内置搜索改用 `pathspec` 完整对齐 Git `.gitignore` 语法；Windows `atomic_write` 增加文件监听器瞬时锁重试。

## 0.1.0 - 2026-11-03

早期私有孵化基线（未公开发包）。

### 新增

- 终端交互界面（Textual 内联模式，完成的内容进入终端原生滚动历史）和无界面模式 `-p`，输出格式 `text`、`json`、`stream-json`。
- 三种模型协议：Anthropic Messages、OpenAI Responses、Chat Completions；多 Provider 切换，首个事件前自动重试，缓存断点。
- 首次运行的配置引导 `moss setup` 和诊断命令 `moss doctor`。
- 本地工具：读、写、编辑、命令、glob、grep，只读的计划模式；相邻的只读调用并发执行，大结果存盘。
- 四个权限档位（default、acceptEdits、plan、bypassPermissions），用户、项目和本机三层规则，命令风险分级和项目路径检查。
- MCP 外部工具：stdio 与 HTTP 传输，后台连接、工具发现和变更订阅。
- 上下文估算与自动压缩、会话实时存档与恢复（`-c`、`--resume`、`/resume`）。
- 记忆笔记：`memory` 工具、后台提取、用户级与项目级索引。
- 项目指令 `AGENTS.md`（兼容 `CLAUDE.md`），支持 `@路径` 引用。
- Skill：`SKILL.md` 规程与脚本工具，内置 `/commit`、`/review`、`/test`。
- Hook：会话、轮次、请求和工具调用前后的命令、提示注入、HTTP 和 Agent 动作，项目级 Hook 需确认后启用。
- 子 Agent：内置 explore、plan、general，自定义定义，Fork 方式，后台任务与通知。
- Git 工作树隔离：创建、初始化（链接与复制）、改动检查、安全删除和过期清理。
- Agent 团队：共享任务、成员邮箱、各自的工作树、Windows Terminal 分屏或进程内运行、确认后逐个合并。

[Unreleased]: https://github.com/yzd05/mosscode/compare/v0.4.2...HEAD
[0.4.2]: https://github.com/yzd05/mosscode/compare/v0.4.1...v0.4.2
[0.4.1]: https://github.com/yzd05/mosscode/compare/v0.4.0...v0.4.1
[0.4.0]: https://github.com/yzd05/mosscode/compare/v0.3.2...v0.4.0
[0.3.2]: https://github.com/yzd05/mosscode/compare/v0.3.1...v0.3.2
[0.3.1]: https://github.com/yzd05/mosscode/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/yzd05/mosscode/releases/tag/v0.3.0
