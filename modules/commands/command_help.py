"""Match help topics without building client views."""

import re

from shared.channel_protocol import chat_command

EXACT_HELP_ALIASES = {
    "filters": "filters",
    "maimai update": "maimai_update",
    "update": "maimai_update",
    "friend list": "friend_list",
    "friends": "friend_list",
    "unbind": "settings",
    "link": "bind",
    "bind": "bind",
    "rebind": "settings",
    "settings": "settings",
    "profile": "profile",
    "getme": "profile",
    "notice": "notice",
    "song": "song",
    "login": "login",
    "recent": "recent",
    "lang": "lang",
    "friend-rcd": "friend_rcd",
    "status": "status",
    "rank": "ranking",
    "ranking": "ranking",
    "random": "random_song",
    "ocr": "score_recognition",
    "ai-rec": "ai_score_recognition",
}

FIRST_WORD_HELP_ALIASES = {
    "artist": "search_by_artist",
    "designer": "search_by_designer",
    "bpm": "search_by_bpm",
    "rc": "rc",
    "export": "export",
    "成績エクスポート": "export",
    "成绩导出": "export",
    "calc": "calc_notes",
    "record": "song_record",
    "info": "song_info",
    "ver": "version_songs",
    "lv": "level_rank_list",
    "records": "level_records",
    "plate": "plate",
    "prog": "level_rank_progress",
}

REQUIRED_PARAM_HELP_WORDS = set(FIRST_WORD_HELP_ALIASES) - {"info", "record"}
HELP_INDEX_WORDS = {"help", "commands", "command", "帮助", "幫助", "ヘルプ", "コマンド"}


def detect_command_help_key(text, *, b_command_words=()):
    lowered = re.sub(r"\s+", " ", chat_command(text).strip()).lower()
    if not lowered:
        return None

    direct_match = EXACT_HELP_ALIASES.get(lowered)
    if direct_match:
        return direct_match
    if lowered in HELP_INDEX_WORDS:
        return "help_index"
    first_word = lowered.split(maxsplit=1)[0]
    if first_word in {"rank", "ranking"}:
        return "ranking"
    if first_word == "random":
        return "random_song"
    if first_word in b_command_words:
        return "b_records"
    if first_word in FIRST_WORD_HELP_ALIASES:
        return FIRST_WORD_HELP_ALIASES[first_word]

    return detect_missing_param_help_key(lowered)


def detect_missing_param_help_key(text):
    lowered = text.strip().lower()
    if lowered not in REQUIRED_PARAM_HELP_WORDS:
        return None
    return FIRST_WORD_HELP_ALIASES.get(lowered)


HELP_TOPICS = {'account', 'help_index', 'b_records', 'best', 'tools', 'scores', 'lists', 'search', 'social', 'songs'}


for aliases in (EXACT_HELP_ALIASES, FIRST_WORD_HELP_ALIASES):
    HELP_TOPICS.update(aliases.values())


def command_help_message(help_key, user_id=None):
    if help_key not in HELP_TOPICS:
        return None
    return {"type": "help", "topic": help_key}
