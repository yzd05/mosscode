"""`moss config`: print a read-only summary of the active model configuration."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from pathlib import Path

from .config import ConfigError, find_config, load_settings, settings_from_env


def _status_report(
    home: Path | None,
    config_path: Path | None,
    write: Callable[[str], None],
    err_write: Callable[[str], None],
) -> int:
    path: Path | None = config_path
    settings = None
    try:
        path = config_path if config_path is not None else find_config(home=home)
        settings = load_settings(path, home)
    except ConfigError as exc:
        if config_path is None:
            settings = settings_from_env(home=home)
        if settings is None:
            err_write(f"moss config：{exc}")
            return 1
        path = None
    write(f"配置文件：{path}" if path is not None else "配置文件：未创建（当前使用环境变量零配置模式）")
    if settings.preset != "standard":
        write(f"运行预设：{settings.preset}（6 工具本机小窗口护栏模式）")
    active_name = settings.default_provider or (settings.providers[0].name if len(settings.providers) == 1 else "")
    for provider in settings.providers:
        if provider.api_key_keyring:
            cred = f"系统凭据管理器（{provider.api_key_keyring}）"
        elif provider.api_key_env:
            cred = f"环境变量（{provider.api_key_env}）"
        elif provider.auth_type == "none":
            cred = "免密钥（本机回环）"
        elif provider.follow:
            cred = f"跟随 {provider.follow}"
        else:
            cred = "配置文件明文密钥"
        mark = " [当前使用]" if provider.name == active_name else " [备用]"
        write(f"  - {provider.name}{mark} · {provider.protocol} / {provider.model} · {cred}")
    write("提示：运行 `moss setup --add` 添加提供方，或在交互会话中输入 `/connect`、`/model` 管理模型。")
    return 0


def main(
    argv: list[str] | None = None,
    *,
    home: Path | None = None,
    write: Callable[[str], None] = print,
    err_write: Callable[[str], None] | None = None,
) -> int:
    err = err_write or (lambda msg: print(msg, file=sys.stderr))
    command = argparse.ArgumentParser(
        prog="moss config",
        description="查看当前生效的模型提供方配置概要。",
    )
    command.add_argument("--config", help="指定要查看的配置文件路径")
    args = command.parse_args(argv)
    target_config = Path(args.config) if args.config else None
    return _status_report(home, target_config, write, err)
