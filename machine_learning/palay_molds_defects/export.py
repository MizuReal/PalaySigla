"""Export a mold checkpoint to ONNX and write the backend handoff.

The graph is shippable only at the single-class, 1280 px contract the backend
decodes, so the serving contract is validated before the export and the
resulting hash is recorded in ``export.json``.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from machine_learning.config import ConfigError, RunConfig
from machine_learning.dataset import DatasetError
from machine_learning.export import DEFAULT_OPSET, ExportError, run_export
from machine_learning.palay_molds_defects.config import (
    DEFAULT_MOLD_CONFIG_PATH,
    EXPECTED_CLASS_COUNT,
    dataset_class_names,
    load_mold_config,
)

EXPORT_SUMMARY_NAME = "export.json"
ENV_PREFIX = "ASSESS"


def export_mold(
    config: RunConfig,
    weights: Path,
    *,
    opset: int = DEFAULT_OPSET,
    check_parity: bool = True,
) -> dict[str, Any]:
    result = run_export(config, weights, opset=opset, check_parity=check_parity)
    payload: dict[str, Any] = {
        **result,
        "class_count": EXPECTED_CLASS_COUNT,
        "class_names": list(dataset_class_names(config).values()),
        "handoff": handoff_environment(config, result),
    }

    destination = config.output_dir / config.run_name / EXPORT_SUMMARY_NAME
    destination.parent.mkdir(parents=True, exist_ok=True)
    payload["summary_path"] = str(destination)
    destination.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def handoff_environment(config: RunConfig, result: dict[str, Any]) -> dict[str, str]:
    """The exact values the backend needs; the input size is part of the contract."""
    return {
        f"{ENV_PREFIX}_MODEL_PATH": str(result["onnx"]),
        f"{ENV_PREFIX}_MODEL_SHA256": str(result["onnx_sha256"]),
        f"{ENV_PREFIX}_IMGSZ": str(config.imgsz),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_MOLD_CONFIG_PATH)
    parser.add_argument("--weights", type=Path, default=None)
    parser.add_argument("--opset", type=int, default=DEFAULT_OPSET)
    parser.add_argument("--skip-parity", action="store_true")
    args = parser.parse_args(argv)

    try:
        config = load_mold_config(args.config)
        weights = args.weights or config.weights_path
        result = export_mold(config, weights, opset=args.opset, check_parity=not args.skip_parity)
    except (ConfigError, DatasetError, ExportError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
