"""Tile geometry and cross-tile merging for the variety detector.

Two properties matter and both are cheap to test without ONNX:

* every crop handed to the model is exactly one tile, edge-aligned so the last
  row/column is not a sliver the network cannot read;
* a grain straddling a seam is kept once, because each tile detects it and the
  overlap would otherwise double the count.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence

import cv2
import numpy as np

from app.ml.detection.postprocess import RawDetection
from app.ml.variety.constants import (
    DEFAULT_INPUT_SIZE,
    DEFAULT_TILE_OVERLAP,
    MIN_KEPT_AREA_RATIO,
    WHITE_PAD_VALUE,
)

Tile = tuple[int, int, np.ndarray]


def tile_origins(
    length: int,
    *,
    tile: int = DEFAULT_INPUT_SIZE,
    overlap: float = DEFAULT_TILE_OVERLAP,
) -> list[int]:
    """Return tile starts that cover ``length`` with the requested overlap."""
    if length <= 0:
        raise ValueError("Tile length must be positive.")
    if tile <= 0:
        raise ValueError("Tile size must be positive.")
    if not 0.0 <= overlap < 1.0:
        raise ValueError(f"Tile overlap must be in [0, 1), got {overlap}.")
    if length <= tile:
        return [0]

    stride = max(1, round(tile * (1.0 - overlap)))
    origins = list(range(0, length - tile + 1, stride))
    if origins[-1] != length - tile:
        origins.append(length - tile)
    return origins


def tile_count(
    width: int,
    height: int,
    *,
    tile: int = DEFAULT_INPUT_SIZE,
    overlap: float = DEFAULT_TILE_OVERLAP,
) -> int:
    return len(tile_origins(width, tile=tile, overlap=overlap)) * len(
        tile_origins(height, tile=tile, overlap=overlap)
    )


def pad_short_side(image_rgb: np.ndarray, tile: int = DEFAULT_INPUT_SIZE) -> np.ndarray:
    """White-pad an image smaller than one tile, matching the training preprocessing."""
    height, width = image_rgb.shape[:2]
    if height >= tile and width >= tile:
        return image_rgb
    canvas = np.full(
        (max(tile, height), max(tile, width), image_rgb.shape[2]),
        WHITE_PAD_VALUE,
        dtype=image_rgb.dtype,
    )
    canvas[:height, :width] = image_rgb
    return canvas


def iter_tiles(
    image_rgb: np.ndarray,
    *,
    tile: int = DEFAULT_INPUT_SIZE,
    overlap: float = DEFAULT_TILE_OVERLAP,
) -> Iterator[Tile]:
    """Yield ``(origin_x, origin_y, crop)`` for every tile in reading order."""
    height, width = image_rgb.shape[:2]
    for origin_y in tile_origins(height, tile=tile, overlap=overlap):
        for origin_x in tile_origins(width, tile=tile, overlap=overlap):
            crop = image_rgb[origin_y : origin_y + tile, origin_x : origin_x + tile]
            yield origin_x, origin_y, crop


def clip_to_frame(
    detections: Sequence[RawDetection],
    width: int,
    height: int,
) -> list[RawDetection]:
    """Drop boxes that sit mostly in the padding added for short images."""
    kept: list[RawDetection] = []
    for detection in detections:
        x1, y1, x2, y2 = detection.box_xyxy
        clipped = (
            min(max(x1, 0.0), float(width)),
            min(max(y1, 0.0), float(height)),
            min(max(x2, 0.0), float(width)),
            min(max(y2, 0.0), float(height)),
        )
        clipped_area = max(0.0, clipped[2] - clipped[0]) * max(0.0, clipped[3] - clipped[1])
        original_area = max(0.0, x2 - x1) * max(0.0, y2 - y1)
        if original_area <= 0.0 or clipped_area / original_area < MIN_KEPT_AREA_RATIO:
            continue
        kept.append(
            RawDetection(
                class_index=detection.class_index,
                confidence=detection.confidence,
                box_xyxy=clipped,
            )
        )
    return kept


def merge_across_tiles(
    detections: Sequence[RawDetection],
    iou_threshold: float,
    max_detections: int,
) -> list[RawDetection]:
    """Class-wise NMS over full-image boxes so seam duplicates collapse to one."""
    if not detections:
        return []

    merged: list[RawDetection] = []
    for class_index in sorted({detection.class_index for detection in detections}):
        class_detections = [
            detection for detection in detections if detection.class_index == class_index
        ]
        boxes = [
            [
                detection.box_xyxy[0],
                detection.box_xyxy[1],
                detection.box_xyxy[2] - detection.box_xyxy[0],
                detection.box_xyxy[3] - detection.box_xyxy[1],
            ]
            for detection in class_detections
        ]
        scores = [detection.confidence for detection in class_detections]
        kept = cv2.dnn.NMSBoxes(boxes, scores, 0.0, iou_threshold)
        indices = np.asarray(kept).reshape(-1) if len(kept) else np.empty(0, dtype=int)
        for kept_index in indices:
            merged.append(class_detections[int(kept_index)])

    merged.sort(key=lambda detection: detection.confidence, reverse=True)
    return merged[:max_detections]
