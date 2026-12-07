"""Feature-contract tests for the sensor-fusion package."""

from __future__ import annotations

import pytest

from machine_learning.palay_sensor_fusion.features import (
    FeatureError,
    build_image_vector,
    build_sensor_vector,
    feature_spec_sha256,
)
from machine_learning.palay_sensor_fusion.schema import (
    FUSION_NAMES,
    IMAGE_NAMES,
    SENSOR_NAMES,
    VARIETY_LABELS,
    feature_spec,
)

from .conftest import DEFAULT_SENSOR_VALUES


def test_feature_spec_has_stable_counts_and_unique_names() -> None:
    spec = feature_spec()

    assert tuple(spec["classes"]) == VARIETY_LABELS
    assert len(spec["sensor_features"]) == len(SENSOR_NAMES) == 12
    assert len(spec["image_features"]) == len(IMAGE_NAMES) == 10
    assert len(spec["fusion_features"]) == len(FUSION_NAMES) == 22
    assert len(set(FUSION_NAMES)) == len(FUSION_NAMES)


def test_sensor_vector_uses_optional_dimension_defaults() -> None:
    vector = build_sensor_vector(DEFAULT_SENSOR_VALUES)

    assert len(vector) == len(SENSOR_NAMES)
    assert vector[-3:] == [7.1, 2.2, 1.9]


def test_sensor_vector_rejects_missing_required_feature() -> None:
    values = dict(DEFAULT_SENSOR_VALUES)
    values.pop("mass_1000g")

    with pytest.raises(FeatureError, match="mass_1000g"):
        build_sensor_vector(values)


def test_sensor_vector_rejects_out_of_range_value() -> None:
    values = {**DEFAULT_SENSOR_VALUES, "moisture_pct": "100"}

    with pytest.raises(FeatureError, match="moisture_pct"):
        build_sensor_vector(values)


def test_image_vector_requires_every_image_feature() -> None:
    with pytest.raises(FeatureError, match="variety_share_longpin"):
        build_image_vector({"grain_count": "30"})


def test_feature_spec_hash_is_sha256_hex() -> None:
    digest = feature_spec_sha256()

    assert len(digest) == 64
    assert all(character in "0123456789abcdef" for character in digest)
