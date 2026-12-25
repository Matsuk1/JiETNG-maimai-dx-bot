"""Provider policy and a short-lived, redacted inbox for the core console."""

import json
import logging
import os
import re
from dataclasses import dataclass
from urllib.parse import urlsplit
from uuid import uuid4

from modules.commands.command_config import RANK_COMMANDS
from modules.commands.command_help import HELP_INDEX_WORDS, detect_missing_param_help_key
from modules.commands.mention_parser import clean_message_text
from modules.dbpool_manager import database_cursor
from modules.platform import store
from shared.channel_protocol import chat_command, discord_public

logger = logging.getLogger(__name__)

# Templates are literal, not regexes. Arguments are rechecked by the real dispatcher.
COMMANDS = {
    "help": ("使用帮助", "help"),
    "bind": ("绑定账号", "bind"),
    "settings": ("账号设置", "settings"),
    "maimai_update": ("同步成绩", "update"),
    "friend_list": ("游戏好友", "friends"),
    "friend_rcd": ("好友成绩", "friend-rcd {arg}"),
    "song_record": ("单曲成绩", "record {arg}"),
    "level_records": ("等级成绩", "records {arg}"),
    "level_rank_progress": ("达成进度", "prog {arg}"),
    "song_info": ("曲目详情", "info {arg}"),
    "plate": ("姓名框进度", "plate {arg}"),
    "version_songs": ("版本曲目", "ver {arg}"),
    "level_rank_list": ("等级列表", "lv {arg}"),
    "random_song": ("随机选曲", "random {arg}"),
    "ranking": ("排名", "rank {arg}"),
    "search_by_artist": ("按曲师查找", "artist {arg}"),
    "search_by_designer": ("按谱师查找", "designer {arg}"),
    "search_by_bpm": ("按 BPM 查找", "bpm {arg}"),
    "rc": ("Rating 计算", "rc {arg}"),
    "calc_notes": ("判定计算", "calc {arg}"),
    "export": ("导出成绩", "export {arg}"),
    "status": ("服务状态", "status"),
    "score_recognition": ("截图识别", "ocr {arg}"),
    "crop": ("截图裁剪", "crop"),
    "fix": ("手动校正", "fix-ocr {arg}"),
    "nearby": ("附近机厅", ""),
    "notice": ("最新公告", "notice"),
    "vote": ("公告投票", ""),
    "song": ("曲库搜索", "song {arg}"),
    "recent": ("最近成绩", "recent {arg}"),
    "refreshmenu": ("刷新菜单", "refreshmenu"),
    **{mode: (aliases[0].upper(), aliases[0] + " {arg}") for aliases, mode in RANK_COMMANDS.items()},
}
RANKS = {alias: mode for aliases, mode in RANK_COMMANDS.items() for alias in aliases}
PLAYER = {"bind", "settings", "song", "recent", "help"}
DEFAULT = dict(
    enabled=True,
    private=True,
    group=True,
    mention=False,
    prefix="",
    builtin=True,
    aliases=[],
    cooldown=0,
    help={},
)
LANGS = ("zh", "zh-tw", "ja", "ko", "en")


def active():
    return os.getenv("JIETNG_DASHBOARD") == "1"


def config(provider):
    row = store.one("SELECT revision, rules FROM channel_rules WHERE provider=%s", (provider,))
    if not row:
        return "", {}
    return row[0], {key: rule for key, rule in json.loads(row[1]).items() if key in COMMANDS}


def save(provider, revision, updates):
    from modules.platform.channels import PROVIDERS

    if not isinstance(provider, str) or provider not in PROVIDERS or not isinstance(updates, dict):
        raise store.Invalid("平台无效")
    seen = set()
    valid = {}
    for name, value in updates.items():
        if name not in COMMANDS or not isinstance(value, dict) or value.keys() - DEFAULT.keys():
            raise store.Invalid("命令无效")
        rule = DEFAULT | value
        for key in ("enabled", "private", "group", "mention", "builtin"):
            if type(rule[key]) is not bool:
                raise store.Invalid("开关无效")
        if type(rule["cooldown"]) is not int or not 0 <= rule["cooldown"] <= 3600:
            raise store.Invalid("冷却时间超出范围")
        if not isinstance(rule["prefix"], str) or not re.fullmatch(r"[^\s{}]{0,8}", rule["prefix"]):
            raise store.Invalid("前缀无效")
        aliases = rule["aliases"]
        if not isinstance(aliases, list) or len(aliases) > 12 or (aliases and not COMMANDS[name][1]):
            raise store.Invalid("每条命令最多 12 种触发方式")
        for alias in aliases:
            if not isinstance(alias, str) or not 1 <= len(alias) <= 64 or not alias.isprintable():
                raise store.Invalid("触发词格式无效")
            literal = alias.replace("{arg}", "")
            if (
                not literal.strip()
                or "{" in literal
                or "}" in literal
                or alias.count("{arg}") > 1
                or ("{arg}" in alias and "{arg}" not in COMMANDS[name][1])
            ):
                raise store.Invalid("触发词须包含固定文字，可使用一次 {arg}")
            signature = (rule["prefix"] + alias).casefold()
            if signature in seen:
                raise store.Invalid("存在重复触发词")
            seen.add(signature)
        if not isinstance(rule["help"], dict) or any(
            lang not in LANGS or not isinstance(msg, str) or len(msg) > 1600
            for lang, msg in rule["help"].items()
        ):
            raise store.Invalid("帮助内容无效")
        if rule != DEFAULT:
            valid[name] = rule
    with database_cursor(write=True) as (_, cur):
        cur.execute("INSERT IGNORE INTO channel_rules VALUES (%s,'',JSON_OBJECT())", (provider,))
        cur.execute("SELECT revision FROM channel_rules WHERE provider=%s FOR UPDATE", (provider,))
        if cur.fetchone()[0] != revision:
            raise store.Invalid("设置已被其他管理员更新，请刷新")
        cur.execute(
            "UPDATE channel_rules SET revision=%s,rules=%s WHERE provider=%s",
            (str(uuid4()), json.dumps(valid, ensure_ascii=False), provider),
        )


def identify(text, player=False):
    from modules.commands.dispatch import _detect_command_help_key
    from modules.commands.registry import CORE_COMMANDS

    word = text.lower().split(" ", 1)[0]
    if text.lower() in HELP_INDEX_WORDS:
        return "help", True
    if word == "help" and " " in text:
        return _detect_command_help_key(text.split(" ", 1)[1]) or "help", True
    if text.lower().endswith("-help"):
        base = text[:-5].strip()
        topic = RANKS.get(base.lower().split(" ", 1)[0]) or (
            base.lower() if base.lower() in COMMANDS else _detect_command_help_key(base)
        )
        return topic or "help", True
    if word in RANKS:
        return RANKS[word], False
    special = {
        "ocr": "score_recognition",
        "fix-ocr": "fix",
        "crop": "crop",
        "sync": "maimai_update",
        "home": "refreshmenu",
        "menu": "refreshmenu",
    }
    if word in special:
        return special[word], False
    if player and word in COMMANDS:
        return word, word == "help"
    for command in CORE_COMMANDS:
        if command.try_match(text) is not None:
            return command.name, False
    help_key = detect_missing_param_help_key(text)
    return help_key or (word if word in PLAYER else ""), bool(help_key)


@dataclass
class Match:
    name: str
    text: str
    allowed: bool = True
    reply: str = ""
    custom: bool = False


def ephemeral(provider, data):
    # Only the authenticated Discord adapter can guarantee a private channel response.
    return provider == "discord" and data.get("ephemeral") is True


def match(rules, data, language, *, player=False, provider="", preview=False):
    original = data.get("text", "") if isinstance(data.get("text"), str) else ""
    trigger = data.get("trigger")
    text = clean_message_text(trigger if isinstance(trigger, str) else original)[0]
    scope = data.get("scope", "user" if data.get("private") is True else "group")
    action = (
        data.get("action")
        if isinstance(data.get("action"), dict) and data.get("operation") == "action"
        else {}
    )
    button = action.get("name")
    is_help = button == "help"
    custom = False
    if button:
        name = {
            "calculate": "calc_notes",
            "record": "song_record",
            "song": "song_info",
            "vote": "vote",
            "help": action.get("topic", "help"),
        }.get(button, "")
    elif data.get("operation") == "nearby":
        name = "nearby"
    else:
        name, is_help = identify(
            chat_command((original if player else text).removeprefix("/").strip()), player
        )
        for key, rule in rules.items():
            prefix = rule["prefix"]
            if not text.startswith(prefix):
                continue
            candidate = text[len(prefix) :].strip()
            for alias in rule["aliases"]:
                pattern = re.escape(alias).replace(r"\{arg\}", "(.+?)")
                m = re.fullmatch(pattern, candidate, re.I)
                if not m:
                    continue
                arg = m[1] if m.groups() else ""
                translated = COMMANDS[key][1].replace("{arg}", arg).strip()
                actual, helped = identify(translated, key in PLAYER)
                if actual != key:
                    return Match(key, original, False)
                name, is_help, original, custom = key, helped, translated, True
                break
            if custom:
                break
            if prefix and rule["builtin"]:
                actual, helped = identify(chat_command(candidate), player)
                if actual == key:
                    name, is_help, original, custom = (
                        key,
                        helped,
                        text[len(prefix) :].strip(),
                        True,
                    )
                    break
    name = {"help_index": "help", "b_records": "best50"}.get(name, name)
    # A dashboard alias must never turn a public query into an account operation.
    if provider == "discord" and data.get("public_only") and (
        (button and not is_help) or (not button and not discord_public(original))
    ):
        return Match(name, original, False)
    rule = rules.get(name, DEFAULT)
    allowed = rule["enabled"] and rule["private" if scope == "user" else "group"]
    if scope != "user" and rule["mention"] and not data.get("mentioned"):
        allowed = False
    # The web challenge always copies the canonical reply. It cannot start a
    # binding and still requires the group, mention and enabled policies above.
    confirming = (provider == "qq" and player and scope == "group" and name == "bind"
                  and re.fullmatch(r"bind [0-9a-f]{10}", original, re.I))
    if not (button or custom or confirming or data.get("operation") == "nearby") and (
        rule["prefix"] or not rule["builtin"]
    ):
        allowed = False
    if is_help and name != "help":
        general = rules.get("help", DEFAULT)
        allowed = allowed and general["enabled"] and general["private" if scope == "user" else "group"]
    if allowed and rule["cooldown"] and not preview and not confirming:
        try:
            store.limit(f"cmd:{provider}:{name}:{data['subject']}", 1, rule["cooldown"])
        except store.TooMany:
            allowed = False
    if (
        provider in {"discord", "qq"}
        and scope != "user"
        and name in {"settings", "bind", "export"}
        and not ephemeral(provider, data)
        # Only the player gateway builds group-safe account actions.
        and not (name in {"bind", "settings"} and (player or custom))
    ):
        from modules.platform.locale import translate

        return Match(name, original, allowed, translate("请在私聊中操作", language) if allowed else "")
    msg = rule["help"].get(language) or rule["help"].get("zh", "") if is_help else ""
    return Match(name, original, allowed, msg, custom)


def help_policy(rules, private):
    """Expose only the effective public trigger, never the operator's full rule."""
    result = {}
    if not private:
        for key in ("friend_rcd", "recent", "song", "refreshmenu",
                    "bind", "export"):
            result[key] = {"hidden": True}
    for key, rule in rules.items():
        if key in result or key not in COMMANDS:
            continue
        if not rule["enabled"] or not rule["private" if private else "group"]:
            result[key] = {"hidden": True}
        elif not rule["builtin"]:
            if rule["aliases"]:
                result[key] = dict(prefix=rule["prefix"], alias=rule["aliases"][0])
            else:
                result[key] = {"hidden": True}
        elif rule["prefix"]:
            result[key] = {"prefix": rule["prefix"]}
    return result


def redact(text):
    text = str(text or "")
    if re.search(
        r"(?i)(?:password|passwd|authorization|bearer|token|secret|验证码|密码|密碼|パスワード|비밀번호|绑定码|关联码|/enter[?#]|/account/|(?:^|\s)\d{6}(?:$|\s)|[a-z0-9_-]{30,})",
        text,
    ):
        return "[敏感内容已隐藏]"
    return re.sub(r"https?://[^\s]+", "[链接]", text)[:5000]


def avatar(url):
    if not isinstance(url, str) or len(url) > 1024:
        return ""
    try:
        parsed = urlsplit(url)
        host = parsed.hostname or ""
    except ValueError:
        return ""
    return (
        url
        if parsed.scheme == "https"
        and host.endswith(
            (
                ".line-scdn.net",
                ".line.me",
                ".qlogo.cn",
                ".qpic.cn",
                ".qq.com",
                ".discordapp.com",
                ".discordapp.net",
            )
        )
        and not parsed.username
        else ""
    )


def chat_key(provider, scope, chat):
    return store.digest(json.dumps([provider, scope, chat]))


def record(provider, data, command="", *, out=False):
    """Never store channel credentials, identifiers, original attachments or coordinates."""
    scope = data.get("scope", "user" if data.get("private") is True else "group")
    chat = data["subject"] if scope == "user" else data.get("conversation")
    if not chat or scope not in ("user", "group", "room"):
        return
    key = chat_key(provider, scope, chat)
    details = data.get("display") or {}
    if not isinstance(details, dict):
        details = {}
    author = (
        redact(details.get("sender"))[:80] or "用户 " + store.digest(provider + ":" + data["subject"])[:6]
    )
    title = author if scope == "user" else redact(details.get("title"))[:80] or "群聊 " + key[:6]
    icon = avatar(details.get("avatar"))
    picture = icon if scope == "user" else avatar(details.get("picture"))
    text = redact(data.get("text") or "[" + str(command or "消息") + "]")
    if command == "bind" or out and command in ("login", "link", "bind", "settings", "rebind", "unbind_prompt"):
        text = "[账号操作]"
    mid = data.get("message_id")
    try:
        with database_cursor(write=True) as (_, cur):
            cur.execute(
                """INSERT INTO channel_messages
             (provider,chat,scope,title,picture,sender,avatar,outgoing,body,command_name,external_hash,created)
             VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,UNIX_TIMESTAMP())""",
                (
                    provider,
                    key,
                    scope,
                    title,
                    picture,
                    "JiETNG" if out else author,
                    "" if out else icon,
                    out,
                    text,
                    command[:64],
                    store.digest(("discord:" if provider == "discord" else key) + str(mid))
                    if mid and not out
                    else None,
                ),
            )
            return cur.lastrowid
    except Exception:
        logger.warning("Could not store a redacted chat event for %s", provider)


def outgoing(provider, data, command, items):
    if not items:
        return
    parts = []
    for item in items:
        if isinstance(item, dict):
            parts.append(item.get("text") or item.get("title") or "[" + str(item.get("type", "消息")) + "]")
    if parts:
        mid = record(provider, dict(data, text="\n".join(map(str, parts))), command, out=True)
        if mid and command not in ("login", "link", "bind", "settings", "rebind", "unbind_prompt"):
            from modules.platform import chat_images

            images = [item for item in items if isinstance(item, dict) and item.get("type") == "image"]
            for slot, image in enumerate(images[:5]):
                chat_images.enqueue(mid, slot, chat_images.take(image.get("url")))
