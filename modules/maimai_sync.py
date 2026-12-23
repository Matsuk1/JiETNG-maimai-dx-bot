"""SEGA credential verification, shared score sync and LINE update results."""

import asyncio
import logging
import time
from datetime import datetime

import aiohttp

from modules.i18n import DEFAULT_WEB_LANGUAGE
from modules.image_orchestrator import generate_records, login_rate_limit_message
from modules.maimai.records import get_maimai_info, get_maimai_records, get_recent_records
from modules.maimai.transport import fetch_dom
from modules.maimai_manager import get_aime_candidates, limit_maimai_operation_duration, login_to_maimai
from modules.messages.profiles import generate_update_result_flex
from modules.messages.text import maintenance_error, segaid_error
from modules.record_manager import write_record
from modules.user_db import get_user
from modules.user_manager import edit_user_value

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
        if isinstance(result, Exception):
            logger.warning(
                "[Auth] Failed to fetch Aime candidates for %s: user_id=%s, error=%s",
                version,
                user_id,
                result,
            )
        elif result and result != "MAINTENANCE":
            for candidate in result:
                merged.append(dict(candidate, ver=version, version_label=label))
    return merged or None


async def process_sega_credentials(
    user_id,
    segaid,
    password,
    ver="jp",
    language=DEFAULT_WEB_LANGUAGE,
    timezone=9,
    aime=0,
    rebind=False,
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

    edit_user_value(user_id, 'sega_id', segaid)
    edit_user_value(user_id, 'sega_pwd', password)
    edit_user_value(user_id, 'version', ver)
    edit_user_value(user_id, 'aime', aime)
    edit_user_value(user_id, 'language', language)
    edit_user_value(user_id, 'timezone', timezone)

    return True


@limit_maimai_operation_duration("login and score fetch operation")
async def sync_maimai_user_data(user_id, ver="jp"):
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

    _udata = get_user(user_id)
    if not _udata or 'sega_id' not in _udata or 'sega_pwd' not in _udata:
        return failure("Account not bound", f"User {user_id} has not bound a SEGA account", 400)

    sega_id = _udata.get('sega_id')
    sega_pwd = _udata.get('sega_pwd')
    aime = _udata.get('aime', 0)

    cookies = await login_to_maimai(sega_id, sega_pwd, ver=ver, aime=aime)
    if cookies is None:
        logger.warning(f"[User] ⚠ Login failed: user_id={user_id}")
        return failure("Authentication failed", "Invalid SEGA ID or password.", 401)
    if cookies == "RATE_LIMITED":
        return failure("Rate limited", "The JP login rate limit was reached. Please try again later.", 429)
    if cookies == "MAINTENANCE":
        return failure(
            "Maintenance", "The official website is under maintenance. Please try again later.", 503
        )

    user_info, maimai_records, recent_records = await asyncio.gather(
        get_maimai_info(cookies, ver),
        get_maimai_records(cookies, ver),
        get_recent_records(cookies, ver),
    )

    if user_info == "MAINTENANCE" or maimai_records == "MAINTENANCE" or recent_records == "MAINTENANCE":
        return failure(
            "Maintenance", "The official website is under maintenance. Please try again later.", 503
        )

    if not user_info or not maimai_records or not recent_records:
        logger.warning(
            f"[User] ⚠ Data fetch incomplete: user_id={user_id}, user_info={bool(user_info)}, records={bool(maimai_records)}, recent={bool(recent_records)}"
        )

    error = False

    if user_info and user_info['rating'] != "ERROR":
        edit_user_value(user_id, "personal_info", user_info)
    else:
        func_status["User Info"] = False
        error = True

    if maimai_records:
        write_record(user_id, maimai_records)
    else:
        func_status["Best Records"] = False
        error = True

    if recent_records:
        write_record(user_id, recent_records, recent=True)
    else:
        func_status["Recent Records"] = False
        error = True

    # 计算耗时
    elapsed_time = time.time() - start_time

    current_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    if not error:
        edit_user_value(user_id, "last_update", current_time)

    user_data = get_user(user_id) or {}
    username = user_data.get('personal_info', {}).get('name', 'N/A')
    rating = user_data.get('personal_info', {}).get('rating', 'N/A')

    return {
        "success": not error,
        "error": None if not error else "Data fetch incomplete",
        "message": "Sync completed successfully." if not error else "Sync completed with incomplete data.",
        "status_code": 200 if not error else 502,
        "user_id": user_id,
        "version": ver,
        "username": username,
        "rating": rating,
        "last_update": current_time if not error else user_data.get("last_update"),
        "elapsed_time": elapsed_time,
        "func_status": func_status,
        "best_count": len(maimai_records) if maimai_records else 0,
        "recent_count": len(recent_records) if recent_records else 0,
    }


async def maimai_update(user_id, ver="jp"):
    previous_rating = ((get_user(user_id) or {}).get("personal_info") or {}).get("rating")
    result = await sync_maimai_user_data(user_id, ver)

    if result.get("error") == "Account not bound" or result.get("error") == "Authentication failed":
        return segaid_error(user_id)
    if result.get("error") == "Rate limited":
        return login_rate_limit_message(user_id)
    if result.get("error") == "Maintenance":
        return maintenance_error(user_id)

    extra_messages = []

    if (
        result.get("func_status", {}).get("Best Records")
        and result.get("func_status", {}).get("User Info")
        and result.get("rating") is not None
        and str(result["rating"]) != str(previous_rating)
    ):
        b50_message = await generate_records(user_id, user_id, ver=ver)
        if b50_message is not None:
            extra_messages.append(b50_message)

    messages = [
        generate_update_result_flex(
            user_id=user_id,
            update_time=result.get("last_update") or datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            elapsed_time=result.get("elapsed_time", 0),
            func_status=result.get("func_status", {}),
            success=bool(result.get("success")),
        )
    ]

    messages.extend(extra_messages)

    return messages
