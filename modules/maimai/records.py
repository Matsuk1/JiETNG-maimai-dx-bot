"""Read player profiles and score records from the official site."""

import asyncio
import re
from urllib.parse import parse_qs, quote, urlsplit

from modules.maimai.charts import DIFFICULTIES, chart_type_from_icons, score_record
from modules.maimai.transport import _create_session, _mobile_base, fetch_dom
from modules.maimai_utils import get_rating_image_path, normalize


def _music_icon(icon_paths, default='back'):
    if not icon_paths:
        return default
    return icon_paths[0].split('/')[-1].split('?', 1)[0].removesuffix('.png').removeprefix('music_icon_')


async def get_maimai_info(cookies: dict, ver="jp"):
    """异步版本的 get_maimai_info，4个页面并发请求

    Args:
        cookies: 登录后的 cookies 字典
        ver: 版本 (jp/intl)

    Returns:
        dict: 用户信息
    """
    base = _mobile_base(ver)
    async with _create_session(cookies, limit=20) as session:
        # 并发请求所有页面
        urls = [
            f"{base}/playerData/",
            f"{base}/collection/",
            f"{base}/collection/nameplate/",
            f"{base}/collection/trophy/",
        ]

        tasks = [fetch_dom(session, url, ver) for url in urls]
        doms = await asyncio.gather(*tasks)

        # 检查维护状态
        for dom in doms:
            if dom == "MAINTENANCE":
                return {"error": "MAINTENANCE"}
            if dom is None:
                return {}

        player_dom, collection_dom, nameplate_dom, trophy_dom = doms

        # 解析主信息
        user_name = player_dom.xpath('//div[contains(@class, "name_block")]/text()')
        # rating_block_url = player_dom.xpath('//img[contains(@class, "h_30") and contains(@class, "f_r")]/@src')
        rating = player_dom.xpath('//div[@class="rating_block"]/text()')
        cource_rank_url = player_dom.xpath('//img[contains(@class, "h_35") and contains(@class, "f_l")]/@src')
        class_rank_url = player_dom.xpath(
            '//img[contains(@class, "w_160") and contains(@class, "p_15") and contains(@class, "m_r_10")]/@src'
        )

        # 头像
        icon_url = collection_dom.xpath(
            '//img[contains(@class, "w_80") and contains(@class, "m_r_10") and contains(@class, "f_l")]/@src'
        )

        # 姓名框
        nameplate_url = nameplate_dom.xpath(
            '//img[contains(@class, "w_396") and contains(@class, "m_r_10")]/@src'
        )

        # 称号
        trophy_type_block = trophy_dom.xpath(
            '//div[contains(@class, "block_info") and contains(@class, "f_11") and contains(@class, "orange")]/text()'
        )
        trophy_type = trophy_type_block[0].strip().lower() if trophy_type_block else "rainbow"
        trophy_type = "rainbow" if trophy_type == "ランダム" else trophy_type
        trophy_blocks = trophy_dom.xpath(
            '//div[contains(@class, "trophy_inner_block") and contains(@class, "f_13")]'
        )
        if trophy_blocks:
            trophy_block = trophy_blocks[0]
            trophy_texts = trophy_block.xpath('.//text()')
            trophy_content = trophy_texts[1] if len(trophy_texts) > 1 else "ERROR"
        else:
            trophy_content = "ERROR"

        # 根据 rating 数值选择本地 rating block 图片
        rating_str = rating[0].strip() if rating else "0"
        try:
            rating_int = int(rating_str)
        except ValueError:
            rating_int = 0
        rating_block_path = get_rating_image_path(rating_int)

        user_info = {
            "name": user_name[0] if user_name else "NAME_ERROR",
            "rating_block_path": rating_block_path,
            "rating": rating_str,
            "cource_rank_url": cource_rank_url[0] if cource_rank_url else "N/A",
            "class_rank_url": class_rank_url[0] if class_rank_url else "N/A",
            "icon_url": icon_url[0] if icon_url else "N/A",
            "nameplate_url": nameplate_url[0] if nameplate_url else "N/A",
            "trophy_url": f"https://maimaidx.jp/maimai-mobile/img/trophy_{trophy_type}.png",
            "trophy_content": trophy_content if trophy_content else "N/A",
        }

        return user_info


async def get_maimai_records(cookies: dict, ver="jp"):
    """异步版本的 get_maimai_records，5个难度并发请求

    Args:
        cookies: 登录后的 cookies 字典
        ver: 版本 (jp/intl)

    Returns:
        list: 成绩记录列表
    """
    base = _mobile_base(ver)

    async with _create_session(cookies, limit=20) as session:
        # 并发请求所有难度
        tasks = []
        for page_num in range(len(DIFFICULTIES)):
            url = f"{base}/record/musicGenre/search/?genre=99&diff={page_num}"
            tasks.append(fetch_dom(session, url, ver))

        doms = await asyncio.gather(*tasks)

        # 解析结果
        music_record = []
        for page_num, dom in enumerate(doms):
            if dom is None:
                return []
            if dom == "MAINTENANCE":
                return "MAINTENANCE"

            music_blocks = dom.xpath('//div[contains(@class, "w_450")]')

            for block in music_blocks:
                name_div = block.xpath('.//div[contains(@class, "music_name_block")]/text()')
                if not name_div:
                    continue
                name = name_div[0]

                score_div = block.xpath(
                    './/div[contains(@class, "music_score_block") and contains(@class, "w_112")]/text()'
                )
                if not score_div:
                    continue
                score = score_div[0].strip()

                img_nodes = block.xpath(
                    './/div[contains(@class, "music_score_block") and contains(@class, "w_190")]/img'
                )
                if img_nodes:
                    dx_score = img_nodes[0].tail.strip() if img_nodes[0].tail else "N/A"
                else:
                    dx_score = "N/A"

                icons = block.xpath('.//img[contains(@class, "h_30")]/@src')
                music_record.append(score_record(block, DIFFICULTIES[page_num], name, score, icons, dx_score))

        return music_record


def _playlog_fields(block):
    subtitles = block.xpath('.//*[contains(@class,"sub_title")]')
    header = " ".join(text for node in subtitles for text in node.itertext())
    pattern = r"\d{4}/\d{1,2}/\d{1,2}\s+\d{1,2}:\d{2}(?::\d{2})?"
    played = re.search(pattern, header) or re.search(pattern, " ".join(block.itertext()))
    if not played:
        return {}
    track = re.search(r"TRACK\s*(\d+)", header, re.I)
    ids = block.xpath('.//form[contains(@action,"playlogDetail")]//input[@name="idx"]/@value')
    if not ids:
        links = block.xpath('.//a[contains(@href,"playlogDetail")]/@href')
        if links:
            ids = parse_qs(urlsplit(links[0]).query).get("idx", [])
    return dict(played_at=played.group(), track=track[1] if track else "", playlog_id=ids[0] if ids else "")


async def get_recent_records(cookies: dict, ver="jp"):
    """异步版本的 get_recent_records

    Args:
        cookies: 登录后的 cookies 字典
        ver: 版本 (jp/intl)

    Returns:
        list: 最近游戏记录
    """
    base = _mobile_base(ver)
    async with _create_session(cookies) as session:
        url = f"{base}/record/"
        dom = await fetch_dom(session, url, ver)

        if dom is None:
            return []
        if dom == "MAINTENANCE":
            return "MAINTENANCE"

        recent_record = []
        music_blocks = dom.xpath('//div[contains(@class, "p_10") and contains(@class, "t_l")]')

        if music_blocks:
            for block in music_blocks:
                name_div = block.xpath(
                    './/div[contains(@class, "basic_block") and contains(@class, "break")]/text()'
                )
                if not name_div:
                    continue
                name = "".join(name_div).strip()

                score_div = block.xpath('.//div[contains(@class, "playlog_achievement_txt")]')
                if not score_div:
                    continue
                score = ''.join(score_div[0].xpath('.//text()')).strip()

                score_icon = block.xpath('.//img[contains(@class, "playlog_scorerank")]/@src')
                score_icon = score_icon[0].split("/")[-1].split(".")[0] if score_icon else "?"

                dx_score = block.xpath(
                    './/div[contains(@class, "playlog_score_block")]//div[contains(@class, "white")]/text()'
                )
                dx_score = dx_score[0].strip() if dx_score else "?"

                type_icon = block.xpath('.//img[contains(@class, "playlog_music_kind_icon")]/@src')
                type = chart_type_from_icons(type_icon, "utage")

                diff_img = block.xpath('.//img[contains(@class, "playlog_diff")]/@src')
                if diff_img:
                    diff_raw = diff_img[0].split("/")[-1]  # "diff_master.png"
                    if diff_raw.startswith("diff_") and diff_raw.endswith(".png"):
                        difficulty = diff_raw[len("diff_") : -len(".png")]
                    else:
                        difficulty = "unknown"
                else:
                    difficulty = "unknown"

                icons = block.xpath(
                    './/img[contains(@class, "h_35") and contains(@class, "m_5") and contains(@class, "f_l")]/@src'
                )

                combo_icon = sync_icon = "none"

                if len(icons) >= 1:
                    combo_icon = icons[0].split('/')[-1].split('.')[0]
                    combo_icon = combo_icon.replace("fc_dummy", "back")

                if len(icons) >= 2:
                    sync_icon = icons[1].split('/')[-1].split('.')[0]
                    sync_icon = sync_icon.replace("sync_dummy", "back")

                recent_record.append(
                    {
                        **_playlog_fields(block),
                        "name": name,
                        "difficulty": difficulty,
                        "type": type,
                        "score": score,
                        "dx_score": dx_score.replace(",", ""),
                        "score_icon": score_icon.replace("plus", "p"),
                        "combo_icon": combo_icon.replace("plus", "p"),
                        "sync_icon": sync_icon.replace("fsd", "fdx").replace("plus", "p"),
                    }
                )

        return recent_record


async def get_single_record(title: str, type: str, cookies: dict, ver="jp"):
    """获取单首歌曲的成绩记录

    Args:
        title: 歌曲名称（精确匹配）
        type: 谱面类型 ("dx" 或 "std")
        cookies: 登录后的 cookies 字典
        ver: 版本 (jp/intl)

    Returns:
        list: 该歌曲所有难度的成绩记录，每条记录包含：
            - name: 歌曲名称
            - difficulty: 难度 (basic/advanced/expert/master/remaster)
            - type: 谱面类型 (dx/std)
            - score: 达成率
            - dx_score: DX分数
            - score_icon: 评级图标
            - combo_icon: Combo图标
            - sync_icon: Sync图标
            - last_play_time: 最终游玩时间
            - play_count: 游玩次数
        如果未找到返回空列表
    """
    base = _mobile_base(ver)

    async with _create_session(cookies) as session:
        search_url = f"{base}/record/musicGenre/search/?genre=99&diff=0"
        dom = await fetch_dom(session, search_url, ver)

        if dom is None:
            return []
        if dom == "MAINTENANCE":
            return "MAINTENANCE"

        # 查找匹配的歌曲并提取 idx
        idx = None
        forms = dom.xpath('//div[contains(@class, "w_450")]')

        for form in forms:
            # 检查歌曲名称是否匹配
            name_div = form.xpath('.//div[contains(@class, "music_name_block")]/text()')
            if not name_div:
                continue

            song_name = name_div[0]
            if normalize(song_name) != normalize(title):
                continue

            # 检查谱面类型是否匹配
            type_icon = form.xpath('.//img[contains(@class, "music_kind_icon")]/@src')
            if not type_icon:
                continue

            song_type = chart_type_from_icons(type_icon, None)

            # 同时匹配 title 和 type
            if song_type == type:
                # 找到匹配的歌曲，提取 idx
                idx_input = form.xpath('.//input[@type="hidden" and @name="idx"]/@value')
                if idx_input:
                    idx = idx_input[0]
                    break

        if not idx:
            # 未找到该歌曲
            return []

        # 第二步：使用 idx 访问歌曲详情页面
        detail_url = f"{base}/record/musicDetail/?idx={quote(idx, safe='')}"
        detail_dom = await fetch_dom(session, detail_url, ver)

        if detail_dom is None:
            return []
        if detail_dom == "MAINTENANCE":
            return "MAINTENANCE"

        # 第三步：解析详情页面，提取所有难度的成绩
        single_record = []

        # 查找所有难度的成绩块
        # 格式：<div id="basic" class="music_basic_score_back w_450 m_15 p_3 f_0">
        #       <div id="expert" class="music_expert_score_back w_450 m_15 p_3 f_0">
        # 匹配所有包含 "score_back" 的 div
        score_blocks = detail_dom.xpath('//div[contains(@class, "_score_back")]')

        for block in score_blocks:
            # 获取难度
            block_id = block.get("id")
            if block_id:
                diff = block_id.lower()
            else:
                diff = 'unknown'

            # 获取谱面类型
            type_img = block.xpath('.//img[contains(@class, "music_kind_icon")]/@src')
            chart_type = chart_type_from_icons(type_img)

            # 获取达成率
            # 格式：<div class="music_score_block w_120 d_ib t_r f_12">100.9277%</div>
            score_div = block.xpath(
                './/div[contains(@class, "music_score_block") and contains(@class, "w_120")]/text()'
            )
            score = score_div[0].strip() if score_div else 'N/A'

            # 获取 DX Score
            # 格式：<div class="music_score_block w_310 m_r_0 d_ib t_r f_12">... 613 / 666</div>
            dx_score_div = block.xpath(
                './/div[contains(@class, "music_score_block") and contains(@class, "w_310")]'
            )
            dx_score = 'N/A'
            if dx_score_div:
                # 提取所有文本节点
                text_nodes = dx_score_div[0].xpath('.//text()')
                # 找到包含 " / " 的文本（格式：613 / 666）
                for text in text_nodes:
                    text = text.strip()
                    if '/' in text:
                        dx_score = text.replace(',', '')
                        break

            # 获取成绩图标
            # 格式：<img src=".../music_icon_sssp.png?ver=1.60">
            score_icon_img = block.xpath('.//img[contains(@class, "p_t_5") and contains(@class, "v_t")]/@src')
            score_icon = _music_icon(score_icon_img, '')

            # 获取 Combo 图标
            # 格式：<img src=".../music_icon_fcp.png?ver=1.60" class="h_45 v_t">
            combo_icon_img = block.xpath('.//img[contains(@class, "h_45 v_t")]/@src')
            combo_icon = _music_icon(combo_icon_img)

            # 获取 Sync 图标
            # 格式：<img src=".../music_icon_sync.png?ver=1.60" class="h_45 m_r_10 v_t">
            sync_icon_img = block.xpath(
                './/img[contains(@class, "h_45") and contains(@class, "m_r_10") and contains(@class, "v_t")]/@src'
            )
            sync_icon = _music_icon(sync_icon_img)

            # 获取最终游玩时间和游玩次数
            # JP格式：<tr><td>最終プレイ日時：</td><td>2024/11/29 15:22</td></tr>
            #         <tr><td>プレイ回数：</td><td>4回</td></tr>
            # EN格式：<tr><td>Last played date：</td><td>2025/01/25 21:07</td></tr>
            #         <tr><td>PLAY COUNT：</td><td>1</td></tr>
            last_play_time = 'N/A'
            play_count = 'N/A'

            table_rows = block.xpath('.//table[contains(@class, "collapse")]//tr')
            for row in table_rows:
                # 获取所有td元素
                tds = row.xpath('.//td')
                if len(tds) >= 2:
                    # 提取每个td的文本内容
                    label_text = ''.join(tds[0].xpath('.//text()')).strip()
                    value_text = ''.join(tds[1].xpath('.//text()')).strip()

                    label_lower = label_text.lower()

                    # 匹配最终游玩时间（日文：最終プレイ日時，英文：Last played date）
                    if (
                        'プレイ日時' in label_text
                        or 'played date' in label_lower
                        or 'last played' in label_lower
                    ):
                        last_play_time = value_text
                    # 匹配游玩次数（日文：プレイ回数，英文：PLAY COUNT/Play Count）
                    elif 'プレイ回数' in label_text or 'play count' in label_lower or 'count' in label_lower:
                        # 去掉可能的后缀
                        play_count = value_text.replace('回', '').replace('times', '').strip()

            single_record.append(
                {
                    'name': title,
                    'difficulty': diff,
                    'type': chart_type,
                    'score': score,
                    'dx_score': dx_score,
                    'score_icon': score_icon,
                    'combo_icon': combo_icon,
                    'sync_icon': sync_icon,
                    'last_play_time': last_play_time,
                    'play_count': play_count,
                }
            )

        return single_record
