"""Button actions, notice votes and command fallback for LINE postbacks."""

import asyncio
import logging
import re
from types import SimpleNamespace

from linebot.v3.messaging import TextMessage

from modules.commands.command_help import command_help_message
from modules.commands.dispatch import build_command_context, dispatch_command
from modules.i18n import (
    DEFAULT_WEB_LANGUAGE,
    format_catalog,
    get_user_language,
    language_catalog,
    select_text,
)
from modules.image_orchestrator import get_song_record_by_id, search_song_by_id
from modules.line_client import configuration, show_loading
from modules.line_messenger import notify_admins_error, smart_reply
from modules.messages.text import input_error, system_error_text
from modules.notice_manager import calculate_notice_stats, get_notice_by_id
from modules.perm_request_handler import accept_perm_request, reject_perm_request
from modules.query_handlers import calc_by_id
from modules.user_db import get_user_field
from modules.user_manager import record_notice_vote

logger = logging.getLogger(__name__)


def _permission_reply(user_id: str, request_id: str, action: str) -> TextMessage:
    if action == "accept":
        result = accept_perm_request(user_id, request_id)
    else:
        result = reject_perm_request(user_id, request_id)

    if result["success"]:
        template = language_catalog(f"messages.perm_request_{action}_success_text")
        text = select_text(template, user_id).format(
            token_id=result["token_id"], requester_name=result.get("requester_name", result["token_id"])
        )
    elif result.get("error") == "Request not found":
        text = select_text(language_catalog("messages.perm_request_already_processed_text"), user_id)
    else:
        notify_admins_error(
            error_title=f"Permission Request {action.title()} Error",
            error_details=f"Error: {result['error']}\nMessage: {result['message']}\nRequest ID: {request_id}",
            context={"Request ID": request_id, "Error Type": result['error']},
            user_id=user_id,
        )
        text = select_text(system_error_text, user_id)
    return TextMessage(text=text)


def handle_postback_command(event, text):
    """Handle button-only commands before falling back to text dispatch."""
    user_id = event.source.user_id
    source_type = getattr(event.source, 'type', 'user')
    cleaned = re.sub(r"\s+", " ", text.strip())

    help_match = re.fullmatch(r"help\s+([A-Za-z0-9_]+)", cleaned, re.IGNORECASE)
    if help_match:
        reply_msg = command_help_message(help_match.group(1), user_id)
        if reply_msg is None:
            reply_msg = input_error(user_id)
        smart_reply(
            user_id, event.reply_token, reply_msg, configuration, addition=False, source_type=source_type
        )
        return True

    permission = re.fullmatch(r"(accept|reject)-perm-request\s+(\S+)", cleaned, re.IGNORECASE)
    if permission:
        reply_msg = _permission_reply(user_id, permission.group(2), permission.group(1).lower())
        smart_reply(user_id, event.reply_token, reply_msg, configuration, source_type=source_type)
        return True

    search_match = re.fullmatch(r"search-song\s+(\S{6})", cleaned, re.IGNORECASE)
    if search_match:
        if source_type == "user":
            show_loading(user_id)
        ver = get_user_field(user_id, 'version') or "jp"
        reply_msg = asyncio.run(search_song_by_id(user_id, search_match.group(1), ver))
        smart_reply(
            user_id, event.reply_token, reply_msg, configuration, addition=False, source_type=source_type
        )
        return True

    calc_match = re.fullmatch(r"calc-song\s+(\S{6})", cleaned, re.IGNORECASE)
    if calc_match:
        ver = get_user_field(user_id, 'version') or "jp"
        reply_msg = calc_by_id(user_id, calc_match.group(1), ver)
        smart_reply(
            user_id, event.reply_token, reply_msg, configuration, addition=False, source_type=source_type
        )
        return True

    record_match = re.fullmatch(r"search-record\s+(\S{6})(?:&id_use=(\S+))?", cleaned, re.IGNORECASE)
    if record_match:
        if source_type == "user":
            show_loading(user_id)
        ver = get_user_field(user_id, 'version') or "jp"
        id_use = record_match.group(2) or user_id
        reply_msg = asyncio.run(get_song_record_by_id(user_id, id_use, record_match.group(1), ver))
        smart_reply(user_id, event.reply_token, reply_msg, configuration, source_type=source_type)
        return True

    return False


def _handle_notice_vote(event, data: str) -> bool:
    if "action=vote_notice" not in data:
        return False
    params = dict(param.split("=") for param in data.split("&"))
    notice_id = params.get("notice_id")
    vote_type = params.get("vote")
    if params.get("action") != "vote_notice" or not notice_id or vote_type not in ("support", "oppose"):
        return False

    notice = get_notice_by_id(notice_id)
    if not notice or not notice.get("voting_enabled"):
        logger.warning("[Notice] Vote unavailable: notice_id=%s", notice_id)
        return True

    user_id = event.source.user_id
    if not record_notice_vote(user_id, notice_id, vote_type):
        logger.error("[Notice] Vote failed: user_id=%s, notice_id=%s", user_id, notice_id)
        return True

    stats = calculate_notice_stats(notice_id)
    total = stats["support_count"] + stats["oppose_count"]
    text = format_catalog(
        "main.vote_success",
        support_count=stats["support_count"],
        support_percent=stats["support_count"] / total * 100 if total else 0,
        oppose_count=stats["oppose_count"],
        oppose_percent=stats["oppose_count"] / total * 100 if total else 0,
    )
    reply = TextMessage(
        text=select_text(text, language=get_user_language(user_id), default_language=DEFAULT_WEB_LANGUAGE)
    )
    smart_reply(user_id, event.reply_token, reply, configuration, addition=False)
    logger.info("[Notice] Vote processed: user_id=%s, notice_id=%s, vote=%s", user_id, notice_id, vote_type)
    return True


def handle_postback(event):
    data = event.postback.data
    try:
        if _handle_notice_vote(event, data) or handle_postback_command(event, data):
            return
        command_event = SimpleNamespace(
            source=event.source,
            reply_token=event.reply_token,
            message=SimpleNamespace(text=data, type="text"),
        )
        dispatch_command(build_command_context(command_event, data))
    except Exception:
        logger.exception("[Postback] Error processing postback: user_id=%s", event.source.user_id)
