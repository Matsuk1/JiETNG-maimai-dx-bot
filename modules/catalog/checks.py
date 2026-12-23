"""Run, persist and apply music level, version and note-count checks."""

import asyncio
import copy
import csv
import fcntl
import hashlib
import json
import logging
import math
import os
import secrets
import tempfile
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from modules import config_loader as config
from modules.catalog.audit import audit_music_levels, audit_music_versions
from modules.maimai.catalog import get_music_level_lists, get_music_version_lists
from modules.maimai_manager import login_to_maimai
from modules.simai_audit import FIELDS, audit_note_counts, source_signature

logger = logging.getLogger(__name__)

_AUDIT_REPORT_PATH = Path('data/dxdata/music_level_audit.json')
_AUDIT_LOCK_PATH = Path('data/dxdata/music_level_audit.lock')
_AUDIT_ANALYSIS_VERSION = 6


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
    digest.update(b'constant-order-and-version-v4-level12')
    for path in (config.DXDATA_FILE, config.JP_OVERRIDE_FILE, config.INTL_OVERRIDE_FILE):
        digest.update(str(path).encode())
        digest.update(Path(path).read_bytes() if Path(path).exists() else b'<missing>')
    return digest.hexdigest()


def _note_fingerprint():
    digest = hashlib.sha256(b'simai-note-counts-v6-ignore-utage')
    digest.update(json.dumps(source_signature()).encode())
    digest.update(Path(config.DXDATA_FILE).read_bytes())
    auto_path = Path(config.AUTO_OVERRIDE_FILE)
    digest.update(auto_path.read_bytes() if auto_path.exists() else b'<missing>')
    return digest.hexdigest()


def _persist_audit(report):
    _audit_atomic_write(_AUDIT_REPORT_PATH, lambda stream: json.dump(report, stream, ensure_ascii=False))


def _load_audit_report():
    if not _AUDIT_REPORT_PATH.exists():
        return {'status': 'idle', 'regions': {}}
    return json.loads(_AUDIT_REPORT_PATH.read_text(encoding='utf-8'))


def get_music_level_report():
    report = _load_audit_report()
    if report.get('status') == 'running':
        try:
            with _audit_lock():
                # A live job holds this lock; a free lock means its worker exited.
                report = _load_audit_report()
                if report.get('status') == 'running':
                    for result in report.get('regions', {}).values():
                        if result.get('status') in ('pending', 'running'):
                            result.update(status='failed', error='Check interrupted; please run it again')
                    report['status'] = 'complete'
                    if report.get('notes', {}).get('status') == 'running':
                        report['notes'] = {'status': 'failed', 'message': '检查被中断，请重新运行'}
                    _persist_audit(report)
        except ValueError:
            pass
    if report.get('status') == 'complete' and report.get('analysis_version') != _AUDIT_ANALYSIS_VERSION:
        try:
            with _audit_lock():
                report = _load_audit_report()
                if (
                    report.get('status') == 'complete'
                    and report.get('analysis_version') != _AUDIT_ANALYSIS_VERSION
                ):
                    for region, old in list(report.get('regions', {}).items()):
                        if old.get('status') == 'complete' and 'levels' in old:
                            updated = _recheck_music_levels(
                                region,
                                old['levels'],
                                report.get('corrections', {}).get(region, []),
                                old.get('version_lists', []),
                            )
                            updated.update(status='complete', fetched_at=old.get('fetched_at'))
                            report['regions'][region] = updated
                    report.update(
                        analysis_version=_AUDIT_ANALYSIS_VERSION,
                        revision=secrets.token_urlsafe(18),
                        fingerprint=_audit_fingerprint(),
                        checked_at=_audit_now(),
                    )
                    _persist_audit(report)
        except ValueError:
            pass
    report['stale'] = bool(report.get('fingerprint') and report['fingerprint'] != _audit_fingerprint())
    notes = report.get('notes', {})
    notes['stale'] = bool(notes.get('fingerprint') and notes['fingerprint'] != _note_fingerprint())
    for result in report.get('regions', {}).values():
        result.pop('levels', None)
        result.pop('version_lists', None)
    return report


def _recheck_music_levels(region, levels, corrections=(), version_lists=None):
    # Each run reviews the baseline anew, not corrections left by an older run.
    songs, versions = config.read_dxdata(region, include_generated=False, include_manual=False)
    if corrections:
        songs = copy.deepcopy(songs)
        config.apply_override_rows(songs, corrections)
    result = audit_music_levels(levels, {'songs': songs, 'versions': versions}, region=region)
    result['version_lists'] = version_lists or []
    version_issues = audit_music_versions(result['version_lists'], {'songs': songs})
    result['issues'].extend(version_issues)
    result['summary']['version_mismatches'] = len(version_issues)
    result['summary']['issues'] = len(result['issues'])
    return result


def _check_notes():
    songs, _ = config.read_dxdata('jp', include_generated=False, include_manual=False)
    songs = copy.deepcopy(songs)
    config.apply_override(songs, config.AUTO_OVERRIDE_FILE)
    result = audit_note_counts(songs)
    result['checked_at'] = _audit_now()
    return result


def _check_and_persist_notes(report):
    report['notes'] = {'status': 'running'}
    _persist_audit(report)
    try:
        fingerprint = _note_fingerprint()
        report['notes'] = _check_notes()
        report['notes']['fingerprint'] = fingerprint
    except Exception:
        logger.exception('Simai note audit failed')
        report['notes'] = {'status': 'failed', 'message': '音符检查失败，请查看服务器日志'}
    _persist_audit(report)


def start_note_count_check():
    """Run the local check through the same report/lock without SEGA credentials."""
    guard = _audit_lock()
    guard.__enter__()
    try:
        report = _load_audit_report()
        report.update(status='running', revision=secrets.token_urlsafe(18), notes={'status': 'running'})
        # Do not mark old regional evidence fresh when only notes are rechecked.
        _persist_audit(report)
        thread = threading.Thread(target=_run_note_check, args=(report, guard), daemon=True)
        thread.start()
    except BaseException:
        guard.__exit__(None, None, None)
        raise
    return report['revision']


def _run_note_check(report, guard):
    try:
        _check_and_persist_notes(report)
        report['status'] = 'complete'
        _persist_audit(report)
    finally:
        guard.__exit__(None, None, None)


def start_music_level_check(sega_id, password, aime=0):
    if not isinstance(sega_id, str) or not sega_id.strip() or not isinstance(password, str) or not password:
        raise ValueError('Enter SEGA ID and password to check both versions')
    if isinstance(aime, bool) or not isinstance(aime, int) or not 0 <= aime <= 2:
        raise ValueError('Aime index must be 0, 1 or 2')
    # Acquire before dispatch so separate server workers cannot start duplicate jobs.
    guard = _audit_lock()
    guard.__enter__()
    try:
        report = {
            'id': secrets.token_urlsafe(18),
            'revision': secrets.token_urlsafe(18),
            'analysis_version': _AUDIT_ANALYSIS_VERSION,
            'status': 'running',
            'started_at': _audit_now(),
            'fingerprint': _audit_fingerprint(),
            'regions': {r: {'status': 'pending'} for r in ('jp', 'intl')},
            'corrections': {'jp': [], 'intl': []},
        }
        _persist_audit(report)
        thread = threading.Thread(
            target=_run_check, args=(report, sega_id.strip(), password, aime, guard), daemon=True
        )
        thread.start()
    except BaseException:
        guard.__exit__(None, None, None)
        raise
    return report['id']


def _run_check(report, sega_id, password, aime, guard):
    async def run():
        for region in ('jp', 'intl'):
            report['regions'][region] = {'status': 'running'}
            _persist_audit(report)
            try:
                cookies = await asyncio.wait_for(
                    login_to_maimai(sega_id, password, ver=region, aime=aime), 90
                )
                if cookies == 'RATE_LIMITED':
                    report['regions'][region] = {
                        'status': 'failed',
                        'error': 'The JP login rate limit was reached. Please try again later.',
                    }
                    _persist_audit(report)
                    continue
                if cookies == 'MAINTENANCE':
                    raise RuntimeError('Official site is under maintenance')
                if not cookies:
                    raise RuntimeError('Login failed')
                levels = await get_music_level_lists(cookies, ver=region)
                version_lists = await get_music_version_lists(cookies, ver=region)
                result = _recheck_music_levels(region, levels, version_lists=version_lists)
                result.update(status='complete', fetched_at=_audit_now())
                report['regions'][region] = result
            except Exception as exc:
                # No credential, cookie or raw network exception in persisted errors.
                message = str(exc) if isinstance(exc, (RuntimeError, ValueError)) else type(exc).__name__
                report['regions'][region] = {'status': 'failed', 'error': message}
            _persist_audit(report)

    try:
        _check_and_persist_notes(report)
        asyncio.run(run())
        report['status'] = 'complete'
        report['finished_at'] = _audit_now()
        _persist_audit(report)
    finally:
        guard.__exit__(None, None, None)


def save_music_level_correction(revision, region, issue_index, song_id, difficulty, field, value):
    if region not in ('jp', 'intl') or field not in ('internalLevelValue', 'version'):
        raise ValueError('Invalid region or field')
    if isinstance(issue_index, bool) or not isinstance(issue_index, int) or issue_index < 0:
        raise ValueError('Invalid issue index')
    with _audit_lock():
        report = _load_audit_report()
        if report.get('status') != 'complete' or report.get('revision') != revision:
            raise ValueError('Report changed; refresh before saving')
        if report.get('fingerprint') != _audit_fingerprint():
            raise ValueError('DXData or overrides changed; run the check again')
        result = report['regions'].get(region, {})
        if result.get('status') != 'complete' or issue_index >= len(result['issues']):
            raise ValueError('Issue no longer available')
        issue = result['issues'][issue_index]
        if field != ('version' if issue['kind'] == 'version_mismatch' else 'internalLevelValue'):
            raise ValueError('Field does not match this issue')
        allowed = [issue.get(key, {}) for key in ('chart', 'before', 'after')]
        if not song_id or not any(
            row.get('song_id') == song_id and row.get('difficulty') == difficulty for row in allowed
        ):
            raise ValueError('Select an unambiguous chart from this issue')
        songs, _ = config.read_dxdata(region, include_generated=False, include_manual=False)
        song, sheet_index = _resolve_audit_chart(songs, song_id, difficulty)
        if field == 'internalLevelValue':
            if isinstance(value, bool):
                raise ValueError('Invalid constant')
            try:
                value = float(value)
            except (ValueError, TypeError):
                raise ValueError('Enter a numeric constant') from None
            if (
                not math.isfinite(value)
                or not 1 <= value <= 15.9
                or abs(value * 10 - round(value * 10)) > 1e-8
            ):
                raise ValueError('Constant must have at most one decimal place, between 1 and 15.9')
            value = str(round(value, 1))
        else:
            value = str(value)
            if value != issue.get('official_version'):
                raise ValueError('Choose the official version from this issue')
        # Rewrite only this run's selected set. Never import or append old CSV rows.
        selected = report.setdefault('corrections', {'jp': [], 'intl': []})
        rows = selected.get(region, [])
        key = (
            [song['title'], song['type'], 'version']
            if field == 'version'
            else [song['title'], song['type'], 'sheets', str(sheet_index), field]
        )
        rows = [row for row in rows if row[:-1] != key]
        rows.append(key + [value])
        _save_audit_selection(report, region, rows)
    return get_music_level_report()


def _save_audit_selection(report, region, rows):
    path = Path(config.INTL_OVERRIDE_FILE if region == 'intl' else config.JP_OVERRIDE_FILE)
    selected = report.setdefault('corrections', {'jp': [], 'intl': []})
    rows.sort(key=lambda row: row[:-1])
    _audit_atomic_write(path, lambda stream: csv.writer(stream).writerows(rows))
    selected[region] = rows
    with config._dxdata_cache_lock:
        config._dxdata_cache.clear()
    # Re-evaluate raw dxdata with only this run's selected corrections.
    for name, old in list(report['regions'].items()):
        if old.get('status') == 'complete':
            updated = _recheck_music_levels(
                name, old['levels'], selected.get(name, []), old.get('version_lists', [])
            )
            updated.update(status='complete', fetched_at=old.get('fetched_at'))
            report['regions'][name] = updated
    report.update(
        analysis_version=_AUDIT_ANALYSIS_VERSION,
        revision=secrets.token_urlsafe(18),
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


def save_music_version_corrections(revision, region):
    """Approve all version mismatches for one region in a single CSV rewrite."""
    if region not in ('jp', 'intl'):
        raise ValueError('Invalid region')
    with _audit_lock():
        report = _load_audit_report()
        if report.get('status') != 'complete' or report.get('revision') != revision:
            raise ValueError('Report changed; refresh before saving')
        if report.get('fingerprint') != _audit_fingerprint():
            raise ValueError('DXData or overrides changed; run the check again')
        result = report.get('regions', {}).get(region, {})
        if result.get('status') != 'complete':
            raise ValueError('Region check is not complete')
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
            row
            for row in report.get('corrections', {}).get(region, [])
            if tuple(row[:-1]) not in replacements
        ]
        rows.extend(list(key) + [value] for key, value in replacements.items())
        _save_audit_selection(report, region, rows)
    return get_music_level_report()


def save_note_count_correction(revision, issue_index, song_id, difficulty):
    """Save only the selected chart's server-computed differences, preserving other rows."""
    if isinstance(issue_index, bool) or not isinstance(issue_index, int) or issue_index < 0:
        raise ValueError('Invalid issue index')
    with _audit_lock():
        report = _load_audit_report()
        notes = report.get('notes', {})
        if report.get('status') != 'complete' or report.get('revision') != revision:
            raise ValueError('Report changed; refresh before saving')
        if notes.get('status') != 'complete' or notes.get('fingerprint') != _note_fingerprint():
            raise ValueError('DXData, overrides or charts changed; run the note check again')
        if issue_index >= len(notes.get('issues', [])):
            raise ValueError('Issue no longer available')
        issue = notes['issues'][issue_index]
        chart = issue.get('chart', {})
        if (
            issue.get('kind') != 'note_mismatch'
            or not song_id
            or chart.get('song_id') != song_id
            or chart.get('difficulty') != difficulty
        ):
            raise ValueError('Select an unambiguous note-count mismatch')
        songs, _ = config.read_dxdata('jp', include_generated=False, include_manual=False)
        song, sheet_index = _resolve_audit_chart(songs, song_id, difficulty)
        replacements = {}
        for field, values in issue['differences'].items():
            value = values.get('simai')
            if field not in FIELDS or type(value) is not int or value < 0:
                raise ValueError('Invalid note count in report; run the check again')
            key = (song['title'], song['type'], 'sheets', str(sheet_index), 'noteCounts', field)
            replacements[key] = str(value)
        path = Path(config.AUTO_OVERRIDE_FILE)
        rows = []
        if path.exists():
            with path.open(encoding='utf-8', newline='') as stream:
                rows = list(csv.reader(stream))
        rows = [row for row in rows if tuple(row[:-1]) not in replacements]
        rows.extend(list(key) + [value] for key, value in replacements.items())
        _audit_atomic_write(path, lambda stream: csv.writer(stream).writerows(rows))
        with config._dxdata_cache_lock:
            config._dxdata_cache.clear()

        # The validated report already contains the accepted counts. Saving must not
        # parse the library again; only remove this selection from the current report.
        notes['issues'].pop(issue_index)
        notes['summary']['mismatches'] -= 1
        notes['summary']['equal'] += 1
        notes['saved_at'] = _audit_now()
        notes['fingerprint'] = _note_fingerprint()
        report['revision'] = secrets.token_urlsafe(18)
        _persist_audit(report)
    return get_music_level_report()
