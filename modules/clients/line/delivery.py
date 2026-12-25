"""Authenticated callbacks to the local LINE process. No provider tokens in this process."""

import os

import requests


def enabled():
    return bool(os.getenv("JIETNG_LINE_GATEWAY_URL") and len(os.getenv("JIETNG_LINE_KEY", "")) >= 32)


def request_delivery(operation, *, stream=False, **fields):
    if not enabled():
        raise RuntimeError("LINE delivery is disabled")
    return requests.post(
        os.environ["JIETNG_LINE_GATEWAY_URL"].rstrip("/") + "/internal/line/" + operation,
        headers={"Authorization": "Bearer " + os.environ["JIETNG_LINE_KEY"]},
        json=fields,
        stream=stream,
        timeout=(3, 40 if stream else 18),
        allow_redirects=False,
    )


def deliver(operation, **fields):
    with request_delivery(operation, **fields) as response:
        response.raise_for_status()
        if response.status_code == 200:
            return response.json()
