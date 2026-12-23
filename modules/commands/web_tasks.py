"""Network tasks for LINE commands and administrator-triggered updates."""

import asyncio
import logging
import re

from modules.commands.command_config import RANK_COMMANDS
from modules.event_tracker import track_event
from modules.i18n import language_catalog
from modules.image_orchestrator import generate_friend_record, get_song_record, login_rate_limit_message
from modules.line_client import configuration
from modules.line_messenger import smart_reply
from modules.maimai.friends import get_friends_list
from modules.maimai_manager import login_to_maimai
from modules.maimai_sync import maimai_update
from modules.messages.profiles import generate_friend_buttons
from modules.messages.service import generate_status_flex
from modules.messages.text import friend_error, get_friend_list_alt_text, maintenance_error, segaid_error
from modules.user_db import get_user, get_user_field

logger = logging.getLogger(__name__)


def _run_update(user_id, ver, trigger):
    try:
        reply = asyncio.run(maimai_update(user_id, ver))
    except Exception as exc:
        track_event(
            "sync_task",
            user_id=user_id,
            metadata={"success": False, "trigger": trigger, "error": str(exc)[:200]},
        )
        raise
    track_event("sync_task", user_id=user_id, metadata={"success": True, "trigger": trigger})
    return reply


def async_maimai_update_task(ctx):
    reply = _run_update(ctx.user_id, ctx.mai_ver, "user")
    if ctx.reply_token:
        smart_reply(ctx.user_id, ctx.reply_token, reply, configuration, source_type=ctx.source_type)


def async_admin_maimai_update_task(event):
    user_id = event.source.user_id
    ver = get_user_field(user_id, "version")
    _run_update(user_id, ver if ver is not None else "jp", "admin")


def async_get_friend_list_task(ctx):
    """异步获取好友列表任务 - 在网络队列中执行，实时登录SEGA抓取"""
    user_id = ctx.user_id
    reply_token = ctx.reply_token

    source_type = ctx.source_type
    if source_type != 'user':
        smart_reply(
            user_id,
            reply_token,
            generate_status_flex(
                language_catalog("main.private_chat_title"),
                language_catalog("messages.friend_rcd_group_warning_text"),
                user_id,
                tone="warning",
            ),
            configuration,
            addition=False,
        )
        return

    _udata = get_user(user_id)
    if not _udata or 'sega_id' not in _udata:
        smart_reply(user_id, reply_token, segaid_error(user_id), configuration, source_type=source_type)
        return

    sega_id = _udata.get('sega_id')
    sega_pwd = _udata.get('sega_pwd')
    ver = _udata.get('version', 'jp')
    aime = _udata.get('aime', 0)

    try:
        cookies = asyncio.run(login_to_maimai(sega_id, sega_pwd, ver=ver, aime=aime))
        if cookies == "RATE_LIMITED":
            smart_reply(
                user_id,
                reply_token,
                login_rate_limit_message(user_id),
                configuration,
                source_type=source_type,
            )
            return
        if cookies is None:
            smart_reply(user_id, reply_token, segaid_error(user_id), configuration, source_type=source_type)
            return
        if cookies == "MAINTENANCE":
            smart_reply(
                user_id, reply_token, maintenance_error(user_id), configuration, source_type=source_type
            )
            return

        friend_list = asyncio.run(get_friends_list(cookies, ver))
        if friend_list == "MAINTENANCE":
            smart_reply(
                user_id, reply_token, maintenance_error(user_id), configuration, source_type=source_type
            )
            return
        if not friend_list:
            smart_reply(user_id, reply_token, friend_error(user_id), configuration, source_type=source_type)
            return

        friend_num = len(friend_list)
        if friend_num <= 10:
            group_size = 10
        elif 14 < friend_num <= 16:
            group_size = 8
        elif 17 <= friend_num <= 18:
            group_size = 9
        else:
            group_size = 7

        reply_msg = generate_friend_buttons(
            user_id, get_friend_list_alt_text(user_id), friend_list, group_size
        )
        smart_reply(user_id, reply_token, reply_msg, configuration, source_type=source_type)

    except Exception as e:
        logger.exception(f"[FriendList] ✗ Failed to get friend list: user_id={user_id}, error={e}")
        smart_reply(user_id, reply_token, friend_error(user_id), configuration, source_type=source_type)


def async_generate_friend_record_task(ctx):
    """异步生成好友成绩任务 - 在网络队列中执行"""
    user_message = ctx.text
    user_id = ctx.user_id
    reply_token = ctx.reply_token

    # 检查是否在群聊中发送
    source_type = ctx.source_type
    if source_type != 'user':
        reply_message = generate_status_flex(
            language_catalog("main.private_chat_title"),
            language_catalog("messages.friend_rcd_group_warning_text"),
            user_id,
            tone="warning",
        )
        return smart_reply(user_id, reply_token, reply_message, configuration, addition=False)

    # 只拆分前两个空格，剩余内容作为 command
    parts = user_message.replace("friend-rcd ", "").strip().split(maxsplit=2)
    friend_code = parts[0] if len(parts) > 0 else ""
    record_type = parts[1] if len(parts) > 1 else "best50"
    command = parts[2] if len(parts) > 2 else ""

    # 转换 record_type 为标准格式
    std = False
    for aliases, standard_type in RANK_COMMANDS.items():
        if record_type.lower() in aliases:
            record_type = standard_type
            std = True
            break
    if not std:
        record_type = "best50"

    # 获取用户版本
    ver = ctx.mai_ver

    track_event("image_gen", user_id=user_id, metadata={"command": "friend-rcd", "source": "line"})

    # 直接通过网页爬取获取好友信息
    reply_msg = asyncio.run(generate_friend_record(user_id, friend_code, record_type, command, ver))

    smart_reply(user_id, reply_token, reply_msg, configuration, source_type=source_type)


def async_get_song_record_task(ctx):
    """Query using the command context resolved before queueing."""
    text = ctx.text.strip()
    acronym = "" if text.lower() == "record" else re.sub(r"\s+record$", "", text, flags=re.IGNORECASE).strip()
    track_event("image_gen", user_id=ctx.user_id, metadata={"command": "record", "source": "line"})
    reply_msg = asyncio.run(get_song_record(ctx.user_id, ctx.id_use, acronym, ctx.mai_ver_use))
    smart_reply(ctx.user_id, ctx.reply_token, reply_msg, configuration, source_type=ctx.source_type)
