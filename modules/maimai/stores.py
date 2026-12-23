"""Arcade location search across the supported regions."""

import asyncio
import logging
import re

from modules.maimai.transport import _create_session, fetch_dom

logger = logging.getLogger(__name__)

_DIST_RE = re.compile(r"([\d.]+)\s*(km|m)\b", re.IGNORECASE)


def _parse_distance_meters(s: str) -> float:
    """'1.2 km' / '300 m' / '約 1.2 km' → 米；解析失败返回 +inf 排到末尾"""
    if not s:
        return float('inf')
    m = _DIST_RE.search(s)
    if not m:
        return float('inf')
    try:
        value = float(m.group(1))
    except ValueError:
        return float('inf')
    return value * 1000 if m.group(2).lower() == 'km' else value


def extract_onclick_url_from_button(li, keyword):
    btn = li.xpath(f'.//button[contains(@class, "{keyword}")]/@onclick')
    if btn:
        return btn[0].split("'")[1]

    all_buttons = li.xpath('.//button')
    for b in all_buttons:
        text = "".join(b.xpath('.//text()')).strip()
        if "GoogleMap" in text or "Details" in text:
            onclick = b.attrib.get("onclick", "")
            if "window.open" in onclick or "location.href" in onclick:
                return onclick.split("'")[1]
    return ""


async def _fetch_stores_for_ver(lat, lng, ver):
    """单一版本的店铺查询（jp=gm96 / intl=gm98）。内部 helper。"""
    version_num = "98" if ver == "intl" else "96"
    url = f"https://location.am-all.net/alm/location?gm={version_num}&lat={lat}&lng={lng}"

    async with _create_session() as session:
        dom = await fetch_dom(session, url, ver)

        if dom is None:
            return []
        if dom == "MAINTENANCE":
            return "MAINTENANCE"

        stores = []
        li_elements = dom.xpath('//ul[@class="store_list"]/li')

        for li in li_elements:
            name = li.xpath('.//span[@class="store_name"]/text()')
            address = li.xpath('.//span[@class="store_address"][1]/text()')
            distance = li.xpath('.//span[@class="store_address"][2]/text()')

            map_url = extract_onclick_url_from_button(li, "store_bt_google_map_en")
            map_url = map_url.split('@')[0] if '@' in map_url else map_url
            details_url = extract_onclick_url_from_button(li, "bt_details_en")

            # 确保 map_url 是有效的 URL
            if map_url:
                if map_url.startswith("//"):
                    map_url = "https:" + map_url
                elif not map_url.startswith("http"):
                    map_url = ""

            # 确保 details_url 是有效的 URL
            if details_url:
                if details_url.startswith("shop"):
                    details_url = "https://location.am-all.net/alm/" + details_url
                elif not details_url.startswith("http"):
                    details_url = ""

            stores.append(
                {
                    "name": name[0].strip() if name else "",
                    "address": address[0].strip() if address else "",
                    "distance": distance[0].strip() if distance else "",
                    "map_url": map_url,
                    "details_url": details_url,
                }
            )

        return stores


async def get_nearby_maimai_stores(lat, lng):
    """异步查询附近机厅 —— 同时拉 jp + intl 两数据源合并去重 + 按距离升序排序。

    返回规则：
      - 两端都 MAINTENANCE → "MAINTENANCE"
      - 仅一端 MAINTENANCE / 异常 → 用另一端的数据
      - 按 (name, address) 严格去重；按距离升序（无法解析的距离排到末尾）

    Args:
        lat: 纬度
        lng: 经度

    Returns:
        list[dict] 店铺列表，或 "MAINTENANCE" 字符串
    """
    results = await asyncio.gather(
        _fetch_stores_for_ver(lat, lng, "jp"),
        _fetch_stores_for_ver(lat, lng, "intl"),
        return_exceptions=True,
    )
    jp_stores, intl_stores = results

    if isinstance(jp_stores, Exception):
        logger.error(f"[Stores] jp fetch failed: {jp_stores}")
        jp_stores = []
    if isinstance(intl_stores, Exception):
        logger.error(f"[Stores] intl fetch failed: {intl_stores}")
        intl_stores = []

    jp_maint = jp_stores == "MAINTENANCE"
    intl_maint = intl_stores == "MAINTENANCE"
    if jp_maint and intl_maint:
        return "MAINTENANCE"

    merged = []
    if not jp_maint and isinstance(jp_stores, list):
        merged.extend(jp_stores)
    if not intl_maint and isinstance(intl_stores, list):
        merged.extend(intl_stores)

    # 去重：同名 + 同地址只留先到的一条（跨语言同店难可靠识别，仅去严格相同项）
    seen = set()
    unique = []
    for s in merged:
        key = (s.get('name', '').strip(), s.get('address', '').strip())
        if not key[0] or key in seen:
            continue
        seen.add(key)
        unique.append(s)

    unique.sort(key=lambda s: _parse_distance_meters(s.get('distance', '')))
    return unique
