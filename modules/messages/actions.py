"""Handle validated client actions and recheck profile visibility at execution time."""

import asyncio
import logging
import re

from modules.clients import show_loading
from modules.commands.command_help import command_help_message
from modules.i18n import (
    DEFAULT_WEB_LANGUAGE,
    format_catalog,
    get_user_language,
    select_text,
)
from modules.image_orchestrator import get_song_record_by_id, search_song_by_id
from modules.messages.replies import smart_reply
from modules.messages.results import text_message
from modules.messages.text import input_error
from modules.notice_manager import calculate_notice_stats, get_notice_by_id
from modules.query_handlers import calc_by_id
from modules.user_db import get_user_field
from modules.user_manager import record_notice_vote
from shared.channel_protocol import SONG_ID_PATTERN

logger = logging.getLogger(__name__)


def valid_action(action):
    if not isinstance(action, dict) or not all(
        isinstance(v, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", v) for v in action.values()
    ):
        return False
    name = action.get("name")
    if name == "help":
        return set(action) == {"name", "topic"}
    if name == "vote":
        return set(action) == {"name", "notice_id", "vote"} and action["vote"] in ("support", "oppose")
    if name not in ("song", "record", "calculate") or not re.fullmatch(
        SONG_ID_PATTERN, action.get("song_id", "")
    ):
        return False
    if name == "record" and "target_profile" in action:
        from uuid import UUID

        try:
            if str(UUID(action["target_profile"])) != action["target_profile"]:
                return False
        except ValueError:
            return False
        return set(action) == {"name", "song_id", "target_profile"}
    return set(action) == {"name", "song_id"}


def handle_action(event):
    action = event.action
    name = action["name"]
    user_id = event.user_id

    def reply(message, addition=False):
        smart_reply(user_id, event.reply_token, message, addition=addition, source_type=event.source_type)

    if name == "help":
        return reply(command_help_message(action["topic"], user_id) or input_error(user_id))
    if name == "vote":
        return _handle_notice_vote(event, action["notice_id"], action["vote"])

    target = user_id
    if "target_profile" in action:
        from modules.platform.store import one

        row = one("SELECT user_id FROM game_profiles WHERE profile_id=%s", (action["target_profile"],))
        if not row:
            return reply(input_error(user_id))
        target = row[0]
        if target != user_id and get_user_field(target, "allow_mention_score_query", True) is False:
            from modules.messages.text import mention_not_allowed

            return reply(mention_not_allowed(user_id))

    ver = get_user_field(target, "version") or "jp"
    song_id = action["song_id"]
    if name == "calculate":
        return reply(calc_by_id(user_id, song_id, ver))
    if event.source_type == "user":
        show_loading(user_id)
    if name == "record":
        return reply(asyncio.run(get_song_record_by_id(user_id, target, song_id, ver)), True)
    return reply(asyncio.run(search_song_by_id(user_id, song_id, ver)))


def _handle_notice_vote(event, notice_id, vote_type):
    from modules.platform.locale import translate

    def unavailable(reason, *, bind=False):
        message = text_message(translate(reason, event.reply_token.language))
        if bind:
            message["prompt"] = "bind"
        smart_reply(event.user_id, event.reply_token, message,
                    addition=False, source_type=event.source_type)
        return True

    if event.user_id.startswith("guest:"):
        return unavailable("关联 JiETNG 账号后即可投票。", bind=True)
    notice = get_notice_by_id(notice_id)
    if not notice or notice.get("status") != "published" or not notice.get("voting_enabled"):
        return unavailable("该投票已关闭")

    user_id = event.user_id
    if not record_notice_vote(user_id, notice_id, vote_type):
        return unavailable("投票失败，请重试")

    stats = calculate_notice_stats(notice_id)
    total = stats["support_count"] + stats["oppose_count"]
    text = format_catalog(
        "main.vote_success",
        support_count=stats["support_count"],
        support_percent=stats["support_count"] / total * 100 if total else 0,
        oppose_count=stats["oppose_count"],
        oppose_percent=stats["oppose_count"] / total * 100 if total else 0,
    )
    reply = text_message(
        text=select_text(text, language=get_user_language(user_id), default_language=DEFAULT_WEB_LANGUAGE)
    )
    smart_reply(user_id, event.reply_token, reply, addition=False)
    logger.info("[Notice] Vote processed: user_id=%s, notice_id=%s, vote=%s", user_id, notice_id, vote_type)
    return True
