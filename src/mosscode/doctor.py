"""`moss doctor` reads the installation, the configuration and the tools it relies on.

It starts no session and sends no request unless `--ping` is passed. Credentials are reported as set or not, never shown.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import sys
import tempfile
import threading
import time
from contextlib import aclosing
from dataclasses import dataclass, replace
from pathlib import Path
from urllib.parse import urlsplit

OK, WARN, ERROR = "✓", "!", "✗"
PING_TIMEOUT = 15.0


@dataclass(frozen=True)
class Item:
    level: str
    text: str
    fix: str = ""


def _distribution():
    from importlib.metadata import PackageNotFoundError, distribution

    try:
        return distribution("mosscode")
    except PackageNotFoundError:
        return None


def install_method(prefix: str | None = None, dist=None) -> str:
    prefix = sys.prefix if prefix is None else prefix
    parts = [part.lower() for part in Path(prefix).parts]
    if "uv" in parts and "tools" in parts:
        kind = "uv tool"
    elif "pipx" in parts:
        kind = "pipx"
    elif sys.prefix != sys.base_prefix:
        kind = f"虚拟环境 {prefix}"
    else:
        kind = f"Python 环境 {prefix}"
    try:
        direct = json.loads(dist.read_text("direct_url.json") or "{}") if dist is not None else {}
    except (ValueError, OSError):
        direct = {}
    if (direct.get("dir_info") or {}).get("editable"):
        source = direct.get("url", "").removeprefix("file:///").removeprefix("file://")
        kind += f"，可编辑安装（源码 {Path(source)}）" if source else "，可编辑安装"
    return kind


def check_install() -> list[Item]:
    from .launcher import version

    dist = _distribution()
    items = [
        Item(OK, f"mosscode {version()}（命令 moss 与 mosscode 相同）"),
        Item(OK, f"Python {sys.version.split()[0]}：{sys.executable}"),
    ]
    if dist is None:
        items.append(
            Item(WARN, "mosscode 没有安装，正直接从源码运行", "在仓库中运行 uv tool install --editable . 安装为命令")
        )
    else:
        items.append(Item(OK, "安装方式：" + install_method(dist=dist)))
    return items


def _all_on_path(name: str, path: str | None = None) -> list[Path]:
    found, seen = [], set()
    extensions = os.environ.get("PATHEXT", ".EXE").split(os.pathsep) if os.name == "nt" else [""]
    for folder in (os.environ.get("PATH", "") if path is None else path).split(os.pathsep):
        if not folder:
            continue
        for extension in extensions:
            candidate = Path(folder) / (name + extension.lower())
            key = os.path.normcase(str(candidate))
            if key not in seen and candidate.is_file():
                seen.add(key)
                found.append(candidate)
    return found


def check_path(path: str | None = None, scripts: Path | None = None) -> list[Item]:
    """Which moss / mosscode a new terminal runs, and whether it belongs to this installation."""
    scripts = Path(sys.executable).parent if scripts is None else scripts
    tool = install_method().startswith(("uv tool", "pipx"))
    items = []
    for name in ("moss", "mosscode"):
        found = _all_on_path(name, path)
        if not found:
            items.append(
                Item(WARN, f"PATH 中找不到 {name}", "用 uv tool 安装后运行 uv tool update-shell，再打开新的终端")
            )
            continue
        first = found[0]
        same = os.path.normcase(str(first.parent)) == os.path.normcase(str(scripts)) or tool
        text = f"{name} → {first}" + ("" if same else "（不是当前运行的这一个）")
        others = "；".join(str(item) for item in found[1:])
        if len(found) > 1:
            items.append(Item(WARN, text + f"；PATH 中还有 {others}", "排在前面的生效；卸载不用的那一个"))
        else:
            items.append(Item(OK if same else WARN, text, "" if same else "检查 PATH 的顺序，或卸载旧的安装"))
    return items


def _credential(provider) -> tuple[str, str, str]:
    """Level, what is configured, and how to fix it."""
    if getattr(provider, "follow", None):
        from .follow import SOURCES

        return OK, f"跟随 {SOURCES[provider.follow]} 的设置（已读取）", ""
    if getattr(provider, "auth_type", None) == "none":
        return OK, "免密钥（本机回环地址）", ""
    if provider.api_key_env:
        if os.environ.get(provider.api_key_env):
            return OK, f"环境变量 {provider.api_key_env} 已设置", ""
        return (
            WARN,
            f"环境变量 {provider.api_key_env} 未设置",
            f"设置环境变量 {provider.api_key_env} 后打开新的终端",
        )
    if provider.api_key_keyring:
        from .credentials import KeyringError, keyring_get

        name = provider.api_key_keyring
        try:
            found = keyring_get(name) is not None
        except KeyringError as exc:
            return WARN, f"系统凭据管理器 {name} 无法读取", str(exc)
        if found:
            return OK, f"系统凭据管理器 {name} 已设置", ""
        return (
            WARN,
            f"系统凭据管理器 {name} 未找到",
            f"运行 moss key set {name}",
        )
    if provider.api_key:
        return OK, "已设置（配置文件中的 api_key）", ""
    return (
        WARN,
        "未配置",
        "在配置中填写 api_key_env 或 api_key_keyring",
    )


def _web_search(config) -> Item:
    if config is None:
        return Item(OK, "网络搜索：未配置（web_search 工具不可用；读取网页不受影响）")
    level, credential, fix = _credential(config)
    return Item(level, f"网络搜索：{config.provider} · 凭据：{credential}", fix)


def _catalog_match(provider) -> str:
    from .catalog import tokens_label

    if provider.catalog is None:
        return "目录中没有该模型"
    window, output = tokens_label(provider.context_window), tokens_label(provider.max_output_tokens)
    return f"目录：{provider.catalog.name}（{window} / {output}）"


def check_config(config: str | None = None, cwd: Path | None = None, home: Path | None = None) -> list[Item]:
    from .catalog import load_catalog
    from .config import (
        DEFAULT_RUNTIME_PRESET,
        ConfigError,
        find_config,
        load_settings,
        project_confirmed,
        project_notice,
        settings_from_env,
        validate_runtime_preset,
    )
    from .setup import OFFICIAL

    cwd = Path.cwd() if cwd is None else cwd
    items = []
    settings = None
    try:
        path = Path(config) if config is not None else find_config(cwd, home)
    except ConfigError as exc:
        if config is None:
            settings = settings_from_env(home=home)
        if settings is None:
            items.append(Item(ERROR, str(exc).split("。")[0], "运行 moss setup 创建配置，或设置 *_API_KEY 环境变量"))
        path = None
    if path is not None:
        try:
            settings = load_settings(path, home)
        except ConfigError as exc:
            items.append(Item(ERROR, f"配置 {path}：{exc}", "对照 config.example.yaml 修改"))
            settings = None
        else:
            items.append(Item(OK, f"配置 {path}"))
    elif settings is not None:
        items.append(Item(OK, "配置：未创建 config.yaml（正在使用环境变量零配置模式）"))
    if settings is not None:
        if note := project_notice(settings):
            items.append(Item(WARN, note, "需要时把它们写进用户配置"))
        if not project_confirmed(settings, home):
            fix = "启动 moss 并在确认面板中选“信任并使用”，或加 --trust-project-config"
            items.append(Item(WARN, "这份项目配置尚未确认（第一次使用，或内容有变化），-p 不会使用它", fix))
        catalog = load_catalog()
        where = catalog.path or "随程序发布"
        items.append(
            Item(WARN, catalog.problem, "")
            if catalog.problem
            else Item(OK, f"模型目录 {len(catalog.models)} 个模型，数据日期 {catalog.fetched}（{where}）")
        )
        for provider in settings.providers:
            level, credential, fix = _credential(provider)
            host = (
                urlsplit(provider.base_url).hostname
                if provider.base_url
                else f"{urlsplit(OFFICIAL[provider.protocol]).hostname}（官方地址）"
            )
            default = "（默认）" if provider.name == settings.default_provider else ""
            items.append(
                Item(
                    level,
                    f"Provider {provider.name}{default}：{provider.protocol} · {provider.model}"
                    f" · {host} · 凭据：{credential} · {_catalog_match(provider)}",
                    fix,
                )
            )
            if note := provider.window_note():
                items.append(Item(WARN, note, ""))
        if settings.preset != DEFAULT_RUNTIME_PRESET:
            try:
                selected = settings.select()
                validate_runtime_preset(settings.preset, selected)
            except ConfigError as exc:
                items.append(
                    Item(
                        ERROR,
                        f"运行预设 {settings.preset}：{exc}",
                        "为默认本机回环 Provider 显式填写 context_window（>=16000）与 max_output_tokens",
                    )
                )
            else:
                items.append(
                    Item(
                        OK,
                        f"运行预设：{settings.preset}（6 工具精简面，发送前输入上限 {selected.budget().send_input_limit} Token）",
                    )
                )
        items.append(_web_search(settings.web_search))
    legacy = cwd / "config.yaml"
    if config is None and legacy.is_file():
        items.append(
            Item(
                WARN,
                f"{legacy} 不会被读取（只查找 .mosscode/config.yaml 和 ~/.mosscode/config.yaml）",
                f"需要用它时加 --config {legacy}",
            )
        )
    return items


def check_tools(which=shutil.which, windows: bool | None = None) -> list[Item]:
    windows = os.name == "nt" if windows is None else windows
    items = []
    rg_hint = (
        "安装 ripgrep，例如 winget install BurntSushi.ripgrep.MSVC"
        if windows
        else "安装 ripgrep，例如 brew install ripgrep"
        if sys.platform == "darwin"
        else "使用系统包管理器安装 ripgrep（例如 sudo apt install ripgrep）"
    )
    git_hint = (
        "安装 Git for Windows"
        if windows
        else "安装 Git（例如 xcode-select --install 或 brew install git）"
        if sys.platform == "darwin"
        else "使用系统包管理器安装 git（例如 sudo apt install git）"
    )
    rg = which("rg")
    items.append(
        Item(OK, f"ripgrep：{rg}")
        if rg
        else Item(
            WARN,
            "找不到 ripgrep（rg）：搜索改用较慢的内置实现",
            rg_hint,
        )
    )
    git = which("git")
    items.append(Item(OK, f"git：{git}") if git else Item(WARN, "找不到 git：工作树和差异不可用", git_hint))
    if windows:
        from .tools.shell import git_bash

        bash = git_bash()
        items.append(
            Item(OK, f"Git Bash：{bash}")
            if bash
            else Item(
                WARN,
                "找不到 Git Bash：命令改用 PowerShell 执行",
                "安装 Git for Windows，或在配置中设 shell: powershell",
            )
        )
    return items


def check_home(home: Path | None = None) -> list[Item]:
    from .paths import mosscode_home

    folder = mosscode_home(home)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=folder, prefix=".doctor-", delete=True):
            pass
    except OSError as exc:
        return [Item(ERROR, f"{folder} 不可写：{exc.strerror or exc}", "检查这个目录的权限")]
    return [Item(OK, f"{folder} 可写")]


def check_project(cwd: Path | None = None, config: str | None = None, home: Path | None = None) -> list[Item]:
    """The project's own files under .mosscode/; nothing when it has none."""
    cwd = Path.cwd() if cwd is None else cwd
    from .paths import mosscode_home

    folder = cwd / ".mosscode"
    if not folder.is_dir() or os.path.normcase(os.path.abspath(folder)) == os.path.normcase(
        os.path.abspath(mosscode_home(home))
    ):
        return []
    items = []
    project_config = folder / "config.yaml"
    if config is not None and project_config.is_file():
        from .config import ConfigError, load_settings

        try:
            load_settings(project_config, home)
        except ConfigError as exc:
            items.append(Item(ERROR, f"{project_config}：{exc}", "对照 config.example.yaml 修改"))
    from .permissions import PermissionConfigError, read_policy

    for path in (folder / "permissions.yaml", folder / "permissions.local.yaml"):
        try:
            read_policy(path)
        except PermissionConfigError as exc:
            items.append(Item(ERROR, str(exc), "修改后重新启动"))
    from .mcp_config import MCPConfigError, load_mcp_settings, project_mcp

    user_mcp = None if home is None else home / ".mosscode" / "mcp.yaml"
    try:
        mcp = load_mcp_settings(cwd, user_path=user_mcp)
        project = project_mcp(cwd, user_path=user_mcp)
    except MCPConfigError as exc:
        items.append(Item(ERROR, f"MCP 配置：{exc}", "修改 .mosscode/mcp.yaml"))
    else:
        items.extend(Item(WARN, notice) for notice in mcp.notices)
        if project.servers and not project.trusted(home):
            names = "、".join(project.servers)
            fix = "启动 moss 并在确认面板中选“信任并启动”，或加 --trust-project-mcp"
            items.append(Item(WARN, f"项目 MCP 服务器 {names} 尚未确认，确认前不会启动", fix))
    from .hooks.config import hook_paths, read_file

    for source, path in hook_paths(cwd, home):
        if source != "user":
            items.extend(Item(WARN, issue) for issue in read_file(source, path)[1])
    if not items:
        items.append(Item(OK, f"项目配置 {folder} 可以解析"))
    return items


def check_sandbox(config: str | None = None, *, probe=None) -> list[Item]:
    """probe: the Sandbox to detect with; tests pass one whose detection is replaced."""
    from .config import ConfigError, SandboxConfig, find_config, load_settings
    from .sandbox import BACKEND_NAMES, PLATFORM_BACKENDS, Sandbox

    try:
        settings = load_settings(Path(config) if config is not None else find_config())
        sandbox = settings.sandbox
    except ConfigError:
        sandbox = SandboxConfig()
    on = sandbox.mode == "on"
    items = [
        Item(
            OK, "沙箱：" + ("开启（sandbox.mode: on）" if on else "关闭（sandbox.mode: off，可用 --sandbox 临时打开）")
        )
    ]
    system = "linux" if sys.platform.startswith("linux") else sys.platform
    choices = "、".join(BACKEND_NAMES[name] for name in PLATFORM_BACKENDS.get(system, ())) or "无"
    probe = probe or Sandbox(sandbox, enabled=True)
    status = probe.status()
    name = BACKEND_NAMES.get(status.backend, status.backend) or "沙箱后端"
    if status.state == "unavailable":
        if on:
            items.append(
                Item(WARN, f"{name}不可用，模型的命令都会被拒绝：{status.reason}", "修复后重试，或用 --no-sandbox 运行")
            )
        else:
            items.append(Item(OK, f"这个系统可用的后端：{choices}；现在不可用：{status.reason}"))
        return items
    level = "写入、读取和网络都由系统强制" if status.state == "full" else "只限制写入，命令仍需审批"
    where = f"（{probe.executable}）" if probe.executable else ""
    items.append(Item(OK, f"沙箱后端：{name}{where}，{level}，自检通过（这个系统可用：{choices}）"))
    for note in (probe.fallback_note, probe.network_note, probe.open_note(Path.cwd())):
        if note:
            items.append(Item(WARN if on else OK, note))
    if status.backend == "token":
        from .sandbox import windows_token

        if count := len(windows_token.load()["roots"]):
            items.append(
                Item(
                    OK,
                    f"受限令牌在 {count} 个项目上设置了访问控制，见 {windows_token.record_path()}；moss sandbox cleanup 可移除",
                )
            )
    return items


def create_provider(config):
    from .providers import create_provider as build

    return build(config)


async def ping_provider(
    config: str | None = None,
    *,
    provider: str | None = None,
    cwd: Path | None = None,
    home: Path | None = None,
    provider_factory=None,
    timeout: float = PING_TIMEOUT,
    skip_on_config_error: bool = False,
) -> list[Item]:
    """Send one minimal non-tool probe to the default or named provider."""
    from .config import ConfigError, find_config, load_settings, project_confirmed, settings_from_env
    from .credentials import protect, redact
    from .messages import Completed, ContentBlock, Message, ProviderError
    from .providers import _safe_error

    cwd = Path.cwd() if cwd is None else cwd
    try:
        path = Path(config) if config is not None else find_config(cwd, home)
        settings = load_settings(path, home)
    except ConfigError as exc:
        settings = settings_from_env(home=home) if config is None else None
        if settings is None:
            return [] if skip_on_config_error else [Item(ERROR, f"模型连通性：{exc}", "修复配置文件后重试")]
    if not project_confirmed(settings, home):
        return [
            Item(
                ERROR,
                "模型连通性：项目配置尚未确认，未发送探测请求",
                "启动 moss 确认项目配置，或用 --config 指定用户配置",
            )
        ]
    protect(settings)
    try:
        target = settings.select(provider)
    except ConfigError as exc:
        return [Item(ERROR, f"模型连通性：{redact(str(exc))}", "用 --list-providers 查看已配置的 Provider 名称")]
    probe_config = replace(target, timeout=min(target.timeout, timeout), max_retries=0)
    factory = create_provider if provider_factory is None else provider_factory
    started = time.perf_counter()
    client = None
    try:
        async with asyncio.timeout(timeout):
            probe_config.credential()
            client = factory(probe_config)
            message = Message("user", (ContentBlock("text", "ping"),))
            completed = False
            async with aclosing(client.stream((message,), "", allow_tools=False)) as events:
                async for event in events:
                    if isinstance(event, Completed):
                        completed = True
            if not completed:
                raise ProviderError("未收到完整响应。")
    except TimeoutError:
        return [
            Item(
                ERROR,
                f"模型连通性：{target.name} 请求失败：请求超时（>{timeout:g} 秒）。",
                "检查网络连接、代理或服务状态",
            )
        ]
    except (ProviderError, ConfigError) as exc:
        return [Item(ERROR, f"模型连通性：{target.name} 请求失败：{redact(str(exc))}", "检查凭据、端点和模型名称")]
    except Exception as exc:
        try:
            safe = redact(str(_safe_error(exc)))
        except Exception:
            safe = f"连接或响应异常（{type(exc).__name__}）。"
        return [Item(ERROR, f"模型连通性：{target.name} 请求失败：{safe}", "检查凭据、端点和网络连接")]
    finally:
        if client is not None:
            try:
                await client.close()
            except Exception:
                pass
    elapsed_ms = max(1, round((time.perf_counter() - started) * 1000))
    return [Item(OK, f"模型连通性：{target.name}（{target.model}）响应正常（{elapsed_ms} ms）")]


def check_ping(
    config: str | None = None,
    *,
    provider: str | None = None,
    cwd: Path | None = None,
    home: Path | None = None,
    provider_factory=None,
    timeout: float = PING_TIMEOUT,
    skip_on_config_error: bool = False,
) -> list[Item]:
    coro = ping_provider(
        config,
        provider=provider,
        cwd=cwd,
        home=home,
        provider_factory=provider_factory,
        timeout=timeout,
        skip_on_config_error=skip_on_config_error,
    )
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    result: list[Item] = []
    error: list[BaseException] = []

    def worker() -> None:
        try:
            result.extend(asyncio.run(coro))
        except BaseException as exc:
            error.append(exc)

    thread = threading.Thread(target=worker)
    thread.start()
    thread.join()
    if error:
        raise error[0]
    return result


def _tool_check_fix_hint(target) -> str:
    url = (target.base_url or "").lower()
    if ":8080" in url or getattr(target, "preset", None) == "llamacpp":
        return "启动 llama-server 时加上 --jinja -c 16384（确保开启工具调用聊天模板与 >=16K 上下文窗口）"
    if ":11434" in url or getattr(target, "preset", None) == "ollama":
        return "确认所选 Ollama 模型支持 Tools，并将 num_ctx 配置为 >=16384"
    if ":1234" in url or getattr(target, "preset", None) == "lmstudio":
        return "在 LM Studio 中加载支持 Tool Use 的模型并将 Context Length 调至 >=16384"
    return "确认服务端与模型支持工具调用（tools / tool_calls）及合法 JSON 参数输出"


async def probe_tool_roundtrip(
    config: str | None = None,
    *,
    provider: str | None = None,
    cwd: Path | None = None,
    home: Path | None = None,
    provider_factory=None,
    timeout: float = PING_TIMEOUT,
    skip_on_config_error: bool = False,
) -> list[Item]:
    from .config import ConfigError, find_config, load_settings, project_confirmed, settings_from_env
    from .credentials import protect, redact
    from .messages import Completed, ContentBlock, Message, ProviderError, ToolDefinition
    from .providers import _safe_error

    cwd = Path.cwd() if cwd is None else cwd
    try:
        path = Path(config) if config is not None else find_config(cwd, home)
        settings = load_settings(path, home)
    except ConfigError as exc:
        settings = settings_from_env(home=home) if config is None else None
        if settings is None:
            return [] if skip_on_config_error else [Item(ERROR, f"工具调用自检：{exc}", "修复配置文件后重试")]
    if not project_confirmed(settings, home):
        return [
            Item(
                ERROR,
                "工具调用自检：项目配置尚未确认，未发送探测请求",
                "启动 moss 确认项目配置，或用 --config 指定用户配置",
            )
        ]
    protect(settings)
    try:
        target = settings.select(provider)
    except ConfigError as exc:
        return [Item(ERROR, f"工具调用自检：{redact(str(exc))}", "用 --list-providers 查看已配置的 Provider 名称")]

    probe_tool = ToolDefinition(
        name="echo_probe",
        description="Synthetic tool-calling check: call this tool with value='ok'.",
        parameters={
            "type": "object",
            "properties": {"value": {"type": "string"}},
            "required": ["value"],
            "additionalProperties": False,
        },
    )
    probe_config = replace(
        target,
        timeout=min(target.timeout, timeout),
        max_retries=0,
        max_output_tokens=min(256, target.max_output_tokens),
    )
    factory = create_provider if provider_factory is None else provider_factory
    fix_hint = _tool_check_fix_hint(target)
    started = time.perf_counter()
    client = None
    final = None
    try:
        async with asyncio.timeout(timeout):
            probe_config.credential()
            client = factory(probe_config)
            message = Message(
                "user",
                (ContentBlock("text", '请立即调用工具 echo_probe，参数 JSON 为 {"value": "ok"}，不要输出额外解释。'),),
            )
            async with aclosing(client.stream((message,), "", (probe_tool,), allow_tools=True)) as events:
                async for event in events:
                    if isinstance(event, Completed):
                        final = event
            if final is None:
                raise ProviderError("未收到完整响应。")
    except TimeoutError:
        return [
            Item(
                ERROR,
                f"工具调用自检：{target.name} 请求超时（>{timeout:g} 秒）。",
                fix_hint,
            )
        ]
    except (ProviderError, ConfigError) as exc:
        return [Item(ERROR, f"工具调用自检：{target.name} 请求失败：{redact(str(exc))}", fix_hint)]
    except Exception as exc:
        try:
            safe = redact(str(_safe_error(exc)))
        except Exception:
            safe = f"连接或响应异常（{type(exc).__name__}）。"
        return [Item(ERROR, f"工具调用自检：{target.name} 请求失败：{safe}", fix_hint)]
    finally:
        if client is not None:
            try:
                await client.close()
            except Exception:
                pass

    calls = final.message.tool_calls
    if not calls:
        return [
            Item(
                ERROR,
                f"工具调用自检：{target.name}（{target.model}）未返回 tool_calls（仅输出纯文本）。",
                fix_hint,
            )
        ]
    matched = next((c for c in calls if c.name == "echo_probe"), None)
    if matched is None:
        return [
            Item(
                ERROR,
                f"工具调用自检：{target.name} 返回了非预期工具名 {calls[0].name!r}。",
                fix_hint,
            )
        ]
    try:
        parsed_args = json.loads(matched.arguments)
    except (TypeError, ValueError):
        return [
            Item(
                ERROR,
                f"工具调用自检：{target.name} 返回的工具参数不是合法 JSON。",
                fix_hint,
            )
        ]
    if not isinstance(parsed_args, dict) or not isinstance(parsed_args.get("value"), str):
        return [
            Item(
                ERROR,
                f"工具调用自检：{target.name} 返回的工具参数不符合 Schema（缺少字符串字段 value）。",
                fix_hint,
            )
        ]
    elapsed_ms = max(1, round((time.perf_counter() - started) * 1000))
    usage_note = ""
    if final.usage.input_tokens is not None:
        usage_note = f"，服务端报告输入 {final.usage.input_tokens} Token"
    return [Item(OK, f"工具调用自检：{target.name}（{target.model}）工具往返正常（{elapsed_ms} ms{usage_note}）")]


def check_tool_roundtrip(
    config: str | None = None,
    *,
    provider: str | None = None,
    cwd: Path | None = None,
    home: Path | None = None,
    provider_factory=None,
    timeout: float = PING_TIMEOUT,
    skip_on_config_error: bool = False,
) -> list[Item]:
    coro = probe_tool_roundtrip(
        config,
        provider=provider,
        cwd=cwd,
        home=home,
        provider_factory=provider_factory,
        timeout=timeout,
        skip_on_config_error=skip_on_config_error,
    )
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    result: list[Item] = []
    error: list[BaseException] = []

    def worker() -> None:
        try:
            result.extend(asyncio.run(coro))
        except BaseException as exc:
            error.append(exc)

    thread = threading.Thread(target=worker)
    thread.start()
    thread.join()
    if error:
        raise error[0]
    return result


def run(
    config: str | None = None,
    *,
    ping: bool = False,
    tool_check: bool = False,
    provider: str | None = None,
) -> list[Item]:
    return [
        *check_install(),
        *check_path(),
        *check_config(config),
        *(check_ping(config, provider=provider, skip_on_config_error=True) if ping else ()),
        *(check_tool_roundtrip(config, provider=provider, skip_on_config_error=True) if tool_check else ()),
        *check_home(),
        *check_tools(),
        *check_sandbox(config),
        *check_project(config=config),
    ]


run_doctor = run


def report(items: list[Item]) -> str:
    lines = []
    for item in items:
        lines.append(f"{item.level} {item.text}")
        if item.fix and item.level != OK:
            lines.append(f"    → {item.fix}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    command = argparse.ArgumentParser(
        prog="moss doctor",
        description="检查安装、配置和依赖工具；默认不启动会话、不发送请求，加 --ping 可测试模型连通性。",
    )
    command.add_argument("--config", help="检查这个配置文件，而不是按默认顺序查找")
    command.add_argument("--ping", action="store_true", help="向默认或 --provider 指定的模型发送一次最小探测请求")
    command.add_argument(
        "--tool-check",
        action="store_true",
        help="向默认或 --provider 指定的模型发送一次合成工具调用探测，验证工具 Schema 与 JSON 参数往返",
    )
    command.add_argument("--provider", help="与 --ping 或 --tool-check 配合使用，指定要探测的 Provider 名称")
    args = command.parse_args(argv)
    if args.provider and not (args.ping or args.tool_check):
        command.error("--provider 需要与 --ping 或 --tool-check 一起使用。")
    items = run(args.config, ping=args.ping, tool_check=args.tool_check, provider=args.provider)
    text = report(items)
    try:
        print(text)
    except UnicodeEncodeError:
        print(text.encode(sys.stdout.encoding or "ascii", "replace").decode(sys.stdout.encoding or "ascii"))
    return 1 if any(item.level == ERROR for item in items) else 0
