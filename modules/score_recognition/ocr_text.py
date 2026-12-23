"""Parse OCR text, positions and result fields without loading the OCR engine."""

from __future__ import annotations

import itertools
import re
import unicodedata
from typing import Any


def normalize_text(value: str) -> str:
    value = unicodedata.normalize("NFKC", value or "")
    replacements = {
        "％": "%",
        "／": "/",
        "｜": "/",
        "|": "/",
        "﹣": "-",
        "−": "-",
        "ー": "-",
        "Ｏ": "0",
        "O": "0",
        "o": "0",
        "I": "1",
        "l": "1",
    }
    for before, after in replacements.items():
        value = value.replace(before, after)
    return re.sub(r"\s+", " ", value).strip()


def normalize_song_text(value: str) -> str:
    value = unicodedata.normalize("NFKC", value or "")
    value = re.sub(r"\s+", " ", value).strip()
    # The title crop can still include UI labels from the same header band.
    value = re.sub(r"(NEW\s*RECORD|MY\s*BEST|ACHIEVEMENT|TRACK\s*\d+)", " ", value, flags=re.IGNORECASE)
    value = re.sub(
        r"(RE\s*[:\-]?\s*MASTER|MASTER|EXPERT|ADVANCED|BASIC|LV\s*\d+\+?)",
        " ",
        value,
        flags=re.IGNORECASE,
    )
    value = re.sub(r"(でらっくす|てらっくす|DX)", " ", value, flags=re.IGNORECASE)
    value = re.sub(r"\s+", " ", value).strip()
    return value.strip(" -|")


def extract_ocr_items(result: Any) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []

    def walk(node: Any) -> None:
        if node is None:
            return
        if isinstance(node, dict):
            texts = node.get("rec_texts")
            scores = node.get("rec_scores")
            if scores is None:
                scores = []
            boxes = node.get("rec_boxes")
            if boxes is None:
                boxes = node.get("dt_polys")
            if boxes is None:
                boxes = []
            if isinstance(texts, list):
                for index, text in enumerate(texts):
                    items.append(
                        {
                            "text": str(text),
                            "score": float(scores[index]) if index < len(scores) else None,
                            "box": _jsonable_box(boxes[index]) if index < len(boxes) else None,
                        }
                    )
                return
            for value in node.values():
                walk(value)
            return
        if isinstance(node, (list, tuple)):
            if (
                len(node) >= 2
                and isinstance(node[1], (list, tuple))
                and len(node[1]) >= 1
                and isinstance(node[1][0], str)
            ):
                items.append(
                    {
                        "text": node[1][0],
                        "score": float(node[1][1])
                        if len(node[1]) > 1 and isinstance(node[1][1], (int, float))
                        else None,
                        "box": _jsonable_box(node[0]),
                    }
                )
                return
            for value in node:
                walk(value)
            return
        json_attr = getattr(node, "json", None)
        if isinstance(json_attr, dict):
            walk(json_attr)

    walk(result)
    return items


def _jsonable_box(value: Any) -> Any:
    try:
        if hasattr(value, "tolist"):
            return value.tolist()
        if isinstance(value, tuple):
            return list(value)
        return value
    except Exception:
        return None


def joined_text(items: list[dict[str, Any]]) -> str:
    return normalize_text(" ".join(str(item.get("text", "")) for item in items if item.get("text")))


def joined_song_text(items: list[dict[str, Any]]) -> str:
    text = " ".join(str(item.get("text", "")) for item in items if item.get("text"))
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text)).strip()


def item_bounds(item: dict[str, Any]) -> tuple[float, float, float, float] | None:
    box = item.get("box")
    if not isinstance(box, list) or not box:
        return None
    if len(box) == 4 and all(isinstance(value, (int, float)) for value in box):
        left, top, right, bottom = (float(value) for value in box)
        return left, top, right, bottom
    xs: list[float] = []
    ys: list[float] = []
    for point in box:
        if isinstance(point, list) and len(point) >= 2:
            xs.append(float(point[0]))
            ys.append(float(point[1]))
    if not xs or not ys:
        return None
    return min(xs), min(ys), max(xs), max(ys)


def extract_song_title(items: list[dict[str, Any]]) -> str:
    fragments = []
    for item in items:
        text = normalize_song_text(str(item.get("text", "")))
        bounds = item_bounds(item)
        if not text or bounds is None:
            continue
        left, top, right, bottom = bounds
        height = max(1.0, bottom - top)
        fragments.append(
            {
                "text": text,
                "left": left,
                "center_y": (top + bottom) / 2,
                "width": max(1.0, right - left),
                "height": height,
            }
        )
    if not fragments:
        return normalize_song_text(joined_song_text(items))

    fragments.sort(key=lambda fragment: fragment["center_y"])
    lines: list[list[dict[str, Any]]] = []
    for fragment in fragments:
        matching_line = next(
            (
                line
                for line in lines
                if abs(fragment["center_y"] - sum(item["center_y"] for item in line) / len(line))
                <= max(fragment["height"], max(item["height"] for item in line)) * 0.65
            ),
            None,
        )
        if matching_line is None:
            lines.append([fragment])
        else:
            matching_line.append(fragment)

    candidates = []
    for line in lines:
        line.sort(key=lambda fragment: fragment["left"])
        text = normalize_song_text(" ".join(fragment["text"] for fragment in line))
        if not text:
            continue
        compact = re.sub(r"[^A-Za-z0-9]", "", text)
        numeric_only = bool(re.fullmatch(r"[A-Za-z]?\d+(?:[.,]\d+)?%?", text.replace(" ", "")))
        score = (
            max(fragment["height"] for fragment in line) * 4
            + sum(fragment["width"] for fragment in line) * 0.05
            + len(text) * 2
            + max(fragment["center_y"] for fragment in line) * 2
        )
        if numeric_only or compact.upper() in {"NEWRECORD", "MYBEST", "ACHIEVEMENT"}:
            score -= 500
        candidates.append((score, text))

    if not candidates:
        return normalize_song_text(joined_song_text(items))
    return max(candidates, key=lambda candidate: candidate[0])[1]


def normalize_achievement_percent_text(text: str) -> str | None:
    match = re.fullmatch(r"\s*(\d{0,3})[.,](\d{3,4})\s*%?\s*", text)
    if not match:
        return None
    integer, decimal = match.groups()
    # Result screenshots sometimes crop the leading achievement digit:
    # `.xxxx` / `00.xxxx` / `0.xxxx` mean `100.xxxx`, while `9.xxxx` means `99.xxxx`.
    if integer == "":
        integer = "100"
    elif len(integer) == 2 and integer == "00":
        integer = "100"
    elif len(integer) == 1:
        integer = "100" if integer == "0" else f"9{integer}"
    return f"{integer}.{decimal}"


def parse_percent(text: str) -> float | None:
    candidates = re.findall(r"(?<!\d)(\d{0,3}[.,]\d{3,4})\s*%?", text)
    # Paddle occasionally repeats the integer's last digit before the decimal:
    # `100 0.9934%` and `97 7.6199%` mean `100.9934%` and `97.6199%`.
    split_candidates = re.findall(
        r"(?<!\d)(\d{2,3})[.,]?\s+(\d)[.,](\d{3,4})\s*%?",
        text,
    )
    values = []
    for item in candidates:
        normalized = normalize_achievement_percent_text(item)
        if normalized is None:
            continue
        try:
            values.append(float(normalized))
        except ValueError:
            continue
    for integer, repeated_digit, decimal in split_candidates:
        if integer[-1] != repeated_digit:
            continue
        try:
            values.append(float(f"{integer}.{decimal}"))
        except ValueError:
            continue
    plausible = [value for value in values if 0 <= value <= 101]
    return max(plausible) if plausible else None


def parse_percent_items(items: list[dict[str, Any]], fallback_text: str) -> float | None:
    boxed_items: list[tuple[float, float, float, float, str]] = []
    for item in items:
        box = item.get("box")
        if not isinstance(box, (list, tuple)) or len(box) < 4:
            continue
        try:
            left, top, right, bottom = (float(box[index]) for index in range(4))
        except (TypeError, ValueError):
            continue
        if right <= left or bottom <= top:
            continue
        boxed_items.append((left, top, right, bottom, str(item.get("text", ""))))

    if boxed_items:
        groups: list[list[tuple[float, float, float, float, str]]] = []
        for item in sorted(boxed_items, key=lambda candidate: (candidate[1] + candidate[3]) / 2):
            height = item[3] - item[1]
            center_y = (item[1] + item[3]) / 2
            for group in groups:
                group_top = min(candidate[1] for candidate in group)
                group_bottom = max(candidate[3] for candidate in group)
                group_height = max(candidate[3] - candidate[1] for candidate in group)
                group_center_y = (group_top + group_bottom) / 2
                if abs(center_y - group_center_y) <= max(height, group_height) * 0.65:
                    group.append(item)
                    break
            else:
                groups.append([item])

        ranked_groups = sorted(
            groups,
            key=lambda group: (
                max(item[3] - item[1] for item in group),
                sum((item[2] - item[0]) * (item[3] - item[1]) for item in group),
            ),
            reverse=True,
        )
        for group in ranked_groups:
            merged = ""
            for *_, text in sorted(group, key=lambda item: item[0]):
                compact = re.sub(r"\s+", "", text)
                overlap = min(len(merged), len(compact))
                while overlap and merged[-overlap:] != compact[:overlap]:
                    overlap -= 1
                merged += compact[overlap:]
            merged_value = parse_percent(merged)
            if merged_value is not None:
                return merged_value

    candidates: list[tuple[float, float]] = []
    for item in items:
        value = parse_percent(str(item.get("text", "")))
        box = item.get("box")
        if value is None or not isinstance(box, (list, tuple)) or len(box) < 4:
            continue
        try:
            area = max(0.0, float(box[2]) - float(box[0])) * max(
                0.0,
                float(box[3]) - float(box[1]),
            )
        except (TypeError, ValueError):
            continue
        candidates.append((area, value))

    if candidates:
        return max(candidates, key=lambda candidate: candidate[0])[1]
    return parse_percent(fallback_text)


def item_center(item: dict[str, Any]) -> tuple[float, float] | None:
    box = item.get("box")
    if not isinstance(box, list) or not box:
        return None
    if len(box) == 4 and all(isinstance(value, (int, float)) for value in box):
        return ((float(box[0]) + float(box[2])) / 2, (float(box[1]) + float(box[3])) / 2)

    xs: list[float] = []
    ys: list[float] = []
    for point in box:
        if isinstance(point, list) and len(point) >= 2:
            xs.append(float(point[0]))
            ys.append(float(point[1]))
    if not xs or not ys:
        return None
    return sum(xs) / len(xs), sum(ys) / len(ys)


def normalize_label_text(text: str) -> str:
    value = unicodedata.normalize("NFKC", text or "").upper()
    value = value.replace("0", "O").replace("1", "I")
    return re.sub(r"[^A-Z]", "", value)


def normalize_digit_ocr_text(text: str) -> str:
    value = unicodedata.normalize("NFKC", text or "").upper()
    value = re.sub(r"\s+", "", value)
    return value.translate(
        str.maketrans(
            {
                "Z": "2",
            }
        )
    )


def parse_item_int(text: str) -> int | None:
    normalized = normalize_digit_ocr_text(text)
    if re.fullmatch(r"[O0〇]+", unicodedata.normalize("NFKC", text or "").upper().strip()):
        return 0
    match = re.fullmatch(r"\d{1,4}", normalized)
    return int(match.group(0)) if match else None


def parse_column_int(text: str) -> int | None:
    raw = unicodedata.normalize("NFKC", text or "").upper()
    raw_compact = re.sub(r"\s+", "", raw)
    normalized = normalize_digit_ocr_text(text)
    if re.fullmatch(r"\d{1,3}日", normalized):
        normalized = normalized[:-1] + "1"
    match = re.search(r"\d{1,4}", normalized)
    if match:
        return int(match.group(0))
    if re.fullmatch(r"[O0〇]+", raw_compact):
        return 0
    return None


def parse_sub_judgement_items(items: list[dict[str, Any]]) -> dict[str, dict[str, int]] | None:
    labels = {
        "TAP": "tap",
        "HOLD": "hold",
        "SLIDE": "slide",
        "TOUCH": "touch",
        "BREAK": "break",
    }
    rows: list[tuple[str, float, float]] = []
    numeric_items: list[tuple[float, float, int]] = []

    for item in items:
        center = item_center(item)
        if center is None:
            continue
        x, y = center
        text = str(item.get("text", ""))
        label = normalize_label_text(text)
        for expected, row_name in labels.items():
            if expected == label:
                rows.append((row_name, x, y))
                break

        value = parse_item_int(text)
        if value is not None:
            numeric_items.append((x, y, value))

    if not rows:
        return None

    rows.sort(key=lambda row: row[2])
    y_values = [row[2] for row in rows]
    gaps = [b - a for a, b in itertools.pairwise(y_values) if b > a]
    row_tolerance = max(54.0, (sum(gaps) / len(gaps) * 0.58) if gaps else 64.0)

    result: dict[str, dict[str, int]] = {}
    for row_name, label_x, label_y in rows:
        row_values = [
            (x, value)
            for x, y, value in numeric_items
            if x > label_x + 40 and abs(y - label_y) <= row_tolerance
        ]
        row_values.sort(key=lambda value: value[0])
        if len(row_values) < 5:
            continue
        values = [value for _, value in row_values[:5]]
        result[row_name] = {
            "critical_perfect": values[0],
            "perfect": values[1],
            "great": values[2],
            "good": values[3],
            "miss": values[4],
        }

    return result or None


def normalize_judgement_table_values(
    values: dict[str, dict[str, int]] | None,
) -> dict[str, dict[str, int]] | None:
    if not values:
        return values
    normalized = {row_name: dict(row_values) for row_name, row_values in values.items()}
    break_values = normalized.get("break")
    if isinstance(break_values, dict):
        try:
            critical_perfect = int(break_values.get("critical_perfect", 0) or 0)
            perfect = int(break_values.get("perfect", 0) or 0)
            great = int(break_values.get("great", 0) or 0)
            good = int(break_values.get("good", 0) or 0)
            miss = int(break_values.get("miss", 0) or 0)
        except (TypeError, ValueError):
            return normalized
        if critical_perfect == 0 and perfect > 0 and great > 0 and good == 0 and miss == 0:
            normalized["break"] = {
                "critical_perfect": perfect,
                "perfect": great,
                "great": 0,
                "good": 0,
                "miss": 0,
            }
    return normalized


def parse_sub_judgement(text: str) -> dict[str, dict[str, int]] | None:
    normalized = unicodedata.normalize("NFKC", text or "").upper()
    normalized = re.sub(r"\s+", " ", normalized).strip()
    labels = ("TAP", "HOLD", "SLIDE", "TOUCH", "BREAK")
    result: dict[str, dict[str, int]] = {}
    digit_pattern = r"([0-9OZ〇]{1,4})"
    separator_pattern = r"[^0-9OZ〇]+"
    for label in labels:
        match = re.search(
            label
            + separator_pattern
            + digit_pattern
            + separator_pattern
            + digit_pattern
            + separator_pattern
            + digit_pattern
            + separator_pattern
            + digit_pattern
            + separator_pattern
            + digit_pattern,
            normalized,
        )
        if not match:
            continue
        values = [parse_column_int(item) for item in match.groups()]
        if any(value is None for value in values):
            continue
        result[label.lower()] = {
            "critical_perfect": values[0],
            "perfect": values[1],
            "great": values[2],
            "good": values[3],
            "miss": values[4],
        }
    return result or None
