"""Small admin-only derivatives. Never fetch a URL supplied by a chat event."""

import logging
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from threading import BoundedSemaphore, Lock
from time import monotonic

from PIL import Image, ImageOps

from modules.platform import store

_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="chat-preview")
_capacity = BoundedSemaphore(6)
_lock = Lock()
_pending = OrderedDict()
logger = logging.getLogger(__name__)


def remember(url, jpeg):
    """Join a locally rendered result to its reply, including R2 uploads."""
    if not url or len(jpeg) > 8 * 1024**2:
        return
    with _lock:
        now = monotonic()
        _pending[url] = (now, jpeg)
        while sum(len(v[1]) for v in _pending.values()) > 16 * 1024**2 or (
            _pending and next(iter(_pending.values()))[0] < now - 180
        ):
            _pending.popitem(last=False)


def take(url):
    with _lock:
        cached = _pending.pop(url, None)
        if cached and monotonic() - cached[0] <= 180:
            return cached[1]


def save(message_id, slot, content):
    if not message_id or not content or slot >= 5:
        return
    try:
        raw = content() if callable(content) else content
        if not raw or len(raw) > 20 * 1024**2:
            return
        with Image.open(BytesIO(raw), formats=("JPEG", "PNG", "WEBP", "GIF")) as image:
            if image.width * image.height > 24000000:
                return
            image.thumbnail((1440, 1440))
            with ImageOps.exif_transpose(image).convert("RGB") as rgb:
                buf = BytesIO()
                rgb.save(buf, format="JPEG", quality=83)
        if buf.tell() <= 1024**2:
            store.change(
                "INSERT INTO channel_previews(message_id,slot,jpeg) VALUES(%s,%s,%s)",
                (message_id, slot, buf.getvalue()),
            )
    except Exception:
        # Includes unsends while a preview was being prepared.
        logger.debug("Chat image preview unavailable")


def enqueue(message_id, slot, source):
    if not message_id or not source or not _capacity.acquire(blocking=False):
        return
    try:
        _pool.submit(save, message_id, slot, source).add_done_callback(lambda _: _capacity.release())
    except RuntimeError:
        _capacity.release()
