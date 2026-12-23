"""End-to-end training and export tests; skipped without the ML extras."""

from __future__ import annotations

from pathlib import Path

import pytest

from machine_learning.palay_sensor_fusion.config import SensorConfig
from machine_learning.palay_sensor_fusion.evaluate import evaluate_run
from machine_learning.palay_sensor_fusion.export import export_run
from machine_learning.palay_sensor_fusion.train import train

from .conftest import make_config, write_dataset


def prepare(tmp_path: Path) -> SensorConfig:
    write_dataset(
        tmp_path / "dataset",
        train_per_class=8,
        valid_per_class=3,
        test_per_class=2,
    )
    return make_config(tmp_path)


def test_train_writes_models_and_metrics(tmp_path: Path) -> None:
    pytest.importorskip("sklearn")
    config = prepare(tmp_path)

    summary = train(config)

    assert set(summary["models"]) == {"sensor_only", "image_only", "fusion", "mold"}
    for model_name in summary["models"]:
        assert (config.run_dir / f"{model_name}.joblib").is_file()
    assert (config.run_dir / "run_summary.json").is_file()
    assert (config.run_dir / "evaluation.json").is_file()
    assert (config.run_dir / "feature_spec.json").is_file()

    evaluation = evaluate_run(config, split="valid")
    assert evaluation["split"] == "valid"
    assert evaluation["samples"] == 24


@pytest.mark.skip(reason="Sensor fusion is conceptual; not served by the API.")
def test_export_writes_onnx_and_parity(tmp_path: Path) -> None:
    pytest.importorskip("sklearn")
    try:
        import onnxruntime  # noqa: F401
        import skl2onnx  # noqa: F401
    except ImportError:
        pytest.skip("ONNX export extras are not available in this environment.")

    config = prepare(tmp_path)
    train(config)

    exported = export_run(config)

    assert set(exported["models"]) == {"sensor_only", "image_only", "fusion", "mold"}
    for artifact in exported["models"].values():
        assert Path(artifact["onnx"]).is_file()
        assert Path(artifact["feature_spec"]).is_file()
        assert artifact["parity_max_delta"] <= 1e-4
    assert (config.run_dir / "export.json").is_file()
