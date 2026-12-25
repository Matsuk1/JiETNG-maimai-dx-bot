import hashlib
import io
import json

import pytest
from PIL import Image

from modules.catalog.noteshub import browse, chart_metadata, cover_path
from scripts.sync_noteshub import MANIFEST, sync


def sample(title="First", alias="Synonym", *, regional=None):
    data = {}
    level = dict(chartType="DX", difficulty="MASTER", level="13", constant=13.2)
    song = dict(id="012345", title=title, artist="Artist", levels=[level], cover="/covers/002345.webp")
    chart = dict(difficulty="MASTER", maxNotes=800, notes="unpublished")
    index = {"songs": [song], "count": 1}
    entries = {
        "data/index.json": index,
        "data/charts/012345.json": dict(id="012345", title=title, charts=[chart]),
    }
    if regional is not None:
        extra = dict(song, id="000854", title="Regional", scoreRegions=["intl"], version="Limited")
        row = dict(position=0, song=extra)
        index["regionalSongs"] = [row]
        if regional == "duplicate":
            extra["id"] = song["id"]
        elif regional == "position":
            row["position"] = 2
        elif regional == "unrestricted":
            del extra["scoreRegions"]
        elif regional == "invalid_region":
            extra["scoreRegions"] = "intl"
        elif regional == "orphan":
            index["regionalSongs"] = []
        key = "000855" if regional == "wrong_id" else "000854"
        entries[f"data/charts/{key}.json"] = dict(id=key, title=extra["title"], charts=[chart])
    packed = b""
    files = {}
    for path, content in entries.items():
        block = json.dumps(content).encode()
        files[path] = dict(offset=len(packed), length=len(block))
        packed += block
    digest = hashlib.sha256(packed).hexdigest()
    pack = "/data/app/chart-pack-" + digest[:16] + ".bin"
    data[pack] = packed
    data[MANIFEST] = json.dumps(
        dict(schema=1, sha256=digest, pack=pack, files=files, bytes=len(packed))
    ).encode()
    data["/data/aliases.json"] = json.dumps(dict(byTitleType={title: {"dx": [alias]}})).encode()
    data["/data/intl-overrides.json"] = b'{"overrides":[]}'
    cover = io.BytesIO()
    Image.new("RGB", (10, 10)).save(cover, format="WEBP")
    data["/covers/002345.webp"] = cover.getvalue()
    return data


def test_publish_and_reload(tmp_path, monkeypatch):
    monkeypatch.setenv("JIETNG_NOTESHUB_DATA", str(tmp_path))
    data = sample()
    calls = []

    def fetch(path, limit):
        calls.append(path)
        return data[path]

    assert sync(tmp_path, fetch=fetch)
    first = (tmp_path / "current").resolve()
    assert not (tmp_path / "current").readlink().is_absolute()
    assert "unpublished" not in (first / "charts/012345.json").read_text()
    assert browse("jp", "synonym")[0][0]["title"] == "First"
    assert cover_path("002345.webp").is_file()
    calls.clear()
    assert not sync(tmp_path, fetch=fetch)
    assert not any(p.endswith((".bin", ".webp")) for p in calls)
    data = sample("Second")
    assert sync(tmp_path, fetch=fetch)
    assert first.is_dir() and not any(p.endswith(".webp") for p in calls)
    assert browse("jp", sid="nh-012345")[1][0]["title"] == "Second"
    assert chart_metadata(dict(title="Second", type="dx"))[0]["charts"][0]["maxNotes"] == 800
    data = sample("Second", "Another alias")
    assert sync(tmp_path, fetch=fetch)
    assert browse("jp", "another alias")[0]
    assert not first.exists() and len(list(tmp_path.glob("release-*"))) == 2


@pytest.mark.parametrize(
    "problem",
    ["truncated", "digest", "bounds", "changed", "unavailable", "bad_alias", "bad_path", "bad_cover"],
)
def test_keep_current_on_failure(tmp_path, problem):
    data = sample()

    def fetch(path, limit):
        return data[path]

    assert sync(tmp_path, fetch=fetch)
    first = (tmp_path / "current").resolve()
    data = sample("Second")
    manifest = json.loads(data[MANIFEST])
    key = manifest["pack"]
    if problem == "truncated":
        data[key] = data[key][:-1]
    elif problem == "digest":
        data[key] = b"x" + data[key][1:]
    elif problem == "bounds":
        manifest["files"]["data/index.json"]["offset"] = 1
    elif problem == "bad_path":
        manifest["pack"] = "https://invalid.example/pack"
    elif problem == "bad_alias":
        data["/data/aliases.json"] = b'{"byTitleType":[]}'
    elif problem == "bad_cover":
        independent = tmp_path / "independent"
        data["/covers/002345.webp"] = b"invalid"
        with pytest.raises(OSError):
            sync(independent, fetch=fetch)
        assert not (independent / "current").exists()
        return
    data[MANIFEST] = json.dumps(manifest).encode()

    def broken(path, limit):
        if path == key:
            if problem == "changed":
                data["/data/aliases.json"] = b'{"byTitleType":{}}'
            if problem == "unavailable":
                raise TimeoutError()
        return data[path]

    with pytest.raises((ValueError, TimeoutError)):
        sync(tmp_path, fetch=broken)
    assert (tmp_path / "current").resolve() == first
    assert not list(tmp_path.glob(".staging-*"))


def test_regional_pack_order_and_visibility(tmp_path, monkeypatch):
    from modules.catalog import noteshub

    monkeypatch.setenv("JIETNG_NOTESHUB_DATA", str(tmp_path))
    data = sample(regional="intl")
    assert sync(tmp_path, fetch=lambda path, limit: data[path])
    assert [s["id"] for s in browse("intl")[0]] == ["000854", "012345"]
    assert browse("intl", sid="000854")[1][0]["levels"][0]["maxNotes"] == 800
    assert [s["id"] for s in browse("jp")[0]] == ["012345"]
    assert browse("jp", "Regional", sid="000854") == ([], [])
    assert not noteshub.record_songs("jp", "Regional", "dx")
    assert noteshub.record_songs("intl", "Regional", "dx")[0]["id"] == "000854"


@pytest.mark.parametrize(
    "problem", ["duplicate", "position", "unrestricted", "invalid_region", "orphan", "wrong_id"]
)
def test_bad_regional_pack_keeps_current(tmp_path, problem):
    data = sample()
    assert sync(tmp_path, fetch=lambda path, limit: data[path])
    original = (tmp_path / "current").resolve()
    data = sample(regional=problem)
    with pytest.raises(ValueError):
        sync(tmp_path, fetch=lambda path, limit: data[path])
    assert (tmp_path / "current").resolve() == original


def test_pin_release_through_detail_read(tmp_path, monkeypatch):
    from modules.catalog import noteshub

    monkeypatch.setenv("JIETNG_NOTESHUB_DATA", str(tmp_path))
    data = sample()
    assert sync(tmp_path, fetch=lambda path, limit: data[path])
    old_detail = noteshub._detail

    def change_before_detail(root, item):
        changed = sample("Next")
        assert sync(tmp_path, fetch=lambda path, limit: changed[path])
        return old_detail(root, item)

    with monkeypatch.context() as patch:
        patch.setattr(noteshub, "_detail", change_before_detail)
        details = browse("jp", sid="nh-012345")[1]
        assert details[0]["title"] == "First"
        assert details[0]["levels"][0]["maxNotes"] == 800
    assert browse("jp", sid="nh-012345")[1][0]["title"] == "Next"


def test_independent_override_update(tmp_path, monkeypatch):
    monkeypatch.setenv("JIETNG_NOTESHUB_DATA", str(tmp_path))
    data = sample()
    assert sync(tmp_path, fetch=lambda path, limit: data[path])
    assert browse("intl")[0][0]["levels"][0]["constant"] == 13.2
    data["/data/intl-overrides.json"] = json.dumps(
        {"overrides": [{"songId": "012345", "difficulty": "MASTER", "constant": 13.4}]}
    ).encode()
    assert sync(tmp_path, fetch=lambda path, limit: data[path])
    assert browse("intl")[0][0]["levels"][0]["constant"] == 13.4
    assert browse("jp")[0][0]["levels"][0]["constant"] == 13.2


@pytest.mark.parametrize("region", ["jp", "intl"])
def test_active_ids_across_catalog_records_and_chat(tmp_path, monkeypatch, region):
    from gateways.commands import parse_action
    from modules import config_loader
    from modules.catalog import noteshub
    from modules.messages.actions import valid_action
    from modules.platform import service
    from modules.song_matcher import find_matching_songs

    def legacy(key, title, kind, available=True):
        return dict(
            id=key,
            type=kind,
            title=title,
            artist="A",
            sheets=[
                dict(
                    difficulty="master",
                    level="13",
                    internalLevelValue=13.0,
                    regions={"jp": available, "intl": False},
                )
            ],
        )

    regional = [
        legacy("abc001", "Test", "dx"),
        legacy("abc002", "Test", "std"),
        legacy("abc003", "Removed", "dx", False),
        legacy("abc004", "Absent", "dx"),
        legacy("abc005", "[奏]Pair", "utage"),
    ]
    index = []
    (tmp_path / "charts").mkdir()
    for key, title, kind in [
        ("000001", "Test", "STD"),
        ("010001", "Test", "DX"),
        ("010002", "Removed", "DX"),
        ("010003", "New", "DX"),
        ("111111_L", "[奏]Pair (L)", "UTAGE"),
        ("111111_R", "[奏]Pair (R)", "UTAGE"),
    ]:
        level = dict(difficulty="MASTER", level="13", chartType=kind, constant=13.3)
        index.append(dict(id=key, title=title, artist="A", levels=[level]))
        data = dict(id=key, title=title, charts=[dict(level, maxNotes=123)])
        (tmp_path / "charts" / (key + ".json")).write_text(json.dumps(data))
    (tmp_path / "index.json").write_text(json.dumps(dict(songs=index)))
    source = tmp_path / "regional.json"
    source.write_text(json.dumps(dict(songs=regional, versions=[])))
    monkeypatch.setenv("JIETNG_NOTESHUB_DATA", str(tmp_path))
    monkeypatch.setattr(config_loader, "DXDATA_FILE", str(source))
    catalog = config_loader.read_dxdata(region)[0]
    assert [s["id"] for s in catalog] == ["000001", "010001", "010003", "111111_L", "111111_R"]
    assert [s["id"] for s in browse(region)[0]] == [s["id"] for s in catalog]
    for sid in ("abc003", "abc004", "010002", "nh-010002"):
        assert not noteshub.resolve(catalog, sid)
        assert not browse(region, sid=sid)[1]
    assert not browse(region, "Absent")[0]
    assert not noteshub.record_songs(region, "Removed", "dx")
    for key in ("010001", "abc001", "nh-010001"):
        assert find_matching_songs(key, catalog)[0]["id"] == "010001"
        assert service.charts(region, key)["song"]["id"] == "010001"
    assert service.charts(region, "010003")["song"]["sheets"][0]["noteCounts"]["total"] == 123
    assert not noteshub.resolve(catalog, "abc005")
    for key in ("111111_L", "111111_R"):
        action = parse_action("search-song " + key)
        assert valid_action(action) and action["song_id"] == key
        assert [s["id"] for s in service.charts(region, key)["noteshub"]] == [key]
    assert not parse_action("search-song 111111_X")
    assert not valid_action(dict(name="song", song_id="111111_X"))
    rows = service.public_records([dict(name=s["title"], type=s["type"]) for s in regional], region)
    assert [r["song_id"] for r in rows] == ["010001", "000001", None, None, None]
    assert [s["id"] for s in config_loader.read_dxdata(region, include_generated=False)[0]] == [
        s["id"] for s in regional
    ]
