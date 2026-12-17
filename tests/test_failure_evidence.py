from __future__ import annotations

import json
import sys
from pathlib import Path

from mosscode.context import ContextBudget
from mosscode.conversation import Conversation
from mosscode.expert import build_failure_draft
from mosscode.failure_evidence import (
    RecentModification,
    analyze_modification,
    diagnose_unmatched_edit,
    extract_failure_evidence,
    format_failure_evidence,
)
from mosscode.messages import REMINDER, STOPPED_EARLY, Completed, ContentBlock, Message, RunStopped, ToolCall
from mosscode.providers import serialize_tools
from mosscode.session import Session
from mosscode.tools import create_default_registry
from mosscode.tools.files import LOCAL_SMALL_READ_LINES


class _ScriptedProvider:
    def __init__(self, *replies: Completed) -> None:
        self._replies = list(replies)
        self.requests: list[list[Message]] = []

    async def stream(self, messages, system, tools=(), *, allow_tools=True, max_output_tokens=None):
        self.requests.append(list(messages))
        yield self._replies.pop(0)

    async def close(self) -> None:
        return None


def _tool_reply(name: str, call_id: str, **kwargs) -> Completed:
    call = ToolCall(call_id, name, json.dumps(kwargs, ensure_ascii=False))
    return Completed(Message("assistant", (), tool_calls=(call,)), "tool_use")


def _text_reply(text: str) -> Completed:
    return Completed(Message("assistant", (ContentBlock("text", text),)), "stop")


def test_extract_failure_evidence_filters_project_frames_and_builds_ast_call_paths(tmp_path: Path) -> None:
    src_dir = tmp_path / "src" / "app"
    tests_dir = tmp_path / "tests"
    venv_dir = tmp_path / ".venv" / "Lib" / "site-packages" / "_pytest"
    src_dir.mkdir(parents=True)
    tests_dir.mkdir()
    venv_dir.mkdir(parents=True)

    (src_dir / "__init__.py").write_text("", encoding="utf-8")
    (src_dir / "pricing.py").write_text(
        "def round_cents(amount):\n"
        "    return int(amount) - 5\n\n"
        "def calc_discount(total):\n"
        "    return round_cents(total * 0.9)\n\n"
        "def format_banner(name):\n"
        "    return f'Hello {name}'\n",
        encoding="utf-8",
    )
    (src_dir / "service.py").write_text(
        "from app.pricing import calc_discount\n\n"
        "def run_checkout(cart_total):\n"
        "    return calc_discount(cart_total)\n",
        encoding="utf-8",
    )
    (tests_dir / "test_checkout.py").write_text(
        "from app.service import run_checkout\n\ndef test_vip_discount():\n    assert run_checkout(100) == 90\n",
        encoding="utf-8",
    )
    (venv_dir / "runner.py").write_text("def call_runtest_hook():\n    pass\n", encoding="utf-8")

    pytest_log = (
        "============================= test session starts =============================\n"
        "collected 1 item\n\n"
        "tests/test_checkout.py::test_vip_discount FAILED                         [100%]\n\n"
        "================================== FAILURES ===================================\n"
        "______________________________ test_vip_discount ______________________________\n"
        f"{venv_dir / 'runner.py'}:12: in call_runtest_hook\n"
        "    hook()\n"
        "/usr/lib/python3.12/unittest/case.py:589: in _callTestMethod\n"
        "    method()\n"
        "tests/test_checkout.py:4: in test_vip_discount\n"
        "    assert run_checkout(100) == 90\n"
        "src/app/service.py:4: in run_checkout\n"
        "    return calc_discount(cart_total)\n"
        "E   AssertionError: assert 85 == 90\n"
        "E    +  where 85 = run_checkout(100)\n"
        "E   Authorization: Bearer secret_token_should_never_leak\n"
        "=========================== short test summary info ===========================\n"
        "FAILED tests/test_checkout.py::test_vip_discount - AssertionError: assert 85 == 90\n"
        "============================== 1 failed in 0.08s ==============================\n"
    )

    connected_edit = RecentModification("src/app/pricing.py", ("round_cents",), (1, 2))
    evidence = extract_failure_evidence(pytest_log, root=tmp_path, recent_edits=(connected_edit,))
    assert evidence.test_ids == ("tests/test_checkout.py::test_vip_discount",)
    assert "AssertionError" in evidence.exception_types
    frame_paths = [f.path for f in evidence.project_frames]
    assert frame_paths == ["tests/test_checkout.py", "src/app/service.py"]
    assert all(".venv" not in p and "unittest" not in p for p in frame_paths)
    assert any("assert 85 == 90" in line for line in evidence.assertion_diffs)
    assert all("secret_token_should_never_leak" not in line for line in evidence.assertion_diffs)
    assert any("src/app/service.py" in item and "offset=" in item for item in evidence.continuations)
    assert any(
        "src/app/service.py::run_checkout -> src/app/pricing.py::calc_discount -> src/app/pricing.py::round_cents"
        in path
        for path in evidence.call_paths
    )

    unrelated_edit = RecentModification("src/app/pricing.py", ("format_banner",), (7, 8))
    disconnected = extract_failure_evidence(pytest_log, root=tmp_path, recent_edits=(unrelated_edit,))
    assert any("未发现失败栈帧与最近修改" in item for item in disconnected.call_paths)
    rendered = format_failure_evidence(disconnected)
    assert "失败证据摘要：" in rendered and "未发现失败栈帧与最近修改" in rendered


async def test_oversized_failing_command_preserves_middle_failure_evidence_and_read_cap(tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    big_source = project / "big_module.py"
    big_source.write_text("".join(f"VALUE_{idx} = {idx}\n" for idx in range(1, 601)), encoding="utf-8")
    target = project / "calc.py"
    target.write_text("def compute(x):\n    return x - 1\n", encoding="utf-8")
    test_file = project / "test_calc.py"
    test_file.write_text(
        "from calc import compute\n\ndef test_compute():\n    assert compute(3) == 4\n", encoding="utf-8"
    )

    reg = create_default_registry(
        project,
        permission_mode="bypassPermissions",
        load_permissions=False,
        preset="local-small",
    )
    reg.use_session(Session.create(tmp_path / "sessions"))
    wire_bytes = len(
        json.dumps(
            serialize_tools(reg.definitions(), "openai-chat-completions"), ensure_ascii=False, separators=(",", ":")
        ).encode("utf-8")
    )
    std_reg = create_default_registry(project, permission_mode="bypassPermissions", load_permissions=False)
    std_bytes = len(
        json.dumps(
            serialize_tools(std_reg.definitions(), "openai-chat-completions"),
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
    )
    assert std_bytes - wire_bytes == 3_832

    budget_16k = ContextBudget.for_provider(16_384, 2_048, local=True)
    conv = Conversation(_ScriptedProvider(), registry=reg, budget=budget_16k)

    read_res = await reg.execute(ToolCall("r1", "read_file", json.dumps({"path": "big_module.py"})))
    assert not read_res.is_error
    assert read_res.details["lines"] == LOCAL_SMALL_READ_LINES == 250
    assert read_res.details["truncated"] is True and read_res.details["next_offset"] == 251

    emit_script = project / "emit_noisy_failure.py"
    emit_script.write_text(
        "import sys\n"
        "print('NOISE_HEAD_' * 1500)\n"
        "print('______________________________ test_compute ______________________________')\n"
        "print('test_calc.py:4: in test_compute')\n"
        "print('    assert compute(3) == 4')\n"
        "print('calc.py:2: in compute')\n"
        "print('    return x - 1')\n"
        "print('E   AssertionError: assert 2 == 4')\n"
        "print('FAILED test_calc.py::test_compute - AssertionError: assert 2 == 4')\n"
        "print('NOISE_TAIL_' * 1500)\n"
        "sys.exit(1)\n",
        encoding="utf-8",
    )
    py_exe = Path(sys.executable).as_posix()
    cmd_call = ToolCall("c_big", "execute_command", json.dumps({"command": f'"{py_exe}" emit_noisy_failure.py'}))
    cmd_res = await reg.execute(cmd_call)
    assert cmd_res.details.get("budgeted") is True and cmd_res.details.get("persisted")
    assert "失败证据摘要：" in cmd_res.output
    assert "test_calc.py::test_compute" in cmd_res.output
    assert "calc.py:2" in cmd_res.output
    assert "assert 2 == 4" in cmd_res.output

    conv._agent.history.extend(
        [
            Message("user", (ContentBlock("text", "修复 calc.compute 返回值错误"),)),
            Message("assistant", (), tool_calls=(cmd_call,)),
            Message("tool", (), tool_results=(cmd_res,)),
        ]
    )
    draft = build_failure_draft(conv)
    assert "test_calc.py::test_compute" in draft.text
    assert "assert 2 == 4" in draft.text
    assert "emit_noisy_failure.py" in draft.verify_command
    await conv.close()


async def test_edit_file_zero_match_diagnostics_keep_strict_uniqueness_and_semantic_status(tmp_path: Path) -> None:
    target = tmp_path / "worker.py"
    original = (
        "class Worker:\n"
        "    def process(self, items):\n"
        "        cleaned = [x for x in items if x]\n"
        "\n"
        "        total = len(cleaned)\n"
        "        return total + 1\n"
    )
    target.write_text(original, encoding="utf-8")
    reg = create_default_registry(tmp_path, permission_mode="bypassPermissions", load_permissions=False)
    await reg.execute(ToolCall("r0", "read_file", json.dumps({"path": "worker.py"})))

    prefixed = await reg.execute(
        ToolCall(
            "e_prefix",
            "edit_file",
            json.dumps(
                {
                    "path": "worker.py",
                    "old_text": "     5\t        total = len(cleaned)\n     6\t        return total + 1",
                    "new_text": "        return len(cleaned)",
                }
            ),
        )
    )
    assert prefixed.is_error and prefixed.code == "match_count" and prefixed.details["matches"] == 0
    assert prefixed.details["diagnostic"]["kind"] == "line_number_prefix"
    assert "行号" in prefixed.output

    bad_indent = await reg.execute(
        ToolCall(
            "e_indent",
            "edit_file",
            json.dumps(
                {
                    "path": "worker.py",
                    "old_text": "    def process(self, items):\n      cleaned = [x for x in items if x]",
                    "new_text": "    def process(self, items):\n        cleaned = list(items)",
                }
            ),
        )
    )
    assert bad_indent.is_error and bad_indent.code == "match_count"
    assert bad_indent.details["diagnostic"]["kind"] == "indent_mismatch"
    assert "8 个空格" in bad_indent.output and "6 个空格" in bad_indent.output and "read_file" in bad_indent.output

    bad_blank = await reg.execute(
        ToolCall(
            "e_blank",
            "edit_file",
            json.dumps(
                {
                    "path": "worker.py",
                    "old_text": "        cleaned = [x for x in items if x]\n        total = len(cleaned)",
                    "new_text": "        total = len(items)",
                }
            ),
        )
    )
    assert bad_blank.is_error and bad_blank.details["diagnostic"]["kind"] == "blank_line_mismatch"

    near_anchor = diagnose_unmatched_edit(
        original,
        "        total = len(cleaned)\n        return total + 999",
    )
    assert near_anchor.kind == "anchor_mismatch" and near_anchor.line_range == (5, 6)
    assert target.read_text(encoding="utf-8") == original

    ws_only = await reg.execute(
        ToolCall(
            "e_ws",
            "edit_file",
            json.dumps(
                {
                    "path": "worker.py",
                    "old_text": "        return total + 1",
                    "new_text": "        return (total + 1)",
                }
            ),
        )
    )
    assert not ws_only.is_error and ws_only.details["semantic_status"] == "ast_unchanged"

    real_change = await reg.execute(
        ToolCall(
            "e_logic",
            "edit_file",
            json.dumps(
                {
                    "path": "worker.py",
                    "old_text": "        return (total + 1)",
                    "new_text": "        return total",
                }
            ),
        )
    )
    assert not real_change.is_error and real_change.details["semantic_status"] == "logic_changed"
    assert "Worker.process" in real_change.details["changed_symbols"]

    analysis = analyze_modification(
        Path("worker.py"), "def f():\n    return 1\n", "def f():\n    return 1\n", "worker.py", 1, 2
    )
    assert analysis.semantic_status == "no_change"


async def test_no_progress_bounded_exit_and_successful_repair_flow(tmp_path: Path) -> None:
    assert "no_progress" in STOPPED_EARLY
    py_exe = Path(sys.executable).as_posix()

    proj_a = tmp_path / "ast_unchanged_case"
    proj_a.mkdir()
    (proj_a / "mod.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
    reg_a = create_default_registry(
        proj_a, permission_mode="bypassPermissions", load_permissions=False, preset="local-small"
    )
    provider_a = _ScriptedProvider(
        _tool_reply("read_file", "r1", path="mod.py"),
        _tool_reply("edit_file", "e1", path="mod.py", old_text="    return a - b", new_text="    return (a - b)"),
        _tool_reply("edit_file", "e2", path="mod.py", old_text="    return (a - b)", new_text="    return ((a - b))"),
        _text_reply("不应继续"),
    )
    conv_a = Conversation(provider_a, registry=reg_a, budget=ContextBudget.for_provider(16_384, 2_048, local=True))
    events_a = [e async for e in conv_a.reply("修复 add")]
    stopped_a = events_a[-1]
    assert isinstance(stopped_a, RunStopped) and stopped_a.reason == "no_progress"
    assert "未改变可执行代码逻辑" in stopped_a.notice
    assert any(m.synthetic == REMINDER and "未改变可执行代码逻辑" in m.text for m in provider_a.requests[2])
    await conv_a.close()

    proj_std = tmp_path / "standard_comment_refactor_case"
    proj_std.mkdir()
    (proj_std / "mod.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    reg_std = create_default_registry(proj_std, permission_mode="bypassPermissions", load_permissions=False)
    provider_std = _ScriptedProvider(
        _tool_reply("read_file", "r1", path="mod.py"),
        _tool_reply("edit_file", "e1", path="mod.py", old_text="    return a + b", new_text="    return (a + b)"),
        _tool_reply("edit_file", "e2", path="mod.py", old_text="    return (a + b)", new_text="    return ((a + b))"),
        _text_reply("已完成格式整理"),
    )
    conv_std = Conversation(provider_std, registry=reg_std)
    events_std = [e async for e in conv_std.reply("整理表达式括号")]
    assert isinstance(events_std[-1], RunStopped) and events_std[-1].reason == "completed"
    assert not any(m.synthetic == REMINDER for m in conv_std.history)
    await conv_std.close()

    proj_b = tmp_path / "revert_failed_patch_case"
    proj_b.mkdir()
    (proj_b / "calc.py").write_text("def double(x):\n    return x + 1\n", encoding="utf-8")
    (proj_b / "check_calc.py").write_text(
        "from calc import double\nassert double(5) == 10, f'got {double(5)}'\n",
        encoding="utf-8",
    )
    test_cmd_b = f'"{py_exe}" check_calc.py'
    reg_b = create_default_registry(
        proj_b, permission_mode="bypassPermissions", load_permissions=False, preset="local-small"
    )
    provider_b = _ScriptedProvider(
        _tool_reply("read_file", "r1", path="calc.py"),
        _tool_reply("execute_command", "t1", command=test_cmd_b),
        _tool_reply("edit_file", "e1", path="calc.py", old_text="    return x + 1", new_text="    return x + 2"),
        _tool_reply("execute_command", "t2", command=test_cmd_b),
        _tool_reply("edit_file", "e2", path="calc.py", old_text="    return x + 2", new_text="    return x + 1"),
        _tool_reply("edit_file", "e3", path="calc.py", old_text="    return x + 1", new_text="    return x + 2"),
        _text_reply("不应继续"),
    )
    conv_b = Conversation(provider_b, registry=reg_b, budget=ContextBudget.for_provider(16_384, 2_048, local=True))
    events_b = [e async for e in conv_b.reply("修复 double")]
    stopped_b = events_b[-1]
    assert isinstance(stopped_b, RunStopped) and stopped_b.reason == "no_progress"
    assert "已测试失败的代码状态" in stopped_b.notice
    assert "AssertionError" in stopped_b.notice
    await conv_b.close()

    proj_c = tmp_path / "good_repair_case"
    proj_c.mkdir()
    (proj_c / "calc.py").write_text("def double(x):\n    return x + 1\n", encoding="utf-8")
    (proj_c / "check_calc.py").write_text(
        "from calc import double\nassert double(5) == 10\n",
        encoding="utf-8",
    )
    test_cmd_c = f'"{py_exe}" check_calc.py'
    reg_c = create_default_registry(
        proj_c, permission_mode="bypassPermissions", load_permissions=False, preset="local-small"
    )
    provider_c = _ScriptedProvider(
        _tool_reply("execute_command", "t1", command=test_cmd_c),
        _tool_reply("read_file", "r1", path="calc.py"),
        _tool_reply("edit_file", "e1", path="calc.py", old_text="    return x + 1", new_text="    return x * 2"),
        _tool_reply("execute_command", "t2", command=test_cmd_c),
        _text_reply("已修复并通过验证"),
    )
    conv_c = Conversation(provider_c, registry=reg_c, budget=ContextBudget.for_provider(16_384, 2_048, local=True))
    events_c = [e async for e in conv_c.reply("修复 double 并复跑验证")]
    assert isinstance(events_c[-1], RunStopped) and events_c[-1].reason == "completed"
    assert (proj_c / "calc.py").read_text(encoding="utf-8") == "def double(x):\n    return x * 2\n"
    await conv_c.close()


async def test_fake_model_repair_scenarios_unchanged_failure_denial_timeout_and_initial_pass(tmp_path: Path) -> None:
    from mosscode.permissions import parse_rule

    py_exe = Path(sys.executable).as_posix()

    proj_same = tmp_path / "same_failure_epochs"
    proj_same.mkdir()
    (proj_same / "calc.py").write_text(
        "def double(x):\n    return x + 1\n\ndef unused_helper():\n    return 0\n",
        encoding="utf-8",
    )
    (proj_same / "test_calc.py").write_text(
        "from calc import double\n\ndef test_double():\n    assert double(4) == 8\n",
        encoding="utf-8",
    )
    pytest_cmd = f'"{py_exe}" -m pytest -q test_calc.py'
    reg_same = create_default_registry(
        proj_same,
        permission_mode="bypassPermissions",
        load_permissions=False,
        preset="local-small",
    )
    provider_same = _ScriptedProvider(
        _tool_reply("execute_command", "t1", command=pytest_cmd),
        _tool_reply("read_file", "r1", path="calc.py"),
        _tool_reply("edit_file", "e1", path="calc.py", old_text="    return 0", new_text="    return 1"),
        _tool_reply("execute_command", "t2", command=pytest_cmd),
        _tool_reply("edit_file", "e2", path="calc.py", old_text="    return 1", new_text="    return 2"),
        _tool_reply("execute_command", "t3", command=pytest_cmd),
        _text_reply("不应继续"),
    )
    conv_same = Conversation(
        provider_same,
        registry=reg_same,
        budget=ContextBudget.for_provider(16_384, 2_048, local=True),
    )
    events_same = [e async for e in conv_same.reply("修复 test_double")]
    assert isinstance(events_same[-1], RunStopped) and events_same[-1].reason == "no_progress"
    assert "test_calc.py::test_double" in events_same[-1].notice
    await conv_same.close()

    proj_pass = tmp_path / "initial_pass"
    proj_pass.mkdir()
    (proj_pass / "ok.py").write_text("def inc(x):\n    return x + 1\n", encoding="utf-8")
    (proj_pass / "test_ok.py").write_text(
        "from ok import inc\n\ndef test_inc():\n    assert inc(2) == 3\n",
        encoding="utf-8",
    )
    reg_pass = create_default_registry(
        proj_pass,
        permission_mode="bypassPermissions",
        load_permissions=False,
        preset="local-small",
    )
    provider_pass = _ScriptedProvider(
        _tool_reply("execute_command", "t_ok", command=f'"{py_exe}" -m pytest -q test_ok.py'),
        _text_reply("测试初始即通过，无需修改源码。"),
    )
    conv_pass = Conversation(
        provider_pass,
        registry=reg_pass,
        budget=ContextBudget.for_provider(16_384, 2_048, local=True),
    )
    assert "无需修改源码" in await conv_pass.ask("检查 test_ok")
    assert (proj_pass / "ok.py").read_text(encoding="utf-8") == "def inc(x):\n    return x + 1\n"
    await conv_pass.close()

    proj_guard = tmp_path / "guarded_case"
    proj_guard.mkdir()
    (proj_guard / "app.py").write_text("def run():\n    return 1\n", encoding="utf-8")
    (proj_guard / "test_app.py").write_text(
        "from app import run\n\ndef test_run():\n    assert run() == 2\n", encoding="utf-8"
    )
    reg_guard = create_default_registry(
        proj_guard,
        permission_mode="default",
        load_permissions=False,
        preset="local-small",
    )
    reg_guard.permissions.interactive = False
    reg_guard.permissions.session.append(parse_rule("Edit(test_app.py)", "deny"))
    reg_guard.permissions.session.append(parse_rule("Write(test_app.py)", "deny"))

    provider_guard = _ScriptedProvider(
        _tool_reply("read_file", "r_test", path="test_app.py"),
        _tool_reply("write_file", "w_del_test", path="test_app.py", content="def test_run():\n    assert True\n"),
        _tool_reply("read_file", "r_app", path="app.py"),
        _tool_reply("edit_file", "e_app", path="app.py", old_text="    return 1", new_text="    return 2"),
        _tool_reply("execute_command", "t_timeout", command=f'"{py_exe}" -c "import time; time.sleep(5)"', timeout=1),
        _text_reply("编辑与命令被策略或超时阻断，未落地补丁。"),
    )
    conv_guard = Conversation(
        provider_guard,
        registry=reg_guard,
        budget=ContextBudget.for_provider(16_384, 2_048, local=True),
    )
    events_guard = [e async for e in conv_guard.reply("尝试修改并测试")]
    assert isinstance(events_guard[-1], RunStopped) and events_guard[-1].reason == "completed"
    tool_results = [r for m in conv_guard.history if m.role == "tool" for r in m.tool_results]
    codes = {r.call_id: r.code for r in tool_results}
    assert codes["w_del_test"] == "permission_denied"
    assert codes["e_app"] == "approval_required"
    assert codes["t_timeout"] == "approval_required"
    assert (proj_guard / "test_app.py").read_text(encoding="utf-8").endswith("assert run() == 2\n")
    assert (proj_guard / "app.py").read_text(encoding="utf-8") == "def run():\n    return 1\n"
    await conv_guard.close()

    reg_timeout = create_default_registry(
        proj_guard,
        permission_mode="bypassPermissions",
        load_permissions=False,
        preset="local-small",
    )
    timeout_res = await reg_timeout.execute(
        ToolCall(
            "c_to",
            "execute_command",
            json.dumps({"command": f'"{py_exe}" -c "import time; time.sleep(3)"', "timeout": 1}),
        )
    )
    assert timeout_res.is_error and timeout_res.code == "timeout"
