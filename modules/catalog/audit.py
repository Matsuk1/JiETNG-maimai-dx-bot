"""Compare official song versions without writing catalog data."""

import re
from collections import defaultdict

from modules.maimai_utils import normalize

_VERSIONS = {
    name.casefold(): name
    for name in (
        "GreeN",
        "ORANGE",
        "PiNK",
        "MURASAKi",
        "MiLK",
        "FiNALE",
        "Splash",
        "UNiVERSE",
        "FESTiVAL",
        "BUDDiES",
        "PRiSM",
        "CiRCLE",
        "MAGiCAL",
    )
}
_VERSIONS["スプラッシュ"] = "Splash"


def _canonical_music_version(label):
    label = normalize(label)
    key = "".join(label.casefold().split())
    if not key:
        return ""
    plus = " PLUS" if key.endswith("plus") else ""
    base = key.removesuffix("plus")
    if base == "maimai":
        return "maimai" + plus
    base = re.sub(r"^(?:maimai|maima(?=dx))", "", base)
    base = re.sub(r"^(?:でらっくす|deluxe|dx)", "", base)
    if not base:
        return "maimaiでらっくす" + plus
    return _VERSIONS[base] + plus if base in _VERSIONS else label


def _version_index(version_lists):
    index = {}
    if not isinstance(version_lists, list) or not 1 <= len(version_lists) <= 100:
        raise ValueError("Invalid version catalog")
    for group in version_lists:
        if not isinstance(group, dict) or not isinstance(group.get("version"), str):
            raise ValueError("Missing version label")
        version = _canonical_music_version(group["version"])
        charts = group.get("charts")
        if not version or not isinstance(charts, list) or len(charts) > 10000:
            raise ValueError("Invalid version group")
        for chart in charts:
            if (
                not isinstance(chart, dict)
                or not isinstance(chart.get("title"), str)
                or chart.get("type") not in ("std", "dx")
                or chart.get("difficulty") != "master"
            ):
                raise ValueError("Invalid MASTER chart")
            key = (normalize(chart["title"]), chart["type"])
            if key[0] == "Link":
                continue
            if key in index and index[key][0] != version:
                raise ValueError("Conflicting release versions")
            index[key] = (version, chart)
    if not any(group["charts"] for group in version_lists):
        raise ValueError("Empty version catalog")
    return index


def audit_music_versions(version_lists, dxdata):
    index = defaultdict(list)
    for song in dxdata['songs']:
        for sheet in song.get('sheets', []):
            if sheet.get('regions') and not any(sheet['regions'].values()):
                continue
            if sheet['difficulty'] == 'master':
                index[(normalize(song['title']), sheet.get('type', song.get('type')))].append((song, sheet))
    issues = []
    for key, (official, source) in _version_index(version_lists).items():
        candidates = index.get(key, [])
        if len(candidates) != 1:
            continue
        song, sheet = candidates[0]
        current = sheet.get('version', song.get('version', ''))
        if _canonical_music_version(current) != official:
            chart = {**source, 'song_id': song.get('id'), 'version': current}
            issues.append({'kind': 'version_mismatch', 'official_version': official, 'chart': chart})
    return issues
