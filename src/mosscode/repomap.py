"""Tree-sitter multi-language AST symbol indexer and Personalized PageRank repository map."""

from __future__ import annotations

import ast
import functools
import json
import keyword
import math
import os
import re
import sqlite3
import threading
from collections import Counter, OrderedDict, defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from operator import sub
from pathlib import Path

from .context import estimate_text
from .paths import mosscode_home
from .security import inside

MAX_CACHE_FILES = 4096
MAX_FILE_BYTES = 512 * 1024
MAX_REPO_FILES = 5000
MAX_SIGNATURE_CHARS = 160
PAGERANK_ALPHA = 0.85
PAGERANK_MAX_ITER = 40
PAGERANK_TOL = 1e-6

SKIP_DIRS = frozenset({".git", ".venv", "venv", "node_modules", "__pycache__"})
WORKTREE_DIRS = ((".mosscode", "worktrees"), (".claude", "worktrees"))
FOLD = os.name == "nt"

SUPPORTED_EXTENSIONS: dict[str, str] = {
    ".py": "python",
    ".pyi": "python",
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".mts": "typescript",
    ".cts": "typescript",
    ".tsx": "tsx",
    ".go": "go",
    ".rs": "rust",
    ".java": "java",
    ".c": "c",
    ".h": "c",
    ".cc": "cpp",
    ".cpp": "cpp",
    ".cxx": "cpp",
    ".hpp": "cpp",
    ".hh": "cpp",
    ".hxx": "cpp",
    ".sh": "bash",
    ".bash": "bash",
}

_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_QUERY_TOKEN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|[\u4e00-\u9fff]{2,}")
_CAMEL_BOUNDARY_1 = re.compile(r"([a-z0-9])([A-Z])")
_CAMEL_BOUNDARY_2 = re.compile(r"([A-Z]+)([A-Z][a-z])")

_JS_TS_KEYWORDS = frozenset(
    (
        "abstract any as async await bigint boolean break case catch class const constructor continue "
        "debugger declare default delete do else enum export extends false finally for from function "
        "get if implements import in infer instanceof interface is keyof let namespace never new null "
        "number object of override package private protected public readonly return satisfies set "
        "static string super switch symbol this throw true try type typeof undefined unknown var void "
        "while with yield"
    ).split()
)

_C_CPP_KEYWORDS = frozenset(
    (
        "NULL alignas alignof auto bool break case catch char char8_t char16_t char32_t class co_await "
        "co_return co_yield compl concept const const_cast consteval constexpr constinit continue "
        "decltype default delete do double dynamic_cast else enum explicit export extern false final "
        "float for friend goto if inline int int8_t int16_t int32_t int64_t long mutable namespace new "
        "noexcept nullptr operator override private protected public register reinterpret_cast requires "
        "return short signed size_t sizeof ssize_t static static_assert static_cast std string struct "
        "switch template this thread_local throw true try typedef typeid typename uint8_t uint16_t "
        "uint32_t uint64_t union unsigned using vector virtual void volatile wchar_t while"
    ).split()
)

KEYWORDS: dict[str, frozenset[str]] = {
    "python": frozenset({*keyword.kwlist, *keyword.softkwlist, "self", "cls", "None", "True", "False"}),
    "javascript": _JS_TS_KEYWORDS,
    "typescript": _JS_TS_KEYWORDS,
    "tsx": _JS_TS_KEYWORDS,
    "go": frozenset(
        (
            "append bool break byte cap case chan close complex64 complex128 const continue copy "
            "default defer delete else error fallthrough false float32 float64 for func go goto if "
            "import int int8 int16 int32 int64 interface iota len make map new nil package panic "
            "print println range recover return rune select string struct switch true type uint "
            "uint8 uint16 uint32 uint64 uintptr var"
        ).split()
    ),
    "rust": frozenset(
        (
            "Box Err None Ok Option Result Self Some String Vec as async await bool break char const "
            "continue crate dyn else enum extern f32 f64 false fn for i8 i16 i32 i64 i128 if impl in "
            "isize let loop match mod move mut pub ref return self static str struct super trait true "
            "type u8 u16 u32 u64 u128 unsafe use usize where while"
        ).split()
    ),
    "java": frozenset(
        (
            "Object Override String abstract assert boolean break byte case catch char class const "
            "continue default do double else enum exports extends false final finally float for goto "
            "if implements import instanceof int interface long module native new null open opens "
            "package permits private protected provides public record requires return sealed short "
            "static strictfp super switch synchronized this throw throws to transient transitive true "
            "try uses var void volatile while with yield"
        ).split()
    ),
    "c": _C_CPP_KEYWORDS,
    "cpp": _C_CPP_KEYWORDS,
    "bash": frozenset(
        (
            "break case cd continue coproc declare do done echo elif else esac eval exec exit export "
            "false fi for function if in local printf pwd read readonly return select set shift source "
            "test then time trap true typeset unset until while"
        ).split()
    ),
}

_QUERY_STOPWORDS = frozenset(
    {"the", "and", "for", "with", "from", "into", "this", "that", "what", "where", "when", "how"}
)

_IDENTIFIER_NODE_TYPES = frozenset(
    {
        "identifier",
        "type_identifier",
        "property_identifier",
        "field_identifier",
        "namespace_identifier",
        "shorthand_property_identifier",
        "shorthand_property_identifier_pattern",
    }
)


@dataclass(frozen=True)
class SymbolDef:
    name: str
    qualified_name: str
    kind: str
    start_line: int
    end_line: int
    signature: str
    depth: int = 0


@dataclass(frozen=True)
class RepoMapResult:
    text: str
    files_indexed: int
    files_shown: int
    symbols_total: int
    symbols_shown: int
    tokens: int
    truncated: bool


_CacheKey = tuple[str, int, int]
_CacheValue = tuple[tuple[SymbolDef, ...], frozenset[str], dict[str, int]]
_SYMBOL_CACHE: OrderedDict[_CacheKey, _CacheValue] = OrderedDict()
_CACHE_LOCK = threading.Lock()
_TS_PARSERS = threading.local()
_DISK_CACHE_FILENAME = "repomap-v1.sqlite3"
_DISK_SCHEMA_SQL = (
    "CREATE TABLE IF NOT EXISTS file_symbols ("
    "path TEXT NOT NULL,"
    "mtime_ns INTEGER NOT NULL,"
    "size INTEGER NOT NULL,"
    "lang TEXT NOT NULL,"
    "backend TEXT NOT NULL,"
    "payload BLOB NOT NULL,"
    "PRIMARY KEY (path, lang, backend)"
    ")"
)


def _disk_cache_path() -> Path:
    return mosscode_home() / "cache" / _DISK_CACHE_FILENAME


def _encode_cache_value(value: _CacheValue) -> bytes:
    defs, _, ref_counts = value
    payload = [
        [[s.name, s.qualified_name, s.kind, s.start_line, s.end_line, s.signature, s.depth] for s in defs],
        ref_counts,
    ]
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _decode_cache_value(raw: bytes | memoryview) -> _CacheValue | None:
    try:
        data = json.loads(bytes(raw) if isinstance(raw, memoryview) else raw)
    except (ValueError, TypeError):
        return None
    if not isinstance(data, list) or len(data) != 2:
        return None
    raw_defs, raw_refs = data
    if not isinstance(raw_defs, list) or not isinstance(raw_refs, dict):
        return None
    try:
        defs = tuple(SymbolDef(*row) for row in raw_defs)
        ref_counts = {str(k): int(v) for k, v in raw_refs.items()}
    except (TypeError, ValueError):
        return None
    return defs, frozenset(ref_counts), ref_counts


def _disk_cache_get_many(
    requests: Sequence[tuple[str, int, int, str, str]],
) -> dict[_CacheKey, _CacheValue]:
    if not requests:
        return {}
    db_path = _disk_cache_path()
    if not db_path.is_file():
        return {}
    wanted = {(p, lang, backend): (mtime_ns, size) for p, mtime_ns, size, lang, backend in requests}
    found: dict[_CacheKey, _CacheValue] = {}
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(str(db_path), timeout=1.0)
        unique_paths = list({req[0] for req in requests})
        for offset in range(0, len(unique_paths), 400):
            batch = unique_paths[offset : offset + 400]
            placeholders = ",".join("?" for _ in batch)
            rows = conn.execute(
                f"SELECT path, mtime_ns, size, lang, backend, payload FROM file_symbols WHERE path IN ({placeholders})",
                batch,
            ).fetchall()
            for p, mtime_ns, size, lang, backend, payload in rows:
                expected = wanted.get((p, lang, backend))
                if expected is None or expected != (mtime_ns, size):
                    continue
                decoded = _decode_cache_value(payload)
                if decoded is not None:
                    found[(p, mtime_ns, size)] = decoded
    except (sqlite3.Error, OSError):
        return {}
    finally:
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass
    return found


def _disk_cache_put_many(entries: Sequence[tuple[str, int, int, str, str, _CacheValue]]) -> None:
    if not entries:
        return
    db_path = _disk_cache_path()
    conn: sqlite3.Connection | None = None
    try:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(db_path), timeout=1.0)
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute(_DISK_SCHEMA_SQL)
        rows = [
            (p, mtime_ns, size, lang, backend, sqlite3.Binary(_encode_cache_value(value)))
            for p, mtime_ns, size, lang, backend, value in entries
        ]
        conn.executemany(
            "INSERT OR REPLACE INTO file_symbols (path, mtime_ns, size, lang, backend, payload) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            rows,
        )
        conn.commit()
    except (sqlite3.Error, OSError, ValueError, TypeError):
        pass
    finally:
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass


def _get_ts_parser(lang_name: str, ts_lang):
    parsers = getattr(_TS_PARSERS, "parsers", None)
    if parsers is None:
        parsers = {}
        _TS_PARSERS.parsers = parsers
    cached = parsers.get(lang_name)
    if cached is not None and cached[0] is ts_lang:
        return cached[1]
    from tree_sitter import Parser

    parser = Parser(ts_lang)
    parsers[lang_name] = (ts_lang, parser)
    return parser


def clear_symbol_cache(*, disk: bool = False) -> None:
    with _CACHE_LOCK:
        _SYMBOL_CACHE.clear()
    if disk:
        try:
            _disk_cache_path().unlink(missing_ok=True)
        except OSError:
            pass


def language_for_path(path: Path) -> str | None:
    return SUPPORTED_EXTENSIONS.get(path.suffix.lower())


def is_supported_file(path: Path) -> bool:
    return language_for_path(path) is not None


@functools.cache
def _load_ts_language(lang_name: str):
    """Return a cached tree_sitter.Language for lang_name, or None if unavailable."""
    try:
        import tree_sitter

        if lang_name == "python":
            import tree_sitter_python as mod

            ptr = mod.language()
        elif lang_name == "javascript":
            import tree_sitter_javascript as mod

            ptr = mod.language()
        elif lang_name == "typescript":
            import tree_sitter_typescript as mod

            ptr = mod.language_typescript()
        elif lang_name == "tsx":
            import tree_sitter_typescript as mod

            ptr = mod.language_tsx()
        elif lang_name == "go":
            import tree_sitter_go as mod

            ptr = mod.language()
        elif lang_name == "rust":
            import tree_sitter_rust as mod

            ptr = mod.language()
        elif lang_name == "java":
            import tree_sitter_java as mod

            ptr = mod.language()
        elif lang_name == "c":
            import tree_sitter_c as mod

            ptr = mod.language()
        elif lang_name == "cpp":
            import tree_sitter_cpp as mod

            ptr = mod.language()
        elif lang_name == "bash":
            import tree_sitter_bash as mod

            ptr = mod.language()
        else:
            return None
        return tree_sitter.Language(ptr)
    except ImportError:
        return None


def _cap_signature(raw: str) -> str:
    collapsed = " ".join(raw.split()).strip()
    if len(collapsed) > MAX_SIGNATURE_CHARS:
        return collapsed[: MAX_SIGNATURE_CHARS - 1].rstrip() + "…"
    return collapsed


def _node_text(source: bytes, node) -> str:
    return source[node.start_byte : node.end_byte].decode("utf-8", "replace")


def _header_before_body(
    source: bytes,
    node,
    body_node=None,
    *,
    start_byte: int | None = None,
    keep_colon: bool = False,
) -> str:
    start = node.start_byte if start_byte is None else start_byte
    if body_node is not None:
        end = body_node.start_byte
        if keep_colon:
            for ch in node.children:
                if ch.type == ":" and ch.end_byte <= body_node.start_byte:
                    end = ch.end_byte
        raw = source[start:end].decode("utf-8", "replace")
    else:
        full = source[start : node.end_byte].decode("utf-8", "replace")
        raw = full.splitlines()[0] if full else ""
    raw = raw.rstrip()
    if not keep_colon and raw.endswith("{"):
        raw = raw[:-1].rstrip()
    return _cap_signature(raw)


def _skip_leading_decorators_byte(node) -> int:
    for child in node.children:
        if child.type in {"decorator", "comment", "attribute_item", "outer_attribute_item"}:
            continue
        return child.start_byte
    return node.start_byte


def _java_sig_start_byte(node) -> int:
    """Skip leading @Annotation lines inside Java modifiers while keeping public/static/etc."""
    for child in node.children:
        if child.type == "comment":
            continue
        if child.type == "modifiers":
            for mod_child in child.children:
                if mod_child.type in {"marker_annotation", "annotation", "comment"}:
                    continue
                return mod_child.start_byte
            continue
        return child.start_byte
    return node.start_byte


def _extract_python_ts(source: bytes, root_node) -> tuple[list[SymbolDef], set[tuple[int, int]]]:
    defs: list[SymbolDef] = []
    def_spans: set[tuple[int, int]] = set()

    def visit_block(block_node, parent_cls: str | None, depth: int) -> None:
        for child in block_node.named_children:
            outer = child
            inner = child
            if child.type == "decorated_definition":
                inner = child.child_by_field_name("definition")
                if inner is None:
                    continue
            if inner.type == "class_definition":
                name_node = inner.child_by_field_name("name")
                if name_node is None:
                    continue
                name = _node_text(source, name_node)
                def_spans.add((name_node.start_byte, name_node.end_byte))
                qname = f"{parent_cls}.{name}" if parent_cls else name
                body = inner.child_by_field_name("body")
                sig = _header_before_body(source, inner, body, keep_colon=True)
                defs.append(
                    SymbolDef(
                        name=name,
                        qualified_name=qname,
                        kind="class",
                        start_line=outer.start_point[0] + 1,
                        end_line=outer.end_point[0] + 1,
                        signature=sig,
                        depth=depth,
                    )
                )
                if body is not None and depth == 0:
                    visit_block(body, qname, depth + 1)
            elif inner.type == "function_definition":
                name_node = inner.child_by_field_name("name")
                if name_node is None:
                    continue
                name = _node_text(source, name_node)
                def_spans.add((name_node.start_byte, name_node.end_byte))
                qname = f"{parent_cls}.{name}" if parent_cls else name
                body = inner.child_by_field_name("body")
                sig = _header_before_body(source, inner, body, keep_colon=True)
                defs.append(
                    SymbolDef(
                        name=name,
                        qualified_name=qname,
                        kind="method" if parent_cls else "function",
                        start_line=outer.start_point[0] + 1,
                        end_line=outer.end_point[0] + 1,
                        signature=sig,
                        depth=depth,
                    )
                )
            elif depth == 0 and inner.type == "type_alias_statement":
                left = inner.child_by_field_name("left")
                ident = _first_ident_node(left) if left is not None else None
                if ident is not None:
                    name = _node_text(source, ident)
                    def_spans.add((ident.start_byte, ident.end_byte))
                    defs.append(
                        SymbolDef(
                            name=name,
                            qualified_name=name,
                            kind="type",
                            start_line=outer.start_point[0] + 1,
                            end_line=outer.end_point[0] + 1,
                            signature=_header_before_body(source, inner),
                            depth=0,
                        )
                    )
            elif depth == 0 and inner.type == "expression_statement" and inner.named_child_count == 1:
                assign = inner.named_children[0]
                if assign.type == "assignment":
                    left = assign.child_by_field_name("left")
                    if left is not None and left.type == "identifier":
                        name = _node_text(source, left)
                        if name and not (name.startswith("__") and name.endswith("__")):
                            def_spans.add((left.start_byte, left.end_byte))
                            defs.append(
                                SymbolDef(
                                    name=name,
                                    qualified_name=name,
                                    kind="constant",
                                    start_line=inner.start_point[0] + 1,
                                    end_line=inner.end_point[0] + 1,
                                    signature=_header_before_body(source, assign),
                                    depth=0,
                                )
                            )

    visit_block(root_node, None, 0)
    return defs, def_spans


def _parse_python_ast_fallback(text: str, filename: str = "<memory>") -> _CacheValue:
    """Stdlib ast fallback when tree_sitter_python is unavailable."""
    try:
        tree = ast.parse(text, filename=filename)
    except SyntaxError:
        return (), frozenset(), {}
    lines = text.splitlines()
    defs: list[SymbolDef] = []
    defined_names: set[str] = set()

    def header_from_ast(node: ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef) -> str:
        start_idx = node.lineno - 1
        end_idx = (node.body[0].lineno - 1) if node.body else node.lineno
        if end_idx <= start_idx:
            raw = lines[start_idx] if start_idx < len(lines) else ""
            colon = raw.find(":")
            if colon >= 0:
                raw = raw[: colon + 1]
            return _cap_signature(raw)
        chunk = []
        for idx in range(start_idx, min(end_idx + 1, len(lines))):
            line = lines[idx]
            comment_pos = line.find("#")
            if comment_pos >= 0:
                line = line[:comment_pos]
            chunk.append(line.strip())
            if line.rstrip().endswith(":"):
                break
        joined = " ".join(part for part in chunk if part)
        return _cap_signature(joined)

    def visit_stmts(stmts: Sequence[ast.stmt], parent_cls: str | None, depth: int) -> None:
        for stmt in stmts:
            if isinstance(stmt, ast.ClassDef):
                start_line = min([stmt.lineno, *(d.lineno for d in stmt.decorator_list)])
                end_line = stmt.end_lineno or stmt.lineno
                qname = f"{parent_cls}.{stmt.name}" if parent_cls else stmt.name
                defined_names.add(stmt.name)
                defs.append(
                    SymbolDef(
                        name=stmt.name,
                        qualified_name=qname,
                        kind="class",
                        start_line=start_line,
                        end_line=end_line,
                        signature=header_from_ast(stmt),
                        depth=depth,
                    )
                )
                if depth == 0:
                    visit_stmts(stmt.body, qname, depth + 1)
            elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                start_line = min([stmt.lineno, *(d.lineno for d in stmt.decorator_list)])
                end_line = stmt.end_lineno or stmt.lineno
                qname = f"{parent_cls}.{stmt.name}" if parent_cls else stmt.name
                defined_names.add(stmt.name)
                defs.append(
                    SymbolDef(
                        name=stmt.name,
                        qualified_name=qname,
                        kind="method" if parent_cls else "function",
                        start_line=start_line,
                        end_line=end_line,
                        signature=header_from_ast(stmt),
                        depth=depth,
                    )
                )
            elif depth == 0 and isinstance(stmt, ast.TypeAlias):
                name = getattr(stmt.name, "id", "")
                if name:
                    defined_names.add(name)
                    raw = lines[stmt.lineno - 1] if stmt.lineno - 1 < len(lines) else f"type {name}"
                    defs.append(
                        SymbolDef(
                            name=name,
                            qualified_name=name,
                            kind="type",
                            start_line=stmt.lineno,
                            end_line=stmt.end_lineno or stmt.lineno,
                            signature=_cap_signature(raw),
                            depth=0,
                        )
                    )
            elif depth == 0 and isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
                target = stmt.targets[0]
                if isinstance(target, ast.Name) and not (target.id.startswith("__") and target.id.endswith("__")):
                    defined_names.add(target.id)
                    raw = lines[stmt.lineno - 1] if stmt.lineno - 1 < len(lines) else target.id
                    defs.append(
                        SymbolDef(
                            name=target.id,
                            qualified_name=target.id,
                            kind="constant",
                            start_line=stmt.lineno,
                            end_line=stmt.end_lineno or stmt.lineno,
                            signature=_cap_signature(raw),
                            depth=0,
                        )
                    )
            elif depth == 0 and isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
                name = stmt.target.id
                if not (name.startswith("__") and name.endswith("__")):
                    defined_names.add(name)
                    raw = lines[stmt.lineno - 1] if stmt.lineno - 1 < len(lines) else name
                    defs.append(
                        SymbolDef(
                            name=name,
                            qualified_name=name,
                            kind="constant",
                            start_line=stmt.lineno,
                            end_line=stmt.end_lineno or stmt.lineno,
                            signature=_cap_signature(raw),
                            depth=0,
                        )
                    )

    visit_stmts(tree.body, None, 0)
    kw = KEYWORDS["python"]
    counts: Counter[str] = Counter()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            tok = node.id
            if len(tok) >= 2 and tok not in kw and _IDENT_RE.match(tok):
                counts[tok] += 1
        elif isinstance(node, ast.Attribute):
            tok = node.attr
            if len(tok) >= 2 and tok not in kw and _IDENT_RE.match(tok):
                counts[tok] += 1
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                for tok in (alias.name, alias.asname):
                    if tok and len(tok) >= 2 and tok not in kw and _IDENT_RE.match(tok):
                        counts[tok] += 1
    return tuple(defs), frozenset(counts), dict(counts)


def _first_ident_node(node):
    if node is None:
        return None
    if node.type in _IDENTIFIER_NODE_TYPES:
        return node
    for child in node.named_children:
        found = _first_ident_node(child)
        if found is not None:
            return found
    return None


def _extract_js_ts(source: bytes, root_node) -> tuple[list[SymbolDef], set[tuple[int, int]]]:
    defs: list[SymbolDef] = []
    def_spans: set[tuple[int, int]] = set()

    def visit_class_members(body_node, parent_name: str) -> None:
        for member in body_node.named_children:
            if member.type in {"method_definition", "abstract_method_signature", "method_signature"}:
                name_node = member.child_by_field_name("name")
                if name_node is None:
                    continue
                name = _node_text(source, name_node)
                if not name:
                    continue
                def_spans.add((name_node.start_byte, name_node.end_byte))
                body = member.child_by_field_name("body")
                sig = _header_before_body(source, member, body, start_byte=_skip_leading_decorators_byte(member))
                defs.append(
                    SymbolDef(
                        name=name,
                        qualified_name=f"{parent_name}.{name}",
                        kind="method",
                        start_line=member.start_point[0] + 1,
                        end_line=member.end_point[0] + 1,
                        signature=sig,
                        depth=1,
                    )
                )
            elif member.type in {"public_field_definition", "field_definition"}:
                val = member.child_by_field_name("value")
                name_node = member.child_by_field_name("name")
                if name_node is not None and val is not None and val.type in {"arrow_function", "function_expression"}:
                    name = _node_text(source, name_node)
                    def_spans.add((name_node.start_byte, name_node.end_byte))
                    fn_body = val.child_by_field_name("body")
                    sig = _header_before_body(source, member, fn_body, start_byte=_skip_leading_decorators_byte(member))
                    defs.append(
                        SymbolDef(
                            name=name,
                            qualified_name=f"{parent_name}.{name}",
                            kind="method",
                            start_line=member.start_point[0] + 1,
                            end_line=member.end_point[0] + 1,
                            signature=sig,
                            depth=1,
                        )
                    )

    def visit_top(container) -> None:
        for child in container.named_children:
            outer = child
            inner = child
            if child.type == "export_statement":
                decl = child.child_by_field_name("declaration") or child.child_by_field_name("value")
                if decl is None:
                    continue
                inner = decl
            sig_start = _skip_leading_decorators_byte(outer)
            if inner.type in {"class_declaration", "abstract_class_declaration"}:
                name_node = inner.child_by_field_name("name")
                if name_node is None:
                    continue
                name = _node_text(source, name_node)
                def_spans.add((name_node.start_byte, name_node.end_byte))
                body = inner.child_by_field_name("body")
                defs.append(
                    SymbolDef(
                        name=name,
                        qualified_name=name,
                        kind="class",
                        start_line=outer.start_point[0] + 1,
                        end_line=outer.end_point[0] + 1,
                        signature=_header_before_body(source, outer, body, start_byte=sig_start),
                        depth=0,
                    )
                )
                if body is not None:
                    visit_class_members(body, name)
            elif inner.type == "interface_declaration":
                name_node = inner.child_by_field_name("name")
                if name_node is None:
                    continue
                name = _node_text(source, name_node)
                def_spans.add((name_node.start_byte, name_node.end_byte))
                body = inner.child_by_field_name("body")
                defs.append(
                    SymbolDef(
                        name=name,
                        qualified_name=name,
                        kind="interface",
                        start_line=outer.start_point[0] + 1,
                        end_line=outer.end_point[0] + 1,
                        signature=_header_before_body(source, outer, body, start_byte=sig_start),
                        depth=0,
                    )
                )
                if body is not None:
                    visit_class_members(body, name)
            elif inner.type == "enum_declaration":
                name_node = inner.child_by_field_name("name")
                if name_node is None:
                    continue
                name = _node_text(source, name_node)
                def_spans.add((name_node.start_byte, name_node.end_byte))
                body = inner.child_by_field_name("body")
                defs.append(
                    SymbolDef(
                        name=name,
                        qualified_name=name,
                        kind="enum",
                        start_line=outer.start_point[0] + 1,
                        end_line=outer.end_point[0] + 1,
                        signature=_header_before_body(source, outer, body, start_byte=sig_start),
                        depth=0,
                    )
                )
            elif inner.type == "type_alias_declaration":
                name_node = inner.child_by_field_name("name")
                if name_node is None:
                    continue
                name = _node_text(source, name_node)
                def_spans.add((name_node.start_byte, name_node.end_byte))
                defs.append(
                    SymbolDef(
                        name=name,
                        qualified_name=name,
                        kind="type",
                        start_line=outer.start_point[0] + 1,
                        end_line=outer.end_point[0] + 1,
                        signature=_header_before_body(source, outer, start_byte=sig_start),
                        depth=0,
                    )
                )
            elif inner.type in {"function_declaration", "generator_function_declaration"}:
                name_node = inner.child_by_field_name("name")
                if name_node is None:
                    continue
                name = _node_text(source, name_node)
                def_spans.add((name_node.start_byte, name_node.end_byte))
                body = inner.child_by_field_name("body")
                defs.append(
                    SymbolDef(
                        name=name,
                        qualified_name=name,
                        kind="function",
                        start_line=outer.start_point[0] + 1,
                        end_line=outer.end_point[0] + 1,
                        signature=_header_before_body(source, outer, body, start_byte=sig_start),
                        depth=0,
                    )
                )
            elif inner.type in {"lexical_declaration", "variable_declaration"}:
                is_const = any(ch.type == "const" for ch in inner.children)
                for decl in inner.named_children:
                    if decl.type != "variable_declarator":
                        continue
                    name_node = decl.child_by_field_name("name")
                    val = decl.child_by_field_name("value")
                    if name_node is None or name_node.type != "identifier":
                        continue
                    name = _node_text(source, name_node)
                    if val is not None and val.type in {"arrow_function", "function_expression"}:
                        def_spans.add((name_node.start_byte, name_node.end_byte))
                        fn_body = val.child_by_field_name("body")
                        defs.append(
                            SymbolDef(
                                name=name,
                                qualified_name=name,
                                kind="function",
                                start_line=outer.start_point[0] + 1,
                                end_line=outer.end_point[0] + 1,
                                signature=_header_before_body(source, outer, fn_body, start_byte=sig_start),
                                depth=0,
                            )
                        )
                    elif is_const or outer.type == "export_statement":
                        def_spans.add((name_node.start_byte, name_node.end_byte))
                        defs.append(
                            SymbolDef(
                                name=name,
                                qualified_name=name,
                                kind="constant",
                                start_line=outer.start_point[0] + 1,
                                end_line=outer.end_point[0] + 1,
                                signature=_header_before_body(source, outer, start_byte=sig_start),
                                depth=0,
                            )
                        )
            elif inner.type in {"internal_module", "module"}:
                body = inner.child_by_field_name("body")
                if body is not None:
                    visit_top(body)

    visit_top(root_node)
    return defs, def_spans


def _go_receiver_type(source: bytes, receiver_node) -> str:
    if receiver_node is None:
        return ""
    found = _first_ident_by_type(receiver_node, "type_identifier")
    return _node_text(source, found) if found is not None else ""


def _first_ident_by_type(node, target_type: str):
    if node is None:
        return None
    if node.type == target_type:
        return node
    for child in node.named_children:
        res = _first_ident_by_type(child, target_type)
        if res is not None:
            return res
    return None


def _extract_go(source: bytes, root_node) -> tuple[list[SymbolDef], set[tuple[int, int]]]:
    defs: list[SymbolDef] = []
    def_spans: set[tuple[int, int]] = set()
    for child in root_node.named_children:
        if child.type == "type_declaration":
            for spec in child.named_children:
                if spec.type not in {"type_spec", "type_alias"}:
                    continue
                name_node = spec.child_by_field_name("name")
                type_node = spec.child_by_field_name("type")
                if name_node is None:
                    continue
                name = _node_text(source, name_node)
                def_spans.add((name_node.start_byte, name_node.end_byte))
                if type_node is not None and type_node.type == "struct_type":
                    body = next((c for c in type_node.named_children if c.type == "field_declaration_list"), None)
                    sig = _cap_signature(f"type {name} struct")
                    defs.append(
                        SymbolDef(
                            name=name,
                            qualified_name=name,
                            kind="struct",
                            start_line=spec.start_point[0] + 1,
                            end_line=spec.end_point[0] + 1,
                            signature=sig if body is not None else _header_before_body(source, spec),
                            depth=0,
                        )
                    )
                elif type_node is not None and type_node.type == "interface_type":
                    defs.append(
                        SymbolDef(
                            name=name,
                            qualified_name=name,
                            kind="interface",
                            start_line=spec.start_point[0] + 1,
                            end_line=spec.end_point[0] + 1,
                            signature=_cap_signature(f"type {name} interface"),
                            depth=0,
                        )
                    )
                    for elem in type_node.named_children:
                        if elem.type in {"method_elem", "method_spec"}:
                            m_name_node = elem.child_by_field_name("name")
                            if m_name_node is not None:
                                m_name = _node_text(source, m_name_node)
                                def_spans.add((m_name_node.start_byte, m_name_node.end_byte))
                                defs.append(
                                    SymbolDef(
                                        name=m_name,
                                        qualified_name=f"{name}.{m_name}",
                                        kind="method",
                                        start_line=elem.start_point[0] + 1,
                                        end_line=elem.end_point[0] + 1,
                                        signature=_header_before_body(source, elem),
                                        depth=1,
                                    )
                                )
                else:
                    defs.append(
                        SymbolDef(
                            name=name,
                            qualified_name=name,
                            kind="type",
                            start_line=spec.start_point[0] + 1,
                            end_line=spec.end_point[0] + 1,
                            signature=_cap_signature(f"type {_header_before_body(source, spec)}"),
                            depth=0,
                        )
                    )
        elif child.type == "function_declaration":
            name_node = child.child_by_field_name("name")
            if name_node is None:
                continue
            name = _node_text(source, name_node)
            def_spans.add((name_node.start_byte, name_node.end_byte))
            body = child.child_by_field_name("body")
            defs.append(
                SymbolDef(
                    name=name,
                    qualified_name=name,
                    kind="function",
                    start_line=child.start_point[0] + 1,
                    end_line=child.end_point[0] + 1,
                    signature=_header_before_body(source, child, body),
                    depth=0,
                )
            )
        elif child.type == "method_declaration":
            name_node = child.child_by_field_name("name")
            if name_node is None:
                continue
            name = _node_text(source, name_node)
            def_spans.add((name_node.start_byte, name_node.end_byte))
            recv = _go_receiver_type(source, child.child_by_field_name("receiver"))
            qname = f"{recv}.{name}" if recv else name
            body = child.child_by_field_name("body")
            defs.append(
                SymbolDef(
                    name=name,
                    qualified_name=qname,
                    kind="method",
                    start_line=child.start_point[0] + 1,
                    end_line=child.end_point[0] + 1,
                    signature=_header_before_body(source, child, body),
                    depth=0,
                )
            )
        elif child.type in {"const_declaration", "var_declaration"}:
            kw_prefix = "const" if child.type == "const_declaration" else "var"
            for spec in child.named_children:
                if spec.type not in {"const_spec", "var_spec"}:
                    continue
                name_node = spec.child_by_field_name("name")
                if name_node is None:
                    continue
                name = _node_text(source, name_node)
                def_spans.add((name_node.start_byte, name_node.end_byte))
                defs.append(
                    SymbolDef(
                        name=name,
                        qualified_name=name,
                        kind="constant",
                        start_line=spec.start_point[0] + 1,
                        end_line=spec.end_point[0] + 1,
                        signature=_cap_signature(f"{kw_prefix} {_header_before_body(source, spec)}"),
                        depth=0,
                    )
                )
    return defs, def_spans


def _extract_rust(source: bytes, root_node) -> tuple[list[SymbolDef], set[tuple[int, int]]]:
    defs: list[SymbolDef] = []
    def_spans: set[tuple[int, int]] = set()

    def visit_items(container, parent_name: str | None, depth: int) -> None:
        for child in container.named_children:
            sig_start = _skip_leading_decorators_byte(child)
            if child.type in {"struct_item", "enum_item"}:
                name_node = child.child_by_field_name("name")
                if name_node is None:
                    continue
                name = _node_text(source, name_node)
                def_spans.add((name_node.start_byte, name_node.end_byte))
                qname = f"{parent_name}.{name}" if parent_name else name
                body = child.child_by_field_name("body")
                defs.append(
                    SymbolDef(
                        name=name,
                        qualified_name=qname,
                        kind="struct" if child.type == "struct_item" else "enum",
                        start_line=child.start_point[0] + 1,
                        end_line=child.end_point[0] + 1,
                        signature=_header_before_body(source, child, body, start_byte=sig_start),
                        depth=depth,
                    )
                )
            elif child.type == "trait_item":
                name_node = child.child_by_field_name("name")
                if name_node is None:
                    continue
                name = _node_text(source, name_node)
                def_spans.add((name_node.start_byte, name_node.end_byte))
                qname = f"{parent_name}.{name}" if parent_name else name
                body = child.child_by_field_name("body")
                defs.append(
                    SymbolDef(
                        name=name,
                        qualified_name=qname,
                        kind="trait",
                        start_line=child.start_point[0] + 1,
                        end_line=child.end_point[0] + 1,
                        signature=_header_before_body(source, child, body, start_byte=sig_start),
                        depth=depth,
                    )
                )
                if body is not None and depth == 0:
                    visit_items(body, name, depth + 1)
            elif child.type == "impl_item" and depth == 0:
                type_node = child.child_by_field_name("type")
                trait_node = child.child_by_field_name("trait")
                type_ident = _first_ident_by_type(type_node, "type_identifier")
                if type_ident is None:
                    continue
                type_name = _node_text(source, type_ident)
                trait_ident = _first_ident_by_type(trait_node, "type_identifier") if trait_node is not None else None
                impl_qname = (
                    f"impl {_node_text(source, trait_ident)} for {type_name}" if trait_ident else f"impl {type_name}"
                )
                body = child.child_by_field_name("body")
                defs.append(
                    SymbolDef(
                        name=type_name,
                        qualified_name=impl_qname,
                        kind="impl",
                        start_line=child.start_point[0] + 1,
                        end_line=child.end_point[0] + 1,
                        signature=_header_before_body(source, child, body, start_byte=sig_start),
                        depth=0,
                    )
                )
                if body is not None:
                    visit_items(body, type_name, 1)
            elif child.type in {"function_item", "function_signature_item"}:
                name_node = child.child_by_field_name("name")
                if name_node is None:
                    continue
                name = _node_text(source, name_node)
                def_spans.add((name_node.start_byte, name_node.end_byte))
                qname = f"{parent_name}.{name}" if parent_name else name
                body = child.child_by_field_name("body")
                defs.append(
                    SymbolDef(
                        name=name,
                        qualified_name=qname,
                        kind="method" if parent_name else "function",
                        start_line=child.start_point[0] + 1,
                        end_line=child.end_point[0] + 1,
                        signature=_header_before_body(source, child, body, start_byte=sig_start),
                        depth=depth,
                    )
                )
            elif depth == 0 and child.type == "type_item":
                name_node = child.child_by_field_name("name")
                if name_node is not None:
                    name = _node_text(source, name_node)
                    def_spans.add((name_node.start_byte, name_node.end_byte))
                    defs.append(
                        SymbolDef(
                            name=name,
                            qualified_name=name,
                            kind="type",
                            start_line=child.start_point[0] + 1,
                            end_line=child.end_point[0] + 1,
                            signature=_header_before_body(source, child, start_byte=sig_start),
                            depth=0,
                        )
                    )
            elif depth == 0 and child.type in {"const_item", "static_item"}:
                name_node = child.child_by_field_name("name")
                if name_node is not None:
                    name = _node_text(source, name_node)
                    def_spans.add((name_node.start_byte, name_node.end_byte))
                    defs.append(
                        SymbolDef(
                            name=name,
                            qualified_name=name,
                            kind="constant",
                            start_line=child.start_point[0] + 1,
                            end_line=child.end_point[0] + 1,
                            signature=_header_before_body(source, child, start_byte=sig_start),
                            depth=0,
                        )
                    )
            elif depth == 0 and child.type == "mod_item":
                name_node = child.child_by_field_name("name")
                body = child.child_by_field_name("body")
                if name_node is not None:
                    name = _node_text(source, name_node)
                    def_spans.add((name_node.start_byte, name_node.end_byte))
                    defs.append(
                        SymbolDef(
                            name=name,
                            qualified_name=name,
                            kind="module",
                            start_line=child.start_point[0] + 1,
                            end_line=child.end_point[0] + 1,
                            signature=_header_before_body(source, child, body, start_byte=sig_start),
                            depth=0,
                        )
                    )
                    if body is not None:
                        visit_items(body, name, 1)

    visit_items(root_node, None, 0)
    return defs, def_spans


def _extract_java(source: bytes, root_node) -> tuple[list[SymbolDef], set[tuple[int, int]]]:
    defs: list[SymbolDef] = []
    def_spans: set[tuple[int, int]] = set()

    def visit_type_body(body_node, parent_name: str, depth: int) -> None:
        for member in body_node.named_children:
            if member.type in {"method_declaration", "constructor_declaration"}:
                name_node = member.child_by_field_name("name")
                if name_node is None:
                    continue
                name = _node_text(source, name_node)
                def_spans.add((name_node.start_byte, name_node.end_byte))
                body = member.child_by_field_name("body")
                defs.append(
                    SymbolDef(
                        name=name,
                        qualified_name=f"{parent_name}.{name}",
                        kind="method",
                        start_line=member.start_point[0] + 1,
                        end_line=member.end_point[0] + 1,
                        signature=_header_before_body(source, member, body, start_byte=_java_sig_start_byte(member)),
                        depth=depth,
                    )
                )
            elif member.type == "field_declaration":
                mods = next((c for c in member.named_children if c.type == "modifiers"), None)
                mod_text = _node_text(source, mods) if mods is not None else ""
                if "static" in mod_text and "final" in mod_text:
                    for decl in member.named_children:
                        if decl.type == "variable_declarator":
                            name_node = decl.child_by_field_name("name")
                            if name_node is not None:
                                name = _node_text(source, name_node)
                                def_spans.add((name_node.start_byte, name_node.end_byte))
                                defs.append(
                                    SymbolDef(
                                        name=name,
                                        qualified_name=f"{parent_name}.{name}",
                                        kind="constant",
                                        start_line=member.start_point[0] + 1,
                                        end_line=member.end_point[0] + 1,
                                        signature=_header_before_body(
                                            source, member, start_byte=_java_sig_start_byte(member)
                                        ),
                                        depth=depth,
                                    )
                                )
            elif depth == 1 and member.type in {
                "class_declaration",
                "interface_declaration",
                "enum_declaration",
                "record_declaration",
            }:
                visit_type_decl(member, parent_name, depth)

    def visit_type_decl(node, parent_name: str | None, depth: int) -> None:
        name_node = node.child_by_field_name("name")
        if name_node is None:
            return
        name = _node_text(source, name_node)
        def_spans.add((name_node.start_byte, name_node.end_byte))
        qname = f"{parent_name}.{name}" if parent_name else name
        body = node.child_by_field_name("body")
        kind_map = {
            "class_declaration": "class",
            "record_declaration": "class",
            "interface_declaration": "interface",
            "annotation_type_declaration": "interface",
            "enum_declaration": "enum",
        }
        defs.append(
            SymbolDef(
                name=name,
                qualified_name=qname,
                kind=kind_map.get(node.type, "class"),
                start_line=node.start_point[0] + 1,
                end_line=node.end_point[0] + 1,
                signature=_header_before_body(source, node, body, start_byte=_java_sig_start_byte(node)),
                depth=depth,
            )
        )
        if body is not None and depth == 0:
            visit_type_body(body, qname, depth + 1)

    for child in root_node.named_children:
        if child.type in {
            "class_declaration",
            "interface_declaration",
            "enum_declaration",
            "record_declaration",
            "annotation_type_declaration",
        }:
            visit_type_decl(child, None, 0)
    return defs, def_spans


def _unwrap_c_fn_declarator(node):
    """Find (function_declarator, leaf_name_node) inside nested C/C++ declarators."""
    cur = node
    fn_decl = None
    while cur is not None:
        if cur.type == "function_declarator":
            fn_decl = cur
        nxt = cur.child_by_field_name("declarator")
        if nxt is None:
            break
        cur = nxt
    if fn_decl is None:
        return None, cur
    leaf = fn_decl.child_by_field_name("declarator")
    while leaf is not None and leaf.child_by_field_name("declarator") is not None:
        leaf = leaf.child_by_field_name("declarator")
    return fn_decl, leaf


def _c_cpp_leaf_names(source: bytes, leaf_node, parent_cls: str | None) -> tuple[str, str, tuple[int, int] | None]:
    if leaf_node is None:
        return "", "", None
    if leaf_node.type == "qualified_identifier":
        name_part = leaf_node.child_by_field_name("name")
        scope_part = leaf_node.child_by_field_name("scope")
        short = _node_text(source, name_part) if name_part is not None else _node_text(source, leaf_node)
        scope = _node_text(source, scope_part).replace("::", ".") if scope_part is not None else ""
        span = (name_part.start_byte, name_part.end_byte) if name_part is not None else None
        qname = f"{scope}.{short}" if scope else short
        return short, qname, span
    short = _node_text(source, leaf_node).strip()
    qname = f"{parent_cls}.{short}" if parent_cls else short
    return short, qname, (leaf_node.start_byte, leaf_node.end_byte)


def _extract_c_cpp(source: bytes, root_node) -> tuple[list[SymbolDef], set[tuple[int, int]]]:
    defs: list[SymbolDef] = []
    def_spans: set[tuple[int, int]] = set()

    def visit_container(container, parent_cls: str | None, depth: int) -> None:
        for child in container.named_children:
            outer = child
            inner = child
            if child.type == "template_declaration":
                decl = next(
                    (
                        c
                        for c in child.named_children
                        if c.type
                        in {
                            "class_specifier",
                            "struct_specifier",
                            "function_definition",
                            "declaration",
                            "field_declaration",
                            "alias_declaration",
                        }
                    ),
                    None,
                )
                if decl is None:
                    continue
                inner = decl
            if inner.type in {"preproc_ifdef", "preproc_if", "preproc_elif", "preproc_else"}:
                visit_container(inner, parent_cls, depth)
                continue
            if inner.type in {"namespace_definition", "linkage_specification"} and depth == 0:
                body = inner.child_by_field_name("body")
                if body is not None:
                    visit_container(body, None, 0)
                continue
            if inner.type in {"class_specifier", "struct_specifier", "union_specifier"}:
                name_node = inner.child_by_field_name("name")
                body = inner.child_by_field_name("body")
                if name_node is None or body is None:
                    continue
                name = _node_text(source, name_node)
                def_spans.add((name_node.start_byte, name_node.end_byte))
                qname = f"{parent_cls}.{name}" if parent_cls else name
                defs.append(
                    SymbolDef(
                        name=name,
                        qualified_name=qname,
                        kind="class" if inner.type == "class_specifier" else "struct",
                        start_line=outer.start_point[0] + 1,
                        end_line=outer.end_point[0] + 1,
                        signature=_header_before_body(source, outer, body),
                        depth=depth,
                    )
                )
                if depth == 0:
                    visit_container(body, qname, 1)
            elif inner.type == "enum_specifier":
                name_node = inner.child_by_field_name("name")
                body = inner.child_by_field_name("body")
                if name_node is None or body is None:
                    continue
                name = _node_text(source, name_node)
                def_spans.add((name_node.start_byte, name_node.end_byte))
                qname = f"{parent_cls}.{name}" if parent_cls else name
                defs.append(
                    SymbolDef(
                        name=name,
                        qualified_name=qname,
                        kind="enum",
                        start_line=outer.start_point[0] + 1,
                        end_line=outer.end_point[0] + 1,
                        signature=_header_before_body(source, outer, body),
                        depth=depth,
                    )
                )
            elif inner.type == "function_definition":
                fn_decl, leaf = _unwrap_c_fn_declarator(inner.child_by_field_name("declarator"))
                if fn_decl is None or leaf is None:
                    continue
                short, qname, span = _c_cpp_leaf_names(source, leaf, parent_cls)
                if not short:
                    continue
                if span is not None:
                    def_spans.add(span)
                body = inner.child_by_field_name("body")
                defs.append(
                    SymbolDef(
                        name=short,
                        qualified_name=qname,
                        kind="method" if (parent_cls or "." in qname) else "function",
                        start_line=outer.start_point[0] + 1,
                        end_line=outer.end_point[0] + 1,
                        signature=_header_before_body(source, outer, body),
                        depth=depth,
                    )
                )
            elif inner.type in {"declaration", "field_declaration"}:
                decl_field = inner.child_by_field_name("declarator")
                fn_decl, leaf = _unwrap_c_fn_declarator(decl_field)
                if fn_decl is not None and leaf is not None:
                    short, qname, span = _c_cpp_leaf_names(source, leaf, parent_cls)
                    if short:
                        if span is not None:
                            def_spans.add(span)
                        defs.append(
                            SymbolDef(
                                name=short,
                                qualified_name=qname,
                                kind="method" if (parent_cls or "." in qname) else "function",
                                start_line=outer.start_point[0] + 1,
                                end_line=outer.end_point[0] + 1,
                                signature=_header_before_body(source, outer),
                                depth=depth,
                            )
                        )
            elif depth == 0 and inner.type == "type_definition":
                decl_field = inner.child_by_field_name("declarator")
                type_field = inner.child_by_field_name("type")
                ident = _first_ident_by_type(decl_field, "type_identifier") or _first_ident_node(decl_field)
                if ident is not None:
                    name = _node_text(source, ident)
                    def_spans.add((ident.start_byte, ident.end_byte))
                    body = type_field.child_by_field_name("body") if type_field is not None else None
                    sig = (
                        _cap_signature(f"typedef {type_field.type.removesuffix('_specifier')} {name}")
                        if body is not None
                        else _header_before_body(source, inner)
                    )
                    defs.append(
                        SymbolDef(
                            name=name,
                            qualified_name=name,
                            kind="type",
                            start_line=inner.start_point[0] + 1,
                            end_line=inner.end_point[0] + 1,
                            signature=sig,
                            depth=0,
                        )
                    )
                    if body is not None and type_field.type in {"struct_specifier", "class_specifier"}:
                        visit_container(body, name, 1)
            elif depth == 0 and inner.type == "alias_declaration":
                name_node = inner.child_by_field_name("name")
                if name_node is not None:
                    name = _node_text(source, name_node)
                    def_spans.add((name_node.start_byte, name_node.end_byte))
                    defs.append(
                        SymbolDef(
                            name=name,
                            qualified_name=name,
                            kind="type",
                            start_line=outer.start_point[0] + 1,
                            end_line=outer.end_point[0] + 1,
                            signature=_header_before_body(source, outer),
                            depth=0,
                        )
                    )
            elif depth == 0 and inner.type in {"preproc_def", "preproc_function_def"}:
                name_node = inner.child_by_field_name("name")
                val_node = inner.child_by_field_name("value")
                if name_node is None:
                    continue
                if inner.type == "preproc_def" and (val_node is None or not _node_text(source, val_node).strip()):
                    continue
                name = _node_text(source, name_node)
                def_spans.add((name_node.start_byte, name_node.end_byte))
                end_line = max(inner.start_point[0] + 1, inner.end_point[0] + (1 if inner.end_point[1] > 0 else 0))
                defs.append(
                    SymbolDef(
                        name=name,
                        qualified_name=name,
                        kind="function" if inner.type == "preproc_function_def" else "constant",
                        start_line=inner.start_point[0] + 1,
                        end_line=end_line,
                        signature=_header_before_body(source, inner),
                        depth=0,
                    )
                )

    visit_container(root_node, None, 0)
    return defs, def_spans


def _extract_bash(source: bytes, root_node) -> tuple[list[SymbolDef], set[tuple[int, int]]]:
    defs: list[SymbolDef] = []
    def_spans: set[tuple[int, int]] = set()
    for child in root_node.named_children:
        if child.type == "function_definition":
            name_node = child.child_by_field_name("name")
            if name_node is None:
                continue
            name = _node_text(source, name_node)
            def_spans.add((name_node.start_byte, name_node.end_byte))
            body = child.child_by_field_name("body")
            defs.append(
                SymbolDef(
                    name=name,
                    qualified_name=name,
                    kind="function",
                    start_line=child.start_point[0] + 1,
                    end_line=child.end_point[0] + 1,
                    signature=_header_before_body(source, child, body),
                    depth=0,
                )
            )
    return defs, def_spans


def _extract_references(
    source: bytes, root_node, lang_name: str, def_spans: set[tuple[int, int]]
) -> tuple[frozenset[str], dict[str, int]]:
    kw = KEYWORDS.get(lang_name, frozenset())
    counts: Counter[str] = Counter()
    is_bash = lang_name == "bash"
    ident_types = _IDENTIFIER_NODE_TYPES
    ident_match = _IDENT_RE.match
    cursor = root_node.walk()
    retracing = False
    while True:
        if not retracing:
            node = cursor.node
            if node.is_named:
                skip_children = False
                ntype = node.type
                if is_bash:
                    if ntype == "command_name" and node.named_child_count >= 1:
                        w = node.named_children[0]
                        if (
                            w.type == "word"
                            and w.end_byte - w.start_byte >= 2
                            and (w.start_byte, w.end_byte) not in def_spans
                        ):
                            tok = source[w.start_byte : w.end_byte].decode("utf-8", "replace")
                            if len(tok) >= 2 and tok not in kw and ident_match(tok):
                                counts[tok] += 1
                        skip_children = True
                    elif ntype == "variable_name" and (node.start_byte, node.end_byte) not in def_spans:
                        if node.end_byte - node.start_byte >= 2:
                            tok = source[node.start_byte : node.end_byte].decode("utf-8", "replace")
                            if len(tok) >= 2 and tok not in kw and ident_match(tok):
                                counts[tok] += 1
                        skip_children = True
                elif ntype in ident_types and (node.start_byte, node.end_byte) not in def_spans:
                    if node.end_byte - node.start_byte >= 2:
                        tok = source[node.start_byte : node.end_byte].decode("utf-8", "replace")
                        if len(tok) >= 2 and tok not in kw and ident_match(tok):
                            counts[tok] += 1
                            skip_children = True
                if not skip_children and cursor.goto_first_child():
                    continue
        if cursor.goto_next_sibling():
            retracing = False
        elif cursor.goto_parent():
            retracing = True
        else:
            break
    return frozenset(counts), dict(counts)


def parse_source_symbols(source: str | bytes, lang_name: str, *, filename: str = "<memory>") -> _CacheValue:
    """Parse AST symbol definitions and referenced identifier counts from source."""
    data = source.encode("utf-8") if isinstance(source, str) else source
    if b"\x00" in data:
        return (), frozenset(), {}
    ts_lang = _load_ts_language(lang_name)
    if ts_lang is None:
        if lang_name == "python":
            text = source if isinstance(source, str) else data.decode("utf-8", "replace")
            return _parse_python_ast_fallback(text, filename)
        return (), frozenset(), {}

    root = _get_ts_parser(lang_name, ts_lang).parse(data).root_node
    if lang_name == "python":
        defs, def_spans = _extract_python_ts(data, root)
    elif lang_name in {"javascript", "typescript", "tsx"}:
        defs, def_spans = _extract_js_ts(data, root)
    elif lang_name == "go":
        defs, def_spans = _extract_go(data, root)
    elif lang_name == "rust":
        defs, def_spans = _extract_rust(data, root)
    elif lang_name == "java":
        defs, def_spans = _extract_java(data, root)
    elif lang_name in {"c", "cpp"}:
        defs, def_spans = _extract_c_cpp(data, root)
    elif lang_name == "bash":
        defs, def_spans = _extract_bash(data, root)
    else:
        return (), frozenset(), {}

    refs, ref_counts = _extract_references(data, root, lang_name, def_spans)
    return tuple(defs), refs, ref_counts


def _cache_put_mem(key: _CacheKey, value: _CacheValue) -> None:
    with _CACHE_LOCK:
        _SYMBOL_CACHE[key] = value
        _SYMBOL_CACHE.move_to_end(key)
        while len(_SYMBOL_CACHE) > MAX_CACHE_FILES:
            _SYMBOL_CACHE.popitem(last=False)


def _backend_for(lang: str) -> str:
    return "ts" if _load_ts_language(lang) is not None else "ast"


def _parse_file_cached(path: Path) -> _CacheValue:
    lang = language_for_path(path)
    if lang is None:
        return (), frozenset(), {}
    resolved = path.resolve()
    try:
        st = resolved.stat()
    except OSError:
        return (), frozenset(), {}
    norm = os.path.normcase(str(resolved))
    key: _CacheKey = (norm, st.st_mtime_ns, st.st_size)
    with _CACHE_LOCK:
        cached = _SYMBOL_CACHE.get(key)
        if cached is not None:
            _SYMBOL_CACHE.move_to_end(key)
            return cached
    backend = _backend_for(lang)
    disk_hit = _disk_cache_get_many(((norm, st.st_mtime_ns, st.st_size, lang, backend),)).get(key)
    if disk_hit is not None:
        _cache_put_mem(key, disk_hit)
        return disk_hit
    try:
        data = resolved.read_bytes()
    except OSError:
        return (), frozenset(), {}
    if b"\x00" in data:
        return (), frozenset(), {}
    parsed = parse_source_symbols(data, lang, filename=str(resolved))
    _cache_put_mem(key, parsed)
    _disk_cache_put_many(((norm, st.st_mtime_ns, st.st_size, lang, backend, parsed),))
    return parsed


def parse_file_symbols(path: Path) -> tuple[tuple[SymbolDef, ...], frozenset[str]]:
    """Extract (defs, refs) for `path`, backed by the process-wide `(path, mtime_ns, size)` LRU cache."""
    defs, refs, _ = _parse_file_cached(path)
    return defs, refs


def _compile_layer_regex(patterns) -> re.Pattern[str] | None:
    try:
        return re.compile("|".join(f"(?:{p.regex.pattern})" for p in patterns))
    except re.error:
        return None


def _dir_prefix(directory: Path) -> str:
    raw = directory.as_posix().rstrip("/") + "/"
    return raw.casefold() if FOLD else raw


class _Ignore:
    """Layered .gitignore evaluation matching tools/search_worker.py."""

    def __init__(self, layers=()):
        self.layers = tuple(layers)

    def extend(self, directory: Path) -> _Ignore:
        try:
            text = (directory / ".gitignore").read_text(encoding="utf-8", errors="replace")
        except OSError:
            return self
        from pathspec import GitIgnoreSpec

        spec = GitIgnoreSpec.from_lines((text.casefold() if FOLD else text).splitlines())
        patterns = tuple(pattern for pattern in spec.patterns if pattern.include is not None)
        if not patterns:
            return self
        has_negation = any(not p.include for p in patterns)
        combined = _compile_layer_regex(patterns)
        layer = (_dir_prefix(directory), combined, has_negation, patterns)
        return _Ignore((*self.layers, layer))

    def ignored_posix(self, path_norm: str, is_dir: bool) -> bool:
        if not self.layers:
            return False
        target = f"{path_norm}/" if is_dir else path_norm
        result = False
        for base_prefix, combined, has_negation, patterns in self.layers:
            if not target.startswith(base_prefix):
                continue
            relative = target[len(base_prefix) :]
            if not relative or relative == "/":
                continue
            if combined is not None:
                if combined.fullmatch(relative) is None:
                    continue
                if not has_negation:
                    result = True
                    continue
            for pattern in reversed(patterns):
                if pattern.regex.fullmatch(relative):
                    result = pattern.include
                    break
        return result

    def ignored(self, path: Path, is_dir: bool) -> bool:
        if not self.layers:
            return False
        raw = path.as_posix()
        return self.ignored_posix(raw.casefold() if FOLD else raw, is_dir)


def _inside_worktrees(path: Path) -> bool:
    parts = path.parts
    return any(parts[i : i + 2] in WORKTREE_DIRS for i in range(len(parts) - 1))


def _initial_ignore(target_dir: Path, base: Path | None) -> _Ignore:
    ignore = _Ignore()
    if base is None or not target_dir.is_relative_to(base) or _inside_worktrees(target_dir):
        return ignore.extend(target_dir)
    parts = target_dir.relative_to(base).parts
    for depth in range(len(parts) + 1):
        ignore = ignore.extend(base.joinpath(*parts[:depth]))
    return ignore


def _is_non_binary_source(path: Path) -> bool:
    try:
        with path.open("rb") as stream:
            chunk = stream.read(8192)
    except OSError:
        return False
    return b"\x00" not in chunk


_RepoEntry = tuple[Path, str, int, int, str]


def _collect_repo_entries(
    target: Path,
    root: Path | None = None,
    *,
    allow_file: Callable[[Path], bool] | None = None,
    max_files: int = MAX_REPO_FILES,
    verify_binary: bool = True,
) -> list[_RepoEntry]:
    boundary = target.resolve()
    base = root.resolve() if root is not None else None
    if boundary.is_file():
        lang = language_for_path(boundary)
        if lang is None:
            return []
        if allow_file is not None and not allow_file(boundary):
            return []
        try:
            st = boundary.stat()
        except OSError:
            return []
        if st.st_size > MAX_FILE_BYTES:
            return []
        norm = os.path.normcase(str(boundary))
        if verify_binary:
            with _CACHE_LOCK:
                known = (norm, st.st_mtime_ns, st.st_size) in _SYMBOL_CACHE
            if not known and not _is_non_binary_source(boundary):
                return []
        return [(boundary, norm, st.st_mtime_ns, st.st_size, lang)]
    if not boundary.is_dir():
        raise FileNotFoundError(str(target))

    target_in_worktree = _inside_worktrees(boundary)
    boundary_posix = boundary.as_posix().rstrip("/")
    boundary_norm = boundary_posix.casefold() if FOLD else boundary_posix
    rel_prefix_len = len(boundary_posix) + 1
    candidates: list[tuple[int, str, Path, str, int, str]] = []
    stack: list[tuple[Path, str, str, _Ignore, bool]] = [
        (boundary, boundary_posix, boundary_norm, _initial_ignore(boundary, base), True)
    ]

    while stack:
        current, cur_posix, cur_norm, ignore, ignore_loaded = stack.pop()
        try:
            with os.scandir(current) as it:
                entries = list(it)
        except OSError:
            continue

        if not ignore_loaded:
            for entry in entries:
                if entry.name == ".gitignore":
                    ignore = ignore.extend(current)
                    break

        cur_is_tool_meta = not target_in_worktree and current.name in {".mosscode", ".claude"}
        sub_dirs: list[tuple[str, os.DirEntry[str]]] = []
        sub_files: list[tuple[str, os.DirEntry[str], str]] = []

        for entry in entries:
            name = entry.name
            try:
                is_sym = entry.is_symlink()
                is_junc = (not is_sym) and hasattr(entry, "is_junction") and entry.is_junction()
                if is_junc:
                    continue
                if is_sym:
                    if entry.is_dir(follow_symlinks=True):
                        continue
                    ext = os.path.splitext(name)[1].lower()
                    lang = SUPPORTED_EXTENSIONS.get(ext)
                    if lang is not None:
                        sub_files.append((name, entry, lang))
                    continue
                if entry.is_dir(follow_symlinks=False):
                    if name in SKIP_DIRS or (cur_is_tool_meta and name == "worktrees"):
                        continue
                    sub_dirs.append((name, entry))
                    continue
            except OSError:
                continue
            ext = os.path.splitext(name)[1].lower()
            lang = SUPPORTED_EXTENSIONS.get(ext)
            if lang is not None:
                sub_files.append((name, entry, lang))

        sub_dirs.sort(key=lambda pair: pair[0], reverse=True)
        for name, entry in sub_dirs:
            name_folded = name.casefold() if FOLD else name
            sub_norm = f"{cur_norm}/{name_folded}"
            if ignore.ignored_posix(sub_norm, True):
                continue
            stack.append((Path(entry.path), f"{cur_posix}/{name}", sub_norm, ignore, False))

        sub_files.sort(key=lambda triple: triple[0])
        for name, entry, lang in sub_files:
            name_folded = name.casefold() if FOLD else name
            file_norm_posix = f"{cur_norm}/{name_folded}"
            if ignore.ignored_posix(file_norm_posix, False):
                continue
            try:
                if entry.is_symlink():
                    resolved_file = Path(entry.path).resolve()
                    if not inside(boundary, resolved_file) or not resolved_file.is_file():
                        continue
                    st = resolved_file.stat()
                    rel_key = resolved_file.relative_to(boundary).as_posix()
                else:
                    resolved_file = Path(entry.path)
                    st = entry.stat(follow_symlinks=False)
                    rel_key = f"{cur_posix}/{name}"[rel_prefix_len:]
                if allow_file is not None and not allow_file(resolved_file):
                    continue
            except (OSError, RuntimeError):
                continue
            if st.st_size > MAX_FILE_BYTES:
                continue
            norm_path = os.path.normcase(str(resolved_file))
            candidates.append((st.st_mtime_ns, rel_key, resolved_file, norm_path, st.st_size, lang))

    if len(candidates) > max_files:
        candidates.sort(key=lambda item: (-item[0], item[1]))
        need_binary_check = True
    else:
        candidates.sort(key=lambda item: item[1])
        need_binary_check = verify_binary

    selected: list[_RepoEntry] = []
    if need_binary_check:
        with _CACHE_LOCK:
            cached_keys = set(_SYMBOL_CACHE.keys())
        for mtime_ns, _, resolved_file, norm_path, size, lang in candidates:
            if len(selected) >= max_files:
                break
            if (norm_path, mtime_ns, size) in cached_keys or _is_non_binary_source(resolved_file):
                selected.append((resolved_file, norm_path, mtime_ns, size, lang))
    else:
        for mtime_ns, _, resolved_file, norm_path, size, lang in candidates[:max_files]:
            selected.append((resolved_file, norm_path, mtime_ns, size, lang))
    return selected


def collect_repo_files(
    target: Path,
    root: Path | None = None,
    *,
    allow_file: Callable[[Path], bool] | None = None,
    max_files: int = MAX_REPO_FILES,
) -> list[Path]:
    """Discover supported code files under `target`, honoring `.gitignore`, size/binary caps, and `allow_file`."""
    return [entry[0] for entry in _collect_repo_entries(target, root, allow_file=allow_file, max_files=max_files)]


@functools.lru_cache(maxsize=8192)
def _subtokens(identifier: str) -> frozenset[str]:
    expanded = _CAMEL_BOUNDARY_2.sub(r"\1_\2", _CAMEL_BOUNDARY_1.sub(r"\1_\2", identifier))
    return frozenset(part.lower() for part in expanded.split("_") if len(part) >= 2)


def tokenize_query(query: str) -> tuple[frozenset[str], frozenset[str]]:
    """Return `(exact_lower_tokens, subtokens)` extracted from `query`."""
    exact: set[str] = set()
    subs: set[str] = set()
    for match in _QUERY_TOKEN_RE.finditer(query):
        tok = match.group(0)
        low = tok.lower()
        if len(low) < 2 or low in _QUERY_STOPWORDS:
            continue
        exact.add(low)
        for sub_tok in _subtokens(tok):
            if sub_tok not in _QUERY_STOPWORDS:
                subs.add(sub_tok)
    return frozenset(exact), frozenset(subs | exact)


def _is_specific_symbol(sym: str) -> bool:
    return ("_" in sym or any(c.isupper() for c in sym[1:]) or len(sym) >= 8) and not sym.startswith("_")


def _ppr_indexed(
    n: int,
    in_srcs: list[list[int]],
    in_weights: list[list[float]],
    dangling: Sequence[int],
    pers_raw: list[float],
    *,
    alpha: float = PAGERANK_ALPHA,
    max_iter: int = PAGERANK_MAX_ITER,
    tol: float = PAGERANK_TOL,
) -> list[float]:
    if n == 0:
        return []
    if n == 1:
        return [1.0]
    pers_sum = sum(pers_raw)
    if pers_sum <= 0.0 or not math.isfinite(pers_sum):
        inv_n = 1.0 / n
        pers = [inv_n] * n
    else:
        inv_sum = 1.0 / pers_sum
        pers = [v * inv_sum for v in pers_raw]
    in_graph = [(pers[i], tuple(in_srcs[i]), tuple(in_weights[i])) for i in range(n)]
    dangling_tuple = tuple(dangling)
    sumprod = math.sumprod
    rank = list(pers)
    teleport_scale = 1.0 - alpha
    for _ in range(max_iter):
        get = rank.__getitem__
        if dangling_tuple:
            dangling_mass = sum(map(get, dangling_tuple))
            base_factor = teleport_scale + alpha * dangling_mass
        else:
            base_factor = teleport_scale
        nxt = [base_factor * p + (sumprod(map(get, us), ws) if us else 0.0) for p, us, ws in in_graph]
        diff = sum(map(abs, map(sub, nxt, rank)))
        rank = nxt
        if diff < tol:
            break
    return rank


def personalized_pagerank(
    nodes: Sequence[str],
    edges: Mapping[str, Mapping[str, float]],
    personalization: Mapping[str, float],
    *,
    alpha: float = PAGERANK_ALPHA,
    max_iter: int = PAGERANK_MAX_ITER,
    tol: float = PAGERANK_TOL,
) -> dict[str, float]:
    """Sparse power-iteration Personalized PageRank with dangling-node mass redistribution."""
    node_list = list(dict.fromkeys(nodes))
    n = len(node_list)
    if n == 0:
        return {}
    if n == 1:
        return {node_list[0]: 1.0}

    idx_of = {u: i for i, u in enumerate(node_list)}
    pers_raw = [max(0.0, float(personalization.get(u, 0.0))) for u in node_list]

    in_srcs: list[list[int]] = [[] for _ in range(n)]
    in_weights: list[list[float]] = [[] for _ in range(n)]
    dangling: list[int] = []
    for u_idx, u in enumerate(node_list):
        raw_targets = edges.get(u)
        if not raw_targets:
            dangling.append(u_idx)
            continue
        valid: list[tuple[int, float]] = []
        total_w = 0.0
        for v, w in raw_targets.items():
            if v == u:
                continue
            v_idx = idx_of.get(v)
            if v_idx is None:
                continue
            fw = float(w)
            if fw > 0.0 and math.isfinite(fw):
                valid.append((v_idx, fw))
                total_w += fw
        if total_w <= 0.0:
            dangling.append(u_idx)
        else:
            scale = alpha / total_w
            for v_idx, fw in valid:
                in_srcs[v_idx].append(u_idx)
                in_weights[v_idx].append(fw * scale)

    rank = _ppr_indexed(n, in_srcs, in_weights, dangling, pers_raw, alpha=alpha, max_iter=max_iter, tol=tol)
    return {node_list[i]: rank[i] for i in range(n)}


def _resolve_focus_keys(
    focus_files: Sequence[str],
    root: Path,
    target: Path,
    indexed_by_norm: Mapping[str, str],
    indexed_keys: Sequence[str],
) -> set[str]:
    matched: set[str] = set()
    for item in focus_files:
        cleaned = item.strip()
        if not cleaned:
            continue
        for anchor in (root, target):
            try:
                cand = (Path(cleaned) if Path(cleaned).is_absolute() else anchor / cleaned).resolve()
            except (OSError, RuntimeError):
                continue
            hit = indexed_by_norm.get(os.path.normcase(str(cand)))
            if hit is not None:
                matched.add(hit)
                break
        else:
            norm_suffix = cleaned.replace("\\", "/").lstrip("./")
            if FOLD:
                norm_suffix = norm_suffix.casefold()
            suffix_hits = [
                k
                for k in indexed_keys
                if (k.casefold() if FOLD else k) == norm_suffix
                or (k.casefold() if FOLD else k).endswith("/" + norm_suffix)
            ]
            if len(suffix_hits) == 1:
                matched.add(suffix_hits[0])
    return matched


def format_file_outline(symbols: Sequence[SymbolDef], *, max_bytes: int | None = None) -> tuple[list[str], int]:
    """Format `[Lstart-Lend] signature` lines for a single file's symbols."""
    lines: list[str] = []
    used = 0
    for sym in symbols:
        indent = "  " * sym.depth
        line = f"{indent}[L{sym.start_line}-L{sym.end_line}] {sym.signature}"
        cost = len(line.encode("utf-8")) + 1
        if max_bytes is not None and lines and used + cost > max_bytes:
            break
        lines.append(line)
        used += cost
    return lines, len(lines)


def build_repo_map(
    root: Path,
    target: Path | None = None,
    *,
    focus_files: Sequence[str] = (),
    query: str = "",
    max_tokens: int = 2000,
    allow_file: Callable[[Path], bool] | None = None,
) -> RepoMapResult:
    """Build a token-budgeted repository structural map ranked via Personalized PageRank."""
    root_resolved = root.resolve()
    target_resolved = (target or root).resolve()
    discovered = _collect_repo_entries(target_resolved, root_resolved, allow_file=allow_file, verify_binary=False)
    if not discovered:
        msg = "未找到可索引的代码文件。"
        return RepoMapResult(msg, 0, 0, 0, 0, estimate_text(msg), False)

    parsed_by_key: dict[_CacheKey, _CacheValue] = {}
    missing_entries: list[tuple[Path, str, int, int, str, str]] = []
    backend_cache: dict[str, str] = {}
    with _CACHE_LOCK:
        for path, norm, mtime_ns, size, lang in discovered:
            key: _CacheKey = (norm, mtime_ns, size)
            cached = _SYMBOL_CACHE.get(key)
            if cached is not None:
                _SYMBOL_CACHE.move_to_end(key)
                parsed_by_key[key] = cached
            else:
                backend = backend_cache.get(lang)
                if backend is None:
                    backend = _backend_for(lang)
                    backend_cache[lang] = backend
                missing_entries.append((path, norm, mtime_ns, size, lang, backend))

    if missing_entries:
        disk_hits = _disk_cache_get_many([(n, m, s, lang, b) for _, n, m, s, lang, b in missing_entries])
        newly_parsed_disk: list[tuple[str, int, int, str, str, _CacheValue]] = []
        newly_parsed_mem: list[tuple[_CacheKey, _CacheValue]] = []
        for path, norm, mtime_ns, size, lang, backend in missing_entries:
            key = (norm, mtime_ns, size)
            hit = disk_hits.get(key)
            if hit is not None:
                parsed_by_key[key] = hit
                newly_parsed_mem.append((key, hit))
                continue
            try:
                data = path.read_bytes()
            except OSError:
                continue
            if b"\x00" in data:
                continue
            parsed = parse_source_symbols(data, lang, filename=str(path))
            parsed_by_key[key] = parsed
            newly_parsed_mem.append((key, parsed))
            newly_parsed_disk.append((norm, mtime_ns, size, lang, backend, parsed))
        if newly_parsed_mem:
            with _CACHE_LOCK:
                for key, val in newly_parsed_mem:
                    _SYMBOL_CACHE[key] = val
                    _SYMBOL_CACHE.move_to_end(key)
                while len(_SYMBOL_CACHE) > MAX_CACHE_FILES:
                    _SYMBOL_CACHE.popitem(last=False)
        if newly_parsed_disk:
            _disk_cache_put_many(newly_parsed_disk)

    file_defs: dict[str, tuple[SymbolDef, ...]] = {}
    file_ref_counts: list[dict[str, int]] = []
    all_files: list[str] = []
    indexed_by_norm: dict[str, str] = {}
    defines: dict[str, list[int]] = defaultdict(list)

    root_prefix = root_resolved.as_posix().rstrip("/") + "/"
    target_prefix = target_resolved.as_posix().rstrip("/") + "/"
    root_prefix_fold = root_prefix.casefold() if FOLD else root_prefix
    target_prefix_fold = target_prefix.casefold() if FOLD else target_prefix
    root_prefix_len = len(root_prefix)
    target_prefix_len = len(target_prefix)

    for path, norm, mtime_ns, size, _ in discovered:
        entry_val = parsed_by_key.get((norm, mtime_ns, size))
        if entry_val is None:
            continue
        p_posix = str(path).replace("\\", "/") if os.sep == "\\" else str(path)
        p_cmp = p_posix.casefold() if FOLD else p_posix
        if p_cmp.startswith(root_prefix_fold):
            rel = p_posix[root_prefix_len:]
        elif p_cmp.startswith(target_prefix_fold):
            rel = p_posix[target_prefix_len:]
        else:
            rel = p_posix
        f_idx = len(all_files)
        all_files.append(rel)
        indexed_by_norm[norm] = rel
        defs, _, ref_counts = entry_val
        file_defs[rel] = defs
        file_ref_counts.append(ref_counts)
        seen_names: set[str] = set()
        for sym in defs:
            if sym.name and sym.name not in seen_names:
                seen_names.add(sym.name)
                defines[sym.name].append(f_idx)

    if not all_files:
        msg = "未找到可索引的代码文件。"
        return RepoMapResult(msg, 0, 0, 0, 0, estimate_text(msg), False)

    n_files = len(all_files)
    total_symbols = sum(len(v) for v in file_defs.values())
    if total_symbols == 0:
        msg = f"已扫描 {n_files} 个代码文件，未提取到顶层符号定义。"
        return RepoMapResult(msg, n_files, 0, 0, 0, estimate_text(msg), False)

    exact_q, all_q = tokenize_query(query)
    focus_set = _resolve_focus_keys(focus_files, root_resolved, target_resolved, indexed_by_norm, all_files)

    sym_base_weights: dict[str, float] = {}
    in_srcs: list[list[int]] = [[] for _ in range(n_files)]
    in_weights: list[list[float]] = [[] for _ in range(n_files)]
    dangling: list[int] = []
    out_totals: list[float] = [0.0] * n_files
    src_sym_flows: list[list[tuple[str, float, bool]]] = [[] for _ in range(n_files)]
    sqrt = math.sqrt

    for src_idx, ref_counts in enumerate(file_ref_counts):
        src_edges: dict[int, float] = {}
        matched_syms = src_sym_flows[src_idx]
        for sym, count in ref_counts.items():
            definers = defines.get(sym)
            if not definers:
                continue
            if len(definers) == 1 and definers[0] == src_idx:
                continue
            base_w = sym_base_weights.get(sym)
            if base_w is None:
                base_w = 1.0
                if all_q and len(sym) >= 2 and (sym.lower() in all_q or not all_q.isdisjoint(_subtokens(sym))):
                    base_w *= 10.0
                if _is_specific_symbol(sym):
                    base_w *= 10.0
                if sym.startswith("_"):
                    base_w *= 0.1
                if len(definers) > 5:
                    base_w *= 1.0 / sqrt(len(definers))
                sym_base_weights[sym] = base_w
            w = base_w if count <= 1 else base_w * sqrt(count)
            has_self = False
            for dst_idx in definers:
                if dst_idx != src_idx:
                    src_edges[dst_idx] = src_edges.get(dst_idx, 0.0) + w
                else:
                    has_self = True
            matched_syms.append((sym, w, has_self))
        total_w = sum(src_edges.values())
        if total_w <= 0.0:
            dangling.append(src_idx)
        else:
            out_totals[src_idx] = total_w
            scale = PAGERANK_ALPHA / total_w
            for dst_idx, ew in src_edges.items():
                in_srcs[dst_idx].append(src_idx)
                in_weights[dst_idx].append(ew * scale)

    q_len = len(all_q)
    pers_raw: list[float] = []
    for rel in all_files:
        score = 1.0
        if rel in focus_set:
            score += 50.0
        if all_q:
            stem = rel.rsplit("/", 1)[-1].rsplit(".", 1)[0]
            matched_q: set[str] = set()
            stem_low = stem.lower()
            if stem_low in all_q:
                matched_q.add(stem_low)
            if len(matched_q) < q_len:
                matched_q.update(all_q.intersection(_subtokens(stem)))
            if len(matched_q) < q_len:
                for s in file_defs[rel]:
                    s_low = s.name.lower()
                    if s_low in all_q:
                        matched_q.add(s_low)
                    if len(matched_q) < q_len:
                        matched_q.update(all_q.intersection(_subtokens(s.name)))
                    if len(matched_q) == q_len:
                        break
            if matched_q:
                score += 10.0 * len(matched_q)
        pers_raw.append(score)

    rank_list = _ppr_indexed(n_files, in_srcs, in_weights, dangling, pers_raw)
    file_rank = {all_files[i]: rank_list[i] for i in range(n_files)}

    total_sym_flow: dict[str, float] = defaultdict(float)
    self_sym_flow: dict[tuple[int, str], float] = {}
    for src_idx in range(n_files):
        out_total = out_totals[src_idx]
        if out_total <= 0.0:
            continue
        src_flow = PAGERANK_ALPHA * rank_list[src_idx] / out_total
        for sym_name, w, has_self in src_sym_flows[src_idx]:
            flow = src_flow * w
            total_sym_flow[sym_name] += flow
            if has_self:
                self_sym_flow[(src_idx, sym_name)] = flow

    parent_index: dict[tuple[str, int], int] = {}
    scored_symbols: list[tuple[float, float, int, str, int]] = []

    for f_idx, rel in enumerate(all_files):
        defs = file_defs[rel]
        if not defs:
            continue
        f_rank = rank_list[f_idx]
        base_sym_rank = f_rank / sqrt(len(defs))
        last_top_idx: int | None = None
        for idx, sym in enumerate(defs):
            if sym.depth == 0:
                last_top_idx = idx
            elif last_top_idx is not None:
                parent_index[(rel, idx)] = last_top_idx

            inbound = total_sym_flow.get(sym.name, 0.0)
            if inbound:
                self_f = self_sym_flow.get((f_idx, sym.name))
                if self_f:
                    inbound -= self_f
            s_score = base_sym_rank + inbound
            if all_q:
                sym_low = sym.name.lower()
                qname_low = sym.qualified_name.lower()
                if sym_low in exact_q or qname_low in exact_q:
                    s_score *= 8.0
                elif sym_low in all_q or not all_q.isdisjoint(_subtokens(sym.name)):
                    s_score *= 3.0
            if sym.name.startswith("_") and sym.name != "__init__":
                s_score *= 0.5
            scored_symbols.append((s_score, f_rank, -sym.start_line, rel, idx))

    scored_symbols.sort(reverse=True)
    file_order = sorted(all_files, key=lambda f: (-file_rank.get(f, 0.0), f))
    formatted_lines = {
        rel: tuple(f"{'  ' * (sym.depth + 1)}[L{sym.start_line}-L{sym.end_line}] {sym.signature}" for sym in defs)
        for rel, defs in file_defs.items()
    }

    def render_prefix(count: int, *, with_footer: bool) -> tuple[str, int, int]:
        chosen_by_file: dict[str, set[int]] = defaultdict(set)
        for _, _, _, rel, idx in scored_symbols[:count]:
            chosen_by_file[rel].add(idx)
            p_idx = parent_index.get((rel, idx))
            if p_idx is not None:
                chosen_by_file[rel].add(p_idx)

        blocks: list[str] = []
        shown_syms = 0
        shown_files = 0
        for rel in file_order:
            indices = chosen_by_file.get(rel)
            if not indices:
                continue
            shown_files += 1
            sym_lines = formatted_lines[rel]
            shown_syms += len(indices)
            lines = [f"{rel}:", *(sym_lines[idx] for idx in sorted(indices))]
            blocks.append("\n".join(lines))
        body = "\n\n".join(blocks)
        if with_footer:
            footer = f"\n\n（共索引 {len(all_files)} 个文件、{total_symbols} 个符号；当前预算展示 {shown_files} 个文件、{shown_syms} 个高相关符号）"
            body = body + footer if body else footer.lstrip()
        return body, shown_files, shown_syms

    total_chars = sum(len(rel) + 2 + sum(len(line) + 1 for line in lines) for rel, lines in formatted_lines.items())
    if (total_chars >> 2) <= max_tokens:
        full_text, full_files, full_syms = render_prefix(len(scored_symbols), with_footer=False)
        full_tokens = estimate_text(full_text)
        if full_tokens <= max_tokens:
            return RepoMapResult(full_text, len(all_files), full_files, total_symbols, full_syms, full_tokens, False)

    lo, hi = 1, len(scored_symbols) - 1
    best: tuple[str, int, int, int] | None = None
    while lo <= hi:
        mid = (lo + hi) // 2
        candidate_text, f_cnt, s_cnt = render_prefix(mid, with_footer=True)
        tok_cnt = estimate_text(candidate_text)
        if tok_cnt <= max_tokens:
            best = (candidate_text, f_cnt, s_cnt, tok_cnt)
            lo = mid + 1
        else:
            hi = mid - 1

    if best is not None:
        text, f_cnt, s_cnt, tok_cnt = best
        return RepoMapResult(text, len(all_files), f_cnt, total_symbols, s_cnt, tok_cnt, True)

    minimal_text, f_cnt, s_cnt = render_prefix(1, with_footer=False)
    while len(minimal_text) > 32 and estimate_text(minimal_text) > max_tokens:
        minimal_text = minimal_text[: len(minimal_text) - 16].rstrip() + "…"
    return RepoMapResult(minimal_text, len(all_files), f_cnt, total_symbols, s_cnt, estimate_text(minimal_text), True)
