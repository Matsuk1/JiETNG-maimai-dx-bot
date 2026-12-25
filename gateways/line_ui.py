"""LINE Flex views over JiETNG player responses. Can run without any server packages."""

import re

from shared.channel_protocol import SONG_ID_PATTERN

CODES = ("zh", "zh-tw", "ja", "ko", "en")
COPY = {
    "home": ("玩家中心", "玩家中心", "ホーム", "홈", "Home"),
    "welcome": (
        "欢迎使用 JiETNG",
        "歡迎使用 JiETNG",
        "JiETNG へようこそ",
        "JiETNG에 오신 것을 환영합니다",
        "Welcome to JiETNG",
    ),
    "login": ("登录网站", "登入網站", "ログイン", "웹 로그인", "Sign in"),
    "link": ("关联已有账号", "連結現有帳號", "アカウントを連携", "기존 계정 연결", "Link an account"),
    "copy": ("复制关联码", "複製連結碼", "コードをコピー", "코드 복사", "Copy code"),
    "recent": ("最近成绩", "最近成績", "プレイ履歴", "최근 기록", "Recent"),
    "lang": ("语言", "語言", "言語", "언어", "Language"),
    "bind": ("绑定账号", "綁定帳號", "アカウント連携", "계정 연동", "Link Account"),
    "settings": ("设置", "設定", "設定", "설정", "Settings"),
    "sync": ("同步成绩", "同步成績", "スコアを更新", "기록 동기화", "Sync"),
    "updated": ("成绩已同步", "成績已同步", "同期完了", "동기화 완료", "Scores synced"),
    "empty": ("尚未同步", "尚未同步", "未同期", "동기화 전", "Not synced"),
    "help": ("命令指南", "指令指南", "コマンド一覧", "명령어 안내", "Commands"),
    "next": ("下一页", "下一頁", "次へ", "다음", "Next"),
    "prev": ("上一页", "上一頁", "前へ", "이전", "Previous"),
    "song": ("搜索曲目", "搜尋曲目", "楽曲検索", "곡 검색", "Find a song"),
    "image": ("完整成绩图", "完整成績圖", "画像で見る", "전체 이미지", "Full image"),
    "more": ("更多命令", "更多指令", "コマンドを見る", "더 보기", "All commands"),
    "error": ("操作未完成", "操作未完成", "処理できません", "작업 실패", "Action incomplete"),
}
ACTIONS = {"scores": "b50", "language": "lang", "maimai update": "sync"}


def command(event):
    kind = event.get("type")
    if kind == "postback":
        data = event.get("postback", {}).get("data", "")
        if not data.startswith("player:"):
            return None
        raw = data[7:]
    elif kind == "message" and event.get("message", {}).get("type", "text") == "text":
        raw = event["message"].get("text", "")
    else:
        return None
    text = raw.strip().lstrip("/").lower()
    if text in ACTIONS:
        return ACTIONS[text]
    if re.fullmatch(
        r"(login|link|settings|bind|help|sync|lang|b50|recent|song|lang (zh|zh-tw|ja|ko|en)|(b50|recent) [0-9]{1,2})",
        text,
    ):
        return text
    if text.startswith("song "):
        return raw.strip().lstrip("/")
    return None


def box(contents, layout="vertical", **props):
    return dict(type="box", layout=layout, contents=contents, **props)


def text(value, size="sm", color="#20201D", **props):
    return dict(type="text", text=str(value)[:450] or "—", size=size, color=color, **props)


def action(label, cmd):
    return dict(type="postback", label=label[:20], data="player:" + cmd)


def button(label, cmd=None, *, primary=False, custom=None):
    # Native buttons truncate labels on narrow screens. Let the
    # label wrap and keep the entire surface tappable, including padding.
    return box(
        [text(label, "sm", "#FFFFFF" if primary else "#923B20", weight="bold", align="center", wrap=True)],
        action=custom or action(label, cmd),
        backgroundColor="#20201D" if primary else "#F6EFE8",
        cornerRadius="12px",
        paddingTop="13px",
        paddingBottom="13px",
        paddingStart="8px",
        paddingEnd="8px",
        justifyContent="center",
    )


def song_action(sid, name, *, records=False):
    if not isinstance(sid, str) or not re.fullmatch(SONG_ID_PATTERN, sid):
        return {}
    cmd = "search-record" if records else "search-song"
    return {"action": dict(type="postback", label=(name or cmd)[:20], data=cmd + " " + sid)}


def view(data):
    if not data.get("command") or data.get("restricted"):
        return [{"type": "text", "text": data["text"][:4700]}]
    index = CODES.index(data["language"])

    def tr(key):
        return COPY[key][index] if key in COPY else key

    cmd = ACTIONS.get(data["command"], data["command"])
    origin = data["origin"]
    info = data.get("profile")
    title = tr("home")
    body = []
    controls = []
    if data.get("failed"):
        return [dict(type="text", text=data["text"][:4700])]
    elif cmd == "lang":
        title = tr("lang")
        for i, label in enumerate(("简体中文", "繁體中文", "日本語", "한국어", "English")):
            controls.append(
                button(("✓ " if i == index else "") + label, "lang " + CODES[i], primary=i == index)
            )
    elif data.get("url") or data.get("code"):
        title = tr(cmd)
        body = [text(data["note"], wrap=True)]
        if data.get("url"):
            controls = [button(title, custom=dict(type="uri", label=title, uri=data["url"]), primary=True)]
        else:
            controls = [
                button(
                    tr("copy"),
                    custom=dict(type="clipboard", label=tr("copy"), clipboardText=data["code"]),
                    primary=True,
                )
            ]
    elif cmd == "song" and data.get("songs"):
        title = tr("song")
        for song in data["songs"][:5]:
            body.append(
                box(
                    [
                        text(song["title"], weight="bold", wrap=True),
                        text(
                            song["type"].upper() + " · " + (song.get("artist") or "—"),
                            "xs",
                            "#706E67",
                            wrap=True,
                        ),
                    ],
                    spacing="xs",
                    paddingAll="10px",
                    backgroundColor="#FFFDF8",
                    cornerRadius="12px",
                    **song_action(song.get("id"), song["title"]),
                )
            )
    elif cmd == "help":
        from .cards.help import command_help_message

        return [command_help_message("help_index", data["language"], data.get("help_policy"))]
    elif cmd == "song":
        title = tr(cmd)
        body = [text(data["text"], wrap=True)]
        controls = [button(tr("more"), custom=dict(type="message", label=tr("more"), text="commands"))]
    elif not data.get("linked"):
        title = tr("welcome")
        body = [text(data["text"], wrap=True)]
        controls = [button(tr("login"), "login", primary=True), button(tr("link"), "link")]
    elif info:
        title = info["name"][:60] or tr("home")
        if cmd in ("b50", "recent"):
            start = data["offset"]
            title = ("Best 50" if cmd == "b50" else tr("recent")) + "  ·  " + title
            for i, r in enumerate(data["records"], start + 1):
                items = [text("#" + str(i), "xs", "#706E67", flex=0)]
                if origin.startswith("https://") and re.fullmatch(
                    r"[0-9a-f]{64}\.png", r.get("cover_name") or ""
                ):
                    items.append(
                        dict(
                            type="image",
                            url=origin + "/jackets/" + r["cover_name"],
                            size="42px",
                            aspectRatio="1:1",
                            aspectMode="cover",
                            flex=0,
                        )
                    )
                items.append(
                    box(
                        [
                            text(r["name"], weight="bold", wrap=True),
                            text(
                                f'{r["difficulty"][:3].upper()} · {r["score"]} · {r["ra"]} RA',
                                "xs",
                                "#706E67",
                                wrap=True,
                            ),
                        ],
                        flex=1,
                        spacing="xs",
                    )
                )
                body.append(
                    box(
                        items,
                        "horizontal",
                        alignItems="center",
                        spacing="sm",
                        paddingAll="9px",
                        **song_action(r.get("song_id"), r["name"], records=True),
                        backgroundColor="#FFFDF8",
                        cornerRadius="12px",
                    )
                )
            if not body:
                return [dict(type="text", text=tr("empty"))]
            nav = []
            if start:
                nav.append(button(tr("prev"), f"{cmd} {start // 5}"))
            if start + 5 < data["total"]:
                nav.append(button(tr("next"), f"{cmd} {start // 5 + 2}"))
            if nav:
                controls.append(box(nav, "horizontal"))
            controls.append(
                button(
                    tr("image"),
                    custom=dict(type="message", label=tr("image"), text="best50" if cmd == "b50" else "r50"),
                )
            )
        else:
            return [dict(type="text", text=data["text"][:4700])]
    else:
        return [dict(type="text", text=data["text"][:4700])]
    compact = cmd in {"login", "bind", "settings", "link", "lang"}
    content = box(
        [
            text(title, "lg" if compact else "xl", weight="bold", wrap=True),
            *body,
        ],
        backgroundColor="#F4F1E9",
        spacing="md",
        paddingAll="14px" if compact else "18px",
    )
    bubble = dict(type="bubble", size="kilo" if compact else "mega", body=content)
    if controls:
        bubble["footer"] = box(controls, backgroundColor="#FFFDF8", spacing="sm", paddingAll="12px")
    return [
        dict(
            type="flex",
            altText="JiETNG · " + title,
            contents=bubble,
        )
    ]


def group_welcome():
    # Group events do not identify an account or its preferred locale.
    content = box(
        [
            text("JiETNG", "xl", weight="bold"),
            text(" / ".join(COPY["help"]), wrap=True),
            button("commands", custom=dict(type="message", label="commands", text="commands"), primary=True),
        ],
        backgroundColor="#F4F1E9",
        spacing="md",
        paddingAll="18px",
    )
    return [
        dict(
            type="flex",
            altText="JiETNG · commands",
            contents={"type": "bubble", "size": "kilo", "body": content},
        )
    ]
