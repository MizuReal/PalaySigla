"""Dataset-audit tests for the sensor-fusion package."""

from __future__ import annotations

from pathlib import Path

import pytest

from machine_learning.palay_sensor_fusion.dataset import (
    DatasetError,
    format_audit,
    load_samples,
    samples_for_split,
)

from .conftest import make_config, write_dataset


def test_audit_accepts_a_small_balanced_dataset(tmp_path: Path) -> None:
    write_dataset(tmp_path / "dataset")

    audit = load_samples(make_config(tmp_path))

    assert not audit.has_problems
    assert len(audit.samples) == 32
    assert audit.split_counts == {"train": 16, "valid": 8, "test": 8}
    assert "Audit clean" not in format_audit(audit)


def test_audit_blocks_session_leakage(tmp_path: Path) -> None:
    root = write_dataset(tmp_path / "dataset")
    csv_path = root / "samples.csv"
    # Rewrite one validation session to a training session.
    csv_path.write_text(
        csv_path.read_text(encoding="utf-8").replace(
            "session-valid-rc160-0", "session-train-rc160-0", 1
        ),
        encoding="utf-8",
    )

    audit = load_samples(make_config(tmp_path))

    assert any("more than one split" in problem for problem in audit.problems)


def test_audit_blocks_missing_required_column(tmp_path: Path) -> None:
    root = write_dataset(tmp_path / "dataset")
    csv_path = root / "samples.csv"
    lines = csv_path.read_text(encoding="utf-8").splitlines()
    lines[0] = ",".join(
        column for column in lines[0].split(",") if column != "mass_1000g"
    )
    csv_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    with pytest.raises(DatasetError, match="mass_1000g"):
        load_samples(make_config(tmp_path))


def test_audit_rejects_unknown_variety(tmp_path: Path) -> None:
    root = write_dataset(tmp_path / "dataset")
    csv_path = root / "samples.csv"
    csv_path.write_text(
        csv_path.read_text(encoding="utf-8").replace("RC160", "UNKNOWN", 1),
        encoding="utf-8",
    )

    with pytest.raises(DatasetError, match="unknown variety"):
        load_samples(make_config(tmp_path))


def test_samples_for_split_filters_rows(tmp_path: Path) -> None:
    write_dataset(tmp_path / "dataset")
    audit = load_samples(make_config(tmp_path))

    assert len(samples_for_split(audit, "train")) == 16
    assert len(samples_for_split(audit, "valid")) == 8
    assert len(samples_for_split(audit, "test")) == 8
