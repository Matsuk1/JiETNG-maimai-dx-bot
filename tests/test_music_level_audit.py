import asyncio
from unittest.mock import AsyncMock

import pytest
from lxml import etree

from modules.maimai import catalog as maimai


def block(title, difficulty='master', kind='dx', level='13'):
    return (
        f'<div class="music_{difficulty}_score_back w_450">'
        f'<div class="music_name_block">{title}</div>'
        f'<div class="music_lv_block">{level}</div>'
        f'<img class="music_kind_icon" src="/img/music_{kind}.png"></div>'
    )


@pytest.fixture
def audit_files(monkeypatch, tmp_path):
    import json

    from modules.catalog import checks as manager

    monkeypatch.delenv("JIETNG_NOTESHUB_DATA", raising=False)
    config = manager.config
    for key, filename in [
        ('DXDATA_FILE', 'dxdata.json'),
        ('OVERRIDE_FILE', 'override.csv'),
        ('AUTO_OVERRIDE_FILE', 'auto_override.csv'),
        ('JP_OVERRIDE_FILE', 'jp_override.csv'),
        ('INTL_OVERRIDE_FILE', 'intl_override.csv'),
    ]:
        monkeypatch.setattr(config, key, str(tmp_path / filename))
    monkeypatch.setattr(manager, '_AUDIT_REPORT_PATH', tmp_path / 'audit.json')
    monkeypatch.setattr(manager, '_AUDIT_LOCK_PATH', tmp_path / 'audit.lock')
    data = {
        'songs': [
            {
                'title': name,
                'id': name,
                'type': 'dx',
                'sheets': [
                    {
                        'difficulty': 'master',
                        'level': '13',
                        'internalLevelValue': constant,
                        'regions': {'jp': True, 'intl': True},
                    }
                ],
            }
            for name, constant in [('A', 13.5), ('B', 13.1)]
        ],
        'versions': [],
    }
    (tmp_path / 'dxdata.json').write_text(json.dumps(data))
    (tmp_path / 'override.csv').write_text('unrelated,dx,version,old\n')
    config._dxdata_cache.clear()
    groups = [
        {
            'version': 'GreeN',
            'charts': [{'title': name, 'type': 'dx', 'difficulty': 'master'} for name in ('A', 'B')],
        }
    ]
    report = {
        'status': 'complete',
        'analysis_version': manager._AUDIT_ANALYSIS_VERSION,
        'fingerprint': manager._audit_fingerprint(),
        'regions': {},
    }
    for region in ('jp', 'intl'):
        result = manager._recheck_versions(region, groups)
        result.update(status='complete', fetched_at=manager._audit_now())
        report['regions'][region] = result
    manager._persist_audit(report)
    yield manager, tmp_path
    config._dxdata_cache.clear()


def test_region_failure_keeps_success_and_never_persists_credentials(audit_files, monkeypatch):
    import json

    manager, path = audit_files
    monkeypatch.setattr(manager, 'login_to_maimai', AsyncMock(return_value={'cookie': 'secret-cookie'}))
    monkeypatch.setattr(
        manager,
        'get_music_version_lists',
        AsyncMock(side_effect=RuntimeError('private-error')),
    )
    from modules import dxdata_manager

    group = manager._load_audit_report()["regions"]["jp"]["version_lists"]
    monkeypatch.setattr(manager.noteshub, "jp_version_lists", lambda: group)
    monkeypatch.delenv("JIETNG_CATALOG_QUEUE", raising=False)
    monkeypatch.setattr(manager, "_credentials", lambda: ("private-user", "private-password"))
    monkeypatch.setattr(manager.threading.Thread, "start", lambda self: self.run())
    monkeypatch.setattr(dxdata_manager, "update_dxdata_with_comparison", lambda *_: {"success": True})
    manager.start_catalog_update([], manager.config.DXDATA_FILE, release_only=False)
    saved = manager._load_audit_report()
    assert saved["regions"]["jp"]["status"] == "complete"
    assert saved["regions"]["intl"]["status"] == "failed"
    assert saved["status"] == "partial"
    text = json.dumps(saved)
    assert 'private-' not in text and 'secret-cookie' not in text


def test_legacy_inferred_constants_are_ignored_with_manual_fallback(audit_files):
    manager, path = audit_files
    (path / 'jp_override.csv').write_text('A,dx,sheets,0,internalLevelValue,12.0\n')
    (path / 'intl_override.csv').write_text('A,dx,sheets,0,internalLevelValue,12.5\n')
    assert manager.config.read_dxdata('jp')[0][0]['sheets'][0]['internalLevelValue'] == 13.5
    assert manager.config.read_dxdata('intl')[0][0]['sheets'][0]['internalLevelValue'] == 13.5
    assert (
        manager.config.read_dxdata('jp', include_generated=False)[0][0]['sheets'][0]['internalLevelValue']
        == 13.5
    )
    (path / 'override.csv').write_text('A,dx,sheets,0,internalLevelValue,13.3\n')
    (path / 'intl_override.csv').write_text('A,dx,sheets,0,internalLevelValue,13.2\n')
    assert manager.config.read_dxdata('jp')[0][0]['sheets'][0]['internalLevelValue'] == 13.3
    assert manager.config.read_dxdata('intl')[0][0]['sheets'][0]['internalLevelValue'] == 13.3


def test_music_version_parser_and_selected_validation():
    selector = '<select name="version"><option value="0" selected>maimai</option><option value="13">でらっくす</option></select>'
    dom = etree.HTML(selector + block('A'))
    assert maimai.parse_music_version_options(dom) == {'0': 'maimai', '13': 'でらっくす'}
    assert maimai.parse_music_version_records(dom, '0')[0]['title'] == 'A'
    with pytest.raises(RuntimeError, match='different music version'):
        maimai.parse_music_version_records(dom, '13')
    with pytest.raises(RuntimeError, match='difficulty'):
        maimai.parse_music_version_records(etree.HTML(selector + block('A', difficulty='expert')), '0')


def test_version_fetch_uses_master_and_regional_host(monkeypatch):
    class Session:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

    selector = '<select name="version"><option value="0" selected>maimai</option></select>'
    monkeypatch.setattr(maimai, '_create_session', lambda *a, **kw: Session())
    fetch = AsyncMock(return_value=etree.HTML(selector + block('A')))
    monkeypatch.setattr(maimai, 'fetch_dom', fetch)
    groups = asyncio.run(maimai.get_music_version_lists({}, ver='intl'))
    assert (
        groups[0]['url']
        == 'https://maimaidx-eng.com/maimai-mobile/record/musicVersion/search/?version=0&diff=3'
    )
    assert fetch.await_count == 2
    assert fetch.await_args_list[0].args[1].endswith("/record/musicVersion/")


def test_versions_are_compared_by_chart_type_and_link_is_skipped():
    from modules.catalog.audit import audit_music_versions

    songs = [
        {'title': 'A', 'id': 'std', 'type': 'std', 'version': 'maimai', 'sheets': [{'difficulty': 'master'}]},
        {
            'title': 'A',
            'id': 'dx',
            'type': 'dx',
            'version': 'maimaiでらっくす',
            'sheets': [{'difficulty': 'master'}],
        },
        {
            'title': 'Link',
            'id': 'l1',
            'type': 'std',
            'version': 'wrong',
            'sheets': [{'difficulty': 'master'}],
        },
        {
            'title': 'Link',
            'id': 'l2',
            'type': 'std',
            'version': 'wrong',
            'sheets': [{'difficulty': 'master'}],
        },
    ]
    groups = [
        {
            'version': 'GreeN',
            'charts': [
                {'title': 'A', 'type': 'std', 'difficulty': 'master'},
                {'title': 'Link', 'type': 'std', 'difficulty': 'master'},
            ],
        },
        {'version': 'でらっくす', 'charts': [{'title': 'A', 'type': 'dx', 'difficulty': 'master'}]},
    ]
    issues = audit_music_versions(groups, {'songs': songs})
    assert len(issues) == 1
    assert issues[0]['chart']['song_id'] == 'std'
    assert issues[0]['chart']['version'] == 'maimai'
    assert issues[0]['official_version'] == 'GreeN'


def test_updating_data_does_not_bake_in_handwritten_overrides(audit_files, monkeypatch):
    import json

    from modules import dxdata_manager as manager

    _, path = audit_files
    source = json.loads((path / 'dxdata.json').read_text())
    (path / 'override.csv').write_text('A,dx,sheets,0,internalLevelValue,1.0\n')
    monkeypatch.setattr(manager, 'load_dxdata', lambda url: source)
    monkeypatch.setattr(manager, 'load_dxdata_version_history', lambda: None)
    monkeypatch.setattr(manager, 'save_dxdata_version_history', lambda stats: None)
    output = path / 'updated.json'
    assert manager.update_dxdata_with_comparison(['test-source'], str(output))['success']
    data = json.loads(output.read_text())
    assert data['songs'][0]['sheets'][0]['internalLevelValue'] == 13.5


def test_intl_official_splash_labels_match_dxdata():
    from modules.catalog.audit import audit_music_versions

    for label, version in [('スプラッシュ', 'Splash'), ('スプラッシュ PLUS', 'Splash PLUS')]:
        groups = [{'version': label, 'charts': [{'title': 'A', 'type': 'dx', 'difficulty': 'master'}]}]
        data = {
            'songs': [{'title': 'A', 'type': 'dx', 'version': version, 'sheets': [{'difficulty': 'master'}]}]
        }
        assert not audit_music_versions(groups, data)


@pytest.mark.parametrize('kind', ['std', 'dx'])
def test_unique_link_master_is_ignored_for_version_checks(kind):
    from modules.catalog.audit import audit_music_versions

    groups = [
        {
            'version': 'maimai',
            'charts': [{'title': 'Link', 'type': kind, 'difficulty': 'master', 'level': '13'}],
        }
    ]
    data = {
        'songs': [{'title': 'Link', 'type': kind, 'version': 'wrong', 'sheets': [{'difficulty': 'master'}]}]
    }
    assert audit_music_versions(groups, data) == []


def test_bulk_versions_validates_all_before_writing(audit_files):
    manager, path = audit_files
    report = manager._load_audit_report()
    report['regions']['intl']['issues'] = [
        {
            'kind': 'version_mismatch',
            'official_version': 'GreeN',
            'chart': {'song_id': song_id, 'difficulty': 'master'},
        }
        for song_id in ('A', 'missing')
    ]
    report["status"] = "running"
    with pytest.raises(ValueError, match='ambiguous'):
        manager._approve_versions(report, "intl")
    assert not (path / 'intl_override.csv').exists()


@pytest.mark.parametrize("region", ["jp", "intl"])
def test_checked_versions_only(audit_files, region):
    manager, path = audit_files
    saved = manager._load_audit_report()
    with pytest.raises(ValueError, match="not running"):
        manager._approve_versions(saved, region)
    assert not (path / f"{region}_override.csv").exists()
    saved["status"] = "running"
    with manager._audit_lock():
        manager._approve_versions(saved, region)
    assert saved["regions"][region]["summary"]["version_mismatches"] == 0
    assert (path / f"{region}_override.csv").read_text().splitlines() == [
        "A,dx,version,GreeN",
        "B,dx,version,GreeN",
    ]
    other = "intl" if region == "jp" else "jp"
    assert not (path / f"{other}_override.csv").exists()
    assert manager._approved_versions(region) == [
        ["A", "dx", "version", "GreeN"],
        ["B", "dx", "version", "GreeN"],
    ]


def test_rejects_previous_partial_and_stale_checks(audit_files):
    manager, path = audit_files
    report = manager._load_audit_report()
    report["status"] = "running"
    report["analysis_version"] -= 1
    with pytest.raises(ValueError):
        manager._approve_versions(report, "jp")
    report["analysis_version"] += 1
    (path / "dxdata.json").write_text("{}")
    with pytest.raises(ValueError):
        manager._approve_versions(report, "jp")


def test_all_master_levels_are_checked(audit_files):
    manager, _ = audit_files
    selector = '<select name="version"><option value="0" selected>maimai</option></select>'
    charts = maimai.parse_music_version_records(etree.HTML(selector + block("A", level="9")), "0")
    result = manager._recheck_versions("jp", [dict(version="maimai", charts=charts)])
    assert result["issues"][0]["kind"] == "version_mismatch"
    assert "get_music_level_lists" not in vars(maimai)


def test_noteshub_constants_and_region_versions(audit_files, monkeypatch):
    import json

    from modules.catalog import noteshub

    manager, path = audit_files
    monkeypatch.setenv("JIETNG_NOTESHUB_DATA", str(path))
    (path / "jp_override.csv").write_text("A,dx,sheets,0,internalLevelValue,12.0\nA,dx,version,GreeN\n")
    (path / "index.json").write_text(
        json.dumps(
            dict(
                songs=[
                    dict(
                        id="000001",
                        type="dx",
                        title="A",
                        artist="art",
                        version="unverified",
                        levels=[dict(level="13+", difficulty="MASTER", chartType="DX", constant=13.9)],
                    )
                ]
            )
        )
    )
    (path / "intl-overrides.json").write_text(
        json.dumps(dict(overrides=[dict(songId="000001", difficulty="MASTER", constant=13.7)]))
    )
    for region, expected in [("jp", 13.9), ("intl", 13.7)]:
        rows = manager.config.read_dxdata(region)[0]
        assert rows[0]["sheets"][0]["internalLevelValue"] == expected
        assert [s["id"] for s in rows] == ["000001"]
        assert rows.historical[1]["sheets"][0]["internalLevelValue"] == 13.1
    assert noteshub.browse("jp", sid="nh-000001")[1][0]["version"] == "GreeN"
    assert (
        manager.config.read_dxdata("jp", include_generated=False, include_manual=False)[0][0]["sheets"][0][
            "internalLevelValue"
        ]
        == 13.5
    )


def test_download_preserves_existing_song_versions(audit_files, monkeypatch):
    import json

    from modules import dxdata_manager as manager

    _, path = audit_files
    target = path / "dxdata.json"
    source = json.loads(target.read_text())
    source["songs"][0]["version"] = "Splash"
    target.write_text(json.dumps(source))
    source["songs"][0]["version"] = "unverified"
    monkeypatch.setattr(manager, "load_dxdata", lambda url: source)
    monkeypatch.setattr(manager, "load_dxdata_version_history", lambda: None)
    monkeypatch.setattr(manager, "save_dxdata_version_history", lambda stats: None)
    assert manager.update_dxdata_with_comparison(["source"], str(target))["success"]
    assert json.loads(target.read_text())["songs"][0]["version"] == "Splash"


def test_noteshub_version_labels_and_conflicts():
    from modules.catalog.audit import _canonical_music_version, _version_index

    for label, expected in [
        ("maimaDXPLUS", "maimaiでらっくす PLUS"),
        ("maimai PLUS", "maimai PLUS"),
        ("maimai でらっくす PRiSMPLUS", "PRiSM PLUS"),
        ("DELUXE Splash", "Splash"),
        ("ORANGEPLUS", "ORANGE PLUS"),
    ]:
        assert _canonical_music_version(label) == expected
    options = etree.HTML(
        '<select name="version"><option value="99">全て</option><option value="98">All versions</option><option value="0">maimai</option></select>'
    )
    assert maimai.parse_music_version_options(options) == {"0": "maimai"}
    chart = dict(title="A", type="dx", difficulty="master")
    with pytest.raises(ValueError, match="Conflicting"):
        _version_index([dict(version=label, charts=[chart]) for label in ("maimai", "PRiSM")])
    data = {'songs': [dict(title="A", type="dx", sheets=[dict(difficulty="master", regions={"jp": False})])]}
    from modules.catalog.audit import audit_music_versions

    assert audit_music_versions([dict(version="CiRCLE", charts=[chart])], data) == []


def test_check_from_local_and_cached_data(audit_files, monkeypatch):
    import json
    from datetime import datetime, timedelta, timezone

    manager, path = audit_files
    monkeypatch.setenv("JIETNG_NOTESHUB_DATA", str(path))
    (path / "index.json").write_text(
        json.dumps(
            dict(
                songs=[
                    dict(
                        id="000123",
                        title="A",
                        version="maimaDXPLUS",
                        levels=[dict(chartType="DX", difficulty="MASTER")],
                    )
                ]
            )
        )
    )
    login = AsyncMock(return_value={"session": "private"})
    monkeypatch.setattr(manager, "login_to_maimai", login)
    groups = manager._load_audit_report()["regions"]["intl"]["version_lists"]
    monkeypatch.setattr(manager, "get_music_version_lists", AsyncMock(return_value=groups))
    report = manager._load_audit_report()
    report.update(status="running", fingerprint=manager._audit_fingerprint(), corrections={"jp": [], "intl": []})
    manager._check_region(report, "jp")
    assert report["regions"]["jp"]["issues"][0]["official_version"] == "maimaiでらっくす PLUS"
    assert not (path / "jp_override.csv").exists()
    login.assert_not_called()
    manager._check_region(report, "intl", "test", "test")
    manager._check_region(report, "intl")
    login.assert_awaited_once_with("test", "test", ver="intl")
    assert manager._cached_intl(report)
    for hours in (1, -49):
        at = (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat()
        report["intl_cache"]["at"] = at
        report["regions"]["intl"]["fetched_at"] = at
        with pytest.raises(ValueError, match="unavailable"):
            manager._check_region(report, "intl")
        with pytest.raises(ValueError, match="过期"):
            manager._approve_versions(report, "intl")


def song():
    return {
        'id': 'a',
        'title': 'Song',
        'type': 'std',
        'sheets': [
            {
                'difficulty': 'master',
                'internalLevelValue': 12.0,
                'noteCounts': {'tap': 1, 'hold': 0, 'slide': 0, 'touch': None, 'break': 0, 'total': 1},
            }
        ],
    }


def test_auto_override_cache_invalidation_and_manual_priority(audit_files):
    import json

    m, path = audit_files
    (path / "dxdata.json").write_text(json.dumps({"songs":[song()], "versions":[]}))
    m.config._dxdata_cache.clear()
    assert m.config.read_dxdata()[0][0]['sheets'][0]['noteCounts']['tap'] == 1
    (path / 'auto_override.csv').write_text('Song,std,sheets,0,noteCounts,tap,22\n')
    assert m.config.read_dxdata()[0][0]['sheets'][0]['noteCounts']['tap'] == 22
    (path / 'override.csv').write_text('Song,std,sheets,0,noteCounts,tap,33\n')
    assert m.config.read_dxdata()[0][0]['sheets'][0]['noteCounts']['tap'] == 33
    assert m.config.read_dxdata(include_manual=False)[0][0]['sheets'][0]['noteCounts']['tap'] == 22


def test_background_check_uses_private_credentials_and_preserves_unverified_region(audit_files,monkeypatch):
    import json

    from modules import dxdata_manager

    checks, root = audit_files
    group = checks._load_audit_report()["regions"]["jp"]["version_lists"]
    secret = root / "credentials.json"
    secret.write_text(json.dumps({"id":"private-account","password":"private-secret"}))
    monkeypatch.setenv("JIETNG_CATALOG_CREDENTIALS", str(secret))
    monkeypatch.delenv("JIETNG_CATALOG_QUEUE", raising=False)
    monkeypatch.setattr(checks.threading.Thread, "start", lambda self:self.run())
    monkeypatch.setattr(dxdata_manager,"update_dxdata_with_comparison",lambda *_:{"success":True})
    monkeypatch.setattr(checks.noteshub,"jp_version_lists",lambda:group)
    login=AsyncMock(return_value={"key":"private-cookie"})
    monkeypatch.setattr(checks,"login_to_maimai",login)
    monkeypatch.setattr(checks,"get_music_version_lists",AsyncMock(return_value=group))
    with checks._audit_lock(), pytest.raises(ValueError):
        checks.start_catalog_update([],checks.config.DXDATA_FILE)
    checks.start_catalog_update([],checks.config.DXDATA_FILE)
    login.assert_awaited_once_with("private-account","private-secret",ver="intl")
    assert checks.catalog_status()["status"]=="complete"
    for region in ("jp","intl"):
        assert len(checks._approved_versions(region)) == 2
    previous = (root/"intl_override.csv").read_bytes()
    login.return_value=None
    checks.start_catalog_update([],checks.config.DXDATA_FILE)
    assert checks.catalog_status()["status"]=="partial"
    assert previous==(root/"intl_override.csv").read_bytes()
    assert "private-" not in (root/"audit.json").read_text()
    assert "notes" not in checks._load_audit_report()
