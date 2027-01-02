"""Read a single song from the same authorized score set as the tapped card."""

import asyncio
import re

from modules.catalog import noteshub
from modules.maimai import jp_access
from modules.platform import service, store
from modules.record_manager import achievement_value
from shared.score_rules import score_rank


def difficulty(name):
    return str(name).lower().replace(":", "")


def badges(record):
    combo = str(record.get("combo_icon")).replace("plus", "p")
    sync = str(record.get("sync_icon")).replace("fsd", "fdx").replace("plus", "p")
    return (
        combo if combo in ("fc", "fcp", "ap", "app") else "back",
        sync if sync in ("sync", "fs", "fsp", "fdx", "fdxp") else "back",
    )


def score_data(record):
    value = achievement_value(record.get("score"))
    rank = str(record.get("score_icon")).replace("plus", "p")
    if not re.fullmatch(r"d|c|b{1,3}|a{1,3}|s{1,3}p?", rank):
        rank = score_rank(value).replace("+", "p")
    dx = re.fullmatch(r"(\d+)\s*/\s*(\d+)", str(record.get("dx_score")).replace(",", "").strip())
    dx_text = ""
    if dx and int(dx[2]):
        dx_text = f"DX {dx[1]}/{dx[2]} · {int(dx[1]) / int(dx[2]):.1%}"
    combo, sync = badges(record)
    return dict(
        value=f"{value:.4f}",
        rank=rank,
        dx=dx_text,
        stars=min(5, max(0, int(record.get("dx_star") or 0))),
        combo=combo,
        sync=sync,
        ra=record.get("ra") if record.get("internalLevelValue") else None,
    )


def authorized_profile(p, friend):
    if not friend:
        return p
    row = store.one(
        """SELECT p.account_id FROM player_friends f JOIN game_profiles p ON p.profile_id=%s
           WHERE f.accepted=1 AND ((f.requester=%s AND f.recipient=p.profile_id)
              OR (f.recipient=%s AND f.requester=p.profile_id))""",
        (friend, p.id, p.id),
    )
    if not row:
        return None
    owner = store.profile(row[0], friend)
    return owner if service.friend_info(owner)[1] else None


def detail(p, args):
    friend = args.get("friend")
    owner = authorized_profile(p, friend)
    if not owner or (friend and "play" in args):
        return None
    kind = args.get("type")
    focus = difficulty(args.get("diff"))
    title = args.get("title")
    recent = "play" in args
    game_key = args.get("member")
    if game_key:
        from modules.platform.game_friends import GameFriends

        if friend or recent:
            return None
        saved_friend = GameFriends(p).detail(game_key)
        if not saved_friend:
            return None
        records = saved_friend["scores"]
        profile = saved_friend["profile"]
    else:
        records = service.records(owner, "b50" if friend else "recent" if recent else "best")
        profile = service.summary(owner)
    if recent:
        idx = args.get("play", -1, type=int)
        records = records[idx : idx + 1] if idx >= 0 else []
    records = [
        r
        for r in records
        if r["name"] == title and (r["type"] == kind or (r["type"] == "N/A" and kind == "utage"))
    ]
    saved = {difficulty(r["difficulty"]): r for r in records}
    if focus not in saved:
        return None
    selected = saved[focus]
    matches = noteshub.record_songs(owner.region, title, kind)
    song = (
        matches[0]
        if matches
        else dict(title=title, type=kind, levels=[], cover_name=selected.get("cover_name"))
    )
    paired = len(matches) == 2
    rows = []
    seen = set()
    for chart in song["levels"]:
        diff = difficulty(chart["difficulty"])
        if chart.get("level") == "-" or chart.get("chartType", kind).lower() != kind:
            continue
        if kind == "utage" and len(song["levels"]) == 1:
            diff = focus
        if (recent or paired) and diff != focus:
            continue
        rows.append(chart_row(chart, diff, saved.get(diff), focus, kind, matches))
        seen.add(diff)
    # Preserve historical scores even when a chart has left the catalog.
    for diff, record in saved.items():
        if diff not in seen:
            rows.append(chart_row({}, diff, record, focus, kind, []))
    return dict(
        song=song,
        rows=rows,
        profile=profile,
        recent=recent,
        friend=friend,
        game_key=game_key,
        paired=paired,
        missing=focus not in seen,
        syncable=not game_key and not friend and not recent and kind in ("dx", "std") and profile["syncable"],
    )


def chart_row(chart, diff, record, focus, kind, songs):
    name = "Re:MASTER" if diff == "remaster" else diff.upper()
    if kind == "utage":
        name = "UTAGE"
    constant = chart.get("constant") or (record or {}).get("internalLevelValue")
    level = (
        f"{constant:.1f}"
        if kind != "utage" and isinstance(constant, (float, int)) and constant
        else chart.get("level") or "—"
    )
    links = []
    for song in songs:
        if not any("chart_index" in item for item in song["levels"]):
            continue
        for item in song["levels"]:
            if item["difficulty"] == chart["difficulty"] and item.get("chartType", kind).lower() == kind:
                # NotesHub defaults an unsuffixed paired chart to its left side.
                key = song["key"]
                side = key.partition("_")[2]
                links.append(
                    dict(url=f"https://notes.shimoku.org/song/{key}?diff={item['chart_index']}", side=side)
                )
                break
    return dict(
        name=name,
        diff=diff if kind != "utage" else kind,
        level=level,
        focus=diff == focus,
        score=score_data(record) if record else None,
        links=links,
        designer=chart.get("designer"),
    )


async def fetch_song(user, title, kind, region):
    from modules.maimai.records import get_single_record
    from modules.maimai_manager import login_to_maimai

    cookies = await login_to_maimai(user["sega_id"], user["sega_pwd"], ver=region, aime=user.get("aime", 0))
    if cookies == "RATE_LIMITED":
        raise store.Invalid("请稍后再同步")
    if cookies == "MAINTENANCE":
        raise store.Invalid("游戏服务器维护中")
    if not cookies:
        raise store.Invalid("请重新绑定 SEGA 账号")
    data = await get_single_record(title, kind, cookies, ver=region)
    if data == "MAINTENANCE":
        raise store.Invalid("游戏服务器维护中")
    return data or []


def save_song(p, user, title, kind, updates):
    """A partial scrape must never replace other songs, unplayed rows or a better score."""
    import json

    from modules.dbpool_manager import database_cursor

    with database_cursor(write=True) as (_, cur):
        cur.execute("SELECT data FROM users WHERE user_id=%s FOR UPDATE", (p.uid,))
        row = cur.fetchone()
        current = json.loads(row[0]) if row else {}
        if any(current.get(k) != user.get(k) for k in ("game_revision", "sega_id", "sega_pwd", "aime", "version")):
            raise store.Invalid("账号已改变，请刷新页面后重试")
        cur.execute(
            """SELECT id,difficulty,score FROM best_records
                       WHERE user_id=%s AND CAST(name AS BINARY)=CAST(%s AS BINARY) AND type=%s FOR UPDATE""",
            (p.uid, title, kind),
        )
        saved = {difficulty(diff): (key, achievement_value(value)) for key, diff, value in cur.fetchall()}
        if not saved:
            raise store.Invalid("同步未完成，请稍后重试")
        for diff, item in updates.items():
            rank = score_rank(achievement_value(item["score"])).replace("+", "p")
            fields = (item["score"], item["dx_score"], rank, *badges(item))
            if diff not in saved:
                cur.execute(
                    """INSERT INTO best_records
                    (user_id,name,type,difficulty,score,dx_score,score_icon,combo_icon,sync_icon)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (p.uid, title, kind, diff, *fields),
                )
            elif achievement_value(item["score"]) >= saved[diff][1]:
                cur.execute(
                    """UPDATE best_records SET score=%s,dx_score=%s,score_icon=%s,combo_icon=%s,sync_icon=%s
                               WHERE id=%s AND user_id=%s""",
                    (*fields, saved[diff][0], p.uid),
                )


def sync_song(p, title, kind):
    from modules.user_db import get_user

    if jp_access.paused(p.region):
        raise store.TooMany(jp_access.MESSAGE)
    store.limit("sync:" + p.id, 2, 60)
    user = get_user(p.uid) or {}
    if not user.get("sega_id") or not user.get("sega_pwd"):
        raise store.Invalid("请先绑定 SEGA 账号")
    try:
        details = asyncio.run(asyncio.wait_for(fetch_song(user, title, kind, p.region), timeout=45))
        jp_access.require_open(p.region)
    except jp_access.JPAccessRestricted as exc:
        raise store.TooMany(jp_access.MESSAGE) from exc
    except store.Invalid:
        raise
    except Exception as exc:
        raise store.Invalid("同步未完成，请稍后重试") from exc
    updates = {
        difficulty(item["difficulty"]): item
        for item in details
        if item.get("type") == kind
        and item.get("name") == title
        and difficulty(item.get("difficulty")) in ("basic", "advanced", "expert", "master", "remaster")
        and re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]{1,4})?%?", str(item.get("score")))
        and 0 < achievement_value(item["score"]) <= 101
        and re.fullmatch(r"\d+\s*/\s*\d+", str(item.get("dx_score")))
    }
    if not updates:
        raise store.Invalid("同步未完成，请稍后重试")
    save_song(p, user, title, kind, updates)
    return updates


def refresh(p, title, kind, ctx):
    updates = sync_song(p, title, kind)
    records = {
        difficulty(r["difficulty"]): r for r in service.records(p) if r["name"] == title and r["type"] == kind
    }
    for row in ctx["rows"]:
        diff = row["diff"]
        if diff in records:
            row["score"] = score_data(records[diff])
        if diff in updates:
            info = updates[diff]
            parts = [
                info.get("last_play_time"),
                str(info["play_count"]) + " PC" if str(info.get("play_count")).isdecimal() else "",
            ]
            row["history"] = " · ".join(str(value) for value in parts if value and value != "N/A")
    ctx["refreshed"] = True
