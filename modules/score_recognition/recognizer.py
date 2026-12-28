"""Shared score recognition, validation, fallback and engine lifecycle."""

from __future__ import annotations

import gc
import logging
import os
import sys
import threading
import time
from contextlib import ExitStack, closing
from copy import deepcopy
from pathlib import Path
from typing import Any

from PIL import Image

from modules.config_loader import read_dxdata
from modules.score_recognition.image_input import decode_score_image, verify_score_image
from modules.score_recognition.judgement_validation import (
    _apply_judgement_validation,
    _judgement_validation_candidates,
    _select_validation_candidate,
)
from modules.score_recognition.results import InvalidScoreImageError
from modules.score_recognition.results import UnsupportedScoreImageError as UnsupportedScoreImageError
from modules.song_matcher import match_recognized_song_title
from shared.score_rules import JUDGEMENT_ROWS as JUDGEMENT_ROW_NAMES
from shared.score_rules import JUDGEMENT_VALUES as ALL_JUDGEMENT_VALUE_NAMES

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
_ENGINE: Any | None = None
_ENGINE_LOCK = threading.Lock()
_OCR_LOCK = threading.Lock()
_ENGINE_REQUEST_COUNT = 0
_OCR_LAST_USED = 0.0
# A worker also holds the web app, song catalogue and render caches. Its
# absolute RSS is not an estimate of the memory occupied by OCR.
OCR_MIN_AVAILABLE_MB = float(os.getenv("JIETNG_OCR_MIN_AVAILABLE_MB", "768"))
OCR_IDLE_SECONDS = max(0, float(os.getenv("JIETNG_OCR_IDLE_SECONDS", "0")))
OCR_ENGINE_MAX_REQUESTS = int(os.getenv("JIETNG_OCR_ENGINE_MAX_REQUESTS", "0"))
OCR_ENGINE_MAX_RSS_MB = float(os.getenv("JIETNG_OCR_ENGINE_MAX_RSS_MB", "0"))
OCR_ENGINE_IDLE_RESET_RSS_MB = float(os.getenv("JIETNG_OCR_ENGINE_IDLE_RESET_RSS_MB", "0"))


def _process_rss_mb() -> float | None:
    try:
        import psutil

        return round(psutil.Process(os.getpid()).memory_info().rss / (1024**2), 1)
    except Exception:
        return None


def _container_available_bytes(root: Path) -> int | None:
    """Docker memory headroom, excluding reclaimable inactive file cache."""
    try:
        if (root / "memory.max").is_file():
            limit = (root / "memory.max").read_text().strip()
            if limit == "max":
                return None
            usage = int((root / "memory.current").read_text())
            cache_key = "inactive_file"
        else:
            root = root / "memory"
            limit = (root / "memory.limit_in_bytes").read_text()
            usage = int((root / "memory.usage_in_bytes").read_text())
            cache_key = "total_inactive_file"
        remaining = int(limit) - usage
    except (OSError, ValueError):
        return None
    try:
        for line in (root / "memory.stat").read_text().splitlines():
            if line.startswith(cache_key + " "):
                remaining += min(usage, max(0, int(line.split()[-1])))
                break
    except (OSError, ValueError):
        pass
    return max(0, remaining)


def _available_memory_mb() -> float | None:
    samples = []
    try:
        import psutil

        samples.append(psutil.virtual_memory().available)
    except Exception:
        pass
    if sys.platform == "linux":
        available = _container_available_bytes(Path("/sys/fs/cgroup"))
        if available is not None:
            samples.append(available)
    return round(min(samples) / 1024**2, 1) if samples else None


def _validate_recognized_judgement(
    result,
    ver="jp",
    allow_ocr_alignment=True,
    preserve_input=False,
):
    parsed = result.get("parsed") or {}
    title = str(parsed.get("title") or "").strip()
    judgement = parsed.get("sub_judgement") or {}
    source_layout = str((result.get("crop_metadata") or {}).get("layout") or "").lower()
    if not judgement:
        return result

    songs, _ = read_dxdata(ver)
    if title:
        matching_songs, title_match_type = match_recognized_song_title(
            title,
            songs,
            max_results=120,
        )
    else:
        matching_songs = [song for song in songs if not str(song.get("title") or "").strip()]
        title_match_type = "blank"
    if not matching_songs:
        return result
    candidates = _judgement_validation_candidates(
        judgement,
        matching_songs,
        title_match_type,
        parsed.get("achievement"),
        source_layout,
        allow_ocr_alignment=allow_ocr_alignment,
        preserve_input=preserve_input,
    )
    best = _select_validation_candidate(candidates, title_match_type, parsed.get("achievement"))
    if best is None:
        return result
    return _apply_judgement_validation(result, best, title_match_type, preserve_input=preserve_input)


def validate_recognized_judgement(
    result,
    ver="jp",
    allow_ocr_alignment=True,
    preserve_input=False,
    *,
    image_bytes=None,
):
    # Keep OCR output intact for failed-validation UI and manual correction.
    raw_parsed = deepcopy(result.get("raw_parsed", result.get("parsed") or {}))
    result = _validate_recognized_judgement(result, ver, allow_ocr_alignment, preserve_input)
    result["raw_parsed"] = raw_parsed
    source_layout = str((result.get("crop_metadata") or {}).get("layout") or "").lower()
    if (
        image_bytes
        and source_layout
        and source_layout != "dxnet"
        and not preserve_input
        and not _score_is_validated(result)
    ):
        try:
            fallback = recognize_score_image_bytes(
                image_bytes,
                ver=ver,
                layout_override="dxnet",
                **({"include_cells": True} if "cell_samples" in result else {}),
            )
            fallback_raw = deepcopy(fallback.get("parsed") or {})
            fallback = _validate_recognized_judgement(
                fallback,
                ver,
                allow_ocr_alignment,
                preserve_input,
            )
            fallback["raw_parsed"] = fallback_raw
            if _score_is_validated(fallback):
                logger.info(
                    "[Recognize] DX NET OCR fallback passed after %s layout failed validation",
                    source_layout,
                )
                return fallback
            logger.info(
                "[Recognize] DX NET OCR fallback did not pass validation; keeping %s result",
                source_layout,
            )
        except Exception as exc:
            logger.info(
                "[Recognize] DX NET OCR fallback unavailable after %s layout: %s",
                source_layout,
                type(exc).__name__,
            )
    return result


def recognize_score_with_ai(image_bytes: bytes, *, ver="jp"):
    """Recognize an image; caller command dispatch owns access control."""
    verify_score_image(image_bytes)
    result = _recognize_ai_result(image_bytes, ver=ver)
    if not _score_is_validated(result):
        raise ValueError("AI recognition did not produce a validated score")
    return result


def _recognize_ai_result(image_bytes, ver="jp"):
    result = {"parsed": {}}
    try:
        from modules.monitoring.codex_agent import recognize_score_with_codex

        parsed = recognize_score_with_codex(image_bytes)
        if not isinstance(parsed, dict):
            return result
        title, achievement = parsed.get("title"), parsed.get("achievement")
        judgement = parsed.get("sub_judgement")
        if not isinstance(title, str) or len(title) > 500:
            logger.warning("[Recognize] AI recognition rejected: invalid title")
            return result
        if type(achievement) not in (int, float) or not 0 <= achievement <= 101:
            logger.warning("[Recognize] AI recognition rejected: invalid achievement=%r", achievement)
            return result
        if not isinstance(judgement, dict):
            return result
        clean_rows = {}
        for name in JUDGEMENT_ROW_NAMES:
            row = judgement.get(name)
            if not isinstance(row, dict):
                logger.warning("[Recognize] AI recognition rejected: missing row=%s", name)
                return result
            if any(
                type(row.get(field)) is not int or not 0 <= row[field] <= 100000
                for field in ALL_JUDGEMENT_VALUE_NAMES
            ):
                logger.warning(
                    "[Recognize] AI recognition rejected: invalid cells row=%s values=%s", name, row
                )
                return result
            clean_rows[name] = {field: row[field] for field in ALL_JUDGEMENT_VALUE_NAMES}
        totals = parsed.get("judgement_totals")
        if isinstance(totals, dict):
            for field in ALL_JUDGEMENT_VALUE_NAMES:
                expected = totals.get(field)
                if expected is None:
                    continue
                observed = sum(row[field] for row in clean_rows.values())
                if type(expected) is not int or expected != observed:
                    logger.warning(
                        "[Recognize] AI recognition rejected: column_total_mismatch "
                        "field=%s table=%s main_screen=%r title=%r",
                        field,
                        observed,
                        expected,
                        title,
                    )
                    return result
        candidate = _validate_recognized_judgement(
            {
                "source": "codex",
                "parsed": {"title": title, "achievement": achievement, "sub_judgement": clean_rows},
            },
            ver=ver,
            allow_ocr_alignment=False,
            preserve_input=True,
        )
        if _score_is_validated(candidate):
            logger.info("[Recognize] AI recognition passed chart and achievement validation")
            return candidate
        checked = candidate.get("validation") or {}
        calc = checked.get("achievement_calc") or {}
        reason = (
            "chart_not_matched"
            if not checked.get("song_id")
            else "achievement_mismatch"
            if calc.get("consistent") is not True
            else "incomplete_judgement"
            if calc.get("complete") is not True
            else "uncertain_cells"
        )
        if not checked.get("song_id"):
            songs, _ = read_dxdata(ver)
            matches, match_type = match_recognized_song_title(title, songs, max_results=120)
            if matches:
                reason = "chart_judgement_mismatch"
                observed = {name: sum(row.values()) for name, row in clean_rows.items()}
                charts = []
                for song in matches:
                    for sheet in song.get("sheets", []):
                        counts = sheet.get("noteCounts") or {}
                        delta = {
                            name: observed[name] - int(counts.get(name, 0) or 0)
                            for name in JUDGEMENT_ROW_NAMES
                        }
                        charts.append(
                            dict(
                                song_id=song.get("id"),
                                difficulty=sheet.get("difficulty"),
                                delta=delta,
                                distance=sum(abs(n) for n in delta.values()),
                            )
                        )
                charts.sort(key=lambda chart: chart["distance"])
                logger.warning(
                    "[Recognize] Codex title matched: match=%s observed_row_totals=%s "
                    "nearest_charts=%s (delta=observed-minus-chart)",
                    match_type,
                    observed,
                    charts[:3],
                )
        logger.warning(
            "[Recognize] AI recognition rejected: reason=%s title=%r achievement=%s "
            "ver=%s song_id=%s difficulty=%s calc=%s unmatched=%s uncertain=%s rows=%s",
            reason,
            title,
            achievement,
            ver,
            checked.get("song_id"),
            checked.get("difficulty"),
            calc,
            checked.get("unmatched_notes"),
            checked.get("uncertain_cells"),
            clean_rows,
        )
    except Exception as exc:
        # Report model failure through the explicit AI entry point.
        logger.warning("[Recognize] AI recognition unavailable: %s", type(exc).__name__)
    return result


def _score_is_validated(result):
    validation = result.get("validation") or {}
    achievement_calc = validation.get("achievement_calc") or {}
    return (
        bool(validation.get("song_id"))
        and achievement_calc.get("consistent") is True
        and achievement_calc.get("complete") is True
        and not validation.get("uncertain_cells")
    )


def score_recognition_needs_manual_fix(result) -> bool:
    judgement = (result.get("parsed") or {}).get("sub_judgement") or {}
    achievement = (result.get("parsed") or {}).get("achievement")
    fully_validated = (
        _score_is_validated(result)
        and not (result.get("validation") or {}).get("unmatched_notes")
        and isinstance(achievement, (int, float))
        and not isinstance(achievement, bool)
        and 0 <= achievement <= 101
    )
    has_judgement_data = any(isinstance(judgement.get(row_name), dict) for row_name in JUDGEMENT_ROW_NAMES)
    return has_judgement_data and not fully_validated


def _load_ocr_module() -> tuple[tuple[str, ...], Any, Any]:
    from modules.score_recognition.ocr import OCR_FIELDS, process_image_data
    from modules.score_recognition.ocr_engine import PaddleOcrEngine

    return OCR_FIELDS, PaddleOcrEngine, process_image_data


def _engine() -> Any:
    global _ENGINE, _OCR_LAST_USED
    with _ENGINE_LOCK:
        if _ENGINE is None:
            _, PaddleOcrEngine, _ = _load_ocr_module()
            _ENGINE = PaddleOcrEngine(lang="japan")
        _OCR_LAST_USED = time.monotonic()
        return _ENGINE


def _manage_model_memory(*, periodic: bool, rss_before: float | None = None) -> bool:
    """Called under _OCR_LOCK after closing the frame or by the idle cleaner."""
    global _ENGINE, _ENGINE_REQUEST_COUNT
    rss_mb = _process_rss_mb()
    available = _available_memory_mb()
    pressure = OCR_MIN_AVAILABLE_MB > 0 and available is not None and available < OCR_MIN_AVAILABLE_MB
    if not periodic:
        logger.info(
            "[Recognize] OCR memory: rss_before=%sMB rss_after=%sMB requests=%s available=%sMB",
            rss_before,
            rss_mb,
            _ENGINE_REQUEST_COUNT,
            available,
        )

    # Preview requests can load only the cropper. Never import it for cleanup.
    cropper = sys.modules.get("modules.score_recognition.cropper")
    released_cropper = False
    if cropper is not None and (periodic or pressure):
        released_cropper = cropper.cleanup_cropper_memory(pressure=pressure)

    reason = None
    rss_limit = OCR_ENGINE_IDLE_RESET_RSS_MB if periodic else OCR_ENGINE_MAX_RSS_MB
    if pressure:
        reason = "memory_pressure"
    elif periodic and OCR_IDLE_SECONDS > 0 and time.monotonic() - _OCR_LAST_USED >= OCR_IDLE_SECONDS:
        reason = "idle_timeout"
    elif not periodic and OCR_ENGINE_MAX_REQUESTS > 0 and _ENGINE_REQUEST_COUNT >= OCR_ENGINE_MAX_REQUESTS:
        reason = "request_threshold"
    elif rss_limit > 0 and rss_mb is not None and rss_mb >= rss_limit:
        reason = "idle_rss_threshold" if periodic else "rss_threshold"

    released_engine = False
    if reason:
        with _ENGINE_LOCK:
            if _ENGINE is not None:
                _ENGINE = None
                _ENGINE_REQUEST_COUNT = 0
                released_engine = True
    if released_engine or (pressure and released_cropper):
        collected = gc.collect()
        logger.info(
            "[Recognize] OCR engine reset: reason=%s rss=%sMB available=%sMB paddle=%s yolo=%s collected=%s",
            reason,
            rss_mb,
            available,
            released_engine,
            released_cropper,
            collected,
        )
    if released_engine and reason == "idle_timeout":
        # Preserve opt-in scheduled refresh, never rebuild under pressure.
        try:
            _engine()
        except Exception:
            logger.exception("[Recognize] Idle OCR rebuild failed; next request will retry")
    return released_engine or released_cropper


def cleanup_score_recognizer_memory() -> bool:
    """Skip the entire pipeline while a recognition or preview is running."""
    if not _OCR_LOCK.acquire(blocking=False):
        return False
    try:
        return _manage_model_memory(periodic=True)
    finally:
        _OCR_LOCK.release()


def initialize_score_recognizer() -> None:
    """Exercise detection and recognition before the first real command."""
    from PIL import ImageDraw, ImageFont

    with _OCR_LOCK, Image.new("RGB", (320, 80), "white") as sample:
        ImageDraw.Draw(sample).text((12, 10), "100.1234%", font=ImageFont.load_default(size=40), fill="black")
        engine = _engine()
        engine.read(sample)
        with Image.new("RGB", (96, 32), "white") as digits:
            ImageDraw.Draw(digits).text((12, 1), "123", font=ImageFont.load_default(size=24), fill="black")
            engine.read_digit_cells([digits])


def build_score_crop_preview_image(
    image_bytes: bytes, *, skin=None, ver="jp", timezone_offset=9, bg_filter=None
) -> Image.Image:
    from modules.images.recognition import generate_crop_preview_picture
    from modules.score_recognition.cropper import crop_result_fields_in_memory

    with ExitStack() as stack:
        with _OCR_LOCK, closing(decode_score_image(image_bytes)) as image:
            fields = crop_result_fields_in_memory(image)["fields"]
        for field in fields.values():
            if isinstance(field.get("image"), Image.Image):
                stack.callback(field["image"].close)
        crops = []
        for name in ("main_title", "main_achievement", "sub_judgement_table"):
            if name in fields:
                crop = fields[name]["image"]
                if crop.mode != "RGB":
                    crop = stack.enter_context(closing(crop.convert("RGB")))
                crops.append((name, crop))
        if not crops:
            raise InvalidScoreImageError("No score result crop fields were detected")
        return generate_crop_preview_picture(
            crops, skin=skin, ver=ver, timezone_offset=timezone_offset, bg_filter=bg_filter
        )


def recognize_score_image_bytes(
    image_bytes: bytes,
    fields: tuple[str, ...] | None = None,
    line_like_preprocess: bool = False,
    ver: str = "jp",
    layout_override: str | None = None,
    *,
    include_cells: bool = False,
) -> dict[str, Any]:
    global _ENGINE_REQUEST_COUNT, _OCR_LAST_USED
    # Waiting requests retain only compressed bytes, never full RGB frames.
    lock_started_at = time.perf_counter()
    with _OCR_LOCK:
        lock_wait_seconds = time.perf_counter() - lock_started_at
        if lock_wait_seconds >= 1.0:
            logger.info("[Recognize] OCR lock wait: %.3fs", lock_wait_seconds)
        rss_before = _process_rss_mb()
        try:
            with closing(decode_score_image(image_bytes, line_like_preprocess=line_like_preprocess)) as image:
                result = _recognize_decoded_image(image, fields, layout_override, include_cells)
            if _ENGINE is not None:
                _ENGINE_REQUEST_COUNT += 1
            return result
        finally:
            _OCR_LAST_USED = time.monotonic()
            _manage_model_memory(periodic=False, rss_before=rss_before)


def _recognize_decoded_image(image, fields, layout_override, include_cells=False):
    ocr_fields, _, process_image_data = _load_ocr_module()
    selected_fields = tuple(fields or ocr_fields)

    def process(layout=None):
        kwargs = {"engine_factory": _engine}
        if include_cells:
            kwargs["include_cells"] = True
        if layout is not None:
            kwargs["layout_override"] = layout
        return process_image_data(
            image,
            selected_fields,
            None,
            **kwargs,
        )

    try:
        return process(layout_override)
    except Exception as primary_error:
        if layout_override is not None:
            raise
        from modules.score_recognition.dxnet_fields import is_dxnet_result_screenshot

        if is_dxnet_result_screenshot(image):
            raise
        try:
            result = process("dxnet")
        except Exception:
            raise primary_error from None
        logger.info(
            "[Recognize] DX NET OCR fallback completed after photo OCR error: %s",
            type(primary_error).__name__,
        )
    return result
