"""Build ordered feature vectors from one sample row.

The CSV stores strings; this module is the only place that turns them into the
float vector the model and the ONNX graph expect.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from typing import Any

from machine_learning.palay_sensor_fusion.schema import (
    FUSION_FEATURES,
    IMAGE_FEATURES,
    SENSOR_FEATURES,
    Feature,
    feature_spec,
)


class FeatureError(ValueError):
    """Raised when a sample cannot be converted into a valid feature vector."""


def feature_spec_sha256() -> str:
    payload = json.dumps(feature_spec(), sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def parse_feature(feature: Feature, raw_value: Any) -> float:
    if raw_value is None or (isinstance(raw_value, str) and not raw_value.strip()):
        if feature.default is None:
            raise FeatureError(f"{feature.name} is required.")
        return float(feature.default)

    try:
        value = float(raw_value)
    except (TypeError, ValueError) as error:
        raise FeatureError(f"{feature.name} must be numeric, got {raw_value!r}.") from error

    if not math.isfinite(value):
        raise FeatureError(f"{feature.name} must be finite.")
    if not feature.minimum <= value <= feature.maximum:
        raise FeatureError(
            f"{feature.name} must be between {feature.minimum} and {feature.maximum}, got {value}."
        )
    return value


def build_vector(values: Mapping[str, Any], features: Sequence[Feature]) -> list[float]:
    return [parse_feature(feature, values.get(feature.name)) for feature in features]


def build_sensor_vector(values: Mapping[str, Any]) -> list[float]:
    return build_vector(values, SENSOR_FEATURES)


def build_image_vector(values: Mapping[str, Any]) -> list[float]:
    return build_vector(values, IMAGE_FEATURES)


def build_fusion_vector(values: Mapping[str, Any]) -> list[float]:
    return build_vector(values, FUSION_FEATURES)
