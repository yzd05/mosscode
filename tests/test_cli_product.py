"""The moss command, setup and doctor."""

import asyncio
import io
import os
import subprocess
import sys
from importlib.metadata import version
from pathlib import Path

import pytest
import yaml

from mosscode import cli, doctor, launcher
from mosscode.catalog import encode, save, slim
from mosscode.config import ConfigError, find_config, load_settings, render_config
from mosscode.conversation import Conversation
from mosscode.setup import Wizard, run_setup, setup, user_config
from mosscode.tui import MossCodeApp
from test_cli import setup_cli
from test_conversation import FakeProvider
from waiting import until


def modules_after(code: str) -> str:
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


@pytest.mark.parametrize("flag", ["--version", "-v"])
def test_version_prints_the_installed_version(capsys, flag):
    with pytest.raises(SystemExit) as exit:
        launcher.main([flag])
    assert exit.value.code == 0
    assert capsys.readouterr().out == f"mosscode {version('mosscode')}\n"


def test_help_lists_subcommands_and_examples(capsys):
    with pytest.raises(SystemExit):
        launcher.main(["--help"])
    out = capsys.readouterr().out
    for text in ("setup", "doctor", "moss -p", "moss -c", "PROMPT", "moss -- doctor"):
        assert text in out


def test_launcher_loads_no_interface_or_sdk():
    loaded = modules_after(
        "import sys\nfrom mosscode import launcher\n"
        "try:\n    launcher.main(['--version'])\nexcept SystemExit:\n    pass\n"
        "print([m for m in ('textual', 'anthropic', 'openai', 'mosscode.cli', 'mosscode.tui') if m in sys.modules])"
    )
    assert loaded.splitlines()[-1] == "[]"


@pytest.mark.parametrize(
    "protocol,loaded,absent",
    [
        ("openai-chat-completions", "openai", "anthropic"),
        ("openai-responses", "openai", "anthropic"),
        ("anthropic-messages", "anthropic", "openai"),
    ],
)
def test_a_provider_imports_only_its_sdk(protocol, loaded, absent):
    out = modules_after(
        "import sys\nfrom mosscode.config import ProviderConfig\nfrom mosscode.providers import create_provider\n"
        f"create_provider(ProviderConfig('p', {protocol!r}, 'm', api_key='k'))\n"
        f"print({loaded!r} in sys.modules, {absent!r} in sys.modules)"
    )
    assert out == "True False"


def test_arguments_positional_prompt_and_print_mode():
    args = launcher.parse_arguments(["解释入口"])
    assert args.initial == "解释入口" and args.prompt is None
    args = launcher.parse_arguments(["-p", "任务"])
    assert args.prompt == "任务" and args.initial is None
    args = launcher.parse_arguments(["任务", "-p"])
    assert args.prompt == "任务" and args.initial is None
    assert launcher.parse_arguments(["--", "doctor"]).initial == "doctor"


@pytest.mark.parametrize(
    "argv",
    [
        ["-p", "a", "b"],
        ["hi", "--resume"],
        ["--output-format", "json", "hi"],
        ["-c", "--resume", "id"],
        ["--team-dir", "x"],
    ],
)
def test_argument_mistakes_exit_with_2(argv, capsys):
    with pytest.raises(SystemExit) as exit:
        launcher.parse_arguments(argv)
    assert exit.value.code == 2


class Terminal(io.StringIO):
    def isatty(self):
        return True


def test_piped_input_follows_the_task():
    assert launcher.with_stdin("解释", io.StringIO("Traceback\nline 2\n")) == "解释\n\nTraceback\nline 2"
    assert launcher.with_stdin("", io.StringIO("只有管道\n")) == "只有管道"
    assert launcher.with_stdin("任务", io.StringIO("\n  \n")) == "任务"
    assert launcher.with_stdin("任务", Terminal("不读取")) == "任务"


def test_main_appends_stdin_and_hands_over(monkeypatch):
    seen = []
    monkeypatch.setattr(sys, "stdin", io.StringIO("piped"))
    monkeypatch.setattr(cli, "run", seen.append)
    launcher.main(["-p", "任务"])
    assert seen[0].prompt == "任务\n\npiped"


def test_main_needs_a_task_and_a_terminal(monkeypatch, capsys):
    monkeypatch.setattr(cli, "run", lambda args: pytest.fail("must not start"))
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    with pytest.raises(SystemExit) as exit:
        launcher.main(["-p"])
    assert exit.value.code == 2 and "-p 需要任务" in capsys.readouterr().err
    monkeypatch.setattr(sys, "stdin", io.StringIO("not a terminal"))
    with pytest.raises(SystemExit) as exit:
        launcher.main([])
    assert exit.value.code == 2 and "交互界面需要终端" in capsys.readouterr().err


def test_subcommands_are_dispatched_before_parsing(capsys):
    with pytest.raises(SystemExit) as exit:
        launcher.main(["doctor", "--help"])
    assert exit.value.code == 0 and "moss doctor" in capsys.readouterr().out


def test_cli_passes_the_initial_prompt(monkeypatch):
    setup_cli(monkeypatch, ["列出文件"], multiple=False)
    seen = {}

    class Chat:
        def __init__(self, conversation, name, **kwargs):
            seen.update(kwargs)

        def run(self, **kwargs):
            pass

    monkeypatch.setattr(cli, "MossCodeApp", Chat)
    cli.main()
    assert seen["initial_prompt"] == "列出文件"


async def test_initial_prompt_is_sent_once_started():
    provider = FakeProvider()
    app = MossCodeApp(Conversation(provider), "test", initial_prompt="列出文件")
    async with app.run_test():
        await until(lambda: app._reply_task is not None)
        await asyncio.wait_for(app._reply_task, 5)
        assert provider.requests[0][-1].text == "列出文件"
        assert app._initial_prompt is None


class NoVault:
    """No system credential manager: the wizard offers the environment variable and the typed key."""

    def problem(self):
        return "没有可用的系统凭据管理器"


def wizard(answers, *, secret=None, environ=None, vault=None):
    answers, out = iter(answers), []

    def read(question):
        out.append(question)
        answer = next(answers)
        if isinstance(answer, BaseException):
            raise answer
        return answer

    return Wizard(
        read=read,
        secret=secret or (lambda question: pytest.fail("no secret asked")),
        write=out.append,
        environ=environ or {},
        vault=vault or NoVault(),
    ), out


def test_setup_writes_an_environment_variable_config(tmp_path):
    w, out = wizard(
        ["2", "2", "9", "1", "ftp://x", "", "claude-model", "abc", "200k", "", "", ""],
        environ={"ANTHROPIC_API_KEY": "set"},
    )
    assert setup(tmp_path, w) == "ready"
    settings = load_settings(user_config(tmp_path))
    provider = settings.providers[0]
    assert settings.default_provider == "claude"
    assert (provider.protocol, provider.model, provider.base_url) == ("anthropic-messages", "claude-model", None)
    assert provider.api_key_env == "ANTHROPIC_API_KEY" and provider.api_key is None
    assert provider.context_window == 200000
    assert any("请输入 1–3" in str(line) for line in out)


def test_setup_names_a_compatible_service_after_its_host(tmp_path):
    w, out = wizard(["2", "2", "3", "https://api.deepseek.com", "deepseek-chat", "", "", "", ""])
    assert setup(tmp_path, w) == "written"
    provider = load_settings(user_config(tmp_path)).providers[0]
    assert (provider.name, provider.api_key_env) == ("deepseek", "DEEPSEEK_API_KEY")
    expected_env_hint = "SetEnvironmentVariable" if os.name == "nt" else "export DEEPSEEK_API_KEY="
    assert any(expected_env_hint in str(line) for line in out)
    asked = out.index("2/5 服务地址 base_url（回车使用官方地址 https://api.openai.com/v1）：")
    assert any("your-gateway.example" in str(line) or "兼容服务与中转站" in str(line) for line in out[:asked])
    assert (
        run_setup(tmp_path / "other", wizard(["2", "2", "3", "https://api.deepseek.com", "m", "", "", "", ""])[0])
        is None
    )


def test_setup_with_a_typed_key_never_shows_it(tmp_path):
    secret = "sk-test-do-not-show-123"
    w, out = wizard(["2", "2", "2", "", "gpt-model", "", "2", ""], secret=lambda question: secret)
    assert run_setup(tmp_path, w) == user_config(tmp_path)
    shown = "\n".join(map(str, out))
    assert secret not in shown and "明文" in shown and "已设置" in shown
    assert "服务地址 官方地址 https://api.openai.com/v1" in shown
    assert load_settings(user_config(tmp_path)).providers[0].credential() == secret


def test_setup_never_overwrites_and_writes_nothing_when_left(tmp_path):
    path = user_config(tmp_path)
    w, _ = wizard(["2", "2", "1", "", KeyboardInterrupt()])
    assert setup(tmp_path, w) == "cancelled" and not path.exists()
    w, _ = wizard(["2", "2", "1", "", "m", "", "", "", "n"])
    assert setup(tmp_path, w) == "cancelled" and not path.exists()
    path.parent.mkdir(parents=True)
    path.write_text("mine", encoding="utf-8")
    w, out = wizard([])
    assert setup(tmp_path, w) == "exists"
    assert path.read_text(encoding="utf-8") == "mine" and str(path) in out[0]


def test_setup_command_needs_a_terminal(monkeypatch, capsys):
    from mosscode import setup as module

    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    assert module.main([]) == 2
    assert "终端" in capsys.readouterr().err


def test_render_config_is_valid_yaml_with_a_default(tmp_path):
    text = render_config({"name": "p", "protocol": "openai-responses", "model": "m", "api_key_env": "K"})
    assert text.startswith("# MossCode") and yaml.safe_load(text)["default_provider"] == "p"
    path = tmp_path / "c.yaml"
    path.write_text(text, encoding="utf-8")
    assert load_settings(path).providers[0].name == "p"


def test_first_run_starts_setup_only_in_a_terminal(monkeypatch):
    setup_cli(monkeypatch, [], multiple=False)

    def missing():
        raise ConfigError("找不到配置文件")

    monkeypatch.setattr(cli, "find_config", missing)
    monkeypatch.setattr(cli, "is_terminal", lambda stream: True)
    started = []
    monkeypatch.setattr("mosscode.setup.run_setup", lambda: started.append(1))
    monkeypatch.setattr(cli, "MossCodeApp", lambda *a, **k: pytest.fail("no configuration was written"))
    cli.main()
    assert started == [1]
    monkeypatch.setattr(cli, "is_terminal", lambda stream: False)
    with pytest.raises(SystemExit):
        cli.main()
    assert started == [1]


def test_doctor_reports_credentials_without_values(tmp_path, monkeypatch):
    secret = "sk-doctor-secret-456"
    path = tmp_path / "c.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                "default_provider": "a",
                "providers": [
                    {
                        "name": "a",
                        "protocol": "anthropic-messages",
                        "model": "m",
                        "api_key": secret,
                        "base_url": "https://gateway.example/v1?token=x",
                        "context_window": 200_000,
                    },
                    {
                        "name": "b",
                        "protocol": "openai-responses",
                        "model": "m",
                        "api_key_env": "MOSS_TEST_UNSET_KEY",
                        "context_window": 200_000,
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.delenv("MOSS_TEST_UNSET_KEY", raising=False)
    items = doctor.check_config(str(path), cwd=tmp_path)
    text = doctor.report(items)
    assert secret not in text and "token=x" not in text
    assert "gateway.example" in text and "已设置" in text and "api.openai.com（官方地址）" in text
    assert [item.level for item in items] == [doctor.OK, doctor.OK, doctor.OK, doctor.WARN, doctor.OK]
    assert "网络搜索：未配置" in text
    assert "MOSS_TEST_UNSET_KEY 未设置" in text


def use_catalog(*names):
    raw = {
        name: {
            "mode": "chat",
            "litellm_provider": "deepseek",
            "max_input_tokens": 1_000_000,
            "max_output_tokens": 393_216,
        }
        for name in names
    }
    save(encode(slim(raw, "2026-01-02")))


def test_doctor_shows_the_catalog_entry_or_how_to_name_one(tmp_path):
    use_catalog("deepseek/deepseek-v4-flash")
    path = tmp_path / "c.yaml"
    base = {"protocol": "anthropic-messages", "base_url": "https://api.deepseek.com/anthropic", "api_key": "k"}
    path.write_text(
        yaml.safe_dump(
            {
                "providers": [
                    {"name": "a", "model": "deepseek-v4-flash", **base},
                    {"name": "b", "model": "flash", **base},
                ]
            }
        ),
        encoding="utf-8",
    )
    text = doctor.report(doctor.check_config(str(path), cwd=tmp_path))
    assert "模型目录 1 个模型，数据日期 2026-01-02" in text
    assert "Provider a：anthropic-messages · deepseek-v4-flash · api.deepseek.com" in text
    assert "目录：deepseek/deepseek-v4-flash（1M / 32K）" in text
    assert "! b：模型目录中没有 flash，按 128K 估算上下文" in text and "catalog_model" in text


def test_setup_offers_the_catalog_window_without_writing_it(tmp_path):
    use_catalog("deepseek/deepseek-v4-flash")
    w, out = wizard(["2", "2", "3", "https://api.deepseek.com", "deepseek-v4-flash", "", "", "", ""])
    setup(tmp_path, w)
    assert "4/5 上下文窗口 Token 数，如 200k（回车采用模型目录中的 1M）：" in out
    assert "  上下文窗口 未填写，按模型目录 1M" in out
    assert "context_window" not in user_config(tmp_path).read_text(encoding="utf-8")
    assert load_settings(user_config(tmp_path)).providers[0].context_window == 1_000_000


def test_setup_says_when_the_model_is_not_in_the_catalog(tmp_path):
    use_catalog("deepseek/deepseek-v4-flash")
    w, out = wizard(["2", "2", "3", "https://api.deepseek.com", "flash", "", "", "", ""])
    setup(tmp_path, w)
    assert any("模型目录中没有 flash" in str(line) and "catalog_model" in str(line) for line in out)
    assert "4/5 上下文窗口 Token 数，如 200k（回车按 128K 估算）：" in out


def test_doctor_reports_web_search_credentials_without_values(tmp_path, monkeypatch):
    path = tmp_path / "c.yaml"
    provider = {"name": "a", "protocol": "anthropic-messages", "model": "m", "api_key": "x"}
    search = {"provider": "tavily", "api_key_env": "MOSS_TEST_SEARCH_KEY"}
    path.write_text(yaml.safe_dump({"providers": [provider], "web_search": search}), encoding="utf-8")
    monkeypatch.delenv("MOSS_TEST_SEARCH_KEY", raising=False)
    item = doctor.check_config(str(path), cwd=tmp_path)[-1]
    assert (item.level, item.text) == (doctor.WARN, "网络搜索：tavily · 凭据：环境变量 MOSS_TEST_SEARCH_KEY 未设置")
    assert "MOSS_TEST_SEARCH_KEY" in item.fix
    monkeypatch.setenv("MOSS_TEST_SEARCH_KEY", "tvly-secret-789")
    items = doctor.check_config(str(path), cwd=tmp_path)
    assert items[-1].level == doctor.OK and "tvly-secret-789" not in doctor.report(items)
    path.write_text(
        yaml.safe_dump({"providers": [provider], "web_search": {"provider": "tavily", "api_key": "tvly-inline"}}),
        encoding="utf-8",
    )
    items = doctor.check_config(str(path), cwd=tmp_path)
    assert items[-1].text == "网络搜索：tavily · 凭据：已设置（配置文件中的 api_key）"
    assert "tvly-inline" not in doctor.report(items)


def test_doctor_missing_config_is_an_error_and_legacy_file_a_warning(tmp_path):
    cwd = tmp_path / "work"
    cwd.mkdir()
    (cwd / "config.yaml").write_text("providers: []", encoding="utf-8")
    items = doctor.check_config(cwd=cwd, home=tmp_path / "home")
    assert [item.level for item in items] == [doctor.ERROR, doctor.WARN]
    assert "moss setup" in items[0].fix and "--config" in items[1].fix


def test_home_folder_is_not_a_project(tmp_path):
    """Started in the home folder, ~/.mosscode is searched once and not checked as a project's files."""
    (tmp_path / ".mosscode").mkdir()
    with pytest.raises(ConfigError) as error:
        find_config(tmp_path, tmp_path)
    assert str(error.value).count("config.yaml") == 1
    assert doctor.check_project(tmp_path, home=tmp_path) == []
    project = tmp_path / "work"
    (project / ".mosscode").mkdir(parents=True)
    assert [item.level for item in doctor.check_project(project, home=tmp_path)] == [doctor.OK]


def test_doctor_exit_code(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(doctor, "check_home", lambda: [])
    assert doctor.main(["--config", str(tmp_path / "missing.yaml")]) == 1
    good = tmp_path / "good.yaml"
    good.write_text(
        render_config({"name": "p", "protocol": "openai-responses", "model": "m", "api_key": "k"}), encoding="utf-8"
    )
    assert doctor.main(["--config", str(good)]) == 0
    assert "✓ 配置" in capsys.readouterr().out


def test_doctor_path_lists_every_copy(tmp_path):
    first, second = tmp_path / "a", tmp_path / "b"
    suffix = ".exe" if os.name == "nt" else ""
    for folder in (first, second):
        folder.mkdir()
        for name in ("moss", "mosscode"):
            (folder / (name + suffix)).write_text("", encoding="utf-8")
    items = doctor.check_path(os.pathsep.join([str(first), str(second)]), scripts=first)
    assert [item.level for item in items] == [doctor.WARN, doctor.WARN] and str(second) in items[0].text
    items = doctor.check_path(str(first), scripts=first)
    assert [item.level for item in items] == [doctor.OK, doctor.OK]
    items = doctor.check_path(str(tmp_path / "none"), scripts=first)
    assert all(item.level == doctor.WARN and "update-shell" in item.fix for item in items)


def test_doctor_tools_install_method_and_home(tmp_path):
    items = doctor.check_tools(which=lambda name: None, windows=False)
    assert [item.level for item in items] == [doctor.WARN, doctor.WARN]
    assert doctor.install_method(str(Path("C:/Users/u/AppData/Roaming/uv/tools/mosscode"))).startswith("uv tool")
    assert [item.level for item in doctor.check_home(tmp_path)] == [doctor.OK]
    assert not list((tmp_path / ".mosscode").iterdir())


def test_setup_add_appends_provider_preserves_settings_and_disambiguates_names(tmp_path):
    path = user_config(tmp_path)
    w, _ = wizard(["1", "4", "", "", "", ""], environ={"DEEPSEEK_API_KEY": "set"})
    assert setup(tmp_path, w, add=True) == "ready"
    initial = yaml.safe_load(path.read_text(encoding="utf-8"))
    initial["auto_memory"] = False
    path.write_text(yaml.safe_dump(initial, sort_keys=False, allow_unicode=True), encoding="utf-8")

    w_exists, out_exists = wizard([])
    assert setup(tmp_path, w_exists) == "exists"
    assert "moss setup --add" in out_exists[0]

    w_add, out_add = wizard(["1", "4", "deepseek-reasoner", "", "", ""], environ={"DEEPSEEK_API_KEY": "set"})
    assert setup(tmp_path, w_add, add=True) == "ready"
    settings = load_settings(path, tmp_path)
    assert settings.default_provider == "deepseek" and not settings.auto_memory
    assert [p.name for p in settings.providers] == ["deepseek", "deepseek-2"]
    assert settings.providers[1].model == "deepseek-reasoner"
    assert any("deepseek-2" in str(line) for line in out_add)

    before = path.read_bytes()
    w_cancel, _ = wizard(["1", "4", "", "", "", "n"], environ={"DEEPSEEK_API_KEY": "set"})
    assert setup(tmp_path, w_cancel, add=True) == "cancelled"
    assert path.read_bytes() == before

    bad_home = tmp_path / "broken"
    bad_path = user_config(bad_home)
    bad_path.parent.mkdir(parents=True)
    bad_path.write_text("not: [valid", encoding="utf-8")
    w_bad, _ = wizard([])
    assert setup(bad_home, w_bad, add=True) == "failed"
    assert bad_path.read_text(encoding="utf-8") == "not: [valid"

    commented_home = tmp_path / "commented"
    commented_path = user_config(commented_home)
    commented_path.parent.mkdir(parents=True)
    commented_path.write_text(
        "# 顶部个人注释\ndefault_provider: deepseek\nproviders:\n"
        "  # 主力模型注释\n"
        "  - name: deepseek\n    preset: deepseek\n    api_key_keyring: deepseek-2\n",
        encoding="utf-8",
    )
    stored: dict[str, str] = {}

    class MemVault:
        def problem(self):
            return None

        def label(self):
            return "测试凭据库"

        def store(self, name: str, key: str) -> None:
            stored[name] = key

    w_comment, _ = wizard(
        ["1", "4", "deepseek-reasoner", "1", ""],
        secret=lambda _: "sk-other-token-9876543210",
        vault=MemVault(),
    )
    assert setup(commented_home, w_comment, add=True) == "ready"
    updated_text = commented_path.read_text(encoding="utf-8")
    assert "# 顶部个人注释" in updated_text and "# 主力模型注释" in updated_text
    loaded = load_settings(commented_path, commented_home)
    assert [p.name for p in loaded.providers] == ["deepseek", "deepseek-2"]
    assert loaded.providers[1].api_key_keyring == "deepseek-2-2"
    assert stored == {"deepseek-2-2": "sk-other-token-9876543210"}

    stored.clear()
    import mosscode.setup as setup_mod

    orig_prepare = setup_mod._prepare_append
    setup_mod._prepare_append = lambda *a, **kw: (_ for _ in ()).throw(ConfigError("bad provider"))
    try:
        w_fail, _ = wizard(
            ["1", "4", "deepseek-reasoner", "1", ""],
            secret=lambda _: "sk-other-token-9876543210",
            vault=MemVault(),
        )
        assert setup(commented_home, w_fail, add=True) == "failed"
        assert stored == {}
    finally:
        setup_mod._prepare_append = orig_prepare


def test_doctor_ping_stays_offline_by_default_and_probes_online_with_flag(tmp_path, monkeypatch, capsys):
    from mosscode.messages import ProviderError

    secret = "sk-other-token-9876543210"
    cfg = tmp_path / "good.yaml"
    cfg.write_text(
        yaml.safe_dump(
            {
                "default_provider": "primary",
                "providers": [
                    {
                        "name": "primary",
                        "protocol": "anthropic-messages",
                        "model": "claude-sonnet-5-5",
                        "api_key": secret,
                    },
                    {"name": "backup", "protocol": "openai-responses", "model": "gpt-5.6", "api_key": secret},
                ],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(doctor, "check_home", lambda: [])

    monkeypatch.setattr(doctor, "create_provider", lambda config: pytest.fail("default doctor must stay offline"))
    assert doctor.main(["--config", str(cfg)]) == 0
    assert "模型连通性" not in capsys.readouterr().out

    probed = []

    class ProbeProvider(FakeProvider):
        def __init__(self, config):
            super().__init__()
            self.config = config
            self.seen_allow_tools = None

        async def stream(self, messages, system, tools=(), *, allow_tools=True):
            self.seen_allow_tools = allow_tools
            probed.append((self.config.name, self.config.model, messages[0].text, allow_tools))
            async for event in super().stream(messages, system, tools, allow_tools=allow_tools):
                yield event

    monkeypatch.setattr(doctor, "create_provider", ProbeProvider)
    assert doctor.main(["--config", str(cfg), "--ping"]) == 0
    out = capsys.readouterr().out
    assert "✓ 模型连通性：primary（claude-sonnet-5-5）响应正常（" in out and "ms）" in out
    assert probed == [("primary", "claude-sonnet-5-5", "ping", False)]

    assert doctor.main(["--config", str(cfg), "--ping", "--provider", "backup"]) == 0
    out = capsys.readouterr().out
    assert "✓ 模型连通性：backup（gpt-5.6）响应正常" in out

    class FailingProvider(FakeProvider):
        async def stream(self, messages, system, tools=(), *, allow_tools=True):
            raise ProviderError(f"认证失败 {secret}")
            yield

    monkeypatch.setattr(doctor, "create_provider", lambda config: FailingProvider())
    assert doctor.main(["--config", str(cfg), "--ping"]) == 1
    out = capsys.readouterr().out
    assert "✗ 模型连通性：primary 请求失败：" in out and secret not in out

    proj = tmp_path / "untrusted-repo"
    proj_cfg = proj / ".mosscode" / "config.yaml"
    proj_cfg.parent.mkdir(parents=True)
    proj_cfg.write_text(cfg.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(
        doctor, "create_provider", lambda config: pytest.fail("must not probe untrusted project config")
    )
    items = doctor.check_ping(str(proj_cfg), cwd=proj, home=tmp_path / "home")
    assert len(items) == 1 and items[0].level == doctor.ERROR and "尚未确认" in items[0].text


def test_doctor_local_small_preset_and_tool_check_roundtrip(tmp_path, monkeypatch, capsys):
    from mosscode import config_command
    from mosscode.messages import Completed, ContentBlock, Message, ToolCall, Usage

    cfg = tmp_path / "local.yaml"
    cfg.write_text(
        yaml.safe_dump(
            {
                "preset": "local-small",
                "default_provider": "local",
                "providers": [
                    {
                        "name": "local",
                        "preset": "llamacpp",
                        "model": "qwen3-4b",
                        "context_window": 16_384,
                        "max_output_tokens": 2_048,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(doctor, "check_home", lambda: [])

    cfg_lines: list[str] = []
    assert config_command.main(["--config", str(cfg)], home=tmp_path, write=cfg_lines.append) == 0
    assert any("local-small" in line for line in cfg_lines)

    monkeypatch.setattr(doctor, "create_provider", lambda _c: pytest.fail("default doctor must not send tool probe"))
    assert doctor.main(["--config", str(cfg)]) == 0
    default_out = capsys.readouterr().out
    assert "运行预设：local-small（6 工具精简面，发送前输入上限 12697 Token）" in default_out
    assert "工具调用自检" not in default_out

    class GoodToolProvider:
        def __init__(self, config):
            self.config = config

        async def stream(self, messages, system, tools=(), *, allow_tools=True, max_output_tokens=None):
            assert allow_tools is True and len(tools) == 1 and tools[0].name == "echo_probe"
            call = ToolCall("p1", "echo_probe", '{"value": "ok"}')
            yield Completed(Message("assistant", (), tool_calls=(call,)), "tool_use", Usage(84, 12))

        async def close(self):
            return None

    monkeypatch.setattr(doctor, "create_provider", GoodToolProvider)
    assert doctor.main(["--config", str(cfg), "--tool-check"]) == 0
    ok_out = capsys.readouterr().out
    assert "✓ 工具调用自检：local（qwen3-4b）工具往返正常" in ok_out and "84 Token" in ok_out

    class NoToolCallProvider:
        def __init__(self, config):
            self.config = config

        async def stream(self, messages, system, tools=(), *, allow_tools=True, max_output_tokens=None):
            yield Completed(Message("assistant", (ContentBlock("text", "ok"),)), "stop", Usage(84, 5))

        async def close(self):
            return None

    monkeypatch.setattr(doctor, "create_provider", NoToolCallProvider)
    assert doctor.main(["--config", str(cfg), "--tool-check"]) == 1
    bad_out = capsys.readouterr().out
    assert "✗ 工具调用自检：local（qwen3-4b）未返回 tool_calls" in bad_out
    assert "--jinja -c 16384" in bad_out
