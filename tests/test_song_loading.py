"""Button entry points show loading before rendering, without live LINE calls."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from gateways.commands import parse_action
from modules.messages import actions as postback


@pytest.fixture(autouse=True)
def offline_postback(monkeypatch):
    monkeypatch.setattr("modules.platform.store.one", lambda query, params: (params[0],))
    monkeypatch.setattr(postback, "get_user_field", lambda *_: "jp")
    monkeypatch.setattr(postback, "smart_reply", Mock())


@pytest.mark.parametrize(
    'command,kind', [('search-song abc123', 'info'), ('search-record abc123&id_use=target', 'record')]
)
@pytest.mark.parametrize('source_type', ['user', 'group'])
def test_song_buttons_show_loading_before_render(command, kind, source_type, monkeypatch):
    events = []

    async def info(*args):
        events.append('info')
        return 'image'

    async def record(*args):
        events.append('record')
        assert args[:2] == ('sender', 'target')
        return 'image'

    monkeypatch.setattr(postback, "show_loading", lambda uid: events.append(("loading", uid)))
    monkeypatch.setattr(postback, "search_song_by_id", info)
    monkeypatch.setattr(postback, "get_song_record_by_id", record)
    event = SimpleNamespace(user_id='sender', source_type=source_type, reply_token='reply')
    event.action = parse_action(command)
    postback.handle_action(event)
    assert events == ([('loading', 'sender'), kind] if source_type == 'user' else [kind])
    postback.smart_reply.assert_called_once()


def test_repeated_button_starts_loading_and_renders_again(monkeypatch):
    events = []

    async def info(*args):
        events.append('render')
        return 'image'

    monkeypatch.setattr(postback, "show_loading", lambda uid: events.append("loading"))
    monkeypatch.setattr(postback, "search_song_by_id", info)
    event = SimpleNamespace(user_id='sender', source_type='user', reply_token='reply')
    for _ in range(2):
        event.action = parse_action('search-song abc123')
        postback.handle_action(event)
    assert events == ['loading', 'render', 'loading', 'render']
    assert postback.smart_reply.call_count == 2


def test_note_button_calculates_on_every_click(monkeypatch):
    monkeypatch.setattr(postback, "calc_by_id", Mock(return_value="notes"))
    event = SimpleNamespace(user_id='sender', source_type='user', reply_token='reply')
    for _ in range(2):
        event.action = parse_action('calc-song abc123')
        postback.handle_action(event)
    assert postback.calc_by_id.call_count == 2
    postback.calc_by_id.assert_called_with('sender', 'abc123', 'jp')
    assert postback.smart_reply.call_count == 2
