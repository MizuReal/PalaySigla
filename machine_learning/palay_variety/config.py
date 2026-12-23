"""Serving contract and recipe loading for the variety detector.

The backend hardcodes the class order below when it decodes the ONNX graph, so a
re-exported Roboflow project with renamed, reordered, or added classes must fail
here instead of producing a model whose channel index means a different variety.
The input size is part of the same contract: the backend tiles at 1024 px, and a
graph exported at another size would silently rescale every predicted box.
"""

from __future__ import annotations

from pathlib import Path
from typing import Final

from machine_learning.config import ConfigError, RunConfig, load_run_config
from machine_learning.dataset import (
    DATA_YAML_NAME,
    discover_splits,
    load_class_names,
    load_data_yaml,
    require_split,
    resolve_dataset_root,
)

PACKAGE_ROOT: Final = Path(__file__).resolve().parent
DEFAULT_VARIETY_CONFIG_PATH: Final = PACKAGE_ROOT / "variety.yaml"

# Index i in the ONNX class axis is CLASS_NAMES[i]. Order is part of the contract.
CLASS_NAMES: Final = (
    "LONGPIN",
    "RC160",
    "RC216",
    "RC218",
    "RC222",
    "JACKPOT",
    "MALAGKIT",
    "RC440",
)
NUM_CLASSES: Final = len(CLASS_NAMES)

# Roboflow tiles arrive at 1024 px and the backend tiles at the same size, so the
# trained and exported resolution must stay here.
EXPECTED_IMGSZ: Final = 1024

DEFAULT_SPLIT: Final = "test"
FALLBACK_SPLIT: Final = "val"


class VarietyConfigError(ConfigError):
    """Raised when the recipe or the dataset breaks the serving contract."""


def load_variety_config(path: Path = DEFAULT_VARIETY_CONFIG_PATH) -> RunConfig:
    """Load the recipe and refuse to return one the dataset no longer matches."""
    config = load_run_config(path)
    assert_serving_contract(config)
    return config


def dataset_class_names(config: RunConfig) -> dict[int, str]:
    root = resolve_dataset_root(config)
    return load_class_names(load_data_yaml(root), root / DATA_YAML_NAME)


def assert_serving_contract(config: RunConfig) -> None:
    if config.imgsz != EXPECTED_IMGSZ:
        raise VarietyConfigError(
            f"imgsz is {config.imgsz}, but the ONNX contract and the backend tiler are fixed "
            f"at {EXPECTED_IMGSZ}. Change the recipe, the exporter, and the backend together, "
            "or not at all."
        )

    names = dataset_class_names(config)
    ordered = tuple(names[index] for index in sorted(names))
    if ordered != CLASS_NAMES:
        raise VarietyConfigError(
            f"{config.dataset_root} declares classes {ordered}, but the serving contract is "
            f"{CLASS_NAMES}. Renaming or reordering a class invalidates every exported artifact: "
            "update CLASS_NAMES here and the backend constants in the same change."
        )


def resolve_split(config: RunConfig, requested: str = DEFAULT_SPLIT) -> str:
    """Return the requested split, falling back to validation when test is absent."""
    splits = discover_splits(resolve_dataset_root(config))
    if requested in splits:
        return requested
    if requested == DEFAULT_SPLIT and FALLBACK_SPLIT in splits:
        return FALLBACK_SPLIT
    require_split(splits, requested)
    return requested
