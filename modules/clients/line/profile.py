"""Account-aware delivery, profile cache and size-limited attachment reads."""

import logging

from modules.clients import fallback_nickname
from modules.clients.line.delivery import deliver, request_delivery
from modules.clients.line.identity import recipient
from modules.images.inputs import read_asset
from modules.score_recognition.results import InvalidScoreImageError
from modules.user_db import get_user_field
from modules.user_manager import edit_user_value, get_user_nickname

logger = logging.getLogger(__name__)


def download_line_message_content(message_id: str) -> bytes:
    with request_delivery("content", stream=True, message_id=message_id) as response:
        try:
            if response.status_code == 413:
                raise ValueError("Oversized content")
            return read_asset(response, max_bytes=20 * 1024**2)
        except ValueError as exc:
            raise InvalidScoreImageError("LINE image exceeds the 20 MiB limit") from exc


def show_loading(user_id):
    try:
        subject = recipient(user_id)
        if subject:
            deliver("loading", subject=subject)
    except Exception as exc:
        logger.debug("Unable to show loading indicator: %s", exc)


def resolve_nickname(user_id, use_cache=True):
    stored_nick = get_user_field(user_id, 'nickname')
    if use_cache and stored_nick:
        return stored_nick

    nickname = None

    try:
        line_id = recipient(user_id)
        if not line_id:
            return stored_nick or fallback_nickname(user_id)

        nickname = get_user_nickname(
            user_id, lambda: deliver("profile", subject=line_id)["displayName"], use_cache
        )
        if nickname and ("Unknown" in nickname or "API Error" in nickname or "Blocked" in nickname):
            nickname = None
        elif nickname:
            edit_user_value(user_id, 'nickname', nickname)
    except Exception as e:
        logger.debug(f"[User] Failed to get LINE nickname: user_id={user_id}, error={e}")
        nickname = None

    # 如果LINE API失败,尝试从用户数据获取
    if not nickname and stored_nick:
        nickname = stored_nick

    return nickname if nickname else fallback_nickname(user_id)
