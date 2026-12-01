"""Per-photo variety composition from detections.

mAP scores a tile; the product reports a mixture percentage for a photo. This
module regroups tiles back to the source photograph, converts detections into
shares, and measures the error against the annotations on the same tiles.

Scope, stated plainly: an annotation of a tiled photo is not a weighed tray.
What this measures is whether the detector reproduces the annotated variety
distribution per photo. True purity validation is the weighed-sample test in
``palay_detection_prototyping/VARIETY.md`` section 9, not a metric computed here.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from machine_learning.config import ConfigError, RunConfig
from machine_learning.dataset import (
    DatasetError,
    discover_splits,
    iter_images,
    label_path_for,
    read_boxes,
    require_split,
    resolve_dataset_root,
)
from machine_learning.palay_variety.config import (
    CLASS_NAMES,
    DEFAULT_SPLIT,
    DEFAULT_VARIETY_CONFIG_PATH,
    NUM_CLASSES,
    dataset_class_names,
    load_variety_config,
    resolve_split,
)

ROBOFLOW_HASH_MARKER = ".rf."
UPLOAD_SUFFIX = "_jpg"
PERCENT = 100.0
TOLERANCE_POINTS = (3.0, 5.0)
MAX_REPORTED_PHOTOS = 10
DEFAULT_CONFIDENCE = 0.25
COMPOSITION_SUMMARY_NAME = "composition.json"
ERROR_DECIMAL_PLACES = 2
SHARE_DECIMAL_PLACES = 4


class CompositionError(RuntimeError):
    """Raised when composition cannot be measured or reported."""


@dataclass(frozen=True)
class PhotoComparison:
    """One source photo: what the labels say and what the detector returned."""

    photo: str
    actual_counts: dict[int, int]
    predicted_counts: dict[int, int]
    actual_shares: dict[int, float]
    predicted_shares: dict[int, float]
    max_error_points: float
    top1_actual: int | None
    top1_predicted: int | None


def photo_key(image_name: str) -> str:
    """Map a Roboflow tile filename back to the photograph it was cut from.

    Tiles are exported as ``<frame>_jpg.rf.<hash>.jpg``; every tile of one frame
    must land in the same group, which is also the unit the splits were made by.
    """
    stem = Path(image_name).stem
    base = stem.split(ROBOFLOW_HASH_MARKER, 1)[0]
    return base.removesuffix(UPLOAD_SUFFIX)


def label_counts(config: RunConfig, split: str) -> dict[str, Counter[int]]:
    """Count annotated grains per source photo.

    Strict on purpose, unlike the audit: a composition or instance count that
    silently ignored a label file would report a distribution the annotations do
    not contain. The audit skips such files because the trainer skips them; an
    analytics pass has no such excuse.
    """
    split_paths = require_split(discover_splits(resolve_dataset_root(config)), split)
    class_count = len(dataset_class_names(config))

    counts: dict[str, Counter[int]] = defaultdict(Counter)
    for image in iter_images(split_paths.images_dir):
        boxes = read_boxes(label_path_for(image), class_count)
        if not boxes:
            continue
        counter = counts[photo_key(image.name)]
        for class_id, _center_x, _center_y, _width, _height in boxes:
            counter[class_id] += 1
    return dict(counts)


def labeled_instances(config: RunConfig, split: str) -> dict[int, int]:
    """Total annotated instances per class, used to judge how much AP is worth."""
    totals: Counter[int] = Counter()
    for counter in label_counts(config, split).values():
        totals.update(counter)
    return dict(sorted(totals.items()))


def prediction_counts(
    config: RunConfig, weights: Path, split: str, confidence: float
) -> dict[str, Counter[int]]:
    """Count detected grains per source photo."""
    require_weights(weights)
    try:
        from ultralytics import YOLO
    except ImportError as error:
        raise CompositionError(
            "ultralytics is not installed. Run: pip install -r machine_learning/requirements.txt"
        ) from error

    split_paths = require_split(discover_splits(resolve_dataset_root(config)), split)
    model = YOLO(str(weights))
    counts: dict[str, Counter[int]] = defaultdict(Counter)
    for result in model.predict(
        source=str(split_paths.images_dir),
        imgsz=config.imgsz,
        conf=confidence,
        stream=True,
        verbose=False,
    ):
        counter = counts[photo_key(Path(result.path).name)]
        for class_index in result.boxes.cls.tolist():
            counter[int(class_index)] += 1
    return dict(counts)


def shares(counts: Mapping[int, int]) -> dict[int, float]:
    """Normalize per-class counts to shares in [0, 1]; an empty sample is all zeros."""
    total = sum(counts.values())
    if total == 0:
        return {class_index: 0.0 for class_index in range(NUM_CLASSES)}
    return {class_index: counts.get(class_index, 0) / total for class_index in range(NUM_CLASSES)}


def argmax_share(values: Mapping[int, float]) -> int | None:
    """Highest share, lowest class index on ties; None when every share is zero."""
    if not any(values.values()):
        return None
    return max(range(NUM_CLASSES), key=lambda index: (values.get(index, 0.0), -index))


def compare_counts(
    actual: Mapping[str, Counter[int]],
    predicted: Mapping[str, Counter[int]],
) -> list[PhotoComparison]:
    """Pair labels and detections per photo, including photos the model missed entirely."""
    comparisons: list[PhotoComparison] = []
    for photo in sorted(set(actual) | set(predicted)):
        actual_counts = dict(actual.get(photo, Counter()))
        if not actual_counts:
            # A tile set with no annotated grain carries no composition target.
            continue
        predicted_counts = dict(predicted.get(photo, Counter()))
        comparisons.append(compare_photo(photo, actual_counts, predicted_counts))
    return comparisons


def compare_photo(
    photo: str, actual_counts: Mapping[int, int], predicted_counts: Mapping[int, int]
) -> PhotoComparison:
    actual_shares = shares(actual_counts)
    predicted_shares = shares(predicted_counts)
    errors = [
        abs(predicted_shares[index] - actual_shares[index]) * PERCENT
        for index in range(NUM_CLASSES)
    ]
    return PhotoComparison(
        photo=photo,
        actual_counts=dict(sorted(actual_counts.items())),
        predicted_counts=dict(sorted(predicted_counts.items())),
        actual_shares=actual_shares,
        predicted_shares=predicted_shares,
        max_error_points=round(max(errors), ERROR_DECIMAL_PLACES),
        top1_actual=argmax_share(actual_shares),
        top1_predicted=argmax_share(predicted_shares),
    )


def summarize(comparisons: Sequence[PhotoComparison]) -> dict[str, Any]:
    """Aggregate per-photo error into the numbers the acceptance criteria use."""
    if not comparisons:
        raise CompositionError(
            "No evaluated photo has annotated grains, so composition cannot be measured."
        )

    class_errors: dict[str, list[float]] = {name: [] for name in CLASS_NAMES}
    for comparison in comparisons:
        for class_index, name in enumerate(CLASS_NAMES):
            error = abs(
                comparison.predicted_shares[class_index] - comparison.actual_shares[class_index]
            )
            class_errors[name].append(error * PERCENT)

    class_mae = {
        name: round(mean(values), ERROR_DECIMAL_PLACES) for name, values in class_errors.items()
    }
    worst = sorted(comparisons, key=lambda item: item.max_error_points, reverse=True)
    top1_matches = sum(
        1
        for comparison in comparisons
        if comparison.top1_actual is not None
        and comparison.top1_actual == comparison.top1_predicted
    )

    return {
        "photos": len(comparisons),
        "mean_absolute_error_points": round(mean(list(class_mae.values())), ERROR_DECIMAL_PLACES),
        "class_mean_absolute_error_points": class_mae,
        "share_within_tolerance_points": {
            f"{threshold:g}": round(
                sum(1 for item in comparisons if item.max_error_points <= threshold)
                / len(comparisons),
                4,
            )
            for threshold in TOLERANCE_POINTS
        },
        "top1_accuracy": round(top1_matches / len(comparisons), SHARE_DECIMAL_PLACES),
        "photos_outside_tolerance": [
            item.photo for item in worst if item.max_error_points > max(TOLERANCE_POINTS)
        ][:MAX_REPORTED_PHOTOS],
    }


def run_composition(
    config: RunConfig,
    weights: Path,
    *,
    split: str = DEFAULT_SPLIT,
    confidence: float = DEFAULT_CONFIDENCE,
) -> dict[str, Any]:
    """Measure per-photo composition error and write ``composition.json``."""
    resolved_split = resolve_split(config, split)
    comparisons = compare_counts(
        label_counts(config, resolved_split),
        prediction_counts(config, weights, resolved_split, confidence),
    )

    result: dict[str, Any] = {
        "weights": str(weights),
        "split": resolved_split,
        "confidence": confidence,
        "imgsz": config.imgsz,
        "class_names": list(CLASS_NAMES),
        "summary": summarize(comparisons),
        "per_photo": [comparison_payload(item) for item in comparisons],
    }

    destination = config.output_dir / config.run_name / COMPOSITION_SUMMARY_NAME
    destination.parent.mkdir(parents=True, exist_ok=True)
    result["summary_path"] = str(destination)
    destination.write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result


def comparison_payload(comparison: PhotoComparison) -> dict[str, Any]:
    return {
        "photo": comparison.photo,
        "annotated_grains": sum(comparison.actual_counts.values()),
        "detected_grains": sum(comparison.predicted_counts.values()),
        "max_error_points": comparison.max_error_points,
        "top1_actual": class_label(comparison.top1_actual),
        "top1_predicted": class_label(comparison.top1_predicted),
        "actual_percent": {
            name: round(comparison.actual_shares[index] * PERCENT, ERROR_DECIMAL_PLACES)
            for index, name in enumerate(CLASS_NAMES)
        },
        "predicted_percent": {
            name: round(comparison.predicted_shares[index] * PERCENT, ERROR_DECIMAL_PLACES)
            for index, name in enumerate(CLASS_NAMES)
        },
    }


def class_label(class_index: int | None) -> str | None:
    if class_index is None:
        return None
    if not 0 <= class_index < NUM_CLASSES:
        raise CompositionError(
            f"Class index {class_index} is outside the {NUM_CLASSES}-class contract."
        )
    return CLASS_NAMES[class_index]


def require_weights(weights: Path) -> None:
    if not weights.is_file():
        raise CompositionError(f"Checkpoint not found: {weights}. Pass --weights, or train first.")


def mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def format_summary(result: Mapping[str, Any]) -> str:
    summary = result["summary"]
    lines = [
        (
            f"Split: {result['split']}  |  photos: {summary['photos']}  |  "
            f"confidence: {result['confidence']}"
        ),
        (
            f"Mean absolute error: {summary['mean_absolute_error_points']:.2f} points  |  "
            f"top-1 variety accuracy: {summary['top1_accuracy']:.1%}"
        ),
        "Photos within tolerance: "
        + ", ".join(
            f"+/-{threshold} pts {share:.1%}"
            for threshold, share in summary["share_within_tolerance_points"].items()
        ),
        "",
        f"{'class':<10}{'mean abs err (pts)':>20}",
    ]
    for name, error in summary["class_mean_absolute_error_points"].items():
        lines.append(f"{name:<10}{error:>20.2f}")

    if summary["photos_outside_tolerance"]:
        lines += ["", "Photos outside tolerance:"]
        lines += [f"  - {photo}" for photo in summary["photos_outside_tolerance"]]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_VARIETY_CONFIG_PATH)
    parser.add_argument("--weights", type=Path, default=None)
    parser.add_argument("--split", default=DEFAULT_SPLIT)
    parser.add_argument("--conf", type=float, default=DEFAULT_CONFIDENCE)
    parser.add_argument("--json", action="store_true", help="Print the payload instead of a table.")
    args = parser.parse_args(argv)

    try:
        config = load_variety_config(args.config)
        weights = args.weights or config.weights_path
        result = run_composition(config, weights, split=args.split, confidence=args.conf)
    except (ConfigError, DatasetError, CompositionError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1

    print(json.dumps(result, indent=2) if args.json else format_summary(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
