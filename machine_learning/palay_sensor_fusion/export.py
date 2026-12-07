"""Export the sensor-fusion heads to ONNX and verify parity.

The serving contract is the feature order in ``feature_spec.json``. The graph is
exported with a fixed batch of one, so the backend can reject a wrong feature
count at boot instead of silently reordering inputs.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from machine_learning.dataset import file_sha256
from machine_learning.palay_sensor_fusion.config import SensorConfig
from machine_learning.palay_sensor_fusion.dataset import (
    load_samples,
    samples_for_split,
)
from machine_learning.palay_sensor_fusion.evaluate import (
    MODEL_SPECS,
    feature_list,
    load_feature_spec,
    load_model,
    model_matrix,
)
from machine_learning.palay_sensor_fusion.features import feature_spec_sha256

EXPORT_SUMMARY_NAME = "export.json"
PARITY_SAMPLES = 5
MAX_PARITY_DELTA = 1e-4
EXPORT_BATCH_SIZE = 1


class ExportError(RuntimeError):
    """Raised when an artifact cannot be exported or verified."""


def export_run(config: SensorConfig) -> dict[str, Any]:
    try:
        from onnxruntime import InferenceSession
        from skl2onnx import to_onnx
        from skl2onnx.common.data_types import FloatTensorType
    except ImportError as error:
        raise ExportError(
            "onnxruntime and skl2onnx are required. "
            "Run: pip install -r machine_learning/requirements.txt"
        ) from error

    audit = load_samples(config)
    if audit.has_problems:
        raise ExportError(
            "Refusing to export while the audit reports problems:\n"
            + "\n".join(f"  - {problem}" for problem in audit.problems)
        )
    valid_samples = samples_for_split(audit, "valid")
    if len(valid_samples) < PARITY_SAMPLES:
        raise ExportError(f"Need at least {PARITY_SAMPLES} valid samples for parity.")

    spec = load_feature_spec(config.run_dir)
    payload: dict[str, Any] = {
        "feature_spec_sha256": feature_spec_sha256(),
        "feature_spec": str(config.run_dir / "feature_spec.json"),
        "models": {},
    }

    for model_name, model_spec in MODEL_SPECS.items():
        weights_path = config.run_dir / f"{model_name}.joblib"
        model = load_model(weights_path)
        features = feature_list(spec, model_spec["features"])
        sample_rows = model_matrix(valid_samples[:PARITY_SAMPLES], features)
        try:
            import numpy as np
        except ImportError as error:
            raise ExportError("numpy is required for the ONNX export.") from error

        matrix = np.asarray(sample_rows, dtype=np.float32)
        onnx_model = to_onnx(
            model,
            initial_types=[("features", FloatTensorType([EXPORT_BATCH_SIZE, len(features)]))],
            options={id(model): {"zipmap": False}},
        )
        onnx_path = config.run_dir / f"{model_name}.onnx"
        onnx_path.write_bytes(onnx_model.SerializeToString())

        model_spec_path = config.run_dir / f"{model_name}_feature_spec.json"
        model_spec_path.write_text(
            json.dumps(
                {
                    "version": spec["version"],
                    "classes": list(model_spec["labels"]),
                    "features": [feature.name for feature in features],
                },
                indent=2,
            ),
            encoding="utf-8",
        )

        session = InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
        inputs = session.get_inputs()
        if len(inputs) != 1:
            raise ExportError(f"{onnx_path} must have exactly one input.")
        input_shape = tuple(inputs[0].shape)
        expected = (1, len(features))
        if input_shape != expected:
            raise ExportError(
                f"{onnx_path} expects input {input_shape}, but the feature spec is {expected}."
            )

        probability_rows = []
        for row in matrix:
            output = session.run(None, {inputs[0].name: row[None, :]})
            probability_rows.append(
                select_probabilities(output, len(model_spec["labels"]), onnx_path)[0]
            )
        probabilities = np.stack(probability_rows)
        expected_probabilities = model.predict_proba(matrix)
        max_delta = float(np.max(np.abs(probabilities - expected_probabilities)))
        if max_delta > MAX_PARITY_DELTA:
            raise ExportError(
                f"{onnx_path} parity failed: max probability delta {max_delta:.6f} "
                f"> {MAX_PARITY_DELTA}."
            )

        payload["models"][model_name] = {
            "onnx": str(onnx_path),
            "onnx_sha256": file_sha256(onnx_path),
            "feature_spec": str(model_spec_path),
            "feature_spec_sha256": file_sha256(model_spec_path),
            "weights_sha256": file_sha256(weights_path),
            "input_shape": list(input_shape),
            "features": [feature.name for feature in features],
            "classes": list(model_spec["labels"]),
            "parity_max_delta": round(max_delta, 8),
        }

    destination = config.run_dir / EXPORT_SUMMARY_NAME
    destination.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    payload["summary_path"] = str(destination)
    return payload


def select_probabilities(outputs: list[Any], class_count: int, source: Path) -> Any:
    try:
        import numpy as np
    except ImportError as error:
        raise ExportError("numpy is required for the ONNX export.") from error

    for output in outputs:
        array = np.asarray(output)
        if array.ndim == 2 and array.shape[1] == class_count:
            return array
    shapes = [tuple(np.asarray(output).shape) for output in outputs]
    raise ExportError(f"{source} has no [N, {class_count}] probability output: {shapes}.")
