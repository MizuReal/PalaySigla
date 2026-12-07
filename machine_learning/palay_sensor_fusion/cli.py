"""Command line entry point for the sensor-fusion pipeline.

Usage (from the repository root):
    python -m machine_learning.palay_sensor_fusion.cli audit
    python -m machine_learning.palay_sensor_fusion.cli train
    python -m machine_learning.palay_sensor_fusion.cli evaluate --split valid
    python -m machine_learning.palay_sensor_fusion.cli export
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from machine_learning.config import ConfigError
from machine_learning.palay_sensor_fusion.config import (
    DEFAULT_SENSOR_CONFIG_PATH,
    load_sensor_config,
)
from machine_learning.palay_sensor_fusion.dataset import (
    DatasetError,
    format_audit,
    load_samples,
)
from machine_learning.palay_sensor_fusion.evaluate import EvaluationError, evaluate_run
from machine_learning.palay_sensor_fusion.export import ExportError, export_run
from machine_learning.palay_sensor_fusion.train import TrainingError, train

EXIT_FAILURE = 1
EXIT_SUCCESS = 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="palay_sensor_fusion", description=__doc__)
    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_SENSOR_CONFIG_PATH,
        help="Sensor-fusion YAML to load.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    audit_parser = subparsers.add_parser("audit", help="Audit the CSV before training.")
    audit_parser.add_argument("--json", action="store_true", help="Print the audit as JSON.")

    subparsers.add_parser("train", help="Train the sensor-fusion heads.")

    evaluate_parser = subparsers.add_parser("evaluate", help="Score a trained run.")
    evaluate_parser.add_argument("--split", default="valid")

    subparsers.add_parser("export", help="Export the heads to ONNX and verify parity.")
    return parser


def run_command(args: argparse.Namespace) -> int:
    config = load_sensor_config(args.config)

    if args.command == "audit":
        audit = load_samples(config)
        print(json.dumps(audit.to_dict(), indent=2) if args.json else format_audit(audit))
        return EXIT_FAILURE if audit.has_problems else EXIT_SUCCESS

    if args.command == "train":
        summary = train(config)
        print(json.dumps(summary, indent=2))
        return EXIT_SUCCESS

    if args.command == "evaluate":
        result = evaluate_run(config, split=args.split)
        print(json.dumps(result, indent=2))
        return EXIT_SUCCESS

    result = export_run(config)
    print(json.dumps(result, indent=2))
    return EXIT_SUCCESS


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return run_command(args)
    except (
        ConfigError,
        DatasetError,
        TrainingError,
        EvaluationError,
        ExportError,
        FileNotFoundError,
    ) as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILURE


if __name__ == "__main__":
    raise SystemExit(main())
