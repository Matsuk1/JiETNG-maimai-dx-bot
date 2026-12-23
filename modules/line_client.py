"""Shared LINE client configuration and user-facing API operations."""

import logging
from urllib.parse import quote

import requests
from linebot.v3.messaging import ApiClient, Configuration, MessagingApi
from linebot.v3.messaging.models import MarkMessagesAsReadByTokenRequest, ShowLoadingAnimationRequest

from modules.config_loader import LINE_CHANNEL_ACCESS_TOKEN
from modules.images.inputs import read_asset
from modules.score_recognition.results import InvalidScoreImageError
from modules.user_db import get_user_field
from modules.user_manager import edit_user_value, get_user_nickname

logger = logging.getLogger(__name__)

configuration = Configuration(access_token=LINE_CHANNEL_ACCESS_TOKEN)


def download_line_message_content(message_id: str) -> bytes:
    # The SDK materializes response.data even with _preload_content=False.
    url = f"https://api-data.line.me/v2/bot/message/{quote(message_id, safe='')}/content"
    headers = {"Authorization": f"Bearer {LINE_CHANNEL_ACCESS_TOKEN}"}
    with requests.get(url, headers=headers, stream=True, timeout=(5, 30)) as response:
        try:
            return read_asset(response, max_bytes=20 * 1024**2)
        except ValueError as exc:
            raise InvalidScoreImageError("LINE image exceeds the 20 MiB limit") from exc


def mark_message_as_read(mark_as_read_token: str, user_id: str | None = None):
    if not mark_as_read_token:
        logger.debug(f"[MarkAsRead] ⊘ No token provided: user_id={user_id}")
        return

    try:
        with ApiClient(configuration) as api_client:
            line_bot_api = MessagingApi(api_client)
            mark_request = MarkMessagesAsReadByTokenRequest(mark_as_read_token=mark_as_read_token)
            line_bot_api.mark_messages_as_read_by_token(mark_request)
            logger.debug(f"[MarkAsRead] ✓ Marked messages as read: user_id={user_id}")
    except Exception as e:
        logger.error(f"[MarkAsRead] ✗ Failed to mark as read: user_id={user_id}, error={e}")


def show_loading(user_id):
    """在私聊中显示加载动画（队列任务入队前调用）"""
    try:
        with ApiClient(configuration) as api_client:
            MessagingApi(api_client).show_loading_animation(
                ShowLoadingAnimationRequest(chatId=user_id, loadingSeconds=20)
            )
    except Exception as exc:
        logger.debug("[LoadingAnimation] Request failed: user_id=%s error=%s", user_id, exc)


def fallback_nickname(user_id):
    return f"User {user_id[:8]}..."


def resolve_nickname(user_id, use_cache=True):
    stored_nick = get_user_field(user_id, 'nickname')
    if use_cache and stored_nick:
        return stored_nick

    nickname = None

    # 尝试从LINE API获取昵称
    try:
        with ApiClient(configuration) as api_client:
            line_bot_api = MessagingApi(api_client)
            nickname = get_user_nickname(user_id, line_bot_api, use_cache)

            # 检查是否为错误消息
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
