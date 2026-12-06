"""Write annotated prediction images for a visual false-positive audit.

The review set is shared by every detector pipeline: it renders predictions
onto the held-out split so a confident detection can be compared with the
annotation instead of being trusted from an aggregate metric.
"""

from __future__ import annotations

from pathlib import Path

from machine_learning.config import RunConfig
from machine_learning.dataset import discover_splits, require_split, resolve_dataset_root

DEFAULT_CONFIDENCE = 0.25


def write_review_set(
    config: RunConfig,
    weights: Path,
    *,
    split: str,
    confidence: float = DEFAULT_CONFIDENCE,
) -> Path:
    """Render predictions onto the held-out images for a visual false-positive audit."""
    from ultralytics import YOLO

    split_paths = require_split(discover_splits(resolve_dataset_root(config)), split)
    output_name = f"{config.run_name}-review-{split}"
    model = YOLO(str(weights))
    model.predict(
        source=str(split_paths.images_dir),
        imgsz=config.imgsz,
        conf=confidence,
        save=True,
        project=str(config.output_dir),
        name=output_name,
        verbose=False,
    )
    return config.output_dir / output_name
