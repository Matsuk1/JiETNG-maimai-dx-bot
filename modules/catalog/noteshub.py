"""Read NotesHub's local chart catalog and join it to regional song metadata."""

import json
import os
import re
import unicodedata
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

# The two published catalogs spell the same chart differently.
_TITLE_VARIANTS = {"012026": ("ルミネイシヨン", "ルミネイション")}


def _root():
    """Pin one release for the duration of a read, including its chart files."""
    source = os.getenv("JIETNG_NOTESHUB_DATA")
    if not source:
        return None
    base = Path(source)
    current = base / "current"
    return current.resolve() if current.is_symlink() else base


def _key(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


@lru_cache(maxsize=6)
def _catalog(root, revision, region=None):
    songs = json.loads((root / "index.json").read_text(encoding="utf-8"))["songs"]
    by_title = defaultdict(list)
    ordered = {}
    for song in songs:
        if region and "scoreRegions" in song and region not in song["scoreRegions"]:
            continue
        if not re.fullmatch(r"[0-9]{6}(?:_[LR])?", song["id"]):
            continue
        types = {level["chartType"].lower() for level in song["levels"]}
        if not types:
            continue
        kind = "dx" if "dx" in types else next(iter(types))
        title = song["title"]
        if kind == "utage" and song["id"].endswith(("_L", "_R")):
            title = title.removesuffix(f" ({song['id'][-1]})")
        by_title[(_key(title), kind)].append(song)
        if variant := _TITLE_VARIANTS.get(song["id"]):
            if title == variant[0]:
                by_title[(_key(variant[1]), kind)].append(song)
        ordered[song["id"]] = (kind, song)
    return ordered, by_title


def _index(root, revision):
    return _catalog(root, revision)[1]


def chart_metadata(song, catalog=None):
    """Keep exact ID lookups pinned to the same release as the regional data."""
    if isinstance(catalog, Catalog):
        item = catalog.library.get(song["id"])
        return [_detail(catalog.root, item)] if item else []
    root = _root()
    if not root:
        return None
    index = _index(root, (root / "index.json").stat().st_mtime_ns)
    return [_detail(root, item) for item in _matches(index, song)]


def _matches(index, song, *, variants=False):
    matches = index.get((_key(song["title"]), song["type"]), [])
    if len(matches) > 1:
        matches = [item for item in matches if _key(item["artist"]) == _key(song.get("artist", ""))]
    if len(matches) > 1 and not (variants and song["type"] == "utage"):
        ids = {item["id"] for item in matches}
        base = matches[0]["id"].split("_")[0]
        if len(matches) != 2 or ids != {base + "_L", base + "_R"}:
            return []
    return sorted(matches, key=lambda item: item["id"])


def _detail(root, item):
    detail = json.loads((root / "charts" / (item["id"] + ".json")).read_text(encoding="utf-8"))
    if detail["id"] != item["id"] or detail["title"] != item["title"]:
        raise ValueError("Inconsistent NotesHub chart index")
    return {
        "id": item["id"],
        "title": item["title"],
        "charts": [
            {field: chart.get(field) for field in ("difficulty", "level", "constant", "designer", "maxNotes")}
            for chart in detail["charts"]
            if chart.get("enabled", True)
        ],
    }


@lru_cache(maxsize=2)
def _covers(root, revision):
    from modules.config_loader import read_dxdata

    index = _index(root, revision)
    covers = {}
    for song in read_dxdata("jp")[0]:
        hits = index.get((_key(song["title"]), song["type"]), [])
        if len(hits) == 1:
            name = hits[0].get("cover", "").split("/")[-1]
            if re.fullmatch(r"[0-9]{6}\.webp", name):
                covers[song["cover_name"]] = name
    return covers


def jacket(filename):
    root = _root()
    if root:
        name = _covers(root, (root / "index.json").stat().st_mtime_ns).get(filename)
        if name:
            return _find_cover(root, name)


def cover_path(filename):
    root = _root()
    if root and re.fullmatch(r"[0-9]{6}\.webp", filename):
        return _find_cover(root, filename)


def _find_cover(root, filename):
    for folder in (root / "covers", root.parent / "covers"):
        path = folder / filename
        if path.is_file():
            return path


def _optional(root, name, field):
    path = root / name
    return json.loads(path.read_text(encoding="utf-8"))[field] if path.is_file() else {}


@lru_cache(maxsize=4)
def _library(root, revision, region):
    ordered, index = _catalog(root, revision[0], region)
    aliases = _optional(root, "aliases.json", "byTitleType")
    overrides = {}
    if region == "intl":
        for change in _optional(root, "intl-overrides.json", "overrides"):
            overrides[change["songId"], change["difficulty"]] = change["constant"]
    by_id = {}
    for key, (kind, item) in ordered.items():
        title = item["title"]
        names = [*item.get("aliases", []), *aliases.get(title, {}).get(kind, [])]
        names.extend(_TITLE_VARIANTS.get(key, ()))
        levels = [
            dict(
                level,
                chart_index=i,
                constant=overrides.get((key, level["difficulty"]), level.get("constant")),
            )
            for i, level in enumerate(item["levels"])
            if level.get("enabled", True)
        ]
        cover = item.get("cover", "").split("/")[-1]
        by_id[key] = dict(
            id=key,
            key=key,
            title=title,
            artist=item["artist"],
            type=kind,
            bpm=item.get("bpm"),
            version=None,  # Release versions belong to the checked regional catalog.
            genre=item.get("genre"),
            aliases=list(dict.fromkeys(n for n in names if isinstance(n, str) and n != title)),
            cover_name=cover if re.fullmatch(r"[0-9]{6}\.webp", cover) else None,
            levels=levels,
            search=_key("\n".join([key, title, item["artist"], *names])),
        )
    return by_id, index


def _available(song):
    """An explicit withdrawal in both supported regions overrides an old chart pack."""
    sheets = song.get("sheets") or []
    return not sheets or any(
        (sheet.get("regions") or {}).get("jp") is not False
        or (sheet.get("regions") or {}).get("intl") is not False
        for sheet in sheets
    )


def _new_sheets(item, root, legacy):
    """Fill charts not yet present in the regional feed, without guessing version or region."""
    try:
        charts = _detail(root, item)["charts"]
    except (OSError, ValueError, KeyError, TypeError):
        charts = []
    totals = {c["difficulty"]: c.get("maxNotes") for c in charts}
    sheets = []
    for level in item["levels"]:
        name = level["difficulty"]
        diff = "utage" if item["type"] == "utage" else name.lower().replace(":", "")
        total = totals.get(name) or level.get("maxNotes")
        parent = next((s for s in legacy.get("sheets", []) if s["difficulty"] == diff), {})
        sheets.append(
            dict(
                difficulty=diff,
                level=level["level"],
                internalLevelValue=level.get("constant") or 0,
                noteDesigner=level.get("designer") or "-",
                noteCounts={"total": total} if total else {},
                regions=parent.get("regions") or {},
            )
        )
    return sheets, totals


class Catalog(list):
    """One immutable-by-convention view of a pinned NotesHub release and regional corrections."""

    def __init__(self, regional, root, library, index):
        super().__init__()
        self.root = root
        self.historical = regional
        self.by_id = {}
        self.aliases = {}
        self.library = {}
        self.index = {}
        links = defaultdict(list)
        for song in regional:
            for match in _matches(index, song, variants=True):
                links[match["id"]].append(song)

        for sid, item in library.items():
            candidates = links[sid]
            if len(candidates) > 1:
                candidates = [s for s in candidates if _key(s.get("artist", "")) == _key(item["artist"])]
            legacy = candidates[0] if len(candidates) == 1 else {}
            if not item["levels"] or not _available(legacy):
                continue
            # Never copy an aggregate UTAGE chart's counts or level to a specific side/variant.
            sheets = legacy.get("sheets")
            if not sheets or item["type"] == "utage":
                sheets, totals = _new_sheets(item, root, legacy)
                item = dict(item, totals=totals)
            names = list(dict.fromkeys([*(legacy.get("search_acronyms") or []), *item["aliases"]]))
            song = dict(
                legacy,
                id=sid,
                title=legacy.get("title", item["title"]),
                type=item["type"],
                artist=legacy.get("artist", item["artist"]),
                version=legacy.get("version") or "",
                cover_name=legacy.get("cover_name") or item["cover_name"],
                cover_url=legacy.get("cover_url"),
                category=legacy.get("category") or item["genre"] or "",
                bpm=legacy.get("bpm") or item["bpm"],
                sheets=sheets,
                search_acronyms=names,
            )
            self.append(song)
            self.by_id[sid] = song
            self.library[sid] = item
            if legacy.get("id"):
                self.aliases.setdefault(legacy["id"], []).append(sid)
        for key, group in index.items():
            self.index[key] = [s for s in group if s["id"] in self.by_id]

    def ids(self, value):
        if not isinstance(value, str):
            return []
        key = value.removeprefix("nh-").upper()
        if key in self.by_id:
            return [key]
        return self.aliases.get(value, [])


def resolve(songs, sid):
    """Canonical IDs take precedence. Never choose an arbitrary side for a legacy ID."""
    if isinstance(songs, Catalog):
        ids = songs.ids(sid)
        return songs.by_id[ids[0]] if len(ids) == 1 else None
    return next((s for s in songs if s.get("id") == sid), None)


def exact_search(songs, query):
    if isinstance(songs, Catalog):
        ids = songs.ids(query.strip())
        if ids:
            return [songs.by_id[sid] for sid in ids]
    return []


def public_catalog(songs, region, source):
    if not source:
        # An unavailable configured source must not expose the archive as a replacement catalog.
        if os.getenv("JIETNG_NOTESHUB_DATA"):
            return Catalog(songs, None, {}, {})
        return [song for song in songs if _available(song)]
    try:
        library, index = _library(*source, region)
    except (OSError, ValueError, KeyError, TypeError):
        library, index = {}, {}
    return Catalog(songs, source[0], library, index)


def _view(region):
    from modules.config_loader import read_dxdata

    songs = read_dxdata(region)[0]
    if isinstance(songs, Catalog):
        return songs
    return public_catalog(songs, region, constant_source())


def _regional_search(song):
    return _key("\n".join([song["id"], song["title"], song["artist"], *(song.get("search_acronyms") or [])]))


def _regional(song):
    return dict(
        id=song["id"],
        key=song["id"],
        title=song["title"],
        artist=song["artist"],
        type=song["type"],
        bpm=song.get("bpm"),
        version=song.get("version"),
        genre=song.get("category"),
        cover_name=song.get("cover_name"),
        levels=[
            dict(
                difficulty=s["difficulty"].upper().replace("REMASTER", "Re:MASTER"),
                level=s.get("level"),
                maxNotes=(s.get("noteCounts") or {}).get("total"),
                constant=s.get("internalLevelValue"),
                designer=s.get("noteDesigner"),
            )
            for s in song.get("sheets", [])
        ],
    )


def link_records(rows, region):
    """Fill display links only. Never modify the source score, chart constant or Rating."""
    if all(r.get("song_id") for r in rows):
        return rows
    songs = _view(region)
    if not isinstance(songs, Catalog):
        return rows
    by_id, index = songs.library, songs.index
    for row in rows:
        if row.get("song_id"):
            continue
        kind = row["type"]
        if kind == "N/A" and re.match(r"^\[.\]", row["name"]):
            kind = "utage"
        matches = index.get((_key(row["name"]), kind), [])
        if not matches:
            continue
        song = by_id[matches[0]["id"]]
        if len(matches) == 1:
            row["song_id"] = song["id"]
        else:
            row["catalog_query"] = row["name"]
        row["type"] = kind
        if song["cover_name"] and len({m.get("cover") for m in matches}) == 1:
            row["cover_name"] = song["cover_name"]
    return rows


def record_songs(region, title, kind):
    """Resolve an exact chart type, including paired UTAGE, without a full catalog search."""
    songs = _view(region)
    if isinstance(songs, Catalog):
        matches = songs.index.get((_key(title), kind), [])
        if len(matches) == 1 or (
            len(matches) == 2
            and {m["id"] for m in matches} == {matches[0]["id"].split("_")[0] + side for side in ("_L", "_R")}
        ):
            return [songs.library[m["id"]] for m in sorted(matches, key=lambda s: s["id"])]
        return []
    return [_regional(s) for s in songs if s["title"] == title and s["type"] == kind]


def _catalog_detail(song, regional):
    """Join one selected entry only. Do not mutate cached levels or mix variants and paired sides."""
    from modules.catalog import song_stats
    from shared.score_rules import JUDGEMENT_ROWS

    totals = song.get("totals")
    if totals is None and isinstance(regional, Catalog):
        try:
            charts = _detail(regional.root, song)["charts"]
            totals = {c["difficulty"]: c["maxNotes"] for c in charts}
        except (OSError, ValueError, KeyError, TypeError):
            pass
    totals = totals or {}
    source = resolve(regional, song["id"]) or {}
    sheets = source.get("sheets", [])
    by_diff = {s["difficulty"]: s for s in sheets}
    levels = []
    for chart in song["levels"]:
        diff = chart["difficulty"].lower().replace(":", "")
        sheet = by_diff.get("utage" if song["type"] == "utage" else diff, {})
        counts = sheet.get("noteCounts") or {}
        total = totals.get(chart["difficulty"]) or chart.get("maxNotes") or counts.get("total")
        if song["key"].endswith(("_L", "_R")) or (total and total != counts.get("total")):
            counts = {}
        constant = chart.get("constant")
        if constant is None:
            constant = sheet.get("internalLevelValue")
        designer = chart.get("designer") or sheet.get("noteDesigner")
        losses = None
        if diff in ("master", "remaster") and counts.get("tap") is not None and song["type"] != "utage":
            losses = song_stats.losses(counts)
        levels.append(
            dict(
                chart,
                constant=constant,
                designer=designer,
                maxNotes=total,
                counts=[counts.get(k) for k in JUDGEMENT_ROWS],
                regions=sheet.get("regions") or {},
                ratings=song_stats.ratings(constant)
                if diff in ("expert", "master", "remaster") and song["type"] != "utage"
                else [],
                losses=losses,
            )
        )
    song = dict(song, version=source.get("version"))
    same_regions = levels and all(lvl["regions"] == levels[0]["regions"] for lvl in levels)
    return dict(
        song,
        levels=levels,
        thresholds=song_stats.THRESHOLDS,
        regions=levels[0]["regions"] if same_regions else {},
        split_regions=not same_regions,
    )


def browse(region, q="", kind="", level="", sid=""):
    """Use the same active catalog as API and chat, preserving NotesHub release order."""
    songs = _view(region)
    query = _key(q)
    if isinstance(songs, Catalog):
        items = list(songs.library.values())
        if query:
            exact = songs.ids(query)
            if exact:
                items = [songs.library[key] for key in exact]
            else:
                items = [
                    s
                    for s in items
                    if query in s["search"] or query in _regional_search(songs.by_id[s["id"]])
                ]
        selected = [songs.library[key] for key in songs.ids(sid)] if sid else []
    else:
        items = [_regional(s) for s in songs if not query or query in _regional_search(s)]
        selected = [_regional(s) for s in songs if sid and s["id"] == sid]
    details = [_catalog_detail(song, songs) for song in selected]
    return [
        s
        for s in items
        if (not kind or s["type"] == kind)
        and (not level or any(chart["level"] == level for chart in s["levels"]))
    ], details


def constant_source():
    root = _root()
    if not root:
        return None
    try:
        return root, tuple(
            (root / name).stat().st_mtime_ns if (root / name).is_file() else 0
            for name in ("index.json", "aliases.json", "intl-overrides.json")
        )
    except OSError:
        return None


def apply_constants(songs, region, source):
    """Update only unambiguous active charts. Keep missing and archived charts intact."""
    from collections import Counter

    try:
        by_id, index = _library(*source, region)
    except (OSError, ValueError, KeyError, TypeError):
        return
    titles = Counter((_key(s["title"]), s["type"]) for s in songs)
    keys = Counter((_key(s['title']), s['type'], _key(s.get('artist', ''))) for s in songs)
    for song in songs:
        key = (_key(song['title']), song['type'], _key(song.get('artist', '')))
        if keys[key] != 1:
            continue
        matches = _matches(index, song)
        if len(matches) != 1:
            continue
        item = by_id[matches[0]["id"]]
        if titles[key[:2]] > 1 and _key(item["artist"]) != key[2]:
            continue
        levels = defaultdict(list)
        for row in item["levels"]:
            if row["chartType"].lower() != song["type"]:
                continue
            diff = "utage" if song["type"] == "utage" else row["difficulty"].lower().replace(":", "")
            levels[diff].append(row)
        for sheet in song.get("sheets", []):
            if sheet.get("regions") and not any(sheet["regions"].values()):
                continue
            choices = levels[sheet["difficulty"]]
            if len(choices) != 1:
                continue
            row = choices[0]
            value = row.get("constant")
            if type(value) in (int, float) and 0 < value < 30:
                sheet["internalLevelValue"] = value


def jp_version_lists():
    """NotesHub builds these release names from the Japanese AddVersion field."""
    source = constant_source()
    if not source:
        raise ValueError("NotesHub catalog unavailable")
    root, revision = source
    groups = defaultdict(list)
    for kind, song in _catalog(root, revision[0], "jp")[0].values():
        if kind not in ("std", "dx") or not any(
            row["difficulty"] == "MASTER" and row["chartType"].lower() == kind for row in song["levels"]
        ):
            continue
        title = song["title"]
        variant = _TITLE_VARIANTS.get(song["id"])
        if variant and title == variant[0]:
            title = variant[1]
        groups[song["version"]].append(dict(title=title, type=kind, difficulty="master"))
    return [dict(version=name, charts=charts) for name, charts in groups.items()]
