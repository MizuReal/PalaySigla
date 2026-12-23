"""Unit tests for grain cutout extraction and synthetic tile composition."""

from __future__ import annotations

import io
import random

import pytest
from machine_learning.palay_variety.grain_sprites import (
    TILE_SIZE,
    CutoutError,
    compose_tile,
    extract_grain_sprite,
)
from PIL import Image, ImageDraw


def make_grain_photo(
    background: tuple[int, int, int] = (20, 120, 190),
    grain: tuple[int, int, int] = (202, 168, 104),
    size: tuple[int, int] = (1200, 900),
    grain_box: tuple[int, int, int, int] = (500, 350, 800, 500),
) -> bytes:
    image = Image.new("RGB", size, background)
    draw = ImageDraw.Draw(image)
    draw.ellipse(grain_box, fill=grain)
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=95)
    return buffer.getvalue()


def test_extracts_a_single_grain_sprite() -> None:
    sprite = extract_grain_sprite(make_grain_photo(), source="sample.jpg")

    assert sprite.source == "sample.jpg"
    assert sprite.image.mode == "RGBA"
    assert sprite.image.width > 40
    assert sprite.image.height > 20
    assert sprite.image.getchannel("A").getbbox() is not None


def test_blank_background_is_rejected() -> None:
    blank = Image.new("RGB", (1200, 900), (20, 120, 190))
    buffer = io.BytesIO()
    blank.save(buffer, format="JPEG", quality=95)

    with pytest.raises(CutoutError):
        extract_grain_sprite(buffer.getvalue())


def test_compose_tile_writes_normalized_boxes_on_white_canvas() -> None:
    sprite = extract_grain_sprite(make_grain_photo())
    rng = random.Random(7)

    tile = compose_tile([sprite.image, sprite.image, sprite.image], 5, rng, strict=True)

    assert tile.image.size == (TILE_SIZE, TILE_SIZE)
    assert tile.image.getpixel((0, 0)) == (255, 255, 255)
    assert len(tile.labels) == 3
    for class_id, center_x, center_y, width, height in tile.labels:
        assert class_id == 5
        assert 0.0 < center_x < 1.0
        assert 0.0 < center_y < 1.0
        assert 0.0 < width < 1.0
        assert 0.0 < height < 1.0


def test_compose_tile_is_deterministic_for_the_same_rng_seed() -> None:
    sprite = extract_grain_sprite(make_grain_photo())

    first = compose_tile([sprite.image, sprite.image], 6, random.Random(3), strict=True)
    second = compose_tile([sprite.image, sprite.image], 6, random.Random(3), strict=True)

    assert first.labels == second.labels


def test_compose_tile_requires_sprites() -> None:
    from machine_learning.palay_variety.grain_sprites import TileCompositionError

    with pytest.raises(TileCompositionError):
        compose_tile([], 5, random.Random(0))
