"""Pair a screenshot with an OCR request in either order, scoped to one sender and chat."""

import re
import threading
import time
from collections import OrderedDict

OCR_WINDOW = 30


def is_ocr(text):
    return bool(re.fullmatch(r"/?ocr(?:\s+-(?:details|flex))?", text.strip(), re.I))


class RecentImages:
    def __init__(self):
        self._entries = OrderedDict()
        self._pending = OrderedDict()
        self._lock = threading.Lock()

    def _trim(self, now):
        for cache in (self._entries, self._pending):
            while cache and next(iter(cache.values()))[0] + OCR_WINDOW < now:
                cache.popitem(last=False)

    @staticmethod
    def _matches(item, sent_at):
        return item and (sent_at is None or item[1] is None or 0 <= sent_at - item[1] <= OCR_WINDOW)

    def wait_for_image(self, chat, sender, mid, request, *, sent_at=None):
        with self._lock:
            now = time.monotonic()
            self._trim(now)
            key = (chat, sender)
            self._pending[key] = (now, sent_at, mid, request)
            self._pending.move_to_end(key)
            if len(self._pending) > 1024:
                self._pending.popitem(last=False)

    def cancel(self, chat, sender):
        with self._lock:
            self._pending.pop((chat, sender), None)

    def remember(self, chat, sender, mid, reference, *, sent_at=None, match=True):
        with self._lock:
            now = time.monotonic()
            self._trim(now)
            key = (chat, sender)
            old = self._entries.get(key)
            if old and (old[2] == mid or (sent_at is not None and old[1] is not None and old[1] > sent_at)):
                return
            self._entries[key] = (now, sent_at, mid, reference)
            self._entries.move_to_end(key)
            if len(self._entries) > 1024:
                self._entries.popitem(last=False)
            if match and self._matches(self._pending.get(key), sent_at):
                return self._pending.pop(key)[3]

    def latest(self, chat, sender, *, sent_at=None):
        with self._lock:
            self._trim(time.monotonic())
            item = self._entries.get((chat, sender))
            if self._matches(item, sent_at):
                return item[3]

    def forget(self, chat, mid):
        with self._lock:
            for cache in (self._entries, self._pending):
                for key, item in list(cache.items()):
                    if key[0] == chat and item[2] == mid:
                        del cache[key]
