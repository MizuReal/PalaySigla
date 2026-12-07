"""Synthetic sample-level CSVs shared by the sensor-fusion tests."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from machine_learning.palay_sensor_fusion.config import SensorConfig
from machine_learning.palay_sensor_fusion.dataset import (
    REQUIRED_COLUMNS,
)
from machine_learning.palay_sensor_fusion.schema import (
    VARIETY_LABELS,
)

DEFAULT_SENSOR_VALUES = {
    "mass_1000g": "27.0",
    "bulk_density_g_ml": "0.58",
    "moisture_pct": "13.8",
    "color_l": "62.0",
    "color_a": "3.0",
    "color_b": "18.0",
    "gas_index": "0.5",
    "temperature_c": "29.0",
    "rh_pct": "65.0",
}

DEFAULT_IMAGE_VALUES = {
    "variety_share_longpin": "0.0",
    "variety_share_rc160": "0.0",
    "variety_share_rc216": "0.0",
    "variety_share_rc218": "0.0",
    "variety_share_rc222": "1.0",
    "top_variety_share": "1.0",
    "variety_entropy": "0.0",
    "mold_defect_rate": "0.0",
    "mean_detection_confidence": "0.9",
    "grain_count": "30.0",
}


def make_config(root: Path, run_name: str = "unit") -> SensorConfig:
    return SensorConfig(
        config_path=root / "sensor.yaml",
        dataset_root=root / "dataset",
        output_dir=root / "runs",
        run_name=run_name,
        target="variety_label",
        train={
            "n_estimators": 5,
            "max_depth": 3,
            "min_samples_leaf": 1,
            "random_state": 42,
        },
    )


def write_dataset(
    root: Path,
    *,
    train_per_class: int = 2,
    valid_per_class: int = 1,
    test_per_class: int = 1,
    include_test: bool = True,
    extra_columns: tuple[str, ...] = (),
) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    images = root / "images"
    images.mkdir(exist_ok=True)
    columns = list(REQUIRED_COLUMNS) + list(extra_columns)
    rows: list[dict[str, str]] = []
    counter = 0
    for split, per_class in (
        ("train", train_per_class),
        ("valid", valid_per_class),
        ("test", test_per_class),
    ):
        if split == "test" and not include_test:
            continue
        for variety in VARIETY_LABELS:
            for index in range(per_class):
                counter += 1
                sample_id = f"{split}-{variety.lower()}-{index}"
                image_path = f"images/{sample_id}.jpg"
                (root / image_path).write_bytes(b"image")
                row = {
                    "sample_id": sample_id,
                    "session_id": f"session-{split}-{variety.lower()}-{index}",
                    "bag_id": f"bag-{counter}",
                    "variety_label": variety,
                    "mold_label": "none" if counter % 2 else "low",
                    "storage_days": str(counter % 30),
                    "moisture_reference_pct": "14.0",
                    "image_path": image_path,
                    "captured_at": "2026-12-01T00:00:00Z",
                    "split": split,
                    **DEFAULT_SENSOR_VALUES,
                    **DEFAULT_IMAGE_VALUES,
                }
                row["variety_share_longpin"] = "1.0" if variety == "LONGPIN" else "0.0"
                row["variety_share_rc160"] = "1.0" if variety == "RC160" else "0.0"
                row["variety_share_rc216"] = "1.0" if variety == "RC216" else "0.0"
                row["variety_share_rc218"] = "1.0" if variety == "RC218" else "0.0"
                row["variety_share_rc222"] = "1.0" if variety == "RC222" else "0.0"
                for column in extra_columns:
                    row.setdefault(column, "")
                rows.append(row)

    with (root / "samples.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)
    return root


@pytest.fixture
def dataset_root(tmp_path: Path) -> Path:
    root = write_dataset(tmp_path / "dataset")
    return root
