"""Turn per-grain detections into variety shares.

This is a counting problem, not a classification one: every detected grain is a
vote and a share is that class's votes over the total. The gates exist because a
share computed from three grains, or from a photo where the sample fills the
frame, is a claim the photo cannot support — the caller reports "retake", not 0 %.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from app.ml.detection.postprocess import RawDetection
from app.ml.variety.constants import (
    CLASS_LABELS,
    CLASS_NAMES,
    CONFIDENCE_DECIMALS,
    COVERAGE_MAX,
    COVERAGE_MIN,
    GATE_CONFIDENCE_LOW,
    GATE_COVERAGE_HIGH,
    GATE_COVERAGE_LOW,
    GATE_TOO_FEW_GRAINS,
    MIN_GRAINS_FOR_COMPOSITION,
    MIN_MEAN_CONFIDENCE,
    NUM_CLASSES,
    RATIO_DECIMALS,
    SHARE_DECIMALS,
)


class VarietyCompositionError(RuntimeError):
    """Raised when a detection cannot be attributed to a configured variety."""


@dataclass(frozen=True)
class VarietyShareSummary:
    class_key: str
    label: str
    count: int
    share: float
    mean_confidence: float


@dataclass(frozen=True)
class VarietySummary:
    top_class: str | None
    top_label: str | None
    top_share: float
    grains: int
    tiles: int
    counts: dict[str, int]
    shares: tuple[VarietyShareSummary, ...]
    coverage: float
    needs_review: bool
    review_reasons: tuple[str, ...]


def aggregate(
    detections: Sequence[RawDetection],
    *,
    frame_width: int,
    frame_height: int,
    tiles: int,
) -> VarietySummary:
    """Count grains per variety and apply the capture gates."""
    counts = dict.fromkeys(CLASS_NAMES, 0)
    confidence_sums = dict.fromkeys(CLASS_NAMES, 0.0)
    covered_area = 0.0

    for detection in detections:
        if not 0 <= detection.class_index < NUM_CLASSES:
            raise VarietyCompositionError(
                f"Detection class {detection.class_index} is outside the "
                f"{NUM_CLASSES}-class contract."
            )
        class_key = CLASS_NAMES[detection.class_index]
        counts[class_key] += 1
        confidence_sums[class_key] += detection.confidence
        x1, y1, x2, y2 = detection.box_xyxy
        covered_area += max(0.0, x2 - x1) * max(0.0, y2 - y1)

    frame_area = float(frame_width) * float(frame_height)
    coverage = min(1.0, covered_area / frame_area) if frame_area > 0 else 0.0
    grains = sum(counts.values())

    shares = tuple(
        sorted(
            (
                VarietyShareSummary(
                    class_key=class_key,
                    label=CLASS_LABELS[class_key],
                    count=counts[class_key],
                    share=round(counts[class_key] / grains, SHARE_DECIMALS) if grains else 0.0,
                    mean_confidence=(
                        round(confidence_sums[class_key] / counts[class_key], CONFIDENCE_DECIMALS)
                        if counts[class_key]
                        else 0.0
                    ),
                )
                for class_key in CLASS_NAMES
            ),
            key=lambda item: (-item.count, CLASS_NAMES.index(item.class_key)),
        )
    )

    top = shares[0] if grains else None
    mean_confidence = sum(confidence_sums.values()) / grains if grains else 0.0
    review_reasons = gate_reasons(grains=grains, coverage=coverage, mean_confidence=mean_confidence)

    return VarietySummary(
        top_class=top.class_key if top else None,
        top_label=top.label if top else None,
        top_share=top.share if top else 0.0,
        grains=grains,
        tiles=tiles,
        counts=counts,
        shares=shares,
        coverage=round(coverage, RATIO_DECIMALS),
        needs_review=bool(review_reasons),
        review_reasons=review_reasons,
    )


def gate_reasons(
    *,
    grains: int,
    coverage: float,
    mean_confidence: float,
) -> tuple[str, ...]:
    """Reasons the photo cannot support a share, in a stable reporting order."""
    reasons: list[str] = []
    if grains < MIN_GRAINS_FOR_COMPOSITION:
        reasons.append(GATE_TOO_FEW_GRAINS)
    if coverage < COVERAGE_MIN:
        reasons.append(GATE_COVERAGE_LOW)
    elif coverage > COVERAGE_MAX:
        reasons.append(GATE_COVERAGE_HIGH)
    if grains and mean_confidence < MIN_MEAN_CONFIDENCE:
        reasons.append(GATE_CONFIDENCE_LOW)
    return tuple(reasons)
