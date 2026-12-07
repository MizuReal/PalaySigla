"""Configuration-loading tests for the sensor-fusion package."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from machine_learning.config import ConfigError
from machine_learning.palay_sensor_fusion.config import load_sensor_config

VALID_CONFIG = {
    "dataset_root": "datasets/sensor_fusion",
    "output_dir": "runs",
    "run_name": "sensor-fusion-unit",
    "target": "variety_label",
    "train": {
        "n_estimators": 10,
        "max_depth": 4,
        "min_samples_leaf": 1,
        "random_state": 42,
    },
}


def write_config(tmp_path: Path, overrides: dict | None = None) -> Path:
    payload = {**VALID_CONFIG, **(overrides or {})}
    path = tmp_path / "sensor.yaml"
    path.write_text(yaml.safe_dump(payload), encoding="utf-8")
    return path


def test_loads_valid_config(tmp_path: Path) -> None:
    config = load_sensor_config(write_config(tmp_path))

    assert config.run_name == "sensor-fusion-unit"
    assert config.target == "variety_label"
    assert config.dataset_root.is_absolute()
    assert config.run_dir == config.output_dir / config.run_name


def test_rejects_unknown_target(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="target"):
        load_sensor_config(write_config(tmp_path, {"target": "unknown"}))


def test_rejects_unsafe_run_name(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="run_name"):
        load_sensor_config(write_config(tmp_path, {"run_name": "nested/path"}))


def test_rejects_missing_train_key(tmp_path: Path) -> None:
    train = {**VALID_CONFIG["train"]}
    train.pop("random_state")
    with pytest.raises(ConfigError, match="random_state"):
        load_sensor_config(write_config(tmp_path, {"train": train}))
