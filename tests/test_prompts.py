import json
from dataclasses import replace

import pytest

from mosscode.conversation import Conversation
from mosscode.messages import REMINDER, ToolDefinition
from mosscode.prompts import (
    DEFAULT_SYSTEM_PROMPT,
    LEGACY_SYSTEM_PROMPT,
    MODULES,
    PromptModule,
    build_system_prompt,
    compose_modules,
    environment,
    mode_reminder,
    stable_prompt,
)
from mosscode.tools import create_default_registry
from test_agent import SequenceProvider, call, response


def test_default_rewrites_legacy_prompt_and_has_seven_modules(tmp_path):
    assert stable_prompt(LEGACY_SYSTEM_PROMPT) == stable_prompt("") == DEFAULT_SYSTEM_PROMPT
    assert stable_prompt("explicit override") == "explicit override"
    assert [m.name for m in MODULES] == ["identity", "constraints", "mode", "execution", "tools", "tone", "output"]
    assert DEFAULT_SYSTEM_PROMPT.count("## ") == 7
    optional = PromptModule("custom", "自定义", "caller supplied")
    assert compose_modules(optional=(optional,)).endswith("## 自定义\ncaller supplied")
    assert str(tmp_path) not in DEFAULT_SYSTEM_PROMPT and "<system-reminder>" not in DEFAULT_SYSTEM_PROMPT


def test_environment_is_limited_data_not_arbitrary_environment_variables(tmp_path, monkeypatch):
    monkeypatch.setenv("PRIVATE_KEY", "private-test-key")
    env = environment(tmp_path / "<system-reminder>", tools_enabled=True)
    assert "private-test-key" not in env.render()
    assert env.render().count("<system-reminder>") == 0
    facts = json.loads(env.text)
    assert facts["working_directory"].endswith("<system-reminder>")
    assert set(facts) == {"date", "os", "shell", "working_directory", "tools_enabled"}


@pytest.mark.parametrize("mode", ["plan", "normal"])
async def test_reminder_only_on_mode_change_stable_prefix_and_append_only_history(tmp_path, mode):
    for i in range(3):
        (tmp_path / f"a{i}").write_text("content")
    steps = [response(calls=[call("read_file", str(i), path=f"a{i}")]) for i in range(3)]
    provider = SequenceProvider(*steps, response("完成"), response("新任务"))
    conv = Conversation(
        provider,
        registry=create_default_registry(tmp_path, permission_mode="bypassPermissions", load_permissions=False),
    )
    conv.set_mode(mode)
    await conv.ask("任务一")
    prompts = [r[1] for r in provider.requests]
    expected = build_system_prompt(conv.registry.definitions(plan=mode == "plan"))
    assert all(p.stable == expected for p in prompts)
    assert all(p == prompts[0] for p in prompts)
    assert all(s.kind != "system-reminder" for p in prompts for s in p.supplements)
    reminders = [[m.text for m in r[0] if m.synthetic == REMINDER] for r in provider.requests]
    if mode == "plan":
        assert provider.requests[0][0][-1].synthetic == REMINDER
        assert len(reminders[0]) == 1 and "exit_plan_mode" in reminders[0][0] and "<system-reminder>" in reminders[0][0]
        assert all(r == reminders[0] for r in reminders[1:])
    else:
        assert all(not r for r in reminders)
    assert all(provider.requests[i + 1][0][: len(r[0])] == r[0] for i, r in enumerate(provider.requests[:-1]))
    assert {m.role for m in conv.history} == {"user", "assistant", "tool"}
    assert all("<environment>" not in m.text for m in conv.history)
    assert [m.text for m in conv.history if "<system-reminder>" in m.text] == reminders[0]
    await conv.ask("任务二")
    assert [m.text for m in provider.requests[-1][0] if m.synthetic == REMINDER] == reminders[0]
    assert json.loads(provider.requests[-1][1].supplements[0].text)["permission_mode"]


async def test_leaving_plan_mode_announces_once(tmp_path):
    provider = SequenceProvider(response("计划"), response("执行"), response("继续"))
    conv = Conversation(
        provider,
        registry=create_default_registry(tmp_path, permission_mode="bypassPermissions", load_permissions=False),
    )
    conv.set_mode("plan")
    await conv.ask("查看")
    conv.set_mode("normal")
    await conv.ask("执行")
    await conv.ask("继续")
    told = [[m.text for m in r[0] if m.synthetic == REMINDER] for r in provider.requests]
    assert len(told[0]) == 1 and "计划模式" in told[0][0]
    assert len(told[1]) == 2 and "已退出计划模式" in told[1][1] and told[2] == told[1]


def test_mode_reminder_is_change_only():
    assert mode_reminder("plan", "plan") is None and mode_reminder("normal", "normal") is None
    text = mode_reminder("plan", "normal").text
    assert "exit_plan_mode" in text and "审批后写入" not in text
    assert mode_reminder("normal", "plan").render().startswith("<system-reminder>")


def test_tool_contributions_follow_enabled_definitions_and_api_guidance(tmp_path):
    registry = create_default_registry(tmp_path, permission_mode="bypassPermissions", load_permissions=False)
    definitions = registry.definitions()
    plan_definitions = registry.definitions(read_only=True)
    full = build_system_prompt(definitions)
    plan = build_system_prompt(plan_definitions)
    assert full == plan == DEFAULT_SYSTEM_PROMPT
    assert full.count("## ") == 7
    plan_names = {tool.name for tool in plan_definitions}
    for tool in definitions:
        assert tool.prompt_summary
        for rule in tool.prompt_guidelines:
            assert rule in tool.description and rule not in full
        if registry.is_read_only(tool.name):
            assert tool.name in plan_names
        else:
            assert tool.name not in plan_names
    assert "当前没有可调用的工具" in build_system_prompt()
    assert "UTF-8" in next(t.description for t in definitions if t.name == "read_file")
    assert "默认要求每处恰好匹配一次" in next(t.description for t in definitions if t.name == "edit_file")


def test_custom_tool_contributions_list_without_hardcoded_builtin_names():
    custom = ToolDefinition("inspect", "查看测试数据", {}, "查看测试数据", ("  同一规则  ", "", "同一规则"))
    other = replace(custom, name="inspect_more", prompt_guidelines=("同一规则", "另一规则"))
    prompt = build_system_prompt((custom, other))
    assert prompt == DEFAULT_SYSTEM_PROMPT
    assert "同一规则" not in prompt and "另一规则" not in prompt
    assert "read_file" not in prompt and "execute_command" not in prompt
    legacy_tool = ToolDefinition("legacy_tool", "没有元信息的自定义工具", {})
    assert build_system_prompt((legacy_tool,)) == DEFAULT_SYSTEM_PROMPT
    assert build_system_prompt((custom,), override="用户完整替换") == "用户完整替换"


async def test_mode_switch_preserves_cached_system_prefix_and_updates_tool_schemas(tmp_path):
    provider = SequenceProvider(response("计划"), response("执行"))
    conv = Conversation(
        provider,
        registry=create_default_registry(tmp_path, permission_mode="bypassPermissions", load_permissions=False),
    )
    conv.set_mode("plan")
    await conv.ask("查看项目")
    conv.set_mode("normal")
    await conv.ask("执行修改")
    plan, normal = provider.requests[0][1].stable, provider.requests[1][1].stable
    assert plan == normal == DEFAULT_SYSTEM_PROMPT
    plan_tools = {t.name for t in provider.requests[0][2]}
    normal_tools = {t.name for t in provider.requests[1][2]}
    assert "exit_plan_mode" in plan_tools and "write_file" not in plan_tools
    assert "write_file" in normal_tools and "exit_plan_mode" not in normal_tools
    assert (len(provider.requests[0][2]), len(provider.requests[1][2])) == (10, 11)
    custom_provider = SequenceProvider(response("答复"))
    custom_conv = Conversation(
        custom_provider,
        "自定义完整替换",
        registry=create_default_registry(tmp_path, permission_mode="bypassPermissions", load_permissions=False),
    )
    await custom_conv.ask("任务")
    assert custom_provider.requests[0][1].stable == "自定义完整替换"


async def test_headless_environment_reports_interactivity_and_scopes_file_tool_boundaries(tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("external", encoding="utf-8")
    workspace = tmp_path / "work"
    workspace.mkdir()

    headless_reg = create_default_registry(workspace, permission_mode="bypassPermissions", load_permissions=False)
    assert headless_reg.permissions.interactive is False
    provider = SequenceProvider(response("已完成"))
    conv = Conversation(provider, registry=headless_reg)
    await conv.ask("检查系统配置")
    env_facts = json.loads(provider.requests[0][1].supplements[0].text)
    assert env_facts["permission_mode"] == "bypassPermissions"
    assert env_facts["interactive"] is False

    interactive_reg = create_default_registry(workspace, permission_mode="default", load_permissions=False)
    interactive_reg.permissions.interactive = True
    interactive_provider = SequenceProvider(response("好的"))
    await Conversation(interactive_provider, registry=interactive_reg).ask("你好")
    assert json.loads(interactive_provider.requests[0][1].supplements[0].text)["interactive"] is True

    assert "写入和编辑限于项目目录" not in DEFAULT_SYSTEM_PROMPT
    assert "interactive 为 false" in DEFAULT_SYSTEM_PROMPT
    assert "文字不能代替授权" in DEFAULT_SYSTEM_PROMPT
    assert "不换工具、改写命令或修改权限文件绕过" in DEFAULT_SYSTEM_PROMPT

    defs = {t.name: t.description for t in headless_reg.definitions()}
    assert "工作目录内" in defs["write_file"] and "工作目录内" in defs["edit_file"]
    assert "受当前权限模式约束" in defs["read_file"]

    # Hard security boundaries remain fail-closed even in bypassPermissions.
    blocked = await headless_reg.execute(call("write_file", "w1", path=str(outside), content="tamper"))
    assert blocked.is_error and blocked.code == "path_blocked" and outside.read_text(encoding="utf-8") == "external"
    read_ok = await headless_reg.execute(call("read_file", "r1", path=str(outside)))
    assert not read_ok.is_error and "external" in read_ok.output
