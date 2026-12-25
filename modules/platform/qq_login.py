"""QQ Connect website login. Its OpenIDs are separate from QQ Bot identities."""

import os
import re
import secrets
from urllib.parse import urlencode, urlsplit

import requests
from flask import request, session

from modules.dbpool_manager import database_cursor
from modules.platform import service, store

GRAPH = "https://graph.qq.com/oauth2.0/"
FAILURE = "QQ 登录失败，请重试"


def enabled():
    return bool(
        re.fullmatch(r"[0-9]{5,20}", os.getenv("JIETNG_QQ_CONNECT_APP_ID", ""))
        and os.getenv("JIETNG_QQ_CONNECT_APP_KEY", "").strip()
    )


def config():
    origin = service.base_url()
    if not enabled() or request.host != urlsplit(origin).netloc:
        raise store.Invalid(FAILURE)
    return dict(
        client_id=os.environ["JIETNG_QQ_CONNECT_APP_ID"], redirect_uri=origin + "/account/qq/callback"
    )


def authorize():
    params = config()
    store.limit("qq-connect:" + str(request.remote_addr), 20, 120)
    state = store.ticket("qq-connect", dict(client=params["client_id"], aid=service.require_session()), 600)
    session["qq_state"] = state
    return (
        GRAPH
        + "authorize?"
        + urlencode(dict(**params, response_type="code", state=state, scope="get_user_info"))
    )


def exchange(endpoint, **params):
    try:
        response = requests.get(
            GRAPH + endpoint, params=dict(params, fmt="json"), timeout=(3, 8), allow_redirects=False
        )
        if response.status_code == 200:
            data = response.json()
            if isinstance(data, dict) and "error" not in data:
                return data
    except (requests.RequestException, ValueError):
        pass  # Do not log exceptions with credential-bearing request URLs.
    raise store.Invalid(FAILURE)


def callback():
    params = config()
    expected = session.get("qq_state")
    state = request.args.get("state", "")
    if (
        not expected
        or len(request.args.getlist("state")) != 1
        or not secrets.compare_digest(expected.encode(), state.encode())
    ):
        raise store.Invalid(FAILURE)
    session.pop("qq_state")
    with database_cursor(write=True) as (_, cur):
        saved = store.consume(cur, "qq-connect", state)
    if saved != dict(client=params["client_id"], aid=service.require_session()):
        raise store.Invalid(FAILURE)
    if request.args.get("error") == "access_denied":
        return None
    code = request.args.get("code")
    if "error" in request.args or len(request.args.getlist("code")) != 1 or not code or len(code) > 512:
        raise store.Invalid(FAILURE)
    result = exchange(
        "token",
        **params,
        grant_type="authorization_code",
        code=code,
        client_secret=os.environ["JIETNG_QQ_CONNECT_APP_KEY"],
    )
    access = result.get("access_token")
    if not isinstance(access, str) or not access:
        raise store.Invalid(FAILURE)
    me = exchange("me", access_token=access)
    openid = me.get("openid")
    if (
        str(me.get("client_id")) != params["client_id"]
        or not isinstance(openid, str)
        or not re.fullmatch("[a-fA-F0-9]{32}", openid)
    ):
        raise store.Invalid(FAILURE)
    return params["client_id"] + ":" + openid.upper()
