"""PaddleOCR backend settings, image preparation and model execution."""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageEnhance, ImageFilter, ImageOps

from modules.score_recognition.ocr_text import extract_ocr_items

PROJECT_ROOT = Path(__file__).resolve().parents[2]
logger = logging.getLogger(__name__)

os.environ.setdefault("PADDLE_PDX_CACHE_HOME", str(PROJECT_ROOT / ".paddle-home" / "paddlex"))
os.environ.setdefault("MPLCONFIGDIR", "/tmp/jietng-matplotlib")
os.environ.setdefault("PADDLE_PDX_MODEL_SOURCE", "huggingface")
OCR_CPU_THREADS = max(1, int(os.getenv("JIETNG_OCR_CPU_THREADS", "4")))
OCR_ENABLE_MKLDNN = os.getenv("JIETNG_OCR_ENABLE_MKLDNN", "0") == "1"

for _flag in ("PADDLE_PDX_ENABLE_MKLDNN_BYDEFAULT", "FLAGS_use_onednn", "FLAGS_use_mkldnn"):
    os.environ[_flag] = "1" if OCR_ENABLE_MKLDNN else "0"

for _flag in ("PADDLE_PDX_CPU_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_flag, str(OCR_CPU_THREADS))

os.environ.setdefault("FLAGS_enable_pir_api", "0")
OCR_MODEL_NAMES = ("PP-OCRv6_small_det", "PP-OCRv6_small_rec")
DIGIT_MODEL_DIR = Path(__file__).resolve().parent / "judgement_digits"
MAX_PREPARED_PIXELS = 40_000_000
SUB_JUDGEMENT_COLUMN_OCR_SCALE = 5


def enhance_judgement_color_contrast(image: Image.Image) -> Image.Image:
    """Boost low-contrast colored judgement digits after table cropping."""
    arr = np.asarray(image.convert("RGB")).astype(np.int16)
    r = arr[:, :, 0]
    g = arr[:, :, 1]
    b = arr[:, :, 2]
    maximum = arr.max(axis=2)
    minimum = arr.min(axis=2)
    brightness = (r + g + b) / 3
    blue_line = (b >= 90) & (g >= 45) & (b >= r + 18) & (brightness >= 42) & (brightness <= 215)
    row_label = (b >= 70) & (r <= 85) & (g <= 120) & (b >= r + 22) & (brightness <= 145)
    protected = blue_line | row_label

    pink = (r > 105) & (b > 70) & (g < r * 0.82) & (g < b * 0.95) & ~protected
    green = (g > 85) & (g > r * 1.06) & (g > b * 1.04) & ~protected
    gray = ((maximum - minimum) <= 30) & (maximum >= 58) & (maximum <= 220) & ~protected
    light = (minimum >= 205) & ~protected

    arr[:, :, 0][pink] = np.minimum(255, (r[pink] * 1.10).astype(np.int16))
    arr[:, :, 1][pink] = np.maximum(0, (g[pink] * 0.45).astype(np.int16))
    arr[:, :, 2][pink] = np.minimum(255, (b[pink] * 1.02).astype(np.int16))

    arr[:, :, 0][green] = np.maximum(0, (r[green] * 0.50).astype(np.int16))
    arr[:, :, 1][green] = np.minimum(255, (g[green] * 1.16).astype(np.int16))
    arr[:, :, 2][green] = np.maximum(0, (b[green] * 0.58).astype(np.int16))

    gray_value = np.maximum(0, (minimum[gray] * 0.55).astype(np.int16))
    arr[:, :, 0][gray] = gray_value
    arr[:, :, 1][gray] = gray_value
    arr[:, :, 2][gray] = gray_value

    arr[:, :, 0][light] = np.minimum(255, (r[light] * 1.05).astype(np.int16))
    arr[:, :, 1][light] = np.minimum(255, (g[light] * 1.05).astype(np.int16))
    arr[:, :, 2][light] = np.minimum(255, (b[light] * 1.05).astype(np.int16))

    return Image.fromarray(arr.astype(np.uint8), "RGB")


def prepare_ocr_image_data(source_image: Image.Image, field: str) -> Image.Image:
    image = ImageOps.exif_transpose(source_image)
    if image.mode != "RGB":
        image = image.convert("RGB")
    scale = (
        SUB_JUDGEMENT_COLUMN_OCR_SCALE
        if field == "sub_judgement_column"
        else 3
        if field == "sub_judgement_table"
        else 2
    )
    if image.width * image.height * scale**2 > MAX_PREPARED_PIXELS:
        raise ValueError("Upscaled OCR field exceeds the pixel limit")
    image = image.resize((image.width * scale, image.height * scale), Image.Resampling.LANCZOS)

    if field == "sub_judgement_column":
        pass
    elif field in {"main_achievement", "rating", "dx_score", "max_combo", "judgement", "level"}:
        image = ImageEnhance.Contrast(image).enhance(1.65)
        image = ImageEnhance.Sharpness(image).enhance(1.75)
    else:
        image = ImageEnhance.Contrast(image).enhance(1.35)
        image = ImageEnhance.Sharpness(image).enhance(1.45)

    image = image.filter(ImageFilter.SHARPEN)
    return image


class PaddleOcrEngine:
    def __init__(self, lang: str = "japan") -> None:
        if sys.platform == "darwin":
            # On macOS, loading Paddle first can break torchvision's native NMS
            # operator used by the judgement detector during a warm start.
            try:
                import torchvision  # noqa: F401
            except (ImportError, OSError, RuntimeError):
                logger.warning("[Recognize] Could not preload torchvision", exc_info=True)
        try:
            from paddleocr import PaddleOCR
        except ImportError as exc:
            raise RuntimeError(
                "PaddleOCR is not installed. Install it in the test environment with: "
                "python3 -m pip install paddlepaddle paddleocr"
            ) from exc

        detection_model, recognition_model = OCR_MODEL_NAMES
        model_kwargs = {
            "text_detection_model_name": detection_model,
            "text_recognition_model_name": recognition_model,
        }
        self.model_names = (detection_model, recognition_model)
        self._direct_recognition_error_logged = False
        self._digit_recognizer = None
        self._digit_unavailable = False
        detection_max_side = int(os.getenv("JIETNG_OCR_DET_MAX_SIDE", "1280"))
        if detection_max_side < 32:
            raise ValueError("JIETNG_OCR_DET_MAX_SIDE must be at least 32")

        # Supported runtime is pinned to PaddleOCR 3.7.x in requirements.txt.
        # Do not retry initialization failures as legacy API incompatibilities.
        logger.info(
            "[Recognize] OCR runtime: threads=%s onednn=%s models=%s",
            OCR_CPU_THREADS,
            OCR_ENABLE_MKLDNN,
            self.model_names,
        )
        self.ocr = PaddleOCR(
            **model_kwargs,
            use_doc_orientation_classify=False,
            use_doc_unwarping=False,
            use_textline_orientation=False,
            # Column fallback can upscale a table by 3x and then 5x. Bound
            # detector work; PaddleOCR still crops recognition text from the
            # original image and returns boxes in its original coordinates.
            text_det_limit_side_len=detection_max_side,
            text_det_limit_type="max",
            enable_mkldnn=OCR_ENABLE_MKLDNN,
            cpu_threads=OCR_CPU_THREADS,
        )

    def read(self, image_source: str | Path | Image.Image) -> list[dict[str, Any]]:
        if isinstance(image_source, Image.Image):
            import numpy as np

            source = np.asarray(image_source if image_source.mode == "RGB" else image_source.convert("RGB"))
        else:
            source = str(image_source)
        try:
            return extract_ocr_items(self.ocr.predict(source))
        except Exception as exc:
            source_name = (
                str(image_source) if not isinstance(image_source, Image.Image) else "in-memory image"
            )
            raise RuntimeError(f"OCR failed for {source_name}: {exc}") from exc

    def read_digit_cells(self, images: list[Image.Image]) -> list[dict[str, Any]] | None:
        """Only for numeric cabinet cells cut by the 40-point model."""
        if not images:
            return []
        if self._digit_unavailable:
            return self.read_cropped_lines(images)
        try:
            if self._digit_recognizer is None:
                from paddleocr import TextRecognition

                # Never substitute a downloaded general recognizer for the
                # bundled 11-class CTC weights. The engine owns this predictor.
                for name in ("inference.json", "inference.pdiparams", "inference.yml"):
                    if not (DIGIT_MODEL_DIR / name).is_file():
                        raise FileNotFoundError(DIGIT_MODEL_DIR / name)
                self._digit_recognizer = TextRecognition(
                    model_name=OCR_MODEL_NAMES[1],
                    model_dir=str(DIGIT_MODEL_DIR),
                    enable_mkldnn=OCR_ENABLE_MKLDNN,
                    cpu_threads=OCR_CPU_THREADS,
                )
                logger.info("[Recognize] Loaded cabinet digit model from %s", DIGIT_MODEL_DIR)
            return self._predict_lines(self._digit_recognizer, images)
        except Exception as exc:
            # Do not repeat a failed model load for every cell or request.
            # A bad input batch alone must not disable future digit recognition.
            self._digit_unavailable = self._digit_recognizer is None
            logger.warning("[Recognize] Digit OCR unavailable, using general OCR: %s", exc)
            return self.read_cropped_lines(images)

    def read_cropped_lines(
        self,
        images: list[Image.Image],
    ) -> list[dict[str, Any]] | None:
        """Run recognition directly when text bounds are already known."""
        try:
            pipeline = getattr(self.ocr, "paddlex_pipeline", None)
            recognizer = None
            visited: set[int] = set()
            while pipeline is not None and id(pipeline) not in visited:
                visited.add(id(pipeline))
                recognizer = getattr(pipeline, "text_rec_model", None)
                if recognizer is not None:
                    break
                pipeline = getattr(pipeline, "_pipeline", None)
            if recognizer is None:
                raise AttributeError("PaddleOCR text recognition model is unavailable")
            return self._predict_lines(recognizer, images)
        except Exception as exc:
            if not self._direct_recognition_error_logged:
                logger.warning(
                    "[Recognize] Direct cropped-text recognition unavailable; using detector fallback: %s",
                    exc,
                )
                self._direct_recognition_error_logged = True
            return None

    @staticmethod
    def _predict_lines(recognizer: Any, images: list[Image.Image]) -> list[dict[str, Any]]:
        # The digit checkpoint was evaluated with RGB inputs in this order.
        outputs = recognizer.predict(
            [np.asarray(image if image.mode == "RGB" else image.convert("RGB")) for image in images],
            batch_size=len(images),
        )
        results: list[dict[str, Any]] = []
        for output in outputs:
            payload = getattr(output, "json", None)
            if callable(payload):
                payload = payload()
            if isinstance(payload, dict):
                payload = payload.get("res", payload)
            if not isinstance(payload, dict) or "rec_text" not in payload:
                raise ValueError("Invalid cropped OCR result")
            results.append(
                {
                    "text": str(payload.get("rec_text", "")),
                    "score": float(payload.get("rec_score", 0.0)),
                }
            )
        if len(results) != len(images):
            raise ValueError("Cropped OCR result count does not match the input batch")
        return results
