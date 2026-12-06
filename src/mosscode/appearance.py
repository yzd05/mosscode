"""Terminal colors, the logo and the startup banner."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from .commands import KEY_HELP as KEY_HELP
from .terminal_theme import is_light
from .version import version

if TYPE_CHECKING:
    from rich.console import Group
    from rich.text import Text
    from textual.theme import Theme

TEXT_COLOR = "ansi_default"
LIGHT_BACKGROUND = is_light()
TOOL_SUCCESS_COLOR = "#1a7f37" if LIGHT_BACKGROUND else "#8bd5a6"
PARAMETER_COLOR = "#0969da" if LIGHT_BACKGROUND else "#6fa8ff"
OPERATION_COLOR = "#9a6700" if LIGHT_BACKGROUND else "#e3b95f"
ERROR_COLOR = "#cf222e" if LIGHT_BACKGROUND else "#e87983"
COMMAND_HIGHLIGHT_COLOR = "#1f4fd8" if LIGHT_BACKGROUND else "#3673ff"
BRAND_COLOR = "#8250df" if LIGHT_BACKGROUND else "#b48cff"
MUTED_COLOR = "#6e7781" if LIGHT_BACKGROUND else "#8b929c"
RULE_COLOR = "#9ea5ae" if LIGHT_BACKGROUND else "#5c636e"
USER_MESSAGE_BACKGROUND = "#eef2f7" if LIGHT_BACKGROUND else "#232833"
USER_MESSAGE_COLOR = "#1f2328" if LIGHT_BACKGROUND else "#eef2f7"
DIFF_ADD_BG = "#e6f6ec" if LIGHT_BACKGROUND else "#11261d"
DIFF_ADD_WORD_FG = "#116329" if LIGHT_BACKGROUND else "#a9e8c0"
DIFF_ADD_WORD_BG = "#b6ebc7" if LIGHT_BACKGROUND else "#1c4432"
DIFF_DEL_BG = "#ffebe9" if LIGHT_BACKGROUND else "#2a151a"
DIFF_DEL_WORD_FG = "#a40e26" if LIGHT_BACKGROUND else "#f5a0a8"
DIFF_DEL_WORD_BG = "#ffc8c4" if LIGHT_BACKGROUND else "#4e2029"

LOGO_HEIGHTS = (1, 1, 2, 2, 3, 4, 5, 6, 7, 9, 11, 13, 16)
LOGO_COLORS = ("#d5dbf0", "#5b7cfa", "#1d2b7a") if LIGHT_BACKGROUND else ("#3b3f55", "#7aa2ff", "#e0e7ff")
LOGO_LINES = 2
EIGHTHS = " ▁▂▃▄▅▆▇█"
STARTUP_TIP = "/help 命令 · @ 引用文件 · ! 执行命令"


TERMINAL_CSS = """
App, Screen, * {
    color: ansi_default !important;
    text-opacity: 100% !important;
    opacity: 1 !important;
    background: ansi_default !important;
    background-tint: transparent !important;
    tint: transparent !important;
    scrollbar-background: ansi_default;
    scrollbar-background-hover: ansi_default;
    scrollbar-background-active: ansi_default;
    scrollbar-corner-color: ansi_default;
}
Input > .input--placeholder, Input > .input--suggestion {
    color: ansi_default !important;
    text-style: none !important;
}
Markdown MarkdownBlock > .code_inline {
    background: ansi_default !important;
}
Input > .input--cursor {
    color: $foreground;
    background: ansi_default !important;
    text-style: reverse;
}
Input > .input--selection {
    color: $primary;
    background: ansi_default !important;
    text-style: bold underline;
}
OptionList:focus > .option-list--option-highlighted {
    color: $primary;
    background: ansi_default !important;
    text-style: bold;
}
"""


BACKGROUND = "#ffffff" if LIGHT_BACKGROUND else "#0c0c0c"


def moss_themes() -> tuple[Theme, ...]:
    from textual.theme import Theme

    variables = {
        name: TEXT_COLOR
        for name in (
            "text",
            "text-muted",
            "text-disabled",
            "foreground-muted",
            "input-cursor-foreground",
            "link-color",
            "link-color-hover",
        )
    }
    variables["input-cursor-background"] = "ansi_default"
    return (
        Theme(
            name="moss-dark",
            primary=TEXT_COLOR,
            secondary=TEXT_COLOR,
            accent=TEXT_COLOR,
            foreground=TEXT_COLOR,
            background=BACKGROUND,
            surface=BACKGROUND,
            panel=BACKGROUND,
            success=TEXT_COLOR,
            warning=TEXT_COLOR,
            error=TEXT_COLOR,
            dark=not LIGHT_BACKGROUND,
            variables=variables,
        ),
    )


def blend(stops: tuple[str, ...], position: float) -> str:
    """The color at `position` (0 to 1) along evenly spaced `stops`."""
    span = min(1.0, max(0.0, position)) * (len(stops) - 1)
    index = min(len(stops) - 2, int(span))
    low, high = (tuple(int(stop[at : at + 2], 16) for at in (1, 3, 5)) for stop in stops[index : index + 2])
    return "#" + "".join(f"{round(a + (b - a) * (span - index)):02x}" for a, b in zip(low, high))


def logo() -> Text:
    from rich.style import Style
    from rich.text import Text

    art = Text(no_wrap=True)
    for line in range(LOGO_LINES):
        if line:
            art.append("\n")
        floor = 8 * (LOGO_LINES - 1 - line)
        for column, height in enumerate(LOGO_HEIGHTS):
            fill = min(8, max(0, height - floor))
            color = blend(LOGO_COLORS, column / (len(LOGO_HEIGHTS) - 1))
            art.append(EIGHTHS[fill], Style(color=color) if fill else None)
    return art


def current_branch(directory: Path) -> str:
    """The checked-out branch, read from Git's files so that drawing the banner never waits for a process."""
    for folder in (directory, *directory.parents):
        marker = folder / ".git"
        try:
            if marker.is_file():
                marker = folder / marker.read_text(encoding="utf-8").partition("gitdir:")[2].strip()
            head = (marker / "HEAD").read_text(encoding="utf-8").strip()
        except (OSError, UnicodeDecodeError):
            continue
        return head.removeprefix("ref: refs/heads/") if head.startswith("ref: ") else head[:7]
    return ""


def short_path(path: Path) -> str:
    try:
        return str(Path("~") / path.relative_to(Path.home()))
    except (ValueError, RuntimeError):
        return str(path)


def startup_banner(provider: str) -> Group:
    from rich.console import Group
    from rich.style import Style
    from rich.table import Table
    from rich.text import Text

    muted = Style(color=MUTED_COLOR)
    info = Text(no_wrap=True, overflow="ellipsis")
    info.append("MossCode", Style(bold=True))
    info.append(f" v{version()}", muted)
    info.append("\n" + provider)
    top = Table.grid(padding=(0, 2), expand=True)
    top.add_column(width=len(LOGO_HEIGHTS), no_wrap=True)
    top.add_column(ratio=1, no_wrap=True, overflow="ellipsis")
    top.add_row(logo(), info)
    directory = Path.cwd()
    where = Text(short_path(directory), muted, no_wrap=True, overflow="ellipsis")
    if branch := current_branch(directory):
        where.append("  " + branch)
    return Group(top, Text(""), where)


def compact_notice(event) -> str:
    """One line for a finished or failed compaction, shared by the TUI and headless text output."""
    if hasattr(event, "results"):
        return f"✓ 已清理较早的工具结果 · {event.results} 个 · 约 {event.tokens} Token"
    if hasattr(event, "after"):
        return f"✓ 已折叠较早的对话 · {event.messages} 条消息 · 约 {event.before} → {event.after} Token"
    if hasattr(event, "removed"):
        return (
            f"✓ 已压缩上下文 · {event.removed} 条消息 → 摘要 · 约 {event.summary_tokens} Token"
            f" · 用时 {event.elapsed:.1f}s"
        )
    if event.code == "nothing":
        return "└ " + event.reason
    if event.code == "restore":
        return "! " + event.reason
    if event.manual:
        return "! 压缩上下文失败：" + event.reason
    notice = f"! 自动压缩上下文失败（连续 {event.consecutive} 次）：{event.reason}"
    if event.paused:
        notice += "\n  自动压缩已暂停，可以 /compact 手动重试或 /clear"
    return notice
