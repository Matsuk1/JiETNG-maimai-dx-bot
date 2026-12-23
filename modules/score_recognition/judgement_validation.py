"""Match candidate charts and validate or repair judgement counts."""

from __future__ import annotations

import math

from modules.score_calculator import calc_judgement_achievement_range, get_note_score
from modules.score_recognition.judgement_inference import (
    JUDGEMENT_VALUE_NAMES,
    attach_break_loss_percentages,
    calc_achievement_distance,
    find_calc_completion_candidates,
    find_calc_judgement_uncertainties,
    infer_break_judgement_detail,
    infer_missing_break_judgement,
    missing_row_uncertainty,
)
from modules.score_rules import JUDGEMENT_ROWS as JUDGEMENT_ROW_NAMES
from modules.score_rules import JUDGEMENT_VALUES as ALL_JUDGEMENT_VALUE_NAMES
from modules.song_matcher import song_identity_key

TRUSTED_TITLE_MATCH_TYPES = {
    "exact",
    "blank",
    "ocr_confusable",
    "ocr_kana",
    "rolling_exact",
    "rolling_partial",
    "rolling_fuzzy",
    "edge_fuzzy",
    "edit_fuzzy",
    "ocr_embedded",
    "prefix",
}

OVERFULL_REPAIR_TITLE_MATCH_TYPES = TRUSTED_TITLE_MATCH_TYPES - {
    "blank",
    "rolling_partial",
    "prefix",
}


def _fixed_dxnet_note_counts(
    chart_note_counts,
    judgement,
    source_layout,
    title_match_type,
):
    if (
        source_layout != "dxnet"
        or title_match_type not in TRUSTED_TITLE_MATCH_TYPES
        or not all(isinstance(judgement.get(row), dict) for row in JUDGEMENT_ROW_NAMES)
    ):
        return chart_note_counts, False
    try:
        expected = {row: max(0, int(chart_note_counts.get(row, 0) or 0)) for row in JUDGEMENT_ROW_NAMES}
        observed = {
            row: sum(max(0, int(judgement[row].get(field, 0) or 0)) for field in ALL_JUDGEMENT_VALUE_NAMES)
            for row in JUDGEMENT_ROW_NAMES
        }
    except (TypeError, ValueError):
        return chart_note_counts, False

    deltas = [observed[row] - expected[row] for row in JUDGEMENT_ROW_NAMES]
    if sum(observed.values()) != sum(expected.values()) or max(map(abs, deltas)) > 2:
        return chart_note_counts, False
    if not any(deltas):
        return chart_note_counts, False
    return {**chart_note_counts, **observed, "total": sum(observed.values())}, True


def _fill_missing_note_counts_from_judgement(
    chart_note_counts,
    judgement,
    title_match_type,
):
    """Use a complete OCR row when dxdata has no total for that note type.

    A missing dxdata value is unknown, not zero.  The result screen contains all
    five judgement buckets, so their sum is the chart's note count when the
    title match is trusted and every cell in that row was read successfully.
    Explicit zeroes in dxdata remain authoritative.
    """
    note_counts = dict(chart_note_counts or {})
    if title_match_type not in TRUSTED_TITLE_MATCH_TYPES:
        return note_counts, ()

    inferred_rows = []
    for row_name in JUDGEMENT_ROW_NAMES:
        if note_counts.get(row_name) is not None:
            continue
        row = judgement.get(row_name)
        if not isinstance(row, dict) or any(
            field_name not in row or row.get(field_name) is None for field_name in ALL_JUDGEMENT_VALUE_NAMES
        ):
            continue
        try:
            values = [int(row[field_name]) for field_name in ALL_JUDGEMENT_VALUE_NAMES]
        except (TypeError, ValueError):
            continue
        if any(value < 0 for value in values):
            continue
        note_counts[row_name] = sum(values)
        # Preserve the original matcher semantics: a missing dxdata count and
        # a complete all-zero OCR row are an exact zero-note match. Only a
        # positive count synthesized from OCR makes chart metadata uncertain.
        if note_counts[row_name] > 0:
            inferred_rows.append(row_name)

    if inferred_rows and all(note_counts.get(row) is not None for row in JUDGEMENT_ROW_NAMES):
        note_counts["total"] = sum(int(note_counts[row]) for row in JUDGEMENT_ROW_NAMES)
    return note_counts, tuple(inferred_rows)


def _select_validation_candidate(candidates, title_match_type, achievement):
    if not candidates:
        return None
    prefer_achievement = title_match_type in TRUSTED_TITLE_MATCH_TYPES and achievement is not None

    def sort_key(item):
        distance = item["achievement_distance"]
        alignment_score = (
            distance
            if prefer_achievement and distance is not None
            else (float("inf") if prefer_achievement else 0)
        )
        return (
            item["unexpected_dropped_rows"],
            item["raw_overfull_rows"],
            -item["raw_matching_rows"],
            alignment_score,
            -item["matching_rows"],
            item["compared_rows"] - item["matching_rows"],
            item["delta"],
            item["title_candidate_rank"],
            0
            if (
                title_match_type == "exact"
                and item["row_offset"] == 0
                and item["column_offset"] == 0
                and item["ignored_impossible_rows"] == ["break"]
            )
            else 1,
            distance if distance is not None else 0,
            item["overfull_repair_count"],
            item["overfull_repair_delta"],
            item["dropped_cells"],
            abs(item["row_offset"]),
            abs(item["column_offset"]),
        )

    candidates.sort(key=sort_key)
    best = candidates[0]
    unshifted_charts = {
        (
            str(item["song"].get("id") or ""),
            str(item["song"].get("type") or ""),
            str(item["sheet"].get("difficulty") or ""),
        )
        for item in candidates
        if item["row_offset"] == 0 and item["column_offset"] == 0
    }
    trusted_unshifted = (
        title_match_type in TRUSTED_TITLE_MATCH_TYPES
        and best["row_offset"] == 0
        and best["column_offset"] == 0
        and best["compared_rows"] >= 4
    )
    unique_unshifted = trusted_unshifted and len(unshifted_charts) == 1
    exact_unshifted = trusted_unshifted and best["matching_rows"] >= 2
    minimum_matches = max(2, best["compared_rows"] - 2)
    if best["matching_rows"] < minimum_matches and not exact_unshifted and not unique_unshifted:
        return None
    if best["row_offset"] != 0 and best["matching_rows"] < 3:
        return None

    if len(candidates) > 1 and not unique_unshifted:
        second = candidates[1]
        tied = (
            second["matching_rows"] == best["matching_rows"]
            and second["delta"] == best["delta"]
            and second["achievement_distance"] == best["achievement_distance"]
        )
        distinct_alignment = (
            second["unmatched_notes"] != best["unmatched_notes"]
            or second["row_offset"] != best["row_offset"]
            or second["column_offset"] != best["column_offset"]
        )
        if tied and distinct_alignment:
            return None
    return best


def _repair_overfull_normal_row(row_name, source_row, source_rows, note_counts, achievement):
    """Recover a JPEG-damaged normal row using chart totals and Calc."""
    row_names = JUDGEMENT_ROW_NAMES
    value_names = JUDGEMENT_VALUE_NAMES
    all_value_names = ALL_JUDGEMENT_VALUE_NAMES
    if row_name == "break":
        return None
    try:
        expected = max(0, int(note_counts.get(row_name, 0) or 0))
        original = {name: max(0, int(source_row.get(name, 0) or 0)) for name in all_value_names}
    except (TypeError, ValueError):
        return None
    if expected <= 0 or sum(original[name] for name in value_names) <= expected:
        return None

    # JPEG artifacts sometimes prepend grid fragments to a value (16 ->
    # 1016). Keep plausible numeric suffixes as repair starting points.
    bases = [original]
    for field_name in value_names:
        current = original[field_name]
        digits = str(current)
        if current <= expected or len(digits) < 4:
            continue
        for length in range(1, min(3, len(digits) - 1) + 1):
            suffix = int(digits[-length:])
            if suffix <= expected and suffix != current:
                candidate = dict(original)
                candidate[field_name] = suffix
                bases.append(candidate)

    row_candidates = {}
    for base in bases:
        known = sum(base[name] for name in value_names)
        if known <= expected:
            candidate = dict(base)
            candidate["miss"] = expected - known
            row_candidates[tuple(candidate[name] for name in all_value_names)] = candidate
        if known < expected:
            continue
        for field_name in value_names:
            other_total = sum(base[name] for name in value_names if name != field_name)
            replacement = expected - other_total
            if 0 <= replacement < base[field_name]:
                candidate = dict(base)
                candidate[field_name] = replacement
                candidate["miss"] = 0
                row_candidates[tuple(candidate[name] for name in all_value_names)] = candidate

    if not row_candidates:
        return None

    reference_counts = {name: 0 for name in all_value_names}
    for other_name, other_row in source_rows.items():
        if other_name == row_name or not isinstance(other_row, dict):
            continue
        try:
            other_expected = max(0, int(note_counts.get(other_name, 0) or 0))
            normalized = {name: max(0, int(other_row.get(name, 0) or 0)) for name in all_value_names}
        except (TypeError, ValueError):
            continue
        other_known = sum(normalized[name] for name in value_names)
        if other_expected <= 0 or other_known > other_expected:
            continue
        normalized["miss"] = other_expected - other_known
        for name in all_value_names:
            reference_counts[name] += normalized[name]

    reference_total = sum(reference_counts.values())
    probabilities = {
        name: (reference_counts[name] + 1.0) / (reference_total + len(all_value_names))
        for name in all_value_names
    }

    def distribution_penalty(candidate):
        counts = [candidate[name] for name in all_value_names]
        total = sum(counts)
        log_probability = math.lgamma(total + 1)
        log_probability -= sum(math.lgamma(count + 1) for count in counts)
        log_probability += sum(
            count * math.log(probabilities[name])
            for name, count in zip(all_value_names, counts, strict=False)
        )
        return -log_probability

    def calc_distance(candidate):
        tentative = {}
        for other_name, other_row in source_rows.items():
            if not isinstance(other_row, dict):
                continue
            try:
                other_expected = max(0, int(note_counts.get(other_name, 0) or 0))
                normalized = {name: max(0, int(other_row.get(name, 0) or 0)) for name in all_value_names}
            except (TypeError, ValueError):
                return float("inf")
            if other_name == row_name:
                normalized = dict(candidate)
            else:
                missing_fields = [name for name in all_value_names if name not in other_row]
                if len(missing_fields) == 1:
                    observed = sum(normalized[name] for name in all_value_names if name != missing_fields[0])
                    inferred = other_expected - observed
                    if inferred >= 0:
                        normalized[missing_fields[0]] = inferred
                other_known = sum(normalized[name] for name in value_names)
                if other_known > other_expected:
                    return float("inf")
                normalized["miss"] = other_expected - other_known
            tentative[other_name] = normalized
        score_range = calc_judgement_achievement_range(
            {name: max(0, int(note_counts.get(name, 0) or 0)) for name in row_names},
            tentative,
        )
        distance = calc_achievement_distance(achievement, score_range)
        return float("inf") if distance is None else distance

    ranked = sorted(
        row_candidates.values(),
        key=lambda candidate: (
            calc_distance(candidate),
            sum(candidate[name] != original[name] for name in all_value_names),
            sum(
                {
                    "critical_perfect": 4,
                    "perfect": 3,
                    "great": 2,
                    "good": 1,
                    "miss": 1,
                }[name]
                for name in all_value_names
                if candidate[name] != original[name]
            ),
            sum(abs(candidate[name] - original[name]) for name in all_value_names),
            distribution_penalty(candidate),
        ),
    )
    repaired = ranked[0]
    corrections = [
        {
            "row": row_name,
            "field": name,
            "ocr": original[name],
            "validated": repaired[name],
            "overfull_repair": True,
        }
        for name in value_names
        if repaired[name] != original[name]
    ]
    return repaired, corrections


def _evaluate_judgement_alignment(
    row_aligned,
    note_counts,
    achievement,
    *,
    row_offset,
    column_offset,
    title_match_type,
    allow_ocr_alignment,
    preserve_input,
):
    """Validate one alignment; invalid candidates return None, input rows stay intact."""
    row_names = JUDGEMENT_ROW_NAMES
    value_names = JUDGEMENT_VALUE_NAMES
    all_value_names = ALL_JUDGEMENT_VALUE_NAMES
    aligned = {}
    dropped_cells = 0
    ignored_impossible_rows = []
    inferred_single_cells = []
    valid = True
    for row_name, row in row_aligned.items():
        shifted_row = {name: 0 for name in all_value_names}
        try:
            for source_index, source_name in enumerate(all_value_names):
                value = max(0, int(row.get(source_name, 0)))
                target_index = source_index + column_offset
                if 0 <= target_index < len(all_value_names):
                    shifted_row[all_value_names[target_index]] = value
                elif value:
                    dropped_cells += value
        except (TypeError, ValueError):
            valid = False
            break
        missing_fields = [name for name in all_value_names if name not in row]
        if (
            title_match_type == "exact"
            and row_offset == 0
            and column_offset == 0
            and len(missing_fields) == 1
        ):
            expected = max(0, int(note_counts.get(row_name, 0) or 0))
            observed = sum(max(0, int(row.get(name, 0) or 0)) for name in all_value_names if name in row)
            inferred = expected - observed
            if inferred >= 0:
                field_name = missing_fields[0]
                shifted_row[field_name] = inferred
                inferred_single_cells.append(
                    {
                        "row": row_name,
                        "field": field_name,
                        "validated": inferred,
                    }
                )
        aligned[row_name] = shifted_row
    if not valid:
        return None

    unmatched_notes = {}
    compared_rows = 0
    matching_rows = 0
    total_delta = 0
    for row_name, row in list(aligned.items()):
        expected = note_counts.get(row_name)
        if expected is None:
            expected = 0
        try:
            expected = int(expected)
            known = sum(max(0, int(row.get(name, 0))) for name in value_names)
            observed_miss = max(0, int(row.get("miss", 0)))
        except (TypeError, ValueError):
            valid = False
            break
        if (
            expected <= 0
            and (known > 0 or observed_miss > 0)
            and not preserve_input
            and title_match_type == "exact"
            and row_offset == 0
            and column_offset == 0
        ):
            for field_name in all_value_names:
                previous = max(0, int(row.get(field_name, 0) or 0))
                row[field_name] = 0
                if previous:
                    inferred_single_cells.append(
                        {
                            "row": row_name,
                            "field": field_name,
                            "ocr": previous,
                            "validated": 0,
                            "zero_note_row_repair": True,
                        }
                    )
            known = 0
            observed_miss = 0
        if known > expected:
            if (
                not preserve_input
                and title_match_type in OVERFULL_REPAIR_TITLE_MATCH_TYPES
                and row_offset == 0
                and column_offset == 0
            ):
                repair = _repair_overfull_normal_row(
                    row_name,
                    row,
                    row_aligned,
                    note_counts,
                    achievement,
                )
                if repair:
                    repaired_row, row_corrections = repair
                    row.update(repaired_row)
                    known = sum(max(0, int(row.get(name, 0))) for name in value_names)
                    inferred_single_cells.extend(row_corrections)
            if known > expected:
                if (
                    allow_ocr_alignment
                    and not preserve_input
                    and title_match_type == "exact"
                    and row_offset == 0
                    and column_offset == 0
                    and row_name == "break"
                    and all(
                        int(note_counts.get(name, 0) or 0) == 0
                        or (name in aligned and sum(aligned[name].values()) == int(note_counts[name]))
                        for name in row_names
                        if name != "break"
                    )
                ):
                    ignored_impossible_rows.append(row_name)
                    del aligned[row_name]
                    continue
                valid = False
                break
        row_unmatched_notes = expected - known - observed_miss
        unmatched_notes[row_name] = row_unmatched_notes
        compared_rows += 1
        total_delta += abs(row_unmatched_notes)
        if row_unmatched_notes == 0:
            matching_rows += 1
    if not valid or compared_rows < 3:
        return None
    calculated_rows = {row_name: dict(row) for row_name, row in aligned.items()}
    notes = {row_name: int(note_counts.get(row_name, 0) or 0) for row_name in row_names}
    achievement_range = calc_judgement_achievement_range(
        notes,
        calculated_rows,
    )
    achievement_distance = calc_achievement_distance(
        achievement,
        achievement_range,
    )
    return {
        "aligned": aligned,
        "row_offset": row_offset,
        "column_offset": column_offset,
        "dropped_cells": dropped_cells,
        "ignored_impossible_rows": ignored_impossible_rows,
        "inferred_single_cells": inferred_single_cells,
        "overfull_repair_count": sum(bool(item.get("overfull_repair")) for item in inferred_single_cells),
        "overfull_repair_delta": sum(
            abs(int(item.get("validated", 0) or 0) - int(item.get("ocr", 0) or 0))
            for item in inferred_single_cells
            if item.get("overfull_repair")
        ),
        "unmatched_notes": unmatched_notes,
        "compared_rows": compared_rows,
        "matching_rows": matching_rows,
        "delta": total_delta,
        "notes": notes,
        "achievement_range": achievement_range,
        "achievement_distance": achievement_distance,
    }


def _judgement_validation_candidates(
    judgement,
    matching_songs,
    title_match_type,
    achievement,
    source_layout,
    *,
    allow_ocr_alignment,
    preserve_input,
):
    """Score possible chart, row and column alignments without changing OCR input."""
    row_names = JUDGEMENT_ROW_NAMES
    all_value_names = ALL_JUDGEMENT_VALUE_NAMES
    title_candidate_ranks = {song_identity_key(song): index for index, song in enumerate(matching_songs)}
    source_row_count = sum(
        1
        for row in judgement.values()
        if isinstance(row, dict) and (preserve_input or any(int(value or 0) != 0 for value in row.values()))
    )
    candidates = []
    for song in matching_songs:
        for sheet in song.get("sheets", []):
            chart_note_counts = sheet.get("noteCounts") or {}
            note_counts, inferred_note_count_rows = _fill_missing_note_counts_from_judgement(
                chart_note_counts,
                judgement,
                title_match_type,
            )
            raw_overfull_rows = 0
            raw_matching_rows = 0
            for row_name in row_names:
                row = judgement.get(row_name)
                if not isinstance(row, dict):
                    continue
                try:
                    expected = max(0, int(note_counts.get(row_name, 0) or 0))
                    observed = sum(max(0, int(row.get(name, 0) or 0)) for name in all_value_names)
                except (TypeError, ValueError):
                    continue
                if observed > expected:
                    raw_overfull_rows += 1
                elif observed == expected:
                    raw_matching_rows += 1
            note_counts, dxnet_fixed_note_counts = _fixed_dxnet_note_counts(
                note_counts,
                judgement,
                source_layout,
                title_match_type,
            )
            alignment_enabled = allow_ocr_alignment and source_layout != "dxnet"
            row_offsets = range(-2, 3) if alignment_enabled else (0,)
            column_offsets = (-1, 0, 1) if alignment_enabled else (0,)
            for row_offset in row_offsets:
                row_aligned = {}
                for source_index, source_name in enumerate(row_names):
                    row = judgement.get(source_name)
                    if not isinstance(row, dict) or (
                        not preserve_input and not any(int(value or 0) != 0 for value in row.values())
                    ):
                        continue
                    target_index = source_index + row_offset
                    if 0 <= target_index < len(row_names):
                        row_aligned[row_names[target_index]] = dict(row)

                for column_offset in column_offsets:
                    candidate = _evaluate_judgement_alignment(
                        row_aligned,
                        note_counts,
                        achievement,
                        row_offset=row_offset,
                        column_offset=column_offset,
                        title_match_type=title_match_type,
                        allow_ocr_alignment=allow_ocr_alignment,
                        preserve_input=preserve_input,
                    )
                    if candidate is None:
                        continue
                    dropped_rows = source_row_count - len(candidate["aligned"])
                    candidates.append(
                        {
                            **candidate,
                            "song": song,
                            "sheet": sheet,
                            "dropped_rows": dropped_rows,
                            "unexpected_dropped_rows": max(
                                0,
                                dropped_rows - len(candidate["ignored_impossible_rows"]),
                            ),
                            "raw_overfull_rows": raw_overfull_rows,
                            "raw_matching_rows": raw_matching_rows,
                            "dxnet_fixed_note_counts": dxnet_fixed_note_counts,
                            "inferred_note_count_rows": inferred_note_count_rows,
                            "title_candidate_rank": title_candidate_ranks.get(
                                song_identity_key(song),
                                len(title_candidate_ranks),
                            ),
                        }
                    )

    return candidates


def _apply_judgement_validation(result, best, title_match_type, *, preserve_input):
    """Apply the selected chart and publish corrections, uncertainty and Calc details."""
    parsed = result.get("parsed") or {}
    title = str(parsed.get("title") or "").strip()
    achievement = parsed.get("achievement")
    all_value_names = ALL_JUDGEMENT_VALUE_NAMES
    judgement = best["aligned"]
    for row_name, expected_notes in best["notes"].items():
        if int(expected_notes or 0) == 0 and not isinstance(judgement.get(row_name), dict):
            judgement[row_name] = {field_name: 0 for field_name in all_value_names}
    parsed["sub_judgement"] = judgement
    song = best["song"]
    sheet = best["sheet"]
    achievement_distance = best["achievement_distance"]
    achievement_range = best["achievement_range"]
    calc_uncertainties = []
    calc_corrections = [
        {**item, "ocr": item.get("ocr"), "single_missing_cell": True}
        for item in best.get("inferred_single_cells", [])
    ]
    break_inference = None
    if not preserve_input:
        break_inference = infer_missing_break_judgement(
            best["notes"],
            judgement,
            achievement,
        )
    if break_inference:
        judgement["break"] = break_inference["row"]
        parsed["sub_judgement"] = judgement
        achievement_range = break_inference["score_range"]
        achievement_distance = calc_achievement_distance(
            achievement,
            achievement_range,
        )
        calc_corrections.append(
            {
                "row": "break",
                "field": "row",
                "inferred_row": True,
                "validated_row": break_inference["row"],
                "candidate_count": break_inference["candidate_count"],
            }
        )
    if achievement_distance is not None and achievement_distance > 0:
        calc_uncertainties = find_calc_judgement_uncertainties(
            best["notes"],
            judgement,
            achievement,
        )
    else:
        for row_name, expected in best["notes"].items():
            if expected > 0 and not isinstance(judgement.get(row_name), dict):
                calc_uncertainties.append(missing_row_uncertainty(row_name))
    break_detail = (
        break_inference.get("break_detail")
        if break_inference
        else infer_break_judgement_detail(
            best["notes"],
            judgement,
            achievement,
        )
    )
    if break_detail and break_inference:
        break_detail["row_candidate_count"] = break_inference["candidate_count"]
    break_detail = attach_break_loss_percentages(best["notes"], break_detail)
    loss_percentages = get_note_score(best["notes"])
    unmatched_notes = {
        row_name: int(value)
        for row_name, value in (best.get("unmatched_notes") or {}).items()
        if int(value or 0) != 0
    }
    calc_completion_candidates = find_calc_completion_candidates(
        best["notes"],
        judgement,
        unmatched_notes,
        achievement,
        parsed.get("sub_judgement_confidence") or {},
    )
    canonical_title = song.get("title")
    parsed["title"] = canonical_title if canonical_title is not None else title
    inferred_note_count_rows = list(best.get("inferred_note_count_rows") or ())
    chart_metadata_confirmed = not inferred_note_count_rows
    result["validation"] = {
        "song_id": song.get("id"),
        "title": song.get("title"),
        "type": song.get("type"),
        "cover_url": song.get("cover_url"),
        "cover_name": song.get("cover_name"),
        # Positive note totals synthesized from OCR cannot identify a sheet.
        # Missing counts paired with complete zero rows retain the old exact
        # zero-note matching semantics.
        "difficulty": sheet.get("difficulty") if chart_metadata_confirmed else None,
        "level": sheet.get("level") if chart_metadata_confirmed else None,
        "internal_level": (sheet.get("internalLevelValue") if chart_metadata_confirmed else None),
        "chart_metadata_confirmed": chart_metadata_confirmed,
        "title_match_type": title_match_type,
        "exact_title_match": title_match_type in {"exact", "blank"},
        "compared_rows": best["compared_rows"],
        "matching_rows": best["matching_rows"],
        "row_offset": best["row_offset"],
        "column_offset": best["column_offset"],
        "dxnet_fixed_note_counts": best.get("dxnet_fixed_note_counts", False),
        "inferred_note_count_rows": inferred_note_count_rows,
        "miss_corrections": {},  # Retained for the public response contract.
        "unmatched_notes": unmatched_notes,
        "achievement_calc": {
            "observed": achievement,
            "minimum": (achievement_range.get("minimum") if achievement_range else None),
            "maximum": (achievement_range.get("maximum") if achievement_range else None),
            "consistent": achievement_distance == 0 if achievement_distance is not None else None,
            "complete": (
                not any(item.get("row_missing") for item in calc_uncertainties) and not unmatched_notes
            ),
        },
        "calc_corrections": calc_corrections,
        "calc_completion_candidates": calc_completion_candidates,
        "calc_completion_candidate_count": len(calc_completion_candidates),
        "uncertain_cells": calc_uncertainties,
        "break_detail": break_detail,
        "loss_percentages": loss_percentages,
    }
    return result
