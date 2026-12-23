# Evaluations & Reproducibility

MossCode ships both its evaluation harnesses and the sanitized raw trial records needed to audit its claims offline. The full archive (including per-task logs and historical dev-set notes) lives in [docs/reference/evaluations.md](reference/evaluations.md) (in Chinese); this page summarizes the methodology, raw artifacts, reproduction commands, and known boundaries in English.

---

## 1. 8 GiB Laptop GPU Local & Edge-Cloud Controlled Matrix (618 Trials)

To test whether `--preset local-small` (16K window guardrails) and one-shot `/expert` (`<= 8 KiB` structured cloud patch rescue) actually make 4B/8B models usable on consumer hardware, we ran a frozen **9-group x 3-seed (`42, 137, 256`) = 618-trial** isolated benchmark on an **NVIDIA GeForce RTX 4060 Laptop GPU (8,188 MiB VRAM)** under Windows 11 Balanced power mode (`~80W`) with `llama.cpp b13435` (CUDA 13.5, `Q4_K_M`).

### One-Command Offline Audit

Every raw trial row, metadata record, and GPU VRAM telemetry snapshot is bundled in [evals/results/local_matrix_v041.json.gz](../evals/results/local_matrix_v041.json.gz) (release anchor tag `v0.4.1`, commit `09edabd73fbd796a96a7391043a9b59c654e35ef`; the exact 131-file frozen source digest `bd2a8b085385...` is reconstructed from public git history via `git checkout 3fa7daf && git checkout 0533be9 -- src/mosscode/tui_expert.py`, runner digest `cd4e5ac20b25...`). Note that this archived `v0.4.1` matrix ran under per-stage `240s` timeouts where 4 rescued `strict_passed` trials totaled `249.0s-264.4s` across main loop + rescue (whereas `v0.4.2` enforces a single attempt `deadline` from main loop through handback, plus a separate `120s` hidden-grader cap excluded from `seconds`), and online `A0_deepseek` (`offline=False`) used run indices `1..3` paired by task order with local seeds `42, 137, 256`. Recompute every table cell, majority vote, Bootstrap 95% CI, exact paired McNemar/sign-test `p`-value, and `no_progress` ablation figure locally without any API key or GPU:

```bash
python scripts/summarize_local_matrix.py
python scripts/summarize_local_matrix.py --json
```

### Task Split & Interactive TUI vs. Automated Harness Scope

The 28 tasks in [evals/tasks/](../evals/tasks/) are pre-split into **3 dev calibration tasks (`dev-*`, excluded from all formal scores)** and **25 unseen formal Python tasks**:

- **`T0` micro-tasks without a configured `visible_check` (13 tasks)**: single-file bugfixes, small features, and refactors where `task.toml` leaves `visible_check` unset (3 tasks carry local test files inside `repo/`, 10 do not); final grading runs an isolated hidden `check/` suite.
- **`T1-T4` verification-equipped stress tasks (12 tasks, 3 per tier)**: each provides one visible failing reproduction command (`visible_check`) in `repo/` plus an unseen generalization/edge-case test suite in `check/`:
  - `T1`: noisy 200+ line test output burying one failure;
  - `T2`: 693-1,705 line single-file modules (`orders.py` 693, `units.py` 1,439, `validators.py` 1,705);
  - `T3`: 3-4 file call-chain fault localization (single-file reference bugfix);
  - `T4`: Python semantic traps (`bool`/`int` subclassing, `ROUND_HALF_UP` vs. banker's rounding, bitflag masks).

| Dimension | Interactive TUI `/expert` | `scripts/run_evals.py` Automated Rescue |
| :--- | :--- | :--- |
| **Trigger** | Developer opens `/expert`, presses `Ctrl+G`, inspects/edits draft, and confirms preview | Triggered automatically only when main loop stops abnormally or public `visible_check` exits non-zero (never from hidden `check/`) |
| **Draft & Snippet Selection** | Shared `build_failure_draft` + explicit `@file#Lstart-Lend` written by the user | Shared `build_failure_draft` + `_snippet_mentions` locating files from stack frames, test imports, and tool history (the frozen `v0.4.1` matrix also allowed `task.allowed_paths` fallback; `run_evals.py` now defaults to zero metadata hints unless `--use-allowed-paths-hint` is passed) |
| **Patch Validation & Rollback** | Shared `inspect_patch` (path boundary + AST/JSON semantic diff) -> `Ctrl+A` apply -> `Ctrl+T` verify -> `Ctrl+Z` rollback | Same `inspect_patch` -> confined `visible_check` (`HOME`/`TMP` isolated; Python socket guard enabled under `--offline` or `local-small`) -> automatic `rollback_patch` + up to 8 local handback requests on verification failure |

### Main Matrix Results (25 Unseen Tasks x 3 Seeds = 75 Trials / Group)

| Group | `T1-T4` Majority Solve (12) | Full-25 Majority Solve | Per-Attempt Strict Pass (75) | Loaded VRAM / Mean Time | Non-Loopback Outbound / Task | 3-Seed Cloud Spend (Per Strict Pass) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **`A0_deepseek`** (`deepseek-flash` 128K `standard`) | **12 / 12 (100.0%)** | **25 / 25 (100.0%)** | **74 / 75 (98.7%)** `[96.0, 100.0]` | — / `6.5s` | `156.1 KB` | `$0.15694` (`$0.00212`) |
| **`L0_4b`** (`Qwen3-4B` · 49K `standard`) | 4 / 12 (33.3%) | 7 / 25 (28.0%) | 18 / 75 (24.0%) `[12.0, 37.3]` | `7.5 GiB` / `62.9s` | **`0 B`** | **`$0`** |
| **`L1_4b`** (`Qwen3-4B` · 16K `local-small`) | 4 / 12 (33.3%) | 5 / 25 (20.0%) | 18 / 75 (24.0%) `[13.3, 36.0]` | **`5.0 GiB` / `34.9s`** | **`0 B`** | **`$0`** |
| **`L1_self_4b`** (16K + same-model self-consult) | 5 / 12 (41.7%) | 6 / 25 (24.0%) | 14 / 75 (18.7%) `[8.0, 30.7]` | `5.2 GiB` / `59.5s` | **`0 B`** | **`$0`** |
| **`L2_4b`** (16K + one-shot `<= 8 KiB` `/expert`) | **11 / 12 (91.7%)** | **12 / 25 (48.0%)** | **36 / 75 (48.0%)** `[29.3, 65.3]` | `5.2 GiB` / `48.1s` | **`1.51 KB` (-99.0%)** | **`$0.04015` (`$0.00112`)** |
| **`L1_8b`** (`Qwen3-8B` `--reasoning off` · 16K) | 0 / 12 (0.0%) | 1 / 25 (4.0%) | 6 / 75 (8.0%) `[2.7, 14.7]` | `7.3 GiB` / `32.1s` | **`0 B`** | **`$0`** |
| **`L1_self_8b`** (16K + same-model self-consult) | 2 / 12 (16.7%) | 3 / 25 (12.0%) | 14 / 75 (18.7%) `[9.3, 29.3]` | `7.4 GiB` / `45.8s` | **`0 B`** | **`$0`** |
| **`L2_8b`** (16K + one-shot `<= 8 KiB` `/expert`) | **10 / 12 (83.3%)** | **11 / 25 (44.0%)** | **32 / 75 (42.7%)** `[26.7, 60.0]` | `7.3 GiB` / `42.7s` | **`1.59 KB` (-99.0%)** | **`$0.04076` (`$0.00127`)** |

Key takeaways and honest limitations:

- **Zero main-loop context overflows (`0 / 525`)**: `16K local-small` matched `49K standard` per-attempt accuracy (`18/75`, paired `p = 1.0000`) while cutting loaded VRAM by `~2.5 GiB` and mean runtime by `44.5%` (`62.9s -> 34.9s`). `Qwen3-8B` (`--reasoning off`) scored `6/75` vs `18/75` for `Qwen3-4B` per attempt (`p = 0.0118`; task-level majority vote `1/25` vs `5/25`, `p = 0.2188`), and cannot run `49K standard` on 8 GiB due to VRAM overflow and its `40,960` training context cap. During post-rescue handback into 16K histories carrying long `T1` `SHELL` logs, the pre-send context gate blocked `4/75` `L1_self_4b` trials and `7/75` `L1_self_8b` trials (`5` without a valid patch and `2` after a failing patch rolled back; `0` handback requests sent) versus `0/75` in `L2_4b` and `1/75` in `L2_8b`.
- **Evidence for stronger-model rescue over self-reflection turns**: `L2_4b` beat both pure local `L1_4b` (`23:5` discordant attempts, exact McNemar `p = 0.0009`; majority vote `8:1`, `p = 0.0391`) and same-model self-consultation `L1_self_4b` (`24:2`, `p < 0.0001`; majority vote `6:0`, `p = 0.0312`), cutting outbound bytes by **99.03%** (`113.0 KB` vs `11.71 MB`) and total cloud spend by **74.42%** (`$0.04015` vs `$0.15694`, or `$0.00112` vs `$0.00212` per strict pass), at the cost of slower local inference (`48.1s` vs `6.5s`). Because `L2` and `L1-self` ran independent trajectories (matching exact question hashes on `2/19` shared 4B triggers and `0/23` shared 8B triggers), this supports stronger model diagnosis driving the gain, while snapshot-forked replay from identical failure states remains future work for strict single-factor isolation.
- **Clear failure boundary when no local check exists**: On `T0` tasks without `visible_check`, apart from rare abnormal main-loop stops (`3 / 39` trials in `L2_4b` and `L2_8b`), the local model finishes confidently with buggy code, so zero-leakage rules do not trigger `/expert` (`1/13` majority solve vs `25/25` for full-cloud `A0`). Among `L2_4b`'s `27` rescues, `25/27` applied valid patches, `24/27` passed `visible_check`, and **`23/27` achieved `strict_passed` directly with zero local handback** (plus `1` `T0` patch finishing after `1` handback turn = `24/27` rescued `strict_passed`; in `L2_8b`, **`20/28` passed directly with zero handback**, `1` `T0` patch passed after `2` handback turns, and `2` trials without a valid patch recovered during handback = `23/28` rescued `strict_passed`). `local-small + /expert` is built for test-driven / error-driven repair loops, not unverified open-ended code generation. Also, these 25 controlled tasks are compact single-file Python bugfixes/features rather than large multi-language repositories.

---

## 2. Terminal-Bench 2.1 Cloud Harness Benchmarks (Harbor 0.26.0)

To separate model capability from harness engineering on full Linux system/coding tasks, we ran **4 full-suite 89-task rounds (356 container trials)** plus a **10-task targeted v3 root-cause regression** using [evals/harbor/](../evals/harbor/) (`repeat=1`, `max_retries=0`, full 89 tasks in the denominator):

1. **DeepSeek `deepseek-flash` Full-89 v1 (`1b3e4c0`, 16K output) -> v2 (`a2c29fa`, 64K output + POSIX daemon pipe fix + static `uv` upload)**:
   - Full-89 pass rate: **`66/89 (74.2%)`** in v1, **`65/89 (73.0%)`** in v2 (union **`76/89 = 85.4%`**; unseen Holdout-77 improved `57/77 -> 58/77`, strict zero-exception Holdout-77 improved `52/77 -> 54/77`).
   - MossCode harness/runtime failures dropped from **`8/89` to `0/89`** (4 thinking-truncation tasks flipped to `4/4 PASS`; 2 POSIX detached-daemon deadlock tasks sped up `5.8x-7.8x` and passed; container setup dropped `29.4s -> 9.9s`).
2. **Same-Model Head-to-Head (`openai/gpt-6.1-terra`, OpenAI Responses, 64K output / 200K context — see [job.openai-responses.yaml](../evals/harbor/job.openai-responses.yaml) and [prices.gpt-6.1-terra.json](../evals/harbor/prices.gpt-6.1-terra.json))**:
   - **MossCode v2 (`a2c29fa`)**: `64 / 89 (71.9%)` strict pass (`~ $15` actual spend due to one uncapped sub-agent burning `~$7+` before timeout).
   - **Terminus 2 (`2.0.0`)**: **`76 / 89 (85.4%)`** strict pass (`$5.51` native LiteLLM spend).
   - **Root-cause audit & v3 (`d3550f2`) 10-task targeted verification**: Auditing all 15 tasks where Terminus 2 beat MossCode v2 traced **10 / 15** to three generic runtime bugs: (a) headless prompt wording causing the model to refuse edits outside the project directory or wait for user confirmation (6 tasks), (b) OpenAI SSE `server_error` / `rate_limit_exceeded` frames not retried before visible output (3 tasks), and (c) uncapped `general` sub-agent turns/tokens (1 task). Fixing those three defects in `d3550f2` and re-testing the 10 tasks under identical conditions lifted strict pass rate from **`0 / 10` to `8 / 10`** at **`$2.1333`** exact 4-field snapshot spend under OpenAI's official standard short-context pricing (`input: $1.00`, 30m `cache_write: $1.25`, `cached_input: $0.05`, `output: $5.00` per 1M tokens in `prices.gpt-6.1-terra.json`; `$1.8621` without cache-write surcharge). Terminus 2's **`$1.0324`** on the same 10 tasks is reported separately as `harbor_native_estimate` (LiteLLM native cost) rather than a uniform `price_snapshot` ratio because Harbor `0.26.0` omits `cache_write_tokens` and zeroes `n_cache_tokens` on `openai-responses` (`BatchBudget` stops fail-closed by default when cache splits are missing, or reserves conservative cache-write surcharge when `--allow-native-cost` is explicitly enabled). Following evaluation discipline, the 10-task re-test is reported separately and never folded back into the Full-89 score.
