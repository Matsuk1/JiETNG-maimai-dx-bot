"""Shared tool limits, redaction and bounded results."""

from __future__ import annotations

import re
from typing import Any

MAX_FILE_BYTES = 16 * 1024 * 1024
MAX_READ_CHARS = 100_000
MAX_WRITE_CHARS = 1_000_000

SENSITIVE_TEXT = (
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/-]+"),
    re.compile(r"(?i)([?&](?:token|password|passwd|pwd|secret)=)[^&\s]+"),
    re.compile(
        r"(?i)((?:token|password|passwd|pwd|secret|cookie)\s*[=:]\s*)"
        r"[^,\s;]+"
    ),
)

SENSITIVE_KEY_PARTS = (
    "authorization",
    "cookie",
    "credential",
    "password",
    "passwd",
    "secret",
    "sega_id",
    "sega_pwd",
    "token",
)


def _bounded(value: Any, *, depth: int = 0) -> Any:
    if depth >= 6:
        return "[depth limit]"
    if isinstance(value, dict):
        result = {}
        for index, (key, item) in enumerate(value.items()):
            if index >= 100:
                result["_truncated"] = f"{len(value) - 100} more fields"
                break
            key_text = str(key)
            lowered = key_text.lower()
            result[key_text] = (
                "[redacted]"
                if any(part in lowered for part in SENSITIVE_KEY_PARTS)
                else _bounded(item, depth=depth + 1)
            )
        return result
    if isinstance(value, (list, tuple)):
        items = [_bounded(item, depth=depth + 1) for item in value[:50]]
        if len(value) > 50:
            items.append(f"[{len(value) - 50} more items]")
        return items
    if isinstance(value, str):
        value = _redact_text(value)
        if len(value) > 2000:
            return value[:2000] + "...[truncated]"
    return value


def _redact_text(value: str) -> str:
    redacted = value
    for pattern in SENSITIVE_TEXT:
        redacted = pattern.sub(r"\1[redacted]", redacted)
    return redacted


def _safe_error(exc: Exception) -> str:
    message = _redact_text(str(exc))
    return f"{type(exc).__name__}: {message[:500]}"


def _contains_sensitive_data(value: Any) -> bool:
    if isinstance(value, dict):
        return any(
            any(part in str(key).lower() for part in SENSITIVE_KEY_PARTS) or _contains_sensitive_data(item)
            for key, item in value.items()
        )
    if isinstance(value, (list, tuple)):
        return any(_contains_sensitive_data(item) for item in value)
    if isinstance(value, str):
        return _redact_text(value) != value
    return False
