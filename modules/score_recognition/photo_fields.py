"""Locate title, achievement and judgement fields on arcade display photos."""

from __future__ import annotations

from typing import Callable

from PIL import Image, ImageOps

from modules.score_recognition.crop_geometry import Box, _cluster_ranges


def _sample_mask_points(
    image: Image.Image,
    step: int = 4,
    main_screen_only: bool | None = None,
) -> list[tuple[int, int]]:
    rgb = image.convert("RGB")
    width, height = rgb.size
    pixels = rgb.load()
    points: list[tuple[int, int]] = []

    # Portrait machine photos place the sub-monitor above the circular screen.
    # Near-square crops contain only the main screen, so scanning from 34%
    # would discard its title/header and shift the detected circle downward.
    if main_screen_only is None:
        main_screen_only = height <= width * 1.16
    y_start = int(height * (0.10 if main_screen_only else 0.34))
    y_end = int(height * 0.96)
    x_margin = int(width * 0.035)

    for y in range(y_start, y_end, step):
        for x in range(x_margin, width - x_margin, step):
            r, g, b = pixels[x, y]
            mx = max(r, g, b)
            mn = min(r, g, b)
            saturation = mx - mn
            # Keep vivid result-screen pixels while dropping the white cabinet
            # glow and the dark plastic bezel.
            if mx >= 115 and saturation >= 42:
                # Blue/purple cabinet glow has high saturation too; require
                # enough red/yellow/green contribution to bias toward the UI.
                if r >= 90 or g >= 105:
                    points.append((x, y))
    return points


def _percentile(values: list[int], ratio: float) -> int:
    if not values:
        return 0
    values = sorted(values)
    index = int((len(values) - 1) * ratio)
    return values[index]


def detect_result_screen(
    image: Image.Image,
    main_screen_only: bool | None = None,
) -> Box:
    image = ImageOps.exif_transpose(image)
    width, height = image.size
    points = _sample_mask_points(image, main_screen_only=main_screen_only)
    if len(points) < 200:
        raise ValueError("could not find enough colorful result-screen pixels")

    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    raw = Box(
        _percentile(xs, 0.015),
        _percentile(ys, 0.015),
        _percentile(xs, 0.985),
        _percentile(ys, 0.985),
    )

    # The mask mostly captures colorful UI, not the whole round screen. Expand
    # it into a near-square inner-screen box and bias slightly upward so the
    # song title/header are retained.
    cx = (raw.left + raw.right) / 2
    cy = (raw.top + raw.bottom) / 2
    side = max(raw.width * 1.17, raw.height * 1.10)
    side = min(side, width * 0.90, height * 0.72)
    cy -= side * 0.025

    box = Box(
        int(round(cx - side / 2)),
        int(round(cy - side / 2)),
        int(round(cx + side / 2)),
        int(round(cy + side / 2)),
    ).clamp(width, height)

    return box


def _sample_sub_screen_points(image: Image.Image, step: int = 4) -> list[tuple[int, int]]:
    rgb = image.convert("RGB")
    width, height = rgb.size
    pixels = rgb.load()
    points: list[tuple[int, int]] = []

    y_start = 0
    y_end = int(height * 0.255)
    x_margin = int(width * 0.12)

    for y in range(y_start, y_end, step):
        for x in range(x_margin, width - x_margin, step):
            r, g, b = pixels[x, y]
            mx = max(r, g, b)
            mn = min(r, g, b)
            saturation = mx - mn
            brightness = (r + g + b) / 3
            # The upper LCD is dim, but still has a rectangular block of lit
            # content. The cabinet and acrylic are darker or strongly pink.
            if brightness >= 82 and mx >= 95 and not (r > 150 and b > 120 and g < 85):
                if saturation <= 115 or b >= 85 or g >= 85:
                    points.append((x, y))
    return points


def detect_sub_screen(image: Image.Image) -> Box:
    image = ImageOps.exif_transpose(image)
    width, height = image.size
    points = _sample_sub_screen_points(image)
    if len(points) < 200:
        return Box(
            int(width * 0.220),
            0,
            int(width * 0.790),
            int(height * 0.225),
        )

    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    raw = Box(
        _percentile(xs, 0.060),
        _percentile(ys, 0.045),
        _percentile(xs, 0.955),
        _percentile(ys, 0.960),
    )

    pad_x = int(raw.width * 0.025)
    pad_top = max(int(raw.height * 0.090), int(height * 0.012))
    return Box(
        raw.left - pad_x,
        raw.top - pad_top,
        raw.right + pad_x,
        raw.bottom,
    ).clamp(width, height)


def _is_table_blue_pixel(r: int, g: int, b: int) -> bool:
    brightness = (r + g + b) / 3
    blue_line = b >= 90 and g >= 45 and b >= r + 18 and 42 <= brightness <= 215
    row_label = b >= 70 and r <= 85 and g <= 120 and b >= r + 22 and brightness <= 145
    return blue_line or row_label


def detect_sub_judgement_table(image: Image.Image, sub_screen: Box) -> Box | None:
    rgb = image.convert("RGB")
    width, height = rgb.size
    pixels = rgb.load()
    search_bottom = min(
        height,
        sub_screen.bottom + max(1, int(sub_screen.height * 0.12)),
    )

    search = Box(
        max(0, sub_screen.left - int(sub_screen.width * 0.08)),
        sub_screen.top,
        min(width, sub_screen.left + int(sub_screen.width * 0.770)),
        search_bottom,
    )
    label_left = max(0, sub_screen.left - int(sub_screen.width * 0.100))
    label_right = min(width, sub_screen.left + int(sub_screen.width * 0.360))
    label_rows: list[int] = []
    label_points_by_row: dict[int, list[int]] = {}
    label_sample_count = max(1, len(range(label_left, label_right, 2)))
    label_threshold = max(1, int(label_sample_count * 0.10))

    for y in range(search.top, search.bottom):
        score = 0
        row_points: list[int] = []
        for x in range(label_left, label_right, 2):
            r, g, b = pixels[x, y]
            brightness = (r + g + b) / 3
            if b >= 70 and r <= 88 and g <= 125 and b >= r + 22 and brightness <= 150:
                score += 1
                row_points.append(x)
        if score >= label_threshold:
            label_rows.append(y)
            label_points_by_row[y] = row_points

    ranges = [
        row_range
        for row_range in _cluster_ranges(
            label_rows,
            max_gap=max(1, int(sub_screen.height * 0.006)),
        )
        if row_range[1] - row_range[0]
        >= max(
            1,
            int(sub_screen.height * 0.018),
        )
    ]
    if not ranges:
        return None

    label_range = max(ranges, key=lambda row_range: row_range[1] - row_range[0])
    top, bottom = label_range

    minimum_row_height = max(1.0, sub_screen.height * 0.055)
    row_height = max(minimum_row_height, (bottom - top) / 5)
    label_index = ranges.index(label_range)
    for row_range in ranges[label_index + 1 :]:
        gap = row_range[0] - bottom
        row_range_height = row_range[1] - row_range[0]
        if 0 < gap <= row_height * 0.85 and row_range_height >= row_height * 0.25:
            bottom = row_range[1]
            row_height = max(minimum_row_height, (bottom - top) / 5)
            continue
        break
    header_candidates = [
        row_range for row_range in ranges[:label_index] if top - row_range[1] <= row_height * 1.80
    ]
    if header_candidates:
        table_top = min(
            header_candidates,
            key=lambda row_range: abs((bottom - row_range[0]) / row_height - 6.8),
        )[0]
    else:
        table_top = int(round(top - row_height * 1.15))
    table_bottom = bottom

    label_xs: list[int] = []
    for y in range(top, bottom + 1):
        label_xs.extend(label_points_by_row.get(y, []))
    if len(label_xs) < max(1, int(sub_screen.width * 0.15)):
        return None

    edge_padding = max(1, int(width * 0.010))
    table_left = _percentile(label_xs, 0.005) - edge_padding

    points: list[tuple[int, int]] = []
    for y in range(max(search.top, table_top), min(search.bottom, table_bottom), 2):
        for x in range(search.left, search.right, 2):
            r, g, b = pixels[x, y]
            if _is_table_blue_pixel(r, g, b):
                points.append((x, y))

    sampled_area = max(
        1,
        len(range(max(search.top, table_top), min(search.bottom, table_bottom), 2))
        * len(range(search.left, search.right, 2)),
    )
    if len(points) < max(1, int(sampled_area * 0.004)):
        return None

    xs = [point[0] for point in points]
    right = _percentile(xs, 0.975) + edge_padding
    right += max(edge_padding, int((right - table_left) * 0.08))
    vertical_padding = max(1, int(height * 0.003))
    bottom_padding = max(vertical_padding, int(round(row_height * 0.22)))
    table_width = max(1, right - table_left)
    detected_height = max(1, table_bottom - table_top)
    if detected_height / table_width < 0.24:
        # Bright cabinets and localized reflections can make the row-label scan
        # stop after only the upper half of the judgement table. Once the table
        # is found horizontally, keep the standard 6-row table height instead
        # of discarding the sub-monitor entirely.
        expected_height = int(round(table_width * 0.31))
        table_bottom = max(
            table_bottom,
            min(search_bottom, table_top + expected_height),
        )
    return Box(
        table_left,
        table_top - vertical_padding,
        right,
        table_bottom + bottom_padding,
    ).clamp(width, height)


def is_complete_sub_judgement_table(table: Box | None) -> bool:
    if table is None or table.width <= 0:
        return False
    # A complete table contains one header and five judgement rows. Partial
    # sub-monitor crops are visibly flatter even after perspective correction.
    return table.height / table.width >= 0.25


def main_content_box(screen: Box) -> Box:
    return relative_box(screen, (0.110, 0.110, 0.890, 0.705))


def _is_orange_achievement_digit_pixel(r: int, g: int, b: int) -> bool:
    brightness = (r + g + b) / 3
    return r >= 130 and g >= 55 and b <= 105 and r >= g + 12 and brightness >= 70


def _is_red_achievement_digit_pixel(r: int, g: int, b: int) -> bool:
    return r >= 105 and r >= g + 18 and r >= b + 8 and max(r, g, b) - min(r, g, b) >= 25


def _detect_main_achievement_by_color(
    image: Image.Image,
    screen: Box,
    pixel_matches: Callable[[int, int, int], bool],
) -> tuple[Box, int] | None:
    rgb = image.convert("RGB")
    width, height = rgb.size
    pixels = rgb.load()
    # Strong perspective can push the achievement block well below the usual
    # 45% screen position. Keep the upper bound broad and let the large digit
    # color/area score distinguish it from CLEAR and the difficulty header.
    search = relative_box(screen, (0.030, 0.255, 0.720, 0.620)).clamp(width, height)

    candidate_rows: list[int] = []
    row_scores: dict[int, int] = {}
    row_threshold = max(8, int((search.width / 4) * 0.08))
    for y in range(search.top, search.bottom):
        score = 0
        for x in range(search.left, search.right, 4):
            r, g, b = pixels[x, y]
            if pixel_matches(r, g, b):
                score += 1
        if score >= row_threshold:
            candidate_rows.append(y)
            row_scores[y] = score

    row_ranges = [
        row_range
        for row_range in _cluster_ranges(
            candidate_rows,
            max_gap=max(2, int(screen.height * 0.0016)),
        )
        if row_range[1] - row_range[0] >= max(4, int(screen.height * 0.0045))
    ]
    if not row_ranges:
        return None

    def row_range_score(row_range: tuple[int, int]) -> int:
        return sum(row_scores.get(y, 0) for y in range(row_range[0], row_range[1] + 1))

    expected_band_ranges = []
    for row_range in row_ranges:
        center_ratio = (((row_range[0] + row_range[1]) / 2) - screen.top) / screen.height
        bottom_ratio = (row_range[1] - screen.top) / screen.height
        if 0.315 <= center_ratio <= 0.435 and bottom_ratio <= 0.470:
            expected_band_ranges.append(row_range)

    # Rank text such as SS/SSS uses the same warm colors as the achievement
    # digits and is often larger. Prefer the normal achievement band before
    # falling back to the largest color block.
    digit_range = max(expected_band_ranges or row_ranges, key=row_range_score)
    points: list[tuple[int, int]] = []
    for y in range(digit_range[0], digit_range[1] + 1, 2):
        for x in range(search.left, search.right, 2):
            r, g, b = pixels[x, y]
            if pixel_matches(r, g, b):
                points.append((x, y))

    minimum_points = max(80, int(screen.width * screen.height * 0.00006))
    if len(points) < minimum_points:
        return None

    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    horizontal_padding = max(4, int(screen.width * 0.0077))
    top_padding = max(6, int(screen.height * 0.0131))
    bottom_padding = max(4, int(screen.height * 0.0077))
    return (
        Box(
            _percentile(xs, 0.010) - horizontal_padding,
            _percentile(ys, 0.010) - top_padding,
            _percentile(xs, 0.990) + horizontal_padding,
            _percentile(ys, 0.990) + bottom_padding,
        ).clamp(width, height),
        digit_range[1] - digit_range[0],
    )


def detect_main_achievement(image: Image.Image, screen: Box) -> Box | None:
    orange = _detect_main_achievement_by_color(
        image,
        screen,
        _is_orange_achievement_digit_pixel,
    )
    minimum_full_digit_height = max(8, int(screen.height * 0.030))
    if orange is not None and orange[1] >= minimum_full_digit_height:
        return orange[0]

    red = _detect_main_achievement_by_color(
        image,
        screen,
        _is_red_achievement_digit_pixel,
    )
    if red is not None:
        return red[0]
    return orange[0] if orange is not None else None


def detect_main_title(
    image: Image.Image,
    screen: Box,
    achievement: Box | None = None,
) -> Box | None:
    rgb = image.convert("RGB")
    width, height = rgb.size
    pixels = rgb.load()
    x_start = screen.left + int(screen.width * 0.180)
    x_end = screen.left + int(screen.width * 0.860)
    if achievement is not None:
        y_start = max(
            screen.top + int(screen.height * 0.120),
            achievement.top - int(screen.height * 0.180),
        )
        y_end = min(
            screen.top + int(screen.height * 0.400),
            achievement.top - int(screen.height * 0.015),
        )
    else:
        y_start = screen.top + int(screen.height * 0.120)
        y_end = screen.top + int(screen.height * 0.360)

    scores: list[tuple[int, int]] = []
    for y in range(y_start, y_end):
        score = 0
        for x in range(x_start, x_end, 4):
            r, g, b = pixels[x, y]
            mx = max(r, g, b)
            mn = min(r, g, b)
            brightness = (r + g + b) / 3
            if brightness <= 125 and mx - mn >= 22:
                score += 1
        scores.append((y, score))
    if not scores:
        return None

    peak_score = max(score for _, score in scores)
    row_threshold = max(1, int(peak_score * 0.68))
    rows: list[int] = []
    row_scores: dict[int, int] = {}
    for y, score in scores:
        if score >= row_threshold:
            rows.append(y)
            row_scores[y] = score

    row_ranges = [
        row_range
        for row_range in _cluster_ranges(
            rows,
            max_gap=max(1, int(screen.height * 0.002)),
        )
        if row_range[1] - row_range[0]
        >= max(
            1,
            int(screen.height * 0.008),
        )
    ]
    merged_ranges: list[tuple[int, int]] = []
    maximum_title_height = screen.height * 0.040
    for row_range in row_ranges:
        if merged_ranges and row_range[1] - merged_ranges[-1][0] <= maximum_title_height:
            merged_ranges[-1] = (merged_ranges[-1][0], row_range[1])
        else:
            merged_ranges.append(row_range)
    row_ranges = merged_ranges
    if not row_ranges:
        return None

    title_range = max(
        row_ranges,
        key=lambda row_range: sum(row_scores.get(y, 0) for y in range(row_range[0], row_range[1] + 1)),
    )
    vertical_padding = max(1, int(screen.height * 0.0023))
    top = title_range[0] + vertical_padding
    band_bottom = title_range[1] - vertical_padding

    # The title text always sits in a dark bar immediately above the
    # achievement block, while CLEAR and the difficulty header can use any
    # theme color. Find the bottom edge of that bar first, then recover its
    # full height. This is more stable than selecting the strongest colored
    # row, which can be only a thin border on red/yellow/green headers.
    if achievement is not None:
        anchor_top = max(y_start, achievement.top - int(screen.height * 0.145))
        anchor_bottom = min(y_end, achievement.top - int(screen.height * 0.025))
        sample_left = screen.left + int(screen.width * 0.380)
        sample_right = screen.left + int(screen.width * 0.750)
        dark_rows: list[int] = []
        for y in range(anchor_top, anchor_bottom):
            samples = 0
            dark_samples = 0
            for x in range(sample_left, sample_right, 4):
                r, g, b = pixels[x, y]
                samples += 1
                if (r + g + b) / 3 <= 125:
                    dark_samples += 1
            if samples and dark_samples / samples >= 0.50:
                dark_rows.append(y)

        dark_ranges = [
            row_range
            for row_range in _cluster_ranges(
                dark_rows,
                max_gap=max(1, int(screen.height * 0.008)),
            )
            if row_range[1] - row_range[0] >= screen.height * 0.005
        ]
        if dark_ranges:
            title_bar = max(dark_ranges, key=lambda row_range: row_range[1])
            band_bottom = min(
                anchor_bottom,
                title_bar[1] + max(1, int(screen.height * 0.002)),
            )
            top = max(
                anchor_top,
                band_bottom - max(1, int(screen.height * 0.045)),
            )

    minimum_title_height = max(8, int(screen.height * 0.026))
    if band_bottom - top < minimum_title_height:
        top = max(
            screen.top + int(screen.height * 0.085),
            band_bottom - minimum_title_height,
        )

    band_height = max(1, band_bottom - top)
    column_scores: dict[int, int] = {}
    candidate_columns: list[int] = []
    bar_search_left = screen.left + int(screen.width * 0.140)
    bar_search_right = screen.left + int(screen.width * 0.900)
    threshold = max(1, int((band_height / 2) * 0.28))
    for x in range(bar_search_left, bar_search_right):
        score = 0
        for y in range(top, band_bottom, 2):
            r, g, b = pixels[x, y]
            brightness = (r + g + b) / 3
            saturation = max(r, g, b) - min(r, g, b)
            if brightness <= 150 and saturation >= 14:
                score += 1
        if score >= threshold:
            candidate_columns.append(x)
            column_scores[x] = score

    column_ranges = [
        column_range
        for column_range in _cluster_ranges(
            candidate_columns,
            max_gap=max(1, int(screen.width * 0.018)),
        )
        if column_range[1] - column_range[0] >= screen.width * 0.30
    ]
    if column_ranges:
        screen_center = (screen.left + screen.right) / 2
        bar_left, bar_right = min(
            column_ranges,
            key=lambda column_range: (
                abs((column_range[0] + column_range[1]) / 2 - screen_center),
                -sum(column_scores.get(x, 0) for x in range(column_range[0], column_range[1] + 1)),
            ),
        )
        horizontal_padding = max(1, int(screen.width * 0.010))
        left = max(
            bar_left + horizontal_padding,
            screen.left + int(screen.width * 0.350),
        )
        right = min(
            bar_right - horizontal_padding,
            screen.left + int(screen.width * 0.800),
        )
    else:
        left = screen.left + int(screen.width * 0.285)
        right = screen.left + int(screen.width * 0.790)

    candidate = Box(
        left,
        top,
        right,
        band_bottom,
    ).clamp(width, height)
    center_ratio = (((candidate.top + candidate.bottom) / 2) - screen.top) / max(1, screen.height)
    if center_ratio < 0.230:
        # The outer ring and CLEAR glow can form a dark strip above the actual
        # song title. When that happens, fall back to the fixed in-screen title
        # lane instead of feeding an obviously high crop to OCR.
        return relative_box(screen, (0.300, 0.322, 0.800, 0.372)).clamp(
            width,
            height,
        )
    return candidate


def relative_box(screen: Box, relative: tuple[float, float, float, float]) -> Box:
    x1, y1, x2, y2 = relative
    return Box(
        int(round(screen.left + screen.width * x1)),
        int(round(screen.top + screen.height * y1)),
        int(round(screen.left + screen.width * x2)),
        int(round(screen.top + screen.height * y2)),
    )


def main_screen_model_field_boxes(screen: Box, width: int, height: int) -> tuple[Box, Box]:
    title = relative_box(screen, (0.300, 0.000, 0.985, 0.220)).clamp(width, height)
    achievement = relative_box(screen, (0.000, 0.480, 0.760, 0.960)).clamp(width, height)
    return title, achievement
