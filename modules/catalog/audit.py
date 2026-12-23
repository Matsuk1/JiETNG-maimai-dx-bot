"""Compare chart constants and versions without writing catalog data."""

import math
from collections import Counter, defaultdict

from modules.maimai_utils import normalize


def _infer_ordered_constant(charts, target_position, level, order):
    """Conditional bounds: omit the target, then reject contradictory anchors."""
    base = int(level.rstrip('+')) * 10
    low = base + (6 if level.endswith('+') else 0)
    high = base + (9 if level.endswith('+') or base < 70 else 5)
    anchors = []
    for row in charts:
        if normalize(row['title']) == 'Link':
            continue
        value = row.get('internalLevelValue')
        if (
            row['position'] == target_position
            or isinstance(value, bool)
            or not isinstance(value, (int, float))
        ):
            continue
        if not math.isfinite(value) or abs(value * 10 - round(value * 10)) > 1e-8:
            continue
        ticks = round(value * 10)
        if low <= ticks <= high:
            anchors.append((row, ticks if order == 'ascending' else -ticks))
    # Reject every remaining anchor that participates in any inversion, not just
    # adjacent inversions. No inferred values are ever reused as anchors.
    excluded = set()
    maximum = -math.inf
    for row, value in anchors:
        if value < maximum:
            excluded.add(row['position'])
        maximum = max(maximum, value)
    minimum = math.inf
    for row, value in reversed(anchors):
        if value > minimum:
            excluded.add(row['position'])
        minimum = min(minimum, value)
    usable = [row for row, _ in anchors if row['position'] not in excluded]
    before = next((row for row in reversed(usable) if row['position'] < target_position), None)
    after = next((row for row in usable if row['position'] > target_position), None)
    for row, is_lower in ((before, order == 'ascending'), (after, order != 'ascending')):
        if row is not None:
            ticks = round(row['internalLevelValue'] * 10)
            if is_lower:
                low = max(low, ticks)
            else:
                high = min(high, ticks)

    def evidence(row):
        return (
            {key: row[key] for key in ('title', 'type', 'difficulty', 'position', 'internalLevelValue')}
            if row
            else None
        )

    return {
        'min': low / 10,
        'max': high / 10,
        'status': 'level_only' if before is None and after is None else ('exact' if low == high else 'range'),
        'before': evidence(before),
        'after': evidence(after),
        'excluded_anchors': len(excluded),
    }


def audit_music_levels(level_lists, dxdata, *, order='ascending', version=None, region='jp'):
    """Equal constants are allowed. Violations identify pairs, not which value is wrong.

    Accept both cached (song.type) and upstream (sheet.type) dxdata schemas.
    Pass version to select a multiverInternalLevelValue override explicitly.
    """
    if order not in ('ascending', 'descending'):
        raise ValueError('order must be ascending or descending')
    if region not in ('jp', 'intl'):
        raise ValueError('region must be jp or intl')
    index = defaultdict(list)
    for song in dxdata['songs']:
        for sheet in song.get('sheets', []):
            key = (normalize(song['title']), sheet.get('type', song.get('type')), sheet['difficulty'])
            index[key].append((song, sheet))

    results, issues = [], []
    matched = total = 0
    for group in level_lists:
        level = group['level']
        if int(level.rstrip('+')) < 12:
            continue
        previous = None
        charts = []
        group_issues = []
        identities = Counter((normalize(r['title']), r['type'], r['difficulty']) for r in group['charts'])
        for position, source in enumerate(group['charts'], 1):
            total += 1
            row = {**source, 'position': position}
            # A saved report may contain enrichment from a different dxdata.
            row.pop('internalLevelValue', None)
            row.pop('song_id', None)
            row.pop('inference', None)
            charts.append(row)
            if normalize(row['title']) == 'Link':
                continue
            key = (normalize(row['title']), row['type'], row['difficulty'])
            candidates = index.get(key, [])
            if len(candidates) != 1 or identities[key] > 1:
                continue
            song, sheet = candidates[0]
            matched += 1
            value = sheet.get('internalLevelValue')
            if version:
                value = sheet.get('multiverInternalLevelValue', {}).get(version, value)
            row.update(song_id=song.get('id'), internalLevelValue=value)
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or value <= 0
            ):
                continue
            if previous is not None:
                prev_value = previous['internalLevelValue']
                inverted = prev_value > value if order == 'ascending' else prev_value < value
                if inverted:
                    group_issues.append(
                        {
                            'kind': 'order_conflict',
                            'level': level,
                            'before': previous.copy(),
                            'after': row.copy(),
                        }
                    )
            # Keep the last known chart across unmatched/unknown entries.
            previous = row
        inferences = {}
        for issue in group_issues:
            for key in ('before', 'after'):
                row = issue[key]
                position = row['position']
                if position not in inferences:
                    inferences[position] = _infer_ordered_constant(charts, position, level, order)
                row['inference'] = inferences[position]
            issue['correction_candidates'] = [
                row
                for row in (issue['before'], issue['after'])
                if row['inference']['status'] in ('exact', 'range')
                and not row['inference']['min'] <= row['internalLevelValue'] <= row['inference']['max']
            ]
        issues.extend(group_issues)
        results.append({**group, 'charts': charts})
    return {
        'region': region,
        'order': order,
        'version': version,
        'summary': {
            'levels': len(results),
            'charts': total,
            'matched': matched,
            'issues': len(issues),
            'order_conflicts': sum(i['kind'] == 'order_conflict' for i in issues),
        },
        'levels': results,
        'issues': issues,
    }


def _canonical_music_version(label):
    label = normalize(label)
    return {
        'でらっくす': 'maimaiでらっくす',
        'でらっくす PLUS': 'maimaiでらっくす PLUS',
        'スプラッシュ': 'Splash',
        'スプラッシュ PLUS': 'Splash PLUS',
        'maimai DX': 'maimaiでらっくす',
        'maimai DX PLUS': 'maimaiでらっくす PLUS',
    }.get(label, label)


def audit_music_versions(version_lists, dxdata):
    index = defaultdict(list)
    for song in dxdata['songs']:
        for sheet in song.get('sheets', []):
            if sheet['difficulty'] == 'master':
                index[(normalize(song['title']), sheet.get('type', song.get('type')))].append((song, sheet))
    counts = Counter(
        (normalize(row['title']), row['type']) for group in version_lists for row in group['charts']
    )
    issues = []
    for group in version_lists:
        official = _canonical_music_version(group['version'])
        for source in group['charts']:
            if normalize(source['title']) == 'Link':
                continue
            if source.get('level') and int(source['level'].rstrip('+')) < 12:
                continue
            key = (normalize(source['title']), source['type'])
            candidates = index.get(key, [])
            # Includes the two distinct STD songs named Link; never guess their identities.
            if len(candidates) != 1 or counts[key] != 1:
                continue
            song, sheet = candidates[0]
            current = sheet.get('version', song.get('version', ''))
            if _canonical_music_version(current) != official:
                chart = {**source, 'song_id': song.get('id'), 'version': current}
                issues.append({'kind': 'version_mismatch', 'official_version': official, 'chart': chart})
    return issues
