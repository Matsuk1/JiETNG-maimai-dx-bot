import base64
import hmac
import json
import time
from unittest.mock import Mock

import pytest

from gateways import app as gateway
from gateways import line


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("CHANNEL_KEY", "a" * 43)
    monkeypatch.setenv("CORE_URL", "http://core")
    monkeypatch.setattr(line, "enqueue", lambda event: line.process(event) or True)
    return gateway.app.test_client()


def test_line_rejects_unverified_request_and_forwards_signed_batches(client, monkeypatch):
    monkeypatch.setenv("PROVIDER", "line")
    monkeypatch.setenv("LINE_SECRET", "secret")
    monkeypatch.setenv("LINE_ACCESS_TOKEN", "token")
    body = json.dumps(
        dict(
            events=[
                dict(
                    type="message",
                    message=dict(text="bind"),
                    source=dict(type="user", userId="U" + "1" * 32),
                    replyToken="test",
                )
            ]
        )
    ).encode()
    post = Mock(return_value=Mock(status_code=200, json=lambda: dict(text="ok")))
    monkeypatch.setattr(gateway.requests, "post", post)

    def send(payload, header=""):
        return client.post(
            "/linebot/webhook",
            data=payload,
            content_type="application/json",
            headers={"X-Line-Signature": header},
        )

    assert send(body).status_code == 401 and not post.called

    def sig(b):
        return base64.b64encode(hmac.digest(b"secret", b, "sha256")).decode()

    assert send(body, sig(body)).status_code == 200
    loading = "https://api.line.me/v2/bot/chat/loading/start"
    assert post.call_args_list[0].args[0] == loading
    assert post.call_args_list[1].kwargs["json"]["private"] is True
    assert post.call_args_list[2].kwargs["json"]["replyToken"] == "test"
    mixed = json.loads(body)
    for cmd in ("ap50", "b50"):
        mixed["events"].append(dict(mixed["events"][0], message={"text": cmd}, replyToken=cmd))
    batch = json.dumps(mixed).encode()
    post.reset_mock()
    assert send(batch, sig(batch)).status_code == 200
    assert [c.args[0] for c in post.call_args_list] == [
        loading,
        "http://core/internal/v3/channels/line",
        "https://api.line.me/v2/bot/message/reply",
        loading,
        "http://core/internal/v3/channels/line/commands",
        loading,
        "http://core/internal/v3/channels/line/commands",
    ]
    for c in post.call_args_list[3:]:
        assert "replyToken" not in c.kwargs["json"]
        assert "events" not in c.kwargs["json"]
        assert "X-Line-Signature" not in c.kwargs["headers"]


def test_qq_signature_and_sender(client, monkeypatch):
    monkeypatch.setenv("PROVIDER", "qq")
    monkeypatch.setenv("QQ_SECRET", "secret")
    monkeypatch.setenv("QQ_APP_ID", "123")
    reply = client.post("/qq/webhook", json=dict(op=13, d=dict(plain_token="test", event_ts="42")))
    key = gateway.qq.key()
    key.public_key().verify(bytes.fromhex(reply.json["signature"]), b"42test")
    call = Mock(return_value={"text": "ok", "images": []})
    monkeypatch.setattr(gateway, "call", call)
    enqueue = Mock(return_value=True)
    monkeypatch.setattr(gateway.qq, "enqueue", enqueue)
    monkeypatch.setattr(gateway.requests, "post", Mock())
    stamp = str(int(time.time()))
    raw = json.dumps(
        dict(op=0, t="C2C_MESSAGE_CREATE", d=dict(id="a", author=dict(user_openid="u"), content="profiles"))
    ).encode()
    assert client.post("/qq/webhook", json={"op": 0}).status_code == 401
    r = client.post(
        "/qq/webhook",
        data=raw,
        content_type="application/json",
        headers={"X-Signature-Timestamp": stamp, "X-Signature-Ed25519": key.sign(stamp.encode() + raw).hex()},
    )
    assert r.status_code == 200
    assert r.json == {"op": 12, "d": 0}
    enqueue.assert_called_once_with(call, ("u", "u", "a", "profiles", dict(sender=None, avatar=None, title=None, picture=None)), True)
    call.assert_not_called()


def test_wechat_sender_is_from_exchange_only(client, monkeypatch):
    monkeypatch.setenv("PROVIDER", "wechat")
    monkeypatch.setenv("WX_SECRET", "s" * 40)
    monkeypatch.setenv("WX_APP_ID", "app")
    monkeypatch.setattr(
        gateway.requests,
        "get",
        Mock(return_value=Mock(json=lambda: dict(openid="real", session_key="hidden"))),
    )
    call = Mock(return_value={"text": "ok", "images": []})
    monkeypatch.setattr(gateway, "call", call)
    assert client.post("/wechat/command", json={"subject": "fake"}).status_code == 401
    r = client.post("/wechat/session", json={"code": "test"})
    assert list(r.json) == ["token"] and "hidden" not in r.text
    req = client.post(
        "/wechat/command",
        json={"subject": "fake", "text": "profile"},
        headers={"Authorization": "Bearer " + r.json["token"]},
    )
    assert req.status_code == 200
    call.assert_called_once_with("wechat", "real", "profile", True)


@pytest.mark.parametrize("provider", ["wechat", "qq"])
def test_non_line_chat_uses_the_same_job_and_action_protocol(provider, client, monkeypatch):
    from modules.messages.results import song_image

    def response(status, **body):
        return Mock(status_code=status, json=lambda: body)

    result = song_image("abc123", "https://example.org/img.png")
    core = Mock(
        side_effect=[
            response(202, job="unique-job"),
            response(202, job="unique-job"),
            response(200, language="ko", messages=[result]),
            response(200, language="ko", messages=[dict(type="text", text="ok")]),
        ]
    )
    monkeypatch.setattr(gateway, "core", core)
    image = gateway.call(provider, "player", "best50", True)
    assert image["images"] == ["https://example.org/img.png"]
    assert gateway.call(provider, "player", image["text"].splitlines()[-1], True)["text"] == "ok"
    base = "channels/" + provider
    assert [c.args[0] for c in core.call_args_list] == [
        base + "/commands",
        base + "/result",
        base + "/result",
        base + "/commands",
    ]
    for poll in core.call_args_list[1:3]:
        assert poll.kwargs == dict(subject="player", job="unique-job")
    assert core.call_args.kwargs["action"] == {"name": "record", "song_id": "abc123"}
    assert core.call_args.kwargs["operation"] == "action"


def test_line_menu_command_and_help_stay_in_gateway(client, monkeypatch):
    monkeypatch.setenv("PROVIDER", "line")
    uid = "U" + "1" * 32
    event = dict(source=dict(type="user", userId=uid), replyToken="local-token")
    core = Mock(return_value=Mock(status_code=200, json=lambda: dict(language="ja")))
    monkeypatch.setattr(line, "core", core)
    monkeypatch.setattr(line, "send", Mock())
    for command in ("home", "/menu", "/refreshmenu"):
        core.reset_mock()
        line.process(dict(event, type="message", message={"text": command}))
        core.assert_called_once_with("channels/line", subject=uid, text="refreshmenu", private=True, refresh_menu=True)
    assert [c.args[0] for c in line.send.call_args_list] == ["chat/loading/start"] * 3
    line.process(dict(event, type="postback", postback={"data": "help refreshmenu"}))
    assert core.call_args.args == ("channels/line",)
    assert core.call_args.kwargs["text"] == "refreshmenu"
    assert line.send.call_args.kwargs["messages"][0]["type"] == "flex"
    assert "local-token" not in str(core.call_args_list)
