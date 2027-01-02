"""Wire values used by both independently packaged gateways and the core."""

PLAYER_COMMANDS = frozenset({
    "sync",
    "b50", "recent", "song", "help", "bind", "settings",
})
SONG_ID_PATTERN = r"(?:[A-Za-z0-9_-]{6}|[0-9]{6}_[LR])"
SCREENSHOT_COMMAND = r"ocr(?:\s+-details)?|crop|info"
SCREENSHOT_LIMIT = 8 * 1024 * 1024
EVENT_TIME_HEADER = "X-JiETNG-Event-Time"
COMMAND_START_WINDOW = 45  # Seconds to start a chat command, not a limit on result collection.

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
    for words, mode in RANK_COMMANDS.items() if mode != "unknown"
}

# Public name, core policy key, example argument, localized label key.
# Keep Discord slash options and the text/Flex help indexes in sync.
CHAT_COMMANDS = (
    ("bind", "bind", "", "绑定账号"),
    ("settings", "settings", "", "账号设置"),
    ("update", "maimai_update", "", "同步成绩"),
    *((name, mode, "", name.upper()) for name, mode in CHAT_RANKS.items()),
    ("recent", "recent", "", "最近"),
    ("song", "song", "L9", "搜索曲名"),
    ("info", "song_info", "L9", "曲目详情"),
    ("record", "song_record", "Last Samurai", "单曲成绩"),
    ("random", "random_song", "14+", "随机选曲"),
    ("records", "level_records", "14+ 2", "等级成绩"),
    ("lv", "level_rank_list", "13+", "等级列表"),
    ("ver", "version_songs", "PRiSM", "版本曲目"),
    ("prog", "level_rank_progress", "14 sss", "达成进度"),
    ("plate", "plate", "真極", "姓名框进度"),
    ("rank", "ranking", "", "排名"),
    ("friends", "friend_list", "", "游戏好友"),
    ("fr", "friend_rcd", "12345654321", "好友成绩"),
    ("ocr", "score_recognition", "", "截图识别"),
    ("notice", "notice", "", "公告"),
    ("help", "help", "", "帮助"),
)
ACCOUNT_ALIASES = {"link": "bind", "rebind": "settings", "unbind": "settings", "account": "settings"}


SHORTCUTS = {"sync": "update", "rcd": "record", "rcds": "records", "levels": "lv", "rand": "random", "fr": "friend-rcd"}


def short_name(name):
    """Choose a working short spelling without changing the internal command ID."""
    return min([name, *(k for k, v in SHORTCUTS.items() if v == name)], key=len)


def chat_command(text):
    """Expand only the first word. Never rewrite titles, rating filters or multiline input."""
    raw = text.strip().lstrip("/").strip()
    words = raw.split(maxsplit=1)
    if not words:
        return text
    head = words[0].lower()
    if len(words) == 1 and head in ACCOUNT_ALIASES:
        return ACCOUNT_ALIASES[head]
    if head in SHORTCUTS:
        return SHORTCUTS[head] + raw[len(words[0]):]
    return text


def discord_public(text):
    """Only non-personal requests can start a public Discord response."""
    query = chat_command(text.strip().removeprefix("/")).strip().lower()
    if query in {"help", "help filters", "notice", "rank jp", "rank intl", "status", "random"}:
        return True
    return query.partition(" ")[0] in {"song", "info", "ver", "random", "calc", "rc"} and " " in query
