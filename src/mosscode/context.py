"""Approximate context accounting: no tokenizer, anchored on the last reported usage."""

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal

from .messages import Message, Usage

DEFAULT_CONTEXT_WINDOW = 128_000
SUMMARY_RESERVE = 20_000
AUTO_MARGIN = 13_000
MANUAL_MARGIN = 3_000
MIN_THRESHOLD = 16_000
STANDARD_MIN_WINDOW = SUMMARY_RESERVE + AUTO_MARGIN + MIN_THRESHOLD
LOCAL_MIN_WINDOW = 16_000
LOCAL_MIN_THRESHOLD = 6_000
SEND_MARGIN_RATIO = 0.10
SUMMARY_MAX_OUTPUT_TOKENS = 4_096
LOCAL_SUMMARY_MAX_OUTPUT_TOKENS = 1_024
MESSAGE_OVERHEAD = 4


def estimate_text(text: str) -> int:
    """ASCII at 4 characters per token, every other character (CJK etc.) as one token: errs high."""
    if not text:
        return 0
    if text.isascii():
        return (len(text) + 3) >> 2
    ascii_count = len(text.encode("ascii", "ignore"))
    return ((ascii_count + 3) >> 2) + len(text) - ascii_count


def estimate_message(message: Message) -> int:
    cached = getattr(message, "_cached_tokens", None)
    if cached is not None:
        return cached
    total = MESSAGE_OVERHEAD
    for block in message.content:
        total += block.image.tokens if block.image is not None else estimate_text(block.text)
    for call in message.tool_calls:
        total += estimate_text(call.name) + estimate_text(call.arguments)
    for result in message.tool_results:
        total += estimate_text(result.model_text())
        for image in result.images:
            total += image.tokens
    if type(message) is Message:
        object.__setattr__(message, "_cached_tokens", total)
    return total


def estimate_messages(messages: Sequence[Message]) -> int:
    total = 0
    for message in messages:
        cached = getattr(message, "_cached_tokens", None)
        total += cached if cached is not None else estimate_message(message)
    return total


@dataclass(frozen=True)
class ContextBudget:
    """Thresholds for one provider. The window comes from configuration or the model catalog, else an estimate."""

    window: int
    max_output_tokens: int
    compact_threshold: int | None = None
    configured: bool = True
    compact_mode: bool = False
    local: bool = False

    @classmethod
    def for_provider(
        cls,
        context_window: int | None,
        max_output_tokens: int,
        compact_threshold: int | None = None,
        *,
        local: bool = False,
    ) -> "ContextBudget":
        window = context_window or DEFAULT_CONTEXT_WINDOW
        local_configured = bool(local and context_window is not None)
        small_local = bool(local_configured and window < STANDARD_MIN_WINDOW)
        return cls(
            window,
            max_output_tokens,
            compact_threshold,
            context_window is not None,
            small_local,
            local_configured,
        )

    @property
    def _scaled_local(self) -> bool:
        return self.local or self.compact_mode

    @property
    def _summary_reserve(self) -> int:
        if self._scaled_local:
            return max(self.max_output_tokens, min(SUMMARY_RESERVE, max(2_048, (self.window + 7) // 8)))
        return max(self.max_output_tokens, SUMMARY_RESERVE)

    @property
    def _auto_margin(self) -> int:
        if self._scaled_local:
            return min(AUTO_MARGIN, max(1_536, self.window // 10))
        return AUTO_MARGIN

    @property
    def _manual_margin(self) -> int:
        if self._scaled_local:
            return min(MANUAL_MARGIN, max(512, self.window // 16))
        return MANUAL_MARGIN

    @property
    def min_threshold(self) -> int:
        if self._scaled_local:
            if self.window <= STANDARD_MIN_WINDOW:
                return LOCAL_MIN_THRESHOLD
            return min(MIN_THRESHOLD, LOCAL_MIN_THRESHOLD + (self.window - STANDARD_MIN_WINDOW) // 4)
        return MIN_THRESHOLD

    @property
    def effective(self) -> int:
        return self.window - self._summary_reserve

    @property
    def window_threshold(self) -> int:
        return self.effective - self._auto_margin

    @property
    def auto_threshold(self) -> int:
        limit = self.window_threshold
        return min(limit, self.compact_threshold) if self.compact_threshold else limit

    @property
    def manual_limit(self) -> int:
        return self.effective - self._manual_margin

    @property
    def send_margin(self) -> int:
        scaled = math.ceil(self.window * SEND_MARGIN_RATIO)
        if self.compact_mode:
            return scaled
        return min(AUTO_MARGIN, scaled)

    @property
    def send_input_limit(self) -> int:
        return max(0, self.window - self.max_output_tokens - self.send_margin)

    @property
    def summary_output_tokens(self) -> int:
        if self.compact_mode:
            target = max(LOCAL_SUMMARY_MAX_OUTPUT_TOKENS, self.window // 16)
            return min(self.max_output_tokens, target) if self.max_output_tokens > 0 else target
        if self.max_output_tokens > 0:
            return min(self.max_output_tokens, SUMMARY_MAX_OUTPUT_TOKENS)
        return SUMMARY_MAX_OUTPUT_TOKENS

    @property
    def summary_input_limit(self) -> int:
        return max(0, self.window - self.summary_output_tokens - self.send_margin)

    def problem(self) -> str | None:
        floor = self.min_threshold
        if self.compact_mode and self.window < LOCAL_MIN_WINDOW:
            return f"本机模型 context_window（{self.window}）不足 {LOCAL_MIN_WINDOW}，请在推理服务端调大上下文窗口。"
        if self.window_threshold < floor:
            return (
                f"context_window（{self.window}）减去输出预留和安全余量后不足 {floor}，"
                "请调大 context_window 或调小 max_output_tokens。"
            )
        if self.compact_threshold is not None and not floor <= self.compact_threshold <= self.window_threshold:
            return f"compact_threshold 需在 {floor} 与 {self.window_threshold} 之间。"
        return None


ContextSource = Literal["reported", "mixed", "estimated"]


@dataclass(frozen=True)
class ContextSnapshot:
    tokens: int
    source: ContextSource
    anchored_tokens: int | None = None
    delta_tokens: int = 0


class ContextMeter:
    """Size of the next request: last reported input + output, plus an estimate of what changed after."""

    def __init__(self) -> None:
        self.anchor: int | None = None
        self.anchor_length = 0
        self.anchor_extra = 0
        self.anchor_mixed = False

    def record(
        self,
        usage: Usage,
        history_length: int,
        extra_tokens: int = 0,
        *,
        estimated_output: int = 0,
    ) -> None:
        if usage.input_tokens is None:
            self.anchor = None
            self.anchor_extra = 0
            self.anchor_mixed = False
            return
        if usage.output_tokens is None:
            self.anchor = usage.input_tokens + max(0, estimated_output)
            self.anchor_mixed = True
        else:
            self.anchor = usage.input_tokens + usage.output_tokens
            self.anchor_mixed = False
        self.anchor_length = history_length
        self.anchor_extra = extra_tokens

    def invalidate(self) -> None:
        self.anchor = None
        self.anchor_extra = 0
        self.anchor_mixed = False

    def measure(
        self,
        history: Sequence[Message],
        extra: str = "",
        fixed: Callable[[], str] = lambda: "",
        *,
        extra_tokens: int | None = None,
        fixed_tokens: int | None = None,
    ) -> ContextSnapshot:
        current_extra = estimate_text(extra) if extra_tokens is None else extra_tokens
        if self.anchor is not None and self.anchor_length <= len(history):
            msg_delta = estimate_messages(history[self.anchor_length :])
            delta_extra = current_extra - self.anchor_extra
            delta = msg_delta + delta_extra
            tokens = max(0, self.anchor + delta)
            source: ContextSource = (
                "reported"
                if not self.anchor_mixed and len(history) == self.anchor_length and delta_extra == 0
                else "mixed"
            )
            return ContextSnapshot(tokens=tokens, source=source, anchored_tokens=self.anchor, delta_tokens=delta)
        base_tokens = estimate_text(fixed()) if fixed_tokens is None else fixed_tokens
        tokens = base_tokens + estimate_messages(history) + current_extra
        return ContextSnapshot(tokens=tokens, source="estimated")

    def estimate(
        self,
        history: Sequence[Message],
        extra: str = "",
        fixed: Callable[[], str] = lambda: "",
        *,
        extra_tokens: int | None = None,
    ) -> int:
        return self.measure(history, extra, fixed, extra_tokens=extra_tokens).tokens
