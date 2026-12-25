"""Stateless messaging adapters. No application modules, SQL credentials or account data."""

import os
import re

import requests
from flask import Flask, abort, jsonify, request
from itsdangerous import BadSignature, URLSafeTimedSerializer

from shared.channel_protocol import PLAYER_COMMANDS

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


def call(provider, subject, text, private, conversation=None, display=None, *, message_id=None, image=None, target=None):
    if len(os.environ["CHANNEL_KEY"]) < 32:
        abort(503)
    context = {}
    if provider == "qq" or os.getenv("JIETNG_DASHBOARD") == "1":
        context = dict(display=display or {}, mentioned=provider == "qq" and not private)
    if message_id:
        context["message_id"] = message_id
    raw = text
    text = text.strip().lstrip("/").strip()
    if provider == "qq":
        text = {"登录": "login", "登入": "login", "ログイン": "login", "로그인": "login",
                "account": "login", "帮助": "help", "菜单": "help", "menu": "help",
                "home": "help", "refreshmenu": "help", "maimai update": "sync"}.get(text.lower(), text)
        text = qq.normalize_screenshot(text)
    if text.lower() == "sync" and private:
        text = "update"
    cmd = text.split(" ", 1)[0].lower()
    if (
        cmd in PLAYER_COMMANDS
        and image is None and not target
        and not (provider == "qq" and cmd == "b50" and not re.fullmatch(r"b50 [0-9]{1,2}", text, re.I))
        and len(text) <= 512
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
            return qq_ui.player(response.json(), private)
        return {"text": response.json()["text"], "images": []}
    action = commands.parse_action(text)
    fields = {"action": action} if action else {"text": raw if context and text != "update" else text}
    if provider == "qq" and not action:
        fields = {"text": text, "trigger": raw}
    operation = "action" if action else "command"
    if provider == "qq":
        if image is not None:
            fields["image"] = image
        if target and not action:
            fields["target"] = target
        if text.lower().startswith("nearby"):
            match = re.fullmatch(r"nearby\s+(-?\d{1,3}(?:\.\d+)?)[,\s]+(-?\d{1,3}(?:\.\d+)?)", text, re.I)
            if not private or not match or abs(float(match[1])) > 90 or abs(float(match[2])) > 180:
                return {"text": "请在私聊中使用 /nearby 35.6812 139.7671", "images": []}
            operation = "nearby"
            fields = dict(latitude=float(match[1]), longitude=float(match[2]))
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
    if not data.get("messages"):
        return {"text": plain.HELP, "images": []}
    return qq_ui.results(data, private) if provider == "qq" else plain.view(data)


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
