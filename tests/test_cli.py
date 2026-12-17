import sys
from pathlib import Path

import pytest

from mosscode import cli
from mosscode.config import ProviderConfig, Settings
from test_conversation import FakeProvider


def setup_cli(monkeypatch, args, *, multiple=True, selection="second", default="first"):
    from mosscode.mcp_config import MCPSettings

    monkeypatch.setattr(cli, "load_mcp_settings", lambda root, **options: MCPSettings())
    configs = (
        ProviderConfig("first", "anthropic-messages", "model-a"),
        ProviderConfig("second", "openai-chat-completions", "model-b"),
    )
    settings = Settings(configs if multiple else configs[:1], default)
    provider = FakeProvider()
    calls = {"selection": 0, "created": [], "chat": []}

    class Picker:
        def __init__(self, loaded):
            assert loaded is settings

        def run(self, *, inline, mouse):
            assert inline is True
            assert mouse is False
            calls["selection"] += 1
            return None if selection is None else settings.select(selection)

    class Chat:
        def __init__(self, conversation, name, **kwargs):
            calls["chat"].append(name)

        def run(self, *, inline, inline_no_clear, mouse):
            assert inline is True
            assert inline_no_clear is True
            assert mouse is False

    def create(config):
        calls["created"].append(config.name)
        return provider

    monkeypatch.setattr(sys, "argv", ["mosscode", *args])
    monkeypatch.setattr(cli, "find_config", lambda: Path("config.yaml"))
    monkeypatch.setattr(cli, "load_settings", lambda path: settings)
    monkeypatch.setattr(cli, "ProviderSelectApp", Picker)
    monkeypatch.setattr(cli, "MossCodeApp", Chat)
    monkeypatch.setattr(cli, "create_provider", create)
    return provider, calls


@pytest.mark.parametrize(
    "multiple,args,default,expected,pickers",
    [
        (False, [], None, "first", 0),
        (True, [], None, "second", 1),
        (True, [], "second", "second", 0),
        (True, ["--provider", "first"], "second", "first", 0),
        (True, ["--provider", "first"], None, "first", 0),
    ],
)
def test_interactive_startup_uses_selected_configuration(monkeypatch, multiple, args, default, expected, pickers):
    _, calls = setup_cli(monkeypatch, args, multiple=multiple, default=default)
    cli.main()
    assert calls["selection"] == pickers
    assert calls["created"] == [expected]
    assert calls["chat"][0] == expected


def test_cancelled_selection_creates_no_client_or_conversation(monkeypatch):
    _, calls = setup_cli(monkeypatch, [], selection=None, default=None)
    cli.main()
    assert calls["selection"] == 1
    assert calls["created"] == []
    assert calls["chat"] == []


@pytest.mark.parametrize("default", ["first", None])
def test_headless_prompt_uses_default_and_closes_provider(monkeypatch, capsys, default):
    provider, calls = setup_cli(monkeypatch, ["--prompt", "hello"], default=default)
    cli.main()
    assert calls["selection"] == 0
    assert calls["chat"] == []
    assert calls["created"] == ["first"]
    assert capsys.readouterr().out == "partial\n"
    assert provider.closed


def test_headless_usage_is_separate_from_response(monkeypatch, capsys):
    provider, _ = setup_cli(monkeypatch, ["--prompt", "hello", "--show-usage"])
    cli.main()
    captured = capsys.readouterr()
    assert captured.out == "partial\n"
    assert "缓存读 未提供 / 写 未提供" in captured.err
    assert "<environment>" not in captured.out + captured.err
    assert provider.closed


def test_listing_does_not_open_selector_or_client(monkeypatch, capsys):
    _, calls = setup_cli(monkeypatch, ["--list-providers"])
    cli.main()
    assert "second: openai-chat-completions / model-b" in capsys.readouterr().out
    assert calls == {"selection": 0, "created": [], "chat": []}


def test_unknown_explicit_provider_fails_without_opening_selector(monkeypatch, capsys):
    _, calls = setup_cli(monkeypatch, ["--provider", "missing"])
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 1
    assert "未知 Provider：missing" in capsys.readouterr().err
    assert calls == {"selection": 0, "created": [], "chat": []}


def test_local_small_cli_headless_and_entry_guards(monkeypatch, tmp_path, capsys):
    from mosscode.messages import Completed, ContentBlock, Delta, Message, Usage
    from mosscode.tools import LOCAL_SMALL_TOOLS

    monkeypatch.chdir(tmp_path)
    cloud_cfg = ProviderConfig(
        "cloud",
        "openai-responses",
        "gpt-5.6",
        api_key="test-cloud-placeholder",
        context_window=200_000,
        max_output_tokens=8_192,
    )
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
    local_settings = Settings((cloud_cfg, local_cfg), "local")
    seen_tools: list[tuple[str, ...]] = []
    launched_tui: list[object] = []

    class RecordingProvider:
        closed = False

        def __init__(self, cfg=local_cfg):
            self.config = cfg

        async def stream(self, messages, system, tools=(), *, allow_tools=True, max_output_tokens=None):
            seen_tools.append(tuple(t.name for t in tools))
            yield Delta("text", "ok")
            yield Completed(Message("assistant", (ContentBlock("text", "ok"),)), "end_turn", Usage(100, 10))

        async def close(self):
            self.closed = True

    class FakeTuiApp:
        def __init__(self, conversation, name, **kwargs):
            launched_tui.append((conversation, name, kwargs))

        def run(self, **kwargs):
            return None

    monkeypatch.setattr(cli, "find_config", lambda: tmp_path / "config.yaml")
    monkeypatch.setattr(cli, "load_settings", lambda path: local_settings)
    monkeypatch.setattr(cli, "create_provider", lambda cfg: RecordingProvider(cfg))
    monkeypatch.setattr(cli, "MossCodeApp", FakeTuiApp)

    cli.main(["--prompt", "check tools", "--preset", "local-small"])
    assert capsys.readouterr().out == "ok\n"
    assert seen_tools == [LOCAL_SMALL_TOOLS]

    cli.main(["--preset", "local-small"])
    assert len(launched_tui) == 1
    tui_conv, tui_name, _ = launched_tui[0]
    assert tui_name == "local" and tui_conv.preset == "local-small"
    assert tui_conv.registry.names() == LOCAL_SMALL_TOOLS
    assert tuple(p.name for p in tui_conv.provider_configs) == ("cloud", "local")
    assert tui_conv.unavailable() is None

    with pytest.raises(SystemExit) as exc:
        cli.main(["--prompt", "hi", "--provider", "cloud", "--preset", "local-small"])
    assert exc.value.code == 1
    assert "本机回环地址" in capsys.readouterr().err


async def test_local_small_conversation_guards(tmp_path):
    from mosscode.agents import AgentCatalog
    from mosscode.messages import Completed, ContentBlock, Message, ProviderError, Usage
    from mosscode.runtime_factory import assemble_headless_runtime
    from mosscode.skills import SkillCatalog
    from mosscode.tools import LOCAL_SMALL_TOOLS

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
    local_8b_cfg = ProviderConfig(
        "local8b",
        "openai-chat-completions",
        "qwen3-8b",
        base_url="http://127.0.0.1:8080/v1",
        auth_type="none",
        context_window=32_768,
        max_output_tokens=2_048,
        explicit_limits=("context_window", "max_output_tokens"),
    )
    remote_cfg = ProviderConfig(
        "cloud",
        "openai-responses",
        "gpt-5.6",
        api_key="test-cloud-placeholder",
        context_window=200_000,
        max_output_tokens=8_192,
    )
    local_settings = Settings((local_cfg, local_8b_cfg, remote_cfg), "local")

    class RecordingProvider:
        def __init__(self, cfg=None):
            self.config = cfg

        async def stream(self, messages, system, tools=(), *, allow_tools=True, max_output_tokens=None):
            yield Completed(Message("assistant", (ContentBlock("text", "ok"),)), "end_turn", Usage(100, 10))

        async def close(self):
            return None

    runtime = assemble_headless_runtime(
        tmp_path,
        local_settings,
        local_cfg,
        preset="local-small",
        home=tmp_path / "home",
        load_permissions=False,
        provider_factory=lambda cfg: RecordingProvider(cfg),
    )
    conv = runtime.conversation
    try:
        await conv.start()
        conv.use_skills(SkillCatalog.load(tmp_path, tmp_path / "home"))
        conv.use_agents(AgentCatalog.load(tmp_path, tmp_path / "home"))
        assert conv.registry.names() == LOCAL_SMALL_TOOLS
        assert tuple(d.name for d in conv.offered_definitions()) == LOCAL_SMALL_TOOLS
        assert conv.unavailable() is None

        await conv.set_provider(
            RecordingProvider(local_8b_cfg),
            local_8b_cfg.budget(),
            ("local8b", local_8b_cfg.protocol, local_8b_cfg.model),
        )
        assert conv.budget.window == 32_768

        with pytest.raises(ProviderError, match="/expert"):
            await conv.set_provider(RecordingProvider(remote_cfg), remote_cfg.budget())
        with pytest.raises(ProviderError, match="/expert"):
            await conv.set_provider(RecordingProvider(None))
        with pytest.raises(ProviderError, match="未启用 Skill"):
            conv.prepare_skill("test")
    finally:
        await conv.close()
