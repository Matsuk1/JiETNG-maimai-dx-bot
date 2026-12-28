#!/usr/bin/env python3
"""Run OCR on cropped fields, aggregate the result and support command-line diagnostics."""

from __future__ import annotations

import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import argparse
import json
import logging
import time
from typing import Any, Iterable

from PIL import Image

from modules.score_recognition.cropper import crop_result_fields_in_memory, iter_images, save_crop_debug
from modules.score_recognition.judgement_grid import FIXED_TABLE_LAYOUT_HINTS
from modules.score_recognition.judgement_reader import (
    FULL_TABLE_MIN_CONFIDENCE,
    read_table_samples,
    recognize_judgement_by_columns,
    recognize_judgement_from_table,
    recognize_pose_cells,
)
from modules.score_recognition.ocr_engine import PaddleOcrEngine, prepare_ocr_image_data
from modules.score_recognition.ocr_text import (
    extract_song_title,
    joined_text,
    normalize_judgement_table_values,
    normalize_song_text,
    parse_percent_items,
    parse_sub_judgement,
    parse_sub_judgement_items,
)
from modules.score_recognition.pose_grid import clipped_rows, crop_grid_cells
from shared.score_rules import JUDGEMENT_ROWS as JUDGEMENT_ROW_NAMES
from shared.score_rules import JUDGEMENT_VALUES as JUDGEMENT_VALUE_NAMES

logger = logging.getLogger(__name__)

OCR_FIELDS = (
    "main_title",
    "main_achievement",
    "sub_judgement_table",
)


def parse_result(fields: dict[str, dict[str, Any]]) -> dict[str, Any]:
    raw = {name: joined_text(data.get("items", [])) for name, data in fields.items()}
    if "main_title" in fields:
        raw["main_title"] = extract_song_title(fields["main_title"].get("items", []))
    sub_judgement_field = fields.get("sub_judgement_table", {})
    sub_judgement_items = sub_judgement_field.get("items", [])
    parsed: dict[str, Any] = {
        "title": normalize_song_text(raw.get("main_title", "")),
        "achievement": parse_percent_items(
            fields.get("main_achievement", {}).get("items", []),
            raw.get("main_achievement", ""),
        ),
        "sub_judgement": (
            sub_judgement_field.get("column_values")
            or parse_sub_judgement_items(sub_judgement_items)
            or parse_sub_judgement(raw.get("sub_judgement_table", ""))
        ),
    }
    if sub_judgement_field.get("column_confidences"):
        parsed["sub_judgement_confidence"] = sub_judgement_field.get("column_confidences")
    parsed["raw"] = raw
    return parsed


def _read_judgements(source, field_meta, engine, debug_input, samples=None):
    points = field_meta.get("grid_points")
    if points is None or field_meta.get("layout_hint") == "dxnet":
        result = _table_ocr(field_meta, engine, debug_input)
        if samples is not None:
            try:
                read_table_samples(field_meta["image"], engine, field_meta.get("layout_hint"), samples)
            except Exception:
                logger.warning("[Recognize] Cell preview unavailable for table layout")
        return result

    # A cropped-off row has no pixels to retry. A five-row OCR pass would read
    # the first visible row twice or move it to the wrong judgement type.
    clipped = clipped_rows(points)
    try:
        cells = crop_grid_cells(source, points)
        values, scores = recognize_pose_cells(cells, engine, samples)
    except Exception:
        logger.exception("[Recognize] Grid OCR failed, retrying with table OCR")
        values, scores = {}, {}
    missing = tuple(
        row for row in JUDGEMENT_ROW_NAMES
        if row not in clipped and len(values.get(row, {})) < len(JUDGEMENT_VALUE_NAMES)
    )
    if not missing:
        return values, scores, "paddle_grid", False

    try:
        fallback, confidences, backend, retried = _table_ocr(
            field_meta, engine, debug_input, retry_rows=missing, grid_values=values
        )
    except Exception:
        if not values:
            raise
        logger.exception("[Recognize] Table retry failed, retaining visible grid cells")
        return values, scores, "paddle_grid", False
    for row in missing:
        for column, value in (fallback or {}).get(row, {}).items():
            confidence = confidences.get(row, {}).get(column, 0.0)
            # The legacy reader uses zero with zero confidence as a placeholder.
            if column not in values.get(row, {}) and confidence > 0:
                values.setdefault(row, {})[column] = value
                scores.setdefault(row, {})[column] = confidence
    return values, scores, "paddle_grid+" + backend, retried


def _table_ocr(field_meta, engine, debug_input, *, retry_rows=JUDGEMENT_ROW_NAMES, grid_values=None):
    table_image = field_meta["image"]
    field = "sub_judgement_table"
    column_confidences: dict[str, dict[str, float]] = {}
    table_confidences: dict[str, dict[str, float]] = {}
    table_values = recognize_judgement_from_table(
        table_image,
        engine,
        layout_hint=field_meta.get("layout_hint"),
        confidence_out=table_confidences,
    )
    pending = {
        (row, column)
        for row in retry_rows
        for column in JUDGEMENT_VALUE_NAMES
        if column not in (grid_values or {}).get(row, {})
        and (
            column not in (table_values or {}).get(row, {})
            or table_confidences.get(row, {}).get(column, 0.0) < FULL_TABLE_MIN_CONFIDENCE
        )
    }
    missing_rows = tuple(row for row in retry_rows if any(r == row for r, _ in pending))
    column_values = None
    table_backend = "full_table_ocr"
    if missing_rows:
        table_backend = "full_table_with_column_retry"
        fallback_image = table_image
        if field_meta.get("layout_hint") not in FIXED_TABLE_LAYOUT_HINTS:
            fallback_image = prepare_ocr_image_data(table_image, field)
        if debug_input:
            fallback_image.save(debug_input / f"{field}.png")
        column_values = recognize_judgement_by_columns(
            fallback_image,
            debug_input / "sub_judgement_columns" if debug_input else None,
            engine,
            layout_hint=field_meta.get("layout_hint"),
            confidence_out=column_confidences,
            target_rows=missing_rows,
            target_cells=pending if grid_values is not None else None,
        )
    column_values = column_values or {}
    for row_name, row_values in (table_values or {}).items():
        target_values = column_values.setdefault(row_name, {})
        target_confidences = column_confidences.setdefault(row_name, {})
        for column_name, value in row_values.items():
            table_score = table_confidences.get(row_name, {}).get(
                column_name,
                0.0,
            )
            if column_name not in target_values or table_score >= target_confidences.get(
                column_name, 0.0
            ):
                target_values[column_name] = value
                target_confidences[column_name] = table_score
    if grid_values is None:
        column_values = normalize_judgement_table_values(column_values)
    return column_values, column_confidences, table_backend, bool(missing_rows)


def process_image_data(
    source_image: Image.Image,
    fields: Iterable[str],
    engine: PaddleOcrEngine | None,
    *,
    debug_output_dir: str | Path | None = None,
    engine_factory=None,
    layout_override: str | None = None,
    include_cells: bool = False,
) -> dict[str, Any]:
    """Run the production OCR pipeline entirely in memory."""
    started_at = time.perf_counter()
    debug_images = {} if debug_output_dir is not None else None
    metadata = crop_result_fields_in_memory(
        source_image,
        debug_images=debug_images,
        layout_override=layout_override,
    )
    debug_metadata = None
    debug_input = None
    if debug_output_dir is not None:
        debug_metadata = save_crop_debug(source_image, metadata, debug_output_dir, debug_images=debug_images)
        debug_input = Path(debug_output_dir) / "ocr_input"
        debug_input.mkdir(parents=True, exist_ok=True)
    crop_seconds = time.perf_counter() - started_at
    engine_seconds = 0.0
    if engine is None:
        if engine_factory is None:
            raise ValueError("An OCR engine or engine factory is required")
        engine_started_at = time.perf_counter()
        engine = engine_factory()
        engine_seconds = time.perf_counter() - engine_started_at
        logger.info(
            "[Recognize] OCR engine ready: elapsed=%.3fs crop=%.3fs",
            time.perf_counter() - engine_started_at,
            crop_seconds,
        )
    selected_fields = tuple(fields)
    ocr_fields: dict[str, dict[str, Any]] = {}
    field_seconds: dict[str, float] = {}

    samples = [] if include_cells else None
    for field in selected_fields:
        field_started_at = time.perf_counter()
        field_meta = metadata["fields"].get(field)
        if not field_meta:
            continue
        if field == "sub_judgement_table":
            column_values, column_confidences, table_backend, retried = _read_judgements(
                source_image, field_meta, engine, debug_input, samples
            )
            logger.debug(
                "[Recognize] Judgement OCR result: backend=%s values=%s",
                table_backend,
                column_values,
            )
            ocr_fields[field] = {
                "items": [],
                "text": "",
                "column_values": column_values,
                "column_confidences": column_confidences,
            }
            if debug_metadata:
                ocr_fields[field]["crop"] = debug_metadata["fields"][field]["path"]
                ocr_fields[field]["prepared"] = (
                    str(debug_input / f"{field}.png") if retried else ocr_fields[field]["crop"]
                )
            field_seconds[field] = time.perf_counter() - field_started_at
            continue

        prepared = prepare_ocr_image_data(field_meta["image"], field)
        if debug_input:
            prepared.save(debug_input / f"{field}.png")
        items = engine.read(prepared)
        ocr_fields[field] = {
            "items": items,
            "text": joined_text(items),
        }
        if debug_metadata:
            ocr_fields[field].update(
                crop=debug_metadata["fields"][field]["path"], prepared=str(debug_input / f"{field}.png")
            )
        field_seconds[field] = time.perf_counter() - field_started_at

    logger.info(
        "[Recognize] Score OCR timing: layout=%s crop=%.3fs fields=%s total=%.3fs",
        metadata.get("layout", "arcade"),
        crop_seconds,
        ", ".join(f"{field}={seconds:.3f}s" for field, seconds in field_seconds.items()),
        time.perf_counter() - started_at,
    )

    public_metadata = {
        "layout": metadata.get("layout", "arcade"),
        "screen": metadata["screen"],
        "fields": {
            name: {key: value for key, value in field.items() if key not in ("image", "grid_points")}
            for name, field in metadata["fields"].items()
        },
    }
    return {
        "timing": {
            "crop": crop_seconds,
            "engine": engine_seconds,
            "fields": field_seconds,
            "total": time.perf_counter() - started_at,
        },
        **({"cell_samples": samples} if include_cells else {}),
        "source": "memory",
        "crop_metadata": debug_metadata or public_metadata,
        "ocr_fields": ocr_fields,
        "parsed": parse_result(ocr_fields),
    }


def process_image(
    image_path: str | Path,
    crop_output_dir: str | Path,
    fields: Iterable[str],
    engine: PaddleOcrEngine,
) -> dict[str, Any]:
    """Diagnostic file adapter; recognition uses the same production pipeline."""
    import shutil

    output = Path(crop_output_dir) / Path(image_path).stem
    if output.exists():
        shutil.rmtree(output)
    with Image.open(image_path) as image:
        result = process_image_data(image, fields, engine, debug_output_dir=output)
    result["source"] = str(image_path)
    result["crop_metadata"]["source"] = str(image_path)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="OCR maimai result-screen field crops.")
    parser.add_argument("images", nargs="+", help="Image files or directories.")
    parser.add_argument(
        "-o", "--output-dir", default="data/score_cropper_debug", help="Crop and OCR debug output directory."
    )
    parser.add_argument("--lang", default="japan", help="PaddleOCR language, for example japan, en, ch.")
    parser.add_argument("--fields", default=",".join(OCR_FIELDS), help="Comma-separated field names to OCR.")
    parser.add_argument("--pretty", action="store_true", help="Print a compact human-readable summary.")
    args = parser.parse_args()

    fields = tuple(item.strip() for item in args.fields.split(",") if item.strip())
    engine = PaddleOcrEngine(lang=args.lang)
    results = [process_image(path, args.output_dir, fields, engine) for path in iter_images(args.images)]

    if args.pretty:
        for result in results:
            parsed = result["parsed"]
            print(result["source"])
            print(f"  title: {parsed.get('title')}")
            print(f"  achievement: {parsed.get('achievement')}")
            print(f"  sub_judgement: {parsed.get('sub_judgement')}")
    else:
        print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
