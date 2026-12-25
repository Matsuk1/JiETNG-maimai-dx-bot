"""Account and friend cards, rankings, sync results and bot status."""

from shared.catalog import (
    language_catalog,
    language_label,
    localized_catalog,
    normalize_language,
    select_text,
)

from .base import MESSAGE_TEXTS, flex_message, friend_error
from .layout import (
    COLOR_BORDER,
    COLOR_BRAND,
    COLOR_BRAND_STRONG,
    COLOR_DANGER,
    COLOR_SUCCESS,
    COLOR_TEXT_MUTED,
    COLOR_TEXT_PRIMARY,
    COLOR_TEXT_SECONDARY,
    COLOR_WARNING,
    compact_icon_action,
    flex_text,
    help_filter_row,
    metric_card,
    metric_grid,
    round_icon_action,
    section_title,
    standard_bubble,
    standard_header_box,
    standard_help_bubble,
    standard_product_header,
)
from .notices import tip_ad_boxes


def format_timezone_string(tz_offset):
    """
    格式化用户时区字符串

    Args:
        locale: 语言代码

    Returns:
        str: 格式化的时区字符串，如 "(UTC+9)"
    """
    tz_sign = '+' if tz_offset >= 0 else ''
    return f"(UTC{tz_sign}{tz_offset})"


def _update_status_label(func_name, lang):
    status_text_keys = {
        "User Info": "status_user_info",
        "Best Records": "status_best_records",
        "Recent Records": "status_recent_records",
    }
    text_key = status_text_keys.get(func_name)
    if not text_key:
        return func_name
    return select_text(MESSAGE_TEXTS["update_result_flex_text"][text_key], language=lang)


# ============================================================
# 用户信息 Flex Message / User Info Flex Message
# ============================================================


def generate_user_info_flex(locale, *, account_id, user_data, timezone=0):
    """
    生成用户信息 Flex Message

    Args:
        locale: 语言代码

    Returns:
        FlexMessage: 用户信息 Flex Message
    """
    lang = normalize_language(locale)
    texts = MESSAGE_TEXTS["user_info_flex_text"]

    def _info_row(
        label,
        value,
        action=None,
        value_color=COLOR_TEXT_PRIMARY,
        sub_value=None,
        compact_single_line=False,
    ):
        value_text = flex_text(
            str(value),
            size="xs" if compact_single_line else "sm",
            color=value_color,
            weight="bold",
            wrap=not compact_single_line,
        )
        if compact_single_line:
            value_text["adjustMode"] = "shrink-to-fit"
        value_contents = [
            flex_text(label, size="xxs", color=COLOR_TEXT_MUTED),
            value_text,
        ]
        if sub_value:
            value_contents.append(flex_text(str(sub_value), size="xxs", color=COLOR_TEXT_MUTED, margin="xs"))
        value_block = {
            "type": "box",
            "layout": "vertical",
            "spacing": "xs",
            "flex": 1,
            "contents": value_contents,
        }
        contents = [value_block]
        if action:
            copy_icon = compact_icon_action(
                {key: value for key, value in action.items() if key != "label"},
                action.get("label", "Copy"),
            )
            copy_icon["margin"] = "md"
            contents.append(copy_icon)
        return {
            "type": "box",
            "layout": "horizontal",
            "alignItems": "center",
            "paddingTop": "11px",
            "paddingBottom": "11px",
            "contents": contents,
        }

    account_rows = [
        _info_row(
            select_text(texts['user_id_label'], language=lang),
            account_id,
            {
                "type": "clipboard",
                "label": select_text(texts['copy_id'], language=lang),
                "clipboardText": account_id,
            },
            compact_single_line=True,
        )
    ]

    profile_rows = []
    settings_rows = []

    if user_data:
        sega_id_value = user_data.get('sega_id', select_text(texts['not_bound'], language=lang))
        account_rows.append(
            _info_row(
                select_text(texts['sega_id_label'], language=lang),
                sega_id_value,
            )
        )

        personal_info = user_data.get('personal_info') or {}
        if personal_info.get('name'):
            profile_rows.append(
                _info_row(
                    select_text(texts['name_label'], language=lang),
                    personal_info['name'],
                )
            )
        if 'rating' in personal_info:
            rating_value = str(personal_info['rating'])
            rating_sub_value = None
            if 'last_update' in user_data:
                tz_str = format_timezone_string(timezone)
                rating_sub_value = (
                    f"{select_text(texts['last_update_label'], language=lang)} "
                    f"{tz_str}: {user_data['last_update']}"
                )
            profile_rows.append(
                _info_row(
                    select_text(texts['rating_label'], language=lang),
                    rating_value,
                    sub_value=rating_sub_value,
                )
            )

        if "version" in user_data:
            server_text = texts['jp_server'] if user_data['version'] == 'jp' else texts['intl_server']
            settings_rows.append(
                _info_row(
                    select_text(texts['server_label'], language=lang),
                    select_text(server_text, language=lang),
                )
            )

        settings_rows.append(
            _info_row(
                select_text(texts['language_label'], language=lang),
                language_label(lang),
            )
        )
    else:
        account_rows.append(
            _info_row(
                select_text(texts['sega_id_label'], language=lang),
                select_text(texts['not_bound'], language=lang),
                value_color=COLOR_DANGER,
            )
        )

    sections = [
        (
            select_text(texts['account_section'], language=lang),
            account_rows,
        )
    ]
    if profile_rows:
        sections.append(
            (
                select_text(texts['profile_section'], language=lang),
                profile_rows,
            )
        )
    if settings_rows:
        sections.append(
            (
                select_text(texts['settings_section'], language=lang),
                settings_rows,
            )
        )

    return standard_help_bubble(
        title=select_text(texts['title'], language=lang),
        subtitle="JiETNG",
        sections=sections,
        alt_text=select_text(texts['alt_text'], language=lang),
        docs_button=False,
    )


# ============================================================
# 更新结果 Flex Message / Update Result Flex Message
# ============================================================


def generate_update_result_flex(
    locale,
    update_time,
    elapsed_time,
    func_status,
    success=True,
    timezone=0,
    tips=(),
):
    """
    生成更新结果 Flex Message

    Args:
        locale: 语言代码
        update_time: 更新时间
        elapsed_time: 耗时（秒）
        func_status: 各功能状态字典
        success: 是否成功

    Returns:
        FlexMessage: 更新结果 Flex Message
    """
    lang = normalize_language(locale)
    texts = MESSAGE_TEXTS["update_result_flex_text"]

    # 格式化耗时
    if elapsed_time < 60:
        elapsed_str = f"{elapsed_time:.2f}s"
    else:
        minutes = int(elapsed_time // 60)
        seconds = elapsed_time % 60
        elapsed_str = f"{minutes}m {seconds:.1f}s"

    failed_statuses = {func_name: status for func_name, status in func_status.items() if not status}
    tz_str = format_timezone_string(timezone)
    accent = COLOR_SUCCESS if success else COLOR_DANGER
    body_contents = [
        standard_product_header(
            select_text(texts['title_success'] if success else texts['title_error'], language=lang),
            "JiETNG",
            accent=accent,
            padding_bottom="11px",
        ),
        {
            "type": "box",
            "layout": "vertical",
            "spacing": "sm",
            "contents": metric_grid(
                [
                    metric_card(
                        f"{select_text(texts['update_time_label'], language=lang)} {tz_str}",
                        update_time,
                    ),
                    metric_card(
                        select_text(texts['elapsed_time_label'], language=lang),
                        elapsed_str,
                        value_color=accent,
                    ),
                ]
            ),
        },
    ]
    if failed_statuses:
        failed_rows = []
        for func_name, _status in failed_statuses.items():
            status_text = select_text(texts['failed'], language=lang)
            func_label = _update_status_label(func_name, lang)
            failed_rows.append(help_filter_row(func_label, status_text))
        body_contents.append(
            section_title(select_text(texts['status_label'], language=lang), accent=COLOR_DANGER)
        )
        body_contents.append(
            {
                "type": "box",
                "layout": "vertical",
                "spacing": "sm",
                "contents": failed_rows,
            }
        )

    body_contents.extend(tip_ad_boxes(lang, tips))

    alt_text = texts['alt_text_success'] if success else texts['alt_text_error']
    bubble = standard_bubble(body_contents, padding="18px")
    return flex_message(
        alt_text=select_text(alt_text, language=lang),
        contents=bubble,
    )


def generate_ranking_flex(locale, top5, nearby_entries=None, ver="jp"):
    """
    生成 Rating 排行榜 Flex Message（5+7 布局）

    Args:
        locale: 当前用户ID
        top5: 前5名列表 [{"rank": 1, "name": "xxx", "rating": "15000"}, ...]
        nearby_entries: 以用户为中心的附近名单（用户不在前5时提供），None 表示用户在前5或版本不一致
        ver: 版本 "jp" 或 "intl"

    Returns:
        FlexMessage
    """
    title_text = select_text(MESSAGE_TEXTS["ranking_title_text"], locale)
    ver_label = "JP" if ver == "jp" else "INTL"

    header = standard_header_box(title_text, ver_label)

    body_contents = [{"type": "separator", "color": COLOR_BORDER}]

    def make_row(entry, highlight=False):
        rank = entry["rank"]
        name = entry["name"]
        rating = entry["rating"]

        row_contents = [
            {
                "type": "text",
                "text": f"#{rank}",
                "size": "sm",
                "weight": "bold",
                "color": COLOR_TEXT_PRIMARY,
                "flex": 0,
                "contents": [],
            },
            {
                "type": "text",
                "text": name,
                "size": "sm",
                "color": COLOR_TEXT_PRIMARY,
                "flex": 3,
                "wrap": True,
                "maxLines": 1,
            },
            {
                "type": "text",
                "text": str(rating),
                "size": "sm",
                "color": COLOR_TEXT_SECONDARY,
                "flex": 0,
                "align": "end",
            },
        ]

        row = {
            "type": "box",
            "layout": "horizontal",
            "spacing": "md",
            "contents": row_contents,
            "paddingAll": "8px",
        }

        if highlight:
            row_contents[0]["color"] = COLOR_BRAND_STRONG
            row_contents[1]["color"] = COLOR_BRAND_STRONG
            row_contents[1]["weight"] = "bold"
            row_contents[2]["color"] = COLOR_BRAND_STRONG

        return row

    # 渲染前5名
    for i, entry in enumerate(top5):
        body_contents.append(make_row(entry, highlight=entry.get("is_user", False)))
        if i < len(top5) - 1:
            body_contents.append({"type": "separator", "color": COLOR_BORDER})

    # 用户不在前5，显示虚线分割 + 以用户为中心的附近名单
    if nearby_entries:
        body_contents.append(
            {
                "type": "box",
                "layout": "vertical",
                "contents": [
                    {
                        "type": "text",
                        "text": "· · · · · · · · · · · · · · · · · · · · · · · · · · · · · ·",
                        "size": "xxs",
                        "color": COLOR_TEXT_MUTED,
                        "align": "center",
                    }
                ],
                "margin": "sm",
            }
        )
        for i, entry in enumerate(nearby_entries):
            body_contents.append(make_row(entry, highlight=entry.get("is_user", False)))
            if i < len(nearby_entries) - 1:
                body_contents.append({"type": "separator", "color": COLOR_BORDER})

    body = {
        "type": "box",
        "layout": "vertical",
        "contents": body_contents,
        "paddingStart": "12px",
        "paddingEnd": "12px",
        "paddingBottom": "12px",
        "paddingTop": "4px",
    }

    bubble = {"type": "bubble", "size": "mega", "header": header, "body": body}

    alt_text = select_text(MESSAGE_TEXTS["ranking_alt_text"], locale)
    return flex_message(alt_text=alt_text, contents=bubble)


def generate_friend_buttons(locale, alt_text, friend_list, *, page=1, pages=1):
    if not friend_list:
        return friend_error(locale)
    count = len(friend_list)
    size = 10 if count <= 10 else 8 if 14 < count <= 16 else 9 if 17 <= count <= 18 else 7
    bubbles = []
    for offset in range(0, count, size):
        group = friend_list[offset:offset + size]
        rows = []
        for friend in group:
            if rows:
                rows.append(dict(type="separator", margin="sm"))
            draft = dict(type="postback", data="draft:fr", inputOption="openKeyboard",
                         fillInText=f'fr {friend["friend_id"]}')
            rows.append(dict(
                type="box", layout="horizontal", spacing="md", margin="md" if rows else "none",
                contents=[
                    dict(type="box", layout="vertical", flex=3, contents=[
                        dict(type="text", text=friend["name"], size="sm", weight="bold",
                             wrap=True, maxLines=2),
                        dict(type="text", text=f'Rating: {friend["rating"]}', size="xs",
                             color=COLOR_TEXT_MUTED, margin="xs"),
                    ]),
                    round_icon_action("→", draft),
                ],
            ))
        subtitle = f"Page {len(bubbles)+1}/{(count + size - 1)//size} · {len(group)} friends"
        header = standard_header_box(alt_text, subtitle)
        header.update(paddingStart="20px", paddingEnd="20px", paddingTop="18px")
        header["contents"].append(dict(
            type="box", layout="vertical", width="32px", height="3px", margin="md",
            cornerRadius="2px", backgroundColor=COLOR_BRAND, contents=[dict(type="filler")],
        ))
        bubbles.append(dict(type="bubble", size="mega", header=header,
                            body=dict(type="box", layout="vertical", contents=rows, paddingAll="16px")))
    if pages > 1:
        rows.append(dict(type="box", layout="horizontal", spacing="sm", margin="sm", contents=[
            dict(type="button", style="secondary", height="sm",
                 action=dict(type="postback", label=label, data=f"friends {target}"))
            for target, label in ((page - 1, f"← {page-1}"), (page + 1, f"{page+1} →"))
            if 1 <= target <= pages
        ]))
    content = bubbles[0] if len(bubbles) == 1 else dict(type="carousel", contents=bubbles)
    return flex_message(alt_text=alt_text, contents=content)


def generate_bot_status_flex(
    uptime_str, image_queue_size, web_queue_size, tasks_today, song_count, dxdata_date, locale=None, tips=()
):
    """
    生成 Bot 状态信息 Flex Message

    Args:
        uptime_str: 运行时长字符串（如 "1d 4h 22m"）
        image_queue_size: 图片队列当前排队任务数
        web_queue_size: web 队列当前排队任务数
        tasks_today: 今日已处理 image_gen 任务数
        song_count: dxdata 中的歌曲总数
        dxdata_date: dxdata 文件 mtime 的日期字符串（YYYY-MM-DD）
        locale: 语言代码

    Returns:
        FlexMessage: Bot 状态信息
    """
    lang = normalize_language(locale)

    texts = localized_catalog("message_manager.service_status")
    # "曲" / songs / 首
    song_unit = select_text(language_catalog("message_manager.song_unit"), language=lang)

    queue_text = f"Image {image_queue_size}\nWeb {web_queue_size}"
    songs_text = f"{song_count} {song_unit}\n{dxdata_date}"

    queue_busy = (image_queue_size + web_queue_size) > 0
    queue_color = COLOR_WARNING if queue_busy else COLOR_SUCCESS
    body_contents = [
        standard_product_header(
            select_text(texts['title'], language=lang),
            "JiETNG",
            accent=COLOR_BRAND,
        ),
        {
            "type": "box",
            "layout": "vertical",
            "spacing": "sm",
            "contents": metric_grid(
                [
                    metric_card(select_text(texts['uptime'], language=lang), uptime_str),
                    metric_card(
                        select_text(texts['queue'], language=lang), queue_text, value_color=queue_color
                    ),
                    metric_card(
                        select_text(texts['tasks_today'], language=lang),
                        str(tasks_today),
                        value_color=COLOR_BRAND,
                    ),
                    metric_card(select_text(texts['songs'], language=lang), songs_text),
                ]
            ),
        },
    ]

    body_contents.extend(tip_ad_boxes(lang, tips))

    bubble = standard_bubble(body_contents)
    return flex_message(
        alt_text=select_text(texts['title'], language=lang),
        contents=bubble,
    )
