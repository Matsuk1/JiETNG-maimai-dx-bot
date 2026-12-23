"""Monitor response types and parsing of streamed and final answers."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from modules.monitoring.codex_media import _append_image_reference, _image_references_from_item


class CodexMonitorError(RuntimeError):
    """Base error returned by the embedded monitor."""


class CodexMonitorBusy(CodexMonitorError):
    """Raised when another monitor query is still running."""


class CodexMonitorTimeout(CodexMonitorError):
    """Raised when Codex exceeds the configured deadline."""


class CodexMonitorCancelled(CodexMonitorError):
    """Raised when the administrator interrupts the active turn."""


def _streamed_answer_text(raw_message: str) -> str:
    """Extract the text field from an incomplete structured-output message."""
    stripped = raw_message.lstrip()
    if stripped and not stripped.startswith("{"):
        return raw_message
    match = re.search(r'"text"\s*:\s*"', raw_message)
    if match is None:
        return ""
    start = match.end()
    escaped = False
    end = len(raw_message)
    for index in range(start, len(raw_message)):
        character = raw_message[index]
        if escaped:
            escaped = False
        elif character == "\\":
            escaped = True
        elif character == '"':
            end = index
            break
    encoded = raw_message[start:end]
    while encoded:
        try:
            return json.loads(f'"{encoded}"')
        except json.JSONDecodeError:
            encoded = encoded[:-1]
    return ""


def _parse_answer(raw_answer: str) -> dict[str, Any]:
    try:
        parsed = json.loads(raw_answer)
    except json.JSONDecodeError:
        parsed = {"text": raw_answer}
    if not isinstance(parsed, dict):
        parsed = {"text": raw_answer}

    text = str(parsed.get("text", "")).strip()
    return {"text": text, "images": []}


def _answer_from_turn(
    turn: dict[str, Any],
    media_root: Path | None = None,
    event_images: list[str] | None = None,
) -> dict[str, Any]:
    if turn.get("status") != "completed":
        error = turn.get("error")
        detail = json.dumps(error, ensure_ascii=False, default=str) if error else turn.get("status")
        raise CodexMonitorError(f"Codex turn failed: {detail}")
    messages = [
        item.get("text", "")
        for item in turn.get("items", [])
        if isinstance(item, dict) and item.get("type") == "agentMessage" and item.get("text")
    ]
    generated_images = list(event_images or [])
    reasoning_parts = []
    for item in turn.get("items", []):
        if not isinstance(item, dict):
            continue
        for image in _image_references_from_item(item, media_root):
            _append_image_reference(generated_images, image)
        if item.get("type") == "reasoning":
            for summary in item.get("summary", []):
                summary = str(summary).strip()
                if summary and summary not in reasoning_parts:
                    reasoning_parts.append(summary)
    if not messages and not generated_images:
        raise CodexMonitorError("Codex completed without an answer")
    answer = _parse_answer(messages[-1]) if messages else {"text": "", "images": []}
    for image in generated_images:
        _append_image_reference(answer["images"], image)
    if not answer["text"] and not answer["images"]:
        raise CodexMonitorError("Codex completed without an answer")
    answer["reasoning"] = "\n".join(reasoning_parts)
    return answer
