"""Process-wide secret value redaction and credential transport URL guards."""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

PLACEHOLDER = "[已隐藏的密钥]"
MIN_SECRET = 8
SECRET_HEADER = re.compile(r"auth|key|token|secret", re.IGNORECASE)
CLEARTEXT_CREDENTIAL_URL_ERROR = (
    "为防止密钥明文传输，带凭据的远程服务 base_url 必须使用 https://（仅本机回环地址允许 http://）。"
)

_values: set[str] = set()
_single: str | None = None
_min_len: int = 0
_buckets: tuple[tuple[str, str | None, dict[str, tuple[str, ...]] | None], ...] = ()
_cache_ready: bool = True


def _rebuild_index() -> None:
    global _single, _min_len, _buckets, _cache_ready
    if not _values:
        _single = None
        _min_len = 0
        _buckets = ()
        _cache_ready = True
        return
    if len(_values) == 1:
        only = next(iter(_values))
        _single = only
        _min_len = len(only)
        _buckets = ()
        _cache_ready = True
        return
    _single = None
    ordered = sorted(_values, key=len, reverse=True)
    _min_len = len(ordered[-1])
    groups: dict[str, list[str]] = {}
    for secret in ordered:
        groups.setdefault(secret[:3], []).append(secret)
    built: list[tuple[str, str | None, dict[str, tuple[str, ...]] | None]] = []
    for members in groups.values():
        if len(members) == 1:
            built.append((members[0], members[0], None))
            continue
        low = min(members)
        high = max(members)
        plen = 0
        limit = min(len(low), len(high))
        while plen < limit and low[plen] == high[plen]:
            plen += 1
        prefix = low[:plen]
        exact: str | None = None
        by_next_lists: dict[str, list[str]] = {}
        for secret in members:
            if len(secret) == plen:
                exact = secret
            else:
                by_next_lists.setdefault(secret[plen], []).append(secret)
        by_next = {ch: tuple(items) for ch, items in by_next_lists.items()}
        built.append((prefix, exact, by_next))
    _buckets = tuple(built)
    _cache_ready = True


def is_loopback_url(url: str | None) -> bool:
    """True when `url` is an HTTP(S) URL without userinfo pointing to loopback (localhost, 127.0.0.0/8, ::1)."""
    if not url or not isinstance(url, str):
        return False
    try:
        parsed = urlsplit(url)
    except ValueError:
        return False
    if parsed.scheme.lower() not in {"http", "https"} or parsed.username or parsed.password or not parsed.hostname:
        return False
    normalized = parsed.hostname.strip().lower().rstrip(".")
    if normalized == "localhost":
        return True
    try:
        return ipaddress.ip_address(normalized).is_loopback
    except ValueError:
        return False


def has_secret_headers(headers: Mapping[str, str] | None) -> bool:
    """True when any header carries a non-empty value under a credential-like name."""
    if not headers:
        return False
    return any(
        isinstance(k, str) and isinstance(v, str) and SECRET_HEADER.search(k) and v.strip() for k, v in headers.items()
    )


def is_cleartext_remote_credential_url(
    url: str | None,
    *,
    auth_type: str = "api_key",
    headers: Mapping[str, str] | None = None,
    has_api_key: bool = True,
) -> bool:
    """True when credentials would be sent over cleartext HTTP to a non-loopback endpoint.

    Loopback endpoints (localhost, 127.0.0.0/8, ::1 without userinfo) are exempted so local
    relays (such as CC Switch) and local servers can listen on loopback HTTP.
    """
    if not url:
        return False
    sends_credentials = (auth_type != "none" and has_api_key) or has_secret_headers(headers)
    if not sends_credentials:
        return False
    try:
        scheme = urlsplit(url).scheme.lower()
    except ValueError:
        return True
    return scheme != "https" and not is_loopback_url(url)


def remember(value: str | None) -> None:
    global _cache_ready
    if value and len(value) >= MIN_SECRET and value not in _values:
        _values.add(value)
        _cache_ready = False


def forget_secrets() -> None:
    """Tests only: clear all remembered secret values."""
    global _single, _min_len, _buckets, _cache_ready
    _values.clear()
    _single = None
    _min_len = 0
    _buckets = ()
    _cache_ready = True


def redact(text: str) -> str:
    if not _values or not text:
        return text
    if not _cache_ready:
        _rebuild_index()
    text_len = len(text)
    if text_len < _min_len:
        return text
    single = _single
    if single is not None:
        pos = text.find(single)
        if pos == -1:
            return text
        return text[:pos] + text[pos:].replace(single, PLACEHOLDER)
    matched: list[str] | None = None
    first_pos = text_len
    for prefix, exact, by_next in _buckets:
        pos = text.find(prefix)
        if pos == -1:
            continue
        if by_next is None:
            if pos < first_pos:
                first_pos = pos
            if matched is None:
                matched = [prefix]
            else:
                matched.append(prefix)
            continue
        if exact is not None:
            if pos < first_pos:
                first_pos = pos
            if matched is None:
                matched = [exact]
            else:
                matched.append(exact)
        plen = len(prefix)
        seen_in_bucket: set[str] | None = None
        while pos != -1:
            nxt_idx = pos + plen
            if nxt_idx < text_len:
                candidates = by_next.get(text[nxt_idx])
                if candidates is not None:
                    for secret in candidates:
                        if text.startswith(secret, pos):
                            if pos < first_pos:
                                first_pos = pos
                            if seen_in_bucket is None:
                                seen_in_bucket = {secret}
                                if matched is None:
                                    matched = [secret]
                                else:
                                    matched.append(secret)
                            elif secret not in seen_in_bucket and matched is not None:
                                seen_in_bucket.add(secret)
                                matched.append(secret)
            pos = text.find(prefix, pos + 1)
    if not matched:
        return text
    head = text[:first_pos] if first_pos else ""
    tail = text[first_pos:] if first_pos else text
    if len(matched) == 1:
        return head + tail.replace(matched[0], PLACEHOLDER)
    matched.sort(key=len, reverse=True)
    for secret in matched:
        tail = tail.replace(secret, PLACEHOLDER)
    return head + tail


def redact_value(value: Any) -> Any:
    """Redact remembered secrets recursively through strings in structured details."""
    if not _values:
        return value
    kind = type(value)
    if kind is str:
        return redact(value)
    if kind is int or kind is float or kind is bool or value is None:
        return value
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        changed = False
        out = {}
        for key, item in value.items():
            redacted = redact_value(item)
            if redacted is not item:
                changed = True
            out[key] = redacted
        return out if changed else value
    if isinstance(value, list | tuple):
        changed = False
        items = []
        for item in value:
            redacted = redact_value(item)
            if redacted is not item:
                changed = True
            items.append(redacted)
        return type(value)(items) if changed else value
    return value
