from __future__ import annotations

import argparse
import gzip
import json
import math
import random
from pathlib import Path
from statistics import median
from typing import Any
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BUNDLE = ROOT / "evals" / "results" / "local_matrix_v041.json.gz"
MAIN_GROUPS = (
    "A0_deepseek",
    "L0_4b",
    "L1_4b",
    "L1_self_4b",
    "L2_4b",
    "L1_8b",
    "L1_self_8b",
    "L2_8b",
)
TIERS = ("T0", "T1", "T2", "T3", "T4")
PAIRED_COMPARISONS = (
    ("L1_4b", "L0_4b"),
    ("L2_4b", "L1_4b"),
    ("L2_4b", "L1_self_4b"),
    ("L1_self_4b", "L1_4b"),
    ("L2_8b", "L1_8b"),
    ("L2_8b", "L1_self_8b"),
    ("L1_8b", "L1_4b"),
    ("L2_8b", "L2_4b"),
    ("A0_deepseek", "L2_8b"),
    ("A0_deepseek", "L2_4b"),
)


def _is_loopback(url: str | None) -> bool:
    if not url:
        return False
    host = (urlsplit(url).hostname or "").strip("[]").lower()
    return host in {"localhost", "127.0.0.1", "::1"}


def _tier_of(task: str) -> str:
    prefix = task.split("-", 1)[0].upper()
    return prefix if prefix in {"T1", "T2", "T3", "T4"} else "T0"


def exact_two_sided_sign_p(a_only: int, b_only: int) -> float:
    total = a_only + b_only
    if total == 0:
        return 1.0
    smaller = min(a_only, b_only)
    tail = sum(math.comb(total, k) for k in range(smaller + 1)) / (2**total)
    return round(min(1.0, 2.0 * tail), 4)


def task_cluster_bootstrap_ci(
    task_pass_counts: list[int],
    attempts_per_task: int = 3,
    *,
    resamples: int = 10_000,
    seed: int = 42,
) -> list[float]:
    if not task_pass_counts:
        return [0.0, 0.0]
    rng = random.Random(seed)
    n_tasks = len(task_pass_counts)
    denom = n_tasks * attempts_per_task
    rates: list[float] = []
    for _ in range(resamples):
        total = sum(task_pass_counts[rng.randrange(n_tasks)] for _ in range(n_tasks))
        rates.append((total / denom) * 100.0)
    rates.sort()
    lo = rates[int(0.025 * resamples)]
    hi = rates[int(0.975 * resamples)]
    return [round(lo, 1), round(hi, 1)]


def load_bundle(path: Path = DEFAULT_BUNDLE) -> dict[str, Any]:
    raw = gzip.decompress(path.read_bytes()) if path.name.endswith(".gz") else path.read_bytes()
    return json.loads(raw.decode("utf-8"))


def summarize_group(group_name: str, runs: list[dict[str, Any]]) -> dict[str, Any]:
    ordered_runs = sorted(runs, key=lambda item: int(item["seed"]))
    all_rows: list[dict[str, Any]] = []
    expert_loopback = True
    for run in ordered_runs:
        expert_meta = run["metadata"].get("expert")
        if isinstance(expert_meta, dict) and not _is_loopback(expert_meta.get("base_url")):
            expert_loopback = False
        all_rows.extend(run["rows"])

    tasks = sorted({row["task"] for row in all_rows})
    passes_by_task = {
        task: sum(1 for row in all_rows if row["task"] == task and row["strict_passed"]) for task in tasks
    }
    majority_solved = {task: count >= 2 for task, count in passes_by_task.items()}

    by_tier: dict[str, dict[str, int]] = {}
    for tier in TIERS:
        tier_tasks = [t for t in tasks if _tier_of(t) == tier]
        tier_rows = [r for r in all_rows if _tier_of(r["task"]) == tier]
        by_tier[tier] = {
            "tasks": len(tier_tasks),
            "majority_solved": sum(1 for t in tier_tasks if majority_solved[t]),
            "attempt_passes": sum(1 for r in tier_rows if r["strict_passed"]),
            "attempts": len(tier_rows),
        }

    attempts = len(all_rows)
    strict_passes = sum(1 for r in all_rows if r["strict_passed"])
    raw_passes = sum(1 for r in all_rows if r["passed"])
    strict_patches = [
        r
        for r in all_rows
        if r.get("patch_applied") is True and not r.get("rolled_back") and bool(r.get("strict_passed"))
    ]
    per_seed_strict = [sum(1 for r in run["rows"] if r["strict_passed"]) for run in ordered_runs]

    outbound_bytes = sum(
        int(r.get("cloud_request_bytes") or 0) + (0 if expert_loopback else int(r.get("expert_request_bytes") or 0))
        for r in all_rows
    )
    outbound_requests = sum(
        int(r.get("cloud_requests") or 0) + (0 if expert_loopback else int(r.get("expert_requests") or 0))
        for r in all_rows
    )
    cloud_cost = sum(
        float(r.get("cost_usd") or 0.0) + (0.0 if expert_loopback else float(r.get("expert_cost_usd") or 0.0))
        for r in all_rows
    )
    question_sizes = [int(r["expert_question_bytes"]) for r in all_rows if int(r.get("expert_requests") or 0) > 0]
    total_in = sum(int(r.get("total_input_tokens") or 0) for r in all_rows)
    total_cached = sum(
        int(r.get("cached_input_tokens") or 0) + int(r.get("side_cached_input_tokens") or 0) for r in all_rows
    )
    ratios = [float(r["max_input_ratio"]) for r in all_rows if r.get("max_input_ratio") is not None]

    return {
        "group": group_name,
        "python_source_sha256": ordered_runs[0]["metadata"]["python_source_sha256"],
        "runner_sha256": ordered_runs[0]["metadata"]["runner_sha256"],
        "task_count": len(tasks),
        "attempts": attempts,
        "majority_all": sum(1 for solved in majority_solved.values() if solved),
        "majority_pct": round(sum(1 for solved in majority_solved.values() if solved) / len(tasks) * 100.0, 1),
        "majority_t0": by_tier["T0"]["majority_solved"],
        "majority_t14": sum(by_tier[t]["majority_solved"] for t in ("T1", "T2", "T3", "T4")),
        "by_tier": by_tier,
        "strict_passes": strict_passes,
        "raw_passes": raw_passes,
        "attempt_pct": round(strict_passes / attempts * 100.0, 1),
        "bootstrap_95ci": task_cluster_bootstrap_ci([passes_by_task[t] for t in tasks]),
        "per_seed_strict": per_seed_strict,
        "compactions": sum(int(r.get("compactions") or 0) for r in all_rows),
        "context_overflows": sum(1 for r in all_rows if r.get("provider_error_code") == "context_overflow"),
        "runtime_errors": sum(1 for r in all_rows if r.get("final_stop") == "error"),
        "no_progress_stops": sum(1 for r in all_rows if r.get("final_stop") == "no_progress"),
        "timeouts": sum(1 for r in all_rows if r.get("final_stop") == "timeout"),
        "median_max_input_ratio": round(median(ratios), 4) if ratios else None,
        "max_input_ratio": round(max(ratios), 4) if ratios else None,
        "mean_seconds": round(sum(float(r["seconds"]) for r in all_rows) / attempts, 1),
        "median_seconds": round(median(float(r["seconds"]) for r in all_rows), 1),
        "mean_requests": round(sum(int(r.get("requests") or 0) for r in all_rows) / attempts, 1),
        "mean_main_input_tokens": round(sum(int(r.get("input_tokens") or 0) for r in all_rows) / attempts),
        "mean_input_tokens": round(total_in / attempts),
        "mean_output_tokens": round(sum(int(r.get("output_tokens") or 0) for r in all_rows) / attempts),
        "cache_hit_pct": round(total_cached / total_in * 100.0, 1) if total_in else 0.0,
        "total_outbound_bytes": outbound_bytes,
        "mean_outbound_bytes": round(outbound_bytes / attempts),
        "mean_outbound_requests": round(outbound_requests / attempts, 2),
        "max_expert_question_bytes": max(question_sizes) if question_sizes else 0,
        "mean_expert_question_bytes": round(sum(question_sizes) / len(question_sizes)) if question_sizes else 0,
        "total_cloud_cost_usd": round(cloud_cost, 6),
        "mean_cloud_cost_usd": round(cloud_cost / attempts, 6),
        "amortized_cloud_cost_per_strict_pass_usd": round(cloud_cost / strict_passes, 6) if strict_passes else None,
        "rescue": {
            "triggered": sum(1 for r in all_rows if r.get("rescue_trigger") is not None),
            "patch_ok": sum(1 for r in all_rows if r.get("patch_ok") is True),
            "patch_applied": sum(1 for r in all_rows if r.get("patch_applied") is True),
            "verify_zero": sum(1 for r in all_rows if r.get("verify_exit") == 0),
            "verify_and_strict": sum(1 for r in all_rows if r.get("verify_exit") == 0 and r.get("strict_passed")),
            "patch_and_strict": len(strict_patches),
            "direct_no_handback_strict": sum(1 for r in strict_patches if int(r.get("handback_requests") or 0) == 0),
            "rolled_back": sum(1 for r in all_rows if r.get("rolled_back") is True),
            "rescued_strict": sum(
                1 for r in all_rows if r.get("rescue_trigger") is not None and r.get("strict_passed")
            ),
        },
        "vram": [run["vram"] for run in ordered_runs if run.get("vram")],
    }


def compute_paired_tests(groups: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    indexed: dict[str, dict[tuple[int, str], bool]] = {}
    majority: dict[str, dict[str, bool]] = {}
    for name in MAIN_GROUPS:
        ordered = sorted(groups[name], key=lambda item: int(item["seed"]))
        attempt_map: dict[tuple[int, str], bool] = {}
        task_counts: dict[str, int] = {}
        for idx, run in enumerate(ordered):
            for row in run["rows"]:
                passed = bool(row["strict_passed"])
                attempt_map[(idx, row["task"])] = passed
                task_counts[row["task"]] = task_counts.get(row["task"], 0) + int(passed)
        indexed[name] = attempt_map
        majority[name] = {task: count >= 2 for task, count in task_counts.items()}

    results: list[dict[str, Any]] = []
    for left, right in PAIRED_COMPARISONS:
        left_map, right_map = indexed[left], indexed[right]
        keys = sorted(left_map)
        a_only = sum(1 for k in keys if left_map[k] and not right_map[k])
        b_only = sum(1 for k in keys if right_map[k] and not left_map[k])
        tasks = sorted(majority[left])
        maj_a = sum(1 for t in tasks if majority[left][t] and not majority[right][t])
        maj_b = sum(1 for t in tasks if majority[right][t] and not majority[left][t])
        results.append(
            {
                "pair": f"{left} vs {right}",
                "attempt_a_only": a_only,
                "attempt_b_only": b_only,
                "attempt_exact_p": exact_two_sided_sign_p(a_only, b_only),
                "majority_a_only": maj_a,
                "majority_b_only": maj_b,
                "majority_exact_p": exact_two_sided_sign_p(maj_a, maj_b),
            }
        )
    return results


def compute_no_progress_ablation(groups: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    l1_by_seed = {(int(run["seed"]), row["task"]): row for run in groups["L1_4b"] for row in run["rows"]}
    nonp_runs = sorted(groups["L1_noNP_4b"], key=lambda item: int(item["seed"]))
    nonp_by_seed = {(int(run["seed"]), row["task"]): row for run in nonp_runs for row in run["rows"]}
    tasks = sorted({task for _, task in nonp_by_seed})
    seeds = sorted({seed for seed, _ in nonp_by_seed})
    saved_sec = 0.0
    saved_req = 0
    saved_tok = 0
    triggered = 0
    false_kills = 0
    pairs: list[dict[str, Any]] = []
    for task in tasks:
        for seed in seeds:
            l1 = l1_by_seed[(seed, task)]
            nonp = nonp_by_seed[(seed, task)]
            if l1.get("final_stop") == "no_progress":
                triggered += 1
                saved_sec += float(nonp["seconds"]) - float(l1["seconds"])
                saved_req += int(nonp["requests"]) - int(l1["requests"])
                l1_tok = int(l1.get("total_input_tokens") or 0) + int(l1.get("output_tokens") or 0)
                nonp_tok = int(nonp.get("total_input_tokens") or 0) + int(nonp.get("output_tokens") or 0)
                saved_tok += nonp_tok - l1_tok
                if nonp["strict_passed"]:
                    false_kills += 1
            pairs.append(
                {
                    "task": task,
                    "seed": seed,
                    "l1_stop": l1["final_stop"],
                    "l1_strict": bool(l1["strict_passed"]),
                    "nonp_stop": nonp["final_stop"],
                    "nonp_strict": bool(nonp["strict_passed"]),
                }
            )
    return {
        "tasks_evaluated": tasks,
        "total_pairs": len(pairs),
        "np_triggered_pairs": triggered,
        "saved_seconds_on_triggered": round(saved_sec, 1),
        "saved_requests_on_triggered": saved_req,
        "saved_tokens_on_triggered": saved_tok,
        "false_kills": false_kills,
    }


def summarize_bundle(bundle: dict[str, Any]) -> dict[str, Any]:
    groups = bundle["groups"]
    total_trials = sum(len(run["rows"]) for runs in groups.values() for run in runs)
    summaries = {name: summarize_group(name, groups[name]) for name in MAIN_GROUPS}
    a0 = summaries["A0_deepseek"]
    savings = {}
    for l2_name, l1_name in (("L2_4b", "L1_4b"), ("L2_8b", "L1_8b")):
        l2 = summaries[l2_name]
        l1 = summaries[l1_name]
        net_rescued = l2["strict_passes"] - l1["strict_passes"]
        savings[l2_name] = {
            "cost_reduction_vs_a0_pct": round(
                (1.0 - l2["total_cloud_cost_usd"] / a0["total_cloud_cost_usd"]) * 100.0,
                2,
            ),
            "outbound_byte_reduction_vs_a0_pct": round(
                (1.0 - l2["total_outbound_bytes"] / a0["total_outbound_bytes"]) * 100.0,
                2,
            ),
            "marginal_usd_per_net_rescued_attempt": round(l2["total_cloud_cost_usd"] / net_rescued, 6)
            if net_rescued > 0
            else None,
        }
    return {
        "experiment": bundle["experiment"],
        "public_anchor_tag": bundle["public_anchor_tag"],
        "public_anchor_commit": bundle["public_anchor_commit"],
        "frozen_python_source_sha256": bundle["frozen_python_source_sha256"],
        "frozen_runner_sha256": bundle["frozen_runner_sha256"],
        "total_trials": total_trials,
        "summaries": summaries,
        "paired_tests": compute_paired_tests(groups),
        "savings": savings,
        "no_progress_ablation": compute_no_progress_ablation(groups),
    }


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        f"# 本机小窗口与边云协同 618 次隔离试验复算报告（`{report['public_anchor_tag']}`）",
        "",
        f"- 总试验数：`{report['total_trials']}`（8 主组 × 75 次 + `L1_noNP_4b` 消融 18 次）",
        f"- 冻结源码摘要：`{report['frozen_python_source_sha256'][:16]}…` · 运行器摘要：`{report['frozen_runner_sha256'][:16]}…`",
        "",
        "| 实验组 | 全集多数解题 (25) | T1–T4 多数解题 (12) | 单次严格通过 (75) | 单题均耗 | 非回环外发总字节 (均值/题) | 三轮云端总花费 (每次严格通过均摊) |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for name in MAIN_GROUPS:
        s = report["summaries"][name]
        amort = (
            f"${s['amortized_cloud_cost_per_strict_pass_usd']:.5f}"
            if s["total_cloud_cost_usd"] > 0 and s["amortized_cloud_cost_per_strict_pass_usd"] is not None
            else "$0"
        )
        lines.append(
            f"| `{name}` | {s['majority_all']}/25 ({s['majority_pct']:.1f}%) "
            f"| {s['majority_t14']}/12 ({s['majority_t14'] / 12 * 100:.1f}%) "
            f"| {s['strict_passes']}/75 ({s['attempt_pct']:.1f}%) "
            f"| {s['mean_seconds']:.1f}s "
            f"| {s['total_outbound_bytes']:,} B ({s['mean_outbound_bytes']:,} B) "
            f"| ${s['total_cloud_cost_usd']:.5f} ({amort}) |"
        )
    lines += [
        "",
        "## 配对精确检验（McNemar / 双侧符号检验）",
        "",
        "| 对照组 | 单次独胜 (A : B) | 单次精确 p 值 | 多数表决独胜 (A : B) | 多数表决精确 p 值 |",
        "| :--- | :---: | :---: | :---: | :---: |",
    ]
    for item in report["paired_tests"]:
        lines.append(
            f"| `{item['pair']}` | {item['attempt_a_only']} : {item['attempt_b_only']} "
            f"| {item['attempt_exact_p']:.4f} "
            f"| {item['majority_a_only']} : {item['majority_b_only']} "
            f"| {item['majority_exact_p']:.4f} |"
        )
    ab = report["no_progress_ablation"]
    lines += [
        "",
        f"## `no_progress` 熔断消融（{ab['total_pairs']} 对同种子对照，{ab['np_triggered_pairs']} 次触发早停）",
        "",
        f"- 累计节省墙钟：`{ab['saved_seconds_on_triggered']}s` · 累计节省 Token：`{ab['saved_tokens_on_triggered']:,}` · 误杀数：`{ab['false_kills']}/{ab['np_triggered_pairs']}`",
    ]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="从随仓脱敏 618 次原始实验记录重算全部统计表与假设检验。")
    parser.add_argument("--input", type=Path, default=DEFAULT_BUNDLE)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    report = summarize_bundle(load_bundle(args.input))
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(render_markdown(report), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
