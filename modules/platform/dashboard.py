"""Account activity and the player's portable CSV format."""
import csv
import io
from datetime import datetime, timedelta, timezone

from modules.platform import attendance, service
from modules.platform.store import Invalid
from modules.user_manager import get_user_timezone


def activity(profile):
    try:
        zone = timezone(timedelta(hours=int(get_user_timezone(profile.uid))))
    except (ValueError, TypeError, OverflowError):
        zone = timezone(timedelta(hours=9))
    today = datetime.now(zone).date()
    ratings = {row["day"]: row["rating"] for row in service.history(profile)}
    years = {}
    for day, value in sorted(ratings.items(), reverse=True):
        year = day[:4]
        summary = years.setdefault(year, dict(count=0, peak=value, end=value))
        summary.update(count=summary["count"] + 1, peak=max(value, summary["peak"]), start=value)
    return dict(**attendance.calendar(profile.id, today), years=years, ratings=ratings)


COLUMNS = ("region", "set", "title", "type", "difficulty", "achievement", "dx_score", "rank", "combo", "sync")


def export_csv(profile):
    out = io.StringIO(newline="")
    writer = csv.writer(out, quoting=csv.QUOTE_ALL)
    writer.writerow(COLUMNS)
    for kind in ("best", "recent"):
        for row in service.records(profile, kind):
            fields = [profile.region, kind, row["name"], row["type"], row["difficulty"],
                      row["score"], "" if row.get("dx_score") in ("N/A", "—", "-") else row.get("dx_score"), row.get("score_icon"),
                      row.get("combo_icon"), row.get("sync_icon")]
            # Quote spreadsheet formula prefixes reversibly, including literal apostrophes.
            writer.writerow(["'" + v if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@", "'"))
                             else v for v in fields])
    return out.getvalue().encode("utf-8-sig")


def parse_csv(profile, stream):
    message = "请检查成绩文件格式"
    try:
        reader = csv.DictReader(io.TextIOWrapper(stream, encoding="utf-8-sig", newline=""), strict=True)
        if reader.fieldnames != list(COLUMNS):
            raise Invalid(message)
        groups = {}
        for row in reader:
            if None in row or None in row.values() or row.pop("region") != profile.region:
                raise Invalid(message)
            kind = row.pop("set")
            if kind not in ("best", "recent") or not row["title"].strip() or not row["difficulty"] or not row["type"]:
                raise Invalid(message)
            if row["title"].startswith("'") and row["title"][1:].lstrip().startswith(("=", "+", "-", "@", "'")):
                row["title"] = row["title"][1:]
            group = groups.setdefault(kind, [])
            if len(group) >= 20000:
                raise Invalid(message)
            group.append(row)
        if not groups:
            raise Invalid(message)
    except (UnicodeError, csv.Error) as exc:
        raise Invalid(message) from exc
    summary = service.summary(profile)
    return dict(version=profile.region, profile=dict(name=summary["name"], rating=summary["rating"] or 0), records=groups)
