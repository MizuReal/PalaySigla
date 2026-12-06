"""Unit tests for the defect detector training lifecycle."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from machine_learning.config import RunConfig
from machine_learning.dataset import DatasetAudit
from machine_learning.palay_molds_defects.train import (
    TrainingError,
    resume_training,
    train_arguments,
)

LAST_WEIGHT = "last.pt"
BEST_WEIGHT = "best.pt"


def make_config(tmp_path: Path) -> RunConfig:
    return RunConfig(
        config_path=tmp_path / "molds.yaml",
        dataset_root=tmp_path / "dataset",
        output_dir=tmp_path / "runs",
        run_name="unit",
        model="yolo11s.pt",
        train={"imgsz": 1280, "epochs": 1, "batch": 1, "patience": 1},
    )


def make_audit(tmp_path: Path) -> DatasetAudit:
    return DatasetAudit(
        root=tmp_path / "dataset",
        imgsz=1280,
        class_names={0: "mold"},
        splits=(),
        cross_split_duplicates=(),
        problems=(),
        warnings=(),
    )


def test_train_arguments_carry_the_run_destination(tmp_path: Path) -> None:
    arguments = train_arguments(make_config(tmp_path))

    assert arguments["project"] == str(tmp_path / "runs")
    assert arguments["name"] == "unit"
    assert arguments["imgsz"] == 1280


def test_resume_requires_last_checkpoint(tmp_path: Path) -> None:
    config = make_config(tmp_path)

    with pytest.raises(TrainingError, match="Cannot resume"):
        resume_training(config)


def test_resume_continues_from_last_checkpoint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = make_config(tmp_path)
    run_dir = config.output_dir / config.run_name
    weights_dir = run_dir / "weights"
    weights_dir.mkdir(parents=True)
    (weights_dir / LAST_WEIGHT).write_bytes(b"last")
    (weights_dir / BEST_WEIGHT).write_bytes(b"best")

    data_yaml = config.output_dir / f"{config.run_name}-data.yaml"
    data_yaml.write_text("nc: 1\n", encoding="utf-8")

    class FakeModel:
        def __init__(self) -> None:
            self.trainer = SimpleNamespace(save_dir=run_dir)
            self.calls: list[dict[str, object]] = []

        def train(self, **kwargs: object) -> None:
            self.calls.append(kwargs)

    model = FakeModel()
    monkeypatch.setattr(
        "machine_learning.palay_molds_defects.train.audit_dataset",
        lambda _config: make_audit(tmp_path),
    )
    monkeypatch.setattr(
        "machine_learning.palay_molds_defects.train.prepare_data_yaml",
        lambda _config, _destination: data_yaml,
    )
    monkeypatch.setattr(
        "machine_learning.palay_molds_defects.train.load_model", lambda _weights: model
    )

    summary = resume_training(config)

    assert model.calls == [{"resume": True}]
    assert summary["best_weight"] == str(weights_dir / BEST_WEIGHT)
    assert (run_dir / "run_summary.json").is_file()
