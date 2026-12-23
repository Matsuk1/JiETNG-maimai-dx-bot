"""Song lists, search results, quick replies and rating rows."""

from urllib.parse import quote

from linebot.v3.messaging import (
    FlexContainer,
    FlexMessage,
    ImageMessage,
    PostbackAction,
    QuickReply,
    QuickReplyItem,
)

from modules.config_loader import LINE_ACCOUNT_ID
from modules.i18n import (
    format_catalog,
    get_user_language,
    select_text,
)
from modules.messages.layout import (
    COLOR_BORDER,
    COLOR_BRAND,
    COLOR_BRAND_SOFT,
    COLOR_SURFACE,
    COLOR_TEXT_MUTED,
    COLOR_TEXT_PRIMARY,
    COLOR_TEXT_SECONDARY,
    pill_action_box,
    round_icon_action,
    song_type_icon,
    standard_header_box,
)
from modules.messages.text import MESSAGE_TEXTS


def generate_song_image_message(song_id, image_url, preview_url=None, user_id=None, mode='info'):
    """Attach localized song actions to a native image message."""
    actions = (
        [('view_record_button_text', 'search-record')]
        if mode == 'info'
        else [('view_info_button_text', 'search-song')]
    )
    return ImageMessage(
        original_content_url=image_url,
        preview_image_url=preview_url or image_url,
        quick_reply=QuickReply(
            items=[
                QuickReplyItem(
                    action=PostbackAction(
                        label=select_text(MESSAGE_TEXTS[label_key], user_id),
                        data=f"{command} {song_id}",
                    )
                )
                for label_key, command in actions
            ]
        ),
    )


def _song_row(song, subtitle, command, *, first):
    song_title = song.get('title', 'Unknown')
    song_type = song.get('type', '')
    type_icon = song_type_icon(song_type, width="42px", height="12px")
    title_contents = [
        {
            "type": "text",
            "text": song_title,
            "size": "sm",
            "weight": "bold",
            "color": COLOR_TEXT_PRIMARY,
            "wrap": True,
            "maxLines": 2,
            "flex": 1,
        }
    ]
    if type_icon:
        title_contents.append(type_icon)

    row = {
        "type": "box",
        "layout": "horizontal",
        "spacing": "md",
        "margin": "md" if not first else "none",
        "contents": [
            {
                "type": "box",
                "layout": "vertical",
                "flex": 3,
                "contents": [
                    {
                        "type": "box",
                        "layout": "horizontal",
                        "spacing": "xs",
                        "alignItems": "flex-end",
                        "contents": title_contents,
                    },
                    {
                        "type": "text",
                        "text": subtitle,
                        "size": "xs",
                        "color": COLOR_TEXT_MUTED,
                        "margin": "xs",
                        "wrap": True,
                        "maxLines": 1,
                    },
                ],
            },
            round_icon_action("→", {"type": "postback", "label": "→", "data": command}),
        ],
    }
    return row


def _song_list_message(title, subtitle, rows):
    bubble = {
        "type": "bubble",
        "size": "mega",
        "header": standard_header_box(title, subtitle),
        "body": {
            "type": "box",
            "layout": "vertical",
            "contents": rows,
            "paddingAll": "16px",
            "backgroundColor": COLOR_SURFACE,
        },
        "styles": {"body": {"backgroundColor": COLOR_SURFACE}},
    }

    return FlexMessage(alt_text=title, contents=FlexContainer.from_dict(bubble))


def generate_search_results_flex(user_id, matching_songs, search_type='song', id_use=None):
    """显示前 20 条搜索结果，每首歌使用独立的一次性图片按钮。"""
    language = get_user_language(user_id)
    command = 'search-song' if search_type == 'song' else 'search-record'
    suffix = f"&id_use={id_use}" if id_use and search_type == 'record' else ''
    title = select_text(
        format_catalog(f"message_manager.search_titles.{search_type}", count=len(matching_songs)),
        language=language,
        default_language='ja',
    )
    rows = []
    for song in matching_songs[:20]:
        if rows:
            rows.append({"type": "separator", "margin": "sm"})
        rows.append(
            _song_row(
                song,
                song.get('artist') or '-',
                f"{command} {song.get('id', '')}{suffix}",
                first=not rows,
            )
        )
    return _song_list_message(title, "JiETNG", rows)


def _song_subtitle(song, command_prefix, matched_sheets_map):
    difficulty_label_map = {
        'basic': 'BAS',
        'advanced': 'ADV',
        'expert': 'EXP',
        'master': 'MAS',
        'remaster': 'ReMAS',
    }

    song_id = song.get('id', '')
    if matched_sheets_map and song_id in matched_sheets_map:
        sheets = matched_sheets_map[song_id]
        designers = []
        for s in sheets:
            diff_label = difficulty_label_map.get(s.get('difficulty', ''), s.get('difficulty', ''))
            designer_name = s.get('noteDesigner', '')
            designers.append(f"{designer_name} [{diff_label}]")
        sub_text = ' / '.join(designers)
    elif command_prefix == "bpm":
        sub_text = f"BPM: {song.get('bpm', '-')}"
    else:
        sub_text = song.get('artist') or '-'

    return sub_text


def generate_song_list_flex(
    user_id, title, matching_songs, page, command_prefix, query, matched_sheets_map=None
):
    """
    生成歌曲列表 Flex Message（黑白简约风，歌曲搜索列表共用）

    Args:
        user_id: 用户ID
        title: 列表标题
        matching_songs: 匹配的歌曲列表
        page: 当前页码（从1开始）
        command_prefix: 翻页命令前缀（如 "artist"、"designer" 或 "bpm"）
        query: 搜索关键词
        matched_sheets_map: designer 模式下的匹配谱面映射 {song_id: [sheet, ...]}

    Returns:
        FlexMessage: 歌曲列表
    """
    page_size = 15
    total = len(matching_songs)
    total_pages = max(1, (total + page_size - 1) // page_size)
    page = max(1, min(page, total_pages))

    start = (page - 1) * page_size
    end = start + page_size
    has_next = end < total

    page_songs = matching_songs[start:end]
    song_rows = []
    for song in page_songs:
        if song_rows:
            song_rows.append({"type": "separator", "margin": "sm"})
        song_rows.append(
            _song_row(
                song,
                _song_subtitle(song, command_prefix, matched_sheets_map),
                f"search-song {song.get('id', '')}",
                first=not song_rows,
            )
        )

    # 翻页按钮
    if has_next:
        song_rows.append({"type": "separator", "margin": "sm"})
        next_page = page + 1
        song_rows.append(
            pill_action_box(
                f"Next Page ({next_page}/{total_pages})",
                {
                    "type": "postback",
                    "label": f"Next Page ({next_page}/{total_pages})",
                    "data": f"{command_prefix} {query} {next_page}",
                    "displayText": f"{command_prefix} {query} {next_page}",
                },
                bg_color=COLOR_BRAND,
                margin="md",
            )
        )

    # 跳转按钮（多页时显示）
    if total_pages > 1:
        jump_text = f"{command_prefix} {query} "
        song_rows.append(
            pill_action_box(
                f"Go to ... (1~{total_pages})",
                {
                    "type": "uri",
                    "label": f"Go to ... (1~{total_pages})",
                    "uri": f"https://line.me/R/oaMessage/{LINE_ACCOUNT_ID}/?{quote(jump_text)}",
                },
                bg_color=COLOR_BRAND_SOFT,
                text_color=COLOR_BRAND,
                margin="sm",
            )
        )

    return _song_list_message(title, f"Page {page}/{total_pages} · {total} songs", song_rows)


def generate_rc_flex(level: float, rc_data: list, user_id=None):
    """
    生成 Rating Constant 对照表 Flex Message

    Args:
        level: 谱面定数 (如 14.5)
        rc_data: Rating 对照数据列表 [(score, rating), ...]
        user_id: 用户ID（用于多语言）

    Returns:
        FlexMessage: Rating 对照表
    """
    language = get_user_language(user_id)

    # 标题文本
    title_texts = format_catalog("message_manager.rating_chart_title", level=level)
    title_text = select_text(title_texts, language=language, default_language='ja')

    # 按达成率整数部分分组（100.xxxx、99.xxxx、98.xxxx...）
    score_groups = {}
    for score, rating in rc_data:
        score_int = int(score)
        if score_int not in score_groups:
            score_groups[score_int] = []
        score_groups[score_int].append((score, rating))

    # 获取所有达成率整数值并倒序排列（从高到低）
    sorted_score_ints = sorted(score_groups.keys(), reverse=True)

    # 构建单列内容
    content_rows = []

    for i, score_int in enumerate(sorted_score_ints):
        entries = score_groups[score_int]

        # 当整数部分变化时，添加分隔线（第一组除外）
        if i > 0:
            content_rows.append({"type": "separator", "margin": "md", "color": COLOR_BORDER})

        # 按达成率倒序排列
        entries.sort(key=lambda x: x[0], reverse=True)

        # 达成率列表
        for score, rating in entries:
            score_text = f"{score:.4f}%"
            is_special = score_text in [
                "100.5000%",
                "100.0000%",
                "99.5000%",
                "99.0000%",
                "98.0000%",
                "97.0000%",
            ]

            content_rows.append(
                {
                    "type": "box",
                    "layout": "horizontal",
                    "contents": [
                        {
                            "type": "text",
                            "text": score_text,
                            "size": "sm",
                            "color": COLOR_TEXT_PRIMARY if is_special else COLOR_TEXT_SECONDARY,
                            "align": "start",
                        },
                        {
                            "type": "text",
                            "text": "→",
                            "size": "sm",
                            "color": COLOR_TEXT_PRIMARY if is_special else COLOR_TEXT_MUTED,
                            "align": "center",
                        },
                        {
                            "type": "text",
                            "text": f"{rating}",
                            "size": "sm",
                            "color": COLOR_TEXT_PRIMARY if is_special else COLOR_TEXT_SECONDARY,
                            "align": "end",
                        },
                    ],
                    "margin": "xs",
                    "spacing": "md",
                }
            )

    # 构建 bubble
    bubble = {
        "type": "bubble",
        "size": "mega",
        "header": standard_header_box(title_text, "Rating Constant", accent=COLOR_BRAND),
        "body": {"type": "box", "layout": "vertical", "contents": content_rows, "paddingAll": "16px"},
    }

    return FlexMessage(alt_text=title_text, contents=FlexContainer.from_dict(bubble))
