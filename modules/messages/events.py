"""Run normalized chat commands, nearby queries and account disconnects."""

import asyncio
import logging

from modules.commands.dispatch import build_command_context, dispatch_command
from modules.commands.mention_parser import clean_message_text
from modules.commands.recognition import handle_fix_record_command, handle_recognize_command
from modules.maimai.stores import get_nearby_maimai_stores
from modules.messages.replies import smart_reply
from modules.messages.results import nearby
from modules.messages.text import get_nearby_stores_alt_text, maintenance_error, store_error
from modules.plugin_manager import dispatch_plugin_session
from modules.runtime.workers import count_sync_reply

logger = logging.getLogger(__name__)


def handle_text_message(event):
    original_text = event.text
    cleaned_text, cleaned_multiline_text = clean_message_text(event.text)
    event.text = cleaned_text

    if original_text != cleaned_text:
        logger.debug("[TextCleaning] Normalized message: user_id=%s", event.user_id)

    if handle_fix_record_command(event, cleaned_multiline_text):
        return

    if handle_recognize_command(event, cleaned_text):
        return

    ctx = build_command_context(event, cleaned_text)
    plugin_session_reply = dispatch_plugin_session(ctx)
    if plugin_session_reply is not None:
        count_sync_reply()
        smart_reply(
            ctx.user_id,
            ctx.reply_token,
            plugin_session_reply,
            source_type=ctx.source_type,
        )
        return

    if ctx.text.startswith("/"):
        ctx.text = ctx.text[1:].lstrip()
        event.text = ctx.text

    dispatch_command(ctx)


def handle_location_message(event):
    """
    位置消息处理 - 异步获取附近机厅
    """
    lat = event.latitude
    lng = event.longitude
    user_id = event.user_id

    stores = asyncio.run(get_nearby_maimai_stores(lat, lng))

    # 检查维护状态
    if stores == "MAINTENANCE":
        reply_message = maintenance_error(user_id)
    elif not stores:
        reply_message = store_error(user_id)
    else:
        reply_message = nearby(user_id, get_nearby_stores_alt_text(user_id), stores[:35])

    smart_reply(
        event.user_id,
        event.reply_token,
        reply_message,
        source_type=event.source_type,
    )
