"""Friend lists, profiles and records from the official site."""

import asyncio
import logging

import aiohttp

from modules.config_loader import DOMAIN
from modules.maimai.charts import DIFFICULTIES, score_record
from modules.maimai.transport import _create_session, _mobile_base, fetch_dom
from modules.maimai_utils import get_rating_image_path

logger = logging.getLogger(__name__)


async def get_friends_list(cookies: dict, ver="jp"):
    """异步版本的 get_friends_list

    Args:
        cookies: 登录后的 cookies 字典
        ver: 版本 (jp/intl)

    Returns:
        list: 好友列表
    """
    base = _mobile_base(ver)
    async with _create_session(cookies) as session:
        tasks = []
        url = f"{base}/friend/"
        tasks.append(fetch_dom(session, url, ver))
        url = f"{base}/friend/pages/?idx=2&type=0"
        tasks.append(fetch_dom(session, url, ver))

        doms = await asyncio.gather(*tasks)

        friends = []
        blocks = []
        for dom in doms:
            if dom is None:
                return []
            if dom == "MAINTENANCE":
                return "MAINTENANCE"

            blocks.extend(dom.xpath('//div[contains(@class, "see_through_block")]'))

        if not blocks:
            return []

        for block in blocks:
            try:
                name = block.xpath('.//div[@class="name_block t_l f_l f_16 underline"]/text()')[0].strip()
                rating = block.xpath('.//div[@class="rating_block"]/text()')[0].strip()
                friend_id = block.xpath('.//form/input[@name="idx"]/@value')[0].strip()
                is_favorite = bool(block.xpath(f'.//form[@action="{base}/friend/favoriteOff/"]'))

                if is_favorite:
                    friends.append(
                        {
                            "name": name,
                            "rating": rating,
                            "friend_id": friend_id,
                        }
                    )

            except Exception as e:
                logger.error(f"[Maimai] ✗ Failed to parse friend list block: error={e}")
                return []

        seen = set()
        new_list = []

        for friend in friends:
            friend_id = friend["friend_id"]
            if friend_id not in seen:
                seen.add(friend_id)
                new_list.append(friend)

        friends = new_list

        return friends


async def get_friend_info(cookies: dict, friend_id: str, ver="jp"):
    """异步版本的 get_friend_info，4个页面并发请求

    Args:
        cookies: 登录后的 cookies 字典
        friend_id: 好友码
        ver: 版本 (jp/intl)

    Returns:
        dict: 好友信息
    """
    base = _mobile_base(ver)
    async with _create_session(
        cookies,
        timeout=aiohttp.ClientTimeout(total=15, connect=5),
    ) as session:
        # 并发请求所有页面
        url = f"{base}/friend/search/searchUser/?friendCode={friend_id}"
        dom = await fetch_dom(session, url, ver)

        # 检查维护状态
        if dom == "MAINTENANCE":
            return {"error": "MAINTENANCE"}
        if dom is None:
            return {}

        # 解析主信息
        user_name = dom.xpath('//div[contains(@class, "name_block")]/text()')
        # rating_block_url = dom.xpath('//img[contains(@class, "h_30") and contains(@class, "f_r")]/@src')
        rating = dom.xpath('//div[@class="rating_block"]/text()')
        cource_rank_url = dom.xpath('//img[contains(@class, "h_35") and contains(@class, "f_l")]/@src')
        class_rank_url = dom.xpath(
            '//img[contains(@class, "p_l_10") and contains(@class, "h_35") and contains(@class, "f_l")]/@src'
        )

        # 头像
        icon_url = dom.xpath('//img[contains(@class, "w_112") and contains(@class, "f_l")]/@src')

        # 姓名框
        # nameplate_list = [
        #    "41ef54f2f141e1fd",
        #    "f2b6b6808777400c",
        #    "a42d03bf82bb3eea",
        #    "85b6d4655374b56c",
        #    "427ce8b2e50e01c9",
        #    "331811d4769c6c1a",
        #    "af79c8fed1d26394",
        #    "809c981f807b3596"
        # ]
        # nameplate_name = random.choice(nameplate_list)
        # nameplate_url = f"https://maimaidx.jp/maimai-mobile/img/NamePlate/{nameplate_name}.png"

        nameplate_url = f"https://{DOMAIN}/linebot/img/keep_nameplate"

        # 称号
        trophy_classes_list = dom.xpath('//div[contains(@class, "trophy_block")]/@class')
        if trophy_classes_list:
            trophy_classes = trophy_classes_list[0]
            trophy_type_list = [
                c for c in trophy_classes.split() if c.startswith('trophy_') and c != 'trophy_block'
            ]
            trophy_type = trophy_type_list[0].replace('trophy_', '').lower() if trophy_type_list else 'normal'
        else:
            trophy_type = 'normal'  # default trophy type

        trophy_blocks = dom.xpath(
            '//div[contains(@class, "trophy_inner_block") and contains(@class, "f_13")]'
        )
        if trophy_blocks:
            trophy_block = trophy_blocks[0]
            trophy_texts = trophy_block.xpath('.//text()')
            trophy_content = trophy_texts[1] if len(trophy_texts) > 1 else "ERROR"
        else:
            trophy_content = "ERROR"

        rating_str = rating[0].strip() if rating else "17000"
        try:
            rating_int = int(rating_str)
        except ValueError:
            rating_int = 0

        friend_info = {
            "name": user_name[0].strip() if user_name else "NAME_ERROR",
            "rating_block_path": get_rating_image_path(rating_int),
            "rating": rating_str,
            "cource_rank_url": cource_rank_url[0]
            if cource_rank_url
            else "https://maimaidx.jp/maimai-mobile/img/course/course_rank_13KOI1uBwE.png",
            "class_rank_url": class_rank_url[0]
            if class_rank_url
            else "https://maimaidx.jp/maimai-mobile/img/class/class_rank_s_01VFe8gl5z.png",
            "icon_url": icon_url[0]
            if icon_url
            else "https://maimaidx.jp/maimai-mobile/img/Icon/c22d52b387e3f829.png",
            "nameplate_url": nameplate_url,
            "trophy_url": f"https://maimaidx.jp/maimai-mobile/img/trophy_{trophy_type}.png",
            "trophy_content": trophy_content.strip() if trophy_content else "TROPHY_ERROR",
        }

        return friend_info


async def get_friend_records(cookies: dict, friend_id: str, ver="jp"):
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
            blocks = dom.xpath(f'//div[contains(@class, "music_{DIFFICULTIES[diff]}_score_back")]')

            for block in blocks:
                try:
                    name_node = block.xpath('.//div[contains(@class, "music_name_block")]/text()')
                    if not name_node:
                        continue
                    name = name_node[0]

                    score_cells = block.xpath(
                        f'.//td[contains(@class, "{DIFFICULTIES[diff]}_score_label")]/text()'
                    )
                    if len(score_cells) <= 1:
                        continue
                    score = score_cells[1].strip()
                    if score in ("― %", "- %"):
                        continue

                    icons = block.xpath('.//td[@class="t_r f_0"]/img/@src')
                    friend_records.append(score_record(block, DIFFICULTIES[diff], name, score, icons))
                except Exception as e:
                    logger.error(f"[Maimai] ✗ Failed to parse friend record block: error={e}")

        return friend_records
