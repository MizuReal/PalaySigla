"""Serving constants for the eight-variety grain detector.

The artifact is a YOLO11-S trained on 1024 px tiles and exported as
``[1, 3, 1024, 1024]`` to ``[1, 12, N]`` (four box fields plus eight classes).
Class order is part of that contract: index i in the ONNX class axis is
``CLASS_NAMES[i]``, so renaming or reordering here invalidates the artifact.

Serving tiles the photo at the training size instead of stretching the whole
frame: a 4000 px phone photo squeezed into 1024 px would shrink grains below the
32 px the audit treats as the hard floor.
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

DEFAULT_INPUT_SIZE: Final = 1024
DEFAULT_TILE_OVERLAP: Final = 0.15
EXPECTED_BATCH: Final = 1
EXPECTED_CHANNELS: Final = 3
BOX_FIELDS: Final = 4
PIXEL_SCALE: Final = 1.0 / 255.0
DEFAULT_MAX_GRAINS: Final = 400
WHITE_PAD_VALUE: Final = 255

# A box clipped to the frame keeps this share of its area; anything smaller was
# mostly in the white padding added for short images.
MIN_KEPT_AREA_RATIO: Final = 0.5

# Composition guard rails. Below the grain floor, or above/below the coverage
# band, a share would be a claim the photo cannot support.
MIN_GRAINS_FOR_COMPOSITION: Final = 6
COVERAGE_MIN: Final = 0.05
COVERAGE_MAX: Final = 0.45
MIN_MEAN_CONFIDENCE: Final = 0.50

GATE_TOO_FEW_GRAINS: Final = "too_few_grains"
GATE_COVERAGE_LOW: Final = "coverage_low"
GATE_COVERAGE_HIGH: Final = "coverage_high"
GATE_CONFIDENCE_LOW: Final = "confidence_low"

SHARE_DECIMALS: Final = 4
CONFIDENCE_DECIMALS: Final = 4
RATIO_DECIMALS: Final = 4
