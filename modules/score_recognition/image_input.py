"""Validate score images before allocating pixel buffers."""

import logging
import os
from contextlib import ExitStack, closing
from io import BytesIO

from PIL import Image

from modules.score_recognition.results import InvalidScoreImageError, UnsupportedScoreImageError

logger = logging.getLogger(__name__)
MAX_SCORE_IMAGE_PIXELS = 40_000_000
SUPPORTED_SCORE_IMAGE_FORMATS = ("JPEG", "PNG", "WEBP")
API_LINE_LIKE_OCR_MAX_EDGE = int(os.getenv("SCORE_RECOGNITION_API_LINE_LIKE_MAX_EDGE", "2048"))
API_LINE_LIKE_OCR_JPEG_QUALITY = int(os.getenv("SCORE_RECOGNITION_API_LINE_LIKE_JPEG_QUALITY", "88"))


def _open_score_image(data: bytes, stack: ExitStack) -> Image.Image:
    buffer = stack.enter_context(BytesIO(data))
    source = stack.enter_context(closing(Image.open(buffer)))
    if source.format not in SUPPORTED_SCORE_IMAGE_FORMATS:
        raise UnsupportedScoreImageError("Supported image formats are JPEG, PNG, and WebP")
    if min(source.size) <= 0 or source.width * source.height > MAX_SCORE_IMAGE_PIXELS:
        raise InvalidScoreImageError(f"Image dimensions exceed the {MAX_SCORE_IMAGE_PIXELS}-pixel limit")
    return source


def verify_score_image(data: bytes) -> None:
    try:
        with ExitStack() as stack:
            _open_score_image(data, stack).verify()
    except (Image.DecompressionBombError, OSError, SyntaxError) as exc:
        raise InvalidScoreImageError("Uploaded data is not a valid image") from exc


def decode_score_image(data: bytes, *, line_like_preprocess=False) -> Image.Image:
    """Return an owned RGB image. Keep only the final buffer alive during inference."""
    try:
        with ExitStack() as stack:
            source = _open_score_image(data, stack)
            if not line_like_preprocess:
                return source.convert("RGB")
            normalized = source
            if source.mode != "RGB":
                normalized = stack.enter_context(closing(source.convert("RGB")))
            edge = API_LINE_LIKE_OCR_MAX_EDGE
            if 0 < edge < max(source.size):
                scale = edge / max(source.size)
                size = tuple(max(1, round(dimension * scale)) for dimension in source.size)
                normalized = stack.enter_context(closing(normalized.resize(size, Image.Resampling.LANCZOS)))
            quality = max(1, min(100, API_LINE_LIKE_OCR_JPEG_QUALITY))
            buffer = stack.enter_context(BytesIO())
            normalized.save(buffer, format="JPEG", quality=quality, optimize=True)
            logger.debug(
                "[Recognize] Image preprocessing: format=%s original=%s processed=%s bytes=%s",
                source.format,
                source.size,
                normalized.size,
                buffer.tell(),
            )
            buffer.seek(0)
            with closing(Image.open(buffer)) as compressed:
                return compressed.convert("RGB")
    except (Image.DecompressionBombError, OSError, SyntaxError) as exc:
        raise InvalidScoreImageError("Uploaded data is not a valid image") from exc
