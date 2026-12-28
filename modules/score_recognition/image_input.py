"""Validate score images before allocating pixel buffers."""

import logging
import os
from contextlib import ExitStack, closing
from io import BytesIO

from PIL import Image, ImageOps

from modules.score_recognition.results import (
    InvalidScoreImageError,
    ScoreImageTooLargeError,
    UnsupportedScoreImageError,
)

logger = logging.getLogger(__name__)
MAX_SCORE_IMAGE_PIXELS = 40_000_000
SUPPORTED_SCORE_IMAGE_FORMATS = ("JPEG", "PNG", "WEBP")
API_LINE_LIKE_OCR_MAX_EDGE = int(os.getenv("SCORE_RECOGNITION_API_LINE_LIKE_MAX_EDGE", "2048"))
API_LINE_LIKE_OCR_JPEG_QUALITY = int(os.getenv("SCORE_RECOGNITION_API_LINE_LIKE_JPEG_QUALITY", "88"))


def _check_dimensions(source: Image.Image) -> None:
    if min(source.size) <= 0 or source.width * source.height > MAX_SCORE_IMAGE_PIXELS:
        raise ScoreImageTooLargeError(f"Image dimensions exceed the {MAX_SCORE_IMAGE_PIXELS}-pixel limit")


def normalize_trial_photo(data: bytes) -> bytes:
    """Flatten the primary photo of HEIF and multi-picture JPEG files for the web trial."""
    if data[4:8] == b"ftyp":
        from pillow_heif import HeifImageFile, get_file_mimetype

        if not get_file_mimetype(data).startswith(("image/heic", "image/heif")):
            return data
        opener = HeifImageFile
    elif data.startswith(b"\xff\xd8\xff") and b"MPF\0" in data:
        opener = Image.open
    else:
        return data
    try:
        with BytesIO(data) as buf, closing(opener(buf)) as photo, BytesIO() as out:
            if photo.format not in {"HEIF", "MPO"}:
                return data
            _check_dimensions(photo)
            ImageOps.exif_transpose(photo, in_place=True)
            _check_dimensions(photo)
            photo.thumbnail((4096, 4096), Image.Resampling.LANCZOS)
            with ExitStack() as stack:
                rgb = photo if photo.mode == "RGB" else stack.enter_context(closing(photo.convert("RGB")))
                rgb.info.clear()
                rgb.save(out, "JPEG", quality=96, subsampling=0)
            return out.getvalue()
    except ScoreImageTooLargeError:
        raise
    except Image.DecompressionBombError as exc:
        raise ScoreImageTooLargeError("Photo dimensions exceed the pixel limit") from exc
    except (OSError, EOFError, ValueError, RuntimeError, SyntaxError) as exc:
        raise InvalidScoreImageError("Could not decode the primary photo") from exc


def _open_score_image(data: bytes, stack: ExitStack) -> Image.Image:
    buffer = stack.enter_context(BytesIO(data))
    source = stack.enter_context(closing(Image.open(buffer)))
    if source.format not in SUPPORTED_SCORE_IMAGE_FORMATS:
        raise UnsupportedScoreImageError("Supported image formats are JPEG, PNG, and WebP")
    _check_dimensions(source)
    return source


def verify_score_image(data: bytes) -> None:
    try:
        with ExitStack() as stack:
            _open_score_image(data, stack).verify()
    except Image.DecompressionBombError as exc:
        raise ScoreImageTooLargeError("Image dimensions exceed the pixel limit") from exc
    except (OSError, SyntaxError) as exc:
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
