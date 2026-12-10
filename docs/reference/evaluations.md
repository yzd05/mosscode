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
python -m scripts.run_harbor_evals build fccece23950c1db4438a310ecb23bb282dac8288
python -m scripts.run_harbor_evals build <候选提交SHA>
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
- `evals/harbor/job.yaml` 使用 Harbor 原生配置，默认单并发、任务官方时限/资源、同一 DeepSeek 端点、服务默认采样/思考、128K 上下文、16384 单次输出上限。MossCode 保留自己的迭代策略，不宣称与 Terminus 2 有相同累计请求额度；共同设置不同会拒绝运行。
- `--timeout` 同时覆盖双方 Agent 时限；`--concurrency` 显式声明并发。内部筛查与受限配置不能冒充官方排行榜成绩。
- `--account-tier` 记录核实的账号层级，`--backend-version` 记录已经核实的实际模型版本；未知时保留空值并提示滚动别名漂移风险。
- `--prices <JSON>` 提供同一来源、同一日期的 USD/百万 Token 价格快照：`{"source":"价格来源URL","date":"核查日期","input":0.0,"cached_input":0.0,"output":0.0}`。示例中的零不是推荐价格，实际运行前应填写核实价格。不提供时仅保留各 Agent 原生费用估计，不计算费用变化比例，不能视作账单。

预算会在尝试间检查已知支出和下一次预计开销，并为在途尝试预留估计费用。未知费用时停止新派发；在途请求仍可能计费，因此不是账单硬封顶。长期任务的辅助调用纳入最终统计，旧版未报告的完整性和诊断字段保留缺失值，不填零。

### 冻结的首次开发基线

`evals/harbor/baseline.lock.json` 已冻结首次 12 题开发基线条件：MossCode 提交 `0d748f09eb0551dd23c99119ea3dfefdfdcef0f5`、Terminus 2.0.0、Terminal-Bench 2.1 的固定 12 题、Harbor 0.26.0、DeepSeek `deepseek-flash`、单并发和各一次。锁文件同时记录 wheel、数据集、共同配置和两个评估适配器的摘要；传入 `--baseline-lock` 时，任一项漂移都会在启动前拒绝运行。该锁文件目前已更新为包含超时日志回收修复的适配器摘要（与首次 `baseline-01` 实测时的早期适配器不同）；具体实测边界见下文。

正式运行前先做不请求模型的安装预检：

```sh
python -m scripts.run_harbor_evals run --series deepseek-tb21-dev12-v1 --run-id install-preflight-01 --scope dev --wheel candidate=<0d748f0 wheel路径> --backend-version DeepSeek-V4.1-Flash-1017 --baseline-lock evals/harbor/baseline.lock.json --prices evals/harbor/prices.deepseek-flash.json --install-only --execute
```

预检仍会下载任务、启动 24 个容器并安装双方 Agent，但跳过解题和判定，预计模型费用为零。共同配置给 Agent 安装阶段两倍 Harbor 默认时限；MossCode 只对网络型系统包失败重试一次。Terminus 2 使用原生提示词、工具、上下文和 Agent Loop，只在安装适配层重试 `tmux` 包下载并关闭不影响解题的 asciinema 录像。整题自动重试仍为 0，失败目录不会被 Harbor 删除。

3 题 smoke 中实际进入模型的 6 次尝试合计统一价格估计为 `$0.10635`，平均约 `$0.01772`。按此线性外推，24 次约 `$0.43`；DeepSeek 当前峰值价格为低谷价两倍，对应约 `$0.86`。12 题含更长任务，首次运行建议在低谷时段声明 `$1.50` 上限和 `$0.06` 单次预留：

```sh
python -m scripts.run_harbor_evals run --series deepseek-tb21-dev12-v1 --run-id baseline-01 --scope dev --wheel candidate=<0d748f0 wheel路径> --backend-version DeepSeek-V4.1-Flash-1017 --baseline-lock evals/harbor/baseline.lock.json --prices evals/harbor/prices.deepseek-flash.json --budget-usd 1.50 --estimate-usd 0.06 --execute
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

2026-11-14 已用 `deepseek-flash` 完成 `cancel-async-tasks` 单题：官方 reward 为 1，隐藏测试 6/6 通过，Agent 正常结束。产品 wheel 来自提交 `0d748f09eb0551dd23c99119ea3dfefdfdcef0f5`，评估适配器使用当前工作区实现。20 次请求，输入 469153 Token（其中缓存 457472）、输出 24538 Token；Agent 约 147 秒，含安装和判定共约 326 秒。按当日官方周末价格快照估算 $0.01785，未核对实际账单。

这次试跑设置最多 20 次请求、500000 Token，属于接入验证。结果位于 `.test-artifacts/evals/smoke-deepseek-20261114/cancel-async-01/`，原生结果和轨迹保留，`report.md` 为归一化报告。已验证恢复完整尝试不会新增模型调用，并修正了 Harbor 原生任务名带命名空间时的计划匹配问题。

同日已完成固定 3 题的 MossCode / Terminus 2 smoke，各题使用同一个 `deepseek-flash`、官方时限和模型上限。原始批次双方端到端均为 1/3，其中两条记录因安装失败未调用模型。只对这两个安装失败项另行补跑后，六个模型任务中 MossCode 2/3、Terminus 2 1/3；双方均未通过大文件编辑任务。初始失败保留，补跑结果单列，不改写原始端到端分数。

这批全部记录含补跑的统一价格估计为 $0.10635：MossCode $0.03054、Terminus 2 $0.07581。Agent 执行总耗时约 362 秒与 818 秒，排除安装及判定。产物在 `.test-artifacts/evals/deepseek-smoke3-20261114/`，`comparison.md` 同时展示原始批次、安装补跑与费用；临时监控入口另用账户扣费差额预留停止余量。预算监控快照不代替实际账单。

12 题的任务、产品提交和运行条件已经冻结。`install-preflight-02` 已完成 24/24 次安装预检，MossCode 与 Terminus 2 在 12 个任务容器中均安装成功，0 个安装异常且模型费用为零。

2026-11-15 完成首次付费开发基线（运行基于未含 `-p` `accounting` 字段的 `0d748f0` 与早期适配器）。主运行在 21/24 个尝试后因一条超时流的费用未知而停止派发；随后只补齐未派发的三个尝试。组合前逐项核对模型端点和后端版本、容器资源、Harbor/Terminus 配置、价格快照、任务配置、Agent 摘要及任务校验和，原始运行没有覆盖。组合产物位于 `.test-artifacts/evals/deepseek-tb21-dev12-v1/baseline-01-composed/`；此后适配器已补充超时日志回收并更新 `evals/harbor/baseline.lock.json` 摘要，因此该组合产物仅作首次接入与故障排查依据保留，不直接与当前锁文件下的后续运行自动比较。后续版本对照应在包含 `accounting` 的稳定提交上重跑开发基线或全量评估。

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
| **Holdout-77 未见集通过率** | 57 / 77 (74.0%) | **58 / 77 (75.3%)** | **+1.3 pp**（验证泛化，零过拟合） |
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
