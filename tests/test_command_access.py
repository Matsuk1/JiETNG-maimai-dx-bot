from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from gateways.cards.judgement import build_fix_command
from modules.commands import command_config as access
from modules.commands import dispatch, recognition, web_tasks
from modules.commands.command_help import (
    command_help_message,
    detect_command_help_key,
    detect_missing_param_help_key,
)
from modules.commands.command_parsers import parse_fix_record_command
from modules.commands.command_router import Command, Exact
from modules.commands.registry import CORE_COMMANDS
from shared.score_rules import JUDGEMENT_ROWS


@pytest.mark.parametrize(
    'user,allowed,expected',
    [
        ('user', None, True),
        ('', None, False),
        ('user', '', False),
        ('user', 'other', False),
        ('user', ' other, user ', True),
    ],
)
def test_special_command_policy(monkeypatch, user, allowed, expected):
    if allowed is None:
        monkeypatch.delenv('JIETNG_AI_REC_ALLOWED_USERS', raising=False)
    else:
        monkeypatch.setenv('JIETNG_AI_REC_ALLOWED_USERS', allowed)
    assert access.can_use_command(user, 'ai-rec') is expected
    if not expected:
        with pytest.raises(PermissionError):
            access.require_command_access(user, 'ai-rec')


def test_regular_commands_unaffected(monkeypatch):
    monkeypatch.setenv('JIETNG_AI_REC_ALLOWED_USERS', '')
    assert access.can_use_command('user', 'ocr')
    assert access.can_use_command('user', 'crop')


@pytest.mark.parametrize('allowed', [True, False])
def test_generic_dispatch_checks_canonical_command_and_sender(monkeypatch, allowed):
    monkeypatch.setitem(access.COMMAND_ACCESS_POLICIES, 'future_paid_command', 'TEST_COMMAND_USERS')
    monkeypatch.setenv('TEST_COMMAND_USERS', 'sender' if allowed else 'mentioned-user')
    command = Command(Exact('alias'), Mock(), name='future_paid_command')
    monkeypatch.setattr(dispatch, "get_commands", lambda: [command])
    monkeypatch.setattr(dispatch, "smart_reply", Mock())
    monkeypatch.setattr(dispatch, "access_error", Mock())
    monkeypatch.setattr(dispatch, "_run_sync_handler", Mock())
    ctx = SimpleNamespace(
        text='alias', user_id='sender', id_use='mentioned-user', reply_token='token', source_type='user'
    )
    assert dispatch.dispatch_command(ctx)
    assert dispatch._run_sync_handler.called is allowed
    assert dispatch.smart_reply.called is (not allowed)


@pytest.fixture
def recognize(monkeypatch):
    monkeypatch.setattr(recognition, "smart_reply", Mock())
    monkeypatch.setattr(recognition, "access_error", Mock())
    monkeypatch.setattr(recognition, "enqueue_command_task", Mock())
    return recognition


@pytest.mark.parametrize(
    'text,command,flex',
    [
        ('OCR -details', 'ocr', True),
        ('ocr', 'ocr', False),
        ('crop', 'crop', False),
    ],
)
def test_routes_explicit_recognition_commands(monkeypatch, recognize, text, command, flex):
    monkeypatch.delenv('JIETNG_AI_REC_ALLOWED_USERS', raising=False)
    event = SimpleNamespace(
        user_id='user', source_type='user',
        quoted_message_id='image',
        reply_token='reply',
    )
    assert recognize.handle_recognize_command(event, text)
    recognize.enqueue_command_task.assert_called_once_with(
        recognize.image_queries,
        event,
        f"score_{command}",
        recognize._score_recognition_queue_task,
        (event, command, 'image', flex),
    )


@pytest.mark.parametrize("text", ["ai-rec", "AI-REC -details", "ai-ocr", "ai-ocr -details"])
def test_removed_ai_commands_do_not_enter_queue(recognize, text):
    assert not recognize.handle_recognize_command(SimpleNamespace(), text)
    recognize.enqueue_command_task.assert_not_called()
    recognize.smart_reply.assert_not_called()


@pytest.mark.parametrize(
    'query,key',
    [
        ('HELP', 'help_index'),
        ('maimai   update', 'maimai_update'),
        ('info song', 'song_info'),
        ('record song', 'song_record'),
        ('records 13+ 2', 'level_records'),
        ('plate 舞神 -uc', 'plate'),
        ('artist', 'search_by_artist'),
        ('not-a-command', None),
    ],
)
def test_help_aliases(query, key):
    assert detect_command_help_key(query) == key


def test_bare_blank_title_commands_are_not_treated_as_missing_parameters():
    assert detect_missing_param_help_key('info') is None
    assert detect_missing_param_help_key('record') is None


def test_song_record_route_and_handler_accept_bare_command(monkeypatch):
    route = next(cmd for cmd in CORE_COMMANDS if cmd.name == "song_record")
    assert route.try_match("record")
    assert route.try_match("record 白ゆき")
    get_song_record = AsyncMock(return_value="song-record")
    monkeypatch.setattr(web_tasks, "get_song_record", get_song_record)
    monkeypatch.setattr(web_tasks, "track_event", Mock())
    monkeypatch.setattr(web_tasks, "smart_reply", Mock())
    ctx = SimpleNamespace(
        text='record',
        user_id='user',
        id_use='user',
        mai_ver_use='jp',
        reply_token='reply',
        source_type='user',
    )
    route.handler(ctx)
    get_song_record.assert_awaited_once_with('user', 'user', '', 'jp')


def test_help_messages_and_unknown_key():
    for key in ('help_index', 'b_records', 'bind', 'calc_notes'):
        message = command_help_message(key)
        from gateways.cards.render import render
        message=render(message,"en")
        assert message["altText"]
        assert message["contents"]["type"] == ("carousel" if key == "b_records" else "bubble")
    assert command_help_message('not-a-command') is None


def test_generated_fix_command_round_trip():
    judgement = {
        name: dict(critical_perfect=100, perfect=5, great=2, good=1, miss=0) for name in JUDGEMENT_ROWS
    }
    for title in ('Alpha Beta', ''):
        command = build_fix_command(judgement, title, 99.1234)
        assert parse_fix_record_command(command) == (title, 99.1234, judgement)


def test_comma_percentage_and_legacy_chart_suffix():
    command = '\n'.join(['fix-ocr Alpha [DX]', '100,5000%', *(['1/2/3/4/5'] * 5)])
    title, score, rows = parse_fix_record_command(command)
    assert (title, score) == ('Alpha', 100.5)
    assert rows['break']['miss'] == 5


@pytest.mark.parametrize('achievement', ['102%', '-1', 'nan', '99.12345%'])
def test_invalid_fix_achievement(achievement):
    command = '\n'.join(['fix-ocr Alpha', achievement, *(['0/0/0/0/0'] * 5)])
    with pytest.raises(ValueError, match='achievement'):
        parse_fix_record_command(command)


def test_invalid_fix_rows_and_non_commands():
    for command in ('', 'fix-ocr-help', 'info Alpha'):
        assert parse_fix_record_command(command) is None
    with pytest.raises(ValueError, match='five judgement rows'):
        parse_fix_record_command('fix-ocr Alpha\n100%')
    command = '\n'.join(['fix-ocr Alpha', '100%', '1/2/3/4', *(['0/0/0/0/0'] * 4)])
    with pytest.raises(ValueError, match='slash-separated integers'):
        parse_fix_record_command(command)


def test_prefix_grammar_and_screenshot_name():
    import re

    from gateways.commands import parse_action
    from modules.commands.command_parsers import (
        command_argument,
        parse_level_records_query,
        parse_plate_query,
    )
    from modules.commands.registry import CORE_COMMANDS
    from shared.channel_protocol import SCREENSHOT_COMMAND, chat_command

    for old in ("L9 record", "L9 info", "13 records", "14 levels", "真極 plate", "PRiSM ver", "14 sss prog"):
        assert not any(c.try_match(old) is not None for c in CORE_COMMANDS)
    assert not re.fullmatch(SCREENSHOT_COMMAND, "rec")
    assert re.fullmatch(SCREENSHOT_COMMAND, "ocr -details")
    assert command_argument(chat_command("rcd Last Samurai")) == "Last Samurai"
    assert parse_level_records_query(chat_command("rcds 14+ 2")) == ("14+", 2)
    assert parse_plate_query("plate 真極 -uc") == ("真極", "uncleared")
    for name, key in [("ocr", "score_recognition"), ("rcd", "song_record"), ("rcds", "level_records"),
                      ("info", "song_info"), ("prog", "level_rank_progress")]:
        assert parse_action("help " + name)["topic"] == key


def test_level_list_and_scores_are_separate(monkeypatch):
    from modules.commands import handlers
    from shared.channel_protocol import chat_command

    listing, records = AsyncMock(), AsyncMock()
    monkeypatch.setattr(handlers, "generate_level_rank_progress", listing)
    monkeypatch.setattr(handlers, "generate_level_records", records)
    for text, key in [("lv 13+", "level_rank_list"), ("records 13.6", "level_records")]:
        route = next(c for c in CORE_COMMANDS if c.try_match(chat_command(text)) is not None)
        assert route.name == key
        route.handler(SimpleNamespace(user_id="self", id_use="self", mai_ver="jp", mai_ver_use="jp", text=text))
    listing.assert_awaited_once_with("self", "self", "13+", ver="jp")
    records.assert_awaited_once_with("self", "self", "13.6", "jp", 1)

@pytest.mark.parametrize("provider", ["line", "qq", "discord"])
@pytest.mark.parametrize("text", ["sync", "update", "maimai update"])
def test_public_sync_is_sender_only(monkeypatch, provider, text):
    from unittest.mock import AsyncMock

    from modules.commands import web_tasks
    from modules.commands.registry import CORE_COMMANDS
    from modules.platform import control
    from shared.channel_protocol import chat_command

    event = dict(scope="group", subject="sender", mentioned=True, text=text)
    decision = control.match({}, event, "zh", provider=provider)
    assert decision.name == "maimai_update" and decision.allowed and not decision.reply
    rules = {"maimai_update": dict(control.DEFAULT, group=False)}
    assert not control.match(rules, event, "zh", provider=provider).allowed
    command = next(cmd for cmd in CORE_COMMANDS if cmd.name == decision.name)
    assert command.try_match(chat_command(decision.text)) is not None
    assert dispatch._mention_error(command, SimpleNamespace(has_other_mention=True)) is not None
    ctx = SimpleNamespace(user_id="sender", source_type="group", mai_ver="intl", reply_token="reply")
    sync = AsyncMock(return_value=dict(success=True, rating=15800, func_status={"Best Records":True, "User Info":True}))
    image = AsyncMock()
    reply = Mock()
    monkeypatch.setattr(web_tasks, "sync_maimai_user_data", sync)
    monkeypatch.setattr(web_tasks, "get_user", lambda _: {})
    monkeypatch.setattr(web_tasks, "sync_result", lambda **kwargs: {"type": "sync"})
    monkeypatch.setattr(web_tasks, "track_event", Mock())
    monkeypatch.setattr(web_tasks, "smart_reply", reply)
    monkeypatch.setattr(web_tasks, "generate_records", image)
    command.handler(ctx)
    sync.assert_awaited_once_with("sender", "intl")
    image.assert_not_awaited()
    assert reply.call_args.args[2] == [{"type": "sync"}]


@pytest.mark.parametrize("provider,room", [("line", None), ("qq", "group"), ("discord", "channel")])
def test_ocr_prompt_explains_next_photo_and_mentions(recognize, monkeypatch, provider, room):
    event = SimpleNamespace(provider=provider, conversation=room, user_id="sender",
                            source_type="user", reply_token="reply")
    monkeypatch.setattr("modules.messages.results.select_text", lambda value, _: value["zh"])
    assert recognize.handle_recognize_command(event, "ocr")
    prompt = recognize.smart_reply.call_args.args[2]
    assert prompt["ocr_waiting"] and prompt["tone"] == "info"
    assert prompt["text"].count("30 秒") == 2 and "{command_text}" not in prompt["text"]
    assert ("@机器人" in prompt["text"]) == bool(room)
    recognize.enqueue_command_task.assert_not_called()
