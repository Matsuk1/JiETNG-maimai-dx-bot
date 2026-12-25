"""chat loading indicators, queue overload and exception replies."""

import logging
import queue

from modules.clients import fallback_nickname, resolve_nickname, show_loading
from modules.i18n import language_catalog
from modules.maimai.transport import MaimaiServiceTimeout
from modules.messages.replies import smart_reply
from modules.messages.results import status
from modules.messages.text import access_error, system_error
from modules.runtime import workers
from modules.runtime.errors import notify_admins_error
from modules.task_runtime import enqueue_tracked

logger = logging.getLogger(__name__)


def _handle_task_error(func, error, context, traceback_text):
    is_maimai_service_timeout = isinstance(error, MaimaiServiceTimeout)
    if not is_maimai_service_timeout:
        notify_admins_error(
            error_title=f"Task Execution Failed: {func.__name__}",
            error_details=f"{type(error).__name__}: {error}\n\n{traceback_text}",
            context={"Task": func.__name__, "Error Type": type(error).__name__},
            user_id=context.user_id,
        )
    if context.user_id and context.reply_token:
        try:
            reply = (
                status(
                    language_catalog("main.query_failed_title"),
                    language_catalog("main.maimai_service_busy_body"),
                    context.user_id,
                    tone="danger",
                )
                if is_maimai_service_timeout
                else system_error(context.user_id)
            )
            smart_reply(
                context.user_id,
                context.reply_token,
                reply,
                addition=False,
                source_type=context.source_type,
            )
        except Exception as exc:
            logger.warning("[Task] Error reply failed: user_id=%s error=%s", context.user_id, exc)


def enqueue_command_task(lane: workers.TaskLane, event, name: str, func, args: tuple) -> None:
    """Keep queue tracking, loading feedback and overload replies consistent across chat commands."""
    user_id = event.user_id
    event.reply_token.queued = True
    try:
        enqueue_tracked(
            lane.queue,
            func,
            args,
            lane=lane.name,
            name=name,
            user_id=user_id,
            nickname=(fallback_nickname(user_id) if user_id.startswith("guest:")
                      else resolve_nickname(user_id, use_cache=True)),
            tracking=workers.task_tracking,
            lock=workers.task_tracking_lock,
            on_error=_handle_task_error,
            before_put=(lambda: show_loading(user_id)) if event.source_type == "user" else None,
        )
    except queue.Full:
        smart_reply(
            user_id,
            event.reply_token,
            access_error(user_id),
            source_type=event.source_type,
        )
