"""LINE ingress, delivery and account authentication. Only this process holds LINE secrets."""

import base64
import hmac
import logging
import math
import os
import re
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

import requests
from flask import Blueprint, Response, abort, jsonify, redirect, render_template, request

from . import commands, line_ui
from .cards.render import messages
from .commands import core
from .liff_auth import VerificationUnavailable, verify_liff_id_token
from .liff_urls import account_url
from .menus import menu_id
from .recent_images import RecentImages, is_ocr

line = Blueprint("line", __name__, template_folder="templates")
log = logging.getLogger(__name__)
API = "https://api.line.me/v2/bot/"
USER = re.compile(r"U[0-9a-f]{32}")
LIMIT = 20 * 1024**2


@line.before_request
def provider():
    if os.getenv("PROVIDER") != "line":
        abort(404)
    if len(os.getenv("CHANNEL_KEY", "")) < 32:
        abort(503)


@line.after_request
def protect(response):
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "same-origin" if request.endpoint == "line.entry" else "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self' 'unsafe-inline' https://static.line-scdn.net; "
        "connect-src 'self' https://*.line.me https://*.line-scdn.net; "
        "style-src 'self' 'unsafe-inline'; img-src 'self' data:; base-uri 'self'; object-src 'none'"
    )
    return response


def auth():
    return {"Authorization": "Bearer " + os.environ["LINE_ACCESS_TOKEN"]}


def send(path, **body):
    timeout = (1, 1) if path == "chat/loading/start" else (3, 12)
    response = requests.post(API + path, headers=auth(), json=body, timeout=timeout)
    response.raise_for_status()


# One Gunicorn worker per bot. A bounded set of serial lanes keeps event order
# per conversation and leaves HTTP threads available for worker deliveries.
_lanes = [ThreadPoolExecutor(max_workers=1, thread_name_prefix=f"line-{n}") for n in range(8)]
_slots = threading.BoundedSemaphore(256)
_lock = threading.Lock()
_seen = OrderedDict()
_screenshots = RecentImages()


def remember(cache, key, value, ttl):
    now = time.monotonic()
    with _lock:
        while cache and (next(iter(cache.values()))[0] <= now or len(cache) >= 10000):
            cache.popitem(last=False)
        if key in cache:
            return False
        cache[key] = (now + ttl, value)
        return True


@line.post("/internal/line/<operation>")
def outbound(operation):
    expected = "Bearer " + os.environ["CHANNEL_KEY"]
    if not hmac.compare_digest(request.headers.get("Authorization", "").encode(), expected.encode()):
        abort(401)
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        abort(400)
    if operation == "content":
        mid = data.get("message_id")
        if not isinstance(mid, str) or not re.fullmatch(r"[0-9]{1,64}", mid):
            abort(400)
        with requests.get(
            f"https://api-data.line.me/v2/bot/message/{mid}/content",
            headers=auth(),
            stream=True,
            timeout=(5, 30),
            allow_redirects=False,
        ) as response:
            # Only a complete response is an image. Do not forward upstream
            # URLs, message IDs or error bodies to the core.
            if response.status_code in (400, 404, 410):
                return jsonify(error="content_unavailable"), 410
            if response.status_code == 413:
                abort(413)
            if response.status_code != 200:
                log.warning("LINE content download failed (HTTP %s)", response.status_code)
                return jsonify(error="content_download_failed"), 502
            buf = bytearray()
            for chunk in response.iter_content(65536):
                if len(buf) + len(chunk) > LIMIT:
                    abort(413)
                buf.extend(chunk)
        if not buf:
            return jsonify(error="content_download_failed"), 502
        return Response(bytes(buf), mimetype="application/octet-stream")
    if operation == "push":
        msgs = data.get("messages")
        if (
            not isinstance(msgs, list)
            or not 1 <= len(msgs) <= 5
            or not all(isinstance(m, dict) for m in msgs)
        ):
            abort(400)
    if operation not in {"push", "loading", "profile", "account", "disconnect"}:
        abort(404)
    uid = data.get("subject")
    if not isinstance(uid, str) or not USER.fullmatch(uid):
        abort(400)
    if operation == "push":
        send("message/push", to=uid, messages=messages(data))
    elif operation == "loading":
        send("chat/loading/start", chatId=uid, loadingSeconds=20)
    elif operation == "profile":
        response = requests.get(API + "profile/" + uid, headers=auth(), timeout=(3, 8))
        response.raise_for_status()
        info = response.json()
        return jsonify({k: info.get(k) for k in ("displayName", "language", "pictureUrl")})
    elif operation == "account":
        if not isinstance(data.get("bound"), bool):
            abort(400)
        menu = menu_id(data["bound"], data.get("language"))
        if menu:
            requests.post(
                API + "user/" + uid + "/richmenu/" + menu, headers=auth(), timeout=8
            ).raise_for_status()
    elif operation == "disconnect":
        resp = requests.delete(API + "user/" + uid + "/richmenu", headers=auth(), timeout=8)
        if resp.status_code != 404:
            resp.raise_for_status()
    else:
        abort(404)
    return "", 204


def parse_text(message):
    """LINE offsets count UTF-16 code units, including both halves of emoji."""
    raw = message.get("text", "")
    if not isinstance(raw, str) or len(raw) > 5000:
        return None
    encoded = raw.encode("utf-16-le")
    target = None
    spans = []
    for item in (message.get("mention") or {}).get("mentionees", []):
        if item.get("type") != "user":
            return None
        if not item.get("isSelf"):
            if target or not USER.fullmatch(item.get("userId") or ""):
                return None
            target = item["userId"]
        i, n = item.get("index"), item.get("length")
        if type(i) is not int or type(n) is not int or i < 0 or n < 1 or 2 * (i + n) > len(encoded):
            return None
        spans.append((2 * i, 2 * (i + n)))
    end = len(encoded)
    for i, j in sorted(spans, reverse=True):
        if j > end:
            return None
        encoded = encoded[:i] + encoded[j:]
        end = i
    try:
        text = encoded.decode("utf-16-le").strip()
    except UnicodeDecodeError:
        return None
    return dict(text=text, target=target, quote=message.get("quotedMessageId"))


_display_cache = OrderedDict()


def public_profile(path):
    with _lock:
        cached = _display_cache.get(path)
        if cached and cached[0] > time.monotonic():
            return cached[1]
    try:
        response = requests.get(API + path, headers=auth(), timeout=(1, 2), allow_redirects=False)
        result = response.json() if response.status_code == 200 else {}
    except (requests.RequestException, ValueError):
        result = {}
    with _lock:
        _display_cache[path] = (time.monotonic() + (1800 if result else 90), result)
        if len(_display_cache) > 2048:
            _display_cache.popitem(last=False)
    return result


def display_context(src, subject):
    scope = src["type"]
    chat = src.get("groupId") or src.get("roomId")
    group = {}
    if scope != "user" and re.fullmatch(r"[CR][0-9A-Fa-f]{32}", chat or ""):
        path = scope + "/" + chat
        if scope == "group":
            group = public_profile(path + "/summary")
        sender = public_profile(path + "/member/" + subject)
    else:
        sender = public_profile("profile/" + subject)
    return dict(
        sender=sender.get("displayName"),
        avatar=sender.get("pictureUrl"),
        title=group.get("groupName"),
        picture=group.get("pictureUrl"),
    )


def process(event):
    if event.get("mode") == "standby":
        return
    src = event.get("source") or {}
    scope = src.get("type")
    subject = src.get("userId")
    token = event.get("replyToken")
    kind = event.get("type")
    msg = event.get("message") or {}
    if scope not in ("user", "group", "room"):
        return
    if kind == "postback":
        value = (event.get("postback") or {}).get("data", "")
        if value == "draft:fr" or value.startswith("richmenu="):
            return
    if msg.get("markAsReadToken"):
        try:
            send("chat/markAsRead", markAsReadToken=msg["markAsReadToken"])
        except requests.RequestException:
            log.warning("Unable to mark message as read")
    if kind in ("join", "memberJoined") and scope != "user" and token:
        send("message/reply", replyToken=token, messages=line_ui.group_welcome())
        return
    if not USER.fullmatch(subject or ""):
        return

    def loading():
        if scope == "user" and token:
            try:
                send("chat/loading/start", chatId=subject, loadingSeconds=20)
            except requests.RequestException:
                log.debug("LINE loading indicator unavailable")

    payload = dict(subject=subject, scope=scope)
    if scope != "user":
        payload["conversation"] = src.get("groupId") or src.get("roomId")
    chat = (scope, subject if scope == "user" else payload["conversation"])
    timestamp = event.get("timestamp")
    sent_at = timestamp / 1000 if isinstance(timestamp, int) else None
    if kind == "unsend":
        _screenshots.forget(chat, (event.get("unsend") or {}).get("messageId"))
    pending = None
    if kind == "message" and msg.get("type") == "image" and chat[1]:
        mid = msg.get("id")
        if isinstance(mid, str) and re.fullmatch(r"[0-9]{1,64}", mid):
            pending = _screenshots.remember(chat, subject, mid, mid, sent_at=sent_at)
    extra = {}
    if os.getenv("JIETNG_DASHBOARD") == "1":
        if kind == "unsend":
            core("channels/line/event", **payload, unsend=(event.get("unsend") or {}).get("messageId"))
            return
        if kind in ("message", "postback"):
            extra = dict(
                display=display_context(src, subject),
                message_id=msg.get("id"),
                mentioned=any(m.get("isSelf") for m in (msg.get("mention") or {}).get("mentionees", [])),
            )
            payload.update(extra)
            if kind == "message" and (
                msg.get("type", "text") not in ("text", "location")
                or (msg.get("type", "text") == "text" and not (parse_text(msg) or {}).get("text"))
            ):
                core(
                    "channels/line/event",
                    **payload,
                    media=msg.get("type"),
                    text=msg.get("text") or "[" + msg.get("type", "message") + "]",
                )
                if not pending:
                    return
    player = None
    if kind == "follow" and scope == "user":
        player = "refreshmenu"
        operation = "command"
    elif kind == "unfollow" and scope == "user":
        operation = "disconnect"
    elif pending:
        command, mentioned = pending
        payload.update(text=command, quote=mid)
        if extra:
            payload["mentioned"] = mentioned
        operation = "command"
    elif kind == "message" and msg.get("type", "text") == "text":
        fields = parse_text(msg)
        if not fields or not fields["text"]:
            return
        if is_ocr(fields["text"]):
            fields["text"] = re.sub(r"-flex$", "-details", fields["text"].lstrip("/"), flags=re.I)
            if not fields["quote"] and not fields["target"]:
                fields["quote"] = _screenshots.latest(chat, subject, sent_at=sent_at)
            if fields["quote"]:
                _screenshots.cancel(chat, subject)
        if (
            not fields["target"]
            and not fields["quote"]
            and fields["text"].lower().lstrip("/").strip() in ("refreshmenu", "home", "menu")
        ):
            if scope == "user":
                loading()
                core(
                    "channels/line",
                    subject=subject,
                    text=fields["text"] if extra else "refreshmenu",
                    private=True,
                    refresh_menu=True,
                    **extra,
                ).raise_for_status()
            return
        payload.update(fields)
        operation = "command"
        if not fields["target"] and not fields["quote"] and fields["text"].lower().lstrip("/") != "b50":
            player = line_ui.command(dict(event, message=dict(msg, text=fields["text"])))
    elif kind == "message" and msg.get("type") == "location":
        lat, lng = msg.get("latitude"), msg.get("longitude")
        if (
            not all(type(x) in (int, float) and math.isfinite(x) for x in (lat, lng))
            or abs(lat) > 90
            or abs(lng) > 180
        ):
            return
        operation = "nearby"
        payload.update(latitude=lat, longitude=lng)
    elif kind == "postback":
        if value.startswith("player:"):
            if scope != "user":
                return
            player = line_ui.command(event)
            if not player:
                return
        action = commands.parse_action(value)
        if action:
            operation = "action"
            payload.update(action=action)
        else:
            operation = "command"
            payload.update(text=value)
    else:
        return
    if token and (
        payload.get("action") == {"name": "help", "topic": "refreshmenu"}
        or re.fullmatch(r"/?refreshmenu\s*-help", payload.get("text", ""), re.I)
    ):
        from .cards.help import command_help_message

        loading()
        response = core(
            "channels/line",
            subject=subject,
            text="refreshmenu -help" if extra else "refreshmenu",
            private=scope == "user",
            **(dict(extra, conversation=payload.get("conversation")) if extra else {}),
        )
        response.raise_for_status()
        if response.json().get("suppressed"):
            return
        if extra and not response.json().get("command"):
            send(
                "message/reply", replyToken=token, messages=[dict(type="text", text=response.json()["text"])]
            )
            return
        card = command_help_message("refreshmenu", response.json().get("language", "en"))
        send("message/reply", replyToken=token, messages=[card])
        return
    # Gateway actions are known now. For free text, wait for the core to
    # accept a job or return a reply, including custom aliases and plugins.
    text = payload.get("text", "")
    recognized = (player or pending or operation in ("action", "nearby")
                  or text.lower().lstrip("/") in commands.HELP_NAMES or is_ocr(text))
    if recognized:
        loading()
    if player == "sync":
        # Use the shared asynchronous sync queue so rendering a rating change cannot block ingress.
        player = None
        operation = "command"
        payload = dict(subject=subject, scope=scope, text="update", **extra)
        if scope != "user":
            payload["conversation"] = src.get("groupId") or src.get("roomId")
    if not token and operation != "disconnect":
        return
    song_query = player and player.lower().split(maxsplit=1)[0] == "song"
    if player and (scope == "user" or player == "settings" or song_query) and len(player) <= 512:
        response = core(
            "channels/line",
            subject=subject,
            text=player,
            private=scope == "user",
            **({"conversation": payload["conversation"]} if scope != "user" else {}),
            refresh_menu=kind == "follow",
            **(dict(extra, trigger=fields["text"]) if extra and kind == "message" else extra),
        )
        response.raise_for_status()
        result = response.json()
        if result.get("suppressed"):
            return
        if result.get("command", player) in ("settings", "bind") and result.get("url"):
            result["url"] = account_url(result.get("command", player), result["url"])
        matches = result.get("songs") or []
        if player.lower().startswith("song ") and len(matches) == 1:
            action = commands.parse_action("search-song " + matches[0]["id"])
            if action:
                detail = commands.execute(
                    core, "line", operation="action", subject=subject, scope=scope, action=action,
                    **(dict(conversation=payload["conversation"], mentioned=payload.get("mentioned", False))
                       if scope != "user" else {}),
                )
                if detail.get("messages"):
                    send("message/reply", replyToken=token, messages=messages(detail))
                    return
        if kind == "follow":
            index = line_ui.CODES.index(result["language"])
            welcome = dict(type="text", text=line_ui.COPY["welcome"][index])
            if not result.get("linked") and os.getenv("LIFF_ID"):
                action = dict(type="uri", label=line_ui.COPY["bind"][index], uri=account_url("bind", ""))
                welcome["quickReply"] = dict(items=[dict(type="action", action=action)])
            send("message/reply", replyToken=token, messages=[welcome])
        else:
            send("message/reply", replyToken=token, messages=line_ui.view(result))
        if not result.get("linked") and kind == "follow":
            language = result.get("language")
            if language and (menu := menu_id(False, language)):
                requests.post(
                    API + "user/" + subject + "/richmenu/" + menu, headers=auth(), timeout=8
                ).raise_for_status()
        return
    if operation == "disconnect":
        core("channels/line/disconnect", subject=subject).raise_for_status()
        return
    feedback = dict(on_accepted=loading) if not recognized and scope == "user" else {}
    response = commands.execute(core, "line", operation=operation, **feedback, **payload)
    if response.get("messages"):
        if chat[1] and any(item.get("ocr_waiting") for item in response["messages"]):
            _screenshots.wait_for_image(chat, subject, msg.get("id"), (
                payload["text"], payload.get("mentioned", False)
            ), sent_at=sent_at)
        send("message/reply", replyToken=token, messages=messages(response))


def run(event):
    try:
        process(event)
    except requests.HTTPError as exc:
        response = exc.response
        origin = "LINE" if str(getattr(response, "url", "")).startswith(API) else "upstream"
        log.error("LINE event failed (%s, %s, HTTP %s)", event.get("type"), origin,
                  getattr(response, "status_code", None))
    except Exception as exc:
        log.error("LINE event failed (%s, %s)", event.get("type"), type(exc).__name__)
    finally:
        _slots.release()


def enqueue(event):
    if not _slots.acquire(blocking=False):
        return False
    key = event.get("webhookEventId")
    if isinstance(key, str) and key and not remember(_seen, key, True, 3600):
        _slots.release()
        return True
    src = event.get("source") or {}
    chat = src.get("groupId") or src.get("roomId") or src.get("userId")
    handler = run
    if event.get("type") in ("message", "postback"):
        stamp = event.get("timestamp")
        handler = commands.queued_handler(run, _slots, stamp / 1000 if isinstance(stamp, int) else None)
    try:
        _lanes[hash(str(chat)) % len(_lanes)].submit(handler, event)
    except RuntimeError:
        _slots.release()
        if isinstance(key, str) and key:
            with _lock:
                _seen.pop(key, None)
        return False
    return True


@line.post("/linebot/webhook")
def webhook():
    secret = os.getenv("LINE_SECRET")
    if not secret or not os.getenv("LINE_ACCESS_TOKEN"):
        abort(503)
    raw = request.get_data()
    expected = base64.b64encode(hmac.digest(secret.encode(), raw, "sha256"))
    if not hmac.compare_digest(expected, request.headers.get("X-Line-Signature", "").encode()):
        abort(401)
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or not isinstance(payload.get("events"), list):
        abort(400)
    for event in payload["events"]:
        if not isinstance(event, dict) or not isinstance(event.get("source"), dict):
            continue
        if not enqueue(event):
            abort(503)
    return "OK"


@line.get("/linebot/adding")
@line.get("/linebot/add")
def add_friend():
    url = os.getenv("LINE_ADDING_URL")
    if not url:
        abort(404)
    return redirect(url)


@line.get("/linebot/liff", strict_slashes=False)
def entry():
    if not os.getenv("LIFF_ID"):
        abort(404)
    return render_template("liff_bootstrap.html", liff_id=os.environ["LIFF_ID"])


@line.post("/linebot/liff/session")
def session():
    data = request.get_json(silent=True)
    if not os.getenv("LIFF_ID") or not os.getenv("LIFF_CHANNEL_ID"):
        return jsonify(error="LIFF is not configured", code="SERVER_CONFIG"), 503
    if not isinstance(data, dict) or data.get("action") not in (
        "login",
        "bind",
        "rebind",
        "settings",
        "unbind",
    ):
        return jsonify(error="Invalid action", code="INVALID_ACTION"), 400
    try:
        subject = verify_liff_id_token(str(data.get("id_token", "")), os.environ["LIFF_CHANNEL_ID"])
    except VerificationUnavailable:
        return jsonify(error="LINE verification unavailable", code="VERIFY_UNAVAILABLE"), 503
    except ValueError:
        return jsonify(error="LIFF authentication failed", code="TOKEN_VERIFY"), 401
    response = core("channels/line/access", subject=subject, action=data["action"])
    return jsonify(response.json()), response.status_code


@line.post("/linebot/liff/client-log")
def client_log():
    data = request.get_json(silent=True)
    if isinstance(data, dict):
        log.warning(
            "LIFF client failure stage=%r code=%r", str(data.get("stage"))[:40], str(data.get("code"))[:80]
        )
    return "", 204
