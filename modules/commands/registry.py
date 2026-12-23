"""Ordered command definitions. The first matching command wins."""

import re
from functools import cache

from modules.commands.command_config import rank_command_words
from modules.commands.command_parsers import PROGRESS_RANK_PATTERN
from modules.commands.command_router import QUEUE_IMAGE, QUEUE_WEB, Command, Exact, FirstWord, Prefix, Regex
from modules.commands.handlers import (
    cmd_artist,
    cmd_b_records,
    cmd_bind,
    cmd_bpm,
    cmd_calc_notes,
    cmd_designer,
    cmd_export,
    cmd_level_rank_list,
    cmd_level_rank_progress,
    cmd_level_records,
    cmd_plate,
    cmd_profile,
    cmd_random_song,
    cmd_ranking,
    cmd_rc,
    cmd_rebind,
    cmd_refresh_menu,
    cmd_settings,
    cmd_song_info,
    cmd_status,
    cmd_unbind_prompt,
    cmd_version_songs,
)
from modules.commands.web_tasks import (
    async_generate_friend_record_task,
    async_get_friend_list_task,
    async_get_song_record_task,
    async_maimai_update_task,
)
from modules.config_loader import PLUGIN_CONFIG
from modules.plugin_manager import load_plugin_commands

_B_COMMAND_WORDS = rank_command_words()


CORE_COMMANDS = (
    # ============ Web tasks ============
    Command(
        Exact("maimai update", "update"),
        async_maimai_update_task,
        queue=QUEUE_WEB,
        self_only=True,
        rate_limit_key="async_maimai_update_task",
        name="maimai_update",
    ),
    Command(
        Exact("friend list", "friends"),
        async_get_friend_list_task,
        queue=QUEUE_WEB,
        rate_limit_key="async_get_friend_list_task",
        name="friend_list",
    ),
    Command(
        Prefix("friend-rcd "),
        async_generate_friend_record_task,
        queue=QUEUE_WEB,
        rate_limit_key="async_generate_friend_record_task",
        name="friend_rcd",
    ),
    Command(
        Regex(r"^(?:record|.+\s+record)$", re.IGNORECASE),
        async_get_song_record_task,
        queue=QUEUE_WEB,
        mention_queryable=True,
        rate_limit_key="async_get_song_record_task",
        name="song_record",
    ),
    # ============ Image tasks ============
    Command(
        Regex(r"^.+\s+records[ 　]*\d*$", re.IGNORECASE),
        cmd_level_records,
        queue=QUEUE_IMAGE,
        mention_queryable=True,
        name="level_records",
    ),
    Command(
        Regex(rf"^.+\s*{PROGRESS_RANK_PATTERN}\s*prog\s*(?:-(uc|up|c))?\s*$", re.IGNORECASE),
        cmd_level_rank_progress,
        queue=QUEUE_IMAGE,
        mention_queryable=True,
        name="level_rank_progress",
    ),
    Command(
        Regex(r"^(?:info|.+(?:\s+info|ってどんな曲))$", re.IGNORECASE),
        cmd_song_info,
        queue=QUEUE_IMAGE,
        name="song_info",
    ),
    Command(
        Regex(r"^.+\s+plate(\s*-(uc|up|c))?\s*$", re.IGNORECASE),
        cmd_plate,
        queue=QUEUE_IMAGE,
        mention_queryable=True,
        name="plate",
    ),
    Command(Regex(r"^.+\s+ver$", re.IGNORECASE), cmd_version_songs, queue=QUEUE_IMAGE, name="version_songs"),
    Command(
        Regex(r"^.+\s+levels$", re.IGNORECASE), cmd_level_rank_list, queue=QUEUE_IMAGE, name="level_rank_list"
    ),
    Command(
        FirstWord(*_B_COMMAND_WORDS),
        cmd_b_records,
        queue=QUEUE_IMAGE,
        mention_queryable=True,
        rate_limit_key="image:b_series",
        name="b_records",
    ),
    Command(Prefix("random"), cmd_random_song, queue=QUEUE_IMAGE, name="random_song"),
    # ============ Sync commands ============
    Command(Exact("unbind"), cmd_unbind_prompt, self_only=True, addition=False, name="unbind_prompt"),
    Command(Exact("bind"), cmd_bind, self_only=True, addition=False, name="bind"),
    Command(Exact("rebind"), cmd_rebind, self_only=True, addition=False, name="rebind"),
    Command(Exact("settings"), cmd_settings, self_only=True, addition=False, name="settings"),
    Command(Exact("profile", "getme"), cmd_profile, name="profile"),
    Command(Exact("status"), cmd_status, name="status"),
    Command(Exact("refreshmenu"), cmd_refresh_menu, self_only=True, addition=False, name="refreshmenu"),
    Command(Regex(r"^(rank|ranking)(\s+(jp|intl))?$"), cmd_ranking, mention_queryable=True, name="ranking"),
    Command(Prefix("artist "), cmd_artist, name="search_by_artist"),
    Command(Prefix("designer "), cmd_designer, name="search_by_designer"),
    Command(Prefix("bpm "), cmd_bpm, name="search_by_bpm"),
    Command(Prefix("rc "), cmd_rc, name="rc"),
    Command(
        Regex(r"^(成績エクスポート|成绩导出|export)\s+(json|xml)\s*$", re.IGNORECASE),
        cmd_export,
        self_only=True,
        name="export",
    ),
    Command(Prefix("calc "), cmd_calc_notes, name="calc_notes"),
)


@cache
def get_commands() -> tuple[Command, ...]:
    """Load configured plugins once per process without mutating the built-in order."""
    plugins = load_plugin_commands(PLUGIN_CONFIG)
    return (*plugins.before_core, *CORE_COMMANDS, *plugins.after_core)
