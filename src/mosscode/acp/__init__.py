"""Agent Client Protocol (ACP) adapter for MossCode."""

from __future__ import annotations

__all__ = [
    "AcpLaunchOptions",
    "AcpSession",
    "MossCodeAcpAgent",
    "main",
    "parse_acp_args",
    "serve_acp",
]


def __getattr__(name: str):
    if name == "MossCodeAcpAgent":
        from .app import MossCodeAcpAgent

        return MossCodeAcpAgent
    if name in {"AcpLaunchOptions", "main", "parse_acp_args", "serve_acp"}:
        from . import cli

        return getattr(cli, name)
    if name == "AcpSession":
        from .session import AcpSession

        return AcpSession
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
