"""Discord authorization-code login. Only the verified user ID crosses into account linking."""

import base64
import hashlib
import os
import re
import secrets
from urllib.parse import urlencode, urlsplit

import requests
from flask import request, session

from modules.dbpool_manager import database_cursor
from modules.platform import service, store


def enabled():
    return bool(re.fullmatch("[0-9]{15,22}", os.getenv("JIETNG_DISCORD_CLIENT_ID", "")))


def config():
    origin = service.base_url()
    if not enabled() or request.host != urlsplit(origin).netloc:
        raise store.Invalid("Discord 登录失败，请重试")
    return dict(
        client_id=os.environ["JIETNG_DISCORD_CLIENT_ID"], redirect_uri=origin + "/account/discord/callback"
    )


def authorize():
    params = config()
    store.limit("discord:" + str(request.remote_addr), 20, 120)
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode()).digest()
    challenge = base64.urlsafe_b64encode(digest).decode().rstrip("=")
    state = store.ticket("discord-login", dict(verifier=verifier), 600)
    session["discord_state"] = state
    return "https://discord.com/oauth2/authorize?" + urlencode(
        dict(
            **params,
            response_type="code",
            scope="identify",
            state=state,
            code_challenge=challenge,
            code_challenge_method="S256",
        )
    )


def callback():
    params = config()
    expected = session.get("discord_state")
    state = request.args.get("state", "")
    failure = "Discord 登录失败，请重试"
    if not expected or not secrets.compare_digest(expected.encode(), state.encode()):
        raise store.Invalid(failure)
    session.pop("discord_state")
    with database_cursor(write=True) as (_, cur):
        data = store.consume(cur, "discord-login", state)
    if request.args.get("error") == "access_denied":
        return None
    code = request.args.get("code")
    if request.args.get("error") or not code or request.args.get("iss") != "https://discord.com":
        raise store.Invalid(failure)
    try:
        token = requests.post(
            "https://discord.com/api/v10/oauth2/token",
            data=dict(**params, grant_type="authorization_code", code=code, code_verifier=data["verifier"]),
            timeout=8,
            allow_redirects=False,
        )
        if token.status_code != 200:
            raise store.Invalid(failure)
        key = token.json()["access_token"]
        if not isinstance(key, str) or not key:
            raise store.Invalid(failure)
        me = requests.get(
            "https://discord.com/api/v10/users/@me",
            headers={"Authorization": "Bearer " + key},
            timeout=8,
            allow_redirects=False,
        )
        if me.status_code != 200:
            raise store.Invalid(failure)
        subject = me.json()["id"]
        if not re.fullmatch("[0-9]{15,22}", subject):
            raise store.Invalid(failure)
        return subject
    except (requests.RequestException, KeyError, ValueError, TypeError):
        raise store.Invalid(failure) from None
