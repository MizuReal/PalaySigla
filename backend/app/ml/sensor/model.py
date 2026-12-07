"""ONNX inference for the sample-level sensor-fusion head.

Loaded once at application startup. A missing, modified, or wrong-shaped
artifact fails the boot instead of turning every request into a guess.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import numpy as np

from app.ml.sensor.constants import (
    CLASS_LABELS,
    CLASS_NAMES,
    DEFAULT_REVIEW_THRESHOLD,
    EXPECTED_BATCH,
    EXPECTED_INPUT_RANK,
    NUM_CLASSES,
    PROBABILITY_SUM_TOLERANCE,
)

HASH_CHUNK_SIZE = 1 << 20
SESSION_PROVIDERS = ("CPUExecutionProvider",)
OUTPUT_RANK = 2


class SensorFusionError(RuntimeError):
    """Raised when the sensor-fusion artifact cannot be loaded or interpreted."""


@dataclass(frozen=True)
class SensorPrediction:
    model_version: str
    top_class: str
    top_label: str
    confidence: float
    probabilities: dict[str, float]
    needs_review: bool


class SensorFusionDetector(Protocol):
    def predict(self, features: Sequence[float]) -> SensorPrediction:
        """Return the calibrated-class probability view for one sample."""
        ...


def create_session(model_path: Path) -> Any:
    try:
        import onnxruntime as ort
    except ImportError as error:
        raise SensorFusionError("onnxruntime is not installed.") from error
    return ort.InferenceSession(str(model_path), providers=list(SESSION_PROVIDERS))


def load_feature_spec(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise SensorFusionError(f"Feature spec not found: {path}.")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise SensorFusionError(f"Cannot read feature spec {path}: {error}") from error
    if not isinstance(payload, dict):
        raise SensorFusionError(f"{path} must contain a JSON object.")
    features = payload.get("features")
    classes = payload.get("classes")
    if not isinstance(features, list) or not features:
        raise SensorFusionError(f"{path} has no feature list.")
    if not isinstance(classes, list) or tuple(classes) != CLASS_NAMES:
        raise SensorFusionError(
            f"{path} declares classes {classes}, but the serving contract is {list(CLASS_NAMES)}."
        )
    if len(set(map(str, features))) != len(features):
        raise SensorFusionError(f"{path} has duplicate feature names.")
    return payload


class OnnxSensorFusion:
    """ONNX Runtime wrapper around the exported sensor-fusion head."""

    def __init__(
        self,
        model_path: str,
        sha256: str = "",
        feature_spec_path: str = "",
        review_threshold: float = DEFAULT_REVIEW_THRESHOLD,
    ) -> None:
        path = Path(model_path) if model_path else None
        if path is None or not path.is_file():
            raise SensorFusionError(
                "SENSOR_FUSION_MODEL_PATH is not set or the model file is missing."
            )
        if sha256 and sha256_file(path).lower() != sha256.lower():
            raise SensorFusionError(
                "The sensor-fusion model failed its SHA-256 check; refusing to load it."
            )

        spec_path = Path(feature_spec_path) if feature_spec_path else None
        if spec_path is None:
            raise SensorFusionError("SENSOR_FUSION_FEATURE_SPEC_PATH is not set.")
        spec = load_feature_spec(spec_path)

        self._session = create_session(path)
        self._feature_names = tuple(str(name) for name in spec["features"])
        self._model_version = str(spec.get("version", "unknown"))
        self._review_threshold = review_threshold

        inputs = self._session.get_inputs()
        outputs = self._session.get_outputs()
        if len(inputs) != 1:
            raise SensorFusionError("The sensor-fusion model must have exactly one input.")
        if not outputs:
            raise SensorFusionError("The sensor-fusion model has no outputs.")
        self._input_name = inputs[0].name
        self._probability_output_index = self._find_probability_output(outputs)
        self._validate_input_shape(inputs[0].shape)

    @property
    def feature_names(self) -> tuple[str, ...]:
        return self._feature_names

    @property
    def feature_count(self) -> int:
        return len(self._feature_names)

    @property
    def model_version(self) -> str:
        return self._model_version

    def _validate_input_shape(self, shape: list[object]) -> None:
        normalized = tuple(dimension if isinstance(dimension, int) else -1 for dimension in shape)
        expected = (EXPECTED_BATCH, self.feature_count)
        if len(normalized) != EXPECTED_INPUT_RANK or normalized != expected:
            raise SensorFusionError(
                f"The sensor-fusion model expects input {normalized}, but the feature spec "
                f"defines {expected}."
            )

    def _find_probability_output(self, outputs: list[Any]) -> int:
        for index, output in enumerate(outputs):
            shape = tuple(
                dimension if isinstance(dimension, int) else -1 for dimension in output.shape
            )
            if len(shape) == OUTPUT_RANK and shape[1] == NUM_CLASSES:
                return index
        shapes = [tuple(output.shape) for output in outputs]
        raise SensorFusionError(
            f"The sensor-fusion model has no [N, {NUM_CLASSES}] probability output: {shapes}."
        )

    def predict(self, features: Sequence[float]) -> SensorPrediction:
        if len(features) != self.feature_count:
            raise SensorFusionError(f"Expected {self.feature_count} features, got {len(features)}.")
        values = np.asarray(features, dtype=np.float32)
        if values.ndim != 1 or not np.isfinite(values).all():
            raise SensorFusionError("Sensor features must be one finite vector.")

        outputs = self._session.run(None, {self._input_name: values[None, :]})
        probabilities = np.asarray(outputs[self._probability_output_index], dtype=np.float64)
        if probabilities.shape != (EXPECTED_BATCH, NUM_CLASSES):
            raise SensorFusionError(
                f"Probability output has shape {probabilities.shape}, expected "
                f"{(EXPECTED_BATCH, NUM_CLASSES)}."
            )
        row = probabilities[0]
        if not np.isfinite(row).all() or (row < 0).any() or (row > 1).any():
            raise SensorFusionError("Probability output contains values outside [0, 1].")
        if abs(float(row.sum()) - 1.0) > PROBABILITY_SUM_TOLERANCE:
            raise SensorFusionError(f"Probability output does not sum to 1: {float(row.sum())}.")

        top_index = int(row.argmax())
        top_class = CLASS_NAMES[top_index]
        confidence = float(row[top_index])
        return SensorPrediction(
            model_version=self._model_version,
            top_class=top_class,
            top_label=CLASS_LABELS[top_class],
            confidence=confidence,
            probabilities={name: float(row[index]) for index, name in enumerate(CLASS_NAMES)},
            needs_review=confidence < self._review_threshold,
        )


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(HASH_CHUNK_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest()
