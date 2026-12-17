"""Project-owned messages and stream events; SDK types stop at the adapters."""

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, runtime_checkable

from .images import ImageRef


@dataclass(frozen=True)
class ContentBlock:
    kind: Literal["text", "thinking", "image"]
    text: str
    image: ImageRef | None = None


IMAGE_MARK = re.compile(r"\[图片 #(\d+)\]")


def image_mark(number: int) -> str:
    return f"[图片 #{number}]"


def user_content(text: str, images: Mapping[str, ImageRef] | None = None) -> tuple[ContentBlock, ...]:
    """The text with each attached image right after the first occurrence of its placeholder."""
    blocks: list[ContentBlock] = []
    start, used = 0, set()
    for match in IMAGE_MARK.finditer(text):
        image = (images or {}).get(match.group())
        if image is None or match.group() in used:
            continue
        used.add(match.group())
        blocks += [ContentBlock("text", text[start : match.end()]), ContentBlock("image", image.alt, image)]
        start = match.end()
    if text[start:].strip() or not blocks:
        blocks.append(ContentBlock("text", text[start:]))
    return tuple(blocks)


def message_id() -> str:
    import secrets

    return secrets.token_hex(6)


@dataclass(frozen=True)
class Message:
    role: Literal["user", "assistant", "tool"]
    content: tuple[ContentBlock, ...]
    protocol: str | None = None
    native: tuple[dict[str, Any], ...] = field(default=(), repr=False)
    tool_calls: tuple["ToolCall", ...] = ()
    tool_results: tuple["ToolResult", ...] = ()
    synthetic: str | None = None
    command: str | None = None
    id: str | None = field(default=None, compare=False)

    @property
    def text(self) -> str:
        return "".join(b.text for b in self.content if b.kind == "text")

    @property
    def shown(self) -> str:
        """What the user typed: the command for prompt commands, otherwise the text."""
        return self.command if self.command is not None else self.text


@dataclass(frozen=True)
class Delta:
    kind: Literal["text", "thinking"]
    text: str


@dataclass(frozen=True)
class Usage:
    input_tokens: int | None = None
    output_tokens: int | None = None
    cached_input_tokens: int | None = None
    cache_write_tokens: int | None = None
    uncached_input_tokens: int | None = None


@dataclass(frozen=True)
class Completed:
    message: Message
    stop_reason: str
    usage: Usage = field(default_factory=Usage)
    before: str = ""

    @property
    def answer(self) -> str:
        """The whole answer: the continued pieces and this reply, joined as the model wrote them."""
        return self.before + self.message.text


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    description: str
    parameters: dict[str, Any]
    prompt_summary: str = ""
    prompt_guidelines: tuple[str, ...] = ()


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: str


@dataclass(frozen=True)
class ToolResult:
    call_id: str
    name: str
    output: str
    is_error: bool = False
    code: str | None = None
    details: dict[str, Any] = field(default_factory=dict)
    images: tuple[ImageRef, ...] = ()

    def model_text(self) -> str:
        if not self.is_error:
            return self.output
        return f"错误 [{self.code or 'error'}]：{self.output}"


@dataclass(frozen=True)
class ToolProgress:
    call: ToolCall
    phase: Literal["parsing", "running", "finished"]
    result: ToolResult | None = None
    elapsed: float = 0.0


@dataclass(frozen=True)
class ResponseBoundary:
    """A complete assistant draft, followed by tools or finish checks and another iteration."""

    message: Message


@dataclass(frozen=True)
class IterationProgress:
    iteration: int
    max_iterations: int
    mode: Literal["normal", "plan"]


@dataclass(frozen=True)
class UsageTotals:
    input_tokens: int = 0
    output_tokens: int = 0
    missing_input: int = 0
    missing_output: int = 0
    requests: int = 0
    cached_input_tokens: int = 0
    cache_write_tokens: int = 0
    missing_cached: int = 0
    missing_cache_write: int = 0
    cost_usd: float = 0.0
    missing_cost: int = 0
    side_requests: int = 0
    side_input_tokens: int = 0
    side_cached_input_tokens: int = 0
    last_input_tokens: int | None = None
    last_cached_input_tokens: int | None = None
    active_model_requests: int | None = None


@dataclass(frozen=True)
class UsageUpdate:
    iteration: int
    usage: Usage
    total: UsageTotals


@dataclass(frozen=True)
class Notice:
    """A local runtime note, separate from the model's output."""

    text: str


@dataclass(frozen=True)
class RunStopped:
    reason: Literal[
        "completed",
        "max_iterations",
        "max_tokens",
        "unknown_tools",
        "repeated_calls",
        "no_progress",
        "finish_check_failed",
        "cancelled",
        "error",
    ]
    notice: str
    iterations: int
    results: tuple[ToolResult, ...] = ()


STOPPED_EARLY = frozenset(
    {
        "max_iterations",
        "max_tokens",
        "unknown_tools",
        "repeated_calls",
        "no_progress",
        "finish_check_failed",
    }
)


@dataclass(frozen=True)
class UserInput:
    """Messages queued during a run, merged into history at an iteration boundary."""

    texts: tuple[str, ...]


@dataclass(frozen=True)
class TasksNotified:
    """Background task notifications merged into history at an iteration boundary."""

    texts: tuple[str, ...]


NOTIFICATION = "task-notification"
MENTIONS = "file-mentions"
SHELL = "shell-command"
CONTINUE = "continue"
REMINDER = "system-reminder"


@dataclass(frozen=True)
class FilesAttached:
    """The typed message's @ mentions were read; one line per mention."""

    entries: tuple[str, ...]


@dataclass(frozen=True)
class Retrying:
    """A transient failure before any event of this request; nothing was executed."""

    attempt: int
    max_attempts: int
    delay: float
    reason: str


@dataclass(frozen=True)
class ReplyRetry:
    """The model's reply had nothing usable; it was dropped and the same request is sent again."""

    reason: str
    attempt: int
    max_attempts: int


@dataclass(frozen=True)
class AutoContinue:
    """A reply was cut off at the output limit; the model is asked to go on where it stopped."""

    attempt: int
    max_attempts: int

    @property
    def text(self) -> str:
        return f"回复达到输出上限，自动续写（{self.attempt}/{self.max_attempts}）"


@dataclass(frozen=True)
class CompactStarted:
    manual: bool


@dataclass(frozen=True)
class CompactFinished:
    removed: int
    summary_tokens: int
    elapsed: float
    record: str | None = None


@dataclass(frozen=True)
class CompactFailed:
    reason: str
    consecutive: int
    paused: bool = False
    code: Literal["failed", "nothing", "restore"] = "failed"
    manual: bool = False


@dataclass(frozen=True)
class ResultsCleared:
    """Automatic compaction was due and clearing older tool results freed enough: no summary was written."""

    results: int
    tokens: int


@dataclass(frozen=True)
class ContextCollapsed:
    """Automatic compaction was due and the oldest part of the conversation was folded into a summary.

    Only the requests change: the history keeps every message, so /rewind and the transcript still have them.
    """

    messages: int
    before: int
    after: int
    elapsed: float
    record: str | None = None


@dataclass(frozen=True)
class Collapse:
    """In requests, the history from the end of the previous collapse up to `end` is replaced by `summary`."""

    end: int
    summary: Message
    record: str | None = None


@runtime_checkable
class InteractionRequest(Protocol):
    """Structured user-interaction event (such as an approval or question) emitted during a run."""

    @property
    def id(self) -> str: ...

    @property
    def call_id(self) -> str: ...

    @property
    def choices(self) -> tuple[str, ...]: ...

    @property
    def source(self) -> str: ...


@dataclass(frozen=True)
class Supplement:
    kind: str
    text: str

    def render(self) -> str:
        return f"<{self.kind}>\n{self.text}\n</{self.kind}>"


@dataclass(frozen=True)
class PromptRequest:
    stable: str
    supplements: tuple[Supplement, ...] = ()


def as_prompt(value: str | PromptRequest) -> PromptRequest:
    return value if isinstance(value, PromptRequest) else PromptRequest(value)


_PROJECT_SECTION_MARKERS = (
    "\n\n## 项目指令\n",
    "\n\n## 记忆\n",
    "\n\n## 技能\n",
    "\n\n## 可用技能\n",
    "\n\n## 子 Agent\n",
    "\n\n## 团队\n",
)


def split_global_and_project_prompt(text: str) -> tuple[str, str]:
    """Split a composed system prompt into (global_static, project_specific) at the first workspace section."""
    if not text:
        return "", ""
    earliest: int | None = None
    for marker in _PROJECT_SECTION_MARKERS:
        idx = text.find(marker)
        if idx != -1 and (earliest is None or idx < earliest):
            earliest = idx
    if earliest is None:
        return text, ""
    return text[:earliest], text[earliest + 2 :]


PREFIX_KINDS = frozenset({"environment", "active-skills", "hook-context"})


StreamEvent = (
    Delta
    | Completed
    | ToolProgress
    | ResponseBoundary
    | IterationProgress
    | UsageUpdate
    | RunStopped
    | Notice
    | InteractionRequest
    | Retrying
    | ReplyRetry
    | AutoContinue
    | UserInput
    | CompactStarted
    | CompactFinished
    | CompactFailed
    | ResultsCleared
    | ContextCollapsed
)


class ProviderError(RuntimeError):
    """A safe user-facing error; never includes raw SDK responses or credentials."""

    def __init__(self, *args, code: str | None = None):
        super().__init__(*args)
        self.code = code
