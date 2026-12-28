"""chat command handlers for account actions, queries and image generation."""

import asyncio
import logging
import re

from modules.clients import download_attachment
from modules.commands.command_config import RANK_COMMANDS
from modules.commands.command_parsers import (
    command_argument,
    parse_bpm_query,
    parse_filter_mode,
    parse_level_records_query,
    parse_note_counts,
    parse_paginated_keyword,
    parse_plate_query,
)
from modules.commands.command_parsers import parse_level_rank_progress as _parse_level_rank_progress_text
from modules.i18n import get_user_language, language_catalog
from modules.image_orchestrator import (
    generate_level_rank_progress,
    generate_level_records,
    generate_plate_rcd,
    generate_records,
    generate_version_songs,
    random_song,
    search_song,
)
from modules.messages.image_errors import failure_reason, image_failure
from modules.messages.results import account_action, calculation, service_status, status
from modules.messages.text import input_error, segaid_error, song_error
from modules.platform.actions import account_action_url
from modules.query_handlers import (
    _private_chat_warning,
    get_ranking,
    handle_export_command,
    handle_rc_command,
    search_by_artist,
    search_by_bpm,
    search_by_designer,
)
from modules.runtime.status import bot_status_data
from modules.score_calculator import get_note_score
from modules.score_recognition.recognizer import recognize_score_image_bytes
from modules.score_recognition.results import InvalidScoreImageError
from modules.user_db import get_user
from modules.user_manager import can_open_settings, has_full_account

logger = logging.getLogger(__name__)


def _check_private_or_warn(ctx, warn_text_dict):
    return _private_chat_warning(ctx.user_id, ctx.source_type, warn_text_dict)


def cmd_notice(ctx):
    from modules.messages.results import notice, text_message
    from modules.notice_manager import get_latest_published_notice
    from modules.platform.locale import translate

    latest = get_latest_published_notice()
    if not latest:
        return text_message(translate("暂无公告", ctx.reply_token.language))
    if ctx.source_type == "user" and not ctx.user_id.startswith("guest:"):
        ctx.reply_token.notice_read = (ctx.user_id, latest["id"])
    return notice(latest)


def cmd_status(ctx):
    return service_status(**bot_status_data(ctx.user_id))


def cmd_ranking(ctx):
    ver_arg = ctx.match.group(3) if ctx.match else None
    return get_ranking(ctx.user_id, ctx.id_use, ver_arg)


def cmd_artist(ctx):
    keyword, page = parse_paginated_keyword(ctx.text)
    return search_by_artist(ctx.user_id, keyword, ctx.mai_ver, page, ctx.source_type)


def cmd_designer(ctx):
    keyword, page = parse_paginated_keyword(ctx.text)
    return search_by_designer(ctx.user_id, keyword, ctx.mai_ver, page, ctx.source_type)


def cmd_bpm(ctx):
    query = parse_bpm_query(ctx.text)
    if query is None:
        return input_error(ctx.user_id)
    return search_by_bpm(
        ctx.user_id,
        query.minimum,
        query.maximum,
        ctx.mai_ver,
        query.page,
        ctx.source_type,
    )


def cmd_song_info(ctx):
    keyword = command_argument(ctx.text)
    if not keyword:
        quoted_message_id = getattr(ctx.event, "quoted_message_id", None)
        if quoted_message_id:
            try:
                image_bytes = download_attachment(quoted_message_id)
            except (InvalidScoreImageError, OSError) as exc:
                return image_failure(
                    failure_reason(exc, "download"), "info", ctx.event.provider,
                    get_user_language(ctx.user_id), group=bool(ctx.event.conversation),
                )
            try:
                recognition = recognize_score_image_bytes(
                    image_bytes,
                    fields=("main_title",),
                )
            except InvalidScoreImageError:
                return song_error(ctx.user_id)
            keyword = str((recognition.get("parsed") or {}).get("title") or "").strip()
            if not keyword:
                return song_error(ctx.user_id)
            logger.info(
                "[SongInfo] OCR title search: user_id=%s title=%s",
                ctx.user_id,
                keyword,
            )
    return asyncio.run(search_song(ctx.user_id, keyword, ctx.mai_ver))


def cmd_random_song(ctx):
    keyword = command_argument(ctx.text)
    return asyncio.run(random_song(ctx.user_id, keyword, ctx.mai_ver))


def cmd_rc(ctx):
    return handle_rc_command(ctx.text, ctx.user_id)


def cmd_export(ctx):
    if ctx.source_type != "user":
        from modules.i18n import get_user_language
        from modules.messages.results import text_message
        from modules.platform.locale import translate

        return text_message(translate("请在私聊中操作", get_user_language(ctx.user_id)))
    fmt = ctx.match.group(2).lower()
    return handle_export_command(ctx.user_id, fmt)


def cmd_plate(ctx):
    title, filter_mode = parse_plate_query(ctx.text)
    return asyncio.run(
        generate_plate_rcd(ctx.user_id, ctx.id_use, title, ctx.mai_ver_use, filter_mode=filter_mode)
    )


def cmd_level_records(ctx):
    level, page = parse_level_records_query(ctx.text)
    return asyncio.run(generate_level_records(ctx.user_id, ctx.id_use, level, ctx.mai_ver_use, page))


def cmd_version_songs(ctx):
    title = re.sub(r"\s*\+\s*", " PLUS", command_argument(ctx.text)).strip()
    return asyncio.run(generate_version_songs(ctx.user_id, title, ctx.mai_ver))


def cmd_level_rank_list(ctx):
    level = command_argument(ctx.text)
    return asyncio.run(generate_level_rank_progress(ctx.user_id, ctx.user_id, level, ver=ctx.mai_ver))


def cmd_level_rank_progress(ctx):
    msg_lower = ctx.text.lower()
    level, rank = _parse_level_rank_progress_text(msg_lower)
    if not level or not rank:
        return input_error(ctx.user_id)
    filter_mode = parse_filter_mode(msg_lower)
    return asyncio.run(
        generate_level_rank_progress(
            ctx.user_id, ctx.id_use, level, rank, ctx.mai_ver_use, filter_mode=filter_mode
        )
    )


def cmd_b_records(ctx):
    msg_lower = ctx.text.lower()
    splits = re.split(r"[ \n]", msg_lower, maxsplit=1)
    first = splits[0]
    rest = splits[1] if len(splits) > 1 else ""
    mode = None
    for aliases, mode_value in RANK_COMMANDS.items():
        if first in aliases:
            mode = mode_value
            break
    if mode is None:
        return input_error(ctx.user_id)
    return asyncio.run(generate_records(ctx.user_id, ctx.id_use, mode, rest, ctx.mai_ver_use))


def cmd_calc_notes(ctx):
    notes = parse_note_counts(ctx.text)
    if notes is None:
        return input_error(ctx.user_id)
    return calculation(
        notes,
        get_note_score(notes),
        user_id=ctx.user_id,
    )


def cmd_bind(ctx):
    warn = _check_private_or_warn(ctx, language_catalog("messages.bind_group_warning_text"))
    if warn is not None:
        return warn
    if has_full_account(get_user(ctx.user_id) or {}):
        return status(
            language_catalog("main.already_linked_title"),
            language_catalog("messages.already_bound_text"),
            ctx.user_id,
            tone="warning",
        )
    url = account_action_url("bind")
    return account_action("bind", url, ctx.user_id)


def cmd_settings(ctx):
    warn = _check_private_or_warn(ctx, language_catalog("messages.settings_group_warning_text"))
    if warn is not None:
        return warn
    if not can_open_settings(get_user(ctx.user_id) or {}):
        return segaid_error(ctx.user_id)
    url = account_action_url("settings")
    return account_action("settings", url, ctx.user_id)
