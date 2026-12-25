"""Keep the official play day even when a Recent window is fetched much later."""

import hashlib
import json
import re
from datetime import date, datetime, timedelta, timezone

from modules.platform import store


def play_key(row):
    # Undated scores (including old CSV backups) cannot establish attendance.
    raw = row.get("played_at")
    if not isinstance(raw, str) or len(raw) > 40:
        return None
    match = re.fullmatch(r"(\d{4})[/-](\d{1,2})[/-](\d{1,2})[\sT]+(\d{1,2}):(\d\d)(?::(\d\d))?", raw.strip())
    if not match:
        return None
    try:
        played = datetime(*map(int, match.groups("0")))
    except ValueError:
        return None
    if played.year < 2000 or played.date() > datetime.now(timezone.utc).date() + timedelta(days=1):
        return None

    # As in NotesHub, the first part of idx is a rotating slot, not a play ID.
    log = re.fullmatch(r"\d{1,6},(\d{1,16})", str(row.get("playlog_id") or ""))
    stamp = log[1] if log else (played.isoformat(), str(row.get("track") or ""))
    score = str(row.get("score") or "").strip().rstrip("%").strip()
    if "." in score:
        score = score.rstrip("0").rstrip(".")
    identity = [
        stamp, row["name"].strip(), row["type"], row["difficulty"],
        score, re.sub(r"[,\s]", "", row.get("dx_score") or ""),
    ]
    return played.date(), hashlib.sha256(json.dumps(identity).encode()).digest()


def save_plays(cursor, uid, recent):
    """Append only new plays inside the same transaction as the Recent snapshot."""
    plays = {key for row in recent if (key := play_key(row))}
    if not plays:
        return
    cursor.execute("SELECT profile_id FROM game_profiles WHERE user_id=%s", (uid,))
    profile = cursor.fetchone()
    if profile:
        cursor.executemany(
            """INSERT INTO player_attendance(profile_id,day,play_key) VALUES (%s,%s,%s)
               ON DUPLICATE KEY UPDATE play_key=player_attendance.play_key""",
            [(profile[0], day, key) for day, key in plays],
        )


def calendar(profile_id, today: date):
    # Include today, excluding the anniversary in the previous year.
    try:
        start = today.replace(year=today.year - 1) + timedelta(days=1)
    except ValueError:  # February 29 has no anniversary in the preceding year.
        start = date(today.year - 1, 3, 1)
    counts = dict(store.rows(
        """SELECT day, COUNT(*) FROM player_attendance
           WHERE profile_id=%s AND day BETWEEN %s AND %s GROUP BY day""",
        (profile_id, start, today),
    ))
    peak = max(counts.values(), default=1)
    days = []
    for i in range((today - start).days + 1):
        day = start + timedelta(days=i)
        count = counts.get(day, 0)
        days.append((day.isoformat(), count, (4 * count + peak - 1) // peak))
    return dict(days=days, first_weekday=start.isoweekday() % 7,
                play_count=sum(counts.values()), active_days=len(counts))
