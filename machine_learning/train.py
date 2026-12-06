"""Train the PalaySigla defect and mold detector.

The dataset audit runs first and blocks training while it reports problems, so
a mislabelled export cannot silently consume a GPU session.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any

from machine_learning.config import (
    BEST_WEIGHT_NAME,
    DEFAULT_CONFIG_PATH,
    WEIGHTS_DIR_NAME,
    ConfigError,
    RunConfig,
    load_run_config,
)
from machine_learning.dataset import (
    DatasetAudit,
    DatasetError,
    audit_dataset,
    file_sha256,
    format_audit,
    prepare_data_yaml,
)

RESULTS_CSV_NAME = "results.csv"
RUN_SUMMARY_NAME = "run_summary.json"
LAST_WEIGHT_NAME = "last.pt"
METRIC_KEYS = (
    "metrics/precision(B)",
    "metrics/recall(B)",
    "metrics/mAP50(B)",
    "metrics/mAP50-95(B)",
)


class TrainingError(RuntimeError):
    """Raised when the run cannot start or produced no usable artifact."""


def train(config: RunConfig, *, force: bool = False) -> dict[str, Any]:
    audit = audit_dataset(config)
    print(format_audit(audit))
    if audit.has_problems and not force:
        raise TrainingError(
            "Refusing to train while the audit reports blocking problems "
            "(re-run with --force to override):\n"
            + "\n".join(f"  - {problem}" for problem in audit.problems)
        )

    data_yaml = prepare_data_yaml(config, config.output_dir / f"{config.run_name}-data.yaml")
    model = load_model(config.model)
    model.train(data=str(data_yaml), **train_arguments(config))
    return finalize_run(config, save_dir_of(model, config), data_yaml, audit)


def resume_training(config: RunConfig) -> dict[str, Any]:
    """Continue an interrupted run from its last checkpoint.

    The checkpoint carries its own training arguments, so the recipe is not
    re-applied here. The data YAML is rewritten because a fresh Kaggle session
    may have lost the temporary file the checkpoint points at.
    """
    last_weight = config.output_dir / config.run_name / WEIGHTS_DIR_NAME / LAST_WEIGHT_NAME
    if not last_weight.is_file():
        raise TrainingError(
            f"Cannot resume: {last_weight} does not exist. Start a normal training run first, "
            "or point run_name at the interrupted run."
        )

    # Record what the resumed run trains on, but do not re-gate a run already underway.
    audit = audit_dataset(config)
    print(format_audit(audit))

    data_yaml = prepare_data_yaml(config, config.output_dir / f"{config.run_name}-data.yaml")
    model = load_model(str(last_weight))
    model.train(resume=True)
    return finalize_run(config, save_dir_of(model, config), data_yaml, audit)


def load_model(weights: str) -> Any:
    try:
        from ultralytics import YOLO
    except ImportError as error:
        raise TrainingError(
            "ultralytics is not installed. " "Run: pip install -r machine_learning/requirements.txt"
        ) from error
    return YOLO(weights)


def train_arguments(config: RunConfig) -> dict[str, Any]:
    arguments: dict[str, Any] = dict(config.train)
    arguments.update({"project": str(config.output_dir), "name": config.run_name})
    return arguments


def save_dir_of(model: Any, config: RunConfig) -> Path:
    # Ultralytics appends a numeric suffix when the run name already exists, so
    # the directory is read off the trainer rather than rebuilt from the recipe.
    return Path(getattr(model.trainer, "save_dir", config.output_dir / config.run_name))


def finalize_run(
    config: RunConfig, save_dir: Path, data_yaml: Path, audit: DatasetAudit
) -> dict[str, Any]:
    best_weight = save_dir / WEIGHTS_DIR_NAME / BEST_WEIGHT_NAME
    if not best_weight.is_file():
        raise TrainingError(f"Training finished without producing {best_weight}.")

    summary: dict[str, Any] = {
        "run_name": config.run_name,
        "dataset_root": str(audit.root),
        "data_yaml": str(data_yaml),
        "imgsz": config.imgsz,
        "epochs_requested": config.epochs,
        "split_image_counts": {split.name: split.images for split in audit.splits},
        "class_names": audit.class_names,
        "best_weight": str(best_weight),
        "best_weight_sha256": file_sha256(best_weight),
        "final_metrics": read_final_metrics(save_dir / RESULTS_CSV_NAME),
    }
    (save_dir / RUN_SUMMARY_NAME).write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def read_final_metrics(results_csv: Path) -> dict[str, float]:
    if not results_csv.is_file():
        return {}
    with results_csv.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    if not rows:
        return {}

    final_row = rows[-1]
    metrics: dict[str, float] = {}
    for key in METRIC_KEYS:
        raw_value = final_row.get(key)
        if raw_value is None:
            continue
        try:
            metrics[key] = float(raw_value)
        except ValueError:
            continue
    return metrics


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH)
    parser.add_argument(
        "--force", action="store_true", help="Train even when the audit reports problems."
    )
    parser.add_argument(
        "--resume", action="store_true", help="Continue the run from its last checkpoint."
    )
    args = parser.parse_args(argv)

    try:
        config = load_run_config(args.config)
        summary = resume_training(config) if args.resume else train(config, force=args.force)
    except (ConfigError, DatasetError, TrainingError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
