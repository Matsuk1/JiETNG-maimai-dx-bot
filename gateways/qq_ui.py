"""QQ keyboards are optional. Every action also has a plain-text equivalent."""

from urllib.parse import urlsplit

from shared.chat_guide import command_link, label as guide_label
from shared.score_rules import JUDGEMENT_ROWS, JUDGEMENT_VALUES

from . import plain
from .cards.judgement import build_fix_command

PRIVATE_ONLY = {
    "zh": "请在私聊中操作。", "zh-tw": "請在私訊中操作。", "en": "Please use a private chat.",
    "ja": "個別チャットで操作してください。", "ko": "개인 채팅에서 이용해 주세요.",
}

COPY = {
    "zh": ("账号设置", "绑定账号", "下一页", "上一页", "使用指南"),
    "zh-tw": ("帳號設定", "綁定帳號", "下一頁", "上一頁", "使用指南"),
    "en": ("Settings", "Link account", "Next", "Previous", "Guide"),
    "ja": ("アカウント設定", "アカウント連携", "次へ", "前へ", "使い方"),
    "ko": ("계정 설정", "계정 연동", "다음", "이전", "도움말"),
}


def button(label, data, *, url=False, owner=None, draft=False):
    return {
        "render_data": {"label": label[:20], "visited_label": label[:20], "style": 1 if url else 0},
        "action": dict(
            type=0 if url else 2, data=data, enter=not (url or draft), unsupport_tips="QQ",
            permission={"type": 0, "specify_user_ids": [owner]} if owner else {"type": 2},
        ),
    }


def link(reply, url, label, private):
    if not isinstance(url, str):
        return
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname:
        return
    if not private:
        return
    reply.update(buttons=[[button(label, url, url=True)]], heading="JiETNG")


def command_guide(lang):
    title, url = command_link(lang)
    return dict(text=f"{title}\n{url}", heading="JiETNG", images=[],
                buttons=[[button(title, url, url=True)]])


def player(data, private, subject=None):
    if data.get("suppressed"):
        return {"text": "", "images": []}
    if data.get("command") == "help":
        return command_guide(data["language"])
    text = data.get("text", "")
    reply = {"text": text, "images": []}
    if not text or data.get("failed"):
        return reply
    labels = COPY.get(data.get("language"), COPY["zh"])
    command = data.get("command")
    hint = guide_label("settings_hint" if command == "settings" or data.get("linked") else "qq_bind",
                       data.get("language", "zh"))
    if binding := data.get("qq_bind"):
        # Never copy a group action URL into the markdown body or plain fallback.
        url = binding["url"]
        origin = data["origin"]
        if (not private and subject and origin.startswith("https://")
                and (url in (origin + "/player/settings", origin + "/player/bind")
                     or url.startswith(origin + "/account/qq/link?lang=") and "&group=1#" in url)):
            reply["buttons"] = [[button(binding["label"], url, url=True, owner=subject)]]
            reply["heading"] = data.get("prompt") or hint
    elif (not private and subject and command == "settings"
          and data.get("origin", "").startswith("https://")
          and data.get("url") == data["origin"] + "/player/settings"):
        reply["buttons"] = [[button(labels[0], data["url"], url=True, owner=subject)]]
        reply["heading"] = hint
        reply["text"] = labels[0] + "\n" + data["url"]
    elif data.get("url"):
        if not private:
            return {"text": "", "images": []}
        label = data.get("label") or labels[0 if command == "settings" else 1]
        link(reply, data["url"], label, private)
        reply["heading"] = data.get("prompt") or (
            hint if command in {"bind", "settings"}
            else data.get("note") or label
        )
    elif data.get("songs"):
        reply["heading"] = guide_label("songs", data.get("language", "zh"))
        reply["buttons"] = [[button(s["title"], "search-song " + s["id"])] for s in data["songs"][:5]]
        reply["text"] = "\n".join(f"{s['title']} · /search-song {s['id']}" for s in data["songs"][:5])
    elif data.get("total"):
        if not data["records"]:
            reply["text"] = text.splitlines()[0] + "\n/" + command + " 1"
            reply["heading"] = text.splitlines()[0]
            reply["buttons"] = [[button("1", command + " 1")]]
            return reply
        offset = data["offset"]
        lines = text.splitlines()
        visible = lines[1 + offset : 6 + offset]
        steps = []
        for start, label in ((offset - 5, labels[3]), (offset + 5, labels[2])):
            if 0 <= start < data["total"]:
                steps.append(button(label, f"{command} {start // 5 + 1}"))
        if steps:
            reply["heading"] = "\n".join([lines[0], *visible])
            reply["buttons"] = [steps]
            visible.append(" · ".join("/" + b["action"]["data"] for b in steps))
        reply["text"] = "\n".join([lines[0], *visible])
    return reply


def recognition(row):
    validation = row.get("validation") or {}
    calc = validation.get("achievement_calc") or {}
    checked = (
        validation.get("song_id")
        and calc.get("complete")
        and calc.get("consistent")
        and not validation.get("uncertain_cells")
    )
    parsed = (row.get("raw_parsed") if not checked else None) or row.get("parsed") or {}
    title = parsed.get("title") or (validation.get("title") if checked else None) or "—"
    achievement = parsed.get("achievement")
    score = f"{achievement:.4f}%" if isinstance(achievement, (int, float)) else "—"
    lines = [f"{title} · {score}"]
    if checked:
        lines.append(
            " · ".join(
                str(validation[k]) for k in ("type", "difficulty", "internal_level") if validation.get(k)
            )
        )
    judgement = parsed.get("sub_judgement") or {}
    if judgement:
        lines.append("CP / PERFECT / GREAT / GOOD / MISS")
        for name in JUDGEMENT_ROWS:
            counts = judgement.get(name) or {}
            lines.append(
                name.upper() + "  " + " / ".join(str(counts.get(field, "—")) for field in JUDGEMENT_VALUES)
            )
        if not checked:
            lines.append("⚠\n" + build_fix_command(judgement, title, achievement))
    return "\n".join(lines)


def shortcuts(item, lang="zh"):
    kind = item["type"]
    if kind in ("songs", "search"):
        mode = "record" if item.get("mode") == "record" else "song"
        suffix = "&id_use=" + item["target_profile"] if item.get("target_profile") else ""
        for song in item["items"]:
            chart = song.get("type", "").upper()
            title = (chart + " · " if chart else "") + song["title"]
            yield [button(title, f"search-{mode} {song['id']}{suffix}")]
    elif kind == "friends":
        for friend in item["items"]:
            title = f'{friend["name"][:12]} · {friend["rating"]}'
            yield [button(title, f'fr {friend["friend_id"]}', draft=True)]
        page, pages = item.get("page", 1), item.get("pages", 1)
        labels = COPY.get(lang, COPY["en"])
        nav = [button(labels[k], f"friends {p}") for k, p in ((3, page-1), (2, page+1)) if 1 <= p <= pages]
        if nav:
            yield nav
    elif kind == "image" and item.get("song_id"):
        sid = item["song_id"]
        action = item["action"]["name"]
        yield [button(action, f"search-{action} {sid}"), button("calc", "calc-song " + sid)]
    elif kind == "notice":
        notice = item["notice"]
        row = []
        if action := plain.notice_action(notice, lang):
            title, value = action
            is_url = notice["button"]["type"] == "uri"
            if is_url or value in ("help", "notice"):
                row.append(button(title, value, url=is_url))
        if notice.get("voting_enabled"):
            row.extend(button(guide_label(vote, lang), f"vote {notice['id']} {vote}")
                       for vote in ("support", "oppose"))
        if row:
            yield row


def results(data, private, subject=None):
    if data.get("player"):
        return player(data["player"], private, subject)
    if not private and any(
        item["type"] in {"account", "profile", "export"} for item in data["messages"]
    ):
        return {"text": PRIVATE_ONLY.get(data.get("language"), PRIVATE_ONLY["zh"]), "images": []}
    messages = data["messages"]
    # A notice must never displace a friend button or expose the fallback list.
    friend_page = next((m for m in messages if m["type"] == "friends"), None)
    if friend_page and len(messages) > 1:
        rest = [m for m in messages if m is not friend_page]
        page = results(dict(data, messages=[friend_page]), private, subject)
        page["following"] = results(dict(data, messages=rest), private, subject)
        return page
    if len(messages) == 1 and messages[0].get("topic") == "help_index":
        return command_guide(data["language"])
    reply = {
        "images": [m["url"] for m in messages if m["type"] == "image"],
        "text": "\n\n".join(
            "\n\n".join(recognition(row) for row in m["items"])
            if m["type"] == "recognition"
            else plain.describe(m, data["language"])
            for m in messages
        ),
    }
    if len(messages) == 1:
        item = messages[0]
        if item["type"] == "account":
            link(reply, item["url"], item["action"], private)
        elif item["type"] == "export":
            link(reply, item["file"]["url"], item["file"]["fmt"].upper(), private)
            reply["heading"] = reply["text"].splitlines()[0]
    rows = [row for item in messages for row in shortcuts(item, data["language"])]
    if len(messages) == 1 and rows and len(rows) <= 5:
        # The plain version still carries copyable commands if QQ rejects keyboards.
        if item["type"] in ("friends", "search", "songs") and not (
            item["type"] == "songs" and item["page"] * 15 < item["total"]
        ):
            reply["heading"] = item.get("title") or guide_label("songs", data["language"])
            if item.get("pages", 1) > 1:
                reply["heading"] += f' · {item["page"]}/{item["pages"]}'
    if len(messages) == 1 and item["type"] == "notice" and rows:
        notice = item["notice"]
        if not notice.get("button") or len(rows[0]) > (2 if notice.get("voting_enabled") else 0):
            reply["heading"] = plain.describe(dict(item, notice=dict(notice, voting_enabled=False, button=None)),
                                              data["language"])
    if rows:
        reply["buttons"] = rows[:4] + rows[-1:] if len(rows) > 5 and messages[-1]["type"] == "notice" else rows[:5]
    return reply
