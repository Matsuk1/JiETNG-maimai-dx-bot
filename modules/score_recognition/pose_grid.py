"""Rectify cabinet judgement cells from the 6 x 6 intersections in the original photo."""

from __future__ import annotations

import math

import cv2
import numpy as np
from PIL import Image, ImageOps

from shared.score_rules import JUDGEMENT_ROWS, JUDGEMENT_VALUES

MIN_VISIBILITY = 0.5


def clipped_rows(points) -> set[str]:
    """A whole border outside the photo is different from one uncertain intersection."""
    grid = np.asarray(points).reshape(6, 6, 3)
    hidden = (grid[:, :, 2] <= MIN_VISIBILITY).all(axis=1)
    result = set()
    if hidden[0] and (grid[0, :, 1] <= 1).all():
        result.add(JUDGEMENT_ROWS[0])
    if hidden[-1] and (grid[-1, :, 1] <= grid[-2, :, 1] + 1).all():
        result.add(JUDGEMENT_ROWS[-1])
    return result


def refine_grid(image: np.ndarray, grid: np.ndarray) -> np.ndarray:
    """Snap rows to dark rulings only when multiple lines agree on a significant offset."""
    visible = (grid[:, :, 2] > MIN_VISIBILITY).all(axis=1)
    adjacent = visible[:-1] & visible[1:]
    if not adjacent.any():
        return grid
    pitch = np.median(np.diff(grid[:, :, 1], axis=0)[adjacent])
    if pitch < 8:
        return grid
    samples = np.arange(240) / 48
    shifts = np.arange(-0.85, 0.86, 0.02)
    offsets = np.zeros(6)
    for index in np.flatnonzero(visible):
        x, y = (np.interp(samples, np.arange(6), axis) for axis in grid[index, :, :2].T)
        ys = y + shifts[:, None] * pitch
        band = cv2.remap(
            image,
            np.broadcast_to(x, ys.shape).astype(np.float32),
            ys.astype(np.float32),
            cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_REPLICATE,
        )
        ink = band.min(axis=2).astype(np.float32)
        contrast = np.minimum(ink[16:], ink[:-16]) - ink[8:-8]
        candidates = shifts[8:-8]
        score = np.clip(contrast, -12, 64).mean(axis=1)
        score[np.abs(candidates) > 0.60] = -100
        best = np.argmax(score - 16 * np.abs(candidates))
        if score[best] >= 12 and np.mean(contrast[best] > 8) >= 0.60:
            offsets[index] = candidates[best]
    if max((offsets > 0.20).sum(), (offsets < -0.20).sum()) < 2:
        return grid
    aligned = grid.copy()
    aligned[:, :, 1] += offsets[:, None] * pitch
    gaps = np.diff(aligned[:, :, 1], axis=0)[adjacent]
    return grid if gaps.min() < 0.4 * pitch or gaps.max() > 1.6 * pitch else aligned


def _blue_rulings(image, middle, span, start, stop, pitch, tilt):
    """Find independent blue strokes, retaining the strongest slope at each height."""
    offsets = np.linspace(-0.45, 0.45, 180, dtype=np.float32) * span
    centers = np.arange(start, stop, dtype=np.float32)
    x = np.broadcast_to(middle + offsets, (len(centers), len(offsets))).copy()
    # PIL crops are RGB, unlike OpenCV's BGR imread.
    blue = image[:, :, 2].astype(np.float32) - image[:, :, 0]
    strengths = np.zeros_like(centers)
    slopes = np.zeros_like(centers)
    for slope in tilt + np.linspace(-0.075, 0.075, 31):
        y = (centers[:, None] + slope * offsets).astype(np.float32)
        band = cv2.remap(blue, x, y, cv2.INTER_LINEAR)
        score = np.clip((band - 24) / 90, 0, 1).mean(axis=1)
        maxima = (score > 0.29) & (score >= strengths)
        maxima[1:] &= score[1:] >= score[:-1]
        maxima[:-1] &= score[:-1] >= score[1:]
        strengths[maxima] = score[maxima]
        slopes[maxima] = slope
    peaks = []
    for i in np.argsort(strengths, kind="stable")[::-1]:
        if not strengths[i] or len(peaks) == 12:
            break
        if all(abs(centers[i] - centers[j]) > 0.43 * pitch for j in peaks):
            peaks.append(i)
    # JPEG downscaling can fade a ruling. Only admit weaker peaks if the
    # standard threshold leaves fewer than six independent candidates.
    strong = [i for i in peaks if strengths[i] > 0.31]
    if len(strong) >= 6:
        peaks = strong
    peaks.sort()
    return np.column_stack((strengths[peaks], centers[peaks], slopes[peaks]))


def recover_blue_grid(image: np.ndarray, grid: np.ndarray) -> np.ndarray:
    """Expand a vertically compressed grid only if six blue lines also agree on the bottom edge."""
    height, width = image.shape[:2]
    xy = grid[:, :, :2]
    if (
        not np.isfinite(grid).all()
        or (grid[:, :, 2] <= MIN_VISIBILITY).any()
        or (xy < 0).any()
        or (xy >= (width, height)).any()
    ):
        return grid
    left, right = np.median(grid[:, [0, -1], 0], axis=0)
    span = right - left
    middle = (left + right) / 2
    y = grid[:, :, 1]
    pitch = np.median(np.diff(y, axis=0))
    if span < 120 or pitch < 9:
        return grid
    heights = np.median(y, axis=1)
    start = max(0, int(heights[0] - 2.6 * pitch))
    stop = min(height, int(heights[-1] + 1.6 * pitch))
    if stop - start < 6:
        return grid
    tilt = (y[:, -1] - y[:, 0]).mean() / span
    peaks = _blue_rulings(image, middle, span, start, stop, pitch, tilt)
    if len(peaks) < 6:
        return grid
    best, fit = 0, None
    for end in peaks[:, 1]:
        if abs(end - heights[-1]) > 0.65 * pitch:
            continue
        for first in peaks[:, 1]:
            step = (end - first) / 5
            if not 0.78 * pitch < step < 1.55 * pitch:
                continue
            expected = np.linspace(first, end, 6)
            lines = peaks[np.abs(peaks[:, 1, None] - expected).argmin(axis=0)]
            error = np.abs(lines[:, 1] - expected) / step
            if error.max() > 0.16 or np.ptp(lines[:, 2]) > 0.05:
                continue
            score = lines[:, 0].mean() - 0.7 * error.mean()
            if score > best:
                best, fit = score, lines
    if fit is None or best < 0.5 or abs(fit[0, 1] - heights[0]) < 0.55 * pitch:
        return grid
    corrected = fit[:, 1, None] + (grid[:, :, 0] - middle) * fit[:, 2, None]
    if corrected.min() < 0 or corrected.max() >= height or (np.diff(corrected, axis=0) <= 0).any():
        return grid
    aligned = grid.copy()
    aligned[:, :, 1] = corrected
    return aligned


def _rectify(image, quad):
    if not np.isfinite(quad).all() or quad[:, 2].min() <= MIN_VISIBILITY:
        return None
    xy = np.ascontiguousarray(quad[:, :2], dtype=np.float32)
    if (xy < 0).any() or (xy > image.shape[1::-1]).any():
        return None
    if not cv2.isContourConvex(xy) or cv2.contourArea(xy, oriented=True) <= 0:
        return None
    width, height = np.maximum(3, np.rint(np.linalg.norm(xy[:2] - xy[1:3], axis=1))).astype(int)
    if width * height > image.shape[0] * image.shape[1] or max(width, height) >= 32767:
        return None
    target = np.float32([[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]])
    return cv2.warpPerspective(image, cv2.getPerspectiveTransform(xy, target), (width, height))


def crop_grid_cells(source: Image.Image, points) -> dict[tuple[str, str], Image.Image]:
    """Rectify each visible cell directly from the original photo before OCR."""
    grid = np.array(points, dtype=np.float32).reshape(6, 6, 3)
    grid[~np.isfinite(grid).all(axis=2)] = 0
    visible = grid[grid[:, :, 2] > MIN_VISIBILITY]
    if len(visible) < 4:
        return {}
    if source.getexif().get(274, 1) != 1:
        source = ImageOps.exif_transpose(source)
    # Only copy the table and a margin for the horizontal line search.
    left, top = np.floor(visible[:, :2].min(axis=0)).astype(int)
    right, bottom = np.ceil(visible[:, :2].max(axis=0)).astype(int)
    span = float(np.ptp(visible[:, 1]))
    top_pad = math.ceil(span * 0.65) + 4
    bottom_pad = math.ceil(span * 0.38) + 4
    left, top = max(0, left - 3), max(0, top - top_pad)
    right, bottom = min(source.width, right + 4), min(source.height, bottom + bottom_pad)
    if right - left < 15 or bottom - top < 5:
        return {}
    image = np.asarray(source.crop((left, top, right, bottom)).convert("RGB"))
    grid[:, :, :2] -= [left, top]
    grid = recover_blue_grid(image, refine_grid(image, grid))
    cells = {}
    for r, row in enumerate(JUDGEMENT_ROWS):
        for c, column in enumerate(JUDGEMENT_VALUES):
            quad = grid[[r, r, r + 1, r + 1], [c, c + 1, c + 1, c]]
            cell = _rectify(image, quad)
            if cell is None:
                continue
            height, width = cell.shape[:2]
            # Discard the frame while leaving room for wide counts.
            dx, dy = max(1, round(width * 0.12)), max(1, round(height * 0.10))
            inner = cell[dy:-dy, dx:-dx]
            if inner.size and np.ptp(inner.min(axis=2)):
                cells[row, column] = Image.fromarray(inner)
    return cells
