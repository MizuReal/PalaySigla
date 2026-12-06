"""Variety service: run the tiled detector off the event loop and count shares.

Separate from the defect assessment service on purpose: the two models run
concurrently on the one decoded photo, and the variety feature can be switched
off by configuration without touching the defect path.
"""

from __future__ import annotations

import asyncio
from concurrent.futures import Executor
from functools import partial

import numpy as np
from fastapi import HTTPException

from app.core.config import Settings
from app.ml.variety.composition import (
    VarietyCompositionError,
    VarietySummary,
    aggregate,
)
from app.ml.variety.detector import VarietyDetector, VarietyDetectorError
from app.ml.variety.tiling import tile_count

VARIETY_FAILED_MESSAGE = "The variety model failed to run."


class VarietyService:
    def __init__(
        self,
        detector: VarietyDetector,
        executor: Executor,
        settings: Settings,
    ) -> None:
        self._detector = detector
        self._executor = executor
        self._settings = settings

    async def analyze(self, image_rgb: np.ndarray) -> VarietySummary:
        loop = asyncio.get_running_loop()
        try:
            return await loop.run_in_executor(self._executor, partial(self._run, image_rgb))
        except (VarietyDetectorError, VarietyCompositionError) as error:
            raise HTTPException(status_code=500, detail=VARIETY_FAILED_MESSAGE) from error

    def _run(self, image_rgb: np.ndarray) -> VarietySummary:
        height, width = image_rgb.shape[:2]
        detections = self._detector.detect(
            image_rgb,
            confidence_threshold=self._settings.variety_confidence_threshold,
            iou_threshold=self._settings.variety_iou_threshold,
        )
        tiles = tile_count(
            width,
            height,
            tile=self._settings.variety_imgsz,
            overlap=self._settings.variety_tile_overlap,
        )
        return aggregate(
            detections,
            frame_width=width,
            frame_height=height,
            tiles=tiles,
        )
