"""Read judgement cells, retrying uncertain columns when needed."""

from __future__ import annotations

import itertools
from pathlib import Path
from typing import Iterable

from PIL import Image, ImageOps

from modules.score_recognition.judgement_grid import (
    FIXED_TABLE_LAYOUT_HINTS,
    cropper_judgement_has_left_header,
    cropper_judgement_has_top_header,
    detect_cropper_numeric_row_centers,
    detect_judgement_rows_and_columns,
    detect_local_judgement_row_boundaries,
    local_judgement_boundaries_are_consistent,
    recognize_judgement_row_centers,
    rectify_judgement_numeric_grid,
)
from modules.score_recognition.ocr_engine import (
    SUB_JUDGEMENT_COLUMN_OCR_SCALE,
    PaddleOcrEngine,
    enhance_judgement_color_contrast,
    prepare_ocr_image_data,
)
from modules.score_recognition.ocr_text import item_center, normalize_text, parse_column_int
from shared.score_rules import JUDGEMENT_ROWS as JUDGEMENT_ROW_NAMES
from shared.score_rules import JUDGEMENT_VALUES as JUDGEMENT_VALUE_NAMES

FULL_TABLE_MIN_CONFIDENCE = 0.75


def recognize_judgement_cells_direct(
    image: Image.Image,
    row_centers: list[float],
    col_bounds: list[int],
    row_gap: float,
    output_dir: str | Path | None,
    engine: PaddleOcrEngine,
) -> dict[str, dict[str, int]] | None:
    row_names = JUDGEMENT_ROW_NAMES
    column_names = JUDGEMENT_VALUE_NAMES
    output = Path(output_dir) if output_dir is not None else None
    if output is not None:
        output.mkdir(parents=True, exist_ok=True)

    crops: list[Image.Image] = []
    slots: list[tuple[str, str]] = []
    local_row_boundaries = [
        detect_local_judgement_row_boundaries(
            image,
            col_bounds[index],
            col_bounds[index + 1],
        )
        for index in range(len(column_names))
    ]
    detected_local_boundaries = [
        (
            (col_bounds[index] + col_bounds[index + 1]) / 2,
            boundaries,
        )
        for index, boundaries in enumerate(local_row_boundaries)
        if boundaries is not None
    ]
    if any(
        boundaries is None for boundaries in local_row_boundaries
    ) or not local_judgement_boundaries_are_consistent(detected_local_boundaries):
        # Mixing locally detected rows with global rows shifts individual
        # columns when glare hides only part of the grid. Perspective
        # correction is useful only when all five columns describe one table.
        local_row_boundaries = [None] * len(column_names)
    for row_index, (row_name, center_y) in enumerate(zip(row_names, row_centers, strict=False)):
        for index, column_name in enumerate(column_names):
            boundaries = local_row_boundaries[index]
            if boundaries:
                local_top = boundaries[row_index]
                local_bottom = boundaries[row_index + 1]
                local_height = local_bottom - local_top
                cell_top = max(0, int(round(local_top + local_height * 0.12)))
                cell_bottom = min(
                    image.height,
                    int(round(local_bottom - local_height * 0.12)),
                )
            else:
                cell_top = max(0, int(round(center_y - row_gap * 0.40)))
                cell_bottom = min(image.height, int(round(center_y + row_gap * 0.40)))
            cell_width = col_bounds[index + 1] - col_bounds[index]
            pad_x = max(8, int(cell_width * 0.16))
            cell_left = max(0, col_bounds[index] + pad_x)
            cell_right = min(image.width, col_bounds[index + 1] - pad_x)
            if cell_right <= cell_left or cell_bottom <= cell_top:
                return None
            cell = image.crop((cell_left, cell_top, cell_right, cell_bottom))
            crops.append(cell)
            slots.append((row_name, column_name))
            if output is not None:
                cell.save(output / f"direct_{row_name}_{column_name}.png")

    items = engine.read_cropped_lines(crops)
    if items is None:
        return None

    result: dict[str, dict[str, int]] = {row_name: {} for row_name in row_names}
    direct_scores: dict[tuple[str, str], float] = {}
    for (row_name, column_name), item in zip(slots, items, strict=False):
        value = parse_column_int(str(item.get("text", "")))
        score = float(item.get("score", 0.0))
        if value is not None and (
            score >= 0.90
            or (column_name in {"critical_perfect", "perfect", "great"} and value >= 10 and score >= 0.65)
            or (column_name in {"critical_perfect", "perfect"} and 2 <= value <= 9 and score >= 0.60)
            or (value == 1 and score >= 0.60)
            or (value == 0 and score >= 0.80)
        ):
            result[row_name][column_name] = value
            direct_scores[(row_name, column_name)] = score

    secondary_images: list[Image.Image] = []
    secondary_slots: list[tuple[str, str, str]] = []
    for index, (row_name, column_name) in enumerate(slots):
        existing_value = result[row_name].get(column_name)
        crop = crops[index]
        if column_name in {"critical_perfect", "perfect"}:
            if existing_value == 0 or (
                existing_value is not None
                and (crop.height >= 80 or direct_scores.get((row_name, column_name), 0.0) >= 0.90)
            ):
                continue
            secondary_images.append(ImageOps.autocontrast(crop.getchannel("B"), cutoff=1).convert("RGB"))
            secondary_slots.append(
                (
                    row_name,
                    column_name,
                    "lowres_blue" if existing_value is not None else "blue",
                )
            )
            if crop.height < 80:
                for left_ratio in (0.0, 0.15):
                    red_crop = crop.crop(
                        (
                            int(crop.width * left_ratio),
                            0,
                            crop.width,
                            max(1, int(crop.height * 0.90)),
                        )
                    ).getchannel("R")
                    secondary_images.append(ImageOps.autocontrast(red_crop, cutoff=1).convert("RGB"))
                    secondary_slots.append((row_name, column_name, "small_red"))
            continue
        if column_name == "great":
            if existing_value is not None:
                continue
            secondary_images.append(
                crop.crop(
                    (
                        int(crop.width * 0.12),
                        0,
                        crop.width,
                        max(1, int(crop.height * 0.80)),
                    )
                )
            )
            secondary_slots.append((row_name, column_name, "tight"))
            secondary_images.append(enhance_judgement_color_contrast(crop))
            secondary_slots.append((row_name, column_name, "color_boost"))
            great_height_ratio = 0.84 if crop.height < 80 else 0.80
            for left_ratio in (0.0, 0.15):
                blue_crop = crop.crop(
                    (
                        int(crop.width * left_ratio),
                        0,
                        crop.width,
                        max(1, int(crop.height * great_height_ratio)),
                    )
                ).getchannel("B")
                secondary_images.append(ImageOps.autocontrast(blue_crop, cutoff=1).convert("RGB"))
                secondary_slots.append((row_name, column_name, "great_blue"))
            continue
        if column_name not in {"good", "miss"}:
            continue
        if existing_value not in {None, 0}:
            continue

        grayscale = ImageOps.grayscale(crop)
        histogram = grayscale.histogram()
        pixel_count = sum(histogram)
        intensity_sum = sum(value * count for value, count in enumerate(histogram))
        background_count = 0
        background_sum = 0
        best_variance = -1.0
        otsu_threshold = 110
        for threshold, count in enumerate(histogram):
            background_count += count
            background_sum += threshold * count
            foreground_count = pixel_count - background_count
            if not background_count or not foreground_count:
                continue
            background_mean = background_sum / background_count
            foreground_mean = (intensity_sum - background_sum) / foreground_count
            variance = background_count * foreground_count * (background_mean - foreground_mean) ** 2
            if variance > best_variance:
                best_variance = variance
                otsu_threshold = threshold
        threshold_base = max(80, min(140, otsu_threshold))
        threshold = max(
            40,
            threshold_base - 20 if otsu_threshold > 160 else threshold_base,
        )
        secondary_images.extend(
            [
                grayscale.point(lambda pixel, limit=threshold: 255 if pixel > limit else 0).convert("RGB"),
                ImageOps.autocontrast(grayscale, cutoff=1).convert("RGB"),
                ImageOps.autocontrast(crop.getchannel("B"), cutoff=1).convert("RGB"),
                enhance_judgement_color_contrast(crop),
            ]
        )
        secondary_slots.extend(
            [
                (row_name, column_name, "threshold"),
                (row_name, column_name, "digit_gray"),
                (row_name, column_name, "digit_blue"),
                (row_name, column_name, "color_boost"),
            ]
        )

    secondary_items = engine.read_cropped_lines(secondary_images) if secondary_images else []
    candidates: dict[tuple[str, str], list[tuple[int, float, str]]] = {}
    reliable_zeroes: set[tuple[str, str]] = set()
    if secondary_items is not None:
        for (row_name, column_name, mode), item in zip(secondary_slots, secondary_items, strict=False):
            value = parse_column_int(str(item.get("text", "")))
            score = float(item.get("score", 0.0))
            if (
                value is None
                and mode == "great_blue"
                and normalize_text(str(item.get("text", ""))).upper() == "T"
            ):
                value = 1
            if value == 0 and mode in {"digit_gray", "digit_blue"} and score >= 0.80:
                reliable_zeroes.add((row_name, column_name))
            if value is None or value <= 0:
                continue
            candidates.setdefault((row_name, column_name), []).append(
                (
                    value,
                    score,
                    mode,
                )
            )

    for (row_name, column_name), values in candidates.items():
        if (row_name, column_name) in reliable_zeroes:
            result[row_name][column_name] = 0
            continue
        blue_candidates = [
            (value, score) for value, score, mode in values if mode == "blue" and score >= 0.48
        ]
        if blue_candidates:
            result[row_name][column_name] = max(
                blue_candidates,
                key=lambda candidate: candidate[1],
            )[0]
            continue

        lowres_blue_candidates = [
            (value, score) for value, score, mode in values if mode == "lowres_blue" and score >= 0.78
        ]
        if lowres_blue_candidates:
            result[row_name][column_name] = max(
                lowres_blue_candidates,
                key=lambda candidate: candidate[1],
            )[0]
            continue

        small_red_groups: dict[int, list[float]] = {}
        for value, score, mode in values:
            if mode == "small_red" and score >= 0.55:
                small_red_groups.setdefault(value, []).append(score)
        agreed_small_red = [(value, scores) for value, scores in small_red_groups.items() if len(scores) >= 2]
        if agreed_small_red:
            result[row_name][column_name] = max(
                agreed_small_red,
                key=lambda candidate: (len(candidate[1]), max(candidate[1])),
            )[0]
            continue

        tight_candidates = [
            (value, score) for value, score, mode in values if mode == "tight" and score >= 0.48
        ]
        if tight_candidates:
            result[row_name][column_name] = max(
                tight_candidates,
                key=lambda candidate: candidate[1],
            )[0]
            continue

        color_boost_candidates = [
            (value, score) for value, score, mode in values if mode == "color_boost" and score >= 0.58
        ]
        if color_boost_candidates:
            result[row_name][column_name] = max(
                color_boost_candidates,
                key=lambda candidate: candidate[1],
            )[0]
            continue

        great_blue_groups: dict[int, list[float]] = {}
        for value, score, mode in values:
            if mode == "great_blue" and score >= 0.25:
                great_blue_groups.setdefault(value, []).append(score)
        agreed_great = [(value, scores) for value, scores in great_blue_groups.items() if len(scores) >= 2]
        if agreed_great:
            result[row_name][column_name] = max(
                agreed_great,
                key=lambda candidate: (len(candidate[1]), max(candidate[1])),
            )[0]
            continue

        isolated_digit_candidates = [
            (value, score)
            for value, score, mode in values
            if mode in {"digit_gray", "digit_blue"} and score >= 0.60
        ]
        if isolated_digit_candidates:
            result[row_name][column_name] = max(
                isolated_digit_candidates,
                key=lambda candidate: candidate[1],
            )[0]
            continue

        grouped: dict[int, list[float]] = {}
        for value, score, mode in values:
            if mode == "threshold" and score >= 0.50:
                grouped.setdefault(value, []).append(score)
        if not grouped:
            continue
        value, scores = max(
            grouped.items(),
            key=lambda item: (len(item[1]), max(item[1])),
        )
        if max(scores) >= 0.52:
            result[row_name][column_name] = value

    return {row_name: values for row_name, values in result.items() if values} or None


def recognize_judgement_cells_raw(
    image: Image.Image,
    row_centers: list[float],
    col_bounds: list[int],
    row_gap: float,
    engine: PaddleOcrEngine,
    *,
    samples=None,
) -> tuple[dict[str, dict[str, int]], dict[str, dict[str, float]]] | None:
    """Recognize isolated numeric cells without enhancement or value repair."""
    row_names = JUDGEMENT_ROW_NAMES
    column_names = JUDGEMENT_VALUE_NAMES
    crops: list[Image.Image] = []
    slots: list[tuple[str, str]] = []
    for row_name, center_y in zip(row_names, row_centers, strict=False):
        cell_top = max(0, int(round(center_y - row_gap * 0.40)))
        cell_bottom = min(image.height, int(round(center_y + row_gap * 0.40)))
        for index, column_name in enumerate(column_names):
            cell_width = col_bounds[index + 1] - col_bounds[index]
            pad_x = max(8, int(cell_width * 0.16))
            cell_left = max(0, col_bounds[index] + pad_x)
            cell_right = min(image.width, col_bounds[index + 1] - pad_x)
            if cell_right <= cell_left or cell_bottom <= cell_top:
                return None
            crops.append(image.crop((cell_left, cell_top, cell_right, cell_bottom)))
            slots.append((row_name, column_name))

    return _recognize_cell_batch(crops, slots, engine, samples=samples)


def _recognize_cell_batch(
    crops: list[Image.Image],
    slots: list[tuple[str, str]],
    engine: PaddleOcrEngine,
    *,
    pose_cells: bool = False,
    samples=None,
) -> tuple[dict[str, dict[str, int]], dict[str, dict[str, float]]] | None:
    """Use the resident Paddle recognizer once for the known cell bounds."""
    if not crops:
        return None
    items = engine.read_digit_cells(crops) if pose_cells else engine.read_cropped_lines(crops)
    if samples is not None:
        # Keep the first independent read, before thresholding, retries or chart corrections.
        from base64 import b64encode
        from io import BytesIO

        for i, ((row, column), crop) in enumerate(zip(slots, crops, strict=True)):
            item = items[i] if items and len(items) == len(slots) else {}
            with BytesIO() as buffer:
                crop.save(buffer, format="PNG", exif=b"", icc_profile=None)
                samples.append(dict(
                    row=row, column=column, image=b64encode(buffer.getvalue()).decode("ascii"),
                    text=str(item.get("text") or "")[:12], confidence=float(item.get("score") or 0),
                ))
    if items is None:
        return None

    result: dict[str, dict[str, int]] = {}
    confidences: dict[str, dict[str, float]] = {}
    for (row_name, column_name), item in zip(slots, items, strict=False):
        value = parse_column_int(str(item.get("text", "")))
        score = float(item.get("score", 0.0) or 0.0)
        if value is None or score < 0.90:
            continue
        result.setdefault(row_name, {})[column_name] = value
        confidences.setdefault(row_name, {})[column_name] = score
    return result, confidences


def recognize_pose_cells(
    cells: dict[tuple[str, str], Image.Image],
    engine: PaddleOcrEngine,
    samples=None,
) -> tuple[dict, dict]:
    """Use the digit model for the raw grid and for uncertain-cell retries."""
    batch = _recognize_cell_batch(list(cells.values()), list(cells), engine, pose_cells=True, samples=samples)
    if not batch:
        return {}, {}
    values, scores = batch
    retry = {}
    for (row, column), cell in cells.items():
        if column in values.get(row, {}):
            continue
        if column == "good":
            # On green counts, suppress neutral glare by isolating green chroma.
            import numpy as np

            r, g, b = np.asarray(cell, dtype=np.float32).transpose(2, 0, 1)
            ink = np.clip((g - (r + b) / 2) * 3, 0, 255)
            if ink.max() >= 60:
                retry[row, column] = Image.fromarray(255 - ink.astype(np.uint8)).convert("RGB")
                continue
        retry[row, column] = ImageOps.autocontrast(cell.getchannel("B"), cutoff=1).convert("RGB")
    if retry:
        extra = _recognize_cell_batch(list(retry.values()), list(retry), engine, pose_cells=True)
        if extra:
            for row, counts in extra[0].items():
                values.setdefault(row, {}).update(counts)
                scores.setdefault(row, {}).update(extra[1][row])
    return values, scores


def recognize_judgement_from_table(
    table_image_source: str | Path | Image.Image,
    engine: PaddleOcrEngine,
    layout_hint: str | None = None,
    confidence_out: dict[str, dict[str, float]] | None = None,
) -> dict[str, dict[str, int]] | None:
    """Map one ordinary OCR pass over the full table onto its known 5x5 grid."""
    if isinstance(table_image_source, Image.Image):
        image = table_image_source.convert("RGB")
    else:
        with Image.open(table_image_source) as source:
            image = source.convert("RGB")
    width, height = image.size

    if layout_hint == "dxnet":
        row_centers = [height * ratio for ratio in (0.269, 0.431, 0.592, 0.756, 0.919)]
        col_bounds = [width * ratio for ratio in (0.173, 0.340, 0.504, 0.671, 0.830, 0.997)]
    elif layout_hint == "cropper_pt_pose_warp":
        layout = detect_judgement_rows_and_columns(image)
        has_left_header = cropper_judgement_has_left_header(image)
        col_bounds = [
            width * ratio
            for ratio in (
                (0.184, 0.348, 0.513, 0.677, 0.842, 0.997)
                if has_left_header
                else (0.0, 0.2, 0.4, 0.6, 0.8, 1.0)
            )
        ]
        if layout:
            row_centers, detected_col_bounds = layout
            if not has_left_header or detected_col_bounds[0] <= width * 0.22:
                col_bounds = detected_col_bounds
        else:
            row_centers = None
        if row_centers and row_centers[0] < height * 0.20:
            gaps = [b - a for a, b in itertools.pairwise(row_centers)]
            row_gap = sum(gaps) / len(gaps) if gaps else height / 7
            shifted = row_centers[1:] + [row_centers[-1] + row_gap]
            if shifted[-1] <= height * 0.98:
                row_centers = shifted
        if not row_centers:
            row_centers = detect_cropper_numeric_row_centers(
                image,
                [int(round(value)) for value in col_bounds],
            )
        if not row_centers:
            # The warped crop normally contains only the five data rows. If a
            # header is present, blue-grid detection above supplies its layout.
            row_centers = [height * (index + 0.5) / 5 for index in range(5)]
    else:
        layout = detect_judgement_rows_and_columns(image)
        if layout:
            row_centers, col_bounds = layout
        else:
            row_centers = [height * (0.259 + index * 0.1205) for index in range(5)]
            col_bounds = [width * ratio for ratio in (0.281, 0.410, 0.535, 0.659, 0.783, 0.906)]

    prepared = prepare_ocr_image_data(image, "sub_judgement_table")
    scale_x = prepared.width / width
    scale_y = prepared.height / height
    row_names = JUDGEMENT_ROW_NAMES
    column_names = JUDGEMENT_VALUE_NAMES
    row_gap = sum(b - a for a, b in itertools.pairwise(row_centers)) / 4
    result: dict[str, dict[str, int]] = {row_name: {} for row_name in row_names}
    confidences: dict[str, dict[str, float]] = {row_name: {} for row_name in row_names}

    for item in engine.read(prepared):
        value = parse_column_int(str(item.get("text", "")))
        center = item_center(item)
        if value is None or center is None:
            continue
        x = center[0] / scale_x
        y = center[1] / scale_y
        row_index = min(range(5), key=lambda index: abs(row_centers[index] - y))
        if abs(row_centers[row_index] - y) > row_gap * 0.55:
            continue
        column_index = next(
            (index for index in range(5) if col_bounds[index] <= x <= col_bounds[index + 1]), None
        )
        if column_index is None:
            continue
        try:
            score = float(item.get("score", 0.0) or 0.0)
        except (TypeError, ValueError):
            score = 0.0
        row_name = row_names[row_index]
        column_name = column_names[column_index]
        if score < confidences[row_name].get(column_name, -1.0):
            continue
        result[row_name][column_name] = value
        confidences[row_name][column_name] = score

    result = {row: values for row, values in result.items() if values}
    if confidence_out is not None:
        confidence_out.clear()
        confidence_out.update({row: confidences[row] for row in result})
    return result or None


def _table_layout(image, engine, layout_hint, output_dir):
    width, height = image.size
    prefer_isolated_cells = False
    if layout_hint == "dxnet":
        row_centers = [height * ratio for ratio in (0.269, 0.431, 0.592, 0.756, 0.919)]
        col_bounds = [int(round(width * ratio)) for ratio in (0.173, 0.340, 0.504, 0.671, 0.830, 0.997)]
        detect_row_labels = False
    elif layout_hint == "cropper_pt_pose_warp":
        layout = detect_judgement_rows_and_columns(image)
        has_left_header = cropper_judgement_has_left_header(image)
        prefer_isolated_cells = True
        if has_left_header:
            col_bounds = [int(round(width * ratio)) for ratio in (0.184, 0.348, 0.513, 0.677, 0.842, 0.997)]
        else:
            col_bounds = [int(round(width * index / 5)) for index in range(6)]
        if layout:
            row_centers, detected_col_bounds = layout
            if not has_left_header or detected_col_bounds[0] <= width * 0.22:
                col_bounds = detected_col_bounds
            if row_centers and row_centers[0] < height * 0.20:
                gaps = [b - a for a, b in itertools.pairwise(row_centers)]
                row_gap = sum(gaps) / len(gaps) if gaps else height / 7
                shifted_centers = row_centers[1:] + [row_centers[-1] + row_gap]
                if shifted_centers[-1] <= height * 0.98:
                    row_centers = shifted_centers
        else:
            row_centers = detect_cropper_numeric_row_centers(image, col_bounds)
            if row_centers is None:
                has_top_header = cropper_judgement_has_top_header(
                    image,
                    output_dir,
                    engine,
                )
                total_rows = 6 if has_top_header else 5
                first_data_row = 1 if has_top_header else 0
                row_centers = [height * (first_data_row + index + 0.5) / total_rows for index in range(5)]
        detect_row_labels = False
    else:
        layout = detect_judgement_rows_and_columns(image)
        detect_row_labels = True
    if layout_hint not in FIXED_TABLE_LAYOUT_HINTS and not layout:
        # The cropper normalizes this field to the same table region. Use its
        # stable relative geometry when reflections hide the blue grid lines.
        row_centers = [height * (0.259 + index * 0.1205) for index in range(5)]
        col_bounds = [int(round(width * ratio)) for ratio in (0.281, 0.410, 0.535, 0.659, 0.783, 0.906)]
    elif layout_hint not in FIXED_TABLE_LAYOUT_HINTS:
        row_centers, col_bounds = layout

    return row_centers, col_bounds, detect_row_labels, prefer_isolated_cells


def read_table_samples(image, engine, layout_hint, samples):
    """Read separate crops for layouts normally recognized by table or column."""
    centers, bounds, _, _ = _table_layout(image, engine, layout_hint, None)
    if len(centers) != 5 or len(bounds) != 6:
        return
    gap = (centers[-1] - centers[0]) / 4
    if gap <= 0:
        return
    recognize_judgement_cells_raw(image, centers, bounds, gap, engine, samples=samples)


def recognize_judgement_by_columns(
    table_image_source: str | Path | Image.Image,
    output_dir: str | Path | None,
    engine: PaddleOcrEngine,
    layout_hint: str | None = None,
    confidence_out: dict[str, dict[str, float]] | None = None,
    target_rows: Iterable[str] | None = None,
    target_cells: set[tuple[str, str]] | None = None,
) -> dict[str, dict[str, int]] | None:
    if isinstance(table_image_source, Image.Image):
        image = table_image_source.convert("RGB")
    else:
        with Image.open(table_image_source) as source:
            image = source.convert("RGB")
    width, height = image.size
    row_centers, col_bounds, detect_row_labels, prefer_isolated_cells = _table_layout(
        image, engine, layout_hint, output_dir
    )
    row_names = JUDGEMENT_ROW_NAMES
    column_names = JUDGEMENT_VALUE_NAMES
    target_row_set = (
        {row_name for row_name in target_rows if row_name in row_names}
        if target_rows is not None
        else set(row_names)
    )
    output = Path(output_dir) if output_dir is not None else None
    if output is not None:
        output.mkdir(parents=True, exist_ok=True)
    if layout_hint not in FIXED_TABLE_LAYOUT_HINTS:
        rectified = rectify_judgement_numeric_grid(image, col_bounds)
        if rectified is not None:
            image = rectified
            width, height = image.size
            row_centers = [height * (index + 0.5) / 5 for index in range(5)]
            col_bounds = [int(round(width * index / 5)) for index in range(6)]
            detect_row_labels = False
            if output is not None:
                image.save(output / "rectified_numeric_grid.png")
    if detect_row_labels:
        row_centers = recognize_judgement_row_centers(
            image,
            col_bounds,
            row_centers,
            output,
            engine,
        )
    gaps = [b - a for a, b in itertools.pairwise(row_centers)]
    row_gap = sum(gaps) / len(gaps) if gaps else max(44, height / 8)
    top = max(0, int(round(row_centers[0] - row_gap * 0.75)))
    bottom = min(height, int(round(row_centers[-1] + row_gap * 0.75)))
    row_targets = {
        row_name: (center - top) * SUB_JUDGEMENT_COLUMN_OCR_SCALE
        for row_name, center in zip(row_names, row_centers, strict=False)
    }
    result: dict[str, dict[str, int]] = {row_name: {} for row_name in row_names}
    confidences: dict[str, dict[str, float]] = {row_name: {} for row_name in row_names}

    for index, column_name in enumerate(column_names):
        if target_cells is not None and not any(c == column_name for _, c in target_cells):
            continue
        pad_x = max(5, int(width * 0.004))
        left = max(0, col_bounds[index] + pad_x)
        right = min(width, col_bounds[index + 1] - pad_x)
        if right <= left or bottom <= top:
            continue
        crop = image.crop((left, top, right, bottom))
        prepared = prepare_ocr_image_data(crop, "sub_judgement_column")
        if output is not None:
            crop.save(output / f"{column_name}.png")
            prepared.save(output / f"{column_name}_ocr.png")
        for item in engine.read(prepared):
            value = parse_column_int(str(item.get("text", "")))
            center = item_center(item)
            if value is None or center is None:
                continue
            try:
                item_score = float(item.get("score", 0.0) or 0.0)
            except (TypeError, ValueError):
                item_score = 0.0
            if layout_hint == "cropper_pt_pose_warp" and item_score < 0.50:
                continue
            box = item.get("box")
            if (
                isinstance(box, list)
                and len(box) == 4
                and all(isinstance(value, (int, float)) for value in box)
                and abs(float(box[3]) - float(box[1])) > row_gap * SUB_JUDGEMENT_COLUMN_OCR_SCALE * 1.45
            ):
                # A detector box spanning adjacent rows joins values such as
                # GOOD 5 and GOOD 0 into "50". Let isolated-cell OCR handle it.
                continue
            _, y = center
            row_name, target = min(row_targets.items(), key=lambda pair: abs(pair[1] - y))
            if abs(target - y) <= row_gap * SUB_JUDGEMENT_COLUMN_OCR_SCALE * 0.58:
                result[row_name][column_name] = value
                confidences[row_name][column_name] = item_score

    if prefer_isolated_cells and target_rows is None:
        isolated = recognize_judgement_cells_raw(
            image,
            row_centers,
            col_bounds,
            row_gap,
            engine,
        )
        if isolated is not None:
            isolated_values, isolated_confidences = isolated
            for row_name, values in isolated_values.items():
                for column_name, value in values.items():
                    result[row_name][column_name] = value
                    confidences[row_name][column_name] = isolated_confidences[row_name][column_name]

    if layout_hint not in FIXED_TABLE_LAYOUT_HINTS and target_rows is None:
        direct_values = recognize_judgement_cells_direct(
            image,
            row_centers,
            col_bounds,
            row_gap,
            output,
            engine,
        )
        if direct_values is not None:
            for row_name, values in direct_values.items():
                if row_name not in result:
                    continue
                for column_name, value in values.items():
                    if column_name not in result[row_name]:
                        result[row_name][column_name] = value
                        confidences[row_name][column_name] = 0.70

    for row_name, center_y in zip(row_names, row_centers, strict=False):
        if row_name not in target_row_set:
            continue
        cell_top = max(0, int(round(center_y - row_gap * 0.32)))
        cell_bottom = min(height, int(round(center_y + row_gap * 0.32)))
        for index, column_name in enumerate(column_names):
            if target_cells is not None and (row_name, column_name) not in target_cells:
                continue
            # MISS is especially prone to reading the hollow "0" as "8" when
            # OCR sees the whole column. Missing values are also rescanned as
            # isolated cells so small colored digits are not silently zeroed.
            existing_value = result[row_name].get(column_name)
            should_rescan_zero = (
                layout_hint == "cropper_pt_pose_warp"
                and existing_value == 0
                and row_name != "break"
                and column_name != "miss"
                and confidences[row_name].get(column_name, 0.0) < 0.90
            )
            if (
                existing_value is not None
                and not should_rescan_zero
                and not (column_name == "miss" and existing_value == 8)
            ):
                continue
            if layout_hint == "cropper_pt_pose_warp":
                pad_x = max(2, int(width * 0.004))
            else:
                pad_x = max(8, int(width * 0.008))
            cell_width = col_bounds[index + 1] - col_bounds[index]
            if column_name == "miss":
                cell_left = max(0, int(round(col_bounds[index] + cell_width * 0.40)))
            else:
                cell_left = max(0, col_bounds[index] + pad_x)
            cell_right = min(width, col_bounds[index + 1] - pad_x)
            if cell_right <= cell_left or cell_bottom <= cell_top:
                result[row_name][column_name] = 0
                continue
            cell = image.crop((cell_left, cell_top, cell_right, cell_bottom))
            prepared = prepare_ocr_image_data(cell, "sub_judgement_column")
            if output is not None:
                cell.save(output / f"{row_name}_{column_name}.png")
                prepared.save(output / f"{row_name}_{column_name}_ocr.png")
            cell_items = engine.read(prepared)
            value = None
            value_score = None
            low_confidence_value = None
            low_confidence_score = None
            for item in cell_items:
                candidate_value = parse_column_int(str(item.get("text", "")))
                if candidate_value is None:
                    continue
                score = item.get("score")
                if score is None or float(score) >= 0.90:
                    value = candidate_value
                    value_score = float(score) if score is not None else 1.0
                    break
                if low_confidence_value is None:
                    low_confidence_value = candidate_value
                    low_confidence_score = float(score)
            if value is None and column_name != "miss" and not should_rescan_zero:
                # Small models can lose the left edge of dim colored digits.
                # Retry only failed cells with a wider grayscale crop; applying
                # grayscale to the full table regresses otherwise clear values.
                fallback_top = max(0, int(round(center_y - row_gap * 0.42)))
                fallback_bottom = min(height, int(round(center_y + row_gap * 0.42)))
                fallback_left = max(
                    0,
                    int(round(col_bounds[index] - cell_width * 0.12)),
                )
                fallback_right = min(
                    width,
                    int(round(col_bounds[index + 1] + cell_width * 0.06)),
                )
                fallback_cell = image.crop(
                    (
                        fallback_left,
                        fallback_top,
                        fallback_right,
                        fallback_bottom,
                    )
                )
                fallback_prepared = prepare_ocr_image_data(
                    fallback_cell,
                    "sub_judgement_column",
                )
                if output is not None:
                    fallback_cell.save(output / f"{row_name}_{column_name}_gray.png")
                    fallback_prepared.save(output / f"{row_name}_{column_name}_gray_ocr.png")
                for item in engine.read(fallback_prepared):
                    value = parse_column_int(str(item.get("text", "")))
                    if value is not None:
                        try:
                            value_score = float(item.get("score", 0.0) or 0.0)
                        except (TypeError, ValueError):
                            value_score = 0.0
                        break
            if value is None:
                if low_confidence_value is not None and float(low_confidence_score or 0.0) >= 0.50:
                    value = low_confidence_value
                    value_score = low_confidence_score
            if value is not None:
                result[row_name][column_name] = value
                confidences[row_name][column_name] = float(value_score or 0.0)
            else:
                result[row_name].setdefault(column_name, 0)
                confidences[row_name].setdefault(column_name, 0.0)

    for row_name in tuple(result):
        if target_cells is not None and not all((row_name, c) in target_cells for c in column_names):
            # A partial retry can legitimately return a lone zero. A complete
            # retry still needs the original empty-row and spurious GOOD filters.
            result[row_name] = {
                column: value
                for column, value in result[row_name].items()
                if (row_name, column) in target_cells and confidences[row_name].get(column, 0) > 0
            }
            continue
        values = result[row_name]
        if not any(values.values()) or (
            values.get("critical_perfect", 0) == 0
            and values.get("perfect", 0) == 0
            and values.get("great", 0) == 0
            and values.get("miss", 0) == 0
            and values.get("good", 0) > 0
        ):
            del result[row_name]

    result = {row: values for row, values in result.items() if row in target_row_set and values}
    if confidence_out is not None:
        confidence_out.clear()
        confidence_out.update(
            {
                row_name: {
                    column_name: confidences.get(row_name, {}).get(column_name, 0.0) for column_name in values
                }
                for row_name, values in result.items()
            }
        )
    return result or None
