"""One-shot result slots. A command never sees any platform message or reply token."""

import secrets
import threading
import time
from dataclasses import dataclass, field

from modules.messages.results import notice
from modules.notice_manager import get_latest_published_notice
from modules.user_db import user_exists
from modules.user_manager import has_user_read_notice, record_notice_read


@dataclass
class Reply:
    provider: str
    subject: str
    language: str
    client: object
    scope: str = "user"
    queued: bool = False
    messages: list = field(default_factory=list)
    ready: threading.Event = field(default_factory=threading.Event)
    expires: float = field(default_factory=lambda: time.monotonic() + 160)
    lock: threading.Lock = field(default_factory=threading.Lock)
    notice_read: tuple | None = None
    chat_event: tuple | None = None
    start_by: float | None = None
    discarded: bool = False

    def discard(self):
        with self.lock:
            self.discarded = True
            self.ready.set()

    def take(self):
        if self.discarded:
            return dict(language=self.language, messages=[], suppressed=True)
        if self.chat_event:
            from modules.platform.control import outgoing
            outgoing(self.provider,*self.chat_event,self.messages)
            self.chat_event = None
        if self.notice_read:
            record_notice_read(*self.notice_read)
        return dict(language=self.language, messages=self.messages)


_pending = {}
_guard = threading.Lock()


def register(reply):
    with _guard:
        now = time.monotonic()
        for token in [k for k, v in _pending.items() if v.expires <= now]:
            del _pending[token]
        if len(_pending) >= 256:
            return None
        token = secrets.token_urlsafe(32)
        _pending[token] = reply
        return token


def collect(token, provider, subject, wait=0):
    with _guard:
        slot = _pending.get(token)
        if not slot or (provider, subject) != (slot.provider, slot.subject):
            return None
    slot.ready.wait(wait)
    with _guard:
        if _pending.get(token) is not slot:
            return None
        if slot.expires <= time.monotonic():
            del _pending[token]
            return None
        if not slot.ready.is_set():
            return {"job": token}
        del _pending[token]
    return slot.take()


def smart_reply(user_id, reply_token, messages, addition=True, source_type="user"):
    slot = reply_token
    items = list(messages) if isinstance(messages, list) else [messages]
    private = slot.scope == "user" and source_type == "user" and user_id and not user_id.startswith("guest:")
    with slot.lock:
        if slot.ready.is_set():
            return
        if addition and private and user_exists(user_id):
            latest = get_latest_published_notice()
            if latest and not has_user_read_notice(user_id, latest["id"]):
                items.append(notice(latest))
                slot.notice_read = (user_id, latest["id"])
        slot.messages = items
        slot.ready.set()
