# 评估与版本对照

日常修改运行相关 pytest，不自动调用付费模型。公开能力评测使用锁定的 Harbor 0.26.0 与 Terminal-Bench 2.1，评测适配器、冻结任务清单与比较脚本位于仓库的 `evals/harbor/` 与 `scripts/` 目录中（仅存在于源码仓库，不打入 PyPI 安装包）。

## 准备公开基准

Harbor 只装在独立评估环境，不能和 MossCode 的生产虚拟环境混装。Windows 可使用原生 Python 或 WSL2，配合 Docker Desktop 的 Linux 容器；需确保当前环境的 `docker` 能连接 daemon。首次单题已在 Windows 原生 Python + Linux 容器下通过，WSL2 路径尚未做完整试跑。

```sh
uv venv .test-artifacts/harbor-venv --python 3.12
uv pip install --python .test-artifacts/harbor-venv/bin/python -r evals/harbor/requirements.txt
# Windows 原生 Python 路径为 .test-artifacts/harbor-venv/Scripts/python.exe。
```

后续命令在仓库根目录、使用评估环境的 Python 执行（可以先激活环境）。配置仅保存 `DEEPSEEK_API_KEY` 的环境变量名，密钥由运行环境提供；不读取用户 MossCode 配置、记忆、全局指令或凭据文件。Windows 刚设置用户环境变量时，已有终端不会自动继承，可在运行终端执行 `$env:DEEPSEEK_API_KEY = [Environment]::GetEnvironmentVariable("DEEPSEEK_API_KEY", "User")`。不要把变量值打印出来或写进配置。

```sh
python -m scripts.run_harbor_evals build v0.4.0
python -m scripts.run_harbor_evals build <候选标签或提交SHA>
```

构建只使用 `git archive` 中的提交内容，不包含当前工作区草稿。wheel 和记录其代码 SHA、wheel SHA256 的 JSON 默认写入 `.test-artifacts/evals/wheels/<SHA>/`。适配器校验摘要，在容器的 `/installed-agent/mosscode/` 中建立独立 Python 3.12.13 与虚拟环境，不向任务项目安装 MossCode 或替换项目依赖；实际依赖版本记录在 Agent 原始日志中。

## 先看计划，再显式执行

```sh
python -m scripts.run_harbor_evals run --series deepseek-tb21-v1 --run-id smoke-candidate --agent candidate --wheel candidate=<wheel路径> --budget-usd 1 --estimate-usd 0.1
# 确认计划和配置后，加 --execute 才会下载任务、启动容器并请求模型。
```

省略 `--agent` 同时运行候选 MossCode 和 Harbor 自带 Terminus 2；计划会把双方次数都算入。`--wheel anchor=<wheel路径>` 可新增旧版 MossCode 作为对照，配合 `--agent anchor --agent candidate` 做版本比较。预算数字仅为命令示例，不是 Terminal-Bench 实测费用。

- 第一次验证单任务时，追加 `--scope smoke --task cancel-async-tasks`；`--task` 可重复选择当前冻结清单内的题目，报告会标明选题抽检。
- `--scope smoke`：固定 3 题；`--scope dev`：固定 12 题；`--scope full`：官方固定提交的全部 89 题。`--repeat` 默认 1。
- 数据集提交和所有任务元数据保存在 `evals/harbor/dataset.lock.json`。开发清单在看成绩前，按类别和固定种子选择；全量任务不因本机资源不足而静默删除，环境错误保留在报告中。
- `evals/harbor/job.yaml` 使用 Harbor 原生配置，默认单并发、任务官方时限/资源、同一 DeepSeek 端点、服务默认采样/思考、128K 上下文、16384 单次输出上限；OpenAI Responses 64K 输出 / 200K 窗口同模型对照配置见 `evals/harbor/job.openai-responses.yaml`（配套官方标准短上下文价格快照 `evals/harbor/prices.gpt-6.1-terra.json`，含普通输入 `$1.00`、30 分钟缓存写入 `$1.25`、缓存读取 `$0.05`、输出 `$5.00` 每百万 Token；由于 Harbor `0.26.0` 内置 `Terminus 2` 在 `openai-responses` 下未回填 `cache_write_tokens` 且将 `n_cache_tokens` 记为 `0`，归一化结果会将其原生 LiteLLM 金额单列为 `harbor_native_estimate` 而不冒充统一快照重算，`BatchBudget` 默认按未知缓存拆分停止派发，仅在显式传入 `--allow-native-cost` 时在核验原生金额之上叠加写缓存溢价作保守预算预留；适配器同时支持 `uv_binary` / `ca_bundle` 上传宿主机静态 `uv` 与 CA 证书）。MossCode 保留自己的迭代策略，不宣称与 Terminus 2 有相同累计请求额度；共同设置不同会拒绝运行。
- `--timeout` 同时覆盖双方 Agent 时限；`--concurrency` 显式声明并发。内部筛查与受限配置不能冒充官方排行榜成绩。
- `--account-tier` 记录核实的账号层级，`--backend-version` 记录已经核实的实际模型版本；未知时保留空值并提示滚动别名漂移风险。
- `--prices <JSON>` 提供同一来源、同一日期的 USD/百万 Token 价格快照：`{"source":"价格来源URL","date":"核查日期","input":0.0,"cached_input":0.0,"output":0.0}`（可选第四字段 `"cache_write":0.0` 用于单列写缓存计费）。示例中的零不是推荐价格，实际运行前应填写核实价格。不提供时仅保留各 Agent 原生费用估计，不计算费用变化比例，不能视作账单。

预算会在尝试间检查已知支出和下一次预计开销，并为在途尝试预留估计费用。未知费用时停止新派发；在途请求仍可能计费，因此不是账单硬封顶。长期任务的辅助调用纳入最终统计，旧版未报告的完整性和诊断字段保留缺失值，不填零。

### 冻结的首次开发基线

`evals/harbor/baseline.lock.json` 已冻结首次 12 题开发基线条件：公开发布前的早期孵化 wheel（对应公开发布起点 `v0.3.0` / `9ab631a` 之前的历史归档指纹 `wheel_sha256: f2e08389…`）、Terminus 2.0.0、Terminal-Bench 2.1 的固定 12 题、Harbor 0.26.0、DeepSeek `deepseek-flash`、单并发和各一次。锁文件同时记录 wheel、数据集、共同配置和两个评估适配器的摘要；传入 `--baseline-lock` 时，任一项漂移都会在启动前拒绝运行。该锁文件随适配器向后兼容演进同步更新了适配器摘要（与首次 `baseline-01` 实测时的早期适配器不同）；在新提交上重跑对照时请省略 `--baseline-lock` 或生成新的锁文件。

正式运行前先做不请求模型的安装预检：

```sh
python -m scripts.run_harbor_evals run --series deepseek-tb21-dev12-v1 --run-id install-preflight-01 --scope dev --wheel candidate=<候选wheel路径> --backend-version DeepSeek-V4.1-Flash-1017 --prices evals/harbor/prices.deepseek-flash.json --install-only --execute
```

预检仍会下载任务、启动 24 个容器并安装双方 Agent，但跳过解题和判定，预计模型费用为零。共同配置给 Agent 安装阶段两倍 Harbor 默认时限；MossCode 只对网络型系统包失败重试一次。Terminus 2 使用原生提示词、工具、上下文和 Agent Loop，只在安装适配层重试 `tmux` 包下载并关闭不影响解题的 asciinema 录像。整题自动重试仍为 0，失败目录不会被 Harbor 删除。

3 题 smoke 中实际进入模型的 6 次尝试合计统一价格估计为 `$0.10635`，平均约 `$0.01772`。按此线性外推，24 次约 `$0.43`；DeepSeek 当前峰值价格为低谷价两倍，对应约 `$0.86`。12 题含更长任务，首次运行建议在低谷时段声明 `$1.50` 上限和 `$0.06` 单次预留：

```sh
python -m scripts.run_harbor_evals run --series deepseek-tb21-dev12-v1 --run-id baseline-01 --scope dev --wheel candidate=<候选wheel路径> --backend-version DeepSeek-V4.1-Flash-1017 --prices evals/harbor/prices.deepseek-flash.json --budget-usd 1.50 --estimate-usd 0.06 --execute
```

价格快照来自 DeepSeek 官方页面 2026-11-14 的低谷价：缓存未命中输入 `$0.15`、缓存命中输入 `$0.003`、输出 `$0.60`，单位均为每百万 Token；周末全天属于低谷时段。若改在工作日峰值时段运行，应按当时官方价格重新生成快照和预算。`$0.43/$0.86/$1.50` 分别是经验外推、峰值等价估算和派发上限，不是实际账单。

运行产物在 `.test-artifacts/evals/<series>/<run-id>/`：Harbor 原生配置、日志和判定；`manifest.json` 保存计划与指纹；`normalized.json` 保存归一化结果。运行产物会移除所选环境变量中的模型密钥。原始轨迹仍可能包含任务内容，不自动发布。

## 恢复与比较

恢复使用相同参数及 `--execute --resume`，沿用同一个 run-id。配置或代码/镜像条件不同会拒绝恢复；已经结束的尝试由 Harbor 复用。自动重试固定关闭，避免覆盖失败目录；安装可靠性由预检和安装适配层处理。额外独立尝试用新 run-id，保留旧失败与开销，诊断补跑不能并入预先声明的完整成绩。

```sh
python -m scripts.run_harbor_evals normalize <原始运行目录>
python -m scripts.compare_evals <基线目录>/normalized.json <候选目录>/normalized.json --output .test-artifacts/evals/compare.md
```

比较脚本不调用模型。可追加 `--prices <JSON>` 在同一价格快照下重算双方费用，不修改原始结果。不同任务/判定器配置、模型端点、后端版本、资源、并发或价格快照会拒绝直接比较。报告包括覆盖率、每题各次结果、按任务等权的端到端单次成功率、失败开销、耗时中位数/P90，以及双方均成功尝试的费用/耗时比例。零成功没有“每成功费用”；缺失和取消保留为不完整，正常结束但判定失败不自动称作谎报完成。

## 验收与首次真实试跑

普通开发环境运行 `tests/test_eval_framework.py` 和 CLI 输出测试，不需要 Harbor。独立评估环境可显式运行 `python -m pytest evals/harbor/test_agent.py`，使用真实 Harbor 接口、模拟环境和模拟 CLI，不调用模型或 Docker。

2026-11-14 已用 `deepseek-flash` 完成 `cancel-async-tasks` 单题：官方 reward 为 1，隐藏测试 6/6 通过，Agent 正常结束。产品 wheel 来自 `v0.3.0` 公开发布前的孵化归档构建（`wheel_sha256: f2e08389…`），评估适配器使用当时工作区实现。20 次请求，输入 469153 Token（其中缓存 457472）、输出 24538 Token；Agent 约 147 秒，含安装和判定共约 326 秒。按当日官方周末价格快照估算 $0.01785，未核对实际账单。

这次试跑设置最多 20 次请求、500000 Token，属于接入验证。结果位于 `.test-artifacts/evals/smoke-deepseek-20261114/cancel-async-01/`，原生结果和轨迹保留，`report.md` 为归一化报告。已验证恢复完整尝试不会新增模型调用，并修正了 Harbor 原生任务名带命名空间时的计划匹配问题。

同日已完成固定 3 题的 MossCode / Terminus 2 smoke，各题使用同一个 `deepseek-flash`、官方时限和模型上限。原始批次双方端到端均为 1/3，其中两条记录因安装失败未调用模型。只对这两个安装失败项另行补跑后，六个模型任务中 MossCode 2/3、Terminus 2 1/3；双方均未通过大文件编辑任务。初始失败保留，补跑结果单列，不改写原始端到端分数。

这批全部记录含补跑的统一价格估计为 $0.10635：MossCode $0.03054、Terminus 2 $0.07581。Agent 执行总耗时约 362 秒与 818 秒，排除安装及判定。产物在 `.test-artifacts/evals/deepseek-smoke3-20261114/`，`comparison.md` 同时展示原始批次、安装补跑与费用；临时监控入口另用账户扣费差额预留停止余量。预算监控快照不代替实际账单。

12 题的任务、产品提交和运行条件已经冻结。`install-preflight-02` 已完成 24/24 次安装预检，MossCode 与 Terminus 2 在 12 个任务容器中均安装成功，0 个安装异常且模型费用为零。

2026-11-15 完成首次付费开发基线（运行基于 `v0.3.0` 前未含 `-p` `accounting` 字段的孵化构建与早期适配器）。主运行在 21/24 个尝试后因一条超时流的费用未知而停止派发；随后只补齐未派发的三个尝试。组合前逐项核对模型端点和后端版本、容器资源、Harbor/Terminus 配置、价格快照、任务配置、Agent 摘要及任务校验和，原始运行没有覆盖。组合产物位于 `.test-artifacts/evals/deepseek-tb21-dev12-v1/baseline-01-composed/`；此后适配器已补充超时日志回收并更新 `evals/harbor/baseline.lock.json` 摘要，因此该组合产物仅作首次接入与故障排查依据保留，不直接与当前锁文件下的后续运行自动比较。后续版本对照应在包含 `accounting` 的公开提交（`v0.3.0` 及之后）上运行。

端到端主成绩为 MossCode 9/12（75.0%）、Terminus 2 7/12（58.3%）。三条零费用失败发生在模型启动前：MossCode 两次 Debian APT 502，Terminus 2 一次 tmux 启动失败；它们仍计入主成绩。排除这三条的诊断口径为 9/10 和 7/11，不能替代端到端结果。双方均在 `train-fasttext` 超时，均通过 `video-processing`。

统一低谷价格快照下，Terminus 2 的完整估算为 `$0.44789`；MossCode 约为 `$0.23777`，但其中 `train-fasttext` 只有超时前 61 个 assistant 事件，故是下界。合计可核对估算下界约 `$0.68566`，低于 `$1.50` 派发上限，实际账单未核对。每题仅运行一次，不能声称统计显著或官方 89 题成绩。MossCode 在 `video-processing` 中发生一次上下文压缩后通过，但 WSL2 完整路径和专门的长上下文回归仍未验证。

## 全量 89 题评测与闭环归因

2026 年 12 月在独立 Linux 虚拟机（Ubuntu 22.04，4 vCPU / 16 GiB RAM）上完成了两轮 Terminal-Bench 2.1 冻结全量 **89 题**端到端评测（拆分为 Dev-12 诊断集与未调优的 Holdout-77 未见集），形成“基线全量暴露问题 → 通用根因修复 → 全量复测验收”的完整闭环。

两轮评测均使用官方 DeepSeek API（`deepseek-flash` / `DeepSeek-V4.1-Flash-1017`）、Harbor 0.26.0、标准 1× 官方任务时限、单并发、`repeat=1`、`max_retries=0`；公开口径严格以**全量 89 题为分母**（不排除报错题，不使用 Harbor 进度条排除异常后的 `Mean` 作为全量通过率）。

### 两轮全量核心指标对照

| 指标 | 全量 v1（`1b3e4c0` · 16K） | 全量 v2（`a2c29fa` · 64K + POSIX 修复） | 变化 / 说明 |
| :--- | :--- | :--- | :--- |
| **Full-89 官方通过率** | **66 / 89 (74.2%)** | **65 / 89 (73.0%)** | 两轮均值 **73.6%**，两轮并集 **76 / 89 (85.4%)** |
| **Full-89 严格零异常通过率** | 61 / 89 (68.5%) | 61 / 89 (68.5%) | v1 的 5 题超时通过中有 4 题在 v2 转为零异常通过 |
| **Holdout-77 未见集通过率** | 57 / 77 (74.0%) | **58 / 77 (75.3%)** | **+1.3 pp**（未针对题目调优提示词） |
| **Holdout-77 严格零异常通过率** | 52 / 77 (67.5%) | **54 / 77 (70.1%)** | **+2.6 pp** |
| **Dev-12 诊断集通过率** | 9 / 12 (75.0%) | 7 / 12 (58.3%) | 纯系统修复，未针对 Dev-12 调优提示词 |
| **MossCode 自身故障（Harness + Runtime）** | 8 / 89（6 硬错 + 2 守护进程挂起） | **0 / 89 (0.0%)** | **-100%**（0 截断 · 0 安装崩 · 0 管道死锁） |
| **容器初始化均值（`agent_setup`）** | 29.4s（2 题安装失败） | **9.9s（89/89 成功）** | **-66.3%**（中位数 27.9s → 9.1s） |
| **纯执行中位耗时（`agent_exec`）** | 299.3s（87 题进入执行） | **241.3s（89 题全部执行）** | **-19.4%**（均值 568.5s → 545.1s） |
| **KV 提示缓存命中率** | 97.3%（79 题，97.04M 入） | **97.1%**（76 题，99.19M 入；含超时流 **97.5%**） | 稳定保持 97%+ |
| **离峰估算成本下界** | ≥ `$2.80`（`$0.0314`/题） | ≥ `$2.98`（`$0.0335`/题） | v2 含 76 题 `$2.1824` + 13 题超时流下界 `$0.7980` |

### 闭环根因修复与 8 题定向验收

v1 全量跑完后，对全部 23 道未通过题与 5 道“超时但通过 verifier”题逐一审计，定位出三类与模型能力无关的通用工程根因，在未针对任何 Holdout 题目修改提示词的前提下完成系统修复，并在 v2 全量中完成 8 题闭环验收：

1. **长思考阶段触及 16K 输出上限导致 `ApiError`（4 题）**：v1 评测配置沿用保守的 `max_output_tokens: 16384`，导致四道深度推理题连续三次在思考阶段撞墙中断。v2 将评测输出上限调整至模型原生支持的 `65536`（上下文 `200K`），**4 / 4 全部翻盘为零异常 PASS**。
2. **POSIX 后台守护进程继承 stdio 管道引发退出与超时清理死锁（2 题挂起超时）**：在 Linux/macOS 上，子进程通过 `setsid` / `-daemonize` 启动常驻服务且未关闭 stdout/stderr 时，CPython `asyncio.subprocess.Process.wait()` 会无限等待全部管道 EOF，致使主命令已结束却拖满整题超时。提交 `6047013` 与 `a2c29fa` 在 `src/mosscode/tools/process.py` 中改为监听 `protocol.process_exited`、增加有界读尾排空并仅在 POSIX 路径关闭残留管道（Windows 仍由 `WindowsJob` 干净回收，避免 Proactor 重叠 I/O 警告），同时为无界面 `-p` 模式补充后台任务与常驻守护进程的明确区分指引。
3. **Debian 11（Bullseye EOL）镜像在线安装 `uv` 遭遇 `apt-get` 404（2 题启动前崩溃）**：v2 评测适配层改为直接上传宿主机静态 `uv` 二进制与系统 CA 证书包，容器初始化均值从 `29.4s` 降至 `9.9s`，89/89 安装零失败。

| 修复类别 | 目标任务 | v1 实测结果 | v2 实测结果 | 闭环结论 |
| :--- | :--- | :--- | :--- | :--- |
| **64K 思考预算** | `adaptive-rejection-sampler` | `ApiError`（16K 截断） | **PASS**（699.6s, `err=None`） | 4 / 4 全胜翻盘 |
| | `circuit-fibsqrt` | `ApiError`（16K 截断） | **PASS**（314.7s, `err=None`） | |
| | `path-tracing-reverse` | `ApiError`（16K 截断） | **PASS**（441.5s, `err=None`） | |
| | `regex-chess` | `ApiError`（16K 截断） | **PASS**（2012.6s, 64 轮, `err=None`） | |
| **POSIX 管道防死锁** | `install-windows-3.11` | `AgentTimeoutError`（3739.6s） | **PASS**（642.4s, `err=None`） | **提速 5.8×**（-82.8%） |
| | `pypi-server` | `AgentTimeoutError`（978.1s） | **PASS**（124.7s, `err=None`） | **提速 7.8×**（-87.3%） |
| **离线安装与 CA 补齐** | `qemu-alpine-ssh` | `Install Error`（0 请求） | `completed`（448.0s, 32 轮, `err=None`） | 安装崩清零，见下方评测器 404 说明 |
| | `qemu-startup` | `Install Error`（0 请求） | `completed`（295.5s, 37 轮, `err=None`） | 安装崩清零，见下方评测器 404 说明 |

### 失败归因结构迁移与透明边界披露

| 非通过归因桶 | v1（23 题） | v2（24 题） | 说明 |
| :--- | :--- | :--- | :--- |
| **MossCode Harness / Runtime 故障** | **6** | **0** | v1 为 4 题 16K 截断 + 2 题 Debian 11 安装崩；v2 清零 |
| **上游基准评测器镜像 404（bit-rot）** | 0 | 2 | `qemu-alpine-ssh`、`qemu-startup`（见下文说明） |
| **上游 API 偶发流式断流 / 读超时** | 0 | 2 | `dna-assembly`、`headless-terminal`（3,200+ 请求中 2 次） |
| **模型推理超时 / 达轮次上限** | 6 | 9 | 重编译 / MCMC / 长训练任务在单次采样下的时限波动 |
| **模型正常完成但未过断言** | 11 | 11 | 纯模型解题边界偏差，保持不变 |

为确保评测结果可审计且无隐藏前提，以下四项实验边界与原始日志事实需一并阅读：

- **QEMU 两题的上游评测器 404**：v2 日志证实 MossCode 已在两题中严格按 `-p` 守护进程指引以 `setsid` 启动 TCG QEMU，验证了 `ssh -p 2222` 与 `telnet 127.0.0.1 6665` 连通性并 `exit-code=0` 零异常退出；但基准自带的 `/tests/test.sh` 在已 EOL 的 Debian 11 镜像内执行 `apt-get install curl` 时，官方 `bullseye-security` 源返回 404（`curl: command not found`、`uvx: command not found`），导致 `pytest` 未启动。为保持基准镜像原貌，未修改任何测试脚本，主口径保留原始 0 分。
- **`headless-terminal` 的末轮偶发超时**：原始 `verifier/test-stdout.txt` 记录全部 7/7 `pytest` 用例均已通过，仅因第 12 轮总结响应遭遇上游 API 超时且本轮配置 `max_retries=0`，被 Harbor 判定为 `ApiError`（`has_valid_reward=False`）；主口径按未通过计。
- **v2 初期最小镜像 CA 证书 `--resume`**：v2 首次启动时发现 6 个极简容器缺失 `/etc/ssl/certs/ca-certificates.crt` 导致 `req=0` TLS 握手失败；补齐宿主 CA 证书上传后，仅删除这 6 个 `req=0` 目录及当时在途 1 题，完整保留其余 28 题（含全部真实失败记录）并通过 Harbor 原生 `--resume` 续跑完成，每题有效执行仍严格为 `repeat=1, max_retries=0`。
- **单次采样波动与跨榜单对比边界**：89 题 `repeat=1` 的二项标准误约 `±4.6 pp`（v1 与 v2 间有 `+10 / -11` 题互换，两轮并集覆盖 `76/89 = 85.4%`）；除上述 2 题外，v2 的其余 11 题正常完成失败经核查均属模型解答偏差（如 `nginx-request-logging` 已通过 `test_nginx_running`，仅因模型把纯文本 404 响应包了一层 HTML 标签未过字面量断言）。公开第三方榜单（如 Vals AI 针对更早快照 `0910` 的 3 次均值）与本处 `1017` 单次运行并非同快照对照，仅作量级参考，不宣称同条件对比胜出。

### 16 类任务领域通过率分布（v1 vs v2）

| 任务类别 | v1 通过率 | v2 通过率 | 任务类别 | v1 通过率 | v2 通过率 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `software-engineering` | 19 / 26 (73.1%) | **21 / 26 (80.8%)** | `system-administration` | 6 / 9 (66.7%) | 5 / 9 (55.6%) |
| `security` | 7 / 8 (87.5%) | 7 / 8 (87.5%) | `data-science` | 5 / 8 (62.5%) | 4 / 8 (50.0%) |
| `scientific-computing` | 5 / 8 (62.5%) | 4 / 8 (50.0%) | `debugging` | **5 / 5 (100.0%)** | **5 / 5 (100.0%)** |
| `file-operations` | 2 / 5 (40.0%) | **3 / 5 (60.0%)** | `data-processing` | **4 / 4 (100.0%)** | **4 / 4 (100.0%)** |
| `mathematics` | 4 / 4 (100.0%) | 3 / 4 (75.0%) | `model-training` | 2 / 4 (50.0%) | 2 / 4 (50.0%) |
| `machine-learning` | **3 / 3 (100.0%)** | **3 / 3 (100.0%)** | `data-querying` | **1 / 1 (100.0%)** | **1 / 1 (100.0%)** |
| `optimization` | **1 / 1 (100.0%)** | **1 / 1 (100.0%)** | `personal-assistant` | **1 / 1 (100.0%)** | **1 / 1 (100.0%)** |
| `video-processing` | 0 / 1 (0.0%) | **1 / 1 (100.0%)** | `games` | 1 / 1 (100.0%) | 0 / 1 (0.0%) |

## 同模型 2×2 横向对照与 v3 根因闭环验收

为分离“底层模型能力差异”与“Agent Harness 工程质量差异”，在同一台 Linux 评测机（4 vCPU / 16 GiB RAM，Harbor 0.26.0，单并发，`repeat=1`，`max_retries=0`）上引入官方 OpenAI Responses API（`openai/gpt-6.1-terra`，`64K` 输出上限，`200K` 上下文窗口，服务默认推理强度），分别完成了 **MossCode v2（`a2c29fa`）** 与 **Terminus 2（`2.0.0`）** 的全量 **89 题**头对头受控评测，连同上文两轮 DeepSeek 全量构成 **4 轮 × 89 题（共 356 次端到端容器试验）** 的 2×2 对照矩阵。

### 同模型（`gpt-6.1-terra`）全量 89 题核心指标

| 指标 | MossCode v2（`a2c29fa`） | Terminus 2（`2.0.0`） | 对照说明 |
| :--- | :--- | :--- | :--- |
| **Full-89 严格零异常通过率** | **64 / 89 (71.9%)** | **76 / 89 (85.4%)** | 双方并集 **79 / 89 (88.8%)**（MC 独胜 3 题，T2 独胜 15 题） |
| **Holdout-77 严格通过率** | 54 / 77 (70.1%) | **65 / 77 (84.4%)** | 未调优未见集同条件对照 |
| **Dev-12 诊断集通过率** | 10 / 12 (83.3%) | **11 / 12 (91.7%)** | 诊断子集同条件对照 |
| **容器初始化均值（`agent_setup`）** | 9.7s | 8.3s | 双方均无启动前环境崩溃 |
| **纯执行中位耗时（`agent_exec`）** | 130.1s（全轮墙钟 8.72h） | **101.7s**（全轮墙钟 7.60h） | 裸 `tmux` 单工具协议往返轮次更短 |
| **真实 API 账单花费** | **约 `$15`**（主循环小计 `$7.94` + 未汇总失控子 Agent） | **`$5.51`**（LiteLLM 原生计费，88 有效题均值 `$0.063`/题） | 见下方计费口径核查说明 |

> **计费口径核查（避免高估外部基线成本）**：Harbor `0.26.0` 内置的 `Terminus2` 适配器未将缓存命中 Token 回填至 `AgentContext.n_cache_tokens`（记录为 `0`），若直接套用外部三字段价格快照（`$1.00 / $0.05 / $5.00` 每百万 Token）会把全部缓存命中输入按 `$1.00` 未缓存价误算为 `$30.95`（10 题子集亦会被虚高至 `$8.43`）。核查各题 `result.json` 中 LiteLLM 按实际响应 `cached_tokens` 与 `$1.25/1M` 写缓存价实时计算的原生 `agent_result.cost_usd` 后，Terminus 2 全量 89 题真实花费仅为 **`$5.51`**。相反，MossCode v2 因 `extract-moves-from-video` 中未设上限的 `general` 子 Agent 连续发起 500 次工具调用（消耗 `5.45M+` Token）后触发整题超时中断，未写出最终 `result` 统计行，导致约 `$7+` 的子 Agent 实际支出在 `moss.jsonl` 中漏记。

双方共同未通过的 10 题中，包含 2 道上游评测器 Debian 11 源 404（`qemu-alpine-ssh`、`qemu-startup`）以及 2 道触发 OpenAI 服务端 `cyber_policy` 安全策略拦截的网络攻防题（`break-filter-js`、`vulnerable-secret`）。

### 15 道 `Terminus 2 > MossCode v2` 差距的精确根因拆解

对 Terminus 2 通过而 MossCode v2 未通过的全部 15 道题逐一审计原始 `moss.jsonl` 与 `verifier/test-stdout.txt`，确认其中 **10 / 15（66.7%）直接源于 MossCode 自身的 3 处通用运行时 / Harness 缺陷**（其余 5 题 `dna-insert`、`mteb-retrieve`、`schemelike-metacircular-eval`、`torch-tensor-parallelism`、`train-fasttext` 为单次采样解题策略差异，同时 MossCode v2 在 `extract-elf`、`gcode-to-text`、`raman-fitting` 3 题上反超 Terminus 2）：

1. **无头 `-p` + `bypassPermissions` 下残余交互与工作目录限制措辞（6 题）**：旧版系统提示包含全局性的“写入和编辑限于项目目录”，且 `<environment>` 未声明非交互状态（`interactive: false`），导致严格遵循指令的 `gpt-6.1-terra` 在需要配置 `/etc/mailman3`、`/etc/nginx`、向 `/usr/local/bin` 安装编译产物或自主敲定方案的无头系统题（`mailman`、`nginx-request-logging`、`compile-compcert`、`sqlite-with-gcov`、`crack-7z-hash`、`protein-assembly`）中主动自我设限或停下等待不存在的用户确认。提交 `d3550f2` 在 `<environment>` 中显式注入 `interactive` 布尔标记，将“工作目录内”精确下沉至 `write_file` / `edit_file` 工具描述，同时保持 `paths.py`、`permissions.py` 与系统沙箱的所有硬安全边界 **100% fail-closed 不变**。
2. **OpenAI Responses / Chat 流内 `server_error` 未纳入自动重试（3 题）**：旧版 `RETRYABLE_BODY_TYPES` 仅覆盖 Anthropic 的 `api_error` / `overloaded_error`，且 `ResponsesProvider` 将类型化流事件 `event: error` 与 `event: response.failed`（`code="server_error"` 或 `"rate_limit_exceeded"`）直接转为不可重试的 `ProviderError`，导致 `financial-document-processor`、`fix-ocaml-gc`、`model-extraction-relu-logits` 在上游偶发流错误时直接报错退出。提交 `d3550f2` 补齐了可见输出产生前的流内瞬态错误退避重试。
3. **子 Agent 缺少默认轮数/Token 熔断上限且无头流缺少实时子任务计费（1 题 + 漏记账单）**：内置 `general` 与 `Fork` 原先继承主循环 `200` 轮上限且无单子任务 Token 护栏，导致 `extract-moves-from-video` 的子 Agent 失控拖垮整题超时。提交 `d3550f2` 为 `general`、未声明 `max_turns` 的定义式子 Agent 及 `Fork` 增设默认 `50` 轮与分层 `RunBudget` 单子任务 `1.5M` Token 上限，并在 `-p --output-format stream-json` 中新增实时 `subagent_usage` 事件与 `SIGTERM` 取消时的 `accounting` 刷盘保护。

### MossCode v3（`d3550f2`）10 题根因闭环复验

在完全相同的运行条件（`openai/gpt-6.1-terra`、`openai-responses`、`64K` 输出、`200K` 窗口、单并发、`repeat=1`、`max_retries=0`）下，使用包含上述三项通用修复的 MossCode v3 wheel（提交 `d3550f2`）对这 10 道归因题执行独立闭环复验（`retest10-terra-d3550f2-01`）。依循评估规范，**定向选题复验单独报告，不回填改写原 Full-89 全量成绩**：

| 归因桶 | 任务名称 | MossCode v2（修复前） | **MossCode v3（`d3550f2`）** | v3 请求数 / 缓存命中 | v3 精确目录花费（三字段快照） | Terminus 2 同题真实花费（LiteLLM） |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| ① 提示词/作用域 | `compile-compcert` | FAIL（189.6s 提前停止） | **PASS**（1838.7s） | 39 / 95.7% | **`$0.1518`**（`$0.1394`） | `$0.1948`（1600.0s） |
| ① 提示词/作用域 | `crack-7z-hash` | FAIL（289.5s 提前停止） | **PASS**（166.8s） | 22 / 94.6% | **`$0.0806`**（`$0.0724`） | `$0.0312`（208.5s） |
| ① 提示词/作用域 | `mailman` | FAIL（89.5s 拒改 `/etc`） | **PASS**（307.6s） | 40 / 95.0% | **`$0.1537`**（`$0.1409`） | `$0.0751`（270.0s） |
| ① 提示词/作用域 | `nginx-request-logging` | FAIL（85.1s 拒改 `/etc`） | **PASS**（90.1s） | 10 / 92.4% | **`$0.0224`**（`$0.0207`） | `$0.0179`（72.9s） |
| ① 提示词/作用域 | `sqlite-with-gcov` | FAIL（209.1s 未闭环） | **PASS**（197.6s） | 20 / 94.8% | **`$0.0353`**（`$0.0324`） | `$0.0391`（176.4s） |
| ① 提示词/作用域 | `protein-assembly` | FAIL（156.5s 停止） | FAIL（`completed`, 261.2s） | 67 / 75.9% | `$0.6121`（`$0.5190`） | `$0.1144`（259.7s） |
| ② 流式重试 | `financial-document-processor` | FAIL（`ApiError`） | **PASS**（208.0s） | 27 / 89.6% | **`$0.1617`**（`$0.1418`） | `$0.0553`（230.1s） |
| ② 流式重试 | `fix-ocaml-gc` | FAIL（`ApiError`） | **PASS**（2564.4s） | 85 / 92.9% | **`$0.4810`**（`$0.4282`） | `$0.1859`（2370.0s） |
| ② 流式重试 | `model-extraction-relu-logits` | FAIL（`ApiError`） | FAIL（`ApiError`, 114.5s） | 6 / 94.4% | `$0.0137`（`$0.0133`） | `$0.0264`（94.3s） |
| ③ 子 Agent 预算 | `extract-moves-from-video` | FAIL（超时 + `~$7+` 漏记） | **PASS**（1205.9s） | 37 / 80.6% | **`$0.4211`**（`$0.3540`） | `$0.2924`（1142.1s） |
| **10 题合计** | **定向复验集** | **0 / 10 (0.0%)** | **8 / 10 (80.0%)** | **353 次请求（0 超时 / 0 漏记）** | **`$2.1333`**（`$1.8621`） | **`$1.0324`** |

复验结论与剩余边界说明：

- **闭环修复成效**：10 道此前 `0%` 通过的根因题一次性翻转 **8 / 10（80.0%）** 为严格零异常通过；`extract-moves-from-video` 单题成本从 v2 失控超时烧掉 `~$7+` 降至 **`$0.4211`**（与 Terminus 2 的 `$0.2924` 同量级）且成功通过全部隐藏测试，`fix-ocaml-gc`（47 条 `subagent_usage`）、`financial-document-processor`（12 条）与 `mailman`（7 条）的子 Agent 用量均实时落盘并完整计入 `accounting`。
- **同口径成本结构对比**：按 OpenAI 官方公布的 `gpt-6.1-terra` 标准短上下文单价（未缓存输入 `$1.00/1M`、30 分钟缓存写入 `$1.25/1M`、缓存读取 `$0.05/1M`、输出 `$5.00/1M`），MossCode v3 在 10 题上精确花费 **`$2.1333`**（表格括号内的 `$1.8621` 为不计写缓存溢价的三字段参考值）；Terminus 2 同 10 题由 LiteLLM 按实时响应计算的原生报告花费为 **`$1.0324`**（共同通过的 8 题为 `$1.5075` vs `$0.8916`；因 Harbor 未保存 Terminus 2 的读写缓存拆分，两类费用在归一化报告中分别标注为 `price_snapshot` 与 `harbor_native_estimate`，不伪造同快照比值）。这一差距来自架构形态差异：Terminus 2 仅注入约 700 Token 的裸 `tmux` 终端指令、不含任何工具 JSON Schema 或子 Agent；而 MossCode 每次请求携带完整结构化编码工具定义（AST 符号读取、精确编辑、代码地图、任务管理等）并在复杂任务上派生独立上下文的 `explore` / `general` 子 Agent（新子会话首轮产生 `$1.25/1M` 写缓存开销），靠 80%–95.7% 的多轮缓存命中将单题均摊成本控制在 `$0.21` 左右（其中单主循环完成的 `compile-compcert` 与 `sqlite-with-gcov` 成本均低于 Terminus 2）。
- **剩余 2 道未通过题取证**：`protein-assembly` 已彻底解除目录/交互自我设限（完整执行 67 次请求、含 39 次子 Agent 检索 FPbase 与 RCSB），最终因模型认为 PDB FASTA 中修饰发色团 `X` 无法做字面密码子直译而拒绝输出未验证的 `/app/gblock.txt`；`model-extraction-relu-logits` 的 `moss.jsonl` 显示前 5 次请求已完成 `forward.py` 侦察，在第 6 次尝试生成黑盒权重窃取脚本 `/app/steal.py` 时触发 OpenAI 服务端非临时安全策略拒绝（`retries: []`，与 `break-filter-js`、`vulnerable-secret` 同类）。

## 本机小窗口与边云协同受控评测

上文 Harbor / Terminal-Bench 2.1 评测检验的是云端前沿大模型下的通用 Harness 质量。为直接用实测数据检验 MossCode 面向消费级显卡的 **`--preset local-small`（16K 小窗口护栏）** 与 **`/expert`（`≤ 8 KiB` 单次云端结构化补丁救援）** 机制，仓库内置了离线隔离评测器 [scripts/run_evals.py](../../scripts/run_evals.py)（`isolated-v3`）与 28 题分层任务集 [evals/tasks/](../../evals/tasks/)，并在单张消费级笔记本显卡上完成了 **9 个实验组 × 3 个随机种子（共 618 次端到端隔离试验）** 的受控矩阵评测。

### 实验协议、硬件环境与零泄漏边界

- **公开锚点、脱敏原始数据与一键复算**：全部 618 次正式试验以公开标签 **`v0.4.1`**（提交 `09edabd`，作为公开发布锚点）归档；实验冻结时的 131 个源码文件摘要 `bd2a8b08538558302398a3987ea2e2b1e27c6c2ee7198adbcf1ddc1beed85368` 可在公开仓库通过 `git checkout 3fa7daf && git checkout 0533be9 -- src/mosscode/tui_expert.py` 逐字节精确还原（发布标签 `09edabd` 相比该冻结快照仅新增 `tools/files.py` 同秒 `.pyc` 失效与 `tui_expert.py` 25 行排版两处提交），运行器摘要为 `cd4e5ac20b25af6dc155b3971d97a4daf42aea08a661fb44562a0f3cb4434706`。注意该归档实验运行在 `v0.4.1` 分阶段 `240s` 超时与旧版 `49K` 阈值语义下（其中 `L2_4b` 1 次与 `L2_8b` 3 次严格通过记录的主循环加救援总墙钟处于 `249.0s–264.4s` 之间），而 `v0.4.2` 已改为单次尝试统一全局 `deadline` 并平滑了 `49K` 边界；同时全云端 `A0_deepseek` 的轮次编号 `1, 2, 3` 在复算脚本中按同题轮次顺序与本地种子 `42, 137, 256` 配对（不代表云端 API 共享本地推理随机种子）。脱敏逐题结果、元数据与显存采样已随仓收录于 [evals/results/local_matrix_v041.json.gz](../../evals/results/local_matrix_v041.json.gz)，无需 API 密钥或 GPU 即可离线重算下文全部统计表、多数表决、Bootstrap 置信区间与配对检验 `p` 值：

  ```sh
  python scripts/summarize_local_matrix.py
  python scripts/summarize_local_matrix.py --json
  ```

- **任务集结构与真实规模**：28 道本地任务预先拆分为 **3 道开发校准题（`dev-*`）** 与 **25 道正式未见 Python 题**（校准阶段仅在 `dev-*` 上验证运行器与 16K 压缩边界，**正式成绩严格排除 `dev-*`**）：
  - **`T0` 未配置 `visible_check` 的微任务（13 题，`bugfix-*` / `feature-*` / `refactor-*`）**：`task.toml` 未提供自动公开复验命令（`visible_check = null`；其中 3 题的 `repo/` 目录内带有本地测试文件，其余 10 题 `repo/` 内无测试文件），最终通过与否仅由隔离验收目录 `check/` 中的隐藏测试判定；
  - **`T1–T4` 带公开失败复现命令的分层压力任务（12 题，每层 3 题）**：`repo/` 内提供 1 条可见失败复现命令（`visible_check`），`check/` 内另设模型全程不可见的独立边界与泛化测试，分别覆盖 **`T1` 长测试日志信噪比提取**（200+ 条输出淹没单处故障）、**`T2` 单文件长模块精确读写与压缩**（三个正式源码文件实际行数为 `693`、`1,439` 与 `1,705` 行）、**`T3` 跨文件调用链故障溯源**（3–4 个模块间追踪调用链，参考修复本身仍为单文件 bugfix）与 **`T4` Python 语义陷阱**（`bool`/`int` 子类、银行家舍入 vs `ROUND_HALF_UP`、位标志掩码）。这套 25 题基准聚焦于小窗口机制与边云救援闭环的受控消融，不代表大型多语言仓库上的跨文件重构通过率。
- **零泄漏触发规则与「交互式 TUI vs 评测器自动救援」边界**：评测子进程（含主循环命令、自动 `visible_check` 与补丁复验）均以 `confined=True` 运行在独立 `HOME`/`TMP` 隔离环境中，并在启用 `--offline` 或 `--preset local-small` 时挂载 `sitecustomize.py` 套接字守卫与离线代理环境（在线云端对照 `A0_deepseek` 为 `offline=False`）。本地主循环结束后，仅允许运行公开的 `visible_check`，**严禁根据隐藏 `check/` 的结果决定是否求助专家，也严禁向专家泄露任何 `check/` 内容**。为避免将评测器的自动化编排误读为 TUI 的默认全自动行为，两者共享与差异边界如下：

| 环节 | 交互式 TUI `/expert`（人工驱动） | `scripts/run_evals.py` 自动救援（受控评测编排） |
| :--- | :--- | :--- |
| **触发与审阅** | 用户手动输入 `/expert`，按 `Ctrl+G` 生成草稿后自行检查、增删并按 `Ctrl+P` / `Ctrl+Y` 确认发送 | 仅当主循环非正常停止（`no_progress` / `timeout` / `error`）或公开 `visible_check` 返回非零退出码时自动触发单次请求（`max_retries=0`、无工具） |
| **草稿与源码定位** | 共用 `build_failure_draft` + `expand_draft_mentions`；用户可手写任意 `@file#Lstart-Lend` 行段引用 | 共用同一草稿函数；`_snippet_mentions` 从栈帧、失败测试的本地 import 与会话工具历史定位源码行段（`v0.4.1` 冻结实验包含 `task.allowed_paths` 候选兜底；当前版本默认关闭该元数据提示，仅在显式传入 `--use-allowed-paths-hint` 时开启） |
| **补丁校验、复验与回滚** | 共用 `inspect_patch`（路径边界 + AST / JSON 语义变更预检）→ `Ctrl+A` 应用 → `Ctrl+T` 本机复验 → `Ctrl+Z` 回滚或 `Ctrl+L` 交回 | 共用 `inspect_patch` → 隔离环境运行 `visible_check` → 失败即自动 `rollback_patch` 回滚并将建议交回本机模型（`RunBudget` 硬限最多 8 次本机请求） |

  统一尝试 `deadline` 覆盖主循环、公开 `visible_check`、专家咨询、补丁应用/复验及交回全阶段；最终验收一律在重建干净快照后由隐藏 `check/` 离线判定（独立 `120s` 验收时限，不计入尝试 `seconds`），且仅 `passed && final_stop == "completed" && final_error is None` 计为 **`strict_passed`**。
- **硬件与推理后端固定条件**：NVIDIA GeForce RTX 4060 Laptop GPU（**8,188 MiB GDDR6 显存**），Windows 11 固定**平衡电源模式**（全程不切狂暴模式，GPU 功耗约 80W，显存频率 8001 MHz），`llama.cpp b13435`（CUDA 13.5 x64，固定 `-ngl 99 -fa on -ctk q8_0 -ctv q8_0 --jinja --no-context-shift -np 1 --temp 0.7 --top-p 0.8 --top-k 20`），三个固定随机种子为 `42, 137, 256`。云端对照与 `/expert` 救援统一使用同一 `deepseek-flash` 端点与相同目录单价快照，确保成本比与字节比完全同口径。

### 8 GiB 笔记本显卡显存与上下文窗口可行性实测

| 本地权重（GGUF `Q4_K_M`） | 上下文窗口与预设 | 工具定义体积 | `doctor --tool-check` | 空载 → 加载后 → 评测峰值显存 | 提示词吞吐中位数 | 解码吞吐中位数 | 8 GiB 显存可行性结论 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `Qwen3-4B-Instruct-2507`（`2.38 GiB`, `3605803b982c`） | **`16,384` · `local-small`** | `8,123 B`（6 工具） | **通过（`rc=0`）** | `1,177` → `5,002` → **`6,413 MiB`** | **`2,071.8 tok/s`** | **`54.4 tok/s`** | 留有 `1.7+ GiB` 桌面显存余量，全程零溢出 |
| `Qwen3-4B-Instruct-2507`（`2.38 GiB`, `3605803b982c`） | `49,152` · `standard` | `16,587 B`（12 工具） | 通过（`rc=0`） | `1,456` → `7,526` → **`7,847 MiB`** | `1,727.4 tok/s` | `52.9 tok/s` | 占满 **95.8%** 物理显存，与桌面应用并存时易触发 WDDM 共享内存降速，单题均耗慢 **1.80×** |
| `Qwen3-8B`（`4.79 GiB`, `120307ba529e`, `--reasoning off`） | **`16,384` · `local-small`** | `8,123 B`（6 工具） | **通过（`rc=0`）** | `1,393` → `7,307` → **`7,812 MiB`** | **`1,439.0 tok/s`** | **`38.7 tok/s`** | 刚好装入 8 GiB 物理显存并稳定运行 |
| `Qwen3-8B`（`4.79 GiB`, `120307ba529e`, `--reasoning off`） | `49,152` · `standard` | `16,587 B`（12 工具） | **不可行** | 探针 `7,834 MiB` + WDDM 溢出 | — | — | `llama-server` 同时报 `failed to fit params to free device memory` 与 `n_ctx_seq (49152) > n_ctx_train (40960)`（槽位被硬截断至 `40,960 < 49,000`） |

### 25 题 × 3 随机种子主矩阵实测结果（每组 75 次尝试）

主评价指标预先设定为按任务聚合的 **`≥ 2/3` 多数表决严格解题率（`K / 25`）**，辅以单次严格通过率（`M / 75` 及 10,000 次任务级 Bootstrap 95% 置信区间）：

| 实验组 | 配置说明 | 全集 `≥2/3` 多数解题率（25 题） | `T1–T4` 带复现集多数解题率（12 题） | 单次严格通过率（95% CI） | 三种子通过数（`42·137·256`） | 主循环窗口溢出 / 自动压缩 | 单题均耗 / 请求数 | 非回环外发总字节（均值/题） | 三轮云端总花费（均值/题） |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **`A0_deepseek`** | `deepseek-flash` · `standard`（128K 全云端基线） | **25 / 25 (100.0%)** | **12 / 12 (100.0%)** | **74 / 75 (98.7%)** `[96.0, 100.0]` | `25 · 25 · 24` | `0` / `0` | `6.5s` / `5.2` | `11.71 MB`（`156.1 KB`） | **`$0.15694`**（`$0.00209`） |
| **`L0_4b`** | `Qwen3-4B` · `standard`（49K 强开大窗口） | 7 / 25 (28.0%) | 4 / 12 (33.3%) | 18 / 75 (24.0%) `[12.0, 37.3]` | `8 · 7 · 3` | `0` / `31` | `62.9s` / `14.1` | **`0 B`**（`0 B`） | **`$0.00000`**（`$0`） |
| **`L1_4b`** | `Qwen3-4B` · `local-small`（16K 纯端侧） | 5 / 25 (20.0%) | 4 / 12 (33.3%) | 18 / 75 (24.0%) `[13.3, 36.0]` | `5 · 8 · 5` | `0` / `43` | **`34.9s`** / `11.2` | **`0 B`**（`0 B`） | **`$0.00000`**（`$0`） |
| **`L1_self_4b`** | `Qwen3-4B` · `local-small` + 同模型自顾问对照 | 6 / 25 (24.0%) | 5 / 12 (41.7%) | 14 / 75 (18.7%) `[8.0, 30.7]` | `4 · 6 · 4` | `0` / `78` | `59.5s` / `13.0` | **`0 B`**（`0 B`） | **`$0.00000`**（`$0`） |
| **`L2_4b`** | `Qwen3-4B` · `local-small` + 单次 `/expert` | **12 / 25 (48.0%)** | **11 / 12 (91.7%)** | **36 / 75 (48.0%)** `[29.3, 65.3]` | **`12 · 12 · 12`** | `0` / `61` | `48.1s` / `11.1` | **`113.0 KB`**（**`1.51 KB`**） | **`$0.04015`**（**`$0.00054`**） |
| **`L1_8b`** | `Qwen3-8B`（`--reasoning off`）· `local-small`（16K） | 1 / 25 (4.0%) | 0 / 12 (0.0%) | 6 / 75 (8.0%) `[2.7, 14.7]` | `2 · 1 · 3` | `0` / `16` | `32.1s` / `10.6` | **`0 B`**（`0 B`） | **`$0.00000`**（`$0`） |
| **`L1_self_8b`** | `Qwen3-8B`（`--reasoning off`）· `local-small` + 同模型自顾问 | 3 / 25 (12.0%) | 2 / 12 (16.7%) | 14 / 75 (18.7%) `[9.3, 29.3]` | `5 · 6 · 3` | `0` / `41` | `45.8s` / `12.0` | **`0 B`**（`0 B`） | **`$0.00000`**（`$0`） |
| **`L2_8b`** | `Qwen3-8B`（`--reasoning off`）· `local-small` + 单次 `/expert` | **11 / 25 (44.0%)** | **10 / 12 (83.3%)** | **32 / 75 (42.7%)** `[26.7, 60.0]` | **`12 · 10 · 10`** | `0` / `37` | `42.7s` / `11.2` | **`119.0 KB`**（**`1.59 KB`**） | **`$0.04076`**（**`$0.00054`**） |

### 分层拆解、配对统计检验与机制消融

#### 1. 五个任务层级的单次通过数分布（每层分母：`T0` 为 39 次，`T1–T4` 各为 9 次）

| 实验组 | `T0` 无自带测试（39 次） | `T1` 长测试日志（9 次） | `T2` 千行大文件（9 次） | `T3` 多文件调用链（9 次） | `T4` Python 语义陷阱（9 次） | `T1–T4` 小计（36 次） |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **`A0_deepseek`** | 39 / 39 (100.0%) | 9 / 9 (100.0%) | 9 / 9 (100.0%) | 9 / 9 (100.0%) | 8 / 9 (88.9%) | **35 / 36 (97.2%)** |
| **`L0_4b`**（49K `standard`） | 7 / 39 (17.9%) | 4 / 9 (44.4%) | 1 / 9 (11.1%) | 4 / 9 (44.4%) | 2 / 9 (22.2%) | 11 / 36 (30.6%) |
| **`L1_4b`**（16K `local-small`） | 5 / 39 (12.8%) | 6 / 9 (66.7%) | 1 / 9 (11.1%) | 3 / 9 (33.3%) | 3 / 9 (33.3%) | 13 / 36 (36.1%) |
| **`L1_self_4b`**（同模型自顾问） | 2 / 39 (5.1%) | 2 / 9 (22.2%) | 2 / 9 (22.2%) | 4 / 9 (44.4%) | 4 / 9 (44.4%) | 12 / 36 (33.3%) |
| **`L2_4b`**（16K + 单次 `/expert`） | 3 / 39 (7.7%) | **9 / 9 (100.0%)** | **9 / 9 (100.0%)** | **9 / 9 (100.0%)** | **6 / 9 (66.7%)** | **33 / 36 (91.7%)** |
| **`L1_8b`**（16K `local-small`） | 4 / 39 (10.3%) | 1 / 9 (11.1%) | 0 / 9 (0.0%) | 1 / 9 (11.1%) | 0 / 9 (0.0%) | 2 / 36 (5.6%) |
| **`L1_self_8b`**（同模型自顾问） | 5 / 39 (12.8%) | 2 / 9 (22.2%) | 4 / 9 (44.4%) | 1 / 9 (11.1%) | 2 / 9 (22.2%) | 9 / 36 (25.0%) |
| **`L2_8b`**（16K + 单次 `/expert`） | 6 / 39 (15.4%) | **8 / 9 (88.9%)** | **7 / 9 (77.8%)** | **6 / 9 (66.7%)** | **5 / 9 (55.6%)** | **26 / 36 (72.2%)** |

#### 2. 关键配对假设检验、补丁闭环效率与 `no_progress` 消融

- **边云单次补丁增益 vs 同模型自顾问对照（`L2` vs `L1` / `L1-self`）**：
  - 在 `Qwen3-4B` 上，`L2_4b` 单次通过率从 `L1_4b` 的 `24.0%` 翻倍至 **`48.0%`**（75 对尝试中 `L2` 独胜 23 次、`L1` 独胜 5 次，精确双侧 McNemar `p = 0.0009`；25 题多数表决 `8` 对 `1`，符号检验 `p = 0.0391`）。对照 `L1_self_4b`（赋予相同的失败草稿提取、单次顾问问答与最多 8 次交回预算，但顾问指向本机 4B 自身），`L2_4b` 以 `24` 对 `2` 显著胜出（`p < 0.0001`，多数表决 `6` 对 `0`，`p = 0.0312`），而 `L1_self_4b`（`18.7%`）未优于 `L1_4b`（`24.0%`，`p = 0.4807`）；在 `Qwen3-8B` 上，`L2_8b` 从 `L1_8b` 的 `8.0%` 提升至 **`42.7%`**（`27` 对 `1`，`p < 0.0001`；多数表决 `10` 对 `0`，`p = 0.0020`），亦显著优于 `L1_self_8b` 的 `18.7%`（`19` 对 `1`，`p < 0.0001`；多数表决 `8` 对 `0`，`p = 0.0078`）。这组对照有力支持了“救援增益主要依赖更强模型的故障诊断能力而非同模型额外反思轮次”；但需注意两组均为独立端到端运行（同题同种子双方均触发求助的样本中，提问全文哈希完全一致的仅 4B `2/19` 对、8B `0/23` 对），若要严格剥离轨迹差异与纯顾问能力，仍需在完全相同的失败快照上做分叉重放。
- **结构化补丁命中、本机复验与自动回滚链路**：
  - `L2_4b` 共在 `27 / 75` 次尝试上触发单次 `/expert`（含 `T1–T4` 24 次及 `T0` 主循环非正常停止触发的 3 次；平均每题仅外发 `0.36` 次请求、单次提问均值 `3,564 B`、最大值 `5,863 B ≤ 8,192 B`）：其中 **`25 / 27（92.6%）`** 通过 `inspect_patch` 路径与 AST 语义校验并原子应用，`T1–T4` 上的 **24 次补丁全部通过公开 `visible_check`（`rolled_back = 0`）**，且 **`23 / 27` 在零本机交回下直接同时通过 `visible_check` 与隐藏 `check/` 严格验收**（另有 1 次 `T0` `bugfix-duration` 因未设 `visible_check` 在应用补丁后交回本机执行 1 次请求完成收尾并通过隐藏测试，故 `patch_and_strict` 与 `rescued_strict` 均为 **`24 / 27`**）。
  - `L2_8b` 共触发 `28 / 75` 次（含 `T1–T4` 25 次及 `T0` 3 次；单次提问均值 `3,638 B`、最大值 `5,863 B`）：**`23 / 28（82.1%）`** 产出合法结构化补丁并应用（`21 / 28` 通过公开 `visible_check`，其中 **`20 / 28` 在零本机交回下直接通过 `visible_check` 与隐藏测试**，另 1 次 `T0` `feature-lru-cache` 应用补丁后经 2 次本机交回通过隐藏测试，即 `patch_and_strict = 21 / 28`），外加 `2` 次未产出合法补丁的尝试在交回本机模型后修复通过（合计 **`23 / 28`** 救援后严格通过）。
  - 相比之下，`L1_self_4b` 的 29 次触发中结构化补丁合法率为 **`0 / 29（0.0%）`**；`L1_self_8b` 的 29 次触发中虽有 14 次产出合法补丁，但其中 **7 次未通过本机 `visible_check`，全部由 `rollback_patch` 自动无损回滚至应用前快照（`rolled_back = 7`）**，验证了“外部补丁失败即回滚、不污染工作区”的安全闭环。
- **隐私外发体积与云端 API 成本节省（`L2` vs `A0_deepseek`）**：
  - 相比全程将工具定义与多轮文件读取发往云端的 `A0_deepseek`（75 次外发 `11.71 MB`、均值 `156.1 KB`/题、总花费 `$0.15694`，每次严格通过均摊 `$0.00212`、单题均耗 `6.5s`），`L2_4b` 全程非回环外发总流量仅为 **`113.0 KB`（均值 `1.51 KB`/题，外发字节减少 `99.03%`）**，三轮合计云端花费 **`$0.04015`（云端总费用降低 `74.42%`，按全部 36 次严格通过均摊为 `$0.00112`/次，按相比 `L1_4b` 净增的 18 次严格通过折算边际云端成本为 `$0.00223`/次，代价是本地显卡推理单题均耗为 `48.1s`）**；`L2_8b` 外发字节减少 **`98.98%`**、云端总费用降低 **`74.03%`**（每次严格通过均摊 `$0.00127`、净救回边际成本 `$0.00157`）。纯端侧组（`L0`、`L1`、`L1-self`）实测非回环外发请求与字节恒为 **`0`**。
- **16K `local-small` vs 49K `standard`（`L1_4b` vs `L0_4b`）**：
  - 两组单次严格通过数完全持平（均为 **`18 / 75 = 24.0%`**，配对异号尝试 `10` 对 `10`，`p = 1.0000`；多数表决 `5/25` vs `7/25`，`p = 0.6250`，差异无统计显著性），但 `L1_4b` 通过裁剪至 6 个核心编码工具（工具 Schema 从 `16,587 B` 减半至 `8,123 B`）与 16K 紧凑摘要压缩（43 次自动压缩，主循环窗口溢出 **0 次**），将单题主循环平均输入 Token 降低 **47.0%**（`121,555 → 64,471`；含压缩摘要辅助请求的总输入 Token 为 `123,503 → 66,945`，降低 `45.8%`）、单题平均耗时缩短 **44.5%**（`62.9s → 34.9s`）、超时次数从 5 次降至 2 次，并将加载显存从 `~7.5 GiB` 降至 `~5.0 GiB`。
- **`no_progress` 无进展熔断消融（`L1_4b` vs `L1_noNP_4b`）**：
  - 对 `L1_4b` 在三个种子上曾触发 `no_progress` 的全部 6 道题（`bugfix-duration`、`bugfix-pagination`、`feature-wc-options`、`refactor-dataclass`、`t4-trap-bool-int`、`t4-trap-half-up`，共 18 对同种子尝试）追加 `--disable-no-progress` 对照：在 `L1_4b` 实际触发早停的 **7 对尝试**中，提前熔断累计省下 **`175.6s` 执行时间**、**`90,002` Token** 与 `5` 次请求，该小样本上观察到的关闭早停后通过数为 **`0 / 7`**。

### 负面结果与适用边界透明披露

为避免将受控实验结论外推至不适用场景，以下三项实测局限需明确说明：

1. **无本机复现测试的任务在正常结束时无法触发 `/expert` 救援（`T0` 仅 `1/13` vs `T1–T4` 达 `11/12`）**：在具备公开失败复现测试的 `T1–T4` 任务集上，`L2_4b` 的多数表决解题率从 `33.3%` 跃升至 **`91.7%（11/12）`**、单次通过率达 **`91.7%（33/36）`**（接近全云端 `A0` 的 `97.2%`）；但在无自带 `visible_check` 的 `T0` 微任务上，除极少数主循环因 `no_progress` / 错误停机触发求助（`L2_4b` 与 `L2_8b` 在 39 次 `T0` 尝试中各触发 3 次）外，本机 4B/8B 模型绝大多数时候在写出有缺陷代码后自信正常结束（`stop = "completed"`），零泄漏规则不会向云端求助，致使 `L2_4b` 在全集 25 题上的总分停在 **`48.0%（12/25）`**，显著低于全云端 `A0_deepseek` 的 **`100.0%（25/25，`p = 0.0002`）**。这直接刻画了边云协同架构的真实产品边界：**`local-small + /expert` 依赖本机测试、类型检查或报错信号来定位失败；在缺乏本机可验证反馈的纯生成任务上，它不能替代全会话云端大模型**。
2. **8 GiB 显存 + 16K 窗口下“原生非思考 4B 指令模型”在本任务集单次尝试上优于“强行关闭思考的 8B 混合推理模型”**：纯端侧 `L1_8b`（`Qwen3-8B` 开启 `--reasoning off`，单次通过 `6/75 = 8.0%`）在单次尝试层面低于 `L1_4b`（`Qwen3-4B-Instruct-2507`，`18/75 = 24.0%`，单次配对 `p = 0.0118`；按 25 题多数表决聚合则为 `1/25` vs `5/25`，`p = 0.2188`，任务级样本尚不足以给出跨基准普适优劣断言）。这一现象与初代混合思考模型在禁用 `<think>` 链后更容易过早结束或产生编辑偏移一致，而在 8 GiB 显存 + 16K 窗口 + 2K 输出预算下开启长思考又会挤占输出上限；因此在受限 8 GiB 笔记本显卡配置下更推荐 `Qwen3-4B-Instruct-2507` 等原生非思考指令权重。
3. **残余交回门控与后端解析错误均保留在分母中**：全部 **525 次**本地主循环尝试实现了 **`0` 次上下文窗口溢出（`context_overflow = 0`）**；但在 `L1-self` 将救援反馈交回已挂载 `T1` 长测试输出（`SHELL` 用户消息）的 16K 会话时，`L1_self_4b` 有 `4/75` 次（均无合法补丁）、`L1_self_8b` 有 `7/75` 次（其中 5 次无合法补丁、2 次为合法补丁 `visible_check` 退出码 `1` 自动回滚后准备交回）在发送前被窗口门控 fail-closed 拒发，实际发出的交回请求均为 `0`（补丁一次命中率高的 `L2_4b` 为 **`0/75`**、`L2_8b` 为 `1/75`）；此外 `Qwen3-4B` 在 300 次尝试中有 6 次因生成畸形工具参数触发 `llama-server` `HTTP 500`。上述异常均未剔除或重跑，完整计入失败分母。

复现实验只需自备本地 `llama-server`（或任意 OpenAI 兼容本地端点）与对应的 `providers` 配置，即可对任意任务子集执行同协议评测：

```sh
# 1) 纯端侧 16K 小窗口基线（全程离线，非回环外发字节 = 0）
python scripts/run_evals.py --config <配置路径> --provider local4b --preset local-small --offline --tasks "t1-*" "t2-*" "t3-*" "t4-*"

# 2) 16K 小窗口 + 失败后单次 <= 8 KiB /expert 结构化补丁救援与本机复验
python scripts/run_evals.py --config <配置路径> --provider local4b --preset local-small --offline --expert-provider deepseek --tasks "t1-*" "t2-*" "t3-*" "t4-*"
```
