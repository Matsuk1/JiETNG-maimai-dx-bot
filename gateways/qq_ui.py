"""QQ keyboards are optional. Every action also has a plain-text equivalent."""

from urllib.parse import urlencode, urlsplit

from shared.score_rules import JUDGEMENT_ROWS, JUDGEMENT_VALUES

from . import plain
from .cards.judgement import build_fix_command

PRIVATE_ONLY = {
    "zh": "请在私聊中操作。", "zh-tw": "請在私訊中操作。", "en": "Please use a private chat.",
    "ja": "個別チャットで操作してください。", "ko": "개인 채팅에서 이용해 주세요.",
}

COPY = {
    "zh": ("登录", "账号设置", "绑定", "下一页", "上一页", "使用指南"),
    "zh-tw": ("登入", "帳號設定", "綁定", "下一頁", "上一頁", "使用指南"),
    "en": ("Sign in", "Settings", "Link game", "Next", "Previous", "Guide"),
    "ja": ("ログイン", "アカウント設定", "連携", "次へ", "前へ", "使い方"),
    "ko": ("로그인", "계정 설정", "연동", "다음", "이전", "도움말"),
}


def button(label, data, *, url=False):
    return {
        "render_data": {"label": label[:20], "visited_label": label[:20], "style": 1 if url else 0},
        "action": dict(
            type=0 if url else 2, data=data, permission={"type": 2}, enter=not url, unsupport_tips="QQ"
        ),
    }


def link(reply, url, label, private):
    if not isinstance(url, str):
        return
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname:
        return
    if not private and (parts.path != "/login" or parts.query or parts.fragment):
        return
    reply.update(buttons=[[button(label, url, url=True)]], heading="JiETNG · " + label)


def player(data, private):
    text = data.get("text", "")
    reply = {"text": text, "images": []}
    if data.get("suppressed"):
        return {"text": "", "images": []}
    if not text or data.get("failed"):
        return reply
    labels = COPY.get(data.get("language"), COPY["zh"])
    command = data.get("command")
    if data.get("url"):
        url = data["url"]
        if not private and url != data.get("origin", "") + "/login":
            return {"text": "", "images": []}
        label = data.get("label") or labels[{"login": 0, "settings": 1, "bind": 2}.get(command, 0)]
        link(reply, url, label, private)
        if command in ("login", "bind") and private:
            reply["heading"] = data.get("note") or label
    elif command == "help":
        rows = []
        for item in data.get("shortcuts", [])[:9]:
            if not rows or len(rows[-1]) == 3:
                rows.append([])
            public = item.get("login") and not private
            target = data["origin"] + "/login" if public else item["name"]
            rows[-1].append(button(item["label"], target, url=public))
        if rows:
            reply["buttons"] = rows
    elif command in ("lang", "language") and "lang zh" in text:
        reply["buttons"] = [
            [button(code, "lang " + code) for code in group]
            for group in (("zh", "zh-tw", "en"), ("ja", "ko"))
        ]
    elif data.get("songs"):
        reply["buttons"] = [[button(s["title"], "search-song " + s["id"])] for s in data["songs"][:5]]
        reply["text"] = "\n".join(f"{s['title']} · /search-song {s['id']}" for s in data["songs"][:5])
    elif data.get("total"):
        if not data["records"]:
            reply["text"] = text.splitlines()[0] + "\n/" + command + " 1"
            reply["buttons"] = [[button("1", command + " 1")]]
            return reply
        offset = data["offset"]
        lines = text.splitlines()
        visible = lines[1 + offset : 6 + offset]
        steps = []
        for start, label in ((offset - 5, labels[4]), (offset + 5, labels[3])):
            if 0 <= start < data["total"]:
                steps.append(button(label, f"{command} {start // 5 + 1}"))
        if steps:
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


def shortcuts(item):
    kind = item["type"]
    if kind in ("songs", "search"):
        mode = "record" if item.get("mode") == "record" else "song"
        suffix = "&id_use=" + item["target_profile"] if item.get("target_profile") else ""
        for song in item["items"]:
            yield [button(song["title"], f"search-{mode} {song['id']}{suffix}")]
    elif kind == "friends":
        for friend in item["items"]:
            yield [button(friend["name"], f"friend-rcd {friend['friend_id']} b50")]
    elif kind == "image" and item.get("song_id"):
        sid = item["song_id"]
        action = item["action"]["name"]
        yield [button(action, f"search-{action} {sid}"), button("calc", "calc-song " + sid)]
    elif kind == "notice" and item["notice"].get("voting_enabled"):
        yield [
            button(label, urlencode(dict(action="vote_notice", notice_id=item["notice"]["id"], vote=vote)))
            for vote, label in (("support", "👍"), ("oppose", "👎"))
        ]


def results(data, private):
    if data.get("player"):
        return player(data["player"], private)
    if not private and any(
        item["type"] in {"account", "profile", "export", "sync"} for item in data["messages"]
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
    rows = [row for item in messages for row in shortcuts(item)]
    if rows:
        reply["buttons"] = rows[:5]
    return reply
