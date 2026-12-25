"""Wire values used by both independently packaged gateways and the core."""

PLAYER_COMMANDS = frozenset({
    "language", "lang", "scores", "login", "profile", "sync",
    "b50", "recent", "song", "help", "bind", "settings",
})
SONG_ID_PATTERN = r"(?:[A-Za-z0-9_-]{6}|[0-9]{6}_[LR])"
SCREENSHOT_COMMAND = r"(?:ai-rec|rec)(?:\s+-details)?|crop|info"
SCREENSHOT_LIMIT = 8 * 1024 * 1024

RANK_COMMANDS = {
    ("b50", "best50"): "best50",
    ("b40", "best40"): "best40",
    ("b35", "best35"): "best35",
    ("b15", "best15"): "best15",
    ("ab35", "allb35"): "allb35",
    ("ab50", "allb50"): "allb50",
    ("apb50", "ap50"): "apb50",
    ("fdxb50", "fdx50"): "fdxb50",
    ("rct50", "r50"): "rct50",
    ("idealb50", "idlb50"): "idlb50",
    ("s50", "sun50", "寸止め", "寸50"): "sun50",
    ("unknown",): "unknown",
}

# Short public spellings for menus. All API and chat aliases remain accepted.
CHAT_RANKS = {
    min((word for word in words if word.isascii()), key=len): mode
    for words, mode in RANK_COMMANDS.items()
}

# Public name, core policy key, example argument, localized label key.
# Keep Discord slash options and the text/Flex help indexes in sync.
CHAT_COMMANDS = (
    ("bind", "bind", "", "绑定账号"),
    ("settings", "settings", "", "账号设置"),
    ("login", "login", "", "登录"),
    ("update", "maimai_update", "", "同步成绩"),
    *((name, mode, "", name.upper()) for name, mode in CHAT_RANKS.items()),
    ("recent", "recent", "", "最近"),
    ("song", "song", "L9", "搜索曲名"),
    ("record", "song_record", "Last Samurai", "单曲成绩"),
    ("random", "random_song", "14 mas", "随机选曲"),
    ("prog", "level_rank_progress", "14 sss", "达成进度"),
    ("plate", "plate", "真極", "姓名框进度"),
    ("friends", "friend_list", "", "游戏好友"),
    ("rec", "score_recognition", "", "截图识别"),
    ("help", "help", "", "帮助"),
)
ACCOUNT_ALIASES = {"link": "bind", "rebind": "settings", "unbind": "settings", "account": "login"}


def chat_command(text):
    """Normalize old shortcuts and prefix forms before policy checks and dispatch."""
    raw = text.strip().lstrip("/").strip()
    name, _, arg = raw.partition(" ")
    if not arg:
        return ACCOUNT_ALIASES.get(name.lower(), text)
    # The core also accepts the original suffix syntax. Keep title case and flags.
    if name.lower() in {"record", "prog", "plate"} and not arg.startswith("-"):
        if name.lower() == "record":
            return f"{arg.strip()} record"
        query, sep, flags = arg.partition(" -")
        return f"{query.strip()} {name.lower()}{sep}{flags}"
    return text
