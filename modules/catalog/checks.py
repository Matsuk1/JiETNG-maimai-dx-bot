"""Refresh the catalog and verify regional release dates in a single background job."""

import asyncio
import copy
import csv
import fcntl
import hashlib
import json
import logging
import os
import secrets
import tempfile
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from modules import config_loader as config
from modules.catalog import noteshub
from modules.catalog.audit import _version_index, audit_music_versions
from modules.maimai.catalog import get_music_version_lists
from modules.maimai_manager import login_to_maimai

logger = logging.getLogger(__name__)

_AUDIT_REPORT_PATH = Path('data/dxdata/music_level_audit.json')
_AUDIT_LOCK_PATH = Path('data/dxdata/music_level_audit.lock')
_AUDIT_ANALYSIS_VERSION = 8


def _audit_now():
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def _audit_lock():
    _AUDIT_LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    with _AUDIT_LOCK_PATH.open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('A check or save is already running') from None
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def _audit_atomic_write(path, write):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix='.' + path.name)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='') as stream:
            write(stream)
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def _audit_fingerprint():
    digest = hashlib.sha256()
    digest.update(b'noteshub-jp-intl-v2')
    source = noteshub.constant_source()
    if source and source[1][0]:
        digest.update((source[0] / 'index.json').read_bytes())
    for path in (config.DXDATA_FILE, config.JP_OVERRIDE_FILE, config.INTL_OVERRIDE_FILE):
        digest.update(str(path).encode())
        digest.update(Path(path).read_bytes() if Path(path).exists() else b'<missing>')
    return digest.hexdigest()


def _persist_audit(report):
    _audit_atomic_write(_AUDIT_REPORT_PATH, lambda stream: json.dump(report, stream, ensure_ascii=False))


def _load_audit_report():
    if not _AUDIT_REPORT_PATH.exists():
        return {'status': 'idle', 'regions': {}}
    report = json.loads(_AUDIT_REPORT_PATH.read_text(encoding='utf-8'))
    report.pop('notes', None)
    return report


def _recheck_versions(region, version_lists, corrections=()):
    songs, _ = config.read_dxdata(region, include_generated=False, include_manual=False)
    if corrections:
        songs = copy.deepcopy(songs)
        config.apply_override_rows(songs, corrections)
    issues = audit_music_versions(version_lists, {"songs": songs})
    return dict(
        version_lists=version_lists,
        issues=issues,
        summary=dict(
            charts=sum(len(group["charts"]) for group in version_lists),
            version_mismatches=len(issues),
            issues=len(issues),
        ),
    )


def _approved_versions(region):
    path = Path(config.INTL_OVERRIDE_FILE if region == 'intl' else config.JP_OVERRIDE_FILE)
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as stream:
        return [row for row in csv.reader(stream) if len(row) == 4 and row[2] == "version"]


def _fresh(timestamp):
    try:
        age = datetime.now(timezone.utc) - datetime.fromisoformat(timestamp)
        return 0 <= age.total_seconds() < 48 * 3600
    except (TypeError, ValueError, OverflowError):
        return False


def _cached_intl(report):
    cache = report.get("intl_cache")
    if not isinstance(cache, dict) or not _fresh(cache.get("at")):
        return None
    try:
        _version_index(cache.get("groups"))
    except ValueError:
        return None
    return cache


async def _fetch_intl(sega_id, password):
    cookies = await asyncio.wait_for(login_to_maimai(sega_id.strip(), password, ver="intl"), 90)
    if not isinstance(cookies, dict) or not cookies:
        raise ValueError("Login failed")
    return await get_music_version_lists(cookies, ver="intl")


def _check_evidence(result, region):
    if region == "intl" and not _fresh(result.get("fetched_at")):
        raise ValueError("国际服版本数据已过期，请重新检查")


def _save_audit_selection(report, region, rows):
    path = Path(config.INTL_OVERRIDE_FILE if region == 'intl' else config.JP_OVERRIDE_FILE)
    selected = report.setdefault('corrections', {'jp': [], 'intl': []})
    rows = [r for r in rows if len(r) == 4 and r[2] == 'version']
    rows.sort(key=lambda row: row[:-1])
    _audit_atomic_write(path, lambda stream: csv.writer(stream).writerows(rows))
    selected[region] = rows
    with config._dxdata_cache_lock:
        config._dxdata_cache.clear()
    # Re-evaluate raw dxdata with only this run's selected corrections.
    for name, old in list(report['regions'].items()):
        if old.get('status') == 'complete':
            updated = _recheck_versions(name, old['version_lists'], selected.get(name, []))
            updated.update(status="complete", fetched_at=old.get("fetched_at"), applied=old.get("applied", 0))
            report['regions'][name] = updated
    report.update(
        analysis_version=_AUDIT_ANALYSIS_VERSION,
        fingerprint=_audit_fingerprint(),
        checked_at=_audit_now(),
    )
    _persist_audit(report)


def _resolve_audit_chart(songs, song_id, difficulty):
    candidates = [song for song in songs if song.get('id') == song_id]
    if not song_id or len(candidates) != 1:
        raise ValueError('Chart is ambiguous')
    song = candidates[0]
    if sum(item['title'] == song['title'] and item['type'] == song['type'] for item in songs) != 1:
        raise ValueError('Override format cannot distinguish these same-name songs')
    indices = [i for i, sheet in enumerate(song['sheets']) if sheet['difficulty'] == difficulty]
    if len(indices) != 1:
        raise ValueError('Chart difficulty is ambiguous')
    return song, indices[0]


def _approve_versions(report, region):
    """Apply verified version differences only while the catalog job owns the lock."""
    if report.get("status") != "running":
        raise ValueError("Catalog job is not running")
    if (
        report.get('analysis_version') != _AUDIT_ANALYSIS_VERSION
        or report.get('fingerprint') != _audit_fingerprint()
    ):
        raise ValueError('DXData or overrides changed; run the check again')
    result = report.get('regions', {}).get(region, {})
    if result.get('status') != 'complete':
        raise ValueError('Region check is not complete')
    _check_evidence(result, region)
    issues = [issue for issue in result['issues'] if issue['kind'] == 'version_mismatch']
    if not issues:
        raise ValueError('No version corrections available')
    songs, _ = config.read_dxdata(region, include_generated=False, include_manual=False)
    replacements = {}
    for issue in issues:
        chart = issue['chart']
        song, _ = _resolve_audit_chart(songs, chart.get('song_id'), chart.get('difficulty'))
        value = issue.get('official_version')
        if not isinstance(value, str) or not value:
            raise ValueError('Official version is missing')
        key = (song['title'], song['type'], 'version')
        if key in replacements and replacements[key] != value:
            raise ValueError('Conflicting official versions')
        replacements[key] = value
    rows = [
        row for row in report.get('corrections', {}).get(region, []) if tuple(row[:-1]) not in replacements
    ]
    rows.extend(list(key) + [value] for key, value in replacements.items())
    _save_audit_selection(report, region, rows)


def _check_region(report, region, sega_id=None, password=None):
    if region == "jp":
        groups = noteshub.jp_version_lists()
        fetched_at = _audit_now()
    elif password:
        groups = asyncio.run(_fetch_intl(sega_id, password))
        fetched_at = _audit_now()
    else:
        cached = _cached_intl(report)
        if not cached:
            raise ValueError("International catalog unavailable")
        groups, fetched_at = cached["groups"], cached["at"]
    result = _recheck_versions(region, groups, report["corrections"][region])
    result.update(status="complete", fetched_at=fetched_at)
    if region == "intl":
        report["intl_cache"] = {"groups": groups, "at": fetched_at}
    report["regions"][region] = result


def _sync_source():
    """Request a pull by the existing sandboxed host service. Offline installs use the mounted snapshot."""
    queue = os.environ.get("JIETNG_CATALOG_QUEUE")
    if not queue:
        return
    root = Path(queue)
    request = root / "request"
    token = secrets.token_hex(16)
    _audit_atomic_write(request, lambda file: file.write(token))
    for _ in range(1250):
        for name in ("synced", "failed"):
            path = root / name
            if path.exists() and path.read_text() == token:
                if name == "failed":
                    raise ValueError("NotesHub sync failed")
                return
        time.sleep(1)
    raise TimeoutError("NotesHub sync timed out")


def _credentials():
    path = Path(os.getenv("JIETNG_CATALOG_CREDENTIALS", "/run/secrets/catalog.json"))
    if not path.is_file():
        return None, None
    data = json.loads(path.read_text())
    if not data.get("id") or not data.get("password"):
        raise ValueError("Missing catalog credentials")
    return data["id"], data["password"]


def catalog_status():
    report = _load_audit_report()
    if report.get("status") == "running":
        try:
            with _audit_lock():
                report = _load_audit_report()
                if report.get("status") == "running":
                    report.update(status="failed", message="更新中断，请重新更新曲库")
                    _persist_audit(report)
        except ValueError:
            pass  # A live worker owns the lock.
    return {key: report[key] for key in ("status", "message", "finished_at") if key in report}


def start_catalog_update(urls, save_to, *, release_only=False):
    guard = _audit_lock()
    guard.__enter__()
    try:
        previous = _load_audit_report()
        if release_only and previous.get("release") == _release():
            guard.__exit__(None, None, None)
            return
        report = dict(
            status="running",
            message="正在同步 NotesHub 曲库",
            release=previous.get("release"),
            regions={},
            started_at=_audit_now(),
            analysis_version=_AUDIT_ANALYSIS_VERSION,
        )
        if cache := _cached_intl(previous):
            report["intl_cache"] = cache
        _persist_audit(report)
        threading.Thread(
            target=_refresh,
            args=(report, guard, urls, save_to, release_only),
            name="CatalogUpdate",
            daemon=True,
        ).start()
    except BaseException:
        guard.__exit__(None, None, None)
        raise


def _refresh(report, guard, urls, save_to, release_only):
    from modules.dxdata_manager import update_dxdata_with_comparison

    try:
        if not release_only:
            _sync_source()
        report["release"] = _release()
        report["message"] = "正在更新曲目和谱面"
        _persist_audit(report)
        diff = update_dxdata_with_comparison(urls, save_to)
        if not diff.get("success"):
            raise ValueError("Catalog unavailable")
        report.update(
            fingerprint=_audit_fingerprint(), corrections={r: _approved_versions(r) for r in ("jp", "intl")}
        )
        results = []
        for region, title in (("jp", "日服"), ("intl", "国际服")):
            report["message"] = f"正在核对{title}歌曲版本"
            _persist_audit(report)
            try:
                auth = _credentials() if region == "intl" else (None, None)
                _check_region(report, region, *auth)
                if report["fingerprint"] != _audit_fingerprint():
                    raise ValueError("Catalog changed")
                count = len(report["regions"][region]["issues"])
                if count:
                    _approve_versions(report, region)
                report["regions"][region]["applied"] = count
                results.append(f"{title}修正 {count} 首" if count else f"{title}已核对")
            except Exception as exc:
                logger.warning("Catalog verification failed for %s (%s)", region, type(exc).__name__)
                report["regions"][region] = {"status": "failed"}
                results.append(f"{title}核对失败，保留原版本")
        partial = any(r["status"] == "failed" for r in report["regions"].values())
        report.update(status="partial" if partial else "complete", message=" · ".join(results))
    except Exception as exc:
        logger.warning("Catalog update failed (%s)", type(exc).__name__)
        report.update(status="failed", message=report["message"].removeprefix("正在") + "失败，请稍后重试")
    finally:
        try:
            report.update(finished_at=_audit_now())
            _persist_audit(report)
        finally:
            guard.__exit__(None, None, None)


def _release():
    source = noteshub.constant_source()
    if source and (path := source[0] / "release.json").is_file():
        return json.loads(path.read_text()).get("sha256")


def check_new_release(urls, save_to):
    if not os.getenv("JIETNG_CATALOG_QUEUE"):
        return
    current = _release()
    previous = _load_audit_report()
    if current and previous.get("release") and previous["release"] != current and catalog_status()["status"] != "running":
        start_catalog_update(urls, save_to, release_only=True)
