"""Shared LINE Flex layout components, independent of business data loading."""

from shared.catalog import localized_catalog, select_text

from .base import flex_message

COLOR_TEXT_PRIMARY = "#292724"
COLOR_TEXT_SECONDARY = "#56514B"
COLOR_TEXT_MUTED = "#7F7970"
COLOR_TEXT_INVERSE = "#FFFAF7"
COLOR_SUCCESS = "#2F7D64"
COLOR_DANGER = "#B74E4E"
COLOR_WARNING = "#A86B22"
COLOR_BRAND = "#C96442"
COLOR_BRAND_STRONG = "#A84D31"
COLOR_BRAND_SOFT = "#F6E7E0"
COLOR_TIP = "#765A46"
COLOR_TIP_BG = "#F3ECE6"
COLOR_AD_BG = "#F8EDDB"
COLOR_SURFACE = "#FFFDF9"
COLOR_SURFACE_SOFT = "#F6F2ED"
COLOR_BORDER = "#DED8D0"

HELP_UI_TEXT = localized_catalog("message_manager.help_ui")


def help_ui(key, locale=None):
    return select_text(HELP_UI_TEXT[key], locale)


def flex_text(text, size="sm", color=COLOR_TEXT_PRIMARY, weight=None, wrap=True, margin=None, align=None):
    node = {
        "type": "text",
        "text": text,
        "size": size,
        "color": color,
        "wrap": wrap,
    }
    if weight:
        node["weight"] = weight
    if margin:
        node["margin"] = margin
    if align:
        node["align"] = align
    return node


def pill(text, color=COLOR_BRAND_STRONG, bg_color=COLOR_BRAND_SOFT):
    return {
        "type": "box",
        "layout": "vertical",
        "backgroundColor": bg_color,
        "cornerRadius": "6px",
        "paddingTop": "3px",
        "paddingBottom": "3px",
        "paddingStart": "8px",
        "paddingEnd": "8px",
        "contents": [flex_text(text, size="xxs", color=color, weight="bold", align="center", wrap=False)],
    }


def section_title(title, accent=COLOR_BRAND):
    return {
        "type": "box",
        "layout": "horizontal",
        "spacing": "xs",
        "alignItems": "center",
        "margin": "md",
        "contents": [
            {
                "type": "box",
                "layout": "vertical",
                "width": "2px",
                "height": "14px",
                "cornerRadius": "2px",
                "backgroundColor": accent,
                "justifyContent": "center",
                "alignItems": "center",
                "contents": [{"type": "filler"}],
            },
            flex_text(title, size="xs", color=COLOR_TEXT_PRIMARY, weight="bold"),
        ],
    }


def help_filter_row(label, desc, example=None):
    contents = [
        flex_text(label, size="xxs", color=COLOR_BRAND_STRONG, weight="bold"),
        flex_text(desc, size="xxs", color=COLOR_TEXT_SECONDARY, margin="xs"),
    ]
    if example:
        contents.append(flex_text(f"↳ {example}", size="xxs", color=COLOR_TEXT_MUTED, margin="xs"))
    return {
        "type": "box",
        "layout": "vertical",
        "paddingTop": "7px",
        "paddingBottom": "7px",
        "contents": contents,
    }


def body_row(desc):
    return {
        "type": "box",
        "layout": "vertical",
        "paddingTop": "9px",
        "paddingBottom": "9px",
        "contents": [
            flex_text(desc, size="xxs", color=COLOR_TEXT_SECONDARY),
        ],
    }


def help_docs_footer(locale=None, *, commands=False):
    from shared.catalog import normalize_language

    lang = normalize_language(locale)
    label = {
        "zh": "使用指南",
        "zh-tw": "使用指南",
        "ja": "使い方",
        "ko": "사용 가이드",
        "en": "User guide",
    }.get(lang, "User guide")
    if commands:
        label = {"zh":"命令介绍", "zh-tw":"指令介紹", "ja":"コマンド一覧", "ko":"명령어 안내"}.get(lang, "Command reference")
    return {
        "type": "box",
        "layout": "vertical",
        "paddingAll": "16px",
        "paddingTop": "0px",
        "contents": [
            {
                "type": "box",
                "layout": "vertical",
                "backgroundColor": "#FAF0EB",
                "cornerRadius": "10px",
                "paddingAll": "12px",
                "contents": [
                    dict(type="text", text=f"{label}  ↗", align="center", weight="bold",
                         color="#A35535", size="sm", wrap=False),
                ],
                "action": dict(
                    type="uri", label=label, uri=f"https://jietng.org/{lang}/guide/commands" if commands else f"https://jietng.org/{lang}/guide/getting-started"
                ),
            }
        ],
    }


def standard_bubble(contents, size="mega"):
    return {
        "type": "bubble",
        "size": size,
        "body": {
            "type": "box",
            "layout": "vertical",
            "spacing": "none",
            "paddingAll": "14px" if size == "kilo" else "18px",
            "backgroundColor": COLOR_SURFACE,
            "contents": contents,
        },
        "styles": {
            "body": {"backgroundColor": COLOR_SURFACE},
            "footer": {"backgroundColor": COLOR_SURFACE},
        },
    }


def standard_help_bubble(title, subtitle, sections, alt_text, locale=None, docs_button=True):
    body_contents = [
        standard_product_header(title, subtitle),
    ]
    for title, rows in sections:
        body_contents.append(section_title(title))
        body_contents.append(separated_row_group(rows))
    bubble = standard_bubble(body_contents)
    if docs_button:
        bubble["footer"] = help_docs_footer(locale)
    return flex_message(
        alt_text=alt_text,
        contents=bubble,
    )


def standard_header_box(title, subtitle=None, accent=COLOR_BRAND, title_color=COLOR_TEXT_PRIMARY):
    contents = [
        flex_text(title, size="lg", color=title_color, weight="bold"),
    ]
    if subtitle and subtitle != "JiETNG":
        contents.append(flex_text(subtitle, size="xs", color=COLOR_TEXT_MUTED, margin="xs"))
    contents.append(
        {
            "type": "box",
            "layout": "vertical",
            "width": "32px",
            "height": "3px",
            "margin": "md",
            "cornerRadius": "2px",
            "backgroundColor": accent,
            "contents": [{"type": "filler"}],
        }
    )
    return {
        "type": "box",
        "layout": "vertical",
        "spacing": "xs",
        "paddingStart": "20px",
        "paddingEnd": "20px",
        "paddingTop": "18px",
        "paddingBottom": "10px",
        "backgroundColor": COLOR_SURFACE,
        "contents": contents,
    }


def standard_product_header(title, subtitle=None, accent=COLOR_BRAND):
    """Sparse editorial header shared by user-facing command and help cards."""
    heading = {
        "type": "box",
        "layout": "vertical",
        "spacing": "sm",
        "paddingStart": "2px",
        "paddingEnd": "2px",
        "paddingTop": "2px",
        "paddingBottom": "11px",
        "contents": [
            flex_text(title, size="lg", color=COLOR_TEXT_PRIMARY, weight="bold"),
        ],
    }
    if subtitle and subtitle != "JiETNG":
        heading["contents"].append(flex_text(subtitle, size="xs", color=COLOR_TEXT_MUTED))
    return heading


def separated_row_group(rows):
    """Use whitespace and hairline separators instead of a stack of mini cards."""
    contents = []
    for index, row in enumerate(rows):
        if index:
            contents.append({"type": "separator", "color": COLOR_BORDER})
        contents.append(row)
    return {
        "type": "box",
        "layout": "vertical",
        "paddingStart": "2px",
        "paddingEnd": "2px",
        "contents": contents,
    }


def song_type_icon(chart_type, width="42px", height="12px", margin=None):
    normalized = str(chart_type or "").lower()
    if normalized == "std":
        url = "https://maimaidx.jp/maimai-mobile/img/music_standard.png"
    elif normalized == "dx":
        url = "https://maimaidx.jp/maimai-mobile/img/music_dx.png"
    elif normalized == "utage":
        url = "https://maimaidx.jp/maimai-mobile/img/diff_utage.png"
    else:
        return None
    icon = {
        "type": "box",
        "layout": "vertical",
        "width": width,
        "height": height,
        "flex": 0,
        "justifyContent": "center",
        "alignItems": "center",
        "contents": [
            {
                "type": "image",
                "url": url,
                "size": "full",
                "aspectMode": "fit",
                "aspectRatio": "113:32",
            }
        ],
    }
    if margin:
        icon["margin"] = margin
    return icon


def metric_card(label, value, value_color=COLOR_TEXT_PRIMARY, bg_color=None, flex=None):
    """A compact editorial metric cell, not a nested card."""
    cell = {
        "type": "box",
        "layout": "vertical",
        "spacing": "xs",
        "paddingTop": "8px",
        "paddingBottom": "8px",
        "contents": [
            flex_text(label, size="xxs", color=COLOR_TEXT_MUTED),
            flex_text(str(value), size="sm", color=value_color, weight="bold"),
        ],
    }
    if bg_color:
        cell["backgroundColor"] = bg_color
    if flex is not None:
        cell["flex"] = flex
    return cell


def metric_grid(cards):
    rows = []
    for i in range(0, len(cards), 2):
        if i:
            rows.append({"type": "separator", "color": COLOR_BORDER})
        row_cards = cards[i : i + 2]
        if len(row_cards) == 1:
            row_cards.append({"type": "filler"})
        else:
            row_cards = [
                row_cards[0],
                {"type": "separator", "color": COLOR_BORDER, "margin": "md"},
                row_cards[1],
            ]
        rows.append(
            {
                "type": "box",
                "layout": "horizontal",
                "spacing": "md",
                "contents": row_cards,
            }
        )
    return rows


def flex_action_button(action, style="primary", color=COLOR_BRAND):
    button = {
        "type": "button",
        "height": "sm",
        "style": style,
        "action": action,
    }
    if style == "primary":
        button["color"] = color
    return button


def pill_action_box(label, action, bg_color=COLOR_BRAND, text_color=COLOR_TEXT_INVERSE, flex=1, margin=None):
    box = {
        "type": "box",
        "layout": "vertical",
        "flex": flex,
        "cornerRadius": "8px",
        "backgroundColor": bg_color,
        "paddingAll": "0px",
        "justifyContent": "center",
        "alignItems": "center",
        "contents": [
            {
                "type": "button",
                "style": "link",
                "height": "sm",
                "color": text_color,
                "action": {
                    **action,
                    "label": label,
                },
            }
        ],
    }
    if margin:
        box["margin"] = margin
    return box


def _square_icon_action(action, label, icon, bg_color, icon_color, size):
    return {
        "type": "box",
        "layout": "vertical",
        "flex": 0,
        "width": "32px",
        "height": "32px",
        "cornerRadius": "8px",
        "backgroundColor": bg_color,
        "justifyContent": "center",
        "alignItems": "center",
        "action": {
            **action,
            "label": label,
        },
        "contents": [
            flex_text(icon, size=size, color=icon_color, weight="bold", align="center", wrap=False),
        ],
    }


def round_icon_action(label, action, bg_color=COLOR_BRAND_SOFT, text_color=COLOR_BRAND_STRONG):
    return _square_icon_action(action, label, label, bg_color, text_color, "md")


def compact_icon_action(
    action, accessible_label, icon="⧉", bg_color=COLOR_BRAND_SOFT, icon_color=COLOR_BRAND_STRONG
):
    """Compact square icon action for secondary utilities such as copy."""
    return _square_icon_action(action, accessible_label, icon, bg_color, icon_color, "sm")


def labeled_icon_action(label, action, icon="→", bg_color=COLOR_BRAND, icon_color=COLOR_TEXT_INVERSE):
    """Keep the description outside an icon-only action target."""
    return {
        "type": "box",
        "layout": "horizontal",
        "spacing": "sm",
        "alignItems": "center",
        "contents": [
            {**flex_text(label, size="xs", color=COLOR_TEXT_SECONDARY, weight="bold"), "flex": 1},
            compact_icon_action(
                action,
                label,
                icon=icon,
                bg_color=bg_color,
                icon_color=icon_color,
            ),
        ],
    }


def standard_action_bubble(
    title, subtitle, body_text, alt_text, actions=None, note_text=None, accent=COLOR_BRAND, locale=None
):
    body_contents = [
        standard_product_header(title, subtitle, accent=accent),
        {
            "type": "box",
            "layout": "vertical",
            "paddingStart": "2px",
            "paddingEnd": "2px",
            "paddingTop": "6px",
            "paddingBottom": "10px",
            "contents": [flex_text(body_text, size="xs", color=COLOR_TEXT_SECONDARY)],
        },
    ]
    if note_text:
        body_contents.extend(
            [
                {"type": "separator", "color": COLOR_BORDER, "margin": "sm"},
                {
                    "type": "box",
                    "layout": "horizontal",
                    "spacing": "sm",
                    "alignItems": "flex-start",
                    "paddingStart": "2px",
                    "paddingEnd": "2px",
                    "paddingTop": "10px",
                    "contents": [
                        flex_text("·", size="sm", color=accent, weight="bold", wrap=False),
                        {**flex_text(note_text, size="xxs", color=COLOR_TEXT_MUTED), "flex": 1},
                    ],
                },
            ]
        )

    size = "kilo" if len(body_text) <= 120 and not note_text else "mega"
    bubble = standard_bubble(body_contents, size)
    if actions:
        bubble["footer"] = {
            "type": "box",
            "layout": "vertical",
            "spacing": "sm",
            "paddingStart": "18px",
            "paddingEnd": "18px",
            "paddingTop": "4px",
            "paddingBottom": "14px",
            "contents": actions,
        }
    return flex_message(alt_text=alt_text, contents=bubble)
