"""Account and friend cards, rankings, sync results and bot status."""

from linebot.v3.messaging import FlexContainer, FlexMessage

from modules.config_loader import LINE_ACCOUNT_ID
from modules.i18n import get_user_language, language_catalog, language_label, localized_catalog, select_text
from modules.messages.layout import (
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
from modules.messages.notices import tip_ad_boxes
from modules.messages.text import MESSAGE_TEXTS, friend_error
from modules.user_db import get_user
from modules.user_manager import get_user_timezone


def format_timezone_string(user_id):
    """
    格式化用户时区字符串

    Args:
        user_id: 用户ID

    Returns:
        str: 格式化的时区字符串，如 "(UTC+9)"
    """
    tz_offset = get_user_timezone(user_id)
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


def generate_user_info_flex(user_id):
    """
    生成用户信息 Flex Message

    Args:
        user_id: 用户ID

    Returns:
        FlexMessage: 用户信息 Flex Message
    """
    lang = get_user_language(user_id)
    texts = MESSAGE_TEXTS["user_info_flex_text"]
    user_data = get_user(user_id)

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
            user_id,
            {
                "type": "clipboard",
                "label": select_text(texts['copy_id'], language=lang),
                "clipboardText": user_id,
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
                tz_str = format_timezone_string(user_id)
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
    user_id,
    update_time,
    elapsed_time,
    func_status,
    success=True,
):
    """
    生成更新结果 Flex Message

    Args:
        user_id: 用户ID
        update_time: 更新时间
        elapsed_time: 耗时（秒）
        func_status: 各功能状态字典
        success: 是否成功

    Returns:
        FlexMessage: 更新结果 Flex Message
    """
    lang = get_user_language(user_id)
    texts = MESSAGE_TEXTS["update_result_flex_text"]

    # 格式化耗时
    if elapsed_time < 60:
        elapsed_str = f"{elapsed_time:.2f}s"
    else:
        minutes = int(elapsed_time // 60)
        seconds = elapsed_time % 60
        elapsed_str = f"{minutes}m {seconds:.1f}s"

    failed_statuses = {func_name: status for func_name, status in func_status.items() if not status}
    tz_str = format_timezone_string(user_id)
    accent = COLOR_SUCCESS if success else COLOR_DANGER
    body_contents = [
        standard_product_header(
            select_text(texts['title_success'] if success else texts['title_error'], language=lang),
            "JiETNG",
            accent=accent,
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

    body_contents.extend(tip_ad_boxes(lang))

    alt_text = texts['alt_text_success'] if success else texts['alt_text_error']
    bubble = standard_bubble(body_contents)
    return FlexMessage(
        alt_text=select_text(alt_text, language=lang),
        contents=FlexContainer.from_dict(bubble),
    )


def generate_ranking_flex(user_id, top5, nearby_entries=None, ver="jp"):
    """
    生成 Rating 排行榜 Flex Message（5+7 布局）

    Args:
        user_id: 当前用户ID
        top5: 前5名列表 [{"rank": 1, "name": "xxx", "rating": "15000"}, ...]
        nearby_entries: 以用户为中心的附近名单（用户不在前5时提供），None 表示用户在前5或版本不一致
        ver: 版本 "jp" 或 "intl"

    Returns:
        FlexMessage
    """
    title_text = select_text(MESSAGE_TEXTS["ranking_title_text"], user_id)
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

    alt_text = select_text(MESSAGE_TEXTS["ranking_alt_text"], user_id)
    return FlexMessage(alt_text=alt_text, contents=FlexContainer.from_dict(bubble))


def generate_friend_buttons(user_id, alt_text, friend_list, group_size):
    """
    生成好友列表 Flex Message（极简黑白风格）

    Args:
        alt_text: 替代文本
        friend_list: 好友列表 [{"name": "text", "rating": "text", "friend_id": "text"}]
        group_size: 每页显示的好友数（默认6个）

    Returns:
        FlexMessage
    """
    if not friend_list:
        return friend_error(user_id)

    bubbles = []
    total_pages = (len(friend_list) + group_size - 1) // group_size

    for page_idx in range(0, len(friend_list), group_size):
        group = friend_list[page_idx : page_idx + group_size]
        page_num = page_idx // group_size + 1

        # 创建好友行
        friend_rows = []
        for idx, friend in enumerate(group):
            # 解析信息
            name = friend["name"]
            rating = friend["rating"]
            friend_id = friend["friend_id"]

            # 创建单行（第一个不需要上边距）
            row = {
                "type": "box",
                "layout": "horizontal",
                "spacing": "md",
                "margin": "md" if idx > 0 else "none",
                "contents": [
                    # 左侧：名字和Rating
                    {
                        "type": "box",
                        "layout": "vertical",
                        "flex": 3,
                        "contents": [
                            {
                                "type": "text",
                                "text": name,
                                "size": "sm",
                                "weight": "bold",
                                "wrap": True,
                                "maxLines": 2,
                            },
                            {
                                "type": "text",
                                "text": f"Rating: {rating}",
                                "size": "xs",
                                "color": COLOR_TEXT_MUTED,
                                "margin": "xs",
                            },
                        ],
                    },
                    # 右侧：按钮（只显示符号）
                    round_icon_action(
                        "→",
                        {
                            "type": "uri",
                            "label": "→",
                            "uri": f"https://line.me/R/oaMessage/{LINE_ACCOUNT_ID}/?friend-rcd%20{friend_id}%20",
                        },
                    ),
                ],
            }

            # 添加分隔线（除了最后一个）
            if idx < len(group) - 1:
                friend_rows.append(row)
                friend_rows.append({"type": "separator", "margin": "sm"})
            else:
                friend_rows.append(row)

        # 创建 bubble
        bubble = {
            "type": "bubble",
            "size": "mega",
            "header": standard_header_box(
                alt_text,
                f"Page {page_num}/{total_pages} · {len(group)} friends",
            ),
            "body": {"type": "box", "layout": "vertical", "contents": friend_rows, "paddingAll": "16px"},
        }

        bubbles.append(bubble)

    # 创建 carousel
    if len(bubbles) == 1:
        # 只有一页，直接返回 bubble
        flex_dict = bubbles[0]
    else:
        # 多页，使用 carousel
        flex_dict = {"type": "carousel", "contents": bubbles}

    return FlexMessage(alt_text=alt_text, contents=FlexContainer.from_dict(flex_dict))


def generate_bot_status_flex(
    uptime_str, image_queue_size, web_queue_size, tasks_today, song_count, dxdata_date, user_id=None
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
        user_id: 用户ID（用于多语言）

    Returns:
        FlexMessage: Bot 状态信息
    """
    lang = get_user_language(user_id)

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

    body_contents.extend(tip_ad_boxes(lang))

    bubble = standard_bubble(body_contents)
    return FlexMessage(
        alt_text=select_text(texts['title'], language=lang),
        contents=FlexContainer.from_dict(bubble),
    )
