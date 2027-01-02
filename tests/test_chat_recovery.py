"""Regression coverage for the friend-history OOM and stale gateway backlog."""

import logging
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from flask import Flask

from gateways import commands, line, qq
from modules import image_orchestrator, task_runtime
from modules.commands import web_tasks
from modules.images import records, renderer, skins
from modules.messages.replies import Reply
from modules.platform import channels
from modules.platform import commands as api
from modules.record_selector import select_records
from shared.channel_protocol import COMMAND_START_WINDOW, EVENT_TIME_HEADER, chat_command


@pytest.mark.parametrize("kind", ["r50", "rct50"])
def test_no_friend_recent_before_network_or_render(monkeypatch, kind):
    def forbidden(*args, **kwargs):
        pytest.fail("must not fetch or render the full friend catalog")

    monkeypatch.setattr(image_orchestrator, "get_user", forbidden)
    monkeypatch.setattr(image_orchestrator, "generate_records_picture", forbidden)
    monkeypatch.setattr(image_orchestrator, "get_multilingual_text", lambda catalog, uid: catalog["zh"])
    monkeypatch.setattr(skins, "user_skin", lambda uid: "origin")
    monkeypatch.setattr(web_tasks, "track_event", Mock())
    send = Mock()
    monkeypatch.setattr(web_tasks, "smart_reply", send)
    ctx = SimpleNamespace(
        text=chat_command(f"fr 12345654321 {kind}"),
        source_type="user",
        user_id="user",
        mai_ver="jp",
        reply_token="token",
    )
    web_tasks.async_generate_friend_record_task(ctx)
    result = send.call_args.args[2]
    assert result["type"] == "text" and "b50" in result["text"]


def test_limit_records_before_embedding_assets(monkeypatch):
    rows = [dict(new_song=False, version="UNKNOWN", i=i) for i in range(5000)]
    assert select_records(rows, "rct50")[0] == rows[:50]
    assert select_records(rows, "unknown", "-pg 2")[0] == rows[50:100]
    thumbnail = Mock()
    monkeypatch.setattr(records, "thumbnail_html", thumbnail)
    with pytest.raises(ValueError, match="Too many"):
        records.generate_records_picture(rows)
    thumbnail.assert_not_called()


@pytest.mark.parametrize("gateway", [line, qq])
def test_lane_discards_backlog_without_submitting_and_releases_slot(monkeypatch, gateway):
    pool, process = Mock(), Mock()
    slots = threading.BoundedSemaphore(1)
    monkeypatch.setattr(gateway, "_slots", slots)
    monkeypatch.setattr(gateway, "_lanes", [pool])
    monkeypatch.setattr(gateway, "process", process)
    now = time.time()
    monkeypatch.setattr(commands.time, "time", lambda: now)
    if gateway is line:
        assert line.enqueue({"type": "postback", "source": {"userId": "u"}})
    else:
        assert qq.enqueue(Mock(), ("u", "u", "stale-test", "sync", {}), True)
    handler, *args = pool.submit.call_args.args
    now += COMMAND_START_WINDOW
    handler(*args)
    process.assert_not_called()
    assert slots.acquire(blocking=False)


def test_event_timestamp_survives_lane_and_does_not_leak(monkeypatch):
    post = Mock()
    monkeypatch.setenv("CHANNEL_KEY", "test")
    monkeypatch.setenv("CORE_URL", "http://localhost")
    monkeypatch.setattr(commands.requests, "post", post)
    stamp = time.time() - 2
    commands.queued_handler(commands.core, Mock(), stamp)("channels/line")
    assert post.call_args.kwargs["headers"][EVENT_TIME_HEADER] == str(stamp)
    commands.core("channels/line")
    assert float(post.call_args.kwargs["headers"][EVENT_TIME_HEADER]) > stamp


@pytest.mark.parametrize("url", ["/internal/v3/channels/line", "/internal/v3/channels/qq/commands"])
def test_pre_restart_commands_are_suppressed_before_dispatch(monkeypatch, url):
    app = Flask(__name__)
    app.register_blueprint(channels.channels)
    app.register_blueprint(api.api)
    monkeypatch.setattr(channels, "authorized", lambda provider: True)
    monkeypatch.setattr(api, "authorized", lambda provider: True)
    now = time.time()
    monkeypatch.setattr(channels, "_STARTED_AT", now - 1)
    client = app.test_client()
    old = client.post(url, headers={EVENT_TIME_HEADER: str(now - 2)}, json={})
    assert old.status_code == 200 and old.json == {"suppressed": True, "messages": []}
    assert client.post(url, headers={EVENT_TIME_HEADER: str(now)}, json={}).status_code == 400


@pytest.mark.parametrize("capacity", [0, 1])
def test_core_skips_expired_queue_entry_without_replaying_or_leaking_slot(capacity):
    reply = Reply("line", "test", "zh", None, start_by=time.monotonic() - 1)
    ctx = SimpleNamespace(user_id="test", source_type="user", reply_token=reply)
    slots = threading.BoundedSemaphore(capacity)
    handler = Mock()
    outcome = task_runtime.execute_task(
        handler, (ctx,), slots, tracking={}, tracking_lock=threading.Lock(), logger=logging.getLogger("test")
    )
    assert outcome.status == "discarded" and reply.ready.is_set() and reply.take()["suppressed"]
    handler.assert_not_called()
    assert slots.acquire(blocking=False) == bool(capacity)


def test_stuck_renderer_bounds_wait_and_does_not_render_cancelled_jobs(monkeypatch):
    renderer.shutdown_renderer()
    release = threading.Event()
    started = threading.Event()

    def block(*args):
        started.set()
        release.wait(2)
        return b"ignored"

    screenshot = Mock(side_effect=block)
    monkeypatch.setattr(renderer, "_screenshot", screenshot)
    monkeypatch.setattr(renderer, "REQUEST_TIMEOUT", 0.1)
    try:
        for _ in range(2):
            with pytest.raises(TimeoutError):
                renderer.render_html("", 1, 1)
        assert started.is_set()
    finally:
        release.set()
        renderer.shutdown_renderer()
    assert screenshot.call_count == 1
