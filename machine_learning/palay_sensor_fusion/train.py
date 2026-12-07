"""Train the sample-level sensor-fusion heads.

Four heads are fitted from the same CSV:

* sensor-only: hardware features → variety
* image-only: aggregate image features → variety
* fusion: hardware + image features → variety
* mold: hardware + image features → mold severity

The small data budget is deliberate: a random forest is more appropriate than a
deep network until there are thousands of independent samples.
"""

from __future__ import annotations

import json
from typing import Any

from machine_learning.dataset import file_sha256
from machine_learning.palay_sensor_fusion.config import SensorConfig
from machine_learning.palay_sensor_fusion.dataset import (
    format_audit,
    load_samples,
    samples_for_split,
)
from machine_learning.palay_sensor_fusion.evaluate import (
    MODEL_SPECS,
    evaluate_predictions,
    feature_list,
    model_matrix,
)
from machine_learning.palay_sensor_fusion.features import feature_spec_sha256
from machine_learning.palay_sensor_fusion.schema import feature_spec

RUN_SUMMARY_NAME = "run_summary.json"
FEATURE_SPEC_NAME = "feature_spec.json"
EVALUATION_NAME = "evaluation.json"


class TrainingError(RuntimeError):
    """Raised when a run cannot start or produced no usable artifact."""


def require_ml() -> Any:
    try:
        from sklearn.ensemble import RandomForestClassifier
    except ImportError as error:
        raise TrainingError(
            "scikit-learn is not installed. Run: pip install -r machine_learning/requirements.txt"
        ) from error
    return RandomForestClassifier


def require_joblib() -> Any:
    try:
        import joblib
    except ImportError as error:
        raise TrainingError(
            "joblib is not installed. Run: pip install -r machine_learning/requirements.txt"
        ) from error
    return joblib


def build_classifier(config: SensorConfig) -> Any:
    classifier = require_ml()
    return classifier(
        n_estimators=int(config.train["n_estimators"]),
        max_depth=int(config.train["max_depth"]),
        min_samples_leaf=int(config.train["min_samples_leaf"]),
        random_state=int(config.train["random_state"]),
        class_weight="balanced",
        n_jobs=1,
    )


def train(config: SensorConfig) -> dict[str, Any]:
    audit = load_samples(config)
    print(format_audit(audit))
    if audit.has_problems:
        raise TrainingError(
            "Refusing to train while the audit reports problems:\n"
            + "\n".join(f"  - {problem}" for problem in audit.problems)
        )

    train_samples = samples_for_split(audit, "train")
    valid_samples = samples_for_split(audit, "valid")
    if not train_samples or not valid_samples:
        raise TrainingError("Both train and valid splits need samples.")

    config.run_dir.mkdir(parents=True, exist_ok=True)
    joblib = require_joblib()
    spec = feature_spec()
    spec_path = config.run_dir / FEATURE_SPEC_NAME
    spec_path.write_text(json.dumps(spec, indent=2), encoding="utf-8")

    summary: dict[str, Any] = {
        "run_name": config.run_name,
        "dataset_root": str(config.dataset_root),
        "target": config.target,
        "split_counts": dict(audit.split_counts),
        "variety_counts": audit.variety_counts,
        "mold_counts": audit.mold_counts,
        "feature_spec": str(spec_path),
        "feature_spec_sha256": feature_spec_sha256(),
        "models": {},
    }

    for model_name, model_spec in MODEL_SPECS.items():
        features = feature_list(spec, model_spec["features"])
        labels = list(model_spec["labels"])
        target = str(model_spec["target"])

        present = {sample.values[target] for sample in train_samples}
        if len(present) < 2:
            raise TrainingError(
                f"Model {model_name} needs at least two {target} classes; found {sorted(present)}."
            )

        model = build_classifier(config)
        model.fit(
            model_matrix(train_samples, features),
            [sample.values[target] for sample in train_samples],
        )

        valid_pred = [str(value) for value in model.predict(model_matrix(valid_samples, features))]
        valid_true = [sample.values[target] for sample in valid_samples]
        metrics = evaluate_predictions(valid_true, valid_pred, labels)

        weights_path = config.run_dir / f"{model_name}.joblib"
        joblib.dump(model, weights_path)

        summary["models"][model_name] = {
            "target": target,
            "features": [feature.name for feature in features],
            "labels": labels,
            "weights": str(weights_path),
            "weights_sha256": file_sha256(weights_path),
            "valid": metrics,
        }

    evaluation = {
        "feature_spec_sha256": summary["feature_spec_sha256"],
        "split": "valid",
        "samples": len(valid_samples),
        "models": {name: result["valid"] for name, result in summary["models"].items()},
    }
    (config.run_dir / EVALUATION_NAME).write_text(
        json.dumps(evaluation, indent=2), encoding="utf-8"
    )
    (config.run_dir / RUN_SUMMARY_NAME).write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary
