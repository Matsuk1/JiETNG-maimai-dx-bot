"""Account actions and export cards."""

from shared.catalog import select_text

from .base import MESSAGE_TEXTS, flex_message
from .layout import (
    COLOR_BORDER,
    COLOR_BRAND,
    COLOR_DANGER,
    COLOR_SUCCESS,
    COLOR_TEXT_INVERSE,
    COLOR_TEXT_MUTED,
    COLOR_TEXT_PRIMARY,
    COLOR_TEXT_SECONDARY,
    COLOR_WARNING,
    compact_icon_action,
    flex_text,
    labeled_icon_action,
    metric_card,
    standard_action_bubble,
    standard_bubble,
)


def generate_status_flex(title_text, body_text, locale=None, alt_text=None, tone="info"):
    accent_by_tone = {
        "info": COLOR_BRAND,
        "warning": COLOR_WARNING,
        "danger": COLOR_DANGER,
        "success": COLOR_SUCCESS,
    }
    title = select_text(title_text, locale)
    body = select_text(body_text, locale)
    alt = select_text(alt_text, locale) if alt_text is not None else title
    return standard_action_bubble(
        title=title,
        subtitle="JiETNG",
        body_text=body,
        alt_text=alt,
        accent=accent_by_tone.get(tone, COLOR_BRAND),
        locale=locale,
    )


def generate_account_action_flex(action_type, url, locale=None):
    configs = {
        "bind": {
            "title": MESSAGE_TEXTS["sega_bind_title_text"],
            "body": MESSAGE_TEXTS["sega_bind_description_text"],
            "button": MESSAGE_TEXTS["sega_bind_button_text"],
            "alt": MESSAGE_TEXTS["sega_bind_alt_text"],
            "accent": COLOR_BRAND,
        },
        "rebind": {
            "title": MESSAGE_TEXTS["rebind_title_alt_text"],
            "body": MESSAGE_TEXTS["rebind_description_text"],
            "button": MESSAGE_TEXTS["rebind_button_text"],
            "alt": MESSAGE_TEXTS["rebind_title_alt_text"],
            "accent": COLOR_BRAND,
        },
        "unbind": {
            "title": MESSAGE_TEXTS["unbind_title_alt_text"],
            "body": MESSAGE_TEXTS["unbind_description_text"],
            "button": MESSAGE_TEXTS["unbind_button_text"],
            "alt": MESSAGE_TEXTS["unbind_title_alt_text"],
            "accent": COLOR_DANGER,
        },
        "settings": {
            "title": MESSAGE_TEXTS["settings_title_alt_text"],
            "body": MESSAGE_TEXTS["settings_description_text"],
            "button": MESSAGE_TEXTS["settings_button_text"],
            "alt": MESSAGE_TEXTS["settings_title_alt_text"],
            "accent": COLOR_BRAND,
        },
    }
    config = configs[action_type]
    title = select_text(config["title"], locale)
    body = select_text(config["body"], locale)
    button = select_text(config["button"], locale)
    alt = select_text(config["alt"], locale)
    return standard_action_bubble(
        title=title,
        subtitle="JiETNG",
        body_text=body,
        alt_text=alt,
        actions=[
            labeled_icon_action(
                button,
                {"type": "uri", "uri": url},
                bg_color=config["accent"],
            )
        ],
        accent=config["accent"],
        locale=locale,
    )


def generate_export_flex(locale, meta):
    size_kb = max(1, round(meta["size"] / 1024))
    fmt_label = meta["fmt"].upper()
    title = select_text(MESSAGE_TEXTS["export_flex_title_text"], locale)
    foot = select_text(MESSAGE_TEXTS["export_flex_footnote_text"], locale).format(ttl=meta["ttl_minutes"])
    btn = select_text(MESSAGE_TEXTS["export_flex_button_text"], locale)
    copy_btn = select_text(MESSAGE_TEXTS["export_flex_copy_button_text"], locale)
    alt = select_text(MESSAGE_TEXTS["export_alt_text"], locale)
    download_icon = compact_icon_action(
        {"type": "uri", "uri": f"{meta['url']}?openExternalBrowser=1"},
        btn,
        icon="↓",
        bg_color=COLOR_BRAND,
        icon_color=COLOR_TEXT_INVERSE,
    )
    copy_action = compact_icon_action(
        {"type": "clipboard", "clipboardText": meta["url"]},
        copy_btn,
    )
    download_action = {
        "type": "box",
        "layout": "horizontal",
        "alignItems": "center",
        "contents": [
            {
                **flex_text(btn, size="xs", color=COLOR_TEXT_SECONDARY, weight="bold", wrap=False),
                "flex": 1,
                "gravity": "center",
            },
            {
                "type": "box",
                "layout": "horizontal",
                "flex": 0,
                "spacing": "sm",
                "alignItems": "center",
                "contents": [download_icon, copy_action],
            },
        ],
    }

    title_node = flex_text(title, size="md", color=COLOR_TEXT_PRIMARY, weight="bold", wrap=False)
    title_node["adjustMode"] = "shrink-to-fit"
    title_node["maxLines"] = 1
    metric_cells = [
        metric_card("Best", meta["best_count"], flex=1),
        metric_card("Recent", meta["recent_count"], flex=1),
        metric_card(fmt_label, f"{size_kb} KB", flex=1),
    ]
    metric_row = {
        "type": "box",
        "layout": "horizontal",
        "spacing": "sm",
        "paddingTop": "8px",
        "paddingBottom": "8px",
        "contents": [
            metric_cells[0],
            {"type": "separator", "color": COLOR_BORDER, "margin": "sm"},
            metric_cells[1],
            {"type": "separator", "color": COLOR_BORDER, "margin": "sm"},
            metric_cells[2],
        ],
    }
    bubble = standard_bubble(
        [
            {
                "type": "box",
                "layout": "vertical",
                "spacing": "xs",
                "paddingBottom": "10px",
                "contents": [
                    title_node,
                    flex_text(fmt_label, size="xxs", color=COLOR_TEXT_MUTED, wrap=False),
                ],
            },
            {"type": "separator", "color": COLOR_BORDER},
            metric_row,
            {"type": "separator", "color": COLOR_BORDER},
            {
                "type": "box",
                "layout": "vertical",
                "paddingTop": "10px",
                "paddingBottom": "2px",
                "contents": [
                    {
                        **flex_text(foot, size="xxs", color=COLOR_TEXT_MUTED, align="start"),
                        "gravity": "center",
                    },
                ],
            },
        ]
    )
    bubble["footer"] = {
        "type": "box",
        "layout": "vertical",
        "paddingStart": "18px",
        "paddingEnd": "18px",
        "paddingTop": "2px",
        "paddingBottom": "14px",
        "contents": [download_action],
    }
    return flex_message(alt_text=alt, contents=bubble)
