from __future__ import annotations

import ast
import difflib
import hashlib
import json
import os
import re
import warnings
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from .messages import Supplement, ToolCall, ToolResult
from .redaction import redact

SemanticStatus = Literal["created", "logic_changed", "ast_unchanged", "no_change", "syntax_error"]
UnmatchedKind = Literal[
    "line_number_prefix",
    "indent_mismatch",
    "blank_line_mismatch",
    "eof_newline_mismatch",
    "multiple_fuzzy_candidates",
    "anchor_mismatch",
    "not_found",
]

MAX_AST_FILES = 25
MAX_AST_FILE_BYTES = 262_144
MAX_CALL_HOPS = 4

_EXCLUDED_PARTS = frozenset(
    {
        ".git",
        ".hg",
        ".mypy_cache",
        ".nox",
        ".pytest_cache",
        ".ruff_cache",
        ".svn",
        ".tox",
        ".venv",
        "__pycache__",
        "dist-packages",
        "node_modules",
        "site-packages",
        "venv",
    }
)

_LINE_NUMBER_PREFIX_RE = re.compile(r"^[ \t]*\d+\t")
_ALT_LINE_PREFIX_RE = re.compile(r"^[ \t]*\d+[ \t]*[|:][ \t]")
_PYTEST_SUMMARY_RE = re.compile(r"^[ \t]*(?:FAILED|ERROR)[ \t]+([^\s]+::[^\s]+?)(?:[ \t]+-[ \t]+(.*))?$")
_PYTEST_INLINE_FAIL_RE = re.compile(r"^[ \t]*([^\s]+\.py::[^\s]+)[ \t]+(?:FAILED|ERROR)(?:[ \t]+\[.*\])?[ \t]*$")
_PYTEST_HEADER_RE = re.compile(r"^_{3,}[ \t]+(.+?)[ \t]+_{3,}[ \t]*$")
_PYTEST_SHORT_FRAME_RE = re.compile(r"^[ \t]*([^:\r\n]+\.py):(\d+):[ \t]+in[ \t]+([^\r\n]+?)[ \t]*$")
_PYTEST_FINAL_LINE_RE = re.compile(
    r"^[ \t]*([^:\r\n]+\.py):(\d+):[ \t]+([A-Za-z_][A-Za-z0-9_.]*(?:Error|Exception|Failure|Exit|Interrupt)"
    r"|AssertionError|KeyError|ValueError|TypeError|IndexError|AttributeError|RuntimeError|ZeroDivisionError"
    r"|StopIteration|SyntaxError|IndentationError|NameError|ImportError|ModuleNotFoundError|FileNotFoundError"
    r"|PermissionError|OSError)\b(?::[ \t]*(.*))?$"
)
_STD_FRAME_RE = re.compile(r'^[ \t]*File[ \t]+"([^"]+\.py)",[ \t]+line[ \t]+(\d+)(?:,[ \t]+in[ \t]+([^\r\n]+))?')
_EXCEPTION_LINE_RE = re.compile(
    r"^(?:E[ \t]+)?((?:[A-Za-z_][A-Za-z0-9_]*\.)*(?:[A-Za-z_][A-Za-z0-9_]*(?:Error|Exception|Failure|Exit|Interrupt)"
    r"|AssertionError|KeyError|ValueError|TypeError|IndexError|AttributeError|RuntimeError|ZeroDivisionError"
    r"|StopIteration|SyntaxError|IndentationError|NameError|ImportError|ModuleNotFoundError|FileNotFoundError"
    r"|PermissionError|OSError))(?::[ \t]*(.*))?$"
)
_NON_TEST_HEADERS = frozenset(
    {
        "captured log",
        "captured stderr",
        "captured stdout",
        "failures",
        "errors",
        "short test summary info",
        "warnings summary",
    }
)
_SKIPPED_ERROR_CODES = frozenset(
    {
        "approval_required",
        "cancelled",
        "hook_rejected",
        "invalid_arguments",
        "invalid_json",
        "not_executed",
        "output_truncated",
        "permission_denied",
        "plan_blocked",
        "steered",
        "subagent_forbidden",
        "unknown_tool",
    }
)
_VERIFY_CMD_HINT_RE = re.compile(r"\b(?:pytest|py\.test|unittest|tox|nox|ruff|mypy|flake8)\b", re.IGNORECASE)
_AUTH_HEADER_RE = re.compile(
    r"(?i)(\b(?:authorization|proxy-authorization)[ \t]*:[ \t]*(?:bearer|basic|token)[ \t]+)[^\s\"']+"
)


def _scrub_output(text: str) -> str:
    return _AUTH_HEADER_RE.sub(r"\1[REDACTED]", redact(text))


@dataclass(frozen=True)
class ModificationAnalysis:
    display: str
    before_sha256: str | None
    after_sha256: str
    before_ast_sha256: str | None
    ast_sha256: str | None
    semantic_status: SemanticStatus
    changed_symbols: tuple[str, ...]
    line_range: tuple[int, int]

    def as_details(self) -> dict[str, Any]:
        return {
            "before_sha256": self.before_sha256,
            "after_sha256": self.after_sha256,
            "before_ast_sha256": self.before_ast_sha256,
            "ast_sha256": self.ast_sha256,
            "semantic_status": self.semantic_status,
            "changed_symbols": list(self.changed_symbols),
            "line_range": [self.line_range[0], self.line_range[1]],
        }


@dataclass(frozen=True)
class UnmatchedEditDiagnosis:
    kind: UnmatchedKind
    message: str
    line_range: tuple[int, int] | None = None
    suggested_offset: int | None = None
    suggested_limit: int | None = None

    def as_details(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"kind": self.kind, "message": self.message}
        if self.line_range is not None:
            payload["line_range"] = [self.line_range[0], self.line_range[1]]
        if self.suggested_offset is not None:
            payload["suggested_offset"] = self.suggested_offset
        if self.suggested_limit is not None:
            payload["suggested_limit"] = self.suggested_limit
        return payload


@dataclass(frozen=True)
class ProjectFrame:
    path: str
    line: int
    function: str
    code: str = ""


@dataclass(frozen=True)
class RecentModification:
    path: str
    changed_symbols: tuple[str, ...] = ()
    line_range: tuple[int, int] | None = None


@dataclass(frozen=True)
class FailureEvidence:
    test_ids: tuple[str, ...]
    exception_types: tuple[str, ...]
    project_frames: tuple[ProjectFrame, ...]
    assertion_diffs: tuple[str, ...]
    continuations: tuple[str, ...]
    call_paths: tuple[str, ...]
    signature: str

    @property
    def has_evidence(self) -> bool:
        return bool(self.test_ids or self.exception_types or self.project_frames or self.assertion_diffs)


@dataclass(frozen=True)
class _ProgressOutcome:
    reminder: Supplement | None = None
    stop_notice: str | None = None


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _strip_docstrings(node: ast.AST) -> None:
    for current in ast.walk(node):
        if isinstance(current, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and current.body:
            first = current.body[0]
            if (
                isinstance(first, ast.Expr)
                and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)
            ):
                rest = current.body[1:]
                if not rest and not isinstance(current, ast.Module):
                    current.body = [ast.Pass()]
                else:
                    current.body = rest


def _parse_python(text: str, filename: str = "<source>") -> ast.Module | None:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SyntaxWarning)
            return ast.parse(text, filename=filename)
    except (SyntaxError, ValueError):
        return None


def _python_ast_digest(text: str, filename: str = "<source>") -> tuple[str | None, bool]:
    tree = _parse_python(text, filename)
    if tree is None:
        return None, False
    _strip_docstrings(tree)
    dumped = ast.dump(tree, annotate_fields=True, include_attributes=False)
    return _sha256_text(dumped), True


def _symbol_node_digest(node: ast.AST) -> str:
    source_dump = ast.dump(node, annotate_fields=True, include_attributes=False)
    return _sha256_text(source_dump)


def _extract_symbol_map(tree: ast.Module) -> tuple[dict[str, str], list[tuple[str, int, int]]]:
    spans: list[tuple[str, int, int]] = []
    digests: dict[str, str] = {}

    def walk_body(stmts: Sequence[ast.stmt], prefix: str = "") -> None:
        for stmt in stmts:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                qname = f"{prefix}.{stmt.name}" if prefix else stmt.name
                end_ln = getattr(stmt, "end_lineno", None) or stmt.lineno
                spans.append((qname, stmt.lineno, end_ln))
                digests[qname] = _symbol_node_digest(stmt)
            elif isinstance(stmt, ast.ClassDef):
                qname = f"{prefix}.{stmt.name}" if prefix else stmt.name
                end_ln = getattr(stmt, "end_lineno", None) or stmt.lineno
                spans.append((qname, stmt.lineno, end_ln))
                digests[qname] = _symbol_node_digest(stmt)
                walk_body(stmt.body, qname)

    walk_body(tree.body)
    return digests, spans


def _changed_python_symbols(
    before: str | None,
    after: str,
    first_line: int,
    last_line: int,
) -> tuple[str, ...]:
    after_tree = _parse_python(after)
    if after_tree is None:
        return ()
    _strip_docstrings(after_tree)
    after_digests, after_spans = _extract_symbol_map(after_tree)
    changed: list[str] = []
    if before is not None:
        before_tree = _parse_python(before)
        if before_tree is not None:
            _strip_docstrings(before_tree)
            before_digests, _ = _extract_symbol_map(before_tree)
            for name, digest in after_digests.items():
                if before_digests.get(name) != digest:
                    if "." in name or not any(
                        other.startswith(f"{name}.") and before_digests.get(other) != after_digests[other]
                        for other in after_digests
                    ):
                        changed.append(name)
            for name in before_digests:
                if name not in after_digests and name not in changed:
                    changed.append(name)
    if not changed:
        for name, start_ln, end_ln in after_spans:
            if start_ln <= last_line and end_ln >= first_line:
                changed.append(name)
    leaf_preferred = [
        name for name in changed if not any(other != name and other.startswith(f"{name}.") for other in changed)
    ]
    return tuple(dict.fromkeys(leaf_preferred or changed))[:8]


def analyze_modification(
    path: Path,
    before: str | None,
    after: str,
    display: str,
    first_line: int,
    last_line: int,
) -> ModificationAnalysis:
    norm_before = before.replace("\r\n", "\n") if before is not None else None
    norm_after = after.replace("\r\n", "\n")
    before_sha = _sha256_text(norm_before) if norm_before is not None else None
    after_sha = _sha256_text(norm_after)
    line_span = (max(1, first_line), max(1, first_line, last_line))

    if path.suffix.lower() == ".py":
        before_ast, _ = _python_ast_digest(norm_before, display) if norm_before is not None else (None, True)
        after_ast, after_ok = _python_ast_digest(norm_after, display)
        symbols = _changed_python_symbols(norm_before, norm_after, line_span[0], line_span[1]) if after_ok else ()
        if not after_ok:
            status: SemanticStatus = "syntax_error"
        elif norm_before is None:
            status = "created"
        elif norm_before == norm_after:
            status = "no_change"
        elif before_ast is not None and before_ast == after_ast:
            status = "ast_unchanged"
        else:
            status = "logic_changed"
        return ModificationAnalysis(
            display=display,
            before_sha256=before_sha,
            after_sha256=after_sha,
            before_ast_sha256=before_ast,
            ast_sha256=after_ast,
            semantic_status=status,
            changed_symbols=symbols,
            line_range=line_span,
        )

    if norm_before is None:
        status = "created"
    elif norm_before == norm_after:
        status = "no_change"
    else:
        before_tokens = [ln.strip() for ln in norm_before.splitlines() if ln.strip()]
        after_tokens = [ln.strip() for ln in norm_after.splitlines() if ln.strip()]
        status = "ast_unchanged" if before_tokens == after_tokens else "logic_changed"
    return ModificationAnalysis(
        display=display,
        before_sha256=before_sha,
        after_sha256=after_sha,
        before_ast_sha256=None,
        ast_sha256=None,
        semantic_status=status,
        changed_symbols=(),
        line_range=line_span,
    )


def _describe_indent(prefix: str) -> str:
    if not prefix:
        return "0 个空格"
    spaces = prefix.count(" ")
    tabs = prefix.count("\t")
    if spaces and tabs:
        return f"{tabs} 个 Tab + {spaces} 个空格"
    if tabs:
        return f"{tabs} 个 Tab"
    return f"{spaces} 个空格"


def _leading_ws(line: str) -> str:
    stripped = line.lstrip(" \t")
    return line[: len(line) - len(stripped)]


def _read_hint(start_line: int, end_line: int, total_lines: int) -> tuple[int, int]:
    offset = max(1, start_line - 3)
    span = max(1, end_line - start_line + 1)
    limit = min(80, max(12, span + 8), max(1, total_lines - offset + 1))
    return offset, limit


def diagnose_unmatched_edit(work_text: str, old_text: str) -> UnmatchedEditDiagnosis:
    work = work_text.replace("\r\n", "\n")
    old = old_text.replace("\r\n", "\n")
    work_lines = work.splitlines()
    total_lines = len(work_lines)
    if total_lines == 0:
        return UnmatchedEditDiagnosis(
            kind="not_found",
            message="目标文件当前为空（0 行），无法匹配 old_text。",
        )

    old_ends_nl = old.endswith("\n")
    old_lines = (old[:-1] if old_ends_nl else old).split("\n")
    non_empty_old = [ln for ln in old_lines if ln.strip()]

    tab_prefixed = sum(1 for ln in non_empty_old if _LINE_NUMBER_PREFIX_RE.match(ln))
    alt_prefixed = sum(1 for ln in non_empty_old if _ALT_LINE_PREFIX_RE.match(ln))
    file_has_tab_prefix = any(_LINE_NUMBER_PREFIX_RE.match(ln) for ln in work_lines[:50])
    if (
        non_empty_old
        and not file_has_tab_prefix
        and (
            tab_prefixed >= max(1, (len(non_empty_old) + 1) // 2)
            or (len(non_empty_old) >= 2 and alt_prefixed >= (len(non_empty_old) + 1) // 2)
        )
    ):
        cleaned = [
            _LINE_NUMBER_PREFIX_RE.sub("", _ALT_LINE_PREFIX_RE.sub("", ln, count=1), count=1) for ln in old_lines
        ]
        cleaned_stripped = [ln.strip() for ln in cleaned]
        span_len = len(cleaned_stripped)
        hit_line = None
        if span_len <= total_lines:
            work_stripped = [ln.strip() for ln in work_lines]
            for idx in range(total_lines - span_len + 1):
                if work_stripped[idx : idx + span_len] == cleaned_stripped:
                    hit_line = (idx + 1, idx + span_len)
                    break
        if hit_line is not None:
            offset, limit = _read_hint(hit_line[0], hit_line[1], total_lines)
            return UnmatchedEditDiagnosis(
                kind="line_number_prefix",
                message=(
                    f"检测到 old_text 包含 read_file 输出的行号前缀（对应文件第 {hit_line[0]}–{hit_line[1]} 行）；"
                    "请去掉每行开头的行号与分隔符，只保留文件原文。"
                ),
                line_range=hit_line,
                suggested_offset=offset,
                suggested_limit=limit,
            )
        return UnmatchedEditDiagnosis(
            kind="line_number_prefix",
            message="检测到 old_text 包含行号前缀（如“行号+Tab”）；请去掉每行开头的行号与 Tab，只传入文件原文。",
        )

    m = len(old_lines)
    work_stripped = [ln.strip() for ln in work_lines]
    old_stripped = [ln.strip() for ln in old_lines]

    if m <= total_lines and any(old_stripped):
        exact_stripped_hits = [
            idx for idx in range(total_lines - m + 1) if work_stripped[idx : idx + m] == old_stripped
        ]
        if len(exact_stripped_hits) == 1:
            idx = exact_stripped_hits[0]
            start_ln, end_ln = idx + 1, idx + m
            offset, limit = _read_hint(start_ln, end_ln, total_lines)
            if (
                old_ends_nl
                and end_ln == total_lines
                and not work.endswith("\n")
                and all(work_lines[idx + k].rstrip(" \t") == old_lines[k].rstrip(" \t") for k in range(m))
            ):
                return UnmatchedEditDiagnosis(
                    kind="eof_newline_mismatch",
                    message=(
                        f"第 {start_ln}–{end_ln} 行正文匹配，但文件末尾没有换行符；"
                        f"请去掉 old_text 末尾多余的换行符，或用 read_file(offset={offset}, limit={limit}) 核对。"
                    ),
                    line_range=(start_ln, end_ln),
                    suggested_offset=offset,
                    suggested_limit=limit,
                )
            for k in range(m):
                w_line = work_lines[idx + k]
                o_line = old_lines[k]
                if not w_line.strip() and not o_line.strip():
                    continue
                w_ws = _leading_ws(w_line)
                o_ws = _leading_ws(o_line)
                if w_ws != o_ws:
                    bad_ln = start_ln + k
                    return UnmatchedEditDiagnosis(
                        kind="indent_mismatch",
                        message=(
                            f"第 {start_ln}–{end_ln} 行去空白后正文匹配，但缩进不一致"
                            f"（第 {bad_ln} 行文件前导缩进为 {_describe_indent(w_ws)}，"
                            f"old_text 为 {_describe_indent(o_ws)}）；"
                            f"请调用 read_file(offset={offset}, limit={limit}) 核对精确缩进后重试。"
                        ),
                        line_range=(start_ln, end_ln),
                        suggested_offset=offset,
                        suggested_limit=limit,
                    )
            return UnmatchedEditDiagnosis(
                kind="indent_mismatch",
                message=(
                    f"第 {start_ln}–{end_ln} 行正文匹配，但行内或行尾空白不一致；"
                    f"请调用 read_file(offset={offset}, limit={limit}) 读取最新原文。"
                ),
                line_range=(start_ln, end_ln),
                suggested_offset=offset,
                suggested_limit=limit,
            )
        if len(exact_stripped_hits) > 1:
            preview_locs = "、".join(f"第 {i + 1} 行" for i in exact_stripped_hits[:3])
            first_hit = exact_stripped_hits[0] + 1
            offset, limit = _read_hint(first_hit, first_hit + m - 1, total_lines)
            return UnmatchedEditDiagnosis(
                kind="multiple_fuzzy_candidates",
                message=(
                    f"去空白后在文件中出现 {len(exact_stripped_hits)} 处（如 {preview_locs}），且缩进不唯一；"
                    f"请先调用 read_file(offset={offset}, limit={limit}) 核对精确缩进并补充邻近上下文。"
                ),
                line_range=(first_hit, first_hit + m - 1),
                suggested_offset=offset,
                suggested_limit=limit,
            )

    old_compact = [ln.strip() for ln in old_lines if ln.strip()]
    if len(old_compact) >= 2:
        work_compact: list[tuple[int, str]] = [(idx + 1, ln.strip()) for idx, ln in enumerate(work_lines) if ln.strip()]
        k_len = len(old_compact)
        if k_len <= len(work_compact):
            for pos in range(len(work_compact) - k_len + 1):
                if [item[1] for item in work_compact[pos : pos + k_len]] == old_compact:
                    start_ln = work_compact[pos][0]
                    end_ln = work_compact[pos + k_len - 1][0]
                    offset, limit = _read_hint(start_ln, end_ln, total_lines)
                    return UnmatchedEditDiagnosis(
                        kind="blank_line_mismatch",
                        message=(
                            f"第 {start_ln}–{end_ln} 行非空代码顺序匹配，但中间空行数量或缩进不一致；"
                            f"请调用 read_file(offset={offset}, limit={limit}) 读取精确行后再编辑。"
                        ),
                        line_range=(start_ln, end_ln),
                        suggested_offset=offset,
                        suggested_limit=limit,
                    )

    if old_compact:
        index_by_line: dict[str, list[int]] = {}
        for idx, stripped in enumerate(work_stripped):
            if stripped:
                index_by_line.setdefault(stripped, []).append(idx)

        candidate_starts: set[int] = set()
        for rel_idx, stripped in enumerate(old_stripped):
            if not stripped:
                continue
            for hit in index_by_line.get(stripped, ())[:12]:
                candidate_starts.add(max(0, min(total_lines - 1, hit - rel_idx)))

        if not candidate_starts:
            anchor = max(old_compact, key=len)
            token = anchor[: min(len(anchor), 24)]
            for idx, stripped in enumerate(work_stripped):
                if stripped and (token in stripped or stripped in anchor):
                    candidate_starts.add(max(0, idx - old_stripped.index(anchor)))
                    if len(candidate_starts) >= 25:
                        break

        if not candidate_starts and total_lines <= 400:
            anchor = max(old_compact, key=len)
            scored = sorted(
                (
                    (difflib.SequenceMatcher(None, anchor, stripped).quick_ratio(), idx)
                    for idx, stripped in enumerate(work_stripped)
                    if stripped
                ),
                reverse=True,
            )
            for ratio, idx in scored[:12]:
                if ratio >= 0.5:
                    candidate_starts.add(max(0, idx - old_stripped.index(anchor)))

        win = min(total_lines, max(1, m))
        target_joined = "\n".join(old_stripped)
        best_ratio = 0.0
        best_start = -1
        for start_idx in sorted(candidate_starts):
            end_idx = min(total_lines, start_idx + win)
            start_idx = max(0, end_idx - win)
            cand_joined = "\n".join(work_stripped[start_idx:end_idx])
            ratio = difflib.SequenceMatcher(None, target_joined, cand_joined).ratio()
            if ratio > best_ratio:
                best_ratio = ratio
                best_start = start_idx

        if best_start >= 0 and best_ratio >= 0.55:
            start_ln = best_start + 1
            end_ln = min(total_lines, best_start + win)
            diff_ln = start_ln
            for offset_idx in range(min(m, end_ln - start_ln + 1)):
                if work_stripped[best_start + offset_idx] != old_stripped[offset_idx]:
                    diff_ln = start_ln + offset_idx
                    break
            offset, limit = _read_hint(start_ln, end_ln, total_lines)
            return UnmatchedEditDiagnosis(
                kind="anchor_mismatch",
                message=(
                    f"最接近片段位于第 {start_ln}–{end_ln} 行（第 {diff_ln} 行与当前文件原文不一致）；"
                    f"请调用 read_file(offset={offset}, limit={limit}) 查看最新原文后再编辑。"
                ),
                line_range=(start_ln, end_ln),
                suggested_offset=offset,
                suggested_limit=limit,
            )

    return UnmatchedEditDiagnosis(
        kind="not_found",
        message=f"文件中未找到相似片段（共 {total_lines} 行）；请先用 grep 搜索目标符号或用 read_file 分页确认当前内容。",
    )


def _resolve_in_project(raw_path: str, root: Path) -> str | None:
    cleaned = raw_path.strip().strip("\"'")
    if not cleaned or cleaned.startswith("<"):
        return None
    root_resolved = root.resolve()
    candidate = Path(cleaned)
    try:
        resolved = candidate.resolve() if candidate.is_absolute() else (root_resolved / candidate).resolve()
    except OSError:
        return None
    if not resolved.is_relative_to(root_resolved):
        return None
    rel = resolved.relative_to(root_resolved)
    for part in rel.parts:
        low = part.lower()
        if low in _EXCLUDED_PARTS or low.startswith(".test-artifacts") or low.startswith("_pytest"):
            return None
    return rel.as_posix()


@dataclass(frozen=True)
class _FunctionNode:
    node_id: str
    rel_path: str
    qualified_name: str
    short_name: str
    start_line: int
    end_line: int
    calls: tuple[str, ...]


def _collect_calls_in_func(func_node: ast.FunctionDef | ast.AsyncFunctionDef) -> tuple[str, ...]:
    called: list[str] = []

    class _Visitor(ast.NodeVisitor):
        def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
            if node is func_node:
                for stmt in node.body:
                    self.visit(stmt)

        def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
            if node is func_node:
                for stmt in node.body:
                    self.visit(stmt)

        def visit_ClassDef(self, _node: ast.ClassDef) -> None:
            return

        def visit_Call(self, node: ast.Call) -> None:
            if isinstance(node.func, ast.Name):
                called.append(node.func.id)
            elif isinstance(node.func, ast.Attribute):
                called.append(node.func.attr)
            self.generic_visit(node)

    _Visitor().visit(func_node)
    return tuple(dict.fromkeys(called))


def _index_python_file(root: Path, rel_path: str) -> tuple[list[_FunctionNode], list[str]]:
    full = root / rel_path
    try:
        if not full.is_file() or full.stat().st_size > MAX_AST_FILE_BYTES:
            return [], []
        source = full.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return [], []
    tree = _parse_python(source, rel_path)
    if tree is None:
        return [], []

    functions: list[_FunctionNode] = []
    neighbor_rels: list[str] = []
    parent_parts = list(Path(rel_path).parts[:-1])

    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.level > 0:
                up = node.level - 1
                if up <= len(parent_parts):
                    base = parent_parts[: len(parent_parts) - up]
                    mod_parts = node.module.split(".") if node.module else []
                    candidates = [
                        [*base, *mod_parts],
                        *([[*base, *mod_parts, alias.name]] for alias in node.names if alias.name != "*"),
                    ]
                    for parts in candidates:
                        if not parts:
                            continue
                        for cand in (
                            "/".join(parts) + ".py",
                            "/".join([*parts, "__init__.py"]),
                        ):
                            resolved_rel = _resolve_in_project(cand, root)
                            if resolved_rel and (root / resolved_rel).is_file():
                                neighbor_rels.append(resolved_rel)
            elif node.module:
                mod_rel = node.module.replace(".", "/")
                for prefix in ("", "src/"):
                    for suffix in (".py", "/__init__.py"):
                        resolved_rel = _resolve_in_project(f"{prefix}{mod_rel}{suffix}", root)
                        if resolved_rel and (root / resolved_rel).is_file():
                            neighbor_rels.append(resolved_rel)
                    for alias in node.names:
                        if alias.name == "*":
                            continue
                        resolved_sub = _resolve_in_project(f"{prefix}{mod_rel}/{alias.name}.py", root)
                        if resolved_sub and (root / resolved_sub).is_file():
                            neighbor_rels.append(resolved_sub)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                mod_rel = alias.name.replace(".", "/")
                for prefix in ("", "src/"):
                    for suffix in (".py", "/__init__.py"):
                        resolved_rel = _resolve_in_project(f"{prefix}{mod_rel}{suffix}", root)
                        if resolved_rel and (root / resolved_rel).is_file():
                            neighbor_rels.append(resolved_rel)

    def walk_defs(stmts: Sequence[ast.stmt], cls_prefix: str = "") -> None:
        for stmt in stmts:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                qname = f"{cls_prefix}.{stmt.name}" if cls_prefix else stmt.name
                end_ln = getattr(stmt, "end_lineno", None) or stmt.lineno
                node_id = f"{rel_path}::{qname}"
                functions.append(
                    _FunctionNode(
                        node_id=node_id,
                        rel_path=rel_path,
                        qualified_name=qname,
                        short_name=stmt.name,
                        start_line=stmt.lineno,
                        end_line=end_ln,
                        calls=_collect_calls_in_func(stmt),
                    )
                )
            elif isinstance(stmt, ast.ClassDef):
                qname = f"{cls_prefix}.{stmt.name}" if cls_prefix else stmt.name
                walk_defs(stmt.body, qname)

    walk_defs(tree.body)
    return functions, list(dict.fromkeys(neighbor_rels))


def _summarize_call_paths(
    root: Path,
    frames: Sequence[ProjectFrame],
    recent_edits: Sequence[RecentModification],
) -> tuple[str, ...]:
    py_frames = [f for f in frames if f.path.endswith(".py")]
    norm_edits: list[RecentModification] = []
    for edit in recent_edits:
        rel = _resolve_in_project(edit.path, root) or edit.path.replace("\\", "/")
        if rel.endswith(".py"):
            norm_edits.append(RecentModification(rel, edit.changed_symbols, edit.line_range))
    if not py_frames or not norm_edits:
        return ()

    seed_files = list(dict.fromkeys([*(f.path for f in py_frames), *(e.path for e in norm_edits)]))
    queue: deque[str] = deque(seed_files)
    visited_files: list[str] = []
    seen_files = set()
    all_nodes: dict[str, _FunctionNode] = {}
    file_imports: dict[str, set[str]] = {}

    while queue and len(visited_files) < MAX_AST_FILES:
        rel = queue.popleft()
        if rel in seen_files:
            continue
        seen_files.add(rel)
        visited_files.append(rel)
        funcs, neighbors = _index_python_file(root, rel)
        file_imports[rel] = set(neighbors) | {rel}
        for fn in funcs:
            all_nodes[fn.node_id] = fn
        for nb in neighbors:
            if nb not in seen_files and len(seen_files) + len(queue) < MAX_AST_FILES * 2:
                queue.append(nb)

    if not all_nodes:
        return ()

    by_short_name: dict[str, list[_FunctionNode]] = {}
    for fn in all_nodes.values():
        by_short_name.setdefault(fn.short_name, []).append(fn)

    target_ids: set[str] = set()
    for edit in norm_edits:
        matched_in_file = False
        for fn in all_nodes.values():
            if fn.rel_path != edit.path:
                continue
            if edit.changed_symbols and (
                fn.qualified_name in edit.changed_symbols or fn.short_name in edit.changed_symbols
            ):
                target_ids.add(fn.node_id)
                matched_in_file = True
            elif (
                edit.line_range is not None
                and fn.start_line <= edit.line_range[1]
                and fn.end_line >= edit.line_range[0]
            ):
                target_ids.add(fn.node_id)
                matched_in_file = True
        if not matched_in_file:
            for fn in all_nodes.values():
                if fn.rel_path == edit.path:
                    target_ids.add(fn.node_id)

    start_ids: list[str] = []
    direct_hits: list[str] = []
    for frame in py_frames:
        matched_node: _FunctionNode | None = None
        for fn in all_nodes.values():
            if fn.rel_path == frame.path and fn.start_line <= frame.line <= fn.end_line:
                if matched_node is None or (fn.end_line - fn.start_line) < (
                    matched_node.end_line - matched_node.start_line
                ):
                    matched_node = fn
        if matched_node is None and frame.function:
            for fn in all_nodes.values():
                if fn.rel_path == frame.path and (
                    fn.short_name == frame.function or fn.qualified_name.endswith(f".{frame.function}")
                ):
                    matched_node = fn
                    break
        if matched_node is not None:
            if matched_node.node_id in target_ids:
                direct_hits.append(f"{matched_node.node_id}（第 {frame.line} 行直接位于最近修改范围内）")
            if matched_node.node_id not in start_ids:
                start_ids.append(matched_node.node_id)
        else:
            for edit in norm_edits:
                if edit.path == frame.path and (
                    edit.line_range is None or (edit.line_range[0] - 5 <= frame.line <= edit.line_range[1] + 5)
                ):
                    direct_hits.append(f"{frame.path}:{frame.line}（直接位于最近修改文件）")

    if direct_hits:
        return tuple(dict.fromkeys(direct_hits))[:4]
    if not start_ids or not target_ids:
        edited_labels = "、".join(
            f"{e.path}::{','.join(e.changed_symbols)}" if e.changed_symbols else e.path for e in norm_edits[:3]
        )
        return (
            f"未发现失败栈帧与最近修改（{edited_labels}）之间的静态调用路径（<=4 跳），修改可能未触达失败执行路径。",
        )

    found_paths: list[str] = []
    for start_id in start_ids[:4]:
        bfs: deque[tuple[str, tuple[str, ...]]] = deque([(start_id, (start_id,))])
        visited = {start_id}
        while bfs:
            curr_id, trail = bfs.popleft()
            if len(trail) - 1 >= MAX_CALL_HOPS:
                continue
            curr_fn = all_nodes[curr_id]
            preferred_files = file_imports.get(curr_fn.rel_path, {curr_fn.rel_path})
            for callee_name in curr_fn.calls:
                candidates = by_short_name.get(callee_name, ())
                scoped = [c for c in candidates if c.rel_path in preferred_files]
                next_nodes = scoped if scoped else (candidates if len(candidates) <= 3 else [])
                for nxt in next_nodes:
                    if nxt.node_id in visited:
                        continue
                    next_trail = (*trail, nxt.node_id)
                    if nxt.node_id in target_ids:
                        found_paths.append(" -> ".join(next_trail))
                        break
                    visited.add(nxt.node_id)
                    bfs.append((nxt.node_id, next_trail))
                if len(found_paths) >= 3:
                    break
            if len(found_paths) >= 3:
                break

    if found_paths:
        return tuple(dict.fromkeys(found_paths))[:3]

    edited_labels = "、".join(
        f"{e.path}::{','.join(e.changed_symbols)}" if e.changed_symbols else e.path for e in norm_edits[:3]
    )
    return (f"未发现失败栈帧与最近修改（{edited_labels}）之间的静态调用路径（<=4 跳），修改可能未触达失败执行路径。",)


def extract_failure_evidence(
    output: str,
    *,
    root: Path | None = None,
    recent_edits: Sequence[RecentModification] = (),
    persisted_path: Path | str | None = None,
) -> FailureEvidence:
    safe_root = root.resolve() if root is not None else None
    lines = _scrub_output(output).replace("\r\n", "\n").split("\n")

    test_ids: list[str] = []
    header_names: list[str] = []
    exception_types: list[str] = []
    frames: list[ProjectFrame] = []
    assertions: list[str] = []
    pending_header = ""

    idx = 0
    total = len(lines)
    while idx < total:
        line = lines[idx]
        stripped = line.strip()

        summary_m = _PYTEST_SUMMARY_RE.match(line)
        if summary_m:
            tid = summary_m.group(1).strip()
            if tid not in test_ids:
                test_ids.append(tid)
            tail = (summary_m.group(2) or "").strip()
            if tail:
                exc_m = _EXCEPTION_LINE_RE.match(tail)
                if exc_m and exc_m.group(1) not in exception_types:
                    exception_types.append(exc_m.group(1))
                if len(assertions) < 12 and tail not in assertions:
                    assertions.append(tail[:240])
            idx += 1
            continue

        inline_m = _PYTEST_INLINE_FAIL_RE.match(line)
        if inline_m:
            tid = inline_m.group(1).strip()
            if tid not in test_ids:
                test_ids.append(tid)
            idx += 1
            continue

        header_m = _PYTEST_HEADER_RE.match(stripped)
        if header_m:
            title = header_m.group(1).strip()
            if title.lower() not in _NON_TEST_HEADERS and not title.lower().startswith("captured "):
                pending_header = title
                if "::" in title and title not in test_ids:
                    test_ids.append(title)
                elif title not in header_names:
                    header_names.append(title)
            idx += 1
            continue

        std_m = _STD_FRAME_RE.match(line)
        if std_m:
            raw_file, raw_line, raw_fn = std_m.group(1), std_m.group(2), (std_m.group(3) or "").strip()
            code_line = ""
            if idx + 1 < total and lines[idx + 1].startswith("    ") and not _STD_FRAME_RE.match(lines[idx + 1]):
                code_line = lines[idx + 1].strip()[:200]
            rel_file = (
                _resolve_in_project(raw_file, safe_root) if safe_root is not None else raw_file.replace("\\", "/")
            )
            if rel_file is not None:
                lineno = int(raw_line)
                frame = ProjectFrame(rel_file, lineno, raw_fn, code_line)
                if frame not in frames:
                    frames.append(frame)
                if pending_header and "::" not in pending_header and rel_file.endswith(".py") and "test" in rel_file:
                    combined = f"{rel_file}::{pending_header.replace('.', '::')}"
                    if combined not in test_ids:
                        test_ids.append(combined)
                    pending_header = ""
            idx += 1
            continue

        short_m = _PYTEST_SHORT_FRAME_RE.match(line)
        if short_m:
            raw_file, raw_line, raw_fn = short_m.group(1), short_m.group(2), short_m.group(3).strip()
            code_line = ""
            if idx + 1 < total and lines[idx + 1].startswith("    ") and not lines[idx + 1].lstrip().startswith("E "):
                code_line = lines[idx + 1].strip()[:200]
            rel_file = (
                _resolve_in_project(raw_file, safe_root) if safe_root is not None else raw_file.replace("\\", "/")
            )
            if rel_file is not None:
                lineno = int(raw_line)
                frame = ProjectFrame(rel_file, lineno, raw_fn, code_line)
                if frame not in frames:
                    frames.append(frame)
                if pending_header and "::" not in pending_header and rel_file.endswith(".py") and "test" in rel_file:
                    combined = f"{rel_file}::{pending_header.replace('.', '::')}"
                    if combined not in test_ids:
                        test_ids.append(combined)
                    pending_header = ""
            idx += 1
            continue

        final_m = _PYTEST_FINAL_LINE_RE.match(line)
        if final_m:
            raw_file, raw_line, exc_name, msg = (
                final_m.group(1),
                final_m.group(2),
                final_m.group(3),
                (final_m.group(4) or "").strip(),
            )
            if exc_name not in exception_types:
                exception_types.append(exc_name)
            if msg and len(assertions) < 12:
                entry = f"{exc_name}: {msg}"[:240]
                if entry not in assertions:
                    assertions.append(entry)
            rel_file = (
                _resolve_in_project(raw_file, safe_root) if safe_root is not None else raw_file.replace("\\", "/")
            )
            if rel_file is not None:
                lineno = int(raw_line)
                if not any(f.path == rel_file and f.line == lineno for f in frames):
                    frames.append(ProjectFrame(rel_file, lineno, ""))
            idx += 1
            continue

        if line.startswith("E   ") or line == "E":
            body = line[4:].rstrip() if len(line) >= 4 else ""
            if body:
                exc_m = _EXCEPTION_LINE_RE.match(body)
                if exc_m and exc_m.group(1) not in exception_types:
                    exception_types.append(exc_m.group(1))
                if len(assertions) < 12 and body[:240] not in assertions:
                    assertions.append(body[:240])
            idx += 1
            continue

        exc_m = _EXCEPTION_LINE_RE.match(stripped)
        if exc_m:
            exc_name = exc_m.group(1)
            if exc_name not in exception_types:
                exception_types.append(exc_name)
            detail = (exc_m.group(2) or "").strip()
            if detail and len(assertions) < 12:
                formatted = f"{exc_name}: {detail}"[:240]
                if formatted not in assertions:
                    assertions.append(formatted)

        idx += 1

    if not test_ids and header_names:
        for title in header_names:
            if title.startswith("test_") or ".test_" in title:
                test_ids.append(title)

    non_test_frames = [f for f in frames if not (f.path.startswith("tests/") or Path(f.path).name.startswith("test_"))]
    ordered_for_read = [*non_test_frames, *(f for f in frames if f not in non_test_frames)]
    continuations: list[str] = []
    seen_reads: set[tuple[str, int]] = set()
    for frame in ordered_for_read[:4]:
        offset = max(1, frame.line - 15)
        bucket = (frame.path, offset // 10)
        if bucket in seen_reads:
            continue
        seen_reads.add(bucket)
        continuations.append(f"read_file(path={frame.path!r}, offset={offset}, limit=40)")
    if persisted_path is not None:
        continuations.append(f"read_file(path={str(persisted_path)!r}, offset=1, limit=200)")

    call_paths = _summarize_call_paths(safe_root, frames, recent_edits) if safe_root is not None else ()

    sig_basis = {
        "tests": sorted(test_ids[:12]),
        "exceptions": exception_types[:4],
        "frames": [f"{f.path}:{f.function}" for f in frames[:6]],
        "assertions": assertions[:4],
    }
    has_any = bool(test_ids or exception_types or frames or assertions)
    signature = _sha256_text(json.dumps(sig_basis, sort_keys=True, ensure_ascii=False)) if has_any else ""

    return FailureEvidence(
        test_ids=tuple(test_ids[:12]),
        exception_types=tuple(exception_types[:6]),
        project_frames=tuple(frames[:10]),
        assertion_diffs=tuple(assertions[:12]),
        continuations=tuple(continuations[:5]),
        call_paths=call_paths,
        signature=signature,
    )


def format_failure_evidence(evidence: FailureEvidence, *, max_chars: int = 1800) -> str:
    if not evidence.has_evidence:
        return ""
    parts = ["失败证据摘要："]
    if evidence.test_ids:
        parts.append("- 失败测试：" + "、".join(evidence.test_ids[:6]))
    if evidence.exception_types:
        parts.append("- 异常类型：" + "、".join(evidence.exception_types[:4]))
    if evidence.project_frames:
        rendered_frames = []
        for frame in evidence.project_frames[:6]:
            loc = f"{frame.path}:{frame.line}"
            if frame.function:
                loc += f" (in {frame.function})"
            if frame.code:
                loc += f" -> {frame.code}"
            rendered_frames.append(loc)
        parts.append("- 项目栈帧：\n  " + "\n  ".join(rendered_frames))
    if evidence.assertion_diffs:
        parts.append("- 断言差异：\n  " + "\n  ".join(evidence.assertion_diffs[:6]))
    if evidence.call_paths:
        parts.append("- 调用路径分析：\n  " + "\n  ".join(evidence.call_paths[:3]))
    if evidence.continuations:
        parts.append("- 可续读位置：" + "；".join(evidence.continuations[:4]))
    joined = _scrub_output("\n".join(parts))
    if len(joined) > max_chars:
        return joined[: max_chars - 12].rstrip() + "\n…（摘要已截断）"
    return joined


def make_overflow_summarizer(
    root: Path,
    recent_provider: Callable[[], Sequence[RecentModification]] | None = None,
) -> Callable[[str, str, dict[str, Any]], tuple[str, dict[str, Any]] | None]:
    resolved_root = root.resolve()

    def summarize(name: str, raw_text: str, details: dict[str, Any]) -> tuple[str, dict[str, Any]] | None:
        if name != "execute_command":
            return None
        exit_code = details.get("exit_code")
        looks_failed = (isinstance(exit_code, int) and exit_code != 0) or (
            "Traceback (most recent call last):" in raw_text
            or " FAILURES " in raw_text
            or "\nFAILED " in raw_text
            or "\nE   " in raw_text
        )
        if not looks_failed:
            return None
        recent = tuple(recent_provider()) if recent_provider is not None else ()
        evidence = extract_failure_evidence(
            raw_text,
            root=resolved_root,
            recent_edits=recent,
            persisted_path=details.get("persisted"),
        )
        if not evidence.has_evidence:
            return None
        summary = format_failure_evidence(evidence)
        if not summary:
            return None
        return summary, {**details, "failure_signature": evidence.signature}

    return summarize


class RepairProgressTracker:
    def __init__(self, root: Path | None = None) -> None:
        self.root = root.resolve() if root is not None else None
        self.reset()

    def reset(self) -> None:
        self.code_epoch = 0
        self.initial_failed = False
        self.initial_states: dict[str, str] = {}
        self.current_states: dict[str, str] = {}
        self.failed_states: set[tuple[str, str]] = set()
        self.recent_modifications: dict[str, RecentModification] = {}
        self.non_effective_edits = 0
        self.failed_edit_attempts = 0
        self.syntax_errors = 0
        self.consec_match_failures: dict[str, int] = {}
        self.last_failure_sig = ""
        self.last_failure_epoch = -1
        self.same_epoch_failures = 0
        self.sig_epochs: dict[str, set[int]] = {}
        self.last_failure_summary = ""
        self.nudged_no_progress = False

    def _target_label(self, call: ToolCall, result: ToolResult) -> str:
        raw = result.details.get("path")
        if isinstance(raw, str) and raw:
            if self.root is not None:
                rel = _resolve_in_project(raw, self.root)
                if rel is not None:
                    return rel
            return os.path.normcase(raw)
        try:
            parsed = json.loads(call.arguments)
            if isinstance(parsed, dict) and isinstance(parsed.get("path"), str):
                cand = parsed["path"]
                if self.root is not None:
                    rel = _resolve_in_project(cand, self.root)
                    if rel is not None:
                        return rel
                return cand
        except (TypeError, ValueError):
            pass
        return "<unknown>"

    def _command_text(self, call: ToolCall) -> str:
        try:
            parsed = json.loads(call.arguments)
            if isinstance(parsed, dict) and isinstance(parsed.get("command"), str):
                return parsed["command"].strip()
        except (TypeError, ValueError):
            pass
        return ""

    def _fallback_failure_sig(self, command: str, exit_code: Any, output: str) -> str:
        first_err = ""
        for ln in redact(output).splitlines():
            cleaned = ln.strip()
            if cleaned and not cleaned.startswith("输出过大（"):
                first_err = cleaned[:200]
                break
        return _sha256_text(json.dumps([command, exit_code, first_err], ensure_ascii=False))

    def _format_unresolved_stop(self, reason: str) -> str:
        base = f"检测到修复循环无有效进展，已有界停止：{reason}"
        if self.last_failure_summary:
            return f"{base}\n\n未解决的最近失败证据：\n{self.last_failure_summary}"
        return base

    def _record_non_effective_edit(self, reason: str) -> _ProgressOutcome:
        self.non_effective_edits += 1
        if self.non_effective_edits >= 2:
            return _ProgressOutcome(stop_notice=self._format_unresolved_stop(reason))
        self.nudged_no_progress = True
        extra = f"\n\n{self.last_failure_summary}" if self.last_failure_summary else ""
        return _ProgressOutcome(
            reminder=Supplement(
                "system-reminder",
                f"{reason}。请不要仅修改注释、空白或重复已失败的补丁；请依据报错栈帧与原文修改实际可执行逻辑，若缺少信息则停下来说明。{extra}",
            )
        )

    def observe(
        self,
        calls: Sequence[ToolCall],
        results: Sequence[ToolResult],
        *,
        compact_mode: bool = False,
    ) -> _ProgressOutcome:
        by_id = {result.call_id: result for result in results}
        pending_reminder: Supplement | None = None

        for call in calls:
            result = by_id.get(call.id)
            if result is None:
                continue
            if result.code in _SKIPPED_ERROR_CODES or result.details.get("executed") is False:
                continue

            if call.name == "read_file" and not result.is_error and not result.details.get("outline"):
                target = self._target_label(call, result)
                self.consec_match_failures.pop(target, None)
                continue

            if call.name in {"edit_file", "write_file"}:
                target = self._target_label(call, result)
                if result.is_error:
                    if result.code == "no_change" and (compact_mode or self.last_failure_sig):
                        outcome = self._record_non_effective_edit(f"对 {target} 的编辑未产生任何内容变化")
                        if outcome.stop_notice:
                            return outcome
                        pending_reminder = outcome.reminder
                        continue
                    if result.code == "match_count":
                        self.failed_edit_attempts += 1
                        streak = self.consec_match_failures.get(target, 0) + 1
                        self.consec_match_failures[target] = streak
                        diag = result.details.get("diagnostic")
                        diag_msg = diag.get("message", "") if isinstance(diag, dict) else ""
                        if streak >= 3:
                            detail = f"对 {target} 连续 {streak} 次编辑匹配失败且未重新读取原文"
                            if diag_msg:
                                detail += f"（{diag_msg}）"
                            return _ProgressOutcome(stop_notice=self._format_unresolved_stop(detail))
                        if streak == 2:
                            self.nudged_no_progress = True
                            hint = f"（{diag_msg}）" if diag_msg else ""
                            pending_reminder = Supplement(
                                "system-reminder",
                                f"你对 {target} 已连续 2 次匹配失败{hint}。禁止继续盲猜原文，下一步必须先调用 read_file 读取对应行范围核对精确缩进与正文。",
                            )
                    continue

                self.consec_match_failures.pop(target, None)
                semantic = result.details.get("semantic_status", "logic_changed")
                before_hash = result.details.get("before_ast_sha256") or result.details.get("before_sha256")
                after_hash = result.details.get("ast_sha256") or result.details.get("after_sha256")

                if isinstance(before_hash, str) and before_hash and target not in self.initial_states:
                    self.initial_states[target] = before_hash
                    if self.initial_failed:
                        self.failed_states.add((target, before_hash))

                if semantic in {"no_change", "ast_unchanged"}:
                    if compact_mode or self.last_failure_sig:
                        outcome = self._record_non_effective_edit(
                            f"对 {target} 的修改未改变可执行代码逻辑（仅改动注释、文档字符串或空白）"
                        )
                        if outcome.stop_notice:
                            return outcome
                        pending_reminder = outcome.reminder
                    continue

                if semantic == "syntax_error":
                    self.syntax_errors += 1
                    if isinstance(after_hash, str) and after_hash:
                        self.current_states[target] = f"syntax_error:{after_hash}"
                    if self.syntax_errors >= 3:
                        return _ProgressOutcome(
                            stop_notice=self._format_unresolved_stop(
                                f"对 {target} 连续 {self.syntax_errors} 次引入语法错误且未能修复"
                            )
                        )
                    if self.syntax_errors == 2:
                        self.nudged_no_progress = True
                        pending_reminder = Supplement(
                            "system-reminder",
                            f"对 {target} 已连续 2 次产生语法错误，请用 read_file 查看修改处上下文并一次性修复完整语法。",
                        )
                    continue

                self.syntax_errors = 0
                raw_symbols = result.details.get("changed_symbols")
                symbols = tuple(s for s in raw_symbols if isinstance(s, str)) if isinstance(raw_symbols, list) else ()
                raw_range = result.details.get("line_range")
                line_range = (
                    (int(raw_range[0]), int(raw_range[1]))
                    if isinstance(raw_range, list) and len(raw_range) == 2
                    else None
                )
                self.recent_modifications[target] = RecentModification(target, symbols, line_range)

                if isinstance(after_hash, str) and after_hash:
                    self.current_states[target] = after_hash
                    if (target, after_hash) in self.failed_states:
                        outcome = self._record_non_effective_edit(f"对 {target} 的修改回到了先前已测试失败的代码状态")
                        if outcome.stop_notice:
                            return outcome
                        pending_reminder = outcome.reminder
                        continue

                self.code_epoch += 1
                self.non_effective_edits = 0
                self.same_epoch_failures = 0
                continue

            if call.name == "execute_command":
                exit_code = result.details.get("exit_code")
                command = self._command_text(call)
                failed = result.is_error or (isinstance(exit_code, int) and exit_code != 0)
                if not failed:
                    if self.last_failure_sig and (_VERIFY_CMD_HINT_RE.search(command) or not command):
                        self.same_epoch_failures = 0
                        self.last_failure_sig = ""
                        self.nudged_no_progress = False
                    continue

                if self.code_epoch == 0:
                    self.initial_failed = True
                for path_key, state_hash in self.initial_states.items():
                    if path_key not in self.current_states:
                        self.failed_states.add((path_key, state_hash))
                for path_key, state_hash in self.current_states.items():
                    self.failed_states.add((path_key, state_hash))

                evidence = extract_failure_evidence(
                    result.output,
                    root=self.root,
                    recent_edits=tuple(self.recent_modifications.values()),
                    persisted_path=result.details.get("persisted"),
                )
                sig = result.details.get("failure_signature")
                if not isinstance(sig, str) or not sig:
                    sig = evidence.signature or self._fallback_failure_sig(command, exit_code, result.output)

                if evidence.has_evidence:
                    self.last_failure_summary = format_failure_evidence(evidence)
                else:
                    clipped = redact(result.output).strip()[:600]
                    header = (
                        f"命令 `{command}` 失败（退出码 {exit_code}）" if command else f"命令失败（退出码 {exit_code}）"
                    )
                    self.last_failure_summary = f"{header}\n{clipped}".strip()

                if sig == self.last_failure_sig and self.code_epoch == self.last_failure_epoch:
                    self.same_epoch_failures += 1
                    edit_attempted = (
                        self.code_epoch > 0 or self.non_effective_edits > 0 or self.failed_edit_attempts > 0
                    )
                    nudge_at = 2 if edit_attempted else 3
                    stop_at = 3 if edit_attempted else 4
                    if (edit_attempted and self.nudged_no_progress and self.same_epoch_failures >= 2) or (
                        self.same_epoch_failures >= stop_at
                    ):
                        return _ProgressOutcome(
                            stop_notice=self._format_unresolved_stop(
                                "重复出现相同的验证失败，且期间可执行代码补丁无有效变化"
                            )
                        )
                    if self.same_epoch_failures == nudge_at:
                        self.nudged_no_progress = True
                        pending_reminder = Supplement(
                            "system-reminder",
                            "验证失败结果与上次完全相同，且期间没有产生新的可执行代码改动。请不要原样重跑失败命令；先分析下面的失败证据并修改相关逻辑：\n"
                            + self.last_failure_summary,
                        )
                    continue

                if sig != self.last_failure_sig and self.code_epoch > self.last_failure_epoch:
                    self.nudged_no_progress = False
                self.last_failure_sig = sig
                self.last_failure_epoch = self.code_epoch
                self.same_epoch_failures = 1

                if evidence.has_evidence:
                    epochs = self.sig_epochs.setdefault(sig, set())
                    epochs.add(self.code_epoch)
                    max_epochs = 3 if compact_mode else 4
                    if len(epochs) >= max_epochs:
                        return _ProgressOutcome(
                            stop_notice=self._format_unresolved_stop(
                                f"在 {len(epochs)} 个代码状态上持续出现相同的失败断言与异常，当前修改方向未能改变失败结果"
                            )
                        )
                    if len(epochs) == 2 and self.code_epoch > 0:
                        self.nudged_no_progress = True
                        pending_reminder = Supplement(
                            "system-reminder",
                            "修改后仍出现与之前完全相同的失败测试与断言。请核对失败栈帧与调用路径，确认修改是否命中实际执行路径：\n"
                            + self.last_failure_summary,
                        )

        return _ProgressOutcome(reminder=pending_reminder)


def create_progress_tracker(registry: Any = None) -> RepairProgressTracker:
    root = getattr(getattr(registry, "permissions", None), "root", None)
    return RepairProgressTracker(root if isinstance(root, Path) else None)
