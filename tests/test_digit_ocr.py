"""Digit-only cabinet recognition must stay separate from ordinary PaddleOCR."""

import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import yaml
from PIL import Image

from modules.score_recognition import ocr_engine


@pytest.fixture
def predictors(monkeypatch):
    general = Mock()
    digits = Mock()
    factory = Mock()
    factory.return_value.paddlex_pipeline.text_rec_model = general
    monkeypatch.setitem(sys.modules, "torchvision", SimpleNamespace())
    monkeypatch.setitem(sys.modules, "paddleocr", SimpleNamespace(PaddleOCR=factory, TextRecognition=digits))
    return ocr_engine.PaddleOcrEngine(), digits, general


def prediction(text):
    return SimpleNamespace(json={"res": {"rec_text": text, "rec_score": 0.98}})


def test_digit_model_assets_and_decoder():
    directory = ocr_engine.DIGIT_MODEL_DIR
    for file in ("inference.json", "inference.pdiparams"):
        assert (directory / file).stat().st_size > 0
    config = yaml.safe_load((directory / "inference.yml").read_text())
    assert config["Global"]["model_name"] == ocr_engine.OCR_MODEL_NAMES[1]
    assert config["PostProcess"] == {"name": "CTCLabelDecode", "character_dict": list("0123456789")}


def test_digit_recognizer_is_lazy_reused_and_keeps_rgb_order(predictors):
    engine, factory, general = predictors
    general.predict.return_value = [prediction("歌名")]
    cell = Image.new("RGB", (40, 18), (10, 100, 200))
    assert engine.read_cropped_lines([cell])[0]["text"] == "歌名"
    assert engine.read_digit_cells([]) == []
    factory.assert_not_called()
    factory.return_value.predict.return_value = [prediction("45"), prediction("3")]
    for _ in range(2):
        items = engine.read_digit_cells([cell, cell])
        assert [item["text"] for item in items] == ["45", "3"]
    factory.assert_called_once()
    assert factory.call_args.kwargs["model_dir"] == str(ocr_engine.DIGIT_MODEL_DIR)
    batch = factory.return_value.predict.call_args
    assert batch.kwargs["batch_size"] == 2
    assert batch.args[0][0][0, 0].tolist() == [10, 100, 200]
    general.predict.assert_called_once()


def test_failed_digit_initialization_uses_general_recognizer_once_per_batch(predictors):
    engine, factory, general = predictors
    factory.side_effect = RuntimeError("cannot load")
    general.predict.return_value = [prediction("0")]
    for _ in range(2):
        assert engine.read_digit_cells([Image.new("RGB", (20, 8))])[0]["text"] == "0"
    factory.assert_called_once()
    assert general.predict.call_count == 2


def test_incomplete_batch_is_retried_without_shifting_slots(predictors):
    engine, factory, general = predictors
    cells = [Image.new("RGB", (20, 8)) for _ in range(2)]
    factory.return_value.predict.side_effect = [[prediction("5")], [prediction("45"), prediction("3")]]
    general.predict.return_value = [prediction("12"), prediction("0")]
    assert [item["text"] for item in engine.read_digit_cells(cells)] == ["12", "0"]
    assert [item["text"] for item in engine.read_digit_cells(cells)] == ["45", "3"]
    general.predict.assert_called_once()
    factory.assert_called_once()
