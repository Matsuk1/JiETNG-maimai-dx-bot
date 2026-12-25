"""Official version lists for catalog audits."""

import asyncio
import re
from urllib.parse import urlencode

import aiohttp

from modules.maimai.charts import chart_type_from_icons
from modules.maimai.transport import _create_session, _mobile_base, fetch_dom
from modules.maimai_utils import normalize


def _parse_music_chart_blocks(dom):
    """Read the title and chart type from the official version page."""
    rows = []
    for name in dom.xpath('//div[contains(concat(" ", normalize-space(@class), " "), " music_name_block ")]'):
        block = next(
            (
                parent
                for parent in name.iterancestors()
                if re.search(
                    r'music_(?:basic|advanced|expert|master|remaster)_score_back', parent.get('class', '')
                )
            ),
            None,
        )
        if block is None:
            raise RuntimeError("Cannot identify chart difficulty on music version page")
        difficulty = re.search(
            r'music_(basic|advanced|expert|master|remaster)_score_back', block.get('class')
        ).group(1)
        icons = block.xpath('.//img[contains(@class, "music_kind_icon")]/@src')
        chart_type = chart_type_from_icons(icons, None)
        raw_title = ''.join(name.itertext())
        # The official song named U+3000 is intentionally blank.
        title = normalize(raw_title) or ('\u3000' if raw_title == '\u3000' else '')
        if not chart_type or not title:
            raise RuntimeError("Cannot identify chart title/type on music version page")
        rows.append({'position': len(rows) + 1, 'title': title, 'type': chart_type, 'difficulty': difficulty})
    # An empty result must never silently pass a data audit.
    if not rows:
        raise RuntimeError("No charts parsed; check filters/page structure")
    # Distinct songs can share title/type/difficulty (e.g. the two STD Links).
    # Preserve both positions; auditing skips ambiguous matches.
    return rows


def parse_music_version_options(dom):
    if dom is None or isinstance(dom, str):
        raise RuntimeError('Music version page unavailable (login expired or maintenance)')
    if 'too many access' in ''.join(dom.itertext()).lower():
        raise RuntimeError('Official site rate limit: please try again later')
    options = {}
    for node in dom.xpath('//select[@name="version"]/option'):
        value = node.get('value', '')
        label = normalize(''.join(node.itertext()))
        if (
            value.isdigit()
            and value != "99"
            and label
            and not re.search(r"全て|すべて|全バージョン|all versions|^all$", label, re.I)
        ):
            options[value] = label
    if not options:
        raise RuntimeError('Music version selector missing; login expired or page structure changed')
    return options


def parse_music_version_records(dom, version_id):
    options = parse_music_version_options(dom)
    selected = dom.xpath('//select[@name="version"]/option[@selected]/@value')
    if version_id not in options or selected and selected != [version_id]:
        raise RuntimeError('Server returned a different music version')
    rows = _parse_music_chart_blocks(dom)
    if any(row['difficulty'] != 'master' for row in rows):
        raise RuntimeError('Music version page returned a different difficulty than MASTER')
    return rows


async def get_music_version_lists(cookies: dict, ver='intl'):
    """Read each release's MASTER list to identify song/type release versions."""
    if ver != 'intl':
        raise ValueError('Official version lookup is INTL only')
    base = f"{_mobile_base(ver)}/record/musicVersion/search/"
    async with _create_session(
        cookies, limit=1, timeout=aiohttp.ClientTimeout(total=30, connect=10)
    ) as session:
        first = await fetch_dom(session, base.removesuffix("search/"), ver)
        options = parse_music_version_options(first)
        results = []
        for version_id, label in options.items():
            url = base + '?' + urlencode({'version': version_id, 'diff': 3})
            if results:
                await asyncio.sleep(1)
            dom = await fetch_dom(session, url, ver)
            charts = parse_music_version_records(dom, version_id)
            results.append(
                {
                    'version_id': version_id,
                    'version': label,
                    'url': url,
                    'charts': charts,
                }
            )
        return results
