"""Public OAuth clients using authorization code + S256 PKCE and rotating refresh tokens."""

import base64
import hashlib
import re
import secrets
from urllib.parse import urlencode, urlsplit
from uuid import uuid4

from flask import Blueprint, jsonify, redirect, render_template, request, session

from modules.dbpool_manager import database_cursor
from modules.platform import review, service, store
from modules.platform.api_docs import json_document
from modules.platform.store import Invalid, digest

oauth = Blueprint("oauth", __name__)
SCOPES = {
    "profile": "读取玩家名、区服和 Rating",
    "records": "查询成绩和达成进度",
    "friends": "读取游戏好友列表和好友成绩",
    "recognition": "识别应用上传的成绩图片",
    "notices.vote": "代表你参与公告投票",
    "sync": "发起成绩同步",
    "catalog": "查询曲库和 NotesHub 谱面",
    "records.write": "替换导入模式档案中的成绩和玩家资料",
}
VERIFY = re.compile(r"[a-zA-Z0-9._~-]{43,128}")


def valid_redirect_uri(uri):
    if not uri or len(uri) > 1024 or not uri.isascii() or not uri.isprintable():
        return False
    try:
        u = urlsplit(uri)
        _ = u.port
    except ValueError:
        return False
    return bool(
        u.scheme == "https" and u.hostname and "@" not in u.netloc
        and not any(c in uri for c in ("#", "?", " ", "\\", "*"))
    )


def app_registration(owner, name, uri):
    if not name.strip() or len(name) > 70 or not valid_redirect_uri(uri):
        raise Invalid("请填写应用名和完整的 HTTPS 回调地址，不含查询参数或片段")
    if not review.developer(owner):
        raise Invalid("请先申请成为开发者")
    client = str(uuid4())
    store.change("INSERT INTO oauth_apps VALUES (%s,%s,%s,%s)", (client, owner, name.strip(), uri))
    return client


@oauth.get("/.well-known/oauth-authorization-server")
def metadata():
    url = service.api_url()
    document = dict(
        issuer=url,
        authorization_endpoint=service.base_url() + "/oauth/authorize",
        token_endpoint=url + "/oauth/token",
        revocation_endpoint=url + "/oauth/revoke",
        scopes_supported=list(SCOPES),
        response_types_supported=["code"],
        grant_types_supported=["authorization_code", "refresh_token"],
        code_challenge_methods_supported=["S256"],
        token_endpoint_auth_methods_supported=["none"],
    )
    return json_document(document, "jietng-oauth-discovery.json")


@oauth.route("/oauth/authorize", methods=["GET", "POST"])
def authorize():
    params = request.args
    client = params.get("client_id", "")
    app = store.one("SELECT name,redirect_uri FROM oauth_apps WHERE client_id=%s", (client,))
    scopes = sorted(set(params.get("scope", "profile").split()))
    challenge = params.get("code_challenge", "")
    state = params.get("state", "")
    if (
        any(len(params.getlist(k)) != 1 for k in params)
        or not app
        or not valid_redirect_uri(app[1])
        or app[1] != params.get("redirect_uri")
        or not scopes
        or not set(scopes) <= SCOPES.keys()
        or params.get("response_type") != "code"
        or not state
        or len(state) > 1024
        or params.get("code_challenge_method") != "S256"
        or not re.fullmatch(r"[a-zA-Z0-9_-]{43}", challenge)
    ):
        return jsonify(error="invalid_request"), 400
    if not review.permits(client, scopes):
        return jsonify(error="invalid_scope"), 403
    aid = service.require_session()
    if not aid:
        if len(request.full_path) > 2800:
            return jsonify(error="invalid_request"), 400
        session["authorize_next"] = request.full_path
        return redirect("/login")
    p = store.profile(aid)
    if request.method == "GET":
        return render_template(
            "player/consent.html",
            app=app[0],
            domain=urlsplit(app[1]).netloc,
            profile=service.summary(p),
            scopes=[SCOPES[s] for s in scopes],
        )
    if request.form.get("decision") != "allow":
        result = {"error": "access_denied"}
    else:
        if p.id != request.form.get("profile_id"):
            return jsonify(error="profile_changed"), 409
        code = store.ticket(
            "oauth",
            dict(
                client=client,
                redirect=app[1],
                challenge=challenge,
                profile=p.id,
                scope=" ".join(scopes),
                epoch=session["player_epoch"],
            ),
            90,
        )
        result = {"code": code}
    return redirect(app[1] + "?" + urlencode(dict(result, state=state)), 303)


def _issue(cur, client, pid, scope, grant=None):
    scope = " ".join(item for item in scope.split() if item in SCOPES)
    if not scope or not review.permits(client, scope.split(), cur):
        return jsonify(error="invalid_grant"), 400
    access = secrets.token_urlsafe(40)
    refresh = secrets.token_urlsafe(40)
    if grant:
        cur.execute(
            """UPDATE oauth_sessions SET access_hash=%s,refresh_hash=%s,scope=%s,expires=LEAST(UNIX_TIMESTAMP()+3600,refresh_expires)
          WHERE grant_id=%s""",
            (digest(access), digest(refresh), scope, grant),
        )
        cur.execute("SELECT expires-UNIX_TIMESTAMP() FROM oauth_sessions WHERE grant_id=%s", (grant,))
        ttl = cur.fetchone()[0]
    else:
        ttl = 3600
        cur.execute(
            """INSERT INTO oauth_sessions VALUES(%s,%s,%s,%s,%s,%s,UNIX_TIMESTAMP()+3600,UNIX_TIMESTAMP()+2592000)""",
            (str(uuid4()), client, pid, scope, digest(access), digest(refresh)),
        )
    return jsonify(
        access_token=access, refresh_token=refresh, scope=scope, expires_in=ttl, token_type="Bearer"
    )


@oauth.post("/oauth/token")
def token():
    f = request.form
    client = f.get("client_id", "")
    if any(len(f.getlist(k)) != 1 for k in f):
        return jsonify(error="invalid_request"), 400
    try:
        with database_cursor(write=True) as (_, cur):
            if f.get("grant_type") == "authorization_code":
                if not valid_redirect_uri(f.get("redirect_uri")):
                    return jsonify(error="invalid_grant"), 400
                data = store.consume(cur, "oauth", f.get("code", ""))
                verifier = f.get("code_verifier", "")
                proof = (
                    base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
                )
                cur.execute(
                    """SELECT l.epoch,a.redirect_uri FROM game_profiles p JOIN player_logins l ON l.account_id=p.account_id
                      JOIN oauth_apps a ON a.client_id=%s WHERE p.profile_id=%s FOR UPDATE""",
                    (client, data["profile"]),
                )
                if (
                    data["client"] != client
                    or data["redirect"] != f.get("redirect_uri")
                    or not VERIFY.fullmatch(verifier)
                    or not secrets.compare_digest(proof, data["challenge"])
                    or cur.fetchone() != (data["epoch"], data["redirect"])
                ):
                    return jsonify(error="invalid_grant"), 400
                return _issue(cur, client, data["profile"], data["scope"])
            if f.get("grant_type") == "refresh_token":
                cur.execute(
                    """SELECT grant_id,profile_id,scope FROM oauth_sessions
                    WHERE client_id=%s AND refresh_hash=%s AND refresh_expires>UNIX_TIMESTAMP() FOR UPDATE""",
                    (client, digest(f.get("refresh_token", ""))),
                )
                row = cur.fetchone()
                if row:
                    cur.execute(
                        "INSERT INTO oauth_used_refresh VALUES (%s,%s)", (digest(f["refresh_token"]), row[0])
                    )
                    return _issue(cur, client, row[1], row[2], row[0])
                cur.execute(
                    """DELETE s FROM oauth_sessions s JOIN oauth_used_refresh u ON s.grant_id=u.grant_id
                    WHERE u.fingerprint=%s AND s.client_id=%s""",
                    (digest(f.get("refresh_token", "")), client),
                )
                return jsonify(error="invalid_grant"), 400
            return jsonify(error="unsupported_grant_type"), 400
    except Invalid:
        return jsonify(error="invalid_grant"), 400


@oauth.post("/oauth/revoke")
def revoke():
    fp = digest(request.form.get("token", ""))
    store.change(
        "DELETE FROM oauth_sessions WHERE client_id=%s AND (access_hash=%s OR refresh_hash=%s)",
        (request.form.get("client_id", ""), fp, fp),
    )
    return "", 200


# Only these concrete routes can select a resource or its required scopes.
RESOURCES = {
    "me": ("GET", "profile"),
    "me/history": ("GET", "profile"),
    "me/records": ("GET", "records"),
    "me/image": ("GET", "profile records"),
    "me/progress": ("GET", "records"),
    "me/export": ("GET", "profile records"),
    "me/sync": ("POST", "sync"),
    "me/import": ("POST", "records.write"),
    "me/friends": ("GET", "friends"),
    "songs": ("GET", "catalog"),
    "songs/<song_id>/charts": ("GET", "catalog"),
    "calculate": ("GET", "catalog"),
    "recognition": ("POST", "recognition"),
    "ranking": ("GET", "profile"),
    "notices": ("GET", "catalog"),
    "notices/vote": ("POST", "notices.vote"),
}


def me(resource, song_id=None):
    required = RESOURCES[resource][1].split()
    if resource == "me/progress" and request.args.get("format", "json") != "json":
        required.append("profile")
    auth = request.headers.get("Authorization", "").split()
    if len(auth) != 2 or auth[0].lower() != "bearer":
        return jsonify(error="invalid_token"), 401
    row = store.one(
        """SELECT s.scope,p.account_id,p.profile_id,s.client_id FROM oauth_sessions s
        JOIN game_profiles p ON s.profile_id=p.profile_id WHERE access_hash=%s AND expires>UNIX_TIMESTAMP()""",
        (digest(auth[1]),),
    )
    if not row:
        return jsonify(error="invalid_token"), 401
    scope, aid, pid, client = row
    if not set(required) <= set(scope.split()) or not review.permits(client, required):
        return jsonify(error="insufficient_scope"), 403
    store.limit("v3:" + client + ":" + pid, 120, 60)
    p = store.profile(aid, pid)
    from modules.platform import player_api

    return player_api.respond(resource, p, client, song_id)


for path, (method, _) in RESOURCES.items():
    oauth.add_url_rule("/api/v3/" + path, view_func=me, methods=[method], defaults={"resource": path})


@oauth.errorhandler(Invalid)
def invalid(exc):
    from modules.i18n import normalize_language
    from modules.platform.locale import translate

    message = translate(str(exc), normalize_language(request.accept_languages.best, "en"))
    if isinstance(exc, store.TooMany):
        return jsonify(error="rate_limited", message=message), 429
    return jsonify(error="invalid_request", message=message), 400


@oauth.after_request
def headers(response):
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = (
        "same-origin"
        if request.endpoint == "oauth.authorize" and response.status_code == 200
        else "no-referrer"
    )
    if response.status_code in (401, 403):
        response.headers["WWW-Authenticate"] = (
            'Bearer error="'
            + ("invalid_token" if response.status_code == 401 else "insufficient_scope")
            + '"'
        )
    if request.endpoint != "oauth.authorize":
        response.headers["Access-Control-Allow-Origin"] = "*"
        response.headers["Access-Control-Allow-Headers"] = "Authorization, Content-Type"
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
    return response
