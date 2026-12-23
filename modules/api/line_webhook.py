"""LINE webhook registration, signature validation and event tracking."""

import json
import logging
import traceback

from flask import current_app, request
from linebot.v3 import WebhookHandler
from linebot.v3.exceptions import InvalidSignatureError
from linebot.v3.webhooks import (
    FollowEvent,
    JoinEvent,
    LocationMessageContent,
    MemberJoinedEvent,
    MessageEvent,
    PostbackEvent,
    TextMessageContent,
    UnfollowEvent,
)

from modules.config_loader import LINE_CHANNEL_SECRET
from modules.event_tracker import track_event
from modules.line_client import configuration
from modules.line_messenger import notify_admins_error, smart_reply
from modules.messages.events import (
    handle_default,
    handle_follow,
    handle_join,
    handle_location_message,
    handle_member_joined,
    handle_text_message,
    handle_unfollow,
)
from modules.messages.postback import handle_postback
from modules.messages.text import system_error

logger = logging.getLogger(__name__)


def create_webhook_handler() -> WebhookHandler:
    handler = WebhookHandler(LINE_CHANNEL_SECRET)
    handler.add(MessageEvent, message=TextMessageContent)(handle_text_message)
    handler.add(MessageEvent, message=LocationMessageContent)(handle_location_message)
    handler.add(PostbackEvent)(handle_postback)
    handler.add(FollowEvent)(handle_follow)
    handler.add(UnfollowEvent)(handle_unfollow)
    handler.add(JoinEvent)(handle_join)
    handler.add(MemberJoinedEvent)(handle_member_joined)
    handler.default()(handle_default)
    return handler


def linebot_reply():
    signature = request.headers.get('X-Line-Signature', '')
    body = request.get_data(as_text=True)

    try:
        json_data = json.loads(body)
        destination = json_data.get("destination")
        request.destination = destination
        current_app.extensions["line_handler"].handle(body, signature)
        # 签名校验通过后再追踪（避免把无效请求计入指标）
        for event_data in json_data.get("events", []):
            source = event_data.get("source", {})
            track_event(
                "line_webhook", user_id=source.get("userId"), metadata={"type": event_data.get("type")}
            )

    except Exception as e:
        is_bad_request = isinstance(e, (json.JSONDecodeError, InvalidSignatureError))
        logger.error(
            f"[Webhook] ✗ {'Bad request' if is_bad_request else 'Handling error'}: error={e}",
            exc_info=not is_bad_request,
        )

        # 尝试回复用户错误消息（非坏请求时，json_data 已解析成功）
        if not is_bad_request:
            try:
                events = json_data.get('events', [])
                if events:
                    ev = events[0]
                    reply_token = ev.get('replyToken')
                    uid = ev.get('source', {}).get('userId')
                    if reply_token and uid:
                        smart_reply(uid, reply_token, system_error(uid), configuration, addition=False)
            except Exception as reply_error:
                logger.warning("[Webhook] Error reply failed: %s", reply_error)

        events = json_data.get("events", []) if not is_bad_request else []
        first_event = events[0] if events and isinstance(events[0], dict) else {}
        event_source = first_event.get("source", {})
        notification_user_id = event_source.get("userId") if isinstance(event_source, dict) else None
        notify_admins_error(
            error_title="Webhook Error",
            error_details=f"{type(e).__name__}: {str(e)}\n\n{traceback.format_exc()}",
            context={"Error": type(e).__name__, "Detail": str(e)[:200]},
            user_id=notification_user_id,
        )

    return 'OK', 200
