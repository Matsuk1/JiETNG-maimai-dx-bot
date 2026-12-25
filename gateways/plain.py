"""Text and native image links for channels without LINE card support."""

from urllib.parse import urlsplit

from shared.catalog import language_catalog, select_text
from shared.channel_protocol import CHAT_RANKS
from shared.chat_guide import command_link, label

HELP = "\n".join(command_link("en"))


def notice_title(notice, lang):
    date = str(notice.get("date") or "")[:10]
    return " · ".join(filter(None, (label("news", lang), date)))


def notice_action(notice, lang):
    action = notice.get("button") or {}
    value = str(action.get("value") or "").strip()
    if not value:
        return None
    if action.get("type") == "uri":
        try:
            uri = urlsplit(value)
            if uri.scheme != "https" or not uri.hostname or len(value) > 512:
                return None
        except ValueError:
            return None
    elif action.get("type") != "message":
        return None
    return select_text(action.get("label") or "", language=lang) or label("open", lang), value


def ranking_lines(item, format_row):
    """Separate the same two sections as LINE, with a narrow mobile divider."""
    for index, group in enumerate((item["leaders"], item["nearby"])):
        if index and group and item["leaders"]:
            yield "· · · · · · · · · · · ·"
        for row in group:
            yield ("▶ " if row.get("is_user") else "") + format_row(row)


def describe(m, lang):
    kind = m["type"]

    def tr(value):
        return select_text(value, language=lang)

    if kind == "text":
        return m["text"]
    if kind == "help":
        if m["topic"] == "help_index":
            return "\n".join(command_link(lang))
        from shared.filter_guide import filter_text, progress_lines
        if m["topic"] == "filters":
            return filter_text(lang)
        from shared.chat_guide import LANGS
        from shared.command_reference import EXAMPLES, NOTES, PARAMETERS, SPECS, VALUES
        def localized(raw):
            return raw.split("|")[LANGS.index(lang) if lang in LANGS else 4]
        if m["topic"] in ("level_rank_progress", "plate"):
            name = "prog" if m["topic"] == "level_rank_progress" else "plate"
            args = ("target", "goal") if name == "prog" else ("plate",)
            params = [f"{arg} · {localized(PARAMETERS[arg])}\n{VALUES[arg]}" for arg in args]
            return "\n".join([name + " " + SPECS[name], *params, *progress_lines(lang),
                              *EXAMPLES[name], localized(NOTES[name])])
        if m["topic"] == "random_song":
            return "\n".join(["rand [level]", localized(PARAMETERS["level"]), localized(NOTES["rand"]),
                              "rand 14+", "rand 13.6"])
        if m["topic"] in ("best", "b_records"):
            return label("charts", lang) + "\n" + " · ".join(CHAT_RANKS) + "\n\n" + filter_text(lang)
        if m["topic"] == "score_recognition":
            return "ocr [-details]\n" + localized(NOTES["ocr"])
        return tr(language_catalog("command_help." + m["topic"])) or HELP
    if kind == "status":
        return m["title"] + "\n" + m["text"]
    if kind == "service":
        s = m["stats"]
        return f'JiETNG · {s["uptime_str"]}\n♪ {s["song_count"]} · {s["dxdata_date"]}\n✓ {s["tasks_today"]} · ⏳ {s["image_queue_size"] + s["web_queue_size"]}'
    if kind == "profile":
        p = m["profile"]
        info = p["personal_info"]
        return f'{info.get("name", "—")} · {p.get("version", "—")} · Rating {info.get("rating", "—")}\n{m["account_id"]}\n{p.get("last_update", "")}'
    if kind == "sync":
        copy = language_catalog("messages.update_result_flex_text")
        title = tr({code: texts["title_success" if m["success"] else "title_error"] for code, texts in copy.items()})
        failures = [name for name, ok in m["func_status"].items() if not ok]
        return "\n".join([title + " · " + str(m["update_time"]), *("× " + name for name in failures)])
    if kind == "ranking":
        rows = ranking_lines(m, lambda r: f'#{r["rank"]} {r["name"]} · {r["rating"]}')
        return "\n".join([m["region"].upper(), *rows])
    if kind == "friends":
        page, pages = m.get("page", 1), m.get("pages", 1)
        rows = [f"{m['title']} · {page}/{pages}"]
        rows.extend(f"{r['name']} · {r['rating']}  ·  fr {r['friend_id']}" for r in m["items"])
        if pages > 1:
            rows.append(" · ".join(f"friends {p}" for p in (page-1, page+1) if 1 <= p <= pages))
        return "\n".join(rows)
    if kind == "nearby":
        return (
            m["title"]
            + "\n"
            + "\n".join(f'{r["name"]} · {r.get("distance", "")}\n{r.get("address", "")}' for r in m["items"])
        )
    if kind == "account":
        return m["action"] + "\n" + m["url"]
    if kind == "export":
        f = m["file"]
        return f'{f["fmt"].upper()} · Best {f["best_count"]} · Recent {f["recent_count"]}\n{f["url"]}'
    if kind == "image":
        action = f'\n/search-{m["action"]["name"]} {m["song_id"]}' if m.get("song_id") else ""
        return m["url"] + action
    if kind in ("songs", "search"):
        cmd = "search-record" if m.get("mode") == "record" else "search-song"
        suffix = "&id_use=" + m["target_profile"] if m.get("target_profile") else ""
        lines = [m.get("title", "♪")]
        for item in m["items"]:
            lines.append(f'{item["title"]} · {item["type"].upper()}\n/{cmd} {item["id"]}{suffix}')
        if kind == "songs" and m["page"] * 15 < m["total"]:
            lines.append(f'→ {m["command"]} {m["query"]} {m["page"] + 1}')
        return "\n".join(lines)
    if kind == "rating":
        return f'Lv {m["level"]}\n' + "\n".join(f"{x}% · {ra} RA" for x, ra in m["items"])
    if kind == "calculation":
        return "\n".join(
            " · ".join(str(v) for v in (row.get("difficulty"), row.get("level")) if v is not None)
            + "\n"
            + "\n".join(f"{k} {v}" for k, v in row["scores"].items())
            for row in m["items"]
        )
    if kind == "recognition":
        return "\n".join(
            f'{row.get("parsed", {}).get("title", "—")} · {row.get("parsed", {}).get("achievement", "—")}%'
            for row in m["items"]
        )
    if kind == "notice":
        n = m["notice"]
        lines = [notice_title(n, lang), tr(n["content"])]
        if action := notice_action(n, lang):
            lines.append(" · ".join(action))
        if n.get("voting_enabled"):
            for vote in ("support", "oppose"):
                lines.append(f"{label(vote, lang)} · vote {n['id']} {vote}")
        return "\n".join(lines)
    raise ValueError("Unknown command result")


def view(data):
    items = data["messages"]
    return dict(
        text="\n\n".join(describe(m, data["language"]) for m in items),
        images=[m["url"] for m in items if m["type"] == "image"],
    )
