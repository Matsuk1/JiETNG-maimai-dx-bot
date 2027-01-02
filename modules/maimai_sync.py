"""SEGA credential verification, shared score sync and admin updates."""

import asyncio
import logging
import re
import time
from datetime import datetime
from uuid import uuid4

import aiohttp

from modules.dbpool_manager import database_cursor
from modules.i18n import DEFAULT_WEB_LANGUAGE
from modules.maimai import jp_access
from modules.maimai.records import get_maimai_info, get_maimai_records, get_recent_records
from modules.maimai.transport import fetch_dom
from modules.maimai_manager import get_aime_candidates, limit_maimai_operation_duration, login_to_maimai
from modules.record_manager import write_record
from modules.user_db import get_user, lock_user, save_user, update_user_fields

logger = logging.getLogger(__name__)


async def fetch_all_aime_candidates(user_id, segaid, password):
    """Keep JP before international cards, tolerating failure of a single region."""
    regions = (("jp", "🇯🇵"), ("intl", "🇺🇳"))
    results = await asyncio.gather(
        *(get_aime_candidates(segaid, password, version) for version, _ in regions),
        return_exceptions=True,
    )
    if "RATE_LIMITED" in results:
        return "RATE_LIMITED"
    if all(result == "MAINTENANCE" for result in results):
        return "MAINTENANCE"

    merged = []
    for (version, label), result in zip(regions, results, strict=True):
        if isinstance(result, jp_access.JPAccessRestricted):
            continue
        if isinstance(result, Exception):
            logger.warning(
                "[Auth] Failed to fetch Aime candidates for %s: %s",
                version,
                type(result).__name__,
            )
        elif result and result != "MAINTENANCE":
            for candidate in result:
                merged.append(dict(candidate, ver=version, version_label=label))
    if not merged and isinstance(results[0], jp_access.JPAccessRestricted):
        raise results[0]
    if not merged and any(isinstance(result, Exception) for result in results):
        raise RuntimeError("Aime service unavailable")
    return merged or None


async def process_sega_credentials(
    user_id,
    segaid,
    password,
    ver="jp",
    language=DEFAULT_WEB_LANGUAGE,
    timezone=9,
    aime=0,
    *,
    revision="legacy",
):
    base = "https://maimaidx-eng.com/maimai-mobile" if ver == "intl" else "https://maimaidx.jp/maimai-mobile"

    cookies = await login_to_maimai(segaid, password, ver=ver, aime=aime)
    if cookies in ("MAINTENANCE", "RATE_LIMITED"):
        return cookies
    if not cookies:
        logger.warning(f"[Auth] ⚠ Login failed for user_id={user_id}")
        return False

    # 验证登录是否成功
    connector = aiohttp.TCPConnector(ssl=False, limit=10)
    timeout = aiohttp.ClientTimeout(total=30, connect=10)
    async with aiohttp.ClientSession(cookies=cookies, connector=connector, timeout=timeout) as session:
        dom = await fetch_dom(session, f"{base}/home/", ver)

        if dom == "MAINTENANCE":
            return "MAINTENANCE"
        if dom is None:
            return False

    jp_access.require_open(ver)
    binding = dict(
        sega_id=segaid, sega_pwd=password, version=ver, aime=aime,
        language=language, timezone=timezone, game_revision=str(uuid4()),
    )
    if not update_user_fields(user_id, binding, revision=revision):
        return "SAVE_FAILED"

    # Both first bind and rebind already have a verified session for this card.
    try:
        result = await sync_maimai_user_data(user_id, ver, verified_session=(binding, cookies))
        if result.get("error") == jp_access.ERROR:
            return "SYNC_RESTRICTED"
        return True if result["success"] else "SYNC_INCOMPLETE"
    except Exception as exc:
        logger.warning("[Sync] Post-bind sync failed (%s)", type(exc).__name__)
        return "SYNC_INCOMPLETE"


@limit_maimai_operation_duration("login and score fetch operation")
async def sync_maimai_user_data(user_id, ver="jp", *, verified_session=None):
    start_time = time.time()
    func_status = {
        "User Info": True,
        "Best Records": True,
        "Recent Records": True,
    }

    def failure(error, message, status_code):
        return {
            "success": False,
            "error": error,
            "message": message,
            "status_code": status_code,
            "user_id": user_id,
            "version": ver,
            "func_status": func_status,
            "elapsed_time": time.time() - start_time,
        }

    def restricted():
        return failure(jp_access.ERROR, jp_access.MESSAGE, 429)

    if jp_access.paused(ver):
        return restricted()
    if verified_session is not None:
        binding, cookies = verified_session
    else:
        binding = get_user(user_id)
        if not binding or 'sega_id' not in binding or 'sega_pwd' not in binding:
            return failure("Account not bound", f"User {user_id} has not bound a SEGA account", 400)
        try:
            cookies = await login_to_maimai(
                binding['sega_id'], binding['sega_pwd'], ver=ver, aime=binding.get('aime', 0)
            )
        except jp_access.JPAccessRestricted:
            return restricted()
    if cookies is None:
        logger.warning(f"[User] ⚠ Login failed: user_id={user_id}")
        return failure("Authentication failed", "Invalid SEGA ID or password.", 401)
    if cookies == "RATE_LIMITED":
        return failure("Rate limited", "The JP login rate limit was reached. Please try again later.", 429)
    if cookies == "MAINTENANCE":
        return failure(
            "Maintenance", "The official website is under maintenance. Please try again later.", 503
        )

    try:
        jp_access.require_open(ver)
        user_info, maimai_records, recent_records = await asyncio.gather(
            get_maimai_info(cookies, ver),
            get_maimai_records(cookies, ver),
            get_recent_records(cookies, ver),
        )
        jp_access.require_open(ver)
    except jp_access.JPAccessRestricted:
        return restricted()

    if "MAINTENANCE" in (user_info, maimai_records, recent_records) or (
        isinstance(user_info, dict) and user_info.get("error") == "MAINTENANCE"
    ):
        return failure(
            "Maintenance", "The official website is under maintenance. Please try again later.", 503
        )

    # An error page can be HTTP 200. Never replace a known-good snapshot
    # with placeholders or publish a mix of old and new score tables.
    profile = user_info if isinstance(user_info, dict) else {}
    name = profile.get("name")
    func_status = {
        "User Info": bool(
            isinstance(name, str) and name.strip() and name.strip() not in {"NAME_ERROR", "ERROR", "N/A"}
            and re.fullmatch(r"[0-9]{1,5}", str(profile.get("rating")))
        ),
        "Best Records": isinstance(maimai_records, list) and bool(maimai_records),
        "Recent Records": isinstance(recent_records, list) and bool(recent_records),
    }
    if not all(func_status.values()):
        logger.warning("[Sync] Incomplete game data: %s", func_status)
        return failure("Data fetch incomplete", "Incomplete data. Previous data was retained.", 502)

    # Network requests run outside the transaction. Lock only during the final
    # binding check and writes so an in-flight sync cannot undo a disconnect.
    from modules.platform.store import remember_rating

    current_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with database_cursor(write=True) as (_, cursor):
        user_data = lock_user(cursor, user_id)
        if not user_data or any(
            user_data.get(key) != binding.get(key) for key in ("game_revision", "sega_id", "version", "aime")
        ):
            return failure("Account changed", "Game account changed during sync.", 409)
        write_record(user_id, maimai_records, cursor=cursor)
        write_record(user_id, recent_records, recent=True, cursor=cursor)
        # Rank badges and titles may be absent. Preserve them on refresh,
        # but never carry another player's decorations across a rebind.
        previous = {} if verified_session is not None else user_data.get("personal_info") or {}
        valid_fields = {
            key: value for key, value in profile.items()
            if value is not None and value not in ("", "ERROR", "NAME_ERROR", "N/A")
        }
        user_data["personal_info"] = {**previous, **valid_fields}
        user_data["last_update"] = current_time
        remember_rating(user_id, profile["rating"], cursor=cursor)
        save_user(user_id, user_data, cursor=cursor, raise_on_error=True)

    elapsed_time = time.time() - start_time
    return {
        "success": True,
        "error": None,
        "message": "Sync completed successfully.",
        "status_code": 200,
        "user_id": user_id,
        "version": ver,
        "username": profile["name"],
        "rating": profile["rating"],
        "last_update": current_time,
        "elapsed_time": elapsed_time,
        "func_status": func_status,
        "best_count": len(maimai_records) if maimai_records else 0,
        "recent_count": len(recent_records) if recent_records else 0,
    }


def admin_update(user_id):
    from modules.event_tracker import track_event
    from modules.user_db import get_user_field

    result = {}
    try:
        result = asyncio.run(sync_maimai_user_data(user_id, get_user_field(user_id, "version") or "jp"))
    finally:
        track_event(
            "sync_task",
            user_id=user_id,
            metadata={"success": bool(result.get("success")), "trigger": "admin"},
        )
