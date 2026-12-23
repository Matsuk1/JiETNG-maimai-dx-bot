"""Exercise the real HTTP and LINE wiring without starting production services."""

import base64
import hmac
import json
import queue
import runpy
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from modules import application, logging_config, task_runtime
from modules.api import admin_api, developer_api, image_api, line_webhook
from modules.commands import dispatch, recognition, registry, web_tasks
from modules.messages import events
from modules.runtime import lifecycle, workers


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setattr(application, "load_session_key", lambda: "local-only")
    monkeypatch.setattr(line_webhook, "LINE_CHANNEL_SECRET", "fixture")
    monkeypatch.setattr(line_webhook, "notify_admins_error", Mock())
    monkeypatch.setattr(line_webhook, "track_event", Mock())
    monkeypatch.setattr(line_webhook, "smart_reply", Mock())
    monkeypatch.setattr(line_webhook, "system_error", Mock())
    for module in (admin_api, developer_api, image_api):
        monkeypatch.setattr(module, "_services", None)
    for module in (application, dispatch):
        monkeypatch.setattr(module, "get_commands", lambda: registry.CORE_COMMANDS)
    monkeypatch.setattr(dispatch, "get_user", lambda uid: {"version": "intl"})
    monkeypatch.setattr(dispatch, "smart_reply", Mock())
    monkeypatch.setattr(dispatch, "track_event", Mock())
    monkeypatch.setattr(events, "mark_message_as_read", Mock())
    monkeypatch.setattr(events, "dispatch_plugin_session", Mock(return_value=None))
    monkeypatch.setattr(workers, "resolve_nickname", Mock(return_value="Player"))
    monkeypatch.setattr(workers, "show_loading", Mock())
    monkeypatch.setattr(workers, "smart_reply", Mock())
    monkeypatch.setattr(workers, "task_tracking", {"queued": [], "running": [], "completed": []})
    monkeypatch.setattr(workers, "STATS", dict.fromkeys(workers.STATS, 0))
    monkeypatch.setattr(task_runtime, "user_request_tracking", {})
    for lane in (workers.image_tasks, workers.image_queries, workers.web_tasks):
        monkeypatch.setattr(lane, "queue", queue.Queue(maxsize=1))
    instance = application.create_app()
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
    response = app.test_client().post(
        "/linebot/webhook",
        data=body,
        content_type="application/json",
        headers={"X-Line-Signature": signature if valid else "bad"},
    )
    assert response.status_code == 200 and response.data == b"OK"
    if valid:
        line_webhook.notify_admins_error.assert_not_called()
        line_webhook.track_event.assert_called_with(
            "line_webhook", user_id="Ufixture", metadata={"type": event["type"]}
        )


def text_message(text, **fields):
    return {
        "type": "message",
        "message": {"id": "123", "type": "text", "text": text, "quoteToken": "quote", **fields},
    }


def test_webhook_signature_precedes_dispatch_and_metrics(app):
    webhook(app, text_message("update"), valid=False)
    events.mark_message_as_read.assert_not_called()
    line_webhook.track_event.assert_not_called()
    line_webhook.notify_admins_error.assert_called_once()
    assert workers.web_tasks.queue.empty()


@pytest.mark.parametrize(
    ("message", "lane", "name"),
    [
        (text_message(" / update "), workers.web_tasks, "maimai_update"),
        (text_message("B50"), workers.image_tasks, "b_records"),
        (text_message("rec -flex", quotedMessageId="456"), workers.image_queries, "score_rec"),
        ({"type": "postback", "postback": {"data": "update"}}, workers.web_tasks, "maimai_update"),
    ],
)
def test_signed_events_reach_the_correct_queue(app, message, lane, name):
    webhook(app, message)
    workers.show_loading.assert_called_once_with("Ufixture")
    task, args, task_id = lane.queue.get_nowait()
    lane.queue.task_done()
    (queued,) = workers.task_tracking["queued"]
    assert queued["function"] == name
    assert queued["id"] == task_id and task_id.startswith(f"{lane.name}_Ufixture_")
    if lane is workers.image_queries:
        assert task is recognition._score_recognition_queue_task
        assert args[1:] == ("rec", "456", True)
    else:
        assert args[-1].mai_ver == "intl"
        assert args[-1].reply_token == "reply"
        assert task is (
            dispatch._image_worker_task if lane is workers.image_tasks else web_tasks.async_maimai_update_task
        )


def test_plugin_session_precedes_slash_commands(app, monkeypatch):
    monkeypatch.setattr(events, "smart_reply", Mock())
    events.dispatch_plugin_session.return_value = "plugin"
    webhook(app, text_message("/update"))
    assert events.dispatch_plugin_session.call_args.args[0].text == "/update"
    assert events.smart_reply.call_args.args[:3] == ("Ufixture", "reply", "plugin")
    assert workers.task_counts()["tasks_processed"] == 1
    assert workers.web_tasks.queue.empty()


def test_full_queue_rolls_back_only_rejected_task(app, monkeypatch):
    monkeypatch.setattr(workers, "access_error", lambda uid: "busy")
    webhook(app, text_message("update"))
    original = list(workers.task_tracking["queued"])
    webhook(app, text_message("update"))
    assert workers.task_tracking["queued"] == original
    assert workers.smart_reply.call_args.args[:3] == ("Ufixture", "reply", "busy")


def test_admin_and_line_share_queue_and_completion_tracking(app, monkeypatch):
    monkeypatch.setattr(web_tasks, "maimai_update", AsyncMock(return_value="synced"))
    monkeypatch.setattr(web_tasks, "track_event", Mock())
    monkeypatch.setattr(web_tasks, "smart_reply", Mock())
    monkeypatch.setattr(web_tasks, "get_user_field", lambda *args: "jp")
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
        ("Uadmin", "jp"),
    ]
    web_tasks.smart_reply.assert_called_once()
    assert not workers.task_tracking["queued"] and not workers.task_tracking["running"]
    assert [item["status"] for item in workers.task_tracking["completed"]] == ["completed", "completed"]
    assert workers.task_counts()["tasks_processed"] == 2


def test_web_routes_and_csrf_scope(app):
    client = app.test_client()
    assert client.get("/sw.js").headers["Service-Worker-Allowed"] == "/admin/"
    for path in ("/linebot/settings", "/linebot/sega_bind"):
        response = client.post(path)
        assert response.status_code == 400 and b"CSRF" in response.data
    for path in ("/linebot/settings/custom_bg", "/linebot/demo", "/api/web/session-image"):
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
        "save_dev_tokens",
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
        "save_dev_tokens",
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

    monkeypatch.setattr(handlers, "get_bot_status", Mock(return_value="ready"))
    webhook(app, text_message("/status"))
    dispatch.track_event.assert_called_once_with(
        "sync_cmd", user_id="Ufixture", metadata={"command": "status", "source": "line"}
    )
    assert dispatch.smart_reply.call_args.args[:3] == ("Ufixture", "reply", "ready")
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
    from modules.commands import mention_parser

    monkeypatch.setattr(mention_parser, "user_exists", lambda uid: registered)
    monkeypatch.setattr(dispatch, "get_user", lambda uid: {"allow_mention_score_query": False})
    monkeypatch.setattr(dispatch, reason, lambda uid: reason)
    mention = {"mentionees": [{"type": "user", "userId": "Uother", "index": 0, "length": 4, "isSelf": False}]}
    webhook(app, text_message("@Bob " + text, mention=mention))
    assert dispatch.smart_reply.call_args.args[2] == reason
    assert not workers.task_tracking["queued"] and not task_runtime.user_request_tracking


@pytest.mark.parametrize(("action", "expected"), [("accept", "已接受"), ("reject", "已拒绝")])
def test_permission_postback(app, monkeypatch, action, expected):
    from modules import i18n
    from modules.messages import postback

    monkeypatch.setattr(i18n, "get_user_language", lambda *args: "zh")
    monkeypatch.setattr(postback, "smart_reply", Mock())
    handler = Mock(return_value={"success": True, "token_id": "sample", "requester_name": "Tester"})
    monkeypatch.setattr(postback, action + "_perm_request", handler)
    webhook(app, {"type": "postback", "postback": {"data": action + "-perm-request abc"}})
    handler.assert_called_once_with("Ufixture", "abc")
    reply = postback.smart_reply.call_args.args[2].text
    assert expected in reply and "Tester" in reply and "sample" in reply


def test_notice_vote_consumes_postback(app, monkeypatch):
    from modules.messages import postback

    monkeypatch.setattr(postback, "smart_reply", Mock())
    monkeypatch.setattr(postback, "get_notice_by_id", lambda key: {"voting_enabled": True})
    monkeypatch.setattr(postback, "record_notice_vote", Mock(return_value=True))
    monkeypatch.setattr(postback, "get_user_language", lambda uid: "zh")
    monkeypatch.setattr(
        postback, "calculate_notice_stats", lambda key: {"support_count": 3, "oppose_count": 1}
    )
    webhook(app, {"type": "postback", "postback": {"data": "action=vote_notice&notice_id=abc&vote=support"}})
    postback.record_notice_vote.assert_called_once_with("Ufixture", "abc", "support")
    assert "75" in postback.smart_reply.call_args.args[2].text
    assert postback.smart_reply.call_args.kwargs["addition"] is False


def test_line_location_limits_results_and_marks_read(app, monkeypatch):
    monkeypatch.setattr(events, "get_nearby_maimai_stores", AsyncMock(return_value=list(range(40))))
    monkeypatch.setattr(events, "get_nearby_stores_alt_text", lambda uid: "nearby")
    monkeypatch.setattr(events, "generate_store_buttons", Mock(return_value="stores"))
    monkeypatch.setattr(events, "smart_reply", Mock())
    webhook(
        app,
        {
            "type": "message",
            "message": {
                "type": "location",
                "id": "567",
                "latitude": 35.0,
                "longitude": 139.0,
                "address": "Tokyo",
            },
        },
    )
    events.mark_message_as_read.assert_called_once()
    events.generate_store_buttons.assert_called_once_with("Ufixture", "nearby", list(range(35)))
    assert events.smart_reply.call_args.args[2] == "stores"


def test_follow_and_unfollow_keep_account_menu_in_sync(app, monkeypatch):
    for name in (
        "add_user",
        "delete_user",
        "link_rich_menu_for_state",
        "unlink_rich_menu",
        "smart_reply",
        "track_event",
    ):
        monkeypatch.setattr(events, name, Mock())
    monkeypatch.setattr(events, "get_user", lambda uid: {"version": "jp"})
    monkeypatch.setattr(events, "generate_bind_token", lambda uid: "fixture")
    monkeypatch.setattr(events, "generate_welcome_flex", Mock(return_value="welcome"))
    webhook(app, {"type": "follow", "follow": {"isUnblocked": False}})
    events.add_user.assert_called_once_with("Ufixture")
    events.link_rich_menu_for_state.assert_called_once_with("Ufixture", {"version": "jp"})
    assert "token=fixture" in events.generate_welcome_flex.call_args.kwargs["bind_url"]
    webhook(app, {"type": "unfollow"})
    events.unlink_rich_menu.assert_called_once_with("Ufixture")
    events.delete_user.assert_called_once_with("Ufixture")


@pytest.mark.parametrize(
    "payload",
    [
        {"type": "join"},
        {"type": "memberJoined", "joined": {"members": [{"type": "user", "userId": "Unew"}]}},
    ],
)
def test_group_welcome(app, monkeypatch, payload):
    monkeypatch.setattr(events, "generate_welcome_flex", Mock(return_value="welcome"))
    monkeypatch.setattr(events, "smart_reply", Mock())
    webhook(app, dict(payload, source={"type": "group", "groupId": "Gfixture", "userId": "Ufixture"}))
    events.generate_welcome_flex.assert_called_once_with(group=True)
    assert events.smart_reply.call_args.args[:3] == (None, "reply", "welcome")


def test_default_handler_marks_other_messages_read(app):
    webhook(
        app,
        {
            "type": "message",
            "message": {
                "type": "image",
                "id": "567",
                "quoteToken": "quote",
                "contentProvider": {"type": "line"},
            },
        },
    )
    events.mark_message_as_read.assert_called_once()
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

    monkeypatch.setattr(account, "get_user_id_from_token", lambda token: "user")
    monkeypatch.setattr(account, "user_exists", lambda uid: True)
    monkeypatch.setattr(
        account, "get_user", lambda uid: {"sega_id": "account", "sega_pwd": "fixture", "version": "jp"}
    )
    monkeypatch.setattr(maimai_sync, "get_aime_candidates", AsyncMock(side_effect=[jp, intl]))
    with app.test_request_context(
        "/linebot/sega_bind?mode=rebind&token=local",
        method="POST",
        data={"aime_preview": "1", "segaid": "account", "password": "fixture"},
    ):
        response = app.make_response(account.website_segaid_bind())
    assert response.status_code == status
    assert response.json["success"] is (status == 200)
    assert [card["ver"] for card in response.json.get("candidates", [])] == versions


@pytest.mark.parametrize(("action", "expected"), [("settings", 200), ("unbind", 200), ("rebind", 403)])
def test_liff_import_only_access(app, monkeypatch, action, expected):
    from modules.api import liff

    monkeypatch.setattr(liff, "LIFF_ENABLED", True)
    monkeypatch.setattr(liff, "LIFF_CHANNEL_ID", "test")
    monkeypatch.setattr(liff, "verify_liff_id_token", lambda *_: "Ufixture")
    monkeypatch.setattr(liff, "get_user", lambda uid: {"import_only": True})
    monkeypatch.setattr(liff, "generate_settings_token", lambda uid: "test")
    monkeypatch.setattr(liff, "generate_unbind_token", lambda uid: "test")
    response = app.test_client().post("/linebot/liff/session", json={"action": action, "id_token": "fixture"})
    assert response.status_code == expected
    if expected == 200:
        assert response.json["redirect"] == f"/linebot/{action}?token=test"
    else:
        assert response.json["code"] == "NOT_BOUND"
