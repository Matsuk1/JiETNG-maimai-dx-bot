"""Export only NotesHub metadata used by the JiETNG catalog API."""

import argparse
import json
import re
import shutil
from pathlib import Path


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def export_catalog(index, read_chart, copy_cover, destination):
    charts = destination / "charts"
    charts.mkdir(parents=True, exist_ok=False)
    (destination / "covers").mkdir()
    songs = []
    for song in index["songs"]:
        key = song["id"]
        if not re.fullmatch(r"[0-9]{6}(?:_[LR])?", key):
            raise ValueError("Unknown chart ID format")
        detail = read_chart(key)
        if detail["id"] != key or song["title"] != detail["title"]:
            raise ValueError(f"Index mismatch for {key}")
        entry = {
            field: song[field]
            for field in (
                "id",
                "title",
                "artist",
                "bpm",
                "aliases",
                "genre",
                "version",
                "releaseDate",
                "scoreRegions",
            )
            if field in song
        }
        entry["levels"] = [
            {k: level[k] for k in ("chartType", "difficulty", "level", "constant", "designer") if k in level}
            for level in song["levels"]
        ]
        name = song.get("cover", "").split("/")[-1]
        if re.fullmatch(r"[0-9]{6}\.webp", name) and copy_cover(name, destination / "covers" / name):
            entry["cover"] = name
        songs.append(entry)
        fields = ("difficulty", "level", "constant", "designer", "maxNotes", "enabled")
        write(
            charts / f"{key}.json",
            {
                "id": key,
                "title": song["title"],
                "charts": [{k: chart[k] for k in fields if k in chart} for chart in detail["charts"]],
            },
        )
    write(destination / "index.json", {"songs": songs})
    return len(songs)


def package(source, destination):
    def copy_cover(name, path):
        cover = source.parent / "covers" / name
        if cover.is_file():
            shutil.copyfile(cover, path)
            return True
        return False

    count = export_catalog(
        json.loads((source / "index.json").read_text(encoding="utf-8")),
        lambda key: json.loads((source / "charts" / f"{key}.json").read_text(encoding="utf-8")),
        copy_cover,
        destination,
    )
    for name, field in (("aliases", "byTitleType"), ("intl-overrides", "overrides")):
        path = source / f"{name}.json"
        if path.is_file():
            write(destination / path.name, {field: json.loads(path.read_text(encoding="utf-8"))[field]})
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    print(package(args.source, args.destination), "songs")
