"""Private channel protocol. Clients poll only for operations queued by the core."""

import json
import os
import time
from contextlib import contextmanager
from contextvars import ContextVar

import requests

from shared.channel_protocol import (
    CHAT_COMMANDS,
    COMMAND_START_WINDOW,
    EVENT_TIME_HEADER,
    RANK_COMMANDS,
    SONG_ID_PATTERN,
    chat_command,
)

_event_time = ContextVar("event_time", default=None)


@contextmanager
def event_context(timestamp):
    token = _event_time.set(timestamp)
    try:
        yield
    finally:
        _event_time.reset(token)


def event_headers():
    stamp = _event_time.get()
    return {EVENT_TIME_HEADER: str(stamp if stamp is not None else time.time())}


def queued_handler(handler, slots, sent_at=None):
    """Preserve ingress time across a serial lane, including while the core restarts."""
    received = time.time()
    timestamp = min(received, sent_at) if sent_at is not None else received

    def run(*args):
        if time.time() - timestamp >= COMMAND_START_WINDOW:
            slots.release()
            return
        with event_context(timestamp):
            handler(*args)  # Owns the slot once invoked.

    return run


HELP_NAMES = {name: key for name, key, *_ in CHAT_COMMANDS}
HELP_NAMES.update({name: "b_records" for names in RANK_COMMANDS for name in names})
HELP_NAMES.update(help="help_index", artist="search_by_artist", designer="search_by_designer",
                  bpm="search_by_bpm", rank="ranking", calc="calc_notes",
                  **{"friend-rcd": "friend_rcd"})


def execute(call, provider, *, on_accepted=None, **payload):
    prefix = "channels/" + provider
    response = call(prefix + "/commands", **payload)
    if payload.get("image") and response.status_code in (413, 415):
        result = response.json()
        if result.get("messages"):
            return result
    if on_accepted and (response.status_code == 202 or
                        (response.status_code == 200 and response.json().get("messages"))):
        on_accepted()
    deadline = time.monotonic() + 150
    while response.status_code == 202:
        if time.monotonic() > deadline:
            raise requests.Timeout("Command result expired")
        response = call(prefix + "/result", subject=payload["subject"], job=response.json()["job"])
    response.raise_for_status()
    return response.json()


def core(route, *, image=None, **data):
    headers = {"Authorization": "Bearer " + os.environ["CHANNEL_KEY"], **event_headers()}
    body = {"json": data} if image is None else {
        "files": {"image": ("score", image, "application/octet-stream")},
        "data": {"request": json.dumps(data)},
    }
    return requests.post(
        os.environ["CORE_URL"] + "/internal/v3/" + route,
        headers=headers,
        **body,
        timeout=(3, 125),
        allow_redirects=False,
    )


def parse_action(value):
    """Decode button values and plain chat shortcuts into the same typed operation."""
    import re
    from urllib.parse import parse_qs

    value = value.strip()
    if match := re.fullmatch(r"help\s+([a-z0-9_-]+)", value, re.I):
        topic = match[1].lower()
        return dict(name="help", topic=HELP_NAMES.get(chat_command(topic), topic))
    if match := re.fullmatch(
        rf"(search-song|calc-song|search-record)\s+({SONG_ID_PATTERN})(?:&id_use=([^&\s]+))?", value, re.I
    ):
        name = {"search-song": "song", "search-record": "record", "calc-song": "calculate"}[match[1].lower()]
        result = dict(name=name, song_id=match[2])
        if match[3]:
            result["target_profile"] = match[3]
        return result
    if match := re.fullmatch(r"vote\s+([a-zA-Z0-9_-]{1,80})\s+(support|oppose)", value, re.I):
        return dict(name="vote", notice_id=match[1], vote=match[2].lower())
    if value.startswith("action=vote_notice&"):
        params = parse_qs(value)
        return dict(name="vote", notice_id=params.get("notice_id", [""])[0], vote=params.get("vote", [""])[0])
    return None
