"""ONNX inference for the eight-variety grain detector.

Loaded once at application startup; a missing, modified, or wrong-shaped
artifact fails the boot instead of degrading every request. Inference is
CPU-bound and always dispatched to the service's thread pool.

The graph expects ``[1, 3, 1024, 1024]`` and emits ``[1, 9, anchors]``: four
box fields followed by eight class probabilities. Decoding is shared with the
defect detector; only the tiling around it is different.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Protocol

import cv2
import numpy as np

from app.ml.detection.postprocess import (
    DetectorOutputError,
    RawDetection,
    decode_predictions,
)
from app.ml.variety.constants import (
    BOX_FIELDS,
    DEFAULT_INPUT_SIZE,
    DEFAULT_MAX_GRAINS,
    DEFAULT_TILE_OVERLAP,
    EXPECTED_BATCH,
    EXPECTED_CHANNELS,
    NUM_CLASSES,
    PIXEL_SCALE,
)
from app.ml.variety.tiling import (
    clip_to_frame,
    iter_tiles,
    merge_across_tiles,
    pad_short_side,
)

SESSION_PROVIDERS = ("CPUExecutionProvider",)
HASH_CHUNK_SIZE = 1 << 20
EXPECTED_INPUT_RANK = 4
EXPECTED_OUTPUT_RANK = 3


class VarietyDetectorError(RuntimeError):
    """Raised when the variety model is missing, corrupt, or unusable."""


class VarietyDetector(Protocol):
    def detect(
        self,
        image_rgb: np.ndarray,
        *,
        confidence_threshold: float,
        iou_threshold: float,
    ) -> list[RawDetection]:
        """Return per-grain detections in original-photo pixel coordinates."""
        ...


def preprocess_tile(tile_rgb: np.ndarray, input_size: int) -> np.ndarray:
    """Normalize one tile to NCHW float32; resize only when the crop is not exact."""
    if tile_rgb.ndim != 3 or tile_rgb.shape[2] != EXPECTED_CHANNELS:
        raise VarietyDetectorError("The variety detector expects an RGB tile.")
    if tile_rgb.shape[0] != input_size or tile_rgb.shape[1] != input_size:
        tile_rgb = cv2.resize(
            tile_rgb, (input_size, input_size), interpolation=cv2.INTER_LINEAR
        )
    tensor = tile_rgb.astype(np.float32) * PIXEL_SCALE
    return np.ascontiguousarray(tensor.transpose(2, 0, 1)[None, ...])


class OnnxVarietyDetector:
    """ONNX Runtime detector for the trained YOLO11 variety model."""

    def __init__(
        self,
        model_path: str,
        sha256: str = "",
        input_size: int = DEFAULT_INPUT_SIZE,
        tile_overlap: float = DEFAULT_TILE_OVERLAP,
        max_grains: int = DEFAULT_MAX_GRAINS,
    ) -> None:
        path = Path(model_path) if model_path else None
        if path is None or not path.is_file():
            raise VarietyDetectorError(
                "VARIETY_MODEL_PATH is not set or the model file is missing. Export "
                "best.onnx from the trained checkpoint and ship the artifact."
            )
        if sha256 and sha256_file(path).lower() != sha256.lower():
            raise VarietyDetectorError(
                "The variety detector failed its SHA-256 check; refusing to load it."
            )
        try:
            import onnxruntime as ort
        except ImportError as error:
            raise VarietyDetectorError("onnxruntime is not installed.") from error

        self._session = ort.InferenceSession(
            str(path), providers=list(SESSION_PROVIDERS)
        )
        self._input_size = input_size
        self._tile_overlap = tile_overlap
        self._max_grains = max_grains

        inputs = self._session.get_inputs()
        outputs = self._session.get_outputs()
        if len(inputs) != 1 or len(outputs) != 1:
            raise VarietyDetectorError(
                "The variety detector must have exactly one input and one output."
            )
        self._input_name = inputs[0].name
        self._validate_input_shape(inputs[0].shape)
        self._validate_output_shape(outputs[0].shape)

    def _validate_input_shape(self, shape: list[object]) -> None:
        expected = (
            EXPECTED_BATCH,
            EXPECTED_CHANNELS,
            self._input_size,
            self._input_size,
        )
        normalized = tuple(
            dimension if isinstance(dimension, int) else -1 for dimension in shape
        )
        if len(normalized) != EXPECTED_INPUT_RANK or normalized != expected:
            raise VarietyDetectorError(
                f"The variety detector expects input {normalized}, but this server is "
                f"configured for {expected}. Export the ONNX at the size it was trained at."
            )

    def _validate_output_shape(self, shape: list[object]) -> None:
        channels = BOX_FIELDS + NUM_CLASSES
        normalized = tuple(
            dimension if isinstance(dimension, int) else -1 for dimension in shape
        )
        if len(normalized) != EXPECTED_OUTPUT_RANK:
            raise VarietyDetectorError(
                f"The variety detector output must be rank 3, got {normalized}."
            )
        if normalized[1] != channels and normalized[2] != channels:
            raise VarietyDetectorError(
                f"The variety detector output has no {channels}-channel axis: {normalized}. "
                "It was probably exported with a different class count."
            )

    def detect(
        self,
        image_rgb: np.ndarray,
        *,
        confidence_threshold: float,
        iou_threshold: float,
    ) -> list[RawDetection]:
        if image_rgb.ndim != 3 or image_rgb.shape[2] != EXPECTED_CHANNELS:
            raise VarietyDetectorError("The variety detector expects an RGB image.")

        height, width = image_rgb.shape[:2]
        canvas = pad_short_side(image_rgb, self._input_size)
        detections: list[RawDetection] = []

        for origin_x, origin_y, crop in iter_tiles(
            canvas, tile=self._input_size, overlap=self._tile_overlap
        ):
            tensor = preprocess_tile(crop, self._input_size)
            try:
                output = self._session.run(None, {self._input_name: tensor})[0]
                tile_detections = decode_predictions(
                    output,
                    confidence_threshold=confidence_threshold,
                    iou_threshold=iou_threshold,
                    input_size=self._input_size,
                    class_count=NUM_CLASSES,
                    max_detections=self._max_grains,
                )
            except DetectorOutputError as error:
                raise VarietyDetectorError(str(error)) from error

            for detection in tile_detections:
                x1, y1, x2, y2 = detection.box_xyxy
                detections.append(
                    RawDetection(
                        class_index=detection.class_index,
                        confidence=detection.confidence,
                        box_xyxy=(
                            x1 + origin_x,
                            y1 + origin_y,
                            x2 + origin_x,
                            y2 + origin_y,
                        ),
                    )
                )

        clipped = clip_to_frame(detections, width, height)
        return merge_across_tiles(clipped, iou_threshold, self._max_grains)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(HASH_CHUNK_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest()
