"""Load and audit the sample-level sensor-fusion CSV.

One CSV row is one independent sample (one bag, tray, or session). The audit
blocks class drift, split leakage, and malformed numerical values before any
model is trained.
"""

from __future__ import annotations

import csv
from collections import Counter, defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

from machine_learning.palay_sensor_fusion.config import SensorConfig
from machine_learning.palay_sensor_fusion.features import (
    FeatureError,
    build_image_vector,
    build_sensor_vector,
)
from machine_learning.palay_sensor_fusion.schema import (
    CORE_SENSOR_NAMES,
    IMAGE_NAMES,
    MOLD_LABELS,
    SPLITS,
    VARIETY_LABELS,
)

SAMPLES_FILE_NAME: Final = "samples.csv"
BASE_COLUMNS: Final = (
    "sample_id",
    "session_id",
    "bag_id",
    "variety_label",
    "mold_label",
    "storage_days",
    "moisture_reference_pct",
    "image_path",
    "captured_at",
    "split",
)
REQUIRED_COLUMNS: Final = BASE_COLUMNS + CORE_SENSOR_NAMES + IMAGE_NAMES

MIN_REQUIRED_PER_CLASS: Final = 2
MIN_TRAIN_PER_CLASS: Final = 30
MIN_EVALUATION_PER_CLASS: Final = 5
MIN_MOLD_CLASSES: Final = 2
MAX_REPORTED_ITEMS: Final = 10


class DatasetError(RuntimeError):
    """Raised when the CSV is missing, malformed, or unusable."""


@dataclass(frozen=True)
class Sample:
    sample_id: str
    session_id: str
    bag_id: str
    variety_label: str
    mold_label: str
    storage_days: int
    moisture_reference_pct: float
    image_path: str
    captured_at: datetime
    split: str
    values: Mapping[str, str]


@dataclass(frozen=True)
class DatasetAudit:
    root: Path
    samples: tuple[Sample, ...]
    split_counts: Mapping[str, int]
    variety_counts: Mapping[str, Mapping[str, int]]
    mold_counts: Mapping[str, Mapping[str, int]]
    problems: tuple[str, ...]
    warnings: tuple[str, ...]
    missing_images: tuple[str, ...]

    @property
    def has_problems(self) -> bool:
        return bool(self.problems)

    def to_dict(self) -> dict[str, Any]:
        return {
            "root": str(self.root),
            "samples": len(self.samples),
            "split_counts": dict(self.split_counts),
            "variety_counts": {key: dict(value) for key, value in self.variety_counts.items()},
            "mold_counts": {key: dict(value) for key, value in self.mold_counts.items()},
            "problems": list(self.problems),
            "warnings": list(self.warnings),
            "missing_images": list(self.missing_images),
        }


def load_samples(config: SensorConfig) -> DatasetAudit:
    source = config.dataset_root / SAMPLES_FILE_NAME
    if not source.is_file():
        raise DatasetError(
            f"{source} does not exist. Put the collected CSV at {config.dataset_root}."
        )

    try:
        with source.open(newline="", encoding="utf-8") as handle:
            reader = csv.DictReader(handle)
            fieldnames = tuple(reader.fieldnames or ())
            missing = [column for column in REQUIRED_COLUMNS if column not in fieldnames]
            if missing:
                raise DatasetError(f"{source} is missing columns: {', '.join(missing)}")
            rows = list(reader)
    except OSError as error:
        raise DatasetError(f"Cannot read {source}: {error}") from error

    problems: list[str] = []
    warnings: list[str] = []
    missing_images: list[str] = []
    samples: list[Sample] = []
    seen_ids: set[str] = set()
    sessions_by_split: dict[str, set[str]] = defaultdict(set)
    split_counts: Counter[str] = Counter()
    variety_counts: dict[str, Counter[str]] = defaultdict(Counter)
    mold_counts: dict[str, Counter[str]] = defaultdict(Counter)

    for line_number, row in enumerate(rows, start=2):
        sample = parse_sample(row, line_number, source)
        if sample.sample_id in seen_ids:
            problems.append(f"Duplicate sample_id {sample.sample_id!r} at line {line_number}.")
        seen_ids.add(sample.sample_id)
        sessions_by_split[sample.split].add(sample.session_id)
        split_counts[sample.split] += 1
        variety_counts[sample.split][sample.variety_label] += 1
        mold_counts[sample.split][sample.mold_label] += 1
        samples.append(sample)

        image_path = config.dataset_root / sample.image_path
        if not image_path.is_file():
            missing_images.append(sample.image_path)

    if not samples:
        problems.append("The CSV contains no samples.")

    for split in SPLITS:
        if split == "test" and split not in split_counts:
            warnings.append("No test split. Use 'valid' for the final report.")
        if split in split_counts and split_counts[split] == 0:
            problems.append(f"Split '{split}' contains no samples.")

    all_sessions: dict[str, set[str]] = defaultdict(set)
    for split, sessions in sessions_by_split.items():
        for session in sessions:
            all_sessions[session].add(split)
    leaked = sorted(session for session, owners in all_sessions.items() if len(owners) > 1)
    if leaked:
        problems.append(
            f"{len(leaked)} session(s) appear in more than one split, so validation "
            f"measures memorization: {', '.join(leaked[:MAX_REPORTED_ITEMS])}."
        )

    for split in ("train", "valid", "test"):
        if split not in split_counts:
            continue
        for label in VARIETY_LABELS:
            count = variety_counts[split][label]
            if split == "train" and count < MIN_REQUIRED_PER_CLASS:
                problems.append(
                    f"Train split has {count} {label} sample(s); at least "
                    f"{MIN_REQUIRED_PER_CLASS} are required."
                )
            elif split != "train" and count == 0:
                problems.append(f"Split '{split}' has no {label} sample.")
            elif split == "train" and count < MIN_TRAIN_PER_CLASS:
                warnings.append(
                    f"Train split has {count} {label} sample(s); "
                    f"{MIN_TRAIN_PER_CLASS}+ is recommended."
                )
            elif split != "train" and count < MIN_EVALUATION_PER_CLASS:
                warnings.append(
                    f"Split '{split}' has {count} {label} sample(s); "
                    f"{MIN_EVALUATION_PER_CLASS}+ is recommended."
                )

    train_mold_labels = {label for label, count in mold_counts["train"].items() if count > 0}
    if len(train_mold_labels) < MIN_MOLD_CLASSES:
        problems.append(
            "Train split needs at least two mold labels to fit the mold head; "
            f"found {sorted(train_mold_labels) or 'none'}."
        )

    if missing_images:
        warnings.append(
            f"{len(missing_images)} image path(s) are missing under {config.dataset_root}; "
            "the CSV still trains, but the paired-image record is incomplete."
        )

    return DatasetAudit(
        root=config.dataset_root,
        samples=tuple(samples),
        split_counts=dict(split_counts),
        variety_counts={key: dict(value) for key, value in variety_counts.items()},
        mold_counts={key: dict(value) for key, value in mold_counts.items()},
        problems=tuple(problems),
        warnings=tuple(warnings),
        missing_images=tuple(missing_images),
    )


def parse_sample(row: Mapping[str, str], line_number: int, source: Path) -> Sample:
    values = {key: (value or "").strip() for key, value in row.items() if key is not None}
    for column in BASE_COLUMNS:
        if column not in values or not values[column]:
            raise DatasetError(f"{source}:{line_number} has an empty {column!r} value.")

    sample_id = values["sample_id"]
    variety_label = values["variety_label"].upper().replace(" ", "")
    if variety_label not in VARIETY_LABELS:
        raise DatasetError(
            f"{source}:{line_number} has unknown variety {variety_label!r}; "
            f"expected one of {VARIETY_LABELS}."
        )
    mold_label = values["mold_label"].lower()
    if mold_label not in MOLD_LABELS:
        raise DatasetError(
            f"{source}:{line_number} has unknown mold label {mold_label!r}; "
            f"expected one of {MOLD_LABELS}."
        )
    split = values["split"].lower()
    if split not in SPLITS:
        raise DatasetError(
            f"{source}:{line_number} has unknown split {split!r}; expected one of {SPLITS}."
        )

    try:
        storage_days = int(values["storage_days"])
        moisture_reference = float(values["moisture_reference_pct"])
    except ValueError as error:
        raise DatasetError(f"{source}:{line_number} has a non-numeric age or moisture.") from error
    if storage_days < 0:
        raise DatasetError(f"{source}:{line_number} storage_days cannot be negative.")
    if not 5.0 <= moisture_reference <= 35.0:
        raise DatasetError(f"{source}:{line_number} moisture_reference_pct is outside 5..35.")

    try:
        build_sensor_vector(values)
        build_image_vector(values)
    except FeatureError as error:
        raise DatasetError(f"{source}:{line_number} {error}") from error

    return Sample(
        sample_id=sample_id,
        session_id=values["session_id"],
        bag_id=values["bag_id"],
        variety_label=variety_label,
        mold_label=mold_label,
        storage_days=storage_days,
        moisture_reference_pct=moisture_reference,
        image_path=values["image_path"],
        captured_at=parse_utc_timestamp(values["captured_at"], line_number, source),
        split=split,
        values=values,
    )


def parse_utc_timestamp(value: str, line_number: int, source: Path) -> datetime:
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as error:
        raise DatasetError(f"{source}:{line_number} captured_at is not ISO 8601.") from error
    if parsed.tzinfo is None:
        raise DatasetError(f"{source}:{line_number} captured_at must include a UTC offset.")
    return parsed.astimezone(UTC)


def samples_for_split(audit: DatasetAudit, split: str) -> list[Sample]:
    if split not in SPLITS:
        raise DatasetError(f"Unknown split {split!r}; expected one of {SPLITS}.")
    return [sample for sample in audit.samples if sample.split == split]


def format_audit(audit: DatasetAudit) -> str:
    lines = [
        f"Dataset: {audit.root}",
        f"Samples: {len(audit.samples)}",
        "",
        f"{'split':<8}{'samples':>8}  varieties",
        "-" * 74,
    ]
    for split in SPLITS:
        if split not in audit.split_counts:
            continue
        counts = audit.variety_counts.get(split, {})
        variety_text = ", ".join(f"{label}={counts.get(label, 0)}" for label in VARIETY_LABELS)
        lines.append(f"{split:<8}{audit.split_counts[split]:>8}  {variety_text}")

    if audit.problems:
        lines += ["", "Problems:"] + [f"  - {problem}" for problem in audit.problems]
    if audit.warnings:
        lines += ["", "Warnings:"] + [f"  - {warning}" for warning in audit.warnings]
    if audit.missing_images:
        lines += ["", f"Missing images ({len(audit.missing_images)}):"]
        lines += [f"  - {path}" for path in audit.missing_images[:MAX_REPORTED_ITEMS]]
    if not audit.problems and not audit.warnings and not audit.missing_images:
        lines += ["", "Audit clean."]
    return "\n".join(lines)
