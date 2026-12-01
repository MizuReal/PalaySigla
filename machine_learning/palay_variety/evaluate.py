"""Score a variety checkpoint and report per-class quality.

Variety is fine-grained: a model can post a healthy mAP while one variety
absorbs another, and a single averaged number hides exactly that failure. The
report therefore carries precision, recall, and AP per class, next to the number
of annotated grains behind each figure -- AP computed on 245 test grains is not
comparable to AP computed on 1,068.

Per-class arrays from Ultralytics are ordered by ``ap_class_index``, not by class
id, so they are zipped against it explicitly. Reading them by position would
silently attribute one variety's score to another whenever a class is absent.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from machine_learning.config import ConfigError, RunConfig
from machine_learning.dataset import DatasetError, prepare_data_yaml
from machine_learning.evaluate import write_review_set
from machine_learning.palay_variety.composition import labeled_instances, require_weights
from machine_learning.palay_variety.config import (
    CLASS_NAMES,
    DEFAULT_SPLIT,
    DEFAULT_VARIETY_CONFIG_PATH,
    NUM_CLASSES,
    load_variety_config,
    resolve_split,
)

DEFAULT_CONFIDENCE = 0.25
DEFAULT_IOU = 0.7
EVALUATION_SUMMARY_NAME = "evaluation.json"
PER_CLASS_FIELDS = ("p", "r", "ap50", "ap")
DECIMAL_PLACES = 4


class EvaluationError(RuntimeError):
    """Raised when a checkpoint cannot be scored or its metrics cannot be trusted."""


def evaluate_variety(
    config: RunConfig,
    weights: Path,
    *,
    split: str = DEFAULT_SPLIT,
    confidence: float = DEFAULT_CONFIDENCE,
    iou: float = DEFAULT_IOU,
    save_review: bool = False,
) -> dict[str, Any]:
    require_weights(weights)
    try:
        from ultralytics import YOLO
    except ImportError as error:
        raise EvaluationError(
            "ultralytics is not installed. Run: pip install -r machine_learning/requirements.txt"
        ) from error

    resolved_split = resolve_split(config, split)
    data_yaml = prepare_data_yaml(config, config.output_dir / f"{config.run_name}-data.yaml")

    model = YOLO(str(weights))
    metrics = model.val(
        data=str(data_yaml),
        split=resolved_split,
        imgsz=config.imgsz,
        conf=confidence,
        iou=iou,
        project=str(config.output_dir),
        name=f"{config.run_name}-val",
        plots=True,
    )

    instances = labeled_instances(config, resolved_split)
    result: dict[str, Any] = {
        "weights": str(weights),
        "split": resolved_split,
        "imgsz": config.imgsz,
        "confidence": confidence,
        "iou": iou,
        "precision": metric_value(metrics, "mp"),
        "recall": metric_value(metrics, "mr"),
        "map50": metric_value(metrics, "map50"),
        "map50_95": metric_value(metrics, "map"),
        "instances_per_class": {str(key): value for key, value in instances.items()},
        "per_class": per_class_report(metrics, instances),
    }
    if save_review:
        result["review_dir"] = str(write_review_set(config, weights, split=resolved_split))

    destination = config.output_dir / config.run_name / EVALUATION_SUMMARY_NAME
    destination.parent.mkdir(parents=True, exist_ok=True)
    result["summary_path"] = str(destination)
    destination.write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result


def metric_value(metrics: Any, attribute: str) -> float:
    value = getattr(getattr(metrics, "box", None), attribute, None)
    if value is None:
        raise EvaluationError(
            f"The installed Ultralytics version exposes no '{attribute}' metric; "
            "cannot report a score comparable to the acceptance criteria."
        )
    return float(value)


def per_class_report(metrics: Any, instances: Mapping[int, int]) -> dict[str, dict[str, Any]]:
    """Map the present-class metric arrays onto their variety names."""
    box = getattr(metrics, "box", None)
    if box is None:
        raise EvaluationError("The installed Ultralytics version exposes no 'box' metrics.")

    class_indices = [int(index) for index in getattr(box, "ap_class_index", [])]
    columns = {field: list(getattr(box, field, [])) for field in PER_CLASS_FIELDS}
    for field, values in columns.items():
        if len(values) != len(class_indices):
            raise EvaluationError(
                f"'{field}' has {len(values)} entries for {len(class_indices)} scored classes; "
                "refusing to report values that may belong to a different variety."
            )

    report: dict[str, dict[str, Any]] = {}
    for position, class_index in enumerate(class_indices):
        report[class_name(class_index)] = {
            "class_id": class_index,
            "instances": int(instances.get(class_index, 0)),
            "precision": rounded(columns["p"][position]),
            "recall": rounded(columns["r"][position]),
            "map50": rounded(columns["ap50"][position]),
            "map50_95": rounded(columns["ap"][position]),
        }

    # A class with no ground truth and no prediction never reaches ap_class_index.
    # Report it as unscored instead of dropping it from the table.
    for class_index, name in enumerate(CLASS_NAMES):
        report.setdefault(
            name,
            {
                "class_id": class_index,
                "instances": int(instances.get(class_index, 0)),
                "precision": None,
                "recall": None,
                "map50": None,
                "map50_95": None,
            },
        )
    return {name: report[name] for name in CLASS_NAMES}


def class_name(class_index: int) -> str:
    if not 0 <= class_index < NUM_CLASSES:
        raise EvaluationError(
            f"A metric reported class id {class_index}, outside the {NUM_CLASSES}-class contract."
        )
    return CLASS_NAMES[class_index]


def rounded(value: Any) -> float:
    return round(float(value), DECIMAL_PLACES)


def format_per_class_table(result: Mapping[str, Any]) -> str:
    lines = [
        (
            f"Split: {result['split']}  |  imgsz: {result['imgsz']}  |  "
            f"mAP50 {result['map50']:.4f}  |  mAP50-95 {result['map50_95']:.4f}"
        ),
        f"Precision {result['precision']:.4f}  |  Recall {result['recall']:.4f}",
        "",
        f"{'class':<10}{'grains':>8}{'P':>8}{'R':>8}{'AP50':>8}{'AP50-95':>9}",
    ]
    for name, values in result["per_class"].items():
        lines.append(
            f"{name:<10}{values['instances']:>8}{formatted(values['precision']):>8}"
            f"{formatted(values['recall']):>8}{formatted(values['map50']):>8}"
            f"{formatted(values['map50_95']):>9}"
        )
    return "\n".join(lines)


def formatted(value: float | None) -> str:
    return "-" if value is None else f"{value:.3f}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_VARIETY_CONFIG_PATH)
    parser.add_argument("--weights", type=Path, default=None)
    parser.add_argument("--split", default=DEFAULT_SPLIT)
    parser.add_argument("--conf", type=float, default=DEFAULT_CONFIDENCE)
    parser.add_argument("--iou", type=float, default=DEFAULT_IOU)
    parser.add_argument("--review", action="store_true", help="Write annotated images.")
    parser.add_argument("--json", action="store_true", help="Print the payload instead of a table.")
    args = parser.parse_args(argv)

    try:
        config = load_variety_config(args.config)
        weights = args.weights or config.weights_path
        result = evaluate_variety(
            config,
            weights,
            split=args.split,
            confidence=args.conf,
            iou=args.iou,
            save_review=args.review,
        )
    except (ConfigError, DatasetError, EvaluationError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1

    print(json.dumps(result, indent=2) if args.json else format_per_class_table(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
