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
OCR_IDLE_SECONDS = max(0, float(os.getenv("JIETNG_OCR_IDLE_SECONDS", "300")))
OCR_ENGINE_MAX_REQUESTS = int(os.getenv("JIETNG_OCR_ENGINE_MAX_REQUESTS", "60"))
OCR_ENGINE_MAX_RSS_MB = float(os.getenv("JIETNG_OCR_ENGINE_MAX_RSS_MB", "1800"))
OCR_ENGINE_IDLE_RESET_RSS_MB = float(os.getenv("JIETNG_OCR_ENGINE_IDLE_RESET_RSS_MB", "1400"))


def _process_rss_mb() -> float | None:
    try:
        import psutil

        return round(psutil.Process(os.getpid()).memory_info().rss / (1024**2), 1)
    except Exception:
        return None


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


def _reset_ocr_engine(reason: str, rss_mb: float | None = None) -> bool:
    global _ENGINE, _ENGINE_REQUEST_COUNT
    with _ENGINE_LOCK:
        if _ENGINE is None:
            return False
        _ENGINE = None
        _ENGINE_REQUEST_COUNT = 0
    collected = gc.collect()
    logger.info(
        "[Recognize] OCR engine reset: reason=%s rss=%sMB collected=%s",
        reason,
        rss_mb,
        collected,
    )
    return True


def cleanup_score_recognizer_memory() -> bool:
    """Recycle only loaded components; never import models just to clean up."""
    cleaned = False
    for module_name, callback in (('modules.score_recognition.cropper', 'cleanup_cropper_memory'),):
        module = sys.modules.get(module_name)
        if module is not None:
            cleaned = getattr(module, callback)() or cleaned
    if not _OCR_LOCK.acquire(blocking=False):
        return cleaned
    try:
        rss_mb = _process_rss_mb()
        idle = OCR_IDLE_SECONDS > 0 and time.monotonic() - _OCR_LAST_USED >= OCR_IDLE_SECONDS
        high_rss = (
            OCR_ENGINE_IDLE_RESET_RSS_MB > 0 and rss_mb is not None and rss_mb >= OCR_ENGINE_IDLE_RESET_RSS_MB
        )
        if _ENGINE is not None and (idle or high_rss):
            cleaned = _reset_ocr_engine('idle_timeout' if idle else 'idle_rss_threshold', rss_mb) or cleaned
            if idle:
                try:
                    _engine()
                    logger.info('[Recognize] Rebuilt idle OCR engine')
                except Exception:
                    logger.exception('[Recognize] Idle OCR rebuild failed; next request will retry')
    finally:
        _OCR_LOCK.release()
    return cleaned


def initialize_score_recognizer() -> None:
    """Exercise detection and recognition before the first real command."""
    from PIL import ImageDraw, ImageFont

    with _OCR_LOCK, Image.new("RGB", (320, 80), "white") as sample:
        ImageDraw.Draw(sample).text((12, 10), "100.1234%", font=ImageFont.load_default(size=40), fill="black")
        _engine().read(sample)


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
) -> dict[str, Any]:
    # Waiting requests retain only compressed bytes, never full RGB frames.
    lock_started_at = time.perf_counter()
    with _OCR_LOCK:
        lock_wait_seconds = time.perf_counter() - lock_started_at
        if lock_wait_seconds >= 1.0:
            logger.info("[Recognize] OCR lock wait: %.3fs", lock_wait_seconds)
        with closing(decode_score_image(image_bytes, line_like_preprocess=line_like_preprocess)) as image:
            return _recognize_decoded_image(image, fields, layout_override)


def _recognize_decoded_image(image, fields, layout_override):
    global _ENGINE_REQUEST_COUNT, _OCR_LAST_USED
    rss_before = _process_rss_mb()
    ocr_fields, _, process_image_data = _load_ocr_module()
    selected_fields = tuple(fields or ocr_fields)

    def process(layout=None):
        kwargs = {"engine_factory": _engine}
        if layout is not None:
            kwargs["layout_override"] = layout
        return process_image_data(
            image,
            selected_fields,
            None,
            **kwargs,
        )

    try:
        try:
            result = process(layout_override)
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
    finally:
        _OCR_LAST_USED = time.monotonic()
    _ENGINE_REQUEST_COUNT += 1
    rss_after = _process_rss_mb()
    if rss_before is not None or rss_after is not None:
        logger.info(
            "[Recognize] OCR memory: rss_before=%sMB rss_after=%sMB requests=%s",
            rss_before,
            rss_after,
            _ENGINE_REQUEST_COUNT,
        )
    if OCR_ENGINE_MAX_REQUESTS > 0 and _ENGINE_REQUEST_COUNT >= OCR_ENGINE_MAX_REQUESTS:
        _reset_ocr_engine("request_threshold", rss_after)
    elif OCR_ENGINE_MAX_RSS_MB > 0 and rss_after is not None and rss_after >= OCR_ENGINE_MAX_RSS_MB:
        _reset_ocr_engine("rss_threshold", rss_after)
    return result
