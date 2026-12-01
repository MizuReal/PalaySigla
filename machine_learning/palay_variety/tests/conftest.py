"""Fixtures for the variety detector tests.

No torch and no ultralytics: the dataset is synthetic, and every module under
test keeps its Ultralytics import inside a function so this suite runs on a bare
Python interpreter.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path

import pytest
import yaml
from machine_learning.palay_variety.config import CLASS_NAMES, EXPECTED_IMGSZ

DEFAULT_SPLIT_SIZES = {"train": 2, "valid": 1, "test": 1}
DEFAULT_BOX = "0 0.5 0.5 0.2 0.2"

DatasetFactory = Callable[..., Path]
RecipeFactory = Callable[..., Path]


def write_split(root: Path, split: str, count: int) -> None:
    images_dir = root / split / "images"
    labels_dir = root / split / "labels"
    images_dir.mkdir(parents=True, exist_ok=True)
    labels_dir.mkdir(parents=True, exist_ok=True)
    for index in range(count):
        stem = f"{split}_{index}"
        (images_dir / f"{stem}.jpg").write_bytes(f"{stem}-pixels".encode())
        (labels_dir / f"{stem}.txt").write_text(f"{DEFAULT_BOX}\n", encoding="utf-8")


def write_data_yaml(root: Path, names: Sequence[str]) -> None:
    payload = {"nc": len(names), "names": list(names)}
    (root / "data.yaml").write_text(yaml.safe_dump(payload), encoding="utf-8")


@pytest.fixture
def make_dataset(tmp_path: Path) -> DatasetFactory:
    """Build a Roboflow-shaped export and return its root."""

    def _make(
        names: Sequence[str] = CLASS_NAMES,
        split_sizes: dict[str, int] | None = None,
    ) -> Path:
        root = tmp_path / "dataset"
        for split, count in (split_sizes or DEFAULT_SPLIT_SIZES).items():
            write_split(root, split, count)
        write_data_yaml(root, names)
        return root

    return _make


@pytest.fixture
def make_recipe(tmp_path: Path) -> RecipeFactory:
    """Write a recipe that points at an absolute dataset root."""

    def _make(dataset_root: Path, imgsz: int = EXPECTED_IMGSZ, run_name: str = "unit") -> Path:
        path = tmp_path / "variety.yaml"
        path.write_text(
            yaml.safe_dump(
                {
                    "dataset_root": str(dataset_root),
                    "output_dir": str(tmp_path / "runs"),
                    "run_name": run_name,
                    "model": "yolo11s.pt",
                    "train": {"imgsz": imgsz, "epochs": 1, "batch": 1, "patience": 1},
                }
            ),
            encoding="utf-8",
        )
        return path

    return _make
