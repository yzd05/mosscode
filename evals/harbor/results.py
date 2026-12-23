"""Small, dependency-free result readers shared by the adapter and comparison CLI."""

import hashlib
import json
import math
import sys
from datetime import datetime
from pathlib import Path
from statistics import median

HARBOR_VERSION = "0.26.0"
SCHEMA = 1
COUNTERS = ("requests", "input_tokens", "output_tokens", "cached_input_tokens", "cache_write_tokens")


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def text_sha256(path):
    """Hash normalized UTF-8 text so CRLF and LF checkouts agree."""
    return hashlib.sha256(Path(path).read_text(encoding="utf-8").encode("utf-8")).hexdigest()


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    temporary.replace(path)


def valid_cost(value):
    return type(value) in (float, int) and 0 <= value <= sys.float_info.max


def valid_count(value):
    return type(value) is int and value >= 0


def validate_prices(prices):
    keys = ("input", "cached_input", "output")
    if (
        not isinstance(prices, dict)
        or not prices.get("source")
        or not prices.get("date")
        or any(not valid_cost(prices.get(k)) for k in keys)
        or ("cache_write" in prices and not valid_cost(prices["cache_write"]))
    ):
        raise ValueError("价格快照需记录来源、日期及每百万 Token 的非负 USD 价格")


def estimate_cost(usage, prices):
    if not prices or not all(valid_count(usage.get(k)) for k in ("input_tokens", "output_tokens")):
        return None
    base = prices.get("input")
    cached_price = prices.get("cached_input")
    write_price = prices.get("cache_write", base)
    output_price = prices.get("output")
    if not all(valid_cost(price) for price in (base, cached_price, write_price, output_price)):
        return None
    cached, written = usage.get("cached_input_tokens"), usage.get("cache_write_tokens")
    if cached is None and cached_price == base:
        cached = 0
    if written is None and write_price == base:
        written = 0
    if not valid_count(cached) or not valid_count(written) or cached + written > usage["input_tokens"]:
        return None
    total = (
        (usage["input_tokens"] - cached - written) * base
        + cached * cached_price
        + written * write_price
        + usage["output_tokens"] * output_price
    ) / 1_000_000
    return total if valid_cost(total) else None


def _responses_agent(config, manifest):
    model = manifest.get("conditions", {}).get("model", {})
    protocol = config.get("model_api_format") or model.get("protocol") or ""
    return protocol.replace("_", "-") == "openai-responses"


def _external_budget(usage, native, prices):
    inputs, outputs = usage.get("input_tokens"), usage.get("output_tokens")
    cached = usage.get("cached_input_tokens")
    if not valid_cost(native) or not valid_count(inputs) or not valid_count(outputs):
        return None
    if cached is not None and (not valid_count(cached) or cached > inputs):
        return None
    read = cached if cached is not None else 0
    write_price = prices.get("cache_write", prices["input"])
    lowest = min(prices["input"], write_price)
    if cached is None:
        lowest = min(lowest, prices["cached_input"])
    floor = (read * prices["cached_input"] + (inputs - read) * lowest + outputs * prices["output"]) / 1_000_000
    if native < floor and not math.isclose(native, floor):
        return None
    surcharge = (inputs - read) * max(0, write_price - prices["input"]) / 1_000_000
    reserved = native + surcharge
    return reserved if valid_cost(reserved) else None


def parse_stream(text, prices=None):
    """Read each request once; the final totals include auxiliary calls and replace, rather than add to, them."""
    events = []
    for line in text.splitlines():
        try:
            value = json.loads(line)
        except ValueError:
            continue
        if isinstance(value, dict):
            events.append(value)
    result = next((e for e in reversed(events) if e.get("type") == "result"), {})
    accounting = result.get("accounting") or {}
    requests = [e.get("usage") for e in events if e.get("type") == "assistant"]
    usage = {key: None for key in COUNTERS}
    totals = result.get("usage") or {}
    if accounting:
        usage.update({key: totals.get(key) for key in COUNTERS})
        for key, missing in (
            ("input_tokens", "missing_input"),
            ("output_tokens", "missing_output"),
            ("cached_input_tokens", "missing_cached"),
            ("cache_write_tokens", "missing_cache_write"),
        ):
            if accounting.get(missing, 1):
                usage[key] = None
    elif result and totals.get("requests") == len(requests):
        usage["requests"] = len(requests)
        for key in COUNTERS[1:]:
            values = [item.get(key) if item else None for item in requests]
            usage[key] = sum(values) if all(v is not None for v in values) else None
    snapshot = estimate_cost(usage, prices)
    native = result.get("total_cost_usd")
    if accounting.get("missing_cost") != 0:
        native = None
    elif usage["requests"] == 0 and native is None:
        native = 0.0
    if not valid_cost(native):
        native = None
    cost = snapshot if prices is not None else native
    source = "price_snapshot" if prices is not None else "model_catalog_estimate"
    return {
        **usage,
        "side_requests": accounting.get("side_requests"),
        "side_input_tokens": accounting.get("side_input_tokens") if not accounting.get("missing_input", 1) else None,
        "stop": result.get("subtype", "missing_result"),
        "cost_usd": cost,
        "snapshot_cost_usd": snapshot,
        "native_cost_usd": native,
        "catalog_cost_subtotal_usd": result.get("total_cost_usd"),
        "cost_source": source if cost is not None else "unknown",
        "reported_model": None,
        "seconds": result["duration_ms"] / 1000 if result.get("duration_ms") is not None else None,
        "diagnostics": {
            "tool_errors": sum(bool(e.get("is_error")) for e in events if e.get("type") == "tool_result"),
            "compactions": result.get("compactions"),
            "collapses": sum(e.get("subtype") == "collapsed" for e in events if e.get("type") == "compact")
            if accounting or any(e.get("subtype") == "collapsed" for e in events)
            else None,
            "repeated_calls": int(result.get("subtype") == "repeated_calls")
            if accounting or result.get("subtype") == "repeated_calls"
            else None,
            "background_commands": None,
            "finish_check_failures": None,
        },
    }


def seconds_between(start, end):
    return (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds() if start and end else None


def normalize_trial(data, path, manifest):
    config = data["config"]["agent"]
    agent = next(a for a in manifest["agents"] if a["config_hash"] == digest(config))
    planned = manifest.get("trial_plan", {}).get(data["trial_name"], {})
    context = data.get("agent_result") or {}
    metadata = context.get("metadata") or {}
    info = metadata.get("mosscode") or {}
    external = "mosscode" not in metadata and "wheel" not in (config.get("kwargs") or {})
    exception = data.get("exception_info") or {}
    rewards = (data.get("verifier_result") or {}).get("rewards")
    valid = data.get("reward_valid", not exception and bool(rewards))
    error = exception.get("exception_type")
    before_execution = not data.get("step_results") and (
        not data.get("agent_execution") or not data["agent_execution"].get("started_at")
    )
    category = None
    if error:
        category = (
            "verifier"
            if "Verifier" in error
            else "service"
            if any(k in error for k in ("Api", "Model", "Authentication", "Connection"))
            else "environment"
            if before_execution or any(k in error for k in ("Environment", "Sandbox", "Build"))
            else "agent"
        )
    not_started = before_execution and all(
        context.get(k) is None for k in ("cost_usd", "n_input_tokens", "n_output_tokens")
    )
    if not_started:
        context = {"cost_usd": 0.0, "n_input_tokens": 0, "n_output_tokens": 0, "n_cache_tokens": 0}
    stop = info.get("stop")
    if not stop and not error and (data.get("agent_execution") or {}).get("finished_at"):
        stop = "completed"
    if error and stop in (None, "missing_result"):
        if "Timeout" in error:
            stop = "timeout"
        elif "Cancel" in error:
            stop = "cancelled"
        elif stop == "missing_result" and "NonZeroAgentExitCode" in error:
            stop = "missing_result"
        else:
            stop = "error"
    reported_cache = context.get("n_cache_tokens")
    unverified_zero = external and not not_started and reported_cache == 0 and _responses_agent(config, manifest)
    usage = {
        "input_tokens": context.get("n_input_tokens"),
        "output_tokens": context.get("n_output_tokens"),
        "cached_input_tokens": None if unverified_zero else reported_cache,
        "requests": info.get("requests"),
        "side_requests": info.get("side_requests"),
        "side_input_tokens": info.get("side_input_tokens"),
        "cache_write_tokens": 0 if not_started else info.get("cache_write_tokens"),
    }
    prices = manifest.get("prices")
    snapshot = estimate_cost(usage, prices)
    native = context.get("cost_usd")
    if not external and not not_started:
        native = info.get("native_cost_usd", native if prices is None else None)
    if not valid_cost(native) or (
        external
        and native == 0
        and not not_started
        and any(usage.get(key) for key in ("input_tokens", "output_tokens"))
    ):
        native = None
    source = "harbor_native_estimate" if external else "model_catalog_estimate"
    cost = native
    budget_cost = native
    if prices is not None:
        source = "price_snapshot"
        cost = budget_cost = snapshot
        if snapshot is None and external and native is not None:
            cost = native
            source = "harbor_native_estimate"
            if (manifest.get("budget") or {}).get("allow_native_cost") is True:
                budget_cost = _external_budget(usage, native, prices)
    passed = bool(valid and rewards and rewards.get("reward") == 1)
    return {
        "id": str(data["id"]),
        "task": planned.get("task", data["task_name"]),
        "native_task_name": data["task_name"],
        "agent": agent["label"],
        "repeat": planned.get("repeat"),
        "task_checksum": data["task_checksum"],
        "reward": rewards,
        "reward_valid": valid,
        "passed": passed,
        "strict_passed": bool(passed and stop == "completed" and not error),
        "finished": bool(data.get("finished_at")) and stop != "cancelled",
        "stop": stop,
        "error": error,
        "error_category": category,
        **usage,
        "cost_usd": cost,
        "cost_source": source if cost is not None else "unknown",
        "snapshot_cost_usd": snapshot,
        "native_cost_usd": native,
        "budget_cost_usd": budget_cost,
        "reported_cached_input_tokens": reported_cache,
        "accounting_source": "not_started" if not_started else "harbor" if external else "mosscode",
        "diagnostics": info.get("diagnostics"),
        "seconds": seconds_between(data.get("started_at"), data.get("finished_at")),
        "artifacts": str(Path(path).resolve()),
    }


def collect(job_dir, manifest):
    rows = []
    for path in sorted(Path(job_dir).glob("*/result.json")):
        data = read_json(path)
        if "task_name" in data:
            rows.append(normalize_trial(data, path, manifest))
    return {"schema_version": SCHEMA, "manifest": manifest, "attempts": rows}


def reprice_attempt(row, manifest, prices):
    if (
        row.get("accounting_source") not in {"mosscode", "not_started"}
        and _responses_agent({}, manifest)
        and row.get("cached_input_tokens") == 0
    ):
        row["cached_input_tokens"] = None
    snapshot = estimate_cost(row, prices)
    row.update(
        snapshot_cost_usd=snapshot,
        cost_usd=snapshot,
        cost_source="price_snapshot" if snapshot is not None else "unknown",
    )


def summary(document, label):
    plan = [p for p in document["manifest"]["plan"] if p["agent"] == label]
    rows = [r for r in document["attempts"] if r["agent"] == label]
    tasks = sorted({p["task"] for p in plan})
    finished = [r for r in rows if r["finished"]]
    successes = sum(r["passed"] for r in finished)
    rates = [sum(r["passed"] for r in finished if r["task"] == t) / sum(p["task"] == t for p in plan) for t in tasks]
    costs = [r["cost_usd"] for r in rows]
    snapshots = [r.get("snapshot_cost_usd") for r in rows]
    native = [r.get("native_cost_usd") for r in rows]
    durations = sorted(r["seconds"] for r in finished if r["seconds"] is not None)
    return {
        "agent": label,
        "errors": {
            kind: sum(r.get("error_category") == kind for r in rows)
            for kind in ("service", "environment", "agent", "verifier")
        },
        "planned": len(plan),
        "finished": len(finished),
        "passed": successes,
        "strict_passed": sum(r.get("strict_passed", False) for r in finished),
        "coverage": len(finished) / len(plan) if plan else 0,
        "pass_rate": sum(rates) / len(rates) if rates else None,
        "cost_usd": sum(costs) if costs and all(map(valid_cost, costs)) else None,
        "cost_sources": sorted({r.get("cost_source", "unverified") for r in rows}),
        "snapshot_cost_usd": sum(snapshots) if snapshots and all(map(valid_cost, snapshots)) else None,
        "native_cost_usd": sum(native) if native and all(map(valid_cost, native)) else None,
        "unknown_cost_attempts": sum(not valid_cost(c) for c in costs),
        "median_seconds": median(durations) if durations and len(durations) == len(finished) else None,
        "p90_seconds": durations[math.ceil(len(durations) * 0.9) - 1]
        if durations and len(durations) == len(finished)
        else None,
        "completed_but_failed": sum(r["stop"] == "completed" and not r["passed"] for r in rows),
        "cost_per_success": sum(costs) / successes if successes and all(map(valid_cost, costs)) else None,
    }


def compatible(left, right):
    for key in ("series", "mode", "conditions", "prices"):
        if left["manifest"].get(key) != right["manifest"].get(key):
            raise ValueError(f"实验条件不相容：{key}")

    def plan(document):
        groups = [
            sorted((p["task"], p["repeat"]) for p in document["manifest"]["plan"] if p["agent"] == agent["label"])
            for agent in document["manifest"]["agents"]
        ]
        if not groups or any(group != groups[0] for group in groups):
            raise ValueError("各 Agent 的任务与重复计划不一致")
        return groups[0]

    if plan(left) != plan(right):
        raise ValueError("实验任务或重复计划不相容")
    checksums = {}
    for row in left["attempts"] + right["attempts"]:
        previous = checksums.setdefault(row["task"], row["task_checksum"])
        if previous != row["task_checksum"]:
            raise ValueError(f"任务内容不相容：{row['task']}")


def _unique_documents(documents):
    counts = {}
    for doc in documents:
        rid = doc["manifest"]["run_id"]
        counts[rid] = counts.get(rid, 0) + 1
    if all(count == 1 for count in counts.values()):
        return documents
    used, seen, out = {rid for rid, count in counts.items() if count == 1}, {}, []
    for doc in documents:
        rid = doc["manifest"]["run_id"]
        if counts[rid] > 1:
            index = seen.get(rid, 0) + 1
            while f"{rid}#{index}" in used:
                index += 1
            seen[rid] = index
            rid = f"{rid}#{index}"
            doc = {**doc, "manifest": {**doc["manifest"], "run_id": rid}}
        used.add(rid)
        out.append(doc)
    return out


def markdown(documents):
    documents = _unique_documents(documents)
    for doc in documents:
        for agent in doc["manifest"]["agents"]:
            for task in {p["task"] for p in doc["manifest"]["plan"]}:
                actual = sum(r["task"] == task and r["agent"] == agent["label"] for r in doc["attempts"])
                planned = sum(p["task"] == task and p["agent"] == agent["label"] for p in doc["manifest"]["plan"])
                if actual > planned:
                    raise ValueError("额外尝试不能并入原计划分数；请分别报告重试开销")
    for document in documents[1:]:
        compatible(documents[0], document)
    lines = [
        "# 评估对照",
        "",
        "费用均为估计，缺失值为 —。仅对双方均可按同一快照重算的成功配对展示费用比。部分覆盖不代表全量成绩。",
        "运行范围："
        + ", ".join(f"{d['manifest']['run_id']}={d['manifest'].get('scope', 'controlled')}" for d in documents),
        "",
        "| 运行 / Agent | 覆盖 | 通过 / 计划 | 端到端单次成功率 | 费用估计 | 费用来源 | 耗时中位数 / P90 | 正常结束但未通过 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]

    def show(value):
        return "—" if value is None else str(round(value, 3))

    summaries, by_key = [], {}
    for doc in documents:
        for agent in doc["manifest"]["agents"]:
            s = {"run_id": doc["manifest"]["run_id"], **summary(doc, agent["label"])}
            summaries.append(s)
            by_key[f"{doc['manifest']['run_id']}/{s['agent']}"] = s
            cost = f"${s['cost_usd']:.5f}" if s["cost_usd"] is not None else "—"
            rate = f"{s['pass_rate']:.1%}" if s["pass_rate"] is not None else "—"
            lines.append(
                f"| {doc['manifest']['run_id']} / {s['agent']} | {s['finished']}/{s['planned']}"
                f" | {s['passed']}/{s['planned']} | {rate} | {cost} | {', '.join(s['cost_sources']) or '—'}"
                f" | {show(s['median_seconds'])} / {show(s['p90_seconds'])} | {s['completed_but_failed']} |"
            )
    if not documents[0]["manifest"]["conditions"]["model"].get("backend_version"):
        lines += ["", "后端实际版本未锁定：滚动模型别名的历史结果可能发生漂移。"]
    lines += [
        "",
        "| 运行 / Agent | 任务 | 通过次数 / 计划次数 | 停止原因 | 原始结果 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for doc in documents:
        for agent in doc["manifest"]["agents"]:
            for task in sorted({p["task"] for p in doc["manifest"]["plan"]}):
                rows = [r for r in doc["attempts"] if r["agent"] == agent["label"] and r["task"] == task]
                n = sum(p["task"] == task and p["agent"] == agent["label"] for p in doc["manifest"]["plan"])
                lines.append(
                    f"| {doc['manifest']['run_id']} / {agent['label']} | {task}"
                    f" | {sum(r['passed'] for r in rows)}/{n} | {', '.join(str(r['stop'] or '—') + (' / ' + r['error_category'] if r.get('error_category') else '') for r in rows) or '未执行'}"
                    f" | {', '.join(r['artifacts'] for r in rows)} |"
                )
    paired = paired_successes(documents)
    if paired:
        lines += ["", "| 双成功尝试对照 | 数量 | 候选/基线费用 | 候选/基线耗时 |", "| --- | --- | --- | --- |"]
        for item in paired:
            lines.append(
                f"| {item['baseline']} → {item['candidate']} | {item['matched']} | {show(item['cost_ratio'])} | {show(item['time_ratio'])} |"
            )
            if item["candidate"] in by_key:
                by_key[item["candidate"]]["paired_successes"] = item
    return "\n".join(lines) + "\n", summaries


def controlled_document(data, source):
    """Import new controlled-task checkpoints; old unlabelled cost reports are historical context only."""
    metadata = data["metadata"]
    labels = [p["name"] for p in metadata["providers"]]
    plan = [
        {"task": task, "agent": label, "repeat": repeat}
        for label in labels
        for task in metadata["tasks"]
        for repeat in range(1, metadata["repeat"] + 1)
    ]
    manifest = {
        "series": "controlled",
        "mode": "evaluation",
        "run_id": Path(source).stem,
        "conditions": {
            "dataset": metadata["tasks"],
            "model": {"providers": metadata["providers"], "backend_version": None},
            "execution": {k: v for k, v in metadata["options"].items() if k not in {"keep", "finish_commands"}},
        },
        "prices": None,
        "plan": plan,
        "agents": [
            {
                "label": label,
                "source": metadata["python_source_sha256"],
                "settings": {
                    **metadata["settings"],
                    "finish_commands": list(metadata["options"].get("finish_commands", ())),
                },
                "system_prompt": metadata["system_prompt"],
            }
            for label in labels
        ],
    }
    attempts = []
    for i, row in enumerate(data["rows"]):
        attempts.append(
            {
                **row,
                "id": f"{manifest['run_id']}-{i}",
                "agent": row["provider"],
                "repeat": row["run"],
                "task_checksum": metadata["tasks"][row["task"]],
                "reward": {"reward": int(row["passed"])},
                "reward_valid": True,
                "finished": row["stop"] != "cancelled",
                "error_category": ("service" if row["stop"] == "error" else "agent") if row.get("error") else None,
                "input_tokens": row.get("total_input_tokens") if not row.get("missing_input", 1) else None,
                "cached_input_tokens": row["cached_input_tokens"] + row.get("side_cached_input_tokens", 0)
                if not row.get("missing_cached", 1)
                else None,
                "output_tokens": row["output_tokens"] if not row.get("missing_output", 1) else None,
                "cache_write_tokens": row.get("cache_write_tokens") if not row.get("missing_cache_write", 1) else None,
                "accounting_source": "mosscode",
                "cost_source": "model_catalog_estimate" if valid_cost(row.get("cost_usd")) else "unknown",
                "native_cost_usd": row.get("cost_usd"),
                "artifacts": str(Path(source).resolve()),
                "diagnostics": {"tool_errors": row["tool_errors"]},
            }
        )
    return {"schema_version": SCHEMA, "manifest": manifest, "attempts": attempts}


def paired_successes(documents):
    documents = _unique_documents(documents)

    def indexed(rows):
        return {
            (r["task"], r.get("repeat")): r
            for r in rows
            if r["passed"] and r["finished"] and r.get("repeat") is not None
        }

    def ratio(pairs, field):
        if not pairs or any(a.get(field) is None or b.get(field) is None for a, b in pairs):
            return None
        denominator = sum(a[field] for a, b in pairs)
        return sum(b[field] for a, b in pairs) / denominator if denominator else None

    def entry(base_doc, base_label, left, doc, label, rows):
        pairs = [
            (left[(r["task"], r.get("repeat"))], r)
            for r in rows
            if r["passed"] and r["finished"] and (r["task"], r.get("repeat")) in left
        ]
        prices = doc["manifest"].get("prices")
        common_snapshot = (
            prices
            and prices == base_doc["manifest"].get("prices")
            and all(
                row.get("cost_source") == "price_snapshot"
                and valid_cost(row.get("snapshot_cost_usd"))
                and row["snapshot_cost_usd"] == row.get("cost_usd")
                for pair in pairs
                for row in pair
            )
        )
        return {
            "baseline": base_doc["manifest"]["run_id"] + "/" + base_label,
            "candidate": doc["manifest"]["run_id"] + "/" + label,
            "matched": len(pairs),
            "cost_ratio": ratio(pairs, "snapshot_cost_usd") if common_snapshot else None,
            "time_ratio": ratio(pairs, "seconds"),
        }

    if len(documents) == 1:
        doc = documents[0]
        groups = [
            (doc, agent["label"], [r for r in doc["attempts"] if r["agent"] == agent["label"]])
            for agent in doc["manifest"]["agents"]
        ]
        if len(groups) < 2:
            return []
        if any(g[1] == "candidate" for g in groups) and any(g[1] != "candidate" for g in groups):
            groups.sort(key=lambda g: g[1] == "candidate")
        base_doc, base_label, baseline = groups[0]
        left = indexed(baseline)
        return [entry(base_doc, base_label, left, d, label, rows) for d, label, rows in groups[1:]]

    if len(documents) < 2:
        return []
    base_doc = documents[0]
    base_groups = [
        (agent["label"], [r for r in base_doc["attempts"] if r["agent"] == agent["label"]])
        for agent in base_doc["manifest"]["agents"]
    ]
    if not base_groups:
        return []
    comparisons = []
    for doc in documents[1:]:
        for agent in doc["manifest"]["agents"]:
            label = agent["label"]
            rows = [r for r in doc["attempts"] if r["agent"] == label]
            match = next((g for g in base_groups if g[0] == label), None)
            if match is None and label != "terminus-2":
                match = next((g for g in base_groups if g[0] != "terminus-2"), None)
            base_label, baseline = match or base_groups[0]
            comparisons.append(entry(base_doc, base_label, indexed(baseline), doc, label, rows))
    return comparisons
