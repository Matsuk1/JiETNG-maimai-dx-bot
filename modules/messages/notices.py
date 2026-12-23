"""LINE notices, tips and catalog update messages."""

from linebot.v3.messaging import FlexContainer, FlexMessage

from modules.i18n import get_user_language, localized_catalog, select_text
from modules.messages.layout import (
    COLOR_BORDER,
    COLOR_BRAND,
    COLOR_DANGER,
    COLOR_SUCCESS,
    COLOR_SURFACE,
    COLOR_TEXT_PRIMARY,
    COLOR_TEXT_SECONDARY,
    COLOR_TIP,
    COLOR_WARNING,
    flex_action_button,
    standard_bubble,
    standard_product_header,
)
from modules.messages.text import MESSAGE_TEXTS
from modules.notice_manager import get_random_ad, get_random_tip


def tip_ad_boxes(lang):
    boxes = (generate_tip_ad_box(item, lang) for item in (get_random_tip(), get_random_ad()) if item)
    return [box for box in boxes if box]


def get_notice_header(user_id=None):
    """获取公告标题（多语言）"""
    return select_text(MESSAGE_TEXTS["notice_header_text"], user_id)


def _button_action(button, lang):
    kind = button.get('type', 'uri')
    label = select_text(button.get('label', {}), language=lang, default_language='ja')
    if not label:
        defaults = localized_catalog("message_manager.button_labels")
        label = select_text(defaults.get(kind, {}), language=lang, default_language='ja') or 'Go'
    value = button.get('value', '')
    if kind == 'uri':
        return {"type": "uri", "label": f"{label} →", "uri": value}
    return {"type": "message", "label": f"{label} →", "text": value}


def generate_notice_flex(notice_json, user_id=None):
    """
    生成公告 FlexMessage (支持多语言和投票)

    Args:
        notice_json: 公告数据 {"id": "...", "content": {...}, "date": "...", "voting_enabled": bool}
        user_id: 用户ID（用于多语言和投票状态）

    Returns:
        FlexMessage
    """
    # 获取用户语言
    lang = get_user_language(user_id)

    # 标题（多语言）
    title = get_notice_header(user_id)

    # 内容（根据用户语言）
    content_dict = notice_json.get('content', {})
    if isinstance(content_dict, str):
        # 向后兼容旧格式
        content = content_dict
    else:
        content = select_text(content_dict, language=lang, default_language='ja')

    date = notice_json.get('date', '')
    notice_id = notice_json.get('id', '')
    voting_enabled = notice_json.get('voting_enabled', False)

    # 基础body内容
    body_contents = [
        standard_product_header(title, date or None),
        {
            "type": "text",
            "text": content,
            "wrap": True,
            "size": "sm",
            "color": COLOR_TEXT_PRIMARY,
            "margin": "none",
        },
    ]

    # 如果有自定义按钮，添加按钮卡片到body
    if 'button' in notice_json:
        action = _button_action(notice_json['button'], lang)
        action_button = flex_action_button(action, color=COLOR_BRAND)
        action_button["margin"] = "md"
        body_contents.append(action_button)

    # 基础bubble结构
    bubble = standard_bubble(body_contents)
    footer_contents = []

    # 如果启用投票，添加投票按钮
    if voting_enabled and user_id:
        # 投票按钮文本
        vote_labels = localized_catalog("message_manager.vote_labels")

        support_label = select_text(vote_labels['support'], language=lang, default_language='ja')
        oppose_label = select_text(vote_labels['oppose'], language=lang, default_language='ja')

        # 如果已投票，标记选中状态
        support_style = "primary"
        oppose_style = "primary"
        support_color = COLOR_SUCCESS
        oppose_color = COLOR_DANGER

        # 添加投票按钮
        vote_buttons = {
            "type": "box",
            "layout": "horizontal",
            "spacing": "sm",
            "margin": "md",
            "contents": [
                {
                    "type": "button",
                    "action": {
                        "type": "postback",
                        "label": support_label,
                        "data": f"action=vote_notice&notice_id={notice_id}&vote=support",
                    },
                    "style": support_style,
                    "color": support_color,
                    "height": "sm",
                },
                {
                    "type": "button",
                    "action": {
                        "type": "postback",
                        "label": oppose_label,
                        "data": f"action=vote_notice&notice_id={notice_id}&vote=oppose",
                    },
                    "style": oppose_style,
                    "color": oppose_color,
                    "height": "sm",
                },
            ],
        }

        footer_contents.append(vote_buttons)
        footer_contents.append({"type": "separator", "margin": "md"})

    # 添加日期
    if footer_contents:
        bubble["footer"] = {
            "type": "box",
            "layout": "vertical",
            "contents": footer_contents,
            "paddingStart": "20px",
            "paddingEnd": "20px",
            "paddingBottom": "16px",
            "backgroundColor": COLOR_SURFACE,
        }

    return FlexMessage(alt_text=title, contents=FlexContainer.from_dict(bubble))


def build_dxdata_update_message(result, user_id=None):
    """Build the localized update summary for initial and subsequent imports."""

    def text(key, **values):
        translated = select_text(MESSAGE_TEXTS[f"dxdata_{key}_text"], user_id)
        return translated.format(**values) if values else translated

    if not result.get("success"):
        message = result.get("message")
        fetch_failed = "message" not in result or "データ取得失敗" in message or "fetch" in message.lower()
        return text("fetch_failed" if fetch_failed else "parse_failed")

    parts = [text("update_success"), ""]
    stats = result["new_stats"]
    old_stats = result.get("old_stats")
    if old_stats:
        diff = result.get("diff", {})
        for kind in ("songs", "sheets"):
            count = diff.get(f"{kind}_added", 0)
            if count == 0:
                parts.append(text(f"no_new_{kind}"))
            else:
                key = f"new_{kind}" if count > 0 else f"{kind}_decreased"
                parts.append(text(key, count=count))
        parts.extend(
            [
                "",
                text("last_update", timestamp=old_stats["timestamp"]),
                text("current_stats", songs=stats["total_songs"], sheets=stats["total_sheets"]),
            ]
        )
    else:
        parts.extend(
            [
                text("initial_stats_songs", count=stats["total_songs"]),
                text("initial_stats_sheets", count=stats["total_sheets"]),
                "",
                text("first_update"),
            ]
        )
    return "\n".join(parts)


def generate_tip_ad_box(tip_ad, lang):
    """
    生成 Tip/Ad 小容器

    Args:
        tip_ad: tip/ad 数据字典
        lang: 语言代码

    Returns:
        dict: Flex Box 字典
    """
    # 获取对应语言的文本
    text_dict = tip_ad.get('text', {})
    text = str(select_text(text_dict, language=lang, default_language='ja') or '').strip()
    if not text:
        return None

    # 确定颜色和图标
    is_ad = tip_ad.get('type') == 'ad'
    text_color = COLOR_WARNING if is_ad else COLOR_TIP
    icon = "📢" if is_ad else "💡"

    # 构建内容
    box_contents = [
        {
            "type": "box",
            "layout": "horizontal",
            "margin": "lg",
            "contents": [
                {"type": "text", "text": icon, "size": "md", "flex": 0},
                {
                    "type": "text",
                    "text": text,
                    "size": "xs",
                    "wrap": True,
                    "color": COLOR_TEXT_SECONDARY,
                    "flex": 1,
                    "margin": "sm",
                },
            ],
        }
    ]

    # 如果有按钮，添加按钮
    if 'button' in tip_ad:
        action = _button_action(tip_ad['button'], lang)
        # 添加按钮
        box_contents.append(
            {
                "type": "button",
                "action": action,
                "style": "link",
                "height": "sm",
                "color": text_color,
                "margin": "sm",
            }
        )

    # 构建最终的box
    tip_ad_box = {
        "type": "box",
        "layout": "vertical",
        "contents": [
            {"type": "separator", "color": COLOR_BORDER},
            *box_contents,
        ],
        "spacing": "none",
        "paddingTop": "12px",
        "paddingBottom": "8px",
        "margin": "md",
    }

    return tip_ad_box
