"""Build the eight-class Combined_8_Models variety dataset.

The build combines three read-only sources into one YOLO detection dataset:
the in-house five-class v4 export, full-resolution Engr Tiocson classification
photos (converted to synthetic white-background detection tiles), and the
RC440 YOLOv11 export filtered to pure RC440 images. Every exclusion and
integrity check is recorded in build_report.json.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import random
import shutil
import sys
import zipfile
from collections import defaultdict
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final, cast

import numpy as np
import yaml
from PIL import Image

from machine_learning.dataset import (
    DATA_YAML_NAME,
    IMAGE_SUFFIXES,
    LABEL_SUFFIX,
    MIN_INSTANCES_PER_CLASS,
    load_class_names,
)
from machine_learning.palay_variety.grain_sprites import (
    TILE_SIZE,
    CutoutError,
    GrainSprite,
    TileCompositionError,
    compose_tile,
    extract_grain_sprite,
)

PACKAGE_ROOT: Final = Path(__file__).resolve().parent
REPO_ROOT: Final = PACKAGE_ROOT.parents[1]
DEFAULT_DATASETS_DIR: Final = REPO_ROOT / "machine_learning" / "datasets"
DEFAULT_OUTPUT_DIR: Final = DEFAULT_DATASETS_DIR / "Combined_8_Models"
DEFAULT_V4_ZIP: Final = DEFAULT_DATASETS_DIR / "Palay_Variety.v4.fixed.yolov11.zip"
DEFAULT_EXTERNAL_ZIP: Final = DEFAULT_DATASETS_DIR / "3_Varities_Exclusion_Needed.zip"
DEFAULT_RC440_ZIP: Final = DEFAULT_DATASETS_DIR / "RC440.zip"

CLASS_NAMES: Final = (
    "LONGPIN",
    "RC160",
    "RC216",
    "RC218",
    "RC222",
    "JACKPOT",
    "MALAGKIT",
    "RC440",
)
EXISTING_CLASS_NAMES: Final = CLASS_NAMES[:5]
EXTERNAL_CLASS_IDS: Final = {"jackpot": 5, "malagkit": 6}
EXTERNAL_EXCLUDED_CLASSES: Final = ("dinorado",)
RC440_CLASS_NAME: Final = "RC440"
RC440_CLASS_ID: Final = 7
RC440_EXCLUDED_CLASS_NAME: Final = "seed"
SPLITS: Final = ("train", "valid", "test")
SPLIT_DIR_ALIASES: Final = {"train": "train", "valid": "val", "test": "test"}

SYNTHETIC_TILE_PREFIX: Final = "synthetic"
SYNTHETIC_TRAIN_MIN_BOXES: Final = 4_800
SYNTHETIC_TRAIN_MAX_BOXES: Final = 5_400
SYNTHETIC_GRAINS_PER_TILE_MIN: Final = 3
SYNTHETIC_GRAINS_PER_TILE_MAX: Final = 7
SYNTHETIC_RETRY_ATTEMPTS: Final = 3
JPEG_QUALITY: Final = 95
LABEL_DECIMALS: Final = 5

DEFAULT_SEED: Final = 20261223
DEFAULT_WORKERS: Final = min(6, os.cpu_count() or 1)
MAX_REPORTED_REJECTIONS: Final = 25
BOX_FIELD_COUNT: Final = 5
COORDINATE_TOLERANCE: Final = 1e-3
NEAR_DUP_THUMB_SIZE: Final = 32
NEAR_DUP_MSE_MAX: Final = 0.15
RC440_SPLIT_FRACTIONS: Final = {"train": 0.7, "valid": 0.2, "test": 0.1}
BUILD_REPORT_NAME: Final = "build_report.json"
STAGING_SUFFIX: Final = ".staging"

_WORKER_ZIP: zipfile.ZipFile | None = None


class BuildError(RuntimeError):
    """Raised when a source archive breaks the build contract."""


@dataclass(frozen=True)
class _LabelRow:
    class_id: int
    values: tuple[str, str, str, str]


@dataclass
class _Rc440KeptImage:
    original_split: str
    image_entry: str
    label_entry: str
    stem: str
    label_rows: tuple[_LabelRow, ...]
    sha256: str
    thumbnail: np.ndarray
    assigned_split: str = ""


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _rng_for(seed: int, label: str) -> random.Random:
    digest = hashlib.sha256(f"{seed}:{label}".encode()).digest()
    return random.Random(int.from_bytes(digest[:8], "big"))


def _normalize_zip_name(name: str) -> str:
    return name.replace("\\", "/").lstrip("./")


def _find_data_yaml(archive: zipfile.ZipFile, source: Path) -> tuple[str, dict[str, Any]]:
    candidates = {
        _normalize_zip_name(info.filename)
        for info in archive.infolist()
        if not info.is_dir() and Path(_normalize_zip_name(info.filename)).name == DATA_YAML_NAME
    }
    if len(candidates) != 1:
        raise BuildError(
            f"{source}: expected exactly one {DATA_YAML_NAME}, found {len(candidates)}"
        )
    entry_name = next(iter(candidates))
    prefix = entry_name[: -len(DATA_YAML_NAME)]
    raw = archive.read(entry_name).decode("utf-8")
    try:
        loaded = yaml.safe_load(raw)
    except yaml.YAMLError as error:
        raise BuildError(f"{source}: invalid {DATA_YAML_NAME}: {error}") from error
    if not isinstance(loaded, dict):
        raise BuildError(f"{source}: {DATA_YAML_NAME} must be a mapping")
    return prefix, loaded


def _ordered_class_names(data: dict[str, Any], source: Path) -> tuple[str, ...]:
    names = load_class_names(data, source)
    return tuple(names[index] for index in sorted(names))


def _parse_label_text(text: str, class_count: int, source: str) -> tuple[_LabelRow, ...]:
    rows: list[_LabelRow] = []
    for line_number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        fields = line.split()
        if len(fields) != BOX_FIELD_COUNT:
            raise BuildError(
                f"{source}:{line_number}: expected {BOX_FIELD_COUNT} fields, got {len(fields)}"
            )
        try:
            class_id = int(fields[0])
            numeric = [float(value) for value in fields[1:]]
        except ValueError as error:
            raise BuildError(f"{source}:{line_number}: non-numeric label row") from error
        if not 0 <= class_id < class_count:
            raise BuildError(f"{source}:{line_number}: class id {class_id} out of range")
        _center_x, _center_y, width, height = numeric
        if width <= 0 or height <= 0:
            raise BuildError(f"{source}:{line_number}: zero-area box")
        for value in numeric:
            if value < -COORDINATE_TOLERANCE or value > 1.0 + COORDINATE_TOLERANCE:
                raise BuildError(f"{source}:{line_number}: coordinate outside [0, 1]: {value}")
        rows.append(_LabelRow(class_id, cast(tuple[str, str, str, str], tuple(fields[1:]))))
    return tuple(rows)


def _format_label_row(class_id: int, values: Sequence[str]) -> str:
    return f"{class_id} {values[0]} {values[1]} {values[2]} {values[3]}"


def _format_synthetic_label(
    class_id: int, cx: float, cy: float, width: float, height: float
) -> str:
    return (
        f"{class_id} {cx:.{LABEL_DECIMALS}f} {cy:.{LABEL_DECIMALS}f} "
        f"{width:.{LABEL_DECIMALS}f} {height:.{LABEL_DECIMALS}f}"
    )


def _copy_zip_entry(archive: zipfile.ZipFile, entry_name: str, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    with archive.open(entry_name) as source, target.open("wb") as destination:
        shutil.copyfileobj(source, destination)


def _copy_inhouse_v4(
    zip_path: Path,
    staging_root: Path,
    used_stems: dict[str, set[str]],
) -> dict[str, Any]:
    counts: dict[str, dict[str, int]] = {split: {"images": 0, "labels": 0} for split in SPLITS}
    skipped_invalid: list[dict[str, str]] = []
    seen: set[tuple[str, str, str]] = set()
    with zipfile.ZipFile(zip_path) as archive:
        prefix, data = _find_data_yaml(archive, zip_path)
        names = _ordered_class_names(data, zip_path)
        if names != EXISTING_CLASS_NAMES:
            raise BuildError(f"{zip_path}: expected classes {EXISTING_CLASS_NAMES}, found {names}")
        files: dict[tuple[str, str], dict[str, zipfile.ZipInfo]] = defaultdict(dict)
        for info in archive.infolist():
            if info.is_dir():
                continue
            full_name = _normalize_zip_name(info.filename)
            if prefix and not full_name.startswith(prefix):
                raise BuildError(f"{zip_path}: entry outside data.yaml folder: {full_name}")
            relative = full_name[len(prefix) :]
            if not relative:
                continue
            if relative == DATA_YAML_NAME or Path(relative).name.startswith("README"):
                continue
            parts = relative.split("/")
            if len(parts) != 3 or parts[0] not in SPLITS or parts[1] not in {"images", "labels"}:
                raise BuildError(f"{zip_path}: unexpected entry path: {relative}")
            split, kind, filename = parts
            if not filename or filename.startswith("."):
                raise BuildError(f"{zip_path}: invalid entry filename: {relative}")
            key = (split, kind, filename)
            if key in seen:
                raise BuildError(f"{zip_path}: duplicate entry: {relative}")
            seen.add(key)
            files[(split, kind)][Path(filename).stem] = info
        for split in SPLITS:
            image_entries = files[(split, "images")]
            label_entries = files[(split, "labels")]
            if set(image_entries) != set(label_entries):
                raise BuildError(
                    f"{zip_path}: {split} images and labels do not pair up "
                    f"({len(image_entries)} images, {len(label_entries)} labels)"
                )
            for stem in sorted(image_entries):
                label_info = label_entries[stem]
                label_text = archive.read(label_info).decode("utf-8")
                try:
                    _parse_label_text(
                        label_text, len(EXISTING_CLASS_NAMES), f"{zip_path}:{split}/{stem}"
                    )
                except BuildError as error:
                    if split != "train":
                        raise
                    skipped_invalid.append({"split": split, "stem": stem, "reason": str(error)})
                    continue
                image_info = image_entries[stem]
                image_suffix = Path(image_info.filename).suffix
                image_name = f"{stem}{image_suffix}"
                label_name = f"{stem}{LABEL_SUFFIX}"
                _copy_zip_entry(
                    archive, image_info.filename, staging_root / split / "images" / image_name
                )
                _copy_zip_entry(
                    archive, label_info.filename, staging_root / split / "labels" / label_name
                )
                counts[split]["images"] += 1
                counts[split]["labels"] += 1
                used_stems[split].add(stem)
    return {
        "split_counts": {split: dict(values) for split, values in counts.items()},
        "skipped_invalid_labels": len(skipped_invalid),
        "skipped_invalid_samples": skipped_invalid[:MAX_REPORTED_REJECTIONS],
    }


def _data_yaml_payload() -> dict[str, Any]:
    return {
        "train": "train/images",
        "val": "valid/images",
        "test": "test/images",
        "nc": len(CLASS_NAMES),
        "names": list(CLASS_NAMES),
    }


def _init_extract_worker(zip_path: str) -> None:
    global _WORKER_ZIP
    _WORKER_ZIP = zipfile.ZipFile(zip_path)


def _extract_one(entry_name: str) -> tuple[str, int, int, bytes | None, str | None]:
    if _WORKER_ZIP is None:
        raise RuntimeError("extraction worker is not initialized")
    data = _WORKER_ZIP.read(entry_name)
    try:
        sprite = extract_grain_sprite(data, source=entry_name)
    except CutoutError as error:
        return entry_name, 0, 0, None, str(error)
    buffer = io.BytesIO()
    sprite.image.save(buffer, format="PNG")
    return entry_name, sprite.image.width, sprite.image.height, buffer.getvalue(), None


def _decode_worker_sprite(
    result: tuple[str, int, int, bytes | None, str | None],
) -> tuple[GrainSprite | None, str, str]:
    entry_name, width, height, payload, reason = result
    if payload is None:
        return None, entry_name, reason or "cutout rejected"
    opened = Image.open(io.BytesIO(payload))
    opened.load()
    if opened.size != (width, height):
        raise BuildError(f"{entry_name}: worker sprite dimensions drifted")
    return GrainSprite(opened.convert("RGBA"), entry_name), entry_name, ""


def _list_external_entries(
    archive: zipfile.ZipFile, zip_path: Path
) -> tuple[dict[str, dict[str, list[str]]], dict[str, int]]:
    entries: dict[str, dict[str, list[str]]] = {
        split: {name: [] for name in EXTERNAL_CLASS_IDS} for split in SPLITS
    }
    skipped: dict[str, int] = defaultdict(int)
    for info in archive.infolist():
        if info.is_dir():
            continue
        name = _normalize_zip_name(info.filename)
        parts = name.split("/")
        if len(parts) == 1:
            if Path(name).name.startswith("README") or name == DATA_YAML_NAME:
                continue
            raise BuildError(f"{zip_path}: unexpected root entry: {name}")
        if parts[0] not in SPLITS:
            raise BuildError(f"{zip_path}: unexpected top-level entry: {name}")
        if len(parts) != 3:
            raise BuildError(f"{zip_path}: unexpected entry depth: {name}")
        split, class_folder, filename = parts
        lowered = class_folder.lower()
        if lowered in EXTERNAL_EXCLUDED_CLASSES:
            if Path(filename).suffix.lower() in IMAGE_SUFFIXES:
                skipped[f"{split}/{lowered}"] += 1
            continue
        if lowered not in EXTERNAL_CLASS_IDS:
            raise BuildError(f"{zip_path}: unexpected class folder: {class_folder}")
        if Path(filename).suffix.lower() not in IMAGE_SUFFIXES:
            raise BuildError(f"{zip_path}: unexpected file in class folder: {name}")
        entries[split][lowered].append(name)
    for split in SPLITS:
        for class_name in EXTERNAL_CLASS_IDS:
            entries[split][class_name].sort()
    return entries, dict(sorted(skipped.items()))


def _extract_external_sprites(
    zip_path: Path,
    entries: dict[str, dict[str, list[str]]],
    split: str,
    class_name: str,
    workers: int,
) -> tuple[list[GrainSprite], list[dict[str, str]]]:
    names = entries[split][class_name]
    if not names:
        raise BuildError(f"{zip_path}: no images for {split}/{class_name}")
    sprites: list[GrainSprite] = []
    rejections: list[dict[str, str]] = []
    results: Sequence[tuple[str, int, int, bytes | None, str | None]]
    if workers > 1:
        with ProcessPoolExecutor(
            max_workers=workers,
            initializer=_init_extract_worker,
            initargs=(str(zip_path),),
        ) as executor:
            results = list(executor.map(_extract_one, names, chunksize=8))
    else:
        global _WORKER_ZIP
        _WORKER_ZIP = zipfile.ZipFile(zip_path)
        try:
            results = [_extract_one(name) for name in names]
        finally:
            _WORKER_ZIP.close()
            _WORKER_ZIP = None

    for result in results:
        sprite, entry_name, reason = _decode_worker_sprite(result)
        if sprite is None:
            rejections.append({"source": entry_name, "reason": reason})
        else:
            sprites.append(sprite)
    return sprites, rejections


def _write_tile(
    tile_image: Image.Image,
    labels: Sequence[tuple[int, float, float, float, float]],
    staging_root: Path,
    split: str,
    tile_stem: str,
) -> None:
    image_path = staging_root / split / "images" / f"{tile_stem}.jpg"
    label_path = staging_root / split / "labels" / f"{tile_stem}{LABEL_SUFFIX}"
    image_path.parent.mkdir(parents=True, exist_ok=True)
    label_path.parent.mkdir(parents=True, exist_ok=True)
    tile_image.save(image_path, format="JPEG", quality=JPEG_QUALITY)
    label_path.write_text(
        "\n".join(_format_synthetic_label(*label) for label in labels) + "\n",
        encoding="utf-8",
    )


def _compose_synthetic_tile(
    sprites: Sequence[GrainSprite],
    class_id: int,
    rng: random.Random,
    *,
    strict: bool,
) -> tuple[Image.Image, tuple[tuple[int, float, float, float, float], ...]]:
    images = [sprite.image for sprite in sprites]
    last_error: TileCompositionError | None = None
    for _ in range(SYNTHETIC_RETRY_ATTEMPTS):
        try:
            tile = compose_tile(images, class_id, rng, strict=strict)
        except TileCompositionError as error:
            last_error = error
            continue
        return tile.image, tile.labels
    raise BuildError(f"could not compose synthetic tile: {last_error}")


def _generate_synthetic_tiles(
    sprites: Sequence[GrainSprite],
    class_id: int,
    class_name: str,
    split: str,
    staging_root: Path,
    used_stems: dict[str, set[str]],
    seed: int,
) -> dict[str, Any]:
    if not sprites:
        raise BuildError(f"no usable sprites for {split}/{class_name}")
    rng = _rng_for(seed, f"synthetic:{split}:{class_name}")
    tile_index = 0
    boxes_total = 0
    tiles_total = 0
    prefix = f"{SYNTHETIC_TILE_PREFIX}_{class_name}_{split}"

    def emit(image: Image.Image, labels: Sequence[tuple[int, float, float, float, float]]) -> None:
        nonlocal tile_index, boxes_total, tiles_total
        tile_index += 1
        stem = f"{prefix}_{tile_index:05d}"
        if stem in used_stems[split]:
            raise BuildError(f"synthetic tile name collision: {stem}")
        used_stems[split].add(stem)
        _write_tile(image, labels, staging_root, split, stem)
        boxes_total += len(labels)
        tiles_total += 1

    sprite_list = list(sprites)
    if split == "train":
        while boxes_total < SYNTHETIC_TRAIN_MIN_BOXES:
            count = rng.randint(SYNTHETIC_GRAINS_PER_TILE_MIN, SYNTHETIC_GRAINS_PER_TILE_MAX)
            chosen = rng.sample(sprite_list, k=min(count, len(sprite_list)))
            image, labels = _compose_synthetic_tile(chosen, class_id, rng, strict=False)
            emit(image, labels)
    else:
        pool = sprite_list
        rng.shuffle(pool)
        cursor = 0
        while cursor < len(pool):
            count = rng.randint(SYNTHETIC_GRAINS_PER_TILE_MIN, SYNTHETIC_GRAINS_PER_TILE_MAX)
            batch = pool[cursor : cursor + count]
            cursor += len(batch)
            image, labels = _compose_synthetic_tile(batch, class_id, rng, strict=True)
            emit(image, labels)

    if split == "train" and not (
        SYNTHETIC_TRAIN_MIN_BOXES <= boxes_total <= SYNTHETIC_TRAIN_MAX_BOXES
    ):
        raise BuildError(
            f"{split}/{class_name}: synthetic train boxes {boxes_total} outside "
            f"{SYNTHETIC_TRAIN_MIN_BOXES}-{SYNTHETIC_TRAIN_MAX_BOXES}"
        )
    if split != "train" and boxes_total != len(sprites):
        raise BuildError(
            f"{split}/{class_name}: expected {len(sprites)} single-use boxes, got {boxes_total}"
        )
    return {"tiles": tiles_total, "boxes": boxes_total}


def _process_external_dataset(
    zip_path: Path,
    staging_root: Path,
    used_stems: dict[str, set[str]],
    seed: int,
    workers: int,
) -> dict[str, Any]:
    with zipfile.ZipFile(zip_path) as archive:
        entries, skipped = _list_external_entries(archive, zip_path)
    report: dict[str, Any] = {
        "zip": str(zip_path),
        "sha256": _sha256_file(zip_path),
        "kept_classes": {
            name: CLASS_NAMES[class_id] for name, class_id in EXTERNAL_CLASS_IDS.items()
        },
        "excluded_classes": list(EXTERNAL_EXCLUDED_CLASSES),
        "excluded_images": skipped,
        "splits": {},
        "rejections": [],
        "rejected_total": 0,
    }
    for split in SPLITS:
        split_report: dict[str, Any] = {}
        for class_name, class_id in EXTERNAL_CLASS_IDS.items():
            print(
                f"[external] extracting {split}/{class_name} ({len(entries[split][class_name])} images)...",
                flush=True,
            )
            sprites, rejections = _extract_external_sprites(
                zip_path, entries, split, class_name, workers
            )
            report["rejected_total"] += len(rejections)
            if len(report["rejections"]) < MAX_REPORTED_REJECTIONS:
                report["rejections"].extend(
                    rejections[: MAX_REPORTED_REJECTIONS - len(report["rejections"])]
                )
            tile_stats = _generate_synthetic_tiles(
                sprites,
                class_id,
                class_name,
                split,
                staging_root,
                used_stems,
                seed,
            )
            split_report[class_name] = {
                "source_images": len(entries[split][class_name]),
                "accepted_grains": len(sprites),
                "rejected_grains": len(rejections),
                "synthetic_tiles": tile_stats["tiles"],
                "boxes": tile_stats["boxes"],
            }
            print(
                f"[external] {split}/{class_name}: grains={len(sprites)} "
                f"rejected={len(rejections)} tiles={tile_stats['tiles']} boxes={tile_stats['boxes']}",
                flush=True,
            )
        report["splits"][split] = split_report
    return report


def _thumbnail(image_bytes: bytes) -> np.ndarray:
    with Image.open(io.BytesIO(image_bytes)) as opened:
        opened.draft("L", (256, 256))
        grayscale = opened.convert("L").resize(
            (NEAR_DUP_THUMB_SIZE, NEAR_DUP_THUMB_SIZE), Image.Resampling.BILINEAR
        )
        array = np.asarray(grayscale, dtype=np.float32)
    return (array - float(array.mean())) / (float(array.std()) + 1e-6)


def _cluster_near_duplicates(images: Sequence[_Rc440KeptImage]) -> list[list[_Rc440KeptImage]]:
    parent = list(range(len(images)))

    def find(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    def union(left: int, right: int) -> None:
        root_left, root_right = find(left), find(right)
        if root_left != root_right:
            parent[root_right] = root_left

    for left in range(len(images)):
        for right in range(left + 1, len(images)):
            mse = float(np.mean((images[left].thumbnail - images[right].thumbnail) ** 2))
            if mse < NEAR_DUP_MSE_MAX:
                union(left, right)
    groups: dict[int, list[_Rc440KeptImage]] = defaultdict(list)
    for index, image in enumerate(images):
        groups[find(index)].append(image)
    return list(groups.values())


def _assign_rc440_splits(
    clusters: Sequence[Sequence[_Rc440KeptImage]],
    seed: int,
) -> dict[str, int]:
    total = sum(len(cluster) for cluster in clusters)
    if total == 0:
        return {split: 0 for split in SPLITS}
    train_target = round(total * RC440_SPLIT_FRACTIONS["train"])
    valid_target = round(total * RC440_SPLIT_FRACTIONS["valid"])
    test_target = total - train_target - valid_target
    remaining = {"train": train_target, "valid": valid_target, "test": test_target}
    rng = _rng_for(seed, "rc440:split")
    buckets: dict[int, list[Sequence[_Rc440KeptImage]]] = defaultdict(list)
    for cluster in clusters:
        buckets[len(cluster)].append(cluster)
    ordered: list[Sequence[_Rc440KeptImage]] = []
    for size in sorted(buckets, reverse=True):
        bucket = list(buckets[size])
        rng.shuffle(bucket)
        ordered.extend(bucket)

    for cluster in ordered:
        size = len(cluster)
        eligible = [split for split in SPLITS if remaining[split] >= size]
        if eligible:
            chosen_split = max(eligible, key=lambda split: (remaining[split], -SPLITS.index(split)))
        else:
            chosen_split = max(SPLITS, key=lambda split: (remaining[split], -SPLITS.index(split)))
        for item in cluster:
            item.assigned_split = chosen_split
        remaining[chosen_split] -= size
    return {
        split: sum(1 for cluster in clusters for item in cluster if item.assigned_split == split)
        for split in SPLITS
    }


def _import_rc440(
    zip_path: Path,
    staging_root: Path,
    used_stems: dict[str, set[str]],
    seed: int,
) -> dict[str, Any]:
    with zipfile.ZipFile(zip_path) as archive:
        prefix, data = _find_data_yaml(archive, zip_path)
        names = list(_ordered_class_names(data, zip_path))
        if names != [RC440_CLASS_NAME, RC440_EXCLUDED_CLASS_NAME]:
            raise BuildError(
                f"{zip_path}: expected classes {[RC440_CLASS_NAME, RC440_EXCLUDED_CLASS_NAME]}, "
                f"found {names}"
            )
        rc440_index = names.index(RC440_CLASS_NAME)
        seed_index = names.index(RC440_EXCLUDED_CLASS_NAME)
        entries_by_split: dict[str, list[tuple[str, str, str]]] = {split: [] for split in SPLITS}
        entries_index = {
            _normalize_zip_name(info.filename): info
            for info in archive.infolist()
            if not info.is_dir()
        }

        def read_entry(name: str) -> bytes:
            info = entries_index.get(name)
            if info is None:
                raise BuildError(f"{zip_path}: missing archive entry: {name}")
            return archive.read(info)

        for name in sorted(entries_index):
            if not name.startswith(prefix):
                continue
            relative = name[len(prefix) :]
            parts = relative.split("/")
            if len(parts) == 1:
                continue
            if parts[0] not in SPLITS or len(parts) < 3:
                raise BuildError(f"{zip_path}: unexpected entry path: {relative}")
            split, kind, filename = parts[0], parts[1], "/".join(parts[2:])
            if kind == "images" and Path(filename).suffix.lower() in IMAGE_SUFFIXES:
                entries_by_split[split].append((name, filename, split))

        kept: list[_Rc440KeptImage] = []
        dropped_seed_only = 0
        dropped_seed_only_rows = 0
        dropped_empty = 0
        skipped_invalid: list[dict[str, str]] = []
        original_counts = {
            split: {"kept_images": 0, "seed_only_images": 0, "invalid_label_images": 0}
            for split in SPLITS
        }
        label_prefix = f"{prefix}{{split}}/labels/"
        for split in SPLITS:
            for image_entry, filename, _ in entries_by_split[split]:
                stem = Path(filename).stem
                label_name = f"{label_prefix.format(split=split)}{stem}{LABEL_SUFFIX}"
                label_text = read_entry(label_name).decode("utf-8")
                lines = [line for line in label_text.splitlines() if line.strip()]
                if not lines:
                    dropped_empty += 1
                    continue
                classes_raw: set[int] = set()
                field_counts: set[int] = set()
                for line in lines:
                    fields = line.split()
                    try:
                        raw_class = int(fields[0])
                    except (ValueError, IndexError) as error:
                        raise BuildError(f"{label_name}: non-numeric class id") from error
                    if not 0 <= raw_class < len(names):
                        raise BuildError(f"{label_name}: class id {raw_class} out of range")
                    classes_raw.add(raw_class)
                    field_counts.add(len(fields))
                if len(classes_raw) != 1:
                    raise BuildError(
                        f"{zip_path}: mixed or unexpected classes in {image_entry}: "
                        f"{sorted(classes_raw)}"
                    )
                classes_present = next(iter(classes_raw))
                if classes_present == seed_index:
                    dropped_seed_only += 1
                    dropped_seed_only_rows += len(lines)
                    original_counts[split]["seed_only_images"] += 1
                    continue
                if classes_present != rc440_index:
                    raise BuildError(
                        f"{zip_path}: unexpected class {classes_present} in {image_entry}"
                    )
                if field_counts != {BOX_FIELD_COUNT}:
                    skipped_invalid.append(
                        {
                            "split": split,
                            "stem": stem,
                            "reason": f"non-box label rows with field counts {sorted(field_counts)}",
                        }
                    )
                    original_counts[split]["invalid_label_images"] += 1
                    continue
                rows = _parse_label_text(label_text, len(names), label_name)
                remapped_rows = tuple(_LabelRow(RC440_CLASS_ID, row.values) for row in rows)
                image_bytes = read_entry(image_entry)
                kept.append(
                    _Rc440KeptImage(
                        original_split=split,
                        image_entry=image_entry,
                        label_entry=label_name,
                        stem=stem,
                        label_rows=remapped_rows,
                        sha256=hashlib.sha256(image_bytes).hexdigest(),
                        thumbnail=_thumbnail(image_bytes),
                    )
                )
                original_counts[split]["kept_images"] += 1

        if dropped_empty:
            raise BuildError(f"{zip_path}: found {dropped_empty} RC440 label files without boxes")
        if not kept:
            raise BuildError(f"{zip_path}: no pure RC440 images found")

    clusters = _cluster_near_duplicates(kept)
    cross_split_clusters = [
        cluster for cluster in clusters if len({item.original_split for item in cluster}) > 1
    ]
    original_clean = not cross_split_clusters
    if original_clean:
        for item in kept:
            item.assigned_split = item.original_split
    else:
        if len(clusters) == len(kept) and not cross_split_clusters:
            raise BuildError("unreachable near-duplicate state")
        _assign_rc440_splits(clusters, seed)

    seen_hashes: dict[str, str] = {}
    for item in kept:
        if item.sha256 in seen_hashes and seen_hashes[item.sha256] != item.assigned_split:
            raise BuildError(f"{zip_path}: exact duplicate image across splits: {item.stem}")
        seen_hashes[item.sha256] = item.assigned_split
        if item.assigned_split not in SPLITS:
            raise BuildError(f"{zip_path}: unassigned RC440 split for {item.stem}")

    split_box_counts: dict[str, dict[int, int]] = {split: defaultdict(int) for split in SPLITS}
    split_image_counts: dict[str, int] = {split: 0 for split in SPLITS}
    with zipfile.ZipFile(zip_path) as archive:
        for item in kept:
            split = item.assigned_split
            if item.stem in used_stems[split]:
                raise BuildError(f"RC440 stem collision in {split}: {item.stem}")
            used_stems[split].add(item.stem)
            image_name = Path(item.image_entry).name
            _copy_zip_entry(archive, item.image_entry, staging_root / split / "images" / image_name)
            label_target = staging_root / split / "labels" / f"{item.stem}{LABEL_SUFFIX}"
            label_target.parent.mkdir(parents=True, exist_ok=True)
            label_target.write_text(
                "\n".join(_format_label_row(row.class_id, row.values) for row in item.label_rows)
                + "\n",
                encoding="utf-8",
            )
            split_image_counts[split] += 1
            split_box_counts[split][RC440_CLASS_ID] += len(item.label_rows)

    clusters_after = _cluster_near_duplicates(kept) if not original_clean else clusters
    leaked_clusters = [
        cluster for cluster in clusters_after if len({item.assigned_split for item in cluster}) > 1
    ]
    if leaked_clusters:
        raise BuildError("RC440 near-duplicate cluster still crosses splits after assignment")

    final_split_report: dict[str, Any] = {}
    for split in SPLITS:
        final_split_report[split] = {
            "images": split_image_counts[split],
            "boxes": int(split_box_counts[split][RC440_CLASS_ID]),
        }

    return {
        "zip": str(zip_path),
        "sha256": _sha256_file(zip_path),
        "kept_class": RC440_CLASS_NAME,
        "excluded_class": RC440_EXCLUDED_CLASS_NAME,
        "kept_images": len(kept),
        "kept_boxes": sum(len(item.label_rows) for item in kept),
        "excluded_seed_only_images": dropped_seed_only,
        "excluded_seed_only_label_rows": dropped_seed_only_rows,
        "skipped_invalid_label_images": len(skipped_invalid),
        "skipped_invalid_samples": skipped_invalid[:MAX_REPORTED_REJECTIONS],
        "original_split_clean": original_clean,
        "resplit_applied": not original_clean,
        "resplit_reason": (
            None
            if original_clean
            else "near-duplicate image cluster crossed the original Roboflow splits"
        ),
        "original_split_counts": original_counts,
        "final_split_counts": final_split_report,
        "near_duplicate_clusters": sum(1 for cluster in clusters if len(cluster) > 1),
        "near_duplicate_cross_split_clusters": len(cross_split_clusters),
    }


def _validate_dataset(root: Path) -> dict[str, Any]:
    class_count = len(CLASS_NAMES)
    split_reports: dict[str, Any] = {}
    image_digests: dict[str, str] = {}
    duplicate_across_splits: list[dict[str, str]] = []
    for split in SPLITS:
        images_dir = root / split / "images"
        labels_dir = root / split / "labels"
        if not images_dir.is_dir() or not labels_dir.is_dir():
            raise BuildError(f"missing {split}/images or {split}/labels in {root}")
        image_paths = sorted(
            path
            for path in images_dir.iterdir()
            if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES
        )
        label_paths = sorted(
            path for path in labels_dir.iterdir() if path.is_file() and path.suffix == LABEL_SUFFIX
        )
        image_stems = {path.stem for path in image_paths}
        label_stems = {path.stem for path in label_paths}
        missing_labels = sorted(image_stems - label_stems)
        orphan_labels = sorted(label_stems - image_stems)
        if missing_labels:
            raise BuildError(f"{split}: {len(missing_labels)} images have no label file")
        if orphan_labels:
            raise BuildError(f"{split}: {len(orphan_labels)} label files have no image")
        class_boxes: dict[int, int] = defaultdict(int)
        null_images = 0
        total_boxes = 0
        for label_path in label_paths:
            rows = _parse_label_text(
                label_path.read_text(encoding="utf-8"),
                class_count,
                str(label_path),
            )
            if not rows:
                null_images += 1
                continue
            total_boxes += len(rows)
            for row in rows:
                class_boxes[row.class_id] += 1
        for class_id in range(class_count):
            count = class_boxes.get(class_id, 0)
            if count < MIN_INSTANCES_PER_CLASS:
                raise BuildError(
                    f"{split}: class {CLASS_NAMES[class_id]} has only {count} boxes "
                    f"(minimum {MIN_INSTANCES_PER_CLASS})"
                )
        for image_path in image_paths:
            digest = _sha256_file(image_path)
            previous_split = image_digests.get(digest)
            if previous_split is not None and previous_split != split:
                duplicate_across_splits.append(
                    {"split_a": previous_split, "split_b": split, "file": image_path.name}
                )
            else:
                image_digests[digest] = split
        split_reports[split] = {
            "images": len(image_paths),
            "labels": len(label_paths),
            "null_images": null_images,
            "boxes": total_boxes,
            "class_boxes": {
                CLASS_NAMES[class_id]: int(class_boxes.get(class_id, 0))
                for class_id in range(class_count)
            },
        }
    if duplicate_across_splits:
        raise BuildError(
            "exact duplicate images found across splits: "
            + ", ".join(item["file"] for item in duplicate_across_splits[:5])
        )
    return {"splits": split_reports, "cross_split_exact_duplicates": duplicate_across_splits}


def _source_hashes(
    v4_zip: Path,
    external_zip: Path,
    rc440_zip: Path,
) -> dict[str, Any]:
    return {
        "inhouse_v4": {
            "path": str(v4_zip),
            "sha256": _sha256_file(v4_zip),
            "size_bytes": v4_zip.stat().st_size,
            "attribution": "Palay_Variety v4, Roboflow workspace mlaaw, CC BY 4.0",
        },
        "engr_tiocson": {
            "path": str(external_zip),
            "sha256": _sha256_file(external_zip),
            "size_bytes": external_zip.stat().st_size,
            "attribution": "Engr Tiocson palay-hfrge v2, CC BY 4.0",
        },
        "rc440": {
            "path": str(rc440_zip),
            "sha256": _sha256_file(rc440_zip),
            "size_bytes": rc440_zip.stat().st_size,
            "attribution": "Rice Seed (roboflowdata-e8iba/rice-seed-dhab9), CC BY 4.0",
        },
    }


def _prepare_staging(output: Path, replace: bool) -> Path:
    staging = output.parent / f"{output.name}{STAGING_SUFFIX}"
    if staging.exists():
        shutil.rmtree(staging)
    if output.exists():
        if output.is_file():
            raise BuildError(f"output path is a file: {output}")
        if any(output.iterdir()) and not replace:
            raise BuildError(
                f"output directory already exists and is not empty: {output}. "
                "Pass --replace to rebuild it."
            )
        shutil.rmtree(output)
    staging.mkdir(parents=True)
    return staging


def build_dataset(
    *,
    v4_zip: Path,
    external_zip: Path,
    rc440_zip: Path,
    output: Path,
    seed: int = DEFAULT_SEED,
    workers: int = DEFAULT_WORKERS,
    replace: bool = False,
) -> dict[str, Any]:
    for label, path in (
        ("in-house v4", v4_zip),
        ("Engr Tiocson", external_zip),
        ("RC440", rc440_zip),
    ):
        if not path.is_file():
            raise BuildError(f"{label} archive not found: {path}")
    if workers < 1:
        raise BuildError("workers must be at least 1")
    inputs = _source_hashes(v4_zip, external_zip, rc440_zip)
    staging = _prepare_staging(output, replace)
    success = False
    try:
        for split in SPLITS:
            (staging / split / "images").mkdir(parents=True, exist_ok=True)
            (staging / split / "labels").mkdir(parents=True, exist_ok=True)
        used_stems: dict[str, set[str]] = {split: set() for split in SPLITS}
        print("[build] copying in-house v4 tiles...", flush=True)
        v4_report = _copy_inhouse_v4(v4_zip, staging, used_stems)
        v4_counts = v4_report["split_counts"]
        print(
            "[build] in-house v4 copied: "
            + ", ".join(f"{split}={v4_counts[split]['images']}" for split in SPLITS)
            + f" (skipped invalid={v4_report['skipped_invalid_labels']})",
            flush=True,
        )

        print("[build] converting Engr Tiocson jackpot/malagkit (dinorado excluded)...", flush=True)
        external_report = _process_external_dataset(
            external_zip, staging, used_stems, seed, workers
        )

        print("[build] importing RC440 (seed-only excluded)...", flush=True)
        rc440_report = _import_rc440(rc440_zip, staging, used_stems, seed)

        data_yaml_path = staging / DATA_YAML_NAME
        data_yaml_path.write_text(
            yaml.safe_dump(_data_yaml_payload(), sort_keys=False), encoding="utf-8"
        )
        print("[build] validating labels, classes and duplicate images...", flush=True)
        validation = _validate_dataset(staging)

        report = {
            "dataset": output.name,
            "generated_at_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "seed": seed,
            "class_names": {index: name for index, name in enumerate(CLASS_NAMES)},
            "inputs": inputs,
            "exclusions": {
                "engr_tiocson": {
                    "class": "dinorado",
                    "images": external_report["excluded_images"],
                },
                "rc440": {
                    "class": RC440_EXCLUDED_CLASS_NAME,
                    "seed_only_images": rc440_report["excluded_seed_only_images"],
                    "seed_only_label_rows": rc440_report["excluded_seed_only_label_rows"],
                    "invalid_label_images": rc440_report["skipped_invalid_label_images"],
                },
            },
            "sources": {
                "inhouse_v4": v4_report,
                "engr_tiocson": external_report,
                "rc440": rc440_report,
            },
            "splits": validation["splits"],
            "integrity": {
                "label_validation": "passed",
                "class_coverage_min_instances": MIN_INSTANCES_PER_CLASS,
                "cross_split_exact_duplicates": validation["cross_split_exact_duplicates"],
                "rc440_cross_split_near_duplicates_after_split": 0,
                "test_tiles": TILE_SIZE,
            },
        }
        report_path = staging / BUILD_REPORT_NAME
        report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        staging.replace(output)
        success = True
        return report
    finally:
        if not success and staging.exists():
            shutil.rmtree(staging, ignore_errors=True)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="build_combined_dataset",
        description="Build the eight-class Combined_8_Models variety dataset.",
    )
    parser.add_argument("--v4-zip", type=Path, default=DEFAULT_V4_ZIP)
    parser.add_argument("--external-zip", type=Path, default=DEFAULT_EXTERNAL_ZIP)
    parser.add_argument("--rc440-zip", type=Path, default=DEFAULT_RC440_ZIP)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--workers", type=int, default=DEFAULT_WORKERS)
    parser.add_argument(
        "--replace",
        action="store_true",
        help="Replace an existing non-empty output directory.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        report = build_dataset(
            v4_zip=args.v4_zip,
            external_zip=args.external_zip,
            rc440_zip=args.rc440_zip,
            output=args.output,
            seed=args.seed,
            workers=args.workers,
            replace=args.replace,
        )
    except (BuildError, CutoutError, OSError, zipfile.BadZipFile) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(json.dumps(report["splits"], indent=2))
    print(f"Built {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
