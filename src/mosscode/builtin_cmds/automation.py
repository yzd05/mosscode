"""Goal and git worktree slash commands."""

from __future__ import annotations

from datetime import datetime

from ..commands import CommandContext
from ..goal import GOAL, MAX_CONDITION, continue_prompt, elapsed_text
from ..messages import ProviderError
from ..usage import approx_tokens

GOAL_CLEAR_WORDS = frozenset({"clear", "stop", "off", "cancel", "清除"})
GOAL_ENDED = {"achieved": "已达成", "impossible": "无法达成", "cleared": "已清除"}
GOAL_USAGE = f"用法：/goal <条件>（最多 {MAX_CONDITION} 字）设置目标并开始 · /goal 查看或继续 · /goal clear 清除"


def goal_report(conversation) -> str:
    goal = getattr(conversation, "goal", None)
    if goal is None:
        last = getattr(conversation, "last_goal", None)
        if last is None:
            return "当前没有目标。" + GOAL_USAGE
        condition, event, reason = last
        lines = [f"当前没有目标。最近一次目标{GOAL_ENDED.get(event, event)}：{condition}"]
        if reason:
            lines.append(f"  理由：{reason}")
        return "\n".join(lines)
    from time import monotonic

    state = f"已暂停（{goal.paused}）" if goal.paused else "进行中"
    lines = [
        f"◎ 目标{state}",
        f"  条件：{goal.condition}",
        f"  已运行 {elapsed_text(monotonic() - goal.started)} · {goal.turns}/{goal.budget} 轮"
        f" · {approx_tokens(conversation.goal_tokens())} Token",
    ]
    if goal.reason:
        lines.append(f"  最近一次判断：尚未达成。{goal.reason}")
    return "\n".join(lines)


def _goal_reads(argument: str) -> bool:
    """Showing and clearing are safe during a run; setting a goal waits."""
    return not argument.strip() or argument.strip().lower() in GOAL_CLEAR_WORDS


async def _goal(ctx: CommandContext, argument: str) -> None:
    conversation = ctx.conversation
    argument = argument.strip()
    if argument.lower() in GOAL_CLEAR_WORDS:
        goal = conversation.clear_goal()
        ctx.ui.refresh_status()
        await ctx.ui.note("└ 已清除目标。" if goal is not None else "└ 当前没有目标。")
        return
    if not argument:
        goal = conversation.goal
        await ctx.ui.note(goal_report(conversation))
        if goal is not None and conversation.resume_goal():
            ctx.ui.refresh_status()
            await ctx.ui.note("└ 已继续目标。")
            await ctx.ui.submit(continue_prompt(goal.reason), synthetic=GOAL)
        return
    try:
        conversation.set_goal(argument)
    except (ValueError, ProviderError) as exc:
        await ctx.ui.note(f"└ {exc}")
        return
    ctx.ui.refresh_status()
    await ctx.ui.note(
        f"└ 已设置目标：每轮结束后判断是否达成，未达成时自动继续（最多 {conversation.goal.budget} 轮）。"
        "Esc 暂停，/goal clear 清除。"
    )
    await ctx.ui.submit(argument, command=f"/goal {argument}")


WORKTREE_USAGE = (
    "用法：/worktree [list] · /worktree create <名称> · /worktree remove <名称> [--discard] · /worktree clean"
)


def worktree_manager(conversation):
    """(manager, problem)."""
    from ..worktree import WorktreeError

    getter = getattr(conversation, "worktree_manager", None)
    if getter is None:
        return None, "当前会话不支持工作树。"
    try:
        return getter(), ""
    except WorktreeError as exc:
        return None, f"工作树不可用：{exc}"


def _when(stamp: str) -> str:
    try:
        return datetime.fromisoformat(stamp).astimezone().strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError):
        return stamp or "未知"


async def worktree_report(manager) -> str:
    entries = await manager.entries()
    if not entries:
        return "没有 MossCode 管理的工作树。/worktree create <名称> 创建一个；子 Agent 隔离运行时会自动创建。"
    lines = [f"工作树（{len(entries)}）"]
    for entry in entries:
        meta = entry.meta
        if meta is None:
            lines.append(f"  {entry.name}  {entry.status}")
            continue
        lines.append(f"  {meta.name}  {'手动' if meta.manual else '临时'}  {entry.status}")
        lines.append(
            f"    分支 {meta.branch}，基于 {meta.base[:7]}，创建于 {_when(meta.created)}；{manager.display(meta.path)}"
        )
    lines.append("/worktree remove <名称> 删除；/worktree clean 清理过期的临时工作树。")
    return "\n".join(lines)


def clean_text(report, *, automatic: bool = False) -> str:
    if automatic:
        return f"└ 已自动清理 {len(report.removed)} 个过期的临时工作树：{'、'.join(report.removed)}"
    lines = [
        f"└ 已删除 {len(report.removed)} 个，跳过 {len(report.skipped)} 个"
        + (f"：{'、'.join(report.removed)}" if report.removed else "。")
    ]
    lines.extend(f"  {name}：{reason}" for name, reason in report.skipped)
    return "\n".join(lines)


async def _worktree(ctx: CommandContext, argument: str) -> None:
    from ..worktree import WorktreeError

    action, _, rest = argument.strip().partition(" ")
    rest = rest.strip()
    manager, problem = worktree_manager(ctx.conversation)
    if manager is None:
        await ctx.ui.note(problem)
        return
    try:
        if action in ("", "list") and not rest:
            await ctx.ui.note(await worktree_report(manager))
        elif action == "create" and rest and " " not in rest:
            created = await manager.create(rest)
            meta = created.meta
            root = manager.root_in(meta)
            head = f"工作树 {meta.name} 已存在" if created.resumed else f"已创建工作树 {meta.name}"
            lines = [
                f"└ {head}：{manager.display(meta.path)}",
                f"  分支 {meta.branch}，基于 {meta.base[:7]}",
                *(f"  ! {warning}" for warning in created.warnings),
                *(["  ! 主目录有未提交的改动，它们不在这个工作树中"] if created.dirty else []),
                f'  在另一个终端中进入：cd "{root}"',
            ]
            await ctx.ui.note("\n".join(lines))
        elif action == "remove" and rest:
            words = rest.split()
            discard = "--discard" in words
            names = [word for word in words if word != "--discard"]
            if len(names) != 1:
                await ctx.ui.note(WORKTREE_USAGE)
                return
            changes = await manager.remove(names[0], discard=discard)
            dropped = f"（已丢弃：{changes.describe()}）" if changes.any else ""
            await ctx.ui.note(f"└ 已删除工作树 {names[0]} 和它的分支{dropped}。")
        elif action == "clean" and not rest:
            await ctx.ui.note(clean_text(await manager.clean()))
        else:
            await ctx.ui.note(WORKTREE_USAGE)
    except WorktreeError as exc:
        await ctx.ui.note(f"! {exc}")


def _worktree_names(ctx: CommandContext):
    choices = [
        ("list", "列出工作树"),
        ("create", "创建或恢复工作树"),
        ("remove", "删除工作树"),
        ("clean", "清理过期的临时工作树"),
    ]
    manager, _ = worktree_manager(ctx.conversation) if getattr(ctx.conversation, "_worktrees", None) else (None, "")
    if manager is not None:
        choices.extend(
            (f"remove {meta.name}", "删除 · " + ("手动" if meta.manual else "临时")) for _, meta in manager.metas()
        )
    return choices


def _worktree_reads(argument: str) -> bool:
    """Listing is safe during a run."""
    return argument.strip() in ("", "list")
