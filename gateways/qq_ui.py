"""QQ keyboards are optional. Every action also has a plain-text equivalent."""

from urllib.parse import urlsplit

from shared.chat_guide import label as guide_label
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


def button(label, data, *, url=False, owner=None):
    return {
        "render_data": {"label": label[:20], "visited_label": label[:20], "style": 1 if url else 0},
        "action": dict(
            type=0 if url else 2, data=data, enter=not url, unsupport_tips="QQ",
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
    reply.update(buttons=[[button(label, url, url=True)]], heading="JiETNG · " + label)


def player(data, private, subject=None):
    text = data.get("text", "")
    reply = {"text": text, "images": []}
    if data.get("suppressed"):
        return {"text": "", "images": []}
    if not text or data.get("failed"):
        return reply
    labels = COPY.get(data.get("language"), COPY["zh"])
    command = data.get("command")
    if binding := data.get("qq_bind"):
        # Never copy a group action URL into the markdown body or plain fallback.
        url = binding["url"]
        origin = data["origin"]
        if (not private and subject and origin.startswith("https://")
                and (url in (origin + "/player/settings", origin + "/player/bind")
                     or url.startswith(origin + "/account/qq/link?lang=") and "&group=1#" in url)):
            reply["buttons"] = [[button(binding["label"], url, url=True, owner=subject)]]
            reply["heading"] = guide_label("bind_hint", data.get("language", "zh"))
    elif data.get("url"):
        if not private:
            return {"text": "", "images": []}
        label = data.get("label") or labels[0 if command == "settings" else 1]
        link(reply, data["url"], label, private)
        reply["heading"] = data.get("prompt") or (
            guide_label(command + "_hint", data.get("language", "zh")) if command in {"bind", "settings"}
            else data.get("note") or label
        )
    elif command == "help":
        rows = []
        for item in data.get("shortcuts", [])[:9]:
            if not rows or len(rows[-1]) == 3:
                rows.append([])
            rows[-1].append(button(item["label"], item["name"]))
        if any(g["key"] == "charts" for g in data.get("groups", ())):
            lang = data.get("language", "zh")
            rows.append([button(guide_label("filters", lang), "help filters"),
                         button(guide_label("manual", lang), f"https://jietng.org/{lang}/guide/commands", url=True)])
        if rows:
            reply["buttons"] = rows
            if data.get("groups"):
                reply["heading"] = "\n".join(
                    group["title"] + " · " + "  ".join(item["name"] for item in group["items"])
                    for group in data["groups"]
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
            title = f'{friend["rating"]} · {friend["name"]}'
            yield [button(title, f"friend-rcd {friend['friend_id']} b50")]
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
    if len(messages) == 1 and item["type"] == "notice" and rows:
        notice = item["notice"]
        if not notice.get("button") or len(rows[0]) > (2 if notice.get("voting_enabled") else 0):
            reply["heading"] = plain.describe(dict(item, notice=dict(notice, voting_enabled=False, button=None)),
                                              data["language"])
    if rows:
        reply["buttons"] = rows[:4] + rows[-1:] if len(rows) > 5 and messages[-1]["type"] == "notice" else rows[:5]
    return reply
