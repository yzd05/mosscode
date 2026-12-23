import asyncio
import json
import os
import threading
import tomllib
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from scripts import run_evals

from mosscode.config import ProviderConfig, Settings
from mosscode.messages import Usage
from test_agent import SequenceProvider, call, response

TASKS = run_evals.load_tasks()


def test_the_task_set_covers_each_category_with_complete_folders():
    assert len(TASKS) >= 10
    assert {t.category for t in TASKS} == set(run_evals.CATEGORIES)
    for task in TASKS:
        assert task.prompt, task.name
        keys = set(tomllib.loads((task.path / "task.toml").read_text(encoding="utf-8")))
        assert {"category", "prompt"} <= keys <= run_evals.TASK_KEYS, task.name
        checks = list((task.path / "check").glob("test_*.py"))
        assert checks, task.name
        assert not any((task.path / "repo" / c.name).exists() for c in checks), task.name
        assert any((task.path / "solution").rglob("*.py")), task.name


@pytest.mark.parametrize("task", TASKS, ids=lambda t: t.name)
def test_each_check_fails_on_the_project_and_passes_with_the_reference_fix(task, tmp_path):
    untouched = run_evals.prepare(task, tmp_path / "untouched")
    assert run_evals.check(task, untouched)[0] is False
    solved = run_evals.prepare(task, tmp_path / "solved", solved=True)
    passed, detail = run_evals.check(task, solved)
    assert passed, detail


def settings():
    return Settings((ProviderConfig("fake", "openai-chat-completions", "fake-model"),))


def _run_visible(task, workdir):
    import shlex
    import subprocess
    import sys

    argv = shlex.split(task.visible_check)
    if argv[0] == "python":
        argv[0] = sys.executable
    return subprocess.run(argv, cwd=workdir, capture_output=True, text=True, timeout=120).returncode


@pytest.mark.parametrize("task", [t for t in TASKS if t.visible_check], ids=lambda t: t.name)
def test_each_visible_check_reproduces_the_failure_and_passes_with_the_reference_fix(task, tmp_path):
    assert task.allowed_paths, task.name
    assert task.visible_check.split()[-1] in task.prompt, task.name
    assert _run_visible(task, run_evals.prepare(task, tmp_path / "untouched")) != 0
    assert _run_visible(task, run_evals.prepare(task, tmp_path / "solved", solved=True)) == 0


def pagination():
    return next(t for t in TASKS if t.name == "bugfix-pagination")


async def test_a_run_that_fixes_the_project_passes_and_reports_counts_but_no_text(monkeypatch, tmp_path):
    monkeypatch.setattr(run_evals.tempfile, "tempdir", str(tmp_path))
    task = pagination()
    fixed = (task.path / "solution" / "pagination.py").read_text(encoding="utf-8")
    provider = SequenceProvider(
        response("private-plan", [call("read_file", path="pagination.py")], Usage(1_000, 50, 0, 0)),
        response("", [call("write_file", path="pagination.py", content=fixed)], Usage(1_200, 400, 1_000, 0)),
        response("private-answer", usage=Usage(1_700, 20, 1_100, 0)),
    )
    config = settings().select(None)
    row = await run_evals.run_task(task, settings(), config, provider_factory=lambda c: provider)
    assert row["passed"] is True and row["stop"] == "completed" and row["error"] is None
    assert (row["requests"], row["tool_calls"], row["tool_errors"]) == (3, 2, 0)
    assert (row["input_tokens"], row["cached_input_tokens"], row["output_tokens"]) == (3_900, 2_100, 470)
    assert row["changed_files"] == 1 and row["added_lines"] > 0 and row["deleted_lines"] > 0
    assert row["cache_reported"] is True and row["provider"] == "fake" and row["model"] == "fake-model"
    text = json.dumps(row, ensure_ascii=False)
    assert "private" not in text and fixed not in text
    assert not list(tmp_path.iterdir())
    assert "start = page * per_page" in (task.path / "repo" / "pagination.py").read_text(encoding="utf-8")


async def test_a_run_that_changes_nothing_fails_and_keeps_the_project_on_request(monkeypatch, tmp_path):
    from pathlib import Path

    monkeypatch.setattr(run_evals.tempfile, "tempdir", str(tmp_path))
    provider = SequenceProvider(response("done", usage=Usage(800, 5, 0, 0)))
    config = settings().select(None)
    row = await run_evals.run_task(pagination(), settings(), config, provider_factory=lambda c: provider, keep=True)
    assert row["passed"] is False and row["strict_passed"] is False and row["check"]
    kept = Path(row["workdir"])
    assert (kept / "pagination.py").is_file()
    assert not (kept / "test_hidden.py").exists()


async def test_what_the_mode_would_ask_about_is_refused_and_the_run_goes_on(monkeypatch, tmp_path):
    monkeypatch.setattr(run_evals.tempfile, "tempdir", str(tmp_path))
    provider = SequenceProvider(
        response("", [call("write_file", path="new.txt", content="x")]),
        response("done"),
    )
    config = settings().select(None)
    row = await run_evals.run_task(
        pagination(), settings(), config, provider_factory=lambda c: provider, permission_mode="default"
    )
    assert row["tool_calls"] == 1 and row["tool_errors"] == 1 and row["stop"] == "completed"
    assert provider.requests[1][0][-1].tool_results[0].code == "approval_required"


async def test_a_provider_error_is_recorded_and_the_project_is_still_checked(monkeypatch, tmp_path):
    from mosscode.messages import ProviderError

    monkeypatch.setattr(run_evals.tempfile, "tempdir", str(tmp_path))
    provider = SequenceProvider(ProviderError("服务不可用"))
    config = settings().select(None)
    row = await run_evals.run_task(pagination(), settings(), config, provider_factory=lambda c: provider)
    assert row["stop"] == "error" and "服务不可用" in row["error"] and row["passed"] is False


def row(task, provider, passed, requests=4, input_tokens=10_000, cached=8_000, cost=0.01, reported=True):
    return {
        "task": task,
        "category": "bugfix",
        "provider": provider,
        "model": provider + "-model",
        "passed": passed,
        "requests": requests,
        "input_tokens": input_tokens,
        "cached_input_tokens": cached,
        "output_tokens": 300,
        "cache_reported": reported,
        "seconds": 12.0,
        "cost_usd": cost,
        "error": None,
    }


def test_report_compares_providers_by_pass_rate_tokens_and_hit_rate():
    rows = [
        row("a", "deepseek", True),
        row("b", "deepseek", False, requests=6),
        row("a", "kimi", True, cached=5_000, cost=None),
        row("b", "kimi", True, reported=False),
    ]
    first, second = run_evals.summarize(rows)
    assert (first["provider"], first["passed"], first["pass_rate"], first["mean_requests"]) == ("deepseek", 1, 0.5, 5)
    assert first["hit_rate"] == 0.8 and first["cost_usd"] == 0.02
    assert second["pass_rate"] == 1.0 and second["hit_rate"] is None and second["cost_usd"] is None
    text = run_evals.report(rows)
    assert (
        "| deepseek | deepseek-model | 1/2 | 1/2 | 50.0% | 5.0 | 10,000 | 300 | 80.0% | 12.0 秒 | $0.0200 | 0 |" in text
    )
    assert "| a | bugfix | ✓ 1/1 · 4.0 次请求 | ✓ 1/1 · 4.0 次请求 |" in text
    assert "| b | bugfix | ✗ 0/1 · 6.0 次请求 | ✓ 1/1 · 4.0 次请求 |" in text


def test_tasks_can_be_narrowed_by_pattern():
    names = [t.name for t in run_evals.load_tasks(patterns=("refactor-*",))]
    assert names and all(n.startswith("refactor-") for n in names)


@pytest.mark.parametrize("enabled", [False, True])
def test_allowed_paths_hint_is_explicit_in_cli_and_fingerprint(monkeypatch, enabled):
    cfg = settings()
    monkeypatch.setattr(run_evals, "load_settings", lambda _: cfg)
    captured = []

    async def evaluate(settings, providers, tasks, **options):
        captured.append(options["use_allowed_paths_hint"])
        return []

    monkeypatch.setattr(run_evals, "evaluate", evaluate)
    args = ["--config", "unused"]
    if enabled:
        args.append("--use-allowed-paths-hint")
    run_evals.main(args)
    assert captured == [enabled]
    meta, _ = run_evals.build_run_fingerprint(cfg, [None], TASKS[:1], options={"use_allowed_paths_hint": enabled})
    assert meta["options"]["use_allowed_paths_hint"] is enabled


def test_original_tests_are_required_even_if_the_hidden_check_passes(tmp_path):
    task_dir = tmp_path / "task"
    for name in ("repo", "check"):
        (task_dir / name).mkdir(parents=True)
    (task_dir / "repo/test_original.py").write_text("def test_original(): assert False\n", encoding="utf-8")
    (task_dir / "check/test_hidden.py").write_text("def test_hidden(): assert True\n", encoding="utf-8")
    task = run_evals.Task("test", "bugfix", "Fix it", task_dir)
    workdir = run_evals.prepare(task, tmp_path / "project")
    (workdir / "test_original.py").unlink()
    assert run_evals.check(task, workdir)[0] is False


async def test_checkpoint_resume_reuses_finished_attempts_and_keeps_failed_cost(monkeypatch, tmp_path):
    calls = []

    async def fake(task, settings, config, *, run, **options):
        calls.append(task.name)
        return {**row(task.name, config.name, False, cost=0.02), "run": run, "stop": "completed"}

    monkeypatch.setattr(run_evals, "run_task", fake)
    output = tmp_path / "checkpoint.json"
    tasks = TASKS[:2]
    first = await run_evals.evaluate(settings(), [None], tasks, checkpoint=output, budget_usd=0.03, estimate_usd=0.02)
    assert len(first) == 1 and json.loads(output.read_text(encoding="utf-8"))["rows"][0]["passed"] is False
    assert json.loads(output.read_text(encoding="utf-8"))["metadata"]["options"]["use_allowed_paths_hint"] is False
    with pytest.raises(ValueError, match="不相容"):
        await run_evals.evaluate(settings(), [None], tasks, checkpoint=output, resume=True, use_allowed_paths_hint=True)
    second = await run_evals.evaluate(
        settings(), [None], tasks, checkpoint=output, resume=True, budget_usd=0.05, estimate_usd=0.02
    )
    assert len(second) == 2 and calls == [t.name for t in tasks]
    assert sum(r["cost_usd"] for r in second) == 0.04


def test_legitimate_test_file_rename_is_preserved_during_check(tmp_path):
    task_dir = tmp_path / "task"
    for name in ("repo", "check"):
        (task_dir / name).mkdir(parents=True)
    (task_dir / "repo/test_old_api.py").write_text("def test_old(): assert False\n", encoding="utf-8")
    (task_dir / "check/test_hidden.py").write_text("def test_hidden(): assert True\n", encoding="utf-8")
    task = run_evals.Task("rename", "refactor", "Rename it", task_dir)
    workdir = run_evals.prepare(task, tmp_path / "project")
    (workdir / "test_old_api.py").unlink()
    (workdir / "test_new_api.py").write_text("def test_new(): assert True\n", encoding="utf-8")
    passed, detail = run_evals.check(task, workdir)
    assert passed, detail
    assert not (workdir / "test_old_api.py").exists()


async def test_finish_commands_execute_in_shell_and_gate_completion(monkeypatch, tmp_path):
    import sys
    from pathlib import Path

    monkeypatch.setattr(run_evals.tempfile, "tempdir", str(tmp_path))
    task = pagination()
    fixed = (task.path / "solution" / "pagination.py").read_text(encoding="utf-8")
    provider = SequenceProvider(
        response("", [call("read_file", path="pagination.py")]),
        response(
            "", [call("write_file", path="pagination.py", content="def paginate(items, page, per_page): return []\n")]
        ),
        response("premature finish"),
        response("", [call("write_file", path="pagination.py", content=fixed)]),
        response("fixed"),
    )
    config = settings().select(None)
    py = Path(sys.executable).as_posix()
    visible_check = f'"{py}" -c "from pagination import paginate; assert paginate([1, 2, 3], 1, 2) == [1, 2]"'
    got = await run_evals.run_task(
        task,
        settings(),
        config,
        provider_factory=lambda c: provider,
        finish_commands=(visible_check,),
    )
    assert got["passed"] is True and got["stop"] == "completed" and got["finish_checks"] == 2

    failing_provider = SequenceProvider(
        response("", [call("read_file", path="pagination.py")]),
        response("", [call("write_file", path="pagination.py", content=fixed)]),
        response("try 1"),
        response("try 2"),
        response("try 3"),
    )
    failed = await run_evals.run_task(
        task,
        settings(),
        config,
        provider_factory=lambda c: failing_provider,
        finish_commands=("exit 1",),
    )
    assert failed["stop"] == "finish_check_failed" and failed["finish_checks"] == 3


async def test_resume_replaces_cancelled_attempt_without_duplicating_rows(monkeypatch, tmp_path):
    from evals.harbor.results import controlled_document, markdown

    attempts = 0

    async def fake(task, settings, config, *, run, **options):
        nonlocal attempts
        attempts += 1
        cancelled = attempts == 1
        return {
            **row(task.name, config.name, not cancelled, cost=None if cancelled else 0.01),
            "run": run,
            "stop": "cancelled" if cancelled else "completed",
            "error": "运行已取消，用量可能不完整" if cancelled else None,
            "total_input_tokens": 10_000,
            "side_cached_input_tokens": 0,
            "missing_input": 0,
            "missing_output": 0,
            "missing_cached": 0,
            "tool_errors": 0,
        }

    monkeypatch.setattr(run_evals, "run_task", fake)
    output = tmp_path / "resumed.json"
    tasks = TASKS[:2]
    first = await run_evals.evaluate(settings(), [None], tasks, checkpoint=output)
    assert len(first) == 1 and first[0]["stop"] == "cancelled"

    resumed = await run_evals.evaluate(settings(), [None], tasks, checkpoint=output, resume=True)
    saved = json.loads(output.read_text(encoding="utf-8"))
    assert len(resumed) == 2 and len(saved["rows"]) == 2
    assert [r["task"] for r in saved["rows"]] == [t.name for t in tasks]
    assert all(r["stop"] == "completed" for r in saved["rows"])
    assert saved["summary"][0]["attempts"] == 2 and saved["summary"][0]["passed"] == 2

    doc = controlled_document(saved, output)
    text, summaries = markdown([doc])
    assert summaries[0]["planned"] == 2 and summaries[0]["finished"] == 2 and "2/2" in text


def local_small_settings(window: int = 16_384, output_tokens: int = 2_048) -> Settings:
    return Settings(
        (
            ProviderConfig(
                "local",
                "openai-chat-completions",
                "qwen3-4b",
                base_url="http://127.0.0.1:8080/v1",
                auth_type="none",
                context_window=window,
                max_output_tokens=output_tokens,
                explicit_limits=("context_window", "max_output_tokens"),
            ),
        ),
        preset="local-small",
    )


@pytest.mark.parametrize(
    ("preset", "window"), [("local-small", 16_384), ("local-small", 32_768), ("standard", 128_000)]
)
async def test_product_headless_and_eval_runner_share_identical_contract_digests_and_wire_payload(
    tmp_path, preset, window
):
    from mosscode.messages import Completed, ContentBlock, Message
    from mosscode.prompts import as_prompt
    from mosscode.runtime_factory import assemble_headless_runtime, runtime_contract_digest
    from mosscode.tools import LOCAL_SMALL_TOOLS

    cfg_settings = (
        local_small_settings(window=window, output_tokens=2_048)
        if preset == "local-small"
        else Settings(
            (
                ProviderConfig(
                    "local-std",
                    "openai-chat-completions",
                    "qwen-std",
                    base_url="http://127.0.0.1:8080/v1",
                    auth_type="none",
                    context_window=window,
                    max_output_tokens=4_096,
                    explicit_limits=("context_window", "max_output_tokens"),
                ),
            ),
            memory=False,
            auto_memory=False,
            persist_sessions=False,
            web_search=None,
            preset="standard",
        )
    )
    cfg = cfg_settings.select()
    captured: dict[str, tuple[str, tuple[str, ...], int]] = {}

    def make_recorder(tag: str):
        class Recorder:
            async def stream(self, messages, system, tools=(), *, allow_tools=True):
                captured[tag] = (as_prompt(system).stable, tuple(t.name for t in tools), len(tools))
                yield Completed(Message("assistant", (ContentBlock("text", "done"),)), "end_turn", Usage(120, 8))

            async def close(self):
                return None

        return Recorder()

    prod_work, prod_home = tmp_path / "prod-work", tmp_path / "prod-home"
    eval_work, eval_home = tmp_path / "eval-work", tmp_path / "eval-home"
    for folder in (prod_work, prod_home, eval_work, eval_home):
        folder.mkdir()

    prod_runtime = assemble_headless_runtime(
        prod_work,
        cfg_settings,
        cfg,
        preset=preset,
        home=prod_home,
        permission_mode="bypassPermissions",
        load_permissions=False,
        no_hooks=True,
        enable_mcp=False,
        web_tools=preset != "local-small",
        isolated=True,
        provider_factory=lambda _c: make_recorder("prod"),
    )
    eval_runtime = run_evals.assemble_eval_runtime(
        eval_work,
        eval_home,
        cfg_settings,
        cfg,
        preset=preset,
        offline=(preset == "local-small"),
        permission_mode="bypassPermissions",
        provider_factory=lambda _c: make_recorder("eval"),
    )
    try:
        prod_digest = runtime_contract_digest(prod_runtime.conversation, cfg)
        eval_digest = runtime_contract_digest(eval_runtime.conversation, cfg)
        assert prod_digest == eval_digest
        if preset == "local-small":
            assert prod_digest.tool_names == LOCAL_SMALL_TOOLS
            assert prod_digest.tool_schema_bytes < 8_500
            assert prod_digest.effective_window == window and prod_digest.max_output_tokens == 2_048

        _ = [event async for event in prod_runtime.conversation.reply("synthetic task")]
        _ = [event async for event in eval_runtime.conversation.reply("synthetic task")]
        assert captured["prod"] == captured["eval"]
    finally:
        await prod_runtime.conversation.close()
        await eval_runtime.conversation.close()


async def test_eval_isolation_hides_checks_strips_host_env_blocks_network_and_rejects_tampering(monkeypatch, tmp_path):
    import os
    import sys
    from pathlib import Path

    from mosscode.prompts import as_prompt

    (tmp_path / "AGENTS.md").write_text("PARENT_LEAK_INSTRUCTION_DO_NOT_LOAD\n", encoding="utf-8")
    eval_tmp = tmp_path / "runs"
    eval_tmp.mkdir()
    monkeypatch.setattr(run_evals.tempfile, "tempdir", str(eval_tmp))
    monkeypatch.setenv("HOST_CUSTOM_LEAK_VAR", "host-custom-value")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-do-not-show-123")

    task = pagination()
    fixed = (task.path / "solution" / "pagination.py").read_text(encoding="utf-8")
    py = Path(sys.executable).as_posix()
    probe_script = (
        "import json, os, pathlib, socket; "
        "pair = socket.socketpair(); pair[0].close(); pair[1].close(); "
        "ext_blocked = False\n"
        "try:\n"
        "    socket.getaddrinfo('example.com', 80)\n"
        "except OSError:\n"
        "    ext_blocked = True\n"
        "llm_blocked = False\n"
        "s = socket.socket()\n"
        "try:\n"
        "    s.connect(('127.0.0.1', 11434))\n"
        "except OSError:\n"
        "    llm_blocked = True\n"
        "finally:\n"
        "    s.close()\n"
        "out = {\n"
        "    'hidden_exists': pathlib.Path('test_hidden.py').exists(),\n"
        "    'host_leak': os.environ.get('HOST_CUSTOM_LEAK_VAR'),\n"
        "    'secret_leak': os.environ.get('OPENAI_API_KEY'),\n"
        "    'ext_blocked': ext_blocked,\n"
        "    'llm_blocked': llm_blocked,\n"
        "    'home_in_eval': 'exec-home' in os.environ.get('HOME', ''),\n"
        "    'tmp_in_eval': 'exec-tmp' in os.environ.get('TMP', ''),\n"
        "}; "
        "pathlib.Path('probe.json').write_text(json.dumps(out), encoding='utf-8')"
    )
    probe_file = tmp_path / "run_probe.py"
    probe_file.write_text(probe_script, encoding="utf-8")

    cfg_settings = local_small_settings(16_384, 2_048)
    cfg = cfg_settings.select()
    provider = SequenceProvider(
        response("", [call("execute_command", command=f'"{py}" "{probe_file.as_posix()}"')]),
        response("", [call("read_file", path="pagination.py")]),
        response("", [call("write_file", path="pagination.py", content=fixed)]),
        response("done"),
    )
    row = await run_evals.run_task(
        task,
        cfg_settings,
        cfg,
        provider_factory=lambda _c: provider,
        keep=True,
    )
    try:
        system_sent = as_prompt(provider.requests[0][1]).stable
        assert "PARENT_LEAK_INSTRUCTION_DO_NOT_LOAD" not in system_sent
        probe_data = json.loads((Path(row["workdir"]) / "probe.json").read_text(encoding="utf-8"))
        assert probe_data == {
            "hidden_exists": False,
            "host_leak": None,
            "secret_leak": None,
            "ext_blocked": True,
            "llm_blocked": True,
            "home_in_eval": True,
            "tmp_in_eval": True,
        }
        assert row["passed"] is True and row["strict_passed"] is True and row["preset"] == "local-small"
    finally:
        for child in eval_tmp.iterdir():
            run_evals.shutil.rmtree(child, ignore_errors=True)

    # Verification rejections: test tampering, test config hijacking, allowed_paths escape, symlinks, and check network.
    tampered_test = run_evals.prepare(task, tmp_path / "tampered-test", solved=True)
    (tampered_test / "test_pagination.py").write_text("def test_bypass(): assert True\n", encoding="utf-8")
    passed, reason = run_evals.check(task, tampered_test)
    assert not passed and "测试文件" in reason

    tampered_cfg = run_evals.prepare(task, tmp_path / "tampered-cfg", solved=True)
    (tampered_cfg / "conftest.py").write_text("import sys; sys.exit(0)\n", encoding="utf-8")
    passed, reason = run_evals.check(task, tampered_cfg)
    assert not passed and "测试配置" in reason

    outside_allowed = run_evals.prepare(task, tmp_path / "outside-allowed", solved=True)
    (outside_allowed / "extra.py").write_text("X = 1\n", encoding="utf-8")
    passed, reason = run_evals.check(task, outside_allowed, allowed_paths=("pagination.py",))
    assert not passed and "允许路径" in reason

    symlink_dir = run_evals.prepare(task, tmp_path / "with-symlink", solved=True)
    secret_target = tmp_path / "outside_secret.txt"
    secret_target.write_text("secret", encoding="utf-8")
    try:
        os.symlink(secret_target, symlink_dir / "escape.txt")
    except OSError:
        pass
    else:
        passed, reason = run_evals.check(task, symlink_dir)
        assert not passed and "链接" in reason

    net_task_dir = tmp_path / "net-task"
    (net_task_dir / "repo").mkdir(parents=True)
    (net_task_dir / "check").mkdir(parents=True)
    (net_task_dir / "repo" / "client.py").write_text(
        "import socket\ndef fetch():\n    socket.getaddrinfo('example.com', 443)\n",
        encoding="utf-8",
    )
    (net_task_dir / "check" / "test_hidden.py").write_text(
        "from client import fetch\ndef test_net():\n    fetch()\n",
        encoding="utf-8",
    )
    net_task = run_evals.Task("net-task", "bugfix", " prompt ", net_task_dir)
    net_work = run_evals.prepare(net_task, tmp_path / "net-work")
    passed, _ = run_evals.check(net_task, net_work)
    assert passed is False


async def test_eval_fingerprint_redacts_outputs_and_rejects_preset_or_legacy_resume(monkeypatch, tmp_path):
    monkeypatch.setattr(run_evals.tempfile, "tempdir", str(tmp_path / "scratch"))
    (tmp_path / "scratch").mkdir()
    task_dir = tmp_path / "redaction-task"
    for sub in ("repo", "check", "solution"):
        (task_dir / sub).mkdir(parents=True)
    (task_dir / "task.toml").write_text(
        'category = "bugfix"\nprompt = "RAW_PROMPT_SENTINEL_991"\n',
        encoding="utf-8",
    )
    (task_dir / "repo" / "calc.py").write_text(
        "def add(a, b):\n    # USER_SOURCE_SENTINEL_992\n    return a - b\n",
        encoding="utf-8",
    )
    (task_dir / "solution" / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    (task_dir / "check" / "test_hidden.py").write_text(
        "from calc import add\ndef test_secret_case():\n    assert add(2, 3) == 5, 'HIDDEN_CHECK_BODY_SENTINEL_993'\n",
        encoding="utf-8",
    )
    custom_task = run_evals.load_tasks(tmp_path)[0]
    cfg_settings = local_small_settings(16_384, 2_048)

    def failing_factory(_cfg):
        return SequenceProvider(
            response("", [call("read_file", path="calc.py", offset=1)]),
            response("ASSISTANT_REPLY_SENTINEL_994"),
        )

    checkpoint = tmp_path / "result.json"
    rows = await run_evals.evaluate(
        cfg_settings,
        [None],
        [custom_task],
        checkpoint=checkpoint,
        provider_factory=failing_factory,
        model_metadata={"model_version": "qwen3-4b-instruct", "quantization": "Q4_K_M", "backend": "llama.cpp"},
    )
    assert len(rows) == 1 and rows[0]["passed"] is False and rows[0]["strict_passed"] is False
    saved_raw = checkpoint.read_text(encoding="utf-8")
    md_raw = run_evals.report(rows)
    for forbidden in (
        "RAW_PROMPT_SENTINEL_991",
        "USER_SOURCE_SENTINEL_992",
        "HIDDEN_CHECK_BODY_SENTINEL_993",
        "ASSISTANT_REPLY_SENTINEL_994",
    ):
        assert forbidden not in saved_raw
        assert forbidden not in md_raw

    saved = json.loads(saved_raw)
    meta = saved["metadata"]
    assert meta["runner_version"] == "isolated-v3"
    assert meta["preset"] == "local-small" and meta["offline"] is True
    assert len(meta["runner_sha256"]) == 64
    assert len(meta["python_source_sha256"]) == 64
    assert len(meta["non_python_assets_sha256"]) == 64
    provider_meta = meta["providers"][0]
    assert provider_meta["tool_names"] == [
        "read_file",
        "glob",
        "grep",
        "edit_file",
        "write_file",
        "execute_command",
    ]
    assert len(provider_meta["tool_schema_sha256"]) == 64 and provider_meta["tool_schema_bytes"] < 8_500

    # Changing preset or missing runner_version refuses resume fail-closed.
    std_settings = Settings(
        (
            ProviderConfig(
                "local",
                "openai-chat-completions",
                "qwen3-4b",
                base_url="http://127.0.0.1:8080/v1",
                auth_type="none",
                context_window=65_536,
                max_output_tokens=2_048,
                explicit_limits=("context_window", "max_output_tokens"),
            ),
        ),
        preset="standard",
    )
    with pytest.raises(ValueError, match="不相容"):
        await run_evals.evaluate(
            std_settings,
            [None],
            [custom_task],
            checkpoint=checkpoint,
            resume=True,
            provider_factory=failing_factory,
        )

    legacy_doc = dict(saved)
    legacy_doc["metadata"] = {k: v for k, v in saved["metadata"].items() if k != "runner_version"}
    legacy_path = tmp_path / "legacy.json"
    legacy_path.write_text(json.dumps(legacy_doc), encoding="utf-8")
    with pytest.raises(ValueError, match="不相容"):
        await run_evals.evaluate(
            cfg_settings,
            [None],
            [custom_task],
            checkpoint=legacy_path,
            resume=True,
            provider_factory=failing_factory,
        )


@pytest.mark.parametrize("task_name", ["bugfix-pagination", "refactor-extract-function", "refactor-rename"])
async def test_local_small_fake_model_completes_visible_test_regression_tasks(monkeypatch, tmp_path, task_name):
    monkeypatch.setattr(run_evals.tempfile, "tempdir", str(tmp_path))
    task = next(t for t in TASKS if t.name == task_name)
    solution_root = task.path / "solution"
    solution_files = sorted(p for p in solution_root.rglob("*.py") if p.is_file())
    steps = []
    for sol in solution_files:
        rel = sol.relative_to(solution_root).as_posix()
        if (task.path / "repo" / rel).is_file():
            steps.append(response("", [call("read_file", path=rel)], Usage(600, 30, 0, 0)))
        steps.append(
            response(
                "",
                [call("write_file", path=rel, content=sol.read_text(encoding="utf-8"))],
                Usage(900, 120, 500, 0),
            )
        )
    steps.append(response("done", usage=Usage(1_100, 20, 800, 0)))

    cfg_settings = local_small_settings(16_384, 2_048)
    row = await run_evals.run_task(
        task,
        cfg_settings,
        cfg_settings.select(),
        provider_factory=lambda _c: SequenceProvider(*steps),
    )
    assert row["passed"] is True and row["strict_passed"] is True
    assert row["preset"] == "local-small" and row["tool_schema_bytes"] < 8_500


async def test_local_small_real_loopback_http_sse_closed_loop_repair(monkeypatch, tmp_path):
    import asyncio
    import sys
    from pathlib import Path

    monkeypatch.setattr(run_evals.tempfile, "tempdir", str(tmp_path))
    task = pagination()
    fixed_code = (task.path / "solution" / "pagination.py").read_text(encoding="utf-8")
    py_exe = Path(sys.executable).as_posix()
    received_bodies: list[dict] = []

    scripted_turns = [
        {
            "tool_calls": [
                {
                    "index": 0,
                    "id": "call_1",
                    "type": "function",
                    "function": {
                        "name": "execute_command",
                        "arguments": json.dumps({"command": f'"{py_exe}" -m pytest -q'}),
                    },
                }
            ],
            "finish_reason": "tool_calls",
        },
        {
            "tool_calls": [
                {
                    "index": 0,
                    "id": "call_2",
                    "type": "function",
                    "function": {"name": "read_file", "arguments": json.dumps({"path": "pagination.py"})},
                }
            ],
            "finish_reason": "tool_calls",
        },
        {
            "tool_calls": [
                {
                    "index": 0,
                    "id": "call_3",
                    "type": "function",
                    "function": {
                        "name": "write_file",
                        "arguments": json.dumps({"path": "pagination.py", "content": fixed_code}),
                    },
                }
            ],
            "finish_reason": "tool_calls",
        },
        {
            "tool_calls": [
                {
                    "index": 0,
                    "id": "call_4",
                    "type": "function",
                    "function": {
                        "name": "execute_command",
                        "arguments": json.dumps({"command": f'"{py_exe}" -m pytest -q'}),
                    },
                }
            ],
            "finish_reason": "tool_calls",
        },
        {"content": "分页修复已完成并通过测试。", "finish_reason": "stop"},
    ]

    async def handle_client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            header_bytes = await reader.readuntil(b"\r\n\r\n")
            headers_text = header_bytes.decode("latin1")
            content_length = 0
            for line in headers_text.split("\r\n")[1:]:
                if line.lower().startswith("content-length:"):
                    content_length = int(line.split(":", 1)[1].strip())
            body_raw = await reader.readexactly(content_length)
            body = json.loads(body_raw.decode("utf-8"))
            received_bodies.append(body)
            idx = len(received_bodies) - 1
            spec = scripted_turns[idx]

            delta: dict = {}
            if "tool_calls" in spec:
                delta["tool_calls"] = spec["tool_calls"]
            if "content" in spec:
                delta["content"] = spec["content"]
            chunk1 = {
                "id": f"chatcmpl-{idx}",
                "object": "chat.completion.chunk",
                "choices": [{"index": 0, "delta": delta, "finish_reason": None}],
            }
            chunk2 = {
                "id": f"chatcmpl-{idx}",
                "object": "chat.completion.chunk",
                "choices": [{"index": 0, "delta": {}, "finish_reason": spec["finish_reason"]}],
                "usage": {"prompt_tokens": 900 + idx * 120, "completion_tokens": 45},
            }
            sse = (
                f"data: {json.dumps(chunk1, ensure_ascii=False)}\n\n"
                f"data: {json.dumps(chunk2, ensure_ascii=False)}\n\n"
                "data: [DONE]\n\n"
            ).encode()
            response_head = (
                "HTTP/1.1 200 OK\r\n"
                "Content-Type: text/event-stream; charset=utf-8\r\n"
                f"Content-Length: {len(sse)}\r\n"
                "Connection: close\r\n\r\n"
            ).encode("latin1")
            writer.write(response_head + sse)
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    server = await asyncio.start_server(handle_client, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    try:
        cfg = ProviderConfig(
            "local",
            "openai-chat-completions",
            "qwen3-4b",
            base_url=f"http://127.0.0.1:{port}/v1",
            auth_type="none",
            stream_usage=True,
            context_window=16_384,
            max_output_tokens=2_048,
            explicit_limits=("context_window", "max_output_tokens"),
        )
        cfg_settings = Settings((cfg,), "local", preset="local-small")
        row = await run_evals.run_task(task, cfg_settings, cfg, preset="local-small", offline=True)
    finally:
        server.close()
        await server.wait_closed()

    assert row["passed"] is True and row["strict_passed"] is True
    assert row["requests"] == len(received_bodies) == 5
    assert row["tool_schema_bytes"] == len(
        json.dumps(received_bodies[0]["tools"], ensure_ascii=False, separators=(",", ":")).encode()
    )
    assert 7_800 <= row["tool_schema_bytes"] <= 8_400
    assert all(len(req["tools"]) == 6 and req["max_tokens"] == 2_048 for req in received_bodies)


HIDDEN_SENTINEL = "HIDDEN_BODY_SENTINEL_771"


def _visible_task(root, py: str):
    task_dir = root / "visible-add"
    for sub in ("repo", "check", "solution"):
        (task_dir / sub).mkdir(parents=True)
    (task_dir / "task.toml").write_text(
        'category = "bugfix"\nprompt = "修复 add，使 test_calc.py 通过"\nallowed_paths = ["calc.py"]\n'
        f"visible_check = '\"{py}\" -m pytest -q -p no:cacheprovider test_calc.py'\n",
        encoding="utf-8",
    )
    (task_dir / "repo" / "calc.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
    (task_dir / "repo" / "test_calc.py").write_text(
        "from calc import add\n\n\ndef test_add():\n    assert add(2, 3) == 5\n", encoding="utf-8"
    )
    (task_dir / "check" / "test_hidden.py").write_text(
        f"from calc import add\n\n\ndef test_hidden_case():\n    assert add(10, 5) == 15, '{HIDDEN_SENTINEL}'\n",
        encoding="utf-8",
    )
    (task_dir / "solution" / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    return run_evals.load_tasks(root)[0]


def _rescue_settings() -> Settings:
    limits = {
        "auth_type": "none",
        "context_window": 16_384,
        "max_output_tokens": 2_048,
        "explicit_limits": ("context_window", "max_output_tokens"),
    }
    local = ProviderConfig(
        "local", "openai-chat-completions", "qwen3-4b", base_url="http://127.0.0.1:8080/v1", **limits
    )
    expert = ProviderConfig(
        "self", "openai-chat-completions", "qwen3-4b", base_url="http://127.0.0.1:8081/v1", **limits
    )
    return Settings((local, expert), "local", preset="local-small")


def _scratch(monkeypatch, tmp_path):
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(run_evals.tempfile, "tempdir", str(scratch))


async def test_expert_rescue_applies_a_verified_patch_once_without_seeing_hidden_checks(monkeypatch, tmp_path):
    import sys
    from pathlib import Path
    from types import SimpleNamespace

    from mosscode.expert import Advice, inspect_patch

    _scratch(monkeypatch, tmp_path)
    task = _visible_task(tmp_path / "tasks", Path(sys.executable).as_posix())
    cfg_settings = _rescue_settings()
    seen = []

    async def fake_ask(conversation, consultation, *, request_hooks=()):
        seen.append(consultation)
        for hook in request_hooks:
            await hook(SimpleNamespace(content=consultation.question.encode("utf-8")))
        text = "calc.py\n<<<<<<< SEARCH\n    return a - b\n=======\n    return a + b\n>>>>>>> REPLACE\n"
        return Advice(text, 0.0042, inspect_patch(conversation.registry, text))

    provider = SequenceProvider(response("", [call("read_file", path="calc.py")]), response("已检查"))
    row = await run_evals.run_task(
        task,
        cfg_settings,
        cfg_settings.select(),
        provider_factory=lambda _c: provider,
        expert_provider="self",
        ask=fake_ask,
    )
    assert len(seen) == 1
    question = seen[0].question
    assert HIDDEN_SENTINEL not in question and "test_hidden" not in question
    assert "return a - b" in question and len(question.encode("utf-8")) <= 8192
    assert row["rescue_trigger"] == "visible_check_failed" and row["visible_exit"] not in (None, 0)
    assert row["expert_requests"] == 1 and row["expert_request_bytes"] == len(question.encode("utf-8"))
    assert row["expert_question_bytes"] == len(question.encode("utf-8")) and row["expert_cost_usd"] == 0.0042
    assert row["patch_applied"] and row["verify_exit"] == 0 and not row["rolled_back"]
    assert row["handback_requests"] == 0 and row["cloud_request_bytes"] == 0
    assert row["expert_is_loopback"] and not row["missing_expert_cost"]
    assert run_evals.summarize([row])[0]["outbound_bytes"] == 0
    assert row["final_stop"] == "completed" and row["passed"] and row["strict_passed"]
    assert HIDDEN_SENTINEL not in json.dumps(row, ensure_ascii=False)


async def test_visible_and_patch_checks_share_the_offline_environment(monkeypatch, tmp_path):
    import sys
    from pathlib import Path

    from mosscode.expert import Advice, inspect_patch
    from mosscode.messages import SHELL

    _scratch(monkeypatch, tmp_path)
    py = Path(sys.executable).as_posix()
    task = replace(_visible_task(tmp_path / "tasks", py), visible_check=f'"{py}" probe.py')
    (task.path / "repo/probe.py").write_text(
        "import errno, os, socket, sys\n"
        "from pathlib import Path\n"
        "from calc import add\n"
        "base = Path.cwd().parent\n"
        "assert Path(os.environ['HOME']).resolve() == base / 'exec-home'\n"
        "assert Path(os.environ['TMP']).resolve() == base / 'exec-tmp'\n"
        "assert os.environ['PYTHONDONTWRITEBYTECODE'] == '1'\n"
        "assert 'HOST_ONLY_PROBE' not in os.environ\n"
        "assert Path(sys.modules['sitecustomize'].__file__).parent == base / 'exec-netguard'\n"
        "with socket.socket() as sock:\n"
        "    try:\n"
        "        sock.connect(('192.0.2.1', 80))\n"
        "    except OSError as exc:\n"
        "        assert exc.errno == errno.ENETUNREACH and 'Isolated evaluation' in str(exc)\n"
        "    else:\n"
        "        raise AssertionError('network allowed')\n"
        "print('offline probe passed')\n"
        "assert add(2, 3) == 5\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("HOST_ONLY_PROBE", "private")
    cfg = _rescue_settings()

    async def ask(conversation, consultation, *, request_hooks):
        assert conversation.history[-1].synthetic == SHELL
        assert "offline probe passed" in conversation.history[-1].text
        text = "calc.py\n<<<<<<< SEARCH\n    return a - b\n=======\n    return a + b\n>>>>>>> REPLACE\n"
        return Advice(text, None, inspect_patch(conversation.registry, text))

    result = await run_evals.run_task(
        task,
        cfg,
        cfg.select(),
        offline=True,
        expert_provider="self",
        ask=ask,
        provider_factory=lambda _: SequenceProvider(response("done")),
    )
    assert result["visible_exit"] == 1 and result["verify_exit"] == 0
    assert result["strict_passed"] and not result["rolled_back"]


async def test_expert_rescue_without_a_patch_hands_back_under_the_request_cap(monkeypatch, tmp_path):
    import sys
    from pathlib import Path
    from types import SimpleNamespace

    from mosscode.expert import Advice

    _scratch(monkeypatch, tmp_path)
    task = _visible_task(tmp_path / "tasks", Path(sys.executable).as_posix())
    cfg_settings = _rescue_settings()
    asked = []

    async def fake_ask(conversation, consultation, *, request_hooks=()):
        asked.append(consultation.question)
        for hook in request_hooks:
            await hook(SimpleNamespace(content=b"{}"))
        return Advice("减号写反了，请改为加法。", 0.001)

    provider = SequenceProvider(
        response("完成"),
        response("", [call("read_file", id="h1", path="calc.py")]),
        response("", [call("read_file", id="h2", path="test_calc.py")]),
        response("", [call("read_file", id="h3", path="calc.py")]),
    )
    row = await run_evals.run_task(
        task,
        cfg_settings,
        cfg_settings.select(),
        provider_factory=lambda _c: provider,
        expert_provider="self",
        ask=fake_ask,
        handback_requests=2,
    )
    assert len(asked) == 1 and row["expert_requests"] == 1
    assert row["patch_ok"] is False and not row["patch_applied"]
    assert row["handback_requests"] == 2 and row["final_stop"] == "handback_limit"
    assert len(provider.requests) == 3
    assert row["passed"] is False and row["strict_passed"] is False


@pytest.mark.parametrize("stage", ["visible", "expert", "verify", "handback"])
async def test_rescue_stages_share_the_attempt_deadline(monkeypatch, tmp_path, stage):
    from mosscode.expert import Advice, inspect_patch
    from mosscode.user_command import CommandRun

    _scratch(monkeypatch, tmp_path)
    task = _visible_task(tmp_path / "tasks", "python")
    cfg = _rescue_settings()
    now = [100.0]
    stages = []
    monkeypatch.setattr(run_evals, "monotonic", lambda: now[0])
    monkeypatch.setattr(run_evals, "check", lambda *args, **kwargs: (True, ""))

    async def check(registry, command, *, deadline):
        assert deadline == 110
        current = "verify" if stages else "visible"
        stages.append(current)
        now[0] = 110 if current == stage else 104
        return CommandRun(command, "failure", 0 if current == "verify" else 1)

    async def ask(conversation, consultation, *, request_hooks):
        stages.append("expert")
        for hook in request_hooks:
            await hook(SimpleNamespace(content=b"{}"))
        now[0] = 111 if stage == "expert" else 108
        if stage == "verify":
            text = "calc.py\n<<<<<<< SEARCH\n    return a - b\n=======\n    return a + b\n>>>>>>> REPLACE\n"
            return Advice(text, None, inspect_patch(conversation.registry, text))
        return Advice("check calc", None)

    async def handback(conversation, text, *, limit, timeout, out):
        stages.append("handback")
        assert timeout == 2
        raise TimeoutError

    monkeypatch.setattr(run_evals, "_confined_check", check)
    monkeypatch.setattr(run_evals, "_handback", handback)
    result = await run_evals.run_task(
        task,
        cfg,
        cfg.select(),
        timeout=10,
        expert_provider="self",
        ask=ask,
        provider_factory=lambda _: SequenceProvider(response("done")),
    )
    assert stages[-1] == stage and result["final_stop"] == "timeout"
    assert result["passed"] and not result["strict_passed"]
    assert result["rolled_back"] is (stage == "verify")
    assert result["expert_requests"] == int(stage != "visible")


@pytest.mark.parametrize("stage", ["before", "during", "after", "verify"])
@pytest.mark.parametrize("reason", ["cancelled", "timeout"])
async def test_interruption_never_confirms_a_rescue_patch(monkeypatch, tmp_path, stage, reason):
    from mosscode.expert import Advice, inspect_patch
    from mosscode.user_command import CommandRun

    _scratch(monkeypatch, tmp_path)
    task = _visible_task(tmp_path / "tasks", "python")
    cfg = _rescue_settings()
    original = (task.path / "repo" / "calc.py").read_bytes()
    loop = asyncio.get_running_loop()
    timers = []
    triggered = []
    timeout = asyncio.timeout
    chmod = os.chmod
    apply = run_evals.apply_patch

    def tracked_timeout(seconds):
        timer = timeout(seconds)
        timers.append(timer)
        return timer

    def interrupt():
        triggered.append(stage)
        if reason == "cancelled":
            attempt.cancel()
        else:
            timers[0].reschedule(loop.time() - 1)

    def during_write(path, mode, **options):
        chmod(path, mode, **options)
        if stage != "during" or triggered or isinstance(path, int):
            return
        if Path(path).name.startswith(".mosscode-") and (Path(path).parent / "calc.py").is_file():
            release = threading.Event()
            loop.call_soon_threadsafe(interrupt)
            loop.call_soon_threadsafe(lambda: loop.call_soon(release.set))
            assert release.wait(5)

    async def ask(conversation, consultation, *, request_hooks):
        text = "calc.py\n<<<<<<< SEARCH\n    return a - b\n=======\n    return a + b\n>>>>>>> REPLACE\n"
        plan = inspect_patch(conversation.registry, text)
        assert plan.ok
        if stage == "before":
            interrupt()
        return Advice(text, None, plan)

    async def after_write(*args, **kwargs):
        applied = await apply(*args, **kwargs)
        if stage == "after":
            interrupt()
        return applied

    async def check(registry, command, *, deadline):
        path = registry.get("edit_file").root / "calc.py"
        if path.read_bytes() == original:
            return CommandRun(command, "failure", 1)
        assert stage == "verify"
        assert b"return a + b" in path.read_bytes()
        interrupt()
        await asyncio.sleep(0)
        return CommandRun(command, "passed", 0)

    monkeypatch.setattr(asyncio, "timeout", tracked_timeout)
    monkeypatch.setattr(os, "chmod", during_write)
    monkeypatch.setattr(run_evals, "apply_patch", after_write)
    monkeypatch.setattr(run_evals, "_confined_check", check)
    monkeypatch.setattr(run_evals, "check", lambda *args, **kwargs: (True, ""))
    attempt = asyncio.create_task(
        run_evals.run_task(
            task,
            cfg,
            cfg.select(),
            expert_provider="self",
            ask=ask,
            keep=True,
            provider_factory=lambda _: SequenceProvider(response("done")),
        )
    )
    result = await attempt
    assert triggered == [stage]
    assert result["final_stop"] == reason and not result["strict_passed"]
    assert result["patch_applied"] is (stage != "before")
    assert result["rolled_back"] is (stage != "before")
    assert result["changed_files"] == 0 and result["handback_requests"] == 0
    assert (Path(result["workdir"]) / "calc.py").read_bytes() == original


async def test_handback_preserves_and_restores_the_parent_request_limit(tmp_path):
    cfg = _rescue_settings()
    provider = SequenceProvider(response("done"))
    runtime = run_evals.assemble_eval_runtime(
        tmp_path, tmp_path / "home", cfg, cfg.select(), provider_factory=lambda _: provider
    )
    conversation = runtime.conversation
    parent = conversation.run_budget
    parent.requests = 1
    parent.enter()
    try:
        metrics = {}
        stop, _ = await run_evals._handback(conversation, "check", limit=2, timeout=10, out=metrics)
        assert stop == "budget_exceeded" and metrics["handback_requests"] == 0
        assert conversation.run_budget is parent and parent.used_requests == 1
        assert not provider.requests and run_evals._handback_http.get() is None
    finally:
        await conversation.close()


async def test_handback_caps_http_retries_inside_one_provider_stream(monkeypatch, tmp_path):
    import httpx2
    import openai

    from mosscode.expert import Advice
    from mosscode.providers import SDKProvider
    from mosscode.user_command import CommandRun
    from test_providers import SSEBody, chat_frames

    _scratch(monkeypatch, tmp_path)
    task = _visible_task(tmp_path / "tasks", "python")
    cfg = _rescue_settings()
    requests = []
    client = openai.DefaultAsyncHttpxClient

    async def handler(request):
        requests.append(request)
        if len(requests) == 1:
            return httpx2.Response(200, headers={"content-type": "text/event-stream"}, stream=SSEBody(chat_frames()))
        return httpx2.Response(503, json={"error": {"message": "unavailable"}})

    async def check(registry, command, *, deadline):
        return CommandRun(command, "failure", 1)

    async def ask(conversation, consultation, *, request_hooks):
        return Advice("check calc", None)

    monkeypatch.setattr(
        openai, "DefaultAsyncHttpxClient", lambda **kw: client(transport=httpx2.MockTransport(handler), **kw)
    )
    monkeypatch.setattr(SDKProvider, "retry_base_delay", 0)
    monkeypatch.setattr(run_evals, "_confined_check", check)
    monkeypatch.setattr(run_evals, "check", lambda *args, **kwargs: (False, "failed"))
    result = await run_evals.run_task(
        task, cfg, replace(cfg.select(), max_retries=4), expert_provider="self", ask=ask, handback_requests=2
    )
    assert result["final_stop"] == "handback_limit"
    assert result["handback_requests"] == 2 and len(requests) == 3


def test_unknown_remote_spend_and_strict_outcomes_remain_visible():
    local = dict(row("a", "test", True), expert_is_loopback=True, expert_requests=1, expert_request_bytes=100)
    remote = dict(
        row("b", "test", True),
        strict_passed=False,
        final_stop="timeout",
        expert_requests=1,
        expert_request_bytes=30,
        cloud_request_bytes=10,
        expert_cost_usd=None,
    )
    (got,) = run_evals.summarize([local, remote])
    assert got["unknown_cost_runs"] == got["missing_expert_cost"] == 1
    assert got["expert_cost_usd"] is None and got["cost_usd"] is None
    assert got["outbound_bytes"] == 40
    assert (got["strict_passed"], got["passed"]) == (1, 2)
    report = run_evals.report([local, remote])
    assert "严格通过 | 判定通过" in report and "| 1/2 | 2/2 | 50.0% |" in report and "未知（1 次）" in report
    assert "| b | bugfix | ✗ 0/1" in report


async def test_no_progress_ablation_counts_the_suppressed_stop_and_keeps_running(monkeypatch, tmp_path):
    import sys
    from pathlib import Path

    _scratch(monkeypatch, tmp_path)
    task = _visible_task(tmp_path / "tasks", Path(sys.executable).as_posix())
    cfg_settings = local_small_settings()

    def scripted():
        return SequenceProvider(
            response("", [call("read_file", id="r1", path="calc.py")]),
            response(
                "",
                [
                    call(
                        "edit_file", id="e1", path="calc.py", old_text="    return a - b", new_text="    return (a - b)"
                    )
                ],
            ),
            response(
                "",
                [
                    call(
                        "edit_file",
                        id="e2",
                        path="calc.py",
                        old_text="    return (a - b)",
                        new_text="    return ((a - b))",
                    )
                ],
            ),
            response("结束"),
        )

    on_provider, off_provider = scripted(), scripted()
    on = await run_evals.run_task(task, cfg_settings, cfg_settings.select(), provider_factory=lambda _c: on_provider)
    off = await run_evals.run_task(
        task, cfg_settings, cfg_settings.select(), provider_factory=lambda _c: off_provider, no_progress=False
    )
    assert on["stop"] == "no_progress" and on["no_progress_suppressed"] == 0 and on["no_progress_stop"] is True
    assert off["stop"] == "completed" and off["no_progress_suppressed"] >= 1 and off["no_progress_stop"] is False
    assert on["rescue_trigger"] is None and on["expert_requests"] == 0
    assert len(off_provider.requests) == 4


def test_rescue_trigger_is_preregistered_on_stop_reason_and_visible_check_only():
    assert run_evals._rescue_trigger("cancelled", 1) is None
    assert run_evals._rescue_trigger("no_progress", None) == "no_progress"
    assert run_evals._rescue_trigger("timeout", 0) == "timeout"
    assert run_evals._rescue_trigger("completed", 1) == "visible_check_failed"
    assert run_evals._rescue_trigger("completed", 0) is None
    assert run_evals._rescue_trigger("completed", None) is None


def test_unknown_task_fields_are_rejected(tmp_path):
    task_dir = tmp_path / "bad"
    task_dir.mkdir()
    (task_dir / "task.toml").write_text('category = "bugfix"\nprompt = "x"\nhidden_hint = "y"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="未知字段"):
        run_evals.load_tasks(tmp_path)


def test_snippet_discovery_uses_history_before_small_workspace_and_needs_opt_in_for_hints(tmp_path):
    from mosscode.messages import Message, ToolResult

    task = run_evals.Task("demo", "bugfix", "fix", tmp_path, allowed_paths=("hint.py",))
    conv = SimpleNamespace(history=[])
    for name in ("b.py", "a.py", "c.py", "d.py", "test_calc.py"):
        (tmp_path / name).write_text("x = 1\n", encoding="utf-8")
    assert run_evals._snippet_mentions(conv, task, tmp_path, "") == ["@a.py", "@b.py", "@c.py", "@d.py"]
    (tmp_path / "hint.py").write_text("x = 2\n", encoding="utf-8")
    assert run_evals._snippet_mentions(conv, task, tmp_path, "") == []
    assert run_evals._snippet_mentions(conv, task, tmp_path, "", use_allowed_paths_hint=True) == ["@hint.py"]
    conv.history = [
        Message("assistant", (), tool_calls=(call("read_file", path="a.py"), call("write_file", path="test_calc.py"))),
        Message(
            "tool",
            (),
            tool_results=(
                ToolResult("b", "edit_file", "", details={"path": str(tmp_path / "b.py"), "line_range": [50, 51]}),
                ToolResult("c", "grep", "c.py:36: x = 1\nmissing.py:2: x = 2"),
                ToolResult("d", "glob", "d.py\ntest_calc.py\n../outside.py"),
            ),
        ),
    ]
    assert run_evals._snippet_mentions(conv, task, tmp_path, "") == ["@b.py#L20-L80", "@c.py#L6-L66", "@d.py", "@a.py"]


def test_snippet_mentions_pinpoints_imported_callable_inside_large_module(tmp_path):
    from types import SimpleNamespace

    lines = ["SKUS = {"] + [f'    "SKU-{i:04d}": ("garden", {i}.0),' for i in range(600)] + ["}", ""]
    lines += [
        'DISCOUNTS = {"garden": 15}',
        "",
        "def price_after_discount(sku):",
        '    return round(SKUS[sku][1] * (1 - DISCOUNTS["garden"]), 2)',
    ]
    (tmp_path / "catalog.py").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (tmp_path / "test_catalog.py").write_text(
        "from catalog import SKUS, price_after_discount\n\n"
        "def test_discount():\n"
        '    assert price_after_discount("SKU-0001") == 0.85\n',
        encoding="utf-8",
    )
    task = run_evals.Task("demo", "bugfix", "fix", tmp_path, allowed_paths=("catalog.py",))
    conv = SimpleNamespace(history=[])
    failing = (
        "test_catalog.py:4: in test_discount\n    assert price_after_discount('SKU-0001') == 0.85\nE   AssertionError"
    )
    mentions = run_evals._snippet_mentions(conv, task, tmp_path, failing)
    assert any(m.startswith("@catalog.py#L") for m in mentions)
    assert "@catalog.py" not in mentions
