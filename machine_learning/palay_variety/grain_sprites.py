"""Single-grain cutouts and synthetic white-background tiles.

The external classification dataset photographs one paddy grain on saturated
coloured paper. This module isolates the grain by hue difference from that
backdrop, then composites grains onto the white 1024 px tiles the in-house
variety detector expects. Pixel thresholds are expressed at the half-resolution
working size so the large source photos are never processed at full resolution.
"""

from __future__ import annotations

import io
import math
import random
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

import cv2
import numpy as np
from PIL import Image, ImageEnhance, ImageFilter, ImageOps, UnidentifiedImageError

SPRITE_DECODE_DIVISOR: Final = 2
BORDER_RING_PX: Final = 24
HUE_MARGIN: Final = 10
SATURATION_SIMILAR_MARGIN: Final = 40
MIN_BACKGROUND_SATURATION: Final = 90
MIN_GRAIN_VALUE: Final = 35
FALLBACK_MIN_BG_DISTANCE: Final = 40.0
FALLBACK_BORDER_PERCENTILE: Final = 99
FALLBACK_DISTANCE_MARGIN: Final = 25.0
MIN_COMPONENT_AREA_PX: Final = 500
MAX_COMPONENT_AREA_PX: Final = 60_000
MIN_GRAIN_LONG_SIDE_PX: Final = 70.0
MAX_GRAIN_LONG_SIDE_PX: Final = 420.0
MIN_BBOX_FILL_RATIO: Final = 0.2
EDGE_EROSION_PASSES: Final = 2
ALPHA_FEATHER_RADIUS: Final = 1.0
ALPHA_PADDING_PX: Final = 2

TILE_SIZE: Final = 1024
TILE_MARGIN_PX: Final = 16
GRAIN_GAP_PX: Final = 16
TARGET_GRAIN_LENGTH_MIN_PX: Final = 138.0
TARGET_GRAIN_LENGTH_MAX_PX: Final = 176.0
PLACEMENT_ATTEMPTS: Final = 400
BRIGHTNESS_JITTER: Final = (0.93, 1.07)
COLOR_JITTER: Final = (0.95, 1.05)
WHITE_BACKGROUND: Final = (255, 255, 255)
LABEL_DECIMALS: Final = 5

_CV_HUE_MAX = 180
_FULL_TURN = 2.0 * math.pi
_EROSION_KERNEL = np.ones((3, 3), dtype=np.uint8)


class CutoutError(ValueError):
    """Raised when a source photo has no usable single-grain foreground."""


class TileCompositionError(RuntimeError):
    """Raised when grains cannot be packed into a tile without overlap."""


@dataclass(frozen=True)
class GrainSprite:
    """One isolated grain as a tightly cropped RGBA image."""

    image: Image.Image
    source: str


@dataclass(frozen=True)
class SyntheticTile:
    """A rendered white-background tile and its normalized YOLO boxes."""

    image: Image.Image
    labels: tuple[tuple[int, float, float, float, float], ...]


@dataclass(frozen=True)
class _PixelBox:
    x1: int
    y1: int
    x2: int
    y2: int

    @property
    def width(self) -> int:
        return self.x2 - self.x1

    @property
    def height(self) -> int:
        return self.y2 - self.y1

    def overlaps(self, other: _PixelBox, gap: int) -> bool:
        return not (
            self.x2 + gap <= other.x1
            or other.x2 + gap <= self.x1
            or self.y2 + gap <= other.y1
            or other.y2 + gap <= self.y1
        )


def _border_rows(values: np.ndarray, ring: int) -> np.ndarray:
    channels = values.shape[2] if values.ndim == 3 else 1
    return np.concatenate(
        [
            values[:ring].reshape(-1, channels),
            values[-ring:].reshape(-1, channels),
            values[:, :ring].reshape(-1, channels),
            values[:, -ring:].reshape(-1, channels),
        ]
    )


def _circular_median_hue(hues: np.ndarray) -> int:
    angles = hues.astype(np.float64) / float(_CV_HUE_MAX) * _FULL_TURN
    sine = float(np.sin(angles).mean())
    cosine = float(np.cos(angles).mean())
    turn = (math.atan2(sine, cosine) / _FULL_TURN) % 1.0
    return round(turn * _CV_HUE_MAX) % _CV_HUE_MAX


def load_working_rgb(data: bytes) -> Image.Image:
    """Decode a JPEG at half resolution, honouring EXIF orientation."""
    try:
        with Image.open(io.BytesIO(data)) as opened:
            target = (
                max(1, opened.width // SPRITE_DECODE_DIVISOR),
                max(1, opened.height // SPRITE_DECODE_DIVISOR),
            )
            # JPEG draft mode decodes at a reduced scale without resampling the
            # full 8 MP frame, keeping the 4,000-image build runtime practical.
            opened.draft("RGB", target)
            rgb = opened.convert("RGB")
            orientation = opened.getexif().get(274, 1)
    except (UnidentifiedImageError, OSError, ValueError) as error:
        raise CutoutError("source image could not be decoded") from error

    if rgb.width > target[0] * 2 or rgb.height > target[1] * 2:
        rgb = rgb.resize((target[0], target[1]), Image.Resampling.BILINEAR)
    if orientation != 1:
        try:
            rgb = ImageOps.exif_transpose(rgb)
        except (OSError, ValueError):
            pass
    if rgb.mode != "RGB":
        rgb = rgb.convert("RGB")
    return rgb


def foreground_mask(rgb: Image.Image) -> np.ndarray:
    """Build a boolean grain mask using hue separation from the paper backdrop."""
    rgb_array = np.asarray(rgb)
    hsv_array = cv2.cvtColor(rgb_array, cv2.COLOR_RGB2HSV)
    height, width = rgb_array.shape[:2]
    ring = max(2, min(BORDER_RING_PX, min(height, width) // 10))
    border_hsv = _border_rows(hsv_array, ring)
    border_saturation = float(np.median(border_hsv[:, 1]))
    hue = hsv_array[:, :, 0].astype(np.int16)
    saturation = hsv_array[:, :, 1].astype(np.int16)
    value = hsv_array[:, :, 2]

    if border_saturation >= MIN_BACKGROUND_SATURATION:
        background_hue = _circular_median_hue(border_hsv[:, 0])
        hue_distance = np.abs(hue - background_hue)
        hue_distance = np.minimum(hue_distance, _CV_HUE_MAX - hue_distance)
        differs_in_hue = hue_distance > HUE_MARGIN
        differs_in_saturation = saturation < border_saturation - SATURATION_SIMILAR_MARGIN
        return (differs_in_hue | differs_in_saturation) & (value > MIN_GRAIN_VALUE)

    border_rgb = _border_rows(rgb_array.astype(np.float32), ring)
    background = np.median(border_rgb, axis=0)
    distance = np.sqrt(np.sum((rgb_array.astype(np.float32) - background) ** 2, axis=2))
    border_distance = np.sqrt(np.sum((border_rgb - background) ** 2, axis=1))
    threshold = max(
        FALLBACK_MIN_BG_DISTANCE,
        float(np.percentile(border_distance, FALLBACK_BORDER_PERCENTILE))
        + FALLBACK_DISTANCE_MARGIN,
    )
    return (distance > threshold) & (value > MIN_GRAIN_VALUE)


def _largest_component(mask: np.ndarray) -> tuple[np.ndarray, _PixelBox]:
    count, labels, stats, _centroids = cv2.connectedComponentsWithStats(
        mask.astype(np.uint8), connectivity=8
    )
    if count <= 1:
        raise CutoutError("no foreground pixels after background separation")
    areas = stats[1:, cv2.CC_STAT_AREA]
    best_offset = int(np.argmax(areas))
    best_label = best_offset + 1
    area = int(areas[best_offset])
    if area < MIN_COMPONENT_AREA_PX:
        raise CutoutError(
            f"largest foreground component is only {area} px " f"(minimum {MIN_COMPONENT_AREA_PX})"
        )
    left = int(stats[best_label, cv2.CC_STAT_LEFT])
    top = int(stats[best_label, cv2.CC_STAT_TOP])
    width = int(stats[best_label, cv2.CC_STAT_WIDTH])
    height = int(stats[best_label, cv2.CC_STAT_HEIGHT])
    component_mask = labels[top : top + height, left : left + width] == best_label
    return component_mask, _PixelBox(left, top, left + width, top + height)


def _erode_binary(mask: np.ndarray, passes: int) -> np.ndarray:
    eroded = mask.astype(np.uint8)
    eroded = cv2.erode(eroded, _EROSION_KERNEL, iterations=passes)
    if not eroded.any():
        return mask
    return eroded.astype(bool)


def extract_grain_sprite(data: bytes, source: str = "") -> GrainSprite:
    """Extract one grain cutout from a coloured-background source photo."""
    rgb = load_working_rgb(data)
    mask = foreground_mask(rgb)
    component_mask, box = _largest_component(mask)
    area = int(component_mask.sum())
    if area > MAX_COMPONENT_AREA_PX:
        raise CutoutError(f"largest foreground component is too large: {area} px")
    if box.x1 <= 0 or box.y1 <= 0 or box.x2 >= rgb.width or box.y2 >= rgb.height:
        raise CutoutError("largest foreground component touches the frame edge")
    long_side = float(max(box.width, box.height))
    if long_side < MIN_GRAIN_LONG_SIDE_PX or long_side > MAX_GRAIN_LONG_SIDE_PX:
        raise CutoutError(f"foreground bounding box long side {long_side:.1f} px is implausible")
    fill_ratio = area / float(box.width * box.height)
    if fill_ratio < MIN_BBOX_FILL_RATIO:
        raise CutoutError(f"foreground bounding box fill ratio is too low: {fill_ratio:.3f}")

    crop = rgb.crop((box.x1, box.y1, box.x2, box.y2))
    alpha_mask = _erode_binary(component_mask, EDGE_EROSION_PASSES).astype(np.uint8) * 255
    alpha = Image.fromarray(alpha_mask, mode="L").filter(
        ImageFilter.GaussianBlur(radius=ALPHA_FEATHER_RADIUS)
    )
    sprite = crop.convert("RGBA")
    sprite.putalpha(alpha)

    padded = Image.new(
        "RGBA",
        (sprite.width + ALPHA_PADDING_PX * 2, sprite.height + ALPHA_PADDING_PX * 2),
        (0, 0, 0, 0),
    )
    padded.paste(sprite, (ALPHA_PADDING_PX, ALPHA_PADDING_PX))
    return GrainSprite(image=padded, source=source)


def _render_sprite(sprite: Image.Image, rng: random.Random) -> Image.Image:
    width, height = sprite.size
    target_length = rng.uniform(TARGET_GRAIN_LENGTH_MIN_PX, TARGET_GRAIN_LENGTH_MAX_PX)
    scale = target_length / float(max(width, height))
    resized = sprite.resize(
        (max(1, round(width * scale)), max(1, round(height * scale))),
        Image.Resampling.LANCZOS,
    )
    rotated = resized.rotate(
        rng.uniform(0.0, 360.0),
        resample=Image.Resampling.BICUBIC,
        expand=True,
    )
    alpha_box = rotated.getchannel("A").getbbox()
    if alpha_box is None:
        raise TileCompositionError("transformed grain has an empty alpha channel")
    tight = rotated.crop(alpha_box)

    light = ImageEnhance.Brightness(tight.convert("RGB")).enhance(rng.uniform(*BRIGHTNESS_JITTER))
    light = ImageEnhance.Color(light).enhance(rng.uniform(*COLOR_JITTER))
    light.putalpha(tight.getchannel("A"))
    return light


def compose_tile(
    sprites: Sequence[Image.Image],
    class_id: int,
    rng: random.Random,
    *,
    strict: bool = False,
) -> SyntheticTile:
    """Composite sprites onto a white tile, returning normalized YOLO labels."""
    if not sprites:
        raise TileCompositionError("at least one sprite is required")
    canvas = Image.new("RGB", (TILE_SIZE, TILE_SIZE), WHITE_BACKGROUND)
    placed: list[_PixelBox] = []
    labels: list[tuple[int, float, float, float, float]] = []

    for sprite in sprites:
        rendered = _render_sprite(sprite, rng)
        max_x = TILE_SIZE - TILE_MARGIN_PX - rendered.width
        max_y = TILE_SIZE - TILE_MARGIN_PX - rendered.height
        if max_x < TILE_MARGIN_PX or max_y < TILE_MARGIN_PX:
            if strict:
                raise TileCompositionError("rendered grain is larger than the tile")
            continue
        sprite_box: _PixelBox | None = None
        for _ in range(PLACEMENT_ATTEMPTS):
            left = rng.randint(TILE_MARGIN_PX, max_x)
            top = rng.randint(TILE_MARGIN_PX, max_y)
            candidate = _PixelBox(left, top, left + rendered.width, top + rendered.height)
            if any(candidate.overlaps(other, GRAIN_GAP_PX) for other in placed):
                continue
            sprite_box = candidate
            break
        if sprite_box is None:
            if strict:
                raise TileCompositionError("could not place grain without overlap")
            continue

        placed.append(sprite_box)
        canvas.paste(rendered, (sprite_box.x1, sprite_box.y1), rendered)
        labels.append(
            (
                class_id,
                round((sprite_box.x1 + sprite_box.x2) / 2.0 / TILE_SIZE, LABEL_DECIMALS),
                round((sprite_box.y1 + sprite_box.y2) / 2.0 / TILE_SIZE, LABEL_DECIMALS),
                round(sprite_box.width / float(TILE_SIZE), LABEL_DECIMALS),
                round(sprite_box.height / float(TILE_SIZE), LABEL_DECIMALS),
            )
        )

    if not labels:
        raise TileCompositionError("no grain could be placed on the tile")
    return SyntheticTile(image=canvas, labels=tuple(labels))
