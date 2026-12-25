"""Private trust boundary for independently deployed messaging gateways."""

import json
import os
import re
import secrets

from flask import Blueprint, jsonify, request
from pymysql.err import IntegrityError
from werkzeug.security import check_password_hash

from modules import accounts
from modules.dbpool_manager import database_cursor
from modules.i18n import language_catalog, normalize_language
from modules.platform import control, locale, service, store
from modules.platform.store import Invalid
from modules.user_db import get_user_field, update_user_field
from shared.channel_protocol import ACCOUNT_ALIASES, CHAT_COMMANDS, PLAYER_COMMANDS as COMMANDS, short_name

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


def chat_help(private, rules, t, lang, *, provider=None):
    policy = control.help_policy(rules, private)
    if not private:
        public = ("song", "bind") if provider in ("discord", "qq") else ("song",)
        for name in public:
            rule = rules.get(name, control.DEFAULT)
            if rule["enabled"] and rule["group"]:
                policy[name] = control.help_policy({name: dict(rule, private=True)}, True).get(name, {})
    from shared.chat_guide import group_commands, guide_text

    entries = {}
    for name, key, argument, label in CHAT_COMMANDS:
        rule = policy.get(key, {})
        if rule.get("hidden") or key == "help":
            continue
        pattern = rule.get("alias", short_name(name) + " {arg}")
        trigger = rule.get("prefix", "") + pattern.replace("{arg}", argument).strip()
        entries[name] = dict(name=trigger, label=t(label), command=name,
                             custom=bool(rule.get("alias") or rule.get("prefix")))
    groups = group_commands(entries, lang)
    order = ("update", "b50", "recent", "friends", "notice", "random", "bind", "settings")
    shortcuts = [entries[k] for k in order if k in entries and (k != "random" or not entries[k]["custom"])]
    shortcuts = [dict(item, name=short_name("random")) if item["command"] == "random" else item for item in shortcuts]
    return guide_text(groups, lang), shortcuts, groups


def qq_confirmation_key(subject, chat, code):
    return "qq-confirm:" + json.dumps([subject, chat, code.lower()])


def prepare_qq_confirmation(aid, ticket):
    """A group URL can initiate a request but cannot link an identity."""
    with database_cursor(write=True) as (_, cur):
        data = store.consume(cur, "qq-group-connect", ticket)
        code = secrets.token_hex(5)
        key = qq_confirmation_key(data["subject"], data["chat"], code)
        cur.execute("SELECT epoch FROM player_logins WHERE account_id=%s FOR UPDATE", (aid,))
        epoch = cur.fetchone()[0]
        cur.execute(
            "INSERT INTO player_tickets VALUES (%s,'qq-confirm',%s,UNIX_TIMESTAMP()+300)",
            (store.digest(key), json.dumps(dict(aid=aid, epoch=epoch))),
        )
    return "bind " + code


def confirm_qq_link(subject, chat, code):
    with database_cursor(write=True) as (_, cur):
        data = store.consume(cur, "qq-confirm", qq_confirmation_key(subject, chat, code))
        cur.execute("SELECT epoch FROM player_logins WHERE account_id=%s FOR UPDATE", (data["aid"],))
        if cur.fetchone() != (data["epoch"],):
            raise Invalid("账号关联已改变，请重新登录")
        try:
            accounts._link(cur, data["aid"], "qq", subject)
        except IntegrityError as exc:
            raise Invalid("该平台已关联账号，不会覆盖已有绑定") from exc


def execute(provider, subject, text, private=True, *, rules=None, conversation=None):
    if provider not in PROVIDERS or not accounts.valid_subject(provider, subject):
        raise Invalid("平台身份无效")
    cmd, _, arg = text.strip().lstrip("/").partition(" ")
    cmd = ACCOUNT_ALIASES.get(cmd.lower(), cmd.lower())
    if cmd not in COMMANDS:
        cmd = "help"
    discord_group_bind = provider == "discord" and not private and cmd == "bind"
    qq_group_bind = provider == "qq" and not private and cmd == "bind" and bool(conversation)
    account = accounts.by_identity(provider, subject) if private or discord_group_bind or qq_group_bind else None
    if account and cmd == "bind" and not qq_group_bind and get_user_field(account.user_id, "sega_id"):
        cmd = "settings"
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

    def missing_binding():
        message = (language_catalog("messages.segaid_error_text")[lang] if account
                   else t("请先关联 JiETNG 账号。"))
        if control.help_policy(rules or {}, True).get("bind", {}).get("hidden"):
            return output(message, failed=True)
        action = execute(provider, subject, "bind", rules=rules)
        if action.get("url"):
            action["prompt"] = message
            action["text"] = message + "\n" + action["text"]
        return action

    try:
        if cmd in ("lang", "language"):
            if private and arg.lower() in locale.OPTIONS:
                return output("✓ " + locale.OPTIONS[lang])
            else:
                return output(
                    "\n".join("lang " + code + " · " + name for code, name in locale.OPTIONS.items())
                )
        if cmd == "help":
            message, shortcuts, groups = chat_help(private, rules or {}, t, lang, provider=provider)
            return output(message, shortcuts=shortcuts, groups=groups)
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
        if provider == "discord" and cmd in ("bind", "settings"):
            url = service.base_url() + "/account/discord?to=" + cmd
            note = t("账号设置" if cmd == "settings" else "绑定账号")
            if discord_group_bind:
                # Never send an authorization URL through the generic text fallback.
                return output("/bind", discord_bind=dict(label=t("绑定账号"), note=note, url=url))
            return output(note + "\n" + url, url=url, note=note)
        if qq_group_bind:
            if not isinstance(conversation, str) or not re.fullmatch(r"[\w-]{1,191}", conversation):
                raise Invalid("平台身份无效")
            store.limit("qq-bind:" + subject, 8, 120)
            if arg:
                confirm_qq_link(subject, conversation, arg.strip())
                return output(t("QQ 机器人已关联。"))
            has_game = account and get_user_field(account.user_id, "sega_id")
            url = service.base_url() + ("/player/settings" if has_game else "/player/bind")
            if not account:
                ticket = store.ticket("qq-group", dict(subject=subject, chat=conversation), 900)
                url = service.base_url() + "/account/qq/link?lang=" + lang + "&group=1#" + ticket
            label = t("账号设置" if has_game else "绑定账号")
            return output(t("当前会话不支持按钮，请在私聊中发送 bind。"), qq_bind=dict(label=label, url=url))
        if not private:
            return output(t("请在私聊中操作"), restricted=True)
        if cmd == "bind" and not account:
            store.limit("ticket:" + provider + ":" + subject, 5, 120)
        if cmd == "bind" and provider == "qq" and not account:
            ticket = store.ticket("qq-link", {"subject": subject}, 900)
            url = service.base_url() + "/account/qq/link?lang=" + lang + "#" + ticket
            note = t("仅限本人打开，请勿转发。")
            label = t("绑定账号")
            return output(label + "\n" + note + "\n" + url, url=url, note=note, label=label)
        if cmd == "bind" and not account and (
            provider == "wechat" or (provider == "line" and os.getenv("JIETNG_WEB_LINE_LOGIN") != "1")
        ):
            code = store.ticket("link", dict(provider=provider, subject=subject))
            note = t("请在 3 分钟内到本人账号的「账号设置 → 添加登录方式」输入关联码。请勿转发。")
            return output(note + "\n" + code, code=code, note=note)
        if cmd in ("bind", "settings"):
            url = service.base_url() + "/player/" + cmd
            note = t("账号设置" if cmd == "settings" else "绑定账号")
            return output(note + "\n" + url, url=url, note=note)
        if not account:
            return missing_binding()
        aid = account.account_id
        p = store.profile(aid)
        info = service.summary(p)
        if not info.get("bound", True) and not info.get("updated") and not info.get("rating"):
            return missing_binding()
        if cmd == "sync":
            info = service.sync(p)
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
        options = {"rules": rules} if dashboard else {}
        if provider == "qq" and body.get("private") is not True:
            options["conversation"] = body.get("conversation")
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
