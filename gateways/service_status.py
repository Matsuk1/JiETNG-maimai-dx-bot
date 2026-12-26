"""One localized snapshot for text, Flex and Embed status replies."""

import re
from dataclasses import dataclass

from shared.catalog import language_catalog, normalize_language


@dataclass(frozen=True)
class Status:
    title: str
    queue: str
    waiting: bool
    rows: tuple[tuple[str, str], ...]

    def text(self):
        first, second, songs, updated = (f"{label}  ·  {value}" for label, value in self.rows)
        return f"{self.title}\n{self.queue}\n\n{first}\n{second}\n\n{songs}\n{updated}"


def snapshot(stats, language):
    lang = normalize_language(language)
    labels = language_catalog("message_manager.service_status")[lang]
    images, web = stats["image_queue_size"], stats["web_queue_size"]
    waiting = images + web
    queue = labels["waiting"].format(images=images, web=web) if waiting else labels["idle"]
    duration = stats["uptime_str"]
    match = re.fullmatch(r"(\d+)d (\d+)h (\d+)m", duration)
    if match:
        values = [int(x) for x in match.groups()]
        duration = " ".join(f"{n}{unit}" for n, unit in zip(values, labels["units"].split(), strict=True) if n)
        duration = duration or labels["just_started"]
    count = stats["song_count"]
    unit = language_catalog("message_manager.song_unit")[lang]
    songs = f"{count:,} {unit}" if count else "—"
    region = {"jp": "JP", "intl": "INTL"}.get(stats.get("region"))
    date = stats["dxdata_date"]
    return Status(
        labels["title"], queue, bool(waiting),
        (
            (labels["uptime"], duration),
            (labels["tasks_today"], f'{stats["tasks_today"]:,}'),
            (labels["songs"], f"{songs} ({region})" if region and count else songs),
            (labels["updated"], date if count and date and date != "N/A" else "—"),
        ),
    )
