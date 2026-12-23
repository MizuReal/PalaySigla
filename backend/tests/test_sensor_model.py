"""Tests for the ONNX sensor-fusion loader."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from app.ml.sensor import model as sensor_model
from app.ml.sensor.constants import CLASS_NAMES
from app.ml.sensor.model import OnnxSensorFusion, SensorFusionError


class FakeInput:
    name = "features"
    shape = (1, 2)


class FakeOutput:
    name = "probabilities"
    shape = (1, len(CLASS_NAMES))


class FakeSession:
    def __init__(self, probabilities: list[float]) -> None:
        self._probabilities = probabilities

    def get_inputs(self) -> list[FakeInput]:
        return [FakeInput()]

    def get_outputs(self) -> list[FakeOutput]:
        return [FakeOutput()]

    def run(self, _outputs: object, _inputs: object) -> list[np.ndarray]:
        return [np.asarray([self._probabilities], dtype=np.float32)]


def write_artifacts(tmp_path: Path) -> tuple[Path, Path]:
    model_path = tmp_path / "fusion.onnx"
    model_path.write_bytes(b"fake-model")
    spec_path = tmp_path / "fusion_feature_spec.json"
    spec_path.write_text(
        json.dumps(
            {
                "version": "test-v1",
                "classes": list(CLASS_NAMES),
                "features": ["mass_1000g", "moisture_pct"],
            }
        ),
        encoding="utf-8",
    )
    return model_path, spec_path


def test_predict_returns_the_top_class_and_review_flag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    model_path, spec_path = write_artifacts(tmp_path)
    probabilities = [0.05, 0.05, 0.05, 0.7, 0.05, 0.03, 0.03, 0.04]
    monkeypatch.setattr(
        sensor_model, "create_session", lambda _path: FakeSession(probabilities)
    )
    detector = OnnxSensorFusion(
        str(model_path), feature_spec_path=str(spec_path), review_threshold=0.8
    )

    prediction = detector.predict([27.0, 13.8])

    assert prediction.top_class == "RC218"
    assert prediction.top_label == "RC 218"
    assert prediction.confidence == pytest.approx(0.7)
    assert prediction.needs_review is True
    assert prediction.probabilities["RC218"] == pytest.approx(0.7)


def test_predict_rejects_wrong_feature_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    model_path, spec_path = write_artifacts(tmp_path)
    monkeypatch.setattr(
        sensor_model,
        "create_session",
        lambda _path: FakeSession([0.125] * len(CLASS_NAMES)),
    )
    detector = OnnxSensorFusion(str(model_path), feature_spec_path=str(spec_path))

    with pytest.raises(SensorFusionError, match="Expected 2 features"):
        detector.predict([27.0])


def test_rejects_bad_hash(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    model_path, spec_path = write_artifacts(tmp_path)
    monkeypatch.setattr(
        sensor_model,
        "create_session",
        lambda _path: FakeSession([0.125] * len(CLASS_NAMES)),
    )

    with pytest.raises(SensorFusionError, match="SHA-256"):
        OnnxSensorFusion(
            str(model_path),
            sha256="bad",
            feature_spec_path=str(spec_path),
        )


def test_rejects_wrong_class_contract(tmp_path: Path) -> None:
    model_path, _spec_path = write_artifacts(tmp_path)
    bad_spec = tmp_path / "bad_spec.json"
    bad_spec.write_text(
        json.dumps({"version": "test", "classes": ["A", "B"], "features": ["a"]}),
        encoding="utf-8",
    )

    with pytest.raises(SensorFusionError, match="serving contract"):
        OnnxSensorFusion(str(model_path), feature_spec_path=str(bad_spec))
