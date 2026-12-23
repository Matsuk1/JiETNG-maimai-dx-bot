"""Infer missing judgement counts using the chart totals and displayed achievement."""

import logging
import math
from bisect import insort_right
from operator import itemgetter

from modules.score_calculator import (
    calc_judgement_achievement_range,
    calc_score,
    calc_score_precise,
    get_note_score,
)
from modules.score_rules import JUDGEMENT_ROWS as JUDGEMENT_ROW_NAMES
from modules.score_rules import JUDGEMENT_VALUES as ALL_JUDGEMENT_VALUE_NAMES

logger = logging.getLogger(__name__)

CALC_ACHIEVEMENT_TOLERANCE = 0.0
CALC_ACHIEVEMENT_EPSILON = 1e-9
JUDGEMENT_VALUE_NAMES = ALL_JUDGEMENT_VALUE_NAMES[:-1]


def calc_achievement_distance(
    achievement,
    score_range,
    tolerance=CALC_ACHIEVEMENT_TOLERANCE,
):
    if not isinstance(achievement, (int, float)) or not score_range:
        return None
    minimum = float(score_range["minimum"])
    maximum = float(score_range["maximum"])
    if (
        minimum - tolerance - CALC_ACHIEVEMENT_EPSILON
        <= achievement
        <= maximum + tolerance + CALC_ACHIEVEMENT_EPSILON
    ):
        return 0.0
    return min(abs(achievement - minimum), abs(achievement - maximum))


def missing_row_uncertainty(row_name):
    return {
        "row": row_name,
        "field": "row",
        "ocr": None,
        "candidate_min": None,
        "candidate_max": None,
        "candidate_count": 0,
        "miss_min": None,
        "miss_max": None,
        "row_missing": True,
    }


def find_calc_judgement_uncertainties(notes, judgement, achievement):
    """Find single OCR cells that could explain a Calc score mismatch."""
    if not isinstance(achievement, (int, float)):
        return []

    row_names = JUDGEMENT_ROW_NAMES
    value_names = JUDGEMENT_VALUE_NAMES
    uncertainties = []
    for row_name in row_names:
        source_row = judgement.get(row_name)
        row_missing = not isinstance(source_row, dict)
        try:
            expected = max(0, int(notes.get(row_name, 0)))
        except (TypeError, ValueError):
            continue
        if expected <= 0:
            continue
        if row_missing:
            uncertainties.append(missing_row_uncertainty(row_name))
            continue

        for value_name in value_names:
            try:
                ocr_value = max(0, int(source_row.get(value_name, 0)))
            except (TypeError, ValueError):
                continue
            candidates = []
            for candidate_value in range(expected + 1):
                if candidate_value == ocr_value:
                    continue
                candidate_row = dict(source_row)
                candidate_row[value_name] = candidate_value
                known = sum(max(0, int(candidate_row.get(name, 0))) for name in value_names)
                candidate_miss = expected - known
                if candidate_miss < 0:
                    continue
                candidate_row["miss"] = candidate_miss
                candidate_judgement = dict(judgement)
                candidate_judgement[row_name] = candidate_row
                score_range = calc_judgement_achievement_range(notes, candidate_judgement)
                if calc_achievement_distance(achievement, score_range) == 0:
                    candidates.append((candidate_value, candidate_miss))

            if not candidates:
                continue
            values = sorted({value for value, _ in candidates})
            misses = sorted({miss for _, miss in candidates})
            uncertainties.append(
                {
                    "row": row_name,
                    "field": value_name,
                    "ocr": ocr_value,
                    "candidate_min": values[0],
                    "candidate_max": values[-1],
                    "candidate_count": len(values),
                    "miss_min": misses[0],
                    "miss_max": misses[-1],
                    "row_missing": row_missing,
                }
            )
    return uncertainties


def _iter_note_distributions(total, fields):
    if not fields:
        if total == 0:
            yield {}
        return
    if len(fields) == 1:
        yield {fields[0]: total}
        return
    first, *rest = fields
    for value in range(total + 1):
        for tail in _iter_note_distributions(total - value, rest):
            yield {first: value, **tail}


def _calc_completion_confidence_penalty(confidence):
    if not isinstance(confidence, (int, float)):
        return 0
    if confidence >= 0.90:
        return 100
    if confidence >= 0.80:
        return 40
    if confidence >= 0.70:
        return 15
    return 0


def _is_calc_completion_locked_cell(value, confidence):
    try:
        value = int(value or 0)
    except (TypeError, ValueError):
        value = 0
    return value != 0 and isinstance(confidence, (int, float)) and confidence >= 0.95


def _calc_completion_scanned_cell_penalty(confidence):
    if confidence is None:
        return 0
    if not isinstance(confidence, (int, float)):
        return 0
    if confidence <= 0.05:
        return 0
    if confidence < 0.50:
        return 12
    if confidence < 0.80:
        return 35
    return 90


def _calc_completion_field_penalty(field_name):
    return {
        "good": 0,
        "great": 8,
        "miss": 18,
        "perfect": 350,
        "critical_perfect": 700,
    }.get(field_name, 100)


MAX_CALC_COMPLETION_ROW_GAP = 16
MAX_CALC_COMPLETION_ROW_OPTIONS = 48
MAX_CALC_COMPLETION_SEARCH_VISITS = 12000


def _calc_completion_changes_rank(changes, confidence):
    def change_confidence(item):
        return (confidence.get(item.get("row")) or {}).get(item.get("field"))

    high_grade_touches = sum(
        1
        for item in changes
        if item.get("field") in {"critical_perfect", "perfect"} and item.get("amount", 0) > 0
    )
    great_touches = sum(
        max(1, abs(int(item.get("amount", 0) or 0)))
        for item in changes
        if item.get("field") == "great" and item.get("amount", 0) > 0
    )
    scanned_cell_penalty = sum(
        _calc_completion_scanned_cell_penalty(change_confidence(item))
        * max(1, abs(int(item.get("amount", 0) or 0)))
        for item in changes
    )
    field_penalty = sum(
        _calc_completion_field_penalty(item.get("field")) * max(1, abs(int(item.get("amount", 0) or 0)))
        for item in changes
        if item.get("amount", 0) > 0
    )
    confidence_penalty = sum(
        _calc_completion_confidence_penalty(change_confidence(item))
        * max(1, abs(int(item.get("amount", 0) or 0)))
        for item in changes
    )
    total_miss_added = sum(
        item.get("amount", 0) for item in changes if item.get("field") == "miss" and item.get("amount", 0) > 0
    )
    return (
        high_grade_touches,
        great_touches,
        scanned_cell_penalty,
        field_penalty,
        confidence_penalty,
        total_miss_added,
        len(changes),
        sum(abs(int(item.get("amount", 0) or 0)) for item in changes),
        tuple((item.get("row"), item.get("field"), item.get("amount")) for item in changes),
    )


def find_calc_completion_candidates(
    notes,
    judgement,
    unmatched_notes,
    achievement,
    confidence=None,
    limit=20,
):
    if limit <= 0 or not unmatched_notes or not isinstance(achievement, (int, float)):
        return []

    confidence = confidence or {}
    field_names = (
        "critical_perfect",
        "perfect",
        "great",
        "good",
        "miss",
    )
    row_names = JUDGEMENT_ROW_NAMES
    row_options = []
    for row_name in row_names:
        row = judgement.get(row_name)
        if not isinstance(row, dict):
            continue
        try:
            gap = int(unmatched_notes.get(row_name, 0) or 0)
        except (TypeError, ValueError):
            continue
        try:
            source_miss = max(0, int(row.get("miss", 0) or 0))
        except (TypeError, ValueError):
            source_miss = 0
        # An unmatched note belongs to its note-type row. Rows whose note
        # counts already match must not be changed to satisfy another row.
        if gap <= 0:
            continue
        if gap > MAX_CALC_COMPLETION_ROW_GAP:
            logger.debug(
                "[Recognize] Skip calc completion for %s: unmatched note gap too large (%s)",
                row_name,
                gap,
            )
            continue

        options_by_key = {}
        gap_distributions = _iter_note_distributions(gap, field_names) if gap > 0 else ({},)
        redistribution_targets = ("good", "great", "perfect", "critical_perfect")
        redistribution_options = [(0, None)]
        if row_name != "break" and source_miss > 0:
            max_move_miss = min(source_miss, MAX_CALC_COMPLETION_ROW_GAP)
            for amount in range(1, max_move_miss + 1):
                for target_field in redistribution_targets:
                    redistribution_options.append((amount, target_field))

        for distribution in gap_distributions:
            for moved_miss, target_field in redistribution_options:
                candidate_row = dict(row)
                changes = []
                locked_cell_changed = False
                for field_name, amount in distribution.items():
                    if amount <= 0:
                        continue
                    field_confidence = (confidence.get(row_name) or {}).get(field_name)
                    if _is_calc_completion_locked_cell(
                        candidate_row.get(field_name, 0),
                        field_confidence,
                    ):
                        locked_cell_changed = True
                        break
                    candidate_row[field_name] = max(0, int(candidate_row.get(field_name, 0) or 0)) + amount
                    changes.append(
                        {
                            "field": field_name,
                            "amount": amount,
                            "kind": "add",
                        }
                    )
                if locked_cell_changed:
                    continue
                if moved_miss > 0 and target_field:
                    miss_confidence = (confidence.get(row_name) or {}).get("miss")
                    target_confidence = (confidence.get(row_name) or {}).get(target_field)
                    if _is_calc_completion_locked_cell(
                        candidate_row.get("miss", 0),
                        miss_confidence,
                    ) or _is_calc_completion_locked_cell(
                        candidate_row.get(target_field, 0),
                        target_confidence,
                    ):
                        continue
                    candidate_row["miss"] = max(
                        0,
                        int(candidate_row.get("miss", 0) or 0) - moved_miss,
                    )
                    candidate_row[target_field] = (
                        max(0, int(candidate_row.get(target_field, 0) or 0)) + moved_miss
                    )
                    changes.append(
                        {
                            "field": target_field,
                            "amount": moved_miss,
                            "kind": "move_from_miss",
                        }
                    )
                    changes.append(
                        {
                            "field": "miss",
                            "amount": -moved_miss,
                            "kind": "move_to",
                        }
                    )
                if not changes:
                    continue
                key = tuple(int(candidate_row.get(field_name, 0) or 0) for field_name in field_names)
                options_by_key[key] = (candidate_row, changes)
            if len(options_by_key) > MAX_CALC_COMPLETION_ROW_OPTIONS * 8:
                ranked_options = sorted(
                    options_by_key.values(),
                    key=lambda option: _calc_completion_changes_rank(
                        [{"row": row_name, **item} for item in option[1]],
                        confidence,
                    ),
                )
                options_by_key = {
                    tuple(int(option[0].get(field_name, 0) or 0) for field_name in field_names): option
                    for option in ranked_options[:MAX_CALC_COMPLETION_ROW_OPTIONS]
                }
        if options_by_key:
            ranked_options = sorted(
                options_by_key.values(),
                key=lambda option: _calc_completion_changes_rank(
                    [{"row": row_name, **item} for item in option[1]],
                    confidence,
                ),
            )
            row_options.append((row_name, ranked_options[:MAX_CALC_COMPLETION_ROW_OPTIONS]))

    if not row_options:
        return []

    # Only the best few matches are returned. Stable insertion preserves the
    # original traversal order when different corrections have equal ranks.
    candidates = []
    rank_key = itemgetter("rank")
    search_visits = 0

    def visit(index, current_judgement, corrections):
        nonlocal search_visits
        if search_visits >= MAX_CALC_COMPLETION_SEARCH_VISITS:
            return
        if index >= len(row_options):
            search_visits += 1
            score_range = calc_judgement_achievement_range(notes, current_judgement)
            if calc_achievement_distance(achievement, score_range) != 0:
                return
            break_detail = infer_break_judgement_detail(
                notes,
                current_judgement,
                achievement,
            )
            if not break_detail:
                return
            break_detail = attach_break_loss_percentages(notes, break_detail)
            detail_achievement = break_detail.get("calculated_achievement")
            detail_distance = (
                abs(float(achievement) - float(detail_achievement))
                if isinstance(detail_achievement, (int, float))
                else 0.0
            )
            total_miss_added = sum(
                item["amount"]
                for item in corrections
                if item.get("field") == "miss" and item.get("amount", 0) > 0
            )
            confidence_penalty = sum(
                _calc_completion_confidence_penalty(item.get("confidence"))
                * max(1, abs(int(item.get("amount", 0) or 0)))
                for item in corrections
            )
            scanned_cell_penalty = sum(
                _calc_completion_scanned_cell_penalty(item.get("confidence"))
                * max(1, abs(int(item.get("amount", 0) or 0)))
                for item in corrections
            )
            field_penalty = sum(
                _calc_completion_field_penalty(item.get("field"))
                * max(1, abs(int(item.get("amount", 0) or 0)))
                for item in corrections
                if item.get("amount", 0) > 0
            )
            high_grade_touches = sum(
                1 for item in corrections if item.get("field") in {"critical_perfect", "perfect"}
            )
            great_touches = sum(
                max(1, abs(int(item.get("amount", 0) or 0)))
                for item in corrections
                if item.get("field") == "great" and item.get("amount", 0) > 0
            )
            changed_fields = len(corrections)
            candidate = {
                "judgement": current_judgement,
                "score_range": score_range,
                "break_detail": break_detail,
                "corrections": corrections,
                "rank": (
                    high_grade_touches,
                    great_touches,
                    detail_distance,
                    scanned_cell_penalty,
                    field_penalty,
                    confidence_penalty,
                    total_miss_added,
                    changed_fields,
                    sum(abs(item["amount"]) for item in corrections),
                    tuple((item["row"], item["field"], item["amount"]) for item in corrections),
                ),
            }
            insort_right(candidates, candidate, key=rank_key)
            if len(candidates) > limit:
                candidates.pop()
            return

        row_name, options = row_options[index]
        for candidate_row, additions in options:
            if search_visits >= MAX_CALC_COMPLETION_SEARCH_VISITS:
                break
            next_judgement = dict(current_judgement)
            next_judgement[row_name] = candidate_row
            next_corrections = [
                *corrections,
                *(
                    {
                        "row": row_name,
                        "field": item["field"],
                        "ocr": max(
                            0, int((current_judgement.get(row_name) or {}).get(item["field"], 0) or 0)
                        ),
                        "validated": max(0, int(candidate_row.get(item["field"], 0) or 0)),
                        "calc_completion": True,
                        "added": item["amount"],
                        "amount": item["amount"],
                        "kind": item.get("kind", "add"),
                        "confidence": ((confidence.get(row_name) or {}).get(item["field"])),
                    }
                    for item in additions
                ),
            ]
            visit(index + 1, next_judgement, next_corrections)

    base_judgement = {row_name: dict(row) for row_name, row in judgement.items() if isinstance(row, dict)}
    visit(0, base_judgement, [])
    non_high_grade_candidates = [candidate for candidate in candidates if candidate["rank"][0] == 0]
    if non_high_grade_candidates:
        candidates = non_high_grade_candidates
    return candidates


def infer_missing_break_judgement(notes, judgement, achievement):
    """Infer a completely missing BREAK row from chart notes and achievement."""
    if not isinstance(achievement, (int, float)) or isinstance(judgement.get("break"), dict):
        return None
    try:
        break_count = max(0, int(notes.get("break", 0)))
    except (TypeError, ValueError):
        return None
    if break_count <= 0:
        return None

    value_names = ALL_JUDGEMENT_VALUE_NAMES
    reference_counts = {name: 0 for name in value_names}
    for row_name in ("tap", "hold", "slide", "touch"):
        try:
            expected = max(0, int(notes.get(row_name, 0)))
        except (TypeError, ValueError):
            return None
        if expected <= 0:
            continue
        row = judgement.get(row_name)
        if not isinstance(row, dict):
            return None
        try:
            observed = sum(max(0, int(row.get(name, 0))) for name in value_names)
        except (TypeError, ValueError):
            return None
        if observed != expected:
            return None
        for name in value_names:
            reference_counts[name] += max(0, int(row.get(name, 0)))

    reference_total = sum(reference_counts.values())
    smoothing = 1.0
    reference_probabilities = {
        name: (reference_counts[name] + smoothing) / (reference_total + smoothing * len(value_names))
        for name in value_names
    }

    def distribution_penalty(row):
        counts = [max(0, int(row.get(name, 0))) for name in value_names]
        total = sum(counts)
        log_probability = math.lgamma(total + 1)
        log_probability -= sum(math.lgamma(count + 1) for count in counts)
        log_probability += sum(
            count * math.log(reference_probabilities[name])
            for name, count in zip(value_names, counts, strict=False)
        )
        return -log_probability

    all_cp_row = {
        "critical_perfect": break_count,
        "perfect": 0,
        "great": 0,
        "good": 0,
        "miss": 0,
    }
    baseline_judgement = dict(judgement)
    baseline_judgement["break"] = all_cp_row
    baseline_range = calc_judgement_achievement_range(notes, baseline_judgement)
    if not baseline_range:
        return None
    baseline = (float(baseline_range["minimum"]) + float(baseline_range["maximum"])) / 2
    target_deduction = baseline - float(achievement)
    if target_deduction < -0.001:
        return None

    scores = get_note_score(notes)
    required_scores = (
        "break_high_perfect",
        "break_low_perfect",
        "break_high_great",
        "break_low_great",
        "break_good",
        "break_miss",
    )
    if any(not isinstance(scores.get(name), (int, float)) for name in required_scores):
        return None
    perfect_min = float(scores["break_high_perfect"])
    perfect_max = float(scores["break_low_perfect"])
    great_min = float(scores["break_high_great"])
    great_max = float(scores["break_low_great"])
    good_score = float(scores["break_good"])
    miss_score = float(scores["break_miss"])
    if perfect_min <= 0 or perfect_max <= 0:
        return None

    # This loose bound only prunes impossible counts. Every retained row is
    # checked with the same rounded Calc function used by final validation.
    prune_tolerance = 0.003
    best_candidate = None
    candidate_count = 0
    iteration_count = 0
    for miss in range(break_count + 1):
        miss_deduction = miss * miss_score
        if miss_deduction > target_deduction + prune_tolerance:
            break
        for good in range(break_count - miss + 1):
            fixed_deduction = miss_deduction + good * good_score
            if fixed_deduction > target_deduction + prune_tolerance:
                break
            remaining = break_count - miss - good
            for great in range(remaining + 1):
                iteration_count += 1
                if iteration_count > 300_000:
                    return None
                minimum_without_perfect = fixed_deduction + great * great_min
                if minimum_without_perfect > target_deduction + prune_tolerance:
                    break
                maximum_without_perfect = fixed_deduction + great * great_max
                max_perfect_count = remaining - great
                perfect_low = max(
                    0,
                    math.ceil((target_deduction - prune_tolerance - maximum_without_perfect) / perfect_max),
                )
                perfect_high = min(
                    max_perfect_count,
                    math.floor((target_deduction + prune_tolerance - minimum_without_perfect) / perfect_min),
                )
                for perfect in range(perfect_low, perfect_high + 1):
                    row = {
                        "critical_perfect": remaining - great - perfect,
                        "perfect": perfect,
                        "great": great,
                        "good": good,
                        "miss": miss,
                    }
                    candidate_judgement = dict(judgement)
                    candidate_judgement["break"] = row
                    score_range = calc_judgement_achievement_range(
                        notes,
                        candidate_judgement,
                    )
                    if calc_achievement_distance(achievement, score_range) != 0:
                        continue
                    midpoint = (float(score_range["minimum"]) + float(score_range["maximum"])) / 2
                    candidate = {
                        "row": row,
                        "score_range": score_range,
                        "rank": (
                            distribution_penalty(row),
                            abs(float(achievement) - midpoint),
                            float(score_range["maximum"]) - float(score_range["minimum"]),
                            miss,
                            good,
                        ),
                    }
                    detail = infer_break_judgement_detail(notes, candidate_judgement, achievement)
                    if detail:
                        candidate_count += 1
                        if best_candidate is None or candidate["rank"] < best_candidate["rank"]:
                            best_candidate = dict(candidate, break_detail=detail)

    if best_candidate is None:
        return None
    return {
        "row": best_candidate["row"],
        "score_range": best_candidate["score_range"],
        "candidate_count": candidate_count,
        "break_detail": best_candidate["break_detail"],
    }


def infer_break_judgement_detail(notes, judgement, achievement):
    """Resolve the hidden two PERFECT and three GREAT grades for BREAK."""
    if not isinstance(achievement, (int, float)):
        return None
    break_row = judgement.get("break")
    if not isinstance(break_row, dict):
        return None
    try:
        break_count = max(0, int(notes.get("break", 0)))
        critical_perfect = max(0, int(break_row.get("critical_perfect", 0)))
        perfect = max(0, int(break_row.get("perfect", 0)))
        great = max(0, int(break_row.get("great", 0)))
        good = max(0, int(break_row.get("good", 0)))
        miss = max(0, int(break_row.get("miss", 0)))
    except (TypeError, ValueError):
        return None
    if critical_perfect + perfect + great + good + miss != break_count:
        return None

    score_judgements = {}
    for row_name in ("tap", "hold", "slide", "touch"):
        row = judgement.get(row_name) or {}
        for field_name in ("great", "good", "miss"):
            try:
                score_judgements[f"{row_name}_{field_name}"] = max(
                    0,
                    int(row.get(field_name, 0)),
                )
            except (TypeError, ValueError):
                return None
    score_judgements.update(
        {
            "break_good": good,
            "break_miss": miss,
        }
    )

    best_candidate = None
    candidate_count = 0
    iteration_count = 0
    for low_perfect in range(perfect + 1):
        high_perfect = perfect - low_perfect
        for low_great in range(great + 1):
            for middle_great in range(great - low_great + 1):
                iteration_count += 1
                if iteration_count > 100_000:
                    return None
                high_great = great - low_great - middle_great
                candidate_judgements = {
                    **score_judgements,
                    "break_high_perfect": high_perfect,
                    "break_low_perfect": low_perfect,
                    "break_high_great": high_great,
                    "break_middle_great": middle_great,
                    "break_low_great": low_great,
                }
                precise_calculated = calc_score_precise(notes, candidate_judgements)
                calculated = calc_score(notes, candidate_judgements)
                distance = abs(float(achievement) - calculated)
                if distance > CALC_ACHIEVEMENT_TOLERANCE + CALC_ACHIEVEMENT_EPSILON:
                    continue
                candidate = {
                    "critical_perfect": critical_perfect,
                    "perfect_high": high_perfect,
                    "perfect_low": low_perfect,
                    "great_high": high_great,
                    "great_middle": middle_great,
                    "great_low": low_great,
                    "good": good,
                    "miss": miss,
                    "precise_achievement": float(precise_calculated),
                    "calculated_achievement": calculated,
                    "rank": (
                        distance,
                        low_perfect,
                        low_great,
                        middle_great,
                    ),
                }
                candidate_count += 1
                if best_candidate is None or candidate["rank"] < best_candidate["rank"]:
                    best_candidate = candidate

    if best_candidate is None:
        return None
    best_candidate.pop("rank", None)
    best_candidate["candidate_count"] = candidate_count
    best_candidate["inferred"] = True
    return best_candidate


def attach_break_loss_percentages(notes, break_detail):
    """Attach Calc note-score loss percentages used by result messages."""
    if not isinstance(break_detail, dict):
        return break_detail
    scores = get_note_score(notes)
    if not isinstance(scores, dict):
        return break_detail
    loss_percentages = {"critical_perfect": 0.0}
    score_keys = {
        "perfect_high": "break_high_perfect",
        "perfect_low": "break_low_perfect",
        "great_high": "break_high_great",
        "great_middle": "break_middle_great",
        "great_low": "break_low_great",
        "good": "break_good",
        "miss": "break_miss",
    }
    for detail_key, score_key in score_keys.items():
        value = scores.get(score_key)
        if isinstance(value, (int, float)):
            loss_percentages[detail_key] = float(value)
    break_detail["loss_percentages"] = loss_percentages
    break_detail["total_loss"] = sum(
        max(0, int(break_detail.get(detail_key, 0) or 0)) * float(loss_percentages.get(detail_key, 0) or 0)
        for detail_key in loss_percentages
    )
    return break_detail
