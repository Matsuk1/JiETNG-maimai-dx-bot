"""The only mapping from cross-channel command results to LINE wire messages."""

from ..liff_urls import account_url
from . import base, calculation, help, notices, profiles, scores, service, songs, stores


def _render(m, lang):
    kind = m["type"]
    if kind == "text":
        reply = base.text_message(m["text"][:5000])
        if m.get("prompt") == "bind":
            from ..line_ui import CODES, COPY

            label = COPY["bind"][CODES.index(lang if lang in CODES else "en")]
            url = account_url("bind", "")
            action = (dict(type="uri", label=label, uri=url) if url
                      else dict(type="message", label=label, text="bind"))
            from .layout import account_card

            return account_card(label, m["text"], action)
        return reply
    if kind == "image":
        if m.get("song_id"):
            return songs.generate_song_image_message(
                m["song_id"],
                m["url"],
                m["preview"],
                lang,
                "info" if m["action"]["name"] == "record" else "record",
            )
        return base.image_message(m["url"], m["preview"])
    if kind == "status":
        return service.generate_status_flex(m["title"], m["text"], lang, tone=m["tone"])
    if kind == "account":
        action = m["action"]
        url = account_url(action, m["url"])
        return service.generate_account_action_flex(action, url, lang)
    if kind == "help":
        return help.command_help_message(m["topic"], lang, m.get("help_policy"))
    if kind == "profile":
        return profiles.generate_user_info_flex(
            lang, account_id=m["account_id"], user_data=m["profile"], timezone=m["timezone"]
        )
    if kind == "export":
        return service.generate_export_flex(lang, m["file"])
    if kind == "service":
        return profiles.generate_bot_status_flex(**m["stats"], locale=lang, tips=m["tips"])
    if kind == "sync":
        return profiles.generate_update_result_flex(
            lang,
            m["update_time"],
            m["elapsed_time"],
            m["func_status"],
            m["success"],
            m["timezone"],
            m["tips"],
        )
    if kind == "ranking":
        return profiles.generate_ranking_flex(lang, m["leaders"], m["nearby"], m["region"])
    if kind == "friends":
        return profiles.generate_friend_buttons(lang, m["title"], m["items"], page=m.get("page", 1), pages=m.get("pages", 1))
    if kind == "nearby":
        return stores.generate_store_buttons(lang, m["title"], m["items"])
    if kind == "search":
        return songs.generate_search_results_flex(lang, m["items"], m["mode"], m.get("target_profile"))
    if kind == "songs":
        return songs.generate_song_list_flex(
            lang, m["title"], m["items"], m["page"], m["command"], m["query"], m["sheets"], total=m["total"]
        )
    if kind == "rating":
        return songs.generate_rc_flex(m["level"], m["items"], lang)
    if kind == "calculation":
        return calculation.generate_calc_carousel(
            [(x["notes"], x["scores"], x["difficulty"], x["level"]) for x in m["items"]], lang
        )
    if kind == "recognition":
        return scores.generate_score_recognition_flex(m["items"], lang)
    if kind == "notice":
        return notices.generate_notice_flex(m["notice"], lang)
    raise ValueError("Unknown command result type")


def render(m, lang):
    card = _render(m, lang)
    if not card or card["type"] != "flex":
        return card
    content = card["contents"]
    bubbles = content["contents"] if content["type"] == "carousel" else [content]
    for bubble in bubbles:
        _wrap_text(bubble)
    return card


def _wrap_text(node):
    # Keep fixed-width badges and numbers intact, but let prose and names
    # take additional lines, even at a larger system font size.
    if node.get("type") == "text":
        if node.get("wrap") or (node.get("flex") != 0 and node.get("position") != "absolute"):
            node["wrap"] = True
            node.pop("maxLines", None)
            node.pop("adjustMode", None)
    for section in ("header", "body", "footer"):
        if isinstance(node.get(section), dict):
            _wrap_text(node[section])
    for child in node.get("contents", []):
        _wrap_text(child)


def messages(data):
    cards = [render(item, data.get("language", "en")) for item in data["messages"][:5]]
    # LINE only exposes quick replies on the last card.
    return sorted((m for m in cards if m), key=lambda m: bool(m.get("quickReply")))
