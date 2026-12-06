"""Unit tests for the mold serving contract."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from machine_learning.config import RunConfig
from machine_learning.palay_molds_defects.config import (
    MoldConfigError,
    assert_serving_contract,
    load_mold_config,
)

DATA_YAML_NAME = "data.yaml"
BOX = "0 0.5 0.5 0.05 0.05"
DEFAULT_NAMES = ["Palay-Molds-and-Discoloration"]


def write_dataset(root: Path, names: list[str]) -> Path:
    for split in ("train", "valid"):
        images_dir = root / split / "images"
        labels_dir = root / split / "labels"
        images_dir.mkdir(parents=True)
        labels_dir.mkdir(parents=True)
        (images_dir / f"{split}_0.jpg").write_bytes(b"pixels")
        (labels_dir / f"{split}_0.txt").write_text(BOX, encoding="utf-8")
    (root / DATA_YAML_NAME).write_text(f"nc: {len(names)}\nnames: {names}\n", encoding="utf-8")
    return root


def write_config(tmp_path: Path, dataset_root: Path, imgsz: int = 1280) -> Path:
    payload = {
        "dataset_root": str(dataset_root),
        "output_dir": str(tmp_path / "runs"),
        "run_name": "unit",
        "model": "yolo11s.pt",
        "train": {"imgsz": imgsz, "epochs": 1, "batch": 1, "patience": 1},
    }
    path = tmp_path / "molds.yaml"
    path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")
    return path


def make_config(dataset_root: Path, imgsz: int = 1280) -> RunConfig:
    return RunConfig(
        config_path=dataset_root.parent / "molds.yaml",
        dataset_root=dataset_root,
        output_dir=dataset_root.parent / "runs",
        run_name="unit",
        model="yolo11s.pt",
        train={"imgsz": imgsz, "epochs": 1, "batch": 1, "patience": 1},
    )


def test_load_mold_config_accepts_one_class_at_1280(tmp_path: Path) -> None:
    dataset_root = write_dataset(tmp_path / "dataset", DEFAULT_NAMES)

    config = load_mold_config(write_config(tmp_path, dataset_root))

    assert config.imgsz == 1280


def test_rejects_another_input_size(tmp_path: Path) -> None:
    dataset_root = write_dataset(tmp_path / "dataset", DEFAULT_NAMES)

    with pytest.raises(MoldConfigError, match="1280"):
        assert_serving_contract(make_config(dataset_root, imgsz=1024))


def test_rejects_multiple_classes(tmp_path: Path) -> None:
    dataset_root = write_dataset(tmp_path / "dataset", DEFAULT_NAMES + ["healthy"])

    with pytest.raises(MoldConfigError, match="declares 2"):
        assert_serving_contract(make_config(dataset_root))
