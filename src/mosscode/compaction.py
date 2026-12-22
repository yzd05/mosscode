"""Layer 2: summarize older messages in one tool-free request; keep recent ones verbatim.

Pure with respect to the agent: returns a new history or raises CompactionError, never mutates the input.
"""

import math
import re
from collections.abc import Sequence
from contextlib import aclosing
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Literal, Protocol, runtime_checkable

from .context import ContextBudget, estimate_message, estimate_messages, estimate_text
from .images import ImageRef
from .limits import stream
from .messages import NOTIFICATION, Collapse, Completed, ContentBlock, Message, ProviderError, ToolResult
from .tool_budget import ResultStore


@runtime_checkable
class RecordStore(Protocol):
    """Storage boundary for writing compaction and collapse transcript records."""

    def write_record(self, text: str, name: str = "compact") -> Path: ...


KEEP_TOKENS = 10_000
KEEP_MESSAGES = 5
KEEP_SHARE = 0.4
QUOTE_TOKENS = 8_000
QUOTE_CLIP = 200
RESULT_CLIP = 2_000
SHRINK_STEPS = 3
DROP_SHARE = 0.2
BOUNDARY = "compact"
COLLAPSE = "collapse"
SUMMARIES = (BOUNDARY, COLLAPSE)
QUOTE = "\n\n▸ "
CLIPPED = " …（较长，原文见记录文件）"
NOTHING = "没有可压缩的内容：对话中只有最近一轮。"
CLEARABLE = frozenset(
    {"read_file", "grep", "glob", "repo_map", "execute_command", "web_fetch", "web_search", "task_output"}
)
CLEAR_MINIMUM = 300
CLEAR_TARGET = 0.5
CLEAR_NOTE = 100
COLLAPSE_TARGET = 0.6
COLLAPSE_LIMIT = 2
COLLAPSE_SUMMARY = 2_000

SYSTEM = "你是对话摘要器。禁止调用任何工具，只输出纯文本；任何工具调用都会被拒绝，本次任务会失败。"

SECTIONS = """1. 主要请求和意图：用户要完成什么，包括后来补充或修改的要求
2. 关键技术概念：涉及的技术、框架、约定
3. 文件和代码段：查看或修改过的文件，各自的原因和改动；关键代码可以简短引用
4. 错误和修复：遇到的错误、原因和修复方式，以及用户对修复的反馈
5. 问题解决过程：已解决的问题和仍在排查的问题
6. 用户的偏好与约束：用户明确提出的做法、禁止事项和风格要求
7. 待办任务：用户要求但尚未完成的事项
8. 当前工作：压缩前正在做什么、做到哪一步、涉及的文件和代码（最详细的一部分）
9. 下一步：与当前工作直接相关的下一步；没有明确的下一步就写“无”"""


class CompactionError(Exception):
    """A safe, user-facing reason. code "nothing" means there was nothing to compact (not a failure)."""

    def __init__(self, reason: str, code: Literal["failed", "nothing", "restore"] = "failed"):
        super().__init__(reason)
        self.code = code


@dataclass(frozen=True)
class Compacted:
    history: list[Message]
    removed: int
    summary_tokens: int
    record: Path | None


def _group_start(history: Sequence[Message], index: int) -> int:
    while index > 0 and history[index].role == "tool":
        index -= 1
    return index


def _only_boundary(messages: Sequence[Message]) -> bool:
    return all(m.synthetic in SUMMARIES for m in messages)


def split_point(history: Sequence[Message], threshold: int) -> int:
    """Index where the kept tail starts; 0 means nothing can be compacted."""
    if not history:
        return 0
    start = _group_start(history, len(history) - 1)
    tokens = estimate_messages(history[start:])
    cap = int(threshold * KEEP_SHARE)
    while start > 0 and (tokens < KEEP_TOKENS or len(history) - start < KEEP_MESSAGES):
        earlier = _group_start(history, start - 1)
        extra = estimate_messages(history[earlier:start])
        if tokens + extra > cap:
            break
        start, tokens = earlier, tokens + extra
    return 0 if _only_boundary(history[:start]) else start


def cut_point(history: Sequence[Message], threshold: int, *, manual: bool = False) -> int:
    """split_point; a manual /compact on a short history keeps only the last group instead."""
    cut = split_point(history, threshold)
    if cut or not manual or not history:
        return cut
    start = _group_start(history, len(history) - 1)
    return 0 if _only_boundary(history[:start]) else start


@dataclass(frozen=True)
class Cleared:
    history: list[Message]
    results: dict[str, ToolResult]
    tokens: int
    paths: tuple[str, ...]


def _clearable(result: ToolResult) -> bool:
    if result.details.get("cleared") or result.images:
        return False
    if result.name not in CLEARABLE and not result.name.startswith("mcp__"):
        return False
    return estimate_text(result.model_text()) > CLEAR_MINIMUM


def clearable_tokens(history: Sequence[Message], cut: int, start: int = 0) -> int:
    """About how much clearing the results from start to cut would free; nothing is written."""
    sizes = [estimate_text(r.model_text()) for m in history[start:cut] for r in m.tool_results if _clearable(r)]
    return sum(max(size - CLEAR_NOTE, 0) for size in sizes)


def _is_file_read(result: ToolResult) -> bool:
    return result.name == "read_file" and not result.is_error and "path" in result.details


def _is_read(result: ToolResult) -> bool:
    return _is_file_read(result) and not result.details.get("outline")


def _cleared(result: ToolResult, session: ResultStore | None) -> ToolResult | None:
    """The note that replaces a result, or None when its content could not be kept anywhere."""
    lead = f"（较早的工具结果已清理以节省上下文，原有约 {estimate_text(result.output)} Token。"
    if _is_file_read(result):
        note = f"{lead}需要其中的内容时重新读取这个文件，不要凭记忆补写。）"
        return replace(result, output=note, details={**result.details, "cleared": True})
    path = result.details.get("persisted")
    if not path:
        if session is None:
            return None
        try:
            path = str(session.persist_result(result.call_id, result.output))
        except OSError:
            return None
    note = f"{lead}完整内容保存在：\n{path}\n需要其中的内容时用 read_file 读取这个文件，不要凭记忆补写。）"
    return replace(result, output=note, details={**result.details, "persisted": path, "cleared": True})


def clear_results(history: Sequence[Message], cut: int, session: ResultStore | None, start: int = 0) -> Cleared:
    """The history with the larger tool results from start to cut replaced by notes; no message is added or removed.

    start skips collapsed messages: they are not sent, and /rewind may bring them back as they were.
    """
    changed: dict[str, ToolResult] = {}
    cleared_paths: list[str] = []
    freed = 0
    updated = list(history)
    for index, message in enumerate(history[:cut]):
        if index < start:
            continue
        results = list(message.tool_results)
        for position, result in enumerate(results):
            note = _cleared(result, session) if _clearable(result) else None
            if note is None:
                continue
            results[position] = changed[result.call_id] = note
            freed += estimate_text(result.model_text()) - estimate_text(note.model_text())
            if _is_read(result):
                cleared_paths.append(result.details["path"])
        if results != list(message.tool_results):
            updated[index] = replace(message, tool_results=tuple(results))
    held = {r.details["path"] for m in updated for r in m.tool_results if _is_read(r) and not r.details.get("cleared")}
    paths = tuple(dict.fromkeys(path for path in cleared_paths if path not in held))
    return Cleared(updated, changed, freed, paths)


def carried_quotes(message: Message) -> list[str]:
    return [b.text[len(QUOTE) :] for b in message.content if b.text.startswith(QUOTE)]


def collect_quotes(removed: Sequence[Message]) -> list[str]:
    """User input in time order, including quotes a previous compaction attached."""
    quotes = []
    for message in removed:
        if message.synthetic in SUMMARIES:
            quotes.extend(carried_quotes(message))
        elif message.role == "user" and message.synthetic is None and message.text.strip():
            quotes.append(message.text)
    return quotes


def fit_quotes(quotes: Sequence[str], budget: int = QUOTE_TOKENS) -> tuple[list[str], int]:
    """Newest first: whole if it fits, else the first 200 characters, else omitted."""
    kept, used, omitted = [], 0, 0
    for quote in reversed(quotes):
        for candidate in (quote, quote if quote.endswith(CLIPPED) else quote[:QUOTE_CLIP].rstrip() + CLIPPED):
            cost = estimate_text(candidate)
            if used + cost <= budget:
                kept.append(candidate)
                used += cost
                break
        else:
            omitted += 1
    kept.reverse()
    return kept, omitted


def _image(image: ImageRef) -> str:
    """The summary keeps what an image was, never its pixels."""
    return image.placeholder(f"图片 {image.width}×{image.height}")


def render(message: Message, shrink: bool = False) -> str:
    """One message as role-tagged plain text, so no protocol ever sees unpaired tool calls."""
    if message.synthetic in SUMMARIES:
        return "[之前的压缩摘要]\n" + message.text.strip()
    if message.role == "user":
        content = (_image(b.image) if b.image is not None else b.text for b in message.content if b.kind != "thinking")
        tag = "[定时巡检]" if message.synthetic == "loop" else "[用户]"
        return f"{tag}\n" + "".join(content)
    if message.role == "assistant":
        parts = ["[助手]\n" + message.text] if message.text.strip() else []
        parts += [f"[工具调用] {call.name} {call.arguments}" for call in message.tool_calls]
        return "\n".join(parts) or "[助手]（无文本）"
    parts = []
    for result in message.tool_results:
        text = result.model_text()
        if shrink and len(text) > RESULT_CLIP:
            text = text[:RESULT_CLIP] + f"\n…（已缩短，原文 {len(text)} 字符）"
        text = "\n".join([text, *map(_image, result.images)])
        parts.append(f"[工具结果 · {result.name}]\n{text}")
    return "\n".join(parts)


def transcript(messages: Sequence[Message], *, shrink: bool = False, dropped: int = 0) -> str:
    lead = [f"（更早的 {dropped} 条消息因篇幅省略）"] if dropped else []
    return "\n\n".join(lead + [render(m, shrink) for m in messages])


def summary_request(text: str, instructions: str = "", *, compact_mode: bool = False) -> str:
    extra = f"\n用户对本次摘要的额外要求：{instructions.strip()}" if instructions.strip() else ""
    if compact_mode:
        return (
            f"{SYSTEM}\n\n下面是编程助手与用户较早的一段对话记录，请直接压缩成简明摘要，供后续工作代替这段记录使用。\n\n"
            f"<transcript>\n{text}\n</transcript>\n\n"
            "不要输出 <analysis>，直接输出一个紧凑的 <summary>...</summary>（总字数控制在 350 字以内），"
            f"按以下 9 点逐项简述（无内容写“无”）：\n{SECTIONS}\n"
            "用户原话会由程序另外附上，不必逐字复述。"
            f"{extra}\n\n再次提醒：不要调用任何工具，直接以 <summary> 开头并以 </summary> 结尾。"
        )
    return (
        f"{SYSTEM}\n\n下面是编程助手与用户较早的一段对话记录，请压缩成摘要，供助手在后续工作中代替这段记录使用。\n\n"
        f"<transcript>\n{text}\n</transcript>\n\n"
        "先在 <analysis> 中按时间顺序梳理：用户每次要求了什么，做了哪些修改，涉及哪些文件和代码，"
        "遇到了什么错误、怎么修复的。\n"
        f"再在 <summary> 中按以下 9 部分写正式摘要：\n{SECTIONS}\n"
        "用户原话会由程序另外附上，摘要中不必逐字复述，只需总结其中的要求和约束。"
        f"{extra}\n\n再次提醒：不要调用任何工具，只输出 <analysis> 和 <summary>。"
    )


def parse_summary(response: Completed) -> str:
    """The <summary> body, or a failure reason."""
    if response.message.tool_calls:
        raise CompactionError("摘要回复包含工具调用。")
    if response.stop_reason == "max_tokens":
        raise CompactionError("摘要回复达到输出上限被截断。")
    found = re.findall(r"<summary>(.*?)</summary>", response.message.text, re.DOTALL)
    summary = found[-1].strip() if found else ""
    if not summary:
        raise CompactionError("摘要回复中没有有效的 <summary>。")
    return summary


def record_text(removed: Sequence[Message], action: str = "压缩") -> str:
    stamp = datetime.now().isoformat(timespec="seconds")
    return (
        f"# MossCode {action}记录\n\n{action}时间：{stamp}\n被{action}的消息：{len(removed)} 条\n\n"
        f"{transcript(removed)}\n"
    )


LEADS = {
    BOUNDARY: ("（上下文已压缩：较早的对话由下面的摘要代替，之后的消息保留原文。）", "压缩"),
    COLLAPSE: ("（较早的一段对话已折叠：这一段由下面的摘要代替，之后的消息保留原文。）", "折叠"),
}


def boundary(summary: str, quotes: Sequence[str], omitted: int, record: Path | None, kind: str = BOUNDARY) -> Message:
    """Replaces the compacted messages; quotes stay separate blocks so the next compaction carries them."""
    lead, action = LEADS[kind]
    blocks = [ContentBlock("text", lead), ContentBlock("text", f"\n\n摘要：\n{summary}")]
    if quotes:
        blocks.append(ContentBlock("text", "\n\n用户原话（按时间顺序，由程序原样附上）："))
        blocks += [ContentBlock("text", QUOTE + quote) for quote in quotes]
    if omitted:
        blocks.append(ContentBlock("text", f"\n\n（另有 {omitted} 条更早的用户消息未附上，原文见记录文件。）"))
    where = f"{action}前的完整记录：{record}\n" if record else f"（本次未能保存{action}前的完整记录。）\n"
    blocks.append(
        ContentBlock(
            "text",
            f"\n\n{where}需要具体代码、报错或输出时用 read_file 读取记录文件；"
            "文件可能已变化，修改前必须重新读取，不要依据摘要补写代码。",
        )
    )
    return Message("user", tuple(blocks), synthetic=kind)


async def _ask(
    provider,
    prompt: str,
    on_usage=None,
    limits=None,
    *,
    max_output_tokens: int | None = None,
) -> Completed:
    async with aclosing(
        stream(
            provider,
            [Message("user", (ContentBlock("text", prompt),))],
            SYSTEM,
            allow_tools=False,
            limits=limits,
            max_output_tokens=max_output_tokens,
        )
    ) as events:
        async for event in events:
            if isinstance(event, Completed):
                if on_usage is not None:
                    on_usage(event.usage)
                return event
    raise ProviderError("摘要回复在完成信号前中断。")


def _keep_record(session: RecordStore | None, text: str, name: str) -> Path | None:
    if session is None:
        return None
    try:
        return session.write_record(text, name)
    except OSError:
        return None


async def _summarize(
    provider,
    removed: Sequence[Message],
    limit: int,
    instructions: str = "",
    on_usage=None,
    limits=None,
    *,
    max_output_tokens: int | None = None,
    compact_mode: bool = False,
) -> str:
    """The summary of removed, shrinking the request while it does not fit."""
    shrink, dropped, overflows = False, 0, 0
    while True:
        prompt = summary_request(
            transcript(removed[dropped:], shrink=shrink, dropped=dropped),
            instructions,
            compact_mode=compact_mode,
        )
        if estimate_text(SYSTEM) + estimate_text(prompt) <= limit:
            try:
                response = await _ask(
                    provider,
                    prompt,
                    on_usage,
                    limits,
                    max_output_tokens=max_output_tokens,
                )
                return parse_summary(response)
            except ProviderError as exc:
                if exc.code == "budget_exhausted":
                    raise
                if exc.code != "context_overflow":
                    raise CompactionError(f"摘要请求失败：{exc}") from None
                overflows += 1
                if overflows >= SHRINK_STEPS:
                    raise CompactionError(f"摘要请求缩减 {SHRINK_STEPS} 次后仍超出上下文窗口。") from None
        if not shrink:
            shrink = True
            continue
        remaining = len(removed) - dropped
        if remaining <= 1:
            raise CompactionError("摘要请求超出上下文窗口，且无法继续缩减。")
        dropped += min(remaining - 1, max(1, math.ceil(remaining * DROP_SHARE)))


def quote_budget(budget: ContextBudget) -> int:
    if budget.compact_mode:
        return min(QUOTE_TOKENS, max(1_000, budget.auto_threshold // 6))
    return QUOTE_TOKENS


async def compact_history(
    provider,
    history: Sequence[Message],
    budget: ContextBudget,
    *,
    session: RecordStore | None = None,
    instructions: str = "",
    manual: bool = False,
    on_usage=None,
    limits=None,
) -> Compacted:
    cut = cut_point(history, budget.auto_threshold, manual=manual)
    if cut == 0:
        raise CompactionError(NOTHING, "nothing")
    removed, tail = list(history[:cut]), list(history[cut:])
    summary = await _summarize(
        provider,
        removed,
        budget.summary_input_limit,
        instructions,
        on_usage,
        limits,
        max_output_tokens=budget.summary_output_tokens,
        compact_mode=budget.compact_mode,
    )
    quotes, omitted = fit_quotes(collect_quotes(removed), budget=quote_budget(budget))
    record = _keep_record(session, record_text(removed), "compact")
    return Compacted([boundary(summary, quotes, omitted, record)] + tail, cut, estimate_text(summary), record)


def project(history: Sequence[Message], collapses: Sequence[Collapse]) -> list[Message]:
    """What requests are built from: the collapse summaries, then the history after the last one."""
    if not collapses:
        return list(history)
    return [collapse.summary for collapse in collapses] + list(history[collapses[-1].end :])


TURN_STARTS = (None, "goal", "loop", NOTIFICATION)


def collapse_end(
    history: Sequence[Message],
    collapses: Sequence[Collapse],
    cut: int,
    estimate: int,
    target: int,
    *,
    quote_limit: int = QUOTE_TOKENS,
) -> int | None:
    """Where a new collapse would end: the fewest whole turns after the last collapse that bring the estimate to
    target. None when that reaches into the kept tail (cut, an index into the projection) or the limit is reached.

    A range always ends right before a turn-starting user message (typed, /goal continuation, or task notification).
    """
    if len(collapses) >= COLLAPSE_LIMIT:
        return None
    start = collapses[-1].end if collapses else 0
    limit = min(cut - len(collapses) + start, len(history) - 1)
    freed = 0
    for end in range(start + 1, limit + 1):
        freed += estimate_message(history[end - 1])
        turn_start = history[end].role == "user" and history[end].synthetic in TURN_STARTS
        if not turn_start or _only_boundary(history[start:end]) or estimate - freed + COLLAPSE_SUMMARY > target:
            continue
        quotes, _ = fit_quotes(collect_quotes(history[start:end]), budget=quote_limit)
        if estimate - freed + COLLAPSE_SUMMARY + sum(map(estimate_text, quotes)) <= target:
            return end
    return None


def released_reads(history: Sequence[Message], start: int, end: int) -> tuple[str, ...]:
    """Files whose reads are all in history[start:end]: once those leave the requests, edits need a new read."""
    inside = [r.details["path"] for m in history[start:end] for r in m.tool_results if _is_read(r)]
    held = {
        r.details["path"] for m in history[end:] for r in m.tool_results if _is_read(r) and not r.details.get("cleared")
    }
    return tuple(dict.fromkeys(path for path in inside if path not in held))


async def collapse_segment(
    provider,
    history: Sequence[Message],
    collapses: Sequence[Collapse],
    end: int,
    budget: ContextBudget,
    *,
    session: RecordStore | None = None,
    on_usage=None,
    limits=None,
) -> Collapse:
    """A summary of the history from the end of the last collapse up to end; the history itself is not changed."""
    start = collapses[-1].end if collapses else 0
    removed = list(history[start:end])
    summary = await _summarize(
        provider,
        removed,
        budget.summary_input_limit,
        on_usage=on_usage,
        limits=limits,
        max_output_tokens=budget.summary_output_tokens,
        compact_mode=budget.compact_mode,
    )
    quotes, omitted = fit_quotes(collect_quotes(removed), budget=quote_budget(budget))
    record = _keep_record(session, record_text(removed, "折叠"), "collapse")
    message = boundary(summary, quotes, omitted, record, COLLAPSE)
    return Collapse(end, message, str(record) if record else None)
