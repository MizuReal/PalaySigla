"""Feature and label contract for the sample-level sensor-fusion model.

The model has three feature blocks:

* sensor features read from the hardware rig,
* image aggregate features produced by the existing image models,
* the fusion vector used by the serving model.

Feature order is part of the artifact contract. Changing a name, order, unit, or
range here invalidates every exported ONNX graph and must be versioned.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Final

VARIETY_LABELS: Final = (
    "LONGPIN",
    "RC160",
    "RC216",
    "RC218",
    "RC222",
    "JACKPOT",
    "MALAGKIT",
    "RC440",
)
MOLD_LABELS: Final = ("none", "low", "moderate", "high")
SPLITS: Final = ("train", "valid", "test")
FEATURE_SPEC_VERSION: Final = "sensor-fusion-v2"

DEFAULT_MASS_1000G: Final = 25.0
DEFAULT_BULK_DENSITY: Final = 0.55
DEFAULT_MOISTURE_PCT: Final = 14.0
DEFAULT_COLOR_L: Final = 60.0
DEFAULT_COLOR_A: Final = 2.0
DEFAULT_COLOR_B: Final = 15.0
DEFAULT_GAS_INDEX: Final = 0.5
DEFAULT_TEMPERATURE_C: Final = 28.0
DEFAULT_RH_PCT: Final = 65.0
DEFAULT_LENGTH_MM: Final = 7.1
DEFAULT_WIDTH_MM: Final = 2.2
DEFAULT_THICKNESS_MM: Final = 1.9


@dataclass(frozen=True)
class Feature:
    """One numerical input with its expected unit and valid range."""

    name: str
    unit: str
    minimum: float
    maximum: float
    default: float | None = None
    optional: bool = False
    description: str = ""


SENSOR_FEATURES: Final = (
    Feature(
        "mass_1000g", "g", 5.0, 60.0, description="Mass of 1,000 filled paddy grains"
    ),
    Feature("bulk_density_g_ml", "g/mL", 0.30, 0.90, description="Bulk density"),
    Feature("moisture_pct", "% w.b.", 5.0, 35.0, description="Grain moisture content"),
    Feature("color_l", "L*", 0.0, 100.0, description="Husk lightness"),
    Feature("color_a", "a*", -20.0, 30.0, description="Husk red-green axis"),
    Feature("color_b", "b*", -20.0, 60.0, description="Husk yellow-blue axis"),
    Feature(
        "gas_index", "index", 0.0, 10.0, description="Baseline-corrected VOC/CO2 index"
    ),
    Feature("temperature_c", "degC", -10.0, 60.0, description="Sample temperature"),
    Feature("rh_pct", "%", 0.0, 100.0, description="Relative humidity"),
    Feature(
        "length_mm",
        "mm",
        3.0,
        15.0,
        default=DEFAULT_LENGTH_MM,
        optional=True,
        description="Mean paddy grain length",
    ),
    Feature(
        "width_mm",
        "mm",
        1.0,
        6.0,
        default=DEFAULT_WIDTH_MM,
        optional=True,
        description="Mean paddy grain width",
    ),
    Feature(
        "thickness_mm",
        "mm",
        0.5,
        4.0,
        default=DEFAULT_THICKNESS_MM,
        optional=True,
        description="Mean paddy grain thickness",
    ),
)

IMAGE_FEATURES: Final = (
    Feature("variety_share_longpin", "share", 0.0, 1.0),
    Feature("variety_share_rc160", "share", 0.0, 1.0),
    Feature("variety_share_rc216", "share", 0.0, 1.0),
    Feature("variety_share_rc218", "share", 0.0, 1.0),
    Feature("variety_share_rc222", "share", 0.0, 1.0),
    Feature("variety_share_jackpot", "share", 0.0, 1.0),
    Feature("variety_share_malagkit", "share", 0.0, 1.0),
    Feature("variety_share_rc440", "share", 0.0, 1.0),
    Feature("top_variety_share", "share", 0.0, 1.0),
    Feature("variety_entropy", "nats", 0.0, 2.0),
    Feature("mold_defect_rate", "share", 0.0, 1.0),
    Feature("mean_detection_confidence", "probability", 0.0, 1.0),
    Feature("grain_count", "count", 0.0, 400.0),
)

FUSION_FEATURES: Final = SENSOR_FEATURES + IMAGE_FEATURES
CORE_SENSOR_FEATURES: Final = tuple(
    feature for feature in SENSOR_FEATURES if not feature.optional
)

FEATURE_BY_NAME: Final = {feature.name: feature for feature in FUSION_FEATURES}
CORE_SENSOR_NAMES: Final = tuple(feature.name for feature in CORE_SENSOR_FEATURES)
SENSOR_NAMES: Final = tuple(feature.name for feature in SENSOR_FEATURES)
IMAGE_NAMES: Final = tuple(feature.name for feature in IMAGE_FEATURES)
FUSION_NAMES: Final = tuple(feature.name for feature in FUSION_FEATURES)


def feature_spec() -> dict[str, Any]:
    """Return the JSON-serializable contract written beside every run."""
    return {
        "version": FEATURE_SPEC_VERSION,
        "classes": list(VARIETY_LABELS),
        "mold_labels": list(MOLD_LABELS),
        "sensor_features": [asdict(feature) for feature in SENSOR_FEATURES],
        "image_features": [asdict(feature) for feature in IMAGE_FEATURES],
        "fusion_features": [asdict(feature) for feature in FUSION_FEATURES],
    }
