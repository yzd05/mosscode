"""Session storage: the directory of stored tool results and compaction records,
and the JSONL transcript that lets a session be resumed."""

import json
import os
import re
import secrets
import shutil
import threading
from collections import OrderedDict
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from .checkpoints import Snapshot
from .images import ImageRef, ProcessedImage, store_image
from .messages import REMINDER, Collapse, Message, ToolResult
from .paths import SESSION_ID, mosscode_home, new_session_id, project_dir
from .serialization import jsonable, message_from_json, message_to_json
from .todo import items_from_json
from .version import version

MARKER = ".mosscode-session"
KEEP_DAYS = 30
TITLE_BYTES = 64 * 1024
TITLE_CHARS = 40
TITLE_LIMIT = 120
MESSAGE_PREFIX = b'{"type":"message"'
TITLE_PREFIXES = (b'{"type":"title"', b'{"type": "title"')
INTERRUPTED = "会话中断，这个调用可能未执行，也可能执行了但结果丢失；需要时请检查当前状态后重新执行。"


def sessions_root() -> Path:
    """The old location of tool results; no longer written, only pruned until it empties."""
    return Path.home() / ".mosscode" / "sessions"


def project_sessions(root: Path, home: Path | None = None) -> Path:
    return project_dir(root, home) / "sessions"


class Session:
    def __init__(self, directory: Path, *, id: str | None = None, transcript: Path | None = None):
        self.directory = directory.resolve()
        self.id = id or self.directory.name
        self.transcript_path = transcript

    @classmethod
    def create(cls, base: Path | None = None, now: datetime | None = None, *, lazy: bool = False) -> "Session":
        """lazy=True defers the directory to the first write, so short runs leave nothing behind."""
        base = sessions_root() if base is None else base
        stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
        session = cls(base / f"{stamp}-{secrets.token_hex(2)}")
        if not lazy:
            session.ensure()
        return session

    @classmethod
    def new(cls, root: Path, *, home: Path | None = None, now: datetime | None = None) -> "Session":
        """A fresh ID for this project; nothing is created until the first write."""
        base = project_sessions(root, home)
        while True:
            id = new_session_id(now)
            if not any(p.exists() for p in (base / id, base / f"{id}.jsonl", base / f"{id}.lock")):
                return cls(base / id, id=id, transcript=base / f"{id}.jsonl")

    @classmethod
    def from_transcript(cls, path: Path) -> "Session":
        return cls(path.with_suffix(""), id=path.stem, transcript=path)

    def ensure(self) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        marker = self.directory / MARKER
        if not marker.exists():
            marker.write_text("Created by MossCode; safe to delete.\n", encoding="utf-8")

    def persist_result(self, call_id: str, text: str) -> Path:
        """Write once per call ID; a later attempt keeps the first file."""
        self.ensure()
        name = re.sub(r"[^A-Za-z0-9_.-]", "_", call_id)[:100].strip(".") or secrets.token_hex(4)
        path = self.directory / "tool-results" / f"{name}.txt"
        path.parent.mkdir(exist_ok=True)
        try:
            with path.open("x", encoding="utf-8", newline="") as stream:
                stream.write(text)
        except FileExistsError:
            pass
        return path

    def store_image(self, image: ProcessedImage, alt: str) -> ImageRef:
        """images/<sha256 prefix>.<ext>: the same image is stored once."""
        self.ensure()
        return store_image(self.directory / "images", image, alt)

    def write_record(self, text: str, name: str = "compact") -> Path:
        """<name>-<n>.md with the next free n; earlier records are never overwritten."""
        self.ensure()
        number = 1
        while True:
            path = self.directory / f"{name}-{number}.md"
            try:
                with path.open("x", encoding="utf-8", newline="") as stream:
                    stream.write(text)
                return path
            except FileExistsError:
                number += 1


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def message_record(message: Message) -> dict:
    return {"type": "message", "time": _now(), "message": message_to_json(message)}


def compact_record(boundary: Message, keep: int, record: str | None) -> dict:
    """The history became the boundary plus the last `keep` messages."""
    return {"type": "compact", "time": _now(), "boundary": message_to_json(boundary), "keep": keep, "record": record}


def collapse_record(collapse: Collapse) -> dict:
    """Requests replace the history from the previous collapse up to `end` with the summary; the history stays."""
    summary = message_to_json(collapse.summary)
    return {"type": "collapse", "time": _now(), "end": collapse.end, "summary": summary, "record": collapse.record}


def _collapse(record: dict, collapses: Sequence[Collapse], history: Sequence[Message], images, lost) -> Collapse:
    end, path = record.get("end"), record.get("record")
    start = collapses[-1].end if collapses else 0
    if type(end) is not int or not start < end <= len(history) or (path is not None and not isinstance(path, str)):
        raise ValueError("collapse 记录不合法")
    return Collapse(end, message_from_json(record.get("summary"), images, lost), path)


def clear_record(results) -> dict:
    """Older tool results became notes: call ID -> what the result reads now."""
    changed = {id: {"output": r.output, "details": jsonable(r.details)} for id, r in results.items()}
    return {"type": "clear", "time": _now(), "results": changed}


def rewind_record(keep: int, message: str) -> dict:
    """/rewind: the history became its first `keep` messages, ending before `message`."""
    return {"type": "rewind", "time": _now(), "keep": keep, "message": message}


def checkpoint_record(message: str, path: str, blob: str | None, too_large: bool = False) -> dict:
    """The content of path before the first edit after `message`; blob None means it did not exist."""
    record = {"type": "checkpoint", "time": _now(), "message": message, "path": path, "blob": blob}
    if too_large:
        record["too_large"] = True
    return record


def skill_record(name: str, arguments: str, pinned: bool) -> dict:
    """A skill was used; pinned when its SOP went into <active-skills>."""
    return {"type": "skill", "time": _now(), "name": name, "arguments": arguments, "pinned": pinned}


def todo_record(items, keep: int) -> dict:
    """The checklist after a todo_write; keep is the history length that includes the call's response."""
    return {"type": "todo", "time": _now(), "keep": keep, "todos": [item.to_json() for item in items]}


GOAL_EVENTS = frozenset({"set", "cleared", "achieved", "impossible"})


def goal_record(event: str, condition: str, reason: str = "") -> dict:
    """/goal: event is set, cleared, achieved or impossible; the latest record says whether a goal is still open."""
    return {"type": "goal", "time": _now(), "event": event, "condition": condition, "reason": reason}


def provider_record(name: str, protocol: str, model: str) -> dict:
    """Earlier messages lose their native data, as in a /model switch."""
    return {"type": "provider", "time": _now(), "name": name, "protocol": protocol, "model": model}


def _clean_title(title: str) -> str:
    return " ".join(title.splitlines()).strip()[:TITLE_LIMIT]


def title_record(title: str) -> dict:
    """Custom session title set by /rename or /fork; the latest non-empty one wins."""
    return {"type": "title", "time": _now(), "title": _clean_title(title)}


class SessionLocked(Exception):
    pass


def _lock(stream) -> None:
    if os.name == "nt":
        import msvcrt

        stream.seek(0)
        msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


class Lock:
    """An OS lock on <id>.lock: released by the system when the process exits or crashes."""

    def __init__(self, path: Path):
        self.path = path
        self._stream = None

    @property
    def held(self) -> bool:
        return self._stream is not None

    def acquire(self) -> None:
        if self._stream is not None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        stream = self.path.open("a+b")
        try:
            _lock(stream)
        except OSError:
            stream.close()
            raise SessionLocked("该会话正在另一个 MossCode 中使用。") from None
        self._stream = stream

    def release(self) -> None:
        stream, self._stream = self._stream, None
        if stream is None:
            return
        if os.name == "nt":
            import msvcrt

            try:
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
        stream.close()


def is_locked(lock_path: Path) -> bool:
    if not lock_path.exists():
        return False
    probe = Lock(lock_path)
    try:
        probe.acquire()
    except (SessionLocked, OSError):
        return True
    probe.release()
    return False


def _repair_tail(path: Path) -> None:
    """Cut a half-written last line so the next record starts on its own line."""
    with path.open("r+b") as stream:
        size = stream.seek(0, os.SEEK_END)
        if size == 0:
            return
        stream.seek(size - 1)
        if stream.read(1) == b"\n":
            return
        position = size
        while position > 0:
            start = max(0, position - 65536)
            stream.seek(start)
            chunk = stream.read(position - start)
            index = chunk.rfind(b"\n")
            if index >= 0:
                stream.truncate(start + index + 1)
                return
            position = start
        stream.truncate(0)


class Transcript:
    """Append-only JSONL: one complete line per write; the first failure stops writing for this session."""

    def __init__(self, session: Session, cwd: Path):
        self.session, self.cwd = session, cwd
        self.path = session.transcript_path
        self.lock = Lock(self.path.with_suffix(".lock"))
        self.failed: str | None = None
        self._stream = None
        self._guard = threading.Lock()

    def open_existing(self) -> None:
        """Resume: lock first, then repair and continue the same file."""
        self.lock.acquire()
        try:
            _repair_tail(self.path)
            self._stream = self.path.open("ab")
        except OSError:
            self.lock.release()
            raise

    def _create(self) -> None:
        self.lock.acquire()
        self._stream = self.path.open("xb")
        self._write(
            {
                "type": "session",
                "v": 1,
                "id": self.session.id,
                "cwd": str(self.cwd),
                "created": _now(),
                "mosscode": version(),
            }
        )

    def _write(self, record: dict) -> None:
        line = json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n"
        self._stream.write(line.encode("utf-8"))
        self._stream.flush()

    def append(self, record: dict) -> str | None:
        """None on success (or after an earlier failure); the one-time notice on the first failure."""
        with self._guard:
            if self.failed is not None:
                return None
            try:
                if self._stream is None:
                    self._create()
                self._write(record)
                return None
            except (OSError, SessionLocked, ValueError, TypeError) as exc:
                self.failed = getattr(exc, "strerror", None) or str(exc) or type(exc).__name__
                self.close()
                return f"会话存档写入失败：{self.failed}，本会话之后的消息不会被保存。"

    def close(self) -> None:
        stream, self._stream = self._stream, None
        if stream is not None:
            try:
                stream.close()
            except OSError:
                pass
        self.lock.release()


@dataclass(frozen=True)
class SessionSummary:
    id: str
    path: Path
    modified: datetime
    title: str
    messages: int
    locked: bool


def _first_user_line(data: Any) -> str | None:
    message = data.get("message") if isinstance(data, dict) else None
    if not isinstance(message, dict) or message.get("role") != "user" or message.get("synthetic") is not None:
        return None
    command = message.get("command")
    text = (
        command.strip()
        if isinstance(command, str)
        else "".join(
            b.get("text", "")
            for b in message.get("content", [])
            if isinstance(b, dict) and b.get("kind") == "text" and isinstance(b.get("text"), str)
        ).strip()
    )
    return text.splitlines()[0][:TITLE_CHARS] if text else None


def _extract_title(line: bytes) -> str | None:
    if not line.startswith(TITLE_PREFIXES):
        return None
    try:
        data = json.loads(line)
    except ValueError:
        return None
    raw = data.get("title") if isinstance(data, dict) else None
    clean = _clean_title(raw) if isinstance(raw, str) else ""
    return clean or None


_TRANSCRIPT_META_CACHE: OrderedDict[tuple[str, int, int], tuple[str, int]] = OrderedDict()
_META_CACHE_MAX = 512
_META_LOCK = threading.Lock()
_META_DISK_FILENAME = "session-meta-v1.json"
_MSG_NL_PREFIX = b"\n" + MESSAGE_PREFIX
_TITLE_NL_PREFIXES = tuple(b"\n" + prefix for prefix in TITLE_PREFIXES)


def _clear_transcript_cache() -> None:
    with _META_LOCK:
        _TRANSCRIPT_META_CACHE.clear()


def _latest_title_in_chunk(buf: bytes) -> str | None:
    best_pos = -1
    for prefix, nl_prefix in zip(TITLE_PREFIXES, _TITLE_NL_PREFIXES):
        pos = buf.rfind(nl_prefix)
        if pos != -1:
            cand = pos + 1
            if cand > best_pos:
                best_pos = cand
        elif best_pos < 0 and buf.startswith(prefix):
            best_pos = 0
    while best_pos >= 0:
        nl = buf.find(b"\n", best_pos)
        line = buf[best_pos:] if nl < 0 else buf[best_pos:nl]
        title = _extract_title(line)
        if title:
            return title
        if best_pos == 0:
            return None
        next_pos = -1
        for prefix, nl_prefix in zip(TITLE_PREFIXES, _TITLE_NL_PREFIXES):
            pos = buf.rfind(nl_prefix, 0, best_pos)
            if pos != -1:
                cand = pos + 1
                if cand > next_pos:
                    next_pos = cand
            elif next_pos < 0 and buf.startswith(prefix):
                next_pos = 0
        best_pos = next_pos
    return None


def _inspect_transcript(path: Path) -> tuple[str, int]:
    """Single-pass scan returning (title, message_count) without splitting 1 MiB chunks."""
    custom: str | None = None
    count = 0
    msg_tail = b""
    line_carry = b""
    head = b""
    first = True
    tail_keep = len(_MSG_NL_PREFIX) - 1
    try:
        with path.open("rb") as stream:
            while chunk := stream.read(1 << 20):
                if first:
                    if chunk.startswith(MESSAGE_PREFIX):
                        count += 1
                    head = chunk[:TITLE_BYTES]
                    first = False
                elif len(head) < TITLE_BYTES:
                    head += chunk[: TITLE_BYTES - len(head)]
                msg_data = msg_tail + chunk
                count += msg_data.count(_MSG_NL_PREFIX)
                msg_tail = msg_data[-tail_keep:]
                data = line_carry + chunk
                cut = data.rfind(b"\n")
                if cut < 0:
                    line_carry = data
                    continue
                complete, line_carry = data[:cut], data[cut + 1 :]
                found = _latest_title_in_chunk(complete)
                if found:
                    custom = found
            if line_carry:
                found = _latest_title_in_chunk(line_carry)
                if found:
                    custom = found
    except OSError:
        return "（无标题）", 0
    if custom:
        return custom, count
    for line in head.split(b"\n"):
        if line.startswith(MESSAGE_PREFIX):
            try:
                title = _first_user_line(json.loads(line))
            except ValueError:
                continue
            if title:
                return title, count
    return "（无标题）", count


def _cached_meta(path: Path) -> tuple[str, int]:
    try:
        st = path.stat()
    except OSError:
        return "（无标题）", 0
    key = (os.path.normcase(str(path)), st.st_mtime_ns, st.st_size)
    with _META_LOCK:
        hit = _TRANSCRIPT_META_CACHE.get(key)
        if hit is not None:
            _TRANSCRIPT_META_CACHE.move_to_end(key)
            return hit
    result = _inspect_transcript(path)
    with _META_LOCK:
        _TRANSCRIPT_META_CACHE[key] = result
        _TRANSCRIPT_META_CACHE.move_to_end(key)
        while len(_TRANSCRIPT_META_CACHE) > _META_CACHE_MAX:
            _TRANSCRIPT_META_CACHE.popitem(last=False)
    return result


def _load_disk_meta(home: Path | None) -> dict[str, tuple[int, int, str, int]]:
    cache_path = mosscode_home(home) / "cache" / _META_DISK_FILENAME
    try:
        raw = json.loads(cache_path.read_bytes())
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict) or raw.get("version") != 1 or not isinstance(raw.get("entries"), dict):
        return {}
    out: dict[str, tuple[int, int, str, int]] = {}
    for k, v in raw["entries"].items():
        if (
            isinstance(k, str)
            and isinstance(v, list)
            and len(v) == 4
            and isinstance(v[0], int)
            and isinstance(v[1], int)
            and isinstance(v[2], str)
            and isinstance(v[3], int)
        ):
            out[k] = (v[0], v[1], v[2], v[3])
    return out


def _save_disk_meta(home: Path | None, entries: dict[str, tuple[int, int, str, int]]) -> None:
    cache_path = mosscode_home(home) / "cache" / _META_DISK_FILENAME
    if len(entries) > 256:
        kept = sorted(entries.items(), key=lambda item: item[1][0], reverse=True)[:256]
        entries = dict(kept)
    payload = json.dumps(
        {"version": 1, "entries": {k: list(v) for k, v in entries.items()}},
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    temp = cache_path.with_name(f".{cache_path.name}.{secrets.token_hex(4)}.tmp")
    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        temp.write_bytes(payload)
        os.replace(temp, cache_path)
    except OSError:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass


def read_title(path: Path) -> str:
    """Latest non-empty title record anywhere in the file, or the first real user message in the first 64 KiB."""
    return _cached_meta(path)[0]


def write_title(
    session: Session,
    title: str,
    *,
    transcript: Transcript | None = None,
    cwd: Path | None = None,
) -> str:
    """Append a title record to the session's transcript, reusing an open Transcript when provided."""
    if session.transcript_path is None:
        raise ValueError("该会话没有存档路径。")
    clean = _clean_title(title)
    if not clean:
        raise ValueError("会话标题不能为空。")
    record = title_record(clean)
    if transcript is not None:
        notice = transcript.append(record)
        if notice or transcript.failed:
            raise OSError(transcript.failed or notice)
        return clean
    writer = Transcript(session, (cwd or session.directory.parent).resolve())
    try:
        if session.transcript_path.is_file():
            writer.open_existing()
        notice = writer.append(record)
        if notice or writer.failed:
            raise OSError(writer.failed or notice)
    finally:
        writer.close()
    return clean


def _copy_transcript_with_id(source: Path, target: Path, session_id: str) -> None:
    """Copy a JSONL transcript while updating its leading `session` header record to `session_id`."""
    with source.open("rb") as src, target.open("xb") as dst:
        first = src.readline()
        if first:
            try:
                header = json.loads(first)
            except ValueError:
                header = None
            if isinstance(header, dict) and header.get("type") == "session":
                header["id"] = session_id
                first = (json.dumps(header, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
            dst.write(first)
        shutil.copyfileobj(src, dst)


def fork_session(session: Session, root: Path, *, home: Path | None = None, title: str = "") -> Session:
    """Copy a persisted session and its sidecar directory to a new session ID, leaving the original intact."""
    source = session.transcript_path
    if source is None or not source.is_file():
        raise ValueError("当前会话尚无存档记录，不能创建分支。")
    old_title = read_title(source)
    clean = _clean_title(title)
    branch_title = clean if clean else _clean_title(f"{old_title} (分支)")
    target = Session.new(root, home=home)
    assert target.transcript_path is not None
    target.transcript_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        _copy_transcript_with_id(source, target.transcript_path, target.id)
        if session.directory.is_dir():
            shutil.copytree(session.directory, target.directory, dirs_exist_ok=True)
        write_title(target, branch_title, cwd=root)
    except Exception:
        target.transcript_path.unlink(missing_ok=True)
        target.transcript_path.with_suffix(".lock").unlink(missing_ok=True)
        if target.directory.is_dir():
            shutil.rmtree(target.directory, ignore_errors=True)
        raise
    return target


def count_messages(path: Path) -> int:
    """Lines starting with {"type":"message", counted on bytes without parsing JSON."""
    return _cached_meta(path)[1]


def _scan_session_files(base: Path) -> tuple[list[tuple[float, int, int, str, Path]], set[str]]:
    stamped: list[tuple[float, int, int, str, Path]] = []
    locks: set[str] = set()
    try:
        with os.scandir(base) as it:
            for entry in it:
                name = entry.name
                if name.endswith(".lock"):
                    locks.add(name)
                    continue
                if not name.endswith(".jsonl"):
                    continue
                stem = name[:-6]
                if not SESSION_ID.fullmatch(stem):
                    continue
                try:
                    st = entry.stat(follow_symlinks=True)
                except OSError:
                    continue
                stamped.append((st.st_mtime, st.st_mtime_ns, st.st_size, stem, Path(entry.path)))
    except OSError:
        return [], set()
    stamped.sort(key=lambda item: item[0], reverse=True)
    return stamped, locks


def recent_session_ids(
    root: Path,
    *,
    home: Path | None = None,
    limit: int = 20,
    exclude: str | None = None,
) -> list[str]:
    """Newest session IDs for this project without opening any transcript file."""
    stamped, _ = _scan_session_files(project_sessions(root, home))
    ids: list[str] = []
    for _, _, _, stem, _ in stamped:
        if exclude is not None and stem == exclude:
            continue
        ids.append(stem)
        if len(ids) >= limit:
            break
    return ids


def latest_session_id(root: Path, *, home: Path | None = None, exclude: str | None = None) -> str | None:
    """Newest session ID for this project other than `exclude`, or None."""
    ids = recent_session_ids(root, home=home, limit=1, exclude=exclude)
    return ids[0] if ids else None


def list_sessions(root: Path, *, home: Path | None = None, limit: int = 20) -> list[SessionSummary]:
    base = project_sessions(root, home)
    stamped, locks = _scan_session_files(base)
    if not stamped:
        return []
    selected = stamped[:limit]
    resolved_meta: dict[str, tuple[str, int]] = {}
    missing: list[tuple[str, int, int, Path]] = []
    with _META_LOCK:
        for _, mtime_ns, size, stem, path in selected:
            norm = os.path.normcase(str(path))
            hit = _TRANSCRIPT_META_CACHE.get((norm, mtime_ns, size))
            if hit is not None:
                _TRANSCRIPT_META_CACHE.move_to_end((norm, mtime_ns, size))
                resolved_meta[stem] = hit
            else:
                missing.append((stem, mtime_ns, size, path))
    if missing:
        disk = _load_disk_meta(home)
        dirty = False
        new_mem: list[tuple[tuple[str, int, int], tuple[str, int]]] = []
        for stem, mtime_ns, size, path in missing:
            norm = os.path.normcase(str(path))
            disk_row = disk.get(norm)
            if disk_row is not None and disk_row[0] == mtime_ns and disk_row[1] == size:
                meta = (disk_row[2], disk_row[3])
            else:
                meta = _inspect_transcript(path)
                disk[norm] = (mtime_ns, size, meta[0], meta[1])
                dirty = True
            resolved_meta[stem] = meta
            new_mem.append(((norm, mtime_ns, size), meta))
        with _META_LOCK:
            for key, meta in new_mem:
                _TRANSCRIPT_META_CACHE[key] = meta
                _TRANSCRIPT_META_CACHE.move_to_end(key)
            while len(_TRANSCRIPT_META_CACHE) > _META_CACHE_MAX:
                _TRANSCRIPT_META_CACHE.popitem(last=False)
        if dirty:
            _save_disk_meta(home, disk)
    out: list[SessionSummary] = []
    for mtime, _, _, stem, path in selected:
        title, msg_count = resolved_meta[stem]
        lock_name = f"{stem}.lock"
        locked = lock_name in locks and is_locked(path.with_suffix(".lock"))
        out.append(SessionSummary(stem, path, datetime.fromtimestamp(mtime), title, msg_count, locked))
    return out


def find_session(root: Path, id: str, *, home: Path | None = None) -> Path | None:
    path = project_sessions(root, home) / f"{id}.jsonl"
    return path if SESSION_ID.fullmatch(id) and path.is_file() else None


@dataclass(frozen=True)
class Restored:
    id: str
    history: list[Message]
    skipped: int = 0
    interrupted: int = 0
    unanswered: tuple[str, ...] = ()
    last_time: datetime | None = None
    title: str = "（无标题）"
    stripped: bool = False
    skills: tuple[tuple[str, str, bool], ...] = ()
    lost_images: int = 0
    snapshots: tuple[Snapshot, ...] = ()
    marks: dict[str, int] = field(default_factory=dict)
    todos: tuple = ()
    goal: str | None = None
    collapses: tuple[Collapse, ...] = ()


def _apply_clear(history: Sequence[Message], results) -> list[Message]:
    if not isinstance(results, dict):
        raise ValueError("clear 记录不合法")
    changed = {}
    for id, value in results.items():
        if not isinstance(value, dict) or not isinstance(value.get("output"), str):
            raise ValueError("clear 记录不合法")
        changed[id] = (value["output"], value["details"] if isinstance(value.get("details"), dict) else {})
    updated = []
    for message in history:
        if any(r.call_id in changed for r in message.tool_results):
            message = replace(
                message,
                tool_results=tuple(
                    replace(r, output=changed[r.call_id][0], details=changed[r.call_id][1])
                    if r.call_id in changed
                    else r
                    for r in message.tool_results
                ),
            )
        updated.append(message)
    return updated


def _strip(history: Sequence[Message]) -> list[Message]:
    return [replace(m, protocol=None, native=()) for m in history]


def _time(record: dict) -> datetime | None:
    value = record.get("time", record.get("created"))
    try:
        stamp = datetime.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        return None
    if stamp is not None and stamp.tzinfo is None:
        stamp = stamp.astimezone()
    return stamp


def repair(history: Sequence[Message]) -> tuple[list[Message], int]:
    """Pair every tool call with a result: orphan results go, missing ones become `interrupted`."""
    repaired, filled = [], 0
    index = 0
    while index < len(history):
        message = history[index]
        index += 1
        if message.role == "tool":
            continue
        repaired.append(message)
        if message.role != "assistant" or not message.tool_calls:
            continue
        found = {}
        if index < len(history) and history[index].role == "tool":
            found = {r.call_id: r for r in history[index].tool_results}
            index += 1
        results = []
        for call in message.tool_calls:
            result = found.get(call.id)
            if result is None:
                result = ToolResult(call.id, call.name, INTERRUPTED, True, "interrupted", {"executed": None})
                filled += 1
            results.append(result)
        repaired.append(Message("tool", (), tool_results=tuple(results)))
    return repaired, filled


def load_session(path: Path, provider: tuple[str, str] | None = None) -> Restored:
    """Replay the records. provider is the current (name, protocol)."""
    history: list[Message] = []
    skipped, last_time, last_provider = 0, None, None
    skills: list[tuple[str, str, bool]] = []
    snapshots: list[Snapshot] = []
    marks: dict[str, int] = {}
    todos: list[tuple[int, tuple]] = []
    goal: str | None = None
    custom_title: str | None = None
    collapses: list[Collapse] = []
    images, lost = path.with_suffix("") / "images", []
    with path.open("rb") as stream:
        for raw in stream:
            if not raw.strip():
                continue
            try:
                record = json.loads(raw)
                if not isinstance(record, dict) or not isinstance(record.get("type"), str):
                    raise ValueError("记录类型不合法")
                kind = record["type"]
                if kind == "message":
                    message = message_from_json(record.get("message"), images, lost)
                    history.append(message)
                    if message.id is not None and message.role == "user" and message.synthetic is None:
                        marks[message.id] = _mark(snapshots, message.id)
                elif kind == "checkpoint":
                    snapshots.append(_snapshot(record))
                elif kind == "rewind":
                    keep = record.get("keep")
                    if type(keep) is not int or keep < 0:
                        raise ValueError("keep 不合法")
                    history = history[:keep]
                    todos = [entry for entry in todos if entry[0] <= keep]
                    collapses = [collapse for collapse in collapses if collapse.end <= keep]
                elif kind == "compact":
                    keep = record.get("keep")
                    if type(keep) is not int or keep < 0:
                        raise ValueError("keep 不合法")
                    boundary = message_from_json(record.get("boundary"), images, lost)
                    history = [boundary] + (history[len(history) - min(keep, len(history)) :] if keep else [])
                    todos = [(0, todos[-1][1])] if todos else []
                    collapses = []
                elif kind == "collapse":
                    collapses.append(_collapse(record, collapses, history, images, lost))
                elif kind == "clear":
                    history = _apply_clear(history, record.get("results"))
                elif kind == "provider":
                    if not isinstance(record.get("name"), str) or not isinstance(record.get("protocol"), str):
                        raise ValueError("provider 记录不合法")
                    history = _strip(history)
                    last_provider = (record["name"], record["protocol"])
                elif kind == "skill":
                    name, arguments, pinned = record.get("name"), record.get("arguments", ""), record.get("pinned")
                    if (
                        not isinstance(name, str)
                        or not name
                        or not isinstance(arguments, str)
                        or not isinstance(pinned, bool)
                    ):
                        raise ValueError("skill 记录不合法")
                    skills.append((name, arguments, pinned))
                elif kind == "todo":
                    keep = record.get("keep")
                    if type(keep) is not int or keep < 0:
                        raise ValueError("keep 不合法")
                    todos.append((keep, items_from_json(record.get("todos"))))
                elif kind == "goal":
                    event, condition = record.get("event"), record.get("condition")
                    if event not in GOAL_EVENTS or not isinstance(condition, str) or not condition:
                        raise ValueError("goal 记录不合法")
                    goal = condition if event == "set" else None
                elif kind == "title":
                    raw_title = record.get("title")
                    if not isinstance(raw_title, str) or not _clean_title(raw_title):
                        raise ValueError("title 记录不合法")
                    custom_title = _clean_title(raw_title)
                elif kind != "session":
                    pass
            except (ValueError, TypeError, KeyError, UnicodeError):
                skipped += 1
                continue
            last_time = _time(record) or last_time
    stripped = False
    if provider is not None:
        if last_provider is not None:
            differs = last_provider != tuple(provider)
        else:
            protocol = next((m.protocol for m in reversed(history) if m.protocol), None)
            differs = protocol is not None and protocol != provider[1]
        if differs and any(m.protocol or m.native for m in history):
            history, stripped = _strip(history), True
    repaired, filled = repair(history)
    if filled or len(repaired) != len(history):
        collapses = []
    history = repaired
    unanswered = []
    while history and history[-1].role == "user" and history[-1].synthetic in (None, REMINDER):
        message = history.pop()
        if message.synthetic is None:
            unanswered.insert(0, message.shown)
    collapses = [collapse for collapse in collapses if collapse.end <= len(history)]
    return Restored(
        path.stem,
        history,
        skipped,
        filled,
        tuple(unanswered),
        last_time,
        custom_title or read_title(path),
        stripped,
        tuple(skills),
        len(lost),
        tuple(snapshots),
        marks,
        todos[-1][1] if todos else (),
        goal,
        tuple(collapses),
    )


def _snapshot(record: dict) -> Snapshot:
    message, path, blob = record.get("message"), record.get("path"), record.get("blob")
    too_large = record.get("too_large", False)
    if not isinstance(message, str) or not isinstance(path, str) or not path or not isinstance(too_large, bool):
        raise ValueError("checkpoint 记录不合法")
    if blob is not None and (not isinstance(blob, str) or not re.fullmatch(r"[0-9a-f]{32}", blob)):
        raise ValueError("checkpoint 记录不合法")
    return Snapshot(message, path, blob, too_large)


def _mark(snapshots: list[Snapshot], message: str) -> int:
    """Snapshots before the message; a sub-agent's write can land between its turn starting and its record."""
    mark = len(snapshots)
    while mark and snapshots[mark - 1].message == message:
        mark -= 1
    return mark


def prune_sessions(base: Path | None = None, now: datetime | None = None, days: int = KEEP_DAYS) -> int:
    """Delete old session directories this program created (marked); anything else is left alone."""
    base = sessions_root() if base is None else base
    cutoff = ((now or datetime.now()) - timedelta(days=days)).timestamp()
    removed = 0
    try:
        children = list(base.iterdir())
    except OSError:
        return 0
    for child in children:
        marker = child / MARKER
        try:
            if child.is_dir() and not child.is_symlink() and marker.is_file() and marker.stat().st_mtime < cutoff:
                shutil.rmtree(child)
                removed += 1
        except OSError:
            continue
    return removed


def _prune_project(base: Path, cutoff: float) -> int:
    try:
        children = list(base.iterdir())
    except OSError:
        return 0
    ids = {child.stem if child.suffix in {".jsonl", ".lock"} else child.name for child in children}
    removed = 0
    for id in sorted(i for i in ids if SESSION_ID.fullmatch(i)):
        transcript, directory, lock = base / f"{id}.jsonl", base / id, base / f"{id}.lock"
        marked = directory.is_dir() and not directory.is_symlink() and (directory / MARKER).is_file()
        try:
            if transcript.is_file():
                modified = transcript.stat().st_mtime
            elif marked:
                modified = (directory / MARKER).stat().st_mtime
            else:
                continue
            if modified >= cutoff or is_locked(lock):
                continue
            if transcript.is_file():
                transcript.unlink()
            if marked:
                shutil.rmtree(directory)
            lock.unlink(missing_ok=True)
            removed += 1
        except OSError:
            continue
    return removed


def prune_all(home: Path | None = None, now: datetime | None = None, days: int = KEEP_DAYS) -> int:
    """Startup cleanup: every project's sessions, then the old location of tool results."""
    root = mosscode_home(home)
    cutoff = ((now or datetime.now()) - timedelta(days=days)).timestamp()
    removed = 0
    try:
        projects = list((root / "projects").iterdir())
    except OSError:
        projects = []
    for project in projects:
        removed += _prune_project(project / "sessions", cutoff)
    return removed + prune_sessions(root / "sessions", now, days)
