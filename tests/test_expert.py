"""Expert consultations use the actual SDK and UI, with a network-free transport."""

import asyncio
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import httpx2
import openai
import pytest
from textual.widgets import Input, Static, TextArea

from mosscode.catalog import ModelInfo
from mosscode.config import ProviderConfig, Settings
from mosscode.conversation import Conversation
from mosscode.expert import INSTRUCTIONS, apply_patch, ask_expert, inspect_patch, prepare, rollback_patch
from mosscode.messages import Completed, ContentBlock, Message, ProviderError, ToolCall
from mosscode.permissions import parse_rule
from mosscode.tool_core import ToolFailure
from mosscode.tools import create_default_registry
from mosscode.tui import MossCodeApp
from mosscode.tui_expert import ExpertScreen
from test_conversation import FakeProvider
from test_providers import CASES, SSEBody, chat_frames
from test_tui import send

LOCAL = ProviderConfig(
    "local", "openai-chat-completions", "small", base_url="http://127.0.0.1:8000/v1", auth_type="none"
)
EXPERT = ProviderConfig(
    "consultant",
    "openai-chat-completions",
    "large",
    base_url="https://example.invalid/v1",
    api_key="test-expert-placeholder",
    catalog=ModelInfo("large", "example", 16384, 4096, 1e-6, 2e-6, None, None, False),
)


@pytest.fixture
def wire(monkeypatch):
    requests = []
    replies = []
    client = openai.DefaultAsyncHttpxClient

    async def handler(request):
        requests.append(request)
        return replies.pop(0)

    monkeypatch.setattr(
        openai, "DefaultAsyncHttpxClient", lambda **kw: client(transport=httpx2.MockTransport(handler), **kw)
    )
    return requests, replies


def response(frames):
    return httpx2.Response(200, headers={"content-type": "text/event-stream"}, stream=SSEBody(frames))


def app_for(local=LOCAL, provider=None, registry=None):
    provider = provider or FakeProvider()
    provider.config = local
    return MossCodeApp(Conversation(provider, registry=registry), local.name, settings=Settings((local, EXPERT)))


@pytest.mark.parametrize("protocol,cls,frames,path", CASES)
async def test_only_approved_text_reaches_expert_and_usage_is_separate(wire, protocol, cls, frames, path):
    requests, replies = wire
    replies.append(response(frames()))
    conversation = Conversation(FakeProvider(), "private project instructions")
    _ = [event async for event in conversation.reply("private context")]
    original = conversation.history
    advice = await ask_expert(conversation, prepare(replace(EXPERT, protocol=protocol), "why @private.py?"))
    assert len(requests) == 1
    body = json.loads(requests[0].content)
    assert "private context" not in str(body) and "private project" not in str(body)
    assert "why @private.py?" in str(body) and INSTRUCTIONS in str(body)
    assert "tools" not in body and "prompt_cache_key" not in body
    assert advice.text == "你好"
    assert advice.cost == pytest.approx(26e-6)
    assert conversation.total_usage.cost_usd == advice.cost
    assert conversation.total_usage.side_requests == 1
    assert conversation.run_budget.used_requests == 2
    assert conversation.history == original


@pytest.mark.parametrize("status", [307, 429, 500])
async def test_no_redirect_retry_or_leaked_server_error(wire, status):
    requests, replies = wire
    replies.append(
        httpx2.Response(
            status, headers={"location": "https://other.invalid/v1"}, json={"error": {"message": "private error"}}
        )
    )
    conv = Conversation(FakeProvider())
    request = prepare(EXPERT, "hello")
    with pytest.raises(ProviderError, match="未自动重试") as error:
        await ask_expert(conv, request)
    assert "private error" not in str(error.value)
    assert conv.expert_cost_unknown and conv.total_usage.missing_cost == 1
    with pytest.raises(ProviderError, match="费用未知"):
        await ask_expert(conv, request)
    assert len(requests) == 1


@pytest.mark.parametrize("text", [" ", "a" * 8193, "password=not_a_real_password", "Bearer dummy", "\u202etest"])
def test_unshareable_question_is_rejected(text):
    with pytest.raises(ValueError):
        prepare(EXPERT, text)


def test_no_unknown_pricing_or_cleartext():
    for target in (
        replace(EXPERT, catalog=None),
        replace(EXPERT, base_url="http://example.invalid"),
        replace(EXPERT, base_url="https://example.invalid/?key=unsafe"),
    ):
        with pytest.raises(ValueError):
            prepare(target, "hello")


async def enter_expert(app, pilot):
    await send(app, pilot, "/expert")
    await pilot.press("enter")
    await pilot.pause()
    assert isinstance(app.screen, ExpertScreen)
    return app.screen


async def test_preview_edit_and_escape_never_dispatch(wire):
    app = app_for()
    async with app.run_test(size=(105, 31)) as pilot:
        screen = await enter_expert(app, pilot)
        await pilot.press("h", "i", "ctrl+y", "ctrl+p")
        assert screen.phase == "preview" and screen.request.question == "hi"
        await pilot.click("#expert-edit")
        await pilot.press("ctrl+y", "escape")
        assert app.screen is app.default_screen
        assert not app.conversation.history and not wire[0]


async def test_one_approval_one_request_then_separate_local_continuation(wire):
    requests, replies = wire
    replies.append(response(chat_frames()))
    app = app_for()
    async with app.run_test(size=(105, 31)) as pilot:
        screen = await enter_expert(app, pilot)
        screen.query_one(TextArea).text = "explain @example.py"
        await pilot.press("ctrl+p", "ctrl+y", "ctrl+y")
        await pilot.pause()
        assert screen.phase == "result" and len(requests) == 1
        assert not app.conversation.history
        await pilot.press("ctrl+l")
        await pilot.pause()
        assert app.conversation.provider_config is LOCAL
        assert len(app.conversation.provider.requests) == 1
        assert "你好" in app.conversation.provider.requests[0][0].text
        assert len(requests) == 1


async def test_unavailable_for_remote_sessions_or_offline_workspace(wire):
    for local in (EXPERT, LOCAL):
        app = app_for(local)
        if local is LOCAL:
            app.settings = replace(app.settings, sandbox=replace(app.settings.sandbox, network="none"))
        async with app.run_test() as pilot:
            await send(app, pilot, "/expert")
            assert not app.query_one("#model-panel").display
            assert not app.conversation.history
    assert not wire[0]


async def test_expert_budget_exhaustion_blocks_before_dispatch(wire):
    conv = Conversation(FakeProvider(), run_budget={"requests": 1})
    conv.run_budget.enter()
    with pytest.raises(ProviderError, match="预算"):
        await ask_expert(conv, prepare(EXPERT, "question"))
    assert not wire[0] and conv.total_usage.requests == 0


async def test_missing_usage_stops_additional_consultations(wire):
    chunks = chat_frames()
    wire[1].append(response(chunks[:-2] + chunks[-1:]))
    conv = Conversation(FakeProvider())
    result = await ask_expert(conv, prepare(EXPERT, "question"))
    assert result.cost is None and conv.expert_cost_unknown
    assert conv.run_budget.unknown and conv.total_usage.missing_cost == 1


async def test_cancellation_closes_stream_and_records_unknown_cost(wire):
    body = SSEBody([], hold=True)
    wire[1].append(httpx2.Response(200, headers={"content-type": "text/event-stream"}, stream=body))
    conv = Conversation(FakeProvider())
    task = asyncio.create_task(ask_expert(conv, prepare(EXPERT, "question")))
    await asyncio.wait_for(body.waiting.wait(), timeout=5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert body.closed and conv.expert_cost_unknown
    assert conv.total_usage.requests == 1 and len(wire[0]) == 1


@pytest.mark.parametrize("mode", ["acceptEdits", "plan"])
async def test_local_model_applies_advice_using_normal_file_tools(wire, tmp_path, mode):
    path = tmp_path / "calc.py"
    path.write_text("def add(a, b): return a - b\n", encoding="utf-8")
    wire[1].append(response(chat_frames(parts=("Use a + b.",))))

    class LocalRepair(FakeProvider):
        async def stream(self, messages, system, tools=(), *, allow_tools=True):
            self.requests.append(tuple(messages))
            assert "Use a + b." in messages[0].text
            step = len(self.requests)
            if step == 3:
                yield Completed(Message("assistant", (ContentBlock("text", "done"),)), "stop")
                return
            args = {"path": "calc.py"}
            if step == 2:
                assert "return a - b" in messages[-1].tool_results[0].output
                args.update(old_text="a - b", new_text="a + b")
            call = ToolCall(str(step), "read_file" if step == 1 else "edit_file", json.dumps(args))
            yield Completed(Message("assistant", (), tool_calls=(call,)), "tool_calls")

    registry = create_default_registry(tmp_path, permission_mode=mode, load_permissions=False)
    app = app_for(provider=LocalRepair(), registry=registry)
    async with app.run_test(size=(100, 30)) as pilot:
        screen = await enter_expert(app, pilot)
        screen.query_one(TextArea).text = "addition fails"
        await pilot.press("ctrl+p", "ctrl+y")
        await pilot.pause()
        assert "a - b" in path.read_text(encoding="utf-8")
        await pilot.press("ctrl+l")
        await asyncio.wait_for(app._reply_task, timeout=5)
        assert len(app.conversation.provider.requests) == 3
        assert len(wire[0]) == 1 and registry.permissions.mode == mode
        expected = "a + b" if mode == "acceptEdits" else "a - b"
        assert path.read_text(encoding="utf-8") == f"def add(a, b): return {expected}\n"


def _patch_block(path: str, old: str, new: str) -> str:
    return f"{path}\n```python\n<<<<<<< SEARCH\n{old}\n=======\n{new}\n>>>>>>> REPLACE\n```"


async def _wait_phase(screen: ExpertScreen, pilot, expected: str, *, attempts: int = 80) -> None:
    for _ in range(attempts):
        if screen.phase == expected:
            return
        await pilot.pause(0.05)
    assert screen.phase == expected


async def test_structured_patch_preview_apply_verify_and_rollback_in_tui(wire, tmp_path):
    target = tmp_path / "calc.py"
    original = "def add(a, b):\n    return a - b\n"
    target.write_text(original, encoding="utf-8")
    (tmp_path / "test_calc.py").write_text(
        "from calc import add\n\ndef test_add():\n    assert add(2, 3) == 5\n",
        encoding="utf-8",
    )
    reply = "运算符写反了，按以下块替换：\n\n" + _patch_block("calc.py", "    return a - b", "    return a + b")
    wire[1].append(response(chat_frames(parts=(reply,))))

    registry = create_default_registry(tmp_path, permission_mode="acceptEdits", load_permissions=False)
    app = app_for(registry=registry)
    py_exe = sys.executable.replace("\\", "/")
    verify_cmd = f'"{py_exe}" -c "import calc; assert calc.add(2, 3) == 5; print(\'VERIFY_OK\')"'

    async with app.run_test(size=(105, 34)) as pilot:
        screen = await enter_expert(app, pilot)
        assert "已填 0 / 8,192 字节" in str(screen.query_one("#expert-help", Static).render())
        screen.query_one(TextArea).text = "calc.add returns difference"
        await pilot.pause()
        assert "已填 27 / 8,192 字节" in str(screen.query_one("#expert-help", Static).render())

        await pilot.press("ctrl+p")
        await pilot.pause()
        assert screen.phase == "preview" and screen.request is not None
        info_preview = str(screen.query_one("#expert-info", Static).render())
        assert "载荷：27 / 8,192 字节" in info_preview and INSTRUCTIONS not in info_preview
        await pilot.press("ctrl+d")
        await pilot.pause()
        assert INSTRUCTIONS in str(screen.query_one("#expert-info", Static).render())

        await pilot.press("ctrl+y")
        await _wait_phase(screen, pilot, "result")

        # Previewing a structured patch never writes to disk before explicit Ctrl+A confirmation.
        assert target.read_text(encoding="utf-8") == original
        assert screen.advice is not None and screen.advice.patch.ok
        assert "calc.py (+1 -1)" in str(screen.query_one("#expert-info", Static).render())
        diff_rendered = str(screen.query_one("#expert-diff", Static).render())
        assert "-    return a - b" in diff_rendered
        assert "+    return a + b" in diff_rendered
        # Clean prose pane strips duplicate SEARCH/REPLACE boilerplate unless Ctrl+D toggles raw view.
        assert "运算符写反了" in screen.query_one(TextArea).text
        assert "<<<<<<< SEARCH" not in screen.query_one(TextArea).text
        await pilot.press("ctrl+d")
        await pilot.pause()
        assert "<<<<<<< SEARCH" in screen.query_one(TextArea).text

        await pilot.press("ctrl+a")
        await _wait_phase(screen, pilot, "applied")
        assert target.read_text(encoding="utf-8") == "def add(a, b):\n    return a + b\n"
        # Applied state keeps both the colored diff and the expert's verification prose visible before Ctrl+T.
        assert "+    return a + b" in str(screen.query_one("#expert-diff", Static).render())
        assert "运算符写反了" in screen.query_one(TextArea).text

        # Independent local verification runs only user-entered command and never sends extra expert requests.
        screen.query_one("#expert-verify", Input).value = verify_cmd
        await pilot.press("ctrl+t")
        await _wait_phase(screen, pilot, "applied", attempts=300)
        assert screen.verification is not None and screen.verification.exit_code == 0
        assert "VERIFY_OK" in screen.query_one(TextArea).text
        assert "✓ 本机复验通过" in str(screen.query_one("#expert-info", Static).render())

        # Deterministic rollback restores exact pre-apply bytes.
        await pilot.press("ctrl+z")
        await _wait_phase(screen, pilot, "result")
        assert target.read_text(encoding="utf-8") == original
        assert os.path.samestat(screen.advice.patch.changes[0].metadata, target.stat())

        # Re-apply and close with Esc: patch stays applied without invoking the local LLM.
        await pilot.press("ctrl+a")
        await _wait_phase(screen, pilot, "applied")
        await pilot.press("escape")
        await pilot.pause()
        assert app.screen is app.default_screen
        assert target.read_text(encoding="utf-8") == "def add(a, b):\n    return a + b\n"
        assert len(wire[0]) == 1
        assert len(app.conversation.provider.requests) == 0


def test_payload_bounded_cost_preview_avoids_whole_window_false_alarm():
    large_window_expert = replace(
        EXPERT,
        catalog=ModelInfo("gpt-6.1-terra", "openai", 922_000, 128_000, 1e-6, 5e-6, 5e-8, 1.25e-6, True),
    )
    req = prepare(large_window_expert, "x" * 2169)
    assert req.question_bytes == 2169
    assert 0 < req.typical_cost <= req.ceiling < 0.03
    assert req.whole_window_ceiling > 1.0


def test_invalid_patches_are_rejected_without_touching_files(tmp_path):
    target = tmp_path / "mod.py"
    original = "def compute(x):\n    value = x + 1\n    return value\n"
    target.write_text(original, encoding="utf-8")
    registry = create_default_registry(tmp_path, permission_mode="acceptEdits", load_permissions=False)

    cases = [
        ("no_change", _patch_block("mod.py", "    value = x + 1", "    value = x + 1")),
        (
            "ast_unchanged",
            _patch_block("mod.py", "    value = x + 1", "    # comment only, logic unchanged\n    value = x + 1"),
        ),
        ("syntax_error", _patch_block("mod.py", "    value = x + 1", "    if value = x + 1:")),
        ("match_count", _patch_block("mod.py", "    missing_line = 0", "    missing_line = 1")),
        ("invalid_patch", "mod.py\n<<<<<<< SEARCH\n    value = x + 1\n======="),
        ("not_found", _patch_block("nonexistent.py", "a = 1", "a = 2")),
    ]
    for expected_code, text in cases:
        plan = inspect_patch(registry, text)
        assert plan.has_blocks and not plan.ok, f"expected {expected_code} rejection"
        assert plan.code == expected_code
        assert target.read_text(encoding="utf-8") == original


async def test_structured_patch_respects_plan_mode_protected_files_and_workspace_boundary(wire, tmp_path):
    target = tmp_path / "calc.py"
    original = "def f():\n    return 1\n"
    target.write_text(original, encoding="utf-8")
    protected = tmp_path / ".mosscode" / "permissions.yaml"
    protected.parent.mkdir(parents=True)
    protected.write_text("mode: default\n", encoding="utf-8")

    # 1. Plan mode blocks structured patch inspection and TUI Ctrl+A application.
    plan_reg = create_default_registry(tmp_path, permission_mode="plan", load_permissions=False)
    reply = _patch_block("calc.py", "    return 1", "    return 2")
    wire[1].append(response(chat_frames(parts=(reply,))))
    app = app_for(registry=plan_reg)
    async with app.run_test(size=(100, 30)) as pilot:
        screen = await enter_expert(app, pilot)
        screen.query_one(TextArea).text = "update return"
        await pilot.press("ctrl+p", "ctrl+y")
        await _wait_phase(screen, pilot, "result")
        assert screen.advice is not None and not screen.advice.patch.ok
        assert screen.advice.patch.code == "plan_blocked"
        await pilot.press("ctrl+a", "escape")
        await pilot.pause()
    assert target.read_text(encoding="utf-8") == original

    # 2. Protected files, outside paths, and explicit deny rules are rejected fail-closed.
    edit_reg = create_default_registry(tmp_path, permission_mode="acceptEdits", load_permissions=False)
    prot_plan = inspect_patch(
        edit_reg, _patch_block(".mosscode/permissions.yaml", "mode: default", "mode: bypassPermissions")
    )
    assert not prot_plan.ok and prot_plan.code == "policy_protected"

    outside_plan = inspect_patch(edit_reg, _patch_block("../escape.py", "x = 1", "x = 2"))
    assert not outside_plan.ok

    edit_reg.permissions.session.append(parse_rule("Edit(calc.py)", "deny"))
    denied_plan = inspect_patch(edit_reg, reply)
    assert not denied_plan.ok and denied_plan.code == "permission_denied"
    assert target.read_text(encoding="utf-8") == original


async def test_multi_file_atomic_apply_and_toctou_guards(tmp_path):
    file_a = tmp_path / "a.py"
    file_b = tmp_path / "b.py"
    file_a.write_text("def a():\n    return 1\n", encoding="utf-8")
    file_b.write_text("def b():\n    return 2\n", encoding="utf-8")
    registry = create_default_registry(tmp_path, permission_mode="acceptEdits", load_permissions=False)

    multi_text = (
        _patch_block("a.py", "    return 1", "    return 10")
        + "\n\n"
        + _patch_block("b.py", "    return 2", "    return 20")
    )

    # Stale preview guard: if b.py changes after preview, apply_patch leaves BOTH a.py and b.py untouched.
    stale_plan = inspect_patch(registry, multi_text)
    assert stale_plan.ok and len(stale_plan.changes) == 2
    file_b.write_text("def b():\n    return 999\n", encoding="utf-8")
    with pytest.raises(ToolFailure) as stale_err:
        await apply_patch(registry, stale_plan)
    assert stale_err.value.code == "stale_preview"
    assert file_a.read_text(encoding="utf-8") == "def a():\n    return 1\n"

    # Fresh multi-file apply + stale rollback guard + clean rollback.
    file_b.write_text("def b():\n    return 2\n", encoding="utf-8")
    fresh_plan = inspect_patch(registry, multi_text)
    applied = await apply_patch(registry, fresh_plan)
    assert file_a.read_text(encoding="utf-8") == "def a():\n    return 10\n"
    assert file_b.read_text(encoding="utf-8") == "def b():\n    return 20\n"

    # External edit after apply blocks destructive rollback.
    file_a.write_text("def a():\n    return 100\n", encoding="utf-8")
    with pytest.raises(ToolFailure) as rb_err:
        await rollback_patch(registry, applied)
    assert rb_err.value.code == "stale_rollback"
    assert file_a.read_text(encoding="utf-8") == "def a():\n    return 100\n"
    assert file_b.read_text(encoding="utf-8") == "def b():\n    return 20\n"

    # Restoring expected post-apply content allows clean multi-file rollback.
    file_a.write_text("def a():\n    return 10\n", encoding="utf-8")
    await rollback_patch(registry, applied)
    assert file_a.read_text(encoding="utf-8") == "def a():\n    return 1\n"
    assert file_b.read_text(encoding="utf-8") == "def b():\n    return 2\n"


@pytest.mark.parametrize(
    "undo, code, dirty",
    [(False, "partial_write_unrecovered", "a.py"), (True, "partial_rollback_unrecovered", "b.py")],
)
async def test_partial_patch_failure_reports_unrecovered_files(tmp_path, monkeypatch, undo, code, dirty):
    from mosscode import expert

    registry = create_default_registry(tmp_path, permission_mode="acceptEdits", load_permissions=False)
    names = ("a.py", "b.py")
    for name in names:
        (tmp_path / name).write_text("x = 1\n", encoding="utf-8")
    plan = inspect_patch(registry, "\n".join(_patch_block(name, "x = 1", "x = 2") for name in names))
    assert plan.ok
    applied = await apply_patch(registry, plan) if undo else None
    write = expert.atomic_write
    attempts = []

    def fail_after_first(path, content, **options):
        attempts.append(path.name)
        if len(attempts) > 1:
            raise OSError("disk full")
        return write(path, content, **options)

    monkeypatch.setattr(expert, "atomic_write", fail_after_first)
    with pytest.raises(ToolFailure, match="disk full") as error:
        if applied is None:
            await apply_patch(registry, plan)
        else:
            await rollback_patch(registry, applied)
    assert attempts == [dirty, "a.py" if undo else "b.py", dirty]
    assert error.value.code == code
    assert error.value.details["dirty_files"] == (dirty,)
    assert dirty in str(error.value)
    assert [(tmp_path / name).read_text(encoding="utf-8") for name in names] == ["x = 2\n", "x = 1\n"]


@pytest.mark.parametrize(
    "undo, code, touched",
    [(False, "partial_write_unrecovered", "a.py"), (True, "partial_rollback_unrecovered", "b.py")],
)
async def test_partial_patch_compensation_does_not_clobber_concurrent_external_edit(
    tmp_path, monkeypatch, undo, code, touched
):
    from mosscode import expert

    registry = create_default_registry(tmp_path, permission_mode="acceptEdits", load_permissions=False)
    names = ("a.py", "b.py")
    for name in names:
        (tmp_path / name).write_text("x = 1\n", encoding="utf-8")
    plan = inspect_patch(registry, "\n".join(_patch_block(name, "x = 1", "x = 2") for name in names))
    assert plan.ok
    applied = await apply_patch(registry, plan) if undo else None
    write = expert.atomic_write
    attempts = []

    def fail_second_after_external_edit(path, content, **options):
        attempts.append(path.name)
        if len(attempts) == 2:
            (tmp_path / touched).write_text("x = 99\n", encoding="utf-8")
            raise OSError("disk full")
        return write(path, content, **options)

    monkeypatch.setattr(expert, "atomic_write", fail_second_after_external_edit)
    with pytest.raises(ToolFailure, match="disk full") as error:
        if applied is None:
            await apply_patch(registry, plan)
        else:
            await rollback_patch(registry, applied)
    assert error.value.code == code
    assert error.value.details["dirty_files"] == (touched,)
    assert (tmp_path / touched).read_text(encoding="utf-8") == "x = 99\n"


@pytest.mark.parametrize("undo", [False, True])
@pytest.mark.parametrize("conflict", ["next", "both", "binary", "compensation"])
async def test_staged_patch_rechecks_each_target_and_protects_concurrent_saves(tmp_path, monkeypatch, undo, conflict):
    registry = create_default_registry(tmp_path, permission_mode="acceptEdits", load_permissions=False)
    files = [tmp_path / name for name in ("a.py", "b.py")]
    for path in files:
        path.write_bytes(b"x = 1\r\ny = 2\n")
    plan = inspect_patch(registry, "\n".join(_patch_block(f.name, "x = 1", "x = 2") for f in files))
    assert plan.ok
    old, new = b"x = 1\r\ny = 2\n", b"x = 2\r\ny = 2\n"
    assert all((c.before_bytes, c.after_bytes) == (old, new) for c in plan.changes)
    applied = await apply_patch(registry, plan) if undo else None
    first, second = reversed(files) if undo else files
    original, written = (new, old) if undo else (old, new)
    binary = b"\xff\xfe\x00"
    external = b"x = 99\n"
    staged = 0
    chmod = os.chmod

    def during_stage(path, mode, **options):
        nonlocal staged
        chmod(path, mode, **options)
        if isinstance(path, int) or Path(path).parent != tmp_path or not Path(path).name.startswith(".mosscode-"):
            return
        staged += 1
        if staged == 2:
            assert first.read_bytes() == written
            if conflict in ("next", "both"):
                editor.submit(second.write_bytes, external).result(timeout=5)
            if conflict in ("binary", "both"):
                editor.submit(first.write_bytes, binary).result(timeout=5)
            if conflict in ("binary", "compensation"):
                raise OSError("disk full")
        if staged == 3 and conflict == "compensation":
            editor.submit(first.write_bytes, binary).result(timeout=5)

    with ThreadPoolExecutor(max_workers=1) as editor:
        monkeypatch.setattr(os, "chmod", during_stage)
        with pytest.raises(ToolFailure) as failure:
            if applied is None:
                await apply_patch(registry, plan)
            else:
                await rollback_patch(registry, applied)
    assert failure.value.code == ("partial_rollback_unrecovered" if undo else "partial_write_unrecovered")
    dirty = {second.name} if conflict in ("next", "both") else set()
    if conflict != "next":
        dirty.add(first.name)
    assert set(failure.value.details["dirty_files"]) == dirty
    assert first.read_bytes() == (original if conflict == "next" else binary)
    assert second.read_bytes() == (external if conflict in ("next", "both") else original)
    assert not list(tmp_path.glob(".mosscode-*"))


@pytest.mark.parametrize("undo", [False, True])
@pytest.mark.parametrize("compensating", [False, True])
@pytest.mark.parametrize("replace_inode", [False, True])
async def test_save_after_final_validation_survives_real_file_exchange(
    tmp_path, monkeypatch, undo, compensating, replace_inode
):
    from mosscode.tools import files

    registry = create_default_registry(tmp_path, permission_mode="acceptEdits", load_permissions=False)
    paths = [tmp_path / name for name in ("a.py", "b.py")]
    for path in paths:
        path.write_bytes(b"x = 1\n")
    plan = inspect_patch(registry, "\n".join(_patch_block(f.name, "x = 1", "x = 2") for f in paths))
    applied = await apply_patch(registry, plan) if undo else None
    first, second = reversed(paths) if undo else paths
    original = b"x = 2\n" if undo else b"x = 1\n"
    external = b"\xff\xfe\x00" if compensating else b"x = 99\n"
    exchange = files._exchange_files
    calls = []

    def save():
        saved = tmp_path / "save" if replace_inode else first
        saved.write_bytes(external)
        if replace_inode:
            saved.replace(first)

    def interleave(staged, target):
        calls.append(target)
        if compensating and target == second:
            raise OSError("disk full")
        if len(calls) == (3 if compensating else 1):
            assert target == first
            editor.submit(save).result(timeout=5)
        return exchange(staged, target)

    with ThreadPoolExecutor(max_workers=1) as editor:
        monkeypatch.setattr(files, "_exchange_files", interleave)
        with pytest.raises(ToolFailure) as failure:
            if applied is None:
                await apply_patch(registry, plan)
            else:
                await rollback_patch(registry, applied)
    if compensating:
        assert failure.value.code == ("partial_rollback_unrecovered" if undo else "partial_write_unrecovered")
        assert calls == [first, second, first, first]
    else:
        assert failure.value.code == ("stale_rollback" if undo else "stale_preview")
        assert calls == [first, first]
    assert failure.value.details["dirty_files"] == (first.name,)
    assert first.read_bytes() == external and second.read_bytes() == original
    assert not list(tmp_path.glob(".mosscode-*"))


@pytest.mark.parametrize("undo", [False, True])
async def test_two_external_saves_during_exchange_keep_latest_and_report_other_copy(tmp_path, monkeypatch, undo):
    from mosscode.tools import files

    registry = create_default_registry(tmp_path, permission_mode="acceptEdits", load_permissions=False)
    target = tmp_path / "a.py"
    target.write_bytes(b"x = 1\n")
    plan = inspect_patch(registry, _patch_block(target.name, "x = 1", "x = 2"))
    applied = await apply_patch(registry, plan) if undo else None
    exchange = files._exchange_files
    first, latest = b"\xff\xfe\x00", b"x = 99\n"

    def interleave(staged, path):
        editor.submit(path.write_bytes, first).result(timeout=5)
        displaced = exchange(staged, path)
        editor.submit(path.write_bytes, latest).result(timeout=5)
        return displaced

    with ThreadPoolExecutor(max_workers=1) as editor:
        monkeypatch.setattr(files, "_exchange_files", interleave)
        with pytest.raises(ToolFailure) as failure:
            if applied is None:
                await apply_patch(registry, plan)
            else:
                await rollback_patch(registry, applied)
    assert failure.value.code == ("partial_rollback_unrecovered" if undo else "partial_write_unrecovered")
    assert failure.value.details["dirty_files"] == (target.name,)
    (preserved,) = failure.value.details["recovery_files"]
    assert preserved in str(failure.value)
    assert target.read_bytes() == latest
    assert (tmp_path / preserved).read_bytes() == first
    assert list(tmp_path.glob(".mosscode-*")) == [tmp_path / preserved]


@pytest.mark.parametrize("undo", [False, True])
@pytest.mark.parametrize("change", ["binary", "newline", "same_content_replacement"])
async def test_first_conflicting_target_is_reported_without_writing(tmp_path, undo, change):
    registry = create_default_registry(tmp_path, permission_mode="acceptEdits", load_permissions=False)
    path = tmp_path / "a.py"
    path.write_bytes(b"x = 1\r\n")
    plan = inspect_patch(registry, _patch_block(path.name, "x = 1", "x = 2"))
    applied = await apply_patch(registry, plan) if undo else None
    if change == "same_content_replacement":
        saved = tmp_path / "saved"
        saved.write_bytes(path.read_bytes())
        saved.replace(path)
    else:
        path.write_bytes(b"\xff\xfe\x00" if change == "binary" else path.read_bytes().replace(b"\r\n", b"\n"))
    expected = path.read_bytes()
    with pytest.raises(ToolFailure) as failure:
        if applied is None:
            await apply_patch(registry, plan)
        else:
            await rollback_patch(registry, applied)
    assert failure.value.code == ("stale_rollback" if undo else "stale_preview")
    assert failure.value.details["dirty_files"] == (path.name,)
    assert path.read_bytes() == expected


async def test_concurrent_registries_cannot_both_commit_the_same_preview(tmp_path):
    path = tmp_path / "a.py"
    path.write_bytes(b"x = 1\n")
    registries = [
        create_default_registry(tmp_path, permission_mode="acceptEdits", load_permissions=False) for _ in range(2)
    ]
    plans = [inspect_patch(reg, _patch_block(path.name, "x = 1", f"x = {n}")) for n, reg in enumerate(registries, 2)]
    results = await asyncio.gather(
        *(apply_patch(reg, plan) for reg, plan in zip(registries, plans)), return_exceptions=True
    )
    (failure,) = [result for result in results if isinstance(result, ToolFailure)]
    assert failure.code == "stale_preview"
    (winner,) = [result for result in results if not isinstance(result, Exception)]
    assert path.read_bytes() == winner.changes[0].after_bytes


@pytest.mark.parametrize("conflict", [False, True])
async def test_cancelled_post_hook_reverts_every_unchanged_file_and_reports_conflicts(tmp_path, conflict):
    registry = create_default_registry(tmp_path, permission_mode="acceptEdits", load_permissions=False)
    paths = [tmp_path / name for name in ("a.py", "b.py")]
    for path in paths:
        path.write_bytes(b"x = 1\r\n")
    plan = inspect_patch(registry, "\n".join(_patch_block(f.name, "x = 1", "x = 2") for f in paths))

    async def cancel_after_write(event):
        assert all(path.read_bytes() == b"x = 2\r\n" for path in paths)
        if conflict:
            paths[-1].write_bytes(b"\xff\xfe\x00")
        asyncio.current_task().cancel()
        await asyncio.sleep(0)

    registry.hooks = SimpleNamespace(
        wants=lambda event: event == "post_tool_use",
        make_tool_event=lambda *args, **kwargs: args[0],
        fire=cancel_after_write,
    )
    with pytest.raises(asyncio.CancelledError) as cancelled:
        await asyncio.create_task(apply_patch(registry, plan))
    failure = cancelled.value.__cause__
    assert isinstance(failure, ToolFailure)
    assert paths[0].read_bytes() == b"x = 1\r\n"
    if conflict:
        assert failure.code == "partial_write_unrecovered"
        assert failure.details["dirty_files"] == ("b.py",)
        assert paths[1].read_bytes() == b"\xff\xfe\x00"
    else:
        assert failure.details["rolled_back"]
        assert paths[1].read_bytes() == b"x = 1\r\n"


@pytest.mark.parametrize(
    "before, after, changed",
    [
        ('{"enabled": true}', '{"enabled": 1}', True),
        ('{"nested": [false]}', '{"nested": [0]}', True),
        ('{"x": 1}', '{"x": 1.0}', True),
        ('{"a": 1, "b": true}', '{\n  "b": true,\n  "a": 1\n}', False),
    ],
)
def test_json_patch_preserves_value_types_and_ignores_formatting(tmp_path, before, after, changed):
    registry = create_default_registry(tmp_path, permission_mode="acceptEdits", load_permissions=False)
    (tmp_path / "data.json").write_text(before + "\n", encoding="utf-8")
    plan = inspect_patch(registry, _patch_block("data.json", before, after))
    assert plan.ok is changed
    if not changed:
        assert plan.code == "no_change"


@pytest.mark.parametrize("undo", [False, True])
@pytest.mark.parametrize("stale", [False, True])
async def test_expert_screen_keeps_patch_failure_visible_until_closed(monkeypatch, tmp_path, undo, stale):
    from unittest.mock import AsyncMock

    from mosscode.expert import Advice

    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    registry = create_default_registry(tmp_path, permission_mode="acceptEdits", load_permissions=False)
    text = _patch_block("a.py", "x = 1", "x = 2")
    plan = inspect_patch(registry, text)
    applied = await apply_patch(registry, plan) if undo else None
    operation = "rollback_patch" if undo else "apply_patch"
    code = "partial_rollback_unrecovered" if undo else "partial_write_unrecovered"
    message = "disk full，未恢复 a.py，请检查工作区。"
    if stale:
        code = "stale_rollback" if undo else "stale_preview"
        message = "a.py 已被修改，未覆盖。"
    failure = ToolFailure(code, message, dirty_files=("a.py",))
    monkeypatch.setattr(f"mosscode.tui_expert.{operation}", AsyncMock(side_effect=failure))
    app = app_for(registry=registry)
    async with app.run_test(size=(105, 34)) as pilot:
        screen = await enter_expert(app, pilot)
        screen.advice = Advice(text, None, plan)
        screen.applied = applied
        if undo:
            await screen._undo()
        else:
            await screen._apply()
        await pilot.press("ctrl+d", "ctrl+a", "ctrl+z", "ctrl+l")
        await pilot.pause()
        info = str(screen.query_one("#expert-info", Static).render())
        assert message in info and "文件未修改" not in info
        assert screen.applied_note == message and screen.applied is applied
        assert screen.phase == "error"


async def test_ctrl_g_failure_draft_and_mention_argument_stay_explicit_and_redacted(wire, tmp_path):
    from mosscode.messages import ToolResult

    calc = tmp_path / "calc.py"
    calc.write_text("def add(a, b):\n    return a - b\n\ndef mul(a, b):\n    return a * b\n", encoding="utf-8")
    blocked = tmp_path / "blocked.py"
    blocked.write_text("TOP_SECRET_MARKER = 42\n", encoding="utf-8")

    registry = create_default_registry(tmp_path, permission_mode="acceptEdits", load_permissions=False)
    registry.permissions.session.append(parse_rule("Read(blocked.py)", "deny"))
    app = app_for(registry=registry)

    # Seed a realistic failed local turn in conversation history.
    call = ToolCall("c1", "execute_command", json.dumps({"command": "pytest -q tests/test_calc.py"}))
    err_out = "AssertionError: assert -1 == 5\nAuthorization: Bearer dummy_should_be_stripped\n1 failed"
    app.conversation._agent.history.extend(
        [
            Message("user", (ContentBlock("text", "修复 calc.add 减法错误"),)),
            Message("assistant", (), tool_calls=(call,)),
            Message(
                "tool",
                (),
                tool_results=(ToolResult("c1", "execute_command", err_out, details={"exit_code": 1}),),
            ),
        ]
    )

    async with app.run_test(size=(105, 34)) as pilot:
        # 1. Plain /expert opens empty (never silently attaches session history), Ctrl+G fills sanitized draft.
        screen = await enter_expert(app, pilot)
        assert screen.query_one(TextArea).text == ""
        await pilot.press("ctrl+g")
        await pilot.pause()
        draft_text = screen.query_one(TextArea).text
        assert "修复 calc.add 减法错误" in draft_text
        assert "pytest -q tests/test_calc.py" in draft_text
        assert "AssertionError: assert -1 == 5" in draft_text
        assert "dummy_should_be_stripped" not in draft_text
        assert screen.query_one("#expert-verify", Input).value == "pytest -q tests/test_calc.py"
        await pilot.press("escape")
        await pilot.pause()

        # 2. /expert with @file:start-end expands clean raw lines without line-number prefixes, while obeying deny rules.
        await send(app, pilot, "/expert 检查加法 @calc.py:1-2 @blocked.py")
        await pilot.press("enter")
        await pilot.pause(0.1)
        assert isinstance(app.screen, ExpertScreen)
        screen2 = app.screen
        expanded = screen2.query_one(TextArea).text
        assert "def add(a, b):\n    return a - b" in expanded
        assert "\tdef add" not in expanded
        assert "TOP_SECRET_MARKER" not in expanded
        await pilot.press("escape")
        await pilot.pause()

    assert not wire[0]


async def test_tui_local_small_no_progress_guides_to_expert_ctrl_g_patch_closed_loop(wire, tmp_path):
    from pathlib import Path

    from mosscode.context import ContextBudget
    from mosscode.tools import LOCAL_SMALL_TOOLS

    calc = tmp_path / "calc.py"
    calc.write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
    test_calc = tmp_path / "test_calc.py"
    test_calc.write_text("from calc import add\n\ndef test_add():\n    assert add(2, 3) == 5\n", encoding="utf-8")

    local_cfg = ProviderConfig(
        "local",
        "openai-chat-completions",
        "qwen3-4b",
        base_url="http://127.0.0.1:8080/v1",
        auth_type="none",
        context_window=16_384,
        max_output_tokens=2_048,
        explicit_limits=("context_window", "max_output_tokens"),
    )
    py_exe = Path(sys.executable).as_posix()
    pytest_cmd = f'"{py_exe}" -m pytest -q test_calc.py'

    class StuckLocalProvider:
        def __init__(self):
            self.config = local_cfg
            self.step = 0

        async def stream(self, messages, system, tools=(), *, allow_tools=True, max_output_tokens=None):
            self.step += 1
            if self.step == 1:
                c = ToolCall("s1", "execute_command", json.dumps({"command": pytest_cmd}))
                yield Completed(Message("assistant", (), tool_calls=(c,)), "tool_use")
            elif self.step == 2:
                c = ToolCall("s2", "read_file", json.dumps({"path": "calc.py"}))
                yield Completed(Message("assistant", (), tool_calls=(c,)), "tool_use")
            elif self.step == 3:
                c = ToolCall(
                    "s3",
                    "edit_file",
                    json.dumps({"path": "calc.py", "old_text": "    return a - b", "new_text": "    return (a - b)"}),
                )
                yield Completed(Message("assistant", (), tool_calls=(c,)), "tool_use")
            elif self.step == 4:
                c = ToolCall(
                    "s4",
                    "edit_file",
                    json.dumps(
                        {"path": "calc.py", "old_text": "    return (a - b)", "new_text": "    return ((a - b))"}
                    ),
                )
                yield Completed(Message("assistant", (), tool_calls=(c,)), "tool_use")
            else:
                yield Completed(Message("assistant", (ContentBlock("text", "已确认专家补丁修复通过。"),)), "stop")

        async def close(self):
            return None

    reg = create_default_registry(
        tmp_path,
        permission_mode="bypassPermissions",
        load_permissions=False,
        preset="local-small",
    )
    settings = Settings((local_cfg, EXPERT), "local", preset="local-small")
    conv = Conversation(
        StuckLocalProvider(),
        registry=reg,
        budget=ContextBudget.for_provider(16_384, 2_048, local=True),
        provider_configs=settings.providers,
        preset="local-small",
    )
    app = MossCodeApp(conv, "local", settings=settings, model=local_cfg.model)

    expert_reply = "使用加法运算符替换减法：\n\n" + _patch_block("calc.py", "    return ((a - b))", "    return a + b")
    wire[1].append(response(chat_frames(parts=(expert_reply,))))

    async with app.run_test(size=(110, 36)) as pilot:
        assert conv.registry.names() == LOCAL_SMALL_TOOLS
        assert "local-small" in app._banner_label()

        await send(app, pilot, "修复 test_add")
        await app._reply_task
        await pilot.pause()

        rendered_notes = "\n".join(str(w.render()) for w in app.query(".local-note"))
        assert "无有效进展" in rendered_notes
        assert "/expert" in rendered_notes and "Ctrl+G" in rendered_notes

        screen = await enter_expert(app, pilot)
        await pilot.press("ctrl+g")
        await pilot.pause()
        assert "test_calc.py::test_add" in screen.query_one(TextArea).text
        assert screen.query_one("#expert-verify", Input).value == pytest_cmd

        await pilot.press("ctrl+p", "ctrl+y")
        await _wait_phase(screen, pilot, "result")
        assert screen.advice is not None and screen.advice.patch.ok

        await pilot.press("ctrl+a")
        await _wait_phase(screen, pilot, "applied")
        assert calc.read_text(encoding="utf-8") == "def add(a, b):\n    return a + b\n"

        await pilot.press("ctrl+t")
        await _wait_phase(screen, pilot, "applied", attempts=300)
        assert screen.verification is not None and screen.verification.exit_code == 0

        await pilot.press("ctrl+l")
        await pilot.pause(0.1)
        if app._reply_task is not None:
            await app._reply_task
        await pilot.pause()

    assert len(wire[0]) == 1
    assert conv.history[-1].text == "已确认专家补丁修复通过。"


def test_handoff_helpers_strip_expanded_source_blocks_and_bound_payload():
    from mosscode.expert import advice_handoff, applied_handoff
    from mosscode.user_command import CommandRun

    short = advice_handoff("修复 add 函数", "把 a - b 改为 a + b")
    assert "问题：修复 add 函数" in short and "外部建议：把 a - b 改为 a + b" in short

    expanded_question = (
        "问题描述：\n修复折扣计算\n\n最近报错：\nassert -5982 == 37.98"
        "\n\n相关源码：\ncatalog.py\n```\n" + ("SKU_LINE = ('garden', 42.0)\n" * 240) + "```"
    )
    handoff = advice_handoff(expanded_question, "将 garden 折扣从 15 改为 0.15")
    assert "修复折扣计算" in handoff
    assert "SKU_LINE" not in handoff
    assert len(handoff.encode("utf-8")) < 5_500

    applied = applied_handoff(
        expanded_question,
        "- 'garden': 15\n+ 'garden': 0.15",
        CommandRun("pytest -q", "1 passed", 0, None),
    )
    assert "SKU_LINE" not in applied
    assert "退出码 0" in applied


async def test_apply_and_rollback_patch_invalidate_same_second_same_size_pyc(tmp_path):
    import py_compile
    import subprocess
    from pathlib import Path

    mod = tmp_path / "calc.py"
    mod.write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
    compiled = Path(py_compile.compile(str(mod), doraise=True))
    assert compiled.is_file()

    registry = create_default_registry(tmp_path, permission_mode="acceptEdits", load_permissions=False)
    plan = inspect_patch(registry, _patch_block("calc.py", "    return a - b", "    return a + b"))
    assert plan.ok
    applied = await apply_patch(registry, plan)
    assert not compiled.exists()

    check_run = subprocess.run(
        [sys.executable, "-c", "import calc; assert calc.add(2, 3) == 5"],
        cwd=tmp_path,
        check=False,
    )
    assert check_run.returncode == 0
    assert compiled.is_file()

    await rollback_patch(registry, applied)
    assert not compiled.exists()
