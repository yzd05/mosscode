"""Single-use expert consultations with optional local-verified structured patches."""

from __future__ import annotations

import ast
import asyncio
import json
import math
import os
import re
import stat
from collections.abc import Awaitable, Callable, Sequence
from contextlib import aclosing
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

from .config import ProviderConfig
from .context import estimate_text
from .credentials import placeholder_problem
from .failure_evidence import RecentModification, extract_failure_evidence, format_failure_evidence
from .limits import stream
from .memory import find_secret
from .mentions import find_mentions
from .messages import SHELL, Completed, ContentBlock, Message, ProviderError, ToolResult, Usage
from .paths import SecurityError
from .providers import create_provider
from .redaction import is_loopback_url, redact
from .tool_core import Decision, ToolFailure, ToolRegistry, file_io
from .tools.diffing import unified_diff
from .tools.files import (
    EditFile,
    EditItem,
    EditParams,
    WriteGuard,
    _syntax_diagnostic,
    atomic_write,
    decode_text,
    file_write_lock,
    same_file,
)
from .usage import request_cost
from .user_command import CommandRun, run_user_command

INSTRUCTIONS = (
    "请作为编程顾问给出简短的排查、修复和验证建议。只提供文字，不调用工具。"
    "若能给出确定代码修改，请按相对路径附上结构化差异块（文件路径单独占一行，紧跟 "
    "<<<<<<< SEARCH、待替换原文、=======、新内容、>>>>>>> REPLACE）。"
)
MAX_OUTPUT = 4096
MAX_QUESTION_BYTES = 8192
DRAFT_BUDGET_BYTES = 6000
TYPICAL_OUTPUT_TOKENS = 512
_COLON_RANGE_RE = re.compile(r"(?<!\S)(@[^\s#\"']+):(\d+)(?:-(\d+))?")
_SHELL_EXIT_RE = re.compile(r"退出码\s+(-?\d+)")
_SHELL_CMD_RE = re.compile(r"<command>\n(.*?)\n</command>", re.DOTALL)
_SHELL_OUT_RE = re.compile(r"<output>\n(.*?)\n</output>", re.DOTALL)

_FENCE_RE = re.compile(r"^[ \t]*`{3,}")
_SEARCH_RE = re.compile(r"^<{7}[ \t]+SEARCH[ \t]*$")
_DIVIDER_RE = re.compile(r"^={7}[ \t]*$")
_REPLACE_RE = re.compile(r"^>{7}[ \t]+REPLACE[ \t]*$")
_MARKER_PREFIX_RE = re.compile(r"^(?:<{7}|>{7})")
_PATH_PREFIX_RE = re.compile(
    r"^(?:#{1,6}[ \t]+|[-*][ \t]+|\d+\.[ \t]+)*(?:(?:file|path|文件|路径)[ \t]*[:：][ \t]*)?",
    re.IGNORECASE,
)
_BARE_NAMES = frozenset({"Makefile", "Dockerfile", "GNUmakefile", "Justfile", "Procfile", "Rakefile"})


@dataclass(frozen=True)
class PatchHunk:
    path: str
    old_lines: tuple[str, ...]
    new_lines: tuple[str, ...]


@dataclass(frozen=True)
class FilePatch:
    path: Path
    display: str
    sources: tuple[str, ...]
    before_bytes: bytes
    after_bytes: bytes
    metadata: os.stat_result
    diff: str
    matches: int
    params: EditParams
    added: int = 0
    removed: int = 0

    @property
    def before(self) -> str:
        return self.before_bytes.decode("utf-8")

    @property
    def after(self) -> str:
        return self.after_bytes.decode("utf-8")


@dataclass(frozen=True)
class PatchPlan:
    ok: bool
    has_blocks: bool
    changes: tuple[FilePatch, ...] = ()
    diff: str = ""
    code: str = ""
    reason: str = ""


@dataclass(frozen=True)
class AppliedPatch:
    changes: tuple[FilePatch, ...]
    diff: str


@dataclass(frozen=True)
class Consultation:
    target: ProviderConfig
    question: str
    ceiling: float
    typical_cost: float = 0.0
    question_bytes: int = 0
    estimated_input_tokens: int = 0
    whole_window_ceiling: float = 0.0


@dataclass(frozen=True)
class Advice:
    text: str
    cost: float | None
    patch: PatchPlan = PatchPlan(False, False)


@dataclass(frozen=True)
class ExpertDraft:
    text: str
    verify_command: str = ""
    notice: str = ""


def _sensitive(text: str) -> bool:
    return bool(
        redact(text) != text
        or find_secret(text)
        or re.search(r"(?i)\b(?:bearer\s+\S+|(?:authorization|cookie|x-api-key)\s*:)", text)
    )


def _sanitize_draft_block(text: str) -> str:
    """Redact credentials and drop individual lines that still trip secret heuristics."""
    safe_lines = [line for line in redact(text).splitlines() if not _sensitive(line)]
    return "\n".join(safe_lines).strip()


def _clip_utf8(text: str, max_bytes: int, *, from_tail: bool = False) -> str:
    encoded = text.encode("utf-8")
    if len(encoded) <= max_bytes:
        return text
    if max_bytes <= 40:
        return encoded[:max_bytes].decode("utf-8", errors="ignore")
    if from_tail:
        tail = encoded[-(max_bytes - 24) :].decode("utf-8", errors="ignore")
        nl = tail.find("\n")
        return "…（前文已省略）\n" + (tail[nl + 1 :] if nl >= 0 else tail)
    head = encoded[: max_bytes - 24].decode("utf-8", errors="ignore")
    nl = head.rfind("\n")
    return (head[:nl] if nl > 0 else head) + "\n…（后文已省略）"


def _strip_read_line_numbers(output: str) -> str:
    raw_lines: list[str] = []
    for line in output.splitlines():
        if line.startswith("（共 ") and "继续读取）" in line:
            continue
        prefix, sep, rest = line.partition("\t")
        if sep and prefix.strip().isdigit():
            raw_lines.append(rest)
        else:
            raw_lines.append(line)
    return "\n".join(raw_lines)


def _normalize_colon_mentions(text: str) -> str:
    def repl(match: re.Match[str]) -> str:
        base, start, end = match.group(1), match.group(2), match.group(3)
        return f"{base}#L{start}-L{end}" if end else f"{base}#L{start}"

    return _COLON_RANGE_RE.sub(repl, text)


async def expand_draft_mentions(
    text: str,
    registry: ToolRegistry | None,
    *,
    budget_bytes: int = DRAFT_BUDGET_BYTES,
) -> ExpertDraft:
    """Explicitly expand @file[#Lstart-Lend] or @file:start-end into editable raw code blocks during draft editing."""
    if not text.strip() or registry is None:
        return ExpertDraft(text)
    normalized = _normalize_colon_mentions(text)
    mentions = await asyncio.to_thread(find_mentions, normalized, registry.permissions.root)
    files = [m for m in mentions if not m.directory]
    if not files:
        return ExpertDraft(text)

    blocks: list[str] = [text.strip()]
    used = len(blocks[0].encode("utf-8"))
    notes: list[str] = []
    for mention in files[:6]:
        remaining = budget_bytes - used - 64
        if remaining < 120:
            notes.append("片段已达草稿预算上限，其余引用未展开。")
            break
        result = await registry.read_for_user(str(mention.path), mention.offset, mention.limit)
        if result.is_error or result.images:
            notes.append(f"{mention.name} 未展开：{result.output}")
            continue
        raw_code = _strip_read_line_numbers(result.output)
        if _sensitive(raw_code):
            notes.append(f"{mention.name} 疑似含敏感凭据，未自动插入。")
            continue
        clipped = _clip_utf8(raw_code, remaining)
        header = mention.name
        if mention.limit is not None:
            header += f" (L{mention.offset}-L{mention.offset + mention.limit - 1})"
        elif mention.offset > 1:
            header += f" (L{mention.offset}+)"
        snippet_block = f"{header}\n```\n{clipped}\n```"
        blocks.append(snippet_block)
        used += len(snippet_block.encode("utf-8")) + 2

    notice = "；".join(notes) if notes else "已展开引用片段（尚未外发），请核对后再按 Ctrl+P 预览。"
    return ExpertDraft("\n\n".join(blocks), notice=notice)


def build_failure_draft(conversation, *, budget_bytes: int = DRAFT_BUDGET_BYTES) -> ExpertDraft:
    """Extract a sanitized, bounded draft from recent local errors/diffs only when explicitly requested by the user."""
    history: tuple[Message, ...] | list[Message] = getattr(conversation, "history", ())
    if not history:
        return ExpertDraft("", "", "当前会话暂无可提取的任务或报错记录。")

    call_args: dict[str, str] = {}
    for msg in history:
        if msg.role == "assistant":
            for call in msg.tool_calls:
                call_args[call.id] = call.arguments

    user_goal = ""
    for msg in reversed(history):
        if msg.role == "user" and msg.synthetic is None and msg.text.strip():
            user_goal = _sanitize_draft_block(msg.text)
            if user_goal:
                break

    registry = getattr(conversation, "registry", None)
    root = getattr(getattr(registry, "permissions", None), "root", None)
    session_dir = getattr(getattr(registry, "permissions", None), "session_dir", None)

    recent_mods: list[RecentModification] = []
    seen_mod_paths: set[str] = set()
    for msg in reversed(history):
        if msg.role != "tool":
            continue
        for res in reversed(msg.tool_results):
            if res.name not in {"edit_file", "write_file"} or res.is_error:
                continue
            mod_path = res.details.get("path")
            if not isinstance(mod_path, str) or not mod_path or mod_path in seen_mod_paths:
                continue
            seen_mod_paths.add(mod_path)
            raw_syms = res.details.get("changed_symbols")
            syms = tuple(s for s in raw_syms if isinstance(s, str)) if isinstance(raw_syms, list) else ()
            raw_rng = res.details.get("line_range")
            rng = (int(raw_rng[0]), int(raw_rng[1])) if isinstance(raw_rng, list) and len(raw_rng) == 2 else None
            recent_mods.append(RecentModification(mod_path, syms, rng))

    failure_text = ""
    evidence_summary = ""
    verify_cmd = ""
    for msg in reversed(history):
        if msg.synthetic == SHELL:
            exit_match = _SHELL_EXIT_RE.search(msg.text)
            code = int(exit_match.group(1)) if exit_match else 0
            if code != 0:
                cmd_m = _SHELL_CMD_RE.search(msg.text)
                out_m = _SHELL_OUT_RE.search(msg.text)
                cmd = _sanitize_draft_block(cmd_m.group(1)) if cmd_m else ""
                raw_out = out_m.group(1) if out_m else ""
                out = _sanitize_draft_block(raw_out)
                if cmd and not verify_cmd:
                    verify_cmd = cmd
                ev = extract_failure_evidence(raw_out, root=root, recent_edits=recent_mods)
                if ev.has_evidence:
                    evidence_summary = _sanitize_draft_block(format_failure_evidence(ev, max_chars=1200))
                failure_text = f"命令：{cmd}（退出码 {code}）\n{_clip_utf8(out, 2000, from_tail=True)}".strip()
                break
        if msg.role == "tool":
            for res in reversed(msg.tool_results):
                exit_code = res.details.get("exit_code")
                syntax_err = res.details.get("syntax_error")
                if res.name == "execute_command" and (res.is_error or (exit_code is not None and exit_code != 0)):
                    cmd = ""
                    raw_arg = call_args.get(res.call_id, "")
                    if raw_arg:
                        try:
                            parsed = json.loads(raw_arg)
                            if isinstance(parsed, dict) and isinstance(parsed.get("command"), str):
                                cmd = _sanitize_draft_block(parsed["command"])
                        except ValueError:
                            pass
                    if cmd and not verify_cmd:
                        verify_cmd = cmd
                    source_output = res.output
                    persisted_raw = res.details.get("persisted")
                    if isinstance(persisted_raw, str) and isinstance(session_dir, Path):
                        try:
                            persisted_file = Path(persisted_raw).resolve()
                            if persisted_file.is_relative_to(session_dir.resolve()) and persisted_file.is_file():
                                source_output = persisted_file.read_text(encoding="utf-8", errors="replace")
                        except OSError:
                            pass
                    ev = extract_failure_evidence(
                        source_output,
                        root=root,
                        recent_edits=recent_mods,
                        persisted_path=persisted_raw if isinstance(persisted_raw, str) else None,
                    )
                    if ev.has_evidence:
                        evidence_summary = _sanitize_draft_block(format_failure_evidence(ev, max_chars=1200))
                    out = _sanitize_draft_block(res.output)
                    header = f"命令：{cmd}" if cmd else "命令执行失败"
                    if exit_code is not None:
                        header += f"（退出码 {exit_code}）"
                    failure_text = f"{header}\n{_clip_utf8(out, 2000, from_tail=True)}".strip()
                    break
                if res.is_error or syntax_err:
                    out = _sanitize_draft_block(res.model_text())
                    failure_text = f"工具 {res.name} 报错：\n{_clip_utf8(out, 1400, from_tail=True)}".strip()
                    break
            if failure_text:
                break

    recent_diff = ""
    for msg in reversed(history):
        if msg.role == "tool":
            for res in reversed(msg.tool_results):
                diff_val = res.details.get("diff")
                if isinstance(diff_val, str) and diff_val.strip():
                    safe_diff = _sanitize_draft_block(diff_val)
                    if safe_diff:
                        recent_diff = _clip_utf8(safe_diff, 1600)
                        break
            if recent_diff:
                break

    sections: list[str] = []
    if user_goal:
        sections.append("问题描述：\n" + _clip_utf8(user_goal, 1200))
    if evidence_summary:
        sections.append(evidence_summary)
    if failure_text:
        sections.append("最近报错：\n```\n" + failure_text + "\n```")
    if recent_diff:
        sections.append("本机最近改动差异：\n```diff\n" + recent_diff + "\n```")

    if not sections:
        return ExpertDraft("", "", "当前会话暂无可提取的任务或报错记录。")

    combined = _clip_utf8("\n\n".join(sections), budget_bytes)
    note = "已提取最近报错草稿（尚未外发），请核对并补充相关目标源码片段后再按 Ctrl+P 预览。"
    if verify_cmd:
        note = "已提取最近报错草稿，并将失败命令填入本机复验框（不外发）；请核对草稿后再按 Ctrl+P 预览。"
    return ExpertDraft(combined, verify_command=verify_cmd, notice=note)


def _extract_path_header(line: str) -> str | None:
    """Recognize standalone relative file path headers without mistaking prose sentences for paths."""
    cleaned = _PATH_PREFIX_RE.sub("", line.strip()).strip()
    cleaned = cleaned.rstrip(":：").strip()
    for wrapper in ("**", "`", '"', "'"):
        if len(cleaned) >= 2 * len(wrapper) and cleaned.startswith(wrapper) and cleaned.endswith(wrapper):
            cleaned = cleaned[len(wrapper) : -len(wrapper)].strip()
    cleaned = cleaned.rstrip(":：").strip()
    if not cleaned or len(cleaned) > 240 or "://" in cleaned:
        return None
    if any(ch.isspace() or ch in '`<>|*?"\0' for ch in cleaned):
        return None
    if cleaned.startswith(("-", "#")):
        return None
    has_sep = "/" in cleaned or "\\" in cleaned
    has_ext = bool(re.search(r"\.[A-Za-z0-9_+-]{1,12}$", cleaned))
    base = cleaned.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    if not (has_sep or has_ext or base in _BARE_NAMES):
        return None
    return cleaned


def parse_patch(text: str) -> tuple[tuple[PatchHunk, ...], str]:
    """Parse Aider-style SEARCH/REPLACE blocks; fail closed if any marker is unclosed or unanchored."""
    lines = text.replace("\r\n", "\n").split("\n")
    has_marker = any(
        _SEARCH_RE.match(line) or _REPLACE_RE.match(line) or _MARKER_PREFIX_RE.match(line) for line in lines
    )
    if not has_marker:
        return (), ""

    hunks: list[PatchHunk] = []
    current_path: str | None = None
    state = "outside"
    old_lines: list[str] = []
    new_lines: list[str] = []

    for line in lines:
        if state == "outside":
            if _SEARCH_RE.match(line):
                if not current_path:
                    return (), "结构化补丁缺少目标文件路径，未修改文件。"
                state = "search"
                old_lines = []
                new_lines = []
                continue
            if _REPLACE_RE.match(line) or _MARKER_PREFIX_RE.match(line):
                return (), "结构化补丁起止标记不匹配，未修改文件。"
            if not line.strip() or _FENCE_RE.match(line):
                continue
            header = _extract_path_header(line)
            if header is not None:
                current_path = header
        elif state == "search":
            if _DIVIDER_RE.match(line):
                state = "replace"
            elif _SEARCH_RE.match(line) or _REPLACE_RE.match(line) or _MARKER_PREFIX_RE.match(line):
                return (), "结构化补丁缺少 ======= 分隔线，未修改文件。"
            else:
                old_lines.append(line)
        elif state == "replace":
            if _REPLACE_RE.match(line):
                assert current_path is not None
                hunks.append(PatchHunk(current_path, tuple(old_lines), tuple(new_lines)))
                state = "outside"
            elif _SEARCH_RE.match(line) or _MARKER_PREFIX_RE.match(line):
                return (), "结构化补丁缺少 >>>>>>> REPLACE 结束标记，未修改文件。"
            else:
                new_lines.append(line)

    if state != "outside" or not hunks:
        return (), "结构化补丁未正常闭合，未修改文件。"
    return tuple(hunks), ""


def strip_patch_blocks(text: str) -> str:
    """Remove structured SEARCH/REPLACE blocks and their path/fence wrappers, keeping surrounding prose."""
    lines = text.replace("\r\n", "\n").split("\n")
    kept: list[str] = []
    idx, total = 0, len(lines)
    while idx < total:
        line = lines[idx]
        if not _SEARCH_RE.match(line):
            kept.append(line)
            idx += 1
            continue
        popped_fence = False
        if kept and not kept[-1].strip():
            kept.pop()
        for _ in range(2):
            if kept and not popped_fence and _FENCE_RE.match(kept[-1]):
                kept.pop()
                popped_fence = True
            elif kept and _extract_path_header(kept[-1]) is not None:
                kept.pop()
        idx += 1
        while idx < total and not _REPLACE_RE.match(lines[idx]):
            idx += 1
        if idx < total:
            idx += 1
        if popped_fence and idx < total and _FENCE_RE.match(lines[idx]):
            idx += 1
    cleaned = re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()
    return cleaned


def _diff_counts(diff: str) -> tuple[int, int]:
    added = sum(1 for line in diff.splitlines() if line.startswith("+") and not line.startswith("+++"))
    removed = sum(1 for line in diff.splitlines() if line.startswith("-") and not line.startswith("---"))
    return added, removed


def _json_strict_equal(left: Any, right: Any) -> bool:
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(_json_strict_equal(value, right[key]) for key, value in left.items())
    if isinstance(left, list):
        return len(left) == len(right) and all(_json_strict_equal(a, b) for a, b in zip(left, right, strict=True))
    return left == right


def _validate_semantic_change(path: Path, before: str, after: str, display: str) -> tuple[str, str] | None:
    """Reject newline-only, whitespace-only, comment-only (unchanged Python AST), or syntax-breaking patches."""
    before_lf = before.replace("\r\n", "\n")
    after_lf = after.replace("\r\n", "\n")
    if before_lf == after_lf:
        return "no_change", f"{display}：补丁仅改变换行符或无实质变化，未修改文件。"

    diagnostic = _syntax_diagnostic(path, after, display)
    if diagnostic is not None and _syntax_diagnostic(path, before, display) is None:
        return "syntax_error", f"{display}：补丁引入语法错误（{diagnostic}），未修改文件。"

    suffix = path.suffix.lower()
    if suffix == ".py":
        try:
            before_tree = ast.parse(before_lf, filename=display)
            after_tree = ast.parse(after_lf, filename=display)
        except (SyntaxError, ValueError):
            before_tree = after_tree = None
        if before_tree is not None and after_tree is not None:
            if ast.dump(before_tree, include_attributes=False) == ast.dump(after_tree, include_attributes=False):
                return "ast_unchanged", f"{display}：补丁仅修改注释或空白格式，未改变可执行逻辑，未修改文件。"
        return None

    if suffix == ".json":
        try:
            if _json_strict_equal(json.loads(before_lf), json.loads(after_lf)):
                return "no_change", f"{display}：补丁仅调整空白格式，JSON 数据未变化，未修改文件。"
        except json.JSONDecodeError:
            pass
        return None

    before_tokens = [line.strip() for line in before_lf.splitlines() if line.strip()]
    after_tokens = [line.strip() for line in after_lf.splitlines() if line.strip()]
    if before_tokens == after_tokens:
        return "no_change", f"{display}：补丁仅修改空白字符，未改变有效内容，未修改文件。"
    return None


def _resolve_file_items(before: str, display: str, hunks: list[PatchHunk]) -> EditParams:
    """Convert line-oriented SEARCH/REPLACE hunks into verified EditItems with clean line deletion and EOF support."""
    current = before
    items: list[EditItem] = []
    for hunk in hunks:
        if not hunk.old_lines or not any(line for line in hunk.old_lines) and len(hunk.old_lines) == 0:
            raise ToolFailure("invalid_patch", f"{display}：SEARCH 原文块不能为空。")
        old_nl = "".join(line + "\n" for line in hunk.old_lines)
        new_nl = "".join(line + "\n" for line in hunk.new_lines)
        candidate = EditItem(old_text=old_nl, new_text=new_nl)
        try:
            current, _, _, _, _ = EditFile._replace_one(current, candidate)
            items.append(candidate)
            continue
        except ToolFailure as exc:
            if exc.code != "match_count" or exc.details.get("matches") != 0:
                raise
        old_raw = "\n".join(hunk.old_lines)
        if not old_raw:
            raise ToolFailure("invalid_patch", f"{display}：SEARCH 原文块不能为空。")
        fallback = EditItem(old_text=old_raw, new_text="\n".join(hunk.new_lines))
        current, _, _, _, _ = EditFile._replace_one(current, fallback)
        items.append(fallback)
    return EditParams(path=display, edits=items)


def _check_edit_permission(registry: ToolRegistry, edit_tool: EditFile, params: EditParams) -> Decision | None:
    """Enforce plan mode, protected files, workspace boundaries, and explicit deny rules."""
    try:
        operation = registry.permissions.operation(edit_tool, params, typed=False)
    except SecurityError as exc:
        return Decision("deny", exc.code, str(exc))
    decision = registry.permissions.decide(operation, read_only=False)
    return decision if decision.action == "deny" else None


def _patch_snapshot(tool: EditFile, path: Path, sources: tuple[str, ...]) -> tuple[bytes, os.stat_result]:
    if any(tool.path(source) != path for source in sources):
        raise ToolFailure("target_changed", "目标路径已变化。")
    before = path.lstat()
    if not stat.S_ISREG(before.st_mode):
        raise ToolFailure("target_changed", "目标必须是普通文件。")
    content = path.read_bytes()
    after = path.lstat()
    if (
        not same_file(before, after)
        or before.st_mtime_ns != after.st_mtime_ns
        or len(content) != after.st_size
        or path.resolve(strict=True) != path
    ):
        raise ToolFailure("target_changed", "读取时目标文件已变化。")
    return content, after


def inspect_patch(registry: ToolRegistry | None, text: str) -> PatchPlan:
    """Validate structured SEARCH/REPLACE blocks purely in memory without touching files on disk."""
    hunks, parse_error = parse_patch(text)
    if parse_error:
        return PatchPlan(False, True, code="invalid_patch", reason=parse_error)
    if not hunks:
        return PatchPlan(False, False)
    if registry is None:
        return PatchPlan(False, True, code="no_registry", reason="当前会话未挂载工具注册表，无法校验补丁。")
    edit_tool = registry.get("edit_file")
    if not isinstance(edit_tool, EditFile):
        return PatchPlan(False, True, code="edit_unavailable", reason="当前会话未启用文件编辑工具，无法应用补丁。")
    if "edit_file" in registry.forbidden:
        return PatchPlan(False, True, code="subagent_forbidden", reason="当前会话禁止使用文件编辑工具。")

    grouped: dict[Path, tuple[str, list[PatchHunk]]] = {}
    for hunk in hunks:
        try:
            resolved = edit_tool.path(hunk.path)
        except ToolFailure as exc:
            return PatchPlan(False, True, code=exc.code, reason=f"{hunk.path}：{exc}")
        display = edit_tool.display(resolved)
        entry = grouped.get(resolved)
        if entry is None:
            grouped[resolved] = (display, [hunk])
        else:
            entry[1].append(hunk)

    changes: list[FilePatch] = []
    diffs: list[str] = []
    for path, (display, file_hunks) in grouped.items():
        for hunk in file_hunks:
            if problem := placeholder_problem("\n".join(hunk.new_lines)):
                return PatchPlan(False, True, code="secret_placeholder", reason=f"{display}：{problem}")
        probe_items = [
            EditItem(
                old_text="\n".join(h.old_lines) or "\n",
                new_text="\n".join(h.new_lines),
            )
            for h in file_hunks
        ]
        denied = _check_edit_permission(registry, edit_tool, EditParams(path=display, edits=probe_items))
        if denied is not None:
            return PatchPlan(False, True, code=denied.code, reason=f"{display}：{denied.reason}")
        if not path.exists():
            return PatchPlan(False, True, code="not_found", reason=f"{display}：目标文件不存在，未修改文件。")
        if path.is_dir():
            return PatchPlan(False, True, code="is_directory", reason=f"{display}：目标是目录，不能作为文本文件编辑。")
        try:
            sources = tuple(dict.fromkeys(h.path for h in file_hunks))
            before_bytes, metadata = _patch_snapshot(edit_tool, path, sources)
            before = decode_text(before_bytes)
        except UnicodeError:
            return PatchPlan(False, True, code="encoding_error", reason=f"{display}：文件不是 UTF-8 文本。")
        except ToolFailure as exc:
            return PatchPlan(False, True, code=exc.code, reason=f"{display}：{exc}")
        except OSError as exc:
            return PatchPlan(False, True, code="os_error", reason=f"{display}：读取失败（{exc.strerror or exc}）。")

        try:
            params = _resolve_file_items(before, display, file_hunks)
            after, count, _, _ = EditFile._replace(before, params)
        except ToolFailure as exc:
            return PatchPlan(False, True, code=exc.code, reason=f"{display}：{exc}")

        denied = _check_edit_permission(registry, edit_tool, params)
        if denied is not None:
            return PatchPlan(False, True, code=denied.code, reason=f"{display}：{denied.reason}")

        semantic_error = _validate_semantic_change(path, before, after, display)
        if semantic_error is not None:
            code, reason = semantic_error
            return PatchPlan(False, True, code=code, reason=reason)

        diff = unified_diff(before, after, display)
        added, removed = _diff_counts(diff)
        changes.append(
            FilePatch(
                path,
                display,
                sources,
                before_bytes,
                after.encode("utf-8"),
                metadata,
                diff,
                count,
                params,
                added,
                removed,
            )
        )
        if diff:
            diffs.append(diff)

    return PatchPlan(True, True, tuple(changes), "\n".join(diffs))


@dataclass
class _PatchTransaction:
    registry: ToolRegistry
    tool: EditFile
    undo: bool = False
    written: list[FilePatch] = field(default_factory=list)

    def _authorize(self, change: FilePatch) -> None:
        if self.registry.get("edit_file") is not self.tool or "edit_file" in self.registry.forbidden:
            raise ToolFailure("edit_unavailable", "当前会话未启用文件编辑工具。")
        denied = _check_edit_permission(self.registry, self.tool, change.params)
        if denied is not None:
            raise ToolFailure(denied.code, f"{change.display}：{denied.reason}")

    def _check(self, change: FilePatch, undo: bool) -> None:
        self._authorize(change)
        stale_code = "stale_rollback" if undo else "stale_preview"
        try:
            content, metadata = _patch_snapshot(self.tool, change.path, change.sources)
        except (OSError, ToolFailure) as exc:
            raise ToolFailure(
                stale_code, f"{change.display}：无法确认原目标文件，未覆盖。", dirty_files=(change.display,)
            ) from exc
        expected = change.after_bytes if undo else change.before_bytes
        if content != expected or not same_file(change.metadata, metadata):
            raise ToolFailure(
                stale_code,
                f"{change.display}：文件已被其他操作修改，未覆盖。请检查工作区。",
                dirty_files=(change.display,),
            )

    def _write(self, change: FilePatch, *, undo: bool, checkpoint: bool = False) -> FilePatch:
        def validate() -> None:
            self._check(change, undo)

        def check_restore_path() -> None:
            self._authorize(change)
            if any(self.tool.path(source) != change.path for source in change.sources):
                raise ToolFailure("target_changed", "目标路径已变化。")

        with file_write_lock(change.path):
            validate()
            if checkpoint:
                self.tool._before_write(change.path)
            content = change.before_bytes if undo else change.after_bytes
            guard = WriteGuard(
                change.display,
                change.after_bytes if undo else change.before_bytes,
                change.metadata,
                validate,
                check_restore_path,
                "stale_rollback" if undo else "stale_preview",
            )
            metadata = atomic_write(change.path, content, guard=guard)
            return replace(change, metadata=metadata)

    def _record(self, change: FilePatch) -> None:
        self.tool.state.record(change.path, (change.metadata.st_mtime_ns, change.metadata.st_size))

    def compensate(self, cause: BaseException) -> None:
        dirty = list(cause.details.get("dirty_files", ())) if isinstance(cause, ToolFailure) else []
        recovery = list(cause.details.get("recovery_files", ())) if isinstance(cause, ToolFailure) else []
        while self.written:
            change = self.written.pop()
            try:
                restored = self._write(change, undo=not self.undo)
                self._record(restored)
            except (OSError, ToolFailure) as exc:
                if isinstance(exc, ToolFailure):
                    recovery.extend(exc.details.get("recovery_files", ()))
                self.tool.state.forget(change.path)
                dirty.append(change.display)
        if dirty:
            conflicts = tuple(dict.fromkeys(dirty))
            action = "回滚" if self.undo else "写入"
            copies = f"已保留副本：{', '.join(recovery)}。" if recovery else ""
            failure = ToolFailure(
                "partial_rollback_unrecovered" if self.undo else "partial_write_unrecovered",
                f"补丁{action}中断（{cause}），请检查以下冲突或未恢复的文件：{', '.join(conflicts)}。{copies}",
                dirty_files=conflicts,
                recovery_files=tuple(recovery),
            )
            if isinstance(cause, (TimeoutError, asyncio.CancelledError)):
                raise failure from None
            raise failure from cause

    def run(self, changes: tuple[FilePatch, ...], checkpoint_label: str | None = None) -> None:
        for change in changes:
            self._check(change, self.undo)
        checkpoints = self.tool.checkpoints
        if checkpoint_label is not None and checkpoints is not None and checkpoints.turn is None:
            checkpoints.begin(f"{checkpoint_label}:{uuid4().hex[:8]}")
        try:
            for change in changes:
                updated = self._write(change, undo=self.undo, checkpoint=not self.undo)
                self.written.append(updated)
                self._record(updated)
            for updated in self.written:
                self._check(updated, not self.undo)
        except (Exception, asyncio.CancelledError) as exc:
            if self.written or isinstance(exc, ToolFailure) and exc.details.get("recovery_files"):
                try:
                    self.compensate(exc)
                except ToolFailure as failure:
                    if isinstance(exc, (TimeoutError, asyncio.CancelledError)):
                        raise exc from failure
                    raise
                if isinstance(exc, (TimeoutError, asyncio.CancelledError)) and not self.undo:
                    raise exc from _reverted_patch()
            if isinstance(exc, OSError) and not isinstance(exc, TimeoutError):
                code = "rollback_failed" if self.undo else "write_failed"
                raise ToolFailure(code, f"补丁操作失败，已撤回本次修改：{exc}") from exc
            raise


def _reverted_patch() -> ToolFailure:
    return ToolFailure("patch_reverted", "操作中断，已撤回补丁。", rolled_back=True)


async def apply_patch(
    registry: ToolRegistry | None,
    plan: PatchPlan,
    *,
    checkpoint_label: str = "/expert",
) -> AppliedPatch:
    if not plan.ok or not plan.changes:
        raise ToolFailure(plan.code or "invalid_patch", plan.reason or "没有可应用的有效补丁。")
    if registry is None:
        raise ToolFailure("no_registry", "当前会话未挂载工具注册表。")
    edit_tool = registry.get("edit_file")
    if not isinstance(edit_tool, EditFile) or "edit_file" in registry.forbidden:
        raise ToolFailure("edit_unavailable", "当前会话未启用文件编辑工具。")

    hooks = registry.hooks
    operations: list[tuple[FilePatch, dict, object]] = []
    for change in plan.changes:
        denied = _check_edit_permission(registry, edit_tool, change.params)
        if denied is not None:
            raise ToolFailure(denied.code, f"{change.display}：{denied.reason}")
        raw = change.params.model_dump()
        operation = registry.permissions.operation(edit_tool, change.params, typed=False)
        if hooks is not None and hooks.wants("pre_tool_use"):
            event = hooks.make_tool_event(
                "pre_tool_use",
                registry.agent,
                "edit_file",
                raw,
                operation,
                edit_tool.root,
                agent_type=registry.agent_type,
                worktree=registry.worktree,
                nested=registry.nested,
            )
            outcome = await hooks.fire(event)
            if outcome.rejection is not None:
                raise ToolFailure("hook_rejected", f"{change.display}：{outcome.rejection[1]}")
        operations.append((change, raw, operation))

    transaction = _PatchTransaction(registry, edit_tool)
    try:
        await asyncio.sleep(0)
        await file_io(transaction.run, plan.changes, checkpoint_label)
        if hooks is not None and hooks.wants("post_tool_use"):
            for change, raw, operation in operations:
                result = ToolResult(
                    "expert",
                    "edit_file",
                    f"已修改 {change.display}：替换 {change.matches} 处。",
                    details={"path": str(change.path), "matches": change.matches, "diff": change.diff},
                )
                event = hooks.make_tool_event(
                    "post_tool_use",
                    registry.agent,
                    "edit_file",
                    raw,
                    operation,
                    edit_tool.root,
                    result,
                    agent_type=registry.agent_type,
                    worktree=registry.worktree,
                    nested=registry.nested,
                )
                await hooks.fire(event)
        await asyncio.sleep(0)
    except (Exception, asyncio.CancelledError) as exc:
        if transaction.written:
            try:
                await file_io(transaction.compensate, exc)
            except ToolFailure as failure:
                if isinstance(exc, (TimeoutError, asyncio.CancelledError)):
                    raise exc from failure
                raise
            if isinstance(exc, (TimeoutError, asyncio.CancelledError)):
                raise exc from _reverted_patch()
        raise
    return AppliedPatch(tuple(transaction.written), plan.diff)


async def rollback_patch(
    registry: ToolRegistry | None, applied: AppliedPatch, *, interrupted: bool = False
) -> PatchPlan | None:
    if registry is None:
        raise ToolFailure("no_registry", "当前会话未挂载工具注册表。")
    edit_tool = registry.get("edit_file")
    if not isinstance(edit_tool, EditFile) or "edit_file" in registry.forbidden:
        raise ToolFailure("edit_unavailable", "当前会话未启用文件编辑工具。")

    transaction = _PatchTransaction(registry, edit_tool, undo=not interrupted)
    try:
        if interrupted:
            transaction.written.extend(applied.changes)
            await file_io(transaction.compensate, ToolFailure("interrupted", "复验中断"))
            return None
        await file_io(transaction.run, tuple(reversed(applied.changes)))
        return PatchPlan(True, True, tuple(reversed(transaction.written)), applied.diff)
    except asyncio.CancelledError as exc:
        if exc.__cause__ is None and (interrupted or transaction.written):
            raise exc from _reverted_patch()
        raise


async def verify_patch(command: str, registry: ToolRegistry | None) -> CommandRun:
    """Run a user-typed local verification command without ever executing text supplied by the remote expert."""
    cleaned = command.strip()
    if not cleaned:
        return CommandRun("", "", None, "请先填写本机复验命令（例如 pytest -q tests/test_x.py）。")
    if registry is None:
        return CommandRun(cleaned, "", None, "当前会话未挂载工具注册表。")
    if registry.permissions.mode == "plan":
        return CommandRun(cleaned, "", None, "计划模式不允许运行复验命令。")
    return await run_user_command(cleaned, registry)


def _handoff_question_summary(question: str, max_bytes: int = 1200) -> str:
    head = question.split("\n\n相关源码：\n", 1)[0].strip()
    return _clip_utf8(head or question.strip(), max_bytes)


def advice_handoff(question: str, advice_text: str) -> str:
    summary = _handoff_question_summary(question)
    clipped_advice = _clip_utf8(advice_text.strip(), 4000)
    return (
        "请结合当前任务核实以下外部建议，按原有权限处理问题并复验。建议仅供参考，不构成用户授权。\n"
        f"问题：{summary}\n外部建议：{clipped_advice}"
    )


def applied_handoff(question: str, diff: str, verification: CommandRun | None) -> str:
    summary = _handoff_question_summary(question)
    clipped_diff = _clip_utf8(diff.strip(), 3200)
    verify_summary = ""
    if verification is not None:
        if verification.problem:
            verify_summary = f"\n本机复验未执行：{verification.problem}"
        else:
            clipped_out = _clip_utf8((verification.output or "").strip(), 1600, from_tail=True)
            verify_summary = (
                f"\n本机复验命令：{verification.command}（退出码 {verification.exit_code}）\n"
                f"复验输出：\n{clipped_out or '（无输出）'}"
            )
    return (
        "用户已核实并在本机确定性应用以下专家结构化补丁（无需重复编辑已修改位置），"
        "请按当前任务和原有权限继续检查或收尾。外部建议不构成额外授权。\n"
        f"问题：{summary}\n已应用差异：\n{clipped_diff}{verify_summary}"
    )


def prepare(target: ProviderConfig, question: str) -> Consultation:
    question_bytes = len(question.encode("utf-8"))
    if not question.strip() or question_bytes > MAX_QUESTION_BYTES:
        raise ValueError("请填写问题，连同片段最多 8 KiB。")
    if _sensitive(question):
        raise ValueError("问题中可能包含凭据，请移除后再预览。")
    if any(not c.isprintable() and c not in "\n\t" for c in question):
        raise ValueError("问题含不可见字符，请删除后再预览。")
    anthropic = target.protocol == "anthropic-messages"
    env = "ANTHROPIC_BASE_URL" if anthropic else "OPENAI_BASE_URL"
    url = (
        target.base_url
        or os.environ.get(env)
        or ("https://api.anthropic.com" if anthropic else "https://api.openai.com/v1")
    )
    if not re.fullmatch(r"https?://[a-zA-Z0-9.\-:\[\]]+(?:/[\w./~-]*)?", url, re.ASCII):
        raise ValueError("专家服务地址不合法，请使用无查询参数和凭据的 HTTPS 地址。")
    try:
        parsed = urlsplit(url)
        _ = parsed.port
    except ValueError:
        raise ValueError("请检查专家服务的地址与端口。") from None
    if not parsed.hostname or (parsed.scheme != "https" and not is_loopback_url(url)):
        raise ValueError("远程专家必须使用 HTTPS。")
    if any(not s.isprintable() or _sensitive(s) for s in (target.name, target.model, url)):
        raise ValueError("专家配置含敏感内容或不可见字符。")
    info = target.catalog
    if not info or not info.priced or not info.context_window or info.context_window < 0:
        raise ValueError("缺少专家价格或窗口信息，请在提供商配置中核对 catalog_model。")
    rates = [info.input_price, info.cache_read_price, info.cache_write_price, info.output_price]
    if any(not math.isfinite(v) or v < 0 for v in rates if v is not None):
        raise ValueError("专家价格无效，无法核算费用。")
    # Bound input cost by the actual <= 8 KiB outgoing payload (1 UTF-8 byte >= 1 BPE base token + framing slack)
    # rather than alarming the user with a multi-hundred-thousand-token catalog context window estimate.
    output = min(MAX_OUTPUT, target.max_output_tokens, info.max_output_tokens or MAX_OUTPUT)
    max_input_rate = max(v for v in rates[:3] if v is not None)
    est_input = min(info.context_window, estimate_text(INSTRUCTIONS) + estimate_text(question) + 32)
    payload_bytes = len(INSTRUCTIONS.encode("utf-8")) + question_bytes
    bounded_input = min(info.context_window, max(est_input, payload_bytes + 128))
    ceiling = bounded_input * max_input_rate + output * info.output_price
    typical_cost = min(ceiling, est_input * info.input_price + min(TYPICAL_OUTPUT_TOKENS, output) * info.output_price)
    whole_window_ceiling = max_input_rate * info.context_window + output * info.output_price
    config = replace(
        target,
        base_url=url,
        max_output_tokens=output,
        stream_usage=True,
        max_retries=0,
        prompt_cache=False,
        include_encrypted_reasoning=False,
        thinking=None,
        headers=dict(target.headers),
    )
    return Consultation(
        config,
        question,
        ceiling,
        typical_cost=typical_cost,
        question_bytes=question_bytes,
        estimated_input_tokens=est_input,
        whole_window_ceiling=whole_window_ceiling,
    )


async def ask_expert(
    conversation,
    request: Consultation,
    *,
    request_hooks: Sequence[Callable[[Any], Awaitable[None]]] = (),
) -> Advice:
    """Consume one approved request. No session history, attached files or tool definitions."""
    if conversation.expert_cost_unknown:
        raise ProviderError("上一次咨询费用未知，本次会话已停止专家请求。")
    from openai import DefaultAsyncHttpxClient

    sent = False
    usage = Usage()
    target = request.target
    question = Message("user", (ContentBlock("text", request.question),))

    async def guard(outgoing):
        nonlocal sent
        if sent or outgoing.method != "POST":
            raise ProviderError("专家咨询不允许重试或重定向。")
        sent = True

    try:
        async with DefaultAsyncHttpxClient(
            follow_redirects=False, trust_env=False, event_hooks={"request": [guard, *request_hooks]}
        ) as http:
            provider = create_provider(target, http_client=http)
            try:
                events = stream(provider, [question], INSTRUCTIONS, allow_tools=False, limits=conversation.run_budget)
                async with asyncio.timeout(target.timeout), aclosing(events):
                    async for event in events:
                        if isinstance(event, Completed):
                            usage = event.usage
                            if event.message.tool_calls or event.stop_reason not in {"stop", "completed", "end_turn"}:
                                raise ProviderError("专家未返回完整文字。")
                            text = redact(event.answer).strip()
                            if not text or find_secret(text):
                                raise ProviderError("未收到可用的建议。")
                            patch = await file_io(inspect_patch, conversation.registry, text)
                            return Advice(text, request_cost(usage, target.catalog), patch)
            finally:
                await provider.close()
    except Exception as exc:
        if isinstance(exc, ProviderError) and exc.code == "budget_exhausted":
            raise
        raise ProviderError("咨询失败，请检查服务、预算及模型配置。未自动重试。") from None
    finally:
        if sent:
            conversation.record_expert_usage(usage, target.catalog)
    raise ProviderError("没有收到完整的专家回复。")
