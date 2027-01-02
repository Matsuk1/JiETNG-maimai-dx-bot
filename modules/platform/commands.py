"""Authenticated, channel-independent command and action interface."""

import json
import logging
import re
import time
from dataclasses import dataclass
from hashlib import sha256

from flask import Blueprint, abort, jsonify, request

from modules import accounts
from modules.accounts import valid_subject
from modules.clients import UploadedImage, client_for, using_client
from modules.event_tracker import track_event
from modules.messages import replies
from modules.messages.actions import handle_action, valid_action
from modules.messages.events import handle_location_message, handle_text_message
from modules.messages.image_errors import image_failure
from modules.messages.text import system_error
from modules.platform import chat_images, control
from modules.platform.actions import issue_action
from modules.platform.channels import authorized, command_deadline, preferred
from modules.runtime.errors import notify_admins_error
from shared.channel_protocol import SCREENSHOT_COMMAND, SCREENSHOT_LIMIT, chat_command

api = Blueprint("commands", __name__, url_prefix="/internal/v3/channels")
logger = logging.getLogger(__name__)


@dataclass(slots=True)
class Interaction:
    user_id: str
    source_type: str
    reply_token: replies.Reply
    conversation: str | None = None
    text: str = ""
    target: str | None = None
    quoted_message_id: str | UploadedImage | None = None
    latitude: float | None = None
    longitude: float | None = None
    provider: str = ""
    has_target: bool = False
    action: dict | None = None
    catalog_region: str | None = None


@api.before_request
def authenticate():
    if not authorized(request.view_args["provider"]):
        abort(401)


@api.errorhandler(400)
@api.errorhandler(401)
@api.errorhandler(403)
@api.errorhandler(410)
@api.errorhandler(413)
@api.errorhandler(415)
@api.errorhandler(503)
def invalid_request(error):
    return jsonify(
        error={
            400: "invalid_request",
            401: "unauthorized",
            403: "forbidden",
            410: "job_unavailable",
            413: "image_too_large",
            415: "invalid_image",
            503: "busy",
        }[error.code]
    ), error.code


@api.after_request
def no_cache(response):
    response.headers["Cache-Control"] = "no-store"
    return response


def body(provider):
    if request.mimetype == "multipart/form-data" and request.endpoint in ("commands.invoke", "commands.event"):
        try:
            data = json.loads(request.form["request"])
        except ValueError:
            abort(400)
        if (
            "image" not in request.files
            or not isinstance(data, dict)
            or data.get("quote") is not None
            or data.get("operation", "command") != "command"
        ):
            abort(400)
    else:
        data = request.get_json(silent=True)
    if not isinstance(data, dict) or not valid_subject(provider, data.get("subject")):
        abort(400)
    return data


@api.post("/<provider>/access")
def access(provider):
    data = body(provider)
    return issue_action(provider, data["subject"], data.get("action"))


@api.post("/<provider>/result")
def result(provider):
    data = body(provider)
    token = data.get("job")
    if not isinstance(token, str) or len(token) > 128:
        abort(400)
    value = replies.collect(token, provider, data["subject"], wait=1)
    if value is None:
        abort(410)
    return jsonify(value), 202 if "job" in value else 200


handlers = {"command": handle_text_message, "action": handle_action, "nearby": handle_location_message}


@api.post("/<provider>/commands")
def invoke(provider):
    deadline = command_deadline()
    if deadline <= time.monotonic():
        return jsonify(suppressed=True, messages=[])
    data = body(provider)
    operation = data.get("operation", "command")
    if not isinstance(operation, str) or operation not in handlers:
        abort(400)
    subject = data["subject"]
    scope = data.get("scope")
    if scope not in ("user", "group", "room"):
        abort(400)
    chat = data.get("conversation")
    if scope != "user" and (not isinstance(chat, str) or not 1 <= len(chat) <= 191):
        abort(400)
    target = data.get("target")
    quote = data.get("quote")
    if operation == "command":
        text = data.get("text")
        if not isinstance(text, str) or not 1 <= len(text) <= 5000:
            abort(400)
        if target is not None and not valid_subject(provider, target):
            abort(400)
        if quote is not None and (
            not isinstance(quote, str)
            or not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", quote)
            or not client_for(provider).valid_attachment(quote)
        ):
            abort(400)
    elif operation == "action":
        text = ""
        action = data.get("action")
        if not valid_action(action) or target is not None or quote is not None:
            abort(400)
    else:
        if target is not None or quote is not None:
            abort(400)
        text = ""
        for key, limit in (("latitude", 90), ("longitude", 180)):
            value = data.get(key)
            if type(value) not in (int, float) or not -limit <= value <= limit:
                abort(400)
    client = client_for(provider)
    account = accounts.by_identity(provider, subject)
    # Keep the channel scope for operator rules, mention checks and audit records.
    # The handlers need the audience of the *reply* to allow private operations.
    audience = "user" if control.ephemeral(provider, data) else scope
    public = provider == "discord" and scope != "user" and data.get("public_only") is True
    decision = None
    if control.active():
        language = preferred(provider, subject, account)
        rules = control.config(provider)[1]
        decision = control.match(rules, data, language, provider=provider)
        # A LINE photo fulfilling a pending OCR was already recorded by /event.
        received_photo = provider == "line" and quote and quote == data.get("message_id")
        event_id = None if received_photo else control.record(provider, data, decision.name)
        if not decision.allowed:
            return jsonify(language=language, messages=[], suppressed=True)
        if decision.reply:
            items = [dict(type="text", text=decision.reply)]
            control.outgoing(provider, data, decision.name, items)
            return jsonify(language=language, messages=items)
        if decision.custom and decision.name in control.PLAYER and not target:
            from modules.platform.channels import execute

            value = execute(provider, subject, decision.text, audience == "user", rules=rules, conversation=chat)
            if decision.name == "help":
                items = [dict(type="help", topic="help_index")]
            else:
                items = [dict(type="text", text=value["text"])]
            control.outgoing(provider, data, decision.name, items)
            if provider == "qq" or (provider == "discord" and "discord_bind" in value):
                return jsonify(language=language, messages=items, player=value)
            return jsonify(language=language, messages=items)
        text = decision.text
    elif scope != "user" and provider in ("qq", "discord"):
        # Account operations must remain private even without dashboard logging.
        language = preferred(provider, subject, account)
        policy = control.match({}, data, language, provider=provider)
        if not policy.allowed:
            return jsonify(language=language, messages=[], suppressed=True)
        if policy.reply:
            return jsonify(language=language, messages=[dict(type="text", text=policy.reply)])
    text = chat_command(text)
    if audience == "user" and not target and text.strip().lower().lstrip("/") in {"bind", "settings"}:
        from modules.platform.channels import execute
        value = execute(provider, subject, text)
        return jsonify(language=value["language"], messages=[dict(type="text", text=value["text"])])
    guest = "guest:" + sha256((provider + ":" + subject).encode()).hexdigest()[:40]
    uid = account.user_id if account else guest
    language = preferred(provider, subject, account)
    reply = replies.Reply(provider, subject, language, client, scope=audience, start_by=deadline)
    if decision:
        reply.chat_event = (data, decision.name)
    interaction = Interaction(uid, audience, reply, chat, text, provider=provider)
    if public:
        # Public catalog renders must not include the requester's saved background.
        from modules.user_db import get_user_field

        interaction.catalog_region = get_user_field(uid, "version") if account else None
        interaction.user_id = guest
    if operation == "command":
        other = accounts.by_identity(provider, target) if target else None
        interaction.has_target = bool(target)
        interaction.target = other.user_id if other else None

        def reject_image(reason, code=200):
            item = image_failure(reason, " ".join(text.lower().split()), provider, language, group=scope != "user")
            if decision:
                control.outgoing(provider, data, decision.name, [item])
            result = dict(language=language, messages=[item])
            if code != 200:
                result["error"] = "image_too_large" if code == 413 else "invalid_image"
            return jsonify(result), code

        if "image_error" in data:
            if (provider not in ("qq", "discord") or quote is not None or request.mimetype == "multipart/form-data"
                    or data["image_error"] not in ("unavailable", "download", "too_large", "invalid")
                    or not re.fullmatch(SCREENSHOT_COMMAND, text.strip(), re.I)):
                abort(400)
            return reject_image(data["image_error"])
        if request.mimetype == "multipart/form-data":
            from modules.score_recognition.image_input import verify_score_image
            from modules.score_recognition.results import InvalidScoreImageError

            if not re.fullmatch(SCREENSHOT_COMMAND, text.strip(), re.I):
                abort(400)
            limit = SCREENSHOT_LIMIT
            content = request.files["image"].read(limit + 1)
            if len(content) > limit:
                return reject_image("too_large", 413)
            try:
                verify_score_image(content)
            except InvalidScoreImageError:
                return reject_image("invalid", 415)
            if decision:
                chat_images.enqueue(event_id, 0, content)
            quote = UploadedImage(content)
        interaction.quoted_message_id = quote
    elif operation == "action":
        interaction.action = action
    elif operation == "nearby":
        interaction.latitude = data["latitude"]
        interaction.longitude = data["longitude"]
    with using_client(client, language):
        try:
            handlers[operation](interaction)
            track_event(
                "channel_command",
                user_id=uid if account else None,
                metadata={"provider": provider, "type": operation},
            )
        except Exception as exc:
            logger.exception("Command failed: %s", operation)
            notify_admins_error(
                error_title="Command failed",
                error_details=type(exc).__name__,
                context={"operation": operation, "provider": provider},
                user_id=uid,
            )
            replies.smart_reply(uid, reply, system_error(uid), addition=False)
        if reply.queued and not reply.ready.is_set():
            job = replies.register(reply)
            if not job:
                abort(503)
            return jsonify(job=job), 202
        response = reply.take()
        for item in response["messages"]:
            if item.get("type") == "help":
                policy = control.help_policy(rules if decision else {}, audience == "user")
                if policy:
                    item["help_policy"] = policy
        return jsonify(response)


@api.post("/<provider>/disconnect")
def disconnect(provider):
    subject = body(provider)["subject"]
    account = accounts.by_identity(provider, subject)
    if account:
        client_for(provider).disconnect(account.user_id)
        track_event("channel_disconnect", user_id=account.user_id, metadata={"provider": provider})
    return "", 204


@api.post("/<provider>/event")
def event(provider):
    from modules.platform import store

    data = body(provider)
    if not control.active():
        return "", 204
    scope = data.get("scope")
    chat = data["subject"] if scope == "user" else data.get("conversation")
    if not isinstance(chat, str) or not chat or scope not in ("user", "group", "room"):
        abort(400)
    if data.get("unsend"):
        if provider == "discord":
            store.change(
                "DELETE FROM channel_messages WHERE provider='discord' AND external_hash=%s",
                (store.digest("discord:" + str(data["unsend"])),),
            )
            return "", 204
        key = control.chat_key(provider, scope, chat)
        store.change(
            "DELETE FROM channel_messages WHERE external_hash=%s AND chat=%s",
            (store.digest(key + str(data["unsend"])), key),
        )
    else:
        event_id = control.record(provider, data)
        if event_id and data.get("text") == "[image]":
            if "image" in request.files:
                content = request.files["image"].read(8 * 1024**2 + 1)
                if len(content) <= 8 * 1024**2:
                    chat_images.enqueue(event_id, 0, content)
            elif data.get("media") == "image":
                client = client_for(provider)
                mid = data.get("message_id")
                if isinstance(mid, str) and client.valid_attachment(mid):
                    chat_images.enqueue(event_id, 0, lambda: client.attachment(mid))
    return "", 204

@api.post("/<provider>/rooms")
def refresh_rooms(provider):
    """Update display metadata exclusively for recent group conversations."""
    from modules.dbpool_manager import database_cursor

    payload = request.get_json(silent=True)
    rooms = payload.get("rooms") if isinstance(payload, dict) else None
    if provider != "discord" or not isinstance(rooms, list) or len(rooms) > 100:
        abort(400)
    if not control.active():
        return "", 204
    batch = []
    for item in rooms:
        if not isinstance(item, dict) or not re.fullmatch(r"[0-9]{1,20}", str(item.get("channel"))):
            abort(400)
        key = control.chat_key(provider, "group", str(item["channel"]))
        title = control.redact(item.get("title"))[:80]
        if title:
            batch.append((title, control.avatar(item.get("picture")), key))
    if batch:
        with database_cursor(write=True) as (_, cursor):
            cursor.executemany(
                """UPDATE channel_messages SET title=%s,picture=%s WHERE chat=%s
                   AND provider='discord' AND scope='group' AND created>UNIX_TIMESTAMP()-604800""",
                batch,
            )
    return "", 204
