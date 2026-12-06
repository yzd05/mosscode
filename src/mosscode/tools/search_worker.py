"""Fallback search without ripgrep, isolated so regex/search can be timed out.

Output mirrors the ripgrep invocations in search.py: relative paths for glob,
`--json` match/context events for grep content, `path NUL count` for counts.
"""

import fnmatch
import json
import os
import re
import sys
from collections import deque
from pathlib import Path

SKIP_DIRS = frozenset({".git", ".venv", "venv", "node_modules", "__pycache__"})
FOLD = os.name == "nt"


def expand_braces(pattern):
    """Expand `{a,b}` alternatives (nested too) like rg globs; unbalanced braces stay literal."""
    depth, start = 0, None
    for index, char in enumerate(pattern):
        if char == "{":
            if depth == 0:
                start = index
            depth += 1
        elif char == "}" and depth:
            depth -= 1
            if depth:
                continue
            body, rest = pattern[start + 1 : index], pattern[index + 1 :]
            alternatives, level, last = [], 0, 0
            for position, inner in enumerate(body):
                if inner == "{":
                    level += 1
                elif inner == "}":
                    level -= 1
                elif inner == "," and level == 0:
                    alternatives.append(body[last:position])
                    last = position + 1
            if not alternatives:
                return [
                    pattern[:start] + "{" + inner + "}" + tail
                    for inner in expand_braces(body)
                    for tail in expand_braces(rest)
                ]
            alternatives.append(body[last:])
            return list(
                dict.fromkeys(
                    expanded
                    for alternative in alternatives
                    for expanded in expand_braces(pattern[:start] + alternative + rest)
                )
            )
    if depth:
        return [pattern[: start + 1] + tail for tail in expand_braces(pattern[start + 1 :])]
    return [pattern]


def matches(path, pattern):
    parts = path.replace("\\", "/").split("/")
    patterns = pattern.replace("\\", "/").split("/")

    def match(index, position):
        if position == len(patterns):
            return index == len(parts)
        if patterns[position] == "**":
            return match(index, position + 1) or (index < len(parts) and match(index + 1, position))
        return (
            index < len(parts)
            and fnmatch.fnmatchcase(parts[index], patterns[position])
            and match(index + 1, position + 1)
        )

    return match(0, 0)


def _compile_layer_regex(patterns) -> re.Pattern[str] | None:
    try:
        return re.compile("|".join(f"(?:{p.regex.pattern})" for p in patterns))
    except re.error:
        return None


def _dir_prefix(directory: Path) -> str:
    raw = directory.as_posix().rstrip("/") + "/"
    return raw.casefold() if FOLD else raw


class Ignore:
    """The .gitignore files from the outermost directory in; pathspec parses git's pattern syntax.

    The last pattern matching a path decides, so a deeper .gitignore overrides an outer one, as in git.
    Only matches of the whole path count: pathspec's patterns also match everything under a matched
    directory, but the walk never enters an ignored directory, and a search started inside one still
    sees its files, like ripgrep.
    """

    def __init__(self, layers=()):
        self.layers = tuple(layers)

    def extend(self, directory: Path) -> "Ignore":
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
        return Ignore((*self.layers, (_dir_prefix(directory), combined, has_negation, patterns)))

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


def initial_ignore(root: Path, base: Path | None) -> Ignore:
    """Ignore files from the project root down to the search root (inclusive)."""
    ignore = Ignore()
    if base is None or not root.is_relative_to(base):
        return ignore.extend(root)
    parts = root.relative_to(base).parts
    for depth in range(len(parts) + 1):
        ignore = ignore.extend(base.joinpath(*parts[:depth]))
    return ignore


def files(root: Path, base: Path | None):
    if root.is_file():
        yield root
        return
    if not root.is_dir():
        raise FileNotFoundError()
    boundary = root.resolve()
    root_posix = root.as_posix().rstrip("/")
    root_norm = root_posix.casefold() if FOLD else root_posix
    stack: list[tuple[Path, str, str, Ignore, bool]] = [(root, root_posix, root_norm, initial_ignore(root, base), True)]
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
        cur_is_tool_meta = current.name in {".mosscode", ".claude"}
        sub_dirs: list[tuple[Path, str, str]] = []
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
                    name_folded = name.casefold() if FOLD else name
                    if ignore.ignored_posix(f"{cur_norm}/{name_folded}", False):
                        continue
                    path = Path(entry.path)
                    try:
                        if path.resolve().is_relative_to(boundary):
                            yield path
                    except (OSError, RuntimeError):
                        continue
                    continue
                if entry.is_dir(follow_symlinks=False):
                    if name in SKIP_DIRS or (cur_is_tool_meta and name == "worktrees"):
                        continue
                    name_folded = name.casefold() if FOLD else name
                    sub_norm = f"{cur_norm}/{name_folded}"
                    if ignore.ignored_posix(sub_norm, True):
                        continue
                    sub_dirs.append((Path(entry.path), f"{cur_posix}/{name}", sub_norm))
                    continue
            except OSError:
                continue
            name_folded = name.casefold() if FOLD else name
            if ignore.ignored_posix(f"{cur_norm}/{name_folded}", False):
                continue
            yield Path(entry.path)
        for sub_path, sub_posix, sub_norm in reversed(sub_dirs):
            stack.append((sub_path, sub_posix, sub_norm, ignore, False))


def grep_file(path, expression, context):
    """Yield (kind, line_number, text) like rg --json match/context events."""
    before = deque(maxlen=context)
    after = 0
    with path.open(encoding="utf-8") as stream:
        for number, line in enumerate(stream, 1):
            if "\0" in line:
                return
            if expression.search(line):
                yield from (("context", n, text) for n, text in before)
                before.clear()
                yield "match", number, line
                after = context
            elif after:
                yield "context", number, line
                after -= 1
            elif context:
                before.append((number, line))


def main():
    mode, arguments = sys.argv[1], json.loads(sys.argv[2])
    root = Path(arguments["path"])
    base = Path(arguments["base"]) if arguments.get("base") else None
    flags = re.IGNORECASE if arguments.get("ignore_case") else 0
    expression = re.compile(arguments["pattern"], flags) if mode != "glob" else None
    pattern = arguments["pattern"] if mode == "glob" else arguments.get("glob")
    patterns = expand_braces(pattern) if pattern else []
    for path in files(root, base):
        relative = path.name if root.is_file() else path.relative_to(root).as_posix()
        if patterns and not any(
            matches(relative, item) or ("/" not in item and fnmatch.fnmatchcase(path.name, item)) for item in patterns
        ):
            continue
        if mode == "glob":
            print(relative, flush=True)
            continue
        try:
            if mode == "count":
                count = sum(1 for kind, _, _ in grep_file(path, expression, 0) if kind == "match")
                if count:
                    sys.stdout.write(f"{path}\0{count}\n")
                    sys.stdout.flush()
                continue
            for kind, number, line in grep_file(path, expression, arguments.get("context", 0)):
                print(
                    json.dumps(
                        {
                            "type": kind,
                            "data": {"path": {"text": str(path)}, "line_number": number, "lines": {"text": line}},
                        },
                        ensure_ascii=False,
                    ),
                    flush=True,
                )
        except (UnicodeError, PermissionError, IsADirectoryError):
            continue


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        main()
    except (ValueError, OSError, re.error) as exc:
        print(type(exc).__name__, file=sys.stderr)
        raise SystemExit(2) from None
