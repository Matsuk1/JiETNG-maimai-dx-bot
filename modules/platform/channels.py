"""Private trust boundary for independently deployed messaging gateways."""

import os
import secrets

from flask import Blueprint, jsonify, request
from pymysql.err import IntegrityError
from werkzeug.security import check_password_hash

from modules import accounts
from modules.dbpool_manager import database_cursor
from modules.i18n import normalize_language
from modules.platform import control, locale, service, store
from modules.platform.store import Invalid
from modules.user_db import get_user_field, update_user_field
from shared.channel_protocol import PLAYER_COMMANDS as COMMANDS

channels = Blueprint("channels", __name__)
PROVIDERS = {"line": "LINE", "wechat": "WeChat", "discord": "Discord", "qq": "QQ"}
IDENTITY_NAMES = {**PROVIDERS, "qq": "QQ Bot"}


def login_ticket(provider, subject, account):
    aid = account.account_id if account else None
    epoch = store.one("SELECT epoch FROM player_logins WHERE account_id=%s", (aid,))[0] if aid else None
    return store.ticket("login", dict(provider=provider, subject=subject, aid=aid, epoch=epoch), 120)


def refresh_menu(uid, provider=None):
    from modules.clients import client_for, current_client
    from modules.user_db import get_user

    client = client_for(provider) if provider else current_client()
    client.account_updated(uid, get_user(uid) or {})


def enter(code):
    with database_cursor(write=True) as (_, cur):
        data = store.consume(cur, "login", code)
    if data["provider"] == "qq":
        raise Invalid("平台身份无效")
    args = data["provider"], data["subject"]
    found = accounts.by_identity(*args)
    if (found.account_id if found else None) != data["aid"]:
        raise Invalid("账号关联已改变，请重新登录")
    if not found and (data["provider"] == "discord" or (
        data["provider"] == "line" and os.getenv("JIETNG_WEB_LINE_LOGIN") == "1"
    )):
        raise Invalid("该登录方式尚未关联账号")
    account = found or accounts.verified_account(*args)
    epoch = store.one("SELECT epoch FROM player_logins WHERE account_id=%s", (account.account_id,))[0]
    if found and epoch != data["epoch"]:
        raise Invalid("请重新获取登录链接")
    if not found:
        update_user_field(account.user_id, "language", preferred(data["provider"], data["subject"], None))
    refresh_menu(account.user_id, data["provider"])
    return account.account_id, epoch


def link(aid, code, *, purpose="link"):
    with database_cursor(write=True) as (_, cur):
        data = store.consume(cur, purpose, code.strip())
        try:
            accounts._link(cur, aid, data["provider"], data["subject"])
        except IntegrityError as exc:
            raise Invalid("该平台已关联账号，不会覆盖已有绑定") from exc

    refresh_menu(store.profile(aid).uid, data["provider"])


def unlink(aid, provider, password, *, epoch):
    if provider not in IDENTITY_NAMES:
        raise Invalid("操作无效")
    with database_cursor(write=True) as (_, cur):
        cur.execute("SELECT password_hash,epoch FROM player_logins WHERE account_id=%s FOR UPDATE", (aid,))
        row = cur.fetchone()
        if not row or row[1] != epoch:
            raise Invalid("账号已改变，请刷新页面后重试")
        if row[0] and not check_password_hash(row[0], password):
            raise Invalid("原密码不正确")
        cur.execute("SELECT 1 FROM account_emails WHERE account_id=%s", (aid,))
        if not cur.fetchone():
            raise Invalid("请先绑定邮箱")
        if not row[0]:
            raise Invalid("请先设置登录密码")
        cur.execute("DELETE FROM account_identities WHERE account_id=%s AND provider=%s", (aid, provider))
        if not cur.rowcount:
            raise Invalid("该平台没有关联账号")
        cur.execute("UPDATE player_logins SET epoch=epoch+1 WHERE account_id=%s", (aid,))
        # Invalidate old browser sessions and login tickets, keeping this verified session.
        return epoch + 1


def preferred(provider, subject, account):
    if account:
        language = get_user_field(account.user_id, "language")
        if language:
            return normalize_language(language)
    row = store.one(
        "SELECT locale FROM channel_locales WHERE identity_hash=%s", (store.digest(provider + ":" + subject),)
    )
    return row[0] if row else "zh"


def respond(provider, subject, text, private=True):
    return execute(provider, subject, text, private)["text"]


def qq_help(private, rules, t):
    policy = control.help_policy(rules, private)
    if not private:
        for name in ("login", "song"):
            rule = rules.get(name, control.DEFAULT)
            if rule["enabled"] and rule["group"]:
                policy[name] = control.help_policy({name: dict(rule, private=True)}, True).get(name, {})
    lines = ["JiETNG"]
    shortcuts = []
    for key, label in (
        ("login", "登录"), ("link", "关联 QQ 机器人"), ("settings", "账号设置"),
        ("bind", "绑定或导入"), ("rebind", "更换绑定"), ("unbind_prompt", "解除绑定"),
        ("profile", "玩家资料"), ("maimai_update", "同步成绩"), ("lang", "Language"),
        ("scores", "成绩摘要"),
        ("recent", "最近"), ("song", "搜索曲名"), ("friend_list", "游戏好友"),
        ("friend_rcd", "好友成绩"), ("ranking", "玩家排名"), ("random_song", "随机选曲"),
        ("song_record", "单曲成绩"), ("song_info", "曲目详情"), ("level_records", "等级成绩"),
        ("level_rank_progress", "达成进度"), ("plate", "姓名框进度"),
        ("version_songs", "版本曲目"), ("level_rank_list", "等级列表"),
        ("search_by_artist", "按曲师查找"), ("search_by_designer", "按谱师查找"),
        ("search_by_bpm", "按 BPM 查找"), ("rc", "Rating 计算"), ("calc_notes", "判定计算"),
        ("score_recognition", "截图识别"), ("ai_score_recognition", "AI 识别"),
        ("crop", "截图裁剪"), ("fix", "手动校正"), ("export", "导出成绩"),
        ("nearby", "附近机厅"), ("status", "服务状态"),
    ):
        rule = policy.get(key, {})
        if rule.get("hidden") or (not private and key == "nearby"):
            continue
        pattern = rule.get("alias", control.COMMANDS[key][1] or "nearby <lat> <lon>")
        if key in ("lang", "ranking", "recent", "score_recognition", "ai_score_recognition"):
            pattern = pattern.replace(" {arg}", "")
        name = rule.get("prefix", "") + pattern.replace("{arg}", "…")
        title = t(label)
        lines.append(f"{name} · {title}")
        if key in ("login", "link", "settings", "maimai_update", "recent", "friend_list", "lang", "status") and "…" not in name:
            shortcuts.append(dict(name=name, label=title, login=key == "login"))
    ranks = []
    for aliases, mode in control.RANK_COMMANDS.items():
        rule = policy.get(mode, {})
        if not rule.get("hidden"):
            name = rule.get("prefix", "") + rule.get("alias", aliases[0]).replace(" {arg}", "")
            ranks.append(name)
    if ranks:
        lines.insert(1, " · ".join(ranks))
        shortcuts.insert(1, dict(name=ranks[0], label=ranks[0].upper()))
    return "\n".join(lines), shortcuts


def execute(provider, subject, text, private=True, *, rules=None):
    if provider not in PROVIDERS or not accounts.valid_subject(provider, subject):
        raise Invalid("平台身份无效")
    cmd, _, arg = text.strip().lstrip("/").partition(" ")
    cmd = cmd.lower()
    if cmd not in COMMANDS:
        cmd = "help"
    account = accounts.by_identity(provider, subject) if private else None
    lang = preferred(provider, subject, account)
    if cmd in ("language", "lang") and private and arg.lower() in locale.OPTIONS:
        lang = arg.lower()
        if account:
            locale.save_preference(account.user_id, lang)
        else:
            store.change(
                """INSERT INTO channel_locales VALUES (%s,%s)
                ON DUPLICATE KEY UPDATE locale=%s""",
                (store.digest(provider + ":" + subject), lang, lang),
            )

    def t(key):
        return locale.translate(key, lang)

    def output(message, **values):
        return dict(
            text=message,
            language=lang,
            command=cmd,
            linked=bool(account),
            origin=service.base_url(),
            **values,
        )

    try:
        if cmd in ("lang", "language"):
            if private and arg.lower() in locale.OPTIONS:
                return output("✓ " + locale.OPTIONS[lang])
            else:
                return output(
                    "\n".join("lang " + code + " · " + name for code, name in locale.OPTIONS.items())
                )
        if cmd == "help" and provider == "qq":
            message, shortcuts = qq_help(private, rules or {}, t)
            return output(message, shortcuts=shortcuts)
        if cmd == "help":
            return output(
                "JiETNG\n"
                + "\n".join(
                    f"{key} · {t(label)}"
                    for key, label in [
                        *([("account", "用 Discord 登录")] if provider == "discord" else
                          [("login", "登录")] if provider == "line" and os.getenv("JIETNG_WEB_LINE_LOGIN") == "1" else
                          [("login", "登录"), ("link", "添加登录方式")]),
                        ("b50", "最佳"),
                        ("recent", "最近"),
                        ("sync", "同步成绩"),
                        ("song", "搜索曲名"),
                        ("bind", "绑定或导入"),
                        ("settings", "设置"),
                    ]
                )
                + "\nlang · Language"
            )
        if cmd == "song":
            if not arg.strip():
                return output(t("请输入 song 和歌名"))
            region = store.profile(account.account_id).region if account else "jp"
            matches = service.songs(region, arg)[:5]
            return output(
                "\n".join(f'{s["title"]} · {s["type"].upper()}  {s["id"]}' for s in matches)
                or t("未找到曲目"),
                songs=matches,
            )
        if provider == "discord" and cmd in ("login", "link", "bind", "settings"):
            url = service.base_url() + "/account/discord"
            if cmd in ("bind", "settings"):
                url += "?to=" + cmd
            note = t("用 Discord 登录")
            return output(note + "\n" + url, url=url, note=note)
        if provider == "qq" and cmd == "login":
            # QQ Bot is a linked client, never a web sign-in credential.
            url = service.base_url() + "/login"
            return output(t("登录") + "\n" + url, url=url, note=t("登录"))
        if not private:
            return output(t("请在私聊中操作"), restricted=True)
        if provider == "line" and os.getenv("JIETNG_WEB_LINE_LOGIN") == "1" and cmd in ("login", "link"):
            url = service.base_url() + "/linebot/liff?action=login"
            note = t("用 LINE 登录")
            return output(note + "\n" + url, url=url, note=note)
        if cmd in ("login", "link"):
            store.limit("ticket:" + provider + ":" + subject, 5, 120)
        if cmd == "login":
            token = login_ticket(provider, subject, account)
            url = (
                service.base_url()
                + "/enter?lang="
                + lang
                + "#"
                + token
            )
            note = t("本人登录，2 分钟内有效，请勿转发。") + (
                " " + t("继续会创建新账号，已有账号请改用 link。") if not account else ""
            )
            return output(note + "\n" + url, url=url, note=note)
        if cmd == "link" and provider == "qq":
            if account:
                return output(t("QQ 机器人已关联，若需更换，请先在官网账号设置中解除关联。"))
            ticket = store.ticket("qq-link", {"subject": subject}, 900)
            url = service.base_url() + "/account/qq/link?lang=" + lang + "#" + ticket
            note = t("仅限本人打开，请勿转发。")
            label = t("关联 QQ 机器人")
            return output(label + "\n" + note + "\n" + url, url=url, note=note, label=label)
        if cmd == "link":
            if account:
                return output(t("已关联账号，请发送 login 登录"))
            code = store.ticket("link", dict(provider=provider, subject=subject))
            note = t("请在 3 分钟内到本人账号的「账号设置 → 添加登录方式」输入关联码。请勿转发。")
            return output(note + "\n" + code, code=code, note=note)
        if cmd in ("bind","settings"):
            url=service.base_url()+"/player/"+cmd
            note=t("账号设置" if cmd=="settings" else "更换绑定" if account and service.summary(store.profile(account.account_id))["syncable"] else "绑定或导入")
            return output(note+"\n"+url,url=url,note=note)
        if not account:
            if provider in ("line", "discord"):
                return execute(provider, subject, "login")
            if provider == "qq":
                return output(t("关联 QQ 机器人") + " · /link")
            return output(t("已有 JiETNG 账号请发送 link，首次使用请发送 login"))
        aid = account.account_id
        p = store.profile(aid)
        info = service.sync(p) if cmd == "sync" else service.summary(p)
        if info["name"] == "主档案":
            info["name"] = t("主档案")
        if info["label"] == "主档案":
            info["label"] = t("主档案")
        summary = f'{info["name"]} · {p.region.upper()}  /  Rating {info["rating"] or "—"}'
        if cmd in ("b50", "recent", "scores"):
            rows = service.records(p, "recent" if cmd == "recent" else "b50")[:50]
            lines = [
                f'{i}. {r["name"][:42]} [{r["difficulty"][:3]}] {r["score"]} +{r["ra"]}'
                for i, r in enumerate(rows, 1)
            ]
            start = (
                (int(arg) - 1) * 5
                if arg.isascii() and arg.isdecimal() and 1 <= len(arg) <= 2 and 1 <= int(arg) <= 10
                else 0
            )
            return output(
                summary + "\n" + ("\n".join(lines) or t("请先同步成绩")),
                profile=info,
                records=rows[start : start + 5],
                offset=start,
                total=len(rows),
            )
        return output(summary + "\n" + (info["updated"] or t("尚未同步")), profile=info)
    except Invalid as exc:
        return output(t(str(exc)), failed=True)


def _provider_key(provider):
    key = os.getenv("JIETNG_" + provider.upper() + "_KEY", "") if provider in PROVIDERS else ""
    return key if len(key) >= 32 else ""


def configured(provider):
    return bool(_provider_key(provider))


def connected_providers():
    return {key: name for key, name in PROVIDERS.items() if configured(key)}


def authorized(provider):
    key = _provider_key(provider)
    return bool(key) and secrets.compare_digest(
        request.headers.get("Authorization", "").encode(), ("Bearer " + key).encode()
    )


@channels.post("/internal/v3/channels/<provider>")
def message(provider):
    if not authorized(provider):
        return jsonify(error="unauthorized"), 401
    body = request.get_json(silent=True)
    if (
        not isinstance(body, dict)
        or not all(isinstance(body.get(k), str) for k in ("subject", "text"))
        or len(body["text"]) > 512
    ):
        return jsonify(error="invalid_request"), 400
    try:
        text = body["text"]
        dashboard = control.active()
        if dashboard:
            language = preferred(provider, body["subject"], accounts.by_identity(provider, body["subject"]))
            rules = control.config(provider)[1]
            decision = control.match(
                rules, body, language, player=True, provider=provider
            )
            control.record(provider, body, decision.name)
            if not decision.allowed:
                return jsonify(language=language, text="", suppressed=True)
            if decision.reply:
                control.record(provider, dict(body, text=decision.reply), decision.name, out=True)
                return jsonify(language=language, text=decision.reply)
            text = "lang" if decision.name == "refreshmenu" else decision.text
        options = {"rules": rules} if provider == "qq" and dashboard else {}
        reply = execute(provider, body["subject"], text, body.get("private") is True, **options)
        if dashboard:
            if provider == "line" and reply.get("command") == "help":
                reply["help_policy"] = control.help_policy(rules, body.get("private") is True)
            control.record(provider, dict(body, text=reply["text"]), decision.name, out=True)
        if body.get("private") is True:
            from modules.event_tracker import track_event

            account = accounts.by_identity(provider, body["subject"])
            if account and body.get("refresh_menu") is True:
                refresh_menu(account.user_id, provider)
            track_event(
                "channel_command",
                user_id=account.user_id if account else None,
                metadata={"provider": provider, "type": "player", "command": reply.get("command")},
            )
    except Invalid as exc:
        reply = {"text": str(exc)}
    return jsonify(reply), 200, {"Cache-Control": "no-store"}
