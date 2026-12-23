"""Scoped file access and media processing tools."""

from __future__ import annotations

import hashlib
import math
import os
import secrets
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

from PIL import Image, ImageEnhance, ImageFilter, ImageOps, UnidentifiedImageError

from modules.monitoring.file_access import (
    ALLOWED_FILE_ROOTS,
    PROJECT_ROOT,
    TEXT_FILE_SUFFIXES,
    resolve_allowed_path,
)
from modules.monitoring.tool_policy import (
    MAX_FILE_BYTES,
    MAX_READ_CHARS,
    MAX_WRITE_CHARS,
    _redact_text,
    _safe_error,
)


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _file_info(path: Path) -> dict[str, Any]:
    stat = path.stat()
    return {
        "path": str(path.relative_to(PROJECT_ROOT)),
        "type": "directory" if path.is_dir() else "file",
        "size_bytes": stat.st_size,
        "updated_at": datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
    }


def _read_text_file(path: Path) -> tuple[str | None, str | None]:
    if path.suffix.lower() not in TEXT_FILE_SUFFIXES:
        return None, "binary or unsupported file type; only metadata is available"
    if path.stat().st_size > MAX_FILE_BYTES:
        return None, f"file exceeds the {MAX_FILE_BYTES}-byte limit"
    try:
        return path.read_text(encoding="utf-8"), None
    except UnicodeDecodeError:
        return None, "file is not valid UTF-8 text"


def _atomic_write(path: Path, content: str) -> None:
    existing_mode = path.stat().st_mode if path.exists() else 0o644
    temporary_name = ""
    try:
        with tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temporary_name = handle.name
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary_name, existing_mode & 0o777)
        os.replace(temporary_name, path)
    finally:
        if temporary_name and os.path.exists(temporary_name):
            os.unlink(temporary_name)


def _media_path(raw_path: str) -> tuple[Path | None, Path | None, str | None]:
    media_value = os.getenv("JIETNG_MONITOR_MEDIA_DIR", "").strip()
    if not media_value:
        return None, None, "image workspace is unavailable"
    try:
        root = Path(media_value).resolve(strict=True)
        relative = Path(raw_path.strip().replace("\\", "/"))
        if relative.is_absolute() or any(part in {"", ".", ".."} for part in relative.parts):
            return root, None, "image path must be a normalized relative path"
        path = (root / relative).resolve(strict=True)
        path.relative_to(root)
    except (OSError, RuntimeError, ValueError):
        return None, None, "image path is invalid"
    return root, path, None


def process_admin_image(
    path: str,
    action: str,
    width: int = 0,
    height: int = 0,
    left: int = 0,
    top: int = 0,
    right: int = 0,
    bottom: int = 0,
    degrees: float = 0,
    mode: str = "contrast",
    factor: float = 1.2,
    radius: float = 2,
) -> dict[str, Any]:
    """Process an attached admin image and return a temporary output image path.

    Actions: resize, crop, rotate, grayscale, enhance, or blur. Enhance modes are
    brightness, contrast, color, and sharpness. This tool cannot create images from scratch.
    """
    root, source, path_error = _media_path(path)
    if path_error or root is None or source is None or not source.is_file():
        return {"error": path_error or "image does not exist"}
    if source.stat().st_size > 20 * 1024 * 1024:
        return {"error": "image exceeds the 20MB processing limit"}

    action = action.strip().lower()
    if action not in {"resize", "crop", "rotate", "grayscale", "enhance", "blur"}:
        return {"error": "unsupported action"}
    try:
        with Image.open(source) as opened:
            if opened.width * opened.height > 40_000_000:
                return {"error": "image dimensions are too large"}
            image = ImageOps.exif_transpose(opened)

            if action == "resize":
                width = min(4096, max(0, int(width)))
                height = min(4096, max(0, int(height)))
                if not width and not height:
                    return {"error": "resize requires width or height"}
                if not width:
                    width = max(1, round(image.width * height / image.height))
                if not height:
                    height = max(1, round(image.height * width / image.width))
                if max(width, height) > 4096:
                    return {"error": "computed resize dimensions exceed 4096 pixels"}
                image = image.resize((width, height), Image.Resampling.LANCZOS)
            elif action == "crop":
                box = (int(left), int(top), int(right), int(bottom))
                if box[0] < 0 or box[1] < 0 or box[2] > image.width or box[3] > image.height:
                    return {"error": "crop bounds are outside the image"}
                if box[2] <= box[0] or box[3] <= box[1]:
                    return {"error": "crop bounds are empty"}
                image = image.crop(box)
            elif action == "rotate":
                angle = float(degrees) % 360
                radians = math.radians(angle)
                sine, cosine = abs(math.sin(radians)), abs(math.cos(radians))
                width = math.ceil(image.width * cosine + image.height * sine) + 1
                height = math.ceil(image.width * sine + image.height * cosine) + 1
                if angle % 90 and width * height > 40_000_000:
                    return {"error": "rotated image dimensions are too large"}
                image = image.rotate(angle, expand=True, resample=Image.Resampling.BICUBIC)
            elif action == "grayscale":
                image = ImageOps.grayscale(image)
            elif action == "enhance":
                enhancers = {
                    "brightness": ImageEnhance.Brightness,
                    "contrast": ImageEnhance.Contrast,
                    "color": ImageEnhance.Color,
                    "sharpness": ImageEnhance.Sharpness,
                }
                enhancer = enhancers.get(mode.strip().lower())
                if enhancer is None:
                    return {"error": "unsupported enhancement mode"}
                image = enhancer(image).enhance(min(4.0, max(0.0, float(factor))))
            elif action == "blur":
                image = image.filter(ImageFilter.GaussianBlur(min(50.0, max(0.1, float(radius)))))

            output = source.parent / f"processed-{secrets.token_urlsafe(10)}.png"
            image.save(output, format="PNG", optimize=True)
    except (Image.DecompressionBombError, UnidentifiedImageError, OSError, ValueError) as exc:
        return {"error": _safe_error(exc)}
    return {
        "success": True,
        "action": action,
        "output_path": str(output.relative_to(root)),
        "width": image.width,
        "height": image.height,
        "format": "PNG",
    }


def manage_project_file(
    action: str,
    path: str = "",
    content: str = "",
    replacement: str = "",
    query: str = "",
    offset: int = 0,
    max_chars: int = 50_000,
    recursive: bool = False,
    expected_sha256: str = "",
) -> dict[str, Any]:
    """List, read, search, write, or exactly replace UTF-8 files in approved data folders.

    Existing files can only be changed after reading their current SHA-256 and passing it as
    expected_sha256. Binary files are metadata-only. Deletion, moving, and directory creation
    are intentionally unsupported.
    """
    action = action.strip().lower()
    allowed_actions = {"list", "read", "search", "write", "replace"}
    if action not in allowed_actions:
        return {"error": "unsupported action", "allowed_actions": sorted(allowed_actions)}

    if action == "list" and not path.strip():
        return {"allowed_roots": [_file_info(root) for root in ALLOWED_FILE_ROOTS.values() if root.is_dir()]}

    target, path_error = resolve_allowed_path(path)
    if path_error or target is None:
        return {"error": path_error or "invalid path"}

    if action == "list":
        if not target.is_dir():
            return {"error": "directory does not exist"}
        iterator = target.rglob("*") if recursive else target.iterdir()
        entries = []
        for entry in sorted(iterator, key=lambda item: str(item).lower()):
            if entry.is_symlink() or any(part.startswith(".") for part in entry.parts):
                continue
            entries.append(_file_info(entry))
            if len(entries) >= 200:
                break
        return {
            "path": str(target.relative_to(PROJECT_ROOT)),
            "recursive": recursive,
            "entries": entries,
            "truncated": len(entries) == 200,
        }

    if action in {"read", "search", "replace"} and not target.is_file():
        return {"error": "file does not exist"}
    if target.exists() and target.is_dir():
        return {"error": "path points to a directory"}
    if target.suffix.lower() not in TEXT_FILE_SUFFIXES:
        result = {"error": "binary or unsupported file type; only metadata is available"}
        if target.is_file():
            result["file"] = _file_info(target)
            result["sha256"] = _file_sha256(target)
        return result

    if action in {"read", "search"}:
        current, read_error = _read_text_file(target)
        if read_error or current is None:
            return {"error": read_error or "unable to read file", "file": _file_info(target)}
        sha256 = _file_sha256(target)
        if action == "read":
            offset = max(0, min(int(offset), len(current)))
            max_chars = max(1, min(int(max_chars), MAX_READ_CHARS))
            end = min(len(current), offset + max_chars)
            return {
                "file": _file_info(target),
                "sha256": sha256,
                "offset": offset,
                "next_offset": end if end < len(current) else None,
                "content": _redact_text(current[offset:end]),
            }

        query = query.strip()
        if not query or len(query) > 500:
            return {"error": "query must contain 1 to 500 characters"}
        matches = []
        cursor = 0
        while len(matches) < 20:
            position = current.find(query, cursor)
            if position < 0:
                break
            start = max(0, position - 240)
            end = min(len(current), position + len(query) + 240)
            matches.append(
                {
                    "offset": position,
                    "context": _redact_text(current[start:end]),
                }
            )
            cursor = position + max(1, len(query))
        return {
            "file": _file_info(target),
            "sha256": sha256,
            "query": query,
            "matches": matches,
            "truncated": len(matches) == 20,
        }

    if len(content.encode("utf-8")) > MAX_WRITE_CHARS or len(replacement.encode("utf-8")) > MAX_WRITE_CHARS:
        return {"error": f"content exceeds the {MAX_WRITE_CHARS}-byte write limit"}
    if not target.parent.is_dir():
        return {"error": "parent directory does not exist"}

    if target.exists():
        current_sha256 = _file_sha256(target)
        if not expected_sha256:
            return {
                "error": "expected_sha256 is required when modifying an existing file",
                "current_sha256": current_sha256,
            }
        if expected_sha256.lower() != current_sha256:
            return {
                "error": "file changed since it was read",
                "current_sha256": current_sha256,
            }

    if action == "replace":
        current, read_error = _read_text_file(target)
        if read_error or current is None:
            return {"error": read_error or "unable to read file"}
        if not content:
            return {"error": "content must contain the exact text to replace"}
        occurrences = current.count(content)
        if occurrences != 1:
            return {
                "error": "replacement requires exactly one matching occurrence",
                "occurrences": occurrences,
            }
        updated = current.replace(content, replacement, 1)
        if len(updated.encode("utf-8")) > MAX_FILE_BYTES:
            return {"error": f"result exceeds the {MAX_FILE_BYTES}-byte file limit"}
    else:
        updated = content

    try:
        _atomic_write(target, updated)
    except OSError as exc:
        return {"error": _safe_error(exc)}
    return {
        "success": True,
        "action": action,
        "file": _file_info(target),
        "sha256": _file_sha256(target),
    }
