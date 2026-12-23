import copy
import hashlib
import json
import runpy
import sys
from dataclasses import asdict
from enum import StrEnum
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from evals.harbor.results import compatible, estimate_cost, normalize_trial, paired_successes, parse_stream, summary
from scripts.run_harbor_evals import BatchBudget, main, reject_credentials


def manifest():
    from evals.harbor.results import digest

    agent = {"name": "reference"}
    return {
        "series": "test",
        "run_id": "one",
        "conditions": {"model": {"backend_version": None}},
        "prices": None,
        "agents": [{"label": "reference", "config_hash": digest(agent)}],
        "plan": [
            {"task": task, "agent": "reference", "repeat": repeat} for task in ("a", "b") for repeat in range(1, 4)
        ],
    }


@pytest.mark.parametrize("missing, cost", [(0, 0.25), (1, None)])
def test_final_totals_include_auxiliary_calls_once_and_require_complete_cost(missing, cost):
    events = [
        {"type": "assistant", "usage": {"input_tokens": 4, "output_tokens": 2}},
        {
            "type": "result",
            "subtype": "completed",
            "usage": {
                "requests": 2,
                "input_tokens": 9,
                "output_tokens": 5,
                "cached_input_tokens": 3,
                "cache_write_tokens": 0,
            },
            "accounting": {
                "missing_input": 0,
                "missing_output": 0,
                "missing_cached": 0,
                "missing_cache_write": 0,
                "missing_cost": missing,
                "side_requests": 1,
                "side_input_tokens": 5,
            },
            "total_cost_usd": 0.25,
        },
    ]
    got = parse_stream("\n".join(map(json.dumps, events)))
    assert (got["requests"], got["input_tokens"], got["output_tokens"], got["side_requests"]) == (2, 9, 5, 1)
    assert got["cost_usd"] == cost


def test_cache_writes_are_part_of_total_input_and_priced_once():
    from mosscode.catalog import ModelInfo
    from mosscode.usage import parse_usage, request_cost

    usage = parse_usage(
        {"input_tokens": 5, "cache_read_input_tokens": 3, "cache_creation_input_tokens": 2, "output_tokens": 7},
        "anthropic-messages",
    )
    assert usage.input_tokens == 10
    prices = {"input": 2, "cached_input": 1, "output": 4, "cache_write": 3}
    model = ModelInfo("model", "provider", None, None, 2e-6, 4e-6, 1e-6, 3e-6, False)
    counters = asdict(usage)
    assert estimate_cost(counters, prices) == pytest.approx(request_cost(usage, model))
    assert estimate_cost(counters, prices) == 47 / 1_000_000
    for invalid in (None, -1, 8, True):
        assert estimate_cost({**counters, "cache_write_tokens": invalid}, prices) is None
    counters.pop("cache_write_tokens")
    assert estimate_cost(counters, prices) is None
    prices["cache_write"] = prices["input"]
    assert estimate_cost(counters, prices) == 45 / 1_000_000
    prices.pop("cache_write")
    assert estimate_cost(counters, prices) == 45 / 1_000_000
    terra_prices = terra_snapshot()
    assert terra_prices["cache_write_retention"] == "30m"
    assert [terra_prices[key] for key in ("input", "cached_input", "cache_write", "output")] == [1, 0.05, 1.25, 5]
    assert estimate_cost({**counters, "cache_write_tokens": 2}, terra_prices) == pytest.approx(42.65e-6)
    assert estimate_cost({**counters, "cache_write_tokens": None}, terra_prices) is None


def terra_snapshot():
    path = Path(__file__).parents[1] / "evals/harbor/prices.gpt-6.1-terra.json"
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.mark.parametrize("price", [None, True, -1, float("inf"), float("nan"), "1"])
def test_invalid_cache_write_price_is_rejected(tmp_path, price):
    path = tmp_path / "prices.json"
    data = {"source": "s", "date": "2026-11-16", "input": 1, "cached_input": 0, "output": 2, "cache_write": price}
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(SystemExit):
        main(["run", "--series", "s", "--run-id", "r", "--install-only", "--prices", str(path)])


def test_old_stream_cannot_prove_auxiliary_usage_or_accept_a_cost_subtotal():
    got = parse_stream(
        json.dumps(
            {
                "type": "result",
                "subtype": "completed",
                "usage": {"requests": 2, "input_tokens": 100},
                "total_cost_usd": 0.1,
            }
        )
    )
    assert got["input_tokens"] is None and got["cost_usd"] is None and got["side_requests"] is None
    assert got["diagnostics"]["collapses"] is None
    assert parse_stream('{"type":"assistant"}\n{"type":')["stop"] == "missing_result"


def trial():
    return {
        "id": "1",
        "task_name": "a",
        "trial_name": "a-1",
        "task_checksum": "abc",
        "config": {"agent": {"name": "reference"}},
        "agent_result": {"cost_usd": 0.2},
        "agent_execution": {"started_at": "2026-11-14T00:00:00"},
        "started_at": "2026-11-14T00:00:00",
        "finished_at": "2026-11-14T00:00:10",
        "reward_valid": True,
        "verifier_result": {"rewards": {"reward": 0}},
    }


def responses_trial(cost, *, allow_native=False):
    from evals.harbor.results import digest

    raw = trial()
    agent = {"name": "terminus-2", "model_api_format": "openai_responses"}
    raw["config"]["agent"] = agent
    raw["agent_result"] = {"n_input_tokens": 100_000, "n_output_tokens": 1_000, "n_cache_tokens": 0, "cost_usd": cost}
    raw["agent_execution"]["finished_at"] = raw["finished_at"]
    raw["verifier_result"]["rewards"]["reward"] = 1
    plan = manifest()
    plan["conditions"]["model"]["protocol"] = "openai-responses"
    plan["agents"] = [{"label": "terminus-2", "config_hash": digest(agent)}]
    plan["prices"] = terra_snapshot()
    plan["budget"] = {"allow_native_cost": allow_native}
    plan["trial_plan"] = {"a-1": {"task": "a", "repeat": 1}}
    plan["plan"] = [{"task": "a", "agent": "terminus-2", "repeat": 1}]
    return raw, plan


@pytest.mark.parametrize(
    "read, write, native, limit, permitted",
    [(0, 60_000, 0.12000, 0.12, False), (75_000, 0, 0.03375, 0.11, True)],
)
def test_responses_native_budget_separates_unverified_cache_counts_from_snapshot(read, write, native, limit, permitted):
    raw, plan = responses_trial(native)
    row = normalize_trial(raw, Path("result.json"), plan)
    measured = dict(row, cached_input_tokens=read, cache_write_tokens=write)
    assert estimate_cost(measured, plan["prices"]) == pytest.approx(native)
    assert row["reported_cached_input_tokens"] == 0
    assert row["cached_input_tokens"] is row["cache_write_tokens"] is None
    assert row["snapshot_cost_usd"] is row["budget_cost_usd"] is None
    assert row["cost_source"] == "harbor_native_estimate"
    assert row["native_cost_usd"] == row["cost_usd"] == native
    assert not BatchBudget(1, 0.01, [row]).may_start()
    plan["budget"]["allow_native_cost"] = True
    row = normalize_trial(raw, Path("result.json"), plan)
    assert row["budget_cost_usd"] == pytest.approx(native + 0.025)
    assert BatchBudget(limit, 0.01, [row]).may_start() is permitted
    assert not BatchBudget(native + 0.012, 0.01, [row]).may_start()
    plan["prices"].pop("cache_write")
    assert normalize_trial(raw, Path("result.json"), plan)["snapshot_cost_usd"] is None
    plan["prices"] = None
    original = normalize_trial(raw, Path("result.json"), plan)
    assert original["cost_source"] == "harbor_native_estimate"
    assert original["budget_cost_usd"] == native and original["snapshot_cost_usd"] is None


@pytest.mark.parametrize("cost", [None, -1, True, "0.1", 0, float("nan"), float("inf")])
def test_untrusted_native_cost_never_unblocks_a_missing_cache_split(cost):
    raw, plan = responses_trial(cost, allow_native=True)
    row = normalize_trial(raw, Path("result.json"), plan)
    assert row["native_cost_usd"] is row["snapshot_cost_usd"] is row["cost_usd"] is row["budget_cost_usd"] is None
    assert row["cost_source"] == "unknown" and not BatchBudget(10, 0.01, [row]).may_start()
    json.dumps(row, allow_nan=False)


def test_incomplete_or_inconsistent_counts_do_not_qualify_for_native_budget():
    raw, plan = responses_trial(0.001, allow_native=True)
    row = normalize_trial(raw, Path("result.json"), plan)
    assert row["native_cost_usd"] == 0.001
    assert row["budget_cost_usd"] is None and not BatchBudget(1, 0.01, [row]).may_start()
    for counter in ("n_input_tokens", "n_output_tokens", "n_cache_tokens"):
        for value in (-1, True, "100"):
            altered = copy.deepcopy(raw)
            altered["agent_result"].update({counter: value, "cost_usd": 0.12})
            row = normalize_trial(altered, Path("result.json"), plan)
            assert row["snapshot_cost_usd"] is row["budget_cost_usd"] is None


def test_only_complete_mosscode_accounting_can_verify_zero_reads_and_reprice_cache_writes():
    raw, plan = responses_trial(0.105, allow_native=True)
    info = {"requests": 1, "cache_write_tokens": 60_000, "native_cost_usd": 0.105}
    raw["agent_result"]["metadata"] = {"mosscode": info}
    row = normalize_trial(raw, Path("result.json"), plan)
    assert row["cost_source"] == "price_snapshot" and row["cached_input_tokens"] == 0
    assert row["snapshot_cost_usd"] == row["budget_cost_usd"] == row["cost_usd"] == pytest.approx(0.12)
    assert row["native_cost_usd"] == 0.105 and not BatchBudget(0.12, 0.01, [row]).may_start()
    info["cache_write_tokens"] = None
    incomplete = normalize_trial(raw, Path("result.json"), plan)
    assert incomplete["cost_source"] == "unknown"
    assert incomplete["snapshot_cost_usd"] is incomplete["cost_usd"] is incomplete["budget_cost_usd"] is None


def test_native_task_namespace_maps_to_the_frozen_plan():
    raw = trial()
    raw["task_name"] = "terminal-bench/a"
    raw["verifier_result"]["rewards"]["reward"] = 1
    plan = manifest()
    plan["trial_plan"] = {"a-1": {"task": "a", "repeat": 1}}
    got = normalize_trial(raw, Path("result.json"), plan)
    assert got["task"] == "a" and got["native_task_name"] == "terminal-bench/a" and got["repeat"] == 1
    assert summary({"manifest": plan, "attempts": [got]}, "reference")["pass_rate"] == pytest.approx(1 / 6)


def test_successful_judgement_on_timeout_is_not_a_strict_pass():
    raw = trial()
    raw["verifier_result"]["rewards"]["reward"] = 1
    raw["agent_execution"]["finished_at"] = raw["finished_at"]
    complete = normalize_trial(raw, Path("result.json"), manifest())
    raw["exception_info"] = {"exception_type": "AgentTimeoutError"}
    timeout = normalize_trial(raw, Path("result.json"), manifest())
    assert complete["strict_passed"] and timeout["passed"] and not timeout["strict_passed"]
    got = summary({"manifest": manifest(), "attempts": [complete, timeout]}, "reference")
    assert (got["passed"], got["strict_passed"]) == (2, 1)


def test_judgement_and_stop_are_separate_and_service_errors_keep_their_cost():
    raw = trial()
    raw["agent_result"]["metadata"] = {"mosscode": {"stop": "completed"}}
    got = normalize_trial(raw, Path("result.json"), manifest())
    assert not got["passed"] and got["stop"] == "completed" and got["cost_usd"] == 0.2
    raw["exception_info"] = {"exception_type": "ApiRateLimitError"}
    raw["reward_valid"] = False
    raw["verifier_result"]["rewards"]["reward"] = 1
    got = normalize_trial(raw, Path("result.json"), manifest())
    assert not got["passed"] and got["error_category"] == "service" and got["cost_usd"] == 0.2
    setup_failed = trial()
    setup_failed["agent_result"] = None
    setup_failed["agent_execution"] = None
    setup_failed["reward_valid"] = False
    setup_failed["exception_info"] = {"exception_type": "NonZeroAgentExitCodeError"}
    got = normalize_trial(setup_failed, Path("result.json"), manifest())
    assert got["error_category"] == "environment" and got["cost_usd"] == 0.0


@pytest.mark.parametrize("change", ["dataset", "model", "environment"])
def test_incompatible_experiments_are_rejected(change):
    left = {"manifest": manifest(), "attempts": []}
    right = copy.deepcopy(left)
    right["manifest"]["conditions"][change] = "different"
    with pytest.raises(ValueError, match="不相容"):
        compatible(left, right)


def test_repeats_are_task_weighted_and_missing_attempts_stay_visible():
    rows = [
        {
            "id": str(i),
            "task": "a" if i < 3 else "b",
            "agent": "reference",
            "finished": True,
            "passed": i < 3,
            "cost_usd": 0.1,
            "seconds": 10,
            "stop": "completed",
        }
        for i in range(4)
    ]
    got = summary({"manifest": manifest(), "attempts": rows}, "reference")
    assert got["pass_rate"] == 0.5 and got["coverage"] == pytest.approx(4 / 6)
    assert got["cost_usd"] == pytest.approx(0.4) and got["completed_but_failed"] == 1


def test_budget_reserves_inflight_estimates_and_stops_on_unknown_spend():
    guard = BatchBudget(1, 0.4, [{"id": "done", "cost_usd": 0.3}])
    assert guard.may_start()
    guard.active.add("running")
    assert not guard.may_start()
    assert not BatchBudget(1, 0.1, [{"id": "unknown", "cost_usd": None}]).may_start()


def test_credentials_are_not_accepted_in_archived_job_configuration(tmp_path):
    with pytest.raises(ValueError, match="凭据"):
        reject_credentials({"agents": [{"kwargs": {"api_key": "not-a-real-key"}}]})
    with pytest.raises(ValueError, match="占位符"):
        reject_credentials({"env": {"DEEPSEEK_API_KEY": "not-a-real-key"}})
    reject_credentials({"env": {"DEEPSEEK_API_KEY": "${DEEPSEEK_API_KEY}"}})
    with pytest.raises(ValueError, match="端点"):
        reject_credentials({"base_url": "https://api.example.com?api_key=not-a-real-key"})
    from scripts.run_harbor_evals import redact_logs

    log = tmp_path / "stderr.log"
    log.write_text("server echoed offline-test-secret", encoding="utf-8")
    redact_logs(tmp_path, ["offline-test-secret"])
    assert log.read_text(encoding="utf-8") == "server echoed [REDACTED]"


def test_default_entry_only_prints_the_complete_plan(capsys):
    main(["run", "--series", "offline", "--run-id", "preview", "--budget-usd", "1", "--estimate-usd", ".01"])
    assert json.loads(capsys.readouterr().out)["planned_attempts"] == 6


def test_install_preflight_has_no_model_budget(capsys):
    main(["run", "--series", "offline", "--run-id", "install", "--install-only"])
    plan = json.loads(capsys.readouterr().out)
    assert plan["mode"] == "install-only" and plan["estimated_usd"] == 0 and plan["budget_usd"] is None


@pytest.fixture
def installed_agent(monkeypatch):
    class Format(StrEnum):
        OPENAI_CHAT_COMPLETIONS = "openai_chat_completions"
        OPENAI_RESPONSES = "openai_responses"

    class Base:
        def __init__(self, logs_dir, *, model_api_format):
            self.logs_dir = logs_dir
            self.environment_logs_dir = "/logs"
            self.mcp_servers = self.skills_dir = None
            self._parsed_model_name = "model"
            self.model_connection = SimpleNamespace(
                model_api_format=Format(model_api_format),
                provider="deepseek",
                api_key_destination_name=None,
                resolved_base_url="https://example.invalid",
                api_key="offline-test-key",
            )
            self.exec_as_root = AsyncMock()
            self.exec_as_agent = AsyncMock()
            self.ensure_system_dependencies = AsyncMock()

    modules = {
        "agents.agent_auth_resolution": SimpleNamespace(
            ModelConnectionSpec=SimpleNamespace, ProviderAccess=SimpleNamespace
        ),
        "agents.capabilities": SimpleNamespace(AgentCapabilities=SimpleNamespace),
        "agents.installed.base": SimpleNamespace(
            BaseInstalledAgent=Base,
            ApiError=RuntimeError,
            NetworkConnectionError=OSError,
            NonZeroAgentExitCodeError=RuntimeError,
        ),
        "models.model_api_format": SimpleNamespace(ModelApiFormat=Format),
    }
    for name, module in modules.items():
        monkeypatch.setitem(sys.modules, f"harbor.{name}", module)
    path = Path(__file__).parents[1] / "evals/harbor/mosscode_agent.py"
    return runpy.run_path(str(path))["MossCodeAgent"]


@pytest.mark.parametrize(
    "api_format, protocol, destination, static",
    [
        ("openai-responses", "openai-responses", "OPENAI_API_KEY", True),
        ("openai_responses", "openai-responses", "OPENAI_API_KEY", True),
        ("openai_chat_completions", "openai-chat-completions", "DEEPSEEK_API_KEY", False),
    ],
)
async def test_installed_agent_protocol_credentials_and_bootstrap(
    installed_agent, tmp_path, api_format, protocol, destination, static
):
    wheel = tmp_path / "agent.whl"
    wheel.write_bytes(b"wheel")
    record = {"wheel_sha256": hashlib.sha256(wheel.read_bytes()).hexdigest(), "revision": "test"}
    wheel.with_suffix(".json").write_text(json.dumps(record), encoding="utf-8")
    uv, ca = tmp_path / "uv", tmp_path / "ca.pem"
    uv.write_bytes(b"uv")
    ca.write_bytes(b"ca")
    item = installed_agent(
        tmp_path / "logs",
        wheel=wheel,
        model_api_format=api_format,
        uv_binary=uv if static else None,
        ca_bundle=str(ca) if static else None,
    )
    assert api_format.replace("-", "_") in item.MODEL_CONNECTION.supported_api_formats
    assert destination in item.MODEL_CONNECTION.agent_provider_access.api_key_candidate_names
    uploads = {}

    async def upload(source, target):
        uploads[target] = source.read_bytes()

    async def download(source, target):
        if source.endswith("moss.jsonl"):
            target.write_text('{"type":"result","subtype":"completed"}', encoding="utf-8")

    environment = SimpleNamespace(upload_file=upload, download_file=download)
    await item.install(environment)
    await item.configure(environment)
    config = uploads["/installed-agent/mosscode/config.json"]
    provider = json.loads(config)["providers"][0]
    assert provider["protocol"] == protocol and provider["api_key_env"] == destination
    assert item.model_connection.api_key.encode() not in config
    await item.run("Fix it", environment, SimpleNamespace(metadata=None))
    commands = [call.args[1] for call in item.exec_as_root.await_args_list]
    env = item.exec_as_agent.await_args.kwargs["env"]
    assert env[destination] == item.model_connection.api_key
    if static:
        item.ensure_system_dependencies.assert_not_awaited()
        assert not any("curl" in cmd or "astral.sh" in cmd for cmd in commands)
        assert "chmod +x /installed-agent/mosscode/bin/uv" in commands
        assert uploads["/installed-agent/mosscode/bin/uv"] == b"uv"
        assert "mkdir -p /etc/ssl/certs" in commands
        assert env["SSL_CERT_FILE"] == env["REQUESTS_CA_BUNDLE"] == "/etc/ssl/certs/ca-certificates.crt"
        assert uploads[env["SSL_CERT_FILE"]] == b"ca"
    else:
        item.ensure_system_dependencies.assert_awaited_once_with(environment, ("curl", "ca_certificates"))
        assert any("curl" in cmd and "astral.sh" in cmd for cmd in commands)
        assert "SSL_CERT_FILE" not in env and "REQUESTS_CA_BUNDLE" not in env
    item.model_connection.api_key_destination_name = "RESOLVED_API_KEY"
    assert item._api_key_env_name() == "RESOLVED_API_KEY"


def test_frozen_baseline_matches_the_checked_in_evaluation_inputs():
    from evals.harbor.results import digest, text_sha256

    root = Path(__file__).parents[1]
    lock = json.loads((root / "evals/harbor/baseline.lock.json").read_text(encoding="utf-8"))
    dataset_path = root / "evals/harbor/dataset.lock.json"
    dataset = json.loads(dataset_path.read_text(encoding="utf-8"))
    assert lock["tasks"] == dataset["subsets"]["dev"]
    assert lock["artifacts"] == {
        "dataset_lock_sha256": text_sha256(dataset_path),
        "job_config_sha256": text_sha256(root / "evals/harbor/job.yaml"),
        "runner": digest((root / "scripts/run_harbor_evals.py").read_text(encoding="utf-8")),
        "mosscode_adapter": digest((root / "evals/harbor/mosscode_agent.py").read_text(encoding="utf-8")),
        "terminus_setup_adapter": digest((root / "evals/harbor/terminus_agent.py").read_text(encoding="utf-8")),
    }


def test_text_sha256_matches_across_line_endings(tmp_path):
    from evals.harbor.results import text_sha256

    lf = tmp_path / "lf.yaml"
    crlf = tmp_path / "crlf.yaml"
    lf.write_bytes(b"a: 1\nb: 2\n")
    crlf.write_bytes(b"a: 1\r\nb: 2\r\n")
    assert text_sha256(lf) == text_sha256(crlf)


def test_paired_costs_use_only_joint_successes_and_require_common_prices():
    left = {
        "manifest": manifest(),
        "attempts": [
            {
                "task": "a",
                "agent": "reference",
                "repeat": 1,
                "passed": True,
                "finished": True,
                "seconds": 10,
                "cost_usd": 0.2,
            }
        ],
    }
    right = copy.deepcopy(left)
    right["manifest"]["run_id"] = "two"
    right["attempts"][0].update(seconds=5, cost_usd=0.1)
    (pair,) = paired_successes([left, right])
    assert pair["matched"] == 1 and pair["time_ratio"] == 0.5 and pair["cost_ratio"] is None
    left["manifest"]["prices"] = right["manifest"]["prices"] = {"source": "snapshot"}
    assert paired_successes([left, right])[0]["cost_ratio"] is None
    for doc in (left, right):
        item = doc["attempts"][0]
        item.update(cost_source="price_snapshot", snapshot_cost_usd=item["cost_usd"])
    assert paired_successes([left, right])[0]["cost_ratio"] == 0.5
    combined = {
        "manifest": {
            **manifest(),
            "prices": {"source": "snapshot"},
            "agents": [{"label": "candidate", "config_hash": "1"}, {"label": "terminus-2", "config_hash": "2"}],
            "plan": [{"task": "a", "agent": label, "repeat": 1} for label in ("candidate", "terminus-2")],
        },
        "attempts": [
            {
                "task": "a",
                "agent": "candidate",
                "repeat": 1,
                "passed": True,
                "finished": True,
                "seconds": 6,
                "cost_usd": 0.1,
                "stop": "completed",
                "artifacts": "result.json",
            },
            {
                "task": "a",
                "agent": "terminus-2",
                "repeat": 1,
                "passed": True,
                "finished": True,
                "seconds": 10,
                "cost_usd": 0.2,
                "stop": "completed",
                "artifacts": "result.json",
            },
        ],
    }
    from evals.harbor.results import markdown

    for item in combined["attempts"]:
        item.update(cost_source="price_snapshot", snapshot_cost_usd=item["cost_usd"])
    text, summaries = markdown([combined])
    assert "| one/terminus-2 → one/candidate | 1 | 0.5 | 0.6 |" in text
    assert summaries[0]["paired_successes"]["time_ratio"] == pytest.approx(0.6)
    combined["attempts"][1]["cost_source"] = "harbor_native_estimate"
    text, summaries = markdown([combined])
    assert "| one/terminus-2 → one/candidate | 1 | — | 0.6 |" in text
    assert "harbor_native_estimate" in text and summaries[0]["paired_successes"]["cost_ratio"] is None


@pytest.mark.parametrize("legacy", [False, True])
def test_comparison_never_restores_a_placeholder_zero_to_a_snapshot_cost(tmp_path, legacy):
    from scripts import compare_evals

    raw, plan = responses_trial(0.03375)
    row = normalize_trial(raw, Path("result.json"), plan)
    if legacy:
        row.update(cached_input_tokens=0, cost_usd=0.105, cost_source="price_snapshot")
        row.pop("accounting_source")
        row.pop("snapshot_cost_usd")
    plan["prices"].pop("cache_write")
    source = tmp_path / "normalized.json"
    source.write_text(json.dumps({"manifest": plan, "attempts": [row]}), encoding="utf-8")
    output = tmp_path / "report.json"
    prices = tmp_path / "prices.json"
    prices.write_text(json.dumps(plan["prices"]), encoding="utf-8")
    compare_evals.main([str(source), "--output", str(output)])
    (summary_row,) = json.loads(output.read_text(encoding="utf-8"))["summary"]
    assert summary_row["cost_usd"] == (None if legacy else 0.03375)
    assert summary_row["snapshot_cost_usd"] is None
    compare_evals.main([str(source), "--output", str(output), "--prices", str(prices)])
    (repriced,) = json.loads(output.read_text(encoding="utf-8"))["summary"]
    assert repriced["cost_usd"] is repriced["snapshot_cost_usd"] is None
    assert repriced["cost_sources"] == ["unknown"]
    prices.write_text(json.dumps({**plan["prices"], "cache_write": True}), encoding="utf-8")
    with pytest.raises(SystemExit):
        compare_evals.main([str(source), "--output", str(output), "--prices", str(prices)])


def test_zero_request_result_reports_zero_cost_when_accounting_is_complete():
    got = parse_stream(
        json.dumps(
            {
                "type": "result",
                "subtype": "error",
                "usage": {
                    "requests": 0,
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "cached_input_tokens": 0,
                    "cache_write_tokens": 0,
                },
                "accounting": {
                    "missing_input": 0,
                    "missing_output": 0,
                    "missing_cached": 0,
                    "missing_cache_write": 0,
                    "missing_cost": 0,
                },
                "total_cost_usd": None,
            }
        )
    )
    assert got["requests"] == 0 and got["cost_usd"] == 0.0


def test_mosscode_timeout_and_cancellation_override_missing_result_and_empty_context_has_zero_spend():
    timed_out = trial()
    timed_out["reward_valid"] = False
    timed_out["exception_info"] = {"exception_type": "AgentTimeoutError"}
    timed_out["agent_result"] = {"cost_usd": None, "metadata": {"mosscode": {"stop": "missing_result"}}}
    got_timeout = normalize_trial(timed_out, Path("result.json"), manifest())
    assert got_timeout["stop"] == "timeout" and got_timeout["finished"] is True

    cancelled = copy.deepcopy(timed_out)
    cancelled["exception_info"] = {"exception_type": "CancelledError"}
    got_cancel = normalize_trial(cancelled, Path("result.json"), manifest())
    assert got_cancel["stop"] == "cancelled" and got_cancel["finished"] is False

    nonzero = copy.deepcopy(timed_out)
    nonzero["exception_info"] = {"exception_type": "NonZeroAgentExitCodeError"}
    assert normalize_trial(nonzero, Path("result.json"), manifest())["stop"] == "missing_result"

    setup_failed = trial()
    setup_failed["agent_execution"] = None
    setup_failed["reward_valid"] = False
    setup_failed["exception_info"] = {"exception_type": "EnvironmentStartError"}
    setup_failed["agent_result"] = {
        "n_input_tokens": None,
        "n_output_tokens": None,
        "n_cache_tokens": None,
        "cost_usd": None,
        "metadata": None,
    }
    got_setup = normalize_trial(setup_failed, Path("result.json"), manifest())
    assert got_setup["error_category"] == "environment" and got_setup["cost_usd"] == 0.0


def test_pane_redaction_and_credential_name_validation(tmp_path):
    from scripts.run_harbor_evals import redact_logs

    with pytest.raises(ValueError, match="model_api_key_name"):
        reject_credentials({"agents": [{"model_api_key_name": "sk-live-not-an-env-name"}]})
    reject_credentials({"agents": [{"model_api_key_name": "DEEPSEEK_API_KEY"}]})

    pane = tmp_path / "terminus_2.pane"
    pane.write_text("export DEEPSEEK_API_KEY=offline-pane-secret\n", encoding="utf-8")
    redact_logs(tmp_path, ["offline-pane-secret"])
    assert pane.read_text(encoding="utf-8") == "export DEEPSEEK_API_KEY=[REDACTED]\n"


def test_controlled_finish_command_ablation_and_duplicate_run_ids_compare_cleanly(tmp_path):
    from evals.harbor.results import controlled_document, markdown
    from scripts import compare_evals

    def make_checkpoint(finish_commands, seconds):
        return {
            "metadata": {
                "providers": [{"name": "fake", "model": "fake-model"}],
                "tasks": {"bugfix-a": "hash-a"},
                "repeat": 1,
                "settings": {"max_iterations": 20},
                "system_prompt": "prompt-hash",
                "options": {
                    "permission_mode": "bypassPermissions",
                    "timeout": 900.0,
                    "finish_commands": finish_commands,
                },
                "python_source_sha256": "src-hash",
            },
            "rows": [
                {
                    "task": "bugfix-a",
                    "provider": "fake",
                    "run": 1,
                    "passed": True,
                    "stop": "completed",
                    "error": None,
                    "seconds": seconds,
                    "cost_usd": 0.01,
                    "total_input_tokens": 100,
                    "cached_input_tokens": 50,
                    "side_cached_input_tokens": 0,
                    "output_tokens": 20,
                    "missing_input": 0,
                    "missing_cached": 0,
                    "missing_output": 0,
                    "tool_errors": 0,
                }
            ],
        }

    dir_a = tmp_path / "a"
    dir_b = tmp_path / "b"
    dir_a.mkdir()
    dir_b.mkdir()
    file_a = dir_a / "local.json"
    file_b = dir_b / "local.json"
    file_a.write_text(json.dumps(make_checkpoint([], 10.0)), encoding="utf-8")
    file_b.write_text(json.dumps(make_checkpoint(["pytest -q"], 5.0)), encoding="utf-8")

    doc_a = controlled_document(json.loads(file_a.read_text(encoding="utf-8")), file_a)
    doc_b = controlled_document(json.loads(file_b.read_text(encoding="utf-8")), file_b)
    assert "finish_commands" not in doc_a["manifest"]["conditions"]["execution"]
    assert doc_b["manifest"]["agents"][0]["settings"]["finish_commands"] == ["pytest -q"]

    text, summaries = markdown([doc_a, doc_b])
    assert "local#1 / fake" in text and "local#2 / fake" in text
    assert "| local#1/fake → local#2/fake | 1 | — | 0.5 |" in text
    assert len(summaries) == 2

    out_json = tmp_path / "report.json"
    compare_evals.main([str(file_a), str(file_b), "--output", str(out_json)])
    assert out_json.is_file() and (tmp_path / "report.md").is_file()
    assert json.loads(out_json.read_text(encoding="utf-8"))["summary"][1]["run_id"] == "local#2"
    assert "# 评估对照" in (tmp_path / "report.md").read_text(encoding="utf-8")


def test_paired_successes_matches_mosscode_baseline_instead_of_terminus_across_runs():
    baseline_doc = {
        "manifest": {
            **manifest(),
            "run_id": "baseline-01",
            "prices": {"source": "snapshot"},
            "agents": [{"label": "candidate", "config_hash": "1"}, {"label": "terminus-2", "config_hash": "2"}],
            "plan": [{"task": "a", "agent": label, "repeat": 1} for label in ("candidate", "terminus-2")],
        },
        "attempts": [
            {
                "task": "a",
                "agent": "candidate",
                "repeat": 1,
                "passed": True,
                "finished": True,
                "seconds": 20,
                "cost_usd": 0.2,
            },
            {
                "task": "a",
                "agent": "terminus-2",
                "repeat": 1,
                "passed": True,
                "finished": True,
                "seconds": 40,
                "cost_usd": 0.4,
            },
        ],
    }
    candidate_doc = {
        "manifest": {
            **manifest(),
            "run_id": "candidate-02",
            "prices": {"source": "snapshot"},
            "agents": [{"label": "candidate", "config_hash": "3"}],
            "plan": [{"task": "a", "agent": "candidate", "repeat": 1}],
        },
        "attempts": [
            {
                "task": "a",
                "agent": "candidate",
                "repeat": 1,
                "passed": True,
                "finished": True,
                "seconds": 10,
                "cost_usd": 0.1,
            }
        ],
    }
    for doc in (baseline_doc, candidate_doc):
        for item in doc["attempts"]:
            item.update(cost_source="price_snapshot", snapshot_cost_usd=item["cost_usd"])
    (pair,) = paired_successes([baseline_doc, candidate_doc])
    assert pair["baseline"] == "baseline-01/candidate"
    assert pair["candidate"] == "candidate-02/candidate"
    assert pair["cost_ratio"] == pytest.approx(0.5) and pair["time_ratio"] == pytest.approx(0.5)


def test_mode_mismatch_and_cli_validation_guards(tmp_path):
    left = {"manifest": {**manifest(), "mode": "install-only"}, "attempts": []}
    right = {"manifest": {**manifest(), "mode": "evaluation"}, "attempts": []}
    with pytest.raises(ValueError, match="mode"):
        compatible(left, right)

    bad_prices = tmp_path / "prices.json"
    bad_prices.write_text(
        json.dumps({"source": "s", "date": "2026-11-16", "input": True, "cached_input": 0, "output": 0}),
        encoding="utf-8",
    )
    with pytest.raises(SystemExit):
        main(["run", "--series", "s", "--run-id", "r", "--install-only", "--wheel", "missing-equals"])
    with pytest.raises(SystemExit):
        main(["run", "--series", "s", "--run-id", "r", "--install-only", "--agent", "nonexistent"])
    with pytest.raises(SystemExit):
        main(["run", "--series", "s", "--run-id", "r", "--install-only", "--prices", str(bad_prices)])

    root = Path(__file__).parents[1]
    lock_path = root / "evals/harbor/baseline.lock.json"
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    wheel = tmp_path / "mosscode-0.2.0-py3-none-any.whl"
    wheel.write_bytes(b"placeholder")
    wheel.with_suffix(".json").write_text(
        json.dumps(
            {
                "revision": lock["agents"][0]["revision"],
                "wheel_sha256": lock["agents"][0]["wheel_sha256"],
            }
        ),
        encoding="utf-8",
    )
    base_cmd = [
        "run",
        "--series",
        "s",
        "--run-id",
        "r",
        "--scope",
        "dev",
        "--wheel",
        f"candidate={wheel}",
        "--backend-version",
        lock["model"]["backend_version"],
        "--baseline-lock",
        str(lock_path),
        "--install-only",
    ]
    main([*base_cmd, "--prices", str(root / lock["pricing"]["snapshot"])])
    with pytest.raises(SystemExit):
        main([*base_cmd, "--timeout", "60"])
    other_prices = tmp_path / "other-prices.json"
    other_prices.write_text(
        json.dumps({"source": "other", "date": "2026-11-16", "input": 1.0, "cached_input": 0.5, "output": 2.0}),
        encoding="utf-8",
    )
    with pytest.raises(SystemExit):
        main([*base_cmd, "--prices", str(other_prices)])


def test_leading_slash_instructions_escape_cleanly_for_headless_mode():
    from mosscode.cli import _headless_input

    for raw in ("/review server.py fails on startup", "/unknown_cmd fix bug", "// C++ header\nint main() {}", "/"):
        escaped = "/" + raw.lstrip() if raw.lstrip().startswith("/") else raw
        prompt, command, skill = _headless_input(escaped)
        assert prompt == raw.lstrip() and command is None and skill is None
