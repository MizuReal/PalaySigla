"""Typed access to the sensor-fusion recipe.

The dataset is a sample-level CSV; paths resolve against the repository root so
the same file works locally and on a training host.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

import yaml

from machine_learning.config import (
    RUN_NAME_PATTERN,
    ConfigError,
    resolve_repo_path,
)

PACKAGE_ROOT: Final = Path(__file__).resolve().parent
DEFAULT_SENSOR_CONFIG_PATH: Final = PACKAGE_ROOT / "sensor.yaml"

REQUIRED_TOP_LEVEL_KEYS: Final = ("dataset_root", "output_dir", "run_name", "target", "train")
REQUIRED_TRAIN_KEYS: Final = (
    "n_estimators",
    "max_depth",
    "min_samples_leaf",
    "random_state",
)
TARGETS: Final = ("variety_label", "mold_label")


@dataclass(frozen=True)
class SensorConfig:
    config_path: Path
    dataset_root: Path
    output_dir: Path
    run_name: str
    target: str
    train: Mapping[str, Any]

    @property
    def run_dir(self) -> Path:
        return self.output_dir / self.run_name


def load_sensor_config(path: Path = DEFAULT_SENSOR_CONFIG_PATH) -> SensorConfig:
    resolved = path.expanduser()
    if not resolved.is_file():
        raise ConfigError(f"Sensor-fusion config not found: {resolved}")

    try:
        loaded = yaml.safe_load(resolved.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        raise ConfigError(f"{resolved} is not valid YAML: {error}") from error
    if not isinstance(loaded, dict):
        raise ConfigError(f"{resolved} must contain a YAML mapping.")

    missing = [key for key in REQUIRED_TOP_LEVEL_KEYS if key not in loaded]
    if missing:
        raise ConfigError(f"{resolved} is missing required keys: {', '.join(missing)}")

    train = loaded["train"]
    if not isinstance(train, dict):
        raise ConfigError(f"{resolved}: 'train' must be a mapping.")
    missing_train = [key for key in REQUIRED_TRAIN_KEYS if key not in train]
    if missing_train:
        raise ConfigError(f"{resolved}: 'train' is missing keys: {', '.join(missing_train)}")

    run_name = str(loaded["run_name"])
    if not RUN_NAME_PATTERN.match(run_name):
        raise ConfigError(
            f"{resolved}: run_name '{run_name}' may only contain letters, digits, '.', '_' and '-'."
        )

    target = str(loaded["target"])
    if target not in TARGETS:
        raise ConfigError(f"{resolved}: target must be one of {TARGETS}, got {target!r}.")

    for key in REQUIRED_TRAIN_KEYS:
        value = train[key]
        if isinstance(value, bool) or not isinstance(value, int):
            raise ConfigError(f"{resolved}: train.{key} must be an integer, got {value!r}.")
        if value < 1:
            raise ConfigError(f"{resolved}: train.{key} must be >= 1, got {value}.")

    return SensorConfig(
        config_path=resolved,
        dataset_root=resolve_repo_path(str(loaded["dataset_root"])),
        output_dir=resolve_repo_path(str(loaded["output_dir"])),
        run_name=run_name,
        target=target,
        train=dict(train),
    )
