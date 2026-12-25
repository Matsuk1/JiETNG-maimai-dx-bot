"""No QQ credentials or real messages are used by these tests."""

import json
import threading
import time
from collections import OrderedDict
from unittest.mock import Mock

import pytest

from gateways import app, qq


@pytest.fixture
def bot(monkeypatch):
    monkeypatch.setenv("PROVIDER", "qq")
    monkeypatch.setenv("CHANNEL_KEY", "A" * 42)
    monkeypatch.setenv("QQ_APP_ID", "123")
    monkeypatch.setenv("QQ_SECRET", "example")
    monkeypatch.setattr(qq, "_seen", OrderedDict())
    monkeypatch.setattr(qq, "_slots", threading.BoundedSemaphore(1))
    monkeypatch.setattr(qq, "_lanes", [Mock()])
    monkeypatch.setattr(qq, "_token", "")
    monkeypatch.setattr(qq, "_expires", 0)
    monkeypatch.setattr(qq.requests, "post", Mock(side_effect=AssertionError("network")))
    return app.app.test_client()


def event(bot, mid="msg", stamp=None, appid="123", kind="GROUP_AT_MESSAGE_CREATE", **changes):
    data = dict(
        id=mid,
        group_openid="room",
        content=" <@!123> /b50 ",
        author=dict(member_openid="user", user_openid="ignored", username="A"),
    )
    data.update(changes)
    body = json.dumps(dict(op=0, t=kind, d=data)).encode()
    ts = str(int(time.time()) if stamp is None else stamp)
    return bot.post(
        "/qq/webhook",
        data=body,
        content_type="application/json",
        headers={
            "X-Bot-Appid": appid,
            "X-Signature-Timestamp": ts,
            "X-Signature-Ed25519": qq.key().sign(ts.encode() + body).hex(),
        },
    )


def test_invalid_and_irrelevant_events(bot):
    assert event(bot, stamp=1).status_code == 401
    assert event(bot, appid="987").status_code == 401
    assert event(bot, author={"user_openid": "other"}).status_code == 400
    assert event(bot, group_openid="../wrong").status_code == 400
    assert event(bot, kind="GROUP_MESSAGE_CREATE").status_code == 200
    assert event(bot, content=" ").status_code == 200
    qq._lanes[0].submit.assert_not_called()


def test_group_ack_dedup_limit_and_delivery(bot, monkeypatch):
    core = Mock()
    core.return_value.status_code = 200
    core.return_value.json.return_value = dict(language="zh", messages=[dict(type="text", text="ok")])
    monkeypatch.setattr(app, "core", core)
    send = Mock()
    monkeypatch.setattr(qq, "post", send)
    assert event(bot).status_code == event(bot).status_code == 200
    assert event(bot, "next").status_code == 503
    core.assert_not_called()
    submit = qq._lanes[0].submit
    submit.assert_called_once()
    worker, *args = submit.call_args.args
    worker(*args)
    core.assert_called_once_with(
        "channels/qq/commands",
        subject="user",
        scope="group",
        conversation="room",
        operation="command",
        display=dict(sender="A", avatar=None, title=None, picture=None),
        mentioned=True,
        message_id="msg",
        text="b50",
        trigger="/b50",
    )
    send.assert_called_once_with("groups/room/messages", content="ok", msg_id="msg", msg_type=0, msg_seq=1)
    assert event(bot, "next").status_code == 200


def test_media_passive_reply_and_fallback(bot, monkeypatch):
    url = "https://example.org/a.png"
    post = Mock(side_effect=[{"file_info": "media"}, {}, {}])
    monkeypatch.setattr(qq, "post", post)
    qq.send("users/u", "a", {"text": url + "\ninfo", "images": [url]})
    upload, image, text = post.call_args_list
    assert upload.args == ("users/u/files",)
    assert upload.kwargs == dict(file_type=1, srv_send_msg=False, url=url)
    assert image.kwargs == dict(msg_id="a", msg_type=7, media={"file_info": "media"}, msg_seq=1)
    assert text.kwargs == dict(msg_id="a", msg_type=0, content="info", msg_seq=2)
    post.side_effect = [{}, {}]
    qq.send("groups/g", "b", {"text": url, "images": [url]})
    assert post.call_args.kwargs["content"] == url
    post.reset_mock()
    qq.send("users/u", "c", {"text": "", "images": []})
    post.assert_not_called()


def test_token_replacement(bot):
    def response(code, **data):
        r = Mock(status_code=code)
        r.json.return_value = data
        return r

    post = qq.requests.post
    post.side_effect = [
        response(200, access_token="one", expires_in="7200"),
        response(401),
        response(200, access_token="two", expires_in=7200),
        response(200, id="ok"),
    ]
    assert qq.post("users/u/messages", msg_id="msg") == {"id": "ok"}
    assert qq.token() == "two"
    assert post.call_count == 4
    assert post.call_args.kwargs["headers"]["Authorization"] == "QQBot two"


def test_private_commands_do_not_leak(bot, monkeypatch):
    core = Mock()
    monkeypatch.setattr(app, "core", core)
    core.return_value.status_code = 200
    core.return_value.json.return_value = {"messages": [{"type": "account"}]}
    assert "私聊" in app.call("qq", "u", "rebind", False, "g")["text"]
    core.return_value.json.return_value = {"suppressed": True}
    assert app.call("qq", "u", "b50", False, "g") == {"text": "", "images": []}


@pytest.mark.parametrize("private", [True, False])
def test_login_keyboard_and_permission_fallback(bot, monkeypatch, private):
    base = "https://jietng.org"
    url = base + ("/account/qq/link?lang=zh#private-ticket" if private else "/login")
    command = "link" if private else "login"
    core = Mock()
    core.return_value.json.return_value = dict(
        text=command + "\n" + url, command=command, url=url, origin=base, language="zh"
    )
    monkeypatch.setattr(app, "core", core)
    reply = app.call("qq", "u", "/link" if private else "/登录", private, None if private else "g")
    assert core.call_args.kwargs["text"] == command
    post = Mock(side_effect=[qq.Rejected(), {}])
    monkeypatch.setattr(qq, "post", post)
    qq.send("users/u" if private else "groups/g", "mid", reply)
    keyboard, fallback = [m.kwargs for m in post.call_args_list]
    action = keyboard["keyboard"]["content"]["rows"][0]["buttons"][0]["action"]
    assert action["type"] == 0 and action["data"] == url
    assert keyboard["msg_type"] == 2 and "private-ticket" not in keyboard["markdown"]["content"]
    assert fallback["msg_type"] == 0 and fallback["content"].endswith(url)
    assert fallback["msg_id"] == "mid" and fallback["msg_seq"] == 1
    if not private:
        core.return_value.json.return_value.update(text="private-ticket", url=base + "/enter#private-ticket")
        assert not app.call("qq", "u", "login", False, "g")["text"]
    post.reset_mock()
    post.side_effect = qq.requests.Timeout()
    with pytest.raises(qq.requests.Timeout):
        qq.send("users/u", "mid", reply)
    post.assert_called_once()


def test_signed_image_and_scoped_reference(bot, monkeypatch):
    monkeypatch.setattr(qq, "_recent_images", OrderedDict())
    url = "https://multimedia.nt.qq.com.cn/download?x=1"
    download = Mock(return_value=b"image")
    monkeypatch.setattr(qq, "download_image", download)
    core = Mock()
    core.return_value.status_code = 200
    core.return_value.json.return_value = dict(language="zh", messages=[dict(type="text", text="ok")])
    monkeypatch.setattr(app, "core", core)
    monkeypatch.setattr(qq, "post", Mock())
    assert (
        event(bot, content="<@!123>", attachments=[dict(content_type="image/png", url=url)]).status_code
        == 200
    )
    download.assert_not_called()
    worker, *args = qq._lanes[0].submit.call_args.args
    worker(*args)
    download.assert_called_once_with(url)
    assert core.call_args.kwargs["image"] == b"image" and core.call_args.kwargs["text"] == "rec"
    assert url not in str(core.call_args)
    reference = {"message_reference": {"message_id": "msg"}}
    assert event(bot, "second", content="/rec -flex", **reference).status_code == 200
    worker, *args = qq._lanes[0].submit.call_args.args
    worker(*args)
    assert core.call_args.kwargs["text"] == "rec -details"
    assert core.call_args.kwargs["image"] == b"image"
    assert not qq.attachment(reference, (False, "room", "someone-else"), "x", "rec")
    assert not qq.attachment(reference, (False, "elsewhere", "user"), "x", "rec")
    assert not qq.attachment(reference, (True, "user", "user"), "x", "rec")
    monkeypatch.setattr(qq.time, "monotonic", lambda: 10**12)
    assert not qq.attachment(reference, (False, "room", "user"), "x", "rec")


def test_qq_cdn_limits_and_multipart(bot, monkeypatch):
    from contextlib import nullcontext

    url = "https://gchat.qpic.cn/img"
    response = Mock(status_code=200, headers={"Content-Type": "image/png"})
    get = Mock(return_value=nullcontext(response))
    monkeypatch.setattr(qq.requests, "get", get)
    for invalid in ("http://gchat.qpic.cn/img", "https://localhost/img", "https://gchat.qpic.cn@other/img"):
        with pytest.raises(ValueError):
            qq.download_image(invalid)
    get.assert_not_called()
    response.iter_content.return_value = [b"123", b"456"]
    assert qq.download_image(url) == b"123456"
    assert not get.call_args.kwargs["allow_redirects"] and "headers" not in get.call_args.kwargs
    monkeypatch.setattr(qq, "IMAGE_LIMIT", 4)
    with pytest.raises(ValueError):
        qq.download_image(url)
    response.status_code = 302
    with pytest.raises(ValueError):
        qq.download_image(url)
    monkeypatch.setenv("CORE_URL", "http://local")
    post = Mock()
    monkeypatch.setattr(qq.requests, "post", post)
    app.core("channels/qq/commands", image=b"image", subject="u", operation="command", text="crop")
    body = post.call_args.kwargs
    assert body["files"]["image"][1] == b"image"
    assert json.loads(body["data"]["request"])["text"] == "crop"


def test_verified_mention_and_nearby(bot, monkeypatch):
    assert (
        event(bot, content="<@!123> /b50 <@!other>", mentions=[{"member_openid": "other"}]).status_code == 200
    )
    _, _, queued, _ = qq._lanes[0].submit.call_args.args
    assert queued[3] == "/b50" and queued[-1]["target"] == "other"
    core = Mock()
    core.return_value.status_code = 200
    core.return_value.json.return_value = dict(language="zh", messages=[dict(type="text", text="ok")])
    monkeypatch.setattr(app, "core", core)
    for private, cmd in [(False, "nearby 35 139"), (True, "nearby -91 1")]:
        app.call("qq", "u", cmd, private, None if private else "g")
    core.assert_not_called()
    app.call("qq", "u", "/nearby 35.1,139.2", True)
    assert core.call_args.kwargs["operation"] == "nearby"
    assert core.call_args.kwargs["longitude"] == 139.2
    assert "text" not in core.call_args.kwargs and "trigger" not in core.call_args.kwargs


def test_typed_shortcuts_and_ocr_details():
    from gateways import commands, qq_ui

    items = [
        dict(type="search", mode="record", items=[dict(id="000008", title="Song", type="std")]),
        dict(type="image", url="https://example.org/image", song_id="000009", action={"name": "song"}),
        dict(type="notice", notice=dict(id="a", content="News", voting_enabled=True)),
        dict(type="friends", title="Friends", items=[dict(name="Alice", friend_id="f", rating=100)]),
    ]
    reply = qq_ui.results(dict(language="zh", messages=items), True)
    buttons = [[b["action"]["data"] for b in row] for row in reply["buttons"]]
    assert commands.parse_action(buttons[0][0]) == dict(name="record", song_id="000008")
    assert commands.parse_action(buttons[1][1]) == dict(name="calculate", song_id="000009")
    assert commands.parse_action(buttons[2][1]) == dict(name="vote", notice_id="a", vote="oppose")
    assert buttons[3] == ["friend-rcd f b50"]
    row = dict(
        parsed=dict(title="Bad result"),
        raw_parsed=dict(title="Test", achievement=99.1234, sub_judgement={"tap": {"great": 3}}),
    )
    result = qq_ui.results(dict(language="zh", messages=[dict(type="recognition", items=[row])]), True)
    assert "99.1234%" in result["text"] and "fix-rcd Test" in result["text"]
    assert "Bad result" not in result["text"] and "GREAT" in result["text"]


def test_qq_keyboard_pagination_and_language():
    from gateways import qq_ui

    records = dict(
        command="recent",
        text="Rating\n" + "\n".join(f"Song{i}" for i in range(8)),
        offset=5,
        total=8,
        records=[{}, {}, {}],
        language="ja",
    )
    data = qq_ui.player(records, True)
    assert "Song4" not in data["text"] and "Song5" in data["text"] and "Song7" in data["text"]
    assert data["buttons"][0][0]["action"]["data"] == "recent 1"
    lang = qq_ui.player(dict(command="lang", text="lang zh"), True)
    assert {b["action"]["data"] for row in lang["buttons"] for b in row} == {
        "lang zh",
        "lang zh-tw",
        "lang ja",
        "lang ko",
        "lang en",
    }


# Keep one representative trigger per core handler. New handlers must add a case
# here before we claim parity with LINE's command registry.
CORE_EXAMPLES = {
    "maimai_update": "update",
    "friend_list": "friends",
    "friend_rcd": "friend-rcd abc123 b50",
    "song_record": "Test record",
    "level_records": "14+ records",
    "level_rank_progress": "14+ sss prog",
    "song_info": "Test info",
    "plate": "真極 plate",
    "version_songs": "真 ver",
    "level_rank_list": "14+ levels",
    "b_records": "b50",
    "random_song": "random 14",
    "unbind_prompt": "unbind",
    "bind": "bind",
    "rebind": "rebind",
    "settings": "settings",
    "profile": "profile",
    "status": "status",
    "ranking": "rank jp",
    "search_by_artist": "artist test",
    "search_by_designer": "designer test",
    "search_by_bpm": "bpm 180",
    "rc": "rc 14.5",
    "export": "export json",
    "calc_notes": "calc 100 20 30 10 5",
}


def test_qq_examples_cover_line_core_registry():
    from modules.commands.registry import CORE_COMMANDS

    assert {c.name for c in CORE_COMMANDS} == CORE_EXAMPLES.keys()
    for command in CORE_COMMANDS:
        assert command.try_match(CORE_EXAMPLES[command.name]) is not None, command.name


@pytest.mark.parametrize("private", [True, False], ids=["private", "group"])
@pytest.mark.parametrize(("name", "text"), CORE_EXAMPLES.items(), ids=CORE_EXAMPLES.keys())
def test_qq_signed_command_routing_and_policy(bot, monkeypatch, name, text, private):
    from modules.platform import control

    core = Mock()
    core.return_value.status_code = 200
    core.return_value.json.return_value = dict(
        language="zh", text="ok", messages=[dict(type="text", text="ok")]
    )
    monkeypatch.setattr(app, "core", core)
    post = Mock()
    monkeypatch.setattr(qq, "post", post)
    kind = "C2C_MESSAGE_CREATE" if private else "GROUP_AT_MESSAGE_CREATE"
    content = ("" if private else "<@!123> ") + "/" + text
    assert event(bot, kind=kind, content=content).status_code == 200
    worker, *args = qq._lanes[0].submit.call_args.args
    worker(*args)
    core.assert_called_once()
    player = name in {"bind", "settings", "profile"}
    assert core.call_args.args == ("channels/qq" + ("" if player else "/commands"),)
    data = core.call_args.kwargs
    assert data["subject"] == ("ignored" if private else "user")
    assert data["conversation"] == (None if private else "room")
    assert data["text"] == text and data["mentioned"] is not private
    expected = "best50" if name == "b_records" else name
    decision = control.match({}, data, "zh", provider="qq", player=player)
    assert decision.name == expected
    disabled = {expected: dict(control.DEFAULT, enabled=False)}
    assert not control.match(disabled, data, "zh", provider="qq", player=player).allowed
    assert post.call_args.args == (("users/ignored" if private else "groups/room") + "/messages",)
    assert post.call_args.kwargs["msg_id"] == "msg"


def test_qq_score_aliases_do_not_fall_back_to_summary(bot, monkeypatch):
    from modules.commands.command_config import RANK_COMMANDS
    from modules.platform import control

    core = Mock()
    core.return_value.status_code = 200
    core.return_value.json.return_value = dict(language="zh", messages=[dict(type="text", text="ok")])
    monkeypatch.setattr(app, "core", core)
    for aliases, group in RANK_COMMANDS.items():
        for alias in aliases:
            for suffix in ("", " -diff master"):
                app.call("qq", "user", "/" + alias + suffix, True)
                assert core.call_args.args == ("channels/qq/commands",)
                decision = control.match({}, core.call_args.kwargs, "zh", provider="qq")
                assert decision.name == group


@pytest.mark.parametrize("target", ["users/u", "groups/g"])
@pytest.mark.parametrize("legacy", [False, True])
def test_qq_standalone_image(bot, monkeypatch, target, legacy):
    from gateways import qq_ui

    url = "https://example.org/score.png"
    reply = qq_ui.results(dict(language="zh", messages=[dict(type="image", url=url)]), target.startswith("users"))
    post = Mock(side_effect=[{"file_info": "media"}, *([qq.Rejected()] if legacy else []), {}])
    monkeypatch.setattr(qq, "post", post)
    qq.send(target, "m", reply)
    assert post.call_count == 2 + legacy
    image = dict(msg_id="m", msg_type=7, media={"file_info": "media"}, msg_seq=1)
    assert post.call_args_list[1].kwargs == image
    if legacy:
        assert post.call_args.kwargs == dict(image, content=" ")


def test_qq_media_refusal_falls_back_without_retrying_uncertain_delivery(bot, monkeypatch):
    url = "https://example.org/image.png"
    post = Mock(side_effect=[{"file_info": "media"}, qq.Rejected(), qq.Rejected(), {}])
    monkeypatch.setattr(qq, "post", post)
    reply = {"text": url, "images": [url]}
    qq.send("users/a", "m", reply)
    assert post.call_args.kwargs == dict(content=url, msg_type=0, msg_seq=1, msg_id="m")
    post.reset_mock()
    post.side_effect = [{"file_info": "media"}, qq.requests.Timeout()]
    with pytest.raises(qq.requests.Timeout):
        qq.send("users/a", "m", reply)
    assert post.call_count == 2



@pytest.mark.parametrize("private", [True, False])
def test_qq_signed_link_and_public_login_through_core(bot, monkeypatch, private):
    """Run both Flask apps in memory. No QQ, web login or external HTTP session."""
    from modules.application import create_app
    from modules.platform import channels, control

    monkeypatch.setenv("JIETNG_PUBLIC_URL", "https://jietng.org")
    monkeypatch.setenv("JIETNG_QQ_KEY", "A" * 42)
    monkeypatch.setenv("JIETNG_DASHBOARD", "1")
    monkeypatch.setattr("modules.application.load_session_key", lambda: "local-test")
    client = create_app().test_client()
    monkeypatch.setattr(channels.accounts, "by_identity", Mock(return_value=None))
    monkeypatch.setattr(channels, "preferred", Mock(return_value="ja"))
    monkeypatch.setattr(control, "config", Mock(return_value=("", {})))
    monkeypatch.setattr(control, "record", Mock())
    monkeypatch.setattr(channels.store, "limit", Mock())
    issue = Mock(return_value="private-ticket")
    monkeypatch.setattr(channels.store, "ticket", issue)
    monkeypatch.setattr("modules.event_tracker.track_event", Mock())

    def local_core(route, **payload):
        response = client.post(
            "/internal/v3/" + route, json=payload, headers={"Authorization": "Bearer " + "A" * 42}
        )
        assert response.status_code == 200
        return Mock(status_code=200, json=response.get_json)

    monkeypatch.setattr(app, "core", local_core)
    post = Mock()
    monkeypatch.setattr(qq, "post", post)
    kind = "C2C_MESSAGE_CREATE" if private else "GROUP_AT_MESSAGE_CREATE"
    content = "/link" if private else "<@!123> /登录"
    assert event(bot, kind=kind, content=content).status_code == 200
    worker, *args = qq._lanes[0].submit.call_args.args
    worker(*args)
    post.assert_called_once()
    message = post.call_args.kwargs
    action = message["keyboard"]["content"]["rows"][0]["buttons"][0]["action"]
    assert action["type"] == 0
    assert "private-ticket" not in message["markdown"]["content"]
    if private:
        issue.assert_called_once_with("qq-link", {"subject": "ignored"}, 900)
        assert action["data"] == "https://jietng.org/account/qq/link?lang=ja#private-ticket"
    else:
        issue.assert_not_called()
        assert action["data"] == "https://jietng.org/login"
