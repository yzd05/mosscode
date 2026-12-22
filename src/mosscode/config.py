"""Endpoint configuration is independent of the service's vendor name."""

import hashlib
import math
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .catalog import Catalog, ModelInfo, load_catalog, lookup, tokens_label
from .context import LOCAL_MIN_WINDOW, STANDARD_MIN_WINDOW, ContextBudget
from .prompts import DEFAULT_SYSTEM_PROMPT, stable_prompt
from .redaction import (
    CLEARTEXT_CREDENTIAL_URL_ERROR,
    is_cleartext_remote_credential_url,
)
from .redaction import (
    is_loopback_url as is_loopback_url,
)


class ConfigError(ValueError):
    def __init__(self, message: str, *, transient: bool = False) -> None:
        super().__init__(message)
        self.transient = transient


ALIASES = {
    "anthropic": "anthropic-messages",
    "openai": "openai-responses",
    "openai-compat": "openai-chat-completions",
}
RETIRED_PROTOCOLS = frozenset({"cli-claude", "cli-codex", "cli-gemini", "claude-cli", "codex-cli", "gemini-cli"})
RETIRED_AUTH_TYPES = frozenset({"cli", "github-copilot"})
PROTOCOLS = set(ALIASES.values())
OFFICIAL = {
    "anthropic-messages": "https://api.anthropic.com",
    "openai-responses": "https://api.openai.com/v1",
    "openai-chat-completions": "https://api.openai.com/v1",
}
SEARCH_PROVIDERS = ("tavily",)
CREDENTIAL_FIELDS = ("api_key", "api_key_env", "api_key_keyring")
OUTPUT_CAP = 32_000
DEFAULT_RUNTIME_PRESET = "standard"
LOCAL_SMALL_PRESET = "local-small"
RUNTIME_PRESETS = (DEFAULT_RUNTIME_PRESET, LOCAL_SMALL_PRESET)

_DEFAULT_PROVIDER_DISPLAY_NAMES: dict[str, str] = {
    "codex": "Codex",
    "claude": "Claude",
    "deepseek": "DeepSeek",
    "gemini": "Gemini",
    "openai": "OpenAI",
    "anthropic": "Anthropic",
    "kimi": "Kimi",
    "glm": "GLM",
    "qwen": "Qwen",
    "openrouter": "OpenRouter",
    "ollama": "Ollama",
    "lmstudio": "LM Studio",
    "llamacpp": "llama.cpp",
}


def normalize_model_id(
    model: str,
    *,
    preset: str | None = None,
    base_url: str | None = None,
) -> str:
    """Strip Google's REST resource prefix (`models/...`) only for Google Gemini endpoints."""
    cleaned = model.strip()
    if cleaned.startswith("models/") and (
        preset == "gemini" or "generativelanguage.googleapis.com" in str(base_url or "").lower()
    ):
        return cleaned.removeprefix("models/")
    return cleaned


def provider_display_name(
    provider_or_name: Any,
    *,
    protocol: str = "",
    preset: str | None = None,
) -> str:
    """Return a clean user-facing provider label without internal `-cli` or protocol suffixes."""
    if hasattr(provider_or_name, "name"):
        name = str(provider_or_name.name)
    else:
        name = str(provider_or_name)
    mapped = _DEFAULT_PROVIDER_DISPLAY_NAMES.get(name.strip().lower())
    return mapped if mapped else name


def provider_source_label(provider: Any) -> str:
    """Return a concise human-readable connection kind instead of raw protocol identifiers."""
    if getattr(provider, "follow", None):
        from .follow import SOURCES

        follow = str(provider.follow)
        return f"跟随 {SOURCES.get(follow, follow)}"
    auth_type = str(getattr(provider, "auth_type", "") or "")
    preset = getattr(provider, "preset", None)
    base_url = getattr(provider, "base_url", None)
    if auth_type == "none" or is_loopback_url(base_url):
        return "本地免密钥"
    if preset == "openrouter":
        return "OpenRouter"
    if preset:
        return "官方 API"
    return "API"


def _validate_env_name(value: str | None) -> None:
    if value is not None and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", value) is None:
        raise ConfigError(
            "api_key_env 请填写环境变量名称（例如 OPENAI_API_KEY），不能填写密钥；直接填写密钥请使用 api_key。"
        )


@dataclass(frozen=True)
class ProviderConfig:
    name: str
    protocol: str
    model: str
    base_url: str | None = None
    api_key_env: str | None = field(default=None, repr=False)
    api_key: str | None = field(default=None, repr=False)
    api_key_keyring: str | None = None
    auth_type: str = "api_key"
    headers: dict[str, str] = field(default_factory=dict, repr=False)
    thinking: dict[str, Any] | None = None
    max_output_tokens: int = 16384
    timeout: float = 60.0
    max_retries: int = 4
    stream_usage: bool = False
    max_tokens_field: str = "max_tokens"
    include_encrypted_reasoning: bool = True
    prompt_cache: bool | None = None
    context_window: int | None = None
    compact_threshold: int | None = None
    images: bool | None = None
    reasoning: bool | None = None
    catalog_model: str | None = None
    preset: str | None = None
    follow: str | None = None
    entry: tuple = field(default=(), compare=False, repr=False)
    catalog: ModelInfo | None = field(default=None, compare=False, repr=False)
    from_catalog: tuple[str, ...] = field(default=(), compare=False, repr=False)
    explicit_limits: tuple[str, ...] | None = field(default=None, compare=False, repr=False)

    @property
    def accepts_images(self) -> bool:
        return self.images if self.images is not None else self.protocol != "openai-chat-completions"

    def window_note(self) -> str | None:
        """Why the context window is a guess, or None when it is known."""
        if self.context_window is not None:
            return None
        if self.catalog is not None and self.catalog.context_window:
            return (
                f"{self.name}：模型目录记录 {self.catalog.name} 的上下文窗口为 {tokens_label(self.catalog.context_window)}，"
                "不足以运行 MossCode，按 128K 估算；如果服务实际支持更大的窗口，请在配置中填写 context_window。"
            )
        return (
            f"{self.name}：模型目录中没有 {self.model}，按 128K 估算上下文；可以在配置中填写 context_window，"
            "或用 catalog_model 指定目录中的条目（moss models <关键词> 查找）。"
        )

    def budget(self) -> ContextBudget:
        return ContextBudget.for_provider(
            self.context_window,
            self.max_output_tokens,
            self.compact_threshold,
            local=is_loopback_url(self.base_url),
        )

    def credential(self) -> str:
        if self.auth_type == "none":
            if not is_loopback_url(self.base_url):
                raise ConfigError(
                    f"{self.name}：auth_type: none 仅允许用于本机回环地址（localhost / 127.0.0.1 / ::1）。"
                )
            return "mosscode-local"
        _validate_env_name(self.api_key_env)
        value = _stored(self.api_key_env, self.api_key_keyring, self.api_key, self.name)
        if not value:
            if self.api_key_env:
                hint = f"请设置环境变量 {self.api_key_env}（api_key_env 只填写变量名；直接填写密钥请使用 api_key）"
            elif self.api_key_keyring:
                hint = (
                    f"系统凭据管理器中没有 {self.api_key_keyring}，请运行 moss key set {self.api_key_keyring} 保存密钥"
                )
            else:
                hint = "请配置 api_key_env（环境变量名）、api_key_keyring（凭据管理器中的名称）或 api_key（密钥）"
            raise ConfigError(f"{self.name}：{hint}。")
        return value


def _stored(env: str | None, keyring: str | None, plain: str | None, owner: str) -> str | None:
    """The key from whichever of the three places is configured; registered so it is hidden from the model."""
    from . import credentials

    if env:
        value = os.environ.get(env) or None
    elif keyring:
        try:
            value = credentials.keyring_get(keyring)
        except credentials.KeyringError as exc:
            raise ConfigError(f"{owner}：{exc}。") from None
    else:
        value = plain or None
    credentials.remember(value)
    return value


@dataclass(frozen=True)
class WebSearchConfig:
    provider: str
    api_key_env: str | None = field(default=None, repr=False)
    api_key: str | None = field(default=None, repr=False)
    api_key_keyring: str | None = None

    def credential(self) -> str | None:
        """The key, or None when the variable or credential manager entry it names is missing."""
        return _stored(self.api_key_env, self.api_key_keyring, self.api_key, "web_search")


@dataclass(frozen=True)
class SandboxConfig:
    """The sandbox: section; paths may start with ~."""

    mode: str = "off"
    allow_write: tuple[str, ...] = ()
    allow_read: tuple[str, ...] = ()
    deny_read: tuple[str, ...] = ()
    allow_unsandboxed: str = "ask"
    wxc_exec: str | None = None
    network: str = "proxy"
    backend: str = "auto"


@dataclass(frozen=True)
class Settings:
    providers: tuple[ProviderConfig, ...]
    default_provider: str | None = None
    system_prompt: str = DEFAULT_SYSTEM_PROMPT
    max_iterations: int = 200
    run_budget: dict[str, int] = field(default_factory=dict, kw_only=True)
    source: Path | None = None
    shell: str = "auto"
    auto_compact: bool = True
    context_collapse: bool = True
    persist_sessions: bool = True
    memory: bool = True
    auto_memory: bool = True
    memory_provider: str | None = None
    agent_auto_background: float = 120.0
    agent_max_background: int = 4
    command_max_background: int = 8
    command_auto_background: float = 60.0
    todo_tool: bool = True
    goal_max_turns: int = 30
    goal_provider: str | None = None
    worktree_links: tuple[str, ...] = ()
    worktree_stale_hours: float = 24.0
    web_search: WebSearchConfig | None = None
    claude_directories: bool = False
    command_env_keep: tuple[str, ...] = ()
    command_env_drop: tuple[str, ...] = ()
    sandbox: SandboxConfig = field(default_factory=lambda: SandboxConfig())
    ignored: tuple[str, ...] = ()
    project_digest: str = ""
    preset: str = DEFAULT_RUNTIME_PRESET

    def select(self, name: str | None = None) -> ProviderConfig:
        selected = name or self.default_provider or self.providers[0].name
        for provider in self.providers:
            if provider.name == selected:
                return provider
        raise ConfigError(f"未知 Provider：{selected}。")


def _positive_int(value: Any, label: str) -> int:
    if type(value) is not int or value <= 0:
        raise ConfigError(f"{label} 必须是正整数。")
    return value


ENV_PATTERN = re.compile(r"[A-Za-z_*][A-Za-z0-9_*]*")


def _command_env(raw: Any) -> tuple[tuple[str, ...], tuple[str, ...]]:
    problem = "command_env 需为 {keep: [变量名], drop: [变量名]}，变量名可用 * 通配。"
    if raw is None:
        return (), ()
    if not isinstance(raw, dict) or set(raw) - {"keep", "drop"}:
        raise ConfigError(problem)
    lists = []
    for key in ("keep", "drop"):
        names = raw.get(key, [])
        if not isinstance(names, list) or not all(isinstance(n, str) and ENV_PATTERN.fullmatch(n) for n in names):
            raise ConfigError(problem)
        lists.append(tuple(names))
    return lists[0], lists[1]


def _sandbox(raw: Any) -> SandboxConfig:
    if raw is None:
        return SandboxConfig()
    keys = {"mode", "backend", "allow_write", "allow_read", "deny_read", "allow_unsandboxed", "wxc_exec", "network"}
    if not isinstance(raw, dict) or set(raw) - keys:
        raise ConfigError("sandbox 只能包含 " + "、".join(sorted(keys)) + "。")
    mode = raw.get("mode", "off")
    if type(mode) is bool:
        # PyYAML parses unquoted YAML 1.1 on/off literals as bool.
        mode = "on" if mode else "off"
    if mode not in {"off", "on"}:
        raise ConfigError("sandbox.mode 需为 off 或 on。")
    unsandboxed = raw.get("allow_unsandboxed", "ask")
    if unsandboxed not in {"ask", "never"}:
        raise ConfigError("sandbox.allow_unsandboxed 需为 ask 或 never。")
    network = raw.get("network", "proxy")
    if network not in {"proxy", "none"}:
        raise ConfigError("sandbox.network 需为 proxy 或 none。")
    backend = raw.get("backend", "auto")
    if backend not in {"auto", "bubblewrap", "seatbelt", "mxc", "token"}:
        raise ConfigError("sandbox.backend 需为 auto、bubblewrap、seatbelt、mxc 或 token。")
    lists = {}
    for key in ("allow_write", "allow_read", "deny_read"):
        paths = raw.get(key, [])
        if not isinstance(paths, list) or not all(isinstance(p, str) and p.strip() for p in paths):
            raise ConfigError(f"sandbox.{key} 需为路径列表。")
        lists[key] = tuple(p.strip() for p in paths)
    wxc = raw.get("wxc_exec")
    if wxc is not None and (not isinstance(wxc, str) or not wxc.strip()):
        raise ConfigError("sandbox.wxc_exec 需为 wxc-exec.exe 的路径。")
    return SandboxConfig(
        mode,
        allow_unsandboxed=unsandboxed,
        wxc_exec=wxc.strip() if wxc else None,
        network=network,
        backend=backend,
        **lists,
    )


def is_project_file(path: str | Path, home: Path | None = None) -> bool:
    """A .mosscode/config.yaml other than the user's own arrives with a repository, however it was named to us."""
    path = Path(os.path.abspath(path))
    user = os.path.abspath((Path.home() if home is None else home) / ".mosscode" / "config.yaml")
    named = os.path.normcase(path.name) == "config.yaml" and os.path.normcase(path.parent.name) == ".mosscode"
    return named and os.path.normcase(path) != os.path.normcase(user)


def _runtime_preset(raw: Any) -> str:
    if raw is None:
        return DEFAULT_RUNTIME_PRESET
    if not isinstance(raw, str) or raw not in RUNTIME_PRESETS:
        raise ConfigError("preset 需为 " + " 或 ".join(RUNTIME_PRESETS) + "。")
    return raw


def validate_runtime_preset(
    preset: str,
    provider_config: ProviderConfig,
    *,
    interactive: bool = False,
    resume: bool = False,
    surface: str | None = None,
) -> str:
    _ = (interactive, resume)
    checked = _runtime_preset(preset)
    if checked == DEFAULT_RUNTIME_PRESET:
        return checked
    if surface == "acp":
        raise ConfigError("预设 local-small 当前不支持 ACP 编辑器服务端入口。")
    if not is_loopback_url(provider_config.base_url):
        raise ConfigError(
            f"Provider {provider_config.name}：预设 local-small 仅支持本机回环地址（localhost / 127.0.0.1 / ::1）。"
        )
    has_window = (
        provider_config.context_window is not None
        and "context_window" not in provider_config.from_catalog
        and (provider_config.explicit_limits is None or "context_window" in provider_config.explicit_limits)
    )
    has_output = "max_output_tokens" not in provider_config.from_catalog and (
        provider_config.explicit_limits is None or "max_output_tokens" in provider_config.explicit_limits
    )
    if not has_window or not has_output:
        raise ConfigError(
            f"Provider {provider_config.name}：预设 local-small 需显式配置实际 context_window 与 max_output_tokens。"
        )
    problem = provider_config.budget().problem()
    if problem:
        raise ConfigError(f"Provider {provider_config.name}：{problem}")
    if provider_config.context_window is not None and provider_config.context_window >= STANDARD_MIN_WINDOW:
        raise ConfigError(
            f"Provider {provider_config.name}：预设 local-small 适用于 {LOCAL_MIN_WINDOW}–{STANDARD_MIN_WINDOW - 1} "
            f"上下文窗口，当前 context_window（{provider_config.context_window}）请改用 standard 预设。"
        )
    return checked


def _user_sections(home: Path | None) -> tuple[SandboxConfig, tuple[str, ...], tuple[str, ...], str]:
    """The sandbox, command environment and runtime preset in the user's own file; the defaults when there is none."""
    path = (Path.home() if home is None else home) / ".mosscode" / "config.yaml"
    if not path.is_file():
        return SandboxConfig(), (), (), DEFAULT_RUNTIME_PRESET
    import yaml

    problem = f"项目配置不能放宽沙箱和命令环境，这两项以用户配置 {path} 为准，但"
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError, UnicodeError):
        raise ConfigError(problem + "它不是可读取的 UTF-8 YAML。") from None
    if not isinstance(raw, dict):
        raise ConfigError(problem + "它不是有效的配置。")
    try:
        return (
            _sandbox(raw.get("sandbox")),
            *_command_env(raw.get("command_env")),
            _runtime_preset(raw.get("preset")),
        )
    except ConfigError as exc:
        raise ConfigError(problem + f"其中有错误：{exc}") from None


def _tighten(user: SandboxConfig, project: SandboxConfig, given: set[str]) -> tuple[SandboxConfig, list[str]]:
    """What a repository's file may do to the user's sandbox: narrow it. Also the keys it set that were not applied."""
    ignored = [
        f"sandbox.{key}"
        for key in ("allow_write", "allow_read", "backend", "wxc_exec")
        if key in given and getattr(project, key) != getattr(user, key)
    ]
    values = {}
    for key, strict in (("mode", "on"), ("allow_unsandboxed", "never"), ("network", "none")):
        values[key] = strict if strict in (getattr(user, key), getattr(project, key)) else getattr(user, key)
        if key in given and getattr(project, key) != values[key]:
            ignored.append(f"sandbox.{key}")
    deny = user.deny_read + tuple(path for path in project.deny_read if path not in user.deny_read)
    return replace(user, deny_read=deny, **values), ignored


def project_notice(settings: Settings) -> str | None:
    if not settings.ignored:
        return None
    return (
        "项目配置不能放宽沙箱和命令环境，已忽略 "
        + "、".join(settings.ignored)
        + "；这些设置只在用户配置 ~/.mosscode/config.yaml 中生效。"
    )


CONFIG_TRUST = "config-trust.json"


def _config_trust(settings: Settings, home: Path | None):
    from .hooks.config import TrustStore

    return TrustStore(Path(settings.source).resolve().parent.parent, home, CONFIG_TRUST)


def project_confirmed(settings: Settings, home: Path | None = None) -> bool:
    """False for a project's file whose present content the user has not confirmed; any other file needs no asking."""
    return not settings.project_digest or _config_trust(settings, home).trusted("config", settings.project_digest)


def confirm_project(settings: Settings, home: Path | None = None) -> None:
    _config_trust(settings, home).trust("config", settings.project_digest)


def _shown(value: Any) -> str:
    """A value from the file as it goes to the terminal: nothing in it may move the cursor or hide a line."""
    return "".join(ch if ch.isprintable() else "?" for ch in str(value))


def _host(item: ProviderConfig) -> str:
    parsed = urlsplit(item.base_url or OFFICIAL[item.protocol])
    host = parsed.hostname or ""
    if not host.isascii():
        try:
            host = host.encode("idna").decode("ascii")
        except UnicodeError:
            host = ascii(host)
    try:
        port = parsed.port
    except ValueError:
        port = None
    notes = ("" if item.base_url else "（官方地址）") + ("（HTTP，未加密）" if parsed.scheme == "http" else "")
    return _shown(host) + (f":{port}" if port else "") + notes


def _credential(item: ProviderConfig | WebSearchConfig) -> str:
    if getattr(item, "follow", None):
        from .follow import SOURCES

        return f"{SOURCES[item.follow]} 的设置中的密钥"
    if getattr(item, "auth_type", None) == "none":
        return "免密钥（本机回环地址）"
    if item.api_key_env:
        return f"环境变量 {_shown(item.api_key_env)}"
    if item.api_key_keyring:
        return f"凭据管理器中的 {_shown(item.api_key_keyring)}"
    return "写在这份文件里的密钥" if item.api_key else "无"


def project_summary(settings: Settings) -> str:
    """What the user confirms: where each provider sends the conversation and which stored credential goes with it."""
    lines = [
        f"项目配置 {settings.source} 尚未确认（第一次使用，或内容有变化）。",
        "它决定对话内容发往哪里，并且可以引用你已保存的凭据；请先确认：",
    ]
    for item in settings.providers:
        lines += [
            f"  {_shown(item.name)}（{item.protocol} / {_shown(item.model)}）",
            f"    服务地址  {_host(item)}",
            f"    凭据      {_credential(item)}",
        ]
    if settings.web_search is not None:
        lines.append(f"  网页搜索 {settings.web_search.provider}，凭据：{_credential(settings.web_search)}")
    if settings.shell.lower() not in {"auto", "bash", "powershell"}:
        lines.append(f"  命令通过这个程序执行：{_shown(settings.shell)}")
    return "\n".join(lines)


def _links(raw: Any) -> tuple[str, ...]:
    """Relative paths inside the repository."""
    problem = "worktree_links 需为相对仓库根的路径列表（不能是绝对路径，不能含 ..）。"
    if not isinstance(raw, list):
        raise ConfigError(problem)
    links = []
    for item in raw:
        if not isinstance(item, str) or not item.strip():
            raise ConfigError(problem)
        text = item.strip().replace("\\", "/").strip("/")
        parts = text.split("/")
        if (
            not text
            or Path(item.strip()).is_absolute()
            or item.strip().startswith(("/", "\\"))
            or ":" in text
            or ".." in parts
            or "." in parts
            or parts[0] == ".git"
            or parts[:2] == [".mosscode", "worktrees"]
        ):
            raise ConfigError(problem)
        if text not in links:
            links.append(text)
    return tuple(links)


def _provider(raw: Any, home: Path | None = None, *, catalog: Catalog | None = None) -> ProviderConfig:
    if not isinstance(raw, dict):
        raise ConfigError("providers 的每一项必须是配置对象。")
    allowed = set(ProviderConfig.__dataclass_fields__) - {"catalog", "from_catalog", "entry", "explicit_limits"}
    if set(raw) - allowed:
        raise ConfigError("Provider 包含未知字段，请对照 config.example.yaml。")
    written = raw
    if raw.get("follow") is not None:
        from .follow import resolve

        raw = resolve(raw, home)
    elif raw.get("preset") is not None:
        from .presets import expand

        raw = expand(raw)
    for key in ("name", "protocol", "model"):
        if not isinstance(raw.get(key), str) or not raw[key].strip():
            raise ConfigError(f"Provider 的 {key} 必须是非空字符串。")
    data = dict(raw)
    raw_proto = data["protocol"].strip()
    if raw_proto in RETIRED_PROTOCOLS:
        raise ConfigError(
            f"protocol: {raw_proto}（本机 CLI 代理协议）已移除；请改用 anthropic-messages、openai-responses 或 "
            "openai-chat-completions 标准 API 协议，或使用 follow: claude-code / codex。"
        )
    data["protocol"] = ALIASES.get(raw_proto, raw_proto)
    if data["protocol"] not in PROTOCOLS:
        raise ConfigError("protocol 必须是 anthropic-messages、openai-responses 或 openai-chat-completions。")
    url = data.get("base_url")
    if url is not None:
        if not isinstance(url, str):
            raise ConfigError("base_url 必须是 HTTP(S) URL。")
        parsed = urlsplit(url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc or parsed.username or parsed.password:
            raise ConfigError("base_url 必须是没有嵌入凭据的 HTTP(S) URL。")
    data["model"] = normalize_model_id(data["model"], preset=data.get("preset"), base_url=url)
    for key in CREDENTIAL_FIELDS:
        if key in data and (not isinstance(data[key], str) or not data[key].strip()):
            raise ConfigError(f"{key} 必须是非空字符串。")
    if sum(bool(data.get(key)) for key in CREDENTIAL_FIELDS) > 1:
        raise ConfigError("api_key、api_key_env 和 api_key_keyring 只选择一种。")
    _validate_env_name(data.get("api_key_env"))
    headers = data.get("headers", {})
    if not isinstance(headers, dict) or any(
        not isinstance(k, str) or not isinstance(v, str) for k, v in headers.items()
    ):
        raise ConfigError("headers 必须是字符串键值对象。")
    if "max_output_tokens" in data:
        data["max_output_tokens"] = _positive_int(data["max_output_tokens"], "max_output_tokens")
    retries = data.get("max_retries", ProviderConfig.max_retries)
    if type(retries) is not int or retries < 0:
        raise ConfigError("max_retries 必须是非负整数。")
    timeout = data.get("timeout", 60.0)
    if type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0:
        raise ConfigError("timeout 必须是有限的正数秒数。")
    auth_type = data.get("auth_type", "api_key")
    if isinstance(auth_type, str) and auth_type in RETIRED_AUTH_TYPES:
        raise ConfigError(f"auth_type: {auth_type} 已移除；请改用 api_key、bearer 或 none（仅本机回环地址）。")
    if auth_type not in {"api_key", "bearer", "none"}:
        raise ConfigError("auth_type 必须是 api_key、bearer 或 none。")
    data["auth_type"] = auth_type
    if auth_type == "none" and not is_loopback_url(url):
        raise ConfigError("auth_type: none 仅允许用于本机回环地址（localhost / 127.0.0.1 / ::1）。")
    if is_cleartext_remote_credential_url(url, auth_type=auth_type, headers=headers):
        raise ConfigError(CLEARTEXT_CREDENTIAL_URL_ERROR)
    if type(data.get("stream_usage", False)) is not bool:
        raise ConfigError("stream_usage 必须是布尔值。")
    if type(data.get("include_encrypted_reasoning", True)) is not bool:
        raise ConfigError("include_encrypted_reasoning 必须是布尔值。")
    if data.get("prompt_cache") is not None and type(data["prompt_cache"]) is not bool:
        raise ConfigError("prompt_cache 必须是布尔值或 null。")
    if data.get("images") is not None and type(data["images"]) is not bool:
        raise ConfigError("images 必须是布尔值或 null。")
    if data.get("reasoning") is not None and type(data["reasoning"]) is not bool:
        raise ConfigError("reasoning 必须是布尔值或 null。")
    if data.get("max_tokens_field", "max_tokens") not in {"max_tokens", "max_completion_tokens"}:
        raise ConfigError("max_tokens_field 必须是 max_tokens 或 max_completion_tokens。")
    thinking = data.get("thinking")
    if thinking is True:
        thinking = {"type": "adaptive"}
    elif thinking is False:
        thinking = {"type": "disabled"}
    if thinking is not None:
        if data["protocol"] != "anthropic-messages":
            raise ConfigError("thinking 配置仅用于 Anthropic Messages 协议。")
        if not isinstance(thinking, dict) or thinking.get("type") not in {"adaptive", "enabled", "disabled"}:
            raise ConfigError("thinking.type 必须是 adaptive、enabled 或 disabled。")
        if set(thinking) - {"type", "budget_tokens", "effort"}:
            raise ConfigError("thinking 包含未知字段。")
        if thinking["type"] == "enabled":
            if _positive_int(thinking.get("budget_tokens"), "thinking.budget_tokens") < 1024:
                raise ConfigError("手动思考预算需至少 1024 且小于 max_output_tokens。")
        elif "budget_tokens" in thinking:
            raise ConfigError("budget_tokens 仅用于手动 enabled 模式。")
        if "effort" in thinking and (thinking["type"] != "adaptive" or not isinstance(thinking["effort"], str)):
            raise ConfigError("effort 需用于 adaptive 模式并为字符串。")
    for key in ("context_window", "compact_threshold"):
        if data.get(key) is not None:
            data[key] = _positive_int(data[key], key)
    explicit_limits = tuple(
        key
        for key in ("context_window", "max_output_tokens")
        if (key == "context_window" and data.get("context_window") is not None)
        or (key == "max_output_tokens" and "max_output_tokens" in data)
    )
    _catalog_defaults(data, catalog=catalog)
    data["explicit_limits"] = explicit_limits
    if (
        thinking is not None
        and thinking["type"] == "enabled"
        and not thinking["budget_tokens"] < data["max_output_tokens"]
    ):
        raise ConfigError("手动思考预算需至少 1024 且小于 max_output_tokens。")
    data["thinking"] = thinking
    if data.get("follow"):
        data["entry"] = tuple(written.items())
    config = ProviderConfig(**data)
    problem = config.budget().problem()
    if problem:
        raise ConfigError(f"Provider {config.name}：{problem}")
    return config


def refreshed(config: ProviderConfig, home: Path | None = None) -> ProviderConfig:
    """A following provider read again from the tool it follows (after a switch in CC Switch, say); others as is."""
    return _provider(dict(config.entry), home) if config.follow else config


def catalog_window(info: ModelInfo, output: int | None = None, *, local: bool = False) -> int | None:
    """The catalog's window, when the agent fits in it with this output limit (default: the catalog's)."""
    if output is None:
        output = min(info.max_output_tokens, OUTPUT_CAP) if info.max_output_tokens else ProviderConfig.max_output_tokens
    if info.context_window and ContextBudget.for_provider(info.context_window, output, local=local).problem() is None:
        return info.context_window
    return None


def _catalog_defaults(data: dict, *, catalog: Catalog | None = None) -> None:
    """Fill the window, output limit and image support the configuration leaves out from the model catalog."""
    alias = data.get("catalog_model")
    if alias is not None and (not isinstance(alias, str) or not alias.strip()):
        raise ConfigError("catalog_model 必须是非空字符串。")
    catalog = catalog if catalog is not None else load_catalog()
    info = lookup(data["model"], base_url=data.get("base_url"), protocol=data["protocol"], alias=alias, catalog=catalog)
    if alias and info is None:
        raise ConfigError(
            f"Provider {data['name']}：模型目录中没有 catalog_model {alias}（moss models <关键词> 查找）。"
        )
    explicit_output = "max_output_tokens" in data
    local = is_loopback_url(data.get("base_url"))
    filled = []
    if info is not None:
        if not explicit_output and info.max_output_tokens:
            data["max_output_tokens"] = min(info.max_output_tokens, OUTPUT_CAP)
            filled.append("max_output_tokens")
        output = data.get("max_output_tokens", ProviderConfig.max_output_tokens)
        if local and not explicit_output and info.context_window and info.context_window < STANDARD_MIN_WINDOW:
            output = min(output, max(1_024, info.context_window // 8))
        if data.get("context_window") is None and (window := catalog_window(info, output, local=local)):
            data["context_window"] = window
            filled.append("context_window")
        if data.get("images") is None and info.vision is not None:
            data["images"] = info.vision
            filled.append("images")
    if local and not explicit_output and data.get("context_window") and data["context_window"] < STANDARD_MIN_WINDOW:
        data["max_output_tokens"] = min(
            data.get("max_output_tokens", ProviderConfig.max_output_tokens),
            max(1_024, data["context_window"] // 8),
        )
    data.setdefault("max_output_tokens", ProviderConfig.max_output_tokens)
    data["catalog"], data["from_catalog"] = info, tuple(filled)


def _web_search(raw: Any) -> WebSearchConfig | None:
    if raw is None:
        return None
    if not isinstance(raw, dict) or set(raw) - {"provider", *CREDENTIAL_FIELDS}:
        raise ConfigError("web_search 只支持 provider、api_key_env、api_key_keyring、api_key 字段。")
    if raw.get("provider") not in SEARCH_PROVIDERS:
        raise ConfigError("web_search.provider 需为 " + "、".join(SEARCH_PROVIDERS) + " 之一。")
    for key in CREDENTIAL_FIELDS:
        if key in raw and (not isinstance(raw[key], str) or not raw[key].strip()):
            raise ConfigError(f"web_search.{key} 必须是非空字符串。")
    if sum(bool(raw.get(key)) for key in CREDENTIAL_FIELDS) != 1:
        raise ConfigError(
            "web_search 需要 api_key_env（环境变量名）、api_key_keyring（凭据管理器中的名称）或 api_key（密钥）中的一个。"
        )
    _validate_env_name(raw.get("api_key_env"))
    return WebSearchConfig(raw["provider"], raw.get("api_key_env"), raw.get("api_key"), raw.get("api_key_keyring"))


def config_candidates(cwd: Path | None = None, home: Path | None = None) -> tuple[Path, ...]:
    """A config.yaml in the working directory is a project's own file, not ours."""
    cwd = Path.cwd() if cwd is None else cwd
    home = Path.home() if home is None else home
    project, user = cwd / ".mosscode" / "config.yaml", home / ".mosscode" / "config.yaml"
    same = os.path.normcase(os.path.abspath(project)) == os.path.normcase(os.path.abspath(user))
    return (user,) if same else (project, user)


ENV_PROVIDER_ORDER: tuple[tuple[str, str], ...] = (
    ("ANTHROPIC_API_KEY", "anthropic"),
    ("OPENAI_API_KEY", "openai"),
    ("DEEPSEEK_API_KEY", "deepseek"),
    ("GEMINI_API_KEY", "gemini"),
    ("OPENROUTER_API_KEY", "openrouter"),
    ("DASHSCOPE_API_KEY", "qwen"),
    ("MOONSHOT_API_KEY", "kimi"),
    ("ZHIPUAI_API_KEY", "glm"),
)


def find_config(cwd: Path | None = None, home: Path | None = None) -> Path:
    """Project file, then the user file; the first one wins."""
    candidates = config_candidates(cwd, home)
    for path in candidates:
        if path.is_file():
            return path
    raise ConfigError(
        "找不到配置文件，已查找："
        + "、".join(str(p) for p in candidates)
        + "。运行 moss setup 创建配置、设置 ANTHROPIC_API_KEY / OPENAI_API_KEY 等环境变量，或通过 --config 指定。"
    )


def settings_from_env(
    environ: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> Settings | None:
    """Synthesize zero-config Settings from standard `*_API_KEY` environment variables when no config file exists."""
    env = os.environ if environ is None else environ
    matched = [(var, preset_key) for var, preset_key in ENV_PROVIDER_ORDER if str(env.get(var) or "").strip()]
    if not matched:
        return None
    model_override = str(env.get("MOSSCODE_MODEL") or "").strip() or None
    cat = load_catalog()
    providers: list[ProviderConfig] = []
    for idx, (var, preset_key) in enumerate(matched):
        entry: dict[str, Any] = {"name": preset_key, "preset": preset_key, "api_key_env": var}
        if idx == 0 and model_override is not None:
            entry["model"] = model_override
        providers.append(_provider(entry, home, catalog=cat))
    return Settings(providers=tuple(providers), default_provider=providers[0].name, source=None)


def render_config(provider: dict[str, Any]) -> str:
    """The file `moss setup` writes, with one provider made the default."""
    import yaml

    body = yaml.safe_dump(
        {"default_provider": provider["name"], "providers": [provider]}, sort_keys=False, allow_unicode=True
    )
    return (
        "# MossCode 配置，由 moss setup 生成。\n"
        "# 字段说明见 config.example.yaml；追加 Provider：在 providers 下再写一项。\n" + body
    )


def load_settings(path: str | Path, home: Path | None = None) -> Settings:
    import yaml

    try:
        content = Path(path).read_bytes()
        raw = yaml.safe_load(content.decode("utf-8"))
    except OSError:
        raise ConfigError("无法读取配置文件，请检查 --config 路径。") from None
    except (yaml.YAMLError, UnicodeError):
        raise ConfigError("配置文件需为有效的 UTF-8 YAML。") from None
    if not isinstance(raw, dict) or not isinstance(raw.get("providers"), list) or not raw["providers"]:
        raise ConfigError("配置需包含非空 providers 列表。")
    if set(raw) - {
        "providers",
        "default_provider",
        "system_prompt",
        "max_iterations",
        "run_budget",
        "shell",
        "auto_compact",
        "context_collapse",
        "persist_sessions",
        "memory",
        "auto_memory",
        "memory_provider",
        "agent_auto_background",
        "agent_max_background",
        "command_max_background",
        "command_auto_background",
        "todo_tool",
        "goal_max_turns",
        "goal_provider",
        "worktree_links",
        "worktree_stale_hours",
        "team_max_members",
        "teammate_mode",
        "coordinator_mode",
        "web_search",
        "claude_directories",
        "command_env",
        "sandbox",
        "preset",
    }:
        raise ConfigError("配置顶层包含未知字段。")
    cat = load_catalog()
    providers = tuple(_provider(item, home, catalog=cat) for item in raw["providers"])
    if len({p.name for p in providers}) != len(providers):
        raise ConfigError("Provider name 不能重复。")
    default = raw.get("default_provider")
    system = raw.get("system_prompt", Settings.__dataclass_fields__["system_prompt"].default)
    if default is not None and (not isinstance(default, str) or not default.strip()):
        raise ConfigError("default_provider 需为非空配置名称；不设置时多配置启动会显示选择列表。")
    if not isinstance(system, str):
        raise ConfigError("system_prompt 必须是字符串。")
    iterations = _positive_int(raw.get("max_iterations", Settings.max_iterations), "max_iterations")
    run_budget = raw.get("run_budget", {})
    if (
        not isinstance(run_budget, dict)
        or set(run_budget) - {"requests", "tokens"}
        or any(type(v) is not int or v < 0 for v in run_budget.values())
    ):
        raise ConfigError("run_budget 仅支持 requests、tokens，值为非负整数（0 不限制）。")
    shell = raw.get("shell", Settings.shell)
    if not isinstance(shell, str) or not shell.strip():
        raise ConfigError("shell 需为 auto、bash、powershell 或 shell 可执行文件路径。")
    switches = {}
    for key in ("auto_compact", "context_collapse", "persist_sessions", "memory", "auto_memory", "todo_tool"):
        switches[key] = raw.get(key, True)
        if type(switches[key]) is not bool:
            raise ConfigError(f"{key} 必须是布尔值。")
    memory_provider = raw.get("memory_provider")
    if memory_provider is not None and memory_provider not in {p.name for p in providers}:
        raise ConfigError("memory_provider 必须是已配置的 Provider 名称。")
    goal_turns = raw.get("goal_max_turns", Settings.goal_max_turns)
    if type(goal_turns) is not int or not 1 <= goal_turns <= 1000:
        raise ConfigError("goal_max_turns 需为 1–1000 之间的整数。")
    goal_provider = raw.get("goal_provider")
    if goal_provider is not None and goal_provider not in {p.name for p in providers}:
        raise ConfigError("goal_provider 必须是已配置的 Provider 名称。")
    auto_background = raw.get("agent_auto_background", Settings.agent_auto_background)
    if type(auto_background) not in {int, float} or not 0 <= auto_background <= 3600:
        raise ConfigError("agent_auto_background 需为 0–3600 之间的秒数（0 表示不自动转入后台）。")
    max_background = _positive_int(
        raw.get("agent_max_background", Settings.agent_max_background), "agent_max_background"
    )
    commands = raw.get("command_max_background", Settings.command_max_background)
    if type(commands) is not int or not 0 <= commands <= 64:
        raise ConfigError("command_max_background 需为 0–64 之间的整数（0 表示关闭后台命令）。")
    command_auto = raw.get("command_auto_background", Settings.command_auto_background)
    if type(command_auto) not in {int, float} or not 0 <= command_auto <= 600:
        raise ConfigError("command_auto_background 需为 0–600 之间的秒数（0 表示前台命令不自动转入后台）。")
    links = _links(raw.get("worktree_links", []))
    stale = raw.get("worktree_stale_hours", Settings.worktree_stale_hours)
    if type(stale) not in {int, float} or not 0 <= stale <= 8760:
        raise ConfigError("worktree_stale_hours 需为 0–8760 之间的小时数（0 表示不自动清理）。")
    claude_directories = raw.get("claude_directories", Settings.claude_directories)
    if type(claude_directories) is not bool:
        raise ConfigError("claude_directories 必须是布尔值。")
    keep, drop = _command_env(raw.get("command_env"))
    runtime_preset = _runtime_preset(raw.get("preset"))
    sandbox, ignored, digest = _sandbox(raw.get("sandbox")), [], ""
    if is_project_file(path, home):
        digest = hashlib.sha256(content).hexdigest()
        user_sandbox, user_keep, user_drop, user_preset = _user_sections(home)
        sandbox, ignored = _tighten(user_sandbox, sandbox, set(raw.get("sandbox") or ()))
        if set(keep) - set(user_keep):
            ignored.append("command_env.keep")
        keep, drop = user_keep, user_drop + tuple(name for name in drop if name not in user_drop)
        if "preset" in raw and runtime_preset != user_preset:
            ignored.append("preset")
        runtime_preset = user_preset
    settings = Settings(
        providers,
        default,
        stable_prompt(system),
        iterations,
        Path(path),
        shell.strip(),
        memory_provider=memory_provider,
        run_budget=run_budget,
        goal_max_turns=goal_turns,
        goal_provider=goal_provider,
        agent_auto_background=float(auto_background),
        agent_max_background=max_background,
        command_max_background=commands,
        command_auto_background=float(command_auto),
        worktree_links=links,
        worktree_stale_hours=float(stale),
        web_search=_web_search(raw.get("web_search")),
        claude_directories=claude_directories,
        command_env_keep=keep,
        command_env_drop=drop,
        sandbox=sandbox,
        ignored=tuple(ignored),
        project_digest=digest,
        preset=runtime_preset,
        **switches,
    )
    settings.select()
    return settings
