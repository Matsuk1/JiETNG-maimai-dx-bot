"""QQ official Bot API v2. One Gunicorn worker owns the token and dispatch lanes."""

import logging
import os
import re
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from urllib.parse import quote, urlsplit

import requests
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from flask import abort, jsonify, request

from shared.channel_protocol import SCREENSHOT_COMMAND, SCREENSHOT_LIMIT

from .commands import queued_handler
from .recent_images import OCR_WINDOW, RecentImages, is_ocr

log = logging.getLogger(__name__)
API = "https://api.sgroup.qq.com/v2/"
TOKEN_URL = "https://bots.qq.com/app/getAppAccessToken"
EVENTS = ("C2C_MESSAGE_CREATE", "GROUP_AT_MESSAGE_CREATE", "GROUP_MESSAGE_CREATE")
delivery = logging.getLogger("gunicorn.error")
_token_lock = threading.Lock()
_token = ""
_expires = 0
_lock = threading.Lock()
_seen = OrderedDict()
_slots = threading.BoundedSemaphore(128)
_lanes = [ThreadPoolExecutor(max_workers=1, thread_name_prefix=f"qq-{i}") for i in range(8)]


def key():
    secret = os.getenv("QQ_SECRET", "").encode()
    if not secret:
        abort(503)
    return Ed25519PrivateKey.from_private_bytes((secret * 32)[:32])


def token(rejected=None):
    global _token, _expires
    with _token_lock:
        now = time.monotonic()
        if _token and _token != rejected and now < _expires:
            return _token
        r = requests.post(
            TOKEN_URL,
            json={"appId": os.environ["QQ_APP_ID"], "clientSecret": os.environ["QQ_SECRET"]},
            timeout=(3, 10),
            allow_redirects=False,
        )
        r.raise_for_status()
        data = r.json()
        ttl = int(data.get("expires_in", 0))
        if not data.get("access_token") or ttl <= 0:
            raise ValueError("QQ token unavailable")
        _expires = now + ttl - min(60, ttl // 5)
        _token = data["access_token"]
        return _token


def post(path, **payload):
    access = token()
    for attempt in range(2):
        r = requests.post(
            API + path,
            headers={"Authorization": "QQBot " + access, "X-Union-Appid": os.environ["QQ_APP_ID"]},
            json=payload,
            timeout=(3, 12),
            allow_redirects=False,
        )
        if r.status_code == 401 and not attempt:
            access = token(access)
            continue
        r.raise_for_status()
        if not 200 <= r.status_code < 300:
            raise ValueError("Unexpected QQ response")
        result = r.json()
        if not isinstance(result, dict):
            raise ValueError("Unexpected QQ response")
        if result.get("code", 0) not in (0, "0"):
            raise Rejected("QQ operation rejected")
        return result


class Rejected(ValueError):
    """The remote explicitly rejected a message. Do not retry ambiguous timeouts."""


def _try_rich_message(target, **payload):
    """Fall back only on a definite refusal. A timeout can mean delivery succeeded."""
    try:
        post(target + "/messages", **payload)
        return True
    except requests.HTTPError as exc:
        if exc.response is None or exc.response.status_code not in (400, 403, 422):
            raise
    except Rejected:
        pass
    log.info("QQ message type %s rejected", payload["msg_type"])
    return False


def send(target, message_id, reply):
    """Use passive replies only. The upload must not generate a second push."""
    sequence = _send_part(target, message_id, reply, 1)
    if sequence <= 5 and reply.get("following"):
        _send_part(target, message_id, reply["following"], sequence)


def _send_part(target, message_id, reply, sequence):
    text = reply["text"]
    for url in reply["images"][:4]:
        try:
            upload = post(target + "/files", file_type=1, url=url, srv_send_msg=False)
            media = upload["file_info"]
            if not media:
                raise ValueError("No file handle")
        except (requests.RequestException, ValueError, KeyError):
            log.warning("QQ image upload unavailable")
            continue  # The plain representation already contains a fallback URL.
        image = dict(msg_type=7, media={"file_info": media}, msg_id=message_id, msg_seq=sequence)
        # Some QQ endpoints still require a nonempty content field on media replies.
        if not _try_rich_message(target, **image) and not _try_rich_message(target, content=" ", **image):
            continue
        sequence += 1
        text = text.replace(url, "")
    text = text.strip()
    heading = reply.get("heading") or text or "JiETNG"
    if reply.get("buttons") and sequence <= 5 and len(heading) <= 1500:
        heading = re.sub(r"([\\\x60*_\[\]()<>#~|])", r"\\\1", heading)
        keyboard = {"content": {"rows": [{"buttons": row} for row in reply["buttons"]]}}
        if _try_rich_message(
            target,
            msg_type=2,
            msg_id=message_id,
            msg_seq=sequence,
            markdown={"content": heading},
            keyboard=keyboard,
        ):
            return sequence + 1
    for start in range(0, min((6 - sequence) * 1500, len(text)), 1500):
        post(
            target + "/messages",
            content=text[start : start + 1500],
            msg_type=0,
            msg_id=message_id,
            msg_seq=sequence,
        )
        sequence += 1
    return sequence


IMAGE_HOSTS = {
    "multimedia.nt.qq.com.cn",
    "multimedia.nt.qq.com",
    "gchat.qpic.cn",
    "c2cpicdw.qpic.cn",
    "gchat.qpic.com",
    "qpic.cn",
}
IMAGE_LIMIT = SCREENSHOT_LIMIT
_recent_images = OrderedDict()
_screenshots = RecentImages()
_QUOTE_TTL = 180
_IMAGE_COMMAND = re.compile(SCREENSHOT_COMMAND, re.I)


class AttachmentError(ValueError):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def download_image(url):
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.netloc.lower() not in IMAGE_HOSTS:
        raise ValueError("Unsupported QQ attachment")
    with requests.get(url, stream=True, timeout=(3, 8), allow_redirects=False) as response:
        mime = response.headers.get("Content-Type", "").partition(";")[0].lower()
        if response.status_code in (403, 404, 410):
            raise AttachmentError("unavailable")
        if response.status_code == 413:
            raise AttachmentError("too_large")
        if response.status_code != 200:
            raise AttachmentError("download")
        if mime not in {"image/png", "image/jpeg", "image/webp", "application/octet-stream"}:
            raise AttachmentError("invalid")
        if int(response.headers.get("Content-Length", 0)) > IMAGE_LIMIT:
            raise AttachmentError("too_large")
        data = bytearray()
        deadline = time.monotonic() + 12
        for chunk in response.iter_content(65536):
            if time.monotonic() > deadline:
                raise AttachmentError("download")
            if len(data) + len(chunk) > IMAGE_LIMIT:
                raise AttachmentError("too_large")
            data.extend(chunk)
        if not data:
            raise AttachmentError("download")
        return bytes(data)


def normalize_screenshot(command):
    return re.sub(r"^(ocr)\s+-flex$", r"\1 -details", command, flags=re.I)


def event_time(data):
    value = data.get("timestamp")
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value).timestamp()
        except (ValueError, OSError, OverflowError):
            pass
    return None


def attachment(d, identity, mid, command):
    """Store only short-lived references supplied by signed events, scoped to sender and chat."""
    command = normalize_screenshot(command)
    files = d.get("attachments")
    ref = d.get("message_reference")
    quoted = ref.get("message_id") if isinstance(ref, dict) else None
    with _lock:
        now = time.monotonic()
        while _recent_images and next(iter(_recent_images.values()))[0] <= now:
            _recent_images.popitem(last=False)
        for item in files if isinstance(files, list) else ():
            if not isinstance(item, dict) or not str(item.get("content_type")).startswith("image/"):
                continue
            url = item.get("url")
            if not isinstance(url, str) or not 1 <= len(url) <= 8192:
                continue
            if url.startswith("//"):
                url = "https:" + url
            key = (*identity, mid)
            if key in _recent_images:
                return _recent_images[key][1] if not command or _IMAGE_COMMAND.fullmatch(command) else None
            _recent_images[key] = (now + _QUOTE_TTL, url, event_time(d))
            _recent_images.move_to_end(key)
            if len(_recent_images) > 128:
                _recent_images.popitem(last=False)
            return url if not command or _IMAGE_COMMAND.fullmatch(command) else None
        if isinstance(quoted, str) and _IMAGE_COMMAND.fullmatch(command):
            return _recent_images.get((*identity, quoted), (0, None))[1]
        # Explicit replies retain their existing three-minute window.
        if not ref and not files and is_ocr(command):
            sent_at = event_time(d)
            for key, (expiry, url, when) in reversed(_recent_images.items()):
                if now - (expiry - _QUOTE_TTL) > OCR_WINDOW:
                    break
                if key[:-1] == identity and (when is None or sent_at is None or 0 <= sent_at - when <= OCR_WINDOW):
                    return url
    return None


def process(call, event, private):
    subject, chat, mid, text, display, *metadata = event
    extras = dict(metadata[0]) if metadata else {}
    target = ("users/" if private else "groups/") + quote(chat, safe="")
    started = time.monotonic()
    scope = "private" if private else ("at" if extras.get("mentioned", True) else "group")
    try:
        url = extras.pop("attachment", None)
        if url:
            try:
                extras["image"] = download_image(url)
            except AttachmentError as exc:
                extras["image_error"] = exc.reason
            except (ValueError, requests.RequestException):
                extras["image_error"] = "download"
        reply = call(
            "qq", subject, text, private, None if private else chat, display, message_id=mid, **extras
        )
        if reply.get("text") or reply.get("images") or reply.get("buttons"):
            send(target, mid, reply)
            delivery.info("QQ reply scope=%s images=%d elapsed=%.3fs",
                          scope, len(reply.get("images", [])), time.monotonic() - started)
    except Exception as exc:
        # Exception strings can include request URLs, openids and login links.
        status = getattr(getattr(exc, "response", None), "status_code", None)
        log.warning("QQ delivery failed: %s status=%s scope=%s", type(exc).__name__, status, scope)
    finally:
        _slots.release()


def enqueue(call, event, private, *, sent_at=None):
    subject, chat, mid, text, display, *meta = event
    ident = (private, chat, mid)
    with _lock:
        now = time.monotonic()
        while _seen and next(iter(_seen.values())) <= now:
            _seen.popitem(last=False)
        if ident in _seen:
            return True
        if len(_seen) >= 10000 or not _slots.acquire(blocking=False):
            return False
        room = (private, chat)
        if meta and "attachment" in meta[0]:
            if not text:
                pending = _screenshots.remember(room, subject, mid, mid, sent_at=sent_at)
                if not pending and meta[0].get("mentioned") is False:
                    # Remember the reference for a subsequent OCR command, without
                    # downloading or recognizing unrelated group photos.
                    event = (subject, chat, mid, "[image]", display, {"mentioned": False, "media": "image"})
                else:
                    event = (subject, chat, mid, pending or "ocr", display, *meta)
            elif is_ocr(text):
                _screenshots.cancel(room, subject)
        elif meta and "image_error" in meta[0]:
            _screenshots.cancel(room, subject)
        elif is_ocr(text):
            _screenshots.wait_for_image(room, subject, mid, text, sent_at=sent_at)
        try:
            _lanes[hash(chat) % len(_lanes)].submit(queued_handler(process, _slots, sent_at), call, event, private)
        except RuntimeError:
            _slots.release()
            return False
        _seen[ident] = now + 600
        return True


def webhook(call):
    app_id = os.getenv("QQ_APP_ID")
    if not app_id or len(os.getenv("CHANNEL_KEY", "")) < 32:
        abort(503)
    if request.headers.get("X-Bot-Appid", app_id) != app_id:
        abort(401)
    raw = request.get_data()
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        abort(400)
    signing_key = key()
    d = data.get("d")
    if data.get("op") == 13:
        if not isinstance(d, dict):
            abort(400)
        challenge = d.get("plain_token")
        stamp = str(d.get("event_ts", ""))
        if (
            not re.fullmatch(r"[0-9]{1,16}", stamp)
            or not isinstance(challenge, str)
            or not re.fullmatch(r"[a-zA-Z0-9_+=/-]{1,256}", challenge)
        ):
            abort(400)
        sig = signing_key.sign((stamp + challenge).encode())
        return jsonify(plain_token=challenge, signature=sig.hex())

    stamp = request.headers.get("X-Signature-Timestamp", "")
    try:
        if not re.fullmatch(r"[0-9]{1,12}", stamp) or abs(time.time() - int(stamp)) > 300:
            abort(401)
        signing_key.public_key().verify(
            bytes.fromhex(request.headers.get("X-Signature-Ed25519", "")), stamp.encode() + raw
        )
    except (InvalidSignature, ValueError):
        abort(401)
    if data.get("op") == 0 and data.get("t") in EVENTS:
        if not isinstance(d, dict) or not isinstance(d.get("author"), dict):
            abort(400)
        private = data["t"] == "C2C_MESSAGE_CREATE"
        author = d["author"]
        if author.get("bot"):
            return jsonify(op=12, d=0)
        subject = author.get("user_openid" if private else "member_openid")
        chat = subject if private else d.get("group_openid")
        mid = d.get("id")
        for value in (subject, chat, mid):
            if not isinstance(value, str) or not 1 <= len(value) <= 191 or not value.isprintable():
                abort(400)
        if not re.fullmatch(r"[\w-]+", chat) or not re.fullmatch(r"[\w-]+", subject):
            abort(400)
        content = d.get("content", "")
        if not isinstance(content, str):
            abort(400)
        full_group = data["t"] == "GROUP_MESSAGE_CREATE"
        mentions = d.get("mentions")
        if not isinstance(mentions, list):
            mentions = []
        extras = {}
        if full_group:
            # QQ uses the bot's group-specific openid, not the application ID.
            own = [m for m in mentions if isinstance(m, dict) and m.get("is_you") is True]
            extras["mentioned"] = bool(own)
            for mention in own:
                ident = mention.get("member_openid") or mention.get("id")
                if isinstance(ident, str) and ident:
                    content = re.sub(r"<@!?" + re.escape(ident) + ">", " ", content)
        elif not private:
            content = re.sub(r"^\s*<@!?[\w-]+>\s*", "", content)
        text = content.strip()
        display = dict(
            sender=author.get("member_nickname") or author.get("username"),
            avatar=author.get("avatar"),
            title=d.get("group_name"),
            picture=d.get("group_avatar"),
        )
        image = attachment(d, (private, chat, subject), mid, text.lstrip("/").strip())
        if image:
            extras["attachment"] = image
        elif is_ocr(text) and isinstance(d.get("message_reference"), dict) and d["message_reference"].get("message_id"):
            extras["image_error"] = "unavailable"
        elif full_group and not text and d.get("attachments"):
            text = "[attachment]"
            extras["media"] = "attachment"
        if not private and not image and (not full_group or not text.startswith("<@")):
            targets = {
                m["member_openid"]
                for m in mentions
                if isinstance(m, dict)
                and not m.get("bot")
                and not m.get("is_you")
                and m.get("scope") != "all"
                and isinstance(m.get("member_openid"), str)
                and re.fullmatch(r"[\w-]{1,191}", m["member_openid"])
            }
            if len(targets) == 1:
                extra = targets.pop()
                if re.search(r"<@!?" + re.escape(extra) + ">", text):
                    extras["target"] = extra
                    text = re.sub(r"<@!?" + re.escape(extra) + ">", "", text).strip()
        event = (subject, chat, mid, text, display)
        if not private and text.lower().lstrip("/").strip() in ("b50", "best50", "status"):
            delivery.info("QQ ingress type=%s mentioned=%s command=%s",
                          data["t"], extras.get("mentioned", True), text.lower().lstrip("/").strip())
        timing = dict(sent_at=event_time(d)) if image or is_ocr(text) else {}
        if (text or image) and len(text) <= 5000 and not enqueue(
            call, (*event, extras) if extras else event, private, **timing
        ):
            abort(503)
    return jsonify(op=12, d=0)
