"""Short-lived screenshot references, never image bytes or chat history."""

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
        self._lock = threading.Lock()

    def _trim(self, now):
        while self._entries and next(iter(self._entries.values()))[0] + OCR_WINDOW < now:
            self._entries.popitem(last=False)

    def remember(self, chat, sender, mid, reference, *, sent_at=None):
        with self._lock:
            now = time.monotonic()
            self._trim(now)
            key = (chat, sender)
            old = self._entries.get(key)
            if old and sent_at is not None and old[1] is not None and old[1] >= sent_at:
                return
            self._entries[key] = (now, sent_at, mid, reference)
            self._entries.move_to_end(key)
            if len(self._entries) > 1024:
                self._entries.popitem(last=False)

    def latest(self, chat, sender, *, sent_at=None):
        with self._lock:
            self._trim(time.monotonic())
            item = self._entries.get((chat, sender))
            if item and (sent_at is None or item[1] is None or 0 <= sent_at - item[1] <= OCR_WINDOW):
                return item[3]

    def forget(self, chat, mid):
        with self._lock:
            for key, item in list(self._entries.items()):
                if key[0] == chat and item[2] == mid:
                    del self._entries[key]
