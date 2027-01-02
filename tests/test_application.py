"""Exercise the real HTTP and LINE wiring without starting production services."""

import base64
import hmac
import json
import queue
import re
import runpy
from types import SimpleNamespace
from unittest.mock import ANY, AsyncMock, Mock

import pytest

from gateways import app as gateway
from gateways import line
from modules import application, logging_config, maimai_sync, task_runtime, user_db
from modules.api import admin_api, image_api
from modules.clients.line import adapter
from modules.commands import dispatch, recognition, registry, tasks, web_tasks
from modules.messages import events
from modules.platform import commands as operations
from modules.runtime import lifecycle, workers


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setattr(
        operations.accounts, "by_identity", lambda provider, subject: SimpleNamespace(user_id=subject)
    )
    monkeypatch.setattr(operations, "preferred", lambda *_: "zh")
    monkeypatch.setattr(operations.replies, "_pending", {})
    monkeypatch.setattr(adapter.line_client, "nickname", Mock(return_value="Player"))
    monkeypatch.setattr(application, "load_session_key", lambda: "local-only")
    monkeypatch.setenv("PROVIDER", "line")
    monkeypatch.setenv("LINE_SECRET", "fixture")
    monkeypatch.setenv("LINE_ACCESS_TOKEN", "test-token")
    monkeypatch.setenv("CHANNEL_KEY", "k" * 32)
    monkeypatch.setenv("JIETNG_LINE_KEY", "k" * 32)
    monkeypatch.setenv("JIETNG_LINE_GATEWAY_URL", "http://gateway")
    monkeypatch.setattr(line, "enqueue", lambda event: line.process(event) or True)
    monkeypatch.setattr(line, "send", Mock())
    monkeypatch.setattr(
        operations, "valid_subject", lambda provider, subject: subject in ("Ufixture", "Uother")
    )
    monkeypatch.setattr(line, "USER", re.compile(r"U(fixture|other)"))

    monkeypatch.setattr(operations, "notify_admins_error", Mock())
    monkeypatch.setattr(operations, "track_event", Mock())
    monkeypatch.setattr(operations.replies, "smart_reply", Mock())
    monkeypatch.setattr(operations, "system_error", Mock())
    for module in (admin_api, image_api):
        monkeypatch.setattr(module, "_services", None)
    for module in (registry, dispatch):
        monkeypatch.setattr(module, "get_commands", lambda: registry.CORE_COMMANDS)
    monkeypatch.setattr(dispatch, "get_user", lambda uid: {"version": "intl"})
    monkeypatch.setattr(dispatch, "smart_reply", Mock())
    monkeypatch.setattr(dispatch, "track_event", Mock())
    monkeypatch.setattr(events, "dispatch_plugin_session", Mock(return_value=None))
    monkeypatch.setattr(tasks, "resolve_nickname", Mock(return_value="Player"))
    monkeypatch.setattr(tasks, "show_loading", Mock())
    monkeypatch.setattr(tasks, "smart_reply", Mock())
    monkeypatch.setattr(workers, "task_tracking", {"queued": [], "running": [], "completed": []})
    monkeypatch.setattr(workers, "STATS", dict.fromkeys(workers.STATS, 0))
    monkeypatch.setattr(task_runtime, "user_request_tracking", {})
    for lane in (workers.image_tasks, workers.image_queries, workers.web_tasks):
        monkeypatch.setattr(lane, "queue", queue.Queue(maxsize=1))
    instance = application.create_app()

    def core(route, **data):
        r = instance.test_client().post(
            "/internal/v3/" + route, json=data, headers={"Authorization": "Bearer " + "k" * 32}
        )
        assert r.status_code < 500
        if r.status_code == 202:
            assert r.json["job"]
            return SimpleNamespace(
                status_code=200, json=lambda: dict(messages=[]), raise_for_status=lambda: None
            )
        return SimpleNamespace(status_code=r.status_code, json=lambda: r.json, raise_for_status=lambda: None)

    monkeypatch.setattr(line, "core", core)
    instance.testing = True
    return instance


def webhook(app, payload, *, valid=True):
    event = {
        "timestamp": 1640000000000,
        "source": {"type": "user", "userId": "Ufixture"},
        "replyToken": "reply",
        "webhookEventId": "event",
        "deliveryContext": {"isRedelivery": False},
        "mode": "active",
        **payload,
    }
    body = json.dumps({"destination": "Ubot", "events": [event]}).encode()
    signature = base64.b64encode(hmac.digest(b"fixture", body, "sha256")).decode()
    response = gateway.app.test_client().post(
        "/linebot/webhook",
        data=body,
        content_type="application/json",
        headers={"X-Line-Signature": signature if valid else "bad"},
    )
    assert response.status_code == (200 if valid else 401)
    if valid:
        operations.notify_admins_error.assert_not_called()
        if (
            event["type"] not in ("join", "memberJoined", "follow")
            and event.get("message", {}).get("type") != "image"
        ):
            operations.track_event.assert_called()


def text_message(text, **fields):
    return {
        "type": "message",
        "message": {"id": "123", "type": "text", "text": text, "quoteToken": "quote", **fields},
    }


def test_webhook_signature_precedes_dispatch_and_metrics(app):
    webhook(app, text_message("update"), valid=False)
    line.send.assert_not_called()
    operations.track_event.assert_not_called()
    operations.notify_admins_error.assert_not_called()
    assert workers.web_tasks.queue.empty()


@pytest.mark.parametrize(
    ("message", "lane", "name"),
    [
        (text_message(" / update "), workers.web_tasks, "maimai_update"),
        (text_message("B50"), workers.image_tasks, "b_records"),
        (text_message("ocr -flex", quotedMessageId="456"), workers.image_queries, "score_ocr"),
        ({"type": "postback", "postback": {"data": "update"}}, workers.web_tasks, "maimai_update"),
    ],
)
def test_signed_events_reach_the_correct_queue(app, message, lane, name):
    webhook(app, message)
    tasks.show_loading.assert_called_once_with("Ufixture")
    task, args, task_id, on_error = lane.queue.get_nowait()
    assert on_error is tasks._handle_task_error
    lane.queue.task_done()
    (queued,) = workers.task_tracking["queued"]
    assert queued["function"] == name
    assert queued["id"] == task_id and task_id.startswith(f"{lane.name}_Ufixture_")
    if lane is workers.image_queries:
        assert task is recognition._score_recognition_queue_task
        assert args[1:] == ("ocr", "456", True)
    else:
        assert args[-1].mai_ver == "intl"
        assert args[-1].reply_token.subject == "Ufixture"
        assert task is (
            dispatch._image_worker_task if lane is workers.image_tasks else web_tasks.async_maimai_update_task
        )


def test_line_ocr_immediately_after_photo(app, monkeypatch):
    monkeypatch.setattr(line, "_screenshots", line.RecentImages())
    webhook(app, dict(type="message", message=dict(type="image", id="456")))
    webhook(app, text_message("/ocr -details"))
    _, args, _, _ = workers.image_queries.queue.get_nowait()
    workers.image_queries.queue.task_done()
    assert args[1:] == ("ocr", "456", True)
    assert [call.args[0] for call in line.send.call_args_list] == ["chat/loading/start"]


def test_plugin_session_precedes_slash_commands(app, monkeypatch):
    monkeypatch.setattr(events, "smart_reply", Mock())
    events.dispatch_plugin_session.return_value = "plugin"
    webhook(app, text_message("/update"))
    assert events.dispatch_plugin_session.call_args.args[0].text == "/update"
    assert events.smart_reply.call_args.args[:3] == ("Ufixture", ANY, "plugin")
    assert workers.task_counts()["tasks_processed"] == 1
    assert workers.web_tasks.queue.empty()


def test_full_queue_rolls_back_only_rejected_task(app, monkeypatch):
    monkeypatch.setattr(tasks, "access_error", lambda uid: "busy")
    webhook(app, text_message("update"))
    original = list(workers.task_tracking["queued"])
    webhook(app, text_message("update"))
    assert workers.task_tracking["queued"] == original
    assert tasks.smart_reply.call_args.args[:3] == ("Ufixture", ANY, "busy")


def test_admin_does_not_queue_restricted_jp_updates(app, monkeypatch, tmp_path):
    from modules.maimai import jp_access

    monkeypatch.setattr(jp_access, "STATE", tmp_path / "jp-access-until")
    jp_access.pause()
    monkeypatch.setattr(user_db, "get_user_field", lambda uid, field: uid)
    client = app.test_client()
    with client.session_transaction() as session:
        session["admin_authenticated"] = True
    response = client.post("/admin/trigger_update", json={"user_id": "jp"})
    assert response.status_code == 429 and response.json["message"] == jp_access.MESSAGE
    assert not workers.task_tracking["queued"]
    assert client.post("/admin/trigger_update", json={"user_id": "intl"}).status_code == 200


def test_admin_and_line_share_queue_and_completion_tracking(app, monkeypatch):
    monkeypatch.setattr(web_tasks, "maimai_update", AsyncMock(return_value="synced"))
    monkeypatch.setattr(web_tasks, "track_event", Mock())
    monkeypatch.setattr(web_tasks, "smart_reply", Mock())
    from modules import event_tracker

    monkeypatch.setattr(event_tracker, "track_event", Mock())
    monkeypatch.setattr(maimai_sync, "sync_maimai_user_data", AsyncMock(return_value={"success": True}))
    monkeypatch.setattr(user_db, "get_user_field", lambda *args: "jp")
    lane = workers.web_tasks
    client = app.test_client()
    with client.session_transaction() as session:
        session["admin_authenticated"] = True
    webhook(app, text_message("update"))
    assert client.post("/admin/trigger_update", json={"user_id": "Uadmin"}).status_code == 503
    assert len(workers.task_tracking["queued"]) == 1
    lane.run_item(lane.queue.get_nowait())
    lane.queue.task_done()
    assert client.post("/admin/trigger_update", json={"user_id": "Uadmin"}).status_code == 200
    lane.run_item(lane.queue.get_nowait())
    lane.queue.task_done()
    assert [call.args for call in web_tasks.maimai_update.await_args_list] == [
        ("Ufixture", "intl"),
    ]
    maimai_sync.sync_maimai_user_data.assert_awaited_once_with("Uadmin", "jp")
    web_tasks.smart_reply.assert_called_once()
    assert not workers.task_tracking["queued"] and not workers.task_tracking["running"]
    assert [item["status"] for item in workers.task_tracking["completed"]] == ["completed", "completed"]
    assert workers.task_counts()["tasks_processed"] == 2


def test_web_routes_and_csrf_scope(app):
    client = app.test_client()
    assert client.get("/sw.js").headers["Service-Worker-Allowed"] == "/admin/"
    for path in ("/account/settings", "/account/bind", "/account/settings/import_tokens", "/account/settings/custom_bg"):
        response = client.post(path)
        assert response.status_code == 400 and b"CSRF" in response.data
    for path in ("/linebot/demo", "/api/web/session-image"):
        response = client.post(path, json={})
        assert response.status_code == 400 and response.is_json
    response = client.post(
        "/api/web/session-image",
        data="{}",
        content_type="application/json",
        environ_overrides={"CONTENT_LENGTH": str(app.config["MAX_CONTENT_LENGTH"] + 1)},
    )
    assert response.status_code == 413 and response.is_json


def test_wsgi_and_script_entrypoints(monkeypatch):
    start, stop = Mock(), Mock()
    app = Mock()
    monkeypatch.setattr(lifecycle, "start_runtime", start)
    monkeypatch.setattr(lifecycle, "shutdown_runtime", stop)
    monkeypatch.setattr(logging_config, "configure_logging", Mock())
    monkeypatch.setattr(application, "create_app", Mock(return_value=app))
    assert runpy.run_module("main", run_name="main")["app"] is app
    start.assert_called_once()
    app.run.assert_not_called()
    stop.assert_not_called()
    runpy.run_module("main", run_name="__main__")
    app.run.assert_called_once()
    stop.assert_called_once()


def test_runtime_initializes_and_closes_once(monkeypatch):
    from modules.images import renderer
    from modules.score_recognition import cropper

    for name in ("_runtime_started", "_runtime_shutdown", "_runtime_atexit_registered"):
        monkeypatch.setattr(lifecycle, name, False)
    milestones = []

    def step(name):
        return lambda *args, **kwargs: milestones.append(name)

    for name in (
        "load_user",
        "load_tip_ad_data",
        "initialize_score_recognizer",
        "start_workers",
        "start_image_cleanup",
        "start_export_cleanup",
        "start_dxdata_weekly_update",
        "shutdown_event_tracker",
        "shutdown_export_cleanup",
        "close_pool",
    ):
        monkeypatch.setattr(lifecycle, name, step(name))
    monkeypatch.setattr(lifecycle, "run_system_check", lambda: {"overall_status": "OK"})
    monkeypatch.setattr(lifecycle, "memory_manager", Mock())
    monkeypatch.setattr(lifecycle, "atexit", SimpleNamespace(register=Mock()))
    monkeypatch.setattr(renderer, "warm_renderer", step("renderer"))
    monkeypatch.setattr(cropper, "warm_cropper_models", step("cropper"))
    lifecycle.start_runtime()
    lifecycle.start_runtime()
    lifecycle.shutdown_runtime()
    lifecycle.shutdown_runtime()
    assert milestones == [
        "load_user",
        "load_tip_ad_data",
        "initialize_score_recognizer",
        "cropper",
        "renderer",
        "start_workers",
        "start_image_cleanup",
        "start_export_cleanup",
        "start_dxdata_weekly_update",
        "shutdown_event_tracker",
        "shutdown_export_cleanup",
        "close_pool",
    ]
    lifecycle.memory_manager.register_cleanup.assert_called_once_with(lifecycle.custom_cleanup)
    lifecycle.memory_manager.start.assert_called_once()
    lifecycle.memory_manager.stop.assert_called_once()
    lifecycle.atexit.register.assert_called_once_with(lifecycle.shutdown_runtime)


def test_sync_status_does_not_enter_worker_queues(app, monkeypatch):
    from modules.commands import handlers

    monkeypatch.setattr(handlers, "bot_status_data", Mock(return_value={}))
    monkeypatch.setattr(handlers, "service_status", Mock(return_value="ready"))
    webhook(app, text_message("/status"))
    dispatch.track_event.assert_called_once_with(
        "sync_cmd", user_id="Ufixture", metadata={"command": "status", "source": "line"}
    )
    assert dispatch.smart_reply.call_args.args[:3] == ("Ufixture", ANY, "ready")
    assert not workers.task_tracking["queued"]
    assert workers.task_counts()["tasks_processed"] == 1


@pytest.mark.parametrize(
    ("text", "registered", "reason"),
    [
        ("update", True, "cannot_do_for_others"),
        ("b50", False, "mention_error"),
        ("b50", True, "mention_not_allowed"),
    ],
)
def test_mention_privacy_before_rate_limits(app, monkeypatch, text, registered, reason):
    monkeypatch.setattr(
        operations.accounts,
        "by_identity",
        lambda provider, uid: SimpleNamespace(user_id=uid) if registered or uid != "Uother" else None,
    )
    monkeypatch.setattr(dispatch, "get_user", lambda uid: {"allow_mention_score_query": False})
    monkeypatch.setattr(dispatch, reason, lambda uid: reason)
    mention = {"mentionees": [{"type": "user", "userId": "Uother", "index": 0, "length": 4, "isSelf": False}]}
    webhook(app, text_message("@Bob " + text, mention=mention))
    assert dispatch.smart_reply.call_args.args[2] == reason
    assert not workers.task_tracking["queued"] and not task_runtime.user_request_tracking


@pytest.mark.parametrize("action", ["accept", "reject"])
def test_old_permission_postbacks_cannot_be_dispatched(action):
    from gateways.commands import parse_action
    from modules.messages.actions import valid_action

    assert parse_action(action + "-perm-request abc") is None
    assert not valid_action(dict(name="permission", request_id="abc", decision=action))


def test_notice_vote_consumes_postback(app, monkeypatch):
    from modules.messages import actions as postback

    monkeypatch.setattr(postback, "smart_reply", Mock())
    monkeypatch.setattr(postback, "get_notice_by_id", lambda key: {"voting_enabled": True, "status": "published"})
    monkeypatch.setattr(postback, "record_notice_vote", Mock(return_value=True))
    monkeypatch.setattr(postback, "get_user_language", lambda uid: "zh")
    monkeypatch.setattr(
        postback, "calculate_notice_stats", lambda key: {"support_count": 3, "oppose_count": 1}
    )
    webhook(app, {"type": "postback", "postback": {"data": "action=vote_notice&notice_id=abc&vote=support"}})
    postback.record_notice_vote.assert_called_once_with("Ufixture", "abc", "support")
    assert "75" in postback.smart_reply.call_args.args[2]["text"]
    assert postback.smart_reply.call_args.kwargs["addition"] is False


def test_line_location_limits_results_and_marks_read(app, monkeypatch):
    monkeypatch.setattr(events, "get_nearby_maimai_stores", AsyncMock(return_value=list(range(40))))
    monkeypatch.setattr(events, "get_nearby_stores_alt_text", lambda uid: "nearby")
    monkeypatch.setattr(events, "nearby", Mock(return_value="stores"))
    monkeypatch.setattr(events, "smart_reply", Mock())
    webhook(
        app,
        {
            "type": "message",
            "message": {
                "type": "location",
                "id": "567",
                "markAsReadToken": "read",
                "latitude": 35.0,
                "longitude": 139.0,
                "address": "Tokyo",
            },
        },
    )
    assert [call.args[0] for call in line.send.call_args_list] == ["chat/markAsRead", "chat/loading/start"]
    assert line.send.call_args_list[0].kwargs == {"markAsReadToken": "read"}
    events.nearby.assert_called_once_with("Ufixture", "nearby", list(range(35)))
    assert events.smart_reply.call_args.args[2] == "stores"


def test_follow_and_unfollow_keep_account_menu_in_sync(app, monkeypatch):
    from modules import event_tracker
    from modules.platform import channels

    monkeypatch.setattr(adapter.line_client, "disconnect", Mock())
    monkeypatch.setattr(event_tracker, "track_event", Mock())
    monkeypatch.setattr(channels.accounts, "by_identity", lambda *a: SimpleNamespace(user_id="Ufixture"))
    monkeypatch.setattr(channels, "execute", Mock(return_value={"language": "ja", "linked": True}))
    monkeypatch.setattr(channels, "refresh_menu", Mock())
    webhook(app, {"type": "follow", "follow": {"isUnblocked": False}})
    channels.refresh_menu.assert_called_once_with("Ufixture", "line")
    channels.execute.assert_called_once_with("line", "Ufixture", "refreshmenu", True)
    line.send.assert_called_with(
        "message/reply", replyToken="reply", messages=[{"type": "text", "text": "JiETNG へようこそ"}]
    )
    webhook(app, {"type": "unfollow"})
    adapter.line_client.disconnect.assert_called_once_with("Ufixture")
    operations.track_event.assert_called_once_with(
        "channel_disconnect", user_id="Ufixture", metadata={"provider": "line"}
    )


@pytest.mark.parametrize(
    "payload",
    [
        {"type": "join"},
        {"type": "memberJoined", "joined": {"members": [{"type": "user", "userId": "Unew"}]}},
    ],
)
def test_group_welcome(app, monkeypatch, payload):
    webhook(app, dict(payload, source={"type": "group", "groupId": "Gfixture"}))
    assert line.send.call_args.kwargs["replyToken"] == "reply"
    assert "commands" in str(line.send.call_args.kwargs["messages"])
    operations.track_event.assert_not_called()


def test_default_handler_marks_other_messages_read(app):
    webhook(
        app,
        {
            "type": "message",
            "message": {
                "type": "image",
                "id": "567",
                "markAsReadToken": "read",
                "quoteToken": "quote",
                "contentProvider": {"type": "line"},
            },
        },
    )
    line.send.assert_called_once_with("chat/markAsRead", markAsReadToken="read")
    assert not workers.task_tracking["queued"]


def test_worker_pool_sizes_and_queue_isolation(monkeypatch):
    thread = Mock()
    monkeypatch.setattr(workers, "threading", SimpleNamespace(Thread=thread))
    workers.start_workers()
    lanes = [workers.image_tasks, workers.image_queries, workers.web_tasks]
    assert len({lane.queue for lane in lanes}) == 3
    assert thread.return_value.start.call_count == sum(lane.concurrency for lane in lanes)
    for lane in lanes:
        calls = [call.kwargs for call in thread.call_args_list if call.kwargs["args"][0] is lane.queue]
        assert len(calls) == lane.concurrency
        assert all(call["daemon"] and call["target"] is task_runtime.queue_worker for call in calls)


@pytest.mark.parametrize(
    ("jp", "intl", "status", "versions"),
    [
        ([{"aime": 1}], [{"aime": 2}], 200, ["jp", "intl"]),
        (OSError("offline"), [{"aime": 2}], 200, ["intl"]),
        ("MAINTENANCE", "MAINTENANCE", 503, []),
        ("RATE_LIMITED", [{"aime": 2}], 429, []),
        (None, [], 401, []),
    ],
)
def test_rebind_preview_combines_regions(app, monkeypatch, jp, intl, status, versions):
    from modules import maimai_sync
    from modules.api import account

    monkeypatch.setattr(account.service, "browser_profile", lambda: SimpleNamespace(id="profile", uid="user"))
    monkeypatch.setattr(
        account, "get_user", lambda uid: {"sega_id": "account", "sega_pwd": "fixture", "version": "jp"}
    )
    monkeypatch.setattr(account, "process_sega_credentials", AsyncMock())
    monkeypatch.setattr(maimai_sync, "get_aime_candidates", AsyncMock(side_effect=[jp, intl]))
    with app.test_request_context(
        "/account/bind?mode=rebind&source=player",
        method="POST",
        data={"profile_id": "profile", "aime_preview": "1", "segaid": "account", "password": "fixture"},
    ):
        response = app.make_response(account.website_segaid_bind())
    account.process_sega_credentials.assert_not_awaited()
    assert response.status_code == status
    assert response.json["success"] is (status == 200)
    assert [card["ver"] for card in response.json.get("candidates", [])] == versions


@pytest.mark.parametrize(("mode", "result"), [("bind", True), ("bind", "SYNC_INCOMPLETE"), ("rebind", True), ("rebind", "SYNC_INCOMPLETE")])
def test_successful_binding_only_refreshes_line_menu(app, monkeypatch, mode, result):
    from modules.api import account

    profile = {"language": "zh", "version": "jp"}
    saved = dict(profile, sega_id="sample", sega_pwd="fixture")
    monkeypatch.setattr(account.service, "browser_profile", lambda: SimpleNamespace(id="profile", uid="user"))
    monkeypatch.setattr(
        account, "get_user", Mock(side_effect=[saved if mode == "rebind" else profile, saved])
    )
    monkeypatch.setattr(account, "process_sega_credentials", AsyncMock(return_value=result))
    monkeypatch.setattr(account, "track_event", Mock())
    monkeypatch.setattr(account, "current_client", lambda: adapter.line_client)
    monkeypatch.setattr(adapter, "recipient", lambda uid: "Ufixture")
    monkeypatch.setattr(adapter, "deliver", Mock())
    monkeypatch.setattr(adapter.line_client, "push", Mock())

    with app.test_request_context(
        f"/account/bind?mode={mode}&source=player",
        method="POST",
        data={"profile_id": "profile", "segaid": "sample", "password": "fixture", "language": "zh"},
    ):
        response = app.make_response(account.website_segaid_bind())
    assert response.status_code == 200
    assert account.process_sega_credentials.await_args.kwargs == {"revision": "legacy"}
    assert ("成绩同步未完成" in response.get_data(as_text=True)) == (result == "SYNC_INCOMPLETE")
    assert account.track_event.call_args.args == (f"user_{mode}",)
    adapter.deliver.assert_called_once_with("account", subject="Ufixture", bound=True, language="zh")
    adapter.line_client.push.assert_not_called()


@pytest.mark.parametrize(("action", "expected"), [("settings", 200), ("unbind", 200), ("rebind", 403)])
def test_liff_import_only_access(app, monkeypatch, action, expected):
    from modules.platform import actions as liff

    monkeypatch.setenv("LIFF_ID", "test-123")
    monkeypatch.setenv("LIFF_CHANNEL_ID", "test")
    monkeypatch.setattr(line, "verify_liff_id_token", lambda *_: "Ufixture")
    monkeypatch.setattr(liff, "get_user", lambda uid: {"import_only": True})
    response = gateway.app.test_client().post(
        "/linebot/liff/session", json={"action": action, "id_token": "fixture"}
    )
    assert response.status_code == expected
    if expected == 200:
        assert response.json["redirect"] == "/player/settings"
    else:
        assert response.json["code"] == "NOT_BOUND"


@pytest.mark.parametrize("elapsed,queued", [(30000, True), (30001, False)])
def test_line_ocr_before_photo(app, monkeypatch, elapsed, queued):
    monkeypatch.setattr(line, "_screenshots", line.RecentImages())
    webhook(app, text_message("ocr -details"))
    prompt = str(line.send.call_args_list)
    assert "30" in prompt and "ocr -details" in prompt
    photo = dict(type="message", message=dict(type="image", id="456"), timestamp=1640000000000 + elapsed)
    webhook(app, dict(photo, source=dict(type="user", userId="Uother")))
    assert workers.image_queries.queue.empty()
    webhook(app, photo)
    if queued:
        _, args, _, _ = workers.image_queries.queue.get_nowait()
        workers.image_queries.queue.task_done()
        assert args[1:] == ("ocr", "456", True)
        webhook(app, dict(photo, message=dict(type="image", id="457")))
    assert workers.image_queries.queue.empty()


def test_line_unmatched_text_and_media_do_not_start_loading(app, monkeypatch):
    monkeypatch.setattr(line, "_screenshots", line.RecentImages())
    webhook(app, text_message("hello there"))
    for kind in ("image", "sticker", "audio", "video"):
        webhook(app, dict(type="message", message=dict(type=kind, id="234")))
    line.send.assert_not_called()


def test_unregistered_group_ocr_without_account(app, monkeypatch):
    monkeypatch.setattr(line, "_screenshots", line.RecentImages())
    monkeypatch.setattr(operations.accounts, "by_identity", lambda *_: None)
    monkeypatch.setattr(operations.accounts, "verified_account", Mock(side_effect=AssertionError("registration")))
    src = dict(type="group", groupId="room", userId="Ufixture")
    webhook(app, dict(text_message("ocr"), source=src))
    webhook(app, dict(type="message", source=src, message=dict(type="image", id="333")))
    _, args, _, _ = workers.image_queries.queue.get_nowait()
    workers.image_queries.queue.task_done()
    assert args[0].user_id.startswith("guest:") and args[0].source_type == "group"
    assert args[1:] == ("ocr", "333", False)
    assert not any(c.args[0] == "chat/loading/start" for c in line.send.call_args_list)


@pytest.mark.parametrize("provider", ["line", "qq", "discord"])
def test_score_sharing_follows_target_account_across_channels(app, monkeypatch, provider):
    monkeypatch.setenv(f"JIETNG_{provider.upper()}_KEY", "k" * 32)
    monkeypatch.setattr(dispatch, "get_user", lambda uid: {"allow_mention_score_query": uid != "Uother"})
    monkeypatch.setattr(dispatch, "mention_not_allowed", lambda uid: "private")
    monkeypatch.setattr(dispatch, "enqueue_command_task", Mock())
    payload = dict(subject="Ufixture", target="Uother", text="b50", scope="group",
                   conversation="group", mentioned=True, ephemeral=provider == "discord")
    for subject in ("Ufixture", "Uother"):
        res = app.test_client().post(f"/internal/v3/channels/{provider}/commands",
                                     json=dict(payload, subject=subject),
                                     headers={"Authorization": "Bearer " + "k" * 32})
        assert res.status_code == 200
        if subject == "Ufixture":
            assert dispatch.smart_reply.call_args.args[2] == "private"
            dispatch.enqueue_command_task.assert_not_called()
        else:
            dispatch.enqueue_command_task.assert_called_once()
