"""Identity boundary tests without a running database or external clients."""

import json
import subprocess
import sys
from unittest.mock import Mock
from uuid import UUID, uuid4

from pymysql.err import IntegrityError

from modules import accounts
from modules.clients.line import identity


def test_standalone_app_without_line_sdk():
    subprocess.run(
        [
            sys.executable,
            "-c",
            """
import os, sys
os.environ.pop("JIETNG_LINE_GATEWAY_URL", None)
sys.modules["linebot"] = None
from modules.application import create_app
from modules.runtime.lifecycle import start_runtime
app = create_app()
assert "line_handler" not in app.extensions
assert "modules.clients.line.profile" not in sys.modules
assert "modules.commands.registry" not in sys.modules
assert "gateways.cards.profiles" not in sys.modules
assert "modules.clients.line.menus" not in sys.modules
client = app.test_client()
assert client.post("/linebot/webhook").status_code == 404
assert client.get("/linebot/liff").status_code == 404
assert client.get("/api/v2/users").status_code == 404
assert client.get("/linebot/settings").status_code != 404
""",
        ],
        check=True,
        timeout=30,
    )


def test_registered_identity_resolves_in_both_directions(monkeypatch):
    line = "U" + "a" * 32
    account = accounts.Account(str(uuid4()), "legacy-key")
    lookup = Mock(return_value=account)
    monkeypatch.setattr(accounts, "by_identity", lookup)
    monkeypatch.setattr(accounts, "identity_for_user", Mock(return_value=line))
    assert identity.sender(line) == account.user_id
    assert identity.recipient(account.user_id) == line
    assert identity.sender(account.account_id) is None
    lookup.assert_called_once_with("line", line)
    accounts.identity_for_user.assert_called_once_with("line", "legacy-key")


def test_new_identity_uses_random_uuid_not_subject(monkeypatch):
    monkeypatch.setattr(accounts, "by_identity", lambda *_: None)
    register = Mock(side_effect=lambda account, *_: account)
    monkeypatch.setattr(accounts, "_register", register)
    subject = "U" + "f" * 32
    uid = identity.sender(subject, create=True)
    assert UUID(uid).version == 4
    register.assert_called_once_with(accounts.Account(uid, uid), {}, ("line", subject))


def test_racing_login_uses_other_transaction_winner(monkeypatch):
    winner = accounts.Account(str(uuid4()), "old")
    monkeypatch.setattr(accounts, "by_identity", Mock(side_effect=[None, winner]))
    monkeypatch.setattr(accounts, "_register", Mock(side_effect=IntegrityError(1062, "duplicate")))
    assert accounts.verified_account("line", "U" + "0" * 32) == winner


def test_chart_lookup_preserves_type_pairs_and_does_not_return_raw_data(tmp_path, monkeypatch):
    from modules.catalog.noteshub import chart_metadata

    monkeypatch.setenv("JIETNG_NOTESHUB_DATA", str(tmp_path))
    charts = tmp_path / "charts"
    charts.mkdir()
    songs = []
    for key, kind, title in [
        ("000001", "STD", "A"),
        ("010001", "DX", "A"),
        ("100001_L", "UTAGE", "[宴]A (L)"),
        ("100001_R", "UTAGE", "[宴]A (R)"),
        ("000002", "STD", "B"),
        ("000003", "STD", "B"),
    ]:
        song = {"id": key, "levels": [{"chartType": kind}], "artist": "someone", "title": title}
        songs.append(song)
        detail = dict(song, charts=[{"difficulty": "MASTER", "maxNotes": 200, "notes": "private"}])
        (charts / (key + ".json")).write_text(json.dumps(detail))
    (tmp_path / "index.json").write_text(json.dumps({"songs": songs}))
    assert chart_metadata({"title": "A", "type": "dx"})[0]["id"] == "010001"
    assert chart_metadata({"title": "B", "type": "std", "artist": "someone"}) == []
    pair = chart_metadata({"title": "[宴]A", "type": "utage", "artist": "someone"})
    assert [part["id"] for part in pair] == ["100001_L", "100001_R"]
    assert "notes" not in pair[0]["charts"][0]


def test_noteshub_library_search_filter_region_and_legacy(tmp_path, monkeypatch):
    from modules import config_loader
    from modules.catalog.noteshub import browse, cover_path
    from scripts.package_noteshub import package

    source = tmp_path / "data"
    (source / "charts").mkdir(parents=True)
    (tmp_path / "covers").mkdir()
    (tmp_path / "covers" / "000001.webp").write_bytes(b"fixture")
    song = dict(
        id="010001",
        title="Track",
        artist="Someone",
        cover="/covers/000001.webp",
        levels=[dict(difficulty="MASTER", chartType="DX", level="13+", constant=13.8)],
    )
    (source / "index.json").write_text(json.dumps(dict(songs=[song])))
    (source / "charts" / "010001.json").write_text(
        json.dumps(dict(song, charts=[dict(difficulty="MASTER", maxNotes=500, notes="raw")]))
    )
    (source / "aliases.json").write_text(json.dumps({"byTitleType": {"Track": {"dx": ["Melody"]}}}))
    (source / "intl-overrides.json").write_text(
        json.dumps({"overrides": [dict(songId="010001", difficulty="MASTER", constant=13.7)]})
    )
    out = tmp_path / "catalog"
    assert package(source, out) == 1
    assert "raw" not in (out / "charts" / "010001.json").read_text()
    monkeypatch.setenv("JIETNG_NOTESHUB_DATA", str(out))
    monkeypatch.setattr(
        config_loader,
        "read_dxdata",
        lambda r: ([dict(song, id="abc123", type="dx"), dict(song, id="def456", type="std")], []),
    )
    items, detail = browse("jp", "ＭＥＬＯＤＹ", "dx", "13+", "abc123")
    assert len(items) == 1 and items[0]["id"] == "010001"
    assert detail[0]["levels"][0]["maxNotes"] == 500
    assert browse("intl", sid=items[0]["id"])[1][0]["levels"][0]["constant"] == 13.7
    assert browse("jp")[0][0]["levels"][0]["constant"] == 13.8
    assert not browse("jp", kind="std")[0] and not browse("jp", level="14")[0]
    assert not browse("jp", sid="def456")[1]
    assert cover_path("../000001.webp") is None
    assert cover_path("000001.webp").read_bytes() == b"fixture"
    monkeypatch.delenv("JIETNG_NOTESHUB_DATA")
    assert len(browse("jp")[0]) == 2


def test_noteshub_legacy_utage_and_title_variants(tmp_path, monkeypatch):
    from modules.catalog.noteshub import browse, link_records

    def entry(key, title, kind):
        return dict(
            id=key, title=title, artist="A", levels=[dict(chartType=kind, level="13", difficulty="MASTER")]
        )

    songs = [
        entry("012026", "ルミネイシヨン", "DX"),
        entry("100001_L", "[奏]A (L)", "UTAGE"),
        entry("100001_R", "[奏]A (R)", "UTAGE"),
    ]
    (tmp_path / "index.json").write_text(json.dumps(dict(songs=songs)))
    monkeypatch.setenv("JIETNG_NOTESHUB_DATA", str(tmp_path))
    rows = [
        dict(name="ルミネイション", type="dx"),
        dict(name="[奏]A", type="N/A"),
        dict(name="A (Remix)", type="dx"),
    ]
    link_records(rows, "jp")
    assert rows[0]["song_id"] == "012026"
    assert rows[1]["catalog_query"] == "[奏]A" and rows[1]["type"] == "utage"
    assert "song_id" not in rows[2]
    assert {s["key"] for s in browse("jp", rows[1]["catalog_query"])[0]} == {"100001_L", "100001_R"}
