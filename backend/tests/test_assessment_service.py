from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import HTTPException

from app.core.config import Settings
from app.ml.detection.constants import (
    SEVERITY_HIGH,
    SEVERITY_LOW,
    SEVERITY_MODERATE,
    SEVERITY_NONE,
)
from app.ml.detection.postprocess import RawDetection
from app.services.assessment import AssessmentService, classify_severity
from app.services.variety import VarietyService
from tests.assessment_fixtures import (
    FakeDetector,
    FakeVarietyDetector,
    encode_image,
    make_detection,
)


def _service(detections: list[RawDetection], **overrides) -> AssessmentService:
    settings = Settings(_env_file=None, **overrides)
    return AssessmentService(
        detector=FakeDetector(detections),
        executor=ThreadPoolExecutor(max_workers=1),
        settings=settings,
    )


async def test_process_aggregates_detections_into_a_reviewable_result() -> None:
    detections = [
        make_detection(confidence=0.9, box=(0.0, 0.0, 128.0, 128.0)),
        make_detection(confidence=0.8, box=(640.0, 640.0, 768.0, 768.0)),
    ]
    service = _service(detections)

    data = await service.process(encode_image(), "image/png")

    assert data.counts == {"mold_discoloration": 2}
    assert data.defect_rate == pytest.approx(0.02)
    assert data.severity == SEVERITY_MODERATE
    assert data.severity_bands.none_max == pytest.approx(0.0025)
    assert data.severity_bands.low_max == pytest.approx(0.01)
    assert data.severity_bands.moderate_max == pytest.approx(0.03)
    assert data.quality_status == "fair"
    assert data.needs_review is False
    assert data.review_confidence_threshold == pytest.approx(0.55)
    assert data.detections[0].box == [0.0, 0.0, 0.1, 0.1]
    assert data.detections[0].needs_review is False
    assert data.available_outputs == ["mold", "quality_status"]
    assert data.unavailable_outputs == ["market_grade", "variety"]
    assert data.imgsz == 1280
    assert data.inference_ms >= 0


async def test_empty_result_reports_no_defects() -> None:
    service = _service([])

    data = await service.process(encode_image(), "image/png")

    assert data.counts == {"mold_discoloration": 0}
    assert data.defect_rate == 0.0
    assert data.severity == SEVERITY_NONE
    assert data.quality_status == "premium"
    assert data.needs_review is False


async def test_low_confidence_detection_sets_needs_review() -> None:
    service = _service(
        [make_detection(confidence=0.40)],
        assess_review_confidence_threshold=0.55,
    )

    data = await service.process(encode_image(), "image/png")

    assert data.needs_review is True
    assert data.detections[0].confidence == pytest.approx(0.4)
    assert data.detections[0].needs_review is True
    assert data.review_confidence_threshold == pytest.approx(0.55)


async def test_only_low_confidence_detections_are_flagged() -> None:
    service = _service(
        [
            make_detection(confidence=0.9),
            make_detection(confidence=0.30, box=(200.0, 200.0, 260.0, 260.0)),
        ],
        assess_review_confidence_threshold=0.55,
    )

    data = await service.process(encode_image(), "image/png")

    assert [detection.needs_review for detection in data.detections] == [False, True]
    assert data.needs_review is True


async def test_detector_receives_the_decoded_photo_untouched() -> None:
    detector = FakeDetector([])
    service = AssessmentService(
        detector=detector,
        executor=ThreadPoolExecutor(max_workers=1),
        settings=Settings(_env_file=None),
    )

    await service.process(encode_image(width=1600, height=900), "image/png")

    assert detector.image_shape == (900, 1600, 3)


async def test_rejects_non_image_content_type() -> None:
    service = _service([])

    with pytest.raises(HTTPException) as error:
        await service.process(b"not an image", "application/pdf")

    assert error.value.status_code == 400


async def test_rejects_oversized_payload() -> None:
    service = _service([], assess_max_image_bytes=1024)

    with pytest.raises(HTTPException) as error:
        await service.process(b"x" * 2048, "image/jpeg")

    assert error.value.status_code == 400


async def test_rejects_corrupt_image_bytes() -> None:
    service = _service([])

    with pytest.raises(HTTPException) as error:
        await service.process(b"\xff\xd8not-a-real-jpeg", "image/jpeg")

    assert error.value.status_code == 400


def test_classify_severity_bands() -> None:
    assert classify_severity(0.0) == SEVERITY_NONE
    assert classify_severity(0.001) == SEVERITY_NONE
    assert classify_severity(0.0026) == SEVERITY_LOW
    assert classify_severity(0.0099) == SEVERITY_LOW
    assert classify_severity(0.011) == SEVERITY_MODERATE
    assert classify_severity(0.031) == SEVERITY_HIGH


async def test_variety_runs_on_the_same_photo_and_reports_shares() -> None:
    settings = Settings(_env_file=None)
    variety_detections = [
        make_detection(confidence=0.9, box=(10.0, 10.0, 110.0, 110.0), class_index=4)
        for _ in range(6)
    ] + [
        make_detection(confidence=0.8, box=(200.0, 200.0, 300.0, 300.0), class_index=1)
        for _ in range(2)
    ]
    variety_detector = FakeVarietyDetector(variety_detections)
    service = AssessmentService(
        detector=FakeDetector([make_detection(confidence=0.9)]),
        executor=ThreadPoolExecutor(max_workers=1),
        settings=settings,
        variety=VarietyService(
            detector=variety_detector,
            executor=ThreadPoolExecutor(max_workers=1),
            settings=settings,
        ),
    )

    data = await service.process(encode_image(), "image/png")

    assert data.available_outputs == ["mold", "quality_status", "variety"]
    assert data.unavailable_outputs == ["market_grade"]
    assert data.variety is not None
    assert data.variety.grains == 8
    assert data.variety.top_class == "RC222"
    assert data.variety.top_label == "RC 222"
    assert data.variety.top_share == pytest.approx(0.75)
    assert data.variety.counts["RC160"] == 2
    assert data.variety.needs_review is False
    assert data.variety.tiles >= 1
    assert variety_detector.calls == 1
    assert variety_detector.image_shape == (960, 1280, 3)


async def test_variety_stays_unavailable_without_a_configured_model() -> None:
    data = await _service([]).process(encode_image(), "image/png")

    assert data.variety is None
    assert data.unavailable_outputs == ["market_grade", "variety"]
