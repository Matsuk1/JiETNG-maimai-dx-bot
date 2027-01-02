"""Exercise the JP gate with fake upstream responses only."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from modules import maimai_manager, maimai_sync
from modules.maimai import jp_access, transport
from modules.platform import game_friends, score_sheet, service, store

LIMIT = "<div>エラーコード：<span>200001</span></div><div>短時間の連続アクセスにより接続が制限されました。</div>"
LOGIN = '<input name="token" value="fixture">'
JP = "https://maimaidx.jp/maimai-mobile/playerData/"


@pytest.fixture(autouse=True)
def clock(tmp_path, monkeypatch):
    now = SimpleNamespace(value=100000)
    monkeypatch.setattr(jp_access, "time", SimpleNamespace(time=lambda: now.value))
    monkeypatch.setattr(jp_access, "STATE", tmp_path / "jp-access-until")
    return now


class Page:
    status = 200

    def __init__(self, html):
        self.html = html

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        pass

    async def text(self):
        return self.html

    def raise_for_status(self):
        pass


class Session(Page):
    def __init__(self, *pages):
        self.pages = iter(pages)
        self.calls = []
        self.cookie_jar = self

    def filter_cookies(self, url):
        return {}

    def get(self, url, **kwargs):
        self.calls.append(url)
        return Page(next(self.pages))

    post = get


@pytest.mark.parametrize("method", [maimai_manager.login_to_maimai, maimai_manager.get_aime_candidates])
@pytest.mark.parametrize("stage", [0, 1, 2])
def test_auth_restriction_never_retries_or_continues(monkeypatch, method, stage):
    session = Session(*[LOGIN, "ok"][:stage], LIMIT)
    create = Mock(return_value=session)
    monkeypatch.setattr(maimai_manager, "_create_session", create)
    with pytest.raises(jp_access.JPAccessRestricted):
        asyncio.run(method("id", "pwd"))
    assert jp_access.paused()
    with pytest.raises(jp_access.JPAccessRestricted):
        asyncio.run(maimai_manager.login_to_maimai("other", "pwd"))
    assert len(session.calls) == stage + 1
    create.assert_called_once()


def test_dom_gate_only_blocks_jp_game_requests():
    session = Session("<div>200001</div>", "エラーコード：2000010", LIMIT, LIMIT, LIMIT)
    for _ in range(2):
        asyncio.run(transport.fetch_dom(session, JP))
        assert not jp_access.paused()
    with pytest.raises(jp_access.JPAccessRestricted):
        asyncio.run(transport.fetch_dom(session, JP))
    with pytest.raises(jp_access.JPAccessRestricted):
        asyncio.run(transport.fetch_dom(session, JP))
    assert not jp_access.paused("intl")
    asyncio.run(transport.fetch_dom(session, "https://maimaidx-eng.com/maimai-mobile/", "intl"))
    asyncio.run(transport.fetch_dom(session, "https://location.am-all.net/alm/location"))
    assert len(session.calls) == 5


def test_persistent_pause_one_probe_and_no_stale_unlock(clock):
    jp_access.STATE.write_text(str(clock.value + 1))
    assert jp_access.PAUSE_SECONDS == 900
    assert jp_access.paused()
    clock.value += 1

    def start(_):
        try:
            return jp_access.begin_login()
        except jp_access.JPAccessRestricted:
            return None

    with ThreadPoolExecutor(max_workers=8) as pool:
        leases = list(filter(None, pool.map(start, range(16))))
    assert len(leases) == 1
    jp_access.pause()
    with pytest.raises(jp_access.JPAccessRestricted):
        jp_access.confirm_login(leases[0])
    assert jp_access.paused()


@pytest.mark.parametrize("page", [LOGIN, LIMIT, "<html>no login token</html>"])
def test_recovery_on_demand_only(clock, monkeypatch, page):
    jp_access.pause()
    clock.value += jp_access.PAUSE_SECONDS - 1
    session = Session(page, "ok", "ok")
    monkeypatch.setattr(maimai_manager, "_create_session", lambda: session)
    with pytest.raises(jp_access.JPAccessRestricted):
        asyncio.run(maimai_manager.login_to_maimai("id", "pwd"))
    assert not session.calls
    clock.value += 1
    if page == LOGIN:
        asyncio.run(maimai_manager.login_to_maimai("id", "pwd"))
        assert not jp_access.STATE.exists()
        assert len(session.calls) == 3
    else:
        with pytest.raises(jp_access.JPAccessRestricted):
            asyncio.run(maimai_manager.login_to_maimai("id", "pwd"))
        assert len(session.calls) == 1
        if page == LIMIT:
            clock.value += jp_access.PAUSE_SECONDS - 1
        assert jp_access.paused()


def test_mid_sync_restriction_preserves_all_data_and_stops_other_users(monkeypatch):
    async def restricted(*args):
        return await transport.fetch_dom(Session(LIMIT), JP)

    monkeypatch.setattr(maimai_sync, "get_user", lambda uid: {"sega_id": "id", "sega_pwd": "pwd"})
    monkeypatch.setattr(maimai_sync, "login_to_maimai", AsyncMock(return_value={"cookie": "test"}))
    monkeypatch.setattr(maimai_sync, "get_maimai_info", AsyncMock(return_value={"name": "A", "rating": 1}))
    monkeypatch.setattr(maimai_sync, "get_maimai_records", restricted)
    monkeypatch.setattr(maimai_sync, "get_recent_records", AsyncMock(return_value=[{}]))
    monkeypatch.setattr(maimai_sync, "database_cursor", Mock(side_effect=AssertionError("unexpected write")))
    for uid in ("first", "second"):
        error = asyncio.run(maimai_sync.sync_maimai_user_data(uid))
        assert error["status_code"] == 429 and error["message"] == jp_access.MESSAGE
    maimai_sync.login_to_maimai.assert_awaited_once()
    maimai_sync.database_cursor.assert_not_called()


def test_paused_web_api_and_friend_updates_do_not_consume_quota(monkeypatch):
    jp_access.pause()
    monkeypatch.setattr(store, "limit", Mock())
    p = SimpleNamespace(id="id", uid="uid", region="jp")
    game = object.__new__(game_friends.GameFriends)
    game.player, game.available, game.roster = p, True, None
    for action in (lambda: service.sync(p), lambda: score_sheet.sync_song(p, "title", "dx"), game.refresh):
        with pytest.raises(store.TooMany, match="日服访问受限"):
            action()
    store.limit.assert_not_called()


def test_chat_sync_skips_queue_and_reports_restriction(monkeypatch):
    from modules.commands import dispatch, web_tasks
    from modules.i18n import command_language

    jp_access.pause()
    monkeypatch.setattr(dispatch, "smart_reply", Mock())
    monkeypatch.setattr(dispatch, "require_command_access", Mock())
    monkeypatch.setattr(dispatch, "enqueue_command_task", Mock())
    monkeypatch.setattr(web_tasks, "get_user", Mock(return_value={}))
    cmd = SimpleNamespace(name="maimai_update", self_only=True, mention_queryable=False)
    ctx = SimpleNamespace(user_id="u", source_type="user", reply_token="t", mai_ver="jp", has_other_mention=False)
    lang = command_language.set("zh")
    try:
        dispatch._dispatch_match(cmd, ctx)
        message = asyncio.run(web_tasks.maimai_update("u"))
    finally:
        command_language.reset(lang)
    assert message["text"] == jp_access.MESSAGE
    assert dispatch.smart_reply.call_args.args[2] == message
    dispatch.enqueue_command_task.assert_not_called()


def test_binding_keeps_international_choice(monkeypatch):
    from flask import Flask

    from modules.api.account import _aime_preview

    jp_access.pause()
    app = Flask(__name__)
    for intl in (None, [{"idx": "0"}]):
        lookup = AsyncMock(side_effect=[jp_access.JPAccessRestricted(), intl])
        monkeypatch.setattr(maimai_sync, "get_aime_candidates", lookup)
        with app.test_request_context("/"):
            result = app.make_response(_aime_preview("u", "id", "pwd", "zh"))
        if intl:
            assert result.json["candidates"][0]["ver"] == "intl"
            assert result.json["notice"] == jp_access.MESSAGE
        else:
            assert result.status_code == 429 and result.json["message"] == jp_access.MESSAGE


def test_probe_does_not_release_other_logins_before_aime(clock, monkeypatch):
    jp_access.pause()
    clock.value += 900

    class RestrictedAime(Session):
        def post(self, url, **kwargs):
            with pytest.raises(jp_access.JPAccessRestricted):
                jp_access.begin_login()
            return super().post(url, **kwargs)

    session = RestrictedAime(LOGIN, "ok", LIMIT)
    monkeypatch.setattr(maimai_manager, "_create_session", lambda: session)
    with pytest.raises(jp_access.JPAccessRestricted):
        asyncio.run(maimai_manager.login_to_maimai("id", "pwd"))
    assert len(session.calls) == 3
    clock.value += 899
    assert jp_access.paused()
