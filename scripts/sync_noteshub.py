"""Publish an immutable, metadata-only NotesHub catalog to JiETNG's read-only mount."""

import argparse
import fcntl
import hashlib
import io
import json
import os
import re
import shutil
import tempfile
from pathlib import Path

import requests
from PIL import Image

from scripts.package_noteshub import export_catalog, write

ORIGIN = "https://notes.shimoku.org"
MANIFEST = "/data/app/manifest.json"
MIB = 1024 * 1024


def require(condition, message):
    if not condition:
        raise ValueError(message)


def download(path, limit):
    # The host is fixed. Manifest paths and cover filenames are validated before use.
    with requests.get(
        ORIGIN + path,
        timeout=(8, 35),
        stream=True,
        allow_redirects=False,
        headers={"Cache-Control": "no-cache"},
    ) as response:
        require(response.status_code == 200, f"NotesHub {path}: HTTP {response.status_code}")
        data = bytearray()
        for chunk in response.iter_content(65536):
            data.extend(chunk)
            require(len(data) <= limit, f"Oversized {path}")
        return bytes(data)


def release(fetch):
    manifest = json.loads(fetch(MANIFEST, MIB))
    digest = manifest["sha256"]
    require(manifest["schema"] == 1 and re.fullmatch("[0-9a-f]{64}", digest), "Invalid manifest")
    require(manifest["pack"] == f"/data/app/chart-pack-{digest[:16]}.bin", "Invalid pack path")
    require(isinstance(manifest["bytes"], int) and 0 < manifest["bytes"] <= 64 * MIB, "Invalid pack length")
    aliases = json.loads(fetch("/data/aliases.json", 5 * MIB))["byTitleType"]
    overrides = json.loads(fetch("/data/intl-overrides.json", 5 * MIB))["overrides"]
    require(
        isinstance(aliases, dict)
        and all(
            isinstance(group, dict)
            and all(
                isinstance(names, list) and all(isinstance(n, str) for n in names) for names in group.values()
            )
            for group in aliases.values()
        ),
        "Invalid aliases",
    )
    require(
        isinstance(overrides, list)
        and all(
            isinstance(row["songId"], str)
            and isinstance(row["difficulty"], str)
            and isinstance(row["constant"], (int, float))
            and 0 <= row["constant"] < 30
            for row in overrides
        ),
        "Invalid international overrides",
    )
    extras = {"aliases.json": {"byTitleType": aliases}, "intl-overrides.json": {"overrides": overrides}}
    fingerprint = hashlib.sha256(
        json.dumps([digest, extras], sort_keys=True, allow_nan=False).encode()
    ).hexdigest()
    return manifest, extras, fingerprint


def merged_songs(index):
    """Restore NotesHub's full order from the backward-compatible mobile index."""
    common = index["songs"]
    regional = index.get("regionalSongs", [])
    require(isinstance(common, list) and isinstance(regional, list), "Invalid song lists")
    songs = common.copy()
    previous = -1
    for entry in regional:
        position, song = entry["position"], entry["song"]
        require(type(position) is int and previous < position <= len(songs), "Invalid regional position")
        require("scoreRegions" in song, "Missing regional restriction")
        songs.insert(position, song)
        previous = position
    for song in songs:
        if "scoreRegions" in song:
            regions = song["scoreRegions"]
            require(
                isinstance(regions, list) and regions and all(r in ("jp", "intl", "cn") for r in regions),
                "Invalid score regions",
            )
    return songs


def catalog_reader(manifest, payload):
    require(
        len(payload) == manifest["bytes"] and hashlib.sha256(payload).hexdigest() == manifest["sha256"],
        "Chart pack length or SHA-256 mismatch",
    )
    files = manifest["files"]
    end = 0
    for path, span in sorted(files.items(), key=lambda x: x[1]["offset"]):
        require(
            re.fullmatch(r"data/(?:index|charts/[0-9]{6}(?:_[LR])?)\.json", path), "Unexpected pack entry"
        )
        require(span["offset"] == end and span["length"] > 0, "Invalid pack offsets")
        end += span["length"]
    require(end == len(payload), "Invalid pack bounds")

    def read(path):
        span = files[path]
        start = span["offset"]
        return json.loads(payload[start : start + span["length"]])

    songs = merged_songs(read("data/index.json"))
    ids = {s["id"] for s in songs}
    require(songs and len(ids) == len(songs), "Empty or duplicate catalog")
    expected = {f"data/charts/{key}.json" for key in ids}
    require(expected == files.keys() - {"data/index.json"}, "Chart files do not match catalog IDs")
    for song in songs:
        require(
            isinstance(song["title"], str)
            and isinstance(song["artist"], str)
            and all(isinstance(name, str) for name in song.get("aliases", [])),
            "Invalid song metadata",
        )
        require(re.fullmatch(r"[0-9]{6}\.webp", song["cover"].split("/")[-1]), "Invalid cover name")
        require(
            song["levels"]
            and all(
                level["chartType"] in {"DX", "STD", "UTAGE"}
                and isinstance(level["difficulty"], str)
                and isinstance(level["level"], str)
                and isinstance(level.get("constant"), (float, int))
                and 0 <= level["constant"] < 30
                for level in song["levels"]
            ),
            "Invalid level metadata",
        )

    def chart(key):
        detail = read(f"data/charts/{key}.json")
        require(
            detail["charts"]
            and all(
                isinstance(c.get("difficulty"), str) and isinstance(c.get("maxNotes"), int)
                for c in detail["charts"]
            ),
            "Invalid chart metadata",
        )
        return detail

    return {"songs": songs}, chart


def verify_cover(data):
    with Image.open(io.BytesIO(data), formats=["WEBP"]) as image:
        require(image.width == image.height and 0 < image.width <= 2048, "Invalid cover size")
        image.load()


def sync(root, *, seed=None, fetch=download):
    root.mkdir(parents=True, exist_ok=True)
    with (root / ".sync.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        active = root / "current"
        previous = active.resolve(strict=True) if active.is_symlink() else None
        old = previous or (seed if seed and (seed / "index.json").is_file() else None)
        manifest, extras, fingerprint = release(fetch)
        if previous and json.loads((previous / "release.json").read_text())["fingerprint"] == fingerprint:
            print("NotesHub unchanged", fingerprint[:12])
            return False
        payload = fetch(manifest["pack"], manifest["bytes"])
        index, read_chart = catalog_reader(manifest, payload)
        if old:
            old_count = len(json.loads((old / "index.json").read_text())["songs"])
            require(len(index["songs"]) >= old_count * 0.9, "Unexpected catalog shrinkage")
        with tempfile.TemporaryDirectory(dir=root, prefix=".staging-") as temp:
            stage = Path(temp)
            target = stage / "catalog"
            downloaded = 0

            def cover(name, path):
                nonlocal downloaded
                if path.exists():
                    return True
                existing = old / "covers" / name if old else None
                if existing and existing.is_file():
                    data = existing.read_bytes()
                else:
                    data = fetch("/covers/" + name, 2 * MIB)
                    downloaded += 1
                verify_cover(data)
                path.write_bytes(data)
                return True

            count = export_catalog(index, read_chart, cover, target)
            for name, data in extras.items():
                write(target / name, data)
            require(release(fetch)[2] == fingerprint, "Source changed during download")
            write(
                target / "release.json", dict(fingerprint=fingerprint, sha256=manifest["sha256"], songs=count)
            )
            # The link must be relative: the container sees a different mount prefix.
            directory = "release-" + stage.name.removeprefix(".staging-")
            final = root / directory
            target.rename(final)
            link = stage / "current"
            link.symlink_to(directory)
            os.replace(link, active)
            print(f"Published {count} songs, {downloaded} new covers, {fingerprint[:12]}")
        for entry in root.glob("release-*"):
            if (
                entry.is_dir()
                and not entry.is_symlink()
                and (entry / "release.json").is_file()
                and entry.resolve() not in (previous, final.resolve())
            ):
                shutil.rmtree(entry)
        return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--seed", type=Path)
    args = parser.parse_args()
    sync(args.root, seed=args.seed)
