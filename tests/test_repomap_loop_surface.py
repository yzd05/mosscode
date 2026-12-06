"""Surface integration tests for repo_map permissions, TUI approval/views, and ACP events."""

from __future__ import annotations

import asyncio
import types
from pathlib import Path

import pytest
from pydantic import Field
from textual.widgets import Static

from mosscode.acp.events import AcpEventMapper, tool_kind, tool_locations, tool_title
from mosscode.conversation import Conversation
from mosscode.messages import ContentBlock, Message, ToolCall
from mosscode.permissions import ApprovalRequest, Operation, PermissionConfigError, PermissionPolicy, parse_rule
from mosscode.tools import create_default_registry
from mosscode.tools.base import Params, Tool
from mosscode.tui import MossCodeApp
from mosscode.tui_views import describe_call, resumed_rows
from test_agent import SequenceProvider, call, response
from test_permission_tui import wait_approval
from test_tui import send


class _FallbackRepoMapParams(Params):
    path: str = "."
    focus_files: list[str] = Field(default_factory=list, max_length=30)
    query: str = Field(default="", max_length=400)
    max_tokens: int = Field(default=2000, ge=256, le=8000)


class _FallbackRepoMapTool(Tool):
    name = "repo_map"
    description = "Generate workspace code map."
    params_model = _FallbackRepoMapParams
    read_only = True
    plan_allowed = True

    async def execute(self, params: _FallbackRepoMapParams) -> tuple[str, dict]:
        return f"{params.path}/:\n  [L1-L10] def sample():", {"path": params.path}


class _FallbackReadOutlineParams(Params):
    path: str
    offset: int = 1
    limit: int = 2000
    outline: bool = False
    symbol: str = ""


def _ensure_repomap_tool(registry):
    tool = registry.get("repo_map")
    if tool is None:
        tool = _FallbackRepoMapTool(registry.permissions.root)
        registry.register(tool)
    return tool


async def test_repomap_permission_alias_inside_outside_and_deny_rules(tmp_path):
    project = tmp_path / "project"
    outside = tmp_path / "outside"
    project.mkdir()
    outside.mkdir()

    rule_rel = parse_rule("RepoMap(secrets/**)", "deny")
    assert rule_rel.tool == "repo_map" and rule_rel.action == "deny"
    rule_abs = parse_rule(f"RepoMap({outside.resolve().as_posix()}/**)", "allow")
    assert rule_abs.tool == "repo_map" and rule_abs.action == "allow"
    with pytest.raises(PermissionConfigError):
        parse_rule("RepoMap(../escape)", "allow")

    policy = PermissionPolicy(project, mode="default", load=False)
    reg = create_default_registry(project, permissions=policy)
    tool = _ensure_repomap_tool(reg)

    for mode in ("default", "acceptEdits", "plan"):
        policy.set_mode(mode)
        res = await reg.execute(call("repo_map", path=".", query="AgentLoop"))
        assert not res.is_error, (mode, res.output)

    policy.set_mode("default")
    (project / "secrets").mkdir()
    policy.layers[2] = (parse_rule("RepoMap(secrets/**)", "deny"),)
    denied = await reg.execute(call("repo_map", path="secrets"))
    assert denied.code == "permission_denied"

    op_out = policy.operation(
        tool,
        tool.validate_arguments({"path": "../outside", "query": "token", "focus_files": ["a.py"], "max_tokens": 1024}),
    )
    assert op_out.outside is True
    assert "项目目录之外" in op_out.preview
    assert "查询：token" in op_out.preview
    assert "聚焦文件：a.py" in op_out.preview
    assert "预算：1024 Token" in op_out.preview

    blocked_headless = await reg.execute(call("repo_map", path="../outside"))
    assert blocked_headless.code == "approval_required"

    policy.set_mode("bypassPermissions")
    allowed_bypass = await reg.execute(call("repo_map", path="../outside"))
    assert not allowed_bypass.is_error


def test_read_file_outline_and_symbol_permission_previews(tmp_path):
    policy = PermissionPolicy(tmp_path, mode="default", load=False)
    fake_read = types.SimpleNamespace(name="read_file", read_only=True, plan_allowed=True, permission_kind=None)
    op_outline = policy.operation(fake_read, _FallbackReadOutlineParams(path="../ext.py", outline=True))
    assert op_outline.outside is True and "读取 AST 符号大纲。" in op_outline.preview
    op_symbol = policy.operation(fake_read, _FallbackReadOutlineParams(path="../ext.py", symbol="Foo.bar"))
    assert op_symbol.outside is True and "读取符号：Foo.bar" in op_symbol.preview


async def test_tui_approval_card_renders_repomap_label(tmp_path):
    project = tmp_path / "project"
    outside = tmp_path / "outside"
    project.mkdir()
    outside.mkdir()
    policy = PermissionPolicy(project, mode="default", load=False)
    reg = create_default_registry(project, permissions=policy)
    _ensure_repomap_tool(reg)

    provider = SequenceProvider(
        response(calls=[call("repo_map", "rm1", path="../outside", query="auth")]),
        response("代码地图读取完成"),
    )
    conv = Conversation(provider, registry=reg)
    app = MossCodeApp(conv, "fake", model="fake-model")
    async with app.run_test(size=(100, 30)) as pilot:
        await send(app, pilot, "查看外部目录结构")
        await wait_approval(app, pilot)
        detail_text = str(app.query_one("#approval-detail", Static).render())
        assert "需要授权 · 生成代码地图" in detail_text
        assert "查询：auth" in detail_text
        await pilot.press("enter")
        await asyncio.wait_for(app._reply_task, 3)


def test_tui_views_and_acp_events_format_repomap_and_read_modes(tmp_path):
    assert describe_call(ToolCall("c1", "repo_map", '{"path":"src","query":"verify","focus_files":["a.py","b.py"]}'))[
        :2
    ] == ("RepoMap", "src · verify · 聚焦 2 个文件")
    assert describe_call(ToolCall("c2", "read_file", '{"path":"src/app.py","outline":true}'))[:2] == (
        "Read",
        "读取大纲 src/app.py",
    )
    assert describe_call(ToolCall("c3", "read_file", '{"path":"src/app.py","symbol":"App.run"}'))[:2] == (
        "Read",
        "读取符号 src/app.py · App.run",
    )
    assert describe_call(ToolCall("c4", "read_file", '{"path":"src/app.py"}'))[:2] == ("Read", "src/app.py")

    loop_msg = Message(
        role="user",
        content=[ContentBlock(kind="text", text="[定时任务 t1 · 每 5 分钟 · 第 1 次]\n检查构建")],
        synthetic="loop",
    )
    rows = resumed_rows([loop_msg])
    assert len(rows) == 1 and "⏰ [定时任务 t1 · 每 5 分钟 · 第 1 次]" in str(rows[0])

    assert tool_kind("repo_map") == "search"
    assert (
        tool_title("repo_map", {"path": "src", "query": "verify", "focus_files": ["a.py"]}, tmp_path)
        == "生成代码地图 src · verify · 聚焦 1 个文件"
    )
    assert tool_title("read_file", {"path": "src/app.py", "outline": True}, tmp_path) == "读取大纲 src/app.py"
    assert (
        tool_title("read_file", {"path": "src/app.py", "symbol": "App.run"}, tmp_path)
        == "读取符号 src/app.py · App.run"
    )
    assert tool_title("read_file", {"path": "src/app.py"}, tmp_path) == "读取 src/app.py"

    locs = tool_locations("repo_map", {}, tmp_path)
    assert locs is not None and Path(locs[0].path) == tmp_path.resolve()

    mapper = AcpEventMapper(tmp_path)
    req = ApprovalRequest(
        "r1",
        "call1",
        Operation("repo_map", (tmp_path.parent / "other").as_posix(), preview="查询：auth", outside=True),
        "读取项目目录之外的路径需要确认。",
    )
    upd = mapper.approval_tool_call_update(req)
    assert upd.kind == "search" and "生成代码地图" in (upd.title or "")
