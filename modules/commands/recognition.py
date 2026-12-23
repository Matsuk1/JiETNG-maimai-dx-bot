"""Manual score corrections and queued LINE image recognition."""

import asyncio
import logging
import re
import time
import traceback

from linebot.v3.messaging import ImageMessage

from modules.commands.command_config import require_command_access
from modules.commands.command_parsers import parse_fix_record_command
from modules.i18n import format_catalog, language_catalog
from modules.image_orchestrator import get_user_bg_filter
from modules.images.recognition import generate_score_recognition_picture
from modules.images.skins import user_skin
from modules.images.upload import upload_generated_image
from modules.line_client import configuration, download_line_message_content, show_loading
from modules.line_messenger import notify_admins_error, smart_reply
from modules.messages.scores import generate_score_recognition_flex
from modules.messages.service import generate_status_flex
from modules.messages.text import access_error
from modules.runtime.workers import enqueue_line_task, image_queries
from modules.score_recognition.recognizer import (
    build_score_crop_preview_image,
    recognize_score_image_bytes,
    recognize_score_with_ai,
    score_recognition_needs_manual_fix,
    validate_recognized_judgement,
)
from modules.score_recognition.results import expand_score_recognition_calc_variants
from modules.user_db import get_user_field
from modules.user_manager import get_user_timezone

logger = logging.getLogger(__name__)


def _score_image_message(result, user_id, ver):
    image = generate_score_recognition_picture(
        result,
        skin=user_skin(user_id),
        ver=ver,
        timezone_offset=get_user_timezone(user_id),
        bg_filter=get_user_bg_filter(user_id),
    )
    original_url, preview_url = asyncio.run(upload_generated_image(image, user_id))
    if not original_url or not preview_url:
        raise RuntimeError("Score recognition image upload failed")
    return ImageMessage(original_content_url=original_url, preview_image_url=preview_url)


def handle_fix_record_command(event, command_text: str) -> bool:
    try:
        parsed_command = parse_fix_record_command(command_text)
    except ValueError:
        parsed_command = False
    if parsed_command is None:
        return False

    user_id = event.source.user_id
    source_type = getattr(event.source, "type", "user")
    if parsed_command is False:
        message = generate_status_flex(
            language_catalog("main.correction_format_title"),
            language_catalog("main.correction_format_body"),
            user_id,
            tone="warning",
        )
    else:
        show_loading(user_id)
        title, achievement, judgement = parsed_command
        result = {
            "source": "manual",
            "parsed": {
                "title": title,
                "achievement": achievement,
                "sub_judgement": judgement,
                "raw": {},
            },
        }
        ver = get_user_field(user_id, "version", "jp") or "jp"
        result = validate_recognized_judgement(
            result,
            ver=ver,
            allow_ocr_alignment=False,
            preserve_input=True,
        )
        if score_recognition_needs_manual_fix(result):
            message = generate_score_recognition_flex(result, user_id)
        else:
            message = _score_image_message(result, user_id, ver)

    smart_reply(
        user_id,
        event.reply_token,
        message,
        configuration,
        addition=False,
        source_type=source_type,
    )
    return True


def _score_recognition_queue_task(
    event, command: str, quoted_message_id: str, force_flex: bool = False
) -> None:
    user_id = event.source.user_id
    source_type = getattr(event.source, 'type', 'user')
    request_started_at = time.perf_counter()
    try:
        logger.info(
            "[Recognize] → OCR started: command=%s user_id=%s quoted_message_id=%s",
            command,
            user_id,
            quoted_message_id,
        )
        download_started_at = time.perf_counter()
        image_bytes = download_line_message_content(quoted_message_id)
        download_seconds = time.perf_counter() - download_started_at
        if command == "crop":
            crop_img = build_score_crop_preview_image(
                image_bytes,
                skin=user_skin(user_id),
                ver=get_user_field(user_id, 'version') or 'jp',
                timezone_offset=get_user_timezone(user_id),
                bg_filter=get_user_bg_filter(user_id),
            )
            original_url, preview_url = asyncio.run(upload_generated_image(crop_img, user_id))
            if not original_url or not preview_url:
                raise RuntimeError("Score crop preview upload failed")
            reply_messages = [
                ImageMessage(
                    original_content_url=original_url,
                    preview_image_url=preview_url,
                )
            ]
            logger.info(
                "[Recognize] ✓ Crop completed: command=%s user_id=%s download=%.3fs total_before_reply=%.3fs",
                command,
                user_id,
                download_seconds,
                time.perf_counter() - request_started_at,
            )
        else:
            ver = get_user_field(user_id, "version", "jp") or "jp"
            if command == "ai-rec":
                result = recognize_score_with_ai(image_bytes, ver=ver)
            else:
                result = recognize_score_image_bytes(image_bytes, ver=ver)
                result = validate_recognized_judgement(
                    result,
                    ver=ver,
                    image_bytes=image_bytes,
                )
            result_variants = expand_score_recognition_calc_variants(result)
            if force_flex or (
                len(result_variants) == 1 and score_recognition_needs_manual_fix(result_variants[0])
            ):
                reply_messages = [
                    generate_score_recognition_flex(
                        result_variants,
                        user_id,
                    )
                ]
            else:
                reply_messages = [_score_image_message(variant, user_id, ver) for variant in result_variants]
            logger.info(
                "[Recognize] ✓ OCR completed: command=%s user_id=%s download=%.3fs "
                "total_before_reply=%.3fs title=%s validation=%s",
                command,
                user_id,
                download_seconds,
                time.perf_counter() - request_started_at,
                (result.get("parsed") or {}).get("title"),
                result.get("validation"),
            )
    except Exception as e:
        logger.exception("[Recognize] ✗ OCR failed: user_id=%s error=%s", user_id, e)
        notify_admins_error(
            error_title="Score Recognition Failed",
            error_details=f"{type(e).__name__}: {str(e)}\n\n{traceback.format_exc()}",
            context={"Task": "recognize", "QuotedMessageId": quoted_message_id},
            user_id=user_id,
        )
        reply_messages = [
            generate_status_flex(
                language_catalog("main.recognition_failed_title"),
                language_catalog("main.recognition_failed_body"),
                user_id,
                tone="danger",
            )
        ]

    try:
        reply_started_at = time.perf_counter()
        smart_reply(
            user_id,
            event.reply_token,
            reply_messages,
            configuration,
            addition=False,
            source_type=source_type,
        )
        logger.info(
            "[Recognize] ✓ Reply completed: command=%s user_id=%s reply=%.3fs total=%.3fs",
            command,
            user_id,
            time.perf_counter() - reply_started_at,
            time.perf_counter() - request_started_at,
        )
    except Exception as e:
        logger.exception("[Recognize] ✗ Reply failed: user_id=%s error=%s", user_id, e)
        notify_admins_error(
            error_title="Score Recognition Reply Failed",
            error_details=f"{type(e).__name__}: {str(e)}\n\n{traceback.format_exc()}",
            context={"Task": "recognize_reply", "QuotedMessageId": quoted_message_id},
            user_id=user_id,
        )


def handle_recognize_command(event, cleaned_text: str) -> bool:
    command_text = cleaned_text.strip().lower()
    command_match = re.fullmatch(r"(?P<command>ai-rec|rec|crop)(?:\s+(?P<suffix>-flex))?", command_text)
    if not command_match:
        return False
    command = command_match.group("command")
    force_flex = bool(command_match.group("suffix"))
    if force_flex and command not in {"rec", "ai-rec"}:
        return False

    user_id = event.source.user_id
    source_type = getattr(event.source, 'type', 'user')
    quoted_message_id = getattr(event.message, 'quoted_message_id', None)

    if not quoted_message_id:
        smart_reply(
            user_id,
            event.reply_token,
            generate_status_flex(
                language_catalog("main.score_image_required_title"),
                format_catalog(
                    "main.score_image_required_body",
                    command_text=command_text,
                ),
                user_id,
                tone="warning",
            ),
            configuration,
            addition=False,
            source_type=source_type,
        )
        return True

    try:
        require_command_access(user_id, command)
    except PermissionError:
        smart_reply(
            user_id,
            event.reply_token,
            access_error(user_id),
            configuration,
            addition=False,
            source_type=source_type,
        )
        return True

    enqueue_line_task(
        image_queries,
        event,
        f"score_{command}",
        _score_recognition_queue_task,
        (event, command, quoted_message_id, force_flex),
    )
    return True
