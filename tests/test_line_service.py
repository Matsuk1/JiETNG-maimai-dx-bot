"""Two-process LINE contract tests. No LINE account or Internet connection required."""

import base64
import hmac
import json
import secrets
import threading
from contextlib import nullcontext
from unittest.mock import Mock

import pytest

from gateways import line
from gateways.app import app
from modules.application import create_app
from modules.messages import actions as postback
from modules.messages import text
from modules.platform import commands as operations
from modules.platform.commands import Interaction
from modules.task_runtime import task_context

UID = "U" + "a" * 32
TARGET = "U" + "b" * 32
AUTH = {"Authorization": "Bearer " + "x" * 40}


@pytest.fixture
def client(monkeypatch):
    for k, v in dict(
        PROVIDER="line",
        LINE_SECRET="test-only",
        LINE_ACCESS_TOKEN="fixture",
        CHANNEL_KEY="x" * 40,
        CORE_URL="http://core",
        JIETNG_LINE_KEY="x" * 40,
        JIETNG_LINE_GATEWAY_URL="http://line",
    ).items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(line, "send", Mock())
    return app.test_client()


def test_core_has_no_public_line_entry_points_even_with_delivery(client, monkeypatch):
    api = create_app().test_client()
    for path in ("/linebot/webhook", "/linebot/liff/session"):
        assert api.post(path, json={}).status_code == 404
    assert api.get("/linebot/liff").status_code == 404
    lookup = Mock()
    monkeypatch.setattr(operations.accounts, "by_identity", lookup)
    for op in ("access", "commands", "result", "disconnect"):
        path = "/internal/v3/channels/line/" + op
        assert api.post(path, json={}).status_code == 401
        assert api.post(path, headers=AUTH, json={"events": []}).status_code == 400
    data = dict(subject=UID, scope="group", conversation="test", receipt="receipt")
    assert (
        api.post(
            "/internal/v3/channels/line/commands",
            headers=AUTH,
            json=dict(
                data, operation="action", action=dict(name="permission", decision="accept", request_id="abc")
            ),
        ).status_code
        == 400
    )
    assert (
        api.post(
            "/internal/v3/channels/line/commands",
            headers=AUTH,
            json=dict(data, operation="nearby", latitude=91, longitude=0),
        ).status_code
        == 400
    )
    assert (
        api.post(
            "/internal/v3/channels/line/commands", headers=AUTH, json=dict(data, text="ocr", quote="../123")
        ).status_code
        == 400
    )
    lookup.assert_not_called()


def test_core_cannot_replay_replies(client):
    path = "/internal/line/reply"
    data = dict(receipt="test", messages=[dict(type="text", text="hi")])
    assert client.post(path, json=data).status_code == 401
    assert client.post(path, json=data, headers=AUTH).status_code == 404
    line.send.assert_not_called()


def test_download_rejects_untrusted_paths_and_large_chunked_images(client, monkeypatch):
    path = "/internal/line/content"
    response = Mock(status_code=200)
    response.iter_content.return_value = [b"123", b"456"]
    get = Mock(return_value=nullcontext(response))
    monkeypatch.setattr(line.requests, "get", get)
    monkeypatch.setattr(line, "LIMIT", 5)
    assert client.post(path, json=dict(message_id="123")).status_code == 401
    assert client.post(path, json=dict(message_id="../123"), headers=AUTH).status_code == 400
    get.assert_not_called()
    assert client.post(path, json=dict(message_id="123"), headers=AUTH).status_code == 413
    assert get.call_args.args[0] == "https://api-data.line.me/v2/bot/message/123/content"
    response.iter_content.return_value = [b"123"]
    assert client.post(path, json=dict(message_id="123"), headers=AUTH).data == b"123"


@pytest.mark.parametrize("upstream,expected", [
    (400, 410), (404, 410), (410, 410), (413, 413),
    (202, 502), (302, 502), (403, 502), (429, 502), (503, 502),
])
def test_line_content_errors_do_not_become_images(client, monkeypatch, upstream, expected):
    response = Mock(status_code=upstream)
    monkeypatch.setattr(line.requests, "get", Mock(return_value=nullcontext(response)))
    reply = client.post("/internal/line/content", json=dict(message_id="123"), headers=AUTH)
    assert reply.status_code == expected
    response.iter_content.assert_not_called()


@pytest.mark.parametrize("code,title,alert", [
    (410, "原图无法获取", False),
    (413, "图片过大", False),
    (502, "图片暂时无法下载", True),
])
def test_line_download_failure_gives_recovery_instead_of_running_ocr(monkeypatch, code, title, alert):
    from modules.clients import using_client
    from modules.clients.line import profile
    from modules.clients.line.adapter import line_client
    from modules.commands import recognition

    response = Mock(status_code=code)
    response.raise_for_status.side_effect = line.requests.HTTPError("gateway error")
    monkeypatch.setattr(profile, "request_delivery", Mock(return_value=nullcontext(response)))
    monkeypatch.setattr(recognition, "notify_admins_error", Mock())
    monkeypatch.setattr(recognition, "recognize_score_image_bytes", Mock())
    monkeypatch.setattr(recognition, "smart_reply", Mock())
    with using_client(line_client, "zh"):
        event = Mock(user_id="guest:test", source_type="user", reply_token="test", provider="line")
        recognition._score_recognition_queue_task(event, "ocr", "123", details=True)
    recognition.recognize_score_image_bytes.assert_not_called()
    assert recognition.notify_admins_error.called == alert
    recognition.smart_reply.assert_called_once()
    message, = recognition.smart_reply.call_args.args[2]
    assert message["title"] == title
    assert "ocr -details" in message["text"]
    assert "过期" not in message["text"] or code == 410


def test_ocr_recovery_messages_are_localized():
    from modules.i18n import language_codes
    from modules.messages.image_errors import image_failure

    for reason in ("unavailable", "too_large", "invalid", "download", "result"):
        for provider in ("line", "qq", "discord"):
            bodies = set()
            for lang in language_codes():
                message = image_failure(reason, "ocr", provider, lang, group=True)
                assert message["title"] and message["text"]
                if reason != "result":
                    assert "ocr" in message["text"]
                assert "{" not in message["text"]
                if reason == "too_large":
                    assert ("20 MB" if provider == "line" else "8 MB") in message["text"]
                bodies.add(message["text"])
            assert len(bodies) == len(language_codes())


def test_outbound_allowlist_and_minimal_profile(client, monkeypatch):
    get = Mock(
        return_value=Mock(
            json=lambda: dict(displayName="Player", pictureUrl="pic", language="ko", statusMessage="private")
        )
    )
    monkeypatch.setattr(line.requests, "get", get)

    def send(path, **kw):
        return client.post("/internal/line/" + path, headers=AUTH, json=dict(subject=UID, **kw))

    assert send("profile").json == dict(displayName="Player", pictureUrl="pic", language="ko")
    assert send("menu", menu="../abc").status_code == 404
    assert send("account", menu="richmenu-test").status_code == 400
    assert send("other").status_code == 404
    assert send("loading").status_code == 204
    line.send.assert_called_once_with("chat/loading/start", chatId=UID, loadingSeconds=20)
    assert send("push", messages=[{"type": "text", "text": "hi"}]).status_code == 204
    assert line.send.call_args.kwargs["to"] == UID
    post = Mock()
    monkeypatch.setattr(line.requests, "post", post)
    monkeypatch.setenv(
        "LINE_MENUS",
        json.dumps(dict(enabled=True, menus={"ko": {"main": "richmenu-123", "start": "richmenu-456"}})),
    )
    assert send("account", bound=True, language="ko", menu="../abc").status_code == 204
    assert post.call_args.args[0] == line.API + "user/" + UID + "/richmenu/richmenu-123"
    assert send("account", bound=False, language="ko").status_code == 204
    assert post.call_args.args[0].endswith("/richmenu/richmenu-456")


def test_mentions_utf16_and_private_actions_never_run_in_groups(client, monkeypatch):
    core = Mock(return_value=Mock(status_code=200, json=lambda: dict(messages=[])))
    monkeypatch.setattr(line, "core", core)
    src = dict(type="room", roomId="room", userId=UID)

    def handle(**event):
        line.process(dict(source=src, replyToken="token", **event))

    mention = dict(index=3, length=4, type="user", userId=TARGET)
    for items in ([mention, mention], [dict(mention, type="all")], [dict(mention, index=1)]):
        handle(type="message", message=dict(text="😀 @Bob b50", mention=dict(mentionees=items)))
    handle(type="postback", postback=dict(data="player:login"))
    core.assert_not_called()
    handle(type="message", message=dict(text="😀 @Bob b50", mention=dict(mentionees=[mention])))
    assert core.call_args.args == ("channels/line/commands",)
    assert core.call_args.kwargs["text"] == "😀  b50"
    assert core.call_args.kwargs["target"] == TARGET and core.call_args.kwargs["conversation"] == "room"
    assert core.call_args.kwargs["scope"] == "room"


def test_real_async_ingress_orders_and_deduplicates(client, monkeypatch):
    complete = threading.Event()
    got = []

    def process(event):
        got.append(event["type"])
        if event["type"] == "message":
            raise ValueError("one item failed")
        complete.set()

    monkeypatch.setattr(line, "process", process)

    def event(kind):
        return dict(type=kind, webhookEventId=secrets.token_hex(12), source={"type": "user", "userId": UID})

    first = event("message")
    body = json.dumps(dict(events=[first, first, event("follow")])).encode()
    sig = base64.b64encode(hmac.digest(b"test-only", body, "sha256")).decode()
    assert (
        client.post(
            "/linebot/webhook", data=body, content_type="application/json", headers={"X-Line-Signature": sig}
        ).status_code
        == 200
    )
    assert complete.wait(3)
    assert got == ["message", "follow"]


def test_group_guest_and_image_task_context(client, monkeypatch):

    handle = Mock()
    monkeypatch.setitem(operations.handlers, "command", handle)
    monkeypatch.setattr(operations, "track_event", Mock())
    monkeypatch.setattr(operations.accounts, "by_identity", Mock(return_value=None))
    api = create_app().test_client()
    monkeypatch.setattr(operations, "preferred", lambda *_: "en")
    data = dict(subject=UID, scope="group", conversation="group", receipt="abc", text="b50")
    assert api.post("/internal/v3/channels/line/commands", headers=AUTH, json=data).status_code == 200
    operations.accounts.by_identity.assert_called_once_with("line", UID)
    interaction = handle.call_args.args[0]
    assert interaction.user_id.startswith("guest:") and UID not in interaction.user_id
    ctx = task_context((object(), interaction))
    assert ctx.reply_token.subject == UID and ctx.source_type == "group"


def test_postback_rechecks_updated_privacy(client, monkeypatch):
    monkeypatch.setattr("modules.platform.store.one", lambda *_: (TARGET,))
    monkeypatch.setattr(
        postback, "get_user_field", lambda uid, k, *args: False if k == "allow_mention_score_query" else "jp"
    )
    monkeypatch.setattr(postback, "smart_reply", Mock())
    monkeypatch.setattr(postback, "get_song_record_by_id", Mock())
    monkeypatch.setattr(text, "mention_not_allowed", lambda uid: "blocked")
    event = Interaction(UID, "group", "abc")
    event.action = dict(
        name="record", song_id="abc123", target_profile="042c7b75-ab2a-4eb7-a5bd-5c755a52377f"
    )
    postback.handle_action(event)
    postback.get_song_record_by_id.assert_not_called()
    assert postback.smart_reply.call_args.kwargs["addition"] is False


def test_search_and_score_rows_open_the_matching_chart():
    from gateways.line_ui import view

    base = dict(language="ko", origin="https://example.test", linked=True, text="demo")
    result = view(
        dict(base, command="song", songs=[dict(id="abc123", title="demo", artist="music", type="dx")])
    )
    assert result[0]["contents"]["body"]["contents"][1]["action"]["data"] == "search-song abc123"
    page = view(
        dict(
            base,
            command="b50",
            profile=dict(name="Player"),
            total=1,
            offset=0,
            records=[
                dict(song_id="abc123", name="demo", difficulty="MASTER", score="99%", ra=200, cover_name=None)
            ],
        )
    )
    assert page[0]["contents"]["body"]["contents"][1]["action"]["data"] == "search-record abc123"


def test_liff_only_exchanges_the_verified_identity(client, monkeypatch):
    monkeypatch.setenv("LIFF_ID", "test-id")
    monkeypatch.setenv("LIFF_CHANNEL_ID", "test")
    monkeypatch.setattr(
        line,
        "core",
        Mock(
            return_value=Mock(status_code=200, json=lambda: {"redirect": "/player/settings"})
        ),
    )
    verify = Mock(side_effect=ValueError("invalid"))
    monkeypatch.setattr(line, "verify_liff_id_token", verify)
    data = dict(action="settings", id_token="id-token", subject=TARGET)
    assert client.post("/linebot/liff/session", json=data).status_code == 401
    line.core.assert_not_called()
    verify.side_effect = None
    verify.return_value = UID
    response = client.post("/linebot/liff/session", json=data)
    assert response.json["redirect"] == "/player/settings"
    line.core.assert_called_once_with("channels/line/access", subject=UID, action="settings")
    assert response.headers["Cache-Control"] == "no-store"
    entry = client.get("/linebot/liff/?action=login")
    assert entry.status_code == 200 and entry.headers["Referrer-Policy"] == "same-origin"
    assert 'name="referrer" content="same-origin"' in entry.text
    line.core.reset_mock()
    line.core.return_value = Mock(status_code=200, json=lambda: {"linked": True, "code": "temporary"})
    response = client.post("/linebot/liff/session", json={**data, "action": "login"})
    assert response.json == {"linked": True, "code": "temporary"}
    line.core.assert_called_once_with("channels/line/access", subject=UID, action="login")


def test_liff_account_buttons_keep_action_tokens_out_of_chat(client, monkeypatch):
    monkeypatch.setenv("LIFF_ID", "test-id")
    payload = dict(
        language="en",
        command="settings",
        origin="https://example.org",
        url="https://example.org/?token=private",
        note="Only you",
    )
    monkeypatch.setattr(line, "core", Mock(return_value=Mock(json=lambda: payload)))
    line.process(
        dict(
            type="postback",
            source=dict(type="user", userId=UID),
            replyToken="test",
            postback=dict(data="player:settings"),
        )
    )
    result = str(line.send.call_args.kwargs["messages"])
    assert "https://liff.line.me/test-id/?action=settings" in result
    assert "token=private" not in result


@pytest.mark.parametrize("language", ("zh", "zh-tw", "ja", "ko", "en"))
def test_cards_keep_names_and_actions_readable(language):
    from gateways.cards.render import render
    from gateways.line_ui import view

    def walk(node):
        if isinstance(node, dict):
            yield node
            for value in node.values():
                yield from walk(value)
        if isinstance(node, list):
            for item in node:
                yield from walk(item)

    name = "長い曲名を末尾まで表示するためのテスト・デラックス"
    profile = dict(
        name="プレイヤー",
        label="メインプロフィール",
        region="jp",
        rating="15000",
        updated="2026-12-24",
        syncable=True,
        bound=True,
    )
    data = dict(language=language, origin="https://example.org", profile=profile, linked=True, text="demo")
    from gateways.line_ui import command

    for legacy in ("home", "menu", "profile"):
        assert command(dict(type="message", message=dict(text=legacy))) is None
        assert command(dict(type="postback", postback=dict(data="player:" + legacy))) is None
    assert view(dict(data, command="home")) == [{"type": "text", "text": "demo"}]
    record = dict(song_id="abc123", difficulty="master", score="100.5000%", name=name, ra=325)
    best = view(dict(data, command="b50", offset=0, total=1, records=[record]))[0]
    song = render(
        dict(type="search", mode="song", items=[dict(id="abc123", type="dx", title=name, artist=name)]),
        language,
    )
    for card in (best, song):
        titles = [item for item in walk(card) if item.get("text") == name]
        assert titles and all(t.get("wrap") and not t.get("maxLines") for t in titles)


def test_line_sync_shortcuts_and_song_detail(client, monkeypatch):
    execute = Mock(return_value={"messages": []})
    monkeypatch.setattr(line.commands, "execute", execute)
    event = dict(source=dict(type="user", userId=UID), replyToken="reply")
    for fields in (
        dict(type="message", message=dict(text="maimai update")),
        dict(type="postback", postback=dict(data="player:sync")),
    ):
        line.process(dict(event, **fields))
        execute.assert_called_once_with(
            line.core, "line", operation="command", subject=UID, scope="user", text="update"
        )
        execute.reset_mock()
    line.process(dict(event, type="message", message=dict(text="sync"),
                      source=dict(type="group", groupId="room", userId=UID)))
    execute.assert_called_once_with(
        line.core, "line", operation="command", subject=UID, scope="group", conversation="room", text="update"
    )
    execute.reset_mock()
    result = dict(language="ja", command="song", songs=[dict(id="abc123", title="Flare", type="dx")])
    monkeypatch.setattr(line, "core", Mock(return_value=Mock(status_code=200, json=lambda: result)))
    execute.return_value = dict(messages=[{"type": "text", "text": "Flare"}], language="ja")
    line.process(dict(event, type="message", message=dict(text="song Flare")))
    execute.assert_called_once_with(
        line.core, "line", operation="action", subject=UID, scope="user", action=dict(name="song", song_id="abc123")
    )
    assert [c.args[0] for c in line.send.call_args_list] == [
        "chat/loading/start", "chat/loading/start", "chat/loading/start", "message/reply"
    ]


@pytest.mark.parametrize("lang", ["zh", "zh-tw", "ja", "ko", "en"])
def test_bubble_width_depends_on_content(lang):
    from gateways.cards.render import render
    from gateways.line_ui import view

    binding = view(
        dict(command="bind", text="bind", note="Link account", url="https://example.org/",
             linked=False, origin="https://example.org", language=lang)
    )[0]
    assert binding["contents"]["size"] == "kilo"
    status = render(dict(type="status", title="OK", text="OK", tone="success"), lang)
    assert status["contents"]["size"] == "kilo"
    long = render(dict(type="status", title="OK", text="Long text " * 16, tone="info"), lang)
    assert long["contents"]["size"] == "mega"
    song = render(
        dict(
            type="search",
            mode="song",
            items=[dict(id="abc123", type="dx", title="Long title " * 6, artist="Artist")],
        ),
        lang,
    )
    assert song["contents"]["size"] == "mega"
    score = render(dict(type="recognition", items=[dict(parsed=dict(title="Demo", achievement=100))]), lang)
    assert score["contents"]["size"] == "giga"

    def validate_box(node):
        if node.get("type") == "box":
            assert "gravity" not in node
        for child in node.get("contents", []):
            validate_box(child)

    validate_box(score["contents"]["body"])


@pytest.mark.parametrize("linked", [False, True])
def test_browser_liff_no_action_after_external_redirect(client, monkeypatch, linked):
    import os
    if os.getenv("JIETNG_RENDER_TESTS") != "1":
        pytest.skip("requires local Chromium")
    from urllib.parse import parse_qs, urlsplit

    from playwright.sync_api import sync_playwright

    monkeypatch.setenv("LIFF_ID", "offline")
    template = client.get("/linebot/liff").text
    exchange = []
    def intercept(route):
        path = urlsplit(route.request.url).path
        if path == "/linebot/liff":
            return route.fulfill(content_type="text/html", body=template)
        if path.endswith("/sdk.js"):
            return route.fulfill(content_type="application/javascript",
                body="window.liff={init:async()=>{},getIDToken:()=> 'verified-fixture'}")
        if path == "/player/session":
            return route.fulfill(json=dict(signed_in=False,csrf="fixture"))
        if path == "/linebot/liff/session":
            exchange.append(route.request.post_data_json)
            return route.fulfill(json=dict(language="ja", linked=linked, code="Z"*43))
        if path == "/account/line":
            exchange.append(parse_qs(route.request.post_data))
            return route.fulfill(body="Success", content_type="text/html")
        return route.abort()

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width":390,"height":844})
        page.route("**/*",intercept)
        page.goto("https://example.org/linebot/liff")
        page.wait_for_url("https://example.org/account/line?lang=ja",timeout=3500)
        assert exchange == [dict(action="login",id_token="verified-fixture"),
                            dict(csrf_token=["fixture"],code=["Z"*43])]
        browser.close()


@pytest.mark.parametrize("case", ["renewed", "rejected", "in-client", "unavailable"])
def test_liff_token_retry_is_bounded(client, monkeypatch, case):
    import os
    from urllib.parse import urlsplit

    if os.getenv("JIETNG_RENDER_TESTS") != "1":
        pytest.skip("requires local Chromium")
    from playwright.sync_api import sync_playwright

    monkeypatch.setenv("LIFF_ID", "offline")
    template = client.get("/linebot/liff").text
    origin = "https://example.org"
    entry = origin + "/linebot/liff?action=settings"
    attempts, logins = [], []

    def intercept(route):
        path = urlsplit(route.request.url).path
        if path == "/linebot/liff":
            logins.append(route.request.url)
            return route.fulfill(content_type="text/html", body=template)
        if path.endswith("/sdk.js"):
            return route.fulfill(content_type="application/javascript", body="""
                window.liff = {
                    init: async()=>{}, getIDToken:()=> 'fixture', isLoggedIn:()=>true,
                    isInClient:()=>IN_CLIENT, logout:()=>window.loggedOut=true,
                    login:({redirectUri})=>{if (window.loggedOut) location.replace(redirectUri)}
                }
            """.replace("IN_CLIENT", json.dumps(case == "in-client")))
        if path == "/player/session":
            return route.fulfill(json=dict(signed_in=True, csrf="fixture"))
        if path == "/linebot/liff/session":
            attempts.append(route.request.post_data_json)
            if case == "renewed" and len(attempts) == 2:
                return route.fulfill(json=dict(language="zh", code="Z" * 43))
            if case == "unavailable":
                return route.fulfill(status=503, json=dict(code="VERIFY_UNAVAILABLE"))
            return route.fulfill(status=401, json=dict(code="TOKEN_VERIFY"))
        if path == "/account/line":
            return route.fulfill(body="Success", content_type="text/html")
        if path == "/linebot/liff/client-log":
            return route.fulfill(status=204)
        return route.abort()

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        page.set_default_timeout(5000)
        page.route("**/*", intercept)
        page.goto(entry + "&code=do-not-forward")
        if case == "renewed":
            page.wait_for_url(origin + "/account/line?lang=zh&to=settings")
        else:
            page.wait_for_selector("#liff-error-message:not(:empty)")
        expected = [entry + "&code=do-not-forward"]
        if case in ("renewed", "rejected"):
            expected.append(entry + "&reauth=1")
        assert logins == expected and len(attempts) == len(expected)
        browser.close()


def test_line_rank_aliases_and_options_reach_core(client, monkeypatch):
    from shared.channel_protocol import RANK_COMMANDS

    core = Mock(return_value=Mock(status_code=200, json=lambda: dict(messages=[])))
    monkeypatch.setattr(line, "core", core)
    for aliases in RANK_COMMANDS:
        for alias in aliases:
            for suffix in ("", " -diff master"):
                text = alias + suffix
                line.process(dict(source=dict(type="user", userId=UID), replyToken="token",
                                  type="message", message=dict(type="text", text=text)))
                assert core.call_args.args == ("channels/line/commands",)
                assert core.call_args.kwargs["text"] == text


def test_line_loading_fails_open_and_drafts_stay_silent(client, monkeypatch):
    calls = []

    def deliver(path, **payload):
        calls.append(path)
        if path == "chat/loading/start":
            raise line.requests.Timeout()

    def execute(*args, **payload):
        calls.append("core")
        payload["on_accepted"]()
        return dict(messages=[dict(type="text", text="OK")])

    monkeypatch.setattr(line, "send", deliver)
    monkeypatch.setattr(line.commands, "execute", execute)
    event = dict(source=dict(type="user", userId=UID), replyToken="test")
    for value in ("draft:fr", "richmenu=input", "richmenu=extra"):
        line.process(dict(event, type="postback", postback=dict(data=value)))
    assert not calls
    line.process(dict(event, type="message", message=dict(text="rand -help")))
    assert calls == ["core", "chat/loading/start", "message/reply"]


def test_line_ocr_context_and_unsend(client, monkeypatch):
    monkeypatch.setattr(line, "_screenshots", line.RecentImages())
    execute = Mock(return_value=dict(messages=[]))
    monkeypatch.setattr(line.commands, "execute", execute)
    event = dict(type="message", source=dict(type="group", groupId="A", userId=UID), replyToken="test")
    line.process(dict(event, timestamp=5000, message=dict(type="image", id="100")))
    line.process(dict(event, timestamp=6000, message=dict(type="image", id="200")))

    def query(stamp=36000, uid=UID, chat="A", **kw):
        line.process(dict(event, timestamp=stamp, source=dict(type="group", groupId=chat, userId=uid),
                          message=dict(type="text", text="/ocr -details", **kw)))
        return execute.call_args.kwargs["quote"]

    assert query(uid=TARGET) is None and query(chat="B") is None
    assert query(quotedMessageId="100") == "100"
    assert query() == "200"
    assert query(36001) is None
    line.process(dict(event, type="unsend", unsend=dict(messageId="200")))
    assert query() is None
    line.send.assert_not_called()


def test_line_group_settings_is_a_reusable_liff_action(client, monkeypatch):
    monkeypatch.setenv("LIFF_ID", "test-id")
    result = dict(command="settings", language="zh", origin="https://jietng.org",
                  url="https://jietng.org/player/settings", text="Settings")
    call = Mock(return_value=Mock(json=lambda: result))
    monkeypatch.setattr(line, "core", call)
    event = dict(type="message", source=dict(type="group", groupId="A", userId=UID),
                 replyToken="test", message=dict(text="settings"))
    line.process(event)
    assert not call.call_args.kwargs["private"] and call.call_args.kwargs["conversation"] == "A"
    result = str(line.send.call_args.kwargs["messages"])
    assert "https://liff.line.me/test-id/?action=settings" in result and UID not in result


def test_pending_ocr_is_scoped_expires_and_cancels_on_unsend(monkeypatch):
    cache = line.RecentImages()
    now = 100
    monkeypatch.setattr("gateways.recent_images.time.monotonic", lambda: now)
    cache.wait_for_image("room", "me", "cmd", "ocr")
    assert cache.remember("room", "other", 1, 1) is None
    assert cache.remember("other", "me", 2, 2) is None
    cache.forget("room", "cmd")
    assert cache.remember("room", "me", 3, 3) is None
    cache.wait_for_image("room", "me", "cmd2", "ocr")
    now += 30.01
    assert cache.remember("room", "me", 4, 4) is None


def test_line_group_song_preserves_group_on_detail(client, monkeypatch):
    result = dict(language="zh", command="song", songs=[dict(id="abc123", title="Flare", type="dx")])
    monkeypatch.setattr(line, "core", Mock(return_value=Mock(status_code=200, json=lambda: result)))
    detail = Mock(return_value=dict(language="zh", messages=[dict(type="text", text="Flare")]))
    monkeypatch.setattr(line.commands, "execute", detail)
    line.process(dict(type="message", replyToken="token", message=dict(text="song Flare"),
                      source=dict(type="group", userId=UID, groupId="room")))
    assert line.core.call_args.kwargs["private"] is False
    assert line.core.call_args.kwargs["conversation"] == "room"
    assert detail.call_args.kwargs["scope"] == "group" and detail.call_args.kwargs["conversation"] == "room"
    assert detail.call_args.kwargs["action"] == {"name": "song", "song_id": "abc123"}
    assert [c.args[0] for c in line.send.call_args_list] == ["message/reply"]
