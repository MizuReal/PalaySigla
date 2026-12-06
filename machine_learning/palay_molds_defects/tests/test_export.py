"""Unit tests for the mold ONNX export handoff record."""

from __future__ import annotations

from pathlib import Path

import pytest
from machine_learning.config import RunConfig
from machine_learning.palay_molds_defects import export as mold_export


def make_config(tmp_path: Path) -> RunConfig:
    return RunConfig(
        config_path=tmp_path / "molds.yaml",
        dataset_root=tmp_path / "dataset",
        output_dir=tmp_path / "runs",
        run_name="unit",
        model="yolo11s.pt",
        train={"imgsz": 1280, "epochs": 1, "batch": 1, "patience": 1},
    )


def test_export_mold_writes_handoff(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = make_config(tmp_path)
    weights = tmp_path / "weights" / "best.pt"
    weights.parent.mkdir(parents=True)
    weights.write_bytes(b"checkpoint")
    onnx = weights.with_suffix(".onnx")
    onnx.write_bytes(b"graph")

    monkeypatch.setattr(
        mold_export,
        "run_export",
        lambda *args, **kwargs: {
            "checkpoint": str(weights),
            "onnx": str(onnx),
            "onnx_sha256": "abc123",
            "imgsz": 1280,
        },
    )
    monkeypatch.setattr(
        mold_export,
        "dataset_class_names",
        lambda _config: {0: "Palay-Molds-and-Discoloration"},
    )

    payload = mold_export.export_mold(config, weights)

    assert payload["class_count"] == 1
    assert payload["class_names"] == ["Palay-Molds-and-Discoloration"]
    assert payload["handoff"] == {
        "ASSESS_MODEL_PATH": str(onnx),
        "ASSESS_MODEL_SHA256": "abc123",
        "ASSESS_IMGSZ": "1280",
    }
    summary = config.output_dir / config.run_name / "export.json"
    assert summary.is_file()
    assert payload["summary_path"] == str(summary)
