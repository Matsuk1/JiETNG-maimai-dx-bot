"""Shared JP request gate. Only a caller's normal login can probe for recovery."""

import fcntl
import logging
import os
import re
import time
from contextlib import contextmanager
from html import unescape
from pathlib import Path

logger = logging.getLogger(__name__)
STATE = Path("data/jp-access-until")
PAUSE_SECONDS = 15 * 60
PROBE_SECONDS = 60  # Longer than the login deadline, including a cancelled probe.
ERROR = "JP access restricted"
MESSAGE = "日服访问受限，已暂停更新。请稍后再试。"
_CODE = re.compile(r"エラーコード\s*[:：]?\s*200001(?!\d)")


class JPAccessRestricted(Exception):
    def __init__(self):
        super().__init__(MESSAGE)


@contextmanager
def _locked():
    # Only state transitions take a lock. Never hold it over the network.
    STATE.parent.mkdir(parents=True, exist_ok=True)
    with STATE.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _deadline():
    try:
        return float(STATE.read_text(encoding="ascii"))
    except FileNotFoundError:
        return 0.0


def _save(until):
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(str(until), encoding="ascii")
    os.replace(tmp, STATE)


def pause():
    with _locked():
        _save(time.time() + PAUSE_SECONDS)
    logger.warning("[Maimai] JP access restricted (200001), updates paused for %ss", PAUSE_SECONDS)


def check_page(html):
    if "200001" in (html or "") and _CODE.search(unescape(re.sub(r"<[^>]+>", "", html))):
        pause()
        raise JPAccessRestricted()


def paused(region="jp"):
    """A new login may try again after the deadline. Existing sessions cannot."""
    return region == "jp" and _deadline() > time.time()


def require_open(region="jp", *, lease=None):
    if region != "jp":
        return
    if lease is not None:
        if _deadline() != lease:
            raise JPAccessRestricted()
    elif STATE.exists():
        raise JPAccessRestricted()


def begin_login():
    if not STATE.exists():
        return None
    with _locked():
        until = _deadline()
        if not until:
            return None
        now = time.time()
        if until > now:
            raise JPAccessRestricted()
        # A failed probe cannot cause an immediate burst of fresh sessions.
        lease = now + PROBE_SECONDS
        _save(lease)
        return lease


def confirm_login(lease):
    if lease is not None:
        with _locked():
            # A late success must not override a new 200001 from another request.
            if _deadline() == lease:
                STATE.unlink()
                logger.info("[Maimai] JP access recovered, updates resumed")
    require_open()
