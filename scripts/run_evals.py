"""Evaluation harness: fixed coding tasks run in isolated workspaces, each judged in a rebuilt offline environment.

A task is a folder in evals/tasks: task.toml (category, prompt, optional allowed_paths / allow_test_changes),
repo/ (the project the agent works in), check/ (hidden verification tests never placed in the agent's workspace)
and solution/ (a reference fix; tests/test_evals.py uses it to prove every check fails on the untouched project
and passes once fixed). Product headless assembly (`runtime_factory.assemble_headless_runtime`) is shared directly
with isolated settings, an isolated home, a minimal allowlisted child environment and offline verification.
Output is redacted outcomes, digests, token counts and timings: never raw prompts, source code, tool arguments,
credentials or hidden test bodies.
"""

from __future__ import annotations

import argparse
import ast
import asyncio
import fnmatch
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import tomllib
from collections import Counter
from contextlib import aclosing
from contextvars import ContextVar
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from time import monotonic
from typing import Any
from urllib.parse import urlsplit

from pydantic import ValidationError

from mosscode.agent import ProgressDecision
from mosscode.cli import _turns
from mosscode.command_env import use_command_env
from mosscode.config import (
    DEFAULT_RUNTIME_PRESET,
    LOCAL_SMALL_PRESET,
    RUNTIME_PRESETS,
    ConfigError,
    ProviderConfig,
    Settings,
    find_config,
    is_loopback_url,
    load_settings,
    validate_runtime_preset,
)
from mosscode.expert import MAX_OUTPUT as EXPERT_MAX_OUTPUT
from mosscode.expert import (
    MAX_QUESTION_BYTES,
    Consultation,
    advice_handoff,
    applied_handoff,
    apply_patch,
    ask_expert,
    build_failure_draft,
    expand_draft_mentions,
    rollback_patch,
)
from mosscode.expert import prepare as prepare_consultation
from mosscode.failure_evidence import extract_failure_evidence
from mosscode.limits import RunBudget
from mosscode.messages import Completed, ProviderError, Retrying, RunStopped, ToolProgress
from mosscode.permissions import MODES
from mosscode.providers import create_provider
from mosscode.redaction import redact
from mosscode.runtime_factory import (
    HeadlessRuntime,
    assemble_headless_runtime,
    isolated_eval_settings,
    runtime_contract_digest,
)
from mosscode.tool_core import ToolFailure
from mosscode.tools.process import run_process
from mosscode.usage import cache_hit_rate
from mosscode.user_command import OUTPUT_HEAD, OUTPUT_TAIL, CommandRun, command_message

TASKS = Path(__file__).resolve().parents[1] / "evals" / "tasks"
CATEGORIES = ("bugfix", "feature", "refactor")
CHECK_TIMEOUT = 120.0
RUNNER_VERSION = "isolated-v3"
TASK_KEYS = frozenset({"category", "prompt", "allowed_paths", "allow_test_changes", "visible_check"})
DEFAULT_HANDBACK_REQUESTS = 8
SNIPPET_RADIUS = 30
MAX_SNIPPETS = 6
TRUNCATION_REASONS = frozenset({"max_tokens", "length"})

EVAL_ENV_ALLOWLIST: tuple[str, ...] = (
    "PATH",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "TERM",
    "TZ",
    "SYSTEMROOT",
    "SYSTEMDRIVE",
    "WINDIR",
    "COMSPEC",
    "PATHEXT",
    "OS",
    "NUMBER_OF_PROCESSORS",
    "PROCESSOR_ARCHITECTURE",
    "PROGRAMFILES",
    "PROGRAMFILES(X86)",
    "PROGRAMW6432",
    "COMMONPROGRAMFILES",
    "COMMONPROGRAMFILES(X86)",
    "COMMONPROGRAMW6432",
    "MSYSTEM",
)

PROTECTED_CONFIG_NAMES = frozenset(
    {
        "pytest.ini",
        ".pytest.ini",
        "conftest.py",
        "pyproject.toml",
        "setup.cfg",
        "tox.ini",
        "sitecustomize.py",
        "usercustomize.py",
    }
)

IGNORED_DIRS = frozenset({".git", ".venv", "__pycache__", ".pytest_cache"})

_NETGUARD_SOURCE = """\
import errno
import os
import socket
import sys
import threading

_GUARD_DIR = os.path.normcase(os.path.abspath(os.path.dirname(__file__)))
sys.path[:] = [
    entry for entry in sys.path if os.path.normcase(os.path.abspath(entry or ".")) != _GUARD_DIR
]

_LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}
_STATE = threading.local()
_BOUND_PORTS = set()
_ORIG_BIND = socket.socket.bind
_ORIG_CONNECT = socket.socket.connect
_ORIG_CONNECT_EX = socket.socket.connect_ex
_ORIG_GETADDRINFO = socket.getaddrinfo
_ORIG_SOCKETPAIR = getattr(socket, "socketpair", None)
_INET_FAMILIES = {
    fam for fam in (getattr(socket, "AF_INET", None), getattr(socket, "AF_INET6", None)) if fam is not None
}


def _blocked(*_args, **_kwargs):
    raise OSError(errno.ENETUNREACH, "Isolated evaluation disables external network access")


def _host_port(address):
    if isinstance(address, tuple) and len(address) >= 2:
        return str(address[0]).strip().lower(), address[1]
    return None, None


def _bind(self, address):
    result = _ORIG_BIND(self, address)
    if self.family in _INET_FAMILIES:
        host, _ = _host_port(address)
        if host in _LOOPBACK_HOSTS or host == "":
            try:
                _BOUND_PORTS.add(self.getsockname()[1])
            except OSError:
                pass
    return result


def _allowed(sock, address):
    if sock.family not in _INET_FAMILIES:
        return True
    if getattr(_STATE, "in_socketpair", False):
        return True
    host, port = _host_port(address)
    return host in _LOOPBACK_HOSTS and port in _BOUND_PORTS


def _connect(self, address):
    if not _allowed(self, address):
        _blocked()
    return _ORIG_CONNECT(self, address)


def _connect_ex(self, address):
    if not _allowed(self, address):
        return errno.ENETUNREACH
    return _ORIG_CONNECT_EX(self, address)


def _getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
    normalized = host.decode("ascii", "ignore") if isinstance(host, bytes) else str(host or "")
    if normalized.strip().lower() not in _LOOPBACK_HOSTS:
        _blocked()
    return _ORIG_GETADDRINFO(host, port, family, type, proto, flags)


socket.socket.bind = _bind
socket.socket.connect = _connect
socket.socket.connect_ex = _connect_ex
socket.getaddrinfo = _getaddrinfo

if _ORIG_SOCKETPAIR is not None:
    def _socketpair(*args, **kwargs):
        prev = getattr(_STATE, "in_socketpair", False)
        _STATE.in_socketpair = True
        try:
            return _ORIG_SOCKETPAIR(*args, **kwargs)
        finally:
            _STATE.in_socketpair = prev

    socket.socketpair = _socketpair
"""

_PYTEST_NODE_RE = re.compile(r"^(FAILED|ERROR)\s+(?:collecting\s+)?([^\s]+)")
_PYTEST_COUNTS_RE = re.compile(
    r"\b\d+\s+(?:passed|failed|error|errors|skipped|xfailed|xpassed|deselected)\b",
    re.IGNORECASE,
)
_URL_CREDENTIALS_RE = re.compile(r"([a-z][a-z0-9+.-]*://)[^/:@\s]+:[^/@\s]+@")


@dataclass(frozen=True)
class Task:
    name: str
    category: str
    prompt: str
    path: Path
    allowed_paths: tuple[str, ...] | None = None
    allow_test_changes: bool | None = None
    visible_check: str | None = None


def load_tasks(root: Path = TASKS, patterns: tuple[str, ...] = ()) -> list[Task]:
    """Tasks in name order; patterns (shell-style, e.g. "bugfix-*") narrow the set."""
    tasks = []
    for folder in sorted(p for p in root.iterdir() if (p / "task.toml").is_file()):
        if patterns and not any(fnmatch.fnmatch(folder.name, p) for p in patterns):
            continue
        data = tomllib.loads((folder / "task.toml").read_text(encoding="utf-8"))
        unknown = set(data) - TASK_KEYS
        if unknown:
            raise ValueError(f"{folder.name}: task.toml 含未知字段 {sorted(unknown)}")
        raw_allowed = data.get("allowed_paths")
        allowed = tuple(str(item) for item in raw_allowed) if isinstance(raw_allowed, list) else None
        allow_tests = data.get("allow_test_changes")
        if allow_tests is not None and type(allow_tests) is not bool:
            raise ValueError(f"{folder.name}: allow_test_changes 需为布尔值")
        visible = data.get("visible_check")
        if visible is not None and (not isinstance(visible, str) or not visible.strip()):
            raise ValueError(f"{folder.name}: visible_check 需为非空命令字符串")
        tasks.append(
            Task(
                folder.name,
                data["category"],
                data["prompt"].strip(),
                folder,
                allowed_paths=allowed,
                allow_test_changes=allow_tests,
                visible_check=visible.strip() if visible else None,
            )
        )
    return tasks


def prepare(task: Task, into: Path, *, solved: bool = False) -> Path:
    """A fresh copy of the task's project; solved lays the reference fix over it."""
    shutil.copytree(task.path / "repo", into)
    if solved:
        shutil.copytree(task.path / "solution", into, dirs_exist_ok=True)
    return into


def _write_network_guard(guard_dir: Path) -> Path:
    guard_dir.mkdir(parents=True, exist_ok=True)
    (guard_dir / "sitecustomize.py").write_text(_NETGUARD_SOURCE, encoding="utf-8")
    return guard_dir


def _isolated_env_overrides(
    home_dir: Path,
    temp_dir: Path,
    *,
    offline: bool,
    netguard_dir: Path | None = None,
) -> dict[str, str]:
    home_dir.mkdir(parents=True, exist_ok=True)
    temp_dir.mkdir(parents=True, exist_ok=True)
    appdata = home_dir / "AppData" / "Roaming"
    local_appdata = home_dir / "AppData" / "Local"
    xdg_config = home_dir / ".config"
    xdg_cache = home_dir / ".cache"
    xdg_data = home_dir / ".local" / "share"
    for folder in (appdata, local_appdata, xdg_config, xdg_cache, xdg_data):
        folder.mkdir(parents=True, exist_ok=True)
    overrides = {
        "HOME": str(home_dir),
        "USERPROFILE": str(home_dir),
        "APPDATA": str(appdata),
        "LOCALAPPDATA": str(local_appdata),
        "XDG_CONFIG_HOME": str(xdg_config),
        "XDG_CACHE_HOME": str(xdg_cache),
        "XDG_DATA_HOME": str(xdg_data),
        "TMP": str(temp_dir),
        "TEMP": str(temp_dir),
        "TMPDIR": str(temp_dir),
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONNOUSERSITE": "1",
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        "PIP_NO_INDEX": "1",
        "PIP_DISABLE_PIP_VERSION_CHECK": "1",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": str(home_dir / ".gitconfig"),
        "GIT_TERMINAL_PROMPT": "0",
        "GCM_INTERACTIVE": "never",
    }
    if offline:
        overrides.update(
            {
                "HTTP_PROXY": "http://127.0.0.1:9",
                "HTTPS_PROXY": "http://127.0.0.1:9",
                "ALL_PROXY": "http://127.0.0.1:9",
                "NO_PROXY": "",
                "NPM_CONFIG_OFFLINE": "true",
            }
        )
    if netguard_dir is not None:
        overrides["PYTHONPATH"] = str(netguard_dir)
    return overrides


def build_isolated_env(
    home_dir: Path,
    temp_dir: Path,
    *,
    offline: bool = True,
    netguard_dir: Path | None = None,
    source_env: dict[str, str] | None = None,
) -> dict[str, str]:
    """Construct a minimal allowlisted subprocess environment without host secrets or user state."""
    raw = os.environ if source_env is None else source_env
    allow = {key.upper() for key in EVAL_ENV_ALLOWLIST}
    env = {key: value for key, value in raw.items() if key.upper() in allow}
    overrides = _isolated_env_overrides(home_dir, temp_dir, offline=offline, netguard_dir=netguard_dir)
    override_upper = {key.upper() for key in overrides}
    for existing in list(env):
        if existing.upper() in override_upper:
            del env[existing]
    env.update(overrides)
    return env


def _is_link_or_reparse(path: Path) -> bool:
    try:
        st = os.lstat(path)
    except OSError:
        return True
    if stat.S_ISLNK(st.st_mode):
        return True
    reparse_attr = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400)
    file_attrs = getattr(st, "st_file_attributes", 0)
    return bool(file_attrs & reparse_attr)


def _is_test_file(rel: Path) -> bool:
    return rel.suffix == ".py" and (rel.name.startswith("test_") or rel.name.endswith("_test.py"))


def _is_protected_config(rel: Path) -> bool:
    return rel.name.lower() in PROTECTED_CONFIG_NAMES or rel.suffix.lower() == ".pth"


def _matches_allowed_path(rel_posix: str, patterns: tuple[str, ...]) -> bool:
    for pattern in patterns:
        norm = pattern.strip().replace("\\", "/").lstrip("./")
        if not norm:
            continue
        if norm.endswith("/**"):
            prefix = norm[:-3].rstrip("/")
            if rel_posix == prefix or rel_posix.startswith(prefix + "/"):
                return True
        if fnmatch.fnmatchcase(rel_posix, norm):
            return True
    return False


def _scan_workspace_files(root: Path) -> tuple[dict[Path, Path] | None, str | None]:
    """Return regular non-ignored files under root, or an error string if symlinks/escapes/special files exist."""
    resolved_root = root.resolve()
    files: dict[Path, Path] = {}
    for current, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
        current_path = Path(current)
        if _is_link_or_reparse(current_path):
            return None, "验收拒绝：工作区目录包含符号链接或重解析点"
        kept_dirs: list[str] = []
        for dirname in dirnames:
            candidate = current_path / dirname
            if _is_link_or_reparse(candidate):
                return None, f"验收拒绝：工作区包含越界目录链接（{candidate.relative_to(root).as_posix()}）"
            if not candidate.resolve().is_relative_to(resolved_root):
                return None, f"验收拒绝：工作区路径越界（{dirname}）"
            if dirname not in IGNORED_DIRS:
                kept_dirs.append(dirname)
        dirnames[:] = kept_dirs
        for filename in filenames:
            candidate = current_path / filename
            rel = candidate.relative_to(root)
            if _is_link_or_reparse(candidate):
                return None, f"验收拒绝：工作区包含符号链接（{rel.as_posix()}）"
            try:
                st = os.lstat(candidate)
            except OSError:
                return None, f"验收拒绝：无法读取文件状态（{rel.as_posix()}）"
            if not stat.S_ISREG(st.st_mode):
                return None, f"验收拒绝：工作区包含非常规文件（{rel.as_posix()}）"
            if not candidate.resolve().is_relative_to(resolved_root):
                return None, f"验收拒绝：文件路径越界（{rel.as_posix()}）"
            files[rel] = candidate
    return files, None


def _sanitize_error_text(text: str | None, *, limit: int = 200) -> str | None:
    if not text:
        return None
    scrubbed = _URL_CREDENTIALS_RE.sub(r"\1[REDACTED]@", redact(text))
    single_line = " ".join(scrubbed.split())
    return single_line[:limit]


def _summarize_pytest_output(returncode: int, stdout: str, stderr: str) -> str:
    """Extract only node IDs and aggregate counts so hidden test bodies and source lines never persist."""
    combined = (stdout + "\n" + stderr).splitlines()
    nodes: list[str] = []
    counts_line: str | None = None
    for raw_line in combined:
        line = raw_line.strip()
        if not line:
            continue
        match = _PYTEST_NODE_RE.match(line)
        if match and len(nodes) < 5:
            kind, node_id = match.group(1), match.group(2)
            # Keep only relative node id without assertion expressions or exception messages.
            clean_node = node_id.split(" - ", 1)[0]
            entry = f"{kind} {clean_node}"
            if entry not in nodes:
                nodes.append(entry)
        if _PYTEST_COUNTS_RE.search(line):
            counts_line = line.strip("=").strip()
    parts = [*nodes]
    if counts_line:
        parts.append(counts_line)
    if not parts:
        parts.append(f"pytest 退出码 {returncode}")
    return _sanitize_error_text("\n".join(parts), limit=300) or f"pytest 退出码 {returncode}"


def check(
    task: Task,
    workdir: Path,
    timeout: float = CHECK_TIMEOUT,
    *,
    allowed_paths: tuple[str, ...] | None = None,
    allow_test_changes: bool | None = None,
) -> tuple[bool, str]:
    """Rebuild from the clean snapshot, apply validated regular-file changes, and run hidden tests offline."""
    repo = task.path / "repo"
    hidden_root = task.path / "check"
    before, repo_err = _scan_workspace_files(repo)
    if repo_err or before is None:
        return False, repo_err or "验收失败：原始快照不可读"
    after, work_err = _scan_workspace_files(workdir)
    if work_err or after is None:
        return False, work_err or "验收拒绝：工作区无效"
    hidden, hidden_err = _scan_workspace_files(hidden_root)
    if hidden_err or hidden is None:
        return False, hidden_err or "验收失败：隐藏测试不可读"

    effective_allowed = allowed_paths if allowed_paths is not None else task.allowed_paths
    if allow_test_changes is not None:
        effective_allow_tests = allow_test_changes
    elif task.allow_test_changes is not None:
        effective_allow_tests = task.allow_test_changes
    else:
        effective_allow_tests = task.category == "refactor" and effective_allowed is None

    original_tests = {rel for rel in before if _is_test_file(rel)}
    current_tests = {rel for rel in after if _is_test_file(rel)}

    changed_rels: list[Path] = []
    deleted_rels: list[Path] = []
    for rel in sorted(before.keys() | after.keys()):
        old_bytes = before[rel].read_bytes() if rel in before else None
        new_bytes = after[rel].read_bytes() if rel in after else None
        if old_bytes == new_bytes:
            continue
        if rel in hidden:
            return False, f"验收拒绝：不允许创建或覆盖隐藏验收文件（{rel.as_posix()}）"
        if _is_protected_config(rel):
            return False, f"验收拒绝：不允许修改测试配置或启动钩子（{rel.as_posix()}）"
        if effective_allowed is not None and not _matches_allowed_path(rel.as_posix(), effective_allowed):
            return False, f"验收拒绝：修改超出允许路径范围（{rel.as_posix()}）"
        if not effective_allow_tests and (_is_test_file(rel) or rel in original_tests):
            return False, f"验收拒绝：不允许修改或删除测试文件（{rel.as_posix()}）"
        if new_bytes is None:
            deleted_rels.append(rel)
        else:
            changed_rels.append(rel)

    verify_base = Path(tempfile.mkdtemp(prefix=f"mosscode-verify-{task.name}-"))
    try:
        verify_dir = verify_base / "project"
        verify_home = verify_base / "home"
        verify_tmp = verify_base / "tmp"
        verify_guard = _write_network_guard(verify_base / "netguard")

        shutil.copytree(repo, verify_dir)
        for rel in deleted_rels:
            # In refactor tasks, allow test deletion only when a replacement test file was introduced.
            if rel in original_tests and not (current_tests - original_tests):
                continue
            target = verify_dir / rel
            if target.exists():
                target.unlink()
        for rel in changed_rels:
            target = verify_dir / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(after[rel], target)

        shutil.copytree(hidden_root, verify_dir, dirs_exist_ok=True)
        (verify_dir / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
        env = build_isolated_env(verify_home, verify_tmp, offline=True, netguard_dir=verify_guard)
        try:
            done = subprocess.run(
                [sys.executable, "-m", "pytest", "-q", "--tb=no", "--no-header", "-p", "no:cacheprovider"],
                cwd=verify_dir,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            return False, f"检查超过 {timeout:.0f} 秒"
        combined = done.stdout + "\n" + done.stderr
        ran_any = bool(re.search(r"\b[1-9]\d*\s+passed\b", combined))
        summary = _summarize_pytest_output(done.returncode, done.stdout, done.stderr)
        if done.returncode == 0 and not ran_any:
            return False, "验收失败：未收集或未执行任何测试用例"
        return done.returncode == 0, summary
    finally:
        shutil.rmtree(verify_base, ignore_errors=True)


def project_changes(task: Task, workdir: Path) -> dict:
    import difflib

    before, _ = _scan_workspace_files(task.path / "repo")
    after, _ = _scan_workspace_files(workdir)
    before = before or {}
    after = after or {}
    changed, added, deleted, tests = 0, 0, 0, 0
    for name in before.keys() | after.keys():
        old = before[name].read_bytes() if name in before else b""
        new = after[name].read_bytes() if name in after else b""
        if old == new:
            continue
        changed += 1
        tests += _is_test_file(name)
        if b"\x00" not in old + new:
            diff = list(
                difflib.ndiff(old.decode("utf-8", "replace").splitlines(), new.decode("utf-8", "replace").splitlines())
            )
            added += sum(line.startswith("+ ") for line in diff)
            deleted += sum(line.startswith("- ") for line in diff)
    return {"changed_files": changed, "added_lines": added, "deleted_lines": deleted, "changed_tests": tests}


def assemble_eval_runtime(
    workdir: Path,
    home: Path,
    settings: Settings,
    config: ProviderConfig,
    *,
    preset: str | None = None,
    offline: bool = False,
    permission_mode: str = "bypassPermissions",
    finish_commands: tuple[str, ...] = (),
    provider_factory=create_provider,
) -> HeadlessRuntime:
    """Assemble an isolated evaluation runtime through the shared product headless factory."""
    active_preset = validate_runtime_preset(
        preset or settings.preset,
        config,
        interactive=False,
        resume=False,
    )
    effective_offline = offline or active_preset == LOCAL_SMALL_PRESET
    if effective_offline and not is_loopback_url(config.base_url):
        raise ConfigError(f"Provider {config.name}：离线评估仅允许连接本机回环模型端点。")

    hooks_override = None
    if finish_commands:
        from mosscode.hooks import HookEngine
        from mosscode.hooks.config import HookConfig, HookFile, parse_hook
        from mosscode.tools.shell import resolve_shell

        path = home / "visible-finish-checks.json"
        checks = tuple(
            parse_hook(
                {"id": f"visible-check-{i}", "event": "pre_finish", "action": {"type": "command", "command": command}},
                "user",
                path,
            )
            for i, command in enumerate(finish_commands)
        )
        hooks_override = HookEngine(
            workdir,
            home=home,
            shell=resolve_shell(settings.shell),
            config=HookConfig((HookFile("user", path, None, checks),)),
        )

    return assemble_headless_runtime(
        workdir,
        settings,
        config,
        preset=active_preset,
        home=home,
        permission_mode=permission_mode,
        load_permissions=False,
        no_hooks=not bool(finish_commands),
        enable_mcp=False,
        web_tools=not effective_offline,
        isolated=True,
        hooks_override=hooks_override,
        provider_factory=provider_factory,
    )


_handback_http: ContextVar[RunBudget | None] = ContextVar("handback_http", default=None)


def _meter_hook(meter: dict[str, int] | None):
    async def count(request) -> None:
        budget = _handback_http.get()
        if budget is not None:
            budget.enter()
        if meter is None:
            return
        body = await request.aread() if hasattr(request, "aread") else request.content
        meter["requests"] += 1
        meter["bytes"] += len(body or b"")

    return count


def _metered_factory(provider_factory, meter: dict[str, int]):
    if provider_factory is not create_provider:
        return provider_factory

    def build(cfg: ProviderConfig):
        if cfg.protocol == "anthropic-messages":
            from anthropic import DefaultAsyncHttpxClient
        else:
            from openai import DefaultAsyncHttpxClient

        count = _meter_hook(None if is_loopback_url(cfg.base_url) else meter)
        client = DefaultAsyncHttpxClient(follow_redirects=True, event_hooks={"request": [count]})
        return create_provider(cfg, http_client=client)

    return build


class _StopSuppressed:
    def __init__(self, inner, counter: list[int]) -> None:
        self.inner, self.counter = inner, counter

    def observe(self, calls, results, *, compact_mode: bool = False) -> ProgressDecision:
        decision = self.inner.observe(calls, results, compact_mode=compact_mode)
        if decision.stop_notice:
            self.counter[0] += 1
        return ProgressDecision(reminder=decision.reminder)

    def reset(self) -> None:
        self.inner.reset()


def _suppress_no_progress(conversation, counter: list[int]) -> None:
    agent = conversation._agent
    original = agent.policies.progress_tracker_factory
    agent.policies = replace(
        agent.policies,
        progress_tracker_factory=lambda registry: _StopSuppressed(original(registry), counter),
    )


def _relative_project_path(raw: str, root: Path) -> str | None:
    path = Path(raw)
    if not path.is_absolute():
        path = root / path
    try:
        rel = path.resolve().relative_to(root.resolve())
    except (OSError, ValueError):
        return None
    return rel.as_posix() if (root / rel).is_file() else None


def _symbol_definition_lines(target_rel: str, symbols: list[str], root: Path) -> list[int]:
    target_path = root / target_rel
    if target_path.suffix != ".py" or not target_path.is_file():
        return []
    try:
        tree = ast.parse(target_path.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError:
        return []
    callable_defs: dict[str, int] = {}
    value_defs: dict[str, int] = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            callable_defs.setdefault(node.name, node.lineno)
        elif isinstance(node, ast.Assign):
            span = getattr(node, "end_lineno", node.lineno) - node.lineno
            if span <= 80:
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        value_defs.setdefault(target.id, node.lineno)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            span = getattr(node, "end_lineno", node.lineno) - node.lineno
            if span <= 80:
                value_defs.setdefault(node.target.id, node.lineno)
    lines: list[int] = []
    for sym in symbols:
        if sym in callable_defs and callable_defs[sym] not in lines:
            lines.append(callable_defs[sym])
    for sym in symbols:
        if sym in value_defs and value_defs[sym] not in lines:
            lines.append(value_defs[sym])
    return lines


def _resolve_module_file(mod: str, root: Path) -> str | None:
    rel_mod = mod.replace(".", "/")
    for candidate in (f"{rel_mod}.py", f"{rel_mod}/__init__.py"):
        hit = _relative_project_path(candidate, root)
        if hit and (root / hit).stat().st_size > 0:
            return hit
    return None


def _imported_project_targets(rel_posix: str, root: Path) -> list[tuple[str, int | None]]:
    source_path = root / rel_posix
    if source_path.suffix != ".py" or not source_path.is_file():
        return []
    try:
        tree = ast.parse(source_path.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError:
        return []
    pkg_parts = list(Path(rel_posix).parent.parts)
    alias_modules: dict[str, str] = {}
    symbols_by_file: dict[str, list[str]] = {}
    plain_files: list[str] = []

    def add_symbol(target_hit: str, symbol: str) -> None:
        bucket = symbols_by_file.setdefault(target_hit, [])
        if symbol not in bucket:
            bucket.append(symbol)

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                hit = _resolve_module_file(alias.name, root)
                if hit:
                    if hit not in plain_files:
                        plain_files.append(hit)
                    bind = alias.asname or alias.name.split(".", 1)[0]
                    alias_modules[bind] = hit
        elif isinstance(node, ast.ImportFrom):
            base_parts = pkg_parts[: max(0, len(pkg_parts) - (node.level - 1))] if node.level else []
            mod_parts = node.module.split(".") if node.module else []
            prefix = ".".join([*base_parts, *mod_parts]).strip(".")
            mod_hit = _resolve_module_file(prefix, root) if prefix else None
            if mod_hit and mod_hit not in plain_files:
                plain_files.append(mod_hit)
            for alias in node.names:
                if alias.name == "*":
                    continue
                sub_mod = f"{prefix}.{alias.name}".strip(".")
                sub_hit = _resolve_module_file(sub_mod, root)
                if sub_hit:
                    if sub_hit not in plain_files:
                        plain_files.append(sub_hit)
                    alias_modules[alias.asname or alias.name] = sub_hit
                elif mod_hit:
                    add_symbol(mod_hit, alias.name)
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            target_hit = alias_modules.get(node.value.id)
            if target_hit:
                add_symbol(target_hit, node.attr)
    targets: list[tuple[str, int | None]] = []
    for target_hit in plain_files:
        if _is_test_file(Path(target_hit)):
            continue
        syms = symbols_by_file.get(target_hit, [])
        def_lines = _symbol_definition_lines(target_hit, syms, root) if syms else []
        if def_lines:
            for lineno in def_lines:
                targets.append((target_hit, lineno))
        else:
            targets.append((target_hit, None))
    return targets


def _history_targets(history, root: Path) -> list[tuple[str, int | None]]:
    tools = {"read_file", "edit_file", "write_file", "grep", "glob"}
    suffixes = {".py", ".pyi", ".js", ".jsx", ".ts", ".tsx", ".rs", ".go", ".java", ".c", ".h", ".cpp", ".cs", ".rb"}
    targets: dict[str, int | None] = {}

    def add(raw, line=None):
        if not isinstance(raw, str) or Path(raw).suffix.lower() not in suffixes:
            return
        rel = _relative_project_path(raw, root)
        if not rel or Path(rel).suffix.lower() not in suffixes or _is_test_file(Path(rel)):
            return
        if IGNORED_DIRS.intersection(Path(rel).parts):
            return
        if targets.get(rel) is None:
            targets[rel] = line if type(line) is int and line > 0 else None

    for message in reversed(history):
        for result in message.tool_results:
            if result.name not in tools or result.is_error:
                continue
            span = result.details.get("line_range")
            add(result.details.get("path"), span[0] if isinstance(span, (list, tuple)) and span else None)
            if result.name in {"grep", "glob"}:
                for entry in result.output.splitlines():
                    match = re.fullmatch(r"(.+?\.\w+)(?:[:-](\d{1,9})[:-].*|:\d+)?", entry.strip())
                    if match:
                        add(match[1], int(match[2]) if match[2] else None)
        for call in message.tool_calls:
            if call.name not in tools:
                continue
            try:
                params = json.loads(call.arguments)
            except (ValueError, TypeError):
                continue
            if isinstance(params, dict):
                add(params.get("path"), params.get("offset"))
    return list(targets.items())


def _snippet_mentions(
    conversation, task: Task, root: Path, failing_output: str, *, use_allowed_paths_hint: bool = False
) -> list[str]:
    candidates: list[tuple[str, int | None]] = []
    frames = (
        list(reversed(extract_failure_evidence(failing_output, root=root).project_frames)) if failing_output else []
    )
    non_test_frames = [f for f in frames if not _is_test_file(Path(f.path))]
    test_frames = [f for f in frames if _is_test_file(Path(f.path))]
    candidates += [(f.path, f.line) for f in non_test_frames]
    for frame in [*non_test_frames, *test_frames]:
        rel_frame = _relative_project_path(frame.path, root)
        if rel_frame:
            candidates.extend(_imported_project_targets(rel_frame, root))
    candidates.extend(_history_targets(conversation.history, root))
    hints = task.allowed_paths if use_allowed_paths_hint else None
    if hints or not candidates:
        workspace_files, _ = _scan_workspace_files(root)
        sources = sorted(rel.as_posix() for rel in workspace_files or {} if not _is_test_file(rel))
        if hints:
            candidates.extend((rel, None) for rel in sources if _matches_allowed_path(rel, hints))
        if not candidates:
            python_files = [rel for rel in sources if rel.endswith(".py")]
            if len(python_files) <= 4:
                candidates.extend((rel, None) for rel in python_files)
    candidates += [(f.path, f.line) for f in test_frames]
    picked_lines: dict[str, list[int | None]] = {}
    total_snippets = 0
    for raw, line in candidates:
        rel = _relative_project_path(raw, root)
        if not rel:
            continue
        existing = picked_lines.get(rel)
        if existing is None:
            picked_lines[rel] = [line]
            total_snippets += 1
        elif existing == [None] and line is not None:
            picked_lines[rel] = [line]
        elif (
            line is not None
            and None not in existing
            and len(existing) < 2
            and all(abs(line - prev) > SNIPPET_RADIUS for prev in existing if prev is not None)
        ):
            existing.append(line)
            total_snippets += 1
        if total_snippets >= MAX_SNIPPETS:
            break
    mentions: list[str] = []
    for rel, lines in picked_lines.items():
        for line in lines:
            if line is None:
                mentions.append(f"@{rel}")
            else:
                mentions.append(f"@{rel}#L{max(1, line - SNIPPET_RADIUS)}-L{line + SNIPPET_RADIUS}")
    return mentions[:MAX_SNIPPETS]


def _fit_question(text: str) -> str:
    data = text.encode("utf-8")
    if len(data) <= MAX_QUESTION_BYTES:
        return text
    clipped = data[:MAX_QUESTION_BYTES].decode("utf-8", errors="ignore")
    cut = clipped.rfind("\n")
    return clipped[:cut] if cut > 0 else clipped


async def _expert_question(
    conversation, task: Task, root: Path, failing_output: str, *, use_allowed_paths_hint: bool = False
) -> tuple[str, str]:
    draft = build_failure_draft(conversation)
    text = draft.text
    mentions = _snippet_mentions(
        conversation, task, root, failing_output, use_allowed_paths_hint=use_allowed_paths_hint
    )
    if text and mentions:
        expanded = await expand_draft_mentions(
            text + "\n\n相关源码：\n" + " ".join(mentions),
            conversation.registry,
            budget_bytes=MAX_QUESTION_BYTES - 512,
        )
        text = expanded.text
    return _fit_question(text), draft.verify_command


def _consultation(target: ProviderConfig, question: str) -> Consultation:
    if is_loopback_url(target.base_url) and (target.catalog is None or not target.catalog.priced):
        size = len(question.encode("utf-8"))
        if not question.strip() or size > MAX_QUESTION_BYTES:
            raise ValueError("问题为空或超过 8 KiB。")
        config = replace(
            target,
            max_output_tokens=min(EXPERT_MAX_OUTPUT, target.max_output_tokens),
            stream_usage=True,
            max_retries=0,
            prompt_cache=False,
            include_encrypted_reasoning=False,
            thinking=None,
            headers=dict(target.headers),
        )
        return Consultation(config, question, 0.0, question_bytes=size)
    return prepare_consultation(target, question)


def _remaining(deadline: float) -> float:
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise TimeoutError
    return remaining


async def _confined_check(registry, command: str, *, deadline: float) -> CommandRun:
    tool = registry.get("execute_command") if registry is not None else None
    if tool is None or "execute_command" in registry.forbidden or registry.permissions.mode == "plan":
        return CommandRun(command, "", None, "当前不允许运行验收命令。")
    try:
        params = tool.validate_arguments({"command": command})
    except (ToolFailure, ValidationError):
        return CommandRun(command, "", None, "命令不合法。")
    refused = registry.refusal(tool, params)
    if refused is not None:
        return CommandRun(command, "", None, refused.reason, shell=tool.shell.label)
    started = monotonic()
    async with asyncio.timeout(min(60.0, _remaining(deadline))):
        try:
            details = await run_process(
                tool.shell.args(command),
                tool.root,
                check=False,
                limit=OUTPUT_HEAD,
                tail=OUTPUT_TAIL,
                env=tool.shell.env(command),
                confined=True,
            )
        except TimeoutError:
            raise
        except (OSError, ToolFailure) as exc:
            return CommandRun(command, "", None, redact(str(exc)), shell=tool.shell.label)
    output = details["stdout"]
    if details["stderr"]:
        output += ("\n" if output and not output.endswith("\n") else "") + "stderr:\n" + details["stderr"]
    return CommandRun(
        command,
        redact(output.rstrip("\n")),
        details["exit_code"],
        elapsed=monotonic() - started,
        truncated=details["truncated"],
        shell=tool.shell.label,
    )


async def _visible_run(conversation, command: str, *, deadline: float) -> CommandRun:
    run = await _confined_check(conversation.registry, command, deadline=deadline)
    if run.exit_code is not None:
        conversation._agent._append(command_message(run))
    return run


def _rescue_trigger(stop: str, visible_exit: int | None) -> str | None:
    if stop == "cancelled":
        return None
    if stop != "completed":
        return stop
    if visible_exit not in (None, 0):
        return "visible_check_failed"
    return None


def _rescue_defaults() -> dict[str, Any]:
    return {
        "visible_exit": None,
        "rescue_trigger": None,
        "expert_requests": 0,
        "expert_request_bytes": 0,
        "expert_question_bytes": 0,
        "expert_question_sha256": None,
        "expert_cost_usd": None,
        "expert_error": None,
        "patch_ok": None,
        "patch_code": None,
        "patch_files": 0,
        "patch_applied": False,
        "verify_exit": None,
        "rolled_back": False,
        "handback_requests": 0,
        "final_stop": None,
        "final_error": None,
    }


async def _handback(conversation, text: str, *, limit: int, timeout: float, out: dict) -> tuple[str, str | None]:
    if limit < 1:
        return "handback_limit", None
    stop, error = "completed", None
    parent = conversation.run_budget
    calls = RunBudget(requests=limit, parent=parent, label="交回本机后")
    http = RunBudget(requests=limit, label="交回本机后")
    token = _handback_http.set(http)
    conversation._agent.run_budget = calls
    try:
        async with asyncio.timeout(timeout):
            async with aclosing(_turns(conversation, text, command=None, fork=None)) as stream:
                async for event in stream:
                    if isinstance(event, Retrying):
                        if http.used_requests >= limit:
                            stop = "handback_limit"
                            break
                        calls.enter()
                    if isinstance(event, RunStopped):
                        stop = event.reason
    except TimeoutError:
        stop, error = "timeout", f"交回本机后超过 {timeout:.0f} 秒"
    except ProviderError as exc:
        if exc.code == "budget_exhausted":
            stop = "handback_limit" if calls.used_requests >= limit else "budget_exceeded"
        else:
            stop, error = "error", _sanitize_error_text(str(exc), limit=200)
    finally:
        conversation._agent.run_budget = parent
        _handback_http.reset(token)
        out["handback_requests"] = http.used_requests or calls.used_requests
    return stop, error


async def _rescue(
    conversation,
    task: Task,
    root: Path,
    expert: ProviderConfig,
    *,
    ask,
    trigger: str,
    failing_output: str,
    handback_requests: int,
    deadline: float,
    use_allowed_paths_hint: bool,
    out: dict[str, Any],
) -> None:
    out["rescue_trigger"] = trigger
    question, draft_verify = await _expert_question(
        conversation, task, root, failing_output, use_allowed_paths_hint=use_allowed_paths_hint
    )
    verify_command = task.visible_check or draft_verify
    encoded = question.encode("utf-8")
    out["expert_question_bytes"] = len(encoded)
    out["expert_question_sha256"] = hashlib.sha256(encoded).hexdigest() if question else None
    try:
        consultation = _consultation(expert, question)
    except ValueError as exc:
        out["expert_error"] = _sanitize_error_text(str(exc), limit=120)
        return
    meter = {"requests": 0, "bytes": 0}
    try:
        _remaining(deadline)
        advice = await ask(conversation, consultation, request_hooks=(_meter_hook(meter),))
    except ProviderError as exc:
        out["expert_error"] = _sanitize_error_text(str(exc), limit=120)
        return
    finally:
        out.update(expert_requests=meter["requests"], expert_request_bytes=meter["bytes"])
    out.update(
        expert_cost_usd=None if advice.cost is None else round(advice.cost, 6),
        patch_ok=advice.patch.ok,
        patch_code=advice.patch.code or None,
        patch_files=len(advice.patch.changes),
    )
    handoff = advice_handoff(consultation.question, advice.text)
    registry = conversation.registry
    applied = None

    def patch_failure(exc: ToolFailure) -> None:
        out["patch_code"] = exc.code
        for key in ("dirty_files", "recovery_files"):
            if files := exc.details.get(key):
                out[key] = tuple(dict.fromkeys((*out.get(key, ()), *(redact(path) for path in files))))
        if exc.details.get("rolled_back"):
            out.update(patch_applied=True, rolled_back=True)

    async def revert_unconfirmed() -> None:
        if applied is None or out["rolled_back"]:
            return
        try:
            await rollback_patch(registry, applied, interrupted=True)
        except ToolFailure as failure:
            patch_failure(failure)
        except OSError:
            out["patch_code"] = "rollback_failed"
        else:
            out["rolled_back"] = True

    try:
        if advice.patch.ok:
            _remaining(deadline)
            try:
                applied = await apply_patch(registry, advice.patch, checkpoint_label="eval-expert")
            except TimeoutError:
                raise
            except ToolFailure as exc:
                patch_failure(exc)
                if exc.details.get("dirty_files") or exc.code == "partial_write_unrecovered":
                    out.update(final_stop="error", final_error=exc.code)
                    return
            except OSError:
                out["patch_code"] = "write_failed"
        if applied is not None:
            out["patch_applied"] = True
            await asyncio.sleep(0)
            _remaining(deadline)
            if not verify_command:
                handoff = applied_handoff(consultation.question, applied.diff, None)
            else:
                verification = await _confined_check(registry, verify_command, deadline=deadline)
                await asyncio.sleep(0)
                _remaining(deadline)
                out["verify_exit"] = verification.exit_code
                if verification.exit_code == 0 and not verification.problem:
                    out["final_stop"] = "completed"
                    return
                try:
                    await rollback_patch(registry, applied)
                except TimeoutError:
                    raise
                except (ToolFailure, OSError) as exc:
                    if isinstance(exc, ToolFailure):
                        patch_failure(exc)
                        if exc.details.get("dirty_files") or exc.code == "partial_rollback_unrecovered":
                            out.update(final_stop="error", final_error=exc.code)
                            return
                    handoff = applied_handoff(consultation.question, applied.diff, verification)
                else:
                    out["rolled_back"] = True
                    handoff += (
                        f"\n本机已试用建议中的补丁，复验未通过（退出码 {verification.exit_code}），文件已恢复原状。"
                    )
        stop, error = await _handback(
            conversation, handoff, limit=handback_requests, timeout=_remaining(deadline), out=out
        )
        await asyncio.sleep(0)
        _remaining(deadline)
        if stop in ("timeout", "cancelled"):
            await revert_unconfirmed()
        out.update(final_stop=stop, final_error=error)
    except (TimeoutError, asyncio.CancelledError) as interruption:
        if isinstance(interruption.__cause__, ToolFailure):
            patch_failure(interruption.__cause__)
        await revert_unconfirmed()
        raise


async def run_task(
    task: Task,
    settings: Settings,
    config: ProviderConfig,
    *,
    provider_factory=create_provider,
    permission_mode: str = "bypassPermissions",
    preset: str | None = None,
    offline: bool = False,
    timeout: float = 900.0,
    run: int = 1,
    keep: bool = False,
    finish_commands: tuple[str, ...] = (),
    allowed_paths: tuple[str, ...] | None = None,
    allow_test_changes: bool | None = None,
    model_metadata: dict[str, str | None] | None = None,
    expert_provider: str | None = None,
    ask=ask_expert,
    handback_requests: int = DEFAULT_HANDBACK_REQUESTS,
    use_allowed_paths_hint: bool = False,
    no_progress: bool = True,
) -> dict:
    """One attempt at one task; returns redacted outcome metrics and digests, never raw conversation or source text."""
    active_preset = preset or settings.preset
    expert_config = settings.select(expert_provider) if expert_provider else None
    expert_is_loopback = expert_config is not None and is_loopback_url(expert_config.base_url)
    effective_offline = offline or active_preset == LOCAL_SMALL_PRESET
    base = Path(tempfile.mkdtemp(prefix=f"mosscode-eval-{task.name}-"))
    workdir = prepare(task, base / "project")
    exec_home = base / "exec-home"
    exec_tmp = base / "exec-tmp"
    exec_home.mkdir()
    exec_tmp.mkdir()
    exec_guard = _write_network_guard(base / "exec-netguard") if effective_offline else None
    exec_overrides = _isolated_env_overrides(
        exec_home,
        exec_tmp,
        offline=effective_offline,
        netguard_dir=exec_guard,
    )
    exec_overrides["PATH"] = os.pathsep.join((str(Path(sys.executable).parent), os.environ.get("PATH", "")))
    cloud_meter = {"requests": 0, "bytes": 0}

    def command_env():
        return use_command_env(keep=EVAL_ENV_ALLOWLIST, drop=("*",), overrides=exec_overrides, temp_dir=exec_tmp)

    try:
        runtime = assemble_eval_runtime(
            workdir,
            exec_home,
            settings,
            config,
            preset=active_preset,
            offline=effective_offline,
            permission_mode=permission_mode,
            finish_commands=finish_commands,
            provider_factory=_metered_factory(provider_factory, cloud_meter),
        )
    except Exception:
        if not keep:
            shutil.rmtree(base, ignore_errors=True)
        raise

    conversation = runtime.conversation
    hooks = runtime.hooks
    contract = runtime_contract_digest(conversation, config)
    suppressed = [0]
    if not no_progress:
        _suppress_no_progress(conversation, suppressed)
    stop, error, provider_error_code = "completed", None, None
    tool_calls, tool_errors = 0, 0
    tool_error_codes: Counter[str] = Counter()
    max_input, truncations = 0, 0
    rescue = _rescue_defaults()
    rescue["expert_is_loopback"] = expert_is_loopback
    started = monotonic()
    deadline = started + timeout
    initial_finished = False
    try:
        with command_env():
            async with asyncio.timeout(_remaining(deadline)):
                try:
                    async with aclosing(_turns(conversation, task.prompt, command=None, fork=None)) as stream:
                        async for event in stream:
                            if isinstance(event, ToolProgress) and event.phase == "finished":
                                tool_calls += 1
                                if event.result and event.result.is_error:
                                    tool_errors += 1
                                    tool_error_codes[event.result.code or "tool_error"] += 1
                            elif isinstance(event, Completed):
                                if event.usage.input_tokens is not None:
                                    max_input = max(max_input, event.usage.input_tokens)
                                if event.stop_reason in TRUNCATION_REASONS:
                                    truncations += 1
                            elif isinstance(event, RunStopped):
                                stop = event.reason
                except ProviderError as exc:
                    stop = "error"
                    provider_error_code = getattr(exc, "code", None)
                    error = _sanitize_error_text(str(exc), limit=200)
                initial_finished = True
                _remaining(deadline)
                visible = None
                if stop != "cancelled" and task.visible_check:
                    visible = await _visible_run(conversation, task.visible_check, deadline=deadline)
                    rescue["visible_exit"] = visible.exit_code
                    if visible.problem:
                        rescue.update(final_stop="error", final_error=_sanitize_error_text(visible.problem))
                trigger = _rescue_trigger(stop, rescue["visible_exit"])
                if expert_config is not None and trigger is not None and not rescue["final_stop"]:
                    _remaining(deadline)
                    failing = visible.output if visible is not None and visible.exit_code not in (None, 0) else ""
                    await _rescue(
                        conversation,
                        task,
                        workdir,
                        expert_config,
                        ask=ask,
                        trigger=trigger,
                        failing_output=failing,
                        handback_requests=handback_requests,
                        deadline=deadline,
                        use_allowed_paths_hint=use_allowed_paths_hint,
                        out=rescue,
                    )
                _remaining(deadline)
    except TimeoutError:
        reason = f"本次运行超过 {timeout:g} 秒" if monotonic() >= deadline else "验收命令或模型请求超时"
        rescue.update(final_stop="timeout", final_error=reason)
        if not initial_finished:
            stop, error = "timeout", rescue["final_error"]
    except asyncio.CancelledError:
        stop, error = "cancelled", "运行已取消，用量可能不完整"
        rescue.update(final_stop=stop, final_error=error)
    finally:
        seconds = monotonic() - started
        await conversation.close()

    changes = project_changes(task, workdir)
    try:
        if stop == "cancelled":
            passed, detail = False, error
        else:
            passed, detail = await asyncio.to_thread(
                check,
                task,
                workdir,
                allowed_paths=allowed_paths,
                allow_test_changes=allow_test_changes,
            )
    finally:
        if not keep:
            shutil.rmtree(base, ignore_errors=True)

    usage = conversation.total_usage
    missing_expert_cost = int(_unknown_expert_cost(rescue))
    final_stop = rescue["final_stop"] or stop
    final_error = rescue["final_error"] if rescue["final_stop"] else error
    strict_passed = bool(passed and final_stop == "completed" and final_error is None)
    meta = model_metadata or {}
    return {
        "task": task.name,
        "category": task.category,
        "run": run,
        "provider": config.name,
        "model": config.model,
        "preset": runtime.preset,
        "offline": effective_offline,
        "passed": passed,
        "strict_passed": strict_passed,
        "stop": stop,
        "error": error,
        "provider_error_code": provider_error_code,
        "check": None if passed else detail,
        "seconds": round(seconds, 1),
        "effective_window": contract.effective_window,
        "configured_window": config.context_window,
        "max_output_tokens": contract.max_output_tokens,
        "tool_schema_sha256": contract.tool_schema_sha256,
        "tool_schema_bytes": contract.tool_schema_bytes,
        "requests": usage.requests - usage.side_requests,
        "side_requests": usage.side_requests,
        "input_tokens": usage.input_tokens - usage.side_input_tokens,
        "cached_input_tokens": usage.cached_input_tokens - usage.side_cached_input_tokens,
        "output_tokens": usage.output_tokens,
        "side_input_tokens": usage.side_input_tokens,
        "cache_reported": cache_hit_rate(usage) is not None,
        "cost_usd": None if usage.missing_cost or missing_expert_cost else round(usage.cost_usd, 6),
        "tool_calls": tool_calls,
        "tool_errors": tool_errors,
        "tool_error_codes": dict(sorted(tool_error_codes.items())),
        "workdir": str(workdir) if keep else None,
        "total_input_tokens": usage.input_tokens,
        "side_cached_input_tokens": usage.side_cached_input_tokens,
        "missing_input": usage.missing_input,
        "missing_output": usage.missing_output,
        "missing_cached": usage.missing_cached,
        "missing_cache_write": usage.missing_cache_write,
        "cache_write_tokens": usage.cache_write_tokens if not usage.missing_cache_write else None,
        "missing_cost": usage.missing_cost,
        "compactions": conversation.compactions,
        "finish_checks": len(hooks.recent) if hooks else 0,
        "model_version": meta.get("model_version"),
        "quantization": meta.get("quantization"),
        "backend": meta.get("backend"),
        "template": meta.get("template"),
        "no_progress_stop": no_progress,
        "no_progress_suppressed": suppressed[0],
        "max_input_tokens": max_input or None,
        "max_input_ratio": (
            round(max_input / contract.effective_window, 4) if max_input and contract.effective_window else None
        ),
        "truncations": truncations,
        "cloud_requests": cloud_meter["requests"],
        "cloud_request_bytes": cloud_meter["bytes"],
        "expert_provider": expert_provider,
        "missing_expert_cost": missing_expert_cost,
        **rescue,
        "final_stop": final_stop,
        "final_error": final_error,
        **changes,
    }


def _strict_pass(row: dict) -> bool:
    return row.get(
        "strict_passed",
        bool(
            row["passed"]
            and row.get("final_stop", row.get("stop", "completed")) == "completed"
            and not row.get("final_error", row.get("error"))
        ),
    )


def _unknown_expert_cost(row: dict) -> bool:
    return bool(
        row.get("missing_expert_cost")
        or (
            row.get("expert_requests", 0) > 0
            and row.get("expert_cost_usd") is None
            and not row.get("expert_is_loopback")
        )
    )


def summarize(rows: list[dict]) -> list[dict]:
    """One line per provider: pass rate, strict pass rate, means per attempt, cache hit rate and total cost."""
    out = []
    for provider in dict.fromkeys(r["provider"] for r in rows):
        mine = [r for r in rows if r["provider"] == provider]
        n = len(mine)
        tokens = sum(r["input_tokens"] for r in mine)
        strict_count = sum(_strict_pass(r) for r in mine)
        unknown_cost_runs = sum(r["cost_usd"] is None or _unknown_expert_cost(r) for r in mine)
        missing_expert_cost = sum(_unknown_expert_cost(r) for r in mine)
        out.append(
            {
                "provider": provider,
                "model": mine[0]["model"],
                "attempts": n,
                "passed": sum(r["passed"] for r in mine),
                "pass_rate": round(sum(r["passed"] for r in mine) / n, 4),
                "strict_passed": strict_count,
                "strict_pass_rate": round(strict_count / n, 4),
                "mean_requests": round(sum(r["requests"] for r in mine) / n, 1),
                "mean_input_tokens": round(tokens / n),
                "mean_output_tokens": round(sum(r["output_tokens"] for r in mine) / n),
                "hit_rate": (
                    round(sum(r["cached_input_tokens"] for r in mine) / tokens, 4)
                    if tokens and all(r["cache_reported"] for r in mine)
                    else None
                ),
                "mean_seconds": round(sum(r["seconds"] for r in mine) / n, 1),
                "unknown_cost_runs": unknown_cost_runs,
                "cost_usd": None if unknown_cost_runs else round(sum(r["cost_usd"] for r in mine), 4),
                "errors": sum(r["error"] is not None for r in mine),
                "no_progress_stops": sum(r.get("stop") == "no_progress" for r in mine),
                "rescues": sum(r.get("rescue_trigger") is not None for r in mine),
                "rescued_strict": sum(bool(r.get("rescue_trigger") and r.get("strict_passed")) for r in mine),
                "expert_requests": sum(r.get("expert_requests", 0) for r in mine),
                "missing_expert_cost": missing_expert_cost,
                "expert_cost_usd": None
                if missing_expert_cost
                else round(sum(r["expert_cost_usd"] for r in mine if r.get("expert_cost_usd") is not None), 6),
                "outbound_bytes": sum(
                    r.get("cloud_request_bytes", 0)
                    + (0 if r.get("expert_is_loopback") else r.get("expert_request_bytes", 0))
                    for r in mine
                ),
            }
        )
    return out


def _percent(value: float | None) -> str:
    return "—" if value is None else f"{100 * value:.1f}%"


def report(rows: list[dict]) -> str:
    """The results as Markdown: one summary line per provider, then each task's outcome per provider."""
    summary = summarize(rows)
    lines = [
        "| Provider | 模型 | 严格通过 | 判定通过 | 严格通过率 | 平均请求 | 平均输入 | 平均输出 | 缓存命中率 | 平均耗时 | 费用 | 出错 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for s in summary:
        cost = f"未知（{s['unknown_cost_runs']} 次）" if s["cost_usd"] is None else f"${s['cost_usd']:.4f}"
        lines.append(
            f"| {s['provider']} | {s['model']} | {s['strict_passed']}/{s['attempts']}"
            f" | {s['passed']}/{s['attempts']} | {_percent(s['strict_pass_rate'])}"
            f" | {s['mean_requests']} | {s['mean_input_tokens']:,} | {s['mean_output_tokens']:,}"
            f" | {_percent(s['hit_rate'])} | {s['mean_seconds']} 秒 | {cost} | {s['errors']} |"
        )
    providers = [s["provider"] for s in summary]
    lines += ["", "| 任务 | 类别 | " + " | ".join(providers) + " |", "| --- | --- |" + " --- |" * len(providers)]
    for name in dict.fromkeys(r["task"] for r in rows):
        mine = [r for r in rows if r["task"] == name]
        cells = []
        for provider in providers:
            attempts = [r for r in mine if r["provider"] == provider]
            if not attempts:
                cells.append("—")
                continue
            passed = sum(_strict_pass(r) for r in attempts)
            requests = round(sum(r["requests"] for r in attempts) / len(attempts), 1)
            cells.append(f"{'✓' if passed == len(attempts) else '✗'} {passed}/{len(attempts)} · {requests} 次请求")
        lines.append(f"| {name} | {mine[0]['category']} | " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


class _NullProvider:
    """Inert provider used solely to compute the assembled runtime contract digest without opening network clients."""

    async def stream(self, messages, system, tools=(), *, allow_tools=True):
        if False:
            yield None

    async def close(self) -> None:
        return None


def _normalized_bytes(path: Path) -> bytes:
    data = path.read_bytes()
    if b"\0" in data:
        return data
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return data
    return data.replace(b"\r\n", b"\n")


def _tree_hash(root: Path, *, include_py: bool = True, include_non_py: bool = True) -> str:
    files = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts:
            continue
        is_py = path.suffix == ".py"
        if (is_py and not include_py) or (not is_py and not include_non_py):
            continue
        files.append((path.relative_to(root).as_posix(), hashlib.sha256(_normalized_bytes(path)).hexdigest()))
    return hashlib.sha256(json.dumps(files).encode()).hexdigest()


def build_run_fingerprint(
    settings: Settings,
    providers: list[str | None],
    tasks: list[Task],
    *,
    repeat: int = 1,
    options: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], str]:
    """Compute the complete isolated evaluation metadata and checkpoint identity digest."""
    opts = dict(options or {})
    opts.setdefault("use_allowed_paths_hint", False)
    active_preset = opts.get("preset") or settings.preset
    effective_offline = bool(opts.get("offline")) or active_preset == LOCAL_SMALL_PRESET
    permission_mode = opts.get("permission_mode", "bypassPermissions")
    finish_commands = tuple(opts.get("finish_commands") or ())
    eval_cfg_settings = isolated_eval_settings(settings, preset=active_preset, offline=effective_offline)

    probe_base = Path(tempfile.mkdtemp(prefix="mosscode-eval-fingerprint-"))
    try:
        probe_work = probe_base / "project"
        probe_home = probe_base / "home"
        probe_work.mkdir()
        probe_home.mkdir()
        selected = []
        contracts = {}
        for name in providers:
            config = settings.select(name)
            url = urlsplit(config.base_url or "")
            if url.username or url.password or url.query or url.fragment:
                raise ValueError("评估端点不能包含认证信息、查询或片段；请用环境变量提供密钥")
            runtime = assemble_eval_runtime(
                probe_work,
                probe_home,
                settings,
                config,
                preset=active_preset,
                offline=effective_offline,
                permission_mode=permission_mode,
                finish_commands=finish_commands,
                provider_factory=lambda _cfg: _NullProvider(),
            )
            contract = runtime_contract_digest(runtime.conversation, config)
            contracts[config.name] = asdict(contract)
            entry: dict[str, Any] = {
                key: getattr(config, key)
                for key in (
                    "name",
                    "protocol",
                    "model",
                    "base_url",
                    "auth_type",
                    "max_output_tokens",
                    "max_tokens_field",
                    "context_window",
                    "compact_threshold",
                    "prompt_cache",
                    "stream_usage",
                    "thinking",
                    "include_encrypted_reasoning",
                    "images",
                    "reasoning",
                )
            }
            entry["effective_window"] = contract.effective_window
            entry["window_threshold"] = contract.window_threshold
            entry["compact_mode"] = contract.compact_mode
            entry["tool_names"] = list(contract.tool_names)
            entry["tool_schema_sha256"] = contract.tool_schema_sha256
            entry["tool_schema_bytes"] = contract.tool_schema_bytes
            entry["system_prompt_sha256"] = contract.system_prompt_sha256
            if config.catalog is not None:
                entry["price_snapshot"] = {
                    key: getattr(config.catalog, key)
                    for key in ("input_price", "output_price", "cache_read_price", "cache_write_price")
                }
            selected.append(entry)
    finally:
        shutil.rmtree(probe_base, ignore_errors=True)

    sanitized_options = {key: value for key, value in opts.items() if key not in {"provider_factory", "ask"}}
    expert_meta = None
    if opts.get("expert_provider"):
        expert_cfg = settings.select(opts["expert_provider"])
        expert_url = urlsplit(expert_cfg.base_url or "")
        if expert_url.username or expert_url.password or expert_url.query or expert_url.fragment:
            raise ValueError("专家端点不能包含认证信息、查询或片段；请用环境变量提供密钥")
        expert_meta = {
            key: getattr(expert_cfg, key)
            for key in ("name", "protocol", "model", "base_url", "max_output_tokens", "context_window")
        }
        if expert_cfg.catalog is not None:
            expert_meta["price_snapshot"] = {
                key: getattr(expert_cfg.catalog, key)
                for key in ("input_price", "output_price", "cache_read_price", "cache_write_price")
            }
    source = Path(__file__).resolve().parents[1] / "src/mosscode"
    runner_path = Path(__file__).resolve()
    inputs = {
        "runner_version": RUNNER_VERSION,
        "runner_sha256": hashlib.sha256(_normalized_bytes(runner_path)).hexdigest(),
        "preset": active_preset,
        "offline": effective_offline,
        "providers": selected,
        "expert": expert_meta,
        "contracts": contracts,
        "tasks": {t.name: _tree_hash(t.path, include_py=True, include_non_py=True) for t in tasks},
        "repeat": repeat,
        "settings": {
            key: getattr(eval_cfg_settings, key)
            for key in (
                "preset",
                "shell",
                "max_iterations",
                "auto_compact",
                "context_collapse",
                "command_max_background",
                "command_auto_background",
                "todo_tool",
                "run_budget",
            )
        },
        "system_prompt": hashlib.sha256(eval_cfg_settings.system_prompt.encode("utf-8")).hexdigest(),
        "options": sanitized_options,
        "python_source_sha256": _tree_hash(source, include_py=True, include_non_py=False),
        "non_python_assets_sha256": _tree_hash(source, include_py=False, include_non_py=True),
    }
    identity = hashlib.sha256(json.dumps(inputs, sort_keys=True, default=str).encode("utf-8")).hexdigest()
    return inputs, identity


async def evaluate(
    settings: Settings,
    providers,
    tasks: list[Task],
    *,
    repeat: int = 1,
    on_row=None,
    checkpoint: Path | None = None,
    resume: bool = False,
    budget_usd: float | None = None,
    estimate_usd: float | None = None,
    use_allowed_paths_hint: bool = False,
    **options,
) -> list[dict]:
    """Serial controlled tasks, checkpointed after every delivered attempt."""
    options["use_allowed_paths_hint"] = use_allowed_paths_hint
    metadata, identity = build_run_fingerprint(
        settings,
        list(providers),
        tasks,
        repeat=repeat,
        options=options,
    )
    rows = []
    if checkpoint and checkpoint.exists():
        saved = json.loads(checkpoint.read_text(encoding="utf-8"))
        if (
            not resume
            or saved.get("metadata", {}).get("runner_version") != RUNNER_VERSION
            or saved.get("identity") != identity
        ):
            raise ValueError("结果已存在或恢复条件不相容；请使用新输出路径或匹配的 --resume")
        rows = [r for r in saved["rows"] if r.get("stop") != "cancelled"]
    elif resume:
        raise ValueError("恢复结果不存在")
    completed = {(r["provider"], r["task"], r["run"]) for r in rows}
    for name in providers:
        config = settings.select(name)
        for task in tasks:
            for run in range(1, repeat + 1):
                if (config.name, task.name, run) in completed:
                    continue
                if budget_usd is not None and (
                    any(r["cost_usd"] is None or _unknown_expert_cost(r) for r in rows)
                    or sum(r["cost_usd"] for r in rows) + estimate_usd > budget_usd
                ):
                    return rows
                row = await run_task(task, settings, config, run=run, **options)
                rows.append(row)
                if checkpoint:
                    checkpoint.parent.mkdir(parents=True, exist_ok=True)
                    temporary = checkpoint.with_suffix(checkpoint.suffix + ".tmp")
                    temporary.write_text(
                        json.dumps(
                            {"identity": identity, "metadata": metadata, "rows": rows, "summary": summarize(rows)},
                            ensure_ascii=False,
                            indent=2,
                        )
                        + "\n",
                        encoding="utf-8",
                    )
                    temporary.replace(checkpoint)
                if on_row is not None:
                    on_row(row)
                if row["stop"] == "cancelled":
                    return rows
    return rows


run_suite = evaluate


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="在隔离工作区中运行 MossCode 固定评测任务，以独立重建的无网络隐藏测试判定，仅输出脱敏统计摘要"
    )
    parser.add_argument("--config", type=Path, help="配置路径；省略时与 moss 相同的查找顺序")
    parser.add_argument(
        "--provider", action="append", help="Provider 配置名称，可重复给出以对比多个；省略时遵循配置默认值"
    )
    parser.add_argument(
        "--preset",
        choices=RUNTIME_PRESETS,
        default=None,
        help=f"运行预设：默认遵循配置（{DEFAULT_RUNTIME_PRESET}），或显式选择 {LOCAL_SMALL_PRESET}",
    )
    parser.add_argument("--offline", action="store_true", help="强制本机离线模式（仅允许回环模型并阻断命令外联）")
    parser.add_argument("--tasks", nargs="+", default=(), help="只运行名称匹配的任务，例如 'bugfix-*'")
    parser.add_argument("--repeat", type=int, default=1, help="每个任务运行几次（默认 1）")
    parser.add_argument("--timeout", type=float, default=900.0, help="每次运行的时限，秒（默认 900）")
    parser.add_argument(
        "--permission-mode", choices=MODES, default="bypassPermissions", help="权限模式（默认 bypassPermissions）"
    )
    parser.add_argument("--output", type=Path, help="保存逐次脱敏结果和汇总指纹的 JSON")
    parser.add_argument("--report", type=Path, help="保存 Markdown 报告")
    parser.add_argument("--keep", action="store_true", help="保留每次运行的临时项目（不含隐藏测试），便于查看修改")
    parser.add_argument("--list", action="store_true", help="列出任务后退出")
    parser.add_argument("--resume", action="store_true", help="恢复同指纹 --output，复用已结束尝试")
    parser.add_argument("--budget-usd", type=float, help="批次费用估计预算，需同时指定 --estimate-usd")
    parser.add_argument("--estimate-usd", type=float, help="下一次尝试的预估开销")
    parser.add_argument(
        "--finish-command", action="append", default=[], help="可见验收命令；默认关闭，不得包含隐藏判定"
    )
    parser.add_argument("--model-version", help="记录实际模型版本或权重摘要（可选元数据）")
    parser.add_argument("--quantization", help="记录量化格式，如 Q4_K_M（可选元数据）")
    parser.add_argument("--backend", help="记录推理后端与版本，如 llama.cpp / Ollama（可选元数据）")
    parser.add_argument("--template", help="记录聊天与工具模板标识（可选元数据）")
    parser.add_argument(
        "--expert-provider",
        help="启用单次专家救援的 Provider 名称；指向本机回环且无价格时作为同模型自咨询对照",
    )
    parser.add_argument(
        "--use-allowed-paths-hint",
        action="store_true",
        help="允许专家咨询参考任务的可修改路径提示（默认关闭）",
    )
    parser.add_argument(
        "--handback-requests",
        type=int,
        default=DEFAULT_HANDBACK_REQUESTS,
        help=f"救援后交回本机的模型请求上限（默认 {DEFAULT_HANDBACK_REQUESTS}）",
    )
    parser.add_argument(
        "--disable-no-progress",
        action="store_true",
        help="消融：保留无进展提醒但不按 no_progress 停止，并记录本会触发的次数",
    )
    args = parser.parse_args(argv)
    if args.resume and not args.output:
        parser.error("--resume 需要 --output")
    if (args.budget_usd is None) != (args.estimate_usd is None):
        parser.error("--budget-usd 和 --estimate-usd 需同时指定")
    import math

    if args.budget_usd is not None and (
        not math.isfinite(args.budget_usd)
        or not math.isfinite(args.estimate_usd)
        or args.budget_usd <= 0
        or args.estimate_usd <= 0
    ):
        parser.error("预算与预计开销需大于零")
    tasks = load_tasks(patterns=tuple(args.tasks))
    if args.list:
        for task in tasks:
            print(f"{task.name}\t{task.category}")
        return
    if not tasks:
        parser.exit(2, "没有匹配的任务。\n")
    if args.repeat < 1:
        parser.error("--repeat 至少为 1")
    if args.handback_requests < 1:
        parser.error("--handback-requests 至少为 1")
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("--timeout 需为有限正数")
    model_metadata = {
        key: getattr(args, key)
        for key in ("model_version", "quantization", "backend", "template")
        if getattr(args, key) is not None
    }
    try:
        settings = load_settings(args.config or find_config())
        rows = asyncio.run(
            evaluate(
                settings,
                args.provider or [None],
                tasks,
                repeat=args.repeat,
                on_row=lambda row: print(json.dumps(row, ensure_ascii=False), flush=True),
                permission_mode=args.permission_mode,
                preset=args.preset,
                offline=args.offline,
                timeout=args.timeout,
                keep=args.keep,
                finish_commands=tuple(args.finish_command),
                model_metadata=model_metadata or None,
                expert_provider=args.expert_provider,
                use_allowed_paths_hint=args.use_allowed_paths_hint,
                handback_requests=args.handback_requests,
                no_progress=not args.disable_no_progress,
                checkpoint=args.output,
                resume=args.resume,
                budget_usd=args.budget_usd,
                estimate_usd=args.estimate_usd,
            )
        )
    except (ConfigError, ValueError) as exc:
        parser.exit(1, f"MossCode: {exc}\n")
    except KeyboardInterrupt:
        parser.exit(130, "已取消评估。\n")
    planned = len(args.provider or [None]) * len(tasks) * args.repeat
    text = (
        f"已结束 {len(rows)}/{planned} 次尝试。"
        + (" 部分覆盖，不是全量成绩。" if len(rows) < planned else "")
        + "\n\n"
        + report(rows)
    )
    print(text, end="")
    if args.report:
        args.report.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
