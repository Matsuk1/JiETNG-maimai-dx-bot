"""SEGA authentication, Aime selection and request deadlines."""

import asyncio
import logging
import os
import re
from contextlib import asynccontextmanager
from functools import wraps

from lxml import etree

from modules.maimai import jp_access
from modules.maimai.records import get_maimai_info
from modules.maimai.transport import (
    MaimaiServiceTimeout,
    _connection_indicates_maintenance,
    _create_session,
    _get_random_user_agent,
    _response_indicates_maintenance,
)
from modules.maimai_utils import get_rating_image_path, normalize

logger = logging.getLogger(__name__)

MAIMAI_LOGIN_TIMEOUT_SECONDS = 10


def limit_maimai_operation_duration(operation):
    def decorator(func):
        @wraps(func)
        async def wrapped(*args, **kwargs):
            try:
                return await asyncio.wait_for(
                    func(*args, **kwargs),
                    timeout=MAIMAI_LOGIN_TIMEOUT_SECONDS,
                )
            except asyncio.TimeoutError as exc:
                raise MaimaiServiceTimeout(
                    f"Maimai {operation} exceeded {MAIMAI_LOGIN_TIMEOUT_SECONDS}s"
                ) from exc

        return wrapped

    return decorator


def _static_asset_url(path):
    if not path:
        return ""

    normalized_path = os.path.normpath(str(path))
    assets_marker = f"{os.sep}assets{os.sep}"
    if assets_marker in normalized_path:
        return "/static/" + normalized_path.split(assets_marker, 1)[1].replace(os.sep, "/")
    if normalized_path.startswith(f"assets{os.sep}"):
        return "/static/" + normalized_path[len(f"assets{os.sep}") :].replace(os.sep, "/")
    return ""


def _rating_block_static_url(rating):
    try:
        rating_int = int(str(rating or "0").strip())
    except ValueError:
        rating_int = 0
    return _static_asset_url(get_rating_image_path(rating_int))


def _jp_login_headers(user_agent):
    return {
        "User-Agent": user_agent,
        "Referer": "https://maimaidx.jp/maimai-mobile/login/",
        "Origin": "https://maimaidx.jp",
        "Host": "maimaidx.jp",
    }


def _describe_jp_login_page(html):
    if not html:
        return "empty"
    if "再度ログインしてください" in html:
        return "relogin"
    if "Please agree to the following terms of service before log in." in html:
        return "tos"
    if 'name="segaId"' in html and 'name="password"' in html:
        return "login_form_without_token"
    title_match = re.search(r"<title[^>]*>(.*?)</title>", html, re.IGNORECASE | re.DOTALL)
    if title_match:
        return normalize(title_match.group(1))
    return "unknown"


def _extract_jp_login_token(session, html, dom=None):
    if dom is not None:
        token_list = dom.xpath('//input[@name="token"]/@value')
        if token_list and token_list[0]:
            return token_list[0], "input"

    token_match = re.search(
        r'<input\b(?=[^>]*\bname=["\']token["\'])(?=[^>]*\bvalue=["\']([^"\']+)["\'])[^>]*>',
        html or "",
        re.IGNORECASE,
    )
    if token_match:
        return token_match.group(1), "regex"

    cookies = session.cookie_jar.filter_cookies("https://maimaidx.jp")
    cookie = cookies.get("_t")
    token_cookie = getattr(cookie, "value", str(cookie)).strip() if cookie is not None else ""
    if re.fullmatch(r"[0-9a-fA-F]{16,64}", token_cookie or ""):
        return token_cookie, "cookie"

    return None, None


@asynccontextmanager
async def _jp_login_session(headers):
    """Keep the successful token's session; discard failed sessions before retrying."""
    last_status = None
    last_page = "unknown"
    for attempt in range(3):
        lease = jp_access.begin_login()
        async with _create_session() as session:
            token = None
            try:
                async with session.get(
                    "https://maimaidx.jp/maimai-mobile/login/",
                    headers=headers,
                ) as response:
                    last_status = response.status
                    html = await response.text()
                    jp_access.check_page(html)
                    if _response_indicates_maintenance(response):
                        token = "MAINTENANCE"
                        logger.warning(
                            "[Maimai] ⚠ Server maintenance: server=JP, status=%s",
                            response.status,
                        )
                    else:
                        response.raise_for_status()
                        if _response_indicates_maintenance(response, html):
                            token = "MAINTENANCE"
                            last_page = "maintenance"
                            logger.warning(
                                "[Maimai] ⚠ Server maintenance page: server=JP, status=%s",
                                response.status,
                            )
                        else:
                            dom = await asyncio.to_thread(etree.HTML, html)
                            token, source = _extract_jp_login_token(session, html, dom)
                            last_page = _describe_jp_login_page(html)
                            if lease and (
                                not token or (source == "cookie" and last_page != "login_form_without_token")
                            ):
                                raise jp_access.JPAccessRestricted()
                            if token and attempt:
                                logger.info(
                                    "[Maimai] ✓ JP login token recovered: attempt=%s, source=%s",
                                    attempt + 1,
                                    source,
                                )
                            elif not token:
                                token = "RATE_LIMITED"
                                logger.warning(
                                    "[Maimai] ⚠ JP login token missing: attempt=%s/3, "
                                    "status=%s, html_len=%s, page=%s; not retrying",
                                    attempt + 1,
                                    last_status,
                                    len(html or ""),
                                    last_page,
                                )
            except jp_access.JPAccessRestricted:
                raise
            except Exception as exc:
                if lease:
                    raise jp_access.JPAccessRestricted() from exc
                last_page = type(exc).__name__
                if _connection_indicates_maintenance(exc):
                    token = "MAINTENANCE"
                    logger.warning(
                        "[Maimai] ⚠ Official site connection unavailable; treating as "
                        "maintenance: server=JP, error=%s",
                        last_page,
                    )
                else:
                    logger.warning(
                        "[Maimai] ⚠ JP login page fetch failed: attempt=%s/3, error=%s; discarding session",
                        attempt + 1,
                        last_page,
                    )

            # Do not catch exceptions from the caller's POST/Aime requests:
            # they must not restart authentication or yield a second time.
            if token:
                yield session, token, lease
                return

        # The old cookies and connector are closed before another attempt.
        if attempt < 2:
            await asyncio.sleep(1.5)

    raise RuntimeError(
        "Unable to fetch JP login token after 3 fresh sessions "
        f"(last_status={last_status}, last_page={last_page})"
    )


def _submit_jp_login(session, headers, sega_id, password, token, lease):
    jp_access.require_open(lease=lease)
    return session.post(
        "https://maimaidx.jp/maimai-mobile/submit/",
        data={"segaId": sega_id, "password": password, "save_cookie": "on", "token": token},
        headers={**headers, "Content-Type": "application/x-www-form-urlencoded"},
        allow_redirects=True,
    )


@limit_maimai_operation_duration("login operation")
async def login_to_maimai(sega_id: str, password: str, ver="jp", aime=0):
    """异步版本的 login_to_maimai

    Args:
        sega_id: SEGA ID
        password: 密码
        ver: 版本 (jp/intl)

    Returns:
        dict: cookies 字典，可用于其他异步函数
    """
    # 随机 User-Agent
    user_agent = _get_random_user_agent()

    if ver == "intl":
        async with _create_session() as session:
            try:
                async with session.get(
                    "https://lng-tgk-aime-gw.am-all.net/common_auth/login?site_id=maimaidxex&redirect_url=https://maimaidx-eng.com/maimai-mobile/&back_url=https://maimai.sega.com/"
                ) as resp:
                    if _response_indicates_maintenance(resp):
                        logger.warning(
                            "[Maimai] ⚠ Server maintenance: server=INTL, status=%s",
                            resp.status,
                        )
                        return "MAINTENANCE"
                    resp.raise_for_status()
                    html = await resp.text()
                    if _response_indicates_maintenance(resp, html):
                        logger.warning("[Maimai] ⚠ Server maintenance page: server=INTL")
                        return "MAINTENANCE"
            except Exception as e:
                if _connection_indicates_maintenance(e):
                    logger.warning(
                        "[Maimai] ⚠ Official site connection unavailable; treating as "
                        "maintenance: server=INTL, error=%s",
                        type(e).__name__,
                    )
                    return "MAINTENANCE"
                logger.error(f"[Maimai] ✗ Failed to access INTL login page: error={e}")
                raise

            # POST 登录
            async with session.post(
                "https://lng-tgk-aime-gw.am-all.net/common_auth/login/sid",
                data={
                    "sid": sega_id,
                    "password": password,
                    "retention": "1",
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                allow_redirects=False,
            ) as login_resp:
                if _response_indicates_maintenance(login_resp):
                    return "MAINTENANCE"
                redirect_url = login_resp.headers.get("Location")
                if not redirect_url:
                    html = await login_resp.text()
                    if _response_indicates_maintenance(login_resp, html):
                        return "MAINTENANCE"

            # 检查重定向 URL
            if not redirect_url:
                logger.error("[Maimai] ✗ Login failed: no redirect URL, server=INTL")
                return None

            # 跟随重定向
            async with session.get(
                redirect_url,
                headers={
                    "Referer": "https://lng-tgk-aime-gw.am-all.net/common_auth/login?site_id=maimaidxex&redirect_url=https://maimaidx-eng.com/maimai-mobile/&back_url=https://maimai.sega.com/",
                    "User-Agent": user_agent,
                    "Host": "maimaidx-eng.com",
                },
                allow_redirects=True,
            ) as callback_resp:
                if _response_indicates_maintenance(callback_resp):
                    return "MAINTENANCE"
                if callback_resp.url.path.rstrip("/") == "/maimai-mobile/error":
                    logger.warning("[Maimai] INTL login callback redirected to the official error page")
                    return None
                callback_resp.raise_for_status()

            return session.cookie_jar.filter_cookies("https://maimaidx-eng.com")

    else:  # jp
        headers = _jp_login_headers(user_agent)
        async with _jp_login_session(headers) as (session, token, lease):
            if token in ("MAINTENANCE", "RATE_LIMITED"):
                return token

            # POST 登录
            async with _submit_jp_login(session, headers, sega_id, password, token, lease) as login_response:
                login_html = await login_response.text()
                jp_access.check_page(login_html)
                if _response_indicates_maintenance(login_response, login_html):
                    return "MAINTENANCE"

            # 选择 AIME 卡
            jp_access.require_open(lease=lease)
            async with session.get(
                f"https://maimaidx.jp/maimai-mobile/aimeList/submit/?idx={aime}",
                headers=headers,
            ) as aime_response:
                aime_html = await aime_response.text()
                jp_access.check_page(aime_html)
                if _response_indicates_maintenance(aime_response, aime_html):
                    return "MAINTENANCE"
                if lease:
                    aime_response.raise_for_status()

            jp_access.confirm_login(lease)
            return session.cookie_jar.filter_cookies("https://maimaidx.jp")


def _parse_aime_candidates(dom):
    candidates = []
    seen = set()
    idx_inputs = dom.xpath('//form[contains(@action, "/aimeList/submit/")]//input[@name="idx"]')

    for idx_input in idx_inputs:
        idx_values = idx_input.xpath('./@value')
        if not idx_values:
            continue

        idx = idx_values[0].strip()
        if idx in seen:
            continue
        seen.add(idx)

        form = idx_input.getparent()
        while form is not None and form.tag != "form":
            form = form.getparent()

        container = form or idx_input
        for ancestor in container.iterancestors():
            if ancestor.xpath('.//div[contains(concat(" ", normalize-space(@class), " "), " name_block ")]'):
                container = ancestor
                break

        name_values = container.xpath(
            './/div[contains(concat(" ", normalize-space(@class), " "), " name_block ")]/text()'
        )
        rating_values = container.xpath(
            './/div[contains(concat(" ", normalize-space(@class), " "), " rating_block ")]/text()'
        )
        trophy_values = container.xpath('.//div[contains(@class, "trophy_inner_block")]//span/text()')
        icon_values = container.xpath('.//img[contains(@src, "/img/Icon/")]/@src')
        course_rank_values = container.xpath('.//img[contains(@src, "/img/course/course_rank_")]/@src')
        class_rank_values = container.xpath('.//img[contains(@src, "/img/class/class_rank_")]/@src')
        trophy_block_classes = container.xpath(
            './/div[contains(concat(" ", normalize-space(@class), " "), " trophy_block ")]/@class'
        )

        name = normalize(name_values[0]) if name_values else ""
        rating = normalize(rating_values[0]) if rating_values else ""
        trophy = normalize(trophy_values[0]) if trophy_values else ""
        icon_url = icon_values[0] if icon_values else ""
        if icon_url.startswith("/"):
            icon_url = f"https://maimaidx.jp{icon_url}"
        elif icon_url.startswith("img/"):
            icon_url = f"https://maimaidx.jp/maimai-mobile/{icon_url}"

        course_rank_url = course_rank_values[0] if course_rank_values else ""
        if course_rank_url.startswith("/"):
            course_rank_url = f"https://maimaidx.jp{course_rank_url}"
        elif course_rank_url.startswith("img/"):
            course_rank_url = f"https://maimaidx.jp/maimai-mobile/{course_rank_url}"

        class_rank_url = class_rank_values[0] if class_rank_values else ""
        if class_rank_url.startswith("/"):
            class_rank_url = f"https://maimaidx.jp{class_rank_url}"
        elif class_rank_url.startswith("img/"):
            class_rank_url = f"https://maimaidx.jp/maimai-mobile/{class_rank_url}"

        trophy_type = ""
        for class_name in trophy_block_classes:
            for part in class_name.split():
                if part.startswith("trophy_") and part != "trophy_block":
                    trophy_type = part.replace("trophy_", "", 1).lower()
                    break
            if trophy_type:
                break
        trophy_url = f"https://maimaidx.jp/maimai-mobile/img/trophy_{trophy_type}.png" if trophy_type else ""

        try:
            idx_label = int(idx) + 1
        except ValueError:
            idx_label = idx

        candidates.append(
            {
                "idx": idx,
                "name": name or f"Aime {idx_label}",
                "rating": rating,
                "trophy": trophy,
                "icon_url": icon_url,
                "rating_block_url": _rating_block_static_url(rating),
                "trophy_url": trophy_url,
                "course_rank_url": course_rank_url,
                "class_rank_url": class_rank_url,
            }
        )

    return candidates


@limit_maimai_operation_duration("login operation")
async def get_aime_candidates(sega_id: str, password: str, ver="jp"):
    """Return selectable Aime/account candidates after validating SEGA login."""
    if ver == "intl":
        cookies = await login_to_maimai(sega_id, password, ver="intl", aime=0)
        if cookies == "MAINTENANCE":
            return "MAINTENANCE"
        if not cookies:
            return None

        user_info = await get_maimai_info(cookies, ver="intl")
        if not isinstance(user_info, dict):
            return None
        if user_info.get("error") == "MAINTENANCE":
            return "MAINTENANCE"
        if not user_info:
            return None

        return [
            {
                "idx": "0",
                "name": user_info.get("name") or "International Account",
                "rating": user_info.get("rating") or "",
                "trophy": user_info.get("trophy_content") or "",
                "icon_url": user_info.get("icon_url") or "",
                "rating_block_url": _rating_block_static_url(user_info.get("rating")),
                "trophy_url": user_info.get("trophy_url") or "",
                "course_rank_url": user_info.get("cource_rank_url") or "",
                "class_rank_url": user_info.get("class_rank_url") or "",
            }
        ]

    user_agent = _get_random_user_agent()
    headers = _jp_login_headers(user_agent)
    async with _jp_login_session(headers) as (session, token, lease):
        if token in ("MAINTENANCE", "RATE_LIMITED"):
            return token

        async with _submit_jp_login(session, headers, sega_id, password, token, lease) as login_response:
            login_html = await login_response.text()
            jp_access.check_page(login_html)
            if _response_indicates_maintenance(login_response, login_html):
                return "MAINTENANCE"

        jp_access.require_open(lease=lease)
        async with session.get("https://maimaidx.jp/maimai-mobile/aimeList/", headers=headers) as response:
            html = await response.text()
            jp_access.check_page(html)
            if _response_indicates_maintenance(response, html):
                return "MAINTENANCE"
            response.raise_for_status()

        jp_access.confirm_login(lease)
        if "再度ログインしてください" in html:
            return None

        dom = await asyncio.to_thread(etree.HTML, html)
        if dom is None:
            return None
        candidates = _parse_aime_candidates(dom)
        return candidates or None
