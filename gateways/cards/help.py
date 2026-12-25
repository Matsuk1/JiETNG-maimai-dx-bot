"""LINE's localized, copyable command reference. No login URLs or account data."""

from shared.catalog import normalize_language
from shared.channel_protocol import CHAT_COMMANDS, short_name
from shared.chat_guide import label as guide_label
from shared.command_reference import GROUPS
from shared.filter_guide import CHARTS, PROGRESS
from shared.filter_guide import rows as option_rows

from .base import flex_message
from .layout import help_docs_footer

QUICK = {key: (short_name(name), arg) for name, key, arg, _ in CHAT_COMMANDS}
LANGS = ("zh", "zh-tw", "ja", "ko", "en")
TITLE = "命令指南|指令指南|コマンドガイド|명령어 안내|Command guide"
COPY = "点按示例复制，修改后发送|點選範例複製，修改後傳送|例をタップしてコピーし、編集して送信|예시를 눌러 복사한 후 수정해서 보내세요|Tap an example to copy, edit and send"
# Score tiles run on tap. Examples with parameters copy editable text.
MORE = {
    "export": ["export xml"],
    "recent": ["recent 2"],
    "song_record": ["rcd L9"],
    "level_records": ["rcds 13.6 2"],
    "level_rank_list": ["lv touhou"],
    "random_song": ["rand 13.6"],
    "ai_score_recognition": ["ai-rec -details"],
    "lang": ["lang zh", "lang zh-tw", "lang ja", "lang ko", "lang en"],
}
NOTES = {
    "account": "在账号设置中可更换或解除游戏绑定。|在帳號設定中可更換或解除遊戲綁定。|アカウント設定でゲーム連携の変更・解除ができます。|계정 설정에서 게임 연동을 변경하거나 해제할 수 있어요.|Change or remove your game link in account settings.",
    "tools": "回复截图发送 ocr。需要校正时，编辑识别结果中的 fix-rcd 再发送。|回覆截圖傳送 ocr。需要校正時，編輯辨識結果中的 fix-rcd 再傳送。|画像に ocr と返信。修正するには認識結果の fix-rcd を編集して送信します。|스크린샷에 ocr로 답장하세요. 수정하려면 결과의 fix-rcd를 편집해 보내세요.|Reply to a screenshot with ocr. To correct a result, edit and send its fix-rcd command.",
    "social": "先查好友列表，再把 1 换成好友编号。|先查好友清單，再把 1 換成好友編號。|先に一覧でフレンド番号を確認し、1 をその番号に置き換えます。|친구 목록에서 번호를 확인한 후 1을 해당 번호로 바꾸세요.|Check your friend list, then replace 1 with the friend’s number.",
}
INDEX = {topic: key for key, (_, items) in GROUPS.items() for topic, *_ in items}
ALIASES = {"search": "songs", "b_records": "best"}
INK, GRAY, ACCENT, TINT = "#242220", "#706B66", "#A35535", "#FAF0EB"


def box(items, layout="vertical", **kw):
    return dict(type="box", layout=layout, contents=items, **kw)


def text(value, size="sm", color=INK, **kw):
    return dict(type="text", text=value, size=size, color=color, wrap=True, **kw)


def command_help_message(help_key, locale=None, policy=None):
    lang = normalize_language(locale)
    i = LANGS.index(lang) if lang in LANGS else 4
    policy = policy or {}

    def tr(value):
        return value.split("|")[i]

    def example(topic, value, *, primary=False):
        rule = policy.get(topic, {})
        if rule.get("hidden"):
            return None
        alias = rule.get("alias")
        if alias:
            value = alias.replace("{arg}", value.partition(" ")[2]).strip()
        elif primary and topic in QUICK:
            name, arg = QUICK[topic]
            value = f"{name} {arg}".strip()
        return rule.get("prefix", "") + value

    def tile(title, hint, action, featured=False):
        return box(
            [
                text(title, "sm", "#FFFFFF" if featured else INK, weight="bold"),
                text(hint, "xs", "#FAE6D9" if featured else ACCENT),
            ],
            spacing="sm",
            flex=1,
            paddingAll="13px",
            cornerRadius="12px",
            backgroundColor=ACCENT if featured else "#F5F6F7",
            action=action,
        )

    def sample(code, note):
        action = dict(type="clipboard", clipboardText=code, label=code[:20])
        return box(
            [text(note, "xs", GRAY), text(code, "md", ACCENT, weight="bold")],
            spacing="xs",
            paddingAll="10px",
            backgroundColor=TINT,
            cornerRadius="9px",
            action=action,
        )

    def bubble(title, contents):
        heading = box(
            [text("JiETNG", "xs", ACCENT, weight="bold"), text(title, "xl", weight="bold")],
            spacing="xs",
            paddingBottom="6px",
        )
        return dict(
            type="bubble",
            size="mega",
            body=box([heading, *contents], spacing="sm", paddingAll="16px"),
            footer=help_docs_footer(lang, commands=True),
        )

    def filters():
        result = []
        source = next(
            (
                (cmd, name)
                for cmd, name, _ in GROUPS["best"][1]
                if not policy.get(cmd, {}).get("hidden") and not policy.get(cmd, {}).get("alias")
            ),
            None,
        )
        if not source:
            return result
        cmd, name = source
        title = guide_label("filters", lang)
        for number, options in enumerate((CHARTS[:5], CHARTS[5:]), 1):
            items = [text(guide_label("chart_mode" if number == 1 else "exceptions", lang), "xs", GRAY)]
            for flag, note in option_rows(options, lang):
                items.append(sample(example(cmd, name + " " + flag), note))
            if number == 1:
                items.append(
                    sample(
                        example(cmd, name + " -lv 13+ -diff mas -scr 100"),
                        tr("组合示例|組合範例|組み合わせ例|조합 예시|Combined example"),
                    )
                )
            result.append(bubble(f"{title}  {number}/2", items))
        return result

    def progress(cmd):
        items = [text(guide_label("progress_mode", lang), "xs", GRAY)]
        base = "plate 真極" if cmd == "plate" else "prog 14 sss"
        for flag, note in option_rows(PROGRESS, lang):
            items.append(sample(example(cmd, base + " " + flag), note))
        return items

    # One swipeable guide. No category postbacks and no separate back messages.
    key = ALIASES.get(help_key, help_key)
    if key in ("help_index", "filters", "best"):
        pages = []
        if key == "filters":
            for command in ("level_rank_progress", "plate"):
                if not policy.get(command, {}).get("hidden"):
                    pages.append(bubble(guide_label("progress", lang), progress(command)))
                    break
        else:
            for topic in ("best",) if key == "best" else GROUPS:
                page = command_help_message("_best" if topic == "best" else topic, lang, policy)
                if page:
                    pages.append(page["contents"])
        pages.extend(filters())
        title = (
            tr(TITLE)
            if key == "help_index"
            else guide_label("filters" if key == "filters" else "charts", lang)
        )
        if not pages:
            return flex_message(title, bubble(title, [text("—", color=GRAY)]))
        return flex_message(title, dict(type="carousel", contents=pages) if len(pages) > 1 else pages[0])

    if key == "_best":
        key = "best"
    group = INDEX.get(key, key) if key not in GROUPS else key
    if group not in GROUPS:
        return None
    title = tr(GROUPS[group][0])
    rows = []
    for topic, (_label, items) in GROUPS.items():
        if topic != group:
            continue
        visible = []
        seen = set()
        for cmd, raw, desc in items:
            if cmd in ("refreshmenu", "export", "profile", "scores") and key != cmd:
                continue
            if key != group and cmd != key:
                continue
            if code := example(cmd, raw, primary=cmd not in seen):
                visible.append((code, tr(desc), cmd))
            seen.add(cmd)
        if visible:
            if key != group:
                title = visible[0][1]
            cells = [sample(code, desc) for code, desc, _ in visible]
            if group == "best":
                cells = [tile(code, desc, dict(type="postback", data=code)) for code, desc, _ in visible]
                rows.extend(
                    box(cells[j : j + 2], "horizontal", spacing="sm") for j in range(0, len(cells), 2)
                )
            else:
                rows.extend(cells)
            if key != group:
                for raw in MORE.get(key, ()):
                    if code := example(key, raw):
                        rows.append(sample(code, visible[0][1]))
            if group == "lists":
                available = {cmd for _, _, cmd in visible}
                if "level_rank_progress" in available:
                    rows.append(
                        text(
                            guide_label("goal", lang) + " · s s+ ss ss+ sss sss+ fc fc+ ap ap+ fdx fdx+",
                            "xs",
                            GRAY,
                        )
                    )
                if "plate" in available:
                    rows.append(text("極 FC  ·  将 SSS  ·  神 AP  ·  舞舞 FDX", "xs", GRAY))
                if "level_rank_progress" in available or "plate" in available:
                    rows.extend(
                        progress("level_rank_progress" if "level_rank_progress" in available else "plate")
                    )
            hint = {
                "settings": "account",
                "score_recognition": "tools",
                "friend_rcd": "social",
                "plate": "lists",
                "level_rank_progress": "lists",
            }.get(key, key)
            refs = {
                "account": ("settings",),
                "social": ("friend_rcd", "friend_list"),
                "tools": ("score_recognition", "fix"),
                "lists": ("level_rank_progress", "plate"),
            }
            if key == "tools" and not policy.get("nearby", {}).get("hidden"):
                rows.append(
                    text(
                        tr(
                            "发送位置消息即可查找附近机厅。|傳送位置訊息即可尋找附近機廳。|位置情報を送信すると近くの店舗を探せます。|위치 정보를 보내면 근처 오락실을 찾을 수 있어요.|Share your location to find nearby arcades."
                        ),
                        "xs",
                        GRAY,
                    )
                )
            if hint in NOTES and not any(policy.get(k) for k in refs.get(hint, ())):
                rows.append(text(tr(NOTES[hint]), "xs", GRAY))
            if (
                group == "tools"
                and key in ("tools", "calc_notes")
                and not policy.get("calc_notes", {}).get("hidden")
            ):
                rows.append(text("TAP / HOLD / SLIDE / TOUCH / BREAK", "xs", GRAY))
    if not rows:
        return None
    rows.insert(0, text(guide_label("try", lang) if group == "best" else tr(COPY), "xs", GRAY))
    message = flex_message(title, bubble(title, rows))
    if key == "tools" and not policy.get("nearby", {}).get("hidden"):
        message["quickReply"] = {
            "items": [
                {
                    "type": "action",
                    "action": {
                        "type": "location",
                        "label": guide_label("location", lang),
                    },
                }
            ]
        }
    return message


def generate_help_index_flex(locale=None):
    return command_help_message("help_index", locale)
