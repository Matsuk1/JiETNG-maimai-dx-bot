"""Resolve mention targets, enforce access and dispatch matched commands."""

import re

from modules.commands.command_config import rank_command_words, require_command_access
from modules.commands.command_help import (
    HELP_INDEX_WORDS,
    command_help_message,
    detect_command_help_key,
    detect_missing_param_help_key,
)
from modules.commands.command_router import QUEUE_IMAGE, QUEUE_SYNC, QUEUE_WEB, Command, CommandContext
from modules.commands.registry import get_commands
from modules.commands.tasks import enqueue_command_task
from modules.event_tracker import track_event
from modules.maimai import jp_access
from modules.messages.replies import smart_reply
from modules.messages.text import (
    access_error,
    cannot_do_for_others,
    input_error,
    jp_restricted_message,
    mention_error,
    mention_not_allowed,
    rate_limit_msg,
)
from modules.runtime.workers import count_sync_reply, image_tasks, web_tasks
from modules.task_runtime import check_rate_limit
from modules.user_db import get_user
from modules.user_manager import shares_scores


def build_command_context(event, cleaned_text: str) -> CommandContext:
    """Resolve the sender and the requested account before queueing."""
    user_id = event.user_id
    source_type = event.source_type
    mentioned_user_id = event.target
    has_other = event.has_target

    sender = get_user(user_id)
    if sender:
        mai_ver = sender.get("version", "jp")
        id_use = mentioned_user_id if mentioned_user_id else user_id
        target_user = get_user(id_use) if id_use != user_id else sender
        mai_ver_use = target_user.get("version", "jp") if target_user else mai_ver
    else:
        id_use = user_id
        mai_ver = getattr(event, "catalog_region", None) or "jp"
        mai_ver_use = mai_ver
        target_user = None

    return CommandContext(
        event=event,
        text=cleaned_text,
        user_id=user_id,
        source_type=source_type,
        reply_token=event.reply_token,
        mentioned_user_id=mentioned_user_id,
        has_other_mention=has_other,
        id_use=id_use,
        mai_ver=mai_ver,
        mai_ver_use=mai_ver_use,
        target_user=target_user,
    )


HELP_B_COMMAND_WORDS = rank_command_words()


def _run_sync_handler(cmd, ctx, *, count_completion=True):
    if cmd.queue == QUEUE_SYNC:
        track_event(
            "sync_cmd", user_id=ctx.user_id, metadata={"command": cmd.name, "source": ctx.event.provider}
        )
    reply = cmd.handler(ctx)
    if reply is not None:
        if count_completion:
            count_sync_reply()
        smart_reply(
            ctx.user_id,
            ctx.reply_token,
            reply,
            cmd.addition,
            source_type=ctx.source_type,
        )


def _image_worker_task(cmd, ctx):
    track_event(
        "image_gen", user_id=ctx.user_id, metadata={"command": cmd.name, "source": ctx.event.provider}
    )
    _run_sync_handler(cmd, ctx, count_completion=False)


def _detect_command_help_key(text):
    return detect_command_help_key(
        text,
        b_command_words=HELP_B_COMMAND_WORDS,
    )


def _reply_command_help_if_needed(ctx: CommandContext) -> bool:
    if ctx.text.strip().lower() in HELP_INDEX_WORDS:
        reply = command_help_message("help_index", ctx.user_id)
    elif ctx.text.lower().startswith("help "):
        key = _detect_command_help_key(ctx.text[5:])
        reply = command_help_message(key or "help_index", ctx.user_id)
    elif match := re.match(r"^(?P<body>.*?)\s*-help\s*$", ctx.text, re.IGNORECASE):
        reply = command_help_message(_detect_command_help_key(match.group("body")), ctx.user_id)
        if reply is None:
            reply = input_error(ctx.user_id)
    else:
        key = detect_missing_param_help_key(ctx.text)
        if not key or (key == "song_info" and getattr(ctx.event, "quoted_message_id", None)):
            return False
        reply = command_help_message(key, ctx.user_id)

    count_sync_reply()
    smart_reply(ctx.user_id, ctx.reply_token, reply, addition=False, source_type=ctx.source_type)
    return True


def _mention_error(cmd: Command, ctx: CommandContext):
    if cmd.self_only and ctx.has_other_mention:
        return cannot_do_for_others
    if cmd.mention_queryable:
        if ctx.has_other_mention and ctx.mentioned_user_id is None:
            return mention_error
        if ctx.is_mention and not shares_scores(ctx.target_user):
            return mention_not_allowed
    return None


def _dispatch_match(cmd: Command, ctx: CommandContext) -> None:
    """Check sender access and mention privacy before consuming rate-limit capacity."""
    try:
        require_command_access(ctx.user_id, cmd.name)
    except PermissionError:
        smart_reply(
            ctx.user_id,
            ctx.reply_token,
            access_error(ctx.user_id),
            addition=False,
            source_type=ctx.source_type,
        )
        return

    if error_message := _mention_error(cmd, ctx):
        count_sync_reply()
        smart_reply(
            ctx.user_id,
            ctx.reply_token,
            error_message(ctx.user_id),
            source_type=ctx.source_type,
        )
        return

    if cmd.name == "maimai_update" and jp_access.paused(ctx.mai_ver):
        count_sync_reply()
        smart_reply(
            ctx.user_id, ctx.reply_token, jp_restricted_message(ctx.user_id),
            addition=False, source_type=ctx.source_type,
        )
        return

    if cmd.rate_limit_key is not None and check_rate_limit(ctx.user_id, cmd.rate_limit_key):
        smart_reply(
            ctx.user_id,
            ctx.reply_token,
            rate_limit_msg(ctx.user_id),
            source_type=ctx.source_type,
        )
        return

    if cmd.queue == QUEUE_SYNC:
        _run_sync_handler(cmd, ctx)
    elif cmd.queue == QUEUE_IMAGE:
        enqueue_command_task(
            image_tasks, ctx.event, cmd.name or cmd.handler.__name__, _image_worker_task, (cmd, ctx)
        )
    elif cmd.queue == QUEUE_WEB:
        enqueue_command_task(web_tasks, ctx.event, cmd.name or cmd.handler.__name__, cmd.handler, (ctx,))


def dispatch_command(ctx: CommandContext) -> bool:
    """Help takes priority. A match consumes the message even when access is denied."""
    if _reply_command_help_if_needed(ctx):
        return True
    for cmd in get_commands():
        match = cmd.try_match(ctx.text)
        if match is not None:
            ctx.match = match
            _dispatch_match(cmd, ctx)
            return True
    return False
