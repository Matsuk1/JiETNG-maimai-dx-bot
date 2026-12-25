"""Match help topics without building client views."""

import re

EXACT_HELP_ALIASES = {
    "maimai update": "maimai_update",
    "update": "maimai_update",
    "friend list": "friend_list",
    "friends": "friend_list",
    "unbind": "unbind_prompt",
    "bind": "bind",
    "rebind": "rebind",
    "settings": "settings",
    "profile": "profile",
    "getme": "profile",
    "status": "status",
    "rank": "ranking",
    "ranking": "ranking",
    "random": "random_song",
    "rec": "score_recognition",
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
}

SUFFIX_HELP_ALIASES = {
    "record": "song_record",
    "info": "song_info",
    "ver": "version_songs",
    "levels": "level_rank_list",
    "records": "level_records",
    "plate": "plate",
    "prog": "level_rank_progress",
}

REQUIRED_PARAM_HELP_WORDS = set(FIRST_WORD_HELP_ALIASES) | (set(SUFFIX_HELP_ALIASES) - {"info", "record"})
HIDDEN_HELP_COMMAND_WORDS = {"unknown"}
HELP_INDEX_WORDS = {"help", "commands", "command", "帮助", "幫助", "ヘルプ", "コマンド"}


def detect_command_help_key(text, *, b_command_words=(), progress_rank_pattern=""):
    lowered = re.sub(r"\s+", " ", text.strip()).lower()
    if not lowered:
        return None

    direct_match = EXACT_HELP_ALIASES.get(lowered)
    if direct_match:
        return direct_match
    if lowered in HELP_INDEX_WORDS:
        return "help_index"
    if lowered in SUFFIX_HELP_ALIASES:
        return SUFFIX_HELP_ALIASES[lowered]

    first_word = lowered.split(maxsplit=1)[0]
    if first_word in {"rank", "ranking"}:
        return "ranking"
    if first_word == "random":
        return "random_song"
    if first_word in b_command_words:
        return "b_records"
    if first_word in FIRST_WORD_HELP_ALIASES:
        return FIRST_WORD_HELP_ALIASES[first_word]

    if re.match(r"^.+\s+record$", lowered):
        return "song_record"
    if re.match(r"^.+\s+info$", lowered):
        return "song_info"
    if re.match(r"^.+\s+ver$", lowered):
        return "version_songs"
    if re.match(r"^.+\s+levels$", lowered):
        return "level_rank_list"
    if re.match(r"^.+\s+records(?:[ 　]*\d*)?$", lowered):
        return "level_records"
    if re.match(r"^.+\s+plate(\s*-(uc|up|c))?$", lowered):
        return "plate"
    if progress_rank_pattern and re.match(
        rf"^.+\s*{progress_rank_pattern}\s*prog\s*(?:-(uc|up|c))?$",
        lowered,
    ):
        return "level_rank_progress"
    return detect_missing_param_help_key(lowered)


def detect_missing_param_help_key(text):
    lowered = text.strip().lower()
    if lowered not in REQUIRED_PARAM_HELP_WORDS:
        return None
    return SUFFIX_HELP_ALIASES.get(lowered) or FIRST_WORD_HELP_ALIASES.get(lowered)


HELP_TOPICS = {'account', 'help_index', 'b_records', 'best', 'tools', 'scores', 'lists', 'search', 'social', 'songs'}


for aliases in (EXACT_HELP_ALIASES, FIRST_WORD_HELP_ALIASES, SUFFIX_HELP_ALIASES):
    HELP_TOPICS.update(aliases.values())


def command_help_message(help_key, user_id=None):
    if help_key not in HELP_TOPICS:
        return None
    return {"type": "help", "topic": help_key}
