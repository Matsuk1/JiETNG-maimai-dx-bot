"""Cabinet grid model contract and integration with legacy judgement OCR."""

from unittest.mock import Mock

import numpy as np
import pytest
from PIL import Image

from modules.score_recognition import cropper, ocr, pose_grid
from shared.score_rules import JUDGEMENT_ROWS, JUDGEMENT_VALUES


@pytest.fixture
def grid():
    x, y = np.meshgrid(20 + 40 * np.arange(6), 20 + 20 * np.arange(6))
    return np.stack((x, y, np.full_like(x, 1)), axis=-1).astype(np.float32)


def test_align_only_with_consistent_horizontal_lines(grid):
    pixels = np.full((160, 260, 3), 255, np.uint8)
    pixels[26] = 0
    np.testing.assert_array_equal(pose_grid.refine_grid(pixels, grid), grid)
    pixels[26:127:20] = 0
    aligned = pose_grid.refine_grid(pixels, grid)
    # The capped contrast score favors the near edge of a high-contrast stroke.
    np.testing.assert_allclose(aligned[:, :, 1], grid[:, :, 1] + 6, atol=0.75)
    np.testing.assert_array_equal(aligned[:, :, 0], grid[:, :, 0])


def test_sparse_grid_one_batch_and_row_major_mapping(monkeypatch, grid):
    grid[2, 2, 2] = 0.1  # Four cells share this intersection.
    pixels = np.full((160, 260, 3), 255, np.uint8)
    for x, y, _ in grid[:-1, :-1].astype(int).reshape(-1, 3):
        pixels[y + 5 : y + 15, x + 12 : x + 18] = 0
    engine = Mock()
    engine.read_digit_cells.return_value = [
        {"text": text, "score": 0.995} for text in ["0", "7", *(["2"] * 18), "9"]
    ]
    monkeypatch.setattr(ocr, "_table_ocr", lambda *args, **kwargs: ({}, {}, "legacy", False))
    values, scores, _, _ = ocr._read_judgements(Image.fromarray(pixels), {"grid_points": grid}, engine, None)
    engine.read_digit_cells.assert_called_once()
    engine.read_cropped_lines.assert_not_called()
    assert len(engine.read_digit_cells.call_args.args[0]) == 21
    assert values["tap"]["critical_perfect"] == 0
    assert values["tap"]["perfect"] == 7
    for row in ("hold", "slide"):
        assert set(values[row]) == {"critical_perfect", "good", "miss"}
    assert values["break"]["miss"] == 9
    assert scores["break"]["miss"] > 0.99


def test_empty_pixels_and_invalid_quads_do_not_become_zero(grid):
    assert pose_grid.crop_grid_cells(Image.new("RGB", (260, 160), "white"), grid) == {}
    image = np.zeros((160, 260, 3), np.uint8)
    quad = grid[[0, 0, 1, 1], [0, 1, 0, 1]]
    assert pose_grid._rectify(image, quad) is None
    quad = quad[[0, 1, 3, 2]]
    quad[0, 0] = -10
    assert pose_grid._rectify(image, quad) is None


def test_clipped_cabinet_retains_four_visible_rows(monkeypatch, grid):
    grid[0, :, 1:] = 0
    model = Mock()
    prediction = Mock()
    xy, conf = Mock(), Mock()
    xy.cpu.return_value = np.vstack(([[5, 0], [235, 0], [235, 130], [5, 130]], grid[:, :, :2].reshape(-1, 2)))
    conf.cpu.return_value = np.r_[0.2, 0.2, 1, 1, grid[:, :, 2].ravel()]
    prediction.keypoints.xy = [xy]
    prediction.keypoints.conf = [conf]
    model.predict.return_value = [prediction]
    monkeypatch.setattr(cropper, "_load_cropper_model", lambda: model)
    source = Image.new("RGB", (260, 500))
    _, points, layout, table = cropper.detect_sub_judgement_table_with_cropper_model(source)
    np.testing.assert_array_equal(grid, points)
    assert model.predict.call_args.kwargs["rect"] is False
    assert model.predict.call_args.kwargs["max_det"] == 1
    values = {row: dict.fromkeys(JUDGEMENT_VALUES, 1) for row in JUDGEMENT_ROWS[1:]}
    monkeypatch.setattr(ocr, "crop_grid_cells", lambda *_: {})
    monkeypatch.setattr(ocr, "recognize_pose_cells", lambda *_: (values, {}))
    monkeypatch.setattr(ocr, "_table_ocr", Mock(side_effect=AssertionError))
    meta = {"image": table, "layout_hint": layout, "grid_points": points}
    result, _, backend, _ = ocr._read_judgements(source, meta, None, None)
    assert backend == "paddle_grid"
    assert set(result) == {"hold", "slide", "touch", "break"}


def test_retry_only_missing_rows_and_keep_printed_zero(monkeypatch, grid):
    values = {row: dict.fromkeys(JUDGEMENT_VALUES, 2) for row in JUDGEMENT_ROWS}
    values["hold"] = {"critical_perfect": 0, "perfect": 3}
    monkeypatch.setattr(ocr, "crop_grid_cells", lambda *_: {})
    monkeypatch.setattr(ocr, "recognize_pose_cells", lambda *_: (values, {"hold": {"critical_perfect": 0.98}}))
    monkeypatch.setattr(ocr, "recognize_judgement_from_table", lambda *args, **kwargs: None)

    def retry(*args, target_rows, confidence_out, **kwargs):
        assert target_rows == ("hold",)
        assert kwargs["target_cells"] == {("hold", key) for key in ("good", "great", "miss")}
        confidence_out["hold"] = {"critical_perfect": 1, "good": 0.9, "great": 0.8, "miss": 0.0}
        return {"hold": {"critical_perfect": 5, "good": 0, "great": 4, "miss": 0}}

    monkeypatch.setattr(ocr, "recognize_judgement_by_columns", retry)
    meta = {"grid_points": grid, "image": None, "layout_hint": "cropper_pt_pose_warp"}
    result, scores, _, retried = ocr._read_judgements(None, meta, None, None)
    assert retried
    assert result["hold"] == {"critical_perfect": 0, "perfect": 3, "great": 4, "good": 0}
    assert scores["hold"] == {"critical_perfect": 0.98, "great": 0.8, "good": 0.9}


def test_model_failure_uses_table_ocr_and_dxnet_bypasses_grid(monkeypatch, grid):
    reader = Mock(side_effect=RuntimeError("batch recognition unavailable"))
    monkeypatch.setattr(ocr, "crop_grid_cells", lambda *_: {})
    monkeypatch.setattr(ocr, "recognize_pose_cells", reader)
    legacy = ({"tap": {"perfect": 9}}, {"tap": {"perfect": 0.91}}, "legacy", False)
    fallback = Mock(return_value=legacy)
    monkeypatch.setattr(ocr, "_table_ocr", fallback)
    meta = {"grid_points": grid}
    assert ocr._read_judgements(None, meta, None, None)[0] == legacy[0]
    assert fallback.call_args.kwargs["retry_rows"] == JUDGEMENT_ROWS
    meta["layout_hint"] = "dxnet"
    assert ocr._read_judgements(None, meta, None, None) == legacy
    reader.assert_called_once()


def test_blue_lines_recover_compressed_rows_only_with_six_reliable_strokes(grid):
    grid[:, :, 1] += 40
    pixels = np.full((220, 260, 3), 255, np.uint8)
    rows = np.arange(20, 161, 28)
    pixels[rows[:-1]] = (0, 150, 255)
    np.testing.assert_array_equal(pose_grid.recover_blue_grid(pixels, grid), grid)
    pixels[rows[-1]] = (0, 150, 255)
    np.testing.assert_array_equal(pose_grid.recover_blue_grid(pixels[:, :, ::-1], grid), grid)
    recovered = pose_grid.recover_blue_grid(pixels, grid)
    np.testing.assert_allclose(recovered[:, :, 1], np.repeat(rows[:, None], 6, axis=1), atol=1)
    np.testing.assert_array_equal(recovered[:, :, 0], grid[:, :, 0])
    grid[2, 3, 2] = 0.5
    np.testing.assert_array_equal(pose_grid.recover_blue_grid(pixels, grid), grid)


def test_blue_search_uses_expanded_source_after_refinement(monkeypatch, grid):
    grid[:, :, 1] += 90
    source = Image.new("RGB", (260, 360), "white")
    aligned = grid.copy()

    def refine(pixels, points):
        assert pixels.shape == (100 + 69 + 42, 207, 3)
        assert points[0, 0, 1] == 69
        return aligned

    recover = Mock(return_value=aligned)
    monkeypatch.setattr(pose_grid, "refine_grid", refine)
    monkeypatch.setattr(pose_grid, "recover_blue_grid", recover)
    pose_grid.crop_grid_cells(source, grid)
    assert recover.call_args.args[1] is aligned


@pytest.mark.parametrize("confidence,accepted", [(0.4999, False), (0.5, False), (0.5001, True)])
def test_strict_intersection_and_outer_corner_thresholds(monkeypatch, grid, confidence, accepted):
    grid[0, 0, 2] = confidence
    quad = grid[[0, 0, 1, 1], [0, 1, 1, 0]]
    image = np.full((500, 260, 3), 255, np.uint8)
    assert (pose_grid._rectify(image, quad) is not None) == accepted
    xy, conf, kp = Mock(), Mock(), Mock()
    xy.cpu.return_value = np.vstack(([[5, 15], [235, 15], [235, 130], [5, 130]], grid[:, :, :2].reshape(-1, 2)))
    conf.cpu.return_value = np.r_[confidence, 1, 1, 1, grid[:, :, 2].ravel()]
    kp.xy, kp.conf = [xy], [conf]
    monkeypatch.setattr(cropper, "_predict_keypoints", lambda *args, **kwargs: kp)
    with Image.fromarray(image) as source:
        if accepted:
            box, _, _, _ = cropper.detect_sub_judgement_table_with_cropper_model(source)
            assert box == cropper.Box(5, 15, 235, 130)
        else:
            with pytest.raises(cropper.LowConfidencePhotoCropError):
                cropper.detect_sub_judgement_table_with_cropper_model(source)


def test_only_one_visible_cell_is_still_readable(grid):
    grid[:, :, 2] = 0.5
    grid[2:4, 1:3, 2] = 0.51
    assert cropper._has_visible_grid(grid)
    grid[2, 1, 2] = 0.5
    assert not cropper._has_visible_grid(grid)


def test_numeric_envelope_replaces_unreliable_outer_corners(grid):
    envelope = cropper._numeric_envelope(grid, clipped_top=False)
    np.testing.assert_array_equal(envelope, [[20, 20], [220, 20], [220, 120], [20, 120]])
    grid[0, :, 2] = 0.1
    assert cropper._numeric_envelope(grid, clipped_top=False) is None
    envelope = cropper._numeric_envelope(grid, clipped_top=True)
    np.testing.assert_array_equal(envelope, [[20, 40], [220, 40], [220, 120], [20, 120]])


def test_jpeg_faded_ruling_still_requires_strong_overall_fit(grid):
    grid[:, :, 1] += 40
    rows = np.arange(20, 161, 28)
    pixels = np.full((220, 260, 3), 255, np.uint8)
    pixels[rows] = (0, 150, 255)
    pixels[rows[1]] = (140, 160, 191)  # (B - R - 24) / 90 = 0.30
    aligned = pose_grid.recover_blue_grid(pixels, grid)
    np.testing.assert_allclose(aligned[:, 0, 1], rows, atol=1)
    pixels[rows[1]] = (140, 160, 190)
    np.testing.assert_array_equal(pose_grid.recover_blue_grid(pixels, grid), grid)
    pixels[rows] = (140, 160, 191)
    np.testing.assert_array_equal(pose_grid.recover_blue_grid(pixels, grid), grid)


def test_paddle_retries_only_uncertain_cells_in_a_single_batch():
    engine = Mock()
    engine.read_digit_cells.side_effect = [
        [{"text": "0", "score": 0.99}, {"text": "12", "score": 0.80}, {"text": "", "score": 0.95}],
        [{"text": "2", "score": 0.98}, {"text": "8", "score": 0.45}],
    ]
    green = Image.new("RGB", (48, 20), "white")
    green.paste((30, 160, 30), (31, 3, 40, 17))
    cells = {("tap", column): green for column in ("perfect", "good", "miss")}
    result, scores = ocr.recognize_pose_cells(cells, engine)
    assert result == {"tap": {"perfect": 0, "good": 2}}
    assert scores == {"tap": {"perfect": 0.99, "good": 0.98}}
    assert [len(call.args[0]) for call in engine.read_digit_cells.call_args_list] == [3, 2]
    retry = engine.read_digit_cells.call_args.args[0][0]
    assert retry.getpixel((35, 10)) == (0, 0, 0)


def test_failed_table_retry_preserves_partial_paddle_results(monkeypatch, grid):
    monkeypatch.setattr(ocr, "crop_grid_cells", lambda *_: {})
    partial = {"slide": {"perfect": 0, "great": 2}}
    monkeypatch.setattr(ocr, "recognize_pose_cells", lambda *_: (partial, {}))
    monkeypatch.setattr(ocr, "_table_ocr", Mock(side_effect=RuntimeError("table unavailable")))
    result, _, _, _ = ocr._read_judgements(None, {"grid_points": grid}, None, None)
    assert result == partial


def test_partial_column_retry_skips_known_cells_and_keeps_printed_zero(monkeypatch):
    from modules.score_recognition import judgement_reader as reader

    centers = [10, 30, 50, 70, 90]
    bounds = [0, 50, 100, 150, 200, 250]
    monkeypatch.setattr(reader, "detect_judgement_rows_and_columns", lambda *_: (centers, bounds))
    monkeypatch.setattr(reader, "cropper_judgement_has_left_header", lambda *_: False)
    engine = Mock()
    engine.read.return_value = [{"text": "0", "score": 0.99, "box": [25, 120, 60, 180]}]
    scores = {}
    values = reader.recognize_judgement_by_columns(
        Image.new("RGB", (250, 100)),
        None,
        engine,
        layout_hint="cropper_pt_pose_warp",
        target_rows=("hold",),
        target_cells={("hold", "great")},
        confidence_out=scores,
    )
    engine.read.assert_called_once()
    assert values == {"hold": {"great": 0}}
    assert scores == {"hold": {"great": 0.99}}


def test_table_pass_completes_only_missing_cell_without_column_retry(monkeypatch):
    engine = Mock()
    known = {"slide": dict.fromkeys(JUDGEMENT_VALUES[:4], 1)}

    def read(*args, confidence_out, **kwargs):
        confidence_out["slide"] = {"miss": 0.99}
        return {"slide": {"miss": 2}}

    monkeypatch.setattr(ocr, "recognize_judgement_from_table", read)
    monkeypatch.setattr(ocr, "recognize_judgement_by_columns", Mock(side_effect=AssertionError))
    values, _, _, retried = ocr._table_ocr(
        {"image": None},
        engine,
        None,
        retry_rows=("slide",),
        grid_values=known,
    )
    assert values == {"slide": {"miss": 2}}
    assert not retried


def test_entire_missing_row_still_rejects_lone_good_artifact(monkeypatch):
    from modules.score_recognition import judgement_reader as reader

    centers = [10, 30, 50, 70, 90]
    bounds = [0, 50, 100, 150, 200, 250]
    monkeypatch.setattr(reader, "detect_judgement_rows_and_columns", lambda *_: (centers, bounds))
    monkeypatch.setattr(reader, "cropper_judgement_has_left_header", lambda *_: False)
    engine = Mock()
    engine.read.side_effect = [
        [{"text": text, "score": 0.95, "box": [25, 420, 60, 480]}] for text in ("0", "0", "0", "1", "0")
    ]
    result = reader.recognize_judgement_by_columns(
        Image.new("RGB", (250, 100)),
        None,
        engine,
        layout_hint="cropper_pt_pose_warp",
        target_rows=("break",),
        target_cells={("break", col) for col in JUDGEMENT_VALUES},
    )
    assert result is None
