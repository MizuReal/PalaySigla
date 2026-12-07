"""Score the sensor-fusion heads on a held-out split.

The report keeps the same shape as the other PalaySigla pipelines: overall
accuracy, macro F1, per-class precision/recall/F1, and a confusion matrix.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from machine_learning.dataset import file_sha256
from machine_learning.palay_sensor_fusion.config import SensorConfig
from machine_learning.palay_sensor_fusion.dataset import load_samples, samples_for_split
from machine_learning.palay_sensor_fusion.features import (
    build_vector,
    feature_spec_sha256,
)
from machine_learning.palay_sensor_fusion.schema import (
    MOLD_LABELS,
    VARIETY_LABELS,
    Feature,
)

EVALUATION_SUMMARY_NAME = "evaluation.json"
MODEL_SPECS: Mapping[str, Mapping[str, Any]] = {
    "sensor_only": {
        "target": "variety_label",
        "features": "sensor_features",
        "labels": VARIETY_LABELS,
    },
    "image_only": {
        "target": "variety_label",
        "features": "image_features",
        "labels": VARIETY_LABELS,
    },
    "fusion": {"target": "variety_label", "features": "fusion_features", "labels": VARIETY_LABELS},
    "mold": {"target": "mold_label", "features": "fusion_features", "labels": MOLD_LABELS},
}


class EvaluationError(RuntimeError):
    """Raised when an artifact cannot be scored."""


def evaluate_predictions(
    y_true: Sequence[str],
    y_pred: Sequence[str],
    labels: Sequence[str],
) -> dict[str, Any]:
    try:
        from sklearn.metrics import (
            accuracy_score,
            confusion_matrix,
            f1_score,
            precision_recall_fscore_support,
        )
    except ImportError as error:
        raise EvaluationError(
            "scikit-learn is not installed. Run: pip install -r machine_learning/requirements.txt"
        ) from error

    precision, recall, f1, support = precision_recall_fscore_support(
        y_true,
        y_pred,
        labels=list(labels),
        zero_division=0,
    )
    per_class = {}
    for index, label in enumerate(labels):
        per_class[label] = {
            "precision": round(float(precision[index]), 4),
            "recall": round(float(recall[index]), 4),
            "f1": round(float(f1[index]), 4),
            "support": int(support[index]),
        }

    return {
        "accuracy": round(float(accuracy_score(y_true, y_pred)), 4),
        "macro_f1": round(
            float(
                f1_score(
                    y_true,
                    y_pred,
                    labels=list(labels),
                    average="macro",
                    zero_division=0,
                )
            ),
            4,
        ),
        "per_class": per_class,
        "confusion_matrix": confusion_matrix(y_true, y_pred, labels=list(labels)).tolist(),
        "labels": list(labels),
    }


def load_feature_spec(run_dir: Path) -> dict[str, Any]:
    path = run_dir / "feature_spec.json"
    if not path.is_file():
        raise EvaluationError(f"Feature spec not found: {path}. Train first.")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise EvaluationError(f"Cannot read {path}: {error}") from error


def load_model(path: Path) -> Any:
    try:
        import joblib
    except ImportError as error:
        raise EvaluationError(
            "joblib is not installed. Run: pip install -r machine_learning/requirements.txt"
        ) from error
    if not path.is_file():
        raise EvaluationError(f"Model not found: {path}. Train first.")
    return joblib.load(path)


def feature_list(spec: Mapping[str, Any], key: str) -> list[Feature]:
    raw = spec.get(key)
    if not isinstance(raw, list):
        raise EvaluationError(f"Feature spec has no {key!r} list.")
    features = []
    for item in raw:
        try:
            features.append(
                Feature(
                    name=str(item["name"]),
                    unit=str(item["unit"]),
                    minimum=float(item["minimum"]),
                    maximum=float(item["maximum"]),
                    default=None if item.get("default") is None else float(item["default"]),
                    optional=bool(item.get("optional", False)),
                )
            )
        except (KeyError, TypeError, ValueError) as error:
            raise EvaluationError(f"Malformed feature entry in {key}: {item!r}") from error
    return features


def model_matrix(samples: Sequence[Any], features: Sequence[Feature]) -> list[list[float]]:
    return [build_vector(sample.values, features) for sample in samples]


def evaluate_run(config: SensorConfig, split: str = "valid") -> dict[str, Any]:
    audit = load_samples(config)
    if audit.has_problems:
        raise EvaluationError(
            "Refusing to score while the audit reports problems:\n"
            + "\n".join(f"  - {problem}" for problem in audit.problems)
        )

    selected = samples_for_split(audit, split)
    if not selected:
        raise EvaluationError(f"Split {split!r} has no samples.")

    spec = load_feature_spec(config.run_dir)
    results: dict[str, Any] = {
        "split": split,
        "samples": len(selected),
        "feature_spec_sha256": feature_spec_sha256(),
        "models": {},
    }

    for model_name, model_spec in MODEL_SPECS.items():
        weights_path = config.run_dir / f"{model_name}.joblib"
        model = load_model(weights_path)
        features = feature_list(spec, model_spec["features"])
        matrix = model_matrix(selected, features)
        labels = list(model_spec["labels"])
        y_true = [sample.values[model_spec["target"]] for sample in selected]
        y_pred = [str(value) for value in model.predict(matrix)]
        results["models"][model_name] = {
            "weights": str(weights_path),
            "weights_sha256": file_sha256(weights_path),
            **evaluate_predictions(y_true, y_pred, labels),
        }

    destination = config.run_dir / EVALUATION_SUMMARY_NAME
    destination.write_text(json.dumps(results, indent=2), encoding="utf-8")
    return results
