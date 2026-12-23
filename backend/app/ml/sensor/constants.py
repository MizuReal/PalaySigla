"""Serving contract for the sample-level sensor-fusion model.

The training package writes a ``feature_spec.json`` beside the ONNX graph. The
loader checks the spec against these class names and refuses a graph whose input
width or probability output does not match the serving contract.
"""

from __future__ import annotations

from typing import Final

CLASS_NAMES: Final = (
    "LONGPIN",
    "RC160",
    "RC216",
    "RC218",
    "RC222",
    "JACKPOT",
    "MALAGKIT",
    "RC440",
)
CLASS_LABELS: Final = {
    "LONGPIN": "Longpin",
    "RC160": "RC 160",
    "RC216": "RC 216",
    "RC218": "RC 218",
    "RC222": "RC 222",
    "JACKPOT": "Jackpot",
    "MALAGKIT": "Malagkit",
    "RC440": "RC 440",
}
NUM_CLASSES: Final = len(CLASS_NAMES)

SENSOR_FEATURES: Final = (
    "mass_1000g",
    "bulk_density_g_ml",
    "moisture_pct",
    "color_l",
    "color_a",
    "color_b",
    "gas_index",
    "temperature_c",
    "rh_pct",
    "length_mm",
    "width_mm",
    "thickness_mm",
)
IMAGE_FEATURES: Final = (
    "variety_share_longpin",
    "variety_share_rc160",
    "variety_share_rc216",
    "variety_share_rc218",
    "variety_share_rc222",
    "variety_share_jackpot",
    "variety_share_malagkit",
    "variety_share_rc440",
    "top_variety_share",
    "variety_entropy",
    "mold_defect_rate",
    "mean_detection_confidence",
    "grain_count",
)
FUSION_FEATURES: Final = SENSOR_FEATURES + IMAGE_FEATURES

SENSOR_RANGES: Final = {
    "mass_1000g": (5.0, 60.0),
    "bulk_density_g_ml": (0.30, 0.90),
    "moisture_pct": (5.0, 35.0),
    "color_l": (0.0, 100.0),
    "color_a": (-20.0, 30.0),
    "color_b": (-20.0, 60.0),
    "gas_index": (0.0, 10.0),
    "temperature_c": (-10.0, 60.0),
    "rh_pct": (0.0, 100.0),
    "length_mm": (3.0, 15.0),
    "width_mm": (1.0, 6.0),
    "thickness_mm": (0.5, 4.0),
}
SENSOR_DEFAULTS: Final = {
    "length_mm": 7.1,
    "width_mm": 2.2,
    "thickness_mm": 1.9,
}
OPTIONAL_SENSOR_FEATURES: Final = tuple(SENSOR_DEFAULTS)

EXPECTED_INPUT_RANK: Final = 2
EXPECTED_BATCH: Final = 1
PROBABILITY_SUM_TOLERANCE: Final = 0.05
DEFAULT_REVIEW_THRESHOLD: Final = 0.55

MODEL_VERSION = "sensor-fusion-v2"
