"""Crop rectangles, keypoint geometry and perspective correction."""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image


@dataclass(frozen=True)
class Box:
    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return self.right - self.left

    @property
    def height(self) -> int:
        return self.bottom - self.top

    def clamp(self, width: int, height: int) -> "Box":
        return Box(
            max(0, min(width, self.left)),
            max(0, min(height, self.top)),
            max(0, min(width, self.right)),
            max(0, min(height, self.bottom)),
        )

    def to_tuple(self) -> tuple[int, int, int, int]:
        return self.left, self.top, self.right, self.bottom


class LowConfidencePhotoCropError(ValueError):
    """The photo pose model found a crop, but its corner points were unreliable."""


def _cluster_ranges(values: list[int], max_gap: int = 3) -> list[tuple[int, int]]:
    ranges: list[tuple[int, int]] = []
    start: int | None = None
    previous: int | None = None
    for value in values:
        if start is None:
            start = previous = value
            continue
        if previous is not None and value - previous <= max_gap:
            previous = value
            continue
        ranges.append((start, previous if previous is not None else value))
        start = previous = value
    if start is not None:
        ranges.append((start, previous if previous is not None else start))
    return ranges


def _order_quad_points(points: np.ndarray) -> np.ndarray:
    points = np.asarray(points, dtype=np.float32)
    if points.shape != (4, 2):
        raise ValueError(f"points must be (4, 2), got {points.shape}")

    ordered = np.zeros((4, 2), dtype=np.float32)
    point_sum = points.sum(axis=1)
    point_diff = np.diff(points, axis=1).reshape(-1)
    ordered[0] = points[np.argmin(point_sum)]
    ordered[2] = points[np.argmax(point_sum)]
    ordered[1] = points[np.argmin(point_diff)]
    ordered[3] = points[np.argmax(point_diff)]
    return ordered


def _box_from_quad(points: np.ndarray, width: int, height: int) -> Box:
    points = np.asarray(points, dtype=np.float32)
    left = int(np.floor(points[:, 0].min()))
    top = int(np.floor(points[:, 1].min()))
    right = int(np.ceil(points[:, 0].max()))
    bottom = int(np.ceil(points[:, 1].max()))
    return Box(left, top, right, bottom).clamp(width, height)


def _warp_quad(
    image: Image.Image,
    points: np.ndarray,
    *,
    expand_table_edges: bool = True,
    edge_expansion: dict[str, float] | None = None,
    y_adjust: dict[str, float] | None = None,
) -> Image.Image | None:
    try:
        rect = _order_quad_points(points)
    except ValueError:
        return None

    if expand_table_edges:
        edge_expansion = edge_expansion or {}
        top_expand = edge_expansion.get("top", 0.015)
        bottom_expand = edge_expansion.get("bottom", 0.060)
        left_expand = edge_expansion.get("left", 0.006)
        right_expand = edge_expansion.get("right", 0.008)
        left_top_expand = edge_expansion.get("left_top", left_expand)
        left_bottom_expand = edge_expansion.get("left_bottom", left_expand)
        right_top_expand = edge_expansion.get("right_top", right_expand)
        right_bottom_expand = edge_expansion.get("right_bottom", right_expand)
        top_left, top_right, bottom_right, bottom_left = rect
        left_vertical = bottom_left - top_left
        right_vertical = bottom_right - top_right
        top_horizontal = top_right - top_left
        bottom_horizontal = bottom_right - bottom_left
        rect[0] = rect[0] - left_vertical * top_expand - top_horizontal * left_top_expand
        rect[1] = rect[1] - right_vertical * top_expand + top_horizontal * right_top_expand
        rect[2] = rect[2] + right_vertical * bottom_expand + bottom_horizontal * right_bottom_expand
        rect[3] = rect[3] + left_vertical * bottom_expand - bottom_horizontal * left_bottom_expand

    if y_adjust:
        top_left, top_right, bottom_right, bottom_left = rect
        height_left = np.linalg.norm(bottom_left - top_left)
        height_right = np.linalg.norm(bottom_right - top_right)
        rect[0][1] += height_left * y_adjust.get("left_top", 0.0)
        rect[3][1] += height_left * y_adjust.get("left_bottom", 0.0)
        rect[1][1] += height_right * y_adjust.get("right_top", 0.0)
        rect[2][1] += height_right * y_adjust.get("right_bottom", 0.0)

    if expand_table_edges or y_adjust:
        rect[:, 0] = np.clip(rect[:, 0], 0, image.width - 1)
        rect[:, 1] = np.clip(rect[:, 1], 0, image.height - 1)

    top_left, top_right, bottom_right, bottom_left = rect
    width_top = np.linalg.norm(top_right - top_left)
    width_bottom = np.linalg.norm(bottom_right - bottom_left)
    height_left = np.linalg.norm(bottom_left - top_left)
    height_right = np.linalg.norm(bottom_right - top_right)
    output_width = int(round(max(width_top, width_bottom)))
    output_height = int(round(max(height_left, height_right)))
    if output_width < 120 or output_height < 40 or output_width * output_height > 40_000_000:
        return None

    destination = np.array(
        [
            [0, 0],
            [output_width - 1, 0],
            [output_width - 1, output_height - 1],
            [0, output_height - 1],
        ],
        dtype=np.float32,
    )
    matrix = cv2.getPerspectiveTransform(rect, destination)
    source = cv2.cvtColor(
        np.asarray(image if image.mode == "RGB" else image.convert("RGB")), cv2.COLOR_RGB2BGR
    )
    warped = cv2.warpPerspective(
        source,
        matrix,
        (output_width, output_height),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REPLICATE,
    )
    return Image.fromarray(cv2.cvtColor(warped, cv2.COLOR_BGR2RGB))
