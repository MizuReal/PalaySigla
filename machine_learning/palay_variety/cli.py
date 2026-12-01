"""Command line entry point for the paddy variety detector.

Usage (from the repository root):
    python -m machine_learning.palay_variety.cli audit
    python -m machine_learning.palay_variety.cli train [--resume] [--force]
    python -m machine_learning.palay_variety.cli evaluate [--review] [--json]
    python -m machine_learning.palay_variety.cli composition [--json]
    python -m machine_learning.palay_variety.cli export

``audit`` inspects whatever export is on disk, so a class drift is diagnosable.
Every stage that produces an artifact goes through ``load_variety_config``,
which refuses to run when the dataset no longer matches the serving contract.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from machine_learning.config import ConfigError, RunConfig, load_run_config
from machine_learning.dataset import DatasetError, audit_dataset, format_audit
from machine_learning.export import DEFAULT_OPSET, ExportError
from machine_learning.palay_variety.composition import (
    DEFAULT_CONFIDENCE,
    CompositionError,
    format_summary,
    run_composition,
)
from machine_learning.palay_variety.config import (
    DEFAULT_SPLIT,
    DEFAULT_VARIETY_CONFIG_PATH,
    load_variety_config,
)
from machine_learning.palay_variety.evaluate import (
    DEFAULT_IOU,
    EvaluationError,
    evaluate_variety,
    format_per_class_table,
)
from machine_learning.palay_variety.export import export_variety
from machine_learning.palay_variety.train import TrainingError, resume_variety, train_variety

EXIT_FAILURE = 1
EXIT_SUCCESS = 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="palay_variety", description=__doc__)
    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_VARIETY_CONFIG_PATH,
        help="Variety training YAML to load.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    audit_parser = subparsers.add_parser("audit", help="Audit the dataset before training.")
    audit_parser.add_argument("--json", action="store_true", help="Print the audit as JSON.")

    train_parser = subparsers.add_parser("train", help="Train the detector.")
    train_parser.add_argument(
        "--force", action="store_true", help="Train even when the audit reports problems."
    )
    train_parser.add_argument(
        "--resume", action="store_true", help="Continue the run from its last checkpoint."
    )

    evaluate_parser = subparsers.add_parser("evaluate", help="Score a checkpoint.")
    evaluate_parser.add_argument("--weights", type=Path, default=None)
    evaluate_parser.add_argument("--split", default=DEFAULT_SPLIT)
    evaluate_parser.add_argument("--conf", type=float, default=DEFAULT_CONFIDENCE)
    evaluate_parser.add_argument("--iou", type=float, default=DEFAULT_IOU)
    evaluate_parser.add_argument(
        "--review", action="store_true", help="Write annotated images for a false-positive audit."
    )
    evaluate_parser.add_argument("--json", action="store_true", help="Print the payload.")

    composition_parser = subparsers.add_parser(
        "composition", help="Measure per-photo mixture error."
    )
    composition_parser.add_argument("--weights", type=Path, default=None)
    composition_parser.add_argument("--split", default=DEFAULT_SPLIT)
    composition_parser.add_argument("--conf", type=float, default=DEFAULT_CONFIDENCE)
    composition_parser.add_argument("--json", action="store_true", help="Print the payload.")

    export_parser = subparsers.add_parser("export", help="Export ONNX and print the handoff.")
    export_parser.add_argument("--weights", type=Path, default=None)
    export_parser.add_argument("--opset", type=int, default=DEFAULT_OPSET)
    export_parser.add_argument("--skip-parity", action="store_true")
    return parser


def resolve_weights(config: RunConfig, explicit: Path | None) -> Path:
    weights = explicit if explicit is not None else config.weights_path
    if not weights.is_file():
        raise FileNotFoundError(
            f"Checkpoint not found: {weights}. Train first, or pass --weights <path>."
        )
    return weights


def run_command(args: argparse.Namespace) -> int:
    if args.command == "audit":
        audit = audit_dataset(load_run_config(args.config), skip_unreadable=True)
        print(json.dumps(audit.to_dict(), indent=2) if args.json else format_audit(audit))
        return EXIT_FAILURE if audit.has_problems else EXIT_SUCCESS

    config = load_variety_config(args.config)

    if args.command == "train":
        summary = resume_variety(config) if args.resume else train_variety(config, force=args.force)
        print(json.dumps(summary, indent=2))
        return EXIT_SUCCESS

    weights = resolve_weights(config, args.weights)

    if args.command == "evaluate":
        result = evaluate_variety(
            config,
            weights,
            split=args.split,
            confidence=args.conf,
            iou=args.iou,
            save_review=args.review,
        )
        print(json.dumps(result, indent=2) if args.json else format_per_class_table(result))
        return EXIT_SUCCESS

    if args.command == "composition":
        result = run_composition(config, weights, split=args.split, confidence=args.conf)
        print(json.dumps(result, indent=2) if args.json else format_summary(result))
        return EXIT_SUCCESS

    result = export_variety(config, weights, opset=args.opset, check_parity=not args.skip_parity)
    print(json.dumps(result, indent=2))
    return EXIT_SUCCESS


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return run_command(args)
    except (
        ConfigError,
        DatasetError,
        TrainingError,
        EvaluationError,
        CompositionError,
        ExportError,
        FileNotFoundError,
    ) as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILURE


if __name__ == "__main__":
    raise SystemExit(main())
