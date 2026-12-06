"""Serving contract and recipe loading for the defect/mold detector.

The backend hardcodes one output class and a 1280 px input. A re-exported
Roboflow project with an extra class or another input size must fail here
instead of producing a graph whose channel count or box scale the backend
cannot decode.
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
DEFAULT_MOLD_CONFIG_PATH: Final = PACKAGE_ROOT / "molds.yaml"

# The backend maps ONNX class index 0 to ``mold_discoloration``. The training
# export may use a different display name, but it must not add a second class.
EXPECTED_CLASS_COUNT: Final = 1
EXPECTED_IMGSZ: Final = 1280

DEFAULT_SPLIT: Final = "test"
FALLBACK_SPLIT: Final = "val"


class MoldConfigError(ConfigError):
    """Raised when the recipe or the dataset breaks the serving contract."""


def load_mold_config(path: Path = DEFAULT_MOLD_CONFIG_PATH) -> RunConfig:
    """Load the recipe and refuse to return one the dataset no longer matches."""
    config = load_run_config(path)
    assert_serving_contract(config)
    return config


def dataset_class_names(config: RunConfig) -> dict[int, str]:
    root = resolve_dataset_root(config)
    return load_class_names(load_data_yaml(root), root / DATA_YAML_NAME)


def assert_serving_contract(config: RunConfig) -> None:
    if config.imgsz != EXPECTED_IMGSZ:
        raise MoldConfigError(
            f"imgsz is {config.imgsz}, but the ONNX contract and the backend are fixed "
            f"at {EXPECTED_IMGSZ}. Change the recipe, the exporter, and the backend together, "
            "or not at all."
        )

    names = dataset_class_names(config)
    if len(names) != EXPECTED_CLASS_COUNT:
        raise MoldConfigError(
            f"{config.dataset_root} declares {len(names)} classes, but the serving contract "
            f"is exactly {EXPECTED_CLASS_COUNT}. The defect detector decodes one class at "
            "index 0; a multi-class export would shift that contract."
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
