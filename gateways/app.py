"""Stateless messaging adapters. No application modules, SQL credentials or account data."""

import os
import re

import requests
from flask import Flask, abort, jsonify, request
from itsdangerous import BadSignature, URLSafeTimedSerializer

from shared.channel_protocol import ACCOUNT_ALIASES, PLAYER_COMMANDS

from . import commands, plain, qq, qq_ui
from .commands import core

app = Flask(__name__)
if os.getenv("PROVIDER", "line") == "line":
    from .line import line

    app.register_blueprint(line)
app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024


def require(name):
    if os.getenv("PROVIDER") != name:
        abort(404)


def call(provider, subject, text, private, conversation=None, display=None, *, message_id=None, image=None,
         target=None, mentioned=True, media=None, image_error=None):
    if len(os.environ["CHANNEL_KEY"]) < 32:
        abort(503)
    context = {}
    if provider == "qq" or os.getenv("JIETNG_DASHBOARD") == "1":
        context = dict(display=display or {}, mentioned=provider == "qq" and not private and mentioned)
    if message_id:
        context["message_id"] = message_id
    raw = text
    text = text.strip().lstrip("/").strip()
    if provider == "qq":
        if media:
            core("channels/qq/event", subject=subject, scope="user" if private else "group",
                 conversation=conversation, media=media, text=text, **context).raise_for_status()
            return {"text": "", "images": []}
        text = {"帮助": "help", "菜单": "help", "menu": "help",
                "home": "help", "refreshmenu": "help", "maimai update": "sync"}.get(text.lower(), text)
        text = qq.normalize_screenshot(text)
    if text.lower().split(" ", 1)[0] == "nearby":
        # Discard obsolete coordinate input before it can reach conversation logs.
        return {"text": plain.HELP, "images": []}
    text = ACCOUNT_ALIASES.get(text.lower(), text)
    if text.lower() == "sync":
        text = "update"
    cmd = text.split(" ", 1)[0].lower()
    if (
        cmd in PLAYER_COMMANDS
        and image is None and not target
        and not (provider == "qq" and cmd == "b50" and not re.fullmatch(r"b50 [0-9]{1,2}", text, re.I))
        and len(text) <= 512
        and not text.lower().endswith("-help")
        and not (cmd == "help" and " " in text)
    ):
        response = core(
            "channels/" + provider,
            subject=subject,
            text=text,
            private=private,
            **(dict(context, conversation=conversation, trigger=raw) if context else {}),
        )
        response.raise_for_status()
        if provider == "qq":
            return qq_ui.player(response.json(), private, subject)
        return {"text": response.json()["text"], "images": []}
    action = commands.parse_action(text)
    fields = {"action": action} if action else {"text": raw if context and text != "update" else text}
    if provider == "qq" and not action:
        fields = {"text": text, "trigger": raw}
    operation = "action" if action else "command"
    if provider == "qq":
        if image is not None:
            fields["image"] = image
        elif image_error:
            fields["image_error"] = image_error
        if target and not action:
            fields["target"] = target
    data = commands.execute(
        core,
        provider,
        subject=subject,
        scope="user" if private else "group",
        conversation=conversation,
        operation=operation,
        **context,
        **fields,
    )
    if data.get("suppressed"):
        return {"text": "", "images": []}
    if not data.get("messages") and provider == "qq" and not private:
        return {"text": "", "images": []}
    if not data.get("messages"):
        return {"text": plain.HELP, "images": []}
    if provider != "qq":
        return plain.view(data)
    reply = qq_ui.results(data, private, subject)
    if not target and any(m.get("prompt") == "bind" for m in data["messages"]):
        # Resolve the actual account action through the same policy as typed bind.
        action = call("qq", subject, "bind", private, conversation, display, mentioned=mentioned)
        if action.get("buttons"):
            reply["buttons"] = action["buttons"]
            reply["heading"] = reply["text"]
            reply["text"] += "\n" + action["text"]
    return reply


@app.errorhandler(requests.RequestException)
def upstream(exc):
    return jsonify(error="service_unavailable"), 502


@app.post("/qq/webhook")
def qq_webhook():
    require("qq")
    return qq.webhook(call)


def signer():
    return URLSafeTimedSerializer(os.environ["WX_SECRET"], salt="jietng-wx-mini-session")


@app.post("/wechat/session")
def wx_session():
    require("wechat")
    code = request.get_json().get("code")
    if not isinstance(code, str) or not 1 <= len(code) <= 256:
        abort(400)
    r = requests.get(
        "https://api.weixin.qq.com/sns/jscode2session",
        params={
            "appid": os.environ["WX_APP_ID"],
            "secret": os.environ["WX_SECRET"],
            "js_code": code,
            "grant_type": "authorization_code",
        },
        timeout=10,
    )
    r.raise_for_status()
    identity = r.json().get("openid")
    if not identity:
        abort(401)
    return jsonify(token=signer().dumps(identity)), 200, {"Cache-Control": "no-store"}


@app.post("/wechat/command")
def wx_command():
    require("wechat")
    authorization = request.headers.get("Authorization", "")
    if not authorization.startswith("Bearer "):
        abort(401)
    try:
        subject = signer().loads(authorization[7:], max_age=900)
    except BadSignature:
        abort(401)
    text = request.get_json().get("text")
    if not isinstance(text, str):
        abort(400)
    return jsonify(call("wechat", subject, text, True)), 200, {"Cache-Control": "no-store"}
