"""Train the variety detector and record what produced the artifact.

The audit gate is the same idea as the defect pipeline: a mislabelled export or
a cross-split duplicate must not silently consume a GPU session. What differs is
the run lifecycle — a Kaggle session can end mid-training, so this module
resumes from ``last.pt``, and it writes a manifest that ties the checkpoint back
to the dataset, the recipe, and the toolchain versions.
"""

from __future__ import annotations

import argparse
import json
import platform
import subprocess
import sys
from collections.abc import Mapping, Sequence
from importlib import metadata
from pathlib import Path
from typing import Any

from machine_learning.config import (
    BEST_WEIGHT_NAME,
    REPO_ROOT,
    WEIGHTS_DIR_NAME,
    ConfigError,
    RunConfig,
)
from machine_learning.dataset import (
    DatasetError,
    audit_dataset,
    file_sha256,
    format_audit,
    prepare_data_yaml,
)
from machine_learning.metrics import read_final_metrics
from machine_learning.palay_variety.config import (
    CLASS_NAMES,
    DEFAULT_VARIETY_CONFIG_PATH,
    NUM_CLASSES,
    load_variety_config,
)

MANIFEST_NAME = "variety_manifest.json"
RUN_SUMMARY_NAME = "run_summary.json"
RESULTS_CSV_NAME = "results.csv"
LAST_WEIGHT_NAME = "last.pt"
TRACKED_PACKAGES = ("ultralytics", "torch", "torchvision", "numpy", "onnx", "onnxruntime")
UNKNOWN = "unknown"
GIT_TIMEOUT_SECONDS = 10


class TrainingError(RuntimeError):
    """Raised when the run cannot start or produced no usable artifact."""


def train_variety(config: RunConfig, *, force: bool = False) -> dict[str, Any]:
    """Audit, train from the pretrained backbone, and write the run records."""
    audit = audit_dataset(config, skip_unreadable=True)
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
    return finalize_run(
        config, save_dir_of(model, config), data_yaml, discarded_labels=audit.unreadable_labels
    )


def resume_variety(config: RunConfig) -> dict[str, Any]:
    """Continue an interrupted run; the checkpoint carries its own arguments."""
    last_weight = config.output_dir / config.run_name / WEIGHTS_DIR_NAME / LAST_WEIGHT_NAME
    if not last_weight.is_file():
        raise TrainingError(
            f"Cannot resume: {last_weight} does not exist. Start a normal training run first, "
            "or point run_name at the interrupted run."
        )

    # Record what the resumed run trains on, but do not re-gate a run already underway.
    audit = audit_dataset(config, skip_unreadable=True)
    print(format_audit(audit))

    data_yaml = prepare_data_yaml(config, config.output_dir / f"{config.run_name}-data.yaml")
    model = load_model(str(last_weight))
    model.train(resume=True)
    return finalize_run(
        config, save_dir_of(model, config), data_yaml, discarded_labels=audit.unreadable_labels
    )


def load_model(weights: str) -> Any:
    try:
        from ultralytics import YOLO
    except ImportError as error:
        raise TrainingError(
            "ultralytics is not installed. Run: pip install -r machine_learning/requirements.txt"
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
    config: RunConfig,
    save_dir: Path,
    data_yaml: Path,
    *,
    discarded_labels: Sequence[str] = (),
) -> dict[str, Any]:
    best_weight = save_dir / WEIGHTS_DIR_NAME / BEST_WEIGHT_NAME
    if not best_weight.is_file():
        raise TrainingError(f"Training finished without producing {best_weight}.")

    summary: dict[str, Any] = {
        "run_name": config.run_name,
        "dataset_root": str(config.dataset_root),
        "data_yaml": str(data_yaml),
        "imgsz": config.imgsz,
        "epochs_requested": config.epochs,
        "class_names": list(CLASS_NAMES),
        "discarded_label_files": list(discarded_labels),
        "best_weight": str(best_weight),
        "best_weight_sha256": file_sha256(best_weight),
        "final_metrics": read_final_metrics(save_dir / RESULTS_CSV_NAME),
    }
    summary_path = save_dir / RUN_SUMMARY_NAME
    write_json(summary_path, summary)

    manifest_path = save_dir / MANIFEST_NAME
    write_json(manifest_path, build_manifest(config, summary, save_dir))
    return {**summary, "manifest": str(manifest_path)}


def build_manifest(config: RunConfig, summary: Mapping[str, Any], save_dir: Path) -> dict[str, Any]:
    """Describe the run precisely enough to reproduce or audit it later."""
    return {
        "run": {
            "name": config.run_name,
            "directory": str(save_dir),
            "started_from": config.model,
            "recipe": config.config_path.name,
        },
        "contract": {
            "class_names": list(CLASS_NAMES),
            "num_classes": NUM_CLASSES,
            "imgsz": config.imgsz,
        },
        "dataset": {
            "root": str(config.dataset_root),
            "data_yaml": summary.get("data_yaml"),
            "discarded_label_files": list(summary.get("discarded_label_files", [])),
        },
        "recipe": {key: value for key, value in sorted(config.train.items())},
        "environment": environment_record(),
        "artifacts": {
            "best_weight": summary.get("best_weight"),
            "best_weight_sha256": summary.get("best_weight_sha256"),
        },
        "metrics": summary.get("final_metrics", {}),
    }


def environment_record() -> dict[str, Any]:
    return {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "packages": {name: package_version(name) for name in TRACKED_PACKAGES},
        "accelerator": accelerator_name(),
        "git_commit": git_commit(),
    }


def package_version(name: str) -> str:
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return UNKNOWN


def accelerator_name() -> str:
    try:
        import torch
    except ImportError:
        return UNKNOWN
    if not torch.cuda.is_available():
        return "cpu"
    try:
        return str(torch.cuda.get_device_name(0))
    except RuntimeError:
        return UNKNOWN


def git_commit() -> str:
    try:
        completed = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=True,
            timeout=GIT_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.SubprocessError):
        return UNKNOWN
    return completed.stdout.strip() or UNKNOWN


def write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_VARIETY_CONFIG_PATH)
    parser.add_argument(
        "--force", action="store_true", help="Train even when the audit reports problems."
    )
    parser.add_argument(
        "--resume", action="store_true", help="Continue the run from its last checkpoint."
    )
    args = parser.parse_args(argv)

    try:
        config = load_variety_config(args.config)
        summary = resume_variety(config) if args.resume else train_variety(config, force=args.force)
    except (ConfigError, DatasetError, TrainingError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
