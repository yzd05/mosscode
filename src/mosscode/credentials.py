"""API keys: reading them from the system credential manager, and keeping them out of what commands and the model see.

Two process-wide sets are filled once the configuration is read: the variable names that hold keys, which child
processes do not inherit, and the key values, which are hidden wherever they appear in tool output or in messages
joining the history. A key the model never sees cannot end up in a reply, a transcript or the service's logs.
"""

from __future__ import annotations

import os
from collections.abc import Iterable, Mapping
from typing import Any

from .redaction import (
    MIN_SECRET as MIN_SECRET,
)
from .redaction import (
    PLACEHOLDER as PLACEHOLDER,
)
from .redaction import (
    SECRET_HEADER as SECRET_HEADER,
)
from .redaction import (
    forget_secrets,
)
from .redaction import (
    redact as redact,
)
from .redaction import (
    redact_value as redact_value,
)
from .redaction import (
    remember as remember,
)

SERVICE = "mosscode"

_names: set[str] = set()


class KeyringError(Exception):
    """The credential manager is not available or refused the operation; the message says why in Chinese."""


def _fold(name: str) -> str:
    return name.upper() if os.name == "nt" else name


def hide_variable(name: str | None) -> None:
    if name:
        _names.add(_fold(name))


def forget_all() -> None:
    """Tests only: start from an empty set."""
    _names.clear()
    forget_secrets()


def protect_providers(providers: Iterable[Any], *, include_keyring: bool = True) -> None:
    """Register provider env var names and secret values without modifying command_env keep/drop policy."""
    for config in providers:
        hide_variable(config.api_key_env)
        if config.api_key_env:
            remember(os.environ.get(config.api_key_env))
        remember(config.api_key)
        if include_keyring and config.api_key_keyring:
            try:
                remember(keyring_get(config.api_key_keyring))
            except KeyringError:
                pass
        for header, value in getattr(config, "headers", {}).items():
            if SECRET_HEADER.search(header):
                remember(value)


def protect(settings) -> None:
    """Register the keys a configuration names; keys in the credential manager are read now so all are known."""
    from .command_env import configure

    configure(settings.command_env_keep, settings.command_env_drop)
    protect_providers((*settings.providers, *((settings.web_search,) if settings.web_search else ())))


def child_environment(env: Mapping[str, str] | None) -> dict[str, str] | None:
    """env (or this process's environment for None) without the variables that hold keys."""
    if not _names:
        return None if env is None else dict(env)
    source = os.environ if env is None else env
    return {name: value for name, value in source.items() if _fold(name) not in _names}


def placeholder_problem(text: str) -> str | None:
    if PLACEHOLDER not in text:
        return None
    return (
        f"内容包含 {PLACEHOLDER}：这是读取结果中替换掉的真实密钥，写入会用占位符覆盖它。"
        "请只修改其他部分，edit_file 的 new_text 不要包含这段占位符。"
    )


def _backend():
    import keyring
    from keyring.errors import KeyringError as Failure
    from keyring.errors import NoKeyringError

    return keyring, Failure, NoKeyringError


NO_BACKEND = "这台机器没有可用的系统凭据管理器（Linux 需要 Secret Service，例如 GNOME Keyring）；请改用 api_key_env"


def _call(action: str, *args):
    keyring, failure, missing = _backend()
    try:
        return getattr(keyring, action)(SERVICE, *args)
    except missing:
        raise KeyringError(NO_BACKEND) from None
    except failure as exc:
        raise KeyringError(f"系统凭据管理器拒绝了操作：{exc}") from None


def keyring_get(name: str) -> str | None:
    value = _call("get_password", name)
    remember(value)
    return value or None


def keyring_set(name: str, value: str) -> None:
    remember(value)
    _call("set_password", name, value)


def keyring_delete(name: str) -> bool:
    """False when there was no such entry."""
    if keyring_get(name) is None:
        return False
    _call("delete_password", name)
    return True


def keyring_problem() -> str | None:
    """Why the credential manager cannot be used, or None."""
    keyring, _, _ = _backend()
    from keyring.backends.fail import Keyring as Fail

    kr = keyring.get_keyring()
    if isinstance(kr, Fail):
        return NO_BACKEND
    if "wsl_dpapi" in type(kr).__module__:
        try:
            import cryptography  # noqa: F401
        except Exception as exc:
            return f"系统凭据管理器缺少加密依赖：{exc}"
    try:
        _call("get_password", "__mosscode_probe__")
    except KeyringError as exc:
        return str(exc)
    return None


def keyring_label() -> str:
    """The credential store's name for messages, e.g. Windows 凭据管理器."""
    keyring, _, _ = _backend()
    module = type(keyring.get_keyring()).__module__
    for part, label in (
        ("Windows", "Windows 凭据管理器"),
        ("macOS", "macOS 钥匙串"),
        ("SecretService", "Secret Service"),
    ):
        if part in module:
            return label
    return "系统凭据管理器"


def plaintext_notice(settings, root) -> str | None:
    """A key written in plain text in a configuration inside the project, where the model's tools can read it."""
    source = settings.source
    plain = [config.name for config in settings.providers if config.api_key and not config.follow] + (
        ["web_search"] if settings.web_search and settings.web_search.api_key else []
    )
    if source is None or not plain:
        return None
    try:
        inside = source.resolve().is_relative_to(root.resolve())
    except OSError:
        return None
    if not inside:
        return None
    name = plain[0]
    return (
        f"配置文件 {source.name} 在项目目录中，并明文保存了 {'、'.join(plain)} 的密钥。模型读到时会隐藏密钥，"
        f"但更稳妥的做法是运行 moss key set {name} 保存到系统凭据管理器，并把配置中的 api_key 换成 api_key_keyring: {name}。"
    )
