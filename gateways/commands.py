"""Private channel protocol. Clients poll only for operations queued by the core."""

import json
import os
import time

import requests

from shared.channel_protocol import SONG_ID_PATTERN


def execute(call, provider, **payload):
    prefix = "channels/" + provider
    response = call(prefix + "/commands", **payload)
    deadline = time.monotonic() + 150
    while response.status_code == 202:
        if time.monotonic() > deadline:
            raise requests.Timeout("Command result expired")
        response = call(prefix + "/result", subject=payload["subject"], job=response.json()["job"])
    response.raise_for_status()
    return response.json()


def core(route, *, image=None, **data):
    body = {"json": data} if image is None else {
        "files": {"image": ("score", image, "application/octet-stream")},
        "data": {"request": json.dumps(data)},
    }
    return requests.post(
        os.environ["CORE_URL"] + "/internal/v3/" + route,
        headers={"Authorization": "Bearer " + os.environ["CHANNEL_KEY"]},
        **body,
        timeout=(3, 125),
        allow_redirects=False,
    )


def parse_action(value):
    """Decode button values and plain chat shortcuts into the same typed operation."""
    import re
    from urllib.parse import parse_qs

    value = value.strip()
    if match := re.fullmatch(r"help\s+([a-z0-9_]+)", value, re.I):
        return dict(name="help", topic=match[1].lower())
    if match := re.fullmatch(
        rf"(search-song|calc-song|search-record)\s+({SONG_ID_PATTERN})(?:&id_use=([^&\s]+))?", value, re.I
    ):
        name = {"search-song": "song", "search-record": "record", "calc-song": "calculate"}[match[1].lower()]
        result = dict(name=name, song_id=match[2])
        if match[3]:
            result["target_profile"] = match[3]
        return result
    if value.startswith("action=vote_notice&"):
        params = parse_qs(value)
        return dict(name="vote", notice_id=params.get("notice_id", [""])[0], vote=params.get("vote", [""])[0])
    return None
