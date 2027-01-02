"""Shared maimai sessions, DOM retrieval and maintenance detection."""

import asyncio
import logging
import random

import aiohttp
from lxml import etree

from modules.maimai import jp_access

logger = logging.getLogger(__name__)

MAIMAI_MAINTENANCE_HTTP_STATUSES = frozenset({502, 503, 504})

_MAINTENANCE_PAGE_MARKERS = (
    "メンテナンス中",
    "メンテナンスを実施",
    "メンテナンス時間",
    "ただいまメンテナンス",
    "under maintenance",
    "currently undergoing maintenance",
    "service temporarily unavailable",
)


class MaimaiServiceTimeout(TimeoutError):
    """The official maimai service did not finish within our request budget."""


def _response_indicates_maintenance(response, html=""):
    """Recognize official maintenance responses beyond the usual HTTP 503."""
    status = getattr(response, "status", None)
    if status in MAIMAI_MAINTENANCE_HTTP_STATUSES:
        return True

    response_url = str(getattr(response, "url", "") or "").lower()
    if "maintenance" in response_url:
        return True

    page = (html or "").lower()
    return any(marker in page for marker in _MAINTENANCE_PAGE_MARKERS)


def _connection_indicates_maintenance(error):
    """Treat an official-site connection outage as maintenance, not bad credentials."""
    return isinstance(error, aiohttp.ClientConnectionError)


def _mobile_base(version):
    host = "maimaidx-eng.com" if version == "intl" else "maimaidx.jp"
    return f"https://{host}/maimai-mobile"


def _create_session(cookies=None, limit=10, *, timeout=None):
    connector = aiohttp.TCPConnector(ssl=False, limit=limit, ttl_dns_cache=300)
    return aiohttp.ClientSession(cookies=cookies, connector=connector, timeout=timeout)


USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:121.0) Gecko/20100101 Firefox/121.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.1 Safari/605.1.15",
]


def _get_random_user_agent():
    """返回随机 User-Agent"""
    return random.choice(USER_AGENTS)


async def fetch_dom(session: aiohttp.ClientSession, url: str, ver="jp") -> etree._Element:
    """异步版本的 fetch_dom，支持并发请求"""
    # 随机 User-Agent
    user_agent = _get_random_user_agent()

    if url.startswith("https://maimaidx-eng.com"):
        headers = {
            "Referer": "https://lng-tgk-aime-gw.am-all.net/common_auth/login?site_id=maimaidxex&redirect_url=https://maimaidx-eng.com/maimai-mobile/&back_url=https://maimai.sega.com/",
            "User-Agent": user_agent,
            "Host": "maimaidx-eng.com",
        }
    else:
        headers = {
            "Referer": "https://maimaidx.jp/maimai-mobile/login/",
            "User-Agent": user_agent,
            "Host": "maimaidx.jp",
        }

    jp = url.startswith("https://maimaidx.jp/")
    if jp:
        jp_access.require_open()
    try:
        async with session.get(url, headers=headers, ssl=False) as resp:
            if jp:
                html = await resp.text()
                jp_access.check_page(html)
                jp_access.require_open()
            if _response_indicates_maintenance(resp):
                logger.warning(f"[Maimai] ⚠ Server maintenance: url={url}, status={resp.status}")
                return "MAINTENANCE"
            resp.raise_for_status()
            if not jp:
                html = await resp.text()

            if _response_indicates_maintenance(resp, html):
                logger.warning(f"[Maimai] ⚠ Server maintenance page: url={url}")
                return "MAINTENANCE"

            if (
                ver == "intl"
                and getattr(resp, "url", None) is not None
                and resp.url.path.rstrip("/") == "/maimai-mobile/error"
            ):
                return None

            if (
                "Please agree to the following terms of service before log in." in html
                or "再度ログインしてください" in html
            ):
                return None

            return await asyncio.to_thread(etree.HTML, html)
    except jp_access.JPAccessRestricted:
        raise
    except Exception as e:
        if _connection_indicates_maintenance(e):
            logger.warning(
                f"[Maimai] ⚠ Official site connection unavailable; treating as maintenance: url={url}"
            )
            return "MAINTENANCE"
        logger.error(f"[Maimai] ✗ Fetch failed: url={url}, error={e}")
        return None
