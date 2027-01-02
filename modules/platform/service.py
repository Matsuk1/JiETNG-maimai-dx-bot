"""Shared player operations after the caller has resolved an authorized profile."""

import asyncio
import os

from modules.catalog import noteshub
from modules.config_loader import DOMAIN, read_dxdata
from modules.maimai import jp_access
from modules.maimai_sync import sync_maimai_user_data
from modules.platform import store
from modules.platform.store import Invalid
from modules.record_manager import read_record
from modules.record_selector import select_records
from modules.user_db import get_user
from modules.user_manager import can_open_settings, has_full_account, shares_scores


def base_url():
    return os.getenv("JIETNG_PUBLIC_URL", f"https://{DOMAIN}").rstrip("/")


def api_url():
    # Existing single-host installations continue to use their public origin.
    return (os.getenv("JIETNG_API_URL") or base_url()).rstrip("/")


def browser_profile():
    """Only the authenticated browser determines the owner of account editors."""
    aid = require_session()
    return store.profile(aid) if aid else None


def _name(p, data):
    return (data.get("personal_info") or {}).get("name") or data.get("nickname") or p.label


def friend_info(p):
    data = get_user(p.uid)
    return _name(p, data or {}), shares_scores(data)


def summary(p):
    data = get_user(p.uid) or {}
    info = data.get("personal_info") or {}
    return dict(
        id=p.id,
        label=p.label,
        region=p.region,
        name=_name(p, data),
        rating=info.get("rating"),
        updated=data.get("last_update"),
        syncable=has_full_account(data),
        bound=can_open_settings(data),
    )


def disconnect_game(uid, revision):
    """Remove only game data for the binding shown on the confirmation form."""
    from uuid import uuid4

    from modules.dbpool_manager import database_cursor
    from modules.user_db import lock_user, save_user

    with database_cursor(write=True) as (_, cur):
        data = lock_user(cur, uid)
        if not data or not can_open_settings(data) or revision != data.get("game_revision", "legacy"):
            raise Invalid("账号已改变，请刷新页面后重试")

        cur.execute("SELECT profile_id FROM game_profiles WHERE user_id=%s FOR UPDATE", (uid,))
        profile = cur.fetchone()
        if profile:
            pid = profile[0]
            cur.execute("DELETE FROM game_friend_cache WHERE profile_id=%s", (pid,))
            cur.execute("DELETE FROM player_history WHERE profile_id=%s", (pid,))
            cur.execute("DELETE FROM player_attendance WHERE profile_id=%s", (pid,))
        cur.execute("DELETE FROM best_records WHERE user_id=%s", (uid,))
        cur.execute("DELETE FROM recent_records WHERE user_id=%s", (uid,))
        for field in (
            "sega_id", "sega_pwd", "aime", "personal_info", "last_update", "last_import",
            "import_only_initialized_at",
        ):
            data.pop(field, None)
        if data.get("auth_type") == "sega":
            data.pop("auth_type")
        if data.get("import_tokens"):
            data["import_only"] = True
            data["auth_type"] = "import_token"
        data["game_revision"] = str(uuid4())
        save_user(uid, data, cursor=cur, raise_on_error=True)


def sync(p):
    if jp_access.paused(p.region):
        raise store.TooMany(jp_access.MESSAGE)
    store.limit("sync:" + p.id, 2, 60)
    result = asyncio.run(sync_maimai_user_data(p.uid, p.region))
    if result.get("error") == jp_access.ERROR:
        raise store.TooMany(jp_access.MESSAGE)
    if not result["success"]:
        raise Invalid(
            {
                "Maintenance": "游戏服务器维护中",
                "Rate limited": "请稍后再同步",
                "Authentication failed": "请重新绑定 SEGA 账号",
                "Account not bound": "请先绑定 SEGA 账号",
            }.get(result.get("error"), "同步未完成，请稍后重试")
        )
    return summary(p)


def records(p, kind="best"):
    if kind not in ("best", "recent", "b50"):
        raise Invalid("未知的成绩类型")
    data = read_record(p.uid, recent=kind == "recent", ver=p.region)
    if kind == "b50":
        old, new, _ = select_records([r for r in data if r["type"] != "utage"], "best50", "", p.region)
        data = old + new
    return public_records(data, p.region)


def public_records(data, region):
    songs = read_dxdata(region)[0]
    lookup = {}
    for song in songs:
        key = song["title"], song["type"]
        # A merged score cannot identify a side or an individual UTAGE variant.
        lookup[key] = song["id"] if key not in lookup else None
    keys = (
        "name",
        "type",
        "difficulty",
        "score",
        "dx_score",
        "dx_star",
        "score_icon",
        "combo_icon",
        "sync_icon",
        "ra",
        "internalLevelValue",
        "new_song",
        "cover_name",
        "version",
    )
    return [dict({key: r.get(key) for key in keys}, song_id=lookup.get((r["name"], r["type"]))) for r in data]


def picture(p, command="b50", *, selection=None):
    from modules.api.image_api import record_response, render_records

    store.limit("render:" + p.id, 5, 30)
    user = get_user(p.uid) or {}
    if selection is None:
        if not user.get("personal_info"):
            raise Invalid("请先同步成绩")
        return record_response(p.uid, user, command, "player")
    if not selection["items"]:
        raise Invalid("没有符合条件的成绩")
    from modules.maimai_utils import get_rating_image_path

    info = dict(user.get("personal_info") or {})
    info.setdefault("name", user.get("nickname") or p.label)
    rating = str(info.get("rating") or "")
    info["rating"] = rating
    if rating.isdecimal() and not (info.get("rating_block_path") or info.get("rating_block_url")):
        info["rating_block_path"] = get_rating_image_path(int(rating))
    user = dict(user, personal_info=info)
    covers = {(s["title"], s["type"]): s.get("cover_url") for s in read_dxdata(p.region)[0]}
    for row in selection["items"]:
        row["cover_url"] = covers.get((row["name"], row["type"]))
    groups = [g["rows"] for g in selection["groups"]]
    mode = selection["mode"]
    return render_records(
        p.uid, user, mode, "player", mode, groups[0], groups[1] if len(groups) > 1 else [], {}, p.region
    )


def require_session():
    from flask import session

    aid = session.get("player")
    if aid:
        row = store.one("SELECT epoch,handle FROM player_logins WHERE account_id=%s", (aid,))
        if row and row[0] == session.get("player_epoch"):
            return aid
    return None


def history(p):
    return [
        {"day": day.isoformat(), "rating": rating}
        for day, rating in store.rows(
            "SELECT day,rating FROM player_history WHERE profile_id=%s ORDER BY day DESC LIMIT 365", (p.id,)
        )
    ][::-1]


def songs(region, q=""):
    q = q.casefold().strip()
    catalog = read_dxdata(region)[0]
    if exact := noteshub.exact_search(catalog, q):
        catalog, q = exact, ""
    return [
        {k: s.get(k) for k in ("id", "title", "artist", "type", "version", "cover_name", "bpm")}
        for s in catalog
        if not q
        or q in " ".join([s["id"], s["title"], s["artist"], *(s.get("search_acronyms") or [])]).casefold()
    ]


def charts(region, sid):
    catalog = read_dxdata(region)[0]
    song = noteshub.resolve(catalog, sid)
    if not song:
        raise Invalid("找不到该曲目")
    try:
        notes = noteshub.chart_metadata(song, catalog)
    except (OSError, ValueError, KeyError, TypeError):
        notes = None
    return dict(
        song={
            k: song.get(k)
            for k in ("id", "title", "artist", "type", "version", "cover_name", "bpm", "sheets")
        },
        noteshub=notes,
    )


def import_scores(p, body, source):
    from modules.import_manager import ImportValidationError, import_processed_payload

    data = get_user(p.uid) or {}
    if not data.get("import_only") or has_full_account(data):
        raise Invalid("仅允许导入到已开启导入模式的档案")
    store.limit("import:" + p.id, 3, 60)
    if (
        not isinstance(body, dict)
        or not isinstance(body.get("profile"), dict)
        or not isinstance(body.get("records"), dict)
    ):
        raise Invalid("需要 profile 和 records")
    groups = body["records"]
    if not groups or not all(
        k in ("best", "recent") and isinstance(v, list) and 0 < len(v) <= 20000 for k, v in groups.items()
    ):
        raise Invalid("成绩列表不能为空或超过 20000 条")
    if any(body.get(key, p.region) != p.region for key in ("maimai_version", "version")):
        raise Invalid("成绩区服与档案不一致")
    import re

    profile = body["profile"]
    if (
        not isinstance(profile.get("name"), str)
        or not 0 < len(profile["name"]) <= 80
        or not re.fullmatch(r"[0-9]{1,5}", str(profile.get("rating", 0)))
    ):
        raise Invalid("请检查玩家名和 Rating")
    for items in groups.values():
        for item in items:
            if (
                not isinstance(item, dict)
                or not isinstance(item.get("title", item.get("name")), str)
                or len(item.get("title", item.get("name"))) > 255
            ):
                raise Invalid("曲名无效")
            for key in ("type", "difficulty", "combo", "sync", "rank"):
                if key + "_icon" in item:
                    item.setdefault(key, item[key + "_icon"])
                if not re.fullmatch(r"[A-Za-z:+]{0,10}", str(item.get(key) or "")):
                    raise Invalid("成绩标记无效")
            item.setdefault("rank", item.get("score_icon"))
            if not re.fullmatch(r"[A-Za-z+]{0,10}", str(item.get("rank") or "")):
                raise Invalid("评级无效")
            score = str(item.get("achievement", item.get("score"))).removesuffix("%")
            if not re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]{1,6})?", score) or float(score) > 202:
                raise Invalid("达成率无效")
            if not re.fullmatch(
                r"[0-9]{1,6}(?: */ *[0-9]{1,6})?", str(item.get("dx_score") or "0").strip()
            ) or not re.fullmatch("[0-9]{1,6}", str(item.get("dx_score_max") or "0")):
                raise Invalid("DX 分数无效")
    body = {
        "profile": {"name": profile["name"], "rating": profile.get("rating", 0)},
        "records": groups,
        "version": p.region,
    }
    try:
        result = import_processed_payload(p.uid, body, source=source, revision=data.get("game_revision", "legacy"))
    except (ImportValidationError, TypeError, ValueError, KeyError, AttributeError) as exc:
        raise Invalid("请检查成绩文件格式") from exc
    return {k: result[k] for k in ("best_count", "recent_count", "version")}
