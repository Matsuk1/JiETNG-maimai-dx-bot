#!/usr/bin/env python3
"""Manage cropper models and select an in-memory crop strategy."""

from __future__ import annotations

import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import argparse
import gc
import json
import logging
import os
import shutil
import threading
import time
from typing import Iterable

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageOps

from modules.score_recognition.crop_geometry import (
    Box,
    LowConfidencePhotoCropError,
    _box_from_quad,
    _warp_quad,
)
from modules.score_recognition.dxnet_fields import dxnet_result_field_boxes, is_dxnet_result_screenshot
from modules.score_recognition.photo_fields import (
    detect_main_achievement,
    detect_main_title,
    detect_result_screen,
    detect_sub_judgement_table,
    detect_sub_screen,
    is_complete_sub_judgement_table,
    main_content_box,
    main_screen_model_field_boxes,
    relative_box,
)
from modules.score_recognition.pose_grid import MIN_VISIBILITY

_CROPPER_MODEL = None
_CROPPER_MODEL_UNAVAILABLE = False
_MAIN_SCREEN_MODEL = None
_MAIN_SCREEN_MODEL_UNAVAILABLE = False
_MODEL_LOCK = threading.Lock()
_MODELS_LAST_USED = 0.0
CROPPER_IDLE_SECONDS = max(0, float(os.getenv("JIETNG_CROPPER_IDLE_SECONDS", "0")))

PHOTO_CROP_MIN_KEYPOINT_CONFIDENCE = max(
    0.0,
    min(1.0, float(os.getenv("JIETNG_PHOTO_CROP_MIN_KEYPOINT_CONFIDENCE", "0.55"))),
)

PHOTO_CROP_STRONG_KEYPOINT_CONFIDENCE = 0.85
PHOTO_CROP_TOP_EDGE_MARGIN_RATIO = 0.02
_TABLE_PREDICT_OPTIONS = {"rect": False, "max_det": 1, "device": "cpu"}


def _warm_cropper_predictor(loader) -> None:
    model = loader()
    if model is None:
        raise RuntimeError('YOLO cropper model is unavailable')
    options = _TABLE_PREDICT_OPTIONS if loader is _load_cropper_model else {}
    model.predict(np.zeros((640, 640, 3), dtype=np.uint8), imgsz=640, conf=0.15, verbose=False, **options)


def warm_cropper_models() -> None:
    """Initialize both predictors, letting either one succeed independently."""
    global _MODELS_LAST_USED, _CROPPER_MODEL_UNAVAILABLE, _MAIN_SCREEN_MODEL_UNAVAILABLE
    with _MODEL_LOCK:
        failed = False
        try:
            for loader in (_load_cropper_model, _load_main_screen_model):
                try:
                    _warm_cropper_predictor(loader)
                except Exception:
                    failed = True
                    logging.getLogger(__name__).exception('[Recognize] YOLO predictor warmup failed')
            if failed:
                _CROPPER_MODEL_UNAVAILABLE = _MAIN_SCREEN_MODEL_UNAVAILABLE = False
                raise RuntimeError('YOLO warmup incomplete; next request will retry')
        finally:
            _MODELS_LAST_USED = time.monotonic()


def cleanup_cropper_memory(*, pressure: bool = False) -> bool:
    """Under pressure drop references only. The caller collects all models together."""
    global _CROPPER_MODEL, _MAIN_SCREEN_MODEL, _MODELS_LAST_USED
    global _CROPPER_MODEL_UNAVAILABLE, _MAIN_SCREEN_MODEL_UNAVAILABLE
    if not pressure and CROPPER_IDLE_SECONDS <= 0:
        return False
    if not _MODEL_LOCK.acquire(blocking=False):
        return False
    try:
        if not pressure and time.monotonic() - _MODELS_LAST_USED < CROPPER_IDLE_SECONDS:
            return False
        if _CROPPER_MODEL is None and _MAIN_SCREEN_MODEL is None:
            return False
        reload_cropper = _CROPPER_MODEL is not None
        reload_main = _MAIN_SCREEN_MODEL is not None
        _CROPPER_MODEL = _MAIN_SCREEN_MODEL = None
        if pressure:
            return True
        gc.collect()
        try:
            failed = False
            for needed, loader in (
                (reload_cropper, _load_cropper_model),
                (reload_main, _load_main_screen_model),
            ):
                if needed:
                    try:
                        _warm_cropper_predictor(loader)
                    except Exception:
                        failed = True
                        logging.getLogger(__name__).exception(
                            '[Recognize] Idle YOLO predictor rebuild failed'
                        )
            if failed:
                # Transient failures must not disable models permanently.
                _CROPPER_MODEL_UNAVAILABLE = _MAIN_SCREEN_MODEL_UNAVAILABLE = False
                logging.getLogger(__name__).warning(
                    '[Recognize] Idle YOLO rebuild incomplete; next request will retry'
                )
            else:
                logging.getLogger(__name__).info('[Recognize] Rebuilt idle YOLO models')
        finally:
            _MODELS_LAST_USED = time.monotonic()
        return True
    finally:
        _MODEL_LOCK.release()


def _load_cropper_model():
    global _CROPPER_MODEL, _CROPPER_MODEL_UNAVAILABLE
    if _CROPPER_MODEL_UNAVAILABLE:
        return None
    if _CROPPER_MODEL is not None:
        return _CROPPER_MODEL

    model_path = Path(__file__).with_name("judgement_table.pt")
    if not model_path.exists():
        _CROPPER_MODEL_UNAVAILABLE = True
        return None

    try:
        os.environ.setdefault(
            "MPLCONFIGDIR",
            str(Path(os.getenv("TMPDIR", "/tmp")) / "jietng_matplotlib"),
        )
        from ultralytics import YOLO

        _CROPPER_MODEL = YOLO(str(model_path))
    except Exception:
        _CROPPER_MODEL_UNAVAILABLE = True
        return None
    return _CROPPER_MODEL


def _load_main_screen_model():
    global _MAIN_SCREEN_MODEL, _MAIN_SCREEN_MODEL_UNAVAILABLE
    if _MAIN_SCREEN_MODEL_UNAVAILABLE:
        return None
    if _MAIN_SCREEN_MODEL is not None:
        return _MAIN_SCREEN_MODEL

    model_path = Path(__file__).with_name("main_screen.pt")
    if not model_path.exists():
        _MAIN_SCREEN_MODEL_UNAVAILABLE = True
        return None

    try:
        os.environ.setdefault(
            "MPLCONFIGDIR",
            str(Path(os.getenv("TMPDIR", "/tmp")) / "jietng_matplotlib"),
        )
        from ultralytics import YOLO

        _MAIN_SCREEN_MODEL = YOLO(str(model_path))
    except Exception:
        _MAIN_SCREEN_MODEL_UNAVAILABLE = True
        return None
    return _MAIN_SCREEN_MODEL


def _predict_keypoints(loader, image, **options):
    """Keep weights warm without retaining a photo through the last YOLO batch."""
    global _MODELS_LAST_USED
    with _MODEL_LOCK:
        model = None
        try:
            model = loader()
            if model is None:
                return None
            prediction = model.predict(image, imgsz=640, conf=0.15, verbose=False, **options)[0]
            return getattr(prediction, "keypoints", None)
        except Exception:
            logging.getLogger(__name__).debug("Pose prediction unavailable", exc_info=True)
            return None
        finally:
            _MODELS_LAST_USED = time.monotonic()
            predictor = getattr(model, "predictor", None)
            # Ultralytics initializes these per-input fields on each predict().
            for name in ("dataset", "batch", "results", "plotted_img"):
                if hasattr(predictor, name):
                    setattr(predictor, name, None)


def _pose_candidates(keypoints, size: tuple[int, int]) -> Iterable[tuple[int, np.ndarray, Box, float]]:
    """Yield valid quads before applying the screen or table geometry thresholds."""
    points_tensor = getattr(keypoints, "xy", None)
    if points_tensor is None:
        return
    width, height = size
    for index, raw_points in enumerate(points_tensor):
        points = np.asarray(raw_points.cpu(), dtype=np.float32)
        if points.shape != (4, 2) or not np.isfinite(points).all():
            continue
        box = _box_from_quad(points, width, height)
        if box.width <= 0 or box.height <= 0:
            continue
        aspect = box.width / max(1, box.height)
        yield index, points, box, aspect


def _main_screen_pose_image(image: Image.Image) -> tuple[Box | None, Image.Image | None]:
    keypoints = _predict_keypoints(_load_main_screen_model, image)
    confidence_tensor = getattr(keypoints, "conf", None)
    width, height = image.size
    image_area = max(1, width * height)
    candidates: list[tuple[float, Box, np.ndarray]] = []
    saw_low_confidence_candidate = False
    for index, points, box, aspect in _pose_candidates(keypoints, image.size):
        area_ratio = (box.width * box.height) / image_area
        if aspect < 1.8 or area_ratio < 0.025:
            continue

        if confidence_tensor is not None:
            point_confidences = np.asarray(
                confidence_tensor[index].cpu(),
                dtype=np.float32,
            ).reshape(-1)
            if (
                len(point_confidences) != 4
                or not np.isfinite(point_confidences).all()
                or float(point_confidences.min()) < PHOTO_CROP_MIN_KEYPOINT_CONFIDENCE
            ):
                saw_low_confidence_candidate = True
                continue
            confidence = float(point_confidences.mean())
        else:
            confidence = 0.5

        score = confidence * 10.0 + min(aspect, 5.0) * 0.35 + min(area_ratio * 10.0, 2.0)
        candidates.append((score, box, points))

    # Rank small coordinate arrays before allocating any full-size warped crops.
    for _, box, points in sorted(candidates, key=lambda item: item[0], reverse=True):
        warped = _warp_main_screen_quad(image, points)
        if warped is None:
            continue
        if warped.width >= 1.8 * max(1, warped.height):
            return box, warped
        warped.close()
    if saw_low_confidence_candidate:
        raise LowConfidencePhotoCropError("main-screen keypoint confidence is too low")
    return None, None


def detect_main_screen_with_cropper_model(
    image: Image.Image,
) -> tuple[Box | None, Image.Image | None]:
    return _main_screen_pose_image(image)


def _warp_main_screen_quad(image: Image.Image, points: np.ndarray) -> Image.Image | None:
    return _warp_quad(
        image,
        points,
        expand_table_edges=True,
        edge_expansion={
            "top": 0.002,
            "bottom": 0.045,
            "left_top": 0.026,
            "left_bottom": 0.040,
            "right": 0.006,
        },
    )


def detect_sub_judgement_table_with_cropper_model(
    image: Image.Image,
) -> tuple[Box | None, np.ndarray | None, str, Image.Image | None]:
    """Retain the original grid coordinates alongside the rectified table for fallback OCR."""
    keypoints = _predict_keypoints(_load_cropper_model, image, **_TABLE_PREDICT_OPTIONS)
    missing = (None, None, "cropper_pt_missing", None)
    xy = getattr(keypoints, "xy", None)
    if xy is None or not len(xy):
        return missing
    # max_det=1. The first four points are the frame; the remaining 36
    # intersections use the original photo coordinates, not the warped crop.
    xy = np.asarray(xy[0].cpu(), dtype=np.float32)
    if xy.shape not in ((4, 2), (40, 2)) or not np.isfinite(xy[:4]).all():
        return missing
    if getattr(keypoints, "conf", None) is None:
        return missing
    confidence = np.asarray(keypoints.conf[0].cpu(), dtype=np.float32).reshape(-1)
    if len(confidence) != len(xy) or not np.isfinite(confidence[:4]).all():
        return missing
    points = xy[:4]
    grid = None
    if len(xy) == 40:
        grid = np.column_stack((xy[4:], confidence[4:])).reshape(6, 6, 3)
        grid[~np.isfinite(grid).all(axis=2)] = 0

    low = confidence[:4] <= MIN_VISIBILITY
    if low.any():
        top_margin = image.height * PHOTO_CROP_TOP_EDGE_MARGIN_RATIO
        clipped_top = not low[2:].any() and np.all(points[low, 1] <= top_margin)
        numeric = _numeric_envelope(grid, clipped_top)
        if numeric is not None:
            points = numeric
        elif not (clipped_top and np.all(confidence[2:4] >= PHOTO_CROP_STRONG_KEYPOINT_CONFIDENCE)):
            raise LowConfidencePhotoCropError("judgement-table keypoint confidence is too low")

    box = _box_from_quad(points, image.width, image.height)
    center_y_ratio = (box.top + box.bottom) / (2 * image.height)
    if box.height <= 0 or center_y_ratio > 0.42 or box.width / box.height < 1.45:
        return missing
    warped = _warp_quad(image, points)
    if warped is None:
        return missing
    return box, grid, "cropper_pt_pose_warp", warped


def _numeric_envelope(grid, clipped_top):
    if grid is None:
        return None
    visible = grid[:, :, 2] > MIN_VISIBILITY
    if not visible.all() and not clipped_top:
        return None
    borders = np.flatnonzero(visible[:, 0] & visible[:, -1])
    if len(borders) < 2 or not _has_visible_grid(grid):
        return None
    first, last = borders[0], borders[-1]
    return grid[[first, first, last, last], [0, -1, -1, 0], :2]


def _has_visible_grid(grid):
    if grid is None:
        return False
    visible = grid[:, :, 2] > MIN_VISIBILITY
    pairs = visible[:, :-1] & visible[:, 1:]
    return bool((pairs[:-1] & pairs[1:]).any())


def enhance_judgement_table_for_ocr(image: Image.Image) -> Image.Image:
    rgb = np.asarray(image if image.mode == "RGB" else image.convert("RGB"))
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)
    lightness, channel_a, channel_b = cv2.split(lab)
    clahe = cv2.createCLAHE(clipLimit=1.08, tileGridSize=(8, 4))
    lightness = clahe.apply(lightness)
    clahe_rgb = cv2.cvtColor(cv2.merge((lightness, channel_a, channel_b)), cv2.COLOR_LAB2RGB)
    blended = cv2.addWeighted(rgb, 0.86, clahe_rgb, 0.14, 0)

    image = Image.fromarray(blended, "RGB")
    image = ImageEnhance.Contrast(image).enhance(1.30)
    image = ImageEnhance.Sharpness(image).enhance(1.42)
    return image.filter(ImageFilter.UnsharpMask(radius=0.8, percent=55, threshold=4))


def sharpen_for_ocr(image: Image.Image, field_name: str | None = None) -> Image.Image:
    image = ImageOps.exif_transpose(image).convert("RGB")
    if field_name == "sub_judgement_table":
        return enhance_judgement_table_for_ocr(image)
    image = ImageEnhance.Contrast(image).enhance(1.35)
    image = ImageEnhance.Sharpness(image).enhance(1.45)
    return image


def _dxnet_fields_in_memory(image: Image.Image) -> dict:
    field_boxes = dxnet_result_field_boxes(image)
    fields = {}
    for name, field_box in field_boxes.items():
        fields[name] = {
            "image": sharpen_for_ocr(image.crop(field_box.to_tuple()), name),
            "left": field_box.left,
            "top": field_box.top,
            "right": field_box.right,
            "bottom": field_box.bottom,
            "detector": "dxnet_blue_grid_anchor",
            "layout_hint": "dxnet" if name == "sub_judgement_table" else None,
        }
    return {
        "layout": "dxnet",
        "screen": {
            "left": 0,
            "top": 0,
            "right": image.width,
            "bottom": image.height,
            "width": image.width,
            "height": image.height,
        },
        "fields": fields,
    }


def crop_result_fields_in_memory(
    source_image: Image.Image,
    *,
    debug_images: dict | None = None,
    layout_override: str | None = None,
) -> dict:
    """Crop only OCR fields without creating debug files."""
    image = ImageOps.exif_transpose(source_image)
    if image.mode != "RGB":
        image = image.convert("RGB")
    if layout_override not in {None, "dxnet"}:
        raise ValueError(f"Unsupported score layout override: {layout_override}")
    if layout_override == "dxnet" or is_dxnet_result_screenshot(image):
        if debug_images is not None:
            debug_images["screen"] = image.copy()
        return _dxnet_fields_in_memory(image)
    screen = detect_result_screen(image)
    main_source = image
    try:
        main_screen_box, main_screen_image = detect_main_screen_with_cropper_model(image)
    except LowConfidencePhotoCropError:
        logging.getLogger(__name__).info(
            "[Recognize] Main-screen crop confidence too low; switching directly to DX NET"
        )
        if debug_images is not None:
            debug_images["screen"] = image.copy()
        return _dxnet_fields_in_memory(image)
    if main_screen_image is not None:
        main_source = main_screen_image
        screen = Box(0, 0, main_source.width, main_source.height)
        main_title, main_achievement = main_screen_model_field_boxes(
            screen,
            main_source.width,
            main_source.height,
        )
    else:
        main_achievement = detect_main_achievement(main_source, screen)
        main_title = detect_main_title(main_source, screen, main_achievement)
    main_screen_only = image.height <= image.width * 1.16
    sub_judgement_table = None
    sub_judgement_image = None
    grid = None
    sub_judgement_detector = "blue_grid"
    if not main_screen_only:
        try:
            candidate, grid, detector, warped_table = detect_sub_judgement_table_with_cropper_model(image)
        except LowConfidencePhotoCropError:
            logging.getLogger(__name__).info(
                "[Recognize] Judgement-table crop confidence too low; switching directly to DX NET"
            )
            if debug_images is not None:
                debug_images["screen"] = image.copy()
            return _dxnet_fields_in_memory(image)
        if is_complete_sub_judgement_table(candidate) or _has_visible_grid(grid):
            sub_judgement_table = candidate
            sub_judgement_image = warped_table
            sub_judgement_detector = detector
        else:
            sub_screen = detect_sub_screen(image)
            fallback_table = detect_sub_judgement_table(image, sub_screen)
            if is_complete_sub_judgement_table(fallback_table):
                sub_judgement_table = fallback_table
            if sub_screen.bottom < image.height * 0.08:
                # A portrait photo can still contain only the round main screen.
                # Rescan from near the top instead of treating its upper half as a
                # cabinet sub-monitor and shifting every main-screen field down.
                if main_screen_image is None:
                    screen = detect_result_screen(image, main_screen_only=True)
                    main_achievement = detect_main_achievement(image, screen)
                    main_title = detect_main_title(image, screen, main_achievement)

    if main_title is None:
        main_title = relative_box(screen, (0.285, 0.222, 0.790, 0.282)).clamp(
            main_source.width,
            main_source.height,
        )
        title_detector = (
            "main_screen_pt_fallback_relative" if main_screen_image is not None else "fallback_relative"
        )
    else:
        title_detector = "main_screen_pt_title_bar" if main_screen_image is not None else "title_bar"

    if main_achievement is None:
        main_achievement = relative_box(screen, (0.055, 0.300, 0.650, 0.395)).clamp(
            main_source.width,
            main_source.height,
        )
        achievement_detector = (
            "main_screen_pt_fallback_relative" if main_screen_image is not None else "fallback_relative"
        )
    else:
        achievement_detector = (
            "main_screen_pt_achievement_digits" if main_screen_image is not None else "achievement_digits"
        )

    field_boxes = {
        "main_title": (main_title, title_detector),
        "main_achievement": (main_achievement, achievement_detector),
    }
    if sub_judgement_table is not None:
        field_boxes["sub_judgement_table"] = (sub_judgement_table, sub_judgement_detector)

    fields = {}
    for name, (field_box, detector) in field_boxes.items():
        crop_source = main_source if name in {"main_title", "main_achievement"} else image
        crop_image = crop_source.crop(field_box.to_tuple())
        if name == "sub_judgement_table" and sub_judgement_image is not None:
            crop_image = sub_judgement_image
        fields[name] = {
            "image": sharpen_for_ocr(crop_image, name),
            "left": field_box.left,
            "top": field_box.top,
            "right": field_box.right,
            "bottom": field_box.bottom,
            "detector": detector,
            "layout_hint": (
                "cropper_pt_pose_warp"
                if name == "sub_judgement_table" and detector == "cropper_pt_pose_warp"
                else "main_screen_pt_pose_warp"
                if name in {"main_title", "main_achievement"} and main_screen_image is not None
                else None
            ),
        }

    if debug_images is not None:
        debug_images["screen"] = main_source.crop(screen.to_tuple())
        debug_images["main_content"] = main_source.crop(
            main_content_box(screen).clamp(main_source.width, main_source.height).to_tuple()
        )
        if main_screen_image is not None:
            debug_images["main_screen_rectified"] = main_screen_image.copy()
        if sub_judgement_table is not None:
            debug_images["sub_screen"] = image.crop(sub_judgement_table.to_tuple())

    if sub_judgement_image is not None and grid is not None:
        fields["sub_judgement_table"]["grid_points"] = grid.tolist()

    return {
        "main_screen": {
            "left": main_screen_box.left,
            "top": main_screen_box.top,
            "right": main_screen_box.right,
            "bottom": main_screen_box.bottom,
            "width": main_screen_box.width,
            "height": main_screen_box.height,
            "detector": "main_screen_pt_pose_warp",
        }
        if main_screen_box is not None
        else None,
        "screen": {
            "left": screen.left,
            "top": screen.top,
            "right": screen.right,
            "bottom": screen.bottom,
            "width": screen.width,
            "height": screen.height,
        },
        "fields": fields,
    }


def save_crop_debug(source_image, metadata, output, *, debug_images=None):
    """Serialize production crops and diagnostics without re-running detection."""
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    overlay = ImageOps.exif_transpose(source_image).convert("RGB")
    draw = ImageDraw.Draw(overlay)
    result = {key: value for key, value in metadata.items() if key != "fields"}
    result["fields"] = {}
    for name, field in metadata["fields"].items():
        path = output / f"{name}.png"
        field["image"].save(path)
        result["fields"][name] = {
            **{key: value for key, value in field.items() if key != "image"},
            "path": str(path),
        }
        # Main-screen field coordinates refer to the rectified image.
        if field.get("layout_hint") != "main_screen_pt_pose_warp":
            box = (field["left"], field["top"], field["right"], field["bottom"])
            draw.rectangle(box, outline=(255, 80, 0), width=2)
            draw.text((box[0] + 4, box[1] + 4), name, fill=(255, 255, 255))
    for name, image in (debug_images or {}).items():
        image.save(output / f"{name}.png")
    overlay.save(output / "debug_overlay.png")
    with (output / "metadata.json").open("w", encoding="utf-8") as file:
        json.dump(result, file, ensure_ascii=False, indent=2)
    return result


def crop_result_fields(image_path: str | os.PathLike[str], output_dir: str | os.PathLike[str]) -> dict:
    """File-based diagnostic adapter for the production cropper."""
    source = Path(image_path)
    output = Path(output_dir) / source.stem
    if output.exists():
        shutil.rmtree(output)
    with Image.open(source) as image:
        debug_images = {}
        metadata = crop_result_fields_in_memory(image, debug_images=debug_images)
        metadata["source"] = str(source)
        return save_crop_debug(image, metadata, output, debug_images=debug_images)


def iter_images(paths: Iterable[str]) -> Iterable[Path]:
    for raw in paths:
        path = Path(raw)
        if path.is_dir():
            for item in sorted(path.iterdir()):
                if item.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}:
                    yield item
        else:
            yield path


def main() -> int:
    parser = argparse.ArgumentParser(description="Crop maimai result-screen fields for OCR prototyping.")
    parser.add_argument("images", nargs="+", help="Image files or directories.")
    parser.add_argument("-o", "--output-dir", default="data/score_cropper_debug", help="Output directory.")
    parser.add_argument("--json", action="store_true", help="Print JSON metadata to stdout.")
    args = parser.parse_args()

    results = []
    for image_path in iter_images(args.images):
        results.append(crop_result_fields(image_path, args.output_dir))

    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
    else:
        for item in results:
            print(f"{item['source']} -> {Path(args.output_dir) / Path(item['source']).stem}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
