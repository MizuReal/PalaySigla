"""Unit tests for the variety run bookkeeping."""

from __future__ import annotations

import json
from pathlib import Path

from machine_learning.config import RunConfig
from machine_learning.palay_variety.config import CLASS_NAMES, EXPECTED_IMGSZ, NUM_CLASSES
from machine_learning.palay_variety.train import (
    UNKNOWN,
    build_manifest,
    package_version,
    train_arguments,
)


def make_config(tmp_path: Path) -> RunConfig:
    return RunConfig(
        config_path=tmp_path / "variety.yaml",
        dataset_root=tmp_path / "dataset",
        output_dir=tmp_path / "runs",
        run_name="unit",
        model="yolo11s.pt",
        train={"imgsz": EXPECTED_IMGSZ, "epochs": 1, "batch": 1, "patience": 1},
    )


def test_train_arguments_carry_the_run_destination(tmp_path: Path) -> None:
    arguments = train_arguments(make_config(tmp_path))

    assert arguments["project"] == str(tmp_path / "runs")
    assert arguments["name"] == "unit"
    assert arguments["imgsz"] == EXPECTED_IMGSZ


def test_manifest_records_the_contract_and_survives_json(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    run_dir = tmp_path / "runs" / "unit"
    summary = {
        "data_yaml": str(tmp_path / "runs" / "unit-data.yaml"),
        "best_weight": str(run_dir / "weights" / "best.pt"),
        "best_weight_sha256": "abc123",
        "final_metrics": {"metrics/mAP50(B)": 0.9},
    }

    manifest = build_manifest(config, summary, run_dir)

    assert manifest["contract"] == {
        "class_names": list(CLASS_NAMES),
        "num_classes": NUM_CLASSES,
        "imgsz": EXPECTED_IMGSZ,
    }
    assert manifest["recipe"]["epochs"] == 1
    assert manifest["artifacts"]["best_weight_sha256"] == "abc123"
    assert set(manifest["environment"]) == {
        "python",
        "platform",
        "packages",
        "accelerator",
        "git_commit",
    }
    assert json.loads(json.dumps(manifest))["metrics"]["metrics/mAP50(B)"] == 0.9


def test_package_version_reports_unknown_for_a_missing_distribution() -> None:
    assert package_version("definitely-not-installed-package") == UNKNOWN
