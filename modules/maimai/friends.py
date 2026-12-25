"""Friend lists, profiles and records from the official site."""

import asyncio
import logging
import re
from urllib.parse import urljoin

import aiohttp

from modules.config_loader import DOMAIN
from modules.maimai.charts import DIFFICULTIES, score_record
from modules.maimai.transport import _create_session, _mobile_base, fetch_dom
from modules.maimai_utils import get_rating_image_path

logger = logging.getLogger(__name__)


def _by_class(node, name, tag="*"):
    return node.xpath(f'.//{tag}[contains(concat(" ",normalize-space(@class)," "), " {name} ")]')


def _text(node, name):
    matches = _by_class(node, name)
    return "".join(matches[0].itertext()).strip() if matches else ""


def _profile(node, ver):
    """Read the same optional badge fields from list cards and profile pages."""
    base = _mobile_base(ver) + "/"
    images = node.xpath(".//img[@src]")

    def image(fragment, *classes):
        for img in images:
            if fragment and fragment in img.get("src"):
                return img.get("src")
        for img in images:
            attrs = img.get("class", "").split()
            if all(c in attrs for c in classes) and "class_rank_" not in img.get("src"):
                return img.get("src")
        return ""

    def asset(path):
        url = urljoin(base, path) if path else ""
        return url if url.startswith(("https://maimaidx.jp/", "https://maimaidx-eng.com/")) else ""

    trophy = _text(node, "trophy_inner_block")
    blocks = _by_class(node, "trophy_block")
    classes = blocks[0].get("class", "").lower().split() if blocks else []
    style = next((c for c in classes if re.fullmatch("trophy_(normal|bronze|silver|gold|rainbow)", c)), "trophy_normal")
    rating = _text(node, "rating_block").replace(",", "")
    return {
        "name": _text(node, "name_block"),
        "rating": int(rating) if re.fullmatch(r"[0-9]{1,5}", rating) else 0,
        "icon_url": asset(image("/Icon/", "w_112", "f_l")),
        "course_rank_url": asset(image("course_rank_", "h_35", "f_l")),
        "class_rank_url": asset(image("class_rank_", "p_l_10", "h_35", "f_l")),
        "nameplate_url": asset(image("", "w_396", "m_r_10")),
        "trophy_content": trophy,
        "trophy_url": asset(f"img/{style}.png") if trophy else "",
    }


async def get_friends_list(cookies: dict, ver="jp", *, strict=False):
    base = _mobile_base(ver)
    friends = {}
    async with _create_session(cookies) as session:
        for path in ("friend/", "friend/pages/?idx=2&type=0"):
            dom = await fetch_dom(session, f"{base}/{path}", ver)
            if dom == "MAINTENANCE":
                return dom
            if dom is None or (strict and not dom.xpath('//a[contains(@href,"friend")]')):
                if strict:
                    raise ValueError("Friend page unavailable")
                return []
            for block in _by_class(dom, "see_through_block", "div"):
                if not any(urljoin(base + "/", path).split("?", 1)[0].rstrip("/").endswith("/friend/favoriteOff")
                           for path in block.xpath(".//form/@action")):
                    continue
                idx = block.xpath('string(.//form//input[@name="idx"]/@value)').strip()
                profile = _profile(block, ver)
                if not re.fullmatch("[0-9]{1,30}", idx) or not profile["name"]:
                    if strict:
                        raise ValueError("Incomplete game friend")
                    return []
                friends[idx] = dict(profile, friend_id=idx)
    return list(friends.values())


async def get_friend_info(cookies: dict, friend_id: str, ver="jp", *, strict=False):
    async with _create_session(cookies, timeout=aiohttp.ClientTimeout(total=15, connect=5)) as session:
        dom = await fetch_dom(session, f"{_mobile_base(ver)}/friend/search/searchUser/?friendCode={friend_id}", ver)
        if dom == "MAINTENANCE":
            return {"error": "MAINTENANCE"}
        if dom is None:
            return {}
        info = _profile(dom, ver)
        if not info["name"]:
            return {}
        if strict:
            return info
        # Keep the image renderer’s historical field names.
        info["rating_block_path"] = get_rating_image_path(info["rating"])
        info["rating"] = str(info["rating"])
        info["cource_rank_url"] = info["course_rank_url"]
        info["nameplate_url"] = info["nameplate_url"] or f"https://{DOMAIN}/linebot/img/keep_nameplate"
        return info


async def get_friend_records(cookies: dict, friend_id: str, ver="jp", *, strict=False):
    """异步版本的 get_friend_records，5个难度并发请求

    Args:
        cookies: 登录后的 cookies 字典
        friend_id: 好友码
        ver: 版本 (jp/intl)

    Returns:
        list or str: 好友成绩列表，维护时返回 "MAINTENANCE"
    """
    base = _mobile_base(ver)

    async with _create_session(
        cookies,
        timeout=aiohttp.ClientTimeout(total=15, connect=5),
    ) as session:
        # 并发请求所有难度
        tasks = []
        for diff in range(len(DIFFICULTIES)):
            url = f"{base}/friend/friendGenreVs/battleStart/?scoreType=2&genre=99&diff={diff}&idx={friend_id}"
            tasks.append(fetch_dom(session, url, ver))

        doms = await asyncio.gather(*tasks)

        # A failed difficulty must not silently produce an incomplete best list.
        if any(isinstance(dom, str) and dom == "MAINTENANCE" for dom in doms):
            return "MAINTENANCE"
        if any(dom is None for dom in doms):
            return None

        # 解析成绩
        friend_records = []
        for diff, dom in enumerate(doms):
            if strict and not dom.xpath('//a[contains(@href,"friend")]'):
                raise ValueError("Invalid game friend scores")
            blocks = _by_class(dom, f"music_{DIFFICULTIES[diff]}_score_back", "div")

            for block in blocks:
                try:
                    title = _by_class(block, "music_name_block")
                    if not title:
                        continue
                    name = "".join(title[0].itertext())
                    score_cells = _by_class(block, f"{DIFFICULTIES[diff]}_score_label", "td")
                    if len(score_cells) <= 1:
                        continue
                    score = "".join(score_cells[1].itertext()).strip()
                    if score in ("― %", "- %"):
                        continue

                    icons = [url for td in _by_class(block, "t_r", "td") if "f_0" in td.get("class").split()
                             for url in td.xpath(".//img/@src")]
                    record = score_record(block, DIFFICULTIES[diff], name, score, icons)
                    if strict and record["type"] not in ("dx", "std"):
                        raise ValueError("Missing chart type")
                    friend_records.append(record)
                except Exception as e:
                    if strict:
                        raise
                    logger.error(f"[Maimai] ✗ Failed to parse friend record block: error={e}")

        return friend_records
