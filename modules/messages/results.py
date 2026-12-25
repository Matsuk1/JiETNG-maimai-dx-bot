"""Public, JSON-safe command results. Project data explicitly at the service boundary."""

from modules.i18n import select_text


def fields(data, *names):
    return {key: data[key] for key in names if key in data}


def text_message(text):
    return dict(type="text", text=str(text))


def image_message(original_content_url, preview_image_url):
    return dict(type="image", url=original_content_url, preview=preview_image_url)


def song_image(song_id, image_url, preview_url=None, user_id=None, mode="info"):
    return dict(
        image_message(image_url, preview_url or image_url),
        song_id=song_id,
        action=dict(name="record" if mode == "info" else "song", song_id=song_id),
    )


def status(title_text, body_text, user_id=None, alt_text=None, tone="info"):
    return dict(
        type="status", title=select_text(title_text, user_id), text=select_text(body_text, user_id), tone=tone
    )


def account_action(action_type, url, user_id=None):
    return dict(type="account", action=action_type, url=url)


def export_result(user_id, meta):
    return dict(
        type="export", file=fields(meta, "fmt", "size", "url", "ttl_minutes", "best_count", "recent_count")
    )


def profile_result(user_id, *, account_id=None):
    from modules.dbpool_manager import database_cursor
    from modules.user_db import get_user
    from modules.user_manager import get_user_timezone

    if not account_id:
        with database_cursor() as (_, cursor):
            cursor.execute("SELECT account_id FROM game_profiles WHERE user_id=%s", (user_id,))
            row = cursor.fetchone()
            account_id = row[0] if row else None
    data = get_user(user_id) or {}
    profile = fields(data, "version", "last_update")
    if data.get("sega_id"):
        value = str(data["sega_id"])
        profile["sega_id"] = value[:1] + "•••" + (value[-1:] if len(value) > 2 else "")
    profile["personal_info"] = fields(data.get("personal_info") or {}, "name", "rating")
    return dict(
        type="profile", account_id=account_id or "—", profile=profile, timezone=get_user_timezone(user_id)
    )


def tips():
    from modules.notice_manager import get_random_ad, get_random_tip

    return [fields(x, "text", "type", "button") for x in (get_random_tip(), get_random_ad()) if x]


def sync_result(user_id, update_time, elapsed_time, func_status, success=True):
    from modules.user_manager import get_user_timezone

    return dict(
        type="sync",
        update_time=update_time,
        elapsed_time=elapsed_time,
        func_status={k: bool(v) for k, v in func_status.items()},
        success=success,
        timezone=get_user_timezone(user_id),
        tips=tips(),
    )


def service_status(user_id=None, **stats):
    return dict(type="service", stats=stats, tips=tips())


def ranking(user_id, top5, nearby_entries=None, ver="jp"):
    def public(rows):
        return [fields(r, "name", "rank", "rating", "is_user") for r in rows]

    return dict(type="ranking", region=ver, leaders=public(top5), nearby=public(nearby_entries or []))


def friends(user_id, alt_text, friend_list, page=1):
    # Leave one QQ keyboard row for navigation. Use the game code unchanged for every action.
    size = 4
    pages = max(1, (len(friend_list) + size - 1) // size)
    page = max(1, min(page, pages))
    offset = (page - 1) * size
    return dict(
        type="friends", title=alt_text, page=page, pages=pages,
        items=[fields(row, "name", "rating", "friend_id") for row in friend_list[offset:offset + size]],
    )


def nearby(user_id, alt_text, store_list):
    return dict(
        type="nearby",
        title=alt_text,
        items=[fields(row, "name", "address", "lat", "lng", "distance") for row in store_list],
    )


def song(row):
    return fields(row, "id", "title", "artist", "type", "bpm")


def search_results(user_id, matching_songs, search_type="song", id_use=None):
    result = dict(type="search", mode=search_type, items=[song(row) for row in matching_songs[:20]])
    if id_use and id_use != user_id and search_type == "record":
        # Use a profile UUID, never put an external identity in an action.
        from modules.platform.store import one

        row = one("SELECT profile_id FROM game_profiles WHERE user_id=%s", (id_use,))
        if row:
            result["target_profile"] = row[0]
    return result


def song_page(user_id, title, matching_songs, page, command_prefix, query, matched_sheets_map=None):
    total = len(matching_songs)
    page = max(1, min(page, (total + 14) // 15))
    items = [song(row) for row in matching_songs[(page - 1) * 15 : page * 15]]
    sheets = (
        {
            row["id"]: [
                fields(s, "difficulty", "noteDesigner") for s in matched_sheets_map.get(row["id"], ())
            ]
            for row in items
        }
        if matched_sheets_map
        else {}
    )
    return dict(
        type="songs",
        title=title,
        items=items,
        total=total,
        page=page,
        command=command_prefix,
        query=query,
        sheets=sheets,
    )


def rating(level, rc_data, user_id=None):
    return dict(type="rating", level=level, items=rc_data)


def calculations(items, user_id=None):
    return dict(
        type="calculation", items=[dict(notes=n, scores=s, difficulty=d, level=lv) for n, s, d, lv in items]
    )


def calculation(notes, scores, difficulty=None, level=None, user_id=None):
    return calculations([(notes, scores, difficulty, level)])


def recognition(results, user_id=None):
    variants = []
    for result in results if isinstance(results, (list, tuple)) else [results]:
        row = {
            k: fields(result[k], "sub_judgement", "title", "achievement")
            for k in ("parsed", "raw_parsed")
            if isinstance(result.get(k), dict)
        }
        row["validation"] = fields(
            result.get("validation") or {},
            "song_id",
            "title",
            "difficulty",
            "internal_level",
            "type",
            "chart_metadata_confirmed",
            "inferred_note_count_rows",
            "achievement_calc",
            "uncertain_cells",
            "loss_percentages",
            "break_detail",
            "miss_corrections",
            "calc_corrections",
            "calc_completion_candidate_index",
            "calc_completion_candidate_count",
        )
        validation = row["validation"]
        if validation.get("inferred_note_count_rows") and not validation.get("chart_metadata_confirmed"):
            validation.update(chart_metadata_confirmed=False, difficulty=None, internal_level=None)
        variants.append(row)
    return dict(type="recognition", items=variants)


def notice(item):
    return dict(type="notice", notice=fields(item, "id", "content", "button", "date", "voting_enabled"))
