"""Unit tests for tile geometry and cross-tile merging."""

from __future__ import annotations

from itertools import pairwise

import numpy as np
import pytest

from app.ml.detection.postprocess import RawDetection
from app.ml.variety.tiling import (
    clip_to_frame,
    iter_tiles,
    merge_across_tiles,
    pad_short_side,
    tile_count,
    tile_origins,
)

TILE = 1024
OVERLAP = 0.15
STRIDE = 870  # 1024 * (1 - 0.15), rounded


def test_short_axis_is_a_single_tile() -> None:
    assert tile_origins(100) == [0]
    assert tile_origins(TILE) == [0]


def test_exact_multiples_do_not_add_a_sliver() -> None:
    assert tile_origins(2 * TILE, overlap=0.0) == [0, TILE]


def test_origins_cover_the_axis_and_end_flush() -> None:
    origins = tile_origins(3000)

    assert origins[0] == 0
    assert origins[-1] == 3000 - TILE
    assert all(0 <= origin <= 3000 - TILE for origin in origins)
    assert all(right - left <= TILE for left, right in pairwise(origins))


def test_origins_use_the_configured_stride() -> None:
    assert tile_origins(3000)[:2] == [0, STRIDE]


def test_tile_count_multiplies_both_axes() -> None:
    assert tile_count(3000, 4000) == 4 * 5


def test_iter_tiles_yields_full_size_crops() -> None:
    image = np.zeros((2048, TILE, 3), dtype=np.uint8)

    tiles = list(iter_tiles(image, overlap=0.0))

    assert len(tiles) == 2
    assert all(crop.shape == (TILE, TILE, 3) for _x, _y, crop in tiles)
    assert [(x, y) for x, y, _crop in tiles] == [(0, 0), (0, TILE)]


def test_pad_short_side_keeps_pixels_and_fills_white() -> None:
    image = np.full((600, 800, 3), 7, dtype=np.uint8)

    padded = pad_short_side(image)

    assert padded.shape == (TILE, TILE, 3)
    assert padded[0, 0, 0] == 7
    assert padded[TILE - 1, TILE - 1, 0] == 255


def test_pad_short_side_leaves_large_images_alone() -> None:
    image = np.zeros((1200, 1600, 3), dtype=np.uint8)

    assert pad_short_side(image) is image


def detection(class_index: int, confidence: float, box: tuple[float, float, float, float]):
    return RawDetection(class_index=class_index, confidence=confidence, box_xyxy=box)


def test_clip_drops_boxes_that_live_in_the_padding() -> None:
    inside = detection(0, 0.9, (10.0, 10.0, 110.0, 110.0))
    mostly_outside = detection(0, 0.8, (900.0, 900.0, 1000.0, 1000.0))

    kept = clip_to_frame([inside, mostly_outside], width=800, height=600)

    assert kept == [inside]


def test_clip_keeps_partially_visible_boxes_inside_the_frame() -> None:
    edge = detection(1, 0.7, (700.0, 10.0, 860.0, 110.0))

    kept = clip_to_frame([edge], width=800, height=600)

    assert kept[0].box_xyxy == (700.0, 10.0, 800.0, 110.0)


def test_merge_collapses_the_same_grain_seen_on_two_tiles() -> None:
    first = detection(4, 0.9, (100.0, 100.0, 200.0, 200.0))
    duplicate = detection(4, 0.8, (102.0, 101.0, 201.0, 199.0))

    merged = merge_across_tiles([first, duplicate], iou_threshold=0.45, max_detections=100)

    assert merged == [first]


def test_merge_keeps_overlapping_boxes_of_different_varieties() -> None:
    first = detection(4, 0.9, (100.0, 100.0, 200.0, 200.0))
    second = detection(2, 0.8, (102.0, 101.0, 201.0, 199.0))

    merged = merge_across_tiles([first, second], iou_threshold=0.45, max_detections=100)

    assert len(merged) == 2


def test_merge_keeps_separate_grains_and_orders_by_confidence() -> None:
    low = detection(0, 0.4, (10.0, 10.0, 50.0, 50.0))
    high = detection(0, 0.9, (300.0, 300.0, 340.0, 340.0))

    merged = merge_across_tiles([low, high], iou_threshold=0.45, max_detections=100)

    assert merged == [high, low]


def test_merge_respects_the_detection_cap() -> None:
    detections = [
        detection(0, 0.5, (float(x), 0.0, float(x) + 10.0, 10.0)) for x in range(0, 200, 20)
    ]

    assert len(merge_across_tiles(detections, iou_threshold=0.45, max_detections=3)) == 3


def test_tile_overlap_must_be_a_fraction() -> None:
    with pytest.raises(ValueError, match="overlap"):
        tile_origins(2048, overlap=1.0)
