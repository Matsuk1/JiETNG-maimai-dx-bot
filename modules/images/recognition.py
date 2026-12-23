"""Score recognition and crop preview images."""

import itertools
import os

from modules.config_loader import (
    ICON_COMBO_RCD_DIR,
    ICON_DX_STAR_DIR,
    ICON_SCORE_DIR,
    ICON_TYPE_DIR,
)
from modules.i18n import image_language, image_text
from modules.images.composition import compose_generated_images
from modules.images.records import cover_html, difficulty_color
from modules.images.skins import skinnable
from modules.record_manager import get_single_ra
from modules.score_rules import DIFFICULTY_LABELS, JUDGEMENT_ROWS
from modules.score_rules import combo_status as canonical_combo
from modules.score_rules import score_rank as canonical_rank


def _score_rank_name(achievement):
    rank = canonical_rank(achievement)
    return rank.replace("+", "plus") if rank else None


def _score_combo_name(achievement, judgement):
    status = canonical_combo(achievement, judgement)
    if status is None:
        return "dummy" if all(isinstance(judgement.get(row), dict) for row in JUDGEMENT_ROWS) else None
    return status.replace("+", "plus")


def _score_recognition_payload(result):
    """Normalize the internal OCR result used by LINE/FlexMsg rendering."""
    result = result or {}
    parsed = result.get("parsed") or {}
    validation = result.get("validation") or {}
    title = parsed.get("title")
    if title is None:
        title = validation.get("title")
    if validation.get("song_id") and title == "":
        title = '""'
    elif not title:
        title = "-"
    achievement = parsed.get("achievement")
    judgement = parsed.get("sub_judgement") or {}
    chart_metadata_confirmed = bool(
        validation.get(
            "chart_metadata_confirmed",
            not validation.get("inferred_note_count_rows"),
        )
    )
    difficulty = validation.get("difficulty") if chart_metadata_confirmed else None
    difficulty_label = DIFFICULTY_LABELS.get(
        str(difficulty or "").lower(), str(difficulty or "").upper() or "-"
    )
    chart_type = validation.get("type")
    return {
        "title": title,
        "difficulty": difficulty,
        "difficulty_label": difficulty_label,
        "type": chart_type,
        "cover_url": validation.get("cover_url"),
        "cover_name": validation.get("cover_name"),
        "internal_level": (validation.get("internal_level") if chart_metadata_confirmed else None),
        "level": validation.get("level") if chart_metadata_confirmed else None,
        "chart_metadata_confirmed": chart_metadata_confirmed,
        "achievement": achievement,
        "judgement": judgement,
        "rank_icon": _score_rank_name(achievement),
        "combo_icon": _score_combo_name(achievement, judgement),
        "break_detail": validation.get("break_detail") or {},
        "loss_percentages": validation.get("loss_percentages") or {},
    }


DX_STAR_THRESHOLDS = ((1, 85.0), (2, 90.0), (3, 93.0), (4, 95.0), (5, 97.0))

DX_STAR_COLORS = {
    1: (64, 157, 14),
    2: (121, 193, 26),
    3: (220, 73, 22),
    4: (239, 111, 27),
    5: (237, 154, 24),
}


def _score_dx_progress(judgement):
    row_keys = JUDGEMENT_ROWS
    if not all(isinstance(judgement.get(key), dict) for key in row_keys):
        return None

    counts = {
        "critical_perfect": 0,
        "perfect": 0,
        "great": 0,
        "good": 0,
        "miss": 0,
    }
    try:
        for key in row_keys:
            row = judgement[key]
            for field_name in counts:
                counts[field_name] += max(0, int(row.get(field_name, 0) or 0))
    except (TypeError, ValueError):
        return None

    note_count = sum(counts.values())
    if note_count <= 0:
        return None

    score = counts["critical_perfect"] * 3 + counts["perfect"] * 2 + counts["great"]
    maximum = note_count * 3
    percentage = score / maximum * 100
    star = sum(percentage >= threshold for _, threshold in DX_STAR_THRESHOLDS)
    return {
        "score": score,
        "maximum": maximum,
        "percentage": percentage,
        "star": star,
        "start_percentage": min(percentage, 80.0),
    }


def _dx_progress_color(percentage):
    color_stops = [(threshold, DX_STAR_COLORS[star]) for star, threshold in DX_STAR_THRESHOLDS]
    if percentage <= color_stops[0][0]:
        return color_stops[0][1]
    if percentage >= color_stops[-1][0]:
        return color_stops[-1][1]

    for (left_pct, left_color), (right_pct, right_color) in itertools.pairwise(color_stops):
        if percentage <= right_pct:
            ratio = (percentage - left_pct) / (right_pct - left_pct)
            return tuple(
                round(left + (right - left) * ratio)
                for left, right in zip(left_color, right_color, strict=False)
            )
    return color_stops[-1][1]


def _format_score_loss(value):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return "-"
    if abs(value) < 0.000005:
        return "0.00000%"
    return f"-{value:.5f}%"


def _has_score_loss(value):
    try:
        return abs(float(value)) >= 0.000005
    except (TypeError, ValueError):
        return False


def _score_loss_rows_from_internal(judgement, loss_percentages):
    rows = []
    has_loss_percentages = bool(loss_percentages)
    for key, label in (("tap", "TAP"), ("hold", "HOLD"), ("slide", "SLIDE"), ("touch", "TOUCH")):
        row = judgement.get(key)
        if not isinstance(row, dict):
            continue
        cells = []
        total = 0.0
        count_total = 0
        for field_name in ("great", "good", "miss"):
            try:
                count = max(0, int(row.get(field_name, 0) or 0))
            except (TypeError, ValueError):
                count = 0
            loss = loss_percentages.get(f"{key}_{field_name}") if has_loss_percentages else None
            numeric_loss = float(loss) if isinstance(loss, (int, float)) else 0.0
            total += count * numeric_loss
            count_total += count
            cells.append((field_name.upper(), count, loss))
        if count_total > 0:
            rows.append((label, cells, total))
    return rows


def _score_break_rows_from_internal(judgement, break_detail):
    break_detail = break_detail or {}
    break_loss_percentages = break_detail.get("loss_percentages") or {}
    if break_detail:
        return [
            (
                "CRITICAL",
                [
                    (
                        "CP",
                        break_detail.get("critical_perfect", 0),
                        break_loss_percentages.get("critical_perfect", 0),
                    )
                ],
            ),
            (
                "PERFECT",
                [
                    (
                        "HIGH",
                        break_detail.get("perfect_high", 0),
                        break_loss_percentages.get("perfect_high", 0),
                    ),
                    ("LOW", break_detail.get("perfect_low", 0), break_loss_percentages.get("perfect_low", 0)),
                ],
            ),
            (
                "GREAT",
                [
                    ("HIGH", break_detail.get("great_high", 0), break_loss_percentages.get("great_high", 0)),
                    (
                        "MID",
                        break_detail.get("great_middle", 0),
                        break_loss_percentages.get("great_middle", 0),
                    ),
                    ("LOW", break_detail.get("great_low", 0), break_loss_percentages.get("great_low", 0)),
                ],
            ),
            (
                "OTHER",
                [
                    ("GOOD", break_detail.get("good", 0), break_loss_percentages.get("good", 0)),
                    ("MISS", break_detail.get("miss", 0), break_loss_percentages.get("miss", 0)),
                ],
            ),
        ]

    break_row = judgement.get("break")
    if not isinstance(break_row, dict):
        return []
    return [
        ("CRITICAL", [("CP", break_row.get("critical_perfect", 0), None)]),
        ("PERFECT", [("TOTAL", break_row.get("perfect", 0), None)]),
        ("GREAT", [("TOTAL", break_row.get("great", 0), None)]),
        (
            "OTHER",
            [
                ("GOOD", break_row.get("good", 0), None),
                ("MISS", break_row.get("miss", 0), None),
            ],
        ),
    ]


def _score_judgement_table(payload):
    """Keep counts and per-note/combined losses together; unknowns stay unknown."""
    fields = ('critical_perfect', 'perfect', 'great', 'good', 'miss')
    detail = payload['break_detail']
    rows = []
    for kind in ('tap', 'hold', 'slide', 'touch', 'break'):
        source = payload['judgement'].get(kind) or {}
        cells = []
        for field in fields:
            parts = [(None, field)]
            if kind == 'break' and detail:
                if field == 'perfect':
                    parts = [('P1', 'perfect_high'), ('P2', 'perfect_low')]
                elif field == 'great':
                    parts = [('G1', 'great_high'), ('G2', 'great_middle'), ('G3', 'great_low')]
            entries = []
            for label, key in parts:
                count = detail.get(key, source.get(key)) if kind == 'break' and detail else source.get(key)
                losses = (
                    detail.get('loss_percentages', {}) if kind == 'break' else payload['loss_percentages']
                )
                loss = losses.get(key if kind == 'break' else f'{kind}_{key}')
                active = isinstance(count, (int, float)) and count > 0
                known_loss = isinstance(loss, (int, float))
                entries.append(
                    dict(
                        label=label,
                        count=count if count is not None else '—',
                        zero=count == 0,
                        unit=_format_score_loss(loss) if active and known_loss and loss else None,
                        total=_format_score_loss(count * loss) if active and known_loss and loss else None,
                    )
                )
            cells.append(entries)
        rows.append(dict(label=kind.upper(), cells=cells))
    return rows


@skinnable
def generate_score_recognition_picture(result, ver="jp", img_width=1100, timezone_offset=9, bg_filter=None):
    from modules.images.renderer import file_uri, render_template

    payload = _score_recognition_payload(result)
    language = image_language(ver)
    texts = {
        key: image_text(f"score.{key}", language)
        for key in (
            "analysis_title",
            "type",
            "subtitle",
            "judgement",
            "loss",
            "break",
            "empty",
            "common_total",
            "break_total",
            "distribution",
            "cell_legend",
            "verified",
            "check_required",
            "validation_note",
            "difficulty_undetermined",
            "metadata_undetermined",
        )
    }
    if not payload["chart_metadata_confirmed"]:
        payload["difficulty_label"] = texts["difficulty_undetermined"]
    judgement = payload['judgement']
    fields = ('critical_perfect', 'perfect', 'great', 'good', 'miss')
    rows = [
        (key.upper(), [judgement[key].get(field, 0) for field in fields])
        for key in ('tap', 'hold', 'slide', 'touch', 'break')
        if isinstance(judgement.get(key), dict)
    ]
    achievement = payload['achievement']
    achievement_text = f"{achievement:.4f}%" if isinstance(achievement, (int, float)) else "-"
    constant = payload['internal_level']
    constant_text = (
        f"{constant:.1f} → {get_single_ra(constant, achievement, 'ap' in str(payload['combo_icon'] or ''))}"
        if isinstance(constant, (int, float))
        else "-"
    )
    rank = {'sssplus': 'sssp', 'ssplus': 'ssp', 'splus': 'sp'}.get(payload['rank_icon'], payload['rank_icon'])
    combo = {
        'fc': 'fc',
        'fcplus': 'fcp',
        'ap': 'ap',
        'applus': 'app',
        'dummy': 'back',
    }.get(payload['combo_icon']) or 'back'
    icons = [
        (file_uri(os.path.join(directory, f"{name}.png")), width)
        for directory, name, width in ((ICON_SCORE_DIR, rank, 130), (ICON_COMBO_RCD_DIR, combo, 112))
        if name
    ]
    progress = _score_dx_progress(judgement)
    if progress:
        start = progress['start_percentage']
        span = max(0.0001, 100 - start)
        progress['fill'] = min(100, max(0, (progress['percentage'] - start) / span * 100))
        tenths = progress['score'] * 1000 // progress['maximum']
        progress['display'] = f"{progress['score']} / {progress['maximum']}  {tenths // 10}.{tenths % 10}%"
        progress['markers'] = [
            dict(
                star=star,
                threshold=int(threshold),
                position=(threshold - start) / span * 100,
                achieved=progress['star'] >= star,
                icon=file_uri(os.path.join(ICON_DX_STAR_DIR, f"{star}.png")),
            )
            for star, threshold in DX_STAR_THRESHOLDS
        ]
        progress['gradient'] = ','.join(
            f"rgb{_dx_progress_color(pct)} {(pct - start) / span * 100:.4f}%"
            for pct in [start] + [pct for _, pct in DX_STAR_THRESHOLDS if pct > start] + [100]
        )
    loss_rows = _score_loss_rows_from_internal(judgement, payload['loss_percentages'])
    break_rows = _score_break_rows_from_internal(judgement, payload['break_detail'])
    break_rows = [
        (
            label,
            cells,
            sum(
                max(0, int(count or 0)) * (loss if isinstance(loss, (int, float)) else 0)
                for _, count, loss in cells
            ),
        )
        for label, cells in break_rows
    ]
    total_break = payload['break_detail'].get('total_loss')
    if not isinstance(total_break, (int, float)):
        total_break = sum(total for _, _, total in break_rows)
    panels = []
    for title, accent, panel_rows, total_label, total in (
        (texts['loss'], '#c0392b', loss_rows, texts['common_total'], sum(total for _, _, total in loss_rows)),
        (texts['break'], '#b86e19', break_rows, texts['break_total'], total_break),
    ):
        if panel_rows:
            panels.append(
                dict(
                    title=title,
                    accent=accent,
                    rows=[
                        dict(
                            label=label,
                            cells=[
                                dict(
                                    label=kind,
                                    count=count,
                                    loss=_format_score_loss(loss),
                                    nonzero=bool(count) and _has_score_loss(loss),
                                    tone='great' if label == 'GREAT' else kind.lower(),
                                )
                                for kind, count, loss in cells
                            ],
                            total=_format_score_loss(subtotal) if _has_score_loss(subtotal) else None,
                        )
                        for label, cells, subtotal in panel_rows
                    ],
                    total_label=total_label,
                    total=_format_score_loss(total) if _has_score_loss(total) else None,
                )
            )
    cover = (
        cover_html(payload['cover_url'], payload['type'], cover_name=payload['cover_name'], show_type=False)
        if payload['cover_url'] or payload['cover_name']
        else ''
    )
    card = render_template(
        'score.html',
        img_width,
        payload=payload,
        texts=texts,
        rows=rows,
        color=difficulty_color(payload['difficulty']),
        header_color='#72148d' if payload['difficulty'] == 'remaster' else 'white',
        cover=cover,
        type_src=file_uri(os.path.join(ICON_TYPE_DIR, f"{payload['type']}.png")),
        achievement=achievement_text,
        constant=constant_text,
        icons=icons,
        progress=progress,
        panels=panels,
        table_rows=_score_judgement_table(payload),
        validation=(result or {}).get('validation') or {},
        rank_src=file_uri(os.path.join(ICON_SCORE_DIR, f"{rank}.png")) if rank else '',
        combo_src=file_uri(os.path.join(ICON_COMBO_RCD_DIR, f"{combo}.png")),
    )
    return compose_generated_images([card], timezone_offset=timezone_offset, bg_filter=bg_filter)


@skinnable
def generate_crop_preview_picture(crops, ver="jp", timezone_offset=9, bg_filter=None):
    """Present detector crops without stretching or changing their content."""
    from modules.images.renderer import image_uri, render_template

    language = image_language(ver)
    cards = [
        dict(
            name=name,
            src=image_uri(crop),
            width=crop.width,
            height=crop.height,
            label=image_text(f"crop.{name}", language),
        )
        for name, crop in crops
    ]
    card = render_template(
        "crop.html",
        1600,
        cards=cards,
        title=image_text("crop.title", language),
        subtitle=image_text("crop.subtitle", language),
    )
    return compose_generated_images([card], timezone_offset=timezone_offset, bg_filter=bg_filter)
