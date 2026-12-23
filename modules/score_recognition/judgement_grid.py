"""Detect and rectify judgement grids using geometry and OCR row centers."""

from __future__ import annotations

import itertools
from pathlib import Path

from PIL import Image, ImageOps

from modules.score_recognition.ocr_engine import PaddleOcrEngine, prepare_ocr_image_data
from modules.score_recognition.ocr_text import item_center, normalize_label_text

FIXED_TABLE_LAYOUT_HINTS = {"dxnet", "cropper_pt_pose_warp"}


def is_table_blue_pixel(red: int, green: int, blue: int) -> bool:
    return blue >= 95 and blue >= red + 18 and blue >= green + 8


def cluster_indexes(indexes: list[int], max_gap: int = 3) -> list[tuple[int, int]]:
    if not indexes:
        return []
    ranges: list[tuple[int, int]] = []
    start = end = indexes[0]
    for value in indexes[1:]:
        if value <= end + max_gap:
            end = value
        else:
            ranges.append((start, end))
            start = end = value
    ranges.append((start, end))
    return ranges


def is_judgement_grid_pixel(r: int, g: int, b: int) -> bool:
    brightness = (r + g + b) / 3
    return b >= 70 and r <= 125 and g <= 150 and b >= r + 8 and brightness <= 215


def detect_regular_dark_lines(
    image: Image.Image,
    axis: str,
    count: int,
) -> list[int] | None:
    gray = ImageOps.grayscale(image)
    width, height = gray.size
    pixels = gray.load()
    if axis == "vertical":
        length = width
        values = [
            sum(pixels[x, y] for y in range(int(height * 0.15), int(height * 0.88), 3))
            / len(range(int(height * 0.15), int(height * 0.88), 3))
            for x in range(width)
        ]
        local_radius = 30
        threshold = 8.0
        min_spacing = max(20, int(width * 0.012))
        min_step = width * 0.10
        max_step = width * 0.18
    else:
        length = height
        values = [
            sum(pixels[x, y] for x in range(int(width * 0.08), int(width * 0.92), 4))
            / len(range(int(width * 0.08), int(width * 0.92), 4))
            for y in range(height)
        ]
        local_radius = 20
        threshold = 5.0
        min_spacing = max(10, int(height * 0.018))
        min_step = height * 0.08
        max_step = height * 0.18

    smooth = [
        sum(values[max(0, index - 2) : min(length, index + 3)])
        / len(values[max(0, index - 2) : min(length, index + 3)])
        for index in range(length)
    ]
    scores = []
    for index, value in enumerate(smooth):
        left = max(0, index - local_radius)
        right = min(length, index + local_radius + 1)
        scores.append(sum(smooth[left:right]) / (right - left) - value)

    local_peaks = [
        index
        for index in range(4, length - 4)
        if scores[index] >= threshold and scores[index] == max(scores[index - 4 : index + 5])
    ]
    candidates: list[int] = []
    for index in sorted(local_peaks, key=lambda value: scores[value], reverse=True):
        if all(abs(index - selected) >= min_spacing for selected in candidates):
            candidates.append(index)
    candidates.sort()
    if len(candidates) < count:
        return None

    best: tuple[float, list[int]] | None = None
    tolerance = length * 0.025
    for first in candidates:
        for last in candidates:
            if last <= first:
                continue
            step = (last - first) / (count - 1)
            if not min_step <= step <= max_step:
                continue
            selected: list[int] = []
            error = 0.0
            for offset in range(count):
                target = first + step * offset
                nearest = min(candidates, key=lambda value: abs(value - target))
                distance = abs(nearest - target)
                if distance > tolerance or nearest in selected:
                    break
                selected.append(nearest)
                error += distance / step
            if len(selected) != count:
                continue
            strength = sum(min(scores[value], 80.0) / 80.0 for value in selected)
            objective = error - strength * 0.08
            if best is None or objective < best[0]:
                best = (objective, selected)
    return best[1] if best else None


def detect_judgement_rows_and_columns(image: Image.Image) -> tuple[list[float], list[int]] | None:
    rgb = image.convert("RGB")
    width, height = rgb.size
    pixels = rgb.load()

    label_rows: list[int] = []
    for y in range(height):
        score = 0
        for x in range(int(width * 0.02), int(width * 0.26), 2):
            r, g, b = pixels[x, y]
            brightness = (r + g + b) / 3
            if b >= 60 and r <= 95 and g <= 130 and b >= r + 16 and brightness <= 165:
                score += 1
        if score >= width * 0.035:
            label_rows.append(y)

    label_ranges = [
        row_range
        for row_range in cluster_indexes(label_rows, max_gap=6)
        if row_range[1] - row_range[0] >= height * 0.28
    ]
    if label_ranges:
        label_top, label_bottom = max(label_ranges, key=lambda row_range: row_range[1] - row_range[0])
        row_step = (label_bottom - label_top) / 5
        row_centers = [label_top + row_step * (index + 0.5) for index in range(5)]
    else:
        row_centers = []

    horizontal: list[int] = []
    for y in range(height):
        score = 0
        for x in range(int(width * 0.05), int(width * 0.94), 2):
            if is_judgement_grid_pixel(*pixels[x, y]):
                score += 1
        if score >= width * 0.10:
            horizontal.append(y)
    h_lines = [(start + end) / 2 for start, end in cluster_indexes(horizontal, max_gap=4) if end - start >= 2]
    h_lines = sorted(h_lines)

    # Dark grid lines survive JPEG recompression better than the blue color
    # mask. Resolve them before the color-based path can give up early.
    row_line_image = image.crop((0, 0, max(1, int(width * 0.85)), height))
    regular_row_boundaries = detect_regular_dark_lines(
        row_line_image,
        "horizontal",
        6,
    )
    if regular_row_boundaries:
        gaps = [right - left for left, right in itertools.pairwise(regular_row_boundaries)]
        median_gap = sorted(gaps)[len(gaps) // 2]
        if min(gaps) < median_gap * 0.72 or max(gaps) > median_gap * 1.28:
            # JPEG blocks can displace one horizontal line while the bottom
            # table edge remains clear. Rebuild the six boundaries from that
            # edge instead of prepending a false line above TAP.
            last_boundary = regular_row_boundaries[-1]
            if (
                height * 0.07 <= median_gap <= height * 0.18
                and last_boundary >= height * 0.72
                and last_boundary - median_gap * 5 >= 0
            ):
                regular_row_boundaries = [
                    int(round(last_boundary - median_gap * offset)) for offset in range(5, -1, -1)
                ]
            else:
                regular_row_boundaries = None
    if not regular_row_boundaries:
        partial_boundaries = detect_regular_dark_lines(
            row_line_image,
            "horizontal",
            5,
        )
        if partial_boundaries:
            gaps = sorted(right - left for left, right in itertools.pairwise(partial_boundaries))
            row_step = gaps[len(gaps) // 2]
            if gaps[0] >= row_step * 0.72 and gaps[-1] <= row_step * 1.28:
                if partial_boundaries[-1] >= height * 0.75:
                    inferred = partial_boundaries[0] - row_step
                    if inferred >= 0:
                        regular_row_boundaries = [inferred, *partial_boundaries]
                else:
                    inferred = partial_boundaries[-1] + row_step
                    if inferred < height:
                        regular_row_boundaries = [*partial_boundaries, inferred]

    if regular_row_boundaries:
        row_centers = [
            (regular_row_boundaries[index] + regular_row_boundaries[index + 1]) / 2 for index in range(5)
        ]
    elif not row_centers:
        h_lines = [line for line in h_lines if height * 0.08 <= line <= height * 0.96]
        if len(h_lines) < 6:
            return None

        best_lines: list[float] | None = None
        best_error: float | None = None
        for start in range(0, len(h_lines) - 5):
            candidate = h_lines[start : start + 6]
            gaps = [b - a for a, b in itertools.pairwise(candidate)]
            avg_gap = sum(gaps) / len(gaps)
            if avg_gap <= 0:
                continue
            error = sum(abs(gap - avg_gap) for gap in gaps) / avg_gap
            if best_error is None or error < best_error:
                best_error = error
                best_lines = candidate
        if not best_lines:
            return None
        row_centers = [(best_lines[index] + best_lines[index + 1]) / 2 for index in range(5)]

    # The full grid has one label column followed by five numeric columns.
    # Detect all seven boundaries, then discard the label column dynamically.
    full_column_bounds = detect_regular_dark_lines(image, "vertical", 7)
    numeric_column_bounds = detect_regular_dark_lines(image, "vertical", 6)

    def label_column_fill_ratio(left: int, right: int) -> float:
        sample_left = max(0, left + 6)
        sample_right = min(width, right - 6)
        sample_top = int(height * 0.20)
        sample_bottom = int(height * 0.92)
        sampled = 0
        label_pixels = 0
        for x in range(sample_left, sample_right, 4):
            for y in range(sample_top, sample_bottom, 4):
                sampled += 1
                r, g, b = pixels[x, y]
                brightness = (r + g + b) / 3
                if b >= 60 and r <= 95 and g <= 130 and b >= r + 16 and brightness <= 165:
                    label_pixels += 1
        return label_pixels / sampled if sampled else 0.0

    full_grid_has_label_column = bool(
        full_column_bounds
        and label_column_fill_ratio(
            full_column_bounds[0],
            full_column_bounds[1],
        )
        >= 0.35
    )
    full_grid_is_regular = False
    if full_column_bounds:
        full_gaps = [right - left for left, right in itertools.pairwise(full_column_bounds)]
        full_step = sorted(full_gaps)[len(full_gaps) // 2]
        full_grid_is_regular = min(full_gaps) >= full_step * 0.82 and max(full_gaps) <= full_step * 1.18
    numeric_prefix_with_label = None
    numeric_grid_is_regular = False
    if numeric_column_bounds:
        numeric_gaps = [right - left for left, right in itertools.pairwise(numeric_column_bounds)]
        numeric_step = sorted(numeric_gaps)[len(numeric_gaps) // 2]
        numeric_grid_is_regular = (
            min(numeric_gaps) >= numeric_step * 0.75 and max(numeric_gaps) <= numeric_step * 1.25
        )
        trailing_gaps = [right - left for left, right in itertools.pairwise(numeric_column_bounds)]
        if trailing_gaps:
            trailing_step = sorted(trailing_gaps)[len(trailing_gaps) // 2]
            if (
                numeric_column_bounds[0] < width * 0.22
                and width * 0.16 <= numeric_column_bounds[1] <= width * 0.36
                and label_column_fill_ratio(
                    numeric_column_bounds[0],
                    numeric_column_bounds[1],
                )
                >= 0.35
                and min(trailing_gaps) >= trailing_step * 0.82
                and max(trailing_gaps) <= trailing_step * 1.18
            ):
                numeric_prefix_with_label = [
                    *numeric_column_bounds[1:],
                    min(width, numeric_column_bounds[-1] + trailing_step),
                ]
    numeric_matches_full_grid = False
    if full_column_bounds and numeric_column_bounds:
        numeric_gaps = [right - left for left, right in itertools.pairwise(numeric_column_bounds)]
        numeric_step = sorted(numeric_gaps)[len(numeric_gaps) // 2]
        numeric_matches_full_grid = (
            min(numeric_gaps) >= numeric_step * 0.75
            and max(numeric_gaps) <= numeric_step * 1.25
            and all(
                abs(numeric - full) <= numeric_step * 0.08
                for numeric, full in zip(
                    numeric_column_bounds[:-1],
                    full_column_bounds[1:-1],
                    strict=False,
                )
            )
        )
    expanded_column_bounds = detect_regular_dark_lines(image, "vertical", 8)
    expanded_is_regular = False
    if expanded_column_bounds:
        expanded_gaps = [right - left for left, right in itertools.pairwise(expanded_column_bounds)]
        expanded_median = sorted(expanded_gaps)[len(expanded_gaps) // 2]
        expanded_is_regular = (
            min(expanded_gaps) >= expanded_median * 0.85 and max(expanded_gaps) <= expanded_median * 1.15
        )

    expanded_adds_leading_boundary = False
    if expanded_is_regular and full_column_bounds:
        expanded_step = sorted(expanded_gaps)[len(expanded_gaps) // 2]
        expanded_adds_leading_boundary = all(
            abs(current - expanded) <= expanded_step * 0.08
            for current, expanded in zip(
                full_column_bounds,
                expanded_column_bounds[1:],
                strict=False,
            )
        )

    if expanded_adds_leading_boundary:
        # The eight-line sequence includes the left table edge, the label
        # separator, five numeric columns, and one unrelated line beside the
        # table. Keep the separator through the numeric right edge.
        detected_columns = expanded_column_bounds[1:7]
    elif full_grid_is_regular and full_grid_has_label_column:
        detected_columns = full_column_bounds[1:]
    elif numeric_prefix_with_label:
        # JPEG artifacts often hide the far-right edge while preserving the
        # label edge, label separator, and first four numeric separators.
        # Drop the label edge and infer only the missing outer boundary.
        detected_columns = numeric_prefix_with_label
    elif numeric_matches_full_grid:
        # JPEG recompression may weaken the right table edge enough to confuse
        # its color score. Six regular lines aligned with the trailing lines of
        # the full seven-line grid are the five numeric columns directly.
        detected_columns = numeric_column_bounds
    elif numeric_grid_is_regular and not full_grid_has_label_column:
        detected_columns = numeric_column_bounds
    else:
        detected_columns = None
    if (
        detected_columns is None
        and not numeric_prefix_with_label
        and not full_grid_is_regular
        and not numeric_matches_full_grid
        and not expanded_adds_leading_boundary
        and full_column_bounds
        and full_grid_has_label_column
    ):
        rgb = image.convert("RGB")
        pixels = rgb.load()
        blue_scores = []
        for line_x in full_column_bounds:
            blue_scores.append(
                sum(
                    is_table_blue_pixel(*pixels[x, y])
                    for x in range(max(0, line_x - 5), min(width, line_x + 6))
                    for y in range(height)
                )
            )
        reference_scores = sorted(blue_scores[1:-1])
        reference_score = reference_scores[len(reference_scores) // 2]
        if blue_scores[-1] < reference_score * 0.45:
            detected_columns = full_column_bounds[:-1]
        else:
            detected_columns = full_column_bounds[1:]
    elif (
        detected_columns is None
        and not numeric_prefix_with_label
        and not full_grid_is_regular
        and not numeric_matches_full_grid
        and not expanded_adds_leading_boundary
    ):
        detected_columns = numeric_column_bounds
        if detected_columns and detected_columns[-1] < width * 0.90:
            gaps = sorted(right - left for left, right in itertools.pairwise(detected_columns))
            column_step = gaps[len(gaps) // 2]
            available = width - detected_columns[-1]
            if available >= column_step * 0.45:
                inferred = min(width, detected_columns[-1] + column_step)
                detected_columns = [*detected_columns[1:], inferred]
    if detected_columns:
        col_bounds = detected_columns
    else:
        table_left = int(width * 0.25)
        table_right = int(width * 0.94)
        step = (table_right - table_left) / 5
        col_bounds = [int(round(table_left + step * index)) for index in range(6)]
    return row_centers, col_bounds


def cropper_judgement_has_left_header(image: Image.Image) -> bool:
    """Return whether a cropper pose image still contains the row labels."""
    rgb = image.convert("RGB")
    width, height = rgb.size
    pixels = rgb.load()
    sampled = 0
    label_pixels = 0
    dark_label_pixels = 0
    for x in range(0, max(1, int(width * 0.20)), 3):
        for y in range(int(height * 0.10), int(height * 0.94), 3):
            sampled += 1
            r, g, b = pixels[x, y]
            brightness = (r + g + b) / 3
            if brightness <= 70:
                dark_label_pixels += 1
            if b >= 60 and r <= 95 and g <= 130 and b >= r + 16 and brightness <= 165:
                label_pixels += 1
    return bool(sampled and (label_pixels / sampled >= 0.45 or dark_label_pixels / sampled >= 0.45))


def cropper_judgement_has_top_header(
    image: Image.Image,
    output_dir: str | Path | None,
    engine: PaddleOcrEngine,
) -> bool:
    """Return whether the first of six cropper rows is the column header."""
    top_strip = image.crop((0, 0, image.width, max(1, int(image.height * 0.23))))
    prepared = prepare_ocr_image_data(top_strip, "sub_judgement_column")
    if output_dir is not None:
        output = Path(output_dir)
        output.mkdir(parents=True, exist_ok=True)
        top_strip.save(output / "top_header.png")
        prepared.save(output / "top_header_ocr.png")

    header_labels = {"CRITICAL", "PERFECT", "GREAT", "GOOD", "MISS"}
    return any(
        normalize_label_text(str(item.get("text", ""))) in header_labels for item in engine.read(prepared)
    )


def detect_cropper_numeric_row_centers(
    image: Image.Image,
    col_bounds: list[int],
) -> list[float] | None:
    """Fit numeric row centers from the blue grid in at least two columns."""
    detected = []
    for index in range(5):
        boundaries = detect_local_judgement_row_boundaries(
            image,
            col_bounds[index],
            col_bounds[index + 1],
        )
        if boundaries is not None:
            detected.append(
                (
                    (col_bounds[index] + col_bounds[index + 1]) / 2,
                    boundaries,
                )
            )
    if len(detected) < 2:
        return None

    steps = [sorted(right - left for left, right in itertools.pairwise(bounds))[2] for _, bounds in detected]
    median_step = sorted(steps)[len(steps) // 2]
    if median_step <= 0 or any(step < median_step * 0.78 or step > median_step * 1.22 for step in steps):
        return None

    target_x = image.width / 2
    fitted = []
    for row_index in range(5):
        points = [(x, (bounds[row_index] + bounds[row_index + 1]) / 2) for x, bounds in detected]
        mean_x = sum(x for x, _ in points) / len(points)
        mean_y = sum(y for _, y in points) / len(points)
        denominator = sum((x - mean_x) ** 2 for x, _ in points)
        slope = sum((x - mean_x) * (y - mean_y) for x, y in points) / denominator if denominator else 0.0
        fitted.append(mean_y + slope * (target_x - mean_x))
    return fitted


def recognize_judgement_row_centers(
    image: Image.Image,
    col_bounds: list[int],
    fallback_centers: list[float],
    output_dir: str | Path | None,
    engine: PaddleOcrEngine,
) -> list[float]:
    row_names = ("TAP", "HOLD", "SLIDE", "TOUCH", "BREAK")
    gaps = [right - left for left, right in itertools.pairwise(fallback_centers)]
    fallback_step = sum(gaps) / len(gaps) if gaps else image.height / 7
    column_widths = [right - left for left, right in itertools.pairwise(col_bounds)]
    column_width = sum(column_widths) / len(column_widths)
    left = max(0, int(round(col_bounds[0] - column_width * 1.30)))
    right = max(left + 1, col_bounds[0] - max(5, int(image.width * 0.004)))
    top = max(0, int(round(fallback_centers[0] - fallback_step * 0.72)))
    bottom = min(image.height, int(round(fallback_centers[-1] + fallback_step * 0.72)))
    if right <= left or bottom <= top:
        return fallback_centers

    label_image = image.crop((left, top, right, bottom))
    prepared = prepare_ocr_image_data(label_image, "sub_judgement_column")
    if output_dir is not None:
        output = Path(output_dir)
        output.mkdir(parents=True, exist_ok=True)
        label_image.save(output / "row_labels.png")
        prepared.save(output / "row_labels_ocr.png")

    anchors: list[tuple[int, float]] = []
    for item in engine.read(prepared):
        label = normalize_label_text(str(item.get("text", "")))
        center = item_center(item)
        if center is None:
            continue
        for index, expected in enumerate(row_names):
            if label == expected:
                anchors.append((index, top + center[1] / 3))
                break
    if not anchors:
        return fallback_centers

    step_candidates = [
        (right_anchor - left_anchor) / (right_index - left_index)
        for left_pos, (left_index, left_anchor) in enumerate(anchors)
        for right_index, right_anchor in anchors[left_pos + 1 :]
        if right_index > left_index and right_anchor > left_anchor
    ]
    if step_candidates:
        ordered_steps = sorted(step_candidates)
        fitted_step = ordered_steps[len(ordered_steps) // 2]
    else:
        fitted_step = fallback_step
    if not image.height * 0.05 <= fitted_step <= image.height * 0.20:
        fitted_step = fallback_step

    intercepts = sorted(center - index * fitted_step for index, center in anchors)
    intercept = intercepts[len(intercepts) // 2]
    fitted = [intercept + index * fitted_step for index in range(5)]
    if any(center < 0 or center >= image.height for center in fitted[:4]):
        return fallback_centers
    return fitted


def detect_local_judgement_row_boundaries(
    image: Image.Image,
    left: int,
    right: int,
) -> list[float] | None:
    """Find the six numeric-row boundaries inside one perspective column."""
    rgb = image.convert("RGB")
    pixels = rgb.load()
    sample_left = max(0, left + max(6, int((right - left) * 0.05)))
    sample_right = min(image.width, right - max(6, int((right - left) * 0.05)))
    sample_x = range(sample_left, sample_right, 3)
    sample_count = len(sample_x)
    if sample_count < 8:
        return None

    row_scores = [sum(is_judgement_grid_pixel(*pixels[x, y]) for x in sample_x) for y in range(image.height)]
    minimum_score = max(4, int(sample_count * 0.10))
    ranges = cluster_indexes(
        [y for y, score in enumerate(row_scores) if score >= minimum_score],
        max_gap=5,
    )
    candidates: list[tuple[float, float]] = []
    for start, end in ranges:
        if end - start < 4:
            continue
        weights = row_scores[start : end + 1]
        total_weight = sum(weights)
        center = (
            sum((start + offset) * weight for offset, weight in enumerate(weights)) / total_weight
            if total_weight
            else (start + end) / 2
        )
        candidates.append((center, max(weights) / sample_count))

    if len(candidates) < 6:
        return None

    best: tuple[float, list[float]] | None = None
    height = image.height
    for first_index, (first, _) in enumerate(candidates):
        for last, _ in candidates[first_index + 5 :]:
            step = (last - first) / 5
            if not height * 0.08 <= step <= height * 0.18:
                continue
            selected: list[float] = []
            error = 0.0
            strength = 0.0
            for offset in range(6):
                target = first + step * offset
                center, score = min(candidates, key=lambda item: abs(item[0] - target))
                distance = abs(center - target)
                if distance > step * 0.24 or center in selected:
                    break
                selected.append(center)
                error += distance / step
                strength += min(score, 1.0)
            if len(selected) != 6:
                continue
            objective = error - strength * 0.025
            if best is None or objective < best[0]:
                best = (objective, selected)
    if best is None:
        return None
    selected = best[1]
    gaps = sorted(right - left for left, right in itertools.pairwise(selected))
    fitted_step = gaps[len(gaps) // 2]
    intercepts = sorted(center - index * fitted_step for index, center in enumerate(selected))
    intercept = intercepts[len(intercepts) // 2]
    fitted = [intercept + index * fitted_step for index in range(6)]
    if fitted[0] < 0 or fitted[-1] > image.height + fitted_step * 0.10:
        return None
    return fitted


def rectify_judgement_numeric_grid(
    image: Image.Image,
    col_bounds: list[int],
) -> Image.Image | None:
    """Rectify the perspective numeric grid before slicing its 25 cells."""
    detected = []
    for index in range(5):
        boundaries = detect_local_judgement_row_boundaries(
            image,
            col_bounds[index],
            col_bounds[index + 1],
        )
        if boundaries:
            detected.append(
                (
                    (col_bounds[index] + col_bounds[index + 1]) / 2,
                    boundaries,
                )
            )

    def regression_y(
        points: list[tuple[float, list[float]]],
        boundary_index: int,
        target_x: float,
    ) -> float:
        values = [(x, bounds[boundary_index]) for x, bounds in points]
        mean_x = sum(x for x, _ in values) / len(values)
        mean_y = sum(y for _, y in values) / len(values)
        denominator = sum((x - mean_x) ** 2 for x, _ in values)
        slope = sum((x - mean_x) * (y - mean_y) for x, y in values) / denominator if denominator else 0.0
        return mean_y + slope * (target_x - mean_x)

    # A damaged JPEG can make one column detect the previous or next row while
    # preserving the row spacing. Repair only that explicit whole-row offset;
    # leave the normal perspective tolerances unchanged for every other image.
    if len(detected) >= 4:
        baseline_candidates = []
        for candidate in itertools.combinations(detected, 3):
            candidate = list(candidate)
            if not local_judgement_boundaries_are_consistent(candidate):
                continue
            residual = (
                sum(
                    abs(value - regression_y(candidate, boundary_index, x))
                    for x, boundaries in candidate
                    for boundary_index, value in enumerate(boundaries)
                )
                / 18
            )
            baseline_candidates.append((residual, candidate))
        if baseline_candidates:
            _, baseline = min(baseline_candidates, key=lambda item: item[0])
            baseline_x = {x for x, _ in baseline}
            baseline_steps = [
                sorted(right - left for left, right in itertools.pairwise(bounds))[2]
                for _, bounds in baseline
            ]
            baseline_step = sorted(baseline_steps)[len(baseline_steps) // 2]
            normalized = []
            for x, bounds in detected:
                if x in baseline_x:
                    normalized.append((x, bounds))
                    continue
                gaps = sorted(right - left for left, right in itertools.pairwise(bounds))
                local_step = gaps[len(gaps) // 2]
                shifted_candidates = []
                for row_shift in range(-2, 3):
                    shifted = [value + row_shift * local_step for value in bounds]
                    residual = (
                        sum(abs(shifted[index] - regression_y(baseline, index, x)) for index in range(6)) / 6
                    )
                    shifted_candidates.append((residual, abs(row_shift), row_shift, shifted))
                unshifted_residual = next(
                    residual for residual, _, row_shift, _ in shifted_candidates if row_shift == 0
                )
                residual, _, row_shift, shifted = min(shifted_candidates)
                if (
                    row_shift
                    and unshifted_residual >= baseline_step * 0.55
                    and residual <= baseline_step * 0.18
                    and unshifted_residual - residual >= baseline_step * 0.45
                ):
                    normalized.append((x, shifted))
                else:
                    normalized.append((x, bounds))
            detected = normalized

    all_detected = detected
    consistent_detected = None
    for count in range(len(detected), 2, -1):
        for candidate in itertools.combinations(detected, count):
            if local_judgement_boundaries_are_consistent(list(candidate)):
                consistent_detected = list(candidate)
                break
        if consistent_detected is not None:
            break
    if consistent_detected is None:
        return None
    detected = consistent_detected

    selected_x = {x for x, _ in detected}
    baseline_steps = [
        sorted(right - left for left, right in itertools.pairwise(bounds))[2] for _, bounds in detected
    ]
    baseline_step = sorted(baseline_steps)[len(baseline_steps) // 2]
    for x, bounds in all_detected:
        if x in selected_x:
            continue
        gaps = sorted(right - left for left, right in itertools.pairwise(bounds))
        local_step = gaps[len(gaps) // 2]
        shifted_candidates = []
        for row_shift in range(-2, 3):
            shifted = [value + row_shift * local_step for value in bounds]
            residual = sum(abs(shifted[index] - regression_y(detected, index, x)) for index in range(6)) / 6
            shifted_candidates.append((residual, abs(row_shift), shifted))
        residual, _, shifted = min(shifted_candidates)
        candidate = [*detected, (x, shifted)]
        if residual <= baseline_step * 0.18 and local_judgement_boundaries_are_consistent(candidate):
            detected = candidate
            selected_x.add(x)
    detected.sort(key=lambda item: item[0])

    def fitted_y(boundary_index: int, target_x: float) -> float:
        if target_x <= detected[0][0]:
            left, right = detected[0], detected[1]
        elif target_x >= detected[-1][0]:
            left, right = detected[-2], detected[-1]
        else:
            left, right = next(
                (left, right)
                for left, right in itertools.pairwise(detected)
                if left[0] <= target_x <= right[0]
            )
        left_x, left_bounds = left
        right_x, right_bounds = right
        ratio = (target_x - left_x) / (right_x - left_x)
        return (
            left_bounds[boundary_index] + (right_bounds[boundary_index] - left_bounds[boundary_index]) * ratio
        )

    left = float(col_bounds[0])
    right = float(col_bounds[-1])
    top_left = fitted_y(0, left)
    top_right = fitted_y(0, right)
    bottom_left = fitted_y(5, left)
    bottom_right = fitted_y(5, right)
    left_height = bottom_left - top_left
    right_height = bottom_right - top_right
    if (
        right <= left
        or min(left_height, right_height) < image.height * 0.40
        or max(left_height, right_height) > image.height * 0.90
    ):
        return None

    output_width = max(500, int(round(right - left)))
    output_height = max(240, int(round((left_height + right_height) / 2)))
    mesh = []
    for column_index in range(5):
        source_left = float(col_bounds[column_index])
        source_right = float(col_bounds[column_index + 1])
        destination_left = int(round(output_width * column_index / 5))
        destination_right = int(round(output_width * (column_index + 1) / 5))
        for row_index in range(5):
            destination_top = int(round(output_height * row_index / 5))
            destination_bottom = int(round(output_height * (row_index + 1) / 5))
            source_top_left = fitted_y(row_index, source_left)
            source_top_right = fitted_y(row_index, source_right)
            source_bottom_left = fitted_y(row_index + 1, source_left)
            source_bottom_right = fitted_y(row_index + 1, source_right)
            mesh.append(
                (
                    (
                        destination_left,
                        destination_top,
                        destination_right,
                        destination_bottom,
                    ),
                    (
                        source_left,
                        source_top_left,
                        source_left,
                        source_bottom_left,
                        source_right,
                        source_bottom_right,
                        source_right,
                        source_top_right,
                    ),
                )
            )
    return image.transform(
        (output_width, output_height),
        Image.Transform.MESH,
        mesh,
        resample=Image.Resampling.BICUBIC,
    )


def local_judgement_boundaries_are_consistent(
    detected: list[tuple[float, list[float]]],
) -> bool:
    """Reject columns that describe different row grids after JPEG damage."""
    if len(detected) < 3:
        return False

    column_steps = []
    for _, boundaries in detected:
        if len(boundaries) != 6:
            return False
        gaps = sorted(right - left for left, right in itertools.pairwise(boundaries))
        column_steps.append(gaps[len(gaps) // 2])
    median_step = sorted(column_steps)[len(column_steps) // 2]
    if median_step <= 0 or any(
        step < median_step * 0.76 or step > median_step * 1.24 for step in column_steps
    ):
        return False

    for boundary_index in range(6):
        points = [(x, boundaries[boundary_index]) for x, boundaries in detected]
        mean_x = sum(x for x, _ in points) / len(points)
        mean_y = sum(y for _, y in points) / len(points)
        denominator = sum((x - mean_x) ** 2 for x, _ in points)
        slope = sum((x - mean_x) * (y - mean_y) for x, y in points) / denominator if denominator else 0.0
        if any(abs(y - (mean_y + slope * (x - mean_x))) > median_step * 0.34 for x, y in points):
            return False
    return True
