"""Model facts (context window, output limit, prices, vision) from a snapshot of LiteLLM's model list.

Only the data is used, never the LiteLLM package. Lookups are exact: a near miss could give a window
twice too large or too small, which is worse than the plain default and a hint to configure it.
"""

import gzip
import json
import os
import re
import secrets
import threading
import time
from collections.abc import Sequence
from contextlib import suppress
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from importlib.resources import files
from pathlib import Path
from urllib.parse import urlsplit

from .paths import mosscode_home

SOURCE = "https://raw.githubusercontent.com/BerriAI/litellm/main/model_prices_and_context_window.json"
LICENSE = (
    "Model data from LiteLLM (https://github.com/BerriAI/litellm), MIT License, Copyright (c) 2023 Berri AI. "
    "Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated "
    'documentation files (the "Software"), to deal in the Software without restriction, including without '
    "limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the "
    "Software, and to permit persons to whom the Software is furnished to do so, subject to the following "
    "conditions: The above copyright notice and this permission notice shall be included in all copies or "
    'substantial portions of the Software. THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, '
    "EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR "
    "PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, "
    "DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN "
    "CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE."
)
MODES = {"chat", "responses"}
FIELDS = (
    "litellm_provider",
    "max_input_tokens",
    "max_output_tokens",
    "input_cost_per_token",
    "output_cost_per_token",
    "cache_read_input_token_cost",
    "cache_creation_input_token_cost",
    "supports_vision",
    "supports_reasoning",
    "supports_adaptive_thinking",
    "thinking_always_on",
    "supports_none_reasoning_effort",
    "supports_minimal_reasoning_effort",
)
OLDEST_FIELDS = 8
FILE_NAME = "models.json.gz"
HOST_PROVIDERS = {
    "api.anthropic.com": ("anthropic",),
    "api.openai.com": ("openai",),
    "api.deepseek.com": ("deepseek",),
    "api.moonshot.cn": ("moonshot",),
    "api.moonshot.ai": ("moonshot",),
    "api.z.ai": ("zai",),
    "open.bigmodel.cn": ("bigmodel", "zai"),
    "dashscope.aliyuncs.com": ("dashscope",),
    "dashscope-intl.aliyuncs.com": ("dashscope",),
    "generativelanguage.googleapis.com": ("gemini",),
    "api.x.ai": ("xai",),
    "api.mistral.ai": ("mistral",),
    "api.minimax.io": ("minimax",),
    "api.minimaxi.com": ("minimax",),
    "ark.cn-beijing.volces.com": ("volcengine",),
    "localhost:11434": ("ollama",),
    "127.0.0.1:11434": ("ollama",),
}
PROTOCOL_PROVIDERS = {
    "anthropic-messages": ("anthropic",),
    "openai-responses": ("openai",),
    "openai-chat-completions": ("openai",),
}


@dataclass(frozen=True)
class ModelInfo:
    name: str
    provider: str
    context_window: int | None
    max_output_tokens: int | None
    input_price: float | None
    output_price: float | None
    cache_read_price: float | None
    cache_write_price: float | None
    vision: bool | None
    reasoning: bool | None = None
    adaptive: bool | None = None
    always_on: bool | None = None
    none_effort: bool | None = None
    minimal_effort: bool | None = None

    @property
    def priced(self) -> bool:
        return self.input_price is not None and self.output_price is not None


@dataclass(frozen=True)
class Catalog:
    models: dict[str, ModelInfo]
    fetched: str
    path: Path | None
    problem: str | None = None

    def get(self, name: str) -> ModelInfo | None:
        return self.models.get(name)

    def search(self, keyword: str) -> list[ModelInfo]:
        keyword = keyword.casefold()
        return [info for name, info in self.models.items() if keyword in name.casefold()]


def _number(value) -> float | None:
    return float(value) if type(value) in (int, float) and value >= 0 else None


def _count(value) -> int | None:
    return int(value) if type(value) in (int, float) and value > 0 else None


def slim(raw: dict, fetched: str | None = None) -> dict:
    """LiteLLM's file reduced to chat models and the fields used here, with its source and license."""
    models = {}
    for name, entry in raw.items():
        if not isinstance(entry, dict) or entry.get("mode") not in MODES or not isinstance(name, str):
            continue
        row = [entry.get(field) for field in FIELDS]
        if not isinstance(row[0], str):
            continue
        row[1:3] = [_count(value) for value in row[1:3]]
        row[3:7] = [_number(value) for value in row[3:7]]
        row[7:] = [value if isinstance(value, bool) else None for value in row[7:]]
        row[8] = row[8] is True
        models[name] = row
    return {
        "source": SOURCE,
        "fetched": fetched or date.today().isoformat(),
        "license": LICENSE,
        "fields": FIELDS,
        "models": models,
    }


def encode(data: dict) -> bytes:
    return gzip.compress(json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode("utf-8"), mtime=0)


def decode(blob: bytes, path: Path | None = None) -> Catalog:
    data = json.loads(gzip.decompress(blob).decode("utf-8"))
    fields = list(data.get("fields", ()))
    if len(fields) < OLDEST_FIELDS or fields != list(FIELDS[: len(fields)]) or not isinstance(data.get("models"), dict):
        raise ValueError("unexpected layout")
    models = {name: ModelInfo(name, *row[: len(FIELDS)]) for name, row in data["models"].items()}
    return Catalog(models, str(data.get("fetched", "")), path)


def user_path(home: Path | None = None) -> Path:
    return mosscode_home(home) / FILE_NAME


@lru_cache(maxsize=1)
def _packaged() -> Catalog:
    return decode((files("mosscode") / "data" / FILE_NAME).read_bytes())


@lru_cache(maxsize=4)
def _user(path: Path, stamp: tuple[int, int]) -> Catalog:
    return decode(path.read_bytes(), path)


def load_catalog(home: Path | None = None) -> Catalog:
    """The user's copy from `moss models update` when it exists and parses, otherwise the packaged one."""
    path = user_path(home)
    try:
        stat = path.stat()
    except OSError:
        return _packaged()
    try:
        return _user(path, (stat.st_mtime_ns, stat.st_size))
    except (OSError, ValueError, TypeError, EOFError):
        packaged = _packaged()
        problem = f"模型目录 {path} 无法读取，已改用随程序发布的目录；重新运行 moss models update 可修复。"
        return Catalog(packaged.models, packaged.fetched, None, problem)


def providers_for(base_url: str | None, protocol: str | None) -> tuple[str, ...]:
    if base_url:
        parts = urlsplit(base_url if "://" in base_url else f"https://{base_url}")
        netloc, host = parts.netloc.lower(), (parts.hostname or "").lower()
        return HOST_PROVIDERS.get(netloc) or HOST_PROVIDERS.get(host, ())
    return PROTOCOL_PROVIDERS.get(protocol or "", ())


def lookup(
    model: str,
    *,
    base_url: str | None = None,
    protocol: str | None = None,
    alias: str | None = None,
    catalog: Catalog | None = None,
) -> ModelInfo | None:
    """The entry for a configured model; alias (catalog_model) names the entry outright."""
    catalog = catalog or load_catalog()
    if alias:
        return catalog.get(alias) or lookup(alias, base_url=base_url, protocol=protocol, catalog=catalog)
    for provider in providers_for(base_url, protocol):
        info = catalog.get(f"{provider}/{model}")
        if info is None and (bare := catalog.get(model)) is not None and bare.provider == provider:
            info = bare
        if info is not None:
            return info
    if (info := catalog.get(model)) is not None:
        return info
    prefix, _, rest = model.partition("/")
    if rest and (info := catalog.get(rest)) is not None and info.provider == prefix:
        return info
    if model.startswith("models/"):
        bare = model.removeprefix("models/")
        if bare:
            return lookup(bare, base_url=base_url, protocol=protocol, catalog=catalog)
    return None


def save(blob: bytes, home: Path | None = None) -> Path:
    """Replace the user's copy atomically; a failed write leaves the old one."""
    path = user_path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f".{secrets.token_hex(4)}.tmp")
    try:
        partial.write_bytes(blob)
        os.replace(partial, path)
    finally:
        partial.unlink(missing_ok=True)
    return path


def tokens_label(count: int | None) -> str:
    """1000000 → 1M, 1048576 → 1M, 393216 → 384K, 128000 → 128K."""
    if count is None:
        return "?"
    for unit, sizes in (("M", (1_000_000, 1_048_576)), ("K", (1000, 1024))):
        for size in sizes:
            if count >= size and count % size == 0:
                return f"{count // size}{unit}"
    if count >= 1_000_000:
        return f"{count / 1_000_000:.3g}M"
    return f"{count / 1000:.3g}K" if count >= 1000 else str(count)


CATALOG_AUTO_REFRESH_DAYS = 7
CATALOG_REFRESH_COOLDOWN_SECS = 6 * 3600
_REFRESH_LOCK = threading.Lock()
_REFRESH_INFLIGHT: set[str] = set()
_NOISY_MODEL_RE = re.compile(
    r"(^ft:|[@:]|\b(batch|audio|realtime|tts|whisper|embed|embedding|image|vision-preview|transcribe|moderation|"
    r"search-api|computer-use|deep-research|instruct|legacy|exp|alpha|beta|latest|customtools|robotics|"
    r"gemma|omni|cyber|rosalind|law)\b|-\d{4}-preview\b|-202\d{5}|-202\d-\d{2}-\d{2}|\b202\d{4}\b)",
    re.IGNORECASE,
)
_VERSION_NUMS_RE = re.compile(r"\d+(?:\.\d+)?")
_DATE_OR_SIZE_SUFFIX_RE = re.compile(
    r"-(?:20\d{2}[-_]?\d{2}(?:[-_]?\d{2})?|\d{2}[-_]20\d{2}|\d{4}|a?\d+(?:\.\d+)?b)(?=$|[-_])",
    re.IGNORECASE,
)
_PRIMARY_FAMILY_PREFIXES: tuple[str, ...] = (
    "claude-",
    "gpt-",
    "o1",
    "o3",
    "o4",
    "gemini-",
    "deepseek-",
    "kimi-",
    "glm-",
    "qwen",
    "codestral",
    "mistral-",
    "grok-",
    "minimax",
    "doubao-",
    "llama",
)
_TIER_ORDER: tuple[tuple[str, int], ...] = (
    ("sonnet", 0),
    ("opus", 1),
    ("pro", 0),
    ("sol", 0),
    ("neon", 0),
    ("carbon", 1),
    ("argon", 1),
    ("terra", 1),
    ("hydrogen", 2),
    ("flash-lite", 3),
    ("flash", 1),
    ("haiku", 2),
    ("mini", 2),
    ("nano", 3),
)


def _tier_rank(model_id: str) -> int:
    low = model_id.lower()
    for token, rank in _TIER_ORDER:
        if token in low:
            return rank
    return 4


def _version_sort_key(model_id: str) -> tuple:
    bare = model_id.rsplit("/", 1)[-1].lower()
    family_rank = 0 if bare.startswith(_PRIMARY_FAMILY_PREFIXES) else 1
    cleaned = _DATE_OR_SIZE_SUFFIX_RE.sub("", bare)
    nums = [float(tok) for tok in _VERSION_NUMS_RE.findall(cleaned)]
    padded = tuple(-n for n in nums[:4]) + (0.0,) * max(0, 4 - len(nums[:4]))
    is_preview = 1 if "preview" in bare else 0
    return (family_rank, padded, is_preview, _tier_rank(bare), len(model_id), model_id)


def catalog_models_for_vendor(
    providers: Sequence[str],
    *,
    prefixes: Sequence[str] = (),
    contains: Sequence[str] = (),
    exclude: Sequence[str] = (),
    limit: int = 20,
    catalog: Catalog | None = None,
) -> list[tuple[str, ModelInfo]]:
    """Return clean, deduplicated `(model_id, ModelInfo)` GA pairs from the catalog for one vendor family."""
    cat = catalog or load_catalog()
    provider_set = set(providers)
    lower_prefixes = tuple(p.lower() for p in prefixes)
    lower_contains = tuple(c.lower() for c in contains)
    lower_exclude = {item.lower() for item in exclude}
    seen: dict[str, ModelInfo] = {}
    for raw_name, info in cat.models.items():
        if info.provider not in provider_set:
            continue
        bare = raw_name.split("/", 1)[1] if "/" in raw_name else raw_name
        if "/" in bare or not bare:
            continue
        if _NOISY_MODEL_RE.search(bare):
            continue
        low = bare.lower()
        if low in lower_exclude:
            continue
        if lower_prefixes and not low.startswith(lower_prefixes):
            continue
        if lower_contains and not any(tok in low for tok in lower_contains):
            continue
        if bare not in seen or "/" not in raw_name:
            seen[bare] = info
    ranked = sorted(seen.items(), key=lambda pair: _version_sort_key(pair[0]))
    return ranked[:limit]


def is_catalog_stale(catalog: Catalog | None = None, *, max_age_days: int = CATALOG_AUTO_REFRESH_DAYS) -> bool:
    """True when `catalog.fetched` is missing, malformed, or older than `max_age_days`."""
    cat = catalog or load_catalog()
    if not cat.fetched:
        return True
    try:
        fetched = date.fromisoformat(cat.fetched[:10])
    except ValueError:
        return True
    return (date.today() - fetched).days >= max_age_days


def maybe_refresh_catalog_in_background(
    home: Path | None = None,
    *,
    max_age_days: int = CATALOG_AUTO_REFRESH_DAYS,
) -> bool:
    """Spawn a single non-blocking daemon refresh if the model catalog is stale; silent on offline/error."""
    if os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("MOSSCODE_NO_CATALOG_AUTO_UPDATE", "").strip() == "1":
        return False
    if not is_catalog_stale(load_catalog(home), max_age_days=max_age_days):
        return False

    stamp_path = mosscode_home(home) / ".catalog_refresh_ts"
    key = str(stamp_path)
    now = time.time()
    with _REFRESH_LOCK:
        if key in _REFRESH_INFLIGHT:
            return False
        try:
            if (
                stamp_path.is_file()
                and (now - float(stamp_path.read_text(encoding="utf-8").strip())) < CATALOG_REFRESH_COOLDOWN_SECS
            ):
                return False
        except (OSError, ValueError):
            pass
        _REFRESH_INFLIGHT.add(key)

    def _worker() -> None:
        try:
            with suppress(OSError):
                stamp_path.parent.mkdir(parents=True, exist_ok=True)
                stamp_path.write_text(str(int(time.time())), encoding="utf-8")
            import httpx

            with httpx.Client(timeout=12.0, follow_redirects=True) as client:
                resp = client.get(SOURCE)
                resp.raise_for_status()
                raw = json.loads(resp.content)
            if isinstance(raw, dict):
                blob = encode(slim(raw))
                fresh = decode(blob)
                if fresh.models:
                    save(blob, home)
        except Exception:
            pass
        finally:
            with _REFRESH_LOCK:
                _REFRESH_INFLIGHT.discard(key)

    threading.Thread(target=_worker, name="mosscode-catalog-refresh", daemon=True).start()
    return True
