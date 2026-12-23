"""LINE text, location, membership and fallback event handlers."""

import asyncio
import logging

from modules.bindtoken_manager import generate_bind_token
from modules.commands.dispatch import build_command_context, dispatch_command
from modules.commands.mention_parser import clean_message_text
from modules.commands.mention_parser import should_ignore_mentions as check_mention_filter
from modules.commands.recognition import handle_fix_record_command, handle_recognize_command
from modules.event_tracker import track_event
from modules.liff_urls import account_action_url
from modules.line_client import configuration, mark_message_as_read
from modules.line_messenger import smart_reply
from modules.maimai.stores import get_nearby_maimai_stores
from modules.messages.service import generate_welcome_flex
from modules.messages.text import get_nearby_stores_alt_text, maintenance_error, store_error
from modules.plugin_manager import dispatch_plugin_session
from modules.rich_menu_manager import link_rich_menu_for_state, unlink_rich_menu
from modules.runtime.workers import count_sync_reply
from modules.storelist_generator import generate_store_buttons
from modules.user_db import get_user
from modules.user_manager import add_user, delete_user

logger = logging.getLogger(__name__)


def handle_text_message(event):
    mark_message_as_read(getattr(event.message, 'mark_as_read_token', None), event.source.user_id)

    # 忽略 @ALL 和多用户提及
    if check_mention_filter(event):
        return
    original_text = event.message.text
    cleaned_text, cleaned_multiline_text = clean_message_text(event)
    event.message.text = cleaned_text  # 兼容下游 async_*_task 读 event.message.text

    if original_text != cleaned_text:
        logger.debug("[TextCleaning] Normalized message: user_id=%s", event.source.user_id)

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
            configuration,
            source_type=ctx.source_type,
        )
        return

    if ctx.text.startswith("/"):
        ctx.text = ctx.text[1:].lstrip()
        event.message.text = ctx.text

    dispatch_command(ctx)


def handle_location_message(event):
    """
    位置消息处理 - 异步获取附近机厅
    """
    # 标记消息为已读（使用 webhook 提供的 token）
    mark_as_read_token = getattr(event.message, 'mark_as_read_token', None)
    mark_message_as_read(mark_as_read_token, event.source.user_id)

    lat = event.message.latitude
    lng = event.message.longitude
    user_id = event.source.user_id

    stores = asyncio.run(get_nearby_maimai_stores(lat, lng))

    # 检查维护状态
    if stores == "MAINTENANCE":
        reply_message = maintenance_error(user_id)
    elif not stores:
        reply_message = store_error(user_id)
    else:
        reply_message = generate_store_buttons(user_id, get_nearby_stores_alt_text(user_id), stores[:35])

    smart_reply(
        event.source.user_id,
        event.reply_token,
        reply_message,
        configuration,
        source_type=getattr(event.source, 'type', 'user'),
    )


# Follow 事件处理
def handle_follow(event):
    user_id = event.source.user_id
    reply_token = event.reply_token

    add_user(user_id)
    link_rich_menu_for_state(user_id, get_user(user_id))

    bind_url = account_action_url(
        "bind",
        "sega_bind",
        token=generate_bind_token(user_id),
    )
    reply_message = generate_welcome_flex(user_id, bind_url=bind_url)

    return smart_reply(user_id, reply_token, reply_message, configuration, False)


# Unfollow 事件处理
def handle_unfollow(event):
    user_id = event.source.user_id
    logger.info(f"[UnfollowEvent] {user_id} left")
    unlink_rich_menu(user_id)
    track_event("user_unbind", user_id=user_id, metadata={"source": "line_unfollow"})
    return delete_user(user_id)


# Join 事件处理
def handle_join(event):
    reply_token = event.reply_token
    group_id = event.source.group_id
    logger.info(f"[JoinEvent] Joined {group_id}")
    reply_msg = generate_welcome_flex(group=True)
    return smart_reply(None, reply_token, reply_msg, configuration, False)


# MemberJoined 事件处理
def handle_member_joined(event):
    reply_token = event.reply_token
    logger.info("[MemberJoinedEvent] New Member(s) Joined")
    reply_msg = generate_welcome_flex(group=True)
    return smart_reply(None, reply_token, reply_msg, configuration, False)


# Default 事件处理 - 未匹配的事件类型，已读并忽略
def handle_default(event):
    logger.debug(f"[DefaultHandler] Unhandled event: {event.__class__.__name__}")
    mark_as_read_token = getattr(getattr(event, 'message', None), 'mark_as_read_token', None)
    mark_message_as_read(mark_as_read_token)
