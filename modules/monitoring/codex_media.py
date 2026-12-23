"""Bounded generated-image storage and extraction of response attachments."""

from __future__ import annotations

import base64
import hashlib
import secrets
import tempfile
import threading
import time
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Any

from PIL import Image, UnidentifiedImageError

from modules.monitoring.file_access import PROJECT_ROOT, is_asset_image, resolve_allowed_path

GENERATED_IMAGE_TTL_SECONDS = 3600
MAX_GENERATED_IMAGES = 40
GENERATED_IMAGE_PREFIX = "generated:"


@dataclass
class _GeneratedImage:
    path: Path
    expires_at: float
    digest: str


class _GeneratedImageStore:
    def __init__(self) -> None:
        self._directory = tempfile.TemporaryDirectory(prefix="jietng-ai-images-")
        self._images: dict[str, _GeneratedImage] = {}
        self._digests: dict[str, str] = {}
        self._lock = threading.Lock()

    def _cleanup(self, now: float) -> None:
        expired = [
            token
            for token, image in self._images.items()
            if image.expires_at <= now or not image.path.is_file()
        ]
        for token in expired:
            image = self._images.pop(token)
            self._digests.pop(image.digest, None)
            image.path.unlink(missing_ok=True)

    def add_bytes(self, image_data: bytes) -> str | None:
        if not image_data or len(image_data) > 20 * 1024 * 1024:
            return None
        try:
            with Image.open(BytesIO(image_data)) as image:
                image_format = image.format
                width, height = image.size
                if width < 1 or height < 1 or width * height > 40_000_000:
                    return None
                image.verify()
        except (Image.DecompressionBombError, UnidentifiedImageError, OSError):
            return None

        suffix = {"PNG": ".png", "JPEG": ".jpg", "WEBP": ".webp"}.get(image_format)
        if suffix is None:
            return None
        digest = hashlib.sha256(image_data).hexdigest()
        now = time.monotonic()
        with self._lock:
            self._cleanup(now)
            existing = self._digests.get(digest)
            if existing in self._images:
                self._images[existing].expires_at = now + GENERATED_IMAGE_TTL_SECONDS
                return existing
            while len(self._images) >= MAX_GENERATED_IMAGES:
                token = min(self._images, key=lambda key: self._images[key].expires_at)
                image = self._images.pop(token)
                self._digests.pop(image.digest, None)
                image.path.unlink(missing_ok=True)
            token = secrets.token_urlsafe(24)
            target = Path(self._directory.name) / f"{token}{suffix}"
            try:
                target.write_bytes(image_data)
            except OSError:
                return None
            self._images[token] = _GeneratedImage(
                path=target,
                expires_at=now + GENERATED_IMAGE_TTL_SECONDS,
                digest=digest,
            )
            self._digests[digest] = token
        return token

    def add(self, source: str) -> str | None:
        try:
            source_path = Path(source).resolve(strict=True)
            if not source_path.is_file() or source_path.stat().st_size > 20 * 1024 * 1024:
                return None
            image_data = source_path.read_bytes()
        except OSError:
            return None
        return self.add_bytes(image_data)

    def add_data_url(self, value: str) -> str | None:
        if not value.startswith("data:image/") or ";base64," not in value:
            return None
        return self.add_base64(value.split(",", 1)[1])

    def add_base64(self, value: str) -> str | None:
        if not value or len(value) > 28 * 1024 * 1024:
            return None
        try:
            image_data = base64.b64decode(value, validate=True)
        except (ValueError, TypeError):
            return None
        return self.add_bytes(image_data)

    def get(self, token: str) -> Path | None:
        if not token or len(token) > 64:
            return None
        now = time.monotonic()
        with self._lock:
            self._cleanup(now)
            image = self._images.get(token)
            return image.path if image is not None else None

    def close(self) -> None:
        with self._lock:
            self._images.clear()
            self._digests.clear()
            self._directory.cleanup()


_generated_images = _GeneratedImageStore()


def _cache_media_image(raw_path: str, media_root: Path | None) -> str | None:
    if media_root is None:
        return None
    try:
        relative = Path(raw_path.strip().replace("\\", "/"))
        if relative.is_absolute() or any(part in {"", ".", ".."} for part in relative.parts):
            return None
        path = (media_root / relative).resolve(strict=True)
        path.relative_to(media_root)
    except (OSError, RuntimeError, ValueError):
        return None
    token = _generated_images.add(str(path))
    return GENERATED_IMAGE_PREFIX + token if token else None


def _append_image_reference(images: list[str], reference: str | None) -> None:
    if reference and reference not in images and len(images) < 4:
        images.append(reference)


def _cache_inline_image(value: str) -> str | None:
    token = _generated_images.add_data_url(value)
    return GENERATED_IMAGE_PREFIX + token if token else None


def _cache_base64_image(value: str) -> str | None:
    token = _generated_images.add_base64(value)
    return GENERATED_IMAGE_PREFIX + token if token else None


def _cache_item_image_path(
    raw_path: str,
    media_root: Path | None,
    *,
    trusted_absolute=False,
) -> str | None:
    raw_path = str(raw_path or "").strip()
    if not raw_path:
        return None
    if raw_path.startswith("data:image/"):
        return _cache_inline_image(raw_path)
    if len(raw_path) > 4096:
        return None

    path, error = resolve_allowed_path(raw_path)
    if not error and path is not None and is_asset_image(path):
        return str(path.relative_to(PROJECT_ROOT))

    cached = _cache_media_image(raw_path, media_root)
    if cached:
        return cached
    if trusted_absolute and Path(raw_path).is_absolute():
        token = _generated_images.add(raw_path)
        return GENERATED_IMAGE_PREFIX + token if token else None
    return None


def _image_references_from_item(
    item: dict[str, Any],
    media_root: Path | None,
) -> list[str]:
    """Collect trusted image outputs without relying on the agent's final JSON."""
    images: list[str] = []
    item_type = item.get("type")

    if item_type == "imageGeneration" and item.get("status") == "completed":
        _append_image_reference(
            images,
            _cache_item_image_path(item.get("savedPath", ""), media_root, trusted_absolute=True),
        )
        result = item.get("result")
        if isinstance(result, str):
            reference = _cache_base64_image(result)
            if reference is None:
                reference = _cache_item_image_path(result, media_root, trusted_absolute=True)
            _append_image_reference(images, reference)
        return images

    if item_type == "imageView":
        _append_image_reference(
            images,
            _cache_item_image_path(item.get("path", ""), media_root),
        )
        return images

    if item_type == "mcpToolCall" and item.get("status") == "completed":
        result = item.get("result")
        if not isinstance(result, dict):
            return images
        structured = result.get("structuredContent")
        if item.get("tool") == "process_admin_image" and isinstance(structured, dict):
            _append_image_reference(
                images,
                _cache_item_image_path(structured.get("output_path", ""), media_root),
            )
        for block in result.get("content", []):
            if not isinstance(block, dict) or block.get("type") != "image":
                continue
            raw_data = block.get("data")
            if not isinstance(raw_data, str):
                continue
            token = _generated_images.add_base64(raw_data)
            _append_image_reference(
                images,
                GENERATED_IMAGE_PREFIX + token if token else None,
            )
        return images

    if item_type == "dynamicToolCall" and item.get("status") == "completed":
        for block in item.get("contentItems") or []:
            if not isinstance(block, dict) or block.get("type") != "inputImage":
                continue
            _append_image_reference(
                images,
                _cache_item_image_path(block.get("imageUrl", ""), media_root),
            )
    return images
