"""Final metrics read from an Ultralytics ``results.csv`` run log.

Every detector pipeline writes the same columns, so the reader lives here
instead of being copied into each package.
"""

from __future__ import annotations

import csv
from pathlib import Path

METRIC_KEYS = (
    "metrics/precision(B)",
    "metrics/recall(B)",
    "metrics/mAP50(B)",
    "metrics/mAP50-95(B)",
)


def read_final_metrics(results_csv: Path) -> dict[str, float]:
    if not results_csv.is_file():
        return {}
    with results_csv.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    if not rows:
        return {}

    final_row = rows[-1]
    metrics: dict[str, float] = {}
    for key in METRIC_KEYS:
        raw_value = final_row.get(key)
        if raw_value is None:
            continue
        try:
            metrics[key] = float(raw_value)
        except ValueError:
            continue
    return metrics
