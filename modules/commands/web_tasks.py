"""Network tasks for chat commands."""

import asyncio
import logging
from datetime import datetime

from modules.commands.command_config import RANK_COMMANDS
from modules.commands.command_parsers import command_argument
from modules.event_tracker import track_event
from modules.i18n import language_catalog
from modules.image_orchestrator import (
    generate_friend_record,
    generate_records,
    get_song_record,
    login_rate_limit_message,
)
from modules.maimai import jp_access
from modules.maimai.friends import get_friends_list
from modules.maimai_manager import login_to_maimai
from modules.maimai_sync import sync_maimai_user_data
from modules.messages.replies import smart_reply
from modules.messages.results import friends, status, sync_result
from modules.messages.text import (
    friend_error,
    get_friend_list_alt_text,
    jp_restricted_message,
    maintenance_error,
    sega_auth_error,
    segaid_error,
)
from modules.platform.game_friends import GameFriends
from modules.user_db import get_user

logger = logging.getLogger(__name__)


async def maimai_update(user_id, ver="jp", *, include_image=True, trigger=None):
    previous_rating = ((get_user(user_id) or {}).get("personal_info") or {}).get("rating")
    try:
        result = await sync_maimai_user_data(user_id, ver)
    except Exception as exc:
        if trigger:
            track_event("sync_task", user_id=user_id, metadata={
                "success": False, "trigger": trigger, "error": type(exc).__name__,
            })
        raise

    if trigger:
        track_event("sync_task", user_id=user_id, metadata={
            "success": bool(result.get("success")), "trigger": trigger, "error": result.get("error"),
        })
    if result.get("error") == "Authentication failed":
        return sega_auth_error(user_id)
    if result.get("error") == "Account not bound":
        return segaid_error(user_id)
    if result.get("error") == jp_access.ERROR:
        return jp_restricted_message(user_id)
    if result.get("error") == "Rate limited":
        return login_rate_limit_message(user_id)
    if result.get("error") == "Maintenance":
        return maintenance_error(user_id)

    if not result.get("success"):
        return status(
            language_catalog("main.query_failed_title"),
            language_catalog("messages.sync_incomplete"),
            user_id,
            tone="warning",
        )

    extra_messages = []

    if (
        include_image
        and result.get("func_status", {}).get("Best Records")
        and result.get("func_status", {}).get("User Info")
        and result.get("rating") is not None
        and str(result["rating"]) != str(previous_rating)
    ):
        b50_message = await generate_records(user_id, user_id, ver=ver)
        if b50_message is not None:
            extra_messages.append(b50_message)

    messages = [
        sync_result(
            user_id=user_id,
            update_time=result.get("last_update") or datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            elapsed_time=result.get("elapsed_time", 0),
            func_status=result.get("func_status", {}),
            success=bool(result.get("success")),
        )
    ]

    messages.extend(extra_messages)

    return messages


def async_maimai_update_task(ctx):
    reply = asyncio.run(maimai_update(
        ctx.user_id, ctx.mai_ver, include_image=ctx.source_type == "user", trigger="user"
    ))
    if ctx.reply_token:
        smart_reply(ctx.user_id, ctx.reply_token, reply, source_type=ctx.source_type)


def async_get_friend_list_task(ctx):
    """异步获取好友列表任务 - 在网络队列中执行，实时登录SEGA抓取"""
    user_id = ctx.user_id
    reply_token = ctx.reply_token

    source_type = ctx.source_type
    if source_type != 'user':
        smart_reply(
            user_id,
            reply_token,
            status(
                language_catalog("main.private_chat_title"),
                language_catalog("messages.friend_rcd_group_warning_text"),
                user_id,
                tone="warning",
            ),
            addition=False,
        )
        return

    _udata = get_user(user_id)
    if not _udata or 'sega_id' not in _udata:
        smart_reply(user_id, reply_token, segaid_error(user_id), source_type=source_type)
        return

    sega_id = _udata.get('sega_id')
    sega_pwd = _udata.get('sega_pwd')
    ver = _udata.get('version', 'jp')
    aime = _udata.get('aime', 0)

    try:
        roster = GameFriends.for_chat(user_id)
        page = ctx.text.split()[-1]

        def roster_page(rows):
            size = getattr(getattr(reply_token, "client", None), "friend_page_size", 4)
            return friends(user_id, get_friend_list_alt_text(user_id), rows,
                           int(page) if page.isdecimal() else 1, size=size)

        if page.isdecimal() and (cached := roster.chat_roster()):
            reply = roster_page(cached)
            return smart_reply(user_id, reply_token, reply, source_type=source_type)
        cookies = asyncio.run(login_to_maimai(sega_id, sega_pwd, ver=ver, aime=aime))
        if cookies == "RATE_LIMITED":
            smart_reply(
                user_id,
                reply_token,
                login_rate_limit_message(user_id),
                source_type=source_type,
            )
            return
        if cookies is None:
            smart_reply(user_id, reply_token, sega_auth_error(user_id), source_type=source_type)
            return
        if cookies == "MAINTENANCE":
            smart_reply(user_id, reply_token, maintenance_error(user_id), source_type=source_type)
            return

        friend_list = asyncio.run(get_friends_list(cookies, ver))
        if friend_list == "MAINTENANCE":
            smart_reply(user_id, reply_token, maintenance_error(user_id), source_type=source_type)
            return
        if not friend_list:
            smart_reply(user_id, reply_token, friend_error(user_id), source_type=source_type)
            return

        roster.chat_roster(friend_list)
        reply_msg = roster_page(friend_list)
        smart_reply(user_id, reply_token, reply_msg, source_type=source_type)

    except jp_access.JPAccessRestricted:
        smart_reply(user_id, reply_token, jp_restricted_message(user_id), source_type=source_type)
    except Exception as e:
        logger.exception(f"[FriendList] ✗ Failed to get friend list: user_id={user_id}, error={e}")
        smart_reply(user_id, reply_token, friend_error(user_id), source_type=source_type)


def async_generate_friend_record_task(ctx):
    """异步生成好友成绩任务 - 在网络队列中执行"""
    user_message = ctx.text
    user_id = ctx.user_id
    reply_token = ctx.reply_token

    # 检查是否在群聊中发送
    source_type = ctx.source_type
    if source_type != 'user':
        reply_message = status(
            language_catalog("main.private_chat_title"),
            language_catalog("messages.friend_rcd_group_warning_text"),
            user_id,
            tone="warning",
        )
        return smart_reply(user_id, reply_token, reply_message, addition=False)

    # 只拆分前两个空格，剩余内容作为 command
    parts = command_argument(user_message).split(maxsplit=2)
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

    track_event(
        "image_gen",
        user_id=user_id,
        metadata={
            "command": "friend-rcd",
            "source": getattr(getattr(ctx, "event", None), "provider", "chat"),
        },
    )

    # 直接通过网页爬取获取好友信息
    reply_msg = asyncio.run(generate_friend_record(user_id, friend_code, record_type, command, ver))

    smart_reply(user_id, reply_token, reply_msg, source_type=source_type)


def async_get_song_record_task(ctx):
    """Query using the command context resolved before queueing."""
    text = ctx.text.strip()
    acronym = command_argument(text)
    track_event(
        "image_gen",
        user_id=ctx.user_id,
        metadata={"command": "record", "source": getattr(getattr(ctx, "event", None), "provider", "chat")},
    )
    reply_msg = asyncio.run(get_song_record(ctx.user_id, ctx.id_use, acronym, ctx.mai_ver_use))
    smart_reply(ctx.user_id, ctx.reply_token, reply_msg, source_type=ctx.source_type)
