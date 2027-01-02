import asyncio
from http.cookies import SimpleCookie
from unittest.mock import AsyncMock, Mock

import pytest

from modules import maimai_manager as maimai
from modules.maimai import friends


class Response:
    def __init__(self, html='', status=200, error=None):
        self.html, self.status, self.error = html, status, error

    async def __aenter__(self):
        if self.error:
            raise self.error
        return self

    async def __aexit__(self, *args):
        pass

    def raise_for_status(self):
        pass

    async def text(self):
        return self.html


class HangingResponse(Response):
    async def __aenter__(self):
        await asyncio.Event().wait()


class Session:
    def __init__(self, response):
        self.response = response
        self.closed = False
        self.requests = []
        self.cookie_jar = self

    def filter_cookies(self, url):
        return SimpleCookie()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        self.closed = True

    def get(self, url, **kwargs):
        self.requests.append(('get', url, kwargs))
        if url.endswith('/login/'):
            assert 'timeout' not in kwargs
            return self.response
        return Response('<html></html>')

    def post(self, url, **kwargs):
        assert not self.closed
        self.requests.append(('post', url, kwargs))
        return Response()


def install_sessions(monkeypatch, responses):
    sessions = []

    def create(*args, **kwargs):
        assert all(session.closed for session in sessions)
        session = Session(responses[len(sessions)])
        sessions.append(session)
        return session

    monkeypatch.setattr(maimai, '_create_session', create)
    monkeypatch.setattr(friends, '_create_session', create)
    monkeypatch.setattr(maimai.asyncio, 'sleep', AsyncMock())
    return sessions


@pytest.mark.parametrize('entrypoint', [maimai.login_to_maimai, maimai.get_aime_candidates])
@pytest.mark.parametrize('first', [Response(error=TimeoutError())])
def test_failed_session_is_closed_and_fresh_session_used_for_post(monkeypatch, entrypoint, first):
    sessions = install_sessions(monkeypatch, [first, Response('<input name="token" value="fresh">')])
    asyncio.run(entrypoint('test-id', 'test-password'))
    assert len(sessions) == 2
    assert all(session.closed for session in sessions)
    assert not any(method == 'post' for method, _, _ in sessions[0].requests)
    posts = [kwargs for method, _, kwargs in sessions[1].requests if method == 'post']
    assert len(posts) == 1
    assert posts[0]['data']['token'] == 'fresh'


def test_exhaustion_closes_all_three_sessions(monkeypatch):
    sessions = install_sessions(monkeypatch, [Response(error=TimeoutError())] * 3)
    with pytest.raises(RuntimeError, match='after 3 fresh sessions'):
        asyncio.run(maimai.login_to_maimai('test-id', 'test-password'))
    assert len(sessions) == 3
    assert all(session.closed for session in sessions)


@pytest.mark.parametrize('entrypoint', [maimai.login_to_maimai, maimai.get_aime_candidates])
def test_maintenance_does_not_retry_or_submit(monkeypatch, entrypoint):
    sessions = install_sessions(monkeypatch, [Response(status=503)])
    assert asyncio.run(entrypoint('test-id', 'test-password')) == 'MAINTENANCE'
    assert len(sessions) == 1 and sessions[0].closed
    assert len(sessions[0].requests) == 1


@pytest.mark.parametrize('error', [RuntimeError('caller failed'), asyncio.CancelledError()])
def test_caller_failure_or_cancellation_closes_session_without_retry(monkeypatch, error):
    sessions = install_sessions(monkeypatch, [Response('<input name="token" value="fresh">')])

    async def run():
        async with maimai._jp_login_session({}):
            raise error

    with pytest.raises(type(error)):
        asyncio.run(run())
    assert len(sessions) == 1 and sessions[0].closed


def test_cancelled_token_fetch_closes_session_without_retry(monkeypatch):
    sessions = install_sessions(monkeypatch, [Response(error=asyncio.CancelledError())])
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(maimai.login_to_maimai('test-id', 'test-password'))
    assert len(sessions) == 1 and sessions[0].closed


@pytest.mark.parametrize('entrypoint', [maimai.login_to_maimai, maimai.get_aime_candidates])
def test_login_operations_have_ten_second_total_timeout(monkeypatch, entrypoint):
    sessions = install_sessions(monkeypatch, [HangingResponse()])
    monkeypatch.setattr(maimai, 'MAIMAI_LOGIN_TIMEOUT_SECONDS', 0.01)

    with pytest.raises(maimai.MaimaiServiceTimeout, match=r'Maimai login operation exceeded 0\.01s'):
        asyncio.run(entrypoint('test-id', 'test-password'))

    assert len(sessions) == 1
    assert sessions[0].closed


@pytest.mark.parametrize('ver', ['jp', 'intl'])
@pytest.mark.parametrize('failed_page', [None, 'MAINTENANCE'])
def test_friend_records_reject_partial_results(monkeypatch, ver, failed_page):
    sessions = install_sessions(monkeypatch, [Response()])
    page = maimai.etree.HTML('<html></html>')
    fetch = AsyncMock(side_effect=[page, page, failed_page, page, page])
    monkeypatch.setattr(friends, 'fetch_dom', fetch)
    result = asyncio.run(friends.get_friend_records({}, 'test-friend', ver))
    assert result == failed_page
    assert fetch.await_count == 5
    assert sessions[0].closed


def test_friend_info_request_timeout_closes_session(monkeypatch):
    sessions = install_sessions(monkeypatch, [Response()])
    monkeypatch.setattr(Session, 'get', lambda *args, **kwargs: Response(error=TimeoutError()))
    assert asyncio.run(friends.get_friend_info({}, 'test-friend')) == {}
    assert sessions[0].closed


def test_friend_records_request_timeouts_do_not_return_empty_success(monkeypatch):
    sessions = install_sessions(monkeypatch, [Response()])
    monkeypatch.setattr(Session, 'get', lambda *args, **kwargs: Response(error=TimeoutError()))
    assert asyncio.run(friends.get_friend_records({}, 'test-friend')) is None
    assert sessions[0].closed


@pytest.mark.parametrize('entrypoint', [maimai.login_to_maimai, maimai.get_aime_candidates])
def test_missing_token_returns_without_retry(monkeypatch, entrypoint):
    sessions = install_sessions(monkeypatch, [Response('<html>No token</html>')])
    assert asyncio.run(entrypoint('test-id', 'test-password')) == 'RATE_LIMITED'
    assert len(sessions) == 1 and sessions[0].closed
    assert len(sessions[0].requests) == 1
    maimai.asyncio.sleep.assert_not_awaited()


def test_rate_limit_reaches_binding_and_sync_user_message(monkeypatch):
    from modules import image_orchestrator, maimai_sync

    monkeypatch.setattr(
        image_orchestrator,
        'get_multilingual_text',
        lambda texts, uid: texts['zh'],
    )

    monkeypatch.setattr(maimai_sync, "login_to_maimai", AsyncMock(return_value="RATE_LIMITED"))
    monkeypatch.setattr(maimai_sync, "get_user", lambda uid: {"sega_id": "test", "sega_pwd": "test"})
    assert asyncio.run(maimai_sync.process_sega_credentials("user", "id", "pwd")) == "RATE_LIMITED"
    result = asyncio.run(maimai_sync.sync_maimai_user_data("user"))
    assert result["success"] is False and result["status_code"] == 429
    from modules.commands import web_tasks
    message = asyncio.run(web_tasks.maimai_update("user"))
    assert '触发了日服登录速率限制' in message['text']


@pytest.mark.parametrize("case", ["bind", "rebind", "failed_save", "timeout", "partial", "changed"])
def test_saved_binding_syncs_once_with_verified_card(monkeypatch, case):
    from contextlib import nullcontext

    from modules import maimai_sync as sync
    from modules.platform import store

    cookies = {"session": "fixture"}
    saved = {}
    monkeypatch.setattr(sync, "login_to_maimai", AsyncMock(return_value=cookies))
    monkeypatch.setattr(sync.aiohttp, "TCPConnector", lambda **kwargs: None)
    monkeypatch.setattr(sync.aiohttp, "ClientSession", lambda **kwargs: Session(None))
    monkeypatch.setattr(sync, "fetch_dom", AsyncMock(return_value=object()))

    original = "previous" if case == "rebind" else "legacy"

    def save(uid, fields, *, revision):
        assert revision == original and fields["game_revision"] != revision
        if case == "failed_save":
            return False
        saved.update(fields)
        return True

    monkeypatch.setattr(sync, "update_user_fields", save)
    cursor = Mock()
    monkeypatch.setattr(sync, "database_cursor", lambda **kw: nullcontext((None, cursor)))
    monkeypatch.setattr(sync, "lock_user", lambda cur, uid: dict(saved, game_revision="new") if case == "changed" else dict(saved))
    monkeypatch.setattr(sync, "save_user", Mock())
    monkeypatch.setattr(sync, "write_record", Mock())
    monkeypatch.setattr(store, "remember_rating", Mock())
    monkeypatch.setattr(sync, "get_maimai_info", AsyncMock(return_value={"name": "Player", "rating": 15200}))
    monkeypatch.setattr(sync, "get_maimai_records", AsyncMock(return_value=["best"]))
    monkeypatch.setattr(sync, "get_recent_records", AsyncMock(
        return_value=[] if case == "partial" else ["recent"],
        side_effect=TimeoutError if case == "timeout" else None,
    ))

    result = asyncio.run(sync.process_sega_credentials(
        "user", "id", "pwd", ver="intl", aime=2, revision=original
    ))
    sync.login_to_maimai.assert_awaited_once_with("id", "pwd", ver="intl", aime=2)
    if case == "failed_save":
        assert result == "SAVE_FAILED" and not saved
    else:
        assert saved["aime"] == 2 and saved["version"] == "intl"
        if case in ("bind", "rebind"):
            assert result is True
        else:
            assert result == "SYNC_INCOMPLETE"
    for fetch in (sync.get_maimai_info, sync.get_maimai_records, sync.get_recent_records):
        if case == "failed_save":
            fetch.assert_not_awaited()
        else:
            fetch.assert_awaited_once_with(cookies, "intl")
    if case in ("bind", "rebind"):
        assert sync.write_record.call_count == 2
        sync.write_record.assert_any_call("user", ["best"], cursor=cursor)
        sync.write_record.assert_any_call("user", ["recent"], recent=True, cursor=cursor)
        store.remember_rating.assert_called_once_with("user", 15200, cursor=cursor)
        assert sync.save_user.call_args.args[1]["last_update"]
    else:
        sync.write_record.assert_not_called()
        sync.save_user.assert_not_called()
        store.remember_rating.assert_not_called()


@pytest.mark.parametrize("phase", ["login", "fetch"])
def test_score_sync_has_shared_login_and_fetch_timeout(monkeypatch, phase):
    from modules import maimai_sync

    async def blocked(*args, **kwargs):
        await asyncio.sleep(1)

    monkeypatch.setattr(maimai, "MAIMAI_LOGIN_TIMEOUT_SECONDS", 0.02)
    monkeypatch.setattr(maimai_sync, "get_user", lambda uid: {"sega_id": "test", "sega_pwd": "test"})
    monkeypatch.setattr(
        maimai_sync,
        "login_to_maimai",
        blocked if phase == "login" else AsyncMock(return_value={"cookie": "value"}),
    )
    for name in ("get_maimai_info", "get_maimai_records", "get_recent_records"):
        monkeypatch.setattr(maimai_sync, name, blocked)
    with pytest.raises(maimai.MaimaiServiceTimeout, match="login and score fetch operation"):
        asyncio.run(maimai_sync.sync_maimai_user_data("user"))


@pytest.mark.parametrize('friend', [True, False])
def test_score_pages_keep_icon_order_and_dx_score(monkeypatch, friend):
    from lxml import etree

    from modules.maimai import records

    source = friends if friend else records
    monkeypatch.setattr(source, '_create_session', lambda *args, **kwargs: Session(None))
    icons = '<img class="h_30" src="/music_icon_fs.png"><img class="h_30" src="/music_icon_fc.png">'
    detail = (
        f'<table><tr><td class="basic_score_label">99%</td><td class="basic_score_label">98%</td>'
        f'<td class="t_r f_0">{icons}</td></tr></table>'
        if friend
        else f'<div class="music_score_block w_112">98%</div><div class="music_score_block w_190"><img>1,234</div>{icons}'
    )
    first = etree.HTML(
        '<div class="w_450 music_basic_score_back"><div class="music_name_block">Song</div>'
        f'<img class="music_kind_icon" src="/dx.png?v=1">{detail}</div>'
    )
    pages = [first] + [etree.HTML('<html></html>') for _ in range(4)]
    monkeypatch.setattr(source, 'fetch_dom', AsyncMock(side_effect=pages))
    result = asyncio.run(friends.get_friend_records({}, 'test') if friend else records.get_maimai_records({}))
    assert result == [
        dict(
            name='Song',
            difficulty='basic',
            type='dx',
            score='98%',
            dx_score='' if friend else '1234',
            score_icon='',
            combo_icon='fc',
            sync_icon='fs',
        )
    ]


@pytest.mark.parametrize("name,rating", [("", "15600"), ("Player", ""), ("Player", "invalid"), ("Player", "0")])
def test_profile_parser_rejects_missing_fields_without_making_up_zero(monkeypatch, name, rating):
    from lxml import etree

    from modules.maimai import records

    monkeypatch.setattr(records, "_create_session", lambda *args, **kwargs: Session(None))
    page = etree.HTML(f'<div class="name_block">{name}</div><div class="rating_block">{rating}</div>')
    monkeypatch.setattr(records, "fetch_dom", AsyncMock(return_value=page))
    profile = asyncio.run(records.get_maimai_info({}))
    if rating == "0":
        assert profile["rating"] == "0" and profile["name"] == "Player"
        assert "trophy_content" not in profile and "icon_url" not in profile
    else:
        assert profile == {}


@pytest.mark.parametrize("profile,best,recent", [
    ({"name": "NAME_ERROR", "rating": "0"}, [1], [2]),
    ({"name": "Player", "rating": "ERROR"}, [1], [2]),
    ({"rating": "15600"}, [1], [2]),
    ({"name": "Player", "rating": "15600"}, [], [2]),
    ({"name": "Player", "rating": "15600"}, [1], []),
    ({"error": "MAINTENANCE"}, [1], [2]),
])
def test_incomplete_manual_sync_does_not_write_anything(monkeypatch, profile, best, recent):
    from modules import maimai_sync as sync

    monkeypatch.setattr(sync, "get_user", lambda _: {"sega_id": "id", "sega_pwd": "pwd"})
    monkeypatch.setattr(sync, "login_to_maimai", AsyncMock(return_value={"session": "fixture"}))
    monkeypatch.setattr(sync, "get_maimai_info", AsyncMock(return_value=profile))
    monkeypatch.setattr(sync, "get_maimai_records", AsyncMock(return_value=best))
    monkeypatch.setattr(sync, "get_recent_records", AsyncMock(return_value=recent))
    monkeypatch.setattr(sync, "database_cursor", Mock(side_effect=AssertionError("unexpected write")))
    result = asyncio.run(sync.sync_maimai_user_data("player"))
    assert not result["success"] and result["status_code"] in (502, 503)
    sync.database_cursor.assert_not_called()


def test_incomplete_sync_reports_failure_and_never_generates_a_b50(monkeypatch):
    from modules.commands import web_tasks

    monkeypatch.setattr(web_tasks, "get_user", lambda _: {})
    monkeypatch.setattr(web_tasks, "sync_maimai_user_data", AsyncMock(return_value={
        "success": False, "error": "Data fetch incomplete", "rating": "0",
        "func_status": {"User Info": True, "Best Records": True, "Recent Records": False},
    }))
    monkeypatch.setattr(web_tasks, "track_event", Mock())
    monkeypatch.setattr(web_tasks, "generate_records", AsyncMock())
    monkeypatch.setattr(web_tasks, "status", lambda title, body, user, tone: body["zh"])
    result = asyncio.run(web_tasks.maimai_update("user", trigger="user"))
    assert "已保留" in result
    web_tasks.generate_records.assert_not_called()
    assert web_tasks.track_event.call_args.kwargs["metadata"]["success"] is False
