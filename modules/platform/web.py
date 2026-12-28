"""Player pages use a browser session. OAuth resource endpoints never accept that cookie."""

import json
import os
from copy import deepcopy
from functools import cache
from functools import partial as bind_route

from flask import (
    Blueprint,
    current_app,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_wtf.csrf import CSRFError, generate_csrf
from werkzeug.datastructures import MultiDict

from modules import accounts
from modules.platform import (
    channels,
    dashboard,
    discord_login,
    oauth,
    record_views,
    review,
    score_sheet,
    service,
    store,
)
from modules.platform.api_docs import json_document, oauth_examples, pretty, samples
from modules.platform.game_friends import GameFriends
from modules.platform.store import Invalid
from modules.portal_navigation import PARENTS, SCREENS, entry_keys

web = Blueprint("player", __name__)
PAGES = {
    "overview": "首页",
    "records": "成绩管理",
    "songs": "曲目查询",
    "friends": "好友",
    "security": "账号详情",
    "settings": "账号设置",
    "apps": "应用授权",
    "api": "API 文档",
    "developer": "申请成为开发者",
    "guide": "使用指南",
    "privacy": "隐私政策",
    "commands": "命令介绍",
    "ocr": "OCR 尝鲜",
    "bookmarklet": "书签工具",
}
AUTH = {"login": "登录", "register": "创建账号", "recover": "找回账号", "enter": "确认登录"}


@web.context_processor
def login_options():
    return {
        "discord_login": discord_login.enabled(),
        "line_login": os.getenv("JIETNG_WEB_LINE_LOGIN") == "1",
        "site_enabled": os.getenv("JIETNG_SITE_ENABLED") == "1",
    }


@web.after_request
def headers(response):
    if request.endpoint != "player.cover":
        response.headers["Cache-Control"] = "no-store"
    if request.endpoint == "player.portal" and request.method == "GET" and response.mimetype == "text/html":
        # The player loads OCR through in-page navigation as well as a direct URL.
        # Keep third-party proxy scripts out of these same-origin-only documents.
        response.cache_control.no_transform = True
    # HTTPS form submissions need a same-origin Referer for Flask-WTF.
    response.headers["Referrer-Policy"] = "same-origin"
    return response


@web.errorhandler(Invalid)
def invalid(exc):
    status = 429 if isinstance(exc, store.TooMany) else 400
    if (request.endpoint == "player.action" and partial()) or request.endpoint == "player.score":
        from modules.platform.locale import translate

        return jsonify(error=translate(str(exc))), status
    if request.endpoint == "player.action" and request.form.get("op") in ("password", "account-mail", "confirm-mail") and service.require_session():
        return portal("settings", settings_error=str(exc)), status
    if request.endpoint == "player.auth":
        mode = request.path[1:]
        if mode == "enter":
            # Never retry a consumed link or replace a signed-in account.
            if service.require_session():
                return redirect("/", 303)
            if status == 400:
                from modules.platform.locale import current

                session["ui_lang"] = current()
                return redirect("/login", 303)
        else:
            return auth_page(mode, str(exc)), status
    from modules.i18n import error_page
    from modules.platform.locale import current, translate

    return error_page(translate(str(exc)), current(), status)


@web.errorhandler(CSRFError)
def stale_form(exc):
    # A cached form from before sign-in has the previous session's CSRF
    # token. Discard the POST entirely, without attempting a ticket exchange.
    if request.path == "/enter" and service.require_session():
        return redirect("/", 303)
    if request.endpoint == "player.action" and partial() and request.form.get("op") == "favorites":
        return jsonify(reload_friends=True), 400
    g.browser_http_error = True
    return exc


def authenticate(aid, epoch, secret=None, *, default_target="/"):
    target = session.pop("authorize_next", "")
    if not target.startswith("/oauth/authorize?"):
        target = session.pop("player_next", default_target)
    from modules.platform.locale import current

    preferred = current()
    pending = session.get("connect")
    session.clear()
    if pending:
        session.update(connect=pending, connect_target=target)
        target = "/account/connect"
    session.update(player=aid, player_epoch=epoch, ui_lang=preferred)
    from modules.user_db import get_user_field, update_user_field

    uid = store.profile(aid).uid
    if not get_user_field(uid, "language"):
        update_user_field(uid, "language", preferred)
    session.permanent = True
    if secret:
        return render_template(
            "player/auth.html", mode="secret", title="保存恢复密钥", secret=secret, target=target
        )
    return redirect(target, 303)


def binding_form(profile,parent):
    entry = entry_keys(service.summary(profile))["bind"]
    return redirect(url_for("website_segaid_bind", source="player", from_page=parent,
                            entry=entry, mode="rebind" if entry=="update" else "bind"), 303)


@web.get("/player/bind")
def binding_entry():
    """Reusable chat/bookmark entry. Resolve ownership only in the browser."""
    aid=service.require_session()
    if not aid:
        session["player_next"]="/player/bind"
        return redirect("/login",303)
    return binding_form(store.profile(aid),"settings")


@web.get("/player/session")
def browser_session():
    if service.require_session():
        if request.args.get("form") in ("bind", "connect", "settings"):
            return jsonify(signed_in=True,csrf=generate_csrf())
        return jsonify(signed_in=True)
    return jsonify(signed_in=False, csrf=generate_csrf())


def auth_page(mode, error=None):
    legacy = mode == "register" and request.args.get("legacy") == "1"
    signup = session.get("signup", {})
    waiting = mode == "register" and signup.get("legacy") == legacy
    return render_template(
        "player/auth.html", mode=mode, title="旧账号绑定邮箱" if legacy else AUTH[mode],
        error=error, legacy=legacy, waiting=waiting, pending=session.get("connect"),
        email=signup["email"] if waiting else request.form.get("email", "")[:254],
        handle=request.form.get("handle", "")[:40],
    )


def provider_login(provider, subject):
    """Only called after an exchange with the provider. Never accept a posted UUID."""
    account = accounts.by_identity(provider, subject)
    aid = service.require_session()
    if account:
        if aid and account.account_id != aid:
            raise Invalid("该平台已关联账号，不会覆盖已有绑定")
        return authenticate(*channels.enter(channels.login_ticket(provider, subject, account)))
    return begin_connect(provider, subject, aid)


def begin_connect(provider, subject, aid, *, chat=None):
    previous = session.get("connect")
    if previous and previous["provider"] != provider:
        raise Invalid("该登录方式尚未关联账号")
    ticket = (store.ticket("qq-group-connect", dict(subject=subject, chat=chat), 900) if chat
              else store.ticket("connect", dict(provider=provider, subject=subject), 900))
    session["connect"] = dict(provider=provider, name=channels.IDENTITY_NAMES[provider],
                              ticket=ticket, suffix=subject[-4:], group=bool(chat))
    if aid:
        session["connect_target"] = session.pop("player_next", "/player/settings")
    return redirect("/account/connect" if aid else "/login", 303)


@web.route("/account/qq/link", methods=["GET", "POST"])
def qq_link():
    """Group invitations require a second message from the original sender."""
    from modules.dbpool_manager import database_cursor
    from modules.platform.locale import OPTIONS

    if request.args.get("lang") in OPTIONS:
        g.player_locale = request.args["lang"]
    group = request.args.get("group") == "1"
    if request.method == "GET":
        return render_template("player/auth.html", mode="qq-link", title="关联 QQ 机器人", group=group)
    store.limit("qq-link:" + str(request.remote_addr), 30, 120)
    with database_cursor(write=True) as (_, cur):
        data = store.read_ticket(cur, "qq-group" if group else "qq-link", request.form.get("code", ""))
        subject = data["subject"]
    if accounts.by_identity("qq", subject):
        raise Invalid("该平台已关联账号，不会覆盖已有绑定")
    aid = service.require_session()
    if not aid:
        session["ui_lang"] = g.get("player_locale", "zh")
        session["player_next"] = "/player/settings"
    return begin_connect("qq", subject, aid, chat=data.get("chat"))


@web.get("/account/discord")
def discord_start():
    if request.args.get("to") in ("bind", "settings"):
        session["player_next"] = "/player/" + request.args["to"]
    return redirect(discord_login.authorize(), 303)


@web.get("/account/discord/callback")
def discord_callback():
    try:
        subject = discord_login.callback()
    except Invalid as exc:
        return auth_page("login", str(exc)), 400
    if not subject:
        return redirect("/" if service.require_session() else "/login", 303)
    return provider_login("discord", subject)


@web.post("/account/line")
def line_callback():
    from modules.dbpool_manager import database_cursor
    from modules.platform.locale import OPTIONS

    with database_cursor(write=True) as (_, cur):
        data = store.consume(cur, "login", request.form.get("code", ""))
    if data["provider"] != "line":
        raise Invalid("平台身份无效")
    current = accounts.by_identity("line", data["subject"])
    if (current.account_id if current else None) != data["aid"] or (
        current and epoch_for(current.account_id) != data["epoch"]
    ):
        raise Invalid("账号关联已改变，请重新登录")
    if request.args.get("lang") in OPTIONS:
        session["ui_lang"] = request.args["lang"]
    if request.args.get("to") in ("settings","bind"):
        session["player_next"] = "/player/" + request.args["to"]
    return provider_login("line", data["subject"])


@web.route("/account/connect", methods=["GET", "POST"])
def connect():
    aid = service.require_session()
    pending = session.get("connect")
    if not pending:
        return redirect("/" if aid else "/login", 303)
    if request.method == "POST":
        if request.form.get("op") == "confirm":
            if not aid:
                raise Invalid("操作无效")
            if request.form.get("revision") != store.digest(pending["ticket"]):
                raise Invalid("账号关联已改变，请重新登录")
            if pending.get("group"):
                command = channels.prepare_qq_confirmation(aid, pending["ticket"])
                session.pop("connect")
                session.pop("connect_target", None)
                return render_template("player/auth.html", mode="qq-confirm", command=command,
                                       title="关联 QQ 机器人")
            channels.link(aid, pending["ticket"], purpose="connect")
        elif request.form.get("op") != "cancel":
            raise Invalid("操作无效")
        session.pop("connect")
        return redirect(session.pop("connect_target", "/" if aid else "/login"), 303)
    if not aid:
        return redirect("/login", 303)
    handle = store.one("SELECT handle FROM player_logins WHERE account_id=%s", (aid,))[0]
    return render_template("player/auth.html", mode="connect", title="关联 QQ 机器人" if pending["provider"] == "qq" else "确认关联",
                           pending=pending, revision=store.digest(pending["ticket"]),
                           handle=handle or service.summary(store.profile(aid))["name"])


@web.route("/login", methods=["GET", "POST"])
@web.route("/register", methods=["GET", "POST"])
@web.route("/recover", methods=["GET", "POST"])
@web.route("/enter", methods=["GET", "POST"])
def auth():
    mode = request.path[1:]
    destination = {"settings": "/player/settings", "bind": "/player/bind"}.get(request.args.get("to")) if mode == "enter" else None
    if mode in ("enter", "login") and service.require_session():
        if destination:
            return redirect(destination+"#_", 303)
        # An HTTP redirect inherits the original URL fragment unless it
        # supplies its own. Keep the login ticket out of the home URL.
        return redirect("/#_" if mode == "enter" and request.method == "GET" else "/", 303)
    if mode == "enter":

        from modules.platform.locale import OPTIONS

        language = request.args.get("lang")
        if language in OPTIONS:
            g.player_locale = language
    if request.method == "GET":
        return auth_page(mode)
    f = request.form
    store.limit("auth:" + str(request.remote_addr), 30, 120)
    if mode == "enter":
        identity = channels.enter(f.get("code", ""))
        if destination:
            session["player_next"] = destination
        return authenticate(*identity)
    handle = f.get("handle", "").strip().lower()
    password = f.get("password", "")
    email = f.get("email", "").strip().lower()
    if mode == "login":
        store.limit("auth-user:" + email, 12, 180)
        return authenticate(*store.login(email, password))
    if mode == "recover":
        store.limit("auth-user:" + handle, 12, 180)
        aid, secret = store.credentials(handle, password, recovery=f.get("recovery", ""))
        return authenticate(aid, epoch_for(aid), secret)

    legacy = request.args.get("legacy") == "1"
    signup = session.get("signup", {})
    if f.get("op") in ("send", "change"):
        if f["op"] == "send":
            store.limit("signup-ip:" + str(request.remote_addr), 12, 3600)
            ticket = review.signup(email, legacy)
        if signup:
            store.change("DELETE FROM player_tickets WHERE fingerprint=%s AND purpose='signup'",
                         (store.digest(signup["ticket"]),))
            session.pop("signup")
        if f["op"] == "send":
            session["signup"] = dict(email=email, ticket=ticket, legacy=legacy)
        return redirect("/register?legacy=1" if legacy else "/register", 303)
    if not signup or signup["email"] != email or signup["legacy"] != legacy:
        raise Invalid("验证码无效或已过期")
    store.limit("auth-user:" + handle, 12, 180)
    ticket = signup["ticket"]
    store.limit("otp:" + ticket, 5, 600)
    otp = f.get("otp", "").strip()
    if legacy:
        return authenticate(*store.attach_legacy(handle, password, ticket, email, otp))
    aid, secret = store.credentials(handle, password, signup=ticket, email=email, otp=otp)
    return authenticate(aid, epoch_for(aid), secret)


def epoch_for(aid):
    return store.one("SELECT epoch FROM player_logins WHERE account_id=%s", (aid,))[0]


def friendship(pid, target, action):
    if not target or target == pid:
        raise Invalid("请填写另一位玩家的档案 ID")
    if action == "request":
        store.limit("friend:" + pid, 20, 3600)
        found = store.change(
            """INSERT IGNORE INTO player_friends(requester,recipient)
            SELECT %s,profile_id FROM game_profiles WHERE profile_id=%s AND account_id<>
            (SELECT account_id FROM game_profiles WHERE profile_id=%s) AND NOT EXISTS
            (SELECT 1 FROM player_friends WHERE requester=%s AND recipient=%s)""",
            (pid, target, pid, target, pid),
        )
        if not found:
            raise Invalid("档案不存在或已发起申请")
    elif action == "accept":
        store.change(
            "UPDATE player_friends SET accepted=1 WHERE requester=%s AND recipient=%s", (target, pid)
        )
    elif action == "remove":
        store.change(
            "DELETE FROM player_friends WHERE (requester=%s AND recipient=%s) OR (requester=%s AND recipient=%s)",
            (target, pid, pid, target),
        )


def partial():
    return request.headers.get("X-JiETNG-Fragment") == "page"


@web.post("/player/action")
def action():
    aid = service.require_session()
    if not aid:
        if partial():
            return jsonify(login=True), 401
        return redirect("/login", 303)
    f = request.form
    op = f.get("op", "")
    created = None
    target = f.get("target", "")
    if op == "logout":
        store.change("UPDATE player_logins SET epoch=epoch+1 WHERE account_id=%s", (aid,))
        session.clear()
        return redirect("/login", 303)
    p = store.profile(aid)
    if p.id != f.get("profile_id"):
        raise Invalid("账号已改变，请刷新页面后重试")
    if op == "favorites":
        member = request.args.get("member", "")
        game = GameFriends(p)
        if member and not game.lookup(member) and partial():
            return jsonify(reload_friends=True), 400
        game.refresh(member)
        if not partial():
            section = "rating" if member and request.args.get("section") == "rating" else None
            return redirect(url_for("player.portal", page="friends", tab="game", member=member or None,
                                    section=section), 303)
        return portal("friends", game_tab=True)
    if op in ("bind", "settings"):
        parent = f.get("page")
        if parent not in PARENTS:
            parent = "security"
        if op=="bind":
            return binding_form(p,parent)
        return redirect(url_for("website_settings", from_page=parent if parent != "settings" else None), 303)
    elif op == "sync":
        service.sync(p)
    elif op == "disconnect":
        if f.get("confirm") != "yes":
            raise Invalid("需要确认解除绑定")
        service.disconnect_game(p.uid, f.get("game_revision"))
        channels.refresh_menu(p.uid)
    elif op == "password":
        store.limit("credentials:" + aid)
        session["player_epoch"] = store.change_password(
            aid, session["player_epoch"], f.get("current", ""), f.get("password", "")
        )
    elif op == "link":
        store.limit("link:" + aid)
        channels.link(aid, f.get("code", ""))
    elif op == "unlink":
        store.limit("unlink:" + aid)
        if f.get("confirm") != "yes":
            raise Invalid("需要确认解除绑定")
        session["player_epoch"] = channels.unlink(aid, target, f.get("current", ""), epoch=session["player_epoch"])
    elif op == "account-mail":
        review.send(aid, f.get("email","").strip())
    elif op == "confirm-mail":
        store.limit("account-otp:" + aid, 6, 600)
        review.bind_email(aid, session["player_epoch"], f.get("email", ""), f.get("otp", "").strip(),
                          f.get("current", ""))
    elif op == "edit-mail":
        store.change("DELETE FROM account_mail_checks WHERE account_id=%s AND email=%s", (aid, f.get("email","")))
        return portal("settings", edit_mail=True)
    elif op == "developer":
        review.submit(aid,f.get("purpose",""))
    elif op == "apply":
        review.apply(aid, f)
    elif op == "restore":
        upload = request.files.get("backup")
        if not upload or f.get("confirm") != "yes":
            raise Invalid("请检查成绩文件格式")
        service.import_scores(p, dashboard.parse_csv(p, upload.stream), "web_csv")
    elif op == "app":
        store.limit("new-app:" + aid, 10, 3600)
        created = oauth.app_registration(aid, f.get("name", ""), f.get("uri", ""))
    elif op == "delete":
        store.change("DELETE FROM oauth_apps WHERE owner=%s AND client_id=%s", (aid, target))
    elif op == "revoke":
        store.change(
            """DELETE s FROM oauth_sessions s JOIN game_profiles p ON s.profile_id=p.profile_id
            WHERE p.account_id=%s AND s.grant_id=%s""",
            (aid, target),
        )
    elif op in ("request", "accept", "remove"):
        friendship(p.id, target.strip(), op)
    else:
        raise Invalid("操作无效")
    page = f.get("page", "overview")
    if page == "profiles":
        page = "security"
    if op in ("account-mail", "confirm-mail", "password", "unlink"):
        page = "settings"
    elif op in ("developer", "apply", "app", "delete"):
        page = "developer"
    elif op == "revoke":
        page = "apps"
    elif page not in PAGES or page == "api":
        page = "overview"
    message = {
        "account-mail": "验证码已发送", "confirm-mail": "邮箱已验证", "password": "密码已保存",
        "sync": "已同步成绩", "disconnect": "已解除游戏绑定", "link": "已添加登录方式", "unlink": "已解除关联",
        "developer": "已提交审核", "apply": "已提交审核", "app": "应用已创建", "delete": "应用已删除", "revoke": "授权已撤销",
    }.get(op, "已保存")
    if partial():
        return portal(page, notice=message, created=created)
    flash(message)
    if created:
        session["new_client"] = created
    return redirect("/player/" + page, 303)


@web.get("/player/backup.csv")
def backup():
    aid = service.require_session()
    if not aid:
        return redirect("/login")
    store.limit("backup:" + aid, 6, 60)
    return dashboard.export_csv(store.profile(aid)), 200, {
        "Content-Type": "text/csv; charset=utf-8",
        "Content-Disposition": 'attachment; filename="JiETNG.csv"',
    }


@web.route("/player/score", methods=["GET", "POST"])
def score():
    aid = service.require_session()
    if not aid:
        return redirect("/login")
    p = store.profile(aid)
    ctx = score_sheet.detail(p, request.args)
    if ctx is None:
        return "", 404
    if request.method == "POST":
        if not ctx["syncable"] or request.form.get("profile_id") != p.id:
            return "", 403
        score_sheet.refresh(p, request.args["title"], request.args["type"], ctx)
    fragment = request.headers.get("X-JiETNG-Fragment") == "score"
    return render_template(
        "player/score.html", **ctx, fragment=fragment, title="游玩详情" if ctx["recent"] else "谱面信息"
    )


@web.get("/player/b50.png")
def image():
    aid = service.require_session()
    if not aid:
        return redirect("/login")
    p = store.profile(aid, request.args.get("id"))
    return service.picture(p, selection=record_views.board(p, request.args))


def recommend(rows):
    """NotesHub rating targets, including charts just outside the two ranked pools."""
    from modules.record_manager import achievement_value, get_single_ra

    charts = [r for r in rows if r["type"] in ("dx", "std") and float(r.get("internalLevelValue") or 0) > 0]
    floors = {}
    for new, size in ((False, 35), (True, 15)):
        ratings = sorted((r["ra"] for r in charts if bool(r["new_song"]) == new), reverse=True)
        floors[new] = ratings[size - 1] if len(ratings) >= size else 0

    targets = []
    for r in charts:
        score = achievement_value(r["score"])
        if not 97 <= score < 100.5:
            continue
        goal = next(step for step in (98, 99, 99.5, 100, 100.5) if step > score)
        future = get_single_ra(float(r["internalLevelValue"]), goal, "ap" in str(r.get("combo_icon")))
        gain = future - max(r["ra"], floors[bool(r["new_song"])])
        if gain > 0:
            targets.append(dict(r, gain=gain, goal=goal, current=score))
    return sorted(targets, key=lambda r: (-r["gain"], r["goal"] - r["current"], r["name"]))[:3]


@cache
def api_spec(static_folder):
    from pathlib import Path

    return json.loads((Path(static_folder) / "openapi.json").read_text(encoding="utf-8"))


@web.get("/static/openapi.json")
def openapi():
    spec = deepcopy(api_spec(current_app.static_folder))
    spec["servers"] = [{"url": service.api_url()}]
    flow = spec["components"]["securitySchemes"]["JiETNG"]["flows"]["authorizationCode"]
    flow["authorizationUrl"] = service.base_url() + "/oauth/authorize"
    flow["tokenUrl"] = flow["refreshUrl"] = service.api_url() + "/oauth/token"
    return json_document(spec, "jietng-openapi.json")


@web.get("/more/privacy", strict_slashes=False)
@web.get("/more/privacy.html")
@web.get("/<any(zh,en,ja,'zh-tw',ko):lang>/more/privacy", strict_slashes=False)
@web.get("/<any(zh,en,ja,'zh-tw',ko):lang>/more/privacy.html")
def legacy_privacy(lang="ja"):
    # Keep the language of a shared link without changing the account preference.
    session["privacy_lang"] = lang
    return redirect(url_for("player.portal", page="privacy"), code=308)


# Only historical documentation paths resolve here. Never forward arbitrary query parameters.
def legacy_document(page, lang=None):
    return redirect(url_for("player.portal", page=page, lang=lang), code=308)


for legacy_path, public_page in (
    ("guide/getting-started", "guide"), ("guide", "guide"),
    ("guide/commands", "commands"), ("commands", "commands"), ("bookmarklet", "bookmarklet"),
):
    document = bind_route(legacy_document, public_page)
    for prefix in ("", "/<any(zh,en,ja,'zh-tw',ko):lang>"):
        for suffix in ("", ".html", "/"):
            web.add_url_rule(f"{prefix}/{legacy_path}{suffix}", endpoint="legacy_" + legacy_path.replace("/", "_"),
                             view_func=document)


@web.route("/player/ocr/upload", methods=["POST", "DELETE"])
def trial_upload():
    from modules.platform.ocr_trial import upload

    return upload()


@web.post("/player/ocr")
def trial_scan():
    from modules.platform.ocr_trial import scan

    return scan()


@web.post("/player/ocr/review")
def trial_review():
    from modules.platform.ocr_trial import review

    return review()


@web.get("/")
@web.get("/player/<page>")
def portal(page="overview", notice=None, settings_error=None, created=None, game_tab=False, edit_mail=False):
    if page == "profiles":  # Bookmarks and previously issued links
        return redirect(url_for("player.portal", page="security"))
    aid = service.require_session()
    developer = review.developer(aid) if aid else None
    developer_title = "开发者中心" if developer else "申请成为开发者"
    if page in ("guide", "bookmarklet", "commands"):
        from modules.platform.locale import OPTIONS

        # Chat links can request a language without changing the account preference.
        lang = request.args.get("lang")
        if lang in OPTIONS:
            g.player_locale = lang
        if page == "guide":
            if lang in OPTIONS:
                session["privacy_lang"] = lang
            else:
                session.pop("privacy_lang", None)
    if page == "ocr":
        from modules.application import SCORE_RECOGNITION_API_MAX_IMAGE_BYTES

        return render_template("player/portal.html", page=page, title=PAGES[page], aid=aid,
                               fragment=partial(), developer_title=developer_title,
                               image_limit=SCORE_RECOGNITION_API_MAX_IMAGE_BYTES)
    if page == "commands":
        from modules.platform.command_docs import reference
        from modules.platform.locale import current
        return render_template("player/portal.html", page=page, title=PAGES[page], aid=aid,
                               fragment=partial(), developer_title=developer_title,
                               reference=reference(current(), api_spec(current_app.static_folder)))
    if page == "privacy":
        from languages.privacy import notice
        from modules.platform.locale import current

        if "privacy_lang" in session:
            g.player_locale = session["privacy_lang"]
        return render_template("player/portal.html", page=page, title=PAGES[page], aid=aid,
                               fragment=partial(), developer_title=developer_title, policy=notice(current()))
    if page in ("guide", "bookmarklet"):
        return render_template("player/portal.html", page=page, title=PAGES[page], aid=aid,
                               fragment=partial(), developer_title=developer_title)
    if page == "api":
        return render_template(
            "player/portal.html", page=page, title=PAGES[page], fragment=partial(), aid=aid, developer_title=developer_title,
            spec=api_spec(current_app.static_folder), origin=service.api_url(),
            web_origin=service.base_url(), scope_labels=oauth.SCOPES, writes=review.WRITES, samples=samples, pretty=pretty,
            examples=oauth_examples(service.base_url(), service.api_url()),
        )
    if not aid:
        if page in PAGES and request.path != "/":
            # Rebuild only local player routes. Never follow a caller's return URL.
            params = {
                key: request.args[key][:100]
                for key in ("q", "kind", "level", "song", "n", "friend", "tab", "section", "member")
                if key in request.args
            }
            session["player_next"] = url_for("player.portal", page=page, **params)
        return redirect("/login")
    if page not in PAGES:
        return "", 404
    p = store.profile(aid)
    ctx = dict(
        fragment=partial(),
        notice=notice,
        page=page,
        title=developer_title if page == "developer" else PAGES[page],
        developer_title=developer_title,
        aid=aid,
        profile=service.summary(p),
    )
    ctx["entries"] = {op: SCREENS[key] for op, key in entry_keys(ctx["profile"]).items()}
    if page in ("overview", "security"):
        from pathlib import Path

        from modules.maimai_utils import get_rating_image_path
        from modules.user_db import get_user

        info = (get_user(p.uid) or {}).get("personal_info") or {}
        art = {
            k: v
            for k, v in info.items()
            if k in ("icon_url", "class_rank_url", "cource_rank_url", "course_rank_url", "trophy_url")
            and str(v).startswith(
                (
                    "https://maimaidx.jp/",
                    "https://maimaidx-eng.com/",
                    "https://maimaidx-eng.com/maimai-mobile/",
                )
            )
        }
        art["course_rank_url"] = art.get("course_rank_url") or art.get("cource_rank_url")
        art["trophy_content"] = info.get("trophy_content", "")
        ctx["art"] = art

        rating = str(info.get("rating") or 0)
        ctx["rating_image"] = Path(get_rating_image_path(int(rating) if rating.isdecimal() else 0)).name
        ctx["friend_code"] = info.get("friend_code") or info.get("friendCode")
    if page == "overview":
        best = service.records(p, "best")
        ctx.update(
            has_scores=bool(best), history=service.history(p)[-14:], targets=recommend(best),
            played=len(best),
            full_combos=sum(r.get("combo_icon") in ("fc", "fcp", "ap", "app") for r in best),
            all_perfects=sum(r.get("combo_icon") in ("ap", "app") for r in best),
        )
    if page == "records":
        section = request.args.get("section")
        ctx["section"] = section
        if section != "backup":
            if section == "rating":
                args = MultiDict({"kind": "b50"})
            else:
                args = request.args.copy()
                # Old web bookmarks still open the complete list.
                args["kind"] = "recent" if args.get("kind") in ("recent", "rct50") else "best"
                for key in ("rank_first", "next"):
                    args.pop(key, None)
            ctx.update(record_views.board(p, args))
    if page == "songs":
        q = request.args.get("q", "").strip()[:100]
        from modules.catalog.noteshub import browse
        kind = request.args.get("kind", "")
        if kind not in ("dx", "std", "utage"):
            kind = ""
        levels = record_views.LEVELS
        level = request.args.get("level", "")
        if level not in levels:
            level = ""
        sid = request.args.get("song", "")
        items, details = browse(p.region, q, kind, level, sid)
        if sid and not details:
            raise Invalid("找不到该曲目")
        ctx.update(level=level, levels=levels, details=details)
        num = max(1, request.args.get("n", 1, type=int))
        size = 36
        num = min(num, max(1, (len(items) + size - 1) // size))
        ctx.update(
            items=items[(num - 1) * size : num * size], num=num, total=len(items), kind=kind, q=q, size=size
        )
        if request.headers.get("X-JiETNG-Fragment") == "catalog":
            return render_template("player/catalog.html", **ctx)
    if page == "friends":
        ctx["section"] = "rating" if request.args.get("section") == "rating" else "list"
    if page == "friends" and (game_tab or request.args.get("tab") in ("game", "favorites")):
        game = GameFriends(p)
        ctx.update(game.context(request.args.get("member", "")))
        if ctx.get("game_expired"):
            # Do not replay an expired or foreign member key. Reopen the current roster.
            return redirect(url_for("player.portal", page="friends", tab="game"), 303)
        scores = ctx.pop("game_scores", None)
        if ctx.get("game_key"):
            args = request.args.copy()
            for key in ("dx", "rank_first", "next"):
                args.pop(key, None)
            ctx["friend_params"] = dict(tab="game", member=ctx["game_key"], q=args.get("q", "")[:100] or None,
                                        n=args.get("n", type=int), **record_views.filters(args))
            if scores is not None:
                args["kind"] = "best"
                if ctx["section"] == "rating":
                    args = MultiDict({"kind": "b50"})
                ctx.update(record_views.board(p, args, source=scores), game_loaded=True)
    elif page == "friends":
        friends = store.rows(
            """SELECT IF(f.requester=%s,f.recipient,f.requester),f.accepted,f.recipient=%s,p.account_id
            FROM player_friends f JOIN game_profiles p ON p.profile_id=IF(f.requester=%s,f.recipient,f.requester)
            WHERE f.requester=%s OR f.recipient=%s""",
            (p.id,) * 5,
        )
        ctx["friends"] = []
        ctx["private_friends"] = set()
        for fid, accepted, incoming, owner in friends:
            other = store.profile(owner, fid)
            name, shared_access = service.friend_info(other) if accepted or incoming else (fid, False)
            if accepted and not shared_access:
                ctx["private_friends"].add(fid)
            ctx["friends"].append((fid, name, accepted, incoming))
            if accepted and shared_access and fid == request.args.get("friend"):
                # Both views are limited to the Best 50 shared by accepted friends.
                shared = service.records(other, "b50")
                ctx.update(items=shared, friend=name, friend_id=fid, friend_params={"friend": fid},
                           friend_region=other.region, title=f"{name} · Best 50")
                if ctx["section"] == "rating":
                    ctx.update(record_views.board(other, MultiDict({"kind": "b50"}), source=shared))
    if page == "security":
        ctx.update(dashboard.activity(p))
        ctx["handle"] = store.one("SELECT handle FROM player_logins WHERE account_id=%s", (aid,))[0]
    if page == "settings":
        from modules.user_db import get_user_field

        ctx["game_revision"] = get_user_field(p.uid, "game_revision", "legacy")
        linked = [
            row[0] for row in store.rows(
                "SELECT provider FROM account_identities WHERE account_id=%s ORDER BY linked_at,provider", (aid,)
            )
        ]
        ctx.update(
            has_password=store.one("SELECT password_hash IS NOT NULL FROM player_logins WHERE account_id=%s", (aid,))[0],
            password_error=settings_error if request.form.get("op") == "password" else None,
            mail_error=settings_error if request.form.get("op") != "password" else None,
            edit_mail=edit_mail,
            email=review.bound_email(aid), verification=review.pending(aid), mail_enabled=review.enabled(),
            provider_names=channels.IDENTITY_NAMES,
            identities=linked, qq_bot=channels.configured("qq"),
            available_logins=[
                label for provider, label in channels.PROVIDERS.items()
                if provider not in linked and channels.configured(provider) and provider not in ("discord", "qq")
                and not (provider == "line" and os.getenv("JIETNG_WEB_LINE_LOGIN") == "1")
            ],
        )
    if page == "developer":
        ctx.update(developer=developer, scope_labels=oauth.SCOPES, writes=review.WRITES)
        if developer:
            ctx.update(
                created=created or session.pop("new_client", None),
                apps=store.rows(
                    "SELECT client_id,name,redirect_uri FROM oauth_apps WHERE owner=%s ORDER BY name,client_id", (aid,)
                ),
                reviews=store.rows("""SELECT a.name,r.capability,r.status FROM oauth_reviews r JOIN oauth_apps a
                                      ON r.client_id=a.client_id WHERE a.owner=%s ORDER BY r.changed_at DESC""", (aid,)),
            )
        else:
            ctx.update(application=review.application(aid))
    if page == "apps":
        ctx.update(
            scope_labels=oauth.SCOPES,
            grants=store.rows(
                """SELECT s.grant_id,a.name,s.scope FROM oauth_sessions s JOIN oauth_apps a
            ON a.client_id=s.client_id JOIN game_profiles p ON p.profile_id=s.profile_id
            WHERE p.account_id=%s AND refresh_expires>UNIX_TIMESTAMP()""",
                (aid,),
            ),
        )
    if page in ("records", "friends") and ctx.get("items"):
        from modules.catalog.noteshub import link_records

        link_records(ctx["items"], ctx.get("friend_region", p.region))
    return render_template("player/portal.html", **ctx)


@web.get("/jackets/<filename>")
def cover(filename):
    import re
    from pathlib import Path

    from flask import send_file

    from modules.catalog.noteshub import cover_path, jacket

    base = Path(current_app.static_folder)
    if re.fullmatch(r"[0-9]{6}\.webp", filename):
        path = cover_path(filename)
        if path:
            return send_file(path.resolve(), mimetype="image/webp", max_age=3600)
        return send_file((base / "cover-fallback.svg").resolve(), max_age=300)
    if not re.fullmatch("[0-9a-f]{64}\\.png", filename):
        return "", 404
    path = base / "covers" / filename
    if not path.is_file():
        try:
            path = jacket(filename)
        except (OSError, TypeError, ValueError, KeyError):
            path = None
    path = (path or base / "cover-fallback.svg").resolve()
    return send_file(path, mimetype="image/webp" if path.suffix == ".webp" else None, max_age=3600)


@web.post("/player/language")
def language():
    from modules.platform.locale import set_language

    set_language(request.form.get("language"))
    session.pop("privacy_lang", None)
    return "", 204
