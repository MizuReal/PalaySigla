"""Assessment service: validate an uploaded paddy photo, run the defect
detector off the event loop, and aggregate detections into a reviewable result.

The detector is CPU-bound, so inference is dispatched to a bounded thread pool
and the event loop stays responsive for other requests.
"""

from __future__ import annotations

import asyncio
import time
from concurrent.futures import Executor
from functools import partial
from io import BytesIO

import numpy as np
from fastapi import HTTPException
from PIL import Image, ImageOps, UnidentifiedImageError

from app.core.config import Settings
from app.ml.detection.constants import (
    CLASS_LABELS,
    CLASS_NAMES,
    QUALITY_BY_SEVERITY,
    SEVERITY_HIGH,
    SEVERITY_LOW,
    SEVERITY_LOW_MAX,
    SEVERITY_MODERATE,
    SEVERITY_MODERATE_MAX,
    SEVERITY_NONE,
    SEVERITY_NONE_MAX,
)
from app.ml.detection.detector import DefectDetector, DetectorError
from app.ml.detection.postprocess import RawDetection
from app.ml.variety.composition import VarietySummary
from app.models.assessment import (
    AssessmentData,
    DefectDetection,
    Severity,
    SeverityBands,
    VarietyComposition,
    VarietyShare,
)
from app.services.variety import VarietyService

ALLOWED_CONTENT_TYPES = frozenset({"image/jpeg", "image/png"})
MAX_IMAGE_DIMENSION_PX = 12000
MAX_DECODE_PIXELS = 40_000_000
CONFIDENCE_DECIMALS = 4
BOX_DECIMALS = 5
RATIO_DECIMALS = 4

# The defect model always runs; variety only when an artifact is configured.
BASE_OUTPUTS = ("mold", "quality_status")
VARIETY_OUTPUT = "variety"
PROMISED_OUTPUTS = ("market_grade", "variety")

BAD_IMAGE_MESSAGE = "Upload a JPEG or PNG photo of the paddy sample."
IMAGE_TOO_LARGE_MESSAGE = "The photo is too large. Use an image smaller than 10 MB."
UNKNOWN_CLASS_MESSAGE = "The detector returned a class index outside the configured classes."
DETECTOR_FAILED_MESSAGE = "The defect model failed to run."

Image.MAX_IMAGE_PIXELS = MAX_DECODE_PIXELS


def decode_image(image_bytes: bytes) -> np.ndarray:
    """Decode to an RGB array, honouring EXIF orientation and dropping metadata."""
    try:
        with Image.open(BytesIO(image_bytes)) as image:
            transposed = ImageOps.exif_transpose(image)
            width, height = transposed.size
            if max(width, height) > MAX_IMAGE_DIMENSION_PX or width * height > MAX_DECODE_PIXELS:
                raise HTTPException(status_code=400, detail=BAD_IMAGE_MESSAGE)
            rgb = np.asarray(transposed.convert("RGB"))
    except HTTPException:
        raise
    except (UnidentifiedImageError, OSError, ValueError) as error:
        raise HTTPException(status_code=400, detail=BAD_IMAGE_MESSAGE) from error
    return np.ascontiguousarray(rgb)


def classify_severity(defect_rate: float) -> Severity:
    if defect_rate <= SEVERITY_NONE_MAX:
        return SEVERITY_NONE
    if defect_rate <= SEVERITY_LOW_MAX:
        return SEVERITY_LOW
    if defect_rate <= SEVERITY_MODERATE_MAX:
        return SEVERITY_MODERATE
    return SEVERITY_HIGH


def variety_payload(summary: VarietySummary | None) -> VarietyComposition | None:
    """Convert the counted summary into the API model, or None when disabled."""
    if summary is None:
        return None
    return VarietyComposition(
        top_class=summary.top_class,
        top_label=summary.top_label,
        top_share=summary.top_share,
        grains=summary.grains,
        tiles=summary.tiles,
        counts=summary.counts,
        shares=[
            VarietyShare(
                class_key=item.class_key,
                label=item.label,
                count=item.count,
                share=item.share,
                mean_confidence=item.mean_confidence,
            )
            for item in summary.shares
        ],
        coverage=summary.coverage,
        needs_review=summary.needs_review,
        review_reasons=list(summary.review_reasons),
    )


class AssessmentService:
    def __init__(
        self,
        detector: DefectDetector,
        executor: Executor,
        settings: Settings,
        variety: VarietyService | None = None,
    ) -> None:
        self._detector = detector
        self._executor = executor
        self._settings = settings
        self._variety = variety

    async def process(self, image_bytes: bytes, content_type: str | None) -> AssessmentData:
        if content_type not in ALLOWED_CONTENT_TYPES:
            raise HTTPException(status_code=400, detail=BAD_IMAGE_MESSAGE)
        if not image_bytes:
            raise HTTPException(status_code=400, detail=BAD_IMAGE_MESSAGE)
        if len(image_bytes) > self._settings.assess_max_image_bytes:
            raise HTTPException(status_code=400, detail=IMAGE_TOO_LARGE_MESSAGE)

        image_rgb = decode_image(image_bytes)
        loop = asyncio.get_running_loop()
        analyze = partial(
            self._detector.detect,
            image_rgb,
            confidence_threshold=self._settings.assess_confidence_threshold,
            iou_threshold=self._settings.assess_iou_threshold,
        )
        started = time.perf_counter()
        try:
            # Both models read the same decoded photo and run concurrently, so a
            # variety result never costs a second upload or a second decode.
            if self._variety is None:
                detections = await loop.run_in_executor(self._executor, analyze)
                variety_summary = None
            else:
                detections, variety_summary = await asyncio.gather(
                    loop.run_in_executor(self._executor, analyze),
                    self._variety.analyze(image_rgb),
                )
        except DetectorError as error:
            raise HTTPException(status_code=500, detail=DETECTOR_FAILED_MESSAGE) from error
        inference_ms = int((time.perf_counter() - started) * 1000)
        return self._assemble(detections, inference_ms, variety_summary)

    def _assemble(
        self,
        detections: list[RawDetection],
        inference_ms: int,
        variety: VarietySummary | None,
    ) -> AssessmentData:
        input_size = float(self._settings.assess_imgsz)
        review_threshold = self._settings.assess_review_confidence_threshold
        counts: dict[str, int] = dict.fromkeys(CLASS_NAMES, 0)
        converted: list[DefectDetection] = []
        covered_area = 0.0

        for detection in detections:
            if not 0 <= detection.class_index < len(CLASS_NAMES):
                raise HTTPException(status_code=500, detail=UNKNOWN_CLASS_MESSAGE)
            class_key = CLASS_NAMES[detection.class_index]
            x1, y1, x2, y2 = detection.box_xyxy
            normalized = [
                round(x1 / input_size, BOX_DECIMALS),
                round(y1 / input_size, BOX_DECIMALS),
                round((x2 - x1) / input_size, BOX_DECIMALS),
                round((y2 - y1) / input_size, BOX_DECIMALS),
            ]
            area_ratio = min(1.0, max(0.0, normalized[2] * normalized[3]))
            converted.append(
                DefectDetection(
                    class_key=class_key,
                    label=CLASS_LABELS[class_key],
                    confidence=round(detection.confidence, CONFIDENCE_DECIMALS),
                    box=normalized,
                    area_ratio=round(area_ratio, BOX_DECIMALS),
                    needs_review=detection.confidence < review_threshold,
                )
            )
            counts[class_key] += 1
            covered_area += area_ratio

        defect_rate = round(min(1.0, covered_area), RATIO_DECIMALS)
        severity = classify_severity(defect_rate)
        available_outputs = list(BASE_OUTPUTS)
        if variety is not None:
            available_outputs.append(VARIETY_OUTPUT)
        unavailable_outputs = [
            output for output in PROMISED_OUTPUTS if output not in available_outputs
        ]
        return AssessmentData(
            available_outputs=available_outputs,
            unavailable_outputs=unavailable_outputs,
            detections=converted,
            counts=counts,
            defect_rate=defect_rate,
            severity=severity,
            severity_bands=SeverityBands(
                none_max=SEVERITY_NONE_MAX,
                low_max=SEVERITY_LOW_MAX,
                moderate_max=SEVERITY_MODERATE_MAX,
            ),
            quality_status=QUALITY_BY_SEVERITY[severity],
            variety=variety_payload(variety),
            needs_review=any(item.needs_review for item in converted),
            review_confidence_threshold=round(review_threshold, CONFIDENCE_DECIMALS),
            inference_ms=inference_ms,
            imgsz=self._settings.assess_imgsz,
        )
