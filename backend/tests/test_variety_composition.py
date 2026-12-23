"""Unit tests for variety counting, shares, and capture gates."""

from __future__ import annotations

import pytest

from app.ml.detection.postprocess import RawDetection
from app.ml.variety.composition import VarietyCompositionError, aggregate, gate_reasons
from app.ml.variety.constants import (
    GATE_CONFIDENCE_LOW,
    GATE_COVERAGE_HIGH,
    GATE_COVERAGE_LOW,
    GATE_TOO_FEW_GRAINS,
    MIN_GRAINS_FOR_COMPOSITION,
)

FRAME = (1000, 1000)
BOX = (0.0, 0.0, 100.0, 100.0)  # 1% of the frame each


def grain(class_index: int, confidence: float = 0.9, box=BOX) -> RawDetection:
    return RawDetection(class_index=class_index, confidence=confidence, box_xyxy=box)


def test_counts_and_shares_add_up() -> None:
    detections = [grain(4)] * 6 + [grain(1)] * 2

    summary = aggregate(
        detections, frame_width=FRAME[0], frame_height=FRAME[1], tiles=4
    )

    assert summary.grains == 8
    assert summary.counts == {
        "LONGPIN": 0,
        "RC160": 2,
        "RC216": 0,
        "RC218": 0,
        "RC222": 6,
        "JACKPOT": 0,
        "MALAGKIT": 0,
        "RC440": 0,
    }
    assert summary.top_class == "RC222"
    assert summary.top_label == "RC 222"
    assert summary.top_share == pytest.approx(0.75)
    assert sum(item.share for item in summary.shares) == pytest.approx(1.0)
    assert summary.needs_review is False
    assert summary.review_reasons == ()


def test_shares_are_ordered_by_count() -> None:
    detections = [grain(2)] * 3 + [grain(0)] * 4 + [grain(3)] * 1

    summary = aggregate(
        detections, frame_width=FRAME[0], frame_height=FRAME[1], tiles=1
    )

    assert [item.class_key for item in summary.shares][:3] == [
        "LONGPIN",
        "RC216",
        "RC218",
    ]


def test_ties_fall_back_to_class_order() -> None:
    detections = [grain(3)] * 3 + [grain(1)] * 3

    summary = aggregate(
        detections, frame_width=FRAME[0], frame_height=FRAME[1], tiles=1
    )

    assert summary.top_class == "RC160"


def test_mean_confidence_is_per_variety() -> None:
    detections = [grain(4, 0.8), grain(4, 0.6), grain(1, 0.95)]

    summary = aggregate(
        detections, frame_width=FRAME[0], frame_height=FRAME[1], tiles=1
    )

    rc222 = next(item for item in summary.shares if item.class_key == "RC222")
    rc160 = next(item for item in summary.shares if item.class_key == "RC160")
    assert rc222.mean_confidence == pytest.approx(0.7)
    assert rc160.mean_confidence == pytest.approx(0.95)


def test_coverage_is_the_share_of_the_frame_inside_boxes() -> None:
    detections = [grain(0, box=(0.0, 0.0, 200.0, 250.0))]

    summary = aggregate(
        detections, frame_width=FRAME[0], frame_height=FRAME[1], tiles=1
    )

    assert summary.coverage == pytest.approx(0.05)


def test_empty_photo_is_flagged_rather_than_reported_as_zero() -> None:
    summary = aggregate([], frame_width=FRAME[0], frame_height=FRAME[1], tiles=1)

    assert summary.grains == 0
    assert summary.top_class is None
    assert summary.top_share == 0.0
    assert summary.needs_review is True
    assert summary.review_reasons == (GATE_TOO_FEW_GRAINS, GATE_COVERAGE_LOW)


def test_too_few_grains_blocks_a_share() -> None:
    detections = [grain(4)] * (MIN_GRAINS_FOR_COMPOSITION - 1)

    summary = aggregate(
        detections, frame_width=FRAME[0], frame_height=FRAME[1], tiles=1
    )

    assert GATE_TOO_FEW_GRAINS in summary.review_reasons


def test_grains_filling_the_frame_are_flagged() -> None:
    detections = [grain(0, box=(0.0, 0.0, 900.0, 900.0))] * 6

    summary = aggregate(
        detections, frame_width=FRAME[0], frame_height=FRAME[1], tiles=1
    )

    assert summary.coverage == 1.0
    assert GATE_COVERAGE_HIGH in summary.review_reasons


def test_low_confidence_blocks_a_share() -> None:
    detections = [grain(4, confidence=0.3)] * 8

    summary = aggregate(
        detections, frame_width=FRAME[0], frame_height=FRAME[1], tiles=1
    )

    assert GATE_CONFIDENCE_LOW in summary.review_reasons


def test_a_class_outside_the_contract_is_rejected() -> None:
    with pytest.raises(VarietyCompositionError, match="outside the 8-class contract"):
        aggregate([grain(8)], frame_width=FRAME[0], frame_height=FRAME[1], tiles=1)


def test_gate_reasons_stay_in_a_stable_order() -> None:
    assert gate_reasons(grains=0, coverage=0.0, mean_confidence=0.0) == (
        GATE_TOO_FEW_GRAINS,
        GATE_COVERAGE_LOW,
    )
    assert gate_reasons(grains=10, coverage=0.2, mean_confidence=0.9) == ()
