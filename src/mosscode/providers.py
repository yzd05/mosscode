"""Three wire protocols, arbitrary compatible endpoints, no tool execution."""

import asyncio
import hashlib
import inspect
import json
import os
import random
import sys
import threading
from collections.abc import AsyncGenerator, AsyncIterator, Callable, Mapping, Sequence
from contextlib import aclosing
from copy import deepcopy
from dataclasses import replace
from typing import Any, Protocol, runtime_checkable
from urllib.parse import urlsplit

from .images import ImageRef, encoded_size
from .messages import (
    PREFIX_KINDS,
    Completed,
    ContentBlock,
    Delta,
    Message,
    PromptRequest,
    ProviderError,
    Retrying,
    StreamEvent,
    ToolCall,
    ToolDefinition,
    ToolProgress,
    Usage,
    as_prompt,
    split_global_and_project_prompt,
)
from .reasoning import ReasoningConfig, Unsupported, thinking_options
from .redaction import (
    CLEARTEXT_CREDENTIAL_URL_ERROR,
    is_cleartext_remote_credential_url,
)
from .usage import parse_usage, usage_data


@runtime_checkable
class ProviderSettings(ReasoningConfig, Protocol):
    """Protocol-level endpoint settings required by SDK providers."""

    @property
    def model(self) -> str: ...

    @property
    def headers(self) -> Mapping[str, str]: ...

    @property
    def auth_type(self) -> str: ...

    @property
    def timeout(self) -> float: ...

    @property
    def max_retries(self) -> int: ...

    @property
    def stream_usage(self) -> bool: ...

    @property
    def max_tokens_field(self) -> str: ...

    @property
    def include_encrypted_reasoning(self) -> bool: ...

    @property
    def prompt_cache(self) -> bool | None: ...

    @property
    def accepts_images(self) -> bool: ...

    def credential(self) -> str: ...


IMAGE_LIMIT = 20
IMAGE_BYTES_LIMIT = 8 * 1024 * 1024
ENCODED_CACHE = 32
UNSUPPORTED = "当前模型不支持图片，已省略"
EARLIER = "较早的图片已省略"
IMAGE_ONLY = "(see attached image)"
TOOL_IMAGES = "工具结果中的图片："
ERROR_IMAGES = "出错的工具结果中的图片："
Encode = Callable[[ImageRef], str]


def _has_images(messages: Sequence[Message]) -> bool:
    return any(b.image is not None for m in messages for b in m.content) or any(
        r.images for m in messages for r in m.tool_results
    )


def _image(ref: ImageRef, protocol: str, encode: Encode) -> dict[str, Any]:
    data = encode(ref)
    if protocol == "anthropic-messages":
        return {"type": "image", "source": {"type": "base64", "media_type": ref.media_type, "data": data}}
    url = f"data:{ref.media_type};base64,{data}"
    if protocol == "openai-responses":
        return {"type": "input_image", "image_url": url}
    return {"type": "image_url", "image_url": {"url": url}}


def _text(text: str, protocol: str) -> dict[str, Any]:
    return {"type": "input_text" if protocol == "openai-responses" else "text", "text": text}


def _labelled(header: str, refs: Sequence[ImageRef], protocol: str, encode: Encode) -> list[dict[str, Any]]:
    """Images outside their tool result, each after its alt text so the model can tell them apart."""
    parts = [_text(header, protocol)]
    for ref in refs:
        parts.extend((_text(ref.alt, protocol), _image(ref, protocol, encode)))
    return parts


def _parts(message: Message, protocol: str, encode: Encode) -> list[dict[str, Any]]:
    """Text and images in their original order; adjacent text joins into one part."""
    parts, text = [], ""
    for block in message.content:
        if block.image is not None:
            if text:
                parts.append(_text(text, protocol))
            parts.append(_image(block.image, protocol, encode))
            text = ""
        elif block.kind == "text":
            text += block.text
    if text:
        parts.append(_text(text, protocol))
    return parts


def _with_images(messages: Sequence[Message], accepts: bool, encode: Encode) -> list[Message]:
    """Images the request carries, already encoded; the rest become their alt text with the reason."""
    refs = [
        ref
        for m in messages
        for ref in (
            *(b.image for b in m.content if b.image is not None),
            *(img for r in m.tool_results for img in r.images),
        )
    ]
    notes: list[str | None]
    if not accepts:
        notes = [ref.placeholder(UNSUPPORTED) for ref in refs]
    else:
        notes = [None] * len(refs)
        kept_count = 0
        used_bytes = 0
        budget_exhausted = False
        for idx in range(len(refs) - 1, -1, -1):
            ref = refs[idx]
            if budget_exhausted or kept_count >= IMAGE_LIMIT:
                notes[idx] = ref.placeholder(EARLIER)
                continue
            # Keep a contiguous suffix of recent images within both count and encoded-byte caps.
            if kept_count > 0 and ref.size > 0 and used_bytes + encoded_size(ref.size) > IMAGE_BYTES_LIMIT:
                budget_exhausted = True
                notes[idx] = ref.placeholder(EARLIER)
                continue
            try:
                encoded = encode(ref)
            except OSError:
                notes[idx] = f"[图片已丢失：{ref.alt}]"
                continue
            size = len(encoded)
            if kept_count > 0 and used_bytes + size > IMAGE_BYTES_LIMIT:
                budget_exhausted = True
                notes[idx] = ref.placeholder(EARLIER)
                continue
            kept_count += 1
            used_bytes += size

    cursor = 0

    def next_note() -> str | None:
        nonlocal cursor
        text = notes[cursor]
        cursor += 1
        return text

    prepared = []
    for message in messages:
        content = []
        for block in message.content:
            text = None if block.image is None else next_note()
            content.append(block if text is None else ContentBlock("text", text))
        results = []
        for result in message.tool_results:
            kept, omitted = [], []
            for ref in result.images:
                text = next_note()
                if text is None:
                    kept.append(ref)
                else:
                    omitted.append(text)
            if omitted:
                output = "\n".join([result.output, *omitted] if result.output else omitted)
                result = replace(result, output=output, images=tuple(kept))
            results.append(result)
        prepared.append(replace(message, content=tuple(content), tool_results=tuple(results)))
    return prepared


def _blocks(message: Message, protocol: str, encode: Encode) -> list[dict[str, Any]]:
    if message.role == "tool":
        blocks: list[dict[str, Any]] = []
        failed: list[ImageRef] = []
        for r in message.tool_results:
            content: Any = r.model_text()
            if r.images and not r.is_error:
                content = [{"type": "text", "text": content or IMAGE_ONLY}]
                content.extend(_image(ref, protocol, encode) for ref in r.images)
            failed.extend(r.images if r.is_error else ())
            blocks.append({"type": "tool_result", "tool_use_id": r.call_id, "content": content, "is_error": r.is_error})
        return blocks + (_labelled(ERROR_IMAGES, failed, protocol, encode) if failed else [])
    if message.protocol == protocol and message.native:
        return list(deepcopy(message.native))
    if any(b.image is not None for b in message.content):
        return _parts(message, protocol, encode)
    blocks = [{"type": "text", "text": message.text}] if message.text or not message.tool_calls else []
    blocks.extend(
        {"type": "tool_use", "id": c.id, "name": c.name, "input": _arguments(c.arguments)} for c in message.tool_calls
    )
    return blocks


def _arguments(arguments: str) -> dict[str, Any]:
    try:
        value = json.loads(arguments)
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _turns(messages: Sequence[Message], protocol: str, encode: Encode) -> list[dict[str, Any]]:
    """Anthropic turns; adjacent same-role messages (tool results then queued text) merge."""
    turns: list[dict[str, Any]] = []
    for message in messages:
        role = "user" if message.role == "tool" else message.role
        if turns and turns[-1]["role"] == role:
            turns[-1]["content"].extend(_blocks(message, protocol, encode))
        else:
            turns.append({"role": role, "content": _blocks(message, protocol, encode)})
    return turns


def _tools(definitions: Sequence[ToolDefinition], protocol: str) -> list[dict[str, Any]]:
    if protocol == "anthropic-messages":
        return [
            {"name": d.name, "description": d.description, "input_schema": deepcopy(d.parameters)} for d in definitions
        ]
    functions = [
        {
            "type": "function",
            "name": d.name,
            "description": d.description,
            "parameters": deepcopy(d.parameters),
            "strict": False,
        }
        for d in definitions
    ]
    if protocol == "openai-chat-completions":
        return [{"type": "function", "function": {k: v for k, v in f.items() if k != "type"}} for f in functions]
    return functions


serialize_tools = _tools


def _valid_calls(calls: Sequence[ToolCall]) -> None:
    ids = [call.id for call in calls]
    if any(not c.id or not c.name for c in calls) or len(set(ids)) != len(ids):
        raise ProviderError("工具调用缺少名称/ID 或出现重复 ID；未执行工具。")


def _errors(name: str) -> tuple[type, ...]:
    """The SDKs load only with a provider that needs them, and one never loaded raised nothing."""
    return tuple(getattr(sys.modules[sdk], name) for sdk in ("anthropic", "openai") if sdk in sys.modules)


RETRYABLE_STATUS = {408, 409, 429, 500, 502, 503, 504, 529}
RETRYABLE_BODY_TYPES = {
    "overloaded_error",
    "api_error",
    "rate_limit_error",
    "rate_limit_exceeded",
    "server_error",
}


class _RetryableStreamError(ProviderError):
    """Transient SSE error raised before visible output is committed so SDKProvider.stream can retry."""

    def __init__(self, retry_kind: str, message: str) -> None:
        super().__init__(message)
        self.retry_kind = retry_kind


def _body_type(exc) -> str | None:
    body = getattr(exc, "body", None)
    error = body.get("error", body) if isinstance(body, dict) else None
    if not isinstance(error, dict):
        return None
    kind = error.get("type") or error.get("code")
    return kind if isinstance(kind, str) else None


def _stream_error_kind(event: Any) -> str | None:
    event_type = getattr(event, "type", None)
    if event_type == "error":
        err = getattr(event, "error", None)
        kind = getattr(event, "code", None) or getattr(err, "type", None) or getattr(err, "code", None)
        if not kind and isinstance(err, dict):
            kind = err.get("type") or err.get("code")
        return kind if isinstance(kind, str) else None
    if event_type == "response.failed":
        err = getattr(getattr(event, "response", None), "error", None)
        kind = getattr(err, "type", None) or getattr(err, "code", None)
        if not kind and isinstance(err, dict):
            kind = err.get("type") or err.get("code")
        return kind if isinstance(kind, str) else None
    return None


def _body_retry_label(kind: str) -> str:
    if kind == "overloaded_error":
        return "服务过载"
    if kind in {"rate_limit_error", "rate_limit_exceeded"}:
        return "服务限流"
    return "服务流返回临时错误"


def _retry_reason(exc) -> str | None:
    if isinstance(exc, _RetryableStreamError) and exc.retry_kind in RETRYABLE_BODY_TYPES:
        return _body_retry_label(exc.retry_kind)
    if isinstance(exc, _errors("APITimeoutError")):
        return "请求超时"
    if isinstance(exc, _errors("APIConnectionError")):
        return "连接中断"
    if isinstance(exc, _errors("APIStatusError")):
        status = getattr(exc, "status_code", None)
        if isinstance(status, int) and (status in RETRYABLE_STATUS or status >= 500):
            return "服务限流" if status == 429 else f"服务暂时不可用（HTTP {status}）"
    if isinstance(exc, _errors("APIError")) and (kind := _body_type(exc)) in RETRYABLE_BODY_TYPES:
        return _body_retry_label(kind)
    return None


def _retry_delay(exc, attempt: int, base: float) -> float:
    response = getattr(exc, "response", None)
    try:
        advised = float(response.headers.get("retry-after")) if response is not None else None
    except (TypeError, ValueError):
        advised = None
    if advised is not None and advised >= 0:
        return min(advised, 60.0)
    return min(base * 2**attempt, 60.0) * (1 + random.random() * 0.25)


OVERFLOW_PATTERNS = (
    "prompt is too long",
    "context_length_exceeded",
    "maximum context length",
    "context length",
    "context window",
    "too many tokens",
    "input is too long",
    "exceeds the context",
    "reduce the length",
    "input too long",
)


def _context_overflow(exc) -> bool:
    """Services word this differently; match the shared phrases, never echo the raw text."""
    status = getattr(exc, "status_code", None)
    if status not in {None, 400, 413, 422}:
        return False
    body = getattr(exc, "body", None)
    text = (str(exc) + " " + (json.dumps(body, ensure_ascii=False, default=str) if body is not None else "")).lower()
    return any(pattern in text for pattern in OVERFLOW_PATTERNS)


def _names_cache(exc) -> bool:
    """A service refusing the cache field names it (cache_control); the text is only matched, never shown."""
    body = getattr(exc, "body", None)
    text = (str(exc) + " " + (json.dumps(body, ensure_ascii=False, default=str) if body is not None else "")).lower()
    return "cache" in text


def _names_cache_key_rejection(exc) -> bool:
    """True when an OpenAI-compatible gateway rejects `prompt_cache_key` as an unsupported field."""
    body = getattr(exc, "body", None)
    text = (str(exc) + " " + (json.dumps(body, ensure_ascii=False, default=str) if body is not None else "")).lower()
    return any(
        marker in text
        for marker in ("prompt_cache_key", "prompt_cache", "extra_forbidden", "unrecognized", "unknown parameter")
    )


def _is_openai_cache_key_host(base_url: str | None) -> bool:
    if not base_url:
        return True
    host = (urlsplit(base_url).hostname or "").lower()
    return host in {"api.openai.com", "api.moonshot.cn", "api.moonshot.ai"} or host.endswith(
        (".openai.com", ".openai.azure.com", ".moonshot.cn", ".moonshot.ai")
    )


def _is_openrouter_claude(base_url: str | None, model: str) -> bool:
    if not base_url or not model.lower().startswith("anthropic/"):
        return False
    host = (urlsplit(base_url).hostname or "").lower()
    return host == "openrouter.ai" or host.endswith(".openrouter.ai")


def _with_openrouter_claude_cache(history: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Attach Anthropic-style `cache_control` blocks for OpenRouter's `anthropic/*` Chat Completions route."""
    marked = [dict(item) for item in history]
    changed = False
    if (
        marked
        and marked[0].get("role") == "system"
        and isinstance(marked[0].get("content"), str)
        and marked[0]["content"]
    ):
        global_stable, project_stable = split_global_and_project_prompt(marked[0]["content"])
        parts: list[dict[str, Any]] = []
        if global_stable:
            parts.append({"type": "text", "text": global_stable, "cache_control": {"type": "ephemeral"}})
        if project_stable:
            parts.append({"type": "text", "text": project_stable, "cache_control": {"type": "ephemeral"}})
        if parts:
            marked[0]["content"] = parts
            changed = True
    for idx in range(len(marked) - 1, -1, -1):
        entry = marked[idx]
        if entry.get("role") != "user":
            continue
        content = entry.get("content")
        if isinstance(content, str) and content:
            entry["content"] = [{"type": "text", "text": content, "cache_control": {"type": "ephemeral"}}]
            changed = True
        elif isinstance(content, list) and content:
            copied = [dict(part) if isinstance(part, dict) else part for part in content]
            for part_idx in range(len(copied) - 1, -1, -1):
                part = copied[part_idx]
                if isinstance(part, dict) and part.get("type") == "text":
                    part["cache_control"] = {"type": "ephemeral"}
                    entry["content"] = copied
                    changed = True
                    break
        break
    return marked if changed else list(history)


def _prompt_cache_key(model: str, stable: str, tools_payload: Any) -> str:
    """Deterministic prefix-scoped routing key shared across turns and fresh sessions with identical prefix."""
    payload = json.dumps([model, stable, tools_payload or []], sort_keys=True, ensure_ascii=False)
    return "mosscode:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def _safe_error(exc) -> ProviderError:
    if isinstance(exc, _RetryableStreamError):
        return ProviderError(str(exc), code=exc.code)
    if isinstance(exc, ProviderError):
        return exc
    if isinstance(exc, _errors("APIError")) and _context_overflow(exc):
        status = getattr(exc, "status_code", None)
        suffix = f"（HTTP {status}）" if status else ""
        return ProviderError(f"请求超出模型的上下文窗口{suffix}。", code="context_overflow")
    if isinstance(exc, _errors("APIStatusError")):
        status = getattr(exc, "status_code", None)
        if status in {401, 403}:
            detail = "认证或权限失败，请检查凭据与端点。"
        elif status == 429:
            detail = "服务限流，请稍后重新发送。"
        elif status in {400, 404, 422}:
            detail = "请求不被服务接受，请检查协议、端点、模型与可选能力配置。"
        else:
            detail = "服务请求失败，请稍后重新发送。"
        return ProviderError(f"{detail}（HTTP {status}）")
    if isinstance(exc, _errors("APITimeoutError")):
        return ProviderError("请求超时，请检查网络或增大 timeout。")
    if isinstance(exc, _errors("APIConnectionError")):
        return ProviderError("连接中断或无法连接，请检查网络与 base_url。")
    if isinstance(exc, _errors("APIError")):
        return ProviderError("服务流返回错误或无法解析的响应，请检查协议和服务配置。")
    if isinstance(exc, (KeyError, TypeError, ValueError, AttributeError)):
        return ProviderError("服务流数据格式不合法；未执行不完整的工具调用。")
    raise exc


def _stream_accepts_max_output(fn: Any) -> bool:
    try:
        params = inspect.signature(fn).parameters.values()
    except (TypeError, ValueError):
        return False
    return any(p.kind == inspect.Parameter.VAR_KEYWORD or p.name == "max_output_tokens" for p in params)


class SDKProvider:
    def __init__(self, config: ProviderSettings, client: Any = None, *, http_client: Any = None) -> None:
        self.config = config
        self.thinking: str | None = None
        self.client = client if client is not None else self._client(http_client)
        self._encoded: dict[str, str] = {}
        self._encoded_lock = threading.Lock()

    def _encode(self, ref: ImageRef) -> str:
        with self._encoded_lock:
            data = self._encoded.pop(ref.name, None)
        if data is None:
            data = ref.base64()
        with self._encoded_lock:
            self._encoded[ref.name] = data
            while len(self._encoded) > ENCODED_CACHE:
                del self._encoded[next(iter(self._encoded))]
        return data

    def _thinking_options(self) -> dict[str, Any]:
        """Request parameters for the /thinking level; nothing when unset or the model cannot take it."""
        if self.thinking is None:
            return {}
        try:
            return thinking_options(self.config, self.thinking).options
        except Unsupported:
            return {}

    def _client(self, http_client: Any = None) -> Any:
        config = self.config
        env_var = "ANTHROPIC_BASE_URL" if config.protocol == "anthropic-messages" else "OPENAI_BASE_URL"
        effective_base_url = config.base_url or os.environ.get(env_var)
        if is_cleartext_remote_credential_url(
            effective_base_url,
            auth_type=config.auth_type,
            headers=config.headers,
        ):
            raise ProviderError(CLEARTEXT_CREDENTIAL_URL_ERROR)
        options: dict[str, Any] = {"timeout": config.timeout, "max_retries": 0}
        if http_client is not None:
            options["http_client"] = http_client
        if config.base_url:
            options["base_url"] = config.base_url
        if config.headers:
            options["default_headers"] = config.headers
        key = config.credential()
        if config.protocol == "anthropic-messages":
            import anthropic

            if config.auth_type == "bearer":
                return anthropic.AsyncAnthropic(api_key=None, auth_token=key, **options)
            return anthropic.AsyncAnthropic(api_key=key, **options)
        import openai

        return openai.AsyncOpenAI(api_key=key, **options)

    async def close(self) -> None:
        await self.client.close()

    retry_base_delay = 1.0

    async def stream(
        self,
        messages: Sequence[Message],
        system: str | PromptRequest,
        tools: Sequence[ToolDefinition] = (),
        *,
        allow_tools: bool = True,
        max_output_tokens: int | None = None,
    ) -> AsyncIterator[StreamEvent]:
        if _has_images(messages):
            messages = await asyncio.to_thread(_with_images, messages, self.config.accepts_images, self._encode)
        attempt = 0
        while True:
            produced = False
            retry = None
            try:
                extra = (
                    {"max_output_tokens": max_output_tokens}
                    if max_output_tokens is not None and _stream_accepts_max_output(self._stream)
                    else {}
                )
                async with aclosing(
                    self._stream(
                        messages,
                        system,
                        tools,
                        allow_tools=allow_tools,
                        **extra,
                    )
                ) as events:
                    async for event in events:
                        if not (isinstance(event, Delta) and event.kind == "thinking" and not event.text):
                            produced = True
                        yield event
                return
            except Exception as exc:
                retry = None if produced or attempt >= self.config.max_retries else _retry_reason(exc)
                if retry is None:
                    raise _safe_error(exc) from None
                delay = _retry_delay(exc, attempt, self.retry_base_delay)
            attempt += 1
            yield Retrying(attempt, self.config.max_retries, delay, retry)
            await asyncio.sleep(delay)

    async def _stream(
        self,
        messages: Sequence[Message],
        system: str | PromptRequest,
        tools: Sequence[ToolDefinition] = (),
        *,
        allow_tools: bool = True,
        max_output_tokens: int | None = None,
    ) -> AsyncGenerator[StreamEvent, None]:
        raise NotImplementedError
        yield


class AnthropicProvider(SDKProvider):
    _unmarked = False

    async def _stream(
        self,
        messages: Sequence[Message],
        system: str | PromptRequest,
        tools: Sequence[ToolDefinition] = (),
        *,
        allow_tools: bool = True,
        max_output_tokens: int | None = None,
    ) -> AsyncGenerator[StreamEvent, None]:
        config = self.config
        prompt = as_prompt(system)
        output_limit = config.max_output_tokens if max_output_tokens is None else max_output_tokens
        options: dict[str, Any] = {
            "model": config.model,
            "max_tokens": output_limit,
            "messages": _turns(messages, config.protocol, self._encode),
            "stream": True,
        }
        cache = config.prompt_cache if config.prompt_cache is not None else not self._unmarked
        marked: list[dict[str, Any]] = []
        global_stable, project_stable = split_global_and_project_prompt(prompt.stable)
        blocks: list[dict[str, Any]] = []
        if global_stable:
            blocks.append({"type": "text", "text": global_stable})
            if cache:
                blocks[-1]["cache_control"] = {"type": "ephemeral"}
                marked.append(blocks[-1])
        if project_stable:
            blocks.append({"type": "text", "text": project_stable})
            if cache:
                blocks[-1]["cache_control"] = {"type": "ephemeral"}
                marked.append(blocks[-1])
        blocks.extend(
            {"type": "text", "text": item.render()} for item in prompt.supplements if item.kind in PREFIX_KINDS
        )
        reminders = [
            {"type": "text", "text": item.render()} for item in prompt.supplements if item.kind not in PREFIX_KINDS
        ]
        turns = options["messages"]
        if turns and cache:
            turns[-1]["content"][-1]["cache_control"] = {"type": "ephemeral"}
            marked.append(turns[-1]["content"][-1])
        if turns and turns[-1]["role"] == "user":
            turns[-1]["content"].extend(reminders)
        else:
            blocks.extend(reminders)
        if blocks:
            options["system"] = blocks
        if tools:
            tool_defs = _tools(tools, config.protocol)
            if cache and tool_defs:
                tool_defs[-1]["cache_control"] = {"type": "ephemeral"}
                marked.append(tool_defs[-1])
            options["tools"] = tool_defs
            if not allow_tools:
                options["tool_choice"] = {"type": "none"}
        if override := self._thinking_options():
            options.update(override)
        elif config.thinking is not None:
            options["thinking"] = {k: v for k, v in config.thinking.items() if k != "effort"}
            if "effort" in config.thinking:
                options["output_config"] = {"effort": config.thinking["effort"]}
        if max_output_tokens is not None and not allow_tools and isinstance(options.get("thinking"), dict):
            budget_tokens = options["thinking"].get("budget_tokens")
            if isinstance(budget_tokens, int) and budget_tokens >= output_limit:
                options.pop("thinking", None)
        ended = False
        raw_blocks: dict[int, dict[str, Any]] = {}
        arguments: dict[int, str] = {}
        reason = None
        usage_fields = {}
        stream = await self._create(options, marked if config.prompt_cache is None else [])
        async with stream:
            async for event in stream:
                if event.type == "message_start":
                    usage_fields = usage_data(event.message.usage)
                elif event.type == "content_block_start":
                    raw_blocks[event.index] = event.content_block.model_dump(exclude_none=True)
                    block = raw_blocks[event.index]
                    if block["type"] == "tool_use":
                        arguments[event.index] = ""
                        yield ToolProgress(ToolCall(block["id"], block["name"], ""), "parsing")
                    elif block["type"] in {"thinking", "redacted_thinking"}:
                        yield Delta("thinking", "")
                elif event.type == "content_block_delta":
                    block = raw_blocks[event.index]
                    if event.delta.type == "text_delta":
                        block["text"] = block.get("text", "") + event.delta.text
                        yield Delta("text", event.delta.text)
                    elif event.delta.type == "thinking_delta":
                        block["thinking"] = block.get("thinking", "") + event.delta.thinking
                        yield Delta("thinking", event.delta.thinking)
                    elif event.delta.type == "signature_delta":
                        block["signature"] = block.get("signature", "") + event.delta.signature
                    elif event.delta.type == "input_json_delta":
                        arguments[event.index] += event.delta.partial_json
                elif event.type == "message_delta":
                    reason = event.delta.stop_reason
                    usage_fields.update({k: v for k, v in usage_data(event.usage).items() if v is not None})
                elif event.type == "message_stop":
                    ended = True
                elif event.type == "error":
                    kind = _stream_error_kind(event)
                    if kind in RETRYABLE_BODY_TYPES:
                        raise _RetryableStreamError(kind, "Anthropic 服务流返回错误。")
                    raise ProviderError("Anthropic 服务流返回错误。")
            if not ended:
                raise ProviderError("Anthropic 流在完成信号前中断，请重新发送。")
            if reason not in {"end_turn", "stop_sequence", "refusal", "tool_use", "max_tokens"}:
                raise ProviderError("回复未正常完成（出现当前不支持的响应）。")
            if reason == "max_tokens":
                raw_blocks = {i: b for i, b in raw_blocks.items() if b["type"] != "thinking" or b.get("signature")}
            calls = []
            for index, block in raw_blocks.items():
                if block["type"] == "tool_use":
                    args = arguments.get(index) or json.dumps(block.get("input", {}), ensure_ascii=False)
                    calls.append(ToolCall(block["id"], block["name"], args))
                    try:
                        parsed = json.loads(args)
                        block["input"] = parsed if isinstance(parsed, dict) else {}
                    except ValueError:
                        block["input"] = {}
            _valid_calls(calls)
            raw = tuple(raw_blocks.values())
            if any(block["type"] not in {"text", "thinking", "redacted_thinking", "tool_use"} for block in raw):
                raise ProviderError("服务返回了当前不支持的内容。")
            content = tuple(
                ContentBlock("text" if b["type"] == "text" else "thinking", b.get("text", b.get("thinking", "")))
                for b in raw
                if b["type"] in {"text", "thinking"}
            )
            yield Completed(
                Message("assistant", content, config.protocol, raw, tuple(calls)),
                reason,
                parse_usage(usage_fields, config.protocol),
            )

    async def _create(self, options: dict[str, Any], marked: list[dict[str, Any]]) -> Any:
        """The stream; a request the service refuses only for its default cache breakpoints goes again without."""
        try:
            return await self.client.messages.create(**options)
        except Exception as exc:
            refused = isinstance(exc, _errors("APIStatusError")) and getattr(exc, "status_code", None) in {400, 422}
            if not marked or not refused or not _names_cache(exc):
                raise
        for block in marked:
            del block["cache_control"]
        stream = await self.client.messages.create(**options)
        self._unmarked = True
        return stream


def _incomplete_reason(response) -> str | None:
    details = getattr(response, "incomplete_details", None)
    return getattr(details, "reason", None)


class ResponsesProvider(SDKProvider):
    _no_cache_key = False

    async def _create(self, options: dict[str, Any], *, fallback_cache_key: bool) -> Any:
        try:
            return await self.client.responses.create(**options)
        except Exception as exc:
            refused = isinstance(exc, _errors("APIStatusError")) and getattr(exc, "status_code", None) in {400, 422}
            if (
                not fallback_cache_key
                or "prompt_cache_key" not in options
                or not refused
                or not _names_cache_key_rejection(exc)
            ):
                raise
        options.pop("prompt_cache_key", None)
        stream = await self.client.responses.create(**options)
        self._no_cache_key = True
        return stream

    async def _stream(
        self,
        messages: Sequence[Message],
        system: str | PromptRequest,
        tools: Sequence[ToolDefinition] = (),
        *,
        allow_tools: bool = True,
        max_output_tokens: int | None = None,
    ) -> AsyncGenerator[StreamEvent, None]:
        prompt = as_prompt(system)
        inputs: list[dict[str, Any]] = [
            {"role": "developer", "content": s.render()} for s in prompt.supplements if s.kind in PREFIX_KINDS
        ]
        for message in messages:
            if message.role == "tool":
                for r in message.tool_results:
                    output: Any = r.model_text()
                    if r.images:
                        output = [_text(output or IMAGE_ONLY, self.config.protocol)]
                        output.extend(_image(ref, self.config.protocol, self._encode) for ref in r.images)
                    inputs.append({"type": "function_call_output", "call_id": r.call_id, "output": output})
            elif message.role == "assistant" and message.protocol == self.config.protocol and message.native:
                inputs.extend(deepcopy(message.native))
            else:
                if any(b.image is not None for b in message.content):
                    part_blocks = _parts(message, self.config.protocol, self._encode)
                    inputs.append({"role": message.role, "content": part_blocks})
                elif message.text or not message.tool_calls:
                    inputs.append({"role": message.role, "content": message.text})
                inputs.extend(
                    {"type": "function_call", "call_id": c.id, "name": c.name, "arguments": c.arguments}
                    for c in message.tool_calls
                )
        inputs.extend(
            {"role": "developer", "content": s.render()} for s in prompt.supplements if s.kind not in PREFIX_KINDS
        )
        output_limit = self.config.max_output_tokens if max_output_tokens is None else max_output_tokens
        options: dict[str, Any] = {
            "model": self.config.model,
            "input": inputs,
            "store": False,
            "max_output_tokens": output_limit,
            "stream": True,
        }
        if prompt.stable:
            options["instructions"] = prompt.stable
        if tools:
            options["tools"] = _tools(tools, self.config.protocol)
            if not allow_tools:
                options["tool_choice"] = "none"
        send_cache_key = self.config.prompt_cache is True or (
            self.config.prompt_cache is None and not self._no_cache_key
        )
        if send_cache_key:
            options["prompt_cache_key"] = _prompt_cache_key(self.config.model, prompt.stable, options.get("tools"))
        if self.config.include_encrypted_reasoning:
            options["include"] = ["reasoning.encrypted_content"]
        options.update(self._thinking_options())
        arguments: dict[str, str] = {}
        final = None
        stream = await self._create(options, fallback_cache_key=self.config.prompt_cache is None)
        async with stream:
            async for event in stream:
                if event.type in {"response.output_text.delta", "response.refusal.delta"}:
                    yield Delta("text", event.delta)
                elif event.type == "response.reasoning_summary_text.delta":
                    yield Delta("thinking", event.delta)
                elif event.type == "response.output_item.added" and event.item.type == "function_call":
                    arguments[event.item.id] = event.item.arguments or ""
                    yield ToolProgress(ToolCall(event.item.call_id, event.item.name, event.item.arguments), "parsing")
                elif event.type == "response.output_item.added" and event.item.type == "reasoning":
                    yield Delta("thinking", "")
                elif event.type == "response.function_call_arguments.delta":
                    arguments[event.item_id] = arguments.get(event.item_id, "") + event.delta
                elif event.type == "response.incomplete" and _incomplete_reason(event.response) == "max_output_tokens":
                    final, stop = event.response, "max_tokens"
                elif event.type in {"error", "response.failed", "response.incomplete"}:
                    kind = _stream_error_kind(event)
                    if kind in RETRYABLE_BODY_TYPES:
                        raise _RetryableStreamError(kind, "Responses 请求失败或回复不完整，请检查服务与输出预算。")
                    raise ProviderError("Responses 请求失败或回复不完整，请检查服务与输出预算。")
                elif event.type == "response.completed":
                    final, stop = event.response, "completed"
                    if final.status != "completed":
                        raise ProviderError("Responses 回复未完成。")
                if final is not None:
                    raw = tuple(item.model_dump(exclude_none=True) for item in final.output)
                    content: list[ContentBlock] = []
                    calls = []
                    for item in raw:
                        if item["type"] == "message":
                            for block in item["content"]:
                                if block["type"] == "output_text":
                                    content.append(ContentBlock("text", block["text"]))
                                elif block["type"] == "refusal":
                                    content.append(ContentBlock("text", block["refusal"]))
                                else:
                                    raise ProviderError("服务返回了当前不支持的内容。")
                        elif item["type"] == "reasoning":
                            content.extend(ContentBlock("thinking", b["text"]) for b in item.get("summary", []))
                        elif item["type"] == "function_call":
                            streamed = arguments.get(item.get("id"))
                            if streamed:
                                if item["arguments"] and item["arguments"] != streamed:
                                    raise ProviderError("工具参数分片与最终响应不一致；未执行工具。")
                                item["arguments"] = streamed
                            calls.append(ToolCall(item["call_id"], item["name"], item["arguments"]))
                        else:
                            raise ProviderError("服务返回了当前不支持的内容。")
                    usage = parse_usage(final.usage, self.config.protocol)
                    retained = tuple(
                        item for item in raw if item["type"] != "reasoning" or item.get("encrypted_content")
                    )
                    _valid_calls(calls)
                    yield Completed(
                        Message("assistant", tuple(content), self.config.protocol, retained, tuple(calls)), stop, usage
                    )
                    return
        raise ProviderError("Responses 流在完成信号前中断，请重新发送。")


def _merge_user_content(first: Any, second: Any, protocol: str) -> Any:
    if isinstance(first, str) and isinstance(second, str):
        if not first:
            return second
        if not second:
            return first
        return f"{first}\n\n{second}"
    left = list(first) if isinstance(first, list) else ([_text(first, protocol)] if first else [])
    right = list(second) if isinstance(second, list) else ([_text(second, protocol)] if second else [])
    return left + right


def _coalesce_adjacent_users(
    entries: Sequence[dict[str, Any]], protocol: str = "openai-chat-completions"
) -> list[dict[str, Any]]:
    """Merge consecutive user messages so strict chat templates see alternating roles."""
    merged: list[dict[str, Any]] = []
    for entry in entries:
        if merged and entry.get("role") == "user" and merged[-1].get("role") == "user":
            merged[-1] = {
                **merged[-1],
                "content": _merge_user_content(merged[-1].get("content", ""), entry.get("content", ""), protocol),
            }
        else:
            merged.append(dict(entry))
    return merged


class ChatCompletionsProvider(SDKProvider):
    _no_cache_key = False
    _no_openrouter_cache = False

    async def _create(
        self,
        options: dict[str, Any],
        *,
        fallback_cache_key: bool,
        fallback_messages: list[dict[str, Any]] | None = None,
    ) -> Any:
        try:
            return await self.client.chat.completions.create(**options)
        except Exception as exc:
            refused = isinstance(exc, _errors("APIStatusError")) and getattr(exc, "status_code", None) in {400, 422}
            if not refused:
                raise
            if fallback_cache_key and "prompt_cache_key" in options and _names_cache_key_rejection(exc):
                options.pop("prompt_cache_key", None)
                stream = await self.client.chat.completions.create(**options)
                self._no_cache_key = True
                return stream
            if fallback_messages is not None and _names_cache(exc):
                options["messages"] = fallback_messages
                stream = await self.client.chat.completions.create(**options)
                self._no_openrouter_cache = True
                return stream
            raise

    async def _stream(
        self,
        messages: Sequence[Message],
        system: str | PromptRequest,
        tools: Sequence[ToolDefinition] = (),
        *,
        allow_tools: bool = True,
        max_output_tokens: int | None = None,
    ) -> AsyncGenerator[StreamEvent, None]:
        prompt = as_prompt(system)
        history: list[dict[str, Any]] = [
            {"role": "system", "content": s.render()} for s in prompt.supplements if s.kind in PREFIX_KINDS
        ]
        for message in messages:
            if message.role == "tool":
                history.extend(
                    {
                        "role": "tool",
                        "tool_call_id": r.call_id,
                        "content": r.model_text() or IMAGE_ONLY * bool(r.images),
                    }
                    for r in message.tool_results
                )
                images = [ref for r in message.tool_results for ref in r.images]
                if images:
                    history.append(
                        {"role": "user", "content": _labelled(TOOL_IMAGES, images, self.config.protocol, self._encode)}
                    )
            elif message.protocol == self.config.protocol and message.native:
                history.extend(deepcopy(message.native))
            else:
                content: Any = message.text
                if any(b.image is not None for b in message.content):
                    content = _parts(message, self.config.protocol, self._encode)
                entry: dict[str, Any] = {"role": message.role, "content": content}
                if message.tool_calls:
                    entry["tool_calls"] = [
                        {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": c.arguments}}
                        for c in message.tool_calls
                    ]
                history.append(entry)
        if prompt.stable:
            history.insert(0, {"role": "system", "content": prompt.stable})
        trailing_role = "user" if any(item.get("role") != "system" for item in history) else "system"
        history.extend(
            {"role": trailing_role, "content": s.render()} for s in prompt.supplements if s.kind not in PREFIX_KINDS
        )
        history = _coalesce_adjacent_users(history, self.config.protocol)
        plain_history: list[dict[str, Any]] | None = None
        use_openrouter_cache = (
            self.config.prompt_cache is not False
            and not self._no_openrouter_cache
            and _is_openrouter_claude(self.config.base_url, self.config.model)
        )
        if use_openrouter_cache:
            marked_history = _with_openrouter_claude_cache(history)
            if marked_history is not history:
                plain_history = history
                history = marked_history
        output_limit = self.config.max_output_tokens if max_output_tokens is None else max_output_tokens
        options: dict[str, Any] = {
            "model": self.config.model,
            "messages": history,
            self.config.max_tokens_field: output_limit,
            "stream": True,
        }
        if self.config.stream_usage:
            options["stream_options"] = {"include_usage": True}
        if tools:
            options["tools"] = _tools(tools, self.config.protocol)
            if not allow_tools:
                options["tool_choice"] = "none"
        send_cache_key = self.config.prompt_cache is True or (
            self.config.prompt_cache is None
            and not self._no_cache_key
            and _is_openai_cache_key_host(self.config.base_url)
        )
        if send_cache_key:
            options["prompt_cache_key"] = _prompt_cache_key(self.config.model, prompt.stable, options.get("tools"))
        options.update(self._thinking_options())
        stream = await self._create(
            options,
            fallback_cache_key=self.config.prompt_cache is None,
            fallback_messages=plain_history if self.config.prompt_cache is None else None,
        )
        text: list[str] = []
        thinking: list[str] = []
        reason = None
        usage = Usage()
        fragments: dict[int, dict[str, str]] = {}
        async with stream:
            async for chunk in stream:
                if chunk.usage is not None:
                    usage = parse_usage(chunk.usage, self.config.protocol)
                if not chunk.choices:
                    continue
                choice = chunk.choices[0]
                if getattr(choice.delta, "function_call", None):
                    raise ProviderError("不支持缺少调用 ID 的旧式 function_call。")
                for fragment in choice.delta.tool_calls or ():
                    first = fragment.index not in fragments
                    call = fragments.setdefault(fragment.index, {"id": "", "name": "", "arguments": ""})
                    if fragment.id:
                        call["id"] += fragment.id
                    if fragment.function:
                        call["name"] += fragment.function.name or ""
                        call["arguments"] += fragment.function.arguments or ""
                    if first:
                        yield ToolProgress(ToolCall(call["id"], call["name"], call["arguments"]), "parsing")
                if choice.delta.content:
                    text.append(choice.delta.content)
                    yield Delta("text", choice.delta.content)
                if getattr(choice.delta, "refusal", None):
                    text.append(choice.delta.refusal)
                    yield Delta("text", choice.delta.refusal)
                # OpenAI-compatible gateways use either reasoning_content (DeepSeek/DashScope) or reasoning (OpenRouter/vLLM).
                reasoning = getattr(choice.delta, "reasoning_content", None)
                if not isinstance(reasoning, str) or not reasoning:
                    reasoning = getattr(choice.delta, "reasoning", None)
                if isinstance(reasoning, str) and reasoning:
                    thinking.append(reasoning)
                    yield Delta("thinking", reasoning)
                if choice.finish_reason:
                    reason = choice.finish_reason
        if reason not in {"stop", "content_filter", "tool_calls", "length"}:
            raise ProviderError("Chat Completions 回复未完成，请检查服务连接。")
        content = [ContentBlock("text", "".join(text))]
        if thinking:
            content.insert(0, ContentBlock("thinking", "".join(thinking)))
        calls = tuple(ToolCall(**value) for _, value in sorted(fragments.items()))
        _valid_calls(calls)
        if reason == "tool_calls" and not calls:
            raise ProviderError("服务报告工具调用但未返回完整调用；未执行工具。")
        native: dict[str, Any] = {"role": "assistant", "content": "".join(text)}
        if thinking:
            native["reasoning_content"] = "".join(thinking)
        if calls:
            native["tool_calls"] = [
                {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": c.arguments}} for c in calls
            ]
        stop = "max_tokens" if reason == "length" else reason
        yield Completed(Message("assistant", tuple(content), self.config.protocol, (native,), calls), stop, usage)


@runtime_checkable
class ModelProvider(Protocol):
    """Shared structural contract implemented by both SDK and CLI proxy adapters."""

    thinking: str | None

    def stream(
        self,
        messages: Sequence[Message],
        system: str | PromptRequest,
        tools: Sequence[ToolDefinition] = (),
        *,
        allow_tools: bool = True,
        max_output_tokens: int | None = None,
    ) -> AsyncIterator[StreamEvent]: ...

    async def close(self) -> None: ...


def create_provider(config: ProviderSettings, *, http_client: Any = None) -> ModelProvider:
    adapters = {
        "anthropic-messages": AnthropicProvider,
        "openai-responses": ResponsesProvider,
        "openai-chat-completions": ChatCompletionsProvider,
    }
    return adapters[config.protocol](config, http_client=http_client)
