"""Use an isolated local MySQL instance initialized from records_db.sql for integration tests."""

import base64
import hashlib
import os
import re
import secrets
from urllib.parse import parse_qs, urlsplit

import pymysql
import pytest

from modules import accounts, dbpool_manager
from modules.application import create_app
from modules.platform import channels, oauth, store
from modules.user_db import ProtectedAccount, delete_user_from_db


@pytest.fixture
def app(monkeypatch):
    socket = os.getenv("JIETNG_TEST_MYSQL_SOCKET")
    if not socket or not socket.startswith("/private/tmp/jietng-platform."):
        pytest.skip("requires isolated JiETNG test socket")
    monkeypatch.setattr(
        dbpool_manager,
        "get_connection",
        lambda: pymysql.connect(
            user="root", unix_socket=socket, database="maimai_records", charset="utf8mb4"
        ),
    )
    monkeypatch.setenv("JIETNG_PUBLIC_URL", "http://127.0.0.1:5276")
    # Repeated test runs share a local database and a loopback IP. Isolate
    # each test's quota while preserving the real rate limiter within a test.
    namespace = secrets.token_hex(12)
    limit = store.limit
    monkeypatch.setattr(
        store, "limit", lambda key, *args, **kwargs: limit(namespace + ":" + key, *args, **kwargs)
    )
    accounts.migrate_accounts()
    app = create_app()
    app.testing = True
    return app


def csrf(response):
    assert response.status_code == 200
    return re.search('name="csrf_token" value="([^"]+)"', response.text)[1]


def register(c):
    handle = secrets.token_hex(8)
    from unittest.mock import patch

    from modules.platform import review

    email = handle + "@example.org"
    token = csrf(c.get("/register"))
    with patch.object(review, "enabled", return_value=True), patch.object(review, "deliver") as send:
        assert c.post("/register", data=dict(csrf_token=token, op="send", email=email)).status_code == 303
        code = send.call_args.args[1]
    r = c.post(
        "/register", data=dict(csrf_token=token, handle=handle, password="long-enough-123", email=email, otp=code)
    )
    assert r.status_code == 200
    key = re.search("<code>([^<]+)", r.text)[1]
    with c.session_transaction() as s:
        return s["player"], handle, key


def verify_developer(c, aid, monkeypatch):
    from modules.platform import review

    page = c.get("/player/developer")
    assert 'class="app-create"' not in page.text and 'name="email"' not in page.text
    params = dict(csrf_token=csrf(page), page="developer", profile_id=aid, op="developer", purpose="testing")
    assert c.post("/player/action", data=params).status_code == 303
    assert not review.developer(aid)
    assert c.post("/player/action", data=params).status_code == 400
    review.decide_developer(aid,review.application(aid)[2],"approved")
    assert review.developer(aid)
    assert c.post("/player/action", data=params).status_code == 400


def test_oauth_flow(app, monkeypatch):
    c = app.test_client()
    assert c.post("/register").status_code == 400
    aid, _, _ = register(c)
    uri = "https://app.example/callback"
    verify_developer(c, aid, monkeypatch)
    client = oauth.app_registration(aid, "NotesHub", uri)
    verifier = secrets.token_urlsafe(44)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    q = dict(
        client_id=client,
        response_type="code",
        redirect_uri=uri,
        state="check",
        scope="profile catalog",
        code_challenge=challenge,
        code_challenge_method="S256",
    )
    for bad in [
        dict(redirect_uri=uri + "/"),
        dict(state=""),
        dict(scope="admin"),
        dict(code_challenge_method="plain"),
    ]:
        assert c.get("/oauth/authorize", query_string={**q, **bad}).status_code == 400
    assert c.post("/oauth/authorize", query_string=q).status_code == 400
    assert c.get("/api/v3/me").status_code == 401

    def approve(decision="allow"):
        page = c.get("/oauth/authorize", query_string=q)
        assert "app.example" in page.text
        r = c.post(
            "/oauth/authorize",
            query_string=q,
            data=dict(csrf_token=csrf(page), decision=decision, profile_id=aid),
        )
        assert r.status_code == 303 and r.location.startswith(uri + "?")
        result = parse_qs(urlsplit(r.location).query)
        assert result["state"] == ["check"]
        return result

    assert approve("deny")["error"] == ["access_denied"]

    def exchange(code, proof=verifier):
        return c.post(
            "/oauth/token",
            data=dict(
                client_id=client,
                grant_type="authorization_code",
                code=code,
                redirect_uri=uri,
                code_verifier=proof,
            ),
        )

    # A callback registered under the former loopback exception cannot be used again.
    previous = approve()["code"][0]
    insecure = "http://localhost:8080/callback"
    with oauth.database_cursor(write=True) as (_, cur):
        cur.execute("UPDATE oauth_apps SET redirect_uri=%s WHERE client_id=%s", (insecure, client))
    assert c.get("/oauth/authorize", query_string=dict(q, redirect_uri=insecure)).status_code == 400
    assert exchange(previous).status_code == 400
    with oauth.database_cursor(write=True) as (_, cur):
        cur.execute("UPDATE oauth_apps SET redirect_uri=%s WHERE client_id=%s", (uri, client))
    assert exchange(approve()["code"][0], "x" * 43).status_code == 400
    code = approve()["code"][0]
    token = exchange(code).json
    assert exchange(code).status_code == 400

    def bearer(t):
        return {"Authorization": "Bearer " + t["access_token"]}

    def me(t):
        return c.get("/api/v3/me", headers=bearer(t))

    assert me(token).json["sub"] == aid
    apps = c.get("/player/apps").get_data(as_text=True)
    assert 'name="op" value="revoke"' in apps and "NotesHub" in apps
    assert 'value="approve"' not in apps and 'value="decline"' not in apps
    assert "profile catalog" not in apps and "catalog profile" not in apps
    assert c.get("/api/v3/me", headers={"Authorization": "Bearer personal"}).status_code == 401
    assert c.post("/api/v2/import/records", headers=bearer(token), json={}).status_code == 401
    assert c.get("/api/v3/songs?q=maimai", headers=bearer(token)).status_code == 200
    assert c.get("/api/v3/songs/25f881/charts", headers=bearer(token)).status_code == 200
    assert c.get("/api/v3/me/records", headers=bearer(token)).status_code == 403
    assert c.post("/api/v3/me/sync", headers=bearer(token)).status_code == 403
    assert c.get("/api/v2/users", headers=bearer(token)).status_code == 404
    assert store.profile(aid).id == aid
    assert me(token).json["profile"]["id"] == aid
    accounts.migrate_accounts()
    assert accounts.account_id_for(aid) == aid
    with pytest.raises(ProtectedAccount):
        delete_user_from_db(aid)

    def refresh(t):
        return c.post(
            "/oauth/token",
            data=dict(client_id=client, grant_type="refresh_token", refresh_token=t["refresh_token"]),
        )

    assert "recognition.ai" not in c.get("/.well-known/oauth-authorization-server").json["scopes_supported"]
    assert c.get("/oauth/authorize", query_string=dict(q, scope="recognition.ai")).status_code == 400
    store.change("UPDATE oauth_sessions SET scope=CONCAT(scope,' recognition.ai') WHERE client_id=%s", (client,))
    next_token = refresh(token).json
    assert set(next_token["scope"].split()) == {"profile", "catalog"}
    assert "recognition.ai" not in store.one("SELECT scope FROM oauth_sessions WHERE client_id=%s", (client,))[0]
    assert me(next_token).status_code == 200 and me(token).status_code == 401
    assert refresh(token).status_code == 400 and me(next_token).status_code == 401
    from modules.platform import review

    q["scope"] = "profile records records.write"
    assert c.get("/oauth/authorize", query_string=q).status_code == 403
    params = dict(csrf_token=csrf(c.get("/player/developer")), page="developer", profile_id=aid)
    submission = dict(params, op="apply", client=client, capability="records.write", purpose="test")
    assert c.post("/player/action", data=submission).status_code == 303
    assert c.post("/player/action", data=submission).status_code == 400
    assert c.get("/oauth/authorize", query_string=q).status_code == 403
    review.decide(client, "records.write", "approved")
    assert c.get("/oauth/authorize", query_string=dict(q, scope="sync")).status_code == 403
    t = exchange(approve()["code"][0]).json
    body = dict(
        profile=dict(name="SORA", rating=13000),
        records=dict(best=[dict(title="test", score="100.0%", rank="SSS")]),
    )

    def upload():
        return c.post("/api/v3/me/import", headers=bearer(t), json=body)

    assert upload().status_code == 400
    store.change("UPDATE users SET data=JSON_SET(data,'$.import_only',true) WHERE user_id=%s", (aid,))
    assert upload().json["best_count"] == 1
    assert c.get("/api/v3/me/records", headers=bearer(t)).json["total"] == 1
    assert c.get("/api/v3/me/history", headers=bearer(t)).json["history"][0]["rating"] == 13000
    from modules.platform import service
    from modules.user_db import update_user_fields

    assert update_user_fields(aid, {"sega_id": "test", "sega_pwd": "fixture", "aime": 0})
    service.disconnect_game(aid, "legacy")
    assert me(t).status_code == 200
    assert c.get("/api/v3/me/records", headers=bearer(t)).json["total"] == 0
    assert c.get("/api/v3/me/history", headers=bearer(t)).json["history"] == []
    assert c.get("/player/session").json["signed_in"]
    assert upload().json["best_count"] == 1
    assert c.post("/oauth/revoke", data=dict(client_id=client, token=t["access_token"])).status_code == 200
    assert me(t).status_code == 401 and refresh(t).status_code == 400
    t = exchange(approve()["code"][0]).json
    review.decide(client, "records.write", "rejected")
    assert upload().status_code == 401
    assert refresh(t).status_code == 400
    assert c.get("/oauth/authorize", query_string=q).status_code == 403


def test_backup_csv(monkeypatch):
    import io
    from types import SimpleNamespace

    from modules.platform import dashboard, service

    profile = SimpleNamespace(region="jp")
    names = ["=test", "+song", "'title", 'a,"b"']
    rows = [dict(name=name, score="99.1234%", type="dx", difficulty="master", dx_score="N/A") for name in names]
    monkeypatch.setattr(service, "records", lambda p, kind: rows if kind == "best" else [])
    monkeypatch.setattr(service, "summary", lambda p: dict(name="Test", rating=100))
    data = dashboard.export_csv(profile)
    assert b"'=test" in data
    parsed = dashboard.parse_csv(profile, io.BytesIO(data))
    assert [row["title"] for row in parsed["records"]["best"]] == names
    assert parsed["records"]["best"][0]["dx_score"] == ""
    with pytest.raises(dashboard.Invalid):
        dashboard.parse_csv(SimpleNamespace(region="intl"), io.BytesIO(data))


def test_channels_recovery_friends(app, monkeypatch):
    c = app.test_client()
    aid, handle, recovery = register(c)
    other = app.test_client()
    friend, _, _ = register(other)
    from modules.platform.web import friendship

    friendship(aid, friend, "request")
    assert "Best 50</a>" not in c.get("/player/friends").text
    friendship(friend, aid, "accept")
    assert "Best 50</a>" in c.get("/player/friends").text
    friendship(aid, friend, "remove")
    from modules import event_tracker

    monkeypatch.setattr(event_tracker, "track_event", lambda *a, **kw: None)
    key = secrets.token_urlsafe(32)
    monkeypatch.setenv("JIETNG_LINE_KEY", key)
    sub = "U" + secrets.token_hex(16)

    def msg(text, private=True):
        return c.post(
            "/internal/v3/channels/line",
            json=dict(subject=sub, text=text, private=private),
            headers={"Authorization": "Bearer " + key},
        ).json["text"]

    assert c.post("/internal/v3/channels/line").status_code == 401
    assert msg("login", False) == msg("help", False)
    assert msg("help").split("?")[0].endswith("/player/commands")
    assert accounts.by_identity("line", sub) is None
    raw = msg("link").splitlines()[-1]
    channels.link(aid, raw)
    with pytest.raises(store.Invalid):
        channels.link(friend, raw)
    ticket = channels.login_ticket("line", sub, accounts.by_identity("line", sub))
    assert channels.enter(ticket)[0] == aid
    with pytest.raises(store.Invalid):
        channels.enter(ticket)
    with pytest.raises(store.Invalid):
        store.profile(friend, aid)
    assert accounts.by_identity("line", sub).user_id == aid
    assert "switch" not in msg("help") and "profiles" not in msg("help")
    assert msg("switch 2") == msg("help")
    assert accounts.by_identity("line", sub).user_id == aid
    assert accounts.identity_for_user("line", aid) == sub
    ticket = channels.login_ticket("line", sub, accounts.by_identity("line", sub))
    assert store.credentials(handle, "replacement-123", recovery=recovery) == (aid, None)
    assert c.get("/").status_code == 302
    with pytest.raises(store.Invalid):
        channels.enter(ticket)
    with pytest.raises(store.Invalid):
        store.credentials(handle, "replacement-456", recovery=recovery)
    from modules.platform.web import epoch_for
    channels.unlink(aid, "line", "replacement-123", epoch=epoch_for(aid))
    accounts.migrate_accounts()
    assert not accounts.by_identity("line", sub)


@pytest.mark.parametrize(
    "uri",
    [
        "http://example.org/",
        "https://x.example/#",
        "https://a@b/a",
        "https://app.com:bad",
        "https://x.example/?q=q",
        "javascript:alert(1)",
    ],
)
def test_redirect_validation(uri):
    with pytest.raises(store.Invalid):
        oauth.app_registration("owner", "name", uri)


def test_all_locales_web_and_line(app):
    import json

    from gateways import line_ui
    from modules.platform.locale import HTML

    c = app.test_client()
    aid, _, _ = register(c)
    sub = "U" + secrets.token_hex(16)
    accounts.link_verified_identity(aid, "line", sub)
    for code, html_lang in HTML.items():
        r = c.post("/player/language", data=dict(language=code, csrf_token=csrf(c.get("/"))))
        assert r.status_code == 204
        for path in ("overview", "apps", "security", "friends", "records", "songs"):
            page = c.get("/player/" + path)
            assert page.status_code == 200
            assert f'lang="{html_lang}"' in page.text
        with app.test_request_context("/"):
            for name in (
                "help",
                "b50",
                "recent",
                "settings",
                "bind",
                "link",
                "song",
            ):
                result = channels.execute("line", sub, name)
                assert result["language"] == code
                flex = line_ui.view(result)[0]
                if name in ("b50", "recent"):
                    assert result["command"] == "bind" and result["url"].endswith("/player/bind")
                    assert flex["type"] == "flex"
                if result.get("failed"):
                    assert flex["type"] == "text" and flex["text"].strip()
                    assert sub not in flex["text"]
                    continue
                assert len(json.dumps(flex["contents"], ensure_ascii=False).encode()) < (50000 if name=="help" else 30000)
                assert flex["type"] == "flex" and flex["contents"]["type"] == "bubble"
                assert sub not in flex["altText"]
    assert c.post("/player/language", data=dict(language="ko", csrf_token=csrf(c.get("/")))).status_code == 204
    assert channels.execute("line", sub, "help")["language"] == "ko"
    assert '<html lang="ko">' in c.get("/").text


def test_channel_command_contract_and_async_isolation(app, monkeypatch):
    import io
    import json
    import queue
    from unittest.mock import AsyncMock, Mock

    from PIL import Image

    from gateways.cards.render import messages
    from gateways.plain import view
    from modules.commands import dispatch, handlers, recognition
    from modules.messages import replies, results
    from modules.platform import commands
    from modules.runtime import workers
    from modules.user_db import update_user_field

    aid, _, _ = register(app.test_client())
    update_user_field(aid, "language", "ko")
    providers = ("line", "qq", "wechat")
    subjects = {p: "U" + secrets.token_hex(16) for p in providers}
    headers = {}
    for provider in providers:
        key = secrets.token_hex(24)
        headers[provider] = {"Authorization": "Bearer " + key}
        monkeypatch.setenv("JIETNG_" + provider.upper() + "_KEY", key)
        accounts.link_verified_identity(aid, provider, subjects[provider])
    monkeypatch.delenv("JIETNG_LINE_GATEWAY_URL", raising=False)
    for mod in (dispatch, commands):
        monkeypatch.setattr(mod, "track_event", Mock())
    monkeypatch.setattr(commands, "notify_admins_error", Mock())
    monkeypatch.setattr(replies, "get_latest_published_notice", lambda: None)
    monkeypatch.setattr(replies, "_pending", {})
    monkeypatch.setattr(workers, "task_tracking", dict(queued=[], running=[], completed=[]))
    monkeypatch.setattr(workers, "STATS", dict.fromkeys(workers.STATS, 0))
    for lane in (workers.image_tasks, workers.image_queries):
        monkeypatch.setattr(lane, "queue", queue.Queue(maxsize=1))
    c = create_app().test_client()

    def send(p, route="commands", *, auth=None, image=None, **data):
        payload = {"subject": subjects[p], **data}
        if route == "commands":
            payload.setdefault("scope", "user")
        body = (
            {"json": payload}
            if image is None
            else {"data": {"request": json.dumps(payload), "image": (io.BytesIO(image), "score.png")}}
        )
        return c.post(f"/internal/v3/channels/{p}/{route}", headers=headers[auth or p], **body)

    assert send("line", text="commands", auth="qq").status_code == 401
    assert send("line", text="bind", subject="other").status_code == 400
    assert send("qq", text="status", scope="room").status_code == 400
    assert send("wechat", operation="action", action="help bind").status_code == 400
    assert (
        send(
            "qq",
            operation="action",
            action=dict(name="record", song_id="abc123", target_profile=subjects["line"]),
        ).status_code
        == 400
    )
    assert (
        send(
            "wechat",
            operation="action",
            scope="group",
            conversation="g",
            action=dict(name="permission", decision="accept", request_id="r"),
        ).status_code
        == 400
    )
    assert send("qq", text="ocr", quote="1234").status_code == 400
    assert send("qq", text="ocr", image=b"invalid").status_code == 415
    from modules import notice_manager
    news = dict(id="news", content={"ko": "공지"}, date="2026-12-24", status="published")
    monkeypatch.setattr(notice_manager, "get_latest_published_notice", lambda: news)
    monkeypatch.setattr(replies, "record_notice_read", Mock())
    for kind, fields in [
        ("notice", dict(text="notice")),
        ("help", dict(text="commands")),
        ("help", dict(operation="action", action=dict(name="help", topic="calc_notes"))),
        ("calculation", dict(text="calc 100 10 20 30 5")),
    ]:
        responses = [send(p, **fields) for p in providers]
        assert all(r.status_code == 200 and r.headers["Cache-Control"] == "no-store" for r in responses)
        first = responses[0].json
        assert all(r.json == first for r in responses)
        assert first["language"] == "ko" and first["messages"][0]["type"] == kind
        assert messages(first)[0]["type"] == "flex" and view(first)["text"]
        for key in ("contents", "altText", "quickReply", "line.me", *subjects.values()):
            assert key not in str(first)
    img = results.image_message("https://example.com/score.jpg", "https://example.com/thumb.jpg")
    monkeypatch.setattr(handlers, "generate_records", AsyncMock(return_value=img))
    queued = send("qq", text="best50")
    assert queued.status_code == 202
    job = queued.json["job"]
    assert send("wechat", "result", job=job, subject=subjects["qq"]).status_code == 410
    assert send("qq", "result", job=job, subject="another").status_code == 410

    def run(lane):
        lane.run_item(lane.queue.get_nowait())
        lane.queue.task_done()

    run(workers.image_tasks)
    result = send("qq", "result", job=job)
    assert result.status_code == 200 and result.json == dict(language="ko", messages=[img])
    assert send("qq", "result", job=job).status_code == 410
    assert handlers.generate_records.await_args.args[:2] == (aid, aid)
    buf = io.BytesIO()
    Image.new("RGB", (3, 3)).save(buf, format="PNG")
    recognize = Mock(return_value={"parsed": {"title": "Song", "achievement": "99.1"}})
    monkeypatch.setattr(recognition, "recognize_score_image_bytes", recognize)
    monkeypatch.setattr(recognition, "validate_recognized_judgement", lambda data, **kw: data)
    job = send("wechat", text="ocr -details", image=buf.getvalue())
    assert job.status_code == 202
    run(workers.image_queries)
    result = send("wechat", "result", job=job.json["job"])
    assert recognize.call_args.args[0] == buf.getvalue()
    assert result.json["messages"][0]["type"] == "recognition"
    assert "Song" in view(result.json)["text"] and "Song" in str(messages(result.json))
    commands.notify_admins_error.assert_not_called()


@pytest.mark.parametrize("provider", ["line", "qq", "discord"])
def test_unregistered_group_song_and_ocr(app, monkeypatch, provider):
    import io
    import json
    import queue
    from unittest.mock import Mock

    from PIL import Image

    from modules.commands import recognition
    from modules.platform import channels, commands
    from modules.runtime import workers

    key = secrets.token_hex(24)
    monkeypatch.setenv("JIETNG_" + provider.upper() + "_KEY", key)
    monkeypatch.setenv("JIETNG_DASHBOARD", "1")
    monkeypatch.setattr(commands, "track_event", Mock())
    monkeypatch.setattr(commands.control, "config", lambda *_: ("", {}))
    monkeypatch.setattr(commands.control, "record", Mock(return_value=None))
    monkeypatch.setattr(channels.service, "songs", lambda *args: [dict(id="000008", type="std", title="Test")])
    monkeypatch.setattr(workers.image_queries, "queue", queue.Queue(maxsize=1))
    monkeypatch.setattr(workers, "task_tracking", dict(queued=[], running=[], completed=[]))
    monkeypatch.setattr(recognition, "recognize_score_image_bytes", lambda *a, **kw: {"parsed": {"title": "Test"}})
    monkeypatch.setattr(recognition, "validate_recognized_judgement", lambda data, **kw: data)
    c = create_app().test_client()
    base = "/internal/v3/channels/" + provider
    headers = {"Authorization": "Bearer " + key}
    subject = "U" + secrets.token_hex(16)
    data = dict(subject=subject, scope="group", conversation="room", mentioned=True)
    song = c.post(base, headers=headers, json=dict(data, text="song Test", private=False))
    assert song.json["songs"][0]["title"] == "Test"
    buf = io.BytesIO()
    Image.new("RGB", (3, 3)).save(buf, format="PNG")
    payload = dict(data, text="ocr -details", ephemeral=provider == "discord")
    job = c.post(base + "/commands", headers=headers, data={
        "request": json.dumps(payload), "image": (io.BytesIO(buf.getvalue()), "score.png")
    })
    assert job.status_code == 202
    lane = workers.image_queries
    lane.run_item(lane.queue.get_nowait())
    lane.queue.task_done()
    result = c.post(base + "/result", headers=headers, json=dict(subject=subject, job=job.json["job"]))
    assert result.json["messages"][0]["type"] == "recognition"
    assert accounts.by_identity(provider, subject) is None


@pytest.mark.parametrize("language", ("zh", "zh-tw", "ja", "ko", "en"))
def test_first_line_login_over_https(app, monkeypatch, language):
    from modules.platform import locale
    from modules.user_db import update_user_field

    origin = "https://example.org"
    monkeypatch.setenv("JIETNG_PUBLIC_URL", origin)
    subject = "U" + secrets.token_hex(16)
    assert accounts.by_identity("line", subject) is None
    store.change("INSERT INTO channel_locales VALUES (%s,%s)", (store.digest("line:" + subject), language))
    code = channels.login_ticket("line", subject, None)
    parts = urlsplit(f"{origin}/enter?lang={language}#{code}")
    assert parts.query == "lang=" + language and len(parts.fragment) == 43
    enter_path = parts.path + "?" + parts.query
    html_lang = f'lang="{locale.HTML[language]}"'
    c = app.test_client()
    page = c.get(enter_path, base_url=origin, headers={"Accept-Language": "en"})
    assert f'action="{enter_path}"' in page.text
    assert html_lang in page.text
    assert page.headers["Referrer-Policy"] == "same-origin"
    payload = dict(csrf_token=csrf(page), code=parts.fragment)
    for referrer in ("", "https://other.example/enter"):
        assert (
            c.post("/enter", base_url=origin, data=payload, headers={"Referer": referrer}).status_code == 400
        )
    assert accounts.by_identity("line", subject) is None
    invalid = c.post(
        enter_path,
        base_url=origin,
        data=dict(payload, code="Z" * 43),
        headers={"Referer": origin + "/enter", "Accept-Language": "en"},
    )
    assert invalid.status_code == 303 and invalid.location == "/login"
    retry = c.get(invalid.location, base_url=origin)
    assert html_lang in retry.text and 'role="alert"' not in retry.text
    passed = c.post(enter_path, base_url=origin, data=payload, headers={"Referer": origin + "/enter"})
    assert passed.status_code == 303
    reopened = c.get(enter_path, base_url=origin)
    assert reopened.status_code == 303 and reopened.location == "/#_"
    assert c.get("/login", base_url=origin).location == "/"
    for token in (payload["csrf_token"], csrf(c.get("/", base_url=origin))):
        repeated = c.post(
            enter_path, base_url=origin, data=dict(payload, csrf_token=token),
            headers={"Referer": origin + "/enter"},
        )
        assert repeated.status_code == 303 and repeated.location == "/"
    user = accounts.by_identity("line", subject)
    assert user and store.profile(user.account_id).uid == user.user_id
    assert channels.preferred("line", subject, user) == language
    with pytest.raises(store.Invalid):
        channels.enter(parts.fragment)
    update_user_field(user.user_id, "personal_info", {"rating": 15200, "name": "テスト"})
    page = c.get("/", base_url=origin)
    assert page.status_code == 200 and html_lang in page.text
    assert all(word not in page.text for word in ("maimai DX", "でらっくす", "舞萌"))
    assert 'class="rec-profile-rating-image"' in page.text
    for code in locale.OPTIONS:
        with c.session_transaction(base_url=origin) as session:
            assert session["player"] == user.account_id
        update_user_field(user.user_id, "language", code)
        assert c.get("/", base_url=origin).status_code == 200


def test_player_login_returns_to_local_page_and_respects_revocation(app):
    c = app.test_client()
    aid, handle, _ = register(c)
    store.change("UPDATE player_logins SET epoch=epoch+1 WHERE account_id=%s", (aid,))
    assert c.get("/enter").status_code == 200
    assert c.get("/player/records?kind=recent&q=abc&next=https://example.org").location == "/login"
    data = dict(csrf_token=csrf(c.get("/login")), email=handle+"@example.org", password="wrong-password")
    bad = c.post("/login", data=data)
    assert bad.status_code == 400 and 'role="alert"' in bad.text and handle in bad.text
    assert "wrong-password" not in bad.text
    signed_in = c.post("/login", data=dict(data, password="long-enough-123"))
    assert signed_in.location == "/player/records?q=abc&kind=recent"
    assert c.get(signed_in.location).status_code == 200


def test_player_noteshub_catalog_fragments_and_legacy_links(app, monkeypatch, tmp_path):
    import json

    from modules import config_loader

    monkeypatch.setenv("JIETNG_NOTESHUB_DATA", str(tmp_path))
    (tmp_path / "charts").mkdir()
    song = dict(
        id="012345",
        title="Song <Test>",
        artist="Example",
        aliases=["测试曲"],
        bpm=150,
        levels=[dict(difficulty="MASTER", chartType="DX", level="13+", constant=13.8, designer="Designer")],
    )
    (tmp_path / "index.json").write_text(json.dumps({"songs": [song]}))
    (tmp_path / "charts" / "012345.json").write_text(
        json.dumps(dict(song, charts=[dict(difficulty="MASTER", maxNotes=1234, notes="sensitive")]))
    )

    c = app.test_client()
    url = "/player/songs"
    headers = {"X-JiETNG-Fragment": "catalog"}
    assert c.get(url, headers=headers).status_code == 302
    register(c)
    original = config_loader.read_dxdata
    legacy = dict(id="abc123", title=song["title"], type="dx", artist=song["artist"])
    monkeypatch.setattr(config_loader, "read_dxdata", lambda r: ([legacy], []))
    from modules.platform import service
    monkeypatch.setattr(service, "records", lambda *_: pytest.fail("Song details should not load player scores"))
    page = c.get(url, query_string=dict(q="测试曲", level="13+", kind="dx", song="abc123"), headers=headers)
    assert page.status_code == 200 and '<html' not in page.text
    assert 'Song &lt;Test&gt;' in page.text and 'song=012345' in page.text
    assert '1234' in page.text and 'sensitive' not in page.text
    assert 'class="song-detail"' in page.text
    for response in (page, c.get(url + "?song=nh-012345")):
        assert 'class="note-counts"' in response.text and 'class="return-songs"' in response.text
        assert 'class="song-plays"' not in response.text and 'class="play-box"' not in response.text
    assert 'class="empty-state"' in c.get(url + "?kind=std", headers=headers).text
    assert c.get(url + "?song=nh-../../private").status_code == 400
    monkeypatch.setattr(config_loader, "read_dxdata", original)


@pytest.mark.skipif(os.getenv("JIETNG_RENDER_TESTS") != "1", reason="requires local Chromium")
def test_player_navigation_and_motion(app, monkeypatch):
    import threading

    from playwright.sync_api import sync_playwright
    from werkzeug.serving import make_server

    server = make_server("127.0.0.1", 0, app, threaded=True)
    origin = f"http://127.0.0.1:{server.server_port}"
    monkeypatch.setenv("JIETNG_PUBLIC_URL", origin)
    monkeypatch.setenv("JIETNG_SITE_ENABLED", "1")
    subject = "U" + secrets.token_hex(16)
    store.change("INSERT INTO channel_locales VALUES (%s,%s)", (store.digest("line:" + subject), "en"))
    login = origin + "/enter?lang=en#" + channels.login_ticket("line", subject, None)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": 390, "height": 812})
            page.set_default_timeout(6500)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(login)
            page.click("#enter")
            page.wait_for_url(origin + "/")
            page.goto(login)
            page.wait_for_url(origin + "/")
            page.wait_for_selector(".page-overview")
            assert page.locator(".topbar h1").is_hidden()
            assert page.locator(".topbar").evaluate("e => e.offsetHeight") == 0
            assert "#" not in page.url and page.locator("#enter,[role=alert]").count() == 0
            page.evaluate("""() => {
              window.pageAnimations=[]
              document.addEventListener("animationstart",e=>{
                if(e.target.matches("main.rec-page")) pageAnimations.push(e.animationName)
              })
              for(const key of ["security","records","songs"]) document.querySelector('.links a[href="/player/'+key+'"]').click()
            }""")
            page.wait_for_url(origin + "/player/songs")
            page.wait_for_selector(".song-card")
            assert page.locator(".topbar h1").is_visible()
            page.evaluate("""async () => {
                const page = document.querySelector("main.rec-page")
                await Promise.allSettled(page.getAnimations().map(a => a.finished))
            }""")
            assert page.evaluate("pageAnimations.filter(n=>n==='player-arrive').length") == 1
            assert page.locator(".links [aria-current=page]").get_attribute("href") == "/player/songs"
            page.click(".song-card")
            page.wait_for_selector("dialog.is-open")
            page.emulate_media(color_scheme="dark")
            page.wait_for_function("getComputedStyle(document.body).backgroundColor === 'rgb(20, 21, 23)'")
            assert page.locator("dialog.is-open").is_visible()
            page.emulate_media(color_scheme="light")
            page.wait_for_function("getComputedStyle(document.body).backgroundColor !== 'rgb(20, 21, 23)'")
            assert page.evaluate("getComputedStyle(document.activeElement).outlineStyle") == "none"
            page.evaluate("""async () => {
                const dialog = document.querySelector("dialog")
                await Promise.allSettled(dialog.getAnimations().map(a=>a.finished))
                window.closedWithMotion = false
                dialog.addEventListener('transitionstart', e => {
                    if (dialog.classList.contains("is-closing") && e.propertyName==="transform")
                        window.closedWithMotion=true
                })
            }""")
            page.keyboard.press("Escape")
            page.wait_for_selector("dialog[open]", state="detached")
            assert page.evaluate("window.closedWithMotion")
            page.emulate_media(reduced_motion="reduce")
            page.go_forward()
            page.wait_for_selector("dialog.is-open")
            page.emulate_media(color_scheme="dark")
            page.wait_for_function("getComputedStyle(document.body).backgroundColor === 'rgb(20, 21, 23)'")
            assert page.locator("dialog.is-open").is_visible()
            page.emulate_media(color_scheme="light")
            page.wait_for_function("getComputedStyle(document.body).backgroundColor !== 'rgb(20, 21, 23)'")
            assert page.locator("dialog").evaluate("el=>el.getAnimations().length") == 0
            page.click(".return-songs")
            page.wait_for_selector("dialog[open]", state="detached")
            page.go_back()
            page.wait_for_url(origin + "/")
            page.wait_for_selector(".rec-profile-slot")
            assert page.locator(".links a").count() == 6
            assert page.locator('.desk-side a[href="/player/apps"]').count() == 0
            for width in (320, 390, 820):
                page.set_viewport_size({"width": width, "height": 812})
                assert page.locator(".links").is_hidden()
                page.click(".desk-toggle")
                assert page.locator(".desk-side").evaluate("""nav => {
                    const bar = nav.getBoundingClientRect()
                    return getComputedStyle(nav).position === 'fixed' && bar.top >= 50 && bar.top < 75 &&
                        bar.bottom <= innerHeight && bar.left >= 0 && bar.right <= innerWidth &&
                        document.documentElement.scrollWidth <= innerWidth &&
                        [...nav.querySelectorAll('a')].every(a => a.scrollWidth <= a.clientWidth)
                }""")
                page.keyboard.press("Escape")
            page.set_viewport_size({"width": 390, "height": 812})
            page.click('.desk-toggle')
            page.click('.links a[href="/player/security"]')
            page.wait_for_selector(".activity")
            page.set_viewport_size({"width": 1280, "height": 900})
            assert page.locator(".months [data-day]").count() in (365, 366)
            for width in (360, 390, 1280):
                page.set_viewport_size({"width": width, "height": 900})
                assert page.locator(".months").evaluate("""grid => {
                    const card = grid.closest(".activity").getBoundingClientRect()
                    const box = grid.getBoundingClientRect()
                    const cell = grid.querySelector("[data-day]").getBoundingClientRect()
                    return cell.width >= 7 && Math.abs(cell.width - cell.height) < 1 &&
                        grid.scrollWidth === grid.clientWidth && grid.children.length === 2 &&
                        Math.abs((box.left - card.left) - (card.right - box.right)) < 1
                }""")
            output = page.locator(".activity output")
            initial = output.inner_text()
            cell = page.locator("[data-day]").last
            cell.hover()
            assert output.inner_text() == cell.get_attribute("aria-label")
            cell.click()
            page.locator(".activity h2").hover()
            assert output.inner_text() == initial
            assert page.locator(".months .is-selected").count() == 0
            page.set_viewport_size({"width": 390, "height": 812})
            apps = page.locator('.panel-intro a[href="/player/apps"]')
            title = apps.inner_text().strip()
            apps.click()
            page.wait_for_selector(".page-apps")
            assert page.locator(".topbar h1").inner_text().strip() == title
            assert page.locator(".topbar .go-back").is_visible()
            assert not page.locator(".topbar .brand").is_visible()
            assert page.locator(".links [aria-current=page]").get_attribute("href") == "/player/security"
            page.click(".go-back")
            page.wait_for_selector('.activity')
            assert page.locator(".account-settings").count() == 0
            page.click(".desk-toggle")
            page.click('.links a[href="/player/settings"]')
            page.wait_for_selector('.account-settings input[value=bind]', state="attached")
            assert page.locator('.sign-in-methods').count() == 1
            assert page.locator(".topbar .go-back").is_hidden()
            assert page.locator(".topbar .brand").is_visible()
            assert not page.locator(".picker").count()
            page.click(".desk-toggle")
            page.click('.desk-extra a[href="/player/developer"]')
            page.wait_for_selector(".page-developer")
            active = page.locator(".desk-side [aria-current=page]")
            assert active.get_attribute("href") == "/player/developer"
            assert page.locator(".go-back").is_hidden() and page.locator(".topbar .brand").is_visible()
            assert page.evaluate("Array.isArray(window.pageAnimations)")
            page.go_back()
            page.wait_for_selector(".page-settings")
            assert active.get_attribute("href") == "/player/settings"
            page.go_forward()
            page.wait_for_selector(".page-developer")
            assert active.get_attribute("href") == "/player/developer"
            for section in ("api", "guide"):
                page.click(".desk-toggle")
                page.click(f'.desk-side [data-section="{section}"]')
                page.wait_for_selector(f".page-{section}")
                assert active.get_attribute("href") == f"/player/{section}"
                assert page.locator(".topbar .go-back").is_hidden()
                assert page.locator(".topbar .brand").is_visible()
            page.click('.guide-tool')
            page.wait_for_selector(".page-bookmarklet")
            page.click(".topbar .go-back")
            page.wait_for_selector(".page-guide")
            assert page.locator(".topbar .go-back").is_hidden()
            page.click('.desk-toggle')
            page.click('.links a[href="/player/records"]')
            page.wait_for_selector('.record-tabs')
            assert page.locator('.record-tabs a').count() == 2
            assert page.locator('#view-picker,.rec-view-button').count() == 0
            assert page.locator('[data-quick-view=best][aria-current]').count() == 1
            page.click('[data-quick-view=recent]')
            page.wait_for_url(origin + "/player/records?kind=recent")
            page.fill(".record-search input[type=search]", "foo")
            assert page.locator(".record-search button").is_hidden()
            page.wait_for_url(origin + "/player/records?kind=recent&q=foo")
            assert page.locator('[data-quick-view="recent"][aria-current]').count()==1
            # A fixed bar can have the correct bounds but still sit behind
            # cards when view-transition-name creates a stacking context.
            from modules.platform import service

            score = dict(
                name="Song", song_id="sample", type="dx", difficulty="master", score="100.5616%",
                internalLevelValue=14.0, dx_score="1909/2070", dx_star=2, ra=310,
            )
            monkeypatch.setattr(service, "records", lambda p, kind: [score] * 30)
            for motion in ("no-preference", "reduce"):
                page.emulate_media(reduced_motion=motion)
                page.goto(origin + "/player/records")
                page.locator(".rec-card").nth(10).evaluate("card => card.scrollIntoView()")
                page.click(".desk-toggle")
                assert page.locator(".links").evaluate("""async nav => {
                    await document.fonts.ready
                    await Promise.allSettled(document.getAnimations().map(a => a.finished))
                    if (scrollY < 20) return false
                    return [...nav.querySelectorAll('a')].every(link => {
                        const r = link.getBoundingClientRect()
                        const x = r.left + r.width / 2, y = r.top + r.height / 2
                        return link.contains(document.elementFromPoint(x, y))
                    })
                }""")
                page.click('.links a[href="/player/friends"]')
                page.wait_for_selector(".page-friends")
                page.evaluate("""async () => {
                    await Promise.allSettled(document.querySelector('.page-friends').getAnimations().map(a=>a.finished))
                    window.friendTabs = document.querySelector('.page-friends .panel-intro nav')
                }""")
                for width in (390, 1340):
                    page.set_viewport_size({"width":width,"height":812})
                    positions = "() => Array.from(friendTabs.children, a => [a.getBoundingClientRect().x, a.getBoundingClientRect().y])"
                    initial_tabs = page.evaluate(positions)
                    for pos in (2, 3, 1):
                        tab = page.locator(f".page-friends .panel-intro a:nth-child({pos})")
                        tab.click()
                        page.wait_for_selector(f".page-friends .panel-intro a:nth-child({pos})[aria-current]")
                        assert page.evaluate("friendTabs.isConnected")
                        assert page.evaluate(positions) == initial_tabs
                page.set_viewport_size({"width":390,"height":812})

            from modules.user_db import update_user_field

            uid = accounts.by_identity("line", subject).user_id
            for key, value in {"sega_id": "sample", "sega_pwd": "sample", "version": "jp"}.items():
                update_user_field(uid, key, value)
            check_roster_and_score_refresh(page, origin, monkeypatch, score)
            monkeypatch.setattr(service, "records", lambda p, kind: [])
            started = threading.Event()
            release = threading.Event()

            def sync(profile):
                if started.is_set():
                    raise store.Invalid("请稍后再同步")
                started.set()
                assert release.wait(8)
                update_user_field(profile.uid, "personal_info", {"rating": 15750, "name": "Test"})

            monkeypatch.setattr(service, "sync", sync)
            page.click('.desk-toggle')
            page.click('.links a[href="/player/overview"]')
            page.wait_for_selector(".profile-action")
            assert page.locator(".topbar h1").is_hidden()
            page.evaluate("window.originalHeader = document.querySelector('.topbar')")
            try:
                page.click(".profile-action")
                assert started.wait(3)
                assert page.locator(".profile-action").is_disabled()
            finally:
                release.set()
            page.wait_for_selector('[aria-label="Rating 15750"]')
            page.click(".profile-action")
            page.wait_for_selector(".feedback[role=alert]")
            assert page.locator('[aria-label="Rating 15750"]').is_visible()
            assert page.locator(".profile-action").is_enabled()
            assert page.evaluate("window.originalHeader === document.querySelector('.topbar')")
            assert not errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()


def check_roster_and_score_refresh(page, origin, monkeypatch, score):
    from modules.platform import score_sheet, service
    from modules.platform.game_friends import GameFriends

    def roster(self, member):
        if member:
            return dict(game_tab=True, game_key=member, friend=member, title=member,
                        game_profile=dict(name=member, rating=12345), game_scores=[score])
        rows = [dict(name=f"Player {i:02}", key=str(i), rating=12345) for i in reversed(range(25))]
        return dict(game_tab=True, favorites=rows + [dict(name="Other", key="other", rating=12345)])

    def refresh(profile, title, kind, ctx):
        ctx["rows"][0]["history"] = "5 PC"
        ctx["refreshed"] = True

    with monkeypatch.context() as scoped:
        scoped.setattr(GameFriends, "context", roster)
        scoped.setattr(service, "records", lambda p, kind="best": [score])
        scoped.setattr(score_sheet, "refresh", refresh)
        page.emulate_media(reduced_motion="no-preference")
        page.goto(origin + "/player/friends?tab=game")
        page.fill("[data-filter-friends]", "PLAY")
        page.click("[data-order-friends]")
        for toolbar in (True, False):
            card = page.locator("[data-member]:visible").nth(15)
            card.evaluate("el=>el.scrollIntoView({block:'center',behavior:'instant'})")
            top = page.evaluate("scrollY")
            assert top > 500
            card.click()
            page.wait_for_selector(".game-profile")
            if toolbar:
                page.click(".go-back")
            else:
                page.go_back()
            page.wait_for_selector(".game-tools")
            assert page.input_value("[data-filter-friends]") == "PLAY"
            assert page.locator("[data-member]:visible").count() == 25
            assert card.get_attribute("data-member") == "Player 15"
            assert abs(page.evaluate("scrollY") - top) <= 1
        page.goto(origin + "/player/records")
        page.click("[data-score-sheet]")
        page.wait_for_selector(".score-panel")
        page.evaluate("window.originalSheet = document.querySelector('.score-panel')")
        page.click(".rec-fetch button")
        page.wait_for_selector(".inline-record-history:text('5 PC')")
        assert page.evaluate("originalSheet === document.querySelector('.score-panel')")
        page.click(".score-close")
        page.wait_for_selector(".score-panel", state="detached")
        page.wait_for_selector("main[aria-busy]", state="detached")


def test_single_game_account(app, monkeypatch):
    from modules.user_db import update_user_field

    c = app.test_client()
    aid, _, _ = register(c)
    path = "/player/settings"
    assert c.get("/player/profiles").location == "/player/security"
    unbound = c.get(path)
    assert "binding-empty" in c.get("/").text
    assert "/player/profiles" not in unbound.text
    assert 'value="bind"' in unbound.text
    assert 'value="disconnect"' not in unbound.text
    for key, value in [
        ("language", "ja"),
        ("personal_info", {"name": "ヨハク", "rating": 15000}),
        ("import_only", True),
    ]:
        update_user_field(aid, key, value)
    bound = c.get(path)
    assert "ヨハク" in c.get("/player/security").text and "インポートのみ" in c.get("/player/security").text
    assert "インポート管理" in bound.text and "ゲームアカウントを連携" in bound.text
    assert "ゲーム連携を解除" in bound.text and "/player/profiles" not in bound.text
    assert 'value="sync"' not in bound.text
    assert "プロフィール追加" not in bound.text and "切り替え" not in bound.text
    assert f"<code>{aid}</code>" not in bound.text
    assert 'name="label"' not in bound.text and 'value="select"' not in bound.text
    assert 'name="confirm" value="yes"' in bound.text
    for op in ("create", "select", "disconnect"):
        result = c.post(
            "/player/action",
            data=dict(
                csrf_token=csrf(bound),
                page="settings",
                op=op,
                profile_id=aid,
                label="other",
                region="intl",
                target=aid,
            ),
        )
        assert result.status_code == 400
    assert store.one("SELECT COUNT(*) FROM game_profiles WHERE account_id=%s", (aid,))[0] == 1
    assert store.profile(aid).uid == aid
    for key, value in (("sega_id", "sample"), ("sega_pwd", "test-only"), ("version", "jp")):
        update_user_field(aid, key, value)
    linked = c.get(path)
    assert linked.text.count('name="op" value="settings"') == 1 and 'value="sync"' not in linked.text
    assert "連携先を変更" in linked.text and "ゲーム連携を解除" in linked.text
    assert 'value="sync"' in c.get("/").text
    data = dict(csrf_token=csrf(linked), profile_id=aid, page="settings")
    update = c.post("/player/action", data=dict(data, op="bind"))
    query = parse_qs(urlsplit(update.location).query)
    assert query["mode"] == ["rebind"] and query["entry"] == ["update"]
    assert query["from_page"] == ["settings"]
    monkeypatch.setattr(channels, "refresh_menu", lambda uid: None)
    assert "過去のスコアは残ります" not in linked.text and "完全に削除" in linked.text
    assert c.post("/player/action", data=dict(data, op="disconnect", confirm="yes")).status_code == 400
    result = c.post(
        "/player/action",
        data=dict(data, op="disconnect", confirm="yes", game_revision="legacy"),
        headers={"X-JiETNG-Fragment": "page"},
    )
    assert result.status_code == 200 and 'data-page="settings"' in result.text
    assert 'value="disconnect"' not in result.text and 'value="bind"' in result.text
    assert 'name="op" value="settings"' in c.get(path).text
    assert "ヨハク" not in c.get("/").text


@pytest.mark.parametrize("via_chat", [True, False])
def test_disconnect_game_deletes_only_confirmed_scores(app, monkeypatch, via_chat, tmp_path):
    from unittest.mock import Mock

    from modules import import_token_manager as tokens
    from modules.api import account
    from modules.import_manager import ImportValidationError, import_processed_payload
    from modules.platform import service
    from modules.record_manager import write_record
    from modules.user_db import get_user, update_user_fields

    c = app.test_client()
    uid, handle, _ = register(c)
    monkeypatch.setattr(tokens, "INDEX_FILE", str(tmp_path / "tokens.json"))
    other, _, _ = register(app.test_client())
    for player in (uid, other):
        assert update_user_fields(player, dict(
            game_revision="first", personal_info={"name": "Player", "rating": 14100},
            last_import={"profile": {"rating": 14100}}, last_update="2026-01-01", language="zh",
            sega_id="sample", sega_pwd="fixture", aime=2,
        ))
        for recent in (True, False):
            write_record(player, [{"name": "song"}], recent=recent)
        store.remember_rating(player, 14100)

    token = tokens.create_import_token(uid)
    assert tokens.verify_import_token(token["token"])["game_revision"] == "first"
    before = store.one("SELECT epoch,password_hash FROM player_logins WHERE account_id=%s", (uid,))

    def counts(player):
        return [store.one(f"SELECT COUNT(*) FROM {table} WHERE user_id=%s", (player,))[0]
                for table in ("best_records", "recent_records")] + [len(service.history(store.profile(player)))]

    monkeypatch.setattr(channels, "refresh_menu", Mock())
    monkeypatch.setattr(account, "current_client", Mock())
    if via_chat:
        legacy = "/account/unbind?token=retired"
        assert c.get(legacy).location == "/player/settings"
        assert c.post(legacy, data={"game_revision": "first"}).status_code in (400, 405)
        page = c.get(legacy, follow_redirects=True)
    else:
        page = c.get("/player/settings")
    path = "/player/action"
    data = dict(csrf_token=csrf(page), op="disconnect", confirm="yes", page="settings", profile_id=uid)
    assert 'name="game_revision" value="first"' in page.text and "永久删除" in page.text
    assert c.post(path, data=dict(data, game_revision="stale")).status_code in (400, 409)
    assert counts(uid) == counts(other) == [1, 1, 1]
    with monkeypatch.context() as patch:
        import modules.user_db as db
        patch.setattr(db, "save_user", Mock(side_effect=RuntimeError("storage failure")))
        with pytest.raises(RuntimeError):
            service.disconnect_game(uid, "first")
    assert counts(uid) == [1, 1, 1] and get_user(uid)["import_tokens"]
    assert c.post(path, data=dict(data, game_revision="first")).status_code in (200, 303)
    assert counts(uid) == [0, 0, 0] and counts(other) == [1, 1, 1]
    assert store.one("SELECT handle FROM player_logins WHERE account_id=%s", (uid,)) == (handle,)
    saved = get_user(uid)
    assert saved["language"] == "zh" and saved["game_revision"] != "first"
    assert not {"sega_id", "sega_pwd", "aime", "last_import", "personal_info", "last_update"} & saved.keys()
    assert saved["import_tokens"] and saved["import_only"]
    assert c.get("/player/session").json["signed_in"]
    assert store.one("SELECT epoch,password_hash FROM player_logins WHERE account_id=%s", (uid,)) == before
    assert not update_user_fields(uid, {"import_tokens": [{}]}, revision="first")
    payload = {"records": {"best": [{"name": "late import", "score": 100}]}}
    with pytest.raises(ImportValidationError, match="game account changed"):
        import_processed_payload(uid, payload, "web_csv", revision="first")
    with pytest.raises(ImportValidationError, match="import token revoked"):
        import_processed_payload(uid, payload, "import_token:fixture")
    assert counts(uid) == [0, 0, 0]
    assert tokens.verify_import_token(token["token"])["game_revision"] == saved["game_revision"]
    result = c.post("/api/v2/import/records", json=payload, headers={"Authorization": "Bearer " + token["token"]})
    assert result.status_code == 200
    assert counts(uid)[0] == 1


def test_player_jp_pause_displays_localized_error_without_login(app, monkeypatch, tmp_path):
    from unittest.mock import AsyncMock

    from modules import maimai_sync
    from modules.maimai import jp_access
    from modules.user_db import update_user_field

    c = app.test_client()
    aid, _, _ = register(c)
    p = store.profile(aid)
    for key, value in {"sega_id": "sample", "sega_pwd": "sample", "version": "jp", "language": "zh"}.items():
        update_user_field(p.uid, key, value)
    monkeypatch.setattr(jp_access, "STATE", tmp_path / "jp-access-until")
    monkeypatch.setattr(maimai_sync, "login_to_maimai", AsyncMock())
    jp_access.pause()
    data = dict(csrf_token=csrf(c.get("/")), profile_id=p.id, page="overview", op="sync")
    result = c.post("/player/action", data=data, headers={"X-JiETNG-Fragment": "page"})
    assert result.status_code == 429 and result.json["error"] == jp_access.MESSAGE
    maimai_sync.login_to_maimai.assert_not_awaited()


def test_player_in_place_sync_and_session(app, monkeypatch):
    from modules.platform import service
    from modules.user_db import update_user_field

    c = app.test_client()
    monkeypatch.delenv("JIETNG_WEB_LINE_LOGIN", raising=False)
    assert "/linebot/liff" not in c.get("/login").text
    monkeypatch.setenv("JIETNG_WEB_LINE_LOGIN", "1")
    assert 'href="/linebot/liff?action=login"' in c.get("/login").text
    anonymous = c.get("/player/session")
    assert not anonymous.json["signed_in"] and anonymous.json["csrf"]
    assert anonymous.headers["Cache-Control"] == "no-store"
    aid, _, _ = register(c)
    assert c.get("/player/session").json == {"signed_in": True}
    p = store.profile(aid)
    for key, value in {"sega_id": "sample", "sega_pwd": "sample", "version": "jp"}.items():
        update_user_field(p.uid, key, value)
    headers = {"X-JiETNG-Fragment": "page"}
    before = c.get("/", headers=headers)
    assert "<html" not in before.text and 'data-page="overview"' in before.text
    data = dict(csrf_token=csrf(before), profile_id=p.id, page="overview", op="sync")

    def sync(profile):
        assert profile.uid == p.uid
        update_user_field(p.uid, "personal_info", {"rating": 15750, "name": "Test"})

    monkeypatch.setattr(service, "sync", sync)
    result = c.post("/player/action", data=data, headers=headers)
    assert result.status_code == 200 and "<html" not in result.text
    assert 'aria-label="Rating 15750"' in result.text

    def fail(profile):
        raise store.Invalid("请稍后再同步")

    monkeypatch.setattr(service, "sync", fail)
    error = c.post("/player/action", data=data, headers=headers)
    assert error.status_code == 400 and error.json["error"]
    assert 'aria-label="Rating 15750"' in c.get("/").text
    with c.session_transaction() as session:
        session.pop("player")
    assert c.post("/player/action", data=data, headers=headers).status_code == 401


def test_record_sheet_paired_charts_open_distinct_sides():
    from modules.platform.score_sheet import chart_row

    chart = dict(difficulty="UTAGE", chart_index=0)
    songs = [dict(id=key, key=key, levels=[chart]) for key in ("123456_L", "123456_R")]
    row = chart_row(chart, "utage", None, "utage", "utage", songs)
    assert [link["url"] for link in row["links"]] == [
        "https://notes.shimoku.org/song/123456_L?diff=0",
        "https://notes.shimoku.org/song/123456_R?diff=0",
    ]


@pytest.mark.parametrize("end,start,length", [
    ("2026-12-25", "2025-12-26", 365),
    ("2024-02-29", "2023-03-01", 366),
    ("2024-12-29", "2023-12-30", 366),  # Saturday through Sunday spans 54 columns.
])
def test_attendance_rolling_year(monkeypatch, end, start, length):
    from datetime import date

    from modules.platform import attendance

    first, last = date.fromisoformat(start), date.fromisoformat(end)

    def rows(query, params):
        assert params == ("profile", first, last)
        return [(first, 2), (last, 5)]

    monkeypatch.setattr(store, "rows", rows)
    calendar = attendance.calendar("profile", last)
    assert len(calendar["days"]) == length and calendar["first_weekday"] == first.isoweekday() % 7
    assert calendar["days"][0] == (start, 2, 2) and calendar["days"][-1] == (end, 5, 4)
    assert calendar["play_count"] == 7 and calendar["active_days"] == 2


def test_recent_attendance_uses_play_day_and_deduplicates_rotating_slots(app):
    from datetime import date, timedelta

    from lxml import etree

    from modules.maimai.records import _playlog_fields
    from modules.platform import attendance, service
    from modules.record_manager import write_record
    from modules.user_db import update_user_fields

    client = app.test_client()
    aid, _, _ = register(client)
    p = store.profile(aid)
    today = date.today()
    yesterday = today - timedelta(days=1)
    block = etree.HTML(f"""
        <div class="sub_title"><b>TRACK 2</b> {yesterday:%Y/%m/%d} 23:58</div>
        <form action="playlogDetail/"><input name="idx" value="3,100"></form>""")
    row = dict(name="A", type="dx", difficulty="master", score="99.0000%", dx_score="1 / 2",
               **_playlog_fields(block))
    assert row["track"] == "2" and row["playlog_id"] == "3,100"
    link = etree.HTML('<a href="playlogDetail/?idx=2%2C100">2025/1/1 00:00</a>')
    assert _playlog_fields(link)["playlog_id"] == "2,100"
    store.remember_rating(p.uid, 15000)
    write_record(p.uid, [dict(row, played_at=None)], recent=True)
    assert attendance.calendar(p.id, today)["play_count"] == 0
    write_record(p.uid, [row], recent=True)
    write_record(p.uid, [dict(row, playlog_id="15,100", dx_score="1/2", score="99%")], recent=True)
    before = attendance.calendar(p.id, today)
    assert before["days"][-2:] == [(yesterday.isoformat(), 1, 4), (today.isoformat(), 0, 0)]
    assert before["active_days"] == before["play_count"] == 1
    new = [dict(row, played_at=f"{today} 09:00", playlog_id=f"0,{i}") for i in range(101,105)]
    write_record(p.uid, new[:2] + [row], recent=True)
    write_record(p.uid, new, recent=True)
    write_record(p.uid, new, recent=True)
    assert attendance.calendar(p.id, today)["days"][-2:] == [
        (yesterday.isoformat(), 1, 1), (today.isoformat(), 4, 4)]
    assert "rec-attendance-level-4" in client.get("/player/security").text
    assert update_user_fields(p.uid, dict(sega_id="sample", sega_pwd="fixture", game_revision="test"))
    service.disconnect_game(p.uid, "test")
    assert not attendance.calendar(p.id, today)["play_count"]


def test_record_sheet_refresh_is_scoped_to_one_song(app, monkeypatch, tmp_path):
    import json

    from modules.platform import score_sheet
    from modules.record_manager import write_record
    from modules.user_db import update_user_field

    song = dict(
        id="011236",
        title="Last Samurai",
        artist="Street",
        bpm=57,
        levels=[
            dict(difficulty=d, chartType="DX", level="13+", constant=13.9)
            for d in ("BASIC", "ADVANCED", "EXPERT", "MASTER")
        ],
    )
    monkeypatch.setenv("JIETNG_NOTESHUB_DATA", str(tmp_path))
    (tmp_path / "index.json").write_text(json.dumps({"songs": [song]}))
    c = app.test_client()
    aid, _, _ = register(c)
    uid = store.profile(aid).uid
    params = dict(title=song["title"], type="dx", diff="master")
    current = dict(
        name=song["title"],
        type="dx",
        difficulty="master",
        score="99.5000%",
        dx_score="10/12",
        score_icon="ssp",
        combo_icon="fc",
        sync_icon="fs",
    )
    write_record(uid, [current, dict(current, type="std"), dict(current, name="Other")])
    write_record(uid, [dict(current, score="91.0000%"), dict(current, score="92.0000%")], recent=True)
    url = "/player/score"
    headers = {"X-JiETNG-Fragment": "score"}
    assert app.test_client().get(url, query_string=params).location == "/login"
    sheet = c.get(url, query_string=params, headers=headers)
    assert sheet.status_code == 200 and "<html" not in sheet.text
    assert sheet.text.count('class="rec-original-row"') == 4
    assert 'class="cl-song master" data-focus' in sheet.text
    assert 'https://notes.shimoku.org/song/011236?diff=3' in sheet.text
    assert "rec-fetch-inline" not in sheet.text
    recent = c.get(url, query_string=dict(params, play=1), headers=headers)
    assert "92.0000" in recent.text and "99.5000" not in recent.text
    assert recent.text.count('class="rec-original-row"') == 1
    assert c.get(url, query_string=dict(params, play=-1)).status_code == 404
    assert c.get(url, query_string=dict(params, title="Other")).status_code == 200
    assert c.get(url, query_string=dict(params, title="Missing")).status_code == 404
    update_user_field(uid, "sega_id", "local-test")
    update_user_field(uid, "sega_pwd", "test-only")
    data = dict(profile_id=aid, csrf_token=csrf(c.get(url, query_string=params)))
    assert c.post(url, query_string=params).status_code == 400
    assert c.post(url, query_string=dict(params, play=1), data=data).status_code == 403

    async def latest(user, title, kind, region):
        assert title == song["title"] and kind == "dx"
        return [
            dict(current, score="100.0000%", play_count="5", last_play_time="2026-12-24"),
            dict(current, difficulty="expert", score="98.0000%", combo_icon="fcplus", sync_icon="fsdplus"),
            dict(current, difficulty="basic", score="N/A"),
            dict(current, type="std", score="101.0000%"),
        ]

    monkeypatch.setattr(score_sheet, "fetch_song", latest)
    result = c.post(url, query_string=params, headers=headers, data=data)
    assert result.status_code == 200 and "100.0000" in result.text and "5 PC" in result.text
    assert "98.0000" in result.text and "101.0000" not in result.text
    assert "combo_rcd/fcp.png" in result.text and "sync_rcd/fdxp.png" in result.text
    assert set(
        store.rows("SELECT name,type,difficulty,score FROM best_records WHERE user_id=%s", (uid,))
    ) == {
        (song["title"], "dx", "master", "100.0000%"),
        (song["title"], "std", "master", "99.5000%"),
        (song["title"], "dx", "expert", "98.0000%"),
        ("Other", "dx", "master", "99.5000%"),
    }
    assert store.one("SELECT COUNT(*) FROM recent_records WHERE user_id=%s", (uid,))[0] == 2


def test_friend_record_sheet_only_shows_authorized_best_50(app, monkeypatch):
    from modules.platform import service
    from modules.platform.web import friendship

    c = app.test_client()
    aid, _, _ = register(c)
    friend, _, _ = register(app.test_client())
    params = dict(title="Shared", type="dx", diff="master", friend=friend)

    def records(p, kind):
        assert p.id == friend and kind == "b50"
        return [dict(name="Shared", type="dx", difficulty="master", score="97.2000%")]

    monkeypatch.setattr(service, "records", records)
    url = "/player/score"
    assert c.get(url, query_string=params).status_code == 404
    friendship(aid, friend, "request")
    assert c.get(url, query_string=params).status_code == 404
    friendship(friend, aid, "accept")
    view = c.get(url, query_string=params)
    assert "97.2000" in view.text and "rec-fetch-inline" not in view.text
    assert c.get(url, query_string=dict(params, play=0)).status_code == 404
    assert c.get(url, query_string=dict(params, title="Not shared")).status_code == 404
    friendship(aid, friend, "remove")
    assert c.get(url, query_string=params).status_code == 404


def test_board_and_export_use_identical_results(app, monkeypatch):
    from modules.platform import record_views, service

    c = app.test_client()
    register(c)
    rows = [
        dict(
            name=f"Music {i}",
            new_song=i >= 40,
            version="V1",
            type="dx",
            difficulty="master" if i % 2 else "expert",
            score="100.4567%",
            dx_score="1025/1100",
            dx_star=3,
            ra=345 - i,
            internalLevelValue=13.8,
            combo_icon="ap" if i % 2 else "fc",
            sync_icon="fdxp" if i % 2 else "fs",
        )
        for i in range(60)
    ]
    rows.append(dict(rows[0], name="Other", type="utage", difficulty="utage"))
    rows.append(dict(rows[0], name="Lost", version="UNKNOWN", ra=0))
    monkeypatch.setattr(service, "records", lambda p, kind: rows)
    exports = []
    monkeypatch.setattr(service, "picture", lambda p, selection: exports.append(selection) or "exported")

    for key, counts in {
        "b50": [35, 15],
        "b35": [35],
        "b15": [15],
        "b40": [25, 15],
        "apb50": [20, 10],
        "fdxb50": [20, 10],
        "allb50": [35, 15],
        "allb35": [35],
        "recent": [50],
        "unknown": [1],
        "utage": [1],
        "idlb50": [35, 15],
        "best": [50],
        "sun50": [50],
    }.items():
        params = dict(kind=key)
        page = c.get("/player/records", query_string=params)
        assert page.status_code == 200 and page.text.count('class="rec-card"') == 50, key
        assert 'id="view-picker"' not in page.text
        assert 'data-quick-view="b50"' not in page.text
        assert c.get("/player/b50.png", query_string=params).text == "exported"
        result = exports[-1]
        assert result["mode"] == record_views.MODES[key][0]
        assert [len(g["rows"]) for g in result["groups"]] == counts
        if key in ("best", "recent"):
            assert all(r["name"] in page.text for r in result["items"])
        assert result["rating"] == sum(r["ra"] for r in result["items"])
    assert rows[0]["score"] == "100.4567%" and "position" not in rows[0]
    for rank_first, expected in (("1", 17), ("0", 20)):
        params = dict(
            kind="best35",
            diff="master",
            type="dx",
            low="13+",
            high="14",
            ach="99",
            ra="230",
            rank_first=rank_first,
        )
        assert c.get("/player/b50.png", query_string=params).text == "exported"
        assert len(exports[-1]["items"]) == expected
    assert c.get("/player/b50.png?kind=bad").status_code == 400
    assert c.get("/player/b50.png?kind=recent&q=Music+27").status_code == 200
    assert exports[-1]["items"][0]["play_index"] == 27


def test_catalog_stats_use_matching_chart_without_changing_cached_levels(monkeypatch, tmp_path):
    import json

    from modules import config_loader
    from modules.catalog import noteshub
    from modules.record_manager import get_single_ra
    from modules.score_calculator import get_note_score

    counts = {"total": 651, "tap": 376, "hold": 80, "slide": 80, "touch": 84, "break": 31}
    chart = dict(difficulty="MASTER", chartType="DX", level="13", constant=13.2, designer="けんけん法師")
    song = dict(id="012064", title="Light year (feat.Sea otter club)", artist="N", levels=[chart])
    sheet = dict(difficulty="master", noteCounts=counts, regions=dict(jp=True, intl=False, usa=False))
    legacy = dict(id="abcd", title=song["title"], artist="N", type="dx", sheets=[sheet])
    monkeypatch.setattr(config_loader, "read_dxdata", lambda region: ([legacy], []))
    monkeypatch.setenv("JIETNG_NOTESHUB_DATA", str(tmp_path))
    (tmp_path / "charts").mkdir()
    (tmp_path / "index.json").write_text(json.dumps(dict(songs=[song])))
    path = tmp_path / "charts" / "012064.json"
    for total in (651, 999):
        path.write_text(json.dumps(dict(song, charts=[dict(chart, maxNotes=total)])))
        items, details = noteshub.browse("jp", sid="nh-012064")
        row = details[0]["levels"][0]
        assert "ratings" not in items[0]["levels"][0]
        assert details[0]["regions"] == sheet["regions"]
        assert row["ratings"][0] == get_single_ra(13.2, 100.5)
        if total == 651:
            assert row["counts"] == [376, 80, 80, 84, 31]
            assert row["losses"]["normal"][0][2][0] == get_note_score(counts)["tap_great"]
        else:
            assert row["losses"] is None and row["counts"] == [None] * 5


def test_account_login_methods(app, monkeypatch):
    monkeypatch.setattr(channels, "refresh_menu", lambda *args: None)
    for provider in channels.PROVIDERS:
        monkeypatch.delenv(f"JIETNG_{provider.upper()}_KEY", raising=False)
    c = app.test_client()
    aid, handle, _ = register(c)
    path = "/player/settings"
    assert 'value="link"' not in c.get(path).text
    monkeypatch.setenv("JIETNG_LINE_KEY", "a" * 32)
    page = c.get(path)
    assert 'value="link"' in page.text and "LINE" in page.text
    data = dict(csrf_token=csrf(page), profile_id=aid, page="settings")
    code = channels.execute("line", "U" + secrets.token_hex(16), "link")["code"]
    fragment = {"X-JiETNG-Fragment": "page"}
    linked = c.post("/player/action", data=dict(data, op="link", code=code), headers=fragment)
    assert linked.status_code == 200 and 'value="link"' not in linked.text
    assert 'value="unlink"' in linked.text and "<span>LINE</span>" in linked.text
    denied = c.post(
        "/player/action", data=dict(data, op="unlink", target="line", current="wrong",confirm="yes"), headers=fragment
    )
    assert denied.status_code == 400 and denied.json["error"]
    old_key = store.one("SELECT recovery FROM player_logins WHERE account_id=%s", (aid,))
    change = dict(data, op="password", password="test-only-new-password")
    assert 'name="handle"' not in linked.text
    invalid = c.post("/player/action", data=dict(change, current="incorrect-test"))
    assert invalid.status_code == 400 and 'name="login-method" open' in invalid.text
    assert 'role="alert"' in invalid.text and 'value="unlink"' in invalid.text
    assert "incorrect-test" not in invalid.text and change["password"] not in invalid.text
    saved = c.post("/player/action", data=dict(change, current="long-enough-123"))
    assert saved.status_code == 303 and saved.location == path
    assert store.one("SELECT recovery FROM player_logins WHERE account_id=%s", (aid,)) == old_key
    assert store.login(handle+"@example.org", change["password"])[0] == aid
    assert c.get(path).status_code == 200
    other = app.test_client()
    with c.session_transaction() as current, other.session_transaction() as previous:
        previous.update(current)
        epoch = current["player_epoch"]
    with pytest.raises(store.Invalid):
        channels.unlink(aid, "line", change["password"], epoch=epoch - 1)
    result = c.post("/player/action", data=dict(data, op="unlink", target="line", current=change["password"],
                                              confirm="yes"), headers=fragment)
    assert result.status_code == 200 and 'value="unlink"' not in result.text
    assert c.get(path).status_code == 200
    assert not other.get("/player/session").json["signed_in"]
    with c.session_transaction() as current:
        assert current["player"] == aid and current["player_epoch"] == epoch + 1


def test_rating_targets_use_each_pool_cutoff_and_exclude_capped_scores():
    from modules.platform.web import recommend
    from modules.record_manager import get_single_ra

    def chart(name, new, level, score):
        return dict(name=name, type="dx", new_song=new, internalLevelValue=level,
                    score=f"{score:.4f}%", ra=get_single_ra(level, score))

    old = [chart(f"Old {i}", False, 14, 100.5) for i in range(35)]
    new = [chart(f"New {i}", True, 14.5, 100.5) for i in range(15)]
    outside = chart("Outside", False, 14.1, 100.45)
    assert outside["ra"] < old[-1]["ra"]
    rows = old + new + [outside, dict(outside, new_song=True, name="Too low for new"),
                        dict(outside, type="utage"), chart("Unknown", False, 0, 99.9)]
    targets = recommend(rows)
    assert [r["name"] for r in targets] == ["Outside"]
    assert targets[0]["gain"] == get_single_ra(14.1, 100.5) - old[-1]["ra"]
    partial = recommend(new[:14] + [chart("Partial", True, 12, 97)])
    assert partial[0]["goal"] == 98
    assert partial[0]["gain"] == get_single_ra(12, 98) - get_single_ra(12, 97)
    assert not recommend([chart("Low", False, 10, 96.9999)] + old + new)


def test_home_shows_targets_and_notes_instead_of_board(app, monkeypatch):
    monkeypatch.setenv("JIETNG_SITE_ENABLED", "1")
    from modules.platform import service
    from modules.user_db import update_user_field

    c = app.test_client()
    aid, _, _ = register(c)
    update_user_field(aid, "language", "ja")
    rows = []
    def best(p, kind):
        assert kind == "best"
        return rows

    monkeypatch.setattr(service, "records", best)
    empty = c.get("/").text
    assert "binding-empty" in empty and "notes-promo" in empty and "rating-targets" not in empty
    rows.extend(dict(name=f"Sample {i}", type="dx", difficulty="master", internalLevelValue=14,
                     new_song=False, score="100.4500%", ra=303) for i in range(5))
    for page in (c.get("/"), c.get("/player/overview", headers={"X-JiETNG-Fragment": "page"})):
        assert page.status_code == 200
        assert 'data-title="ホーム"' in page.text and "マイスコア" not in page.text
        assert "Rating アップ候補" in page.text and page.text.count("data-score-sheet") == 3
        assert "100.4500%" in page.text and "100.5%" in page.text
        assert 'href="https://notes.shimoku.org/"' in page.text
        assert "Best 50" not in page.text and "b50.png" not in page.text and "rec-grid" not in page.text


def test_public_reference_and_split_origins(app, monkeypatch):
    from languages.player import STRINGS
    from modules.platform import service

    c = app.test_client()
    web = "https://jietng.org"
    api = "https://endpoint.jietng.org"
    monkeypatch.setenv("JIETNG_PUBLIC_URL", web)
    monkeypatch.delenv("JIETNG_API_URL", raising=False)
    assert service.api_url() == web
    monkeypatch.setenv("JIETNG_SITE_ENABLED", "1")
    monkeypatch.setenv("JIETNG_API_URL", api + "/")
    guest = c.get("/")
    assert guest.status_code == 302 and guest.location == "/login"
    assert "X-Accel-Redirect" not in guest.headers and guest.cache_control.no_store
    login = c.get("/", follow_redirects=True)
    assert 'name="email"' in login.text and 'name="handle"' not in login.text and '/player/guide' in login.text
    assert 'class="guest-links"' in login.text and 'class="landing"' not in login.text
    assert c.get("/player/apps").location == "/login"
    page = c.get("/player/api")
    assert page.status_code == 200 and 'name="uri"' not in page.text
    assert 'data-parent=""' in page.text
    metadata = c.get("/.well-known/oauth-authorization-server").json
    assert metadata["issuer"] == api
    assert metadata["authorization_endpoint"] == web + "/oauth/authorize"
    assert metadata["token_endpoint"] == api + "/oauth/token"
    assert metadata["revocation_endpoint"] == api + "/oauth/revoke"
    spec = c.get("/static/openapi.json").json
    assert spec["servers"] == [{"url": api}]
    flow = spec["components"]["securitySchemes"]["JiETNG"]["flows"]["authorizationCode"]
    assert flow["authorizationUrl"] == metadata["authorization_endpoint"]
    assert flow["refreshUrl"] == flow["tokenUrl"] == metadata["token_endpoint"]
    for path, methods in spec["paths"].items():
        assert api + path in page.text
        for operation in methods.values():
            assert operation["summary"] in STRINGS or operation["summary"] == "Best 50"
    assert c.get("/api/v3/me").status_code == 401


def test_oauth_app_creation_panel(app, monkeypatch):
    c = app.test_client()
    aid, _, _ = register(c)
    assert "app-create" not in c.get("/player/developer").text
    denied = dict(csrf_token=csrf(c.get("/player/settings")), profile_id=aid, page="apps", op="app",
                  name="App", uri="https://example.org/callback")
    assert c.post("/player/action", data=denied).status_code == 400
    assert not store.one("SELECT 1 FROM oauth_apps WHERE owner=%s", (aid,))
    verify_developer(c, aid, monkeypatch)
    page = c.get("/player/developer")
    assert 'href="/player/api"' in page.text
    headers = {"X-JiETNG-Fragment": "page"}
    form = dict(op="app", page="developer", csrf_token=csrf(page), profile_id=aid, name="Sample <app>")
    bad = c.post("/player/action", data=dict(form, uri="https://example.org/?q=x"), headers=headers)
    assert bad.status_code == 400 and bad.json["error"]
    assert "redirect-hint" not in page.text and "本机调试可用 HTTP" not in page.text
    for host in ("localhost", "127.0.0.1", "[::1]", "example.org"):
        bad = c.post("/player/action", data=dict(form, uri=f"http://{host}:8080/callback"), headers=headers)
        assert bad.status_code == 400 and bad.json["error"]
    saved = c.post("/player/action", data=dict(form, uri="https://localhost:8080/callback"), headers=headers)
    assert saved.status_code == 200 and "open data-created" in saved.text
    assert "Sample &lt;app&gt;" in saved.text and "Client ID" in saved.text
    client = store.one("SELECT client_id FROM oauth_apps WHERE owner=%s", (aid,))[0]
    assert client in saved.text
    other = app.test_client()
    register(other)
    assert client not in other.get("/player/developer").text and client not in c.get("/player/api").text
    grants = c.get("/player/apps").text
    assert client not in grants and "app-create" not in grants and "developer-apps" not in grants
    removed = c.post("/player/action", data=dict(form, op="delete", target=client), headers=headers)
    assert removed.status_code == 200 and client not in removed.text


def test_password_email_code_is_bound_to_account_and_expires(app, monkeypatch):
    from modules.platform import review
    first, second = app.test_client(), app.test_client()
    aid, _, _ = register(first)
    other, _, _ = register(second)
    store.change("DELETE FROM account_emails WHERE account_id IN (%s,%s)",(aid, other))
    codes = []
    monkeypatch.setattr(review, "enabled", lambda: True)
    monkeypatch.setattr(review, "deliver", lambda address, code: codes.append(code))
    with app.app_context():
        review.send(aid, "one@example.org")
        with pytest.raises(store.Invalid):
            review.bind_email(other, 2, "one@example.org", codes[0])
        store.change("UPDATE account_mail_checks SET expires=0 WHERE account_id=%s", (aid,))
        with pytest.raises(store.Invalid):
            review.bind_email(aid, 2, "one@example.org", codes[0])
    assert not review.developer(aid) and not review.developer(other)


def test_game_favorites_and_course_badge(app, monkeypatch):
    from lxml import etree

    from modules import maimai_manager
    from modules.maimai import friends
    from modules.user_db import update_user_field

    c = app.test_client()
    aid, _, _ = register(c)
    path = "/player/friends?tab=favorites"
    assert "load-favorites" not in c.get(path).text
    user = store.profile(aid)
    course = "https://maimaidx.jp/maimai-mobile/img/course.png"
    for key, value in {"sega_id": "test", "sega_pwd": "test", "version": "jp", "aime": 2,
                       "personal_info": {"name": "Sample", "rating": 15500, "cource_rank_url": course}}.items():
        update_user_field(user.uid, key, value)
    for url in ("/player/security", "/player/overview"):
        page = c.get(url).text
        assert course in page and "has-course" in page

    async def fake_login(*args, **kw):
        assert kw == {"aime": 2, "ver": "jp"}
        return {"test": "session"}

    calls = []
    async def dom(session, url, ver):
        calls.append(url)
        base = '<a href="/friend/">Friends</a>'
        profile = ('<div class="other name_block">Favorite</div><div class="rating_block">15,640</div>'
                   '<img src="/img/Icon/a.png"><img src="/img/course_rank_1.png">'
                   '<div class="trophy_inner_block">Trophy</div>')
        if "searchUser" in url:
            return etree.HTML(base + profile)
        if "battleStart" in url:
            difficulty = friends.DIFFICULTIES[int(url.split("diff=")[1][0])]
            return etree.HTML(base + (
                f'<div class="music_{difficulty}_score_back"><div class="music_name_block">Friend Song</div>'
                f'<img class="music_kind_icon" src="/dx.png"><table><tr>'
                f'<td class="{difficulty}_score_label">98%</td><td class="{difficulty}_score_label">100.5123%</td>'
                '<td class="f_0 t_r"><img src="/music_icon_fs.png"><img src="/music_icon_ap.png"></td>'
                '</tr></table></div>'
            ))
        return etree.HTML(base + (
            f'<div class="see_through_block">{profile}<form action="/maimai-mobile/friend/favoriteOff/">'
            '<input name="idx" value="876543210987654"></form></div>'
            '<div class="see_through_block"><div class="name_block">Unstarred</div>'
            '<form action="/maimai-mobile/friend/favoriteOn/"><input name="idx" value="98"></form></div>'
        ))

    monkeypatch.setattr(maimai_manager, "login_to_maimai", fake_login)
    monkeypatch.setattr(friends, "fetch_dom", dom)
    page = c.get(path)
    assert "load-favorites" in page.text
    params = dict(csrf_token=csrf(page), profile_id=user.id, page="friends", op="favorites")
    result = c.post("/player/action?tab=favorites", data=params, headers={"X-JiETNG-Fragment": "page"})
    assert result.status_code == 200
    assert result.text.count('data-member="Favorite"') == 1 and "15640" in result.text
    assert 'class="rec-friend rec-friend-profile"' in result.text
    assert 'class="rec-profile-badge has-course"' in result.text
    assert 'data-fetched=' not in result.text
    assert c.get("/player/friends?tab=game").status_code == 200
    assert c.post("/player/action?tab=game", data=params, headers={"X-JiETNG-Fragment": "page"}).status_code == 200
    assert "Unstarred" not in result.text and "876543210987654" not in result.text
    assert len(calls) == 2
    href = etree.HTML(result.text).xpath('//a[@data-member="Favorite"]/@href')[0]
    assert href.startswith("/player/friends?tab=game&member=")
    assert "data-auto" in c.get(href).text
    route = href.replace("/player/friends", "/player/action")
    headers = {"X-JiETNG-Fragment": "page"}
    response = c.post(route, data=params, headers=headers)
    assert response.status_code == 200
    assert "Trophy" in response.text and "course_rank_1" in response.text
    assert "data-fetched=" in c.get(path).text and "data-fetched=" in c.get(href).text
    assert "data-auto" not in c.get(href).text
    assert "876543210987654" not in response.text
    links = etree.HTML(response.text).xpath('//a[@data-score-sheet]/@href')
    assert len(links) == 5 and len(calls) == 8
    assert "100" in response.text and "5123" in response.text
    assert "Friend Song" not in c.get(href + "&q=missing").text
    assert c.get(href + "&diff=master").text.count('data-score-sheet') == 1
    sheet = c.get(links[0])
    assert sheet.status_code == 200 and "Friend Song" in sheet.text
    assert 'data-profile="Favorite"' in sheet.text
    assert c.post(links[0], data=params).status_code == 403
    assert len(calls) == 8
    other = app.test_client()
    register(other)
    assert other.get(links[0]).status_code == 404
    assert "Friend Song" not in other.get(href).text
    assert "Friend Song" not in c.get("/player/records").text
    assert c.post(route + "fake", data=params, headers=headers).status_code == 400
    assert len(calls) == 8
    update_user_field(aid, "aime", 1)
    assert c.get(links[0]).status_code == 404
    assert c.get(href).location == "/player/friends?tab=game"
    assert "Favorite" not in c.get("/player/friends").text
    assert not store.one("SELECT 1 FROM player_friends WHERE requester=%s OR recipient=%s", (user.id,user.id))


def test_application_rejection_and_resubmission(app, monkeypatch):
    from modules.platform import review
    c = app.test_client()
    aid, _, _ = register(c)
    review.submit(aid, "read scores")
    first = review.application(aid)[2]
    assert 'read scores' in c.get("/player/developer").text
    review.decide_developer(aid,first,"rejected")
    review.submit(aid,"new purpose")
    with pytest.raises(store.Invalid):
        review.decide_developer(aid,first,"approved")
    assert not review.developer(aid)
    assert 'new purpose' in c.get("/player/developer").text


def test_player_guide_and_installer_share_navigation(app, monkeypatch):
    monkeypatch.setenv("JIETNG_SITE_ENABLED", "1")
    c = app.test_client()
    for code in ("zh", "zh-tw", "en", "ja", "ko"):
        doc = c.get(f"/{code}/guide/getting-started", follow_redirects=True)
        assert doc.status_code == 200 and 'class="guest-links"' in doc.text
        assert 'id="desk-menu"' in doc.text and 'href="/player/bookmarklet"' in doc.text
        assert 'href="/player/commands"' in doc.text and "public-nav" not in doc.text
        reference = c.get(f"/{code}/guide/commands", follow_redirects=True)
        assert "unknown" not in reference.text.lower() and "fr 12345654321" in reference.text
        assert reference.status_code == 200 and 'class="guest-links"' in reference.text
        assert all(word in reference.text for word in ("prog 14 sss -uc", "plate 真極 -up", "rcds 13.6", "-tm", "fdx50", "data-copy"))
        assert 'id="jietng-copy-bookmarklet"' in c.get(f"/{code}/bookmarklet", follow_redirects=True).text
    register(c)
    for url in ("/guide/getting-started", "/player/guide", "/bookmarklet", "/player/bookmarklet", "/player/commands"):
        doc = c.get(url, follow_redirects=True)
        assert 'class="links"' in doc.text and 'href="/player/friends"' in doc.text
        assert 'class="guest-links"' not in doc.text


def test_browser_error_pages_preserve_protocols(app):
    from flask import abort

    @app.get("/failure/<int:code>")
    def failure(code):
        abort(code)

    c = app.test_client()
    headers = {"Accept": "text/html", "Accept-Language": "ja"}
    for status in (400, 401, 403, 404, 405, 408, 410, 413, 429, 500, 502, 503, 504):
        r = c.get(f"/failure/{status}", headers=headers)
        assert r.status_code == status and f'data-status="{status}"' in r.text
        assert '<html lang="ja">' in r.text
        assert r.headers["Cache-Control"] == "no-store"
    assert c.get("/oauth/authorize", headers=headers).mimetype == "text/html"
    assert c.get("/oauth/authorize").is_json
    assert c.get("/api/v3/me", headers=headers).is_json
    assert c.get("/failure/413", headers={"Accept": "application/json"}).is_json
    assert "GET" in c.put("/failure/404", headers=headers).headers["Allow"]
    r = c.post("/login", headers=headers)
    assert r.status_code == 400 and "error-page" in r.text and "CSRF" not in r.text

def test_developer_is_a_separate_sidebar_destination(app, monkeypatch):
    from lxml import etree

    monkeypatch.setenv("JIETNG_SITE_ENABLED", "1")
    c = app.test_client()
    aid, _, _ = register(c)

    def sidebar(path, selected, parent):
        doc = etree.HTML(c.get(path).text)
        menu = doc.xpath('//*[@id="desk-menu"]')[0]
        assert menu.xpath('.//nav[@class="desk-extra"]/a/@data-section') == ["ocr", "commands", "developer", "api"]
        assert "/player/apps" not in menu.xpath('.//a/@href')
        assert menu.xpath('.//a[@aria-current="page"]/@href') == [selected]
        assert doc.xpath('//a[@class="go-back" and not(@hidden)]/@href') == parent
        return doc

    account = sidebar("/player/security", "/player/security", [])
    assert account.xpath('//a[@href="/player/apps"]') == account.xpath('//main//nav/a[@href="/player/apps"]')
    assert len(account.xpath('//main//nav/a[@href="/player/apps"]')) == 1
    assert len(account.xpath('//*[@id="desk-menu"]//a[contains(@href,"/player/guide")]')) == 1
    assert not account.xpath('//main//a[contains(@href,"/player/guide")]')
    sidebar("/player/apps", "/player/security", ["/player/security"])
    sidebar("/player/api", "/player/api", [])
    sidebar("/player/guide", "/player/guide", [])
    for child in ("bookmarklet", "privacy"):
        sidebar(f"/player/{child}", "/player/guide", ["/player/guide"])
    sidebar("/player/developer", "/player/developer", [])
    verify_developer(c, aid, monkeypatch)
    developer = sidebar("/player/developer", "/player/developer", [])
    assert developer.xpath('//details[contains(@class,"app-create")]')


def test_console_policy_and_private_inbox(app, monkeypatch):
    from modules.commands.registry import CORE_COMMANDS
    from modules.platform import control
    from modules.platform.commands import api
    monkeypatch.setenv("JIETNG_DASHBOARD","1")
    monkeypatch.setenv("JIETNG_QQ_KEY","q"*32)
    app.register_blueprint(api) if "commands" not in app.blueprints else None
    app.extensions["csrf"].exempt(api)
    c=app.test_client()
    assert c.get("/admin/core/reviews").status_code==401
    assert c.get("/admin/core/chats").status_code==401
    with c.session_transaction() as s:
        s["admin_authenticated"]=True
    token=csrf(c.get("/login"))
    headers={"X-CSRFToken":token}
    overview = c.get("/admin/core/overview").json
    assert [x["id"] for x in overview["platforms"]] == list(channels.connected_providers())
    assert len(overview["series"]) == 7
    assert sum(x["incoming"] + x["replies"] for x in overview["series"]) == sum(
        x["messages"] for x in overview["platforms"]
    )
    assert {c.name for c in CORE_COMMANDS}-control.COMMANDS.keys()=={"b_records"}
    current=c.get("/admin/core/rules/qq").json
    url="/admin/core/rules/qq"
    update=dict(revision=current["revision"],rules={
        "status":dict(enabled=False),
        "best50":dict(prefix="!",aliases=["成绩"],mention=True,help={"zh":"查分帮助"}),
        "help":dict(help={"zh":"欢迎使用"}),
        "song_info":dict(aliases=["查询 {arg}"])})
    assert c.post(url,json=update).status_code==400
    assert c.post(url,json=update,headers=headers).status_code==200
    assert c.post(url,json=update,headers=headers).status_code==400
    try:
        rules=control.config("qq")[1]
        assert not control.match(rules,dict(text="!成绩",scope="group"),"zh").allowed
        assert control.match(rules,dict(text="!成绩",scope="group",mentioned=True),"zh").text=="b50"
        assert control.match(rules,dict(text="查询 song",scope="user"),"zh").text=="info song"
        assert not control.match(rules,dict(text="/b50",scope="user"),"zh").allowed
        assert control.match(rules,dict(text="!b50-help",scope="user"),"zh").reply=="查分帮助"
        assert control.match({},dict(text="status",scope="user"),"zh").allowed
        data=dict(scope="group",conversation=secrets.token_hex(12),subject=secrets.token_hex(8),
                  text="status",message_id="1",display=dict(sender="Alice",title="测试群聊",picture="https://a.qlogo.cn/g"))
        auth={"Authorization":"Bearer "+"q"*32}
        res=c.post("/internal/v3/channels/qq/commands",headers=auth,json=data)
        assert res.json["suppressed"]
        assert c.post("/internal/v3/channels/qq/commands",headers=auth,json=dict(data,message_id="2",text="help")).json["messages"][0]["text"]=="欢迎使用"
        control.record("qq",dict(data,text="password=do-not-log",message_id="3"))
        key=control.chat_key("qq","group",data["conversation"])
        assert any(row["key"]==key for row in c.get("/admin/core/chats?provider=qq").json["chats"])
        route="/admin/core/chats/"+key
        chat=c.get(route)
        assert "do-not-log" not in chat.text and len(chat.json["messages"])==4
        assert c.post("/internal/v3/channels/qq/event",headers=auth,json=dict(data,unsend="1")).status_code==204
        assert len(c.get(route).json["messages"])==3
        store.change("UPDATE channel_messages SET created=1 WHERE chat=%s",(key,))
        assert not c.get(route).json["messages"]
        store.cleanup()
        assert not store.one("SELECT 1 FROM channel_messages WHERE chat=%s",(key,))
    finally:
        control.save("qq",control.config("qq")[0],current["rules"])


def test_password_mail_and_admin_decision(app,monkeypatch):
    from modules.platform import review
    c=app.test_client()
    aid,handle,_=register(c)
    out=[]
    monkeypatch.setattr(review,"enabled",lambda:True)
    monkeypatch.setattr(review,"deliver",lambda addr,code:out.append((addr,code)))
    store.change("DELETE FROM account_emails WHERE account_id=%s",(aid,))
    store.change("UPDATE player_logins SET handle=NULL,password_hash=NULL WHERE account_id=%s",(aid,))
    path="/player/settings"
    form=dict(csrf_token=csrf(c.get(path)),page="settings",profile_id=aid)
    data=dict(form,op="password",password="new-one-long-enough")
    fragment={"X-JiETNG-Fragment":"page"}
    store.change("UPDATE player_logins SET recovery=NULL WHERE account_id=%s",(aid,))
    assert c.post("/player/action",data=data).status_code==400
    email=handle+"@example.org"
    sent=c.post("/player/action",data=dict(form,op="account-mail",email=email),headers=fragment)
    assert sent.status_code==200 and 'name="otp"' in sent.text and 'name="password"' not in sent.text
    verify=dict(form,op="confirm-mail",email=email,otp=out[0][1])
    assert c.post("/player/action",data=dict(verify,otp="abcd")).status_code==400
    assert not review.bound_email(aid)
    assert c.post("/player/action",data=verify,headers=fragment).status_code==200
    assert review.bound_email(aid)==(out[0][0],) and not review.developer(aid)
    assert not review.pending(aid)
    assert store.one("SELECT password_hash,recovery FROM player_logins WHERE account_id=%s",(aid,))==(None,None)
    assert c.post("/player/action",data=verify,headers=fragment).status_code==400
    saved=c.post("/player/action",data=data,headers=fragment)
    assert saved.status_code==200 and "恢复密钥" not in saved.text and 'data-page="settings"' in saved.text
    assert store.login(email,data["password"])[0]==aid
    assert store.one("SELECT handle,recovery FROM player_logins WHERE account_id=%s",(aid,))==(None,None)
    review.submit(aid,"client app")
    admin=app.test_client()
    url="/admin/core/reviews"
    with admin.session_transaction() as sess:
        sess["admin_authenticated"]=True
    req=next(r for r in admin.get(url).json["items"] if r["account"]==aid)
    decision=dict(kind="developer",decision="approved",revision=req["revision"],account=aid)
    assert admin.post(url,json=decision).status_code==400
    headers={"X-CSRFToken":csrf(admin.get("/login"))}
    assert admin.post(url,json=decision,headers=headers).status_code==200
    assert admin.post(url,json=decision,headers=headers).status_code==400
    assert review.developer(aid)
    assert "app-create" in c.get("/player/developer").text


def test_oauth_catalogue_and_modes(app,monkeypatch):
    from io import BytesIO
    from uuid import uuid4

    from modules import notice_manager
    from modules.commands.command_config import rank_command_words
    from modules.platform import player_api, review
    c=app.test_client()
    aid,_,_=register(c)
    verify_developer(c,aid,monkeypatch)
    client=oauth.app_registration(aid,"tester","https://example.org/auth")
    def grant(scopes):
        token=secrets.token_urlsafe(32)
        store.change("""INSERT INTO oauth_sessions VALUES(%s,%s,%s,%s,%s,%s,UNIX_TIMESTAMP()+100,UNIX_TIMESTAMP()+200)""",
                     (str(uuid4()),client,aid,scopes,store.digest(token),store.digest("r"+token)))
        return {"Authorization":"Bearer "+token}
    headers=grant("catalog profile records recognition friends")
    spec=c.get("/static/openapi.json").json
    assert len(spec["paths"])==len(oauth.RESOURCES)
    for resource,(method,scopes) in oauth.RESOURCES.items():
        path="/api/v3/"+resource
        entry=spec["paths"][path.replace("<song_id>","{song_id}")][method.lower()]
        assert entry["security"]==[dict(JiETNG=scopes.split())]
        res=c.open(path.replace("<song_id>","25f881"),method=method)
        assert res.status_code==401 and res.json["error"]=="invalid_token"
    def get(path):
        return c.get("/api/v3/"+path,headers=headers)
    assert get("me/b50").status_code==404
    assert get("me/records?kind=bad").status_code==400
    for alias in rank_command_words():
        assert get("me/records?kind="+alias).status_code==200
    assert get("me/records?kind=b35&options=-ra").status_code==400
    assert get("me/progress?level=14&rank=sss&filter=unplayed").json["stats"]["total"]>0
    assert get("me/progress?level=14&rank=sss").json["entries"][0]["song_id"]
    assert get("me/progress?level=14&plate=x").status_code==400
    assert get("me/progress?level=popani").status_code==200
    assert get("me/export?format=xml").mimetype=="application/xml"
    assert get("me/friends").status_code==400
    assert c.get("/api/v3/me/friends",headers=grant("records")).status_code==403
    assert c.get("/api/v3/me/progress?level=14&format=png",headers=grant("records")).status_code==403
    assert get("songs?random=1&level=14&bpm=1-999").json["total"]==1
    assert get("songs?artist=x&designer=y").status_code==200
    assert get("calculate?notes=100+20+10+1+4").json["items"]
    assert get("calculate?constant=14.5").json["items"]
    assert get("calculate?song_id=25f881").status_code==200
    if os.getenv("JIETNG_NOTESHUB_DATA"):
        for query in ("000008", "nh-000008", "25f881"):
            result = get("songs?q=" + query).json
            assert result["total"] == 1 and result["songs"][0]["id"] == "000008"
            info = get("songs/" + query + "/charts").json
            assert info["song"]["id"] == info["noteshub"][0]["id"] == "000008"
        assert get("songs/2b33b1/charts").status_code == 400
        for side in ("111355_L", "111355_R"):
            info = get("songs/" + side + "/charts").json
            assert [part["id"] for part in info["noteshub"]] == [side]
        assert get("calculate?song_id=000008").status_code == 200
    assert get("ranking").status_code==200
    assert c.post("/api/v3/recognition?mode=ai%20",headers=headers).status_code==400
    assert c.post("/api/v3/recognition",headers=headers,data={"image":(BytesIO(b"bad"),"x.png")}).status_code==400
    monkeypatch.setattr(notice_manager,"get_all_notices",lambda:[dict(id="notice1",content="sample",voting_enabled=True,secret="no")])
    assert "secret" not in get("notices").text
    auth=grant("notices.vote")
    url="/api/v3/notices/vote"
    data=dict(notice_id="notice1",vote="support")
    assert c.post(url,headers=auth,json=data).status_code==403
    from werkzeug.datastructures import MultiDict
    review.apply(aid,MultiDict(dict(client=client,capability="notices.vote",purpose="test vote")))
    review.decide(client,"notices.vote","approved")
    assert c.post(url,headers=auth,json=dict(data,notice_id="draft")).status_code==400
    assert c.post(url,headers=auth,json=data).status_code==200
    assert set(player_api.RANKS)==set(rank_command_words())


def test_discord_and_console_host(app, monkeypatch):
    from deploy.migrate_discord import migrate
    from modules.platform import control
    monkeypatch.setenv("JIETNG_DISCORD_KEY","d"*32)
    monkeypatch.setenv("JIETNG_DASHBOARD","1")
    monkeypatch.setenv("JIETNG_DASHBOARD_HOST","dashboard.jietng.org")
    client=app.test_client()
    assert client.get("/admin/core/chats").status_code==404
    assert client.get("/admin/core/chats",base_url="https://dashboard.jietng.org").status_code==401
    subject=str(secrets.randbelow(10**16)+10**17)
    headers={"Authorization":"Bearer "+"d"*32}
    path="/internal/v3/channels/discord"
    payload=dict(subject=subject,text="bind",scope="group",conversation="c",private=False,mentioned=True)
    result=client.post(path,json=payload,headers=headers)
    assert result.status_code==200 and result.json["discord_bind"]["url"].endswith("/account/discord?to=bind")
    message_id = secrets.token_hex(12)
    result=client.post(path,json=dict(payload,scope="user",private=True,message_id=message_id),headers=headers)
    assert result.json["url"].endswith("/account/discord?to=bind")
    assert store.one("SELECT body FROM channel_messages WHERE external_hash=%s",(store.digest("discord:"+message_id),))[0]=="[账号操作]"
    assert control.match({"best50":control.DEFAULT|dict(prefix="/")},dict(text="/b50",private=True),"zh").allowed
    assert not control.match({"best50":control.DEFAULT|dict(prefix="/")},dict(text="b50",private=True),"zh").allowed
    assert not migrate([(subject,"discord_"+subject,"link"),(subject,"other","bind")])["migrated"]


def test_settings_use_browser_session_and_check_owner_and_csrf(app, monkeypatch, tmp_path):
    from unittest.mock import Mock

    from modules import import_token_manager as tokens
    from modules.api import settings
    from modules.user_db import update_user_fields

    monkeypatch.setattr(tokens, "INDEX_FILE", str(tmp_path / "tokens.json"))
    monkeypatch.setattr(settings, "current_client", Mock())
    c = app.test_client()
    path = "/account/settings"
    assert c.get(path).location == "/player/settings"
    assert c.get("/linebot/settings?token=retired").location == "/player/settings"
    uid, _, _ = register(c)
    assert update_user_fields(uid, dict(import_only=True, language="zh"))
    action = dict(csrf_token=csrf(c.get("/player/settings")), op="settings", page="settings", profile_id=uid)
    assert c.post("/player/action", data=action).location == path
    assert c.get(path + "?token=retired").location == "/player/settings"
    page = c.get(path)
    assert "token=" not in page.text and "no-store" in page.headers["Cache-Control"]
    form = dict(csrf_token=csrf(page), profile_id=uid, language="zh")
    assert c.post(path, data=dict(form, profile_id="other")).status_code == 401
    assert c.post(path, data=form, headers={"X-JiETNG-Fragment": "settings"}).json["saved"]
    refreshed = c.get("/player/session?form=settings").json
    headers = {"X-CSRFToken": refreshed["csrf"], "X-JiETNG-Profile": uid}
    endpoint = path + "/import_tokens"
    created = c.post(endpoint, json={}, headers=headers)
    assert created.status_code == 201
    data = {"token_id": created.json["token_id"]}
    for url in (endpoint, path + "/custom_bg"):
        assert c.delete(url, json=data).status_code == 400
        assert c.post(url + "?token=retired", json={}, headers=headers).status_code == 401
        wrong = {**headers, "X-JiETNG-Profile": "other"}
        assert c.delete(url, json=data, headers=wrong).status_code == 401
    assert c.delete(endpoint, json=data, headers=headers).json["revoked"]
    with c.session_transaction() as session:
        session.pop("player")
    assert c.post(endpoint, json={}, headers=headers).status_code == 401
    assert c.post(path, data=form).status_code == 401


def test_web_binding_uses_current_session_and_rejects_stale_tabs(app,monkeypatch):
    from unittest.mock import AsyncMock

    from modules.api import account
    from modules.user_db import update_user_field

    c=app.test_client()
    aid,_,_=register(c)
    fetch=AsyncMock(return_value=[dict(idx=0,ver="jp",name="sample")])
    monkeypatch.setattr(account,"fetch_all_aime_candidates",fetch)
    for rebind in (False,True):
        if rebind:
            update_user_field(aid,"sega_id","sample")
            update_user_field(aid,"sega_pwd","fixture")
        settings=c.get("/player/settings")
        redirect=c.post("/player/action", data=dict(csrf_token=csrf(settings),op="bind",profile_id=aid,page="settings"))
        url=redirect.location
        assert url.startswith("/account/bind?") and "token=" not in url
        page=c.get(url)
        assert 'id="desk-menu"' in page.text and ('更换绑定' in page.text)==rebind
        assert 'id="aime-modal-title"' in page.text and 'aime-modal-description' not in page.text
        assert "aimeModalDescription" not in page.text and "请选择要绑定的账号。" not in page.text
        data=dict(csrf_token=csrf(page),profile_id=aid,segaid="sample",password="fixture",aime_preview=1)
        headers={"X-JiETNG-Fragment":"bind"}
        assert c.post(url,data=data,headers=headers).json["success"]
        assert c.post(url,data=dict(data,profile_id="another"),headers=headers).status_code==401
        invalid=c.post(url+"&token=invalid",data=data,headers=headers)
        assert invalid.status_code==410 and invalid.json["error"]
    assert fetch.await_count==2
    with c.session_transaction() as session:
        session.pop("player")
    assert c.post(url,data=data,headers=headers).status_code==401
    assert fetch.await_count==2


def test_reusable_chat_binding_entry(app, monkeypatch):
    monkeypatch.setenv("JIETNG_WEB_LINE_LOGIN", "1")
    subject = "U"+secrets.token_hex(16)
    first = channels.execute("line", subject, "bind")
    assert first["url"].endswith("/player/bind") and "token" not in first["url"]
    assert "url" not in channels.execute("line",subject,"bind",private=False)
    client=app.test_client()
    assert client.get("/account/bind?token=invalid").location=="/player/bind"
    assert client.get("/player/bind").location=="/login"
    with client.session_transaction() as s:
        assert s["player_next"]=="/player/bind"
    register(client)
    for _ in range(2):
        target=client.get("/player/bind").location
        assert "mode=bind" in target and "token=" not in target
        assert client.get(target).status_code==200
    refresh=client.get("/player/session?form=bind")
    assert refresh.json["signed_in"] and refresh.json["csrf"]



def test_web_email_login_and_legacy_upgrade(app, monkeypatch):
    from unittest.mock import Mock

    from modules.platform import review

    c = app.test_client()
    form = dict(csrf_token=csrf(c.get("/register")), handle=secrets.token_hex(6), password="long-enough-123")
    assert c.post("/register", data=form).status_code == 400
    aid, handle, _ = register(c)
    email = handle + "@example.org"
    assert review.bound_email(aid) == (email,)
    assert store.login(email.upper(), form["password"])[0] == aid
    with pytest.raises(store.Invalid):
        store.login(handle, form["password"])
    c = app.test_client()
    path = "/register?legacy=1"
    form.update(csrf_token=csrf(c.get(path)), handle=handle)
    monkeypatch.setattr(review, "enabled", lambda: True)
    mail = Mock()
    monkeypatch.setattr(review, "deliver", mail)
    assert c.post(path, data=dict(form, op="send", email=email)).status_code == 400
    mail.assert_not_called()
    store.change("DELETE FROM account_emails WHERE account_id=%s", (aid,))
    form.update(email="legacy-"+email)
    assert c.post(path, data=dict(form, op="send")).status_code == 303
    form.update(otp=mail.call_args.args[1])
    assert c.post(path, data=dict(form, otp="invalid")).status_code == 400
    assert c.post(path, data=dict(form, password="wrong-password")).status_code == 400
    assert c.post("/register", data=form).status_code == 400
    assert not review.bound_email(aid)
    assert c.post(path, data=form).status_code == 303
    assert review.bound_email(aid) == (form["email"],)
    with c.session_transaction() as s:
        assert s["player"] == aid


def test_web_oauth_connect_uuid(app, monkeypatch):
    from unittest.mock import Mock

    from modules.platform import discord_login

    monkeypatch.setenv("JIETNG_DISCORD_CLIENT_ID", "1"*18)
    monkeypatch.setenv("JIETNG_WEB_LINE_LOGIN", "1")
    origin = "http://127.0.0.1:5276"
    subject = str(10**17 + secrets.randbelow(10**17))
    line = "U"+secrets.token_hex(16)
    aid, handle, _ = register(app.test_client())
    accounts.link_verified_identity(aid, "line", line)
    c = app.test_client()
    def start():
        result = c.get("/account/discord", base_url=origin)
        assert result.status_code == 303
        params = parse_qs(urlsplit(result.location).query)
        assert params["scope"] == ["identify"] and params["code_challenge_method"] == ["S256"]
        assert params["redirect_uri"] == [origin+"/account/discord/callback"]
        return params
    request_token = Mock(return_value=Mock(status_code=200,json=lambda: dict(access_token="mock-token")))
    resolve = Mock(return_value=Mock(status_code=200,json=lambda: dict(id=subject)))
    monkeypatch.setattr(discord_login.requests,"post",request_token)
    monkeypatch.setattr(discord_login.requests,"get",resolve)
    path = "/account/discord/callback"
    def complete(params, **changes):
        query = dict(code="fake", state=params["state"][0], iss="https://discord.com")
        query.update(changes)
        return c.get(path, base_url=origin, query_string=query)

    auth = start()
    assert complete(auth, state="wrong").status_code == 400
    assert complete(auth, error="access_denied").location == "/login"
    assert complete(auth).status_code == 400
    assert complete(start(), iss="https://example.org").status_code == 400
    request_token.assert_not_called()
    auth = start()
    assert complete(auth).location == "/login"
    verifier = request_token.call_args.kwargs["data"]["code_verifier"]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    assert auth["code_challenge"] == [challenge]
    assert not accounts.by_identity("discord",subject)
    page = c.get("/login", base_url=origin)
    assert "/linebot/liff?action=login" in page.text and "mock-token" not in page.text
    code = channels.login_ticket("line",line,accounts.by_identity("line",line))
    r = c.post("/account/line", base_url=origin, data=dict(csrf_token=csrf(page), code=code))
    assert r.location == "/account/connect"
    confirm = c.get(r.location,base_url=origin)
    assert handle in confirm.text
    form = dict(csrf_token=csrf(confirm), op="confirm",
                revision=re.search('name="revision" value="([^"]+)"', confirm.text)[1])
    assert c.post(r.location,base_url=origin,data=dict(form,revision="old")).status_code == 400
    assert not accounts.by_identity("discord",subject)
    assert c.post(r.location,base_url=origin,data=form).location == "/"
    assert accounts.by_identity("discord",subject).account_id == aid
    c = app.test_client()
    assert complete(start()).location == "/"
    with c.session_transaction(base_url=origin) as session:
        assert session["player"] == aid
        assert "mock-token" not in str(session)


def test_first_line_links_web_account_after_consent(app,monkeypatch):
    monkeypatch.setenv("JIETNG_WEB_LINE_LOGIN","1")
    subject = "U"+secrets.token_hex(16)
    aid, handle, _ = register(app.test_client())
    c = app.test_client()
    assert "url" not in channels.execute("line",subject,"login")
    code = channels.login_ticket("line",subject,None)
    event = dict(code=code,csrf_token=csrf(c.get("/login")))
    assert c.post("/account/line?to=bind",data=event).location == "/login"
    assert c.post("/account/line",data=event).status_code == 400
    assert not accounts.by_identity("line",subject)
    r = c.post("/login",data=dict(email=handle+"@example.org",password="long-enough-123",
                                  csrf_token=csrf(c.get("/login"))))
    assert r.location == "/account/connect"
    page=c.get(r.location)
    revision=re.search('name="revision" value="([^"]+)"',page.text)[1]
    assert c.post(r.location,data=dict(csrf_token=csrf(page),op="confirm", revision=revision)).location=="/player/bind"
    assert accounts.by_identity("line",subject).account_id == aid


def test_email_swap_only_on_success_and_never_unlinks(app, monkeypatch):
    from unittest.mock import Mock

    from modules.platform import review

    c = app.test_client()
    aid, handle, key = register(c)
    old = handle + "@example.org"
    new = "next-" + old
    pw = "long-enough-123"
    epoch = store.login(old, pw)[1]
    monkeypatch.setattr(review,"enabled",lambda:True)
    send = Mock()
    monkeypatch.setattr(review, "deliver", send)
    headers = {"X-JiETNG-Fragment":"page"}
    page = c.get("/player/settings")
    assert 'value="email"' not in page.text and 'id="login-email"' in page.text
    form = dict(csrf_token=csrf(page),page="settings",profile_id=aid)

    def submit(op, **values):
        return c.post("/player/action", data=dict(form, op=op, **values), headers=headers)

    assert submit("unlink",target="email",confirm="yes",current=pw).status_code == 400
    assert submit("account-mail",email=old).status_code == 400
    send.assert_not_called()
    assert submit("account-mail",email=new.upper()).status_code == 200
    otp = send.call_args.args[1]
    for email, code, password in [(new,"invalid",pw), (old,otp,pw), (new,otp,"wrong")]:
        assert submit("confirm-mail", email=email, otp=code,current=password).status_code == 400
        assert review.bound_email(aid)==(old,)
        assert store.login(old,pw) == (aid, epoch)
    result=submit("confirm-mail",email=new,otp=otp,current=pw)
    assert result.status_code == 200 and new in result.text
    assert store.login(new,pw)==(aid,epoch)
    assert not review.pending(aid)
    assert store.one("SELECT recovery FROM player_logins WHERE account_id=%s",(aid,))[0]==store.digest(key)
    with pytest.raises(store.Invalid):
        store.login(old,pw)
    assert submit("confirm-mail",email=new,otp=otp,current=pw).status_code==400
    assert review.bound_email(aid)==(new,)

def test_chat_image_access_retention_and_unsend(app, monkeypatch):
    from io import BytesIO

    from PIL import Image

    from modules.platform import chat_images, control

    monkeypatch.setattr(chat_images, "enqueue", chat_images.save)
    c = app.test_client()
    data = dict(scope="user", subject=secrets.token_hex(12), text="[image]")
    key = control.chat_key("line", "user", data["subject"])
    stream = BytesIO()
    Image.new("RGB", (90, 80)).save(stream, "PNG")
    chat_images.remember("internal-result", stream.getvalue())
    control.outgoing("line", data, "b_records", [dict(type="image", url="internal-result")])
    path = "/admin/core/chats/" + key
    with c.session_transaction() as sess:
        sess["admin_authenticated"] = True
    item = c.get(path).json["messages"][0]
    assert item["previews"] == [0]
    url = f"{path}/{item['id']}/0"
    assert app.test_client().get(url).status_code == 401
    assert c.get(url).mimetype == "image/jpeg"
    assert c.get(url.replace(key, "other")).status_code == 404
    assert "no-store" in c.get(url).headers["Cache-Control"]
    store.change("UPDATE channel_messages SET created=1 WHERE chat=%s", (key,))
    assert c.get(url).status_code == 404
    store.cleanup()
    assert not store.one("SELECT 1 FROM channel_previews WHERE message_id=%s", (item["id"],))


def test_uuid_background_migration(app, tmp_path, monkeypatch):
    from modules import user_manager
    from modules.user_db import get_user_field, update_user_field
    from scripts import migrate_backgrounds

    root = tmp_path / "assets"
    root.mkdir()
    monkeypatch.setattr(user_manager, "BG_DIR", str(root))
    monkeypatch.setattr(migrate_backgrounds, "BG_DIR", str(root))
    uid = "U" + secrets.token_hex(16)
    from uuid import uuid4

    account = accounts._register(accounts.Account(str(uuid4()), uid), {}, ("line", uid))
    key = account.user_id
    names = user_manager.custom_background_names(key)
    assert names == [f"jietnguser_{account.account_id}{tail}.webp" for tail in ("", "_2")]
    for i, name in enumerate(names):
        (root / name.replace(account.account_id, key)).write_bytes(bytes([i]))
    update_user_field(key, "bg_files", [names[1].replace(account.account_id, key), "public.png"])
    for _ in range(2):
        migrate_backgrounds.migrate(True, tmp_path / "rollback")
    assert get_user_field(key, "bg_files") == [names[1], "public.png"]
    assert sorted(p.name for p in root.iterdir()) == names


def test_dashboard_developer_without_application(app):
    c = app.test_client()
    aid, _, _ = register(c)
    store.change("INSERT INTO oauth_developers(account_id,email) VALUES(%s,'')", (aid,))
    with c.session_transaction() as sess:
        sess["admin_authenticated"] = True
    roster = c.get("/admin/core/reviews").json
    assert not any(r["account"] == aid for r in roster["items"])
    assert any(d["account"] == aid and d["apps"] == 0 for d in roster["developers"])


def test_dashboard_discord_room_refresh(app, monkeypatch):
    from modules.platform import control
    from modules.platform.commands import api

    monkeypatch.setenv("JIETNG_DASHBOARD", "1")
    monkeypatch.setenv("JIETNG_DISCORD_KEY", "d" * 32)
    if "commands" not in app.blueprints:
        app.register_blueprint(api)
    app.extensions["csrf"].exempt(api)
    c = app.test_client()
    channel = str(secrets.randbits(60))
    control.record("discord", dict(scope="group", subject="123", conversation=channel, text="hello"))
    picture = "https://cdn.discordapp.com/icons/123/test.png"
    rooms = [dict(channel=channel, title="Studio · #demo", picture=picture)]
    path = "/internal/v3/channels/discord/rooms"
    assert c.post(path, json={"rooms": rooms}).status_code == 401
    response = c.post(path, headers={"Authorization": "Bearer " + "d" * 32}, json={"rooms": rooms})
    assert response.status_code == 204
    key = control.chat_key("discord", "group", channel)
    assert store.one("SELECT title,picture FROM channel_messages WHERE chat=%s", (key,)) == (
        "Studio · #demo", picture
    )

@pytest.mark.parametrize("command", ["ab50", "friends", "update"])
@pytest.mark.parametrize("linked", [False, True])
def test_unbound_user_gets_bind_action(app, monkeypatch, command, linked):
    import queue

    from modules.platform.commands import api
    from modules.runtime import workers

    lanes = (workers.image_tasks, workers.web_tasks, workers.image_queries)
    for lane in lanes:
        monkeypatch.setattr(lane, "queue", queue.Queue())
    monkeypatch.setattr(workers, "task_tracking", dict(queued=[], running=[], completed=[]))
    monkeypatch.setattr(workers, "STATS", dict.fromkeys(workers.STATS, 0))

    if "commands" not in app.blueprints:
        app.register_blueprint(api)
    app.extensions["csrf"].exempt(api)
    client = app.test_client()
    key = secrets.token_urlsafe(32)
    monkeypatch.setenv("JIETNG_QQ_KEY", key)
    auth = {"Authorization": "Bearer " + key}
    subject = secrets.token_hex(16)
    if linked:
        aid, _, _ = register(client)
        accounts.link_verified_identity(aid, "qq", subject)
    response = client.post("/internal/v3/channels/qq/commands", headers=auth,
                           json=dict(subject=subject, text=command, scope="user"))
    if response.status_code == 202:
        lane = next(lane for lane in lanes if not lane.queue.empty())
        lane.run_item(lane.queue.get_nowait())
        lane.queue.task_done()
        response = client.post("/internal/v3/channels/qq/result", headers=auth,
                               json=dict(subject=subject, job=response.json["job"]))
    assert response.status_code == 200
    assert response.json["messages"][0].get("prompt") == "bind", response.json


def test_qq_private_links_and_shares_account(app, monkeypatch):
    from modules.platform import control
    c = app.test_client()
    aid, _, _ = register(c)
    sub = secrets.token_hex(16)
    monkeypatch.setenv("JIETNG_QQ_KEY", secrets.token_urlsafe(32))
    assert channels.execute("qq", sub, "link", False)["restricted"]
    for private in (True, False):
        public = channels.execute("qq", sub, "login", private)
        assert public["command"] == "help" and "url" not in public and sub not in public["text"]
    link = channels.execute("qq", sub, "link")
    assert "code" not in link and sub not in link["text"]
    url = urlsplit(link["url"])
    assert url.path == "/account/qq/link" and len(url.fragment) == 43
    assert url.fragment not in control.redact(link["text"])
    with pytest.raises(store.Invalid):
        channels.enter(url.fragment)
    with pytest.raises(store.Invalid):
        channels.link(aid, url.fragment)
    page = c.get(url.path)
    assert "data-qq-link" in page.text and url.fragment not in page.text
    params = dict(csrf_token=csrf(page), code=url.fragment, subject="ignored", provider="line")
    assert c.post(url.path, data=dict(params, code=sub)).status_code == 400
    assert c.post(url.path, data=params).location == "/account/connect"
    assert c.post(url.path, data=params).location == "/account/connect"
    assert accounts.by_identity("qq", sub) is None
    confirm = c.get("/account/connect")
    assert sub[-4:] in confirm.text and sub not in confirm.text
    revision = re.search('name="revision" value="([^"]+)"', confirm.text)[1]
    data = dict(csrf_token=csrf(confirm), op="confirm", revision=revision)
    assert c.post("/account/connect", data=dict(data, revision="old")).status_code == 400
    assert c.post("/account/connect", data=data).location == "/player/settings"
    assert accounts.by_identity("qq", sub).account_id == aid
    assert not store.one("SELECT 1 FROM player_tickets WHERE fingerprint=%s", (store.digest(url.fragment),))
    assert c.post(url.path, data=params).status_code == 400
    for command in ("link", "bind", "rebind", "unbind", "settings"):
        expected = "/player/bind" if command in ("link", "bind") else "/player/settings"
        assert channels.execute("qq", sub, command)["url"].endswith(expected)
    settings = c.get("/player/settings").text
    assert "解除 QQ 机器人关联" in settings and 'href="/account/qq"' not in settings
    assert "QQ Bot" in settings.split(">客户端</h2>")[1]
    assert "聊天客户端" not in settings and ">登录方式</h2>" not in settings
    for cmd in ("rebind", "export json"):
        decision = control.match({}, dict(scope="group", text=cmd), "zh", provider="qq")
        assert "私聊" in decision.reply


def test_api_score_parameters_in_all_locales(app):
    from languages.player import STRINGS
    from modules.commands.command_config import rank_command_words
    from scripts.openapi_v3 import contract

    c = app.test_client()
    spec = c.get("/static/openapi.json").json
    generated = contract()
    assert spec["paths"] == generated["paths"]
    guide = spec["x-score-options"]
    assert len(guide["flags"]) == 11
    assert all(k in STRINGS for k in guide["usage"])
    assert all(item["label"] in STRINGS for item in guide["flags"] + spec["x-score-kinds"])
    for resource in ("records", "friends", "image"):
        operation = spec["paths"]["/api/v3/me/" + resource]["get"]
        params = {p["name"]: p for p in operation["parameters"]}
        assert operation["description"] in STRINGS
        kinds = set(rank_command_words())
        if resource != "image":
            kinds.update(("best", "recent"))
        assert set(params["kind"]["schema"]["enum"]) == kinds
        assert params["options"]["schema"] == {"type": "string", "maxLength": 256}
        assert params["options"]["example"] == "-diff master -lv 13+ -page 2"
        assert "-dxstar" in params["options"]["description"]
    for lang in ["zh-CN", "zh-TW", "en", "ja", "ko"]:
        response = c.get("/player/api", headers={"Accept-Language": lang})
        assert response.status_code == 200
        assert response.text.count("kind=b50&amp;options=-diff%20master%20-lv%2013%2B%20-page%202") == 3
        assert "b50 · best50" not in response.text
        assert response.text.count('<code>best50</code>') == 3


def test_qq_link_requires_web_auth_and_confirmation(app, monkeypatch):
    monkeypatch.setenv("JIETNG_QQ_KEY", secrets.token_urlsafe(32))
    c = app.test_client()
    aid, handle, _ = register(c)
    sub = secrets.token_hex(16)
    c = app.test_client()
    assert 'href="/account/qq"' not in c.get("/login").text
    assert c.get("/account/qq/callback?code=ignored").status_code == 404

    links = {}
    def open_link(client, subject):
        if subject not in links:
            links[subject] = urlsplit(channels.execute("qq", subject, "link")["url"])
        url = links[subject]
        page = client.get(url.path)
        assert client.post(url.path, data={"code":url.fragment}).status_code == 400
        return client.post(url.path, data=dict(csrf_token=csrf(page), code=url.fragment))

    assert open_link(c, sub).location == "/login"
    with c.session_transaction() as session:
        assert "player" not in session and session["connect"]["provider"] == "qq"
    login = c.get("/login")
    assert "QQ 机器人" in login.text
    assert c.post("/login", data=dict(csrf_token=csrf(login), email=handle+"@example.org",
                                      password="long-enough-123")).location == "/account/connect"
    assert not accounts.by_identity("qq", sub)
    confirm = c.get("/account/connect")
    assert c.post("/account/connect", data=dict(csrf_token=csrf(confirm), op="cancel")).status_code == 303
    assert not accounts.by_identity("qq", sub)
    assert open_link(c, sub).location == "/account/connect"
    other = app.test_client()
    other_aid, _, _ = register(other)
    assert open_link(other, sub).location == "/account/connect"

    def accept(client):
        page = client.get("/account/connect")
        rev = re.search('name="revision" value="([^"]+)"', page.text)[1]
        return client.post("/account/connect", data=dict(csrf_token=csrf(page), revision=rev, op="confirm"))

    assert accept(c).status_code == 303
    assert accept(other).status_code == 400
    assert open_link(c, sub).status_code == 400
    assert accounts.by_identity("qq", sub).account_id == aid != other_aid
    second = secrets.token_hex(16)
    assert open_link(c, second).location == "/account/connect"
    assert accept(c).status_code == 400
    assert not accounts.by_identity("qq", second)
    with pytest.raises(store.Invalid):
        channels.enter(channels.login_ticket("qq", sub, accounts.by_identity("qq", sub)))


@pytest.mark.skipif(os.getenv("JIETNG_RENDER_TESTS") != "1", reason="requires local Chromium")
def test_qq_private_link_in_mobile_browser(app, monkeypatch):
    import threading

    from playwright.sync_api import sync_playwright
    from werkzeug.serving import make_server

    monkeypatch.setattr("modules.platform.review.enabled", lambda: True)
    aid, handle, _ = register(app.test_client())
    subject = secrets.token_hex(16)
    server = make_server("127.0.0.1", 0, app, threaded=True)
    origin = f"http://127.0.0.1:{server.server_port}"
    monkeypatch.setenv("JIETNG_PUBLIC_URL", origin)
    monkeypatch.setenv("JIETNG_QQ_KEY", secrets.token_urlsafe(32))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": 390, "height": 812}, is_mobile=True)
            page.set_default_timeout(6500)
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            invitation_url = channels.execute("qq", subject, "link")["url"]
            page.goto(invitation_url)
            page.wait_for_url(origin + "/login")
            assert not page.locator('a[href="/account/qq"]').count()
            page.fill('input[name="email"]', handle + "@example.org")
            page.fill('input[name="password"]', "long-enough-123")
            page.click("form.stack button")
            page.wait_for_url(origin + "/account/connect")
            assert not accounts.by_identity("qq", subject)
            page.click('button[value="confirm"]')
            page.wait_for_url(origin + "/player/settings")
            assert accounts.by_identity("qq", subject).account_id == aid
            assert page.locator("#unlink-qq").count() == 1
            page.locator('[data-open-unlink]').click()
            page.fill('.unlink-dialog[open] input[name=current]', 'long-enough-123')
            page.click('.unlink-dialog[open] button[value="yes"]')
            page.wait_for_selector('#unlink-qq', state="detached")
            assert page.url == origin + "/player/settings" and not accounts.by_identity("qq", subject)
            assert not store.one("SELECT 1 FROM player_tickets WHERE fingerprint=%s",
                                 (store.digest(urlsplit(invitation_url).fragment),))
            assert "私聊机器人发送 link" not in page.locator(".sign-in-methods").inner_text()
            assert page.locator(".sign-in-methods").count() == 1
            for opening in (True, False):
                page.click('#login-email summary')
                assert page.locator('#login-email input[name=email]').evaluate("""el => {
                    const panel = el.closest('details').querySelector('summary + *')
                    const motion = panel.getAnimations()[0]
                    if (!motion || !panel.contains(el) || !panel.contains(el.form.querySelector("button"))) return false
                    motion.finish()
                    return true
                }""")
                page.wait_for_selector("#login-email[open]" if opening else "#login-email:not([open])")

            # A fragment opened in the same browser must keep the group scope
            # through the auto-submit. Website confirmation alone cannot link it.
            group = secrets.token_hex(12)
            invitation = channels.execute("qq", subject, "bind", False, conversation=group)["qq_bind"]
            page.goto(invitation["url"])
            page.wait_for_url(origin + "/account/connect")
            page.click('button[value="confirm"]')
            confirmation = page.locator("code").inner_text()
            assert re.fullmatch("bind [a-f0-9]{10}", confirmation)
            assert not accounts.by_identity("qq", subject)
            assert not errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()


def test_qq_help_respects_command_settings(app):
    from modules.platform import control
    sub = secrets.token_hex(16)
    rules = dict(best50=dict(control.DEFAULT, enabled=False),
                 bind=dict(control.DEFAULT, builtin=False, aliases=["connect"]))
    help_data = channels.execute("qq", sub, "help", False, rules=rules)
    assert help_data["text"].split("?")[0].endswith("/player/commands")
    assert not {"groups", "shortcuts"} & help_data.keys()
    assert "connect" not in help_data["text"]


@pytest.mark.parametrize("dashboard", ["0", "1"])
def test_qq_group_cannot_execute_account_writes_even_without_dashboard(app, monkeypatch, dashboard):
    from unittest.mock import Mock

    from modules.platform import commands, control

    key = secrets.token_urlsafe(32)
    monkeypatch.setenv("JIETNG_QQ_KEY", key)
    monkeypatch.setenv("JIETNG_DASHBOARD", dashboard)
    handler = Mock(side_effect=AssertionError("private operation dispatched"))
    monkeypatch.setitem(commands.handlers, "command", handler)
    monkeypatch.setattr(control, "config", lambda _: ("", {}))
    monkeypatch.setattr(control, "record", Mock())
    monkeypatch.setattr(control, "outgoing", Mock())
    # Channel routes are mounted only when a key exists at app creation.
    client = create_app().test_client()
    for command in ("rebind", "unbind", "export xml", "成绩导出 json"):
        response = client.post(
            "/internal/v3/channels/qq/commands",
            headers={"Authorization": "Bearer " + key},
            json=dict(subject="tester", text=command, scope="group", conversation="chat", mentioned=True),
        )
        assert response.status_code == 200
        assert "私聊" in response.json["messages"][0]["text"]
    handler.assert_not_called()

def test_shared_chat_help_and_policy(app, monkeypatch):
    from modules.commands.registry import CORE_COMMANDS
    from modules.platform import control
    from shared.channel_protocol import CHAT_COMMANDS, CHAT_RANKS, chat_command, short_name

    monkeypatch.setenv("JIETNG_WEB_LINE_LOGIN", "1")
    subjects = {"line": "U" + secrets.token_hex(16), "qq": secrets.token_hex(16), "discord": "123456789012345678"}
    assert len(CHAT_RANKS) == 11 and "unknown" not in CHAT_RANKS
    menus = []
    for provider, subject in subjects.items():
        settings = channels.execute(provider, subject, "settings", private=False, conversation="chat")
        path = "/account/discord?to=settings" if provider == "discord" else "/player/settings"
        assert settings["url"] == settings["origin"] + path
        assert subject not in settings["url"]
        assert not control.match({}, dict(scope="group", text="settings"), "zh", player=True, provider=provider).reply
        menu = channels.execute(provider, subject, "help")["text"]
        menus.append(menu)
        assert not any(word in menu.split() for word in ("login", "link", "unbind", "rebind", "nearby"))
        for name, key, arg, _ in CHAT_COMMANDS:
            cmd = f"{name} {arg}".strip()
            assert menu.split("?")[0].endswith("/player/commands")
            if short_name(name) != name:
                assert chat_command(f"{short_name(name)} {arg}".strip()) == cmd
            data = dict(scope="user", text=cmd)
            decision = control.match({}, data, "zh", provider=provider, player=key in control.PLAYER)
            assert decision.name == key, (provider, cmd)
            if key not in control.PLAYER and name != "ocr":
                expected = "b_records" if name in CHAT_RANKS else key
                assert next(c.name for c in CORE_COMMANDS if c.try_match(chat_command(cmd)) is not None) == expected
        for old, new in (("link", "bind"), ("rebind", "settings"), ("unbind", "settings")):
            rules = {new: dict(control.DEFAULT, enabled=False)}
            assert not control.match(rules, dict(scope="user", text=old), "zh", provider=provider).allowed
            assert channels.execute(provider, subject, old)["command"] == new
    assert len(set(menus)) == 1
    assert chat_command("prog 14 sss -uc") == "prog 14 sss -uc"
    assert chat_command("record Song - Remix") == "record Song - Remix"
    assert chat_command("rcd Last Samurai") == "record Last Samurai"


@pytest.mark.parametrize("dashboard", ["0", "1"])
def test_discord_channel_binding_respects_group_policy(app, monkeypatch, dashboard):
    from modules.platform import control

    key = secrets.token_urlsafe(32)
    monkeypatch.setenv("JIETNG_DISCORD_KEY", key)
    monkeypatch.setenv("JIETNG_DASHBOARD", dashboard)
    rules = {}
    monkeypatch.setattr(control, "config", lambda _: ("", rules))
    subject = str(secrets.randbelow(10**16) + 10**17)
    client = create_app().test_client()
    path = "/internal/v3/channels/discord"
    payload = dict(subject=subject, private=False, scope="group", conversation="123", mentioned=True)
    headers = {"Authorization": "Bearer " + key}

    def run(text, suffix=""):
        result = client.post(path + suffix, json=dict(payload, text=text), headers=headers)
        assert result.status_code == 200
        return result.json

    for cmd in ("bind", "link"):
        data = run(cmd)
        assert data["text"] == "/bind" and "url" not in data
        assert data["discord_bind"]["url"].endswith("/account/discord?to=bind")
        assert subject not in data["discord_bind"]["url"]
    assert not accounts.by_identity("discord", subject)
    assert run("help")["text"].split("?")[0].endswith("/player/commands")
    if dashboard == "1":
        for setting in ({"enabled": False}, {"group": False}):
            rules["bind"] = control.DEFAULT | setting
            assert run("bind")["suppressed"]
            assert "bind" not in run("help")["text"].split()
        rules["bind"] = control.DEFAULT | dict(prefix="!", builtin=False, aliases=["connect"])
        assert run("bind")["suppressed"]
        assert run("!connect", "/commands")["player"]["discord_bind"]["url"].endswith("?to=bind")
        rules.clear()
    assert run("settings")["url"].endswith("/account/discord?to=settings")
    for cmd in ("settings", "export json"):
        assert control.match({}, dict(payload, text=cmd), "zh", provider="discord").reply
    assert not control.match({}, dict(payload, text="bind"), "zh", provider="qq", player=True).reply
    from modules.user_db import update_user_field
    account = accounts.verified_account("discord", subject)
    assert run("bind")["discord_bind"]["url"].endswith("?to=bind")
    update_user_field(account.user_id, "sega_id", "test")
    assert run("bind")["discord_bind"]["url"].endswith("/account/discord?to=settings")


@pytest.mark.parametrize("dashboard", ["0", "1"])
def test_qq_group_link_requires_same_sender_and_group(app, monkeypatch, dashboard):
    from modules.platform import control

    key = secrets.token_urlsafe(32)
    monkeypatch.setenv("JIETNG_QQ_KEY", key)
    monkeypatch.setenv("JIETNG_DASHBOARD", dashboard)
    monkeypatch.setattr(control, "config", lambda _: ("", {}))
    c = app.test_client()
    aid, _, _ = register(c)
    subject = secrets.token_hex(16)
    group = secrets.token_hex(16)

    def send(text, sender=subject, chat=group):
        result = c.post("/internal/v3/channels/qq",
                        json=dict(text=text, subject=sender, conversation=chat, private=False, mentioned=True),
                        headers={"Authorization": "Bearer " + key})
        assert result.status_code == 200
        return result.json

    entry = send("bind")
    url = urlsplit(entry["qq_bind"]["url"])
    assert "url" not in entry and subject not in url.geturl() and "#" not in entry["text"]
    route = url.path + "?" + url.query
    page = c.get(route)
    data = dict(csrf_token=csrf(page), code=url.fragment)
    assert c.post(url.path, data=data).status_code == 400
    for _ in range(2):
        assert c.post(route, data=data).location == "/account/connect"
    page = c.get("/account/connect")
    rev = re.search('name="revision" value="([^"]+)"', page.text)[1]
    resp = c.post("/account/connect", data=dict(csrf_token=csrf(page), revision=rev, op="confirm"))
    command = re.search(r"<code>(bind [a-f0-9]{10})</code>", resp.text)[1]
    assert not accounts.by_identity("qq", subject)
    assert send(command, sender="another")["failed"]
    assert send(command, chat="elsewhere")["failed"]
    assert not accounts.by_identity("qq", subject)
    assert send(command)["text"] == "QQ 机器人已关联。"
    assert c.post(route, data=data).status_code == 400
    assert accounts.by_identity("qq", subject).account_id == aid
    assert send(command)["failed"]
    assert send("bind")["qq_bind"]["url"].endswith("/player/bind")
    if dashboard == "1":
        assert not store.one("SELECT 1 FROM channel_messages WHERE body LIKE %s", ("%"+command+"%",))

def test_chat_friend_page_reuses_roster_and_preserves_game_code(app, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, Mock

    from modules.commands import web_tasks
    from modules.user_db import update_user_field
    from shared.channel_protocol import chat_command

    aid, _, _ = register(app.test_client())
    uid = store.profile(aid).uid
    for key, value in {"sega_id": "test", "sega_pwd": "test", "version": "jp", "aime": 2}.items():
        update_user_field(uid, key, value)
    roster = [dict(name="Player", rating=15000, friend_id=str(i).zfill(15)) for i in range(1, 14)]
    login = AsyncMock(return_value={"session": "test"})
    reply = Mock()
    monkeypatch.setattr(web_tasks, "login_to_maimai", login)
    monkeypatch.setattr(web_tasks, "get_friends_list", AsyncMock(return_value=roster))
    monkeypatch.setattr(web_tasks, "smart_reply", reply)
    monkeypatch.setattr(web_tasks, "track_event", Mock())
    ctx = SimpleNamespace(source_type="user", text="friends", user_id=uid, reply_token="reply", mai_ver="jp")
    web_tasks.async_get_friend_list_task(ctx)
    ctx.text = "friends 2"
    web_tasks.async_get_friend_list_task(ctx)
    assert login.await_count == 1
    page = reply.call_args.args[2]
    assert (page["page"], page["pages"]) == (2, 4)
    assert page["items"] == roster[4:8]
    from modules.clients import client_for
    ctx.reply_token = SimpleNamespace(client=client_for("discord"))
    ctx.text = "friends 1"
    web_tasks.async_get_friend_list_task(ctx)
    discord_page = reply.call_args.args[2]
    assert discord_page["items"] == roster and discord_page["pages"] == 1
    assert login.await_count == 1
    ctx.text = chat_command("fr " + page["items"][0]["friend_id"])
    scores = AsyncMock(return_value={})
    monkeypatch.setattr(web_tasks, "generate_friend_record", scores)
    web_tasks.async_generate_friend_record_task(ctx)
    scores.assert_awaited_once_with(uid, "000000000000005", "best50", "", "jp")


@pytest.mark.parametrize("dashboard", ["0", "1"])
def test_discord_ephemeral_audience_keeps_group_policy(app, monkeypatch, dashboard):
    from unittest.mock import Mock

    from modules.platform import commands, control, service

    key = secrets.token_urlsafe(32)
    monkeypatch.setenv("JIETNG_DISCORD_KEY", key)
    monkeypatch.setenv("JIETNG_QQ_KEY", key)
    monkeypatch.setenv("JIETNG_DASHBOARD", dashboard)
    subject = str(secrets.randbelow(10**16) + 10**17)
    account = accounts.verified_account("discord", subject)
    rules = {}
    monkeypatch.setattr(control, "config", lambda _: ("", rules))
    monkeypatch.setattr(control, "record", Mock())
    monkeypatch.setattr(control, "outgoing", Mock())
    handler = Mock()
    monkeypatch.setitem(commands.handlers, "command", handler)
    client = create_app().test_client()

    def run(text, provider="discord", path="/commands", **fields):
        result = client.post("/internal/v3/channels/" + provider + path,
                             headers={"Authorization": "Bearer " + key},
                             json=dict(subject=subject, text=text, scope="group", conversation="123",
                                       private=False, mentioned=True, **fields))
        assert result.status_code == 200
        return result.json

    run("friends", ephemeral=True)
    event = handler.call_args.args[0]
    assert event.user_id == account.user_id and event.conversation == "123"
    assert event.source_type == event.reply_token.scope == "user"
    assert event.reply_token.client.friend_page_size == 25
    run("export json", ephemeral=True)
    assert handler.call_args.args[0].text == "export json"
    handler.reset_mock()
    for provider in ("qq", "discord"):
        assert run("export json", provider, ephemeral=provider == "qq")["messages"]
    assert run("b50", public_only=True)["suppressed"]
    handler.assert_not_called()
    run("info L9", public_only=True)
    event = handler.call_args.args[0]
    assert event.source_type == "group" and event.user_id.startswith("guest:")
    handler.reset_mock()
    monkeypatch.setattr(service, "summary", lambda p: dict(name="Name", label="Name", rating=100))
    monkeypatch.setattr(service, "records", lambda p, kind: [
        dict(name="Track", difficulty="master", score=100, ra=i) for i in range(13)
    ])
    assert run("recent", path="")["restricted"]
    recent = run("recent 2", path="", ephemeral=True)
    assert recent["offset"] == 5 and len(recent["records"]) == 5 and recent["total"] == 13
    if dashboard == "1":
        rules["friend_list"] = control.DEFAULT | dict(group=False)
        assert run("friends", ephemeral=True)["suppressed"]
        rules["best50"] = control.DEFAULT | dict(aliases=["info L9"])
        assert run("info L9", public_only=True)["suppressed"]
        handler.assert_not_called()
